from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from eth_account import Account
from web3 import Web3

from app.chain import doc_key, invoice_key
from tests.conftest import ADMIN, sign_in, tx, uen_hash, verify_company

SGT = timezone(timedelta(hours=8))
WEI = 10**18
PDF = b"%PDF-1.7\n% SC6106 test invoice\n"
STATUS = {"pending": 1, "confirmed": 2, "rejected": 3, "cancelled": 4, "listed": 5, "funded": 6, "repaid": 7}


@pytest.fixture
def parties(client, chain, new_client):
    """Supplier, buyer, financier and outsider: each a verified company with its own signed-in client.
    Only the financier has the financier role."""
    result = {}
    for role, name, uen in (
        ("supplier", "Acme Components Pte Ltd", "201912345A"),
        ("buyer", "Global Retail Pte Ltd", "198700001K"),
        ("financier", "Lion City Capital Pte Ltd", "200500077M"),
        ("outsider", "Other Trading Pte Ltd", "201500321C"),
    ):
        c = new_client()
        account = Account.create()
        verify_company(c, chain, account, name, uen, financier=role == "financier")
        result[role] = {"client": c, "wallet": account.address.lower(), "uen": uen}
    return result


def draft(parties, number="INV-2026-001", face="10000", days=30, document=PDF, mimetype="application/pdf", **extra):
    today = datetime.now(SGT).date()
    data = {
        "buyer": parties["buyer"]["wallet"],
        "invoiceNumber": number,
        "faceValue": face,
        "issueDate": today.isoformat(),
        "dueDate": (today + timedelta(days=days)).isoformat(),
        "description": "Electronic components, PO 7781",
        "document": (BytesIO(document), "invoice.pdf", mimetype),
        **extra,
    }
    return parties["supplier"]["client"].post("/api/invoices", data=data, content_type="multipart/form-data")


def mine_and_report(client, chain, *specs, contract="registry"):
    """specs: (event name, args[, contract]). Mines one transaction and reports it through the API."""
    h = tx()
    events = [chain.event(s[0], s[1], h, contract=s[2] if len(s) > 2 else contract) for s in specs]
    chain.mine(h, *events)
    response = client.post("/api/tx", json={"txHash": h})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def status_change(token_id, old, new):
    return ("InvoiceStatusChanged", {"tokenId": token_id, "from": STATUS.get(old, 0), "to": STATUS[new]})


def listed(parties, ask_tsgd, face_tsgd=10000, token_id=1):
    """The two events of a listInvoice transaction."""
    return (
        status_change(token_id, "confirmed", "listed"),
        ("InvoiceListed", {"tokenId": token_id, "supplier": parties["supplier"]["wallet"],
                           "askPrice": str(ask_tsgd * WEI), "faceValue": str(face_tsgd * WEI)}, "market"),
    )


def created_event(parties, created, token_id=1, **overrides):
    """The InvoiceCreated event that createInvoice emits for a draft's createArgs."""
    args = created["createArgs"]
    return ("InvoiceCreated", {
        "tokenId": token_id, "supplier": parties["supplier"]["wallet"], "buyer": args["buyer"].lower(),
        "faceValue": args["faceValueWei"], "dueDate": args["dueDate"],
        "invoiceKey": created["invoice"]["invoiceKey"], "docHash": args["docHash"], **overrides})


def register_on_chain(parties, chain, created, token_id=1):
    mine_and_report(parties["supplier"]["client"], chain, created_event(parties, created, token_id),
                    status_change(token_id, "none", "pending"))


# ---------------------------------------------------------------- draft creation and validation


def test_draft_returns_create_args(parties):
    response = draft(parties)
    body = response.get_json()
    assert response.status_code == 201, body
    assert body["invoice"]["status"] == "draft"
    args = body["createArgs"]
    assert args["buyer"] == Web3.to_checksum_address(parties["buyer"]["wallet"])
    assert args["faceValueWei"] == str(10000 * WEI)
    assert args["invoiceNumberHash"] == Web3.keccak(text="INV2026001").to_0x_hex()  # canonical form
    assert args["docHash"] == Web3.keccak(PDF).to_0x_hex()
    due = datetime.fromtimestamp(args["dueDate"], tz=SGT)
    assert (due.hour, due.minute) == (23, 59)


