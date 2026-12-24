"""tools/register_device.py: adds the board to an account and writes its key next to the WiFi settings."""
import importlib.util
import pathlib

import pytest

_path = pathlib.Path(__file__).resolve().parents[1] / "tools" / "register_device.py"
_spec = importlib.util.spec_from_file_location("register_device", _path)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

SECRETS = '''#define WIFI_SSID "home"
#define WIFI_PASS "p#ss\\"word"
#define SERVER    "http://192.168.1.50:5000"   // comment
#define API_KEY   "old"
'''


@pytest.fixture
def run(client, user, tmp_path, monkeypatch, capsys):
    (tmp_path / "secrets.h").write_text(SECRETS, encoding="utf-8")

    def call(server, method, path, body=None, token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        r = client.open(path, method=method, json=body, headers=headers)
        return r.status_code, r.get_json()

    def _run(email, password, answer="y"):
        answers = iter([email, answer])
        monkeypatch.setattr(tool, "call", call)
        monkeypatch.setattr(tool, "SKETCH", tmp_path)
        monkeypatch.setattr("builtins.input", lambda *_: next(answers))
        monkeypatch.setattr(tool.getpass, "getpass", lambda *_: password)
        monkeypatch.setattr("sys.argv", ["register_device.py", "--server", "https://example.org/"])
        code = tool.main()
        return code, (tmp_path / "secrets.h").read_text(encoding="utf-8"), capsys.readouterr().out
    return _run


def key_of(text):
    return text.split('API_KEY   "')[1].split('"')[0]


def test_registers_and_keeps_wifi(client, user, run):
    me = client.get("/api/auth/me", headers=user).get_json()
    email = me.get("email") or me["user"]["email"]
    code, text, out = run(email, "password123")
    assert code == 0, out
    assert '#define WIFI_SSID "home"\n#define WIFI_PASS "p#ss\\"word"\n' in text
    assert '#define SERVER    "https://example.org"   // comment' in text
    key = key_of(text)
    assert client.get("/api/device/config", headers={"X-API-Key": key}).status_code == 200
    assert key not in out and "password123" not in out

    settings = client.get("/api/devices", headers=user).get_json()["devices"][0]["settings"]
    assert settings["water_destination"] == "container" and settings["tank_level_source"] == "load_cell"
    assert settings["tank_capacity_l"] == 5 and settings["tank_min_l"] == 1

    # again: updates the rig settings and asks before replacing the key
    device_id = client.get("/api/devices", headers=user).get_json()["devices"][0]["id"]
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"tank_capacity_l": 10}})
    code, same, _ = run(email, "password123", answer="n")
    assert code == 1 and key_of(same) == key
    settings = client.get("/api/devices", headers=user).get_json()["devices"][0]["settings"]
    assert settings["tank_capacity_l"] == 5
    code, text, _ = run(email, "password123", answer="y")
    assert code == 0 and key_of(text) != key
    assert client.get("/api/device/config", headers={"X-API-Key": key}).status_code == 401


def test_wrong_password_changes_nothing(run):
    code, text, out = run("nobody@example.com", "wrong-password")
    assert code == 1 and text == SECRETS and "PROBLEM" in out
