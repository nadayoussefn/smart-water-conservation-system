"""Faz 6: leak estimate from the water balance, alone and through the API."""
import math
import random
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Device, Reading, utcnow
from app.services import leak_estimate as le

from .test_simulator import sim

DT = 2.0


class ImperfectRig:
    """The simulator's hydraulics, but pump and sensors differ from the datasheet like real ones do."""

    def __init__(self, seed):
        r = self.r = random.Random(seed)
        self.pump_q, self.pump_p = r.uniform(.85, 1.1), r.uniform(.85, 1.1)
        self.gain = r.uniform(.92, 1.08), r.uniform(.92, 1.08)
        self.p_gain, self.p_offset = r.uniform(.95, 1.05), r.uniform(-.01, .01)
        self.k_return = sim.K_RETURN * r.uniform(.85, 1.15)
        self.t, self.water, self.before = 0.0, 9.8, None

    def flows(self, k_tap, k_leak):
        lo, hi = 0.0, 0.51 * self.pump_p
        for _ in range(40):
            p = (lo + hi) / 2
            q = (self.k_return + k_tap + k_leak) * math.sqrt(p)
            lo, hi = (p, hi) if sim.pump_pressure(q / self.pump_q) * self.pump_p > p else (lo, p)
        return [lo] + [k * math.sqrt(lo) for k in (k_tap, k_leak, self.k_return)]

    def sensor(self, q, gain):
        if q < 1:
            return 0.0
        q *= gain * (1 - .1 * max(0, 2 - q)) * self.r.gauss(1, .03)
        return int(q / 60 * DT * 450 + self.r.random()) / 450 / DT * 60

    def step(self, k_tap=0.0, k_leak=0.0):
        """One reading and the true leak. Taps move somewhere between two readings."""
        now, part = self.flows(k_tap, k_leak), self.r.random()
        mean = [part * a + (1 - part) * b for a, b in zip(self.before or now, now)]
        self.before = now
        self.t += DT
        self.water -= (mean[1] + mean[2]) / 60 * DT
        tap = self.sensor(mean[1], self.gain[0])
        return le.Sample(self.t, max(0, now[0] * self.p_gain + self.p_offset + self.r.gauss(0, .005)), tap,
                         self.sensor(mean[3], self.gain[1]), tap / 60 * DT,
                         self.water * 1000 + self.r.gauss(0, 25)), mean[2]

    def calibrate(self, taps=(0, 4.5, 9)):
        return le.fit_curve([self.step(k)[0] for k in taps for _ in range(15)])