def test_invoice_number_is_normalised(parties):
    """The number is shown as typed (upper case, white space collapsed); its hash uses the canonical form."""
    body = draft(parties, number="  inv-2026   001 ").get_json()
    assert body["invoice"]["invoiceNumber"] == "INV-2026 001"
    assert body["createArgs"]["invoiceNumberHash"] == Web3.keccak(text="INV2026001").to_0x_hex()
    assert body["invoice"]["invoiceNumberHash"] == body["createArgs"]["invoiceNumberHash"]


@pytest.mark.parametrize("number", ["INV 2026 003", "inv-2026-003", "INV2026003", "INV/2026.003", "inv_2026 - 003"])
def test_separators_do_not_bypass_the_duplicate_check(parties, chain, number):
    """Spaces, dashes, slashes, dots and underscores do not change the invoice key, so the registry's duplicate
    key (and the API's pre-check) catches the same invoice written another way."""
    key = invoice_key(bytes.fromhex(uen_hash("201912345A")[2:]), bytes.fromhex(uen_hash("198700001K")[2:]),
                      bytes(Web3.keccak(text="INV2026003")))
    chain.keys[key] = 4  # "INV-2026-003" is live as token 4
    response = draft(parties, number=number)
    assert response.status_code == 409
    assert (response.get_json()["kind"], response.get_json()["existingTokenId"]) == ("invoice_number", 4)


def test_invoice_number_needs_a_letter_or_digit(parties):
    response = draft(parties, number=" - / . ")
    assert response.status_code == 400
    assert "letter or digit" in response.get_json()["error"]


def test_smallest_listable_face_value_is_accepted(parties):
    assert draft(parties, face="1.00").status_code == 201


@pytest.mark.parametrize("change, message", [
    ({"face": "0"}, "face value"),
    ({"face": "0.01"}, "from 1.00"),  # could be registered, but never listed below its face value
    ({"face": "0.99"}, "from 1.00"),
    ({"face": "1e40"}, "from 1.00"),
    ({"face": "10.001"}, "face value"),
    ({"days": -1}, "due date"),
    ({"days": 400}, "due date"),
    ({"document": b"<html>not a pdf</html>"}, "does not match"),
    ({"mimetype": "text/html"}, "PDF, PNG or JPEG"),
])
def test_draft_validation(parties, change, message):
    response = draft(parties, **change)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_document_size_limit(parties):
    response = draft(parties, document=PDF + b"0" * (2 * 1024 * 1024))
    assert response.status_code == 400


def test_buyer_must_be_verified(parties, new_client):
    unverified = new_client()
    account = Account.create()
    sign_in(unverified, account)
    response = draft(parties, buyer=account.address.lower())
    assert response.status_code == 400


def test_unverified_supplier_cannot_create(client):
    sign_in(client, Account.create())
    assert client.post("/api/invoices", data={}, content_type="multipart/form-data").status_code == 403


# ---------------------------------------------------------------- double financing


def test_duplicate_invoice_number_is_blocked_and_counted(parties, chain, client):
    key = invoice_key(bytes.fromhex(uen_hash("201912345A")[2:]), bytes.fromhex(uen_hash("198700001K")[2:]),
                      bytes(Web3.keccak(text="INV2026001")))
    chain.keys[key] = 7
    response = draft(parties)
    assert response.status_code == 409
    assert response.get_json()["existingTokenId"] == 7
    assert response.get_json()["error"] == ("This invoice number already backs invoice #7 for this buyer. "
                                            "It cannot be financed twice.")
    assert client.get("/api/stats").get_json()["duplicateAttemptsBlocked"] == 1


def test_duplicate_document_is_blocked(parties, chain):
    chain.docs[doc_key(bytes.fromhex(uen_hash("201912345A")[2:]), bytes(Web3.keccak(PDF)))] = 3
    response = draft(parties, number="INV-NEW")
    assert response.status_code == 409
    assert response.get_json()["kind"] == "document"
    assert response.get_json()["error"] == "This document already backs invoice #3. It cannot be financed twice."


