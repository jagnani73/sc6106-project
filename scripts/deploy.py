"""Deploys TestSGD, InvoiceRegistry and InvoiceMarket to Sepolia, links the market, checks the result
on-chain and writes deployments/sepolia.json.

Usage (from the repo root, after `pnpm run build:abi`):
    .venv/Scripts/python scripts/deploy.py              # dry run: estimates gas and checks the balance
    .venv/Scripts/python scripts/deploy.py --broadcast  # sends the transactions
    .venv/Scripts/python scripts/deploy.py --record TOKEN_TX REGISTRY_TX MARKET_TX SETMARKET_TX
                                                        # checks and records an existing deployment
                                                        # (for example one made in Remix); needs no key

Reads DEPLOYER_PRIVATE_KEY and RPC_URL from .env. The key is never printed. The script runs only on
Sepolia (chain id 11155111) and refuses to overwrite an existing deployment file.

Since Glamsterdam (EIP-8037), deployed code costs 1,530 gas per byte of state gas, so the registry
deployment needs more than 2^24 gas in total. That is valid: the 2^24 cap (EIP-7825) applies only to
execution gas.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from eth_account import Account
from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
SEPOLIA = 11155111
DEPLOYMENT_FILE = ROOT / "deployments" / "sepolia.json"
FEE_BPS = 50  # 0.5% platform fee
GRACE_PERIOD = 86400  # one day before a late invoice can default
SET_MARKET_GAS = 150_000  # measured 129,726 on Sepolia (the new storage slot is state gas)
NAMES = ("TestSGD", "InvoiceRegistry", "InvoiceMarket")


def fail(message: str) -> None:
    sys.exit(f"error: {message}")


def artifact(name: str) -> dict:
    built = json.loads((ROOT / "build" / "artifacts" / f"{name}.json").read_text())
    committed = json.loads((ROOT / "app" / "static" / "abi" / f"{name}.json").read_text())
    if built["abi"] != committed:
        fail(f"build/artifacts/{name}.json does not match app/static/abi. Run `pnpm run build:abi` and commit.")
    return built


def load_deployer() -> Account:
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", ".env"], cwd=ROOT, capture_output=True)
    if tracked.returncode == 0:
        fail(".env is tracked by git. Remove it from the index before putting a key in it.")
    key = os.environ.get("DEPLOYER_PRIVATE_KEY", "").strip()
    if not key:
        fail("DEPLOYER_PRIVATE_KEY is empty in .env.")
    try:
        return Account.from_key(key)
    except Exception:  # never echo the key, even in an error
        fail("DEPLOYER_PRIVATE_KEY is not a valid private key.")


def retry(read, attempts: int = 10, delay: float = 3.0):
    """Public RPC endpoints balance requests across nodes, and a node can lag the one that mined a block.
    Retry reads that fail until a node has caught up."""
    for attempt in range(attempts):
        try:
            return read()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def verify_and_record(w3: Web3, arts: dict, receipts: dict) -> None:
    """Checks links and roles at the block of the setMarket transaction, then writes the deployment file."""
    for name in (*NAMES, "setMarket"):
        if receipts[name]["status"] != 1:
            fail(f"the {name} transaction reverted.")
    addresses = {name: receipts[name]["contractAddress"] for name in NAMES}
    if None in addresses.values():
        fail("one of the first three transactions is not a contract deployment. Check the order of the hashes.")
    registry = w3.eth.contract(address=addresses["InvoiceRegistry"], abi=arts["InvoiceRegistry"]["abi"])
    market = w3.eth.contract(address=addresses["InvoiceMarket"], abi=arts["InvoiceMarket"]["abi"])
    if receipts["setMarket"]["to"] != registry.address:
        fail("the setMarket transaction was not sent to this registry.")
    deployer = receipts["InvoiceRegistry"]["from"]
    block = receipts["setMarket"]["blockNumber"]  # pin reads to this block, not to "latest"

    def at(fn):
        return retry(lambda: fn.call(block_identifier=block))

    checks = {
        "registry.market() is the market": at(registry.functions.market()) == market.address,
        "market.registry() is the registry": at(market.functions.registry()) == registry.address,
        "market.token() is TestSGD": at(market.functions.token()) == addresses["TestSGD"],
        "deployer has VERIFIER_ROLE": at(registry.functions.hasRole(at(registry.functions.VERIFIER_ROLE()), deployer)),
        "deployer is market admin": at(market.functions.hasRole(at(market.functions.DEFAULT_ADMIN_ROLE()), deployer)),
    }
    for label, ok in checks.items():
        print(f"check         {label:36} {'ok' if ok else 'FAILED'}")
    if not all(checks.values()):
        fail("a post-deployment check failed. Do not use this deployment.")

    DEPLOYMENT_FILE.parent.mkdir(exist_ok=True)
    DEPLOYMENT_FILE.write_text(json.dumps({
        "chainId": SEPOLIA,
        "startBlock": receipts["InvoiceRegistry"]["blockNumber"],
        "contracts": addresses,
        "deployer": deployer,
        "treasury": at(market.functions.treasury()),
        "feeBps": at(market.functions.feeBps()),
        "gracePeriod": at(market.functions.gracePeriod()),
        "transactions": {name: receipts[name]["transactionHash"].to_0x_hex() for name in (*NAMES, "setMarket")},
        "gasUsed": {name: receipts[name]["gasUsed"] for name in (*NAMES, "setMarket")},
        "recordedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, indent=2) + "\n")
    print(f"wrote         {DEPLOYMENT_FILE.relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--broadcast", action="store_true", help="send the transactions (default: dry run)")
    parser.add_argument("--record", nargs=4, metavar=("TOKEN_TX", "REGISTRY_TX", "MARKET_TX", "SETMARKET_TX"),
                        help="check and record an existing deployment from its transaction hashes")
    parser.add_argument("--max-fee-gwei", type=float, default=50.0, help="refuse to send above this max fee")
    parser.add_argument("--treasury", help="wallet that receives platform fees (default: the deployer)")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    rpc_url = os.environ.get("RPC_URL", "https://ethereum-sepolia-rpc.publicnode.com")
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 60}))
    chain_id = w3.eth.chain_id
    if chain_id != SEPOLIA:
        fail(f"RPC_URL points at chain {chain_id}. This script deploys to Sepolia ({SEPOLIA}) only.")
    if DEPLOYMENT_FILE.exists():
        fail(f"{DEPLOYMENT_FILE.relative_to(ROOT)} exists. Move it away first if you really want a new deployment.")
    arts = {name: artifact(name) for name in NAMES}

    if args.record:
        receipts = {name: retry(lambda h=h: w3.eth.get_transaction_receipt(h))
                    for name, h in zip((*NAMES, "setMarket"), args.record, strict=True)}
        verify_and_record(w3, arts, receipts)
        return

    deployer = load_deployer()
    treasury = Web3.to_checksum_address(args.treasury or deployer.address)

    def contract(art, address=None):
        return w3.eth.contract(address=address, abi=art["abi"], bytecode=None if address else art["bytecode"])

    # ---------------------------------------------------------------- dry run: gas, fees, balance
    placeholder = deployer.address  # any non-zero address works for the market constructor estimate
    estimates = {
        "TestSGD": contract(arts["TestSGD"]).constructor().estimate_gas({"from": deployer.address}),
        "InvoiceRegistry": contract(arts["InvoiceRegistry"]).constructor().estimate_gas({"from": deployer.address}),
        "InvoiceMarket": contract(arts["InvoiceMarket"]).constructor(
            placeholder, placeholder, treasury, FEE_BPS, GRACE_PERIOD).estimate_gas({"from": deployer.address}),
        "setMarket": SET_MARKET_GAS,
    }
    total_gas = sum(estimates.values())
    base_fee = w3.eth.get_block("latest")["baseFeePerGas"]
    tip = w3.eth.max_priority_fee
    max_fee = 2 * base_fee + tip
    balance = w3.eth.get_balance(deployer.address)
    worst_case = int(total_gas * 1.2) * max_fee

    print(f"network       Sepolia ({chain_id}) via {rpc_url}")
    print(f"deployer      {deployer.address}")
    print(f"treasury      {treasury}")
    for name, gas in estimates.items():
        print(f"gas           {name:16} {gas:>10,}")
    print(f"gas total     {total_gas:>27,}")
    print(f"fees          base {base_fee / 1e9:.4f} gwei, tip {tip / 1e9:.4f} gwei, max {max_fee / 1e9:.4f} gwei")
    print(f"cost          up to {Web3.from_wei(worst_case, 'ether'):.6f} ETH (gas +20%, max fee)")
    print(f"balance       {Web3.from_wei(balance, 'ether'):.6f} ETH")
    if max_fee > Web3.to_wei(args.max_fee_gwei, "gwei"):
        fail(f"max fee {max_fee / 1e9:.2f} gwei is above --max-fee-gwei {args.max_fee_gwei}. Try again later.")
    if balance < worst_case:
        fail("the deployer balance is too low for the worst-case cost. Top it up with Sepolia ETH.")
    if not args.broadcast:
        print("dry run only. Re-run with --broadcast to deploy.")
        return

    # ---------------------------------------------------------------- broadcast
    def send(label: str, tx_builder) -> dict:
        tx = tx_builder.build_transaction({
            "from": deployer.address,
            "nonce": w3.eth.get_transaction_count(deployer.address, "pending"),
            "chainId": SEPOLIA,
            "maxFeePerGas": max_fee,
            "maxPriorityFeePerGas": tip,
        })
        tx["gas"] = int(tx["gas"] * 1.2)
        tx_hash = w3.eth.send_raw_transaction(deployer.sign_transaction(tx).raw_transaction)
        print(f"sent          {label:16} {tx_hash.to_0x_hex()}")
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=600)
        if receipt["status"] != 1:
            fail(f"{label} reverted in {tx_hash.to_0x_hex()}")
        print(f"mined         {label:16} block {receipt['blockNumber']}, gas {receipt['gasUsed']:,}")
        return receipt

    receipts = {"TestSGD": send("TestSGD", contract(arts["TestSGD"]).constructor())}
    receipts["InvoiceRegistry"] = send("InvoiceRegistry", contract(arts["InvoiceRegistry"]).constructor())
    receipts["InvoiceMarket"] = send("InvoiceMarket", contract(arts["InvoiceMarket"]).constructor(
        receipts["InvoiceRegistry"]["contractAddress"], receipts["TestSGD"]["contractAddress"], treasury, FEE_BPS,
        GRACE_PERIOD))
    registry = contract(arts["InvoiceRegistry"], receipts["InvoiceRegistry"]["contractAddress"])
    market_address = receipts["InvoiceMarket"]["contractAddress"]
    receipts["setMarket"] = send("setMarket", registry.functions.setMarket(market_address))
    verify_and_record(w3, arts, receipts)


if __name__ == "__main__":
    main()
