from eth_account import Account

from tests.conftest import ADMIN, registered_args, sign_in, tx, uen_hash, verify_company


def apply(client, name="Acme Components Pte Ltd", uen="201912345A", email="ops@acme.example"):
    return client.post("/api/companies", json={"name": name, "uen": uen, "email": email})


def test_apply_requires_sign_in(client):
    assert apply(client).status_code == 401


def test_apply_validates_fields(client):
    sign_in(client, Account.create())
    assert apply(client, uen="12345").status_code == 400
    assert apply(client, email="not-an-email").status_code == 400
    assert apply(client, name="A").status_code == 400
    assert apply(client, uen="２０１９１２３４５A").status_code == 400  # full-width digits are not ASCII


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
    args = registered_args(owner, "Acme Components Pte Ltd", "201912345A")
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
    chain.mine(h, chain.event("CompanyRegistered",
                              registered_args(account.address.lower(), "Acme Components Pte Ltd", "201912345A"), h))
    client.post("/api/tx", json={"txHash": h})
    assert client.get("/api/me").get_json()["company"]["name"] == "Acme Components Pte Ltd"


def test_company_registered_event_verifies_and_is_idempotent(client, chain):
    account = Account.create()
    sign_in(client, account)
    apply(client)
    h = tx()
    chain.mine(h, chain.event("CompanyRegistered",
                              registered_args(account.address.lower(), "Acme Components Pte Ltd", "201912345A"), h))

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


def test_pending_application_is_locked_until_the_verifier_decides(client):
    sign_in(client, Account.create())
    assert apply(client).status_code == 201
    response = apply(client, name="Changed During Review Pte Ltd")
    assert response.status_code == 409
    assert "under review" in response.get_json()["error"]
    assert client.get("/api/me").get_json()["company"]["name"] == "Acme Components Pte Ltd"


def test_verified_company_cannot_reapply(client, chain):
    verify_company(client, chain, Account.create(), "Acme Components Pte Ltd", "201912345A")
    assert apply(client, name="Renamed Pte Ltd").status_code == 409


# ---------------------------------------------------------------- events that arrive before the registration


def _apply_and_post_before_registration(client, chain, account, financier_request, event, args):
    """The applicant applies; the verifier's registerCompany (block 105, no financier role) is mined but not
    indexed yet; the applicant then reports a later verifier transaction (block 110) through /api/tx."""
    wallet = account.address.lower()
    sign_in(client, account)
    body = {"name": "Mallory Trading Pte Ltd", "uen": "202400004G", "email": "m@mallory.example",
            "financier": financier_request}
    assert client.post("/api/companies", json=body).status_code == 201
    chain.logs.append(chain.event("CompanyRegistered", registered_args(wallet, "Mallory Trading Pte Ltd",
                                                                       "202400004G", financier=False), tx(), block=105))
    h = tx()
    chain.mine(h, chain.event(event, {"wallet": wallet, **args}, h, block=110))
    assert client.post("/api/tx", json={"txHash": h}).status_code == 200


def _force_sync(new_client, chain, head):
    chain.head = head
    admin = new_client()
    sign_in(admin, ADMIN)
    assert admin.post("/api/sync", json={"force": True}).status_code == 200


def test_status_event_before_registration_does_not_verify_an_applicant(client, chain, new_client):
    """Mallory asks to be a financier. The verifier registers her without the role, then calls
    setCompanyActive(mallory, true), which emits an event even when nothing changes. She must not become a
    verified financier by reporting that transaction before the registration is indexed."""
    _apply_and_post_before_registration(client, chain, Account.create(), True, "CompanyStatusChanged",
                                        {"active": True})
    assert client.get("/api/me").get_json()["company"]["status"] == "pending"
    assert client.get("/api/invoices?view=market").status_code == 403

    _force_sync(new_client, chain, head=110)  # the scan reaches the registration and replays both events
    company = client.get("/api/me").get_json()["company"]
    assert (company["status"], company["financier"]) == ("verified", False)
    assert client.get("/api/invoices?view=market").status_code == 403


def test_financier_event_before_registration_waits_for_it(client, chain, new_client):
    _apply_and_post_before_registration(client, chain, Account.create(), False, "CompanyFinancierChanged",
                                        {"financier": True})
    company = client.get("/api/me").get_json()["company"]
    assert (company["status"], company["financier"]) == ("pending", False)

    _force_sync(new_client, chain, head=110)
    company = client.get("/api/me").get_json()["company"]
    assert (company["status"], company["financier"]) == ("verified", True)
    assert client.get("/api/invoices?view=market").status_code == 200
