from eth_account import Account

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


def test_sync_scans_in_chunks(app, client, chain):
    app.config["SYNC_CHUNK_BLOCKS"] = 10
    app.config["SYNC_MAX_CHUNKS"] = 2
    try:
        chain.head = 200
        result = client.post("/api/sync", json={}).get_json()
        assert result["lastBlock"] == 119  # start block 100, two ranges of 10 blocks
        assert result["behind"] == 81
    finally:
        app.config["SYNC_CHUNK_BLOCKS"] = 5000
        app.config["SYNC_MAX_CHUNKS"] = 20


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


def test_failing_handler_does_not_stall_sync(client, chain):
    chain.head = 110
    bad = chain.event("InvoiceStatusChanged", {"tokenId": 1, "from": 0, "to": 99}, tx(), block=104)
    good = registered(chain, 106, Account.create().address.lower(), "Later Pte Ltd", "202200002E")
    chain.logs = [bad, good]

    result = client.post("/api/sync", json={}).get_json()
    assert (result["applied"], result["lastBlock"]) == (2, 110)  # both stored, cursor moved past the bad one
    sign_in(client, ADMIN)
    assert [c["name"] for c in client.get("/api/companies").get_json()] == ["Later Pte Ltd"]


def test_config_reports_chain(client):
    body = client.get("/api/config").get_json()
    assert body["configured"] is True
    assert body["chainId"] == 11155111
    assert body["abiBase"] == "/static/abi/"
