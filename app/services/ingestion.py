"""Processing of one ESP32 reading: store it, detect leaks, check the pump and
the tank, raise alerts, queue an automatic pump stop and return the command for
the device."""
import time
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import and_, or_

from ..extensions import db
from ..models import Alert, Reading, utcnow
from . import leak_estimate, pump, pump_safety
# from . import valve                  # REMOVED HARDWARE: valve (replaced by the pump)
from .leak_detection import CRITICAL, LeakSettings, detect_leaks

VALVE_STATES = ("OPEN", "CLOSED", "UNKNOWN")
PUMP_STATES = ("ON", "OFF", "UNKNOWN")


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
    if minimum is not None and value < minimum:
        raise ValidationError(f"{key} cannot be negative")
    return float(value)


def _first(data, *keys):
    """Name of the first key present in data (new name first, legacy alias after)."""
    for key in keys:
        if data.get(key) is not None:
            return key
    return keys[0]


def validate_payload(data):
    """Board payload (firmware 2.x):
        {"tap_flow_lpm": 2.1, "return_flow_lpm": 6.4, "pressure": 0.27,
         "tap_volume_l": 0.07, "return_volume_l": 0.21, "pump_state": "ON",
         "tank_weight_g": 8150, "rssi": -60, "firmware": "2.0.0"}
    "pressure_fault": true (with "pressure": 0) = the pressure sensor is not connected.
    Required: tap flow and pressure. "flow_rate" / "volume_liters" are still
    accepted as the old names of tap flow / tap volume."""
    if not isinstance(data, dict):
        raise ValidationError("A JSON object is required")
    clean = {
        "flow_rate": _number(data, _first(data, "tap_flow_lpm", "flow_rate")),
        "pressure": _number(data, "pressure"),
        "volume_liters": _number(data, _first(data, "tap_volume_l", "volume_liters"), required=False),
        "return_flow_lpm": _number(data, "return_flow_lpm", required=False),
        "return_volume_l": _number(data, "return_volume_l", required=False),
        # A load cell can read slightly below zero near empty, so negatives are allowed here.
        "tank_weight_g": _number(data, "tank_weight_g", required=False, minimum=None),
    }
    pump = data.get("pump_state")
    if pump is not None:
        if not isinstance(pump, str) or pump.upper() not in PUMP_STATES:
            raise ValidationError("pump_state must be ON, OFF or UNKNOWN")
        pump = pump.upper()
    clean["pump_state"] = pump
    # REMOVED HARDWARE: wetness sensor. The field is ignored if an old board still sends it.
    # leak = data.get("leak_sensor", False)
    # if not isinstance(leak, bool):
    #     raise ValidationError("leak_sensor must be true or false")
    # clean["leak_sensor"] = leak
    clean["leak_sensor"] = False
    # REMOVED HARDWARE: valve. The field is ignored if an old board still sends it.
    # state = data.get("valve_state")
    # if state is not None:
    #     if not isinstance(state, str) or state.upper() not in VALVE_STATES:
    #         raise ValidationError("valve_state must be OPEN, CLOSED or UNKNOWN")
    #     state = state.upper()
    # clean["valve_state"] = state
    clean["valve_state"] = None
    fault = data.get("pressure_fault", False)
    if not isinstance(fault, bool):
        raise ValidationError("pressure_fault must be true or false")
    clean["pressure_fault"] = fault
    reason = data.get("local_stop_reason")
    if reason is not None and not isinstance(reason, str):
        raise ValidationError("local_stop_reason must be text")
    clean["local_stop_reason"] = reason.strip()[:100] if reason else None
    rssi = data.get("rssi")
    clean["rssi"] = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else None
    fw = data.get("firmware")
    clean["firmware"] = str(fw)[:30] if fw is not None else None
    return clean


