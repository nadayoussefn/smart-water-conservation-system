"""Measures K1 (leak detection accuracy) and K2 (false alarm rate) of the KPI table.

    python tools/evaluate_kpi.py                        # simulated rig, 6 runs per scenario
    python tools/evaluate_kpi.py --sheet results.csv    # real rig: a filled-in test sheet

Simulation: readings of the rig simulator (with random sensor errors per run) are posted to
/api/device/readings of this backend, on an in-memory database and a simulated clock. No server,
hardware or account is needed. The pump curve is calibrated before every run, as on the real rig.

Test sheet (docs/TEST_PLAN_K1_K2.md): one row per run with the columns
    scenario,label,alert,delay_s,pump_stopped
label = leak / normal, alert and pump_stopped = 0 / 1, delay_s = leak start to first alert (may be empty).

One decision per run:
    leak run    alert after the leak started = TP, no alert = FN
    normal run  any leak alert = FP, no alert = TN
    K1 = (TP + TN) / all runs        K2 = FP / (TP + FP), the false alarms among all alarms
"""
import argparse
import csv
import logging
import random
import sys
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import simulate_esp32 as sim  # noqa: E402

DT = 2.0
STEPS = 90                       # 3 minutes; a fully open tap empties the tank in about 2 minutes
TAP_STEPS = range(30, 60)        # the tap is open for 1 minute
DAY, NIGHT = datetime(2026, 12, 24, 11, 0), datetime(2026, 12, 23, 23, 0)   # UTC; 14:00 and 02:00 in Istanbul
LEAK_ALERTS = {"BURST_HIGH_FLOW", "LEAK_DETECTED", "LEAK_SUSPECTED", "PRESSURE_DROP",
               "CONTINUOUS_FLOW", "NIGHT_FLOW"}

# name: (label, start, tap opening, leak opening), 1.0 = fully open
SCENARIOS = OrderedDict([
    ("pump_only", ("normal", DAY, 0, 0)),
    ("tap_half", ("normal", DAY, 0.5, 0)),
    ("tap_full", ("normal", DAY, 1.0, 0)),
    ("tap_barely_open", ("normal", DAY, 0.18, 0)),       # about 0.8 L/min
    ("night_pump_only", ("normal", NIGHT, 0, 0)),
    ("night_tap_1min", ("normal", NIGHT, 0.7, 0)),
    ("leak_full", ("leak", DAY, 0, 1.0)),                # about 1.8 L/min
    ("leak_half", ("leak", DAY, 0, 0.5)),                # about 1 L/min
    ("leak_drip", ("leak", DAY, 0, 0.15)),               # about 0.3 L/min
    ("leak_during_tap", ("leak", DAY, 0.7, 1.0)),
    ("night_leak", ("leak", NIGHT, 0, 1.0)),
])


class Bench:
    """The rig simulator with sensor errors that differ from run to run."""

    def __init__(self, rng):
        self.rng = rng
        self.gain = rng.uniform(.92, 1.08), rng.uniform(.92, 1.08)
        self.p_gain, self.p_offset = rng.uniform(.95, 1.05), rng.uniform(-.01, .01)
        self.k_return = sim.K_RETURN * rng.uniform(.85, 1.15)
        self.fill_tank()

    def fill_tank(self):
        self.rig = sim.Rig(destination="container", load_cell=True, seed=self.rng.random(), k_return=self.k_return)

    def step(self, tap=0.0, leak=0.0):
        self.rig.tap_open, self.rig.k_tap = tap > 0, sim.K_TAP * tap
        self.rig.leak_open, self.rig.k_leak = leak > 0, sim.K_LEAK * leak
        body = self.rig.step(DT)
        for key in ("tap_flow_lpm", "tap_volume_l"):
            body[key] *= self.gain[0]
        for key in ("return_flow_lpm", "return_volume_l"):
            body[key] *= self.gain[1]
        body["pressure"] = max(0.0, body["pressure"] * self.p_gain + self.p_offset)
        return body


def pump_curve(bench):
    from app.services import leak_estimate
    samples = []
    for tap in (0, 0.5, 1.0):
        for _ in range(15):
            b = bench.step(tap)
            samples.append(leak_estimate.Sample(len(samples) * DT, b["pressure"], b["tap_flow_lpm"],
                                                b["return_flow_lpm"]))
    bench.fill_tank()
    return leak_estimate.fit_curve(samples)


