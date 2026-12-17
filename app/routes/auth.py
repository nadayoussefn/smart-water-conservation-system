import re

from flask import Blueprint, jsonify
from flask_jwt_extended import create_access_token, jwt_required

from ..extensions import db
from ..models import User
from .common import current_user, error, json_body

bp = Blueprint("auth", __name__, url_prefix="/api/auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.post("/register")
def register():
    data = json_body()
    if data is None:
        return error("A JSON object is required")
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = data.get("password")
    if not name:
        return error("name is required")
    if not EMAIL_RE.match(email):
        return error("A valid email is required")
    if not isinstance(password, str) or len(password) < 8:
        return error("password must be at least 8 characters")
    if User.query.filter_by(email=email).first():
        return error("An account with this email already exists", 409)
    user = User(name=name[:100], email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    token = create_access_token(identity=str(user.id))
    return jsonify({"user": user.to_dict(), "access_token": token}), 201


@bp.post("/login")
def login():
    data = json_body() or {}
    email = str(data.get("email", "")).strip().lower()
    user = User.query.filter_by(email=email).first()
    if user is None or not user.check_password(str(data.get("password", ""))):
        return error("Wrong email or password", 401)
    return jsonify({"user": user.to_dict(), "access_token": create_access_token(identity=str(user.id))})


@bp.get("/me")
@jwt_required()
def me():
    return jsonify(current_user().to_dict())


@bp.patch("/me")
@jwt_required()
def update_me():
    user = current_user()
    data = json_body()
    if data is None:
        return error("A JSON object is required")
    if "name" in data:
        name = str(data["name"]).strip()
        if not name:
            return error("name cannot be empty")
        user.name = name[:100]
    if "notify_email" in data:
        if not isinstance(data["notify_email"], bool):
            return error("notify_email must be true or false")
        user.notify_email = data["notify_email"]
    if "password" in data:
        if not user.check_password(str(data.get("current_password", ""))):
            return error("current_password is wrong", 403)
        if not isinstance(data["password"], str) or len(data["password"]) < 8:
            return error("password must be at least 8 characters")
        user.set_password(data["password"])
    db.session.commit()
    return jsonify(user.to_dict())
