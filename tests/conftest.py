"""API test fixtures.

Tests run against a separate database (TEST_DATABASE_URL, default: sc6106_test on the docker-compose server).
A FakeChain replaces the RPC node: it returns prepared decoded events, so tests need no blockchain.
Wallet signatures are real (eth_account), so the sign-in path is tested end to end.
"""

import os
from datetime import datetime, timezone
from itertools import count

import psycopg
import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from sqlalchemy.engine import make_url
from web3 import Web3

from app import create_app
from app.chain import DecodedEvent, TransactionFailed
from app.extensions import db

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://sc6106:sc6106@localhost:5433/sc6106_test"
)
ADMIN = Account.create()


def _ensure_database(url: str) -> None:
    parsed = make_url(url)
    admin_dsn = parsed.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (parsed.database,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{parsed.database}"')


class FakeChain:
    """Stands in for app.chain.ChainService."""

    def __init__(self):
        self.configured = True
        self.start_block = 100
        self.head = 100
        self.keys: dict[bytes, int] = {}  # invoice key -> live token id
        self.docs: dict[bytes, int] = {}  # document key -> live token id
        self.node_down = False
        self.receipts: dict[str, list[DecodedEvent] | None | Exception] = {}
        self.logs: list[DecodedEvent] = []
        self._log_index = count()

    def public_config(self):
        return {"configured": True, "chainId": 11155111, "chainIdHex": "0xaa36a7",
                "explorerUrl": "https://sepolia.etherscan.io", "contracts": {}}

    def token_for_key(self, key: bytes) -> int:
        if self.node_down:
            raise ConnectionError("node unreachable")
        return self.keys.get(key, 0)

    def token_for_doc(self, doc_key: bytes) -> int:
        return self.docs.get(doc_key, 0)

    def latest_block(self) -> int:
        return self.head

    def receipt_events(self, tx_hash: str):
        result = self.receipts.get(tx_hash)
        if isinstance(result, Exception):
            raise result
        return result

    def events_between(self, start: int, end: int):
        return [e for e in self.logs if start <= e.block_number <= end]

    # -- helpers for tests

    def event(self, name: str, args: dict, tx_hash: str, block: int | None = None, contract="registry") -> DecodedEvent:
        block = block or self.head
        return DecodedEvent(
            contract=contract, name=name, args=args, tx_hash=tx_hash, log_index=next(self._log_index),
            block_number=block, block_time=datetime.fromtimestamp(1_790_000_000 + block * 12, tz=timezone.utc),
        )

    def mine(self, tx_hash: str, *events: DecodedEvent) -> str:
        self.receipts[tx_hash] = list(events)
        self.logs.extend(events)
        return tx_hash

    def fail(self, tx_hash: str) -> None:
        self.receipts[tx_hash] = TransactionFailed(tx_hash)


@pytest.fixture(scope="session")
def app():
    _ensure_database(TEST_DATABASE_URL)
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL,
        "SECRET_KEY": "test-secret",
        "SESSION_COOKIE_SECURE": False,
        "ADMIN_WALLETS": [ADMIN.address.lower()],
        "SYNC_MIN_INTERVAL": 60,
        "SYNC_CONFIRMATIONS": 0,
    })
    with app.app_context():
        db.drop_all()
        db.create_all()
    yield app
    with app.app_context():
        db.drop_all()


@pytest.fixture(autouse=True)
def clean(app):
    """Fresh tables and a fresh fake chain for every test."""
    with app.app_context():
        for table in reversed(db.metadata.sorted_tables):
            db.session.execute(table.delete())
        db.session.commit()
    app.extensions["chain"] = FakeChain()
    yield


@pytest.fixture
def chain(app) -> FakeChain:
    return app.extensions["chain"]


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def new_client(app):
    """A factory for extra clients, one per wallet in multi-party tests."""
    return app.test_client


_tx_counter = count(1)


def tx() -> str:
    return "0x" + format(next(_tx_counter), "064x")


def sign_in(client, account) -> dict:
    message = client.post("/api/auth/nonce", json={"address": account.address}).get_json()["message"]
    signature = Account.sign_message(encode_defunct(text=message), account.key).signature.to_0x_hex()
    response = client.post("/api/auth/verify", json={"signature": signature})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def uen_hash(uen: str) -> str:
    return Web3.keccak(text=uen).to_0x_hex()


def verify_company(client, chain: FakeChain, account, name: str, uen: str) -> None:
    """Applies through the API, then simulates the verifier's registerCompany transaction."""
    sign_in(client, account)
    assert client.post("/api/companies", json={"name": name, "uen": uen, "email": "ops@example.com"}).status_code == 201
    h = tx()
    chain.mine(h, chain.event(
        "CompanyRegistered", {"wallet": account.address.lower(), "uenHash": uen_hash(uen), "name": name}, h
    ))
    assert client.post("/api/tx", json={"txHash": h}).status_code == 200