def test_repeated_duplicate_uploads_count_once(parties, chain, client):
    chain.docs[doc_key(bytes.fromhex(uen_hash("201912345A")[2:]), bytes(Web3.keccak(PDF)))] = 3
    for _ in range(3):
        assert draft(parties, number="INV-NEW").status_code == 409
    assert client.get("/api/stats").get_json()["duplicateAttemptsBlocked"] == 1


def test_node_outage_during_duplicate_check_is_a_502(parties, chain):
    chain.node_down = True
    response = draft(parties)
    assert response.status_code == 502
    assert "did not respond" in response.get_json()["error"]


# ---------------------------------------------------------------- lifecycle


def test_full_lifecycle_through_events(parties, chain, client):
    created = draft(parties).get_json()
    invoice_id = created["invoice"]["id"]
    register_on_chain(parties, chain, created)

    supplier, buyer, financier = (parties[r]["client"] for r in ("supplier", "buyer", "financier"))
    inv = supplier.get(f"/api/invoices/{invoice_id}").get_json()
    assert (inv["tokenId"], inv["status"]) == (1, "pending")
    assert [i["id"] for i in buyer.get("/api/invoices?view=buyer").get_json()] == [invoice_id]

    mine_and_report(buyer, chain, status_change(1, "pending", "confirmed"))
    ask, fee = 9700 * WEI, 9700 * WEI * 50 // 10_000
    mine_and_report(supplier, chain, *listed(parties, 9700))
    market = financier.get("/api/invoices?view=market").get_json()
    assert [(i["id"], i["askPrice"], i["discountPct"]) for i in market] == [(invoice_id, "9700", 3.0)]
    assert market[0]["yieldApr"] > 30  # 3% discount over about 30 days

    mine_and_report(financier, chain, status_change(1, "listed", "funded"),
                    ("Transfer", {"from": parties["supplier"]["wallet"], "to": parties["financier"]["wallet"],
                                  "tokenId": 1}),
                    ("InvoiceFunded", {"tokenId": 1, "financier": parties["financier"]["wallet"],
                                       "supplier": parties["supplier"]["wallet"], "price": str(ask),
                                       "fee": str(fee)}, "market"))
    portfolio = financier.get("/api/invoices?view=financier").get_json()
    assert [(i["id"], i["status"], i["fee"]) for i in portfolio] == [(invoice_id, "funded", "48.5")]

    mine_and_report(buyer, chain, status_change(1, "funded", "repaid"),
                    ("InvoiceRepaid", {"tokenId": 1, "buyer": parties["buyer"]["wallet"],
                                       "holder": parties["financier"]["wallet"], "amount": str(10000 * WEI),
                                       "late": False}, "market"))

    detail = supplier.get(f"/api/invoices/{invoice_id}").get_json()
    assert detail["status"] == "repaid"
    assert detail["repaidLate"] is False
    assert [e["name"] for e in detail["events"]] == [
        "InvoiceCreated", "InvoiceStatusChanged", "InvoiceStatusChanged", "InvoiceStatusChanged", "InvoiceListed",
        "InvoiceStatusChanged", "Transfer", "InvoiceFunded", "InvoiceStatusChanged", "InvoiceRepaid",
    ]

    stats = client.get("/api/stats").get_json()
    assert stats["invoicesRegistered"] == 1
    assert stats["financedCount"] == 1
    assert stats["financedVolume"] == "9700"
    assert stats["repaidVolume"] == "10000"
    assert stats["avgDiscountPct"] == 3.0
    assert stats["repaymentRatePct"] == 100.0
    assert stats["verifiedCompanies"] == 4


@pytest.mark.parametrize("override", [
    {"invoiceKey": "0x" + "44" * 32},   # a different invoice number on-chain
    {"faceValue": str(9999 * WEI)},     # a different amount
    {"dueDate": 1_900_000_000},         # a different due date
])
def test_draft_links_only_when_every_term_matches(parties, chain, override):
    created = draft(parties).get_json()
    mine_and_report(parties["supplier"]["client"], chain, created_event(parties, created, **override))
    rows = parties["supplier"]["client"].get("/api/invoices?view=supplier").get_json()
    by_status = {r["status"]: r for r in rows}
    # The draft keeps its confidential details; the token is indexed without them.
    assert by_status["draft"]["invoiceNumber"] == "INV-2026-001"
    assert by_status["draft"]["tokenId"] is None
    assert by_status["pending"]["tokenId"] == 1
    assert by_status["pending"]["invoiceNumber"] is None