def run_scenario(client, name, rng, owner_id):
    """One run through the real API; returns a row like the test sheet."""
    from app.extensions import db
    from app.models import Device

    label, start, tap, leak = SCENARIOS[name]
    bench = Bench(rng)
    key = Device.new_api_key()
    device = Device(device_uid=f"kpi-{rng.getrandbits(48):x}", name=name, owner_id=owner_id,
                    water_destination="container", tank_level_source="load_cell")
    device.set_api_key(key)
    device.pump_curve = pump_curve(bench)
    db.session.add(device)
    db.session.commit()

    leak_step = rng.randint(28, 35) if leak else None
    row = {"scenario": name, "label": label, "alert": 0, "delay_s": None, "pump_stopped": 0}
    for i in range(STEPS):
        leaking = leak_step is not None and i >= leak_step
        body = bench.step(tap if i in TAP_STEPS else 0, leak if leaking else 0)
        now = start + timedelta(seconds=(i + 1) * DT)
        with mock.patch("app.services.ingestion.utcnow", return_value=now), \
                mock.patch("app.services.pump.utcnow", return_value=now):
            reply = client.post("/api/device/readings", headers={"X-API-Key": key}, json=body)
        if reply.status_code != 201:
            raise RuntimeError(f"{name}: HTTP {reply.status_code} {reply.get_json()}")
        reply = reply.get_json()
        alarm = any(f["type"] in LEAK_ALERTS for f in reply["findings"])
        if alarm and not row["alert"] and (leaking or label == "normal"):
            row["alert"] = 1
            row["delay_s"] = (i + 1 - leak_step) * DT if leaking else None
        if reply["command"] and reply["command"]["action"] == "OFF":
            row["pump_stopped"] = 1
            break
    return row


def simulate(runs, seed, names=SCENARIOS):
    from app import create_app
    from app.extensions import db
    from app.models import User
    from config import TestConfig

    rng = random.Random(seed)
    app = create_app(TestConfig)
    logging.getLogger().setLevel(logging.WARNING)
    with app.app_context():
        db.create_all()
        user = User(name="KPI test", email="kpi@example.com", password_hash="-", notify_email=False)
        db.session.add(user)
        db.session.commit()
        client = app.test_client()
        rows = [run_scenario(client, name, rng, user.id) for name in names for _ in range(runs)]
        db.session.remove()
        db.drop_all()
    return rows


def read_sheet(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for n, r in enumerate(csv.DictReader(f), 2):
            label = r["label"].strip().lower()
            if label not in ("leak", "normal") or r["alert"].strip() not in ("0", "1"):
                raise SystemExit(f"{path}, line {n}: label must be leak or normal, alert must be 0 or 1")
            delay = (r.get("delay_s") or "").strip()
            rows.append({"scenario": r["scenario"].strip(), "label": label, "alert": int(r["alert"]),
                         "delay_s": float(delay) if delay else None,
                         "pump_stopped": int((r.get("pump_stopped") or "0").strip() or 0)})
    return rows


def score(rows):
    def count(label, alert):
        return sum(r["label"] == label and r["alert"] == alert for r in rows)

    tp, fn, fp, tn = count("leak", 1), count("leak", 0), count("normal", 1), count("normal", 0)
    return {"runs": len(rows), "TP": tp, "FN": fn, "FP": fp, "TN": tn,
            "accuracy": (tp + tn) / len(rows) if rows else None,
            "false_alarm_rate": fp / (tp + fp) if tp + fp else None,
            "sensitivity": tp / (tp + fn) if tp + fn else None,
            "false_pump_stops": sum(r["label"] == "normal" and r["pump_stopped"] for r in rows)}


def report(rows, source):
    def percent(x):
        return "n/a" if x is None else f"{x * 100:.1f} %"

    s = score(rows)
    lines = [f"K1 / K2 - {source}", "",
             f"K1 accuracy          {percent(s['accuracy'])}   (target >= 90 %)",
             f"K2 false alarm rate  {percent(s['false_alarm_rate'])}   (target <= 5 %, to be confirmed)",
             f"Sensitivity          {percent(s['sensitivity'])}",
             f"Runs {s['runs']}: TP {s['TP']}, FN {s['FN']}, FP {s['FP']}, TN {s['TN']}; "
             f"pump stopped without a leak: {s['false_pump_stops']}", "",
             f"{'scenario':<18}{'label':<8}{'alert':>8}{'stop':>8}{'median delay':>15}"]
    for name in OrderedDict.fromkeys(r["scenario"] for r in rows):
        group = [r for r in rows if r["scenario"] == name]
        delays = [r["delay_s"] for r in group if r["delay_s"] is not None]
        delay = f"{median(delays):.0f} s" if delays else "-"
        alerts, stops = sum(r["alert"] for r in group), sum(r["pump_stopped"] for r in group)
        lines.append(f"{name:<18}{group[0]['label']:<8}{f'{alerts}/{len(group)}':>8}"
                     f"{f'{stops}/{len(group)}':>8}{delay:>15}")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sheet", help="CSV test sheet of the real rig instead of the simulation")
    p.add_argument("--runs", type=int, default=6, help="simulated runs per scenario")
    p.add_argument("--seed", type=int, default=497)
    a = p.parse_args(argv)
    if a.sheet:
        print(report(read_sheet(a.sheet), f"real rig, {a.sheet}"))
    else:
        print(report(simulate(a.runs, a.seed), f"SIMULATION, {a.runs} runs per scenario, seed {a.seed}"))


if __name__ == "__main__":
    main()
