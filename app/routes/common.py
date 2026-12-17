from datetime import datetime, timezone
from functools import wraps

from flask import abort, g, jsonify, request
from flask_jwt_extended import get_jwt_identity

from ..extensions import db
from ..models import Device, User, hash_api_key


def error(message, status=400):
    return jsonify({"error": message}), status


def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def current_user():
    user = db.session.get(User, int(get_jwt_identity()))
    if user is None:
        abort(401)
    return user


def owned_device(device_id):
    device = Device.query.filter_by(id=device_id, owner_id=int(get_jwt_identity())).first()
    if device is None:
        abort(404, description="Device not found")
    return device


def parse_time(value, name):
    """Parse an ISO-8601 time from a query string into naive UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        abort(400, description=f"{name} must be an ISO-8601 date/time")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def pagination(default_limit=100, max_limit=1000):
    try:
        limit = int(request.args.get("limit", default_limit))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        abort(400, description="limit and offset must be integers")
    return max(1, min(limit, max_limit)), max(0, offset)


def device_auth(fn):
    """Authenticate an ESP32 with the X-API-Key header (or Authorization: ApiKey <key>)."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        key = request.headers.get("X-API-Key")
        if not key:
            auth = request.headers.get("Authorization", "")
            if auth.startswith("ApiKey "):
                key = auth[7:]
        if not key:
            return error("Missing device API key (X-API-Key header)", 401)
        device = Device.query.filter_by(api_key_hash=hash_api_key(key.strip())).first()
        if device is None:
            return error("Invalid device API key", 401)
        g.device = device
        return fn(*args, **kwargs)
    return wrapper