def test_draft_stores_the_registry_key(parties):
    created = draft(parties).get_json()
    expected = invoice_key(bytes.fromhex(uen_hash("201912345A")[2:]), bytes.fromhex(uen_hash("198700001K")[2:]),
                           bytes(Web3.keccak(text="INV2026001")))
    assert created["invoice"]["invoiceKey"] == "0x" + expected.hex()


def test_invoice_created_outside_the_app_is_indexed(parties, chain):
    mine_and_report(parties["supplier"]["client"], chain, ("InvoiceCreated", {
        "tokenId": 9, "supplier": parties["supplier"]["wallet"], "buyer": parties["buyer"]["wallet"],
        "faceValue": str(500 * WEI), "dueDate": 1_900_000_000, "invoiceKey": "0x" + "22" * 32,
        "docHash": "0x" + "33" * 32}))
    rows = parties["supplier"]["client"].get("/api/invoices?view=supplier").get_json()
    summary = [(r["tokenId"], r["status"], r["faceValue"], r["invoiceNumber"]) for r in rows]
    assert summary == [(9, "pending", "500", None)]


def test_out_of_order_events_rebuild_in_chain_order(parties, chain, client):
    """A confirm sent from Remix (block 110) reaches the server by log scan only after the in-app listing
    (block 120) was reported through /api/tx. The invoice must end up listed, not confirmed."""
    created = draft(parties).get_json()
    register_on_chain(parties, chain, created)  # block 100
    supplier = parties["supplier"]["client"]

    confirm_hash = tx()
    chain.logs.append(chain.event(*status_change(1, "pending", "confirmed"), confirm_hash, block=110))
    chain.head = 120
    list_hash = tx()
    list_events = []
    for spec in listed(parties, 9000):
        contract = spec[2] if len(spec) > 2 else "registry"
        list_events.append(chain.event(spec[0], spec[1], list_hash, block=120, contract=contract))
    chain.mine(list_hash, *list_events)
    supplier.post("/api/tx", json={"txHash": list_hash})
    client.post("/api/sync", json={})  # now applies the older confirm event

    inv = supplier.get(f"/api/invoices/{created['invoice']['id']}").get_json()
    assert (inv["status"], inv["askPrice"]) == ("listed", "9000")
    assert inv["confirmedAt"] is not None


def test_invoice_created_arriving_last_is_rebuilt(parties, chain, client):
    created = draft(parties).get_json()
    later = tx()
    chain.mine(later, chain.event(*status_change(1, "pending", "confirmed"), later, block=130))
    parties["buyer"]["client"].post("/api/tx", json={"txHash": later})  # no invoice row yet: nothing to update

    first = tx()
    chain.logs.append(chain.event(*created_event(parties, created), first, block=120))
    chain.logs.append(chain.event(*status_change(1, "none", "pending"), first, block=120))
    chain.head = 130
    client.post("/api/sync", json={})

    inv = parties["supplier"]["client"].get(f"/api/invoices/{created['invoice']['id']}").get_json()
    assert (inv["tokenId"], inv["status"], inv["invoiceNumber"]) == (1, "confirmed", "INV-2026-001")


def test_amounts_stay_exact_beyond_28_digits(parties, chain):
    wei = 123456789012123456789012345678  # 30 digits, possible only through Remix
    mine_and_report(parties["supplier"]["client"], chain, ("InvoiceCreated", {
        "tokenId": 7, "supplier": parties["supplier"]["wallet"], "buyer": parties["buyer"]["wallet"],
        "faceValue": str(wei), "dueDate": 1_900_000_000, "invoiceKey": "0x" + "55" * 32,
        "docHash": "0x" + "66" * 32}))
    rows = parties["supplier"]["client"].get("/api/invoices?view=supplier").get_json()
    assert rows[0]["faceValue"] == "123456789012.123456789012345678"


