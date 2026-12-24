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


def online(device_id, liters, start, end):
    """One reading a minute from start to end (UTC); the first one carries the litres."""
    t = datetime(*start)
    while t <= datetime(*end):
        db.session.add(Reading(device_id=device_id, flow_rate=5, pressure=3, volume_liters=liters, recorded_at=t))
        liters, t = 0, t + timedelta(minutes=1)
    db.session.commit()


def set_baseline(client, user, device_id, liters):
    client.patch(f"/api/devices/{device_id}", headers=user, json={"settings": {"baseline_daily_liters": liters}})


def test_savings_ignore_days_before_the_device(client, user, device, monkeypatch):
    device_id, _ = device
    set_baseline(client, user, device_id, 48)
    freeze(monkeypatch, 2026, 12, 23, 12, 2)
    online(device_id, 0.05, (2026, 12, 23, 12, 0), (2026, 12, 23, 12, 2))      # installed two minutes ago
    for url in (f"/api/devices/{device_id}/reports", "/api/reports"):
        for period in ("daily", "weekly", "monthly"):
            body = client.get(f"{url}?period={period}&count=4", headers=user).get_json()
            assert body["summary"]["total_saved_liters"] == 0.02      # 48 L/day = 0.07 L in 2 minutes
            assert all(b["saved_liters"] == 0 and b["saved_percent"] == 0 for b in body["buckets"][:-1])


def test_savings_do_not_count_the_time_the_device_was_off(client, user, device, monkeypatch):
    device_id, _ = device
    set_baseline(client, user, device_id, 24)                                  # 1 L an hour
    freeze(monkeypatch, 2026, 12, 23, 20, 0)
    online(device_id, 0.5, (2026, 12, 21, 9, 0), (2026, 12, 21, 11, 0))        # Monday: 2 hours, then switched off
    online(device_id, 0.5, (2026, 12, 23, 6, 0), (2026, 12, 23, 7, 0))         # Wednesday: 1 hour,
    online(device_id, 2, (2026, 12, 23, 15, 0), (2026, 12, 23, 16, 0))         # and 1 more in the evening
    body = client.get("/api/reports?period=daily&count=3", headers=user).get_json()
    assert [b["baseline_liters"] for b in body["buckets"]] == [2, 0, 2]
    assert [b["saved_liters"] for b in body["buckets"]] == [1.5, 0, -0.5]
    assert body["summary"]["total_saved_liters"] == 1
    week = client.get("/api/reports?period=weekly&count=2", headers=user).get_json()
    assert [b["saved_liters"] for b in week["buckets"]] == [0, 1]


def test_savings_after_a_short_test_are_not_a_whole_day(client, user, device, monkeypatch):
    """Seen on the live site: 4 minutes of data in 6.5 hours were shown as 3.4 L saved."""
    device_id, _ = device
    set_baseline(client, user, device_id, 12.5)
    freeze(monkeypatch, 2026, 12, 24, 17, 38)
    online(device_id, 0, (2026, 12, 24, 11, 7), (2026, 12, 24, 11, 11))
    assert client.get("/api/reports", headers=user).get_json()["summary"]["total_saved_liters"] == 0.03


def test_combined_savings_use_each_device_baseline(client, user, device, monkeypatch):
    first, _ = device
    second, _ = add_device(client, user, uid="esp32-02", baseline_daily_liters=48)
    freeze(monkeypatch, 2026, 12, 23, 9, 0)
    online(first, 1, (2026, 12, 21, 9, 0), (2026, 12, 21, 11, 0))
    online(first, 1, (2026, 12, 22, 9, 0), (2026, 12, 22, 10, 0))
    online(second, 0.5, (2026, 12, 22, 9, 30), (2026, 12, 22, 10, 30))         # overlaps with the first one
    url = "/api/reports?period=daily&count=3"
    assert "total_saved_liters" not in client.get(url, headers=user).get_json()["summary"]  # one has no baseline
    set_baseline(client, user, first, 96)
    body = client.get(url, headers=user).get_json()
    assert [b["saved_liters"] for b in body["buckets"]] == [7, 4.5, 0]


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
    assert {"baseline_liters", "saved_liters", "saved_percent", "saved_cost"} <= set(body["buckets"][-1])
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
