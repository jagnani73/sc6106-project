"""Seeds a demo data set on a local test chain (ganache) through a running debug server, for screenshots and
demos. It refuses any chain other than a local one (1337 or 31337).

The script signs in each account with the server's sign-in message. The node's eth_sign signs it, with the same
message prefix as personal_sign (as app/static/js/dev-wallet.js does). Transactions go from the node's unlocked
accounts, and each one is reported to POST /api/tx, as the pages do.

Result:
- The verifier (#0) registers Acme Components (#1, supplier), Global Retail (#2, buyer), Lion City Capital (#3,
  financier) and Harbour Finance (#4, financier) on-chain. Orchard Trading (#5) stays a pending application.
- #2, #3 and #4 use the tSGD faucet.
- Acme invoices Global Retail. One invoice stays in each state: draft, pending, confirmed, listed, funded (by
  Lion City Capital) and repaid. One re-upload of a live invoice number is blocked as a duplicate.
- Between steps, chain time moves forward (20 hours in total), so the platform figures show real durations.
  --no-time-advance turns this off.

Run it once on a fresh chain and database (see "UI testing without MetaMask" in AGENTS.md). A second run
skips the company steps that are done, and adds no invoices when any exist.

Usage: .venv/Scripts/python scripts/seed_local.py [--app http://127.0.0.1:5055] [--rpc http://127.0.0.1:8546]
           [--no-time-advance]
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import requests
from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
ABI_DIR = ROOT / "app" / "static" / "abi"
LOCAL_CHAIN_IDS = {1337, 31337}
SGT = timezone(timedelta(hours=8))

# Account index, registered name, UEN, contact email, financier. Account #0 is the verifier.
COMPANIES = [
    (1, "Acme Components Pte Ltd", "201912345A", "accounts@acme-components.example", False),
    (2, "Global Retail Pte Ltd", "198700001K", "payables@global-retail.example", False),
    (3, "Lion City Capital Pte Ltd", "200500077M", "deals@lion-city-capital.example", True),
    (4, "Harbour Finance Pte Ltd", "201601234D", "funding@harbour-finance.example", True),
    (5, "Orchard Trading Pte Ltd", "201812345C", "admin@orchard-trading.example", False),
]
NOT_REGISTERED = {5}  # stays a pending application, so the verifier page has one to review
FAUCET_ACCOUNTS = (2, 3, 4)
SUPPLIER, BUYER, FINANCIER = 1, 2, 3


@dataclass
class Spec:
    number: str
    item: str
    quantity: int
    unit_price: str
    po: str
    issued_days_ago: int  # before today (Singapore time)
    due_in_days: int  # after the chain's current time
    ask: str | None = None  # ask price for a listing

    @property
    def face_value(self) -> Decimal:
        return self.quantity * Decimal(self.unit_price)

    @property
    def description(self) -> str:
        return f"{self.item}, {self.quantity:,} units, {self.po}"


INVOICES = {
    "repaid": Spec("INV-2026-101", "M8 stainless steel mounting brackets", 4000, "3.20", "PO GR-4471", 9, 45, "12544.00"),
    "funded": Spec("INV-2026-102", "Injection-moulded ABS housings", 5000, "4.93", "PO GR-4502", 6, 75, "24035.00"),
    "listed": Spec("INV-2026-103", "Wiring harness assemblies", 400, "21.05", "PO GR-4519", 4, 60, "8250.00"),
    "confirmed": Spec("INV-2026-104", "Steel control panel enclosures", 350, "43.93", "PO GR-4533", 3, 88),
    "pending": Spec("INV-2026-105", "EPDM gaskets and seals", 12000, "0.52", "PO GR-4540", 2, 35),
    "draft": Spec("INV-2026-106", "Sensor mounting kits", 200, "19.90", "PO GR-4551", 1, 40),
}
# A second upload of the funded invoice, written with other separators and with a new document. The registry
# key ignores separators, so the server blocks it and counts a duplicate attempt.
DUPLICATE = Spec("INV 2026/102", "Injection-moulded ABS housings (re-issued copy)", 5000, "4.93", "PO GR-4502", 1, 75)


# ---------------------------------------------------------------- invoice documents


def _pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _width(text: str, size: float) -> float:
    """Approximate Helvetica width, enough to right-align amounts (digits are 556/1000 em)."""
    return sum(278 if ch in " ,." else 556 for ch in text) * size / 1000


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


def _day(value: date) -> str:
    return value.strftime("%d %b %Y").lstrip("0")


def invoice_pdf(spec: Spec, supplier: tuple, buyer: tuple, issued: date, due: date) -> bytes:
    """A one-page PDF invoice. Each invoice gets its own content, so each document hash is unique."""
    texts = []  # (font, size, x, y, text)

    def put(x, y, text, size=10, bold=False):
        texts.append(("F2" if bold else "F1", size, x, y, text))

    def put_right(right, y, text, size=10, bold=False):
        put(right - _width(text, size), y, text, size, bold)

    put(56, 780, "INVOICE", 22, True)
    put(56, 750, supplier[1], 12, True)
    put(56, 735, f"UEN {supplier[2]}")
    put(56, 721, supplier[3])
    put(56, 690, "Bill to", 10, True)
    put(56, 676, buyer[1])
    put(56, 662, f"UEN {buyer[2]}")
    for i, (label, value) in enumerate([("Invoice number", spec.number), ("Issue date", _day(issued)),
                                         ("Due date", _day(due)), ("Purchase order", spec.po)]):
        put(330, 690 - 14 * i, label, 10, True)
        put(430, 690 - 14 * i, value)
    put(56, 600, "Description", 10, True)
    put_right(330, 600, "Quantity", 10, True)
    put_right(440, 600, "Unit price (SGD)", 10, True)
    put_right(539, 600, "Amount (SGD)", 10, True)
    put(56, 576, spec.item)
    put_right(330, 576, f"{spec.quantity:,}")
    put_right(440, 576, _money(Decimal(spec.unit_price)))
    put_right(539, 576, _money(spec.face_value))
    put(56, 532, "Amount due (SGD)", 11, True)
    put_right(539, 532, _money(spec.face_value), 11, True)
    put(56, 496, f"Payment terms: {(due - issued).days} days from the issue date.")
    put(56, 482, "Pay the holder of this invoice's token on InvoiceChain by the due date.")
    put(56, 60, "Demo document for a local test chain, generated by scripts/seed_local.py. Not a real invoice.", 8)

    ops = ["0.6 w 56 615 m 539 615 l S", "56 590 m 539 590 l S", "56 552 m 539 552 l S"]
    ops += [f"BT /{font} {size} Tf {x:.2f} {y} Td ({_pdf_text(text)}) Tj ET" for font, size, x, y, text in texts]
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
         b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        f"<< /Title ({_pdf_text(spec.number)}) /Producer (scripts/seed_local.py) >>".encode("latin-1"),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, len(objects), xref)
    return bytes(out)


# ---------------------------------------------------------------- seeding


class Seeder:
    def __init__(self, app_url: str, rpc_url: str, advance_time: bool):
        self.app = app_url.rstrip("/")
        self.w3 = Web3(Web3.HTTPProvider(rpc_url))
        self.advance_time = advance_time
        self.advanced_hours = 0
        self.http: dict[int, requests.Session] = {}

        chain_id = self.w3.eth.chain_id
        if chain_id not in LOCAL_CHAIN_IDS:
            sys.exit(f"Chain {chain_id} is not a local test chain. This script seeds local chains only.")
        config = self._get(requests, "/api/config")
        if config.get("chainId") != chain_id:
            sys.exit(f"The app runs on chain {config.get('chainId')}, but {rpc_url} is chain {chain_id}.")
        if not config.get("configured"):
            sys.exit("The app has no deployment. Run scripts/deploy_local.py and restart the server with DEPLOYMENT_FILE.")
        self.accounts = self.w3.eth.accounts
        if len(self.accounts) < 6:
            sys.exit("The node needs at least 6 unlocked accounts.")

        def contract(name):
            address = Web3.to_checksum_address(config["contracts"][name])
            if not self.w3.eth.get_code(address):
                sys.exit(f"No {name} contract at {address} on {rpc_url}. Is the app on the same node?")
            return self.w3.eth.contract(address=address, abi=json.loads((ABI_DIR / f"{name}.json").read_text()))

        self.registry = contract("InvoiceRegistry")
        self.market = contract("InvoiceMarket")
        self.token = contract("TestSGD")

    # -------------------------------------------------------- helpers

    def _get(self, client, path: str):
        response = client.get(f"{self.app}{path}", timeout=30)
        if response.status_code != 200:
            sys.exit(f"GET {path} failed ({response.status_code}): {response.text[:300]}")
        return response.json()

    def api(self, index: int, method: str, path: str, expect=(200, 201), **kwargs):
        response = self.http[index].request(method, f"{self.app}{path}", timeout=30, **kwargs)
        if response.status_code not in expect:
            sys.exit(f"{method} {path} as #{index} failed ({response.status_code}): {response.text[:300]}")
        return response.json()

    def rpc(self, method: str, params: list):
        response = self.w3.provider.make_request(method, params)
        if response.get("error"):
            sys.exit(f"{method} failed: {response['error']}")
        return response["result"]

    def chain_now(self) -> int:
        return self.w3.eth.get_block("latest")["timestamp"]

    def advance(self, hours: int) -> None:
        """Moves chain time forward and mines a block, so the next transaction happens `hours` later."""
        if not self.advance_time:
            return
        self.rpc("evm_increaseTime", [hours * 3600])
        self.rpc("evm_mine", [])
        self.advanced_hours += hours

    def sign_in(self, index: int) -> dict:
        """Signs in account `index` in its own HTTP session. Returns GET /api/me's view of the wallet."""
        session = requests.Session()
        address = self.accounts[index]
        response = session.post(f"{self.app}/api/auth/nonce", json={"address": address}, timeout=30)
        if response.status_code != 200:
            sys.exit(f"Sign-in message for #{index} failed: {response.text[:300]}")
        message = response.json()["message"]
        signature = self.rpc("eth_sign", [address, "0x" + message.encode("utf-8").hex()])
        response = session.post(f"{self.app}/api/auth/verify", json={"signature": signature}, timeout=30)
        if response.status_code != 200:
            sys.exit(f"Sign-in for #{index} failed: {response.text[:300]}")
        self.http[index] = session
        return response.json()

    def send(self, index: int, call, label: str):
        """Sends a transaction from account `index`, waits for it, and reports it to the server."""
        tx_hash = call.transact({"from": self.accounts[index]})
        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
        if receipt["status"] != 1:
            sys.exit(f"{label} reverted: {tx_hash.to_0x_hex()}")
        self.report(index, receipt["transactionHash"].to_0x_hex())
        return receipt

    def report(self, index: int, tx_hash: str) -> None:
        for _ in range(6):
            response = self.http[index].post(f"{self.app}/api/tx", json={"txHash": tx_hash}, timeout=30)
            if response.status_code == 200:
                if response.json().get("failed"):
                    sys.exit(f"The server could not apply the events of {tx_hash}: {response.text[:300]}")
                return
            if response.status_code not in (202, 429) and response.status_code < 500:
                sys.exit(f"POST /api/tx for {tx_hash} failed ({response.status_code}): {response.text[:300]}")
            time.sleep(2)
        sys.exit(f"The server did not index {tx_hash}.")

    # -------------------------------------------------------- companies

    def seed_companies(self) -> None:
        admin = self.sign_in(0)
        if not admin["isAdmin"]:
            sys.exit(f"Account #0 ({self.accounts[0]}) is not in the server's ADMIN_WALLETS.")
        verifier_role = self.registry.functions.VERIFIER_ROLE().call()
        if not self.registry.functions.hasRole(verifier_role, self.accounts[0]).call():
            sys.exit("Account #0 does not hold VERIFIER_ROLE in the registry.")

        for index, name, uen, email, financier in COMPANIES:
            company = self.sign_in(index)["company"]
            if company is None or company["status"] == "rejected":
                body = {"name": name, "uen": uen, "email": email, "financier": financier}
                self.api(index, "POST", "/api/companies", json=body)
                print(f"#{index} {name} applied.")
            if index in NOT_REGISTERED:
                continue
            wallet = self.accounts[index]
            uen_hash = Web3.keccak(text=uen)
            # walletOfUen, not getCompany: on ganache 7.9 every function that returns a string fails with
            # "invalid opcode" (solc 0.8.28 targets Cancun by default; ganache stops at Shanghai).
            if int(self.registry.functions.walletOfUen(uen_hash).call(), 16) == 0:
                self.send(0, self.registry.functions.registerCompany(wallet, uen_hash, name, financier),
                          f"registerCompany {name}")
                print(f"#0 registered {name} on-chain{' as a financier' if financier else ''}.")

        for index in FAUCET_ACCOUNTS:
            if self.token.functions.lastFaucetAt(self.accounts[index]).call() == 0:
                self.send(index, self.token.functions.faucet(), "faucet")
                print(f"#{index} received tSGD from the faucet.")

    # -------------------------------------------------------- invoices

    def upload(self, spec: Spec, expect=(200, 201)):
        """Saves a draft through the API. Returns the response (the draft and the createInvoice arguments)."""
        today = datetime.now(SGT).date()
        issued = today - timedelta(days=spec.issued_days_ago)
        due = datetime.fromtimestamp(self.chain_now(), SGT).date() + timedelta(days=spec.due_in_days)
        supplier = next(c for c in COMPANIES if c[0] == SUPPLIER)
        buyer = next(c for c in COMPANIES if c[0] == BUYER)
        document = invoice_pdf(spec, supplier, buyer, issued, due)
        form = {
            "buyer": self.accounts[BUYER],
            "invoiceNumber": spec.number,
            "faceValue": str(spec.face_value),
            "issueDate": issued.isoformat(),
            "dueDate": due.isoformat(),
            "description": spec.description,
        }
        filename = spec.number.replace(" ", "-").replace("/", "-") + ".pdf"
        files = {"document": (filename, document, "application/pdf")}
        return self.api(SUPPLIER, "POST", "/api/invoices", expect=expect, data=form, files=files)

    def register(self, spec: Spec) -> int:
        """Uploads the invoice and registers it on-chain. Returns its token id."""
        draft = self.upload(spec)
        args = draft["createArgs"]
        call = self.registry.functions.createInvoice(
            Web3.to_checksum_address(args["buyer"]), args["invoiceNumberHash"], int(args["faceValueWei"]),
            args["dueDate"], args["docHash"])
        self.send(SUPPLIER, call, f"createInvoice {spec.number}")
        token_id = self.registry.functions.tokenIdOfKey(draft["invoice"]["invoiceKey"]).call()
        print(f"Acme registered {spec.number} as invoice #{token_id}.")
        return token_id

    def confirm(self, token_id: int) -> None:
        self.send(BUYER, self.registry.functions.confirmInvoice(token_id), f"confirmInvoice #{token_id}")
        print(f"Global Retail confirmed invoice #{token_id}.")

    def list_invoice(self, token_id: int, spec: Spec) -> None:
        ask_wei = int(Decimal(spec.ask) * 100) * 10**16
        self.send(SUPPLIER, self.market.functions.listInvoice(token_id, ask_wei), f"listInvoice #{token_id}")
        print(f"Acme listed invoice #{token_id} at {_money(Decimal(spec.ask))} tSGD.")

    def pay(self, index: int, amount_wei: int, call, label: str) -> None:
        """Approves the market for `amount_wei` tSGD, then sends the payment, as App.sendPayment does."""
        self.send(index, self.token.functions.approve(self.market.address, amount_wei), f"approve for {label}")
        self.send(index, call, label)

    def fund(self, token_id: int, spec: Spec) -> None:
        ask_wei = int(Decimal(spec.ask) * 100) * 10**16
        self.pay(FINANCIER, ask_wei, self.market.functions.fundInvoice(token_id, ask_wei), f"fundInvoice #{token_id}")
        print(f"Lion City Capital funded invoice #{token_id}.")

    def repay(self, token_id: int, spec: Spec) -> None:
        face_wei = int(spec.face_value * 100) * 10**16
        self.pay(BUYER, face_wei, self.market.functions.repayInvoice(token_id), f"repayInvoice #{token_id}")
        print(f"Global Retail repaid invoice #{token_id}.")

    def seed_invoices(self) -> bool:
        if self.registry.functions.nextTokenId().call() > 1 or self.api(SUPPLIER, "GET", "/api/invoices?view=supplier"):
            print("Invoices already exist, so no invoices are added. Use a fresh chain and database for a full run.")
            return False
        s = INVOICES
        self.advance(1)
        repaid, funded = self.register(s["repaid"]), self.register(s["funded"])
        self.advance(5)
        self.confirm(repaid)
        self.confirm(funded)
        self.advance(1)
        self.list_invoice(repaid, s["repaid"])
        self.list_invoice(funded, s["funded"])
        self.advance(3)
        self.fund(repaid, s["repaid"])
        self.fund(funded, s["funded"])
        self.advance(2)
        listed, confirmed = self.register(s["listed"]), self.register(s["confirmed"])
        self.advance(3)
        self.confirm(listed)
        self.confirm(confirmed)
        self.advance(1)
        self.list_invoice(listed, s["listed"])
        self.register(s["pending"])
        self.advance(4)
        self.repay(repaid, s["repaid"])

        self.upload(s["draft"])
        print(f"Acme saved {s['draft'].number} as a draft.")
        blocked = self.upload(DUPLICATE, expect=(409,))
        print(f"The server blocked a re-upload as {DUPLICATE.number}: {blocked['error']}")
        return True

    # -------------------------------------------------------- summary

    def summary(self) -> None:
        print("\nCompanies")
        wallets = [a.lower() for a in self.accounts]
        for c in sorted(self.api(0, "GET", "/api/companies"), key=lambda c: wallets.index(c["wallet"])):
            role = "financier" if c["financier"] else "company"
            print(f"  #{wallets.index(c['wallet'])} {c['name']:<28} UEN {c['uen'] or '-':<11} {role:<10} {c['status']}")
        print("\nInvoices")
        for inv in sorted(self.api(0, "GET", "/api/invoices?view=all"), key=lambda i: (i["tokenId"] or 10**9, i["id"])):
            token = f"#{inv['tokenId']}" if inv["tokenId"] else "draft"
            ask = f"  ask {Decimal(inv['askPrice']):,.2f}" if inv["askPrice"] else ""
            print(f"  {token:<6} {inv['invoiceNumber']:<13} {Decimal(inv['faceValue']):>10,.2f} tSGD  "
                  f"due {inv['dueAt'][:10]}  {inv['status']:<9}{ask}")
        stats = self._get(requests, "/api/stats")
        print("\nHome page figures")
        for key in ("invoicesRegistered", "financedCount", "financedVolume", "avgDiscountPct", "avgYieldApr",
                    "avgDaysPaidEarly", "avgHoursListedToFunded", "avgHoursToConfirm", "repaymentRatePct",
                    "duplicateAttemptsBlocked", "verifiedCompanies", "failedEvents"):
            print(f"  {key:<26} {stats[key]}")
        if self.advanced_hours:
            print(f"\nChain time moved forward by {self.advanced_hours} hours.")
        print(f"Chain time is now {datetime.fromtimestamp(self.chain_now(), SGT):%Y-%m-%d %H:%M} SGT.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--app", default="http://127.0.0.1:5055", help="URL of the running debug server")
    parser.add_argument("--rpc", default="http://127.0.0.1:8546", help="JSON-RPC URL of the local chain")
    parser.add_argument("--no-time-advance", action="store_true", help="do not move chain time forward")
    args = parser.parse_args()

    seeder = Seeder(args.app, args.rpc, advance_time=not args.no_time_advance)
    seeder.seed_companies()
    seeder.seed_invoices()
    seeder.summary()


if __name__ == "__main__":
    main()
