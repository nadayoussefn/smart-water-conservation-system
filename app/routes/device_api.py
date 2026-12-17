"""Endpoints called by the ESP32 boards (X-API-Key header)."""
from flask import Blueprint, current_app, g, jsonify

from ..extensions import db
from ..services import valve
from ..services.ingestion import ValidationError, process_reading
from ..services.notifications import notify_alerts
from .common import device_auth, error, json_body

bp = Blueprint("device_api", __name__, url_prefix="/api/device")


@bp.post("/readings")
@device_auth
def post_reading():
    """Body: {"flow_rate": 4.2, "pressure": 2.8, "leak_sensor": false,
              "volume_liters": 0.14, "valve_state": "OPEN", "rssi": -61, "firmware": "1.0.0"}
    Only flow_rate and pressure are required. The response carries the valve
    command to execute (or null)."""
    try:
        result = process_reading(g.device, json_body())
    except ValidationError as e:
        db.session.rollback()
        return error(str(e))
    notify_alerts(result.pop("new_alert_ids"))
    return jsonify(result), 201


@bp.get("/commands")
@device_auth
def poll_command():
    """For boards that want to check for a command between readings."""
    cmd = valve.deliver_command(g.device)
    db.session.commit()
    return jsonify({"command": valve.command_payload(cmd), "valve_state": g.device.valve_state})


@bp.post("/commands/<int:command_id>/ack")
@device_auth
def ack_command(command_id):
    """Body: {"success": true, "valve_state": "CLOSED"}"""
    data = json_body() or {}
    success = data.get("success", True)
    if not isinstance(success, bool):
        return error("success must be true or false")
    state = data.get("valve_state")
    if state is not None:
        state = str(state).upper()
        if state not in ("OPEN", "CLOSED", "UNKNOWN"):
            return error("valve_state must be OPEN, CLOSED or UNKNOWN")
    cmd = valve.acknowledge(g.device, command_id, success, state)
    if cmd is None:
        return error("Command not found", 404)
    db.session.commit()
    return jsonify({"command": cmd.to_dict(), "valve_state": g.device.valve_state})


@bp.get("/config")
@device_auth
def device_config():
    """Settings the ESP32 can download at boot."""
    d = g.device
    return jsonify({
        "device_uid": d.device_uid,
        "name": d.name,
        "report_interval_s": current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"],
        "valve_state": d.valve_state,
        "settings": d.settings_dict(),
    })