def _flowing_since(device, now, settings):
    """UTC time the current uninterrupted flow started (None if not flowing)."""
    last_stop = (db.session.query(Reading.recorded_at)
                 .filter(Reading.device_id == device.id, Reading.flow_rate < settings.min_flow_lpm)
                 .order_by(Reading.recorded_at.desc(), Reading.id.desc()).first())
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


HISTORY_WINDOW = timedelta(minutes=10)


def _recent_history(device, now):
    """Readings of the last minutes, newest first (for the pump/tank checks)."""
    return (Reading.query
            .with_entities(Reading.recorded_at, Reading.pump_state, Reading.pressure,
                           Reading.flow_rate, Reading.return_flow_lpm, Reading.tank_weight_g,
                           Reading.volume_liters)
            .filter(Reading.device_id == device.id, Reading.recorded_at >= now - HISTORY_WINDOW)
            .order_by(Reading.recorded_at.desc(), Reading.id.desc())
            .limit(400).all())


def _condition_for_s(history, now, true_now, predicate):
    """Seconds a condition has held without interruption, counting this reading.
    0 if it is false now; otherwise from the oldest reading of the unbroken run."""
    if not true_now:
        return 0.0
    start = now
    for r in history:
        if not predicate(r):
            break
        start = r.recorded_at
    return (now - start).total_seconds()


def _recent_load_cell_l(device, history):
    """Volumes (L) of the last two load cell readings, for the median filter."""
    out = []
    for r in history:
        if r.tank_weight_g is not None:
            out.append(min(max((r.tank_weight_g - device.tank_empty_weight_g) / 1000.0, 0.0),
                           device.tank_capacity_l))
            if len(out) == 2:
                break
    return out


MAX_GAP = timedelta(seconds=30)
CALIBRATION_TIMEOUT = timedelta(minutes=30)
LEAK_READINGS = 40     # readings looked at for one leak estimate
START_READINGS = 3     # skipped after the pump starts: the hoses are still filling


def leak_sample(r):
    """A stored reading (row or Reading) as input for leak_estimate."""
    return leak_estimate.Sample(r.recorded_at.timestamp(), r.pressure, r.flow_rate, r.return_flow_lpm,
                                r.volume_liters or 0.0, r.tank_weight_g)


def _pressure_blind(device, pressure, tap, ret):
    """Water flows but the pressure is exactly 0: the sensor is not connected (the board sends 0 then)."""
    return pressure <= 0 and tap + ret >= device.no_flow_lpm


def calibration_running(device, now):
    return device.leak_cal_started_at is not None and now - device.leak_cal_started_at < CALIBRATION_TIMEOUT


def _leak(device, payload, tap_volume, history, now):
    """Leak estimate for a reading of the rig with the pump running."""
    def delivering(pressure, tap, ret):   # a pump that sucks air is a dry run, not a leak
        return pressure >= device.pump_min_pressure_bar or tap + ret >= device.no_flow_lpm

    if calibration_running(device, now) or not delivering(
            payload["pressure"], payload["flow_rate"], payload["return_flow_lpm"]):
        return leak_estimate.Estimate()
    # Without a valid pressure the pump curve would see a leak that does not exist: use the scale only.
    blind = payload["pressure_fault"] or _pressure_blind(
        device, payload["pressure"], payload["flow_rate"], payload["return_flow_lpm"])
    samples = [leak_estimate.Sample(now.timestamp(), payload["pressure"], payload["flow_rate"],
                                    payload["return_flow_lpm"], tap_volume, payload["tank_weight_g"])]
    newer = now
    for r in history[:LEAK_READINGS]:   # only the current uninterrupted run of the pump
        if (r.pump_state != "ON" or r.return_flow_lpm is None or newer - r.recorded_at > MAX_GAP
                or not delivering(r.pressure, r.flow_rate, r.return_flow_lpm)
                or _pressure_blind(device, r.pressure, r.flow_rate, r.return_flow_lpm) != blind):
            break
        samples.append(leak_sample(r))
        newer = r.recorded_at
    if len(samples) <= LEAK_READINGS:
        del samples[-START_READINGS:]
    if not samples:
        return leak_estimate.Estimate()
    return leak_estimate.evaluate(samples[::-1], None if blind else device.pump_curve, device.leak_scale_usable,
                                  device.leak_warn_lpm, device.leak_alarm_lpm)


