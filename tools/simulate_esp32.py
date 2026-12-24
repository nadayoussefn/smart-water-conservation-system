"""Physical simulator of the test rig (firmware 2.x payload). No hardware needed.

    python tools/simulate_esp32.py --key swk_... --scenario leak
    python tools/simulate_esp32.py --offline --scenario dry_run --load-cell     # no server, physics only

Rig: 10 L demijohn -> AW500S pump -> pressure sensor -> branch 1: flow sensor 1 + tap
     -> branch 2: leak tap (no sensor) -> flow sensor 2 on the always-open return line -> tank.

Physics (simple but honest):
  * Pump: pressure vs. flow from the AW500S datasheet curve (13.3 L/min at 0 m ... 0 at 5.2 m).
  * Each open outlet behaves like an orifice: q = k * sqrt(P). The working pressure is the
    point where the pump curve meets the total demand (found by bisection).
  * YF-S201: ~450 pulses per litre, whole pulses only, ~3 % scatter, reads 0 below ~1 L/min.
  * Pressure sensor: small noise, never below 0.
  * Tank: 10 L. Water from the return line always goes back. Tap and leak water go back too
    when --destination tank, or are lost when --destination container. Below ~0.5 L the pump
    sucks air: pressure and flow collapse (dry run).
  * --load-cell adds tank_weight_g (empty demijohn weight + water, with noise).

Like the real board, the simulator obeys ON/OFF commands from the server, acknowledges them,
and stops the pump by itself after DRY_RUN_S seconds without pressure (local_stop_reason).

Scenarios:
  normal         pump runs, taps closed (only the return line flows)
  tap_use        the tap is opened for a while, then closed
  leak           the leak tap opens after a few steps and stays open
  leak_with_tap  leak opens, and the tap is also used meanwhile
  dry_run        water goes to a container; the tank empties until the pump runs dry
  pump_fail      the pump is ON but does not deliver anything (e.g. broken driver)
  load_cell_fault  (with --load-cell) the load cell starts reporting garbage, then nothing
  pressure_fault   the cable of the pressure sensor comes off while the pump runs
"""
import argparse
import json
import math
import random
import time
import urllib.error
import urllib.request

# --- AW500S 24 V datasheet curve: (flow L/min, pressure bar). 1 m of water ~ 0.098 bar.
PUMP_CURVE = [(0.0, 0.51), (3.3, 0.39), (6.3, 0.29), (8.0, 0.20), (10.3, 0.10), (13.3, 0.0)]

# Orifice coefficients k in q = k*sqrt(P) (L/min per sqrt(bar)). Chosen so the return line
# alone gives ~7 L/min at ~0.25 bar. Calibrate them against the real rig in Faz 5.
K_RETURN = 14.0
K_TAP = 9.0
K_LEAK = 4.0

PULSES_PER_LITRE = 450.0      # YF-S201 (F = 7.5 * Q)
FLOW_SENSOR_MIN_LPM = 1.0     # below this the YF-S201 turbine does not turn reliably
TANK_CAPACITY_L = 10.0
DRY_SUCTION_L = 0.5           # below this the pump sucks air
EMPTY_DEMIJOHN_G = 450.0
DRY_RUN_S = 6.0               # local protection on the board (same as the server default)
DRY_P_BAR = 0.05
NO_FLOW_LPM = 0.5


def pump_pressure(q):
    """Pump outlet pressure (bar) at flow q (L/min), linear between datasheet points."""
    if q <= 0:
        return PUMP_CURVE[0][1]
    for (q1, p1), (q2, p2) in zip(PUMP_CURVE, PUMP_CURVE[1:]):
        if q <= q2:
            return p1 + (p2 - p1) * (q - q1) / (q2 - q1)
    return 0.0


def operating_point(k_total):
    """Pressure P where pump_pressure(k_total*sqrt(P)) == P. Returns (P, total flow)."""
    if k_total <= 0:
        return PUMP_CURVE[0][1], 0.0   # dead-headed: maximum pressure, no flow
    lo, hi = 0.0, PUMP_CURVE[0][1]
    for _ in range(60):
        mid = (lo + hi) / 2
        if pump_pressure(k_total * math.sqrt(mid)) > mid:
            lo = mid
        else:
            hi = mid
    p = (lo + hi) / 2
    return p, k_total * math.sqrt(p)


