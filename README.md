# Smart Water Conservation System — Backend v2

**Open the website:** https://nadayoussefn.github.io/smart-water-conservation-system/frontend/login.html

**3D simulation (no account needed):** https://nadayoussefn.github.io/smart-water-conservation-system/frontend/twin.html

Flask + MySQL backend for the P04 Smart Water Conservation System. ESP32 boards
(two flow sensors, pressure sensor, load cell, pump relay) send readings over
HTTP; the backend detects leaks, raises alerts, emails the owner, stops the
pump automatically and serves a REST API for the mobile/web app.

The first version of the hardware had a valve and a wetness sensor. The test rig has neither;
`docs/API_CHANGES.md` lists what replaced them.

| Poster goal | How the backend covers it |
|---|---|
| Real-time consumption monitoring | ESP32 posts every 2 s; `/api/dashboard`, `/api/devices/<id>/readings` |
| Leak detection ≥ 90 % accuracy | Detection rules with per-device thresholds; labelled-scenario test (`tests/test_leak_detection.py`). Leak amount on the rig: 200 simulated runs (`tests/test_leak_estimate.py`), not measured on the real rig yet |
| Response ≤ 3 s | Pump command is returned *in the same HTTP response* as the reading (~10 ms server time, reported as `processing_ms`) |
| Automatic water shut-off | Critical findings queue an AUTO pump `OFF`; manual ON/OFF from the app. The pump is never started automatically |
| Analytics & savings reports | Daily / weekly / monthly litres, cost, savings vs. baseline |
| Remote monitoring, ≥ 95 % uptime | Online/offline status, per-device uptime %, `/api/health` for monitoring, auto-reconnect DB pool, Docker `restart: unless-stopped` |

## 1. Project structure

```text
smart-water-system-v2/
├── app/
│   ├── __init__.py          app factory, error handlers, `init-db` command
│   ├── extensions.py        db, JWT, CORS
│   ├── models.py            User, Device, Reading, Alert, PumpCommand
│   ├── routes/
│   │   ├── auth.py          register / login / profile (JWT)
│   │   ├── devices.py       device management, readings, manual pump, tank, status, reports
│   │   ├── device_api.py    endpoints called by the ESP32 (API key)
│   │   ├── alerts.py        list / acknowledge alerts
│   │   ├── dashboard.py     dashboard, combined reports, health check
│   │   └── common.py        helpers (auth decorators, paging, time parsing)
│   └── services/
│       ├── leak_detection.py  detection rules (pure functions)
│       ├── leak_estimate.py   leak amount from the water balance (pure functions)
│       ├── ingestion.py       processes one reading end to end
│       ├── pump.py            pump command queue
│       ├── pump_safety.py     dry-run, tank level and load cell checks
│       ├── valve.py           removed hardware, kept as comments
│       ├── notifications.py   email alerts (background thread)
│       └── reports.py         consumption, savings, uptime
├── frontend/                the website (see frontend/README.md)
├── esp32/smart_water_node/  ESP32 firmware for the test rig
├── tools/                   simulator, device registration, firmware flashing
├── docs/                    wiring, API changes, plan, wiring guide (Turkish)
├── tests/                   pytest suite
├── FRONTEND_GUIDE.md        how the website team uses the API (JS examples)
├── config.py  run.py  wsgi.py  schema.sql
├── requirements.txt  .env.example  Dockerfile  docker-compose.yml
```

## 2. Setup (Windows, local)

```powershell
cd smart-water-system-v2
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then edit .env: DB_PASSWORD, JWT_SECRET_KEY, mail settings
mysql -u root -p < schema.sql # creates the NEW database smart_water_v2 (old smart_water_db is untouched)
python run.py                 # http://localhost:5000  and  http://<your-PC-IP>:5000 for the ESP32
```

`python run.py` also creates missing tables, so `schema.sql` is optional.
Allow Python through Windows Firewall so the ESP32 can reach port 5000.

**With Docker (MySQL included):** `docker compose up --build`

