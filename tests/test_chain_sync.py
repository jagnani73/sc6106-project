import pytest
from eth_account import Account
from web3.exceptions import BlockNotFound

from app import indexer
from app.chain import ChainService
from app.extensions import db
from app.models import ChainEvent
from tests.conftest import ADMIN, registered_args, sign_in, tx


def registered(chain, block, wallet, name, uen):
    h = tx()
    return chain.event("CompanyRegistered", registered_args(wallet, name, uen), h, block=block)


def test_tx_states(client, chain):
    sign_in(client, Account.create())
    assert client.post("/api/tx", json={"txHash": "0x1234"}).status_code == 400
    pending = "0x" + "ab" * 32
    assert client.post("/api/tx", json={"txHash": pending}).status_code == 202
    failed = "0x" + "cd" * 32
    chain.fail(failed)
    assert client.post("/api/tx", json={"txHash": failed}).status_code == 422


def test_tx_requires_sign_in(client):
    assert client.post("/api/tx", json={"txHash": "0x" + "ab" * 32}).status_code == 401


def test_sync_indexes_logs_and_advances_cursor(client, chain):
    wallet = Account.create().address.lower()
    chain.head = 160
    chain.logs = [registered(chain, 120, wallet, "Remix Registered Pte Ltd", "202100009D")]

    first = client.post("/api/sync", json={}).get_json()
    assert (first["skipped"], first["applied"], first["lastBlock"], first["behind"]) == (False, 1, 160, 0)

    # The verifier sees a company registered straight from Remix, without an application.
    admin = client
    sign_in(admin, ADMIN)
    companies = admin.get("/api/companies").get_json()
    assert [(c["name"], c["status"], c["uen"]) for c in companies] == [("Remix Registered Pte Ltd", "verified", None)]


def test_sync_is_throttled_unless_admin_forces(client, chain, new_client):
    chain.head = 110
    assert client.post("/api/sync", json={}).get_json()["skipped"] is False
    assert client.post("/api/sync", json={}).get_json()["skipped"] is True
    assert client.post("/api/sync", json={"force": True}).get_json()["skipped"] is True  # not admin

    admin = new_client()
    sign_in(admin, ADMIN)
    assert admin.post("/api/sync", json={"force": True}).get_json()["skipped"] is False


def test_page_load_sync_retries_few_failed_events_and_forced_sync_more(app, client, chain, new_client, monkeypatch):
    """Failures that keep failing must not hold the indexing lock for a long retry on every page load."""
    limits = []
    monkeypatch.setattr(indexer, "retry_failed", lambda limit: limits.append(limit))
    chain.head = 110
    client.post("/api/sync", json={})
    admin = new_client()
    sign_in(admin, ADMIN)
    admin.post("/api/sync", json={"force": True})
    assert limits == [app.config["SYNC_BACKGROUND_RETRIES"], app.config["SYNC_FORCED_RETRIES"]]
    assert limits[0] < limits[1]


def test_sync_scans_in_chunks(app, client, chain, new_client, monkeypatch):
    """A page-load sync scans few ranges inside the request; the verifier's forced sync scans more."""
    monkeypatch.setitem(app.config, "SYNC_CHUNK_BLOCKS", 10)
    monkeypatch.setitem(app.config, "SYNC_BACKGROUND_CHUNKS", 2)
    monkeypatch.setitem(app.config, "SYNC_MAX_CHUNKS", 5)
    monkeypatch.setitem(app.config, "SYNC_OVERLAP_BLOCKS", 0)
    chain.head = 200
    result = client.post("/api/sync", json={}).get_json()
    assert (result["lastBlock"], result["behind"]) == (119, 81)  # start block 100, two ranges of 10 blocks

    admin = new_client()
    sign_in(admin, ADMIN)
    result = admin.post("/api/sync", json={"force": True}).get_json()
    assert (result["lastBlock"], result["behind"]) == (169, 31)  # five more ranges


