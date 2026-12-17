"""Database models. Times are stored in UTC."""
import hashlib
import secrets
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    # Naive UTC datetime, so MySQL DATETIME and SQLite behave the same.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    notify_email = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    devices = db.relationship("Device", back_populates="owner", cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "notify_email": self.notify_email,
            "created_at": iso(self.created_at),
        }


class Device(db.Model):
    """One ESP32 node with a flow sensor, pressure sensor and valve."""

    __tablename__ = "devices"

    id = db.Column(db.Integer, primary_key=True)
    device_uid = db.Column(db.String(50), unique=True, nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    location = db.Column(db.String(150))
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    api_key_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)

    # Valve
    valve_state = db.Column(db.String(10), default="OPEN", nullable=False)  # OPEN / CLOSED / UNKNOWN
    auto_shutoff = db.Column(db.Boolean, default=True, nullable=False)

    # Leak detection settings (per device)
    max_flow_lpm = db.Column(db.Float, default=20.0, nullable=False)
    min_pressure_bar = db.Column(db.Float, default=1.0, nullable=False)
    pressure_drop_percent = db.Column(db.Float, default=30.0, nullable=False)
    continuous_flow_minutes = db.Column(db.Integer, default=30, nullable=False)
    min_flow_lpm = db.Column(db.Float, default=0.2, nullable=False)
    night_start_hour = db.Column(db.Integer, default=1, nullable=False)
    night_end_hour = db.Column(db.Integer, default=5, nullable=False)
    night_flow_lpm = db.Column(db.Float, default=0.5, nullable=False)

    # Reports
    baseline_daily_liters = db.Column(db.Float)  # usage before the system; null = not set

    last_seen_at = db.Column(db.DateTime)
    firmware_version = db.Column(db.String(30))
    rssi = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    owner = db.relationship("User", back_populates="devices")

    SETTINGS = (
        "auto_shutoff", "max_flow_lpm", "min_pressure_bar", "pressure_drop_percent",
        "continuous_flow_minutes", "min_flow_lpm", "night_start_hour", "night_end_hour",
        "night_flow_lpm", "baseline_daily_liters",
    )

    @staticmethod
    def new_api_key():
        return "swk_" + secrets.token_urlsafe(32)

    def set_api_key(self, key):
        self.api_key_hash = hash_api_key(key)

    def settings_dict(self):
        return {k: getattr(self, k) for k in self.SETTINGS}

    def to_dict(self, offline_after_seconds=60):
        online = bool(
            self.last_seen_at
            and (utcnow() - self.last_seen_at).total_seconds() <= offline_after_seconds
        )
        return {
            "id": self.id,
            "device_uid": self.device_uid,
            "name": self.name,
            "location": self.location,
            "valve_state": self.valve_state,
            "online": online,
            "last_seen_at": iso(self.last_seen_at),
            "firmware_version": self.firmware_version,
            "rssi": self.rssi,
            "settings": self.settings_dict(),
            "created_at": iso(self.created_at),
        }


class Reading(db.Model):
    __tablename__ = "sensor_readings"
    __table_args__ = (db.Index("ix_readings_device_time", "device_id", "recorded_at"),)

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id"), nullable=False)
    flow_rate = db.Column(db.Float, nullable=False)        # litres per minute
    pressure = db.Column(db.Float, nullable=False)         # bar
    leak_sensor = db.Column(db.Boolean, default=False, nullable=False)
    volume_liters = db.Column(db.Float, default=0.0, nullable=False)  # water used since previous reading
    valve_state = db.Column(db.String(10))
    leak_detected = db.Column(db.Boolean, default=False, nullable=False)
    recorded_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "device_id": self.device_id,
            "flow_rate": self.flow_rate,
            "pressure": self.pressure,
            "leak_sensor": self.leak_sensor,
            "volume_liters": round(self.volume_liters, 3),
            "valve_state": self.valve_state,
            "leak_detected": self.leak_detected,
            "recorded_at": iso(self.recorded_at),
        }


class Alert(db.Model):
    __tablename__ = "alerts"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id"), nullable=False, index=True)
    reading_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"),
                           db.ForeignKey("sensor_readings.id"))
    alert_type = db.Column(db.String(40), nullable=False)  # see leak_detection.RULES
    severity = db.Column(db.String(10), nullable=False)    # critical / warning / info
    message = db.Column(db.String(255), nullable=False)
    acknowledged = db.Column(db.Boolean, default=False, nullable=False)
    acknowledged_at = db.Column(db.DateTime)
    email_sent = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    device = db.relationship("Device")

    def to_dict(self):
        return {
            "id": self.id,
            "device_id": self.device_id,
            "device_name": self.device.name if self.device else None,
            "reading_id": self.reading_id,
            "type": self.alert_type,
            "severity": self.severity,
            "message": self.message,
            "acknowledged": self.acknowledged,
            "acknowledged_at": iso(self.acknowledged_at),
            "email_sent": self.email_sent,
            "created_at": iso(self.created_at),
        }


class ValveCommand(db.Model):
    """A command for the valve. Flow: PENDING -> SENT (delivered to ESP32) -> EXECUTED / FAILED."""

    __tablename__ = "valve_commands"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id"), nullable=False, index=True)
    command = db.Column(db.String(10), nullable=False)  # OPEN / CLOSE
    source = db.Column(db.String(10), nullable=False)   # AUTO / MANUAL
    reason = db.Column(db.String(255))
    status = db.Column(db.String(10), default="PENDING", nullable=False)
    requested_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    sent_at = db.Column(db.DateTime)
    executed_at = db.Column(db.DateTime)

    def to_dict(self):
        return {
            "id": self.id,
            "device_id": self.device_id,
            "command": self.command,
            "source": self.source,
            "reason": self.reason,
            "status": self.status,
            "created_at": iso(self.created_at),
            "sent_at": iso(self.sent_at),
            "executed_at": iso(self.executed_at),
        }
