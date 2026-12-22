"""Application configuration, read from environment variables (.env)."""
import os
from datetime import timedelta

from dotenv import load_dotenv
from sqlalchemy.engine import URL

load_dotenv()


def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _mysql_uri():
    """Build the MySQL URI from the same DB_* variables the old backend used."""
    # URL.create escapes special characters in the password (@, /, # ...).
    return URL.create(
        "mysql+mysqlconnector",
        username=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.getenv("DB_NAME", "smart_water_v2"),
        query={"charset": "utf8mb4"},
    )


def _engine_options():
    # Reconnect automatically if MySQL closed an idle connection (helps the uptime goal).
    options = {"pool_pre_ping": True, "pool_recycle": 280}
    # Cloud databases need an encrypted connection: DB_SSL_CA is the file with trusted certificates.
    ca = os.getenv("DB_SSL_CA")
    if ca:
        options["connect_args"] = {"ssl_ca": ca, "ssl_verify_cert": True, "ssl_verify_identity": True}
    return options


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "change-me-too-please-32-chars-min")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=int(os.getenv("JWT_EXPIRES_HOURS", 24)))

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL") or _mysql_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _engine_options()

    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*")

    # Local time zone used for night-flow detection and daily reports.
    TIMEZONE = os.getenv("TIMEZONE", "Europe/Istanbul")

    # A device is "offline" if it has not sent a reading for this many seconds.
    DEVICE_OFFLINE_AFTER_SECONDS = int(os.getenv("DEVICE_OFFLINE_AFTER_SECONDS", 60))
    # How often the ESP32 should send readings (sent to the device in /api/device/config).
    DEVICE_REPORT_INTERVAL_SECONDS = int(os.getenv("DEVICE_REPORT_INTERVAL_SECONDS", 2))

    # Do not create a second alert of the same type for a device within this window.
    ALERT_COOLDOWN_MINUTES = int(os.getenv("ALERT_COOLDOWN_MINUTES", 10))

    # Pump electrical power (W) for the energy report. AW500S 24 V: 22 W (datasheet).
    PUMP_POWER_W = float(os.getenv("PUMP_POWER_W", 22.0))

    # Water price used for savings reports (TRY per cubic metre).
    WATER_PRICE_PER_M3 = float(os.getenv("WATER_PRICE_PER_M3", 40.0))

    # Email notifications (SMTP). Leave MAIL_ENABLED=false to skip sending.
    MAIL_ENABLED = _bool("MAIL_ENABLED", False)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.getenv("MAIL_PORT", 587))
    MAIL_USE_TLS = _bool("MAIL_USE_TLS", True)
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_SENDER = os.getenv("MAIL_SENDER", os.getenv("MAIL_USERNAME", ""))


class TestConfig(Config):
    TESTING = True
    # Tests use in-memory SQLite. Set TEST_DATABASE_URL to run them on an EMPTY MySQL test database.
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    JWT_SECRET_KEY = "test-secret-key-that-is-long-enough-for-hs256"
    MAIL_ENABLED = False
