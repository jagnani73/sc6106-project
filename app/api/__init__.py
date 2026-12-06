"""JSON API under /api. Every state change that matters happens on-chain; these routes hold the
off-chain records and keep them in step with the chain."""

from urllib.parse import urlparse

from flask import Blueprint, jsonify, request

from ..auth import ApiError

bp = Blueprint("api", __name__)


@bp.before_request
def same_origin_writes():
    """Blocks cross-site form posts. Browsers send Origin on POST and DELETE requests."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("Origin") or request.headers.get("Referer")
        if origin and urlparse(origin).netloc != request.host:
            raise ApiError(403, "Cross-site request blocked.")


@bp.errorhandler(ApiError)
def api_error(err: ApiError):
    return jsonify({"error": err.message, **err.extra}), err.status


@bp.errorhandler(413)
def too_large(_err):
    return jsonify({"error": "The upload is too large."}), 413


from . import auth_routes, chain_routes, companies, invoices  # noqa: E402,F401  (registers routes)