def test_delist_clears_ask_price(parties, chain):
    created = draft(parties).get_json()
    register_on_chain(parties, chain, created)
    supplier = parties["supplier"]["client"]
    mine_and_report(supplier, chain, status_change(1, "pending", "confirmed"))
    mine_and_report(supplier, chain, *listed(parties, 9000))
    mine_and_report(supplier, chain, status_change(1, "listed", "confirmed"),
                    ("InvoiceDelisted", {"tokenId": 1}, "market"))
    inv = supplier.get(f"/api/invoices/{created['invoice']['id']}").get_json()
    assert (inv["status"], inv["askPrice"]) == ("confirmed", None)


# ---------------------------------------------------------------- visibility


def test_only_financiers_see_a_listed_invoice(parties, chain):
    created = draft(parties).get_json()
    invoice_id = created["invoice"]["id"]
    register_on_chain(parties, chain, created)
    financier, outsider = parties["financier"]["client"], parties["outsider"]["client"]
    assert financier.get(f"/api/invoices/{invoice_id}").status_code == 404  # not listed yet

    supplier = parties["supplier"]["client"]
    mine_and_report(supplier, chain, status_change(1, "pending", "confirmed"))
    mine_and_report(supplier, chain, *listed(parties, 9000))
    assert financier.get(f"/api/invoices/{invoice_id}").status_code == 200
    document = financier.get(f"/api/invoices/{invoice_id}/document")
    assert document.status_code == 200
    assert document.data == PDF
    assert document.headers["X-Content-Type-Options"] == "nosniff"

    # A verified company without the financier role (possibly a competitor) sees neither.
    assert outsider.get(f"/api/invoices/{invoice_id}").status_code == 404
    assert outsider.get(f"/api/invoices/{invoice_id}/document").status_code == 404
    assert outsider.get("/api/invoices?view=market").status_code == 403


def test_financier_role_follows_chain_events(parties, chain):
    outsider = parties["outsider"]
    h = tx()
    chain.mine(h, chain.event("CompanyFinancierChanged", {"wallet": outsider["wallet"], "financier": True}, h))
    outsider["client"].post("/api/tx", json={"txHash": h})
    assert outsider["client"].get("/api/me").get_json()["company"]["financier"] is True
    assert outsider["client"].get("/api/invoices?view=market").status_code == 200


def test_buyer_does_not_see_drafts(parties):
    invoice_id = draft(parties).get_json()["invoice"]["id"]
    buyer = parties["buyer"]["client"]
    assert buyer.get("/api/invoices?view=buyer").get_json() == []
    assert buyer.get(f"/api/invoices/{invoice_id}").status_code == 404
    assert buyer.get(f"/api/invoices/{invoice_id}/document").status_code == 404


def test_suspended_company_keeps_its_views_but_not_the_market(parties, chain):
    h = tx()
    chain.mine(h, chain.event("CompanyStatusChanged", {"wallet": parties["buyer"]["wallet"], "active": False}, h))
    assert parties["supplier"]["client"].post("/api/tx", json={"txHash": h}).status_code == 200
    buyer = parties["buyer"]["client"]
    assert buyer.get("/api/invoices?view=buyer").status_code == 200
    assert buyer.get("/api/invoices?view=financier").status_code == 200
    assert buyer.get("/api/invoices?view=market").status_code == 403


def test_saving_the_same_invoice_again_reuses_the_draft(parties):
    """A registration that reverted leaves a draft; saving the same invoice again must not add a second one."""
    first = draft(parties)
    second = draft(parties, description="Corrected description")
    assert (first.status_code, second.status_code) == (201, 200)
    invoice_id = first.get_json()["invoice"]["id"]
    assert second.get_json()["invoice"]["id"] == invoice_id
    rows = parties["supplier"]["client"].get("/api/invoices?view=supplier").get_json()
    assert [(r["id"], r["description"]) for r in rows] == [(invoice_id, "Corrected description")]


