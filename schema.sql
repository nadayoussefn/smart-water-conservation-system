-- Smart Water Conservation System, schema v2 + hardware integration (MySQL 8)
-- Uses a NEW database so your old smart_water_db tables and data stay untouched.
-- Run:  mysql -u root -p < schema.sql      (for a NEW, empty database)
-- An EXISTING smart_water_v2 database is upgraded without data loss by
-- `flask --app run upgrade-db` (also runs automatically on start), or by
-- the numbered files in migrations/.
-- This file is generated from app/models.py.

CREATE DATABASE IF NOT EXISTS smart_water_v2 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE smart_water_v2;

CREATE TABLE IF NOT EXISTS users (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(100) NOT NULL,
	email VARCHAR(255) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	notify_email BOOL NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE IF NOT EXISTS devices (
	id INTEGER NOT NULL AUTO_INCREMENT,
	device_uid VARCHAR(50) NOT NULL,
	name VARCHAR(100) NOT NULL,
	location VARCHAR(150),
	owner_id INTEGER NOT NULL,
	api_key_hash VARCHAR(64) NOT NULL,
	valve_state VARCHAR(10) NOT NULL,
	auto_shutoff BOOL NOT NULL,
	pump_state VARCHAR(10) NOT NULL DEFAULT 'UNKNOWN',
	auto_pump_stop BOOL NOT NULL DEFAULT 1,
	dry_run_protection BOOL NOT NULL DEFAULT 1,
	dry_run_seconds INTEGER NOT NULL DEFAULT '6',
	pump_min_pressure_bar FLOAT NOT NULL DEFAULT '0.05',
	pump_off_max_pressure_bar FLOAT NOT NULL DEFAULT '0.08',
	no_flow_lpm FLOAT NOT NULL DEFAULT '0.5',
	water_destination VARCHAR(10) NOT NULL DEFAULT 'unknown',
	tank_capacity_l FLOAT NOT NULL DEFAULT '10',
	tank_min_l FLOAT NOT NULL DEFAULT '1.5',
	tank_level_source VARCHAR(10) NOT NULL DEFAULT 'estimate',
	tank_empty_weight_g FLOAT NOT NULL DEFAULT '0',
	tank_mismatch_l FLOAT NOT NULL DEFAULT '1',
	tank_volume_est_l FLOAT,
	max_flow_lpm FLOAT NOT NULL,
	min_pressure_bar FLOAT NOT NULL,
	pressure_drop_percent FLOAT NOT NULL,
	continuous_flow_minutes INTEGER NOT NULL,
	min_flow_lpm FLOAT NOT NULL,
	night_start_hour INTEGER NOT NULL,
	night_end_hour INTEGER NOT NULL,
	night_flow_lpm FLOAT NOT NULL,
	leak_warn_lpm FLOAT NOT NULL DEFAULT '0.6',
	leak_alarm_lpm FLOAT NOT NULL DEFAULT '1.4',
	pump_curve_json TEXT,
	leak_cal_started_at DATETIME,
	baseline_daily_liters FLOAT,
	last_seen_at DATETIME,
	firmware_version VARCHAR(30),
	rssi INTEGER,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE UNIQUE INDEX ix_devices_api_key_hash ON devices (api_key_hash);
CREATE UNIQUE INDEX ix_devices_device_uid ON devices (device_uid);
CREATE INDEX ix_devices_owner_id ON devices (owner_id);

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

CREATE TABLE IF NOT EXISTS sensor_readings (
	id BIGINT NOT NULL AUTO_INCREMENT,
	device_id INTEGER NOT NULL,
	flow_rate FLOAT NOT NULL,
	pressure FLOAT NOT NULL,
	leak_sensor BOOL NOT NULL,
	volume_liters FLOAT NOT NULL,
	valve_state VARCHAR(10),
	leak_detected BOOL NOT NULL,
	recorded_at DATETIME NOT NULL,
	return_flow_lpm FLOAT,
	return_volume_l FLOAT,
	pump_state VARCHAR(10),
	tank_weight_g FLOAT,
	tank_volume_l FLOAT,
	tank_source VARCHAR(10),
	leak_flow_est_lpm FLOAT,
	leak_volume_est_l FLOAT,
	leak_source VARCHAR(10),
	PRIMARY KEY (id),
	FOREIGN KEY(device_id) REFERENCES devices (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX ix_readings_device_time ON sensor_readings (device_id, recorded_at);

CREATE TABLE IF NOT EXISTS valve_commands (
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

CREATE INDEX ix_valve_commands_device_id ON valve_commands (device_id);

CREATE TABLE IF NOT EXISTS alerts (
	id INTEGER NOT NULL AUTO_INCREMENT,
	device_id INTEGER NOT NULL,
	reading_id BIGINT,
	alert_type VARCHAR(40) NOT NULL,
	severity VARCHAR(10) NOT NULL,
	message VARCHAR(255) NOT NULL,
	acknowledged BOOL NOT NULL,
	acknowledged_at DATETIME,
	email_sent BOOL NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(device_id) REFERENCES devices (id),
	FOREIGN KEY(reading_id) REFERENCES sensor_readings (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX ix_alerts_created_at ON alerts (created_at);
CREATE INDEX ix_alerts_device_id ON alerts (device_id);

