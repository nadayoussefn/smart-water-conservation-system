from datetime import timedelta

from app.extensions import db
from app.models import Reading, utcnow


def post(client, key, **body):
    body.setdefault("flow_rate", 3.0)
    body.setdefault("pressure", 3.0)
    return client.post("/api/device/readings", headers=key, json=body)


def test_chart_ranges(app, client, user, device):
    device_id, _ = device
    now = utcnow()
    for m in range(0, 60, 5):
        db.session.add(Reading(device_id=device_id, flow_rate=6, pressure=3, volume_liters=1,
                               recorded_at=now - timedelta(minutes=m)))
    db.session.commit()
    body = client.get(f"/api/devices/{device_id}/chart?range=1h", headers=user).get_json()
    assert body["bucket_seconds"] == 60 and len(body["points"]) == 60
    filled = [p for p in body["points"] if p["readings"]]
    assert len(filled) >= 11 and filled[0]["avg_flow_lpm"] == 6
    assert body["total_liters"] >= 11
    assert any(p["avg_flow_lpm"] is None for p in body["points"])  # gaps stay null
    for r in ("6h", "24h", "7d", "30d"):
        assert client.get(f"/api/devices/{device_id}/chart?range={r}", headers=user).status_code == 200
    assert client.get(f"/api/devices/{device_id}/chart?range=2y", headers=user).status_code == 400


def test_live_and_new_alerts(client, user, device):
    _, key = device
    first = client.get("/api/live?after_alert_id=0", headers=user).get_json()
    assert first["last_alert_id"] == 0 and first["new_alerts"] == []
    post(client, key, flow_rate=5.5)
    post(client, key, flow_rate=30)  # was leak_sensor=True
    live = client.get("/api/live?after_alert_id=0", headers=user).get_json()
    assert live["devices"][0]["online"] is True
    assert live["devices"][0]["leak_detected"] is True
    assert len(live["new_alerts"]) == 1 and live["open_alerts"] == 1
    again = client.get(f"/api/live?after_alert_id={live['last_alert_id']}", headers=user).get_json()
    assert again["new_alerts"] == []
