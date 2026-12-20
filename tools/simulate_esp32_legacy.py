"""LEGACY (firmware 1.x, valve + wetness sensor). Kept for reference; the rig now uses
tools/simulate_esp32.py. Decision in Faz 8.

Pretend to be an ESP32 so you can demo the backend without hardware.

    python tools/simulate_esp32_legacy.py --key swk_... [--url http://localhost:5000] [--scenario normal|leak|burst|night]

It sends a reading every --interval seconds, prints the server reply, and
"executes" valve commands by acknowledging them like the real board would."""
import argparse
import json
import random
import time
import urllib.error
import urllib.request


def call(url, key, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def sample(scenario, step, valve_open):
    if not valve_open:
        return 0.0, 3.2, False
    flow = max(0.0, random.gauss(4, 1.5)) if random.random() < 0.6 else 0.0
    pressure = random.gauss(3.0, 0.05)
    leak = False
    if scenario == "leak" and step >= 5:
        leak = True
    if scenario == "burst" and step >= 5:
        flow, pressure = random.uniform(25, 35), random.uniform(1.0, 1.4)
    if scenario == "night":
        flow = random.uniform(0.8, 1.5)
    return round(flow, 2), round(pressure, 2), leak


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:5000")
    p.add_argument("--key", required=True, help="device API key from POST /api/devices")
    p.add_argument("--scenario", default="normal", choices=["normal", "leak", "burst", "night"])
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--steps", type=int, default=30)
    a = p.parse_args()

    valve_open = True
    for step in range(a.steps):
        flow, pressure, leak = sample(a.scenario, step, valve_open)
        body = {"flow_rate": flow, "pressure": pressure, "leak_sensor": leak,
                "volume_liters": round(flow / 60 * a.interval, 3),
                "valve_state": "OPEN" if valve_open else "CLOSED", "rssi": -60, "firmware": "sim-1.0"}
        t0 = time.perf_counter()
        status, reply = call(f"{a.url}/api/device/readings", a.key, "POST", body)
        ms = (time.perf_counter() - t0) * 1000
        found = ", ".join(f["type"] for f in reply.get("findings", [])) or "ok"
        print(f"[{step:02}] flow={flow:5.2f} L/min p={pressure:4.2f} bar -> {status} {found} ({ms:.0f} ms)")
        cmd = reply.get("command")
        if cmd:
            valve_open = cmd["action"] == "OPEN"
            print(f"     valve command {cmd['action']} ({cmd['source']}): {cmd.get('reason')}")
            call(f"{a.url}/api/device/commands/{cmd['id']}/ack", a.key, "POST",
                 {"success": True, "valve_state": "OPEN" if valve_open else "CLOSED"})
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