def _cooldown_active(device, finding, now):
    """True if this finding should not create an alert now: there is a recent open one, or the user marked
    it as handled a short time ago. Marking does not silence critical findings and local stops: when they
    come again it is something new that the user must see."""
    since = now - timedelta(minutes=current_app.config["ALERT_COOLDOWN_MINUTES"])
    recent = and_(Alert.acknowledged.is_(False), Alert.created_at >= since)
    if finding.severity != CRITICAL and finding.type != "PUMP_LOCAL_STOP":
        recent = or_(recent, Alert.acknowledged_at >= since)
    return db.session.query(Alert.id).filter(
        Alert.device_id == device.id, Alert.alert_type == finding.type, recent).first() is not None


def process_reading(device, data):
    started = time.perf_counter()
    payload = validate_payload(data)
    now = utcnow()
    settings = LeakSettings.from_device(device)
    tz = ZoneInfo(current_app.config["TIMEZONE"])
    local_time = now.replace(tzinfo=timezone.utc).astimezone(tz)

    history = _recent_history(device, now)
    tap_volume = _volume(device, payload["flow_rate"], now, payload["volume_liters"])
    pump_off = payload["pump_state"] == "OFF"
    # The rig reports the return flow too, so its leak is estimated from the water balance
    # (leak_estimate.py) instead of guessed from the pressure alone.
    rig_running = payload["pump_state"] == "ON" and payload["return_flow_lpm"] is not None
    leak = _leak(device, payload, tap_volume, history, now) if rig_running else leak_estimate.Estimate()
    if pump_off:
        # Pump stopped: pressure and both flows fall to ~0 by design. Running the leak
        # rules on that would report every stop as a pressure drop, so they are skipped.
        findings = []
    else:
        # Pressures recorded while the pump was OFF are not a valid baseline. On the rig the
        # PRESSURE_DROP rule is not used: opening the tap lowers the pressure by about 40 %.
        recent = [] if rig_running else [p for (p,) in db.session.query(Reading.pressure)
                  .filter(Reading.device_id == device.id,
                          or_(Reading.pump_state.is_(None), Reading.pump_state != "OFF"))
                  .order_by(Reading.recorded_at.desc(), Reading.id.desc()).limit(5)]
        flowing_since = (_flowing_since(device, now, settings)
                         if payload["flow_rate"] >= settings.min_flow_lpm else None)
        # flow_rate is the TAP flow (sensor 1). The return line flows all the time
        # and is not consumption, so it is not fed to the consumption-based rules.
        findings = detect_leaks(
            flow_rate=payload["flow_rate"], pressure=payload["pressure"],
            leak_sensor=payload["leak_sensor"], settings=settings, local_time=local_time,
            recent_pressures=recent, flowing_since=flowing_since, now=now,
        ) + leak.findings

    leak_findings = findings
    # Below the warning limit the estimate may be a small calibration error, which would add up.
    leak_volume = None
    if leak.flow_lpm is not None:
        leak_volume = _volume(device, leak.flow_lpm, now, None) if leak.flow_lpm >= device.leak_warn_lpm else 0.0
    return_volume = payload["return_volume_l"]
    if return_volume is None and payload["return_flow_lpm"] is not None:
        return_volume = _volume(device, payload["return_flow_lpm"], now, None)

    # Pump and tank checks (Faz 3). Uses the readings of the last few minutes.
    tank = pump_safety.tank_level(device, payload["tank_weight_g"], tap_volume + (leak_volume or 0.0),
                                  _recent_load_cell_l(device, history))
    findings = leak_findings + pump_safety.check(
        payload["pump_state"], payload["pressure"], payload["flow_rate"], payload["return_flow_lpm"],
        device, tank,
        no_pressure_for_s=_condition_for_s(
            history, now, pump_safety.no_pressure(payload["pump_state"], payload["pressure"],
                                                  payload["flow_rate"], payload["return_flow_lpm"], device),
            lambda r: pump_safety.no_pressure(r.pump_state, r.pressure, r.flow_rate, r.return_flow_lpm, device)),
        pressure_while_off_for_s=_condition_for_s(
            history, now, pump_safety.pressure_while_off(payload["pump_state"], payload["pressure"], device),
            lambda r: pump_safety.pressure_while_off(r.pump_state, r.pressure, device)),
        local_stop_reason=payload["local_stop_reason"],
        pressure_fault=payload["pressure_fault"],
    )

    leak_detected = any(f.type != "LEAK_SUSPECTED" for f in leak_findings)
    reading = Reading(
        device_id=device.id,
        flow_rate=payload["flow_rate"],
        pressure=payload["pressure"],
        leak_sensor=payload["leak_sensor"],
        # Consumption = tap water only (sensor 1). Return-line water goes back to the tank.
        volume_liters=tap_volume,
        # valve_state=payload["valve_state"],   # REMOVED HARDWARE: valve
        # LEAK_SUSPECTED can also be a tap that is only just open: an alert, but not "a leak".
        leak_detected=leak_detected,
        recorded_at=now,
        return_flow_lpm=payload["return_flow_lpm"],
        return_volume_l=return_volume,
        pump_state=payload["pump_state"],
        tank_weight_g=payload["tank_weight_g"],
        tank_volume_l=tank.volume_l,
        tank_source=tank.source,
        leak_flow_est_lpm=round(leak.flow_lpm, 2) if leak.flow_lpm is not None else None,
        leak_volume_est_l=leak_volume,
        leak_source=leak.source,
    )
    db.session.add(reading)
    db.session.flush()

    if payload["pump_state"]:
        device.pump_state = payload["pump_state"]
    device.tank_volume_est_l = tank.estimate_l

    new_alerts = []
    for f in findings:
        if _cooldown_active(device, f, now):
            continue
        alert = Alert(device_id=device.id, reading_id=reading.id, alert_type=f.type,
                      severity=f.severity, message=f.message, created_at=now)
        db.session.add(alert)
        new_alerts.append(alert)

    # REMOVED HARDWARE: valve. Kept as a comment, decision in Faz 8.
    # if payload["valve_state"]:
    #     device.valve_state = payload["valve_state"]
    #
    # if should_close_valve(findings) and device.auto_shutoff and device.valve_state != "CLOSED":
    #     current = valve.open_command(device)
    #     if current is None or current.command != "CLOSE":
    #         reason = "; ".join(f.message for f in findings if f.severity == "critical")
    #         valve.queue_command(device, "CLOSE", "AUTO", reason=reason[:255])
    #
    # command = valve.deliver_command(device)

    reasons = pump_safety.stop_reasons(findings, device)
    if reasons:
        pump.stop_automatically(device, "; ".join(reasons))
    command = pump.deliver_command(device)

    device.last_seen_at = now
    if payload["rssi"] is not None:
        device.rssi = payload["rssi"]
    if payload["firmware"]:
        device.firmware_version = payload["firmware"]

    db.session.commit()

    return {
        "reading_id": reading.id,
        "leak_detected": leak_detected,
        "leak_flow_lpm": reading.leak_flow_est_lpm,
        "leak_source": leak.source,
        "findings": [f.to_dict() for f in findings],
        "new_alert_ids": [a.id for a in new_alerts],
        "command": pump.command_payload(command),
        # "valve_state": device.valve_state,   # REMOVED HARDWARE: valve
        "pump_state": device.pump_state,
        "tank_volume_l": round(tank.volume_l, 3) if tank.volume_l is not None else None,
        "tank_source": tank.source,
        "next_report_in_s": current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"],
        "processing_ms": round((time.perf_counter() - started) * 1000, 1),
        "server_time": now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
    }
