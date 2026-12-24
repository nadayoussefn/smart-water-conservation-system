"""Endpoints for the mobile/web app (JWT login required)."""
import re
from datetime import timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from ..extensions import db
from ..models import Alert, Device, PumpCommand, Reading, ValveCommand, iso, utcnow
from ..services import leak_estimate, pump
from ..services.ingestion import calibration_running, leak_sample
# from ..services import valve        # REMOVED HARDWARE: valve (replaced by the pump)
from ..services.reports import chart_series, consumption_report, pump_runtime, uptime
from .common import error, json_body, owned_device, pagination, parse_time

bp = Blueprint("devices", __name__, url_prefix="/api/devices")
UID_RE = re.compile(r"^[A-Za-z0-9_\-:.]{1,50}$")

SETTING_RULES = {
    # "auto_shutoff": (bool, None, None),   # REMOVED HARDWARE: valve; see auto_pump_stop
    "max_flow_lpm": (float, 0.1, 500),
    "min_pressure_bar": (float, 0, 20),
    "pressure_drop_percent": (float, 1, 100),
    "continuous_flow_minutes": (int, 1, 1440),
    "min_flow_lpm": (float, 0, 50),
    "night_start_hour": (int, 0, 23),
    "night_end_hour": (int, 0, 23),
    "night_flow_lpm": (float, 0, 50),
    "baseline_daily_liters": (float, 0, 1_000_000),
    # pump
    "auto_pump_stop": (bool, None, None),
    "dry_run_protection": (bool, None, None),
    "dry_run_seconds": (int, 2, 600),
    "pump_min_pressure_bar": (float, 0, 12),
    "pump_off_max_pressure_bar": (float, 0, 12),
    "no_flow_lpm": (float, 0, 30),
    # tank
    "water_destination": (("tank", "container", "unknown"), None, None),
    "tank_capacity_l": (float, 0.1, 1000),
    "tank_min_l": (float, 0, 1000),
    "tank_level_source": (("estimate", "load_cell"), None, None),
    "tank_empty_weight_g": (float, -100_000, 100_000),
    "tank_mismatch_l": (float, 0.05, 1000),
    # leak estimate
    "leak_warn_lpm": (float, 0.3, 100),
    "leak_alarm_lpm": (float, 0.3, 100),
}


def _offline_after():
    return current_app.config["DEVICE_OFFLINE_AFTER_SECONDS"]


def _apply_settings(device, data):
    for key, (kind, lo, hi) in SETTING_RULES.items():
        if key not in data:
            continue
        value = data[key]
        if key == "baseline_daily_liters" and value is None:
            device.baseline_daily_liters = None
            continue
        if isinstance(kind, tuple):  # one of fixed words
            if not isinstance(value, str) or value.lower() not in kind:
                raise ValueError(f"{key} must be one of: {', '.join(kind)}")
            value = value.lower()
        elif kind is bool:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number")
            if kind is int and int(value) != value:
                raise ValueError(f"{key} must be a whole number")
            if not lo <= value <= hi:
                raise ValueError(f"{key} must be between {lo} and {hi}")
            value = kind(value)
        setattr(device, key, value)


@bp.get("")
@jwt_required()
def list_devices():
    devices = Device.query.filter_by(owner_id=int(get_jwt_identity())).order_by(Device.id).all()
    return jsonify({"total": len(devices), "devices": [d.to_dict(_offline_after()) for d in devices]})


