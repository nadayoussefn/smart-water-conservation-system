"""Faz 4: the physical rig simulator (tools/simulate_esp32.py), alone and against the API."""
import importlib.util
import pathlib

import pytest

_path = pathlib.Path(__file__).resolve().parents[1] / "tools" / "simulate_esp32.py"
_spec = importlib.util.spec_from_file_location("simulate_esp32", _path)
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)


def test_pump_curve_matches_datasheet_points():
    for q, p in sim.PUMP_CURVE:
        assert sim.pump_pressure(q) == pytest.approx(p)
    assert sim.pump_pressure(20) == 0.0


def test_operating_point_lies_on_the_pump_curve():
    for k in (5, 14, 23, 40):
        p, q = sim.operating_point(k)
        assert sim.pump_pressure(q) == pytest.approx(p, abs=1e-6)
        assert 0 < p < 0.51 and q < 13.3
    assert sim.operating_point(0) == (0.51, 0.0)


def test_return_line_alone_gives_about_seven_litres():
    p, q = sim.operating_point(sim.K_RETURN)
    assert 0.2 < p < 0.3 and 6.5 < q < 7.5


def test_opening_outlets_lowers_pressure_and_return_flow():
    rig = sim.Rig(seed=1)
    p0, _, _, r0 = rig.hydraulics()
    rig.leak_open = True
    p1, tap1, leak1, r1 = rig.hydraulics()
    rig.tap_open = True
    p2, tap2, leak2, r2 = rig.hydraulics()
    assert p0 > p1 > p2 and r0 > r1 > r2
    assert tap1 == 0 and leak1 > 0 and tap2 > 0 and leak2 < leak1


def test_flow_sensor_counts_whole_pulses_and_stalls_at_low_flow():
    rig = sim.Rig(seed=2)
    lpm, litres = rig._flow_sensor(0, 0.8, 2.0)
    assert (lpm, litres) == (0.0, 0.0)
    total = sum(rig._flow_sensor(0, 6.0, 2.0)[1] for _ in range(100))
    assert total == pytest.approx(6.0 / 60 * 200, rel=0.02)   # 20 L in 200 s, within 2 %
    _, litres = rig._flow_sensor(0, 6.0, 2.0)
    assert (litres * sim.PULSES_PER_LITRE) == pytest.approx(round(litres * sim.PULSES_PER_LITRE))


def test_payload_has_the_v2_fields():
    body = sim.Rig(seed=3, load_cell=True).step(2.0)
    assert set(body) >= {"tap_flow_lpm", "return_flow_lpm", "pressure", "tap_volume_l",
                         "return_volume_l", "pump_state", "tank_weight_g", "firmware"}
    assert body["tank_weight_g"] == pytest.approx(sim.EMPTY_DEMIJOHN_G + 10000, abs=80)


def test_water_returns_to_tank_or_is_lost_to_container():
    kept = sim.Rig(destination="tank", seed=4)
    lost = sim.Rig(destination="container", seed=4)
    for rig in (kept, lost):
        rig.tap_open = True
        for _ in range(10):
            rig.step(2.0)
    assert kept.tank_l == 10.0
    assert 8.0 < lost.tank_l < 9.0   # ~3.6 L/min tap for 20 s


def test_empty_tank_runs_dry_and_board_stops_the_pump_locally():
    rig = sim.Rig(destination="container", tank_l=0.8, seed=5)
    rig.tap_open = True
    reasons = []
    for _ in range(20):
        body = rig.step(2.0)
        reasons.append(body.get("local_stop_reason"))
    assert rig.tank_l < sim.DRY_SUCTION_L
    assert "DRY_RUN" in reasons and rig.pump_on is False
    assert body["pressure"] < 0.05 and body["return_flow_lpm"] == 0


def test_load_cell_fault_modes():
    rig = sim.Rig(load_cell=True, seed=6)
    for step in range(10):
        sim.apply_scenario(rig, "load_cell_fault", step)
        body = rig.step(2.0)
        if step < 4:
            assert 10000 < body["tank_weight_g"] < 11000
        elif step < 8:
            assert body["tank_weight_g"] in (-8000.0, 65000.0)
        else:
            assert body["tank_weight_g"] is None