def test_reupload_keeps_a_draft_whose_registration_may_be_in_flight(parties, chain):
    """The supplier signs createInvoice for draft 1, then saves the invoice again with another amount before
    the transaction is mined. Both drafts share the invoice key and document. Draft 1 must survive, and the
    mined token must link to it (not to the newer draft 2, and not to a bare row without its details)."""
    supplier = parties["supplier"]["client"]
    first = draft(parties).get_json()
    second = draft(parties, face="9000").get_json()
    first_id, second_id = first["invoice"]["id"], second["invoice"]["id"]
    assert first_id != second_id
    register_on_chain(parties, chain, first)  # transaction 1, with draft 1's terms

    rows = {r["id"]: r for r in supplier.get("/api/invoices?view=supplier").get_json()}
    assert set(rows) == {first_id, second_id}  # no bare row for token 1
    assert (rows[first_id]["tokenId"], rows[first_id]["invoiceNumber"], rows[first_id]["hasDocument"]) == (
        1, "INV-2026-001", True)
    assert (rows[second_id]["tokenId"], rows[second_id]["status"]) == (None, "draft")

    # Draft 2 can never be registered while token 1 holds its key, so the supplier may delete it.
    chain.keys[bytes.fromhex(first["invoice"]["invoiceKey"][2:])] = 1
    assert supplier.delete(f"/api/invoices/{second_id}").status_code == 200


def test_orphan_draft_can_be_deleted_once_another_row_holds_the_token(app, parties, chain):
    created = draft(parties).get_json()
    register_on_chain(parties, chain, created)  # token 1 is linked to this draft's row
    chain.keys[bytes.fromhex(created["invoice"]["invoiceKey"][2:])] = 1
    with app.app_context():  # an orphan left by an older version: same key, never linked
        from app.extensions import db
        from app.models import Invoice
        orphan = Invoice(supplier_wallet=parties["supplier"]["wallet"], buyer_wallet=parties["buyer"]["wallet"],
                         invoice_key=created["invoice"]["invoiceKey"], doc_hash="0x" + "77" * 32,
                         face_value=1, due_at=datetime.now(timezone.utc), status="draft")
        db.session.add(orphan)
        db.session.commit()
        orphan_id = orphan.id
    assert parties["supplier"]["client"].delete(f"/api/invoices/{orphan_id}").status_code == 200


def test_delete_refuses_a_draft_that_is_already_on_chain(parties, chain):
    created = draft(parties).get_json()
    chain.keys[bytes.fromhex(created["invoice"]["invoiceKey"][2:])] = 5  # registered, not indexed yet
    response = parties["supplier"]["client"].delete(f"/api/invoices/{created['invoice']['id']}")
    assert response.status_code == 409
    assert "already registered on-chain" in response.get_json()["error"]


def test_all_view_is_admin_only(parties, new_client):
    draft(parties)
    assert parties["supplier"]["client"].get("/api/invoices?view=all").status_code == 403
    admin = new_client()
    sign_in(admin, ADMIN)
    # The verifier needs no company of its own for the overview, but it does for the company views.
    assert len(admin.get("/api/invoices?view=all").get_json()) == 1
    assert admin.get("/api/invoices?view=supplier").status_code == 403


def test_only_supplier_deletes_only_drafts(parties, chain):
    first = draft(parties).get_json()["invoice"]["id"]
    assert parties["buyer"]["client"].delete(f"/api/invoices/{first}").status_code == 404
    assert parties["supplier"]["client"].delete(f"/api/invoices/{first}").status_code == 200

    created = draft(parties, number="INV-2").get_json()
    register_on_chain(parties, chain, created)
    assert parties["supplier"]["client"].delete(f"/api/invoices/{created['invoice']['id']}").status_code == 409


def test_token_metadata_is_public_and_minimal(parties, chain, client):
    register_on_chain(parties, chain, draft(parties).get_json())
    meta = client.get("/api/tokens/1").get_json()
    assert meta["name"] == "SC6106 Invoice #1"
    assert "INV-2026-001" not in str(meta)


# ---------------------------------------------------------------- id ranges