**Tests:** `pytest` (uses in-memory SQLite, no MySQL needed). To run them on MySQL,
set `TEST_DATABASE_URL=mysql+mysqlconnector://user:pass@localhost/empty_test_db`.

## 3. Units and conventions

- Flow in **L/min**, pressure in **bar**, volume in **litres**.
- All times in API responses are UTC ISO-8601 (`...Z`). Reports and night-hour
  detection use `TIMEZONE` (default `Europe/Istanbul`).
- Errors always look like `{"error": "message"}` with a proper HTTP status.
- App endpoints need `Authorization: Bearer <access_token>`.
- ESP32 endpoints need `X-API-Key: <device api key>`.

## 4. Typical flow

1. User registers → gets `access_token`.
2. User adds a device (`POST /api/devices`) → gets the device `api_key` **once**; flash it to the ESP32.
3. ESP32 posts a reading every 2 s; the response contains the pump command, if any.
4. On a critical leak the backend creates an alert, emails the owner and returns `OFF`.
5. ESP32 stops the pump and acknowledges; the app shows the pump as OFF.
6. User fixes the leak, acknowledges the alert and starts the pump from the app.

## 5. API — ESP32 (header `X-API-Key`)

### `POST /api/device/readings`
```json
{ "tap_flow_lpm": 2.1, "return_flow_lpm": 6.4, "pressure": 0.27,
  "tap_volume_l": 0.07, "return_volume_l": 0.21, "pump_state": "ON",
  "tank_weight_g": 8150, "rssi": -61, "firmware": "2.4.0" }
```
Only `tap_flow_lpm` (old name `flow_rate`) and `pressure` are required. `tap_volume_l` (old name
`volume_liters`) = water counted by the tap sensor since the previous report (if omitted, it is
estimated from flow × time). Only tap water counts as consumption; return-line water goes back to
the tank. `local_stop_reason` tells that the board stopped the pump by itself (`DRY_RUN`, `NO_SERVER`).
`"pressure_fault": true` (with `"pressure": 0`) tells that the pressure sensor gives no valid signal.

Response `201`:
```json
{ "reading_id": 120, "leak_detected": true,
  "findings": [{"type": "BURST_HIGH_FLOW", "severity": "critical", "message": "Abnormally high flow 32.6 L/min (limit 20 L/min)"}],
  "command": {"id": 7, "action": "OFF", "source": "AUTO", "reason": "..."},
  "pump_state": "ON", "tank_volume_l": 8.15, "tank_source": "load_cell", "next_report_in_s": 2, "processing_ms": 9.8,
  "server_time": "2026-12-17T11:24:52Z" }
```
`command` is `null` when there is nothing to do. A command is re-sent with every
response until the board acknowledges it. An `ON` command that is not acknowledged within 30 s becomes
`EXPIRED`, so the pump cannot start by surprise when the board comes back online. `OFF` never expires.

| Method & path | Purpose |
|---|---|
| `POST /api/device/commands/<id>/ack` | `{"success": true, "pump_state": "OFF"}` confirm a pump command |
| `GET /api/device/commands` | poll for a pending command between readings |
| `GET /api/device/config` | report interval and thresholds, e.g. at boot |

## 6. API — mobile/web app (header `Authorization: Bearer <token>`)

**Auth**

| Method & path | Body / notes |
|---|---|
| `POST /api/auth/register` | `{"name", "email", "password"}` (≥ 8 chars) → `{user, access_token}` |
| `POST /api/auth/login` | `{"email", "password"}` → `{user, access_token}` |
| `GET /api/auth/me` | current user |
| `PATCH /api/auth/me` | `{"name"}`, `{"notify_email": false}`, or `{"password", "current_password"}` |

**Devices** (a user only ever sees their own devices)

