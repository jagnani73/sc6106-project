"""Read-only access to the deployed contracts through a JSON-RPC node.

The server never signs transactions. Users sign in MetaMask. The server reads receipts and logs to keep
the database in step with the chain.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from web3 import Web3
from web3.exceptions import BlockNotFound, TransactionNotFound, Web3Exception

from .rpc import FailoverProvider, rpc_urls

ABI_DIR = Path(__file__).parent / "static" / "abi"
# Errors that mean the node failed or refused, not that the app has a bug: web3's own errors (RPC error
# responses, missing blocks) and network errors (requests' errors, timeouts and refused connections are
# all OSError). Routes answer these with 502; anything else is a bug and goes to the 500 handler.
RPC_ERRORS = (Web3Exception, OSError)
NETWORK_NAMES = {11155111: "the Sepolia test network", 1337: "a local test chain"}


def network_name(chain_id: int) -> str:
    return NETWORK_NAMES.get(chain_id, f"chain {chain_id}")
CONTRACT_LABELS = {"InvoiceRegistry": "registry", "InvoiceMarket": "market", "TestSGD": "token"}
JS_SAFE_INT = 2**53


@dataclass
class DecodedEvent:
    contract: str  # registry | market
    name: str
    args: dict
    tx_hash: str
    log_index: int
    block_number: int
    block_time: datetime


class TransactionFailed(Exception):
    """The transaction was mined but reverted."""


def to_hex(value: bytes) -> str:
    return "0x" + bytes(value).hex()


def _json_safe(value):
    if isinstance(value, (bytes, bytearray)):
        return to_hex(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value) if abs(value) >= JS_SAFE_INT else value
    if isinstance(value, str) and Web3.is_address(value):
        return value.lower()
    return value


def load_abi(name: str) -> list:
    return json.loads((ABI_DIR / f"{name}.json").read_text())


class ChainService:
    def __init__(self, rpc_url: str, chain_id: int, explorer_url: str, deployment_file: str):
        self.chain_id = chain_id
        self.explorer_url = explorer_url.rstrip("/")
        self.addresses: dict[str, str] = {}
        self.start_block = 0
        self.configured = False

        path = Path(deployment_file)
        if path.exists():
            deployment = json.loads(path.read_text())
            if deployment.get("chainId") != chain_id:
                raise ValueError(f"{deployment_file} is for chain {deployment.get('chainId')}, not {chain_id}")
            self.addresses = {name: Web3.to_checksum_address(addr) for name, addr in deployment["contracts"].items()}
            self.start_block = int(deployment["startBlock"])
            self.configured = all(self.addresses.get(name) for name in CONTRACT_LABELS)

        # RPC_URL may list several nodes; FailoverProvider moves past nodes that pruned history or lag.
        self.w3 = Web3(FailoverProvider(rpc_urls(rpc_url), timeout=20))
        self.contracts = {}
        self._topics = {}
        self._block_times: dict[int, datetime] = {}
        if self.configured:
            for name, label in CONTRACT_LABELS.items():
                contract = self.w3.eth.contract(address=self.addresses[name], abi=load_abi(name))
                self.contracts[label] = contract
                if label == "token":
                    continue  # token events are not indexed
                for item in contract.abi:
                    if item.get("type") == "event":
                        signature = f"{item['name']}({','.join(i['type'] for i in item['inputs'])})"
                        self._topics[(contract.address.lower(), Web3.keccak(text=signature))] = (label, item["name"])

    # ------------------------------------------------------------ public config

    def public_config(self) -> dict:
        return {
            "configured": self.configured,
            "chainId": self.chain_id,
            "chainIdHex": hex(self.chain_id),
            "networkName": network_name(self.chain_id),
            "explorerUrl": self.explorer_url,
            "contracts": self.addresses,
        }

    # ------------------------------------------------------------ reads

    def latest_block(self) -> int:
        return self.w3.eth.block_number

    def token_for_key(self, invoice_key: bytes) -> int:
        return self.contracts["registry"].functions.tokenIdOfKey(invoice_key).call()

    def token_for_doc(self, doc_key_value: bytes) -> int:
        return self.contracts["registry"].functions.tokenIdOfDocKey(doc_key_value).call()

    # ------------------------------------------------------------ events

    def receipt_events(self, tx_hash: str) -> list[DecodedEvent] | None:
        """Decoded registry and market events of one transaction, or None while the node cannot show it yet.

        The public RPC balances requests across nodes that can lag one another, so the node that returns the
        receipt may differ from the one asked for its block. A missing block means "try again", like a
        missing receipt. Other RPC errors propagate."""
        try:
            receipt = self.w3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
            return None
        if receipt["status"] != 1:
            raise TransactionFailed(tx_hash)
        try:
            return [e for e in (self._decode(log) for log in receipt["logs"]) if e]
        except BlockNotFound:
            return None

    def events_between(self, from_block: int, to_block: int) -> list[DecodedEvent]:
        logs = self.w3.eth.get_logs({
            "fromBlock": from_block,
            "toBlock": to_block,
            "address": [self.contracts["registry"].address, self.contracts["market"].address],
        })
        events = [e for e in (self._decode(log) for log in logs) if e]
        return sorted(events, key=lambda e: (e.block_number, e.log_index))

    def _decode(self, log) -> DecodedEvent | None:
        if not log["topics"]:
            return None
        match = self._topics.get((log["address"].lower(), bytes(log["topics"][0])))
        if not match:
            return None
        label, name = match
        decoded = getattr(self.contracts[label].events, name)().process_log(log)
        return DecodedEvent(
            contract=label,
            name=name,
            args={k: _json_safe(v) for k, v in decoded["args"].items()},
            tx_hash=to_hex(log["transactionHash"]),
            log_index=log["logIndex"],
            block_number=log["blockNumber"],
            block_time=self._block_time(log["blockNumber"]),
        )

    def _block_time(self, number: int) -> datetime:
        cached = self._block_times.get(number)
        if cached is None:
            ts = self.w3.eth.get_block(number)["timestamp"]
            cached = datetime.fromtimestamp(ts, tz=timezone.utc)
            if len(self._block_times) >= 2048:
                self._block_times.clear()  # one atomic call: request threads share this cache
            self._block_times[number] = cached
        return cached


def invoice_key(supplier_uen_hash: bytes, buyer_uen_hash: bytes, number_hash: bytes) -> bytes:
    """Same value as InvoiceRegistry.invoiceKeyOf: keccak256(abi.encode(bytes32, bytes32, bytes32))."""
    return bytes(Web3.keccak(supplier_uen_hash + buyer_uen_hash + number_hash))


def doc_key(supplier_uen_hash: bytes, doc_hash: bytes) -> bytes:
    """Same value as InvoiceRegistry.docKeyOf: keccak256(abi.encode(bytes32, bytes32))."""
    return bytes(Web3.keccak(supplier_uen_hash + doc_hash))


def init_chain(app) -> None:
    app.extensions["chain"] = ChainService(
        app.config["RPC_URL"], app.config["CHAIN_ID"], app.config["EXPLORER_URL"], app.config["DEPLOYMENT_FILE"]
    )


def get_chain() -> ChainService:
    from flask import current_app

    return current_app.extensions["chain"]
