# API changes — hardware integration

For the website team. Everything that changed compared to the first version of the API.
How to use the API: `FRONTEND_GUIDE.md`. All endpoints: `README.md`.

The test rig has no valve and no wetness sensor. It has a **pump** (on/off), **two flow sensors**
(tap + return line) and a **load cell** (tank weight).

## Removed (the code is kept as comments, final decision in phase 8)

| Old | New |
|---|---|
| `POST /api/devices/<id>/valve` `{"action": "OPEN"\|"CLOSE"}` | `POST /api/devices/<id>/pump` `{"action": "ON"\|"OFF"}` |
| `GET /api/devices/<id>/valve-commands` | `GET /api/devices/<id>/pump-commands` (list `pump_commands`) |
| `valve_state` of a device | `pump_state`: `ON` / `OFF` / `UNKNOWN` |
| Setting `auto_shutoff` | Setting `auto_pump_stop` |
| Dashboard `summary.valves_closed` | `summary.pumps_running` |
| `valve_state` in `/api/live` | `pump_state` |
| `leak_sensor`, `valve_state` in readings | None |
| Alert type `WATER_DETECTED` | None |

## Added

**Readings** (`/api/devices/<id>/readings`, `latest_reading`):
`tap_flow_lpm` (= `flow_rate`, tap), `return_flow_lpm` (return line), `return_volume_l`,
`pump_state`, `tank_weight_g`, `tank_volume_l`, `tank_source` (`load_cell` / `estimate` / null),
`leak_flow_est_lpm`, `leak_volume_est_l`, `leak_source` (see "Leak amount").
`volume_liters` and the consumption reports count **tap water only**.

**`/api/live`**, per device: `pump_state`, `tap_flow_lpm`, `return_flow_lpm`, `tank_volume_l`, `tank_source`.

**`GET /api/devices/<id>/status`**: `pump_runtime` (`runtime_minutes`, `starts`, `energy_wh`,
`power_w`) and `tank` (`volume_l`, `source`, `estimate_l`, `capacity_l`, `min_l`,
`level_source_setting`, `water_destination`).

**`POST /api/devices/<id>/tank`** `{"volume_l": 10}`: how much water is in the tank after filling it
(only for the estimate, not needed with a load cell). `{"volume_l": null}` turns the estimate off.

**New device settings** (`PATCH /api/devices/<id>` → `settings`):

| Setting | Default | Meaning |
|---|---|---|
| `auto_pump_stop` | true | Stop the pump automatically on a critical leak finding |
| `dry_run_protection` | true | Stop the pump when it runs dry or the tank is low |
| `dry_run_seconds` | 6 | How long "no pressure" must last before the alert |
| `pump_min_pressure_bar` | 0.05 | Pump on and below this = no pressure |
| `pump_off_max_pressure_bar` | 0.08 | Pump off and above this = pump did not stop |
| `no_flow_lpm` | 0.5 | Below this = no flow |
| `water_destination` | `unknown` | Where tap and leak water goes: `tank` / `container` / `unknown` |
| `tank_capacity_l` | 10 (rig: **5**) | Tank size |
| `tank_min_l` | 1.5 (rig: **1**) | The pump stops below this |
| `tank_level_source` | `estimate` | `estimate` (calculated) / `load_cell` (measured) |
| `tank_empty_weight_g` | 0 | Weight of the empty tank, if the scale was not tared with it |
| `tank_mismatch_l` | 1 | Warn when load cell and estimate differ by more than this |
| `leak_warn_lpm` | 0.6 | Estimated leak that gives a warning |
| `leak_alarm_lpm` | 1.4 | Estimated leak that stops the pump |

`tools/register_device.py` sets `container`, `load_cell`, 5 L and 1 L, because the rig is built that way.
`min_pressure_bar` is **0** (off) for new devices instead of 1.0: the pump reaches about 0.5 bar at most.

**New alert types**: `PUMP_NO_PRESSURE` (critical), `TANK_LOW` (critical), `PUMP_NOT_STOPPED`,
`PUMP_LOCAL_STOP`, `LOAD_CELL_FAULT`, `TANK_LEVEL_MISMATCH`, `PRESSURE_SENSOR_FAULT` (warnings).

**Pump commands** have a new status `EXPIRED`: an `ON` that the board did not confirm within 30 s is not carried out
any more. `OFF` never expires.

**Savings** (`saved_liters`, `baseline_liters`) now count only the time the device was online. They can be negative (more
water used than before in the same time).

**"Mark as handled"**: a warning does not come back for `ALERT_COOLDOWN_MINUTES` while its cause lasts. Critical alerts
and `PUMP_LOCAL_STOP` do.

The pump is **never started automatically**. After an automatic stop it must be started from the app.

## Leak amount

The leak tap has no sensor. The amount is calculated from the water balance (`app/services/leak_estimate.py`).

**New fields in `/api/live` (per device) and in readings:**
- `leak_flow_est_lpm`: estimated leak in L/min. `0` = no leak, **`null` = unknown** (not calibrated, pump off or
  just started). Show "–" for `null`, not 0.
- `leak_source`: `curve` (pump curve) / `scale` (load cell) / null
- `leak_calibrated` (only in `/api/live` and in the device): whether the pump curve was measured

**`GET /api/devices/<id>/status`** → `leak`: `flow_lpm`, `source`, `volume_24h_l`, `calibrated`, `calibration_running`.

**New alert types** (without a name on the website the raw type is shown):

| Type | Severity | Suggested title EN / TR |
|---|---|---|
| `LEAK_DETECTED` | critical, stops the pump | Leak detected / Kaçak var |
| `LEAK_SUSPECTED` | warning | Possible leak / Kaçak olabilir |

`leak_detected` stays `false` for `LEAK_SUSPECTED`: a tap that is only just open looks the same.
Boards that report the return flow no longer use the `PRESSURE_DROP` rule, so opening the tap does not stop the pump.

**Calibration:** `GET / POST /api/devices/<id>/leak-calibration`, `{"action": "start" | "finish" | "cancel" | "clear"}`.
`tools/calibrate_leak.py` does this step by step; the website does not need a button for it.
