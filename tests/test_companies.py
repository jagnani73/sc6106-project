from eth_account import Account

from tests.conftest import ADMIN, sign_in, tx, uen_hash, verify_company


def apply(client, name="Acme Components Pte Ltd", uen="201912345A", email="ops@acme.example"):
    return client.post("/api/companies", json={"name": name, "uen": uen, "email": email})


def test_apply_requires_sign_in(client):
    assert apply(client).status_code == 401


def test_apply_validates_fields(client):
    sign_in(client, Account.create())
    assert apply(client, uen="12345").status_code == 400
    assert apply(client, email="not-an-email").status_code == 400
    assert apply(client, name="A").status_code == 400


def test_application_is_pending_with_uen_hash(client):
    sign_in(client, Account.create())
    response = apply(client, uen="201912345a")
    body = response.get_json()
    assert response.status_code == 201
    assert body["status"] == "pending"
    assert body["uen"] == "201912345A"
    assert body["uenHash"] == uen_hash("201912345A")


def test_applying_first_cannot_squat_a_uen(client, new_client):
    squatter = new_client()
    sign_in(squatter, Account.create())
    assert apply(squatter).status_code == 201
    sign_in(client, Account.create())
    assert apply(client).status_code == 201  # the real owner can still apply


def test_verified_uen_is_taken(client, chain, new_client):
    verify_company(client, chain, Account.create(), "Acme Components Pte Ltd", "201912345A")
    other = new_client()
    sign_in(other, Account.create())
    assert apply(other).status_code == 409


def test_registration_rejects_rival_applications_without_stalling(client, chain, new_client):
    """A pending application must not block indexing when the verifier registers its UEN for another
    wallet, for example straight from Remix."""
    squatter = new_client()
    sign_in(squatter, Account.create())
    apply(squatter)
    owner = Account.create().address.lower()
    sign_in(client, Account.create())
    h = tx()
    args = {"wallet": owner, "uenHash": uen_hash("201912345A"), "name": "Acme Components Pte Ltd"}
    chain.mine(h, chain.event("CompanyRegistered", args, h))
    assert client.post("/api/tx", json={"txHash": h}).get_json()["applied"] == 1

    rejected = squatter.get("/api/me").get_json()["company"]
    assert rejected["status"] == "rejected"
    assert rejected["reviewNote"] == "This UEN was verified for another wallet."
    admin = new_client()
    sign_in(admin, ADMIN)
    verified = [c for c in admin.get("/api/companies").get_json() if c["status"] == "verified"]
    assert [c["wallet"] for c in verified] == [owner]


def test_on_chain_name_replaces_the_application_name(client, chain):
    account = Account.create()
    sign_in(client, account)
    apply(client, name="Bank Of Somewhere Pte Ltd")  # renamed after the verifier read the application
    h = tx()
    chain.mine(h, chain.event("CompanyRegistered", {
        "wallet": account.address.lower(), "uenHash": uen_hash("201912345A"), "name": "Acme Components Pte Ltd"}, h))
    client.post("/api/tx", json={"txHash": h})
    assert client.get("/api/me").get_json()["company"]["name"] == "Acme Components Pte Ltd"


def test_company_registered_event_verifies_and_is_idempotent(client, chain):
    account = Account.create()
    sign_in(client, account)
    apply(client)
    h = tx()
    chain.mine(h, chain.event("CompanyRegistered", {
        "wallet": account.address.lower(), "uenHash": uen_hash("201912345A"), "name": "Acme Components Pte Ltd"}, h))

    first = client.post("/api/tx", json={"txHash": h}).get_json()
    second = client.post("/api/tx", json={"txHash": h}).get_json()
    assert first["applied"] == 1
    assert second["applied"] == 0
    company = client.get("/api/me").get_json()["company"]
    assert company["status"] == "verified"
    assert company["verifyTx"] == h


def test_suspension_event(client, chain):
    account = Account.create()
    verify_company(client, chain, account, "Acme Components Pte Ltd", "201912345A")
    h = tx()
    chain.mine(h, chain.event("CompanyStatusChanged", {"wallet": account.address.lower(), "active": False}, h))
    client.post("/api/tx", json={"txHash": h})
    assert client.get("/api/me").get_json()["company"]["status"] == "suspended"


def test_listing_hides_pending_companies_from_non_admins(client, chain, new_client):
    verify_company(client, chain, Account.create(), "Acme Components Pte Ltd", "201912345A")
    pending = new_client()
    sign_in(pending, Account.create())
    apply(pending, name="Waiting Pte Ltd", uen="202000001B")

    visible = client.get("/api/companies").get_json()
    assert [c["name"] for c in visible] == ["Acme Components Pte Ltd"]
    assert "uen" not in visible[0]

    admin = new_client()
    sign_in(admin, ADMIN)
    everything = admin.get("/api/companies").get_json()
    assert {c["name"] for c in everything} == {"Acme Components Pte Ltd", "Waiting Pte Ltd"}
    assert all("uen" in c for c in everything)


def test_reject_is_admin_only_and_allows_reapplying(client, new_client):
    account = Account.create()
    sign_in(client, account)
    apply(client)
    wallet = account.address.lower()

    assert client.post(f"/api/companies/{wallet}/reject", json={"note": "x"}).status_code == 403
    admin = new_client()
    sign_in(admin, ADMIN)
    assert admin.post(f"/api/companies/{wallet}/reject", json={"note": "UEN not found in ACRA"}).status_code == 200

    company = client.get("/api/me").get_json()["company"]
    assert company["status"] == "rejected"
    assert company["reviewNote"] == "UEN not found in ACRA"
    assert apply(client, uen="201912346B").get_json()["status"] == "pending"


def test_verified_company_cannot_reapply(client, chain):
    verify_company(client, chain, Account.create(), "Acme Components Pte Ltd", "201912345A")
    assert apply(client, name="Renamed Pte Ltd").status_code == 409
