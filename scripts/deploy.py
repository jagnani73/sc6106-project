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

--broadcast signs each transaction and records it (hash, nonce and signed bytes) in
deployments/sepolia.progress.json before it sends it. If a run stops part-way, run the same command again:
it waits for the recorded transactions, sends a recorded one again only as the same signed bytes (same
nonce), and signs only the remaining steps. So no step can be deployed twice. A step that reverted stays on
record under another name, so its nonce still counts, and the next run signs that step again. The file is
deleted once the deployment file is written. It holds no key.

Both --broadcast and --record check that each creation transaction's input starts with the bytecode in
build/artifacts. The trailing compiler metadata (file names, settings and a source hash) is left out, so a
Remix compile of the same source and settings passes. A deployment built from other source (for example an
older Remix compile) fails: the server would otherwise drop events whose signatures changed without any
error.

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
from web3.exceptions import TransactionNotFound, Web3Exception

ROOT = Path(__file__).resolve().parent.parent
SEPOLIA = 11155111
DEPLOYMENT_FILE = ROOT / "deployments" / "sepolia.json"
PROGRESS_FILE = ROOT / "deployments" / "sepolia.progress.json"
FEE_BPS = 50  # 0.5% platform fee
GRACE_PERIOD = 86400  # one day before a late invoice can default
SET_MARKET_GAS = 150_000  # measured 129,726 on Sepolia (the new storage slot is state gas)
NAMES = ("TestSGD", "InvoiceRegistry", "InvoiceMarket")
STEPS = (*NAMES, "setMarket")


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


def same_code(deployed: bytes, built: bytes) -> bool:
    """True if a creation transaction's input holds the built creation code, ignoring the compiler metadata.

    solc ends the code with CBOR metadata whose length is in the last two bytes. It hashes the source file
    names and settings, so the same source compiled in Remix can differ there only. The constructor
    arguments follow the code, so only the start of the input is compared."""
    meta = int.from_bytes(built[-2:], "big") + 2
    if meta > len(built):
        return deployed.startswith(built)
    code = built[:-meta]
    return deployed.startswith(code) and deployed[len(code) + meta - 2:len(code) + meta] == built[-2:]


def creation_code_matches(w3: Web3, arts: dict, receipts: dict) -> dict[str, bool]:
    """For each contract: does its creation transaction hold the build/artifacts bytecode (see same_code)?"""
    result = {}
    for name in NAMES:
        tx = retry(lambda n=name: w3.eth.get_transaction(receipts[n]["transactionHash"]))
        result[name] = same_code(bytes(tx["input"]), bytes.fromhex(arts[name]["bytecode"].removeprefix("0x")))
    return result


def progress_identity(chain_id: int, deployer: str, treasury: str, arts: dict) -> dict:
    """What a progress file must match before a run may resume from it."""
    return {
        "chainId": chain_id, "deployer": deployer, "treasury": treasury, "feeBps": FEE_BPS,
        "gracePeriod": GRACE_PERIOD,
        "bytecodeHashes": {name: Web3.keccak(hexstr=arts[name]["bytecode"]).to_0x_hex() for name in NAMES},
    }


