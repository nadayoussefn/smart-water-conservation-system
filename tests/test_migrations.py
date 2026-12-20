"""Faz 1: additive schema upgrade keeps existing data and is idempotent."""
from sqlalchemy import inspect, text

from app.extensions import db
from app.migrations import upgrade
from app.models import Device, PumpCommand, Reading

from .conftest import add_device

NEW_DEVICE_COLUMNS = [
    "pump_state", "auto_pump_stop", "dry_run_protection", "dry_run_seconds",
    "pump_min_pressure_bar", "pump_off_max_pressure_bar", "no_flow_lpm",
    "water_destination", "tank_capacity_l", "tank_min_l", "tank_level_source",
    "tank_empty_weight_g", "tank_mismatch_l", "tank_volume_est_l",
]
NEW_READING_COLUMNS = [
    "return_flow_lpm", "return_volume_l", "pump_state", "tank_weight_g",
    "tank_volume_l", "tank_source", "leak_flow_est_lpm", "leak_volume_est_l",
]


def _columns(table):
    return {c["name"] for c in inspect(db.engine).get_columns(table)}


def _make_old_schema():
    """Turn the freshly created schema back into the pre-integration one."""
    with db.engine.begin() as conn:
        conn.execute(text("DROP TABLE pump_commands"))
        for col in NEW_DEVICE_COLUMNS:
            conn.execute(text(f"ALTER TABLE devices DROP COLUMN {col}"))
        for col in NEW_READING_COLUMNS:
            conn.execute(text(f"ALTER TABLE sensor_readings DROP COLUMN {col}"))


def test_upgrade_on_current_schema_adds_nothing(app):
    assert upgrade() == []
    assert upgrade() == []


def test_upgrade_adds_columns_and_keeps_existing_rows(app, client, user):
    device_id, key = add_device(client, user)
    for flow in (1.0, 2.0, 3.0):
        r = client.post("/api/device/readings", headers=key, json={"flow_rate": flow, "pressure": 0.3})
        assert r.status_code == 201
    db.session.remove()
    _make_old_schema()
    assert "pump_state" not in _columns("devices")
    assert not inspect(db.engine).has_table("pump_commands")

    added = upgrade()

    assert set(added) == ({f"devices.{c}" for c in NEW_DEVICE_COLUMNS}
                          | {f"sensor_readings.{c}" for c in NEW_READING_COLUMNS})
    assert inspect(db.engine).has_table("pump_commands")
    # old rows are intact and the new NOT NULL columns got their defaults
    assert Reading.query.count() == 3
    assert [r.flow_rate for r in Reading.query.order_by(Reading.id)] == [1.0, 2.0, 3.0]
    d = db.session.get(Device, device_id)
    assert d.name == "Kitchen"
    assert d.pump_state == "UNKNOWN"
    assert d.auto_pump_stop is True and d.dry_run_protection is True
    assert d.tank_capacity_l == 10.0 and d.tank_level_source == "estimate"
    assert d.water_destination == "unknown" and d.tank_volume_est_l is None
    assert Reading.query.first().return_flow_lpm is None
    # second run: nothing left to add
    assert upgrade() == []


def test_new_reading_fields_and_pump_command_roundtrip(app, client, user):
    device_id, _ = add_device(client, user)
    r = Reading(device_id=device_id, flow_rate=2.0, pressure=0.25, return_flow_lpm=6.5,
                return_volume_l=0.2, pump_state="ON", tank_weight_g=8200.0, tank_volume_l=8.2,
                tank_source="load_cell")
    db.session.add(r)
    db.session.add(PumpCommand(device_id=device_id, command="OFF", source="MANUAL"))
    db.session.commit()
    body = Reading.query.first().to_dict()
    assert body["tap_flow_lpm"] == 2.0 and body["return_flow_lpm"] == 6.5
    assert body["pump_state"] == "ON" and body["tank_volume_l"] == 8.2
    assert body["tank_source"] == "load_cell" and body["leak_flow_est_lpm"] is None
    cmd = PumpCommand.query.first().to_dict()
    assert cmd["command"] == "OFF" and cmd["status"] == "PENDING"


def test_device_settings_include_pump_and_tank(client, user):
    device_id, _ = add_device(client, user)
    body = client.get(f"/api/devices/{device_id}", headers=user).get_json()
    s = body["settings"]
    assert s["tank_capacity_l"] == 10.0 and s["tank_level_source"] == "estimate"
    assert s["auto_pump_stop"] is True and s["dry_run_seconds"] == 6
    assert body["pump_state"] == "UNKNOWN"
