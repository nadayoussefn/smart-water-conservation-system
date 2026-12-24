from datetime import timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from ..extensions import db
from ..models import Alert, Device, Reading, utcnow
from ..services.reports import consumption_report, liters_since, local_midnight_utc, to_local
from .common import error

bp = Blueprint("dashboard", __name__, url_prefix="/api")


@bp.get("/dashboard")
@jwt_required()
def dashboard():
    """One call for the app's home screen."""
    devices = Device.query.filter_by(owner_id=int(get_jwt_identity())).order_by(Device.id).all()
    ids = [d.id for d in devices]
    offline_after = current_app.config["DEVICE_OFFLINE_AFTER_SECONDS"]
    today = to_local(utcnow()).date()

    cards = []
    for d in devices:
        latest = Reading.query.filter_by(device_id=d.id).order_by(Reading.recorded_at.desc(), Reading.id.desc()).first()
        item = d.to_dict(offline_after)
        item.pop("settings")
        item["latest_reading"] = latest.to_dict() if latest else None
        item["today_liters"] = liters_since([d.id], local_midnight_utc(today))
        item["open_alerts"] = Alert.query.filter_by(device_id=d.id, acknowledged=False).count()
        cards.append(item)

    recent_alerts = []
    if ids:
        recent_alerts = [a.to_dict() for a in Alert.query.filter(Alert.device_id.in_(ids))
                         .order_by(Alert.created_at.desc(), Alert.id.desc()).limit(5)]

    return jsonify({
        "summary": {
            "devices": len(devices),
            "online": sum(1 for c in cards if c["online"]),
            # "valves_closed": sum(1 for d in devices if d.valve_state == "CLOSED"),  # REMOVED HARDWARE
            "pumps_running": sum(1 for d in devices if d.pump_state == "ON"),
            "open_alerts": sum(c["open_alerts"] for c in cards),
            "today_liters": liters_since(ids, local_midnight_utc(today)),
            "month_liters": liters_since(ids, local_midnight_utc(today.replace(day=1))),
            "last_7_days_liters": liters_since(ids, local_midnight_utc(today - timedelta(days=6))),
        },
        "devices": cards,
        "recent_alerts": recent_alerts,
    })


@bp.get("/live")
@jwt_required()
def live():
    """Small, fast response for the website to refresh every 2-3 seconds.

    ?after_alert_id=<last alert id the page has seen>  -> only newer alerts are
    returned in new_alerts, so the page can show a popup once per alert.
    Use the returned last_alert_id in the next request."""
    devices = Device.query.filter_by(owner_id=int(get_jwt_identity())).order_by(Device.id).all()
    ids = [d.id for d in devices]
    offline_after = current_app.config["DEVICE_OFFLINE_AFTER_SECONDS"]
    after = request.args.get("after_alert_id", type=int)

    items = []
    for d in devices:
        r = Reading.query.filter_by(device_id=d.id).order_by(Reading.recorded_at.desc(), Reading.id.desc()).first()
        info = d.to_dict(offline_after)
        items.append({
            "id": d.id,
            "name": d.name,
            "online": info["online"],
            # "valve_state": d.valve_state,   # REMOVED HARDWARE: valve
            "pump_state": d.pump_state,
            "last_seen_at": info["last_seen_at"],
            "flow_rate": r.flow_rate if r else None,
            "tap_flow_lpm": r.flow_rate if r else None,
            "return_flow_lpm": r.return_flow_lpm if r else None,
            "pressure": r.pressure if r else None,
            "tank_volume_l": r.tank_volume_l if r else None,
            "tank_source": r.tank_source if r else None,
            "leak_detected": r.leak_detected if r else False,
            "leak_flow_est_lpm": r.leak_flow_est_lpm if r else None,
            "leak_source": r.leak_source if r else None,
            "leak_calibrated": info["leak_calibrated"],
            "reading_id": r.id if r else None,
        })

    last_alert_id = None
    new_alerts = []
    open_alerts = 0
    if ids:
        last_alert_id = db.session.query(db.func.max(Alert.id)).filter(Alert.device_id.in_(ids)).scalar()
        open_alerts = Alert.query.filter(Alert.device_id.in_(ids), Alert.acknowledged.is_(False)).count()
        if after is not None:
            new_alerts = [a.to_dict() for a in Alert.query.filter(Alert.device_id.in_(ids), Alert.id > after)
                          .order_by(Alert.id).limit(20)]

    return jsonify({
        "server_time": to_local(utcnow()).isoformat(),
        "devices": items,
        "open_alerts": open_alerts,
        "last_alert_id": last_alert_id or 0,
        "new_alerts": new_alerts,
    })


@bp.get("/reports")
@jwt_required()
def all_devices_report():
    """Combined report for all of the user's devices: ?period=daily|weekly|monthly&count=7"""
    devices = Device.query.filter_by(owner_id=int(get_jwt_identity())).all()
    baselines = {d.id: d.baseline_daily_liters for d in devices if d.baseline_daily_liters}
    if len(baselines) != len(devices):
        baselines = None  # savings need the earlier usage of every device
    try:
        report = consumption_report([d.id for d in devices], request.args.get("period", "daily"),
                                    request.args.get("count", 7, type=int), baselines)
    except ValueError as e:
        return error(str(e))
    return jsonify(report)


@bp.get("/health")
def health():
    """For uptime monitoring (e.g. UptimeRobot)."""
    try:
        db.session.execute(db.text("SELECT 1"))
        ok = True
    except Exception:
        ok = False
    return jsonify({"status": "ok" if ok else "degraded", "database": ok,
                    "time": to_local(utcnow()).isoformat()}), (200 if ok else 503)
