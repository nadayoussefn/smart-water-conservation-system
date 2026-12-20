import pytest

from app import create_app
from app.extensions import db
from config import TestConfig


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, email="fatma@example.com", password="password123", name="Fatma"):
    r = client.post("/api/auth/register", json={"name": name, "email": email, "password": password})
    assert r.status_code == 201, r.get_json()
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}


def add_device(client, headers, uid="esp32-01", **settings):
    # The NIGHT_FLOW rule uses the real clock: with the default 01:00-05:00 window
    # every reading with flow became a warning when the suite ran at night, and
    # 5 tests failed between 01:00 and 05:00 Istanbul time. start == end disables
    # the window; the night rule itself is tested with fixed times in test_leak_detection.
    settings.setdefault("night_start_hour", 0)
    settings.setdefault("night_end_hour", 0)
    r = client.post("/api/devices", headers=headers,
                    json={"device_uid": uid, "name": "Kitchen", "location": "Flat 3", "settings": settings})
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    return body["device"]["id"], {"X-API-Key": body["api_key"]}


@pytest.fixture
def user(client):
    return register(client)


@pytest.fixture
def device(client, user):
    device_id, key = add_device(client, user)
    return device_id, key
