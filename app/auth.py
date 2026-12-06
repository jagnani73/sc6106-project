"""Wallet sign-in (in the style of EIP-4361 "Sign-In with Ethereum") and access checks.

The server builds the message, keeps it in the signed session cookie, and checks that the signature
recovers to the claimed address. A signature never moves funds and costs no gas.
"""

import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from eth_account import Account
from eth_account.messages import encode_defunct
from flask import current_app, request, session
from web3 import Web3

from .extensions import db
from .models import Company

NONCE_TTL = timedelta(minutes=10)


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def normalise_wallet(value) -> str:
    if not isinstance(value, str) or not Web3.is_address(value):
        raise ApiError(400, "Enter a valid wallet address.")
    return value.lower()


def build_sign_in_message(address: str) -> dict:
    issued = datetime.now(timezone.utc)
    nonce = secrets.token_hex(16)
    message = (
        f"{request.host} wants you to sign in with your Ethereum account:\n"
        f"{Web3.to_checksum_address(address)}\n\n"
        "Sign in to the SC6106 invoice financing DApp. This signature does not send a transaction or cost gas.\n\n"
        f"URI: {request.host_url.rstrip('/')}\n"
        "Version: 1\n"
        f"Chain ID: {current_app.config['CHAIN_ID']}\n"
        f"Nonce: {nonce}\n"
        f"Issued At: {issued.isoformat(timespec='seconds')}"
    )
    session["sign_in"] = {"address": address, "message": message, "issued": issued.timestamp()}
    return {"message": message}


def verify_sign_in(signature) -> str:
    pending = session.pop("sign_in", None)
    if not pending:
        raise ApiError(400, "Request a new sign-in message first.")
    if datetime.now(timezone.utc).timestamp() - pending["issued"] > NONCE_TTL.total_seconds():
        raise ApiError(400, "The sign-in message expired. Try again.")
    if not isinstance(signature, str):
        raise ApiError(400, "Missing signature.")
    try:
        recovered = Account.recover_message(encode_defunct(text=pending["message"]), signature=signature)
    except Exception as exc:  # malformed signature bytes
        raise ApiError(400, "The signature is not valid.") from exc
    if recovered.lower() != pending["address"]:
        raise ApiError(401, "The signature does not match the wallet.")
    session.clear()
    session.permanent = True
    session["wallet"] = pending["address"]
    return pending["address"]


def current_wallet() -> str | None:
    return session.get("wallet")


def is_admin(wallet: str | None) -> bool:
    return bool(wallet) and wallet in current_app.config["ADMIN_WALLETS"]


def company_of(wallet: str | None) -> Company | None:
    if not wallet:
        return None
    return db.session.execute(db.select(Company).filter_by(wallet=wallet)).scalar_one_or_none()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_wallet():
            raise ApiError(401, "Sign in with your wallet first.")
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_admin(current_wallet()):
            raise ApiError(403, "Only the platform verifier can do this.")
        return fn(*args, **kwargs)

    return login_required(wrapper)


def verified_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        company = company_of(current_wallet())
        if company is None or company.status != "verified":
            raise ApiError(403, "Your company must be verified first.")
        return fn(*args, **kwargs)

    return login_required(wrapper)


def registered_required(fn):
    """A verified or suspended company. Suspension stops new business on-chain, but the company still
    manages its own off-chain records, such as deleting a draft."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        company = company_of(current_wallet())
        if company is None or company.status not in ("verified", "suspended"):
            raise ApiError(403, "Your company must be verified first.")
        return fn(*args, **kwargs)

    return login_required(wrapper)
