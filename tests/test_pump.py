"""Faz 3: pump control, pump/tank safety and both tank scenarios (A estimate, B load cell)."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Device, PumpCommand, Reading, utcnow


def post(client, key, **over):
    body = {"tap_flow_lpm": 0.0, "return_flow_lpm": 7.0, "pressure": 0.25, "pump_state": "ON"}
    body.update(over)
    r = client.post("/api/device/readings", headers=key, json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def types(body):
    return [f["type"] for f in body["findings"]]


def history(device_id, seconds_ago, **fields):
    """Insert past readings directly (the server uses the real clock for durations)."""
    now = utcnow()
    base = {"flow_rate": 0.0, "pressure": 0.0, "return_flow_lpm": 0.0, "pump_state": "ON"}
    base.update(fields)
    for s in seconds_ago:
        db.session.add(Reading(device_id=device_id, recorded_at=now - timedelta(seconds=s), **base))
    db.session.commit()


def settings(client, user, device_id, **values):
    r = client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": values})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def set_tank(client, user, device_id, volume):
    return client.post(f"/api/devices/{device_id}/tank", headers=user, json={"volume_l": volume})


# ---------------------------------------------------------------- pump commands

def test_leak_stops_pump_and_full_ack_cycle(client, user, device):
    device_id, key = device
    body = post(client, key, tap_flow_lpm=30)  # burst rule (unchanged leak rules)
    assert body["leak_detected"] is True
    assert body["command"]["action"] == "OFF" and body["command"]["source"] == "AUTO"
    cmd_id = body["command"]["id"]
    # not acknowledged yet: sent again with the next report
    assert post(client, key)["command"]["id"] == cmd_id
    ack = client.post(f"/api/device/commands/{cmd_id}/ack", headers=key,
                      json={"success": True, "pump_state": "OFF"})
    assert ack.status_code == 200 and ack.get_json()["command"]["status"] == "EXECUTED"
    assert ack.get_json()["pump_state"] == "OFF"
    assert post(client, key, pump_state="OFF", pressure=0.0, return_flow_lpm=0.0)["command"] is None
    alerts = client.get("/api/alerts", headers=user).get_json()["alerts"]
    assert [a["type"] for a in alerts] == ["BURST_HIGH_FLOW"]
    assert client.get(f"/api/devices/{device_id}", headers=user).get_json()["pump_state"] == "OFF"


def test_pump_is_never_switched_on_automatically(client, user, device):
    device_id, key = device
    cmd = post(client, key, tap_flow_lpm=30)["command"]
    client.post(f"/api/device/commands/{cmd['id']}/ack", headers=key, json={"success": True})
    for _ in range(5):
        assert post(client, key, pump_state="OFF", pressure=0.0, return_flow_lpm=0.0)["command"] is None
    cmds = client.get(f"/api/devices/{device_id}/pump-commands", headers=user).get_json()["pump_commands"]
    assert [c["command"] for c in cmds] == ["OFF"]


def test_auto_pump_stop_disabled(client, user, device):
    device_id, key = device
    settings(client, user, device_id, auto_pump_stop=False)
    body = post(client, key, tap_flow_lpm=30)
    assert body["leak_detected"] is True and body["command"] is None


def test_manual_pump_control(client, user, device):
    device_id, key = device
    r = client.post(f"/api/devices/{device_id}/pump", headers=user, json={"action": "off"})
    assert r.status_code == 202
    polled = client.get("/api/device/commands", headers=key).get_json()
    assert polled["command"]["action"] == "OFF" and polled["command"]["source"] == "MANUAL"
    client.post(f"/api/devices/{device_id}/pump", headers=user, json={"action": "ON"})
    assert post(client, key)["command"]["action"] == "ON"
    cmds = client.get(f"/api/devices/{device_id}/pump-commands", headers=user).get_json()["pump_commands"]
    assert [c["status"] for c in cmds] == ["SENT", "SUPERSEDED"]
    assert client.post(f"/api/devices/{device_id}/pump", headers=user, json={"action": "x"}).status_code == 400
    status = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()
    assert status["pending_command"]["command"] == "ON"


def test_ack_validation(client, user, device):
    device_id, key = device
    cmd = client.post(f"/api/devices/{device_id}/pump", headers=user, json={"action": "OFF"}).get_json()["command"]
    bad = client.post(f"/api/device/commands/{cmd['id']}/ack", headers=key, json={"pump_state": "HALF"})
    assert bad.status_code == 400
    assert client.post("/api/device/commands/9999/ack", headers=key, json={}).status_code == 404
    failed = client.post(f"/api/device/commands/{cmd['id']}/ack", headers=key,
                         json={"success": False, "pump_state": "ON"}).get_json()
    assert failed["command"]["status"] == "FAILED" and failed["pump_state"] == "ON"


def test_old_valve_endpoints_are_gone(client, user, device):
    device_id, _ = device
    assert client.post(f"/api/devices/{device_id}/valve", headers=user, json={"action": "CLOSE"}).status_code == 404
    assert client.get(f"/api/devices/{device_id}/valve-commands", headers=user).status_code == 404


# ---------------------------------------------------------------- pump safety

def test_normal_running_is_not_a_dry_run(client, device):
    _, key = device
    for _ in range(5):
        body = post(client, key)
        assert body["findings"] == [] and body["command"] is None


def test_dry_run_detected_after_dry_run_seconds(client, user, device):
    device_id, key = device
    # one reading alone is not enough (pump may still be starting)
    body = post(client, key, pressure=0.0, return_flow_lpm=0.0)
    assert "PUMP_NO_PRESSURE" not in types(body)
    history(device_id, [8, 6, 4, 2])
    body = post(client, key, pressure=0.01, return_flow_lpm=0.0)
    assert "PUMP_NO_PRESSURE" in types(body)
    assert body["command"]["action"] == "OFF" and body["command"]["source"] == "AUTO"
    assert body["leak_detected"] is False  # a pump problem, not a leak


def test_dry_run_timer_resets_when_pressure_returns(client, device):
    device_id, key = device
    history(device_id, [10, 8])
    history(device_id, [6], pressure=0.25, return_flow_lpm=7.0)  # pressure was back in between
    history(device_id, [4, 2])
    body = post(client, key, pressure=0.0, return_flow_lpm=0.0)  # only ~4 s without pressure
    assert "PUMP_NO_PRESSURE" not in types(body)


def test_dry_run_protection_disabled_only_alerts(client, user, device):
    device_id, key = device
    settings(client, user, device_id, dry_run_protection=False)
    history(device_id, [8, 6, 4, 2])
    body = post(client, key, pressure=0.0, return_flow_lpm=0.0)
    assert "PUMP_NO_PRESSURE" in types(body) and body["command"] is None


def test_pump_not_stopped_warning(client, device):
    device_id, key = device
    history(device_id, [8, 6, 4, 2], pump_state="OFF", pressure=0.3, return_flow_lpm=6.0)
    body = post(client, key, pump_state="OFF", pressure=0.3)
    assert "PUMP_NOT_STOPPED" in types(body) and body["command"] is None


def test_local_stop_reason_creates_alert(client, user, device):
    _, key = device
    body = post(client, key, pump_state="OFF", pressure=0.0, return_flow_lpm=0.0, local_stop_reason="DRY_RUN")
    assert "PUMP_LOCAL_STOP" in types(body)
    alert = client.get("/api/alerts", headers=user).get_json()["alerts"][0]
    assert alert["severity"] == "warning" and "DRY_RUN" in alert["message"]


# ---------------------------------------------------------------- tank, scenario A (estimate)

def test_tank_estimate_goes_down_when_water_leaves_the_system(client, user, device):
    device_id, key = device
    settings(client, user, device_id, water_destination="container")
    assert set_tank(client, user, device_id, 10).status_code == 200
    for _ in range(3):
        body = post(client, key, tap_flow_lpm=3.0, tap_volume_l=0.5)
    assert body["tank_volume_l"] == 8.5 and body["tank_source"] == "estimate"
    status = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()
    assert status["tank"]["volume_l"] == 8.5 and status["tank"]["estimate_l"] == 8.5


def test_tank_estimate_stays_when_water_returns_to_tank(client, user, device):
    device_id, key = device
    settings(client, user, device_id, water_destination="tank")
    set_tank(client, user, device_id, 9)
    body = post(client, key, tap_flow_lpm=3.0, tap_volume_l=0.5)
    assert body["tank_volume_l"] == 9.0


def test_no_tank_level_until_the_user_sets_one(client, device):
    _, key = device
    body = post(client, key, tap_flow_lpm=3.0, tap_volume_l=0.5)
    assert body["tank_volume_l"] is None and body["tank_source"] is None


def test_tank_low_stops_the_pump(client, user, device):
    device_id, key = device
    settings(client, user, device_id, water_destination="container")
    set_tank(client, user, device_id, 1.6)
    body = post(client, key, tap_flow_lpm=3.0, tap_volume_l=0.2)  # 1.4 L < 1.5 L minimum
    assert "TANK_LOW" in types(body)
    assert body["command"]["action"] == "OFF"


def test_tank_endpoint_validation(client, user, device):
    device_id, _ = device
    assert set_tank(client, user, device_id, 11).status_code == 400   # above 10 L capacity
    assert set_tank(client, user, device_id, -1).status_code == 400
    assert set_tank(client, user, device_id, "full").status_code == 400
    assert client.post(f"/api/devices/{device_id}/tank", headers=user, json={}).status_code == 400
    assert set_tank(client, user, device_id, None).get_json()["tank_volume_est_l"] is None


def test_enum_settings_validation(client, user, device):
    device_id, _ = device
    bad = client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"water_destination": "sea"}})
    assert bad.status_code == 400
    bad = client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"tank_level_source": "x"}})
    assert bad.status_code == 400
    ok = settings(client, user, device_id, tank_level_source="LOAD_CELL", water_destination="container")
    assert ok["settings"]["tank_level_source"] == "load_cell"


# ---------------------------------------------------------------- tank, scenario B (load cell)

@pytest.fixture
def load_cell(client, user, device):
    device_id, key = device
    settings(client, user, device_id, tank_level_source="load_cell", tank_empty_weight_g=500)
    return device_id, key


def test_load_cell_volume(client, load_cell):
    _, key = load_cell
    body = post(client, key, tank_weight_g=8500)  # 8000 g of water above the empty demijohn
    assert body["tank_volume_l"] == 8.0 and body["tank_source"] == "load_cell"
    assert body["findings"] == []


def test_load_cell_median_ignores_one_spike(client, load_cell):
    _, key = load_cell
    post(client, key, tank_weight_g=8500)
    post(client, key, tank_weight_g=8480)
    body = post(client, key, tank_weight_g=1200)  # sloshing / bump
    assert body["tank_volume_l"] == pytest.approx(7.98, abs=0.01)
    assert "TANK_LOW" not in types(body)


def test_load_cell_missing_falls_back_to_estimate(client, user, load_cell):
    device_id, key = load_cell
    set_tank(client, user, device_id, 7.0)
    body = post(client, key)  # no tank_weight_g
    assert "LOAD_CELL_FAULT" in types(body)
    assert body["tank_volume_l"] == 7.0 and body["tank_source"] == "estimate"


def test_load_cell_impossible_value_is_a_fault(client, load_cell):
    _, key = load_cell
    body = post(client, key, tank_weight_g=50000)
    assert "LOAD_CELL_FAULT" in types(body) and body["tank_volume_l"] is None


def test_load_cell_and_estimate_mismatch(client, user, load_cell):
    device_id, key = load_cell
    set_tank(client, user, device_id, 10.0)
    body = post(client, key, tank_weight_g=7500)  # 7 L measured vs 10 L estimated
    assert "TANK_LEVEL_MISMATCH" in types(body)


def test_load_cell_tank_low_stops_the_pump(client, load_cell):
    _, key = load_cell
    for w in (1500, 1450, 1400):  # ~1 L of water
        body = post(client, key, tank_weight_g=w)
    assert "TANK_LOW" in types(body) and body["command"]["action"] == "OFF"


# ---------------------------------------------------------------- runtime, dashboard, delete

def test_pump_runtime_and_energy(app, client, user, device):
    device_id, _ = device
    dev = db.session.get(Device, device_id)
    dev.created_at = utcnow() - timedelta(hours=1)
    db.session.commit()
    history(device_id, range(62, 0, -2), pressure=0.25, return_flow_lpm=7.0)  # 31 readings, 60 s apart
    history(device_id, [1], pump_state="OFF")
    rt = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()["pump_runtime"]
    assert rt["runtime_minutes"] == pytest.approx(1.0, abs=0.05)
    assert rt["starts"] == 1
    assert rt["energy_wh"] == pytest.approx(22 / 60, abs=0.02)


def test_dashboard_and_live_show_pump_and_tank(client, user, device):
    device_id, key = device
    post(client, key, tap_flow_lpm=1.5, tank_weight_g=None)
    dash = client.get("/api/dashboard", headers=user).get_json()
    assert dash["summary"]["pumps_running"] == 1 and "valves_closed" not in dash["summary"]
    live = client.get("/api/live", headers=user).get_json()["devices"][0]
    assert live["pump_state"] == "ON" and live["return_flow_lpm"] == 7.0 and "valve_state" not in live


def test_delete_device_with_pump_commands(client, user, device):
    device_id, key = device
    post(client, key, tap_flow_lpm=30)
    assert PumpCommand.query.count() == 1
    assert client.delete(f"/api/devices/{device_id}", headers=user).status_code == 200
    assert PumpCommand.query.count() == 0