class Rig:
    def __init__(self, destination="tank", tank_l=TANK_CAPACITY_L, load_cell=False, seed=None,
                 k_return=K_RETURN, k_tap=K_TAP, k_leak=K_LEAK):
        self.rng = random.Random(seed)
        self.destination = destination
        self.tank_l = tank_l
        self.load_cell = load_cell
        self.k_return, self.k_tap, self.k_leak = k_return, k_tap, k_leak
        self.pump_on = True
        self.pump_broken = False
        self.tap_open = False
        self.leak_open = False
        self.load_cell_mode = "ok"         # ok / garbage / missing
        self.pressure_sensor_ok = True
        self._carry = [0.0, 0.0]           # fractional pulses of sensor 1 and 2
        self._no_pressure_s = 0.0
        self.local_stop_reason = None
        self.true = {}                     # real (not measured) values of the last step

    # -- hydraulics
    def hydraulics(self):
        """True pressure and flows (tap, leak, return) for the current state."""
        if not self.pump_on or self.pump_broken or self.tank_l < DRY_SUCTION_L:
            return 0.0, 0.0, 0.0, 0.0
        k_tap = self.k_tap if self.tap_open else 0.0
        k_leak = self.k_leak if self.leak_open else 0.0
        p, _ = operating_point(self.k_return + k_tap + k_leak)
        s = math.sqrt(p)
        return p, k_tap * s, k_leak * s, self.k_return * s

    # -- sensors
    def _flow_sensor(self, i, q, dt):
        """Whole pulses only; the turbine stalls below FLOW_SENSOR_MIN_LPM."""
        if q < FLOW_SENSOR_MIN_LPM:
            self._carry[i] = 0.0
            return 0.0, 0.0
        exact = q * self.rng.gauss(1.0, 0.03) / 60.0 * dt * PULSES_PER_LITRE + self._carry[i]
        pulses = math.floor(exact)
        self._carry[i] = exact - pulses
        litres = pulses / PULSES_PER_LITRE
        return litres / dt * 60.0, litres

    def _weight(self):
        if self.load_cell_mode == "missing":
            return None
        if self.load_cell_mode == "garbage":
            return round(self.rng.choice([-8000.0, 65000.0]), 1)
        return round(EMPTY_DEMIJOHN_G + self.tank_l * 1000.0 + self.rng.gauss(0, 15), 1)

    def step(self, dt):
        p, q_tap, q_leak, q_ret = self.hydraulics()
        # tank balance: return water always comes back; tap/leak water only with destination tank
        if self.destination == "container":
            self.tank_l = max(0.0, self.tank_l - (q_tap + q_leak) / 60.0 * dt)
        tap_lpm, tap_l = self._flow_sensor(0, q_tap, dt)
        ret_lpm, ret_l = self._flow_sensor(1, q_ret, dt)
        pressure = max(0.0, p + self.rng.gauss(0, 0.004)) if self.pressure_sensor_ok else 0.0
        # local dry-run protection, like the firmware
        self.local_stop_reason = None
        if self.pump_on and pressure < DRY_P_BAR and tap_lpm < NO_FLOW_LPM and ret_lpm < NO_FLOW_LPM:
            self._no_pressure_s += dt
            if self._no_pressure_s >= DRY_RUN_S:
                self.pump_on = False
                self.local_stop_reason = "DRY_RUN"
        else:
            self._no_pressure_s = 0.0
        self.true = {"pressure": p, "tap": q_tap, "leak": q_leak, "return": q_ret, "tank_l": self.tank_l}
        body = {
            "tap_flow_lpm": round(tap_lpm, 2), "return_flow_lpm": round(ret_lpm, 2),
            "pressure": round(pressure, 3), "tap_volume_l": round(tap_l, 4),
            "return_volume_l": round(ret_l, 4), "pump_state": "ON" if self.pump_on else "OFF",
            "rssi": -60, "firmware": "sim-2.0",
        }
        if self.load_cell:
            body["tank_weight_g"] = self._weight()
        if not self.pressure_sensor_ok:
            body["pressure_fault"] = True
        if self.local_stop_reason:
            body["local_stop_reason"] = self.local_stop_reason
        return body


