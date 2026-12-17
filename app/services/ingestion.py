"""Processing of one ESP32 reading: store it, detect leaks, raise alerts,
queue an automatic valve shut-off and return the command for the device."""
import time
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from flask import current_app

from ..extensions import db
from ..models import Alert, Reading, utcnow
from . import valve
from .leak_detection import LeakSettings, detect_leaks, should_close_valve

VALVE_STATES = ("OPEN", "CLOSED", "UNKNOWN")


class ValidationError(ValueError):
    pass


def _number(data, key, required=True, minimum=0.0):
    value = data.get(key)
    if value is None:
        if required:
            raise ValidationError(f"Missing field: {key}")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{key} must be a number")
    if value < minimum:
        raise ValidationError(f"{key} cannot be negative")
    return float(value)


def validate_payload(data):
    if not isinstance(data, dict):
        raise ValidationError("A JSON object is required")
    clean = {
        "flow_rate": _number(data, "flow_rate"),
        "pressure": _number(data, "pressure"),
        "volume_liters": _number(data, "volume_liters", required=False),
    }
    leak = data.get("leak_sensor", False)
    if not isinstance(leak, bool):
        raise ValidationError("leak_sensor must be true or false")
    clean["leak_sensor"] = leak
    state = data.get("valve_state")
    if state is not None:
        if not isinstance(state, str) or state.upper() not in VALVE_STATES:
            raise ValidationError("valve_state must be OPEN, CLOSED or UNKNOWN")
        state = state.upper()
    clean["valve_state"] = state
    rssi = data.get("rssi")
    clean["rssi"] = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else None
    fw = data.get("firmware")
    clean["firmware"] = str(fw)[:30] if fw is not None else None
    return clean


def _flowing_since(device, now, settings):
    """UTC time the current uninterrupted flow started (None if not flowing)."""
    last_stop = (db.session.query(Reading.recorded_at)
                 .filter(Reading.device_id == device.id, Reading.flow_rate < settings.min_flow_lpm)
                 .order_by(Reading.recorded_at.desc()).first())
    q = db.session.query(Reading.recorded_at).filter(Reading.device_id == device.id)
    if last_stop:
        q = q.filter(Reading.recorded_at > last_stop[0])
    first = q.order_by(Reading.recorded_at.asc()).first()
    return first[0] if first else now


def _volume(device, flow_rate, now, given):
    if given is not None:
        return given
    if device.last_seen_at is None:
        return 0.0
    interval = current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"]
    # Cap the gap so a device that was offline does not count hours of flow.
    seconds = min((now - device.last_seen_at).total_seconds(), max(10, interval * 5))
    return max(seconds, 0) / 60.0 * flow_rate


def _cooldown_active(device, alert_type, now):
    minutes = current_app.config["ALERT_COOLDOWN_MINUTES"]
    return db.session.query(Alert.id).filter(
        Alert.device_id == device.id,
        Alert.alert_type == alert_type,
        Alert.acknowledged.is_(False),
        Alert.created_at >= now - timedelta(minutes=minutes),
    ).first() is not None


def process_reading(device, data):
    started = time.perf_counter()
    payload = validate_payload(data)
    now = utcnow()
    settings = LeakSettings.from_device(device)
    tz = ZoneInfo(current_app.config["TIMEZONE"])
    local_time = now.replace(tzinfo=timezone.utc).astimezone(tz)

    recent = [p for (p,) in db.session.query(Reading.pressure)
              .filter(Reading.device_id == device.id)
              .order_by(Reading.recorded_at.desc()).limit(5)]
    flowing_since = (_flowing_since(device, now, settings)
                     if payload["flow_rate"] >= settings.min_flow_lpm else None)

    findings = detect_leaks(
        flow_rate=payload["flow_rate"], pressure=payload["pressure"],
        leak_sensor=payload["leak_sensor"], settings=settings, local_time=local_time,
        recent_pressures=recent, flowing_since=flowing_since, now=now,
    )

    reading = Reading(
        device_id=device.id,
        flow_rate=payload["flow_rate"],
        pressure=payload["pressure"],
        leak_sensor=payload["leak_sensor"],
        volume_liters=_volume(device, payload["flow_rate"], now, payload["volume_liters"]),
        valve_state=payload["valve_state"],
        leak_detected=bool(findings),
        recorded_at=now,
    )
    db.session.add(reading)
    db.session.flush()

    new_alerts = []
    for f in findings:
        if _cooldown_active(device, f.type, now):
            continue
        alert = Alert(device_id=device.id, reading_id=reading.id, alert_type=f.type,
                      severity=f.severity, message=f.message, created_at=now)
        db.session.add(alert)
        new_alerts.append(alert)

    if payload["valve_state"]:
        device.valve_state = payload["valve_state"]

    if should_close_valve(findings) and device.auto_shutoff and device.valve_state != "CLOSED":
        current = valve.open_command(device)
        if current is None or current.command != "CLOSE":
            reason = "; ".join(f.message for f in findings if f.severity == "critical")
            valve.queue_command(device, "CLOSE", "AUTO", reason=reason[:255])

    command = valve.deliver_command(device)

    device.last_seen_at = now
    if payload["rssi"] is not None:
        device.rssi = payload["rssi"]
    if payload["firmware"]:
        device.firmware_version = payload["firmware"]

    db.session.commit()

    return {
        "reading_id": reading.id,
        "leak_detected": bool(findings),
        "findings": [f.to_dict() for f in findings],
        "new_alert_ids": [a.id for a in new_alerts],
        "command": valve.command_payload(command),
        "valve_state": device.valve_state,
        "next_report_in_s": current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"],
        "processing_ms": round((time.perf_counter() - started) * 1000, 1),
        "server_time": now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
    }