def test_offline_cli_runs(capsys):
    sim.main(["--offline", "--scenario", "leak", "--steps", "6", "--seed", "7"])
    out = capsys.readouterr().out
    assert out.count("\n") == 6 and "true leak 1.7" in out


# ------------------------------------------------------------- against the API (Flask test client)

def run_against_api(client, key, rig, steps, scenario):
    replies = []
    for step in range(steps):
        sim.apply_scenario(rig, scenario, step)
        r = client.post("/api/device/readings", headers=key, json=rig.step(2.0))
        assert r.status_code == 201, r.get_json()
        reply = r.get_json()
        replies.append(reply)
        cmd = reply["command"]
        if cmd:
            rig.pump_on = cmd["action"] == "ON"
            client.post(f"/api/device/commands/{cmd['id']}/ack", headers=key,
                        json={"success": True, "pump_state": "ON" if rig.pump_on else "OFF"})
    return replies


def test_simulated_normal_running_raises_nothing(client, device):
    _, key = device
    replies = run_against_api(client, key, sim.Rig(seed=8), 15, "normal")
    assert all(r["findings"] == [] and r["command"] is None for r in replies)


@pytest.mark.xfail(strict=True, reason=(
    "KNOWN LIMIT until Faz 6: opening the tap drops the rig pressure ~40 % (0.25 -> 0.15 bar), "
    "so the unchanged PRESSURE_DROP rule (30 %, critical) treats normal tap use as a leak and "
    "stops the pump. strict=True: this test turns red once Faz 6 fixes it, so the mark gets removed."))
def test_simulated_tap_use_raises_nothing(client, device):
    _, key = device
    replies = run_against_api(client, key, sim.Rig(seed=9), 15, "tap_use")
    assert all(r["command"] is None for r in replies)
    assert [f for r in replies for f in r["findings"]] == []


def test_simulated_tap_use_with_pressure_drop_setting_raised(client, user, device):
    """Workaround available today without touching the algorithm: raise pressure_drop_percent."""
    device_id, key = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"pressure_drop_percent": 60}})
    replies = run_against_api(client, key, sim.Rig(seed=9), 15, "tap_use")
    assert all(r["command"] is None and r["findings"] == [] for r in replies)


@pytest.mark.xfail(strict=True, reason=(
    "KNOWN LIMIT until Faz 6: the leak tap lowers pressure only ~20 % and has no flow sensor, "
    "so none of the unchanged leak rules notice it (leak estimate f(P) - tap - return is Faz 6)."))
def test_simulated_leak_is_detected(client, device):
    _, key = device
    replies = run_against_api(client, key, sim.Rig(seed=13), 15, "leak")
    assert any(r["leak_detected"] for r in replies)


def test_simulated_load_cell_stops_pump_before_dry_run(client, user, device):
    device_id, key = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {
        "tank_level_source": "load_cell", "tank_empty_weight_g": sim.EMPTY_DEMIJOHN_G,
        "water_destination": "container"}})
    rig = sim.Rig(destination="container", tank_l=2.2, load_cell=True, seed=10)
    replies = run_against_api(client, key, rig, 25, "dry_run")
    types = [f["type"] for r in replies for f in r["findings"]]
    assert "TANK_LOW" in types
    assert rig.pump_on is False and rig.tank_l > sim.DRY_SUCTION_L   # stopped before running dry
    assert "PUMP_NO_PRESSURE" not in types


def test_simulated_load_cell_fault_is_reported(client, user, device):
    device_id, key = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {
        "tank_level_source": "load_cell", "tank_empty_weight_g": sim.EMPTY_DEMIJOHN_G}})
    replies = run_against_api(client, key, sim.Rig(load_cell=True, seed=11), 10, "load_cell_fault")
    assert all(r["tank_source"] == "load_cell" for r in replies[:4])
    assert any(f["type"] == "LOAD_CELL_FAULT" for r in replies[4:] for f in r["findings"])


def test_simulated_local_dry_run_stop_reaches_the_server(client, user, device):
    _, key = device
    rig = sim.Rig(destination="container", tank_l=0.9, seed=12)
    replies = run_against_api(client, key, rig, 20, "dry_run")
    types = [f["type"] for r in replies for f in r["findings"]]
    assert "PUMP_LOCAL_STOP" in types and rig.pump_on is False