def apply_scenario(rig, scenario, step):
    """Open/close taps and inject faults for this step."""
    if scenario == "tap_use":
        rig.tap_open = 3 <= step < 12
    elif scenario == "leak":
        rig.leak_open = step >= 4
    elif scenario == "leak_with_tap":
        rig.leak_open = step >= 4
        rig.tap_open = 10 <= step < 18
    elif scenario == "dry_run":
        rig.tap_open = True
    elif scenario == "pump_fail":
        rig.pump_broken = step >= 3
    elif scenario == "load_cell_fault":
        rig.load_cell_mode = "ok" if step < 4 else ("garbage" if step < 8 else "missing")
    elif scenario == "pressure_fault":
        rig.pressure_sensor_ok = step < 4


def call(url, key, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:5000")
    p.add_argument("--key", help="device API key from POST /api/devices (not needed with --offline)")
    p.add_argument("--offline", action="store_true", help="do not contact a server, print the physics only")
    p.add_argument("--scenario", default="normal",
                   choices=["normal", "tap_use", "leak", "leak_with_tap", "dry_run", "pump_fail",
                            "load_cell_fault", "pressure_fault"])
    p.add_argument("--destination", choices=["tank", "container"], default=None,
                   help="where tap/leak water goes (default: container, like the real rig)")
    p.add_argument("--tank", type=float, default=None, help="litres in the tank at start (default 10; 2 for dry_run)")
    p.add_argument("--load-cell", action="store_true", help="also send tank_weight_g")
    p.add_argument("--interval", type=float, default=2.0, help="seconds between readings (real time)")
    p.add_argument("--steps", type=int, default=30)
    p.add_argument("--seed", type=int, default=None)
    a = p.parse_args(argv)
    if not a.offline and not a.key:
        p.error("--key is required unless --offline is used")
    if a.scenario == "load_cell_fault":
        a.load_cell = True
    destination = a.destination or "container"
    tank = a.tank if a.tank is not None else (2.0 if a.scenario == "dry_run" else TANK_CAPACITY_L)
    rig = Rig(destination=destination, tank_l=tank, load_cell=a.load_cell, seed=a.seed)

    for step in range(a.steps):
        apply_scenario(rig, a.scenario, step)
        body = rig.step(a.interval)
        t = rig.true
        line = (f"[{step:02}] pump={body['pump_state']:3} P={body['pressure']:.3f} bar "
                f"tap={body['tap_flow_lpm']:5.2f} ret={body['return_flow_lpm']:5.2f} L/min "
                f"(true leak {t['leak']:.2f}) tank={t['tank_l']:.2f} L")
        if a.offline:
            print(line + (f" LOCAL STOP {rig.local_stop_reason}" if rig.local_stop_reason else ""))
        else:
            t0 = time.perf_counter()
            status, reply = call(f"{a.url}/api/device/readings", a.key, "POST", body)
            ms = (time.perf_counter() - t0) * 1000
            found = ", ".join(f["type"] for f in reply.get("findings", [])) or "ok"
            print(f"{line} -> {status} {found} ({ms:.0f} ms)")
            cmd = reply.get("command")
            if cmd:
                rig.pump_on = cmd["action"] == "ON"
                print(f"     pump command {cmd['action']} ({cmd['source']}): {cmd.get('reason')}")
                call(f"{a.url}/api/device/commands/{cmd['id']}/ack", a.key, "POST",
                     {"success": True, "pump_state": "ON" if rig.pump_on else "OFF"})
        if step < a.steps - 1:
            time.sleep(a.interval if not a.offline else 0)


if __name__ == "__main__":
    main()
