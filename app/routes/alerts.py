from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from ..extensions import db
from ..models import Alert, Device, utcnow
from .common import error, pagination

bp = Blueprint("alerts", __name__, url_prefix="/api/alerts")


def _user_alerts():
    return Alert.query.join(Device).filter(Device.owner_id == int(get_jwt_identity()))


@bp.get("")
@jwt_required()
def list_alerts():
    """?device_id=1&acknowledged=false&severity=critical&limit=50&offset=0"""
    q = _user_alerts()
    if request.args.get("device_id"):
        q = q.filter(Alert.device_id == request.args.get("device_id", type=int))
    ack = request.args.get("acknowledged")
    if ack is not None:
        q = q.filter(Alert.acknowledged.is_(ack.lower() in ("1", "true", "yes")))
    if request.args.get("severity"):
        q = q.filter(Alert.severity == request.args["severity"].lower())
    limit, offset = pagination(50, 500)
    total = q.count()
    items = q.order_by(Alert.created_at.desc(), Alert.id.desc()).offset(offset).limit(limit).all()
    return jsonify({"total": total, "alerts": [a.to_dict() for a in items]})


@bp.post("/<int:alert_id>/acknowledge")
@jwt_required()
def acknowledge(alert_id):
    alert = _user_alerts().filter(Alert.id == alert_id).first()
    if alert is None:
        return error("Alert not found", 404)
    if not alert.acknowledged:
        alert.acknowledged = True
        alert.acknowledged_at = utcnow()
        db.session.commit()
    return jsonify(alert.to_dict())


@bp.post("/acknowledge-all")
@jwt_required()
def acknowledge_all():
    ids = [a.id for a in _user_alerts().filter(Alert.acknowledged.is_(False))]
    if ids:
        Alert.query.filter(Alert.id.in_(ids)).update(
            {"acknowledged": True, "acknowledged_at": utcnow()}, synchronize_session=False)
        db.session.commit()
    return jsonify({"acknowledged": len(ids)})