def watch(rig, k_leak, curve=None, scale=False, taps=(0, 9, 0, 3.2, 6), steps=90, leak_from=20):
    """Run and return (types per reading, |errors| once settled, seconds until the pump stop)."""
    history, types, errors, stop = [], [], [], None
    for i in range(steps):
        sample, true = rig.step(taps[i // 18 % len(taps)], k_leak if i >= leak_from else 0)
        history = (history + [sample])[-20:]
        e = le.evaluate(history, curve, scale, 0.6, 1.4)
        types.append({f.type for f in e.findings})
        if "LEAK_DETECTED" in types[-1] and stop is None:
            stop = (i - leak_from) * DT
        if e.flow_lpm is not None and i > leak_from + 16:
            errors.append(abs(e.flow_lpm - true))
    return types, errors, stop


RIGS = range(100)


# ------------------------------------------------------------------ accuracy on imperfect rigs

@pytest.mark.parametrize("method", ["curve", "scale"])
def test_no_false_stop_and_no_false_warning(method):
    for seed in RIGS:
        rig = ImperfectRig(seed)
        curve = rig.calibrate() if method == "curve" else None
        types, _, _ = watch(rig, 0, curve, method == "scale")
        assert not any(types), (seed, types)


@pytest.mark.parametrize("method, seconds", [("curve", 60), ("scale", 60)])
def test_leak_is_found_and_measured(method, seconds):
    """Leak tap of the simulator, about 1.8 L/min (1.4-1.6 while the tap is open)."""
    errors, stops = [], []
    for seed in RIGS:
        rig = ImperfectRig(seed)
        curve = rig.calibrate() if method == "curve" else None
        types, err, stop = watch(rig, sim.K_LEAK, curve, method == "scale")
        assert not any(types[:20]), seed
        errors += err
        stops.append(stop)
    assert None not in stops and sorted(stops)[95] <= seconds
    errors.sort()
    assert errors[len(errors) // 2] < 0.2 and errors[int(len(errors) * .95)] < 0.5   # L/min


def test_leak_that_is_there_from_the_start_is_found():
    for seed in RIGS:
        rig = ImperfectRig(seed)
        assert watch(rig, sim.K_LEAK, rig.calibrate(), leak_from=0)[2] is not None


def test_barely_open_tap_only_warns():
    """~0.8 L/min is below what the flow sensor can see, so it looks like a small leak."""
    for seed in RIGS:
        rig = ImperfectRig(seed)
        types, _, stop = watch(rig, 0, rig.calibrate(), taps=(1.6,))
        assert stop is None and any("LEAK_SUSPECTED" in t for t in types)


def test_without_calibration_a_sudden_leak_warns_but_tap_use_does_not():
    found = 0
    for seed in RIGS:
        assert not any(watch(ImperfectRig(seed), 0)[0]), seed
        assert not any(watch(ImperfectRig(seed), 0, taps=(0, 1.6))[0]), seed
        types, _, stop = watch(ImperfectRig(seed), sim.K_LEAK, taps=(0,))
        found += any("LEAK_SUSPECTED" in t for t in types)
        assert stop is None
    assert found >= 90


def test_scale_and_curve_together_are_fast_exact_and_check_each_other():
    """The real rig: water goes to a container and the pump curve is calibrated too."""
    stops, errors, fooled = [], [], 0
    for seed in RIGS:
        rig = ImperfectRig(seed)
        curve = rig.calibrate()
        rig.water = 9.8
        assert not any(watch(rig, 0, curve, True)[0]), seed

        rig = ImperfectRig(seed)
        curve = rig.calibrate()
        rig.water = 9.8
        _, err, stop = watch(rig, sim.K_LEAK, curve, True)
        stops.append(stop)
        errors += err

        rig.water = 9.8                    # a curve that is 2 L/min wrong must not stop a healthy rig
        curve["coef"][0] += 2
        fooled += watch(rig, 0, curve, True, leak_from=0)[2] is not None
    assert sorted(stops)[50] <= 16 and max(stops) <= 60
    errors.sort()
    assert errors[len(errors) // 2] < 0.15 and errors[int(len(errors) * .95)] < 0.4
    assert fooled <= 15


def test_broken_scale_falls_back():
    rig = ImperfectRig(5)
    curve = rig.calibrate()
    samples = [rig.step(0, sim.K_LEAK)[0] for _ in range(15)]
    for s in samples:
        s.weight_g = None
    assert le.evaluate(samples, curve, True, .6, 1.4).source == "curve"
    # neither a weight nor a calibration: the warning for a sudden leak still works
    rig = ImperfectRig(5)
    samples = [rig.step(0, 0 if i < 10 else sim.K_LEAK)[0] for i in range(13)]
    for s in samples:
        s.weight_g = None
    assert [f.type for f in le.evaluate(samples, None, True, .6, 1.4).findings] == ["LEAK_SUSPECTED"]


# ------------------------------------------------------------------ calibration and scale details

def test_calibration_explains_what_is_wrong():
    rig = ImperfectRig(1)
    with pytest.raises(le.CalibrationError, match="steady readings"):
        le.fit_curve([rig.step()[0] for _ in range(5)])
    with pytest.raises(le.CalibrationError, match="pressure only changed"):
        le.fit_curve([rig.step()[0] for _ in range(50)])
    mixed = [le.Sample(i * 2, 0.15 + 0.1 * (i // 25), 0, 5 + 3 * (i // 25)) for i in range(50)]
    with pytest.raises(le.CalibrationError, match="did not lower the pressure"):
        le.fit_curve(mixed)


def test_supply_is_a_straight_line_outside_the_measured_range():
    curve = ImperfectRig(2).calibrate()
    lo, step = curve["p_min"], 0.01
    a, b, c = (le.supply(curve, lo - n * step) for n in (0, 1, 2))
    assert b > a and (c - b) == pytest.approx(b - a, rel=0.01)
    assert le.supply(curve, 5) == 0.0


def test_scale_ignores_refills_and_missing_weights():
    rig = ImperfectRig(3)
    samples = [rig.step(9)[0] for _ in range(20)]
    assert le.by_scale(samples) == pytest.approx(0, abs=0.4)
    for s in samples[12:]:
        s.weight_g += 2000
    assert le.by_scale(samples) is None
    samples[-1].weight_g = None
    assert le.by_scale(samples) is None


# ------------------------------------------------------------------ through the API

def post(client, key, body):
    r = client.post("/api/device/readings", headers=key, json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def run(client, key, rig, steps, tap=False, leak=False):
    rig.tap_open, rig.leak_open = tap, leak
    return [post(client, key, rig.step(DT)) for _ in range(steps)]


def calibrate(client, user, device_id, key, rig):
    url = f"/api/devices/{device_id}/leak-calibration"
    assert client.post(url, headers=user, json={"action": "start"}).status_code == 200
    for k in (0, 4.5, 9):
        rig.k_tap = k or sim.K_TAP
        replies = run(client, key, rig, 15, tap=bool(k))
        assert all(r["findings"] == [] and r["leak_flow_lpm"] is None for r in replies)
    rig.k_tap = sim.K_TAP
    state = client.get(url, headers=user).get_json()
    assert state["running"] and state["readings"] == 45 and state["pressure_max"] - state["pressure_min"] > .05
    r = client.post(url, headers=user, json={"action": "finish"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["calibrated"] and not r.get_json()["running"]


def test_calibrated_leak_stops_the_pump_and_shows_the_amount(client, user, device):
    device_id, key = device
    rig = sim.Rig(seed=20)
    calibrate(client, user, device_id, key, rig)
    quiet = run(client, key, rig, 12) + run(client, key, rig, 12, tap=True) + run(client, key, rig, 8)
    assert all(r["findings"] == [] and r["command"] is None for r in quiet)
    assert quiet[-1]["leak_flow_lpm"] == 0 and quiet[-1]["leak_source"] == "curve"

    replies = run(client, key, rig, 12, leak=True)
    stopped = next(r for r in replies if r["command"])
    assert stopped["command"]["action"] == "OFF" and stopped["leak_detected"] is True
    assert "LEAK_DETECTED" in [f["type"] for f in stopped["findings"]]
    assert replies[-1]["leak_flow_lpm"] == pytest.approx(rig.true["leak"], abs=0.4)

    live = client.get("/api/live", headers=user).get_json()["devices"][0]
    assert live["leak_flow_est_lpm"] == replies[-1]["leak_flow_lpm"] and live["leak_calibrated"] is True
    leak = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()["leak"]
    assert leak["calibrated"] and leak["volume_24h_l"] is not None


def test_auto_pump_stop_off_only_alerts(client, user, device):
    device_id, key = device
    rig = sim.Rig(seed=21)
    calibrate(client, user, device_id, key, rig)
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"auto_pump_stop": False}})
    replies = run(client, key, rig, 5) + run(client, key, rig, 12, leak=True)
    assert "LEAK_DETECTED" in [f["type"] for r in replies for f in r["findings"]]
    assert all(r["command"] is None for r in replies)


def test_dry_run_and_pump_start_are_not_leaks(client, user, device):
    device_id, key = device
    rig = sim.Rig(seed=22)
    calibrate(client, user, device_id, key, rig)
    empty = dict(tap_flow_lpm=0, return_flow_lpm=0, pressure=0.0, pump_state="ON")
    off = dict(empty, pump_state="OFF")
    filling = [dict(empty, pressure=p, return_flow_lpm=q) for p, q in ((.02, 0), (.12, 2), (.2, 5))]
    replies = [post(client, key, b) for b in [empty] * 12 + [off] * 3 + filling] + run(client, key, rig, 12)
    assert not [f for r in replies for f in r["findings"] if f["type"].startswith("LEAK")]


def test_suspected_leak_is_a_warning_but_not_leak_detected(client, user, device):
    device_id, key = device
    rig = sim.Rig(seed=23, k_leak=1.9)   # ~0.9 L/min
    calibrate(client, user, device_id, key, rig)
    run(client, key, rig, 8)
    replies = run(client, key, rig, 12, leak=True)
    assert "LEAK_SUSPECTED" in [f["type"] for f in replies[-1]["findings"]]
    assert replies[-1]["leak_detected"] is False and replies[-1]["command"] is None


def test_scale_method_through_the_api(client, user, device):
    """Water goes to a container: no calibration needed. Readings are back-dated, the server uses real time."""
    device_id, key = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {
        "tank_level_source": "load_cell", "water_destination": "container", "tank_empty_weight_g": 0}})
    weight, now = 9000.0, utcnow()
    for i in range(20, 0, -1):
        weight -= 60   # 1.8 L/min
        db.session.add(Reading(device_id=device_id, recorded_at=now - timedelta(seconds=2 * i), flow_rate=0,
                               volume_liters=0, return_flow_lpm=6.3, pressure=.2, pump_state="ON", tank_weight_g=weight))
    db.session.commit()
    body = post(client, key, dict(tap_flow_lpm=0, tap_volume_l=0, return_flow_lpm=6.3, pressure=.2, pump_state="ON",
                                  tank_weight_g=weight - 60))
    assert body["leak_source"] == "scale" and body["leak_flow_lpm"] == pytest.approx(1.8, abs=0.15)
    assert body["command"]["action"] == "OFF"


def test_calibration_endpoint_rules(client, user, device):
    device_id, key = device
    url = f"/api/devices/{device_id}/leak-calibration"
    send = lambda a: client.post(url, headers=user, json={"action": a})
    assert send("x").status_code == 400 and send("finish").status_code == 409
    send("start")
    r = send("finish")
    assert r.status_code == 400 and "steady readings" in r.get_json()["error"]
    assert client.get(url, headers=user).get_json()["running"] is True      # can go on measuring
    assert send("cancel").get_json()["running"] is False
    calibrate(client, user, device_id, key, sim.Rig(seed=24))
    dev = db.session.get(Device, device_id)
    dev.leak_cal_started_at = utcnow() - timedelta(minutes=31)
    db.session.commit()
    state = client.get(url, headers=user).get_json()
    assert state["running"] is False and state["calibrated"] is True        # a forgotten calibration ends by itself
    assert send("clear").get_json()["calibrated"] is False
    from .conftest import register
    other = register(client, email="other@example.com")
    assert client.get(url, headers=other).status_code == 404
