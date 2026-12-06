"""JSON API under /api. Every state change that matters happens on-chain; these routes hold the
off-chain records and keep them in step with the chain."""

from urllib.parse import urlparse

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import HTTPException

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


def http_error_json(err: HTTPException):
    """An HTTP error as JSON. Keeps its headers, such as Allow on a 405, except the HTML content type."""
    headers = [(name, value) for name, value in err.get_headers() if name.lower() != "content-type"]
    return jsonify({"error": err.description}), err.code, headers


@bp.errorhandler(Exception)
def unexpected_error(err: Exception):
    """Page scripts read every API error as JSON, so no API error may fall through to an HTML page."""
    if isinstance(err, HTTPException):
        return http_error_json(err)
    current_app.logger.exception("Unhandled error in %s %s", request.method, request.path)
    return jsonify({"error": "The server hit an unexpected error. Try again shortly."}), 500


from . import auth_routes, chain_routes, companies, invoices  # noqa: E402,F401  (registers routes)
