"""Late ON commands, a disconnected pressure sensor and alerts that were marked as handled."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Alert, Device, PumpCommand, utcnow

from .conftest import add_device
from .test_pump import history, post, settings, types

OFF = {"pump_state": "OFF", "pressure": 0.0, "return_flow_lpm": 0.0}
# What a pump delivers at 0.15-0.26 bar in the simulator
CURVE = {"coef": [8.05, -21.5, 5.2], "p_ref": 0.2, "p_min": 0.15, "p_max": 0.26}


def press(client, user, device_id, action):
    r = client.post(f"/api/devices/{device_id}/pump", headers=user, json={"action": action})
    assert r.status_code == 202
    return r.get_json()["command"]["id"]


def age(command_id, seconds):
    db.session.get(PumpCommand, command_id).created_at = utcnow() - timedelta(seconds=seconds)
    db.session.commit()


def open_alerts(client, user):
    return [a["type"] for a in client.get("/api/alerts?acknowledged=false", headers=user).get_json()["alerts"]]


# ---------------------------------------------------------------- late commands

def test_old_on_command_is_not_delivered(client, user, device):
    device_id, key = device
    cmd = press(client, user, device_id, "ON")
    age(cmd, 60)
    status = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()
    assert status["pending_command"] is None
    assert post(client, key, **OFF)["command"] is None
    assert client.get("/api/device/commands", headers=key).get_json()["command"] is None
    assert db.session.get(PumpCommand, cmd).status == "EXPIRED"
    new = press(client, user, device_id, "ON")                       # pressing Start again works
    assert post(client, key, **OFF)["command"]["id"] == new


def test_on_command_is_repeated_only_for_a_short_time(client, user, device):
    device_id, key = device
    cmd = press(client, user, device_id, "ON")
    assert post(client, key, **OFF)["command"]["id"] == cmd
    age(cmd, 20)
    assert post(client, key, **OFF)["command"]["id"] == cmd          # the answer may have been lost
    age(cmd, 40)
    assert post(client, key, **OFF)["command"] is None


def test_off_command_never_expires(client, user, device):
    device_id, key = device
    cmd = press(client, user, device_id, "OFF")
    age(cmd, 3 * 3600)
    assert post(client, key)["command"] == {"id": cmd, "action": "OFF", "source": "MANUAL",
                                            "reason": "Manual control from app"}


def test_automatic_stop_replaces_an_expired_on(client, user, device):
    device_id, key = device
    age(press(client, user, device_id, "ON"), 60)
    assert post(client, key, tap_flow_lpm=30)["command"]["action"] == "OFF"


# ---------------------------------------------------------------- pressure sensor

def calibrated(client, user, **values):
    device_id, key = add_device(client, user, uid="rig", water_destination="container", **values)
    db.session.get(Device, device_id).pump_curve = dict(CURVE)
    db.session.commit()
    return device_id, key


@pytest.mark.parametrize("flag", [{"pressure_fault": True}, {}])     # {} = firmware before 2.4
def test_disconnected_pressure_sensor_is_not_a_leak(client, user, flag):
    device_id, key = calibrated(client, user)
    history(device_id, range(2, 40, 2), pressure=0.0, return_flow_lpm=6.5)
    body = post(client, key, pressure=0.0, return_flow_lpm=6.5, **flag)
    assert types(body) == (["PRESSURE_SENSOR_FAULT"] if flag else [])
    assert body["leak_flow_lpm"] is None and body["command"] is None


def test_leak_is_still_found_with_a_working_sensor(client, user):
    device_id, key = calibrated(client, user)
    history(device_id, range(2, 40, 2), pressure=0.2, return_flow_lpm=5.5)
    body = post(client, key, pressure=0.2, return_flow_lpm=5.5)
    assert "LEAK_DETECTED" in types(body) and body["command"]["action"] == "OFF"


def test_old_readings_without_sensor_do_not_disturb_the_next_estimate(client, user):
    device_id, key = calibrated(client, user)
    history(device_id, range(4, 40, 2), pressure=0.0, return_flow_lpm=6.5)
    history(device_id, [2], pressure=0.2, return_flow_lpm=8.0)       # cable back in, no leak
    assert types(post(client, key, pressure=0.2, return_flow_lpm=8.0)) == []


def test_scale_still_finds_the_leak_without_pressure(client, user):
    device_id, key = calibrated(client, user, tank_level_source="load_cell")
    for s in range(2, 44, 2):                                        # 3 L/min leave the tank, tap closed
        history(device_id, [s], pressure=0.0, return_flow_lpm=6.0, tank_weight_g=7000 + s * 50)
    body = post(client, key, pressure=0.0, return_flow_lpm=6.0, tank_weight_g=7000, pressure_fault=True)
    assert body["leak_source"] == "scale" and "LEAK_DETECTED" in types(body)
    assert body["command"]["action"] == "OFF"


def test_dry_run_is_noticed_without_pressure_sensor(client, user, device):
    device_id, key = device
    history(device_id, [2, 4, 6, 8], pressure=0.0, return_flow_lpm=0.0)
    body = post(client, key, pressure=0.0, return_flow_lpm=0.0, pressure_fault=True)
    assert {"PUMP_NO_PRESSURE", "PRESSURE_SENSOR_FAULT"} <= set(types(body))
    assert body["command"]["action"] == "OFF"


def test_pressure_fault_must_be_true_or_false(client, device):
    r = client.post("/api/device/readings", headers=device[1],
                    json={"tap_flow_lpm": 0, "pressure": 0, "pressure_fault": "yes"})
    assert r.status_code == 400


def test_stop_without_server_is_explained(client, user, device):
    post(client, device[1], local_stop_reason="NO_SERVER", **OFF)
    alert = client.get("/api/alerts", headers=user).get_json()["alerts"][0]
    assert alert["type"] == "PUMP_LOCAL_STOP" and "no contact with the server" in alert["message"]


# ---------------------------------------------------------------- "Mark as handled"

def test_handled_warning_stays_quiet_while_it_lasts(client, user, device):
    device_id, key = device
    settings(client, user, device_id, tank_level_source="load_cell")
    post(client, key, **OFF)
    assert open_alerts(client, user) == ["LOAD_CELL_FAULT"]
    client.post("/api/alerts/acknowledge-all", headers=user)
    body = post(client, key, **OFF)
    assert "LOAD_CELL_FAULT" in types(body)                          # the display still shows it
    assert open_alerts(client, user) == []
    alert = Alert.query.one()
    alert.created_at = alert.acknowledged_at = utcnow() - timedelta(minutes=11)
    db.session.commit()
    post(client, key, **OFF)
    assert open_alerts(client, user) == ["LOAD_CELL_FAULT"]          # reminder after the cooldown


def test_handled_critical_alert_and_local_stop_come_back(client, user, device):
    device_id, key = device
    settings(client, user, device_id, auto_pump_stop=False)
    for reading, kind in (({"tap_flow_lpm": 30}, "BURST_HIGH_FLOW"),
                          ({**OFF, "local_stop_reason": "NO_SERVER"}, "PUMP_LOCAL_STOP")):
        for _ in range(2):
            post(client, key, **reading)
            assert open_alerts(client, user) == [kind]
            client.post("/api/alerts/acknowledge-all", headers=user)