def test_sync_stays_behind_the_head_by_the_confirmation_count(app, client, chain):
    app.config["SYNC_CONFIRMATIONS"] = 2
    try:
        chain.head = 150
        chain.logs = [registered(chain, 149, Account.create().address.lower(), "Too Recent Pte Ltd", "202300003F")]
        result = client.post("/api/sync", json={}).get_json()
        assert (result["lastBlock"], result["safeBlock"], result["applied"]) == (148, 148, 0)
    finally:
        app.config["SYNC_CONFIRMATIONS"] = 0


def test_late_company_registration_cannot_restore_revoked_rights(client, chain, new_client):
    """The verifier registers a financier (block 100), then removes its role and suspends it (block 120).
    The app sees block 120 first. When the log scan reaches block 100, the company must stay suspended and
    lose the financier role, as on-chain."""
    wallet = Account.create().address.lower()
    args = registered_args(wallet, "Lion City Capital Pte Ltd", "200500077M", financier=True)
    chain.logs.append(chain.event("CompanyRegistered", args, tx(), block=100))
    revoke = tx()
    chain.mine(revoke,
               chain.event("CompanyFinancierChanged", {"wallet": wallet, "financier": False}, revoke, block=120),
               chain.event("CompanyStatusChanged", {"wallet": wallet, "active": False}, revoke, block=120))
    sign_in(client, Account.create())
    client.post("/api/tx", json={"txHash": revoke})  # no company row yet: nothing to change
    chain.head = 120
    client.post("/api/sync", json={})

    admin = new_client()
    sign_in(admin, ADMIN)
    company = next(c for c in admin.get("/api/companies").get_json() if c["wallet"] == wallet)
    assert (company["status"], company["financier"]) == ("suspended", False)


def test_receipt_and_sync_do_not_double_apply(client, chain):
    account = Account.create()
    sign_in(client, account)
    client.post("/api/companies", json={"name": "Acme Components Pte Ltd", "uen": "201912345A", "email": "a@b.co"})
    event = registered(chain, 105, account.address.lower(), "Acme Components Pte Ltd", "201912345A")
    chain.mine(event.tx_hash, event)
    chain.head = 110

    assert client.post("/api/tx", json={"txHash": event.tx_hash}).get_json()["applied"] == 1
    assert client.post("/api/sync", json={}).get_json()["applied"] == 0


def test_failing_handler_does_not_stall_sync(client, chain, monkeypatch):
    def broken(_event):
        raise ValueError("bad event")

    monkeypatch.setitem(indexer.HANDLERS, "InvoiceStatusChanged", broken)
    chain.head = 110
    bad = chain.event("InvoiceStatusChanged", {"tokenId": 1, "from": 0, "to": 1}, tx(), block=104)
    good = registered(chain, 106, Account.create().address.lower(), "Later Pte Ltd", "202200002E")
    chain.logs = [bad, good]

    result = client.post("/api/sync", json={}).get_json()
    # Both stored, the cursor moved past the bad one, and the failure is counted.
    assert (result["applied"], result["lastBlock"], result["failedEvents"]) == (2, 110, 1)
    sign_in(client, ADMIN)
    assert [c["name"] for c in client.get("/api/companies").get_json()] == ["Later Pte Ltd"]


def test_config_reports_chain(client):
    body = client.get("/api/config").get_json()
    assert body["configured"] is True
    assert body["chainId"] == 11155111
    assert body["abiBase"] == "/static/abi/"
    assert body["listLimit"] == 200  # the most rows GET /api/invoices returns; the pages say when a list is cut


def admin_client(new_client):
    admin = new_client()
    sign_in(admin, ADMIN)
    return admin


# ---------------------------------------------------------------- failed handlers and column widths


