"""Production entry point (gunicorn wsgi:app).
On start it creates the database and missing tables, and adds missing columns
(additive only, see app/migrations.py)."""
import logging
import secrets

from app import create_app
from app.extensions import db
from app.migrations import create_database, upgrade
from config import Config

DEFAULT_KEYS = ("", "change-me", "change-me-too-please-32-chars-min")

if Config.JWT_SECRET_KEY in DEFAULT_KEYS:
    # The default is public in the source code, so anyone could forge a login with it.
    Config.JWT_SECRET_KEY = secrets.token_hex(32)
    logging.warning("JWT_SECRET_KEY is not set: using a random key, so users must log in again after a restart.")

app = create_app()
with app.app_context():
    create_database()
    upgrade()
    db.engine.dispose()  # workers must open their own connections
