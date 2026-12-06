"""SC6106 invoice financing DApp: Flask app factory."""

from flask import Flask, jsonify

from .config import Config
from .extensions import db, migrate


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in.")
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        raise RuntimeError("DATABASE_URL is not set.")

    db.init_app(app)
    migrate.init_app(app, db)
    from . import models  # noqa: F401  (registers the tables with SQLAlchemy)

    from .chain import init_chain

    init_chain(app)  # no network call here; tests replace app.extensions["chain"]

    from .api import bp as api_bp
    from .auth import ApiError
    from .cli import register_cli
    from .views import bp as views_bp

    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(views_bp)
    register_cli(app)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.errorhandler(ApiError)
    def api_error(err: ApiError):
        return jsonify({"error": err.message, **err.extra}), err.status

    return app