| Method & path | Body / notes |
|---|---|
| `GET /api/devices` | list with online status and pump state |
| `POST /api/devices` | `{"device_uid": "esp32-AA:BB:..", "name", "location", "settings": {...}}` → returns `api_key` once |
| `GET /api/devices/<id>` | details + latest reading + open alert count |
| `PATCH /api/devices/<id>` | `{"name", "location", "settings": {...}}` |
| `DELETE /api/devices/<id>` | deletes the device and its data |
| `POST /api/devices/<id>/rotate-key` | new API key (old one stops working) |
| `POST /api/devices/<id>/pump` | `{"action": "ON" \| "OFF"}` manual control → `202` |
| `POST /api/devices/<id>/tank` | `{"volume_l": 10}` water in the tank after filling it (not needed with a load cell) |
| `GET /api/devices/<id>/pump-commands` | command history (`PENDING → SENT → EXECUTED/FAILED`, `SUPERSEDED` or `EXPIRED`) |
| `GET` / `POST /api/devices/<id>/leak-calibration` | measure the pump for the leak estimate; use `tools/calibrate_leak.py` |
| `GET /api/devices/<id>/readings` | `?limit=100&offset=0&since=…&until=…` newest first |
| `GET /api/devices/<id>/status` | online, last seen, uptime % (`?hours=24`), pending command, pump runtime and energy, tank |
| `GET /api/devices/<id>/reports` | `?period=daily\|weekly\|monthly&count=7` |

**Device settings** (all optional, per device)

| Setting | Default | Meaning |
|---|---|---|
| `auto_pump_stop` | `true` | stop the pump automatically on critical leak findings |
| `max_flow_lpm` | 20 | above this = burst |
| `min_pressure_bar` | 0 (off) | below this = low pressure warning; the rig only reaches about 0.5 bar |
| `pressure_drop_percent` | 30 | sudden drop vs. average of last 5 readings (not used for boards that report the return flow) |
| `leak_warn_lpm` / `leak_alarm_lpm` | 0.6 / 1.4 | estimated leak that warns / stops the pump |
| `continuous_flow_minutes` | 30 | non-stop flow longer than this = hidden leak |
| `min_flow_lpm` | 0.2 | below this counts as "no flow" |
| `night_start_hour` / `night_end_hour` | 1 / 5 | night window (local time; may cross midnight) |
| `night_flow_lpm` | 0.5 | flow above this at night = warning |
| `baseline_daily_liters` | null | usage before the system, used for savings |

Pump, tank and load cell settings: `docs/API_CHANGES.md`.

**Alerts, dashboard, reports**

| Method & path | Notes |
|---|---|
| `GET /api/alerts` | `?device_id=&acknowledged=false&severity=critical&limit=&offset=` |
| `POST /api/alerts/<id>/acknowledge` | mark as handled |
| `POST /api/alerts/acknowledge-all` | |
| `GET /api/live` | small payload for refreshing every 2–3 s: each device's flow, pressure, pump, tank, online; `?after_alert_id=N` returns only new alerts (for popups) |
| `GET /api/devices/<id>/chart` | `?range=1h\|6h\|24h\|7d\|30d` ready-to-plot points (avg/max flow, avg/min pressure, litres); gaps are `null` |
| `GET /api/dashboard` | summary (devices, online, open alerts, today/7-day/month litres), device cards, last 5 alerts |
| `GET /api/reports` | combined report for all devices, same query as device reports |
| `GET /api/health` | `200` if DB is reachable, `503` otherwise (no login) |

Report buckets contain `liters`, `cubic_meters`, `cost`, `peak_flow_lpm`,
`readings`, `alerts`, and when a baseline is set `baseline_liters`,
`saved_liters`, `saved_percent`, `saved_cost`. Savings only count the time the
device was online: with a baseline of 24 L per day, 2 hours of measuring are compared with 2 L. Price comes from `WATER_PRICE_PER_M3`.

## 7. Leak detection rules