@pytest.mark.parametrize("method, path, status", [
    ("get", f"/api/invoices/{2**31}", 404),  # past Integer: "integer out of range" on Postgres
    ("get", f"/api/invoices/{2**70}", 404),  # past 64 bits: OverflowError on SQLite
    ("get", f"/api/invoices/{2**70}/document", 404),
    # Werkzeug checks the method before the converter, so the GET rule of the same path makes this a 405.
    ("delete", f"/api/invoices/{2**70}", 405),
    ("get", f"/api/tokens/{2**63}", 404),  # past BigInteger
    ("get", f"/invoices/{2**70}", 404),
    ("get", f"/invoices/token/{2**63}", 404),
    ("get", f"/api/invoices/{'9' * 5000}", 404),  # past Python's int-from-text digit limit
])
def test_out_of_range_ids_are_client_errors(parties, method, path, status):
    response = getattr(parties["supplier"]["client"], method)(path)
    assert response.status_code == status
    assert response.is_json == path.startswith("/api/")


def test_largest_ids_reach_the_view(parties):
    client = parties["supplier"]["client"]
    assert client.get(f"/api/invoices/{2**31 - 1}").get_json()["error"] == "No such invoice."
    assert client.get(f"/api/tokens/{2**63 - 1}").get_json()["error"] == "No such token."


# ---------------------------------------------------------------- party status and suspended suppliers


def suspend(parties, chain, role):
    h = tx()
    chain.mine(h, chain.event("CompanyStatusChanged", {"wallet": parties[role]["wallet"], "active": False}, h))
    assert parties[role]["client"].post("/api/tx", json={"txHash": h}).status_code == 200


def test_parties_carry_their_company_status(parties, chain):
    created = draft(parties).get_json()
    party = created["invoice"]
    assert (party["supplier"]["status"], party["buyer"]["status"]) == ("verified", "verified")
    register_on_chain(parties, chain, created)
    suspend(parties, chain, "buyer")
    supplier = parties["supplier"]["client"]
    inv = supplier.get(f"/api/invoices/{created['invoice']['id']}").get_json()
    assert (inv["supplier"]["status"], inv["buyer"]["status"]) == ("verified", "suspended")

    # A wallet without a company row (an invoice registered outside the app) has no name and no status.
    stranger = Account.create().address.lower()
    mine_and_report(supplier, chain, ("InvoiceCreated", {
        "tokenId": 9, "supplier": parties["supplier"]["wallet"], "buyer": stranger, "faceValue": str(500 * WEI),
        "dueDate": 1_900_000_000, "invoiceKey": "0x" + "22" * 32, "docHash": "0x" + "33" * 32}))
    row = next(r for r in supplier.get("/api/invoices?view=supplier").get_json() if r["tokenId"] == 9)
    assert row["buyer"] == {"wallet": stranger, "name": None, "status": None}


def test_suspended_supplier_deletes_its_drafts_but_not_one_in_flight(parties, chain):
    supplier = parties["supplier"]["client"]
    orphan = draft(parties).get_json()["invoice"]["id"]
    in_flight = draft(parties, number="INV-2026-002", document=PDF + b"2").get_json()["invoice"]
    suspend(parties, chain, "supplier")
    assert draft(parties, number="INV-2026-003").status_code == 403  # no new drafts while suspended

    chain.keys[bytes.fromhex(in_flight["invoiceKey"][2:])] = 5  # registered, not indexed yet
    response = supplier.delete(f"/api/invoices/{in_flight['id']}")
    assert response.status_code == 409
    assert "already registered on-chain" in response.get_json()["error"]
    assert supplier.delete(f"/api/invoices/{orphan}").status_code == 200
    assert parties["buyer"]["client"].delete(f"/api/invoices/{in_flight['id']}").status_code == 404


def test_look_alike_letters_are_refused(parties):
    """A Cyrillic letter that looks like a Latin one would hash to another invoice key."""
    response = draft(parties, number="INV-2026-00З")  # Cyrillic Ze, which looks like 3
    assert response.status_code == 400
    assert "A to Z" in response.get_json()["error"]
    assert draft(parties, number="ＩＮＶ-2026-001").status_code == 201  # full-width INV is folded
