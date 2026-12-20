from .conftest import register


def test_users_only_see_their_own_devices(client, user, device):
    device_id, _ = device
    other = register(client, email="other@example.com")
    assert client.get("/api/devices", headers=other).get_json()["total"] == 0
    assert client.get(f"/api/devices/{device_id}", headers=other).status_code == 404
    # assert client.post(f"/api/devices/{device_id}/valve", headers=other, json={"action": "CLOSE"}).status_code == 404  # REMOVED HARDWARE
    assert client.post(f"/api/devices/{device_id}/pump", headers=other, json={"action": "OFF"}).status_code == 404
    assert client.get("/api/devices", headers=user).get_json()["total"] == 1


def test_duplicate_uid(client, user, device):
    r = client.post("/api/devices", headers=user, json={"device_uid": "esp32-01"})
    assert r.status_code == 409


def test_update_settings(client, user, device):
    device_id, _ = device
    r = client.patch(f"/api/devices/{device_id}", headers=user,
                     json={"name": "Bathroom", "settings": {"max_flow_lpm": 15, "auto_pump_stop": False}})
    assert r.status_code == 200
    body = r.get_json()
    assert body["name"] == "Bathroom"
    assert body["settings"]["max_flow_lpm"] == 15
    # assert body["settings"]["auto_shutoff"] is False   # REMOVED HARDWARE: valve
    assert body["settings"]["auto_pump_stop"] is False
    bad = client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"night_start_hour": 30}})
    assert bad.status_code == 400


def test_rotate_key(client, user, device):
    device_id, old = device
    new = client.post(f"/api/devices/{device_id}/rotate-key", headers=user).get_json()["api_key"]
    assert client.get("/api/device/config", headers=old).status_code == 401
    assert client.get("/api/device/config", headers={"X-API-Key": new}).status_code == 200


def test_delete_device(client, user, device):
    device_id, key = device
    client.post("/api/device/readings", headers=key, json={"flow_rate": 1, "pressure": 3})
    assert client.delete(f"/api/devices/{device_id}", headers=user).status_code == 200
    assert client.get("/api/devices", headers=user).get_json()["total"] == 0
