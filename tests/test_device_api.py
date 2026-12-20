from datetime import timedelta

from app.extensions import db
from app.models import Alert, Device, Reading, utcnow


def post(client, key, **body):
    body.setdefault("flow_rate", 3.0)
    body.setdefault("pressure", 3.0)
    return client.post("/api/device/readings", headers=key, json=body)


def test_requires_valid_api_key(client, device):
    assert client.post("/api/device/readings", json={"flow_rate": 1, "pressure": 3}).status_code == 401
    assert post(client, {"X-API-Key": "wrong"}).status_code == 401


def test_validation(client, device):
    _, key = device
    assert post(client, key, flow_rate=-1).status_code == 400
    assert post(client, key, flow_rate="5").status_code == 400
    # REMOVED HARDWARE: leak_sensor is ignored now, so this is no longer a 400.
    # assert post(client, key, leak_sensor="yes").status_code == 400
    assert post(client, key, pump_state="HALF").status_code == 400
    # assert post(client, key, valve_state="HALF").status_code == 400   # REMOVED HARDWARE: valve_state is ignored
    r = client.post("/api/device/readings", headers=key, data="not json")
    assert r.status_code == 400


def test_normal_reading(client, device):
    _, key = device
    r = post(client, key, valve_state="OPEN", rssi=-60, firmware="1.0.0")
    assert r.status_code == 201
    body = r.get_json()
    assert body["leak_detected"] is False
    assert body["command"] is None
    assert body["processing_ms"] < 3000  # poster target: <= 3 s response


# REMOVED HARDWARE: valve. Pump version: tests/test_pump.py::test_leak_stops_pump_and_full_ack_cycle
# def test_leak_closes_valve_and_full_ack_cycle(client, user, device):
#     device_id, key = device
#     body = post(client, key, flow_rate=30, valve_state="OPEN").get_json()  # was leak_sensor=True
#     assert body["leak_detected"] is True
#     assert body["command"]["action"] == "CLOSE"
#     assert body["command"]["source"] == "AUTO"
#     cmd_id = body["command"]["id"]
#
#     # Not acknowledged yet: the command is sent again on the next report.
#     again = post(client, key, valve_state="OPEN").get_json()
#     assert again["command"]["id"] == cmd_id
#
#     ack = client.post(f"/api/device/commands/{cmd_id}/ack", headers=key,
#                       json={"success": True, "valve_state": "CLOSED"})
#     assert ack.status_code == 200
#     assert ack.get_json()["command"]["status"] == "EXECUTED"
#     assert post(client, key, valve_state="CLOSED").get_json()["command"] is None
#
#     alerts = client.get("/api/alerts", headers=user).get_json()
#     assert alerts["total"] == 1
#     assert alerts["alerts"][0]["type"] == "BURST_HIGH_FLOW"
#     assert client.get(f"/api/devices/{device_id}", headers=user).get_json()["valve_state"] == "CLOSED"


def test_alert_cooldown_avoids_duplicates(client, user, device):
    _, key = device
    for _ in range(5):
        post(client, key, flow_rate=30)  # was leak_sensor=True
    assert client.get("/api/alerts", headers=user).get_json()["total"] == 1


def test_acknowledge_alert(client, user, device):
    _, key = device
    post(client, key, flow_rate=40)
    alert = client.get("/api/alerts?acknowledged=false", headers=user).get_json()["alerts"][0]
    r = client.post(f"/api/alerts/{alert['id']}/acknowledge", headers=user)
    assert r.get_json()["acknowledged"] is True
    assert client.get("/api/alerts?acknowledged=false", headers=user).get_json()["total"] == 0


# REMOVED HARDWARE: valve. Pump versions: tests/test_pump.py (auto_pump_stop, manual control)
# def test_auto_shutoff_disabled(client, user, device):
#     device_id, key = device
#     client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"auto_shutoff": False}})
#     body = post(client, key, flow_rate=30).get_json()  # was leak_sensor=True
#     assert body["leak_detected"] is True and body["command"] is None
#
#
# def test_manual_valve_control(client, user, device):
#     device_id, key = device
#     r = client.post(f"/api/devices/{device_id}/valve", headers=user, json={"action": "close"})
#     assert r.status_code == 202
#     polled = client.get("/api/device/commands", headers=key).get_json()
#     assert polled["command"]["action"] == "CLOSE" and polled["command"]["source"] == "MANUAL"
#     # A newer command replaces the old one.
#     client.post(f"/api/devices/{device_id}/valve", headers=user, json={"action": "OPEN"})
#     body = post(client, key).get_json()
#     assert body["command"]["action"] == "OPEN"
#     cmds = client.get(f"/api/devices/{device_id}/valve-commands", headers=user).get_json()["valve_commands"]
#     assert [c["status"] for c in cmds] == ["SENT", "SUPERSEDED"]
#     assert client.post(f"/api/devices/{device_id}/valve", headers=user, json={"action": "x"}).status_code == 400


def test_continuous_flow_detected_from_history(app, client, user, device):
    device_id, key = device
    start = utcnow() - timedelta(minutes=40)
    for i in range(40):
        db.session.add(Reading(device_id=device_id, flow_rate=0.8, pressure=3.0,
                               recorded_at=start + timedelta(minutes=i)))
    db.session.commit()
    body = post(client, key, flow_rate=0.8).get_json()
    assert "CONTINUOUS_FLOW" in [f["type"] for f in body["findings"]]
    assert body["command"] is None  # warning only, the pump keeps running


def test_volume_and_readings_list(app, client, user, device):
    device_id, key = device
    post(client, key, volume_liters=1.5)
    post(client, key, volume_liters=2.5)
    r = client.get(f"/api/devices/{device_id}/readings?limit=1", headers=user).get_json()
    assert r["total"] == 2 and len(r["readings"]) == 1
    assert r["readings"][0]["volume_liters"] == 2.5


def test_volume_estimated_from_flow(app, client, device):
    device_id, key = device
    post(client, key, flow_rate=6)
    dev = db.session.get(Device, device_id)
    dev.last_seen_at = utcnow() - timedelta(seconds=5)
    db.session.commit()
    post(client, key, flow_rate=6)
    latest = Reading.query.order_by(Reading.id.desc()).first()
    assert 0.45 <= latest.volume_liters <= 0.6  # 6 L/min for ~5 s = 0.5 L


def test_device_config(client, device):
    _, key = device
    body = client.get("/api/device/config", headers=key).get_json()
    assert body["device_uid"] == "esp32-01"
    assert body["report_interval_s"] == 2
