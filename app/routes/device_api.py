"""Endpoints called by the ESP32 boards (X-API-Key header)."""
from flask import Blueprint, current_app, g, jsonify

from ..extensions import db
from ..services import pump
# from ..services import valve        # REMOVED HARDWARE: valve (replaced by the pump)
from ..services.ingestion import PUMP_STATES, ValidationError, process_reading
from ..services.notifications import notify_alerts
from .common import device_auth, error, json_body

bp = Blueprint("device_api", __name__, url_prefix="/api/device")


@bp.post("/readings")
@device_auth
def post_reading():
    """Body (firmware 2.x): {"tap_flow_lpm": 2.1, "return_flow_lpm": 6.4, "pressure": 0.27,
              "tap_volume_l": 0.07, "return_volume_l": 0.21, "pump_state": "ON",
              "tank_weight_g": 8150, "local_stop_reason": null, "rssi": -61, "firmware": "2.0.0"}
    Only tap flow (tap_flow_lpm, old name flow_rate) and pressure are required.
    The response carries the pump command to execute (or null)."""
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
    cmd = pump.deliver_command(g.device)
    db.session.commit()
    return jsonify({"command": pump.command_payload(cmd), "pump_state": g.device.pump_state})


@bp.post("/commands/<int:command_id>/ack")
@device_auth
def ack_command(command_id):
    """Body: {"success": true, "pump_state": "OFF"}"""
    data = json_body() or {}
    success = data.get("success", True)
    if not isinstance(success, bool):
        return error("success must be true or false")
    # REMOVED HARDWARE: valve_state in the ack (old boards). Decision in Faz 8.
    # state = data.get("valve_state")
    # if state is not None:
    #     state = str(state).upper()
    #     if state not in ("OPEN", "CLOSED", "UNKNOWN"):
    #         return error("valve_state must be OPEN, CLOSED or UNKNOWN")
    # cmd = valve.acknowledge(g.device, command_id, success, state)
    state = data.get("pump_state")
    if state is not None:
        state = str(state).upper()
        if state not in PUMP_STATES:
            return error("pump_state must be ON, OFF or UNKNOWN")
    cmd = pump.acknowledge(g.device, command_id, success, state)
    if cmd is None:
        return error("Command not found", 404)
    db.session.commit()
    return jsonify({"command": cmd.to_dict(), "pump_state": g.device.pump_state})


@bp.get("/config")
@device_auth
def device_config():
    """Settings the ESP32 can download at boot."""
    d = g.device
    return jsonify({
        "device_uid": d.device_uid,
        "name": d.name,
        "report_interval_s": current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"],
        # "valve_state": d.valve_state,   # REMOVED HARDWARE: valve
        "pump_state": d.pump_state,
        "settings": d.settings_dict(),
    })
