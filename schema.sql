-- Smart Water Conservation System, schema v2 (MySQL 8)
-- Uses a NEW database so your old smart_water_db tables and data stay untouched.
-- Run:  mysql -u root -p < schema.sql
-- (Alternatively `flask --app run init-db` or `python run.py` creates the same tables.)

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
	max_flow_lpm FLOAT NOT NULL, 
	min_pressure_bar FLOAT NOT NULL, 
	pressure_drop_percent FLOAT NOT NULL, 
	continuous_flow_minutes INTEGER NOT NULL, 
	min_flow_lpm FLOAT NOT NULL, 
	night_start_hour INTEGER NOT NULL, 
	night_end_hour INTEGER NOT NULL, 
	night_flow_lpm FLOAT NOT NULL, 
	baseline_daily_liters FLOAT, 
	last_seen_at DATETIME, 
	firmware_version VARCHAR(30), 
	rssi INTEGER, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(owner_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE UNIQUE INDEX ix_devices_device_uid ON devices (device_uid);
CREATE UNIQUE INDEX ix_devices_api_key_hash ON devices (api_key_hash);
CREATE INDEX ix_devices_owner_id ON devices (owner_id);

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

