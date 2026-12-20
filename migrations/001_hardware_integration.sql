-- Migration 001: hardware integration (2 flow sensors, pump, tank / load cell)
-- ONLY ADDS columns and one table. Nothing is dropped or changed, existing rows keep their data.
-- The application does the same automatically on start (app/migrations.py, idempotent).
-- Use this file only for a manual upgrade of an existing smart_water_v2 database:
--     mysql -u root -p smart_water_v2 < migrations/001_hardware_integration.sql
-- Running it twice fails with "Duplicate column name" (MySQL has no ADD COLUMN IF NOT EXISTS);
-- that error is harmless and means the migration was already applied.

ALTER TABLE devices
    ADD COLUMN pump_state VARCHAR(10) NOT NULL DEFAULT 'UNKNOWN',
    ADD COLUMN auto_pump_stop BOOL NOT NULL DEFAULT 1,
    ADD COLUMN dry_run_protection BOOL NOT NULL DEFAULT 1,
    ADD COLUMN dry_run_seconds INTEGER NOT NULL DEFAULT '6',
    ADD COLUMN pump_min_pressure_bar FLOAT NOT NULL DEFAULT '0.05',
    ADD COLUMN pump_off_max_pressure_bar FLOAT NOT NULL DEFAULT '0.08',
    ADD COLUMN no_flow_lpm FLOAT NOT NULL DEFAULT '0.5',
    ADD COLUMN water_destination VARCHAR(10) NOT NULL DEFAULT 'unknown',
    ADD COLUMN tank_capacity_l FLOAT NOT NULL DEFAULT '10',
    ADD COLUMN tank_min_l FLOAT NOT NULL DEFAULT '1.5',
    ADD COLUMN tank_level_source VARCHAR(10) NOT NULL DEFAULT 'estimate',
    ADD COLUMN tank_empty_weight_g FLOAT NOT NULL DEFAULT '0',
    ADD COLUMN tank_mismatch_l FLOAT NOT NULL DEFAULT '1',
    ADD COLUMN tank_volume_est_l FLOAT;

ALTER TABLE sensor_readings
    ADD COLUMN return_flow_lpm FLOAT,
    ADD COLUMN return_volume_l FLOAT,
    ADD COLUMN pump_state VARCHAR(10),
    ADD COLUMN tank_weight_g FLOAT,
    ADD COLUMN tank_volume_l FLOAT,
    ADD COLUMN tank_source VARCHAR(10),
    ADD COLUMN leak_flow_est_lpm FLOAT,
    ADD COLUMN leak_volume_est_l FLOAT;

CREATE TABLE IF NOT EXISTS pump_commands (
	id INTEGER NOT NULL AUTO_INCREMENT,
	device_id INTEGER NOT NULL,
	command VARCHAR(10) NOT NULL,
	source VARCHAR(10) NOT NULL,
	reason VARCHAR(255),
	status VARCHAR(10) NOT NULL,
	requested_by INTEGER,
	created_at DATETIME NOT NULL,
	sent_at DATETIME,
	executed_at DATETIME,
	PRIMARY KEY (id),
	FOREIGN KEY(device_id) REFERENCES devices (id),
	FOREIGN KEY(requested_by) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX ix_pump_commands_device_id ON pump_commands (device_id);