@bp.post("")
@jwt_required()
def create_device():
    """Register an ESP32. The API key is shown only once: flash it to the board."""
    data = json_body()
    if data is None:
        return error("A JSON object is required")
    uid = str(data.get("device_uid", "")).strip()
    name = str(data.get("name", "")).strip() or uid
    if not UID_RE.match(uid):
        return error("device_uid is required (letters, digits, - _ : . up to 50 chars), e.g. the ESP32 MAC")
    if Device.query.filter_by(device_uid=uid).first():
        return error("A device with this device_uid already exists", 409)
    key = Device.new_api_key()
    device = Device(device_uid=uid, name=name[:100], location=(data.get("location") or None),
                    owner_id=int(get_jwt_identity()))
    device.set_api_key(key)
    try:
        _apply_settings(device, data.get("settings") or {})
    except ValueError as e:
        return error(str(e))
    db.session.add(device)
    db.session.commit()
    return jsonify({"device": device.to_dict(_offline_after()), "api_key": key,
                    "note": "Save this api_key now; it cannot be shown again."}), 201


@bp.get("/<int:device_id>")
@jwt_required()
def get_device(device_id):
    device = owned_device(device_id)
    latest = (Reading.query.filter_by(device_id=device.id)
              .order_by(Reading.recorded_at.desc(), Reading.id.desc()).first())
    body = device.to_dict(_offline_after())
    body["latest_reading"] = latest.to_dict() if latest else None
    body["open_alerts"] = Alert.query.filter_by(device_id=device.id, acknowledged=False).count()
    return jsonify(body)


@bp.patch("/<int:device_id>")
@jwt_required()
def update_device(device_id):
    device = owned_device(device_id)
    data = json_body()
    if data is None:
        return error("A JSON object is required")
    if "name" in data:
        name = str(data["name"]).strip()
        if not name:
            return error("name cannot be empty")
        device.name = name[:100]
    if "location" in data:
        device.location = (str(data["location"]).strip() or None) if data["location"] is not None else None
    try:
        _apply_settings(device, data.get("settings", data))
    except ValueError as e:
        return error(str(e))
    db.session.commit()
    return jsonify(device.to_dict(_offline_after()))


@bp.delete("/<int:device_id>")
@jwt_required()
def delete_device(device_id):
    device = owned_device(device_id)
    Alert.query.filter_by(device_id=device.id).delete()
    ValveCommand.query.filter_by(device_id=device.id).delete()  # old rows of the removed valve
    PumpCommand.query.filter_by(device_id=device.id).delete()
    Reading.query.filter_by(device_id=device.id).delete()
    db.session.delete(device)
    db.session.commit()
    return jsonify({"message": "Device and its data deleted"})


@bp.post("/<int:device_id>/rotate-key")
@jwt_required()
def rotate_key(device_id):
    device = owned_device(device_id)
    key = Device.new_api_key()
    device.set_api_key(key)
    db.session.commit()
    return jsonify({"api_key": key, "note": "The old key stops working now."})


# REMOVED HARDWARE: valve endpoints, replaced by /pump and /pump-commands. Decision in Faz 8.
# @bp.post("/<int:device_id>/valve")
# @jwt_required()
# def control_valve(device_id):
#     """Manual valve control from the app: {"action": "OPEN"} or {"action": "CLOSE"}."""
#     device = owned_device(device_id)
#     data = json_body() or {}
#     action = str(data.get("action", "")).upper()
#     if action not in valve.VALID_COMMANDS:
#         return error("action must be OPEN or CLOSE")
#     cmd = valve.queue_command(device, action, "MANUAL", reason=data.get("reason") or "Manual control from app",
#                               user_id=int(get_jwt_identity()))
#     db.session.commit()
#     return jsonify({"message": "Command queued; the device will run it on its next report",
#                     "command": cmd.to_dict()}), 202
#
#
# @bp.get("/<int:device_id>/valve-commands")
# @jwt_required()
# def list_valve_commands(device_id):
#     device = owned_device(device_id)
#     limit, offset = pagination(50, 500)
#     q = ValveCommand.query.filter_by(device_id=device.id)
#     total = q.count()
#     items = q.order_by(ValveCommand.id.desc()).offset(offset).limit(limit).all()
#     return jsonify({"total": total, "valve_commands": [c.to_dict() for c in items]})


