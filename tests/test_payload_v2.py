"""Faz 2: firmware 2.x payload (two flow sensors, pump state, load cell)."""
from datetime import timedelta

from app.extensions import db
from app.models import Device, Reading, utcnow


def post(client, key, **body):
    return client.post("/api/device/readings", headers=key, json=body)


def v2(**over):
    body = {"tap_flow_lpm": 0.0, "return_flow_lpm": 7.0, "pressure": 0.25,
            "tap_volume_l": 0.0, "return_volume_l": 0.23, "pump_state": "ON"}
    body.update(over)
    return body


def test_v2_payload_is_stored(client, user, device):
    device_id, key = device
    r = post(client, key, **v2(tap_flow_lpm=2.5, tap_volume_l=0.08, tank_weight_g=8150, rssi=-55,
                               firmware="2.0.0"))
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["pump_state"] == "ON"
    reading = client.get(f"/api/devices/{device_id}/readings", headers=user).get_json()["readings"][0]
    assert reading["tap_flow_lpm"] == 2.5 and reading["flow_rate"] == 2.5
    assert reading["return_flow_lpm"] == 7.0 and reading["return_volume_l"] == 0.23
    assert reading["volume_liters"] == 0.08
    assert reading["pump_state"] == "ON" and reading["tank_weight_g"] == 8150
    dev = client.get(f"/api/devices/{device_id}", headers=user).get_json()
    assert dev["pump_state"] == "ON" and dev["firmware_version"] == "2.0.0"


def test_consumption_counts_tap_water_only(client, user, device):
    device_id, key = device
    post(client, key, **v2(tap_flow_lpm=3.0, tap_volume_l=0.1, return_volume_l=0.2))
    post(client, key, **v2(tap_flow_lpm=3.0, tap_volume_l=0.1, return_volume_l=0.2))
    report = client.get(f"/api/devices/{device_id}/reports?period=daily&count=1", headers=user).get_json()
    assert report["buckets"][0]["liters"] == 0.2  # 2 x 0.1 L tap, the 0.4 L return water is not used water
    dash = client.get("/api/dashboard", headers=user).get_json()
    assert dash["summary"]["today_liters"] == 0.2


def test_return_volume_estimated_from_return_flow(app, client, device):
    device_id, key = device
    post(client, key, **v2(return_volume_l=None))
    dev = db.session.get(Device, device_id)
    dev.last_seen_at = utcnow() - timedelta(seconds=6)
    db.session.commit()
    post(client, key, **v2(return_flow_lpm=6.0, return_volume_l=None))
    latest = Reading.query.order_by(Reading.id.desc()).first()
    assert 0.55 <= latest.return_volume_l <= 0.65  # 6 L/min for ~6 s = 0.6 L


def test_legacy_field_names_still_work(client, user, device):
    device_id, key = device
    r = post(client, key, flow_rate=1.5, pressure=0.3, volume_liters=0.05)
    assert r.status_code == 201
    reading = client.get(f"/api/devices/{device_id}/readings", headers=user).get_json()["readings"][0]
    assert reading["tap_flow_lpm"] == 1.5 and reading["volume_liters"] == 0.05
    assert reading["return_flow_lpm"] is None and reading["pump_state"] is None


def test_wetness_sensor_field_is_ignored(client, device):
    _, key = device
    body = post(client, key, **v2(leak_sensor=True)).get_json()
    assert body["leak_detected"] is False and body["findings"] == []
    assert post(client, key, **v2(leak_sensor="yes")).status_code == 201


def test_validation_of_new_fields(client, device):
    _, key = device
    assert post(client, key, **v2(pump_state="HALF")).status_code == 400
    assert post(client, key, **v2(return_flow_lpm=-1)).status_code == 400
    assert post(client, key, **v2(return_flow_lpm="7")).status_code == 400
    assert post(client, key, return_flow_lpm=7, pressure=0.2).status_code == 400  # tap flow missing
    # a load cell may read a few grams below zero when the tank is empty
    assert post(client, key, **v2(tank_weight_g=-12.5)).status_code == 201


def test_pump_off_readings_do_not_raise_pressure_alarms(client, user, device):
    _, key = device
    for _ in range(4):
        assert post(client, key, **v2(pressure=0.30)).get_json()["findings"] == []
    off = post(client, key, **v2(pressure=0.0, return_flow_lpm=0.0, pump_state="OFF")).get_json()
    assert off["findings"] == [] and off["pump_state"] == "OFF"
    # back ON: the OFF reading (0 bar) must not pull the pressure baseline down
    on = post(client, key, **v2(pressure=0.29)).get_json()
    assert on["findings"] == []
    assert client.get("/api/alerts", headers=user).get_json()["total"] == 0


def test_pressure_drop_rule_still_works_for_boards_without_return_flow(client, device):
    """Boards that report the return flow use the leak estimate instead (test_leak_estimate.py)."""
    _, key = device
    for _ in range(4):
        post(client, key, **v2(pressure=0.30, tap_flow_lpm=2.0, return_flow_lpm=None))
    body = post(client, key, **v2(pressure=0.15, tap_flow_lpm=2.0, return_flow_lpm=None)).get_json()
    assert "PRESSURE_DROP" in [f["type"] for f in body["findings"]]


def test_new_devices_do_not_warn_about_rig_pressure(client, device):
    """The rig runs at ~0.2-0.5 bar; the old 1 bar LOW_PRESSURE default is off for new devices."""
    _, key = device
    body = post(client, key, **v2(pressure=0.2)).get_json()
    assert "LOW_PRESSURE" not in [f["type"] for f in body["findings"]]