def test_failed_handler_is_recorded_retried_and_counted(app, client, chain, new_client, monkeypatch):
    """InvoiceCreated fails (on Postgres, before the columns were widened, a face value of 1e38 wei did), so
    the later events of that token find no row. The failure must be stored and counted, and a later sync must
    replay the whole token once the handler works."""
    def broken(_event):
        raise RuntimeError("numeric field overflow")

    monkeypatch.setitem(indexer.HANDLERS, "InvoiceCreated", broken)
    sign_in(client, Account.create())
    created_args = {"tokenId": 3, "supplier": Account.create().address.lower(),
                    "buyer": Account.create().address.lower(), "faceValue": str(10**38), "dueDate": 1_900_000_000,
                    "invoiceKey": "0x" + "12" * 32, "docHash": "0x" + "34" * 32}
    created = tx()
    chain.mine(created, chain.event("InvoiceCreated", created_args, created, block=101),
               chain.event("InvoiceStatusChanged", {"tokenId": 3, "from": 0, "to": 1}, created, block=101))
    body = client.post("/api/tx", json={"txHash": created}).get_json()
    assert (body["applied"], body["failed"]) == (2, 1)
    confirmed = tx()
    chain.mine(confirmed, chain.event("InvoiceStatusChanged", {"tokenId": 3, "from": 1, "to": 2}, confirmed, block=102))
    assert client.post("/api/tx", json={"txHash": confirmed}).get_json()["failed"] == 0  # no row: nothing to do
    assert client.get("/api/stats").get_json()["failedEvents"] == 1
    with app.app_context():
        errors = db.session.execute(
            db.select(ChainEvent.name, ChainEvent.error).where(ChainEvent.error.is_not(None))).all()
    assert [tuple(e) for e in errors] == [("InvoiceCreated", "RuntimeError: numeric field overflow")]

    admin = admin_client(new_client)
    chain.head = 102
    assert admin.post("/api/sync", json={"force": True}).get_json()["failedEvents"] == 1  # still broken

    monkeypatch.undo()  # the fix is deployed
    assert admin.post("/api/sync", json={"force": True}).get_json()["failedEvents"] == 0
    invoices = admin.get("/api/invoices?view=all").get_json()
    assert [(i["tokenId"], i["status"], i["faceValue"]) for i in invoices] == [(3, "confirmed", "1" + "0" * 20)]
    assert client.get("/api/stats").get_json()["failedEvents"] == 0


def test_uncapped_chain_values_fit_the_columns(client, chain, new_client):
    """The registry caps neither the company name nor amounts. A long name and the largest uint256 amount
    must be stored whole, and the Postgres column types must hold them (SQLite does not enforce widths)."""
    from sqlalchemy.dialects import postgresql

    from app.models import Company, Invoice

    pg = postgresql.dialect()
    assert Company.__table__.c.name.type.compile(dialect=pg) == "TEXT"
    for column in ("face_value", "ask_price", "fee"):
        assert Invoice.__table__.c[column].type.compile(dialect=pg) == "NUMERIC(78, 18)"

    wallet = Account.create().address.lower()
    name = "Very Long Trading Name " * 12 + "\x00Pte Ltd"  # over 200 characters, and a NUL byte
    max_wei = str(2**256 - 1)
    h = tx()
    chain.mine(h, chain.event("CompanyRegistered", registered_args(wallet, name, "202500005H"), h),
               chain.event("InvoiceCreated", {"tokenId": 1, "supplier": wallet, "buyer": Account.create().address.lower(),
                                              "faceValue": max_wei, "dueDate": 1_900_000_000,
                                              "invoiceKey": "0x" + "56" * 32, "docHash": "0x" + "78" * 32}, h))
    sign_in(client, Account.create())
    assert client.post("/api/tx", json={"txHash": h}).get_json()["failed"] == 0

    admin = admin_client(new_client)
    company = next(c for c in admin.get("/api/companies").get_json() if c["wallet"] == wallet)
    assert company["name"] == name.replace("\x00", "")  # Postgres text cannot hold NUL
    assert admin.get("/api/invoices?view=all").get_json()[0]["faceValue"] == f"{max_wei[:-18]}.{max_wei[-18:]}"


