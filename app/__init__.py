import logging

import click
from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from config import Config
from .extensions import cors, db, jwt


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    jwt.init_app(app)
    origins = app.config["CORS_ORIGINS"]
    cors.init_app(app, resources={r"/api/*": {"origins": origins if origins == "*" else origins.split(",")}})

    from .routes import alerts, auth, dashboard, device_api, devices
    for module in (auth, devices, device_api, alerts, dashboard):
        app.register_blueprint(module.bp)

    @app.get("/")
    def home():
        return jsonify({"message": "Smart Water Conservation System API", "docs": "See README.md", "health": "/api/health"})

    @app.errorhandler(HTTPException)
    def http_error(e):
        return jsonify({"error": e.description}), e.code

    @app.errorhandler(Exception)
    def server_error(e):
        db.session.rollback()
        app.logger.exception("Unhandled error")
        return jsonify({"error": "Internal server error"}), 500

    @jwt.unauthorized_loader
    def missing_token(reason):
        return jsonify({"error": "Login required (Authorization: Bearer <token>)"}), 401

    @jwt.invalid_token_loader
    def bad_token(reason):
        return jsonify({"error": "Invalid token"}), 401

    @jwt.expired_token_loader
    def expired_token(header, payload):
        return jsonify({"error": "Token expired, please log in again"}), 401

    @app.cli.command("init-db")
    def init_db():
        """Create all tables (safe to run more than once)."""
        db.create_all()
        click.echo("Database tables are ready.")

    @app.cli.command("upgrade-db")
    def upgrade_db():
        """Create missing tables and add missing columns. Never drops anything."""
        from .migrations import upgrade
        added = upgrade()
        click.echo("Added columns: " + (", ".join(added) if added else "none (schema is up to date)"))

    return app
