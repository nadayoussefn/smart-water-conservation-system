"""Database models. Times are stored in UTC."""
import hashlib
import json
import secrets
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    # Naive UTC datetime, so MySQL DATETIME and SQLite behave the same.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def _round(value, digits):
    return round(value, digits) if value is not None else None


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
    """One ESP32 node: tap flow sensor, return-line flow sensor, pressure sensor,
    AW500S pump (on/off) and optionally a load cell under the tank."""

    __tablename__ = "devices"

    id = db.Column(db.Integer, primary_key=True)
    device_uid = db.Column(db.String(50), unique=True, nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    location = db.Column(db.String(150))
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    api_key_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)

    # Valve: REMOVED HARDWARE (replaced by the pump). The columns stay because they
    # are NOT NULL in existing MySQL tables; nothing uses them any more. Decision in Faz 8.
    valve_state = db.Column(db.String(10), default="OPEN", nullable=False)  # OPEN / CLOSED / UNKNOWN
    auto_shutoff = db.Column(db.Boolean, default=True, nullable=False)

    # Pump (AW500S, 2-wire, on/off only). server_default lets the migration add
    # these NOT NULL columns to tables that already contain rows.
    pump_state = db.Column(db.String(10), default="UNKNOWN", server_default="UNKNOWN",
                           nullable=False)  # ON / OFF / UNKNOWN (as last reported by the board)
    auto_pump_stop = db.Column(db.Boolean, default=True, server_default=db.text("1"), nullable=False)
    dry_run_protection = db.Column(db.Boolean, default=True, server_default=db.text("1"), nullable=False)
    dry_run_seconds = db.Column(db.Integer, default=6, server_default="6", nullable=False)
    # Pump ON but pressure below this (and no flow) = dry run / pump not running.
    pump_min_pressure_bar = db.Column(db.Float, default=0.05, server_default="0.05", nullable=False)
    # Pump OFF but pressure still above this = pump did not stop.
    pump_off_max_pressure_bar = db.Column(db.Float, default=0.08, server_default="0.08", nullable=False)
    # Flow below this counts as "no flow" for the pump checks (YF-S201 reads 0 below ~1 L/min).
    no_flow_lpm = db.Column(db.Float, default=0.5, server_default="0.5", nullable=False)

    # Tank (the rig uses a 5 L jug, set by tools/register_device.py). Scenario A = estimate, scenario B = load cell.
    water_destination = db.Column(db.String(10), default="unknown", server_default="unknown",
                                  nullable=False)  # tank / container / unknown
    tank_capacity_l = db.Column(db.Float, default=10.0, server_default="10", nullable=False)
    tank_min_l = db.Column(db.Float, default=1.5, server_default="1.5", nullable=False)
    tank_level_source = db.Column(db.String(10), default="estimate", server_default="estimate",
                                  nullable=False)  # estimate / load_cell
    tank_empty_weight_g = db.Column(db.Float, default=0.0, server_default="0", nullable=False)
    tank_mismatch_l = db.Column(db.Float, default=1.0, server_default="1", nullable=False)
    tank_volume_est_l = db.Column(db.Float)  # scenario A running estimate; null = not tracked

    # Leak detection settings (per device)
    max_flow_lpm = db.Column(db.Float, default=20.0, nullable=False)
    # 0 = LOW_PRESSURE rule off for new devices: the AW500S tops out at ~0.5 bar, so the old
    # 1.0 bar default warned on every reading. Set a real value after calibration (Faz 5).
    min_pressure_bar = db.Column(db.Float, default=0.0, nullable=False)
    pressure_drop_percent = db.Column(db.Float, default=30.0, nullable=False)
    continuous_flow_minutes = db.Column(db.Integer, default=30, nullable=False)
    min_flow_lpm = db.Column(db.Float, default=0.2, nullable=False)
    night_start_hour = db.Column(db.Integer, default=1, nullable=False)
    night_end_hour = db.Column(db.Integer, default=5, nullable=False)
    night_flow_lpm = db.Column(db.Float, default=0.5, nullable=False)

    # Leak estimate for the rig (services/leak_estimate.py)
    leak_warn_lpm = db.Column(db.Float, default=0.6, server_default="0.6", nullable=False)
    leak_alarm_lpm = db.Column(db.Float, default=1.4, server_default="1.4", nullable=False)
    pump_curve_json = db.Column(db.Text)          # result of the leak calibration; null = not calibrated
    leak_cal_started_at = db.Column(db.DateTime)  # set while a calibration is running

    # Reports
    baseline_daily_liters = db.Column(db.Float)  # usage before the system; null = not set

    last_seen_at = db.Column(db.DateTime)
    firmware_version = db.Column(db.String(30))
    rssi = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    owner = db.relationship("User", back_populates="devices")

    SETTINGS = (
        # "auto_shutoff",   # REMOVED HARDWARE: valve; see auto_pump_stop
        "max_flow_lpm", "min_pressure_bar", "pressure_drop_percent",
        "continuous_flow_minutes", "min_flow_lpm", "night_start_hour", "night_end_hour",
        "night_flow_lpm", "baseline_daily_liters",
        # pump
        "auto_pump_stop", "dry_run_protection", "dry_run_seconds", "pump_min_pressure_bar",
        "pump_off_max_pressure_bar", "no_flow_lpm",
        # tank
        "water_destination", "tank_capacity_l", "tank_min_l", "tank_level_source",
        "tank_empty_weight_g", "tank_mismatch_l",
        # leak estimate
        "leak_warn_lpm", "leak_alarm_lpm",
    )

    @property
    def pump_curve(self):
        return json.loads(self.pump_curve_json) if self.pump_curve_json else None

    @pump_curve.setter
    def pump_curve(self, curve):
        self.pump_curve_json = json.dumps(curve) if curve else None

    @property
    def leak_scale_usable(self):
        """The load cell can measure the leak only if tap and leak water leave the tank for good."""
        return self.tank_level_source == "load_cell" and self.water_destination == "container"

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
            # "valve_state": self.valve_state,   # REMOVED HARDWARE: valve
            "pump_state": self.pump_state,
            "tank_volume_est_l": self.tank_volume_est_l,
            "leak_calibrated": self.pump_curve_json is not None,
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
    flow_rate = db.Column(db.Float, nullable=False)        # TAP flow, litres per minute (sensor 1)
    pressure = db.Column(db.Float, nullable=False)         # bar, at the pump outlet
    # Wetness sensor: REMOVED HARDWARE. Column kept (NOT NULL in MySQL), always False. Decision in Faz 8.
    leak_sensor = db.Column(db.Boolean, default=False, nullable=False)
    volume_liters = db.Column(db.Float, default=0.0, nullable=False)  # TAP water used since previous reading
    # Valve: REMOVED HARDWARE. Column kept, no longer written. Decision in Faz 8.
    valve_state = db.Column(db.String(10))
    leak_detected = db.Column(db.Boolean, default=False, nullable=False)
    recorded_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    # Hardware integration (all nullable so old rows stay valid)
    return_flow_lpm = db.Column(db.Float)      # return line to the tank (sensor 2)
    return_volume_l = db.Column(db.Float)      # return-line water since previous reading (not consumption)
    pump_state = db.Column(db.String(10))      # ON / OFF / UNKNOWN as reported by the board
    tank_weight_g = db.Column(db.Float)        # scenario B: load cell reading
    tank_volume_l = db.Column(db.Float)        # tank volume used for this reading (measured or estimated)
    tank_source = db.Column(db.String(10))     # load_cell / estimate / null
    leak_flow_est_lpm = db.Column(db.Float)    # estimated leak flow; null = unknown (not calibrated, pump off)
    leak_volume_est_l = db.Column(db.Float)    # estimated leak volume since previous reading
    leak_source = db.Column(db.String(10))     # scale / curve / null

    def to_dict(self):
        return {
            "id": self.id,
            "device_id": self.device_id,
            "flow_rate": self.flow_rate,
            "tap_flow_lpm": self.flow_rate,
            "return_flow_lpm": self.return_flow_lpm,
            "pressure": self.pressure,
            # "leak_sensor": self.leak_sensor,   # REMOVED HARDWARE: wetness sensor
            "volume_liters": round(self.volume_liters, 3),
            "return_volume_l": _round(self.return_volume_l, 3),
            # "valve_state": self.valve_state,   # REMOVED HARDWARE: valve
            "pump_state": self.pump_state,
            "tank_weight_g": self.tank_weight_g,
            "tank_volume_l": _round(self.tank_volume_l, 3),
            "tank_source": self.tank_source,
            "leak_flow_est_lpm": self.leak_flow_est_lpm,
            "leak_volume_est_l": _round(self.leak_volume_est_l, 3),
            "leak_source": self.leak_source,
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
    """REMOVED HARDWARE (valve). The model stays so old rows can still be read and
    deleted together with their device. New code uses PumpCommand. Decision in Faz 8.

    A command for the valve. Flow: PENDING -> SENT (delivered to ESP32) -> EXECUTED / FAILED."""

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


class PumpCommand(db.Model):
    """A command for the pump (AW500S, on/off).
    Flow: PENDING -> SENT (delivered to ESP32) -> EXECUTED / FAILED, SUPERSEDED by a newer command,
    or EXPIRED (an ON that was not confirmed in time)."""

    __tablename__ = "pump_commands"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id"), nullable=False, index=True)
    command = db.Column(db.String(10), nullable=False)  # ON / OFF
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
