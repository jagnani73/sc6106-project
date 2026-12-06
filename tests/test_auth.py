from eth_account import Account
from eth_account.messages import encode_defunct

from tests.conftest import ADMIN, sign_in


def test_sign_in_with_wallet_signature(client):
    account = Account.create()
    me = sign_in(client, account)
    assert me["wallet"] == account.address.lower()
    assert me["isAdmin"] is False
    assert client.get("/api/me").get_json()["wallet"] == account.address.lower()


def test_admin_flag_follows_admin_wallets(client):
    assert sign_in(client, ADMIN)["isAdmin"] is True


def test_signature_from_another_wallet_is_rejected(client):
    claimed, signer = Account.create(), Account.create()
    message = client.post("/api/auth/nonce", json={"address": claimed.address}).get_json()["message"]
    signature = Account.sign_message(encode_defunct(text=message), signer.key).signature.to_0x_hex()
    response = client.post("/api/auth/verify", json={"signature": signature})
    assert response.status_code == 401
    assert client.get("/api/me").status_code == 401


def test_nonce_is_single_use(client):
    account = Account.create()
    message = client.post("/api/auth/nonce", json={"address": account.address}).get_json()["message"]
    signature = Account.sign_message(encode_defunct(text=message), account.key).signature.to_0x_hex()
    assert client.post("/api/auth/verify", json={"signature": signature}).status_code == 200
    client.post("/api/auth/logout", json={})
    assert client.post("/api/auth/verify", json={"signature": signature}).status_code == 400


def test_message_binds_address_and_chain(client):
    account = Account.create()
    message = client.post("/api/auth/nonce", json={"address": account.address}).get_json()["message"]
    assert account.address in message
    assert "Chain ID: 11155111" in message
    assert "Version: 1" in message
    assert "Nonce: " in message


def test_forwarded_host_cannot_change_the_sign_in_domain(app):
    from app import create_app

    proxied = create_app({**app.config, "BEHIND_PROXY": True})
    message = proxied.test_client().post(
        "/api/auth/nonce", json={"address": Account.create().address},
        headers={"Host": "invoicechain.example", "X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "https"},
    ).get_json()["message"]
    assert message.startswith("invoicechain.example wants you to sign in")
    assert "URI: https://invoicechain.example" in message
    assert "evil.example" not in message


def test_invalid_address_and_garbage_signature(client):
    assert client.post("/api/auth/nonce", json={"address": "0x123"}).status_code == 400
    client.post("/api/auth/nonce", json={"address": Account.create().address})
    assert client.post("/api/auth/verify", json={"signature": "0xdeadbeef"}).status_code == 400


def test_logout_clears_session(client):
    sign_in(client, Account.create())
    client.post("/api/auth/logout", json={})
    assert client.get("/api/me").status_code == 401


def test_cross_site_post_is_blocked(client):
    response = client.post("/api/auth/nonce", json={"address": Account.create().address},
                           headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