@bp.post("/<int:device_id>/pump")
@jwt_required()
def control_pump(device_id):
    """Manual pump control from the app: {"action": "ON"} or {"action": "OFF"}."""
    device = owned_device(device_id)
    data = json_body() or {}
    action = str(data.get("action", "")).upper()
    if action not in pump.VALID_COMMANDS:
        return error("action must be ON or OFF")
    cmd = pump.queue_command(device, action, "MANUAL", reason=data.get("reason") or "Manual control from app",
                             user_id=int(get_jwt_identity()))
    db.session.commit()
    return jsonify({"message": "Command queued; the device will run it on its next report",
                    "command": cmd.to_dict()}), 202


@bp.get("/<int:device_id>/pump-commands")
@jwt_required()
def list_pump_commands(device_id):
    device = owned_device(device_id)
    limit, offset = pagination(50, 500)
    q = PumpCommand.query.filter_by(device_id=device.id)
    total = q.count()
    items = q.order_by(PumpCommand.id.desc()).offset(offset).limit(limit).all()
    return jsonify({"total": total, "pump_commands": [c.to_dict() for c in items]})


@bp.post("/<int:device_id>/tank")
@jwt_required()
def set_tank(device_id):
    """Scenario A (estimate): tell the server how much water is in the tank, e.g. after
    filling it: {"volume_l": 10}. {"volume_l": null} stops tracking the estimate."""
    device = owned_device(device_id)
    data = json_body()
    if data is None or "volume_l" not in data:
        return error('Send {"volume_l": <litres>} or {"volume_l": null}')
    value = data["volume_l"]
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return error("volume_l must be a number or null")
        if not 0 <= value <= device.tank_capacity_l:
            return error(f"volume_l must be between 0 and {device.tank_capacity_l:g}")
        value = float(value)
    device.tank_volume_est_l = value
    db.session.commit()
    return jsonify({"tank_volume_est_l": device.tank_volume_est_l,
                    "tank_capacity_l": device.tank_capacity_l,
                    "tank_level_source": device.tank_level_source,
                    "water_destination": device.water_destination})


def _calibration_samples(device):
    rows = (Reading.query.filter(Reading.device_id == device.id, Reading.recorded_at >= device.leak_cal_started_at,
                                 Reading.pump_state == "ON", Reading.return_flow_lpm.isnot(None),
                                 Reading.pressure >= device.pump_min_pressure_bar)
            .order_by(Reading.recorded_at, Reading.id).limit(2000))
    return [leak_sample(r) for r in rows]


def _calibration_state(device):
    running = calibration_running(device, utcnow())
    body = {"calibrated": device.pump_curve_json is not None, "curve": device.pump_curve,
            "running": running, "started_at": iso(device.leak_cal_started_at) if running else None}
    if running:
        samples = _calibration_samples(device)
        body["readings"] = len(samples)
        body["pressure_min"] = min((s.pressure for s in samples), default=None)
        body["pressure_max"] = max((s.pressure for s in samples), default=None)
    return body


@bp.get("/<int:device_id>/leak-calibration")
@jwt_required()
def get_leak_calibration(device_id):
    return jsonify(_calibration_state(owned_device(device_id)))


@bp.post("/<int:device_id>/leak-calibration")
@jwt_required()
def leak_calibration(device_id):
    """Measure how much water the pump delivers at each pressure. {"action": ...}
    "start":  close the leak tap, run the pump, then hold the tap closed / half open / open for ~40 s each
    "finish": fit the readings since "start" and use the result
    "cancel": stop without a result (an earlier calibration stays)      "clear": forget the calibration
    No leak is reported while a calibration is running (30 minutes at most)."""
    device = owned_device(device_id)
    action = (json_body() or {}).get("action")
    if action == "start":
        device.leak_cal_started_at = utcnow()
    elif action == "cancel":
        device.leak_cal_started_at = None
    elif action == "clear":
        device.leak_cal_started_at = None
        device.pump_curve = None
    elif action == "finish":
        if not calibration_running(device, utcnow()):
            return error("No calibration is running", 409)
        try:
            curve = leak_estimate.fit_curve(_calibration_samples(device))
        except leak_estimate.CalibrationError as e:
            return error(str(e))   # still running: more readings can be added
        curve["calibrated_at"] = iso(utcnow())
        device.pump_curve = curve
        device.leak_cal_started_at = None
    else:
        return error("action must be start, finish, cancel or clear")
    db.session.commit()
    return jsonify(_calibration_state(device))


