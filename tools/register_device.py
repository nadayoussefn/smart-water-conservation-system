"""Add the ESP32 to your account on the server and store its key for the firmware.

    venv/Scripts/python.exe tools/register_device.py                               # the online server
    venv/Scripts/python.exe tools/register_device.py --server http://localhost:5000

Asks for the e-mail and password of your website account (create the account on the website first).
If the device is already in your account, its rig settings (tank size and so on) are updated too.
The password is not shown or saved. The server address and the device key go into
esp32/smart_water_node/secrets.h; the WiFi name and password already in that file are kept.
"""
import argparse
import getpass
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request

ONLINE = "https://smart-water-backend-0581.onrender.com"
# How the test rig is built: a 5 L jug on the load cell; tap and leak water go to a separate container.
# At 1 L the pump stops. It would suck air at about 0.5 L (assumed, check it on the rig).
RIG_SETTINGS = {"water_destination": "container", "tank_level_source": "load_cell",
                "tank_capacity_l": 5, "tank_min_l": 1}
SKETCH = pathlib.Path(__file__).resolve().parents[1] / "esp32" / "smart_water_node"


def call(server, method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(server + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=90) as r:   # the free server may need a minute to wake up
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def get_key(server, token, uid, name):
    """Create the device, or make a new key if this account already has it. Returns (key, device id)."""
    status, reply = call(server, "GET", "/api/devices", token=token)
    if status != 200:
        raise RuntimeError(reply.get("error", f"HTTP {status}"))
    mine = [d for d in reply["devices"] if d["device_uid"] == uid]
    if mine:
        status, reply = call(server, "PATCH", f"/api/devices/{mine[0]['id']}", {"settings": RIG_SETTINGS}, token)
        if status != 200:
            raise RuntimeError(reply.get("error", f"HTTP {status}"))
        print(f'The device "{uid}" is already in your account; its rig settings were updated. A new key makes the key on the board invalid.')
        if input("Make a new key? (y/n) ").strip().lower() not in ("y", "yes", "e", "evet"):
            raise RuntimeError("stopped, the key was not changed")
        status, reply = call(server, "POST", f"/api/devices/{mine[0]['id']}/rotate-key", token=token)
        device_id = mine[0]["id"]
    else:
        if reply["devices"]:
            print("Note: the website shows only the first device of an account, and yours already has one:",
                  ", ".join(d["name"] or d["device_uid"] for d in reply["devices"]))
        status, reply = call(server, "POST", "/api/devices", {"device_uid": uid, "name": name, "settings": RIG_SETTINGS}, token)
        device_id = reply.get("device", {}).get("id")
    if status not in (200, 201):
        raise RuntimeError(reply.get("error", f"HTTP {status}"))
    return reply["api_key"], device_id


def write_secrets(path, server, key):
    """Set SERVER and API_KEY and leave every other line (WiFi) as it is."""
    if not path.exists():
        path.write_text((path.parent / "secrets.example.h").read_text(encoding="utf-8"), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    for name, value in (("SERVER", server), ("API_KEY", key)):
        text, n = re.subn(rf'^(#define\s+{name}\s+)"[^"]*"', lambda m, v=value: f'{m[1]}"{v}"', text, flags=re.M)
        if n != 1:
            raise RuntimeError(f"{path.name} has no line for {name}")
    path.write_text(text, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default=ONLINE)
    ap.add_argument("--uid", default="rig-esp32", help="technical name, unique on the server")
    ap.add_argument("--name", default="Test rig", help="name shown on the website")
    args = ap.parse_args()
    server = args.server.rstrip("/")

    print(f"Server: {server} (the first answer can take a minute)")
    try:
        email = input("E-mail: ").strip()
        password = getpass.getpass("Password (not shown while typing): ")
        status, reply = call(server, "POST", "/api/auth/login", {"email": email, "password": password})
        if status != 200:
            raise RuntimeError(reply.get("error", f"sign-in failed (HTTP {status})"))
        key, device_id = get_key(server, reply["access_token"], args.uid, args.name)
        write_secrets(SKETCH / "secrets.h", server, key)
    except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
        print("PROBLEM:", e)
        return 1
    print(f"Done: device {device_id}. Its key is in esp32/smart_water_node/secrets.h (not shown, not in git).")
    print("Until the load cell is calibrated (docs/WIRING.md), the website shows a load cell warning.")
    print("Next: fill in the WiFi name and password there and run tools/flash_esp32.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
