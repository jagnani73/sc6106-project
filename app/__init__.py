"""SC6106 invoice financing DApp: Flask app factory."""

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter

from .config import Config
from .extensions import db, migrate
from .models import MAX_ROW_ID, MAX_TOKEN_ID  # importing models also registers the tables with SQLAlchemy


class RowIdConverter(IntegerConverter):
    """`<row_id:name>`: a database id. A larger number matches no route: a 404, or a 405 when a rule for
    another method has the same path (Werkzeug checks the method before the converter)."""

    def __init__(self, url_map):
        super().__init__(url_map, max=MAX_ROW_ID)


class TokenIdConverter(IntegerConverter):
    """`<token_id:name>`: an invoice token id. A larger number matches no route (404)."""

    def __init__(self, url_map):
        super().__init__(url_map, max=MAX_TOKEN_ID)


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in.")

    if app.config.get("BEHIND_PROXY"):
        from werkzeug.middleware.proxy_fix import ProxyFix

        # One proxy hop (Render's), so the sign-in message shows https. The host is NOT taken from
        # X-Forwarded-Host: a phishing server could set it to its own domain, get a sign-in message that
        # names that domain, and pass MetaMask's domain check. Render routes by the real Host header.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    db.init_app(app)
    migrate.init_app(app, db)

    from .chain import init_chain
    from .ratelimit import RateLimiter

    init_chain(app)  # no network call here; tests replace app.extensions["chain"]
    app.extensions["tx_limiter"] = RateLimiter(app.config["TX_RATE_WINDOW"])

    from .api import bp as api_bp
    from .api import http_error_json
    from .auth import ApiError
    from .cli import register_cli
    from .views import bp as views_bp

    app.url_map.converters["row_id"] = RowIdConverter  # before the blueprints add their routes
    app.url_map.converters["token_id"] = TokenIdConverter
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(views_bp)
    register_cli(app)

    from .chain import network_name

    @app.context_processor
    def template_globals():
        return {"network_name": network_name(app.config["CHAIN_ID"])}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        # Other sites cannot frame the app (clickjacking). Same-origin framing is allowed, which lets a tester
        # load pages into narrow frames to check small-screen layouts.
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.errorhandler(ApiError)
    def api_error(err: ApiError):
        return jsonify({"error": err.message, **err.extra}), err.status

    @app.errorhandler(HTTPException)
    def http_error(err: HTTPException):
        """JSON for HTTP errors under /api/ that no API view raised, such as an unknown path (404) or method
        (405). Pages keep the default HTML error. Errors inside API views go to the API blueprint's handler."""
        if request.path.startswith("/api/"):
            return http_error_json(err)
        return err

    return app
