from datetime import datetime, timedelta

from app.extensions import db
from app.models import Reading, utcnow
from app.services import reports

from .conftest import add_device


def seed(device_id, days=3, liters_per_day=100):
    now = utcnow()
    for d in range(days):
        for _ in range(4):
            db.session.add(Reading(device_id=device_id, flow_rate=5, pressure=3,
                                   volume_liters=liters_per_day / 4,
                                   recorded_at=now - timedelta(days=d, minutes=1)))
    db.session.commit()


def freeze(monkeypatch, *when):
    """Report time in UTC. Istanbul is UTC+3, so 21:00 UTC is local midnight."""
    monkeypatch.setattr(reports, "utcnow", lambda: datetime(*when))


def add_reading(device_id, liters, *when):
    db.session.add(Reading(device_id=device_id, flow_rate=5, pressure=3, volume_liters=liters,
                           recorded_at=datetime(*when)))
    db.session.commit()


def test_savings_ignore_days_before_the_device(client, user, device, monkeypatch):
    device_id, _ = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"baseline_daily_liters": 48}})
    freeze(monkeypatch, 2026, 12, 23, 12, 2)
    add_reading(device_id, 0.05, 2026, 12, 23, 12, 0)     # installed two minutes ago
    for url in (f"/api/devices/{device_id}/reports", "/api/reports"):
        for period in ("daily", "weekly", "monthly"):
            body = client.get(f"{url}?period={period}&count=4", headers=user).get_json()
            assert body["summary"]["total_saved_liters"] == 0.02      # 48 L/day = 0.07 L in 2 minutes
            assert all(b["saved_liters"] == 0 and b["saved_percent"] == 0 for b in body["buckets"][:-1])


def test_savings_count_measured_days_only(client, user, device, monkeypatch):
    device_id, _ = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"baseline_daily_liters": 100}})
    freeze(monkeypatch, 2026, 12, 23, 9, 0)               # Wednesday 12:00 local
    add_reading(device_id, 10, 2026, 12, 20, 9, 0)        # Sunday 12:00: installed, half a day
    add_reading(device_id, 40, 2026, 12, 21, 9, 0)        # Monday: full day
    add_reading(device_id, 20, 2026, 12, 23, 8, 0)        # Tuesday switched off; Wednesday: half a day so far
    body = client.get("/api/reports?period=daily&count=5", headers=user).get_json()
    assert [b["baseline_liters"] for b in body["buckets"]] == [0, 50, 100, 0, 50]
    assert [b["saved_liters"] for b in body["buckets"]] == [0, 40, 60, 0, 30]
    assert body["summary"]["total_saved_liters"] == 130


def test_combined_savings_use_each_device_baseline(client, user, device, monkeypatch):
    first, _ = device
    second, _ = add_device(client, user, uid="esp32-02", baseline_daily_liters=30)
    freeze(monkeypatch, 2026, 12, 23, 9, 0)
    add_reading(first, 10, 2026, 12, 20, 21, 0)           # full Monday
    add_reading(first, 10, 2026, 12, 21, 21, 0)           # full Tuesday
    add_reading(second, 5, 2026, 12, 21, 21, 0)           # second device from Tuesday
    url = "/api/reports?period=daily&count=3"
    assert "total_saved_liters" not in client.get(url, headers=user).get_json()["summary"]  # one has no baseline
    client.patch(f"/api/devices/{first}", headers=user, json={"settings": {"baseline_daily_liters": 100}})
    body = client.get(url, headers=user).get_json()
    assert [b["saved_liters"] for b in body["buckets"]] == [90, 115, 0]


def test_daily_report_and_savings(app, client, user, device):
    device_id, _ = device
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"baseline_daily_liters": 150}})
    seed(device_id)
    r = client.get(f"/api/devices/{device_id}/reports?period=daily&count=7", headers=user)
    assert r.status_code == 200
    body = r.get_json()
    assert len(body["buckets"]) == 7
    assert body["summary"]["total_liters"] == 300
    assert body["buckets"][-1]["liters"] == 100
    assert body["buckets"][-2]["saved_liters"] == 50      # yesterday: a finished day
    assert "total_saved_cost" in body["summary"]


def test_weekly_monthly_and_bad_period(client, user, device):
    device_id, _ = device
    for period in ("weekly", "monthly"):
        r = client.get(f"/api/devices/{device_id}/reports?period={period}&count=3", headers=user)
        assert r.status_code == 200 and len(r.get_json()["buckets"]) == 3
    assert client.get(f"/api/devices/{device_id}/reports?period=yearly", headers=user).status_code == 400


def test_dashboard_and_status(client, user, device):
    device_id, key = device
    client.post("/api/device/readings", headers=key, json={"flow_rate": 2, "pressure": 3, "volume_liters": 10})
    dash = client.get("/api/dashboard", headers=user).get_json()
    assert dash["summary"]["devices"] == 1
    assert dash["summary"]["online"] == 1
    assert dash["summary"]["today_liters"] == 10
    status = client.get(f"/api/devices/{device_id}/status", headers=user).get_json()
    assert status["online"] is True
    assert "uptime_percent" in status["uptime"]
    assert client.get("/api/reports?period=monthly", headers=user).status_code == 200


def test_health(client):
    assert client.get("/api/health").get_json()["database"] is True
