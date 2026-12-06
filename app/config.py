"""Configuration read from environment variables (and .env in development)."""

import os

from dotenv import load_dotenv

load_dotenv()


def _database_url() -> str:
    """SQLite file in instance/ for local development. Render gives postgres:// or postgresql:// URLs;
    SQLAlchemy needs the psycopg 3 driver name for those."""
    url = os.environ.get("DATABASE_URL") or "sqlite:///sc6106.db"
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


LOCAL_CHAIN_IDS = (1337, 31337)  # ganache and Hardhat defaults


def _wallets(value: str) -> list[str]:
    return [w.strip().lower() for w in value.split(",") if w.strip()]


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"

    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = not DEBUG
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8

    MAX_CONTENT_LENGTH = 3 * 1024 * 1024
    MAX_DOCUMENT_BYTES = 2 * 1024 * 1024

    CHAIN_ID = int(os.environ.get("CHAIN_ID", "11155111"))
    RPC_URL = os.environ.get("RPC_URL", "https://ethereum-sepolia-rpc.publicnode.com")
    # Block explorer for transaction and address links. Set it empty (EXPLORER_URL=) on a local chain.
    EXPLORER_URL = os.environ.get("EXPLORER_URL", "https://sepolia.etherscan.io")
    DEPLOYMENT_FILE = os.environ.get("DEPLOYMENT_FILE", "deployments/sepolia.json")

    ADMIN_WALLETS = _wallets(os.environ.get("ADMIN_WALLETS", ""))

    # Minimum seconds between two background event syncs triggered by page loads.
    SYNC_MIN_INTERVAL = 20
    # Block range per eth_getLogs call, and the most ranges one sync request may scan.
    SYNC_CHUNK_BLOCKS = 5000
    SYNC_MAX_CHUNKS = 20
    # The log scan stops this many blocks below the head, so a short reorganisation is not indexed.
    SYNC_CONFIRMATIONS = 2

    # Development-only test wallet (static/js/dev-wallet.js) for UI testing against a local chain with
    # unlocked accounts. Ignored unless FLASK_DEBUG=1 and CHAIN_ID is a local chain, so it never loads in
    # production or against Sepolia. When it loads, it replaces MetaMask on every page.
    DEV_WALLET_RPC = os.environ.get("DEV_WALLET_RPC", "") if DEBUG and CHAIN_ID in LOCAL_CHAIN_IDS else ""

    # Render terminates TLS at a proxy. When this is set, trust its X-Forwarded-For and X-Forwarded-Proto
    # headers (not X-Forwarded-Host).
    BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "0") == "1"
