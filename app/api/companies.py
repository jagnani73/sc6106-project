"""Company onboarding. A company applies off-chain. The verifier then calls registerCompany on-chain
from the admin page, and the CompanyRegistered event marks the company verified and sets its name."""

import re

from flask import jsonify, request
from sqlalchemy import select
from web3 import Web3

from ..auth import ApiError, admin_required, company_of, current_wallet, is_admin, login_required, normalise_wallet
from ..extensions import db
from ..models import Company
from . import bp
from .serialize import company_json

# Singapore UEN formats: business (8 digits + letter), local company (9 digits + letter),
# and other entities (T/S/R + 2 digits + 2 letters + 4 digits + letter).
UEN_RE = re.compile(r"^([0-9]{8}[A-Z]|[0-9]{9}[A-Z]|[TSR][0-9]{2}[A-Z]{2}[0-9]{4}[A-Z])$")  # ASCII digits only
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def uen_hash(uen: str) -> str:
    return Web3.keccak(text=uen).to_0x_hex()


@bp.post("/companies")
@login_required
def apply_company():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    uen = str(body.get("uen", "")).strip().upper()
    email = str(body.get("email", "")).strip()
    if not 2 <= len(name) <= 200:
        raise ApiError(400, "Enter the registered company name.")
    if not UEN_RE.match(uen):
        raise ApiError(400, "Enter a valid Singapore UEN, for example 201912345A.")
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ApiError(400, "Enter a valid contact email.")

    wallet = current_wallet()
    company = company_of(wallet)
    if company and company.status == "pending":
        # The verifier registers the details it reviewed. An edit during the review could put other details
        # on-chain than the ones the verifier checked.
        raise ApiError(409, "Your application is under review, so it cannot change now. If it is wrong, ask the "
                            "verifier to reject it; you can then correct it and apply again.")
    if company and company.status != "rejected":
        raise ApiError(409, "Your company is already verified. Contact the verifier to change its details.")
    # Pending applications may share a UEN, so nobody can block the real owner by applying first. The
    # verifier picks one; registering it on-chain rejects the others. A verified UEN stays taken.
    registered = db.session.execute(
        select(Company).where(Company.uen_hash == uen_hash(uen), Company.wallet != wallet,
                              Company.status.in_(("verified", "suspended")))
    ).scalar()
    if registered:
        raise ApiError(409, "This UEN is already verified for another wallet. Contact the verifier.")

    if company is None:
        company = Company(wallet=wallet)
        db.session.add(company)
    company.name, company.uen, company.uen_hash, company.email = name, uen, uen_hash(uen), email
    company.financier = body.get("financier") is True  # a request; the verifier decides on-chain
    company.status, company.review_note = "pending", None
    db.session.commit()
    return jsonify(company_json(company, full=True)), 201


@bp.get("/companies")
@login_required
def list_companies():
    """Verified companies for everyone signed in (to pick a buyer). All companies for the verifier."""
    status = request.args.get("status")
    query = select(Company).order_by(Company.applied_at.desc())
    admin = is_admin(current_wallet())
    if not admin:
        query = query.where(Company.status == "verified")
    elif status:
        query = query.where(Company.status == status)
    companies = db.session.execute(query).scalars().all()
    return jsonify([company_json(c, full=admin) for c in companies])


@bp.post("/companies/<wallet>/reject")
@admin_required
def reject_company(wallet):
    company = company_of(normalise_wallet(wallet))
    if company is None:
        raise ApiError(404, "No such company.")
    if company.status != "pending":
        raise ApiError(409, "Only pending applications can be rejected. Suspend verified companies on-chain.")
    note = str((request.get_json(silent=True) or {}).get("note", "")).strip()[:500]
    company.status, company.review_note = "rejected", note or "Rejected by the verifier."
    db.session.commit()
    return jsonify(company_json(company, full=True))