def load_progress(path: Path, identity: dict) -> dict[str, dict]:
    """Signed transactions ({"hash", "nonce", "raw"}), by step, of an earlier --broadcast run that stopped
    part-way. Empty if none. Refuses a file written for another chain, deployer, treasury, setting or build."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    for key, value in identity.items():
        if data.get(key) != value:
            fail(f"{path.name} was written for another {key}. Delete it to start a new deployment.")
    transactions = {step: tx for step, tx in data.get("transactions", {}).items() if step in STEPS}
    if any(not isinstance(tx, dict) or {"hash", "nonce", "raw"} - tx.keys() for tx in transactions.values()):
        fail(f"{path.name} is incomplete. Check each recorded hash on Etherscan before you delete the file.")
    return transactions


def save_progress(path: Path, identity: dict, transactions: dict[str, dict]) -> None:
    """Writes a temporary file and renames it, so a crash mid-write cannot leave a broken progress file."""
    path.parent.mkdir(exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({**identity, "transactions": transactions}, indent=2) + "\n")
    os.replace(temporary, path)


def next_nonce(pending_count: int, transactions: dict[str, dict]) -> int:
    """The nonce for a new step: after every recorded step, even if a lagging node does not count them yet."""
    return max([pending_count, *(tx["nonce"] + 1 for tx in transactions.values())])


def run_steps(steps, transactions: dict[str, dict], sign, broadcast, wait, save) -> dict:
    """Runs the deployment steps in order and returns their receipts by step.

    steps: (label, build) pairs. build(receipts) returns the transaction builder, so a step can use the
    addresses of the steps before it. transactions: step -> signed transaction, recorded by an earlier run.
    sign(label, builder) returns a new signed transaction, broadcast(label, tx) sends it, save(transactions)
    records them, and wait(label, tx) returns the receipt (sending the recorded bytes again if no node knows
    the transaction). A transaction is saved before it is sent, and a recorded step is never signed again,
    so at most one transaction per step can be mined."""
    receipts = {}
    for label, build in steps:
        if label in transactions:
            print(f"resume        {label:16} {transactions[label]['hash']}")
        else:
            transactions[label] = sign(label, build(receipts))
            save(transactions)
            broadcast(label, transactions[label])
        receipt = wait(label, transactions[label])
        if receipt["status"] != 1:
            # Keep the reverted transaction on record under another key: its nonce is used, so next_nonce
            # still counts it, but the next run signs this step afresh and keeps the steps before it.
            reverted = transactions.pop(label)
            transactions[f"{label} reverted {reverted['hash']}"] = reverted
            save(transactions)
            fail(f"{label} reverted in {reverted['hash']}. Find the cause on Etherscan, then run the same command "
                 f"again: it keeps the mined steps and signs only {label} and the steps after it.")
        print(f"mined         {label:16} block {receipt['blockNumber']}, gas {receipt['gasUsed']:,}")
        receipts[label] = receipt
    return receipts


def verify_and_record(w3: Web3, arts: dict, receipts: dict) -> None:
    """Checks the creation code, then links and roles at the block of the setMarket transaction, then writes
    the deployment file."""
    for name in STEPS:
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
        **{f"{name} creation code is build/artifacts": ok
           for name, ok in creation_code_matches(w3, arts, receipts).items()},
        "registry.market() is the market": at(registry.functions.market()) == market.address,
        "market.registry() is the registry": at(market.functions.registry()) == registry.address,
        "market.token() is TestSGD": at(market.functions.token()) == addresses["TestSGD"],
        "deployer has VERIFIER_ROLE": at(registry.functions.hasRole(at(registry.functions.VERIFIER_ROLE()), deployer)),
        "deployer is market admin": at(market.functions.hasRole(at(market.functions.DEFAULT_ADMIN_ROLE()), deployer)),
        "deployer has PAUSER_ROLE": at(market.functions.hasRole(at(market.functions.PAUSER_ROLE()), deployer)),
    }
    for label, ok in checks.items():
        print(f"check         {label:46} {'ok' if ok else 'FAILED'}")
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
        "transactions": {name: receipts[name]["transactionHash"].to_0x_hex() for name in STEPS},
        "gasUsed": {name: receipts[name]["gasUsed"] for name in STEPS},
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
    # RPC_URL may list fallback nodes for the app; the deployment signs and sends through the first one only.
    rpc_url = os.environ.get("RPC_URL", "https://ethereum-sepolia-rpc.publicnode.com").split(",")[0].strip()
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 60}))
    chain_id = w3.eth.chain_id
    if chain_id != SEPOLIA:
        fail(f"RPC_URL points at chain {chain_id}. This script deploys to Sepolia ({SEPOLIA}) only.")
    if DEPLOYMENT_FILE.exists():
        fail(f"{DEPLOYMENT_FILE.relative_to(ROOT)} exists. Move it away first if you really want a new deployment.")
    arts = {name: artifact(name) for name in NAMES}

    if args.record:
        receipts = {name: retry(lambda h=h: w3.eth.get_transaction_receipt(h))
                    for name, h in zip(STEPS, args.record, strict=True)}
        verify_and_record(w3, arts, receipts)
        return

    deployer = load_deployer()
    treasury = Web3.to_checksum_address(args.treasury or deployer.address)
    identity = progress_identity(chain_id, deployer.address, treasury, arts)
    transactions = load_progress(PROGRESS_FILE, identity)
    remaining = [step for step in STEPS if step not in transactions]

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
    total_gas = sum(estimates[step] for step in remaining)
    base_fee = w3.eth.get_block("latest")["baseFeePerGas"]
    tip = w3.eth.max_priority_fee
    max_fee = 2 * base_fee + tip
    balance = w3.eth.get_balance(deployer.address)
    worst_case = int(total_gas * 1.2) * max_fee

    print(f"network       Sepolia ({chain_id}) via {rpc_url}")
    print(f"deployer      {deployer.address}")
    print(f"treasury      {treasury}")
    for step, tx in transactions.items():
        print(f"sent before   {step:16} {tx['hash']} (from {PROGRESS_FILE.name})")
    for name in remaining:
        print(f"gas           {name:16} {estimates[name]:>10,}")
    print(f"gas total     {total_gas:>27,}")
    print(f"fees          base {base_fee / 1e9:.4f} gwei, tip {tip / 1e9:.4f} gwei, max {max_fee / 1e9:.4f} gwei")
    print(f"cost          up to {Web3.from_wei(worst_case, 'ether'):.6f} ETH (gas +20%, max fee)")
    print(f"balance       {Web3.from_wei(balance, 'ether'):.6f} ETH")
    if max_fee > Web3.to_wei(args.max_fee_gwei, "gwei"):
        fail(f"max fee {max_fee / 1e9:.2f} gwei is above --max-fee-gwei {args.max_fee_gwei}. Try again later.")
    if balance < worst_case:
        fail("the deployer balance is too low for the worst-case cost. Top it up with Sepolia ETH.")
    if not args.broadcast:
        verb = "resume" if transactions else "deploy"
        print(f"dry run only. Re-run with --broadcast to {verb}.")
        return

    # ---------------------------------------------------------------- broadcast
    def wait_for_code(address: str) -> None:
        """A lagging node that has not seen a contract's block would estimate a call to it as a call to an empty
        account (about 21,000 gas), and the real transaction would run out of gas."""
        for _ in range(30):
            if len(w3.eth.get_code(address)) > 0:
                return
            time.sleep(2)
        fail(f"the node shows no code at {address} after 60 seconds. Run the same command again later.")

    def sign(label: str, tx_builder) -> dict:
        if label == "setMarket":
            wait_for_code(tx_builder.address)
        nonce = next_nonce(w3.eth.get_transaction_count(deployer.address, "pending"), transactions)
        tx = tx_builder.build_transaction({
            "from": deployer.address,
            "nonce": nonce,
            "chainId": SEPOLIA,
            "maxFeePerGas": max_fee,
            "maxPriorityFeePerGas": tip,
        })
        tx["gas"] = int(tx["gas"] * 1.2)
        if label == "setMarket":  # never below the measured cost, whatever the node estimated
            tx["gas"] = max(tx["gas"], SET_MARKET_GAS)
        signed = deployer.sign_transaction(tx)
        return {"hash": signed.hash.to_0x_hex(), "nonce": nonce, "raw": signed.raw_transaction.to_0x_hex()}

    def broadcast(label: str, tx: dict) -> None:
        w3.eth.send_raw_transaction(tx["raw"])
        print(f"sent          {label:16} {tx['hash']} (nonce {tx['nonce']})")

    def wait(label: str, tx: dict) -> dict:
        try:  # a lagging node may not know a transaction yet, so retry before sending it again
            retry(lambda: w3.eth.get_transaction(tx["hash"]), attempts=5)
        except TransactionNotFound:
            try:  # the same signed bytes and nonce: if the first copy is mined after all, this one cannot be
                broadcast(label, tx)
            except Web3Exception as exc:  # for example "already known" or "nonce too low"
                print(f"note          {label:16} the node refused the copy: {exc}")
        return w3.eth.wait_for_transaction_receipt(tx["hash"], timeout=600)

    def address(receipts: dict, name: str) -> str:
        return receipts[name]["contractAddress"]

    steps = (
        ("TestSGD", lambda r: contract(arts["TestSGD"]).constructor()),
        ("InvoiceRegistry", lambda r: contract(arts["InvoiceRegistry"]).constructor()),
        ("InvoiceMarket", lambda r: contract(arts["InvoiceMarket"]).constructor(
            address(r, "InvoiceRegistry"), address(r, "TestSGD"), treasury, FEE_BPS, GRACE_PERIOD)),
        ("setMarket", lambda r: contract(arts["InvoiceRegistry"], address(r, "InvoiceRegistry"))
            .functions.setMarket(address(r, "InvoiceMarket"))),
    )
    receipts = run_steps(steps, transactions, sign, broadcast, wait,
                         lambda t: save_progress(PROGRESS_FILE, identity, t))
    verify_and_record(w3, arts, receipts)
    PROGRESS_FILE.unlink(missing_ok=True)
    print(f"removed       {PROGRESS_FILE.relative_to(ROOT)}")

if __name__ == "__main__":
    main()
