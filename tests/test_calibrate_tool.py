"""tools/calibrate_leak.py on the simulated rig: the 5 L tank must last until the calibration is finished."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import calibrate_leak as tool  # noqa: E402
import register_device  # noqa: E402
import simulate_esp32 as sim  # noqa: E402

from .conftest import add_device  # noqa: E402


@pytest.fixture
def calibrate(client, user, monkeypatch, capsys):
    settings = {**register_device.RIG_SETTINGS, "tank_empty_weight_g": sim.EMPTY_TANK_G}
    device_id, key = add_device(client, user, uid="rig", **settings)
    email = client.get("/api/auth/me", headers=user).get_json()
    email = email.get("email") or email["user"]["email"]
    rig = sim.Rig(destination="container", load_cell=True, seed=5)

    def report(seconds):
        for _ in range(int(seconds / 2)):
            r = client.post("/api/device/readings", headers=key, json=rig.step(2.0)).get_json()
            if r["command"]:
                rig.pump_on = r["command"]["action"] == "ON"

    def call(server, method, path, body=None, token=None):
        r = client.open(path, method=method, json=body, headers={"Authorization": "Bearer " + token} if token else {})
        return r.status_code, r.get_json()

    def run(refill):
        def answer(prompt=""):
            if "E-posta" in prompt:
                return email
            if "geri dökün" in prompt:
                rig.tap_open = False
                report(20)
                if refill:
                    rig.tank_l = sim.TANK_CAPACITY_L
            if "YARIM" in prompt or "TAM AÇIK" in prompt:
                rig.tap_open, rig.k_tap = True, sim.K_TAP / (2 if "YARIM" in prompt else 1)
                report(10)               # turning the tap and pressing Enter
            return ""
        monkeypatch.setattr("builtins.input", answer)
        monkeypatch.setattr(tool, "call", call)
        monkeypatch.setattr(tool.getpass, "getpass", lambda *_: "password123")
        monkeypatch.setattr(tool.time, "sleep", report)
        monkeypatch.setattr("sys.argv", ["calibrate_leak.py", "--server", "http://test"])
        report(4)
        return tool.main(), capsys.readouterr().out, rig
    return run


def test_five_litres_are_enough_when_the_water_is_poured_back(calibrate):
    code, out, rig = calibrate(refill=True)
    assert code == 0 and "TAMAM" in out, out
    assert rig.pump_on and rig.tank_l > register_device.RIG_SETTINGS["tank_min_l"] + 0.5


def test_without_pouring_back_the_pump_stops_before_it_runs_dry(calibrate):
    _, _, rig = calibrate(refill=False)
    assert rig.pump_on is False and rig.tank_l > sim.DRY_SUCTION_L