| Type | Severity | Trigger |
|---|---|---|
| `BURST_HIGH_FLOW` | critical | flow > `max_flow_lpm` |
| `LEAK_DETECTED` | critical | estimated leak ≥ `leak_alarm_lpm` |
| `LEAK_SUSPECTED` | warning | estimated leak ≥ `leak_warn_lpm`, or not calibrated and the pressure fell while less water passes the flow sensors |
| `PRESSURE_DROP` | critical (warning if no flow) | only boards without a return flow sensor: pressure dropped ≥ `pressure_drop_percent` vs. recent average |
| `LOW_PRESSURE` | warning | pressure < `min_pressure_bar` |
| `CONTINUOUS_FLOW` | warning | flow never stopped for `continuous_flow_minutes` |
| `NIGHT_FLOW` | warning | flow ≥ `night_flow_lpm` during the night window |

Critical findings stop the pump (if `auto_pump_stop`). Warnings only alert. The leak rules are
skipped while the pump is off. Dry run, tank level and load cell checks are separate alerts
(`docs/API_CHANGES.md`).

**Leak amount on the rig.** The leak tap has no flow sensor, so the leak is what is missing in the water
balance: `pump delivery at this pressure - tap flow - return flow`. The pump delivery is measured once with
`tools/calibrate_leak.py` (about 3 minutes, again after changing the pump or a sensor). On our rig tap and leak water go to a
separate container (`water_destination = container`), so the load cell measures the leak as well, from the
falling tank weight. The load cell is more exact and the pump curve is faster; for an early stop both must
agree. Limits: below about 1 L/min the flow sensors read 0, so a tap that is only just open looks like
a small leak and gives a warning, not a stop. In simulation (100 rigs with different pump and sensor errors)
a leak of 1.8 L/min was always found and the error was typically below 0.2 L/min; real accuracy must still
be measured on the rig.

The same alert type is not repeated for a device within `ALERT_COOLDOWN_MINUTES`
while it is unacknowledged, so users are not spammed every 2 seconds. A warning that was marked as
handled stays quiet for the same time, even if its cause lasts. Critical alerts and `PUMP_LOCAL_STOP`
are created again at once, because they mean that something new happened.

## 8. Email alerts

Set `MAIL_ENABLED=true` and the SMTP values in `.env`. For Gmail, turn on 2-step
verification and create an **App Password**; use it as `MAIL_PASSWORD`. Emails
are sent in the background so the ESP32 response is never delayed. Users can
turn emails off with `PATCH /api/auth/me {"notify_email": false}`.

## 9. Demo without hardware

```bash
# 1. register + add a device (copy the api_key), then:
python tools/simulate_esp32.py --key swk_xxx --scenario leak   # or normal | tap_use | leak_with_tap | dry_run | pump_fail | load_cell_fault | pressure_fault
python tools/simulate_esp32.py --offline --scenario dry_run --load-cell   # physics only, no server
```

The simulator models the test rig (AW500S pump curve, two flow sensors, 10 L tank).
The old random simulator (firmware 1.x, valve) is kept as `tools/simulate_esp32_legacy.py`.

## 10. ESP32 firmware

`esp32/smart_water_node/smart_water_node.ino` (firmware 2.x) drives the test rig: two
flow sensors (tap + return line) by interrupt, the pressure sensor by ADC, the pump
through a relay module, an HX711 load cell under the tank and a 20x4 I2C display. It posts JSON
every 2 s, executes and acknowledges pump ON/OFF commands, and stops the pump locally
when it runs dry, or when it has had no contact with the server for 30 s. `tools/register_device.py` adds the board to an
account and `tools/flash_esp32.py` builds and flashes the firmware. Wiring, pins and calibration:
`docs/WIRING.md`. The 1.x firmware (valve + wetness sensor) is kept in
`esp32/smart_water_node_legacy/`.

## 11. Website

The website refreshes by polling: `GET /api/live` every 3 s and `GET /api/dashboard`
every 30 s. See **FRONTEND_GUIDE.md** for login, polling, Chart.js and pump-button examples.

## 12. Security notes

- Device API keys are stored only as SHA-256 hashes; passwords with Werkzeug hashing.
- Change `SECRET_KEY` and `JWT_SECRET_KEY` before deploying, and never commit `.env`.
- When deployed on the internet, put the API behind HTTPS (e.g. a reverse proxy)
  and set `CORS_ORIGINS` to the frontend's address.
