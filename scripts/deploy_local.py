"""Deploys a contract set to a local test chain (ganache) from its unlocked account #0, links the market, and
writes a deployment file for a debug server. It refuses any chain other than a local one (1337 or 31337).

Usage: .venv/Scripts/python scripts/deploy_local.py [--rpc http://127.0.0.1:8546] [--out deploy-local.json]
           [--grace-period SECONDS]

Run `pnpm run build:abi` first: the script reads the bytecode from build/artifacts.
"""

import argparse
import json
import sys
from pathlib import Path

from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
LOCAL_CHAIN_IDS = {1337, 31337}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--rpc", default="http://127.0.0.1:8546")
    parser.add_argument("--out", default="deploy-local.json", type=Path)
    parser.add_argument("--fee-bps", default=50, type=int)
    # 0 lets a demo mark an invoice as defaulted right after its due date.
    parser.add_argument("--grace-period", default=0, type=int)
    args = parser.parse_args()

    w3 = Web3(Web3.HTTPProvider(args.rpc))
    if w3.eth.chain_id not in LOCAL_CHAIN_IDS:
        sys.exit(f"Chain {w3.eth.chain_id} is not a local test chain. Use scripts/deploy.py for Sepolia.")
    admin = w3.eth.accounts[0]

    def deploy(name: str, *ctor_args):
        artifact = json.loads((ROOT / "build/artifacts" / f"{name}.json").read_text())
        factory = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
        receipt = w3.eth.wait_for_transaction_receipt(factory.constructor(*ctor_args).transact({"from": admin}))
        return w3.eth.contract(address=receipt.contractAddress, abi=artifact["abi"]), receipt.blockNumber

    token, _ = deploy("TestSGD")
    registry, start_block = deploy("InvoiceRegistry")
    market, _ = deploy("InvoiceMarket", registry.address, token.address, admin, args.fee_bps, args.grace_period)
    w3.eth.wait_for_transaction_receipt(registry.functions.setMarket(market.address).transact({"from": admin}))
    if registry.functions.market().call() != market.address:
        sys.exit("setMarket did not link the market.")

    deployment = {
        "chainId": w3.eth.chain_id,
        "startBlock": start_block,
        "contracts": {"TestSGD": token.address, "InvoiceRegistry": registry.address, "InvoiceMarket": market.address},
    }
    args.out.write_text(json.dumps(deployment, indent=2) + "\n")
    print(f"Wrote {args.out}. Admin (account #0): {admin}")


if __name__ == "__main__":
    main()