# ---------------------------------------------------------------- node failures and unexpected errors


@pytest.mark.parametrize("error", [ConnectionError("node unreachable"), TimeoutError("read timed out")])
def test_node_failure_on_tx_report_is_a_json_502(client, chain, error):
    sign_in(client, Account.create())
    h = "0x" + "ef" * 32
    chain.receipts[h] = error
    response = client.post("/api/tx", json={"txHash": h})
    assert (response.status_code, response.is_json) == (502, True)
    assert "did not respond" in response.get_json()["error"]


def test_receipt_whose_block_is_not_visible_yet_is_pending(monkeypatch):
    """A lagging node behind the load balancer can return the receipt but not yet its block."""
    service = ChainService("http://127.0.0.1:9", 11155111, "", "no-such-deployment.json")
    monkeypatch.setattr(service.w3.eth, "get_transaction_receipt",
                        lambda _hash: {"status": 1, "logs": [{"blockNumber": 7}]})

    def missing_block(number):
        raise BlockNotFound(f"Block with id: {number} not found.")

    monkeypatch.setattr(service.w3.eth, "get_block", missing_block)
    monkeypatch.setattr(service, "_decode", lambda log: service._block_time(log["blockNumber"]))
    assert service.receipt_events("0x" + "ab" * 32) is None


def test_unexpected_api_errors_are_json(client, chain, monkeypatch):
    def broken(_events):
        raise RuntimeError("database went away")

    monkeypatch.setattr("app.api.chain_routes.apply_events", broken)
    sign_in(client, Account.create())
    response = client.post("/api/tx", json={"txHash": chain.mine(tx())})
    assert (response.status_code, response.is_json) == (500, True)
    assert "unexpected error" in response.get_json()["error"]
    assert (client.get("/api/no-such-route").status_code, client.get("/api/no-such-route").is_json) == (404, True)
    assert (client.get("/api/tx").status_code, client.get("/api/tx").is_json) == (405, True)
    page = client.get("/no-such-page")
    assert (page.status_code, page.mimetype) == (404, "text/html")  # pages keep the HTML error


# ---------------------------------------------------------------- scan overlap


def test_sync_rescans_recent_blocks_and_skips_stored_events(client, chain, new_client):
    """A lagging node can return no logs for its newest blocks. The next scan reads the last
    SYNC_OVERLAP_BLOCKS blocks again. Events stored before do not count as new, and the cursor never moves
    back, even when the node that reports the head lags behind it."""
    admin = admin_client(new_client)
    chain.head = 160
    chain.logs = [registered(chain, 150, Account.create().address.lower(), "Seen First Pte Ltd", "202100011F")]
    first = admin.post("/api/sync", json={"force": True}).get_json()
    assert (first["applied"], first["lastBlock"]) == (1, 160)

    # Block 140 was below the cursor, but the node that served the first scan had not returned its log.
    chain.logs.append(registered(chain, 140, Account.create().address.lower(), "Missed Once Pte Ltd", "202100012G"))
    second = admin.post("/api/sync", json={"force": True}).get_json()
    assert (second["applied"], second["lastBlock"]) == (1, 160)

    chain.head = 150  # a node that lags behind the cursor reports the head
    third = admin.post("/api/sync", json={"force": True}).get_json()
    assert (third["applied"], third["lastBlock"]) == (0, 160)
    names = sorted(c["name"] for c in admin.get("/api/companies").get_json())
    assert names == ["Missed Once Pte Ltd", "Seen First Pte Ltd"]


# ---------------------------------------------------------------- rate limit


