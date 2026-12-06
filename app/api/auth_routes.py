from flask import jsonify, request, session

from ..auth import (ApiError, build_sign_in_message, company_of, current_wallet, is_admin, normalise_wallet,
                    verify_sign_in)
from . import bp
from .serialize import company_json


def me_json(wallet: str | None) -> dict:
    company = company_of(wallet)
    return {
        "wallet": wallet,
        "isAdmin": is_admin(wallet),
        "company": company_json(company, full=True) if company else None,
    }


@bp.post("/auth/nonce")
def auth_nonce():
    body = request.get_json(silent=True) or {}
    return jsonify(build_sign_in_message(normalise_wallet(body.get("address"))))


@bp.post("/auth/verify")
def auth_verify():
    body = request.get_json(silent=True) or {}
    wallet = verify_sign_in(body.get("signature"))
    return jsonify(me_json(wallet))


@bp.post("/auth/logout")
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


@bp.get("/me")
def me():
    wallet = current_wallet()
    if not wallet:
        raise ApiError(401, "Not signed in.")
    return jsonify(me_json(wallet))
