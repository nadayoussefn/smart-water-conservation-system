from datetime import timedelta

from app.extensions import db
from app.models import Reading, utcnow


def seed(device_id, days=3, liters_per_day=100):
    now = utcnow()
    for d in range(days):
        for _ in range(4):
            db.session.add(Reading(device_id=device_id, flow_rate=5, pressure=3,
                                   volume_liters=liters_per_day / 4,
                                   recorded_at=now - timedelta(days=d, minutes=1)))
    db.session.commit()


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
    assert body["buckets"][-1]["saved_liters"] == 50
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
