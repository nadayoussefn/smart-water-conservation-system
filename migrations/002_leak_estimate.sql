-- Leak estimate (Faz 6). Adds columns only; no data is changed or deleted.
-- Usually not needed: the server adds missing columns by itself when it starts.
-- Run once, after 001:  mysql -u root -p smart_water_v2 < migrations/002_leak_estimate.sql
-- A second run stops with "Duplicate column", which is harmless.

ALTER TABLE devices
    ADD COLUMN leak_warn_lpm FLOAT NOT NULL DEFAULT '0.6',
    ADD COLUMN leak_alarm_lpm FLOAT NOT NULL DEFAULT '1.4',
    ADD COLUMN pump_curve_json TEXT,
    ADD COLUMN leak_cal_started_at DATETIME;

ALTER TABLE sensor_readings
    ADD COLUMN leak_source VARCHAR(10);