@bp.get("/<int:device_id>/readings")
@jwt_required()
def list_readings(device_id):
    """?limit=100&offset=0&since=2026-12-01T00:00:00Z&until=... (newest first)"""
    device = owned_device(device_id)
    limit, offset = pagination(100, 2000)
    q = Reading.query.filter_by(device_id=device.id)
    since = parse_time(request.args.get("since"), "since")
    until = parse_time(request.args.get("until"), "until")
    if since:
        q = q.filter(Reading.recorded_at >= since)
    if until:
        q = q.filter(Reading.recorded_at <= until)
    total = q.count()
    items = q.order_by(Reading.recorded_at.desc(), Reading.id.desc()).offset(offset).limit(limit).all()
    return jsonify({"total": total, "limit": limit, "offset": offset,
                    "readings": [r.to_dict() for r in items]})


@bp.get("/<int:device_id>/status")
@jwt_required()
def device_status(device_id):
    device = owned_device(device_id)
    hours = request.args.get("hours", 24, type=int)
    body = device.to_dict(_offline_after())
    body["uptime"] = uptime(device, hours=max(1, min(hours, 24 * 31)))
    pending = pump.open_command(device)
    body["pending_command"] = pending.to_dict() if pending else None
    body["pump_runtime"] = pump_runtime(device, hours=max(1, min(hours, 24 * 31)))
    latest = (Reading.query.filter_by(device_id=device.id)
              .order_by(Reading.recorded_at.desc(), Reading.id.desc()).first())
    body["tank"] = {
        "volume_l": latest.tank_volume_l if latest else None,
        "source": latest.tank_source if latest else None,
        "estimate_l": device.tank_volume_est_l,
        "capacity_l": device.tank_capacity_l,
        "min_l": device.tank_min_l,
        "level_source_setting": device.tank_level_source,
        "water_destination": device.water_destination,
    }
    leaked = db.session.query(db.func.sum(Reading.leak_volume_est_l)).filter(
        Reading.device_id == device.id, Reading.recorded_at >= utcnow() - timedelta(hours=24)).scalar()
    body["leak"] = {
        "flow_lpm": latest.leak_flow_est_lpm if latest else None,
        "source": latest.leak_source if latest else None,
        "volume_24h_l": round(leaked, 2) if leaked is not None else None,
        "calibrated": device.pump_curve_json is not None,
        "calibration_running": calibration_running(device, utcnow()),
    }
    return jsonify(body)


@bp.get("/<int:device_id>/reports")
@jwt_required()
def device_report(device_id):
    """?period=daily|weekly|monthly&count=7"""
    device = owned_device(device_id)
    try:
        report = consumption_report([device.id], request.args.get("period", "daily"),
                                    request.args.get("count", 7, type=int),
                                    {device.id: device.baseline_daily_liters} if device.baseline_daily_liters else None)
    except ValueError as e:
        return error(str(e))
    report["device_id"] = device.id
    return jsonify(report)


@bp.get("/<int:device_id>/chart")
@jwt_required()
def device_chart(device_id):
    """?range=1h|6h|24h|7d|30d  ready-to-plot time series."""
    device = owned_device(device_id)
    try:
        body = chart_series(device.id, request.args.get("range", "24h"))
    except ValueError as e:
        return error(str(e))
    body["device_id"] = device.id
    return jsonify(body)
