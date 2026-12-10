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
    # One or more JSON-RPC nodes, comma-separated, in order of preference (see app/rpc.py). The free public
    # node refuses log queries for pruned history at random, so a second node is the fallback.
    RPC_URL = os.environ.get("RPC_URL", "https://ethereum-sepolia-rpc.publicnode.com,https://sepolia.gateway.tenderly.co")
    # Block explorer for transaction and address links. Set it empty (EXPLORER_URL=) on a local chain.
    EXPLORER_URL = os.environ.get("EXPLORER_URL", "https://sepolia.etherscan.io")
    DEPLOYMENT_FILE = os.environ.get("DEPLOYMENT_FILE", "deployments/sepolia.json")

    ADMIN_WALLETS = _wallets(os.environ.get("ADMIN_WALLETS", ""))

    # Minimum seconds between two background event syncs triggered by page loads.
    SYNC_MIN_INTERVAL = 20
    # Block range per eth_getLogs call. A background sync runs inside a page-load request, so it scans at
    # most SYNC_BACKGROUND_CHUNKS ranges. The verifier's forced sync scans up to SYNC_MAX_CHUNKS.
    SYNC_CHUNK_BLOCKS = 5000
    SYNC_BACKGROUND_CHUNKS = 2
    SYNC_MAX_CHUNKS = 20
    # Failed events one sync retries: few on page loads, more when the verifier forces a sync.
    SYNC_BACKGROUND_RETRIES = 5
    SYNC_FORCED_RETRIES = 100
    # The log scan stops this many blocks below the head, so a short reorganisation is not indexed.
    SYNC_CONFIRMATIONS = 2
    # Each scan first reads this many blocks below its cursor again. Stored events are skipped.
    SYNC_OVERLAP_BLOCKS = 64

    # Most POST /api/tx requests per wallet and per client IP (IPv6: per /64) in each window. Each worker
    # process counts separately. One transaction takes up to six requests while the page waits for the
    # receipt. The IP limit is higher, because a class on one network can share a public address.
    TX_RATE_WINDOW = 60
    TX_RATE_LIMIT_WALLET = 60
    TX_RATE_LIMIT_IP = 600

    # Development-only test wallet (static/js/dev-wallet.js) for UI testing against a local chain with
    # unlocked accounts. Ignored unless FLASK_DEBUG=1 and CHAIN_ID is a local chain, so it never loads in
    # production or against Sepolia. When it loads, it replaces MetaMask on every page.
    DEV_WALLET_RPC = os.environ.get("DEV_WALLET_RPC", "") if DEBUG and CHAIN_ID in LOCAL_CHAIN_IDS else ""

    # Render terminates TLS at a proxy. When this is set, trust its X-Forwarded-For and X-Forwarded-Proto
    # headers (not X-Forwarded-Host).
    BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "0") == "1"