def test_tx_reports_are_rate_limited_per_wallet_and_ip(app, client, new_client, monkeypatch):
    monkeypatch.setitem(app.config, "TX_RATE_LIMIT_WALLET", 3)
    monkeypatch.setitem(app.config, "TX_RATE_LIMIT_IP", 5)
    pending = "0x" + "ab" * 32
    sign_in(client, Account.create())
    assert [client.post("/api/tx", json={"txHash": pending}).status_code for _ in range(3)] == [202] * 3
    limited = client.post("/api/tx", json={"txHash": pending})
    assert (limited.status_code, limited.is_json) == (429, True)
    assert 0 < int(limited.headers["Retry-After"]) <= 60

    # Another wallet from the same address: the refused request did not count, so the address has 2 left.
    other = new_client()
    sign_in(other, Account.create())
    assert [other.post("/api/tx", json={"txHash": pending}).status_code for _ in range(3)] == [202, 202, 429]


def test_database_error_inside_a_handler_is_recorded(app, client, chain, new_client):
    """A real database failure inside the savepoint, not a Python exception from a patched handler: two
    registrations with one UEN (impossible on-chain) break the unique index of registered UENs. The second
    event is stored with its error, the first company stays, and indexing goes on."""
    first, second = Account.create().address.lower(), Account.create().address.lower()
    h = tx()
    chain.mine(h, chain.event("CompanyRegistered", registered_args(first, "First Pte Ltd", "202600006J"), h),
               chain.event("CompanyRegistered", registered_args(second, "Second Pte Ltd", "202600006J"), h),
               chain.event("CompanyStatusChanged", {"wallet": first, "active": False}, h))
    sign_in(client, Account.create())
    assert client.post("/api/tx", json={"txHash": h}).get_json() | {"events": None} == {
        "pending": False, "applied": 3, "failed": 1, "events": None}
    with app.app_context():
        error = db.session.execute(db.select(ChainEvent.error).where(ChainEvent.error.is_not(None))).scalar_one()
    assert error.startswith("IntegrityError")
    companies = {c["wallet"]: c["status"] for c in admin_client(new_client).get("/api/companies").get_json()}
    assert companies == {first: "suspended"}


def test_retries_rotate_so_permanent_failures_cannot_starve_others(app, chain, monkeypatch):
    """With a batch of one, two failed subjects are retried in turn instead of the oldest one forever."""
    tried = []

    def broken(event):
        tried.append(event.args["wallet"])
        raise RuntimeError("still broken")

    monkeypatch.setitem(indexer.HANDLERS, "CompanyRegistered", broken)
    wallets = [Account.create().address.lower() for _ in range(2)]
    events = [registered(chain, 101 + i, w, f"Company {i} Pte Ltd", f"20260001{i}K") for i, w in enumerate(wallets)]
    with app.app_context():
        assert indexer.apply_events(events) == (2, 2)
        tried.clear()
        for _ in range(3):
            indexer.retry_failed(limit=1)
        assert tried == [wallets[0], wallets[1], wallets[0]]
        assert indexer.failed_event_count() == 2


def test_background_sync_skips_while_another_runs_and_forced_sync_reports_it(client, chain, new_client, monkeypatch):
    from app.api import chain_routes

    monkeypatch.setattr(chain_routes, "FORCED_SYNC_WAIT", 0.01)
    chain.head = 110
    assert chain_routes._sync_lock.acquire(blocking=False)
    try:
        assert client.post("/api/sync", json={}).get_json() == {"configured": True, "skipped": True}
        response = admin_client(new_client).post("/api/sync", json={"force": True})
        assert (response.status_code, response.is_json) == (503, True)
    finally:
        chain_routes._sync_lock.release()
    assert client.post("/api/sync", json={}).get_json()["skipped"] is False


def test_json_405_keeps_the_allow_header(client):
    response = client.get("/api/tx")
    assert response.status_code == 405
    assert "POST" in response.headers["Allow"]


def test_ipv6_clients_are_counted_per_64():
    from app.ratelimit import client_key

    assert client_key("2001:db8:1:2::a") == client_key("2001:db8:1:2:ffff::1") == "ip:2001:db8:1:2::/64"
    assert client_key("2001:db8:1:3::a") != client_key("2001:db8:1:2::a")
    assert client_key("203.0.113.7") == "ip:203.0.113.7"
