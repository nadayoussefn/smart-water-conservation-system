# Hardware integration plan

Last update: 2026-12-23

How the Flask + MySQL + Docker + ESP32 backend is adapted to the physical test rig. After each phase the
tests are run, the result is reported and the next phase waits for approval.

## 1. The rig

```
[5 L tank] → [AW500S pump] → [pressure sensor] → main line
                                 ├─ 1st outlet → [flow sensor 1, YF-S201] → normal tap → container
                                 ├─ 2nd outlet → leak tap (no sensor) → container
                                 └─ line goes on → [flow sensor 2, YF-S201] → tank (return line, always open)
```

| Part | Details |
|---|---|
| ESP32 | 30-pin board (ESP32 DevKit V1 type), micro USB, antenna on the module |
| YF-S201 × 2 | 1–30 L/min, pulse output (~450 pulses/L, to be calibrated) |
| DN10 pressure sensor | 5 V supply, 0.5–4.5 V output, 0–1.2 MPa (0–12 bar) |
| AW500S pump | 24 V, 920 mA, 22 W, **2 wires (+/−)** → on/off only |
| Tank | **5 L jug** (2026-12-24; before: 10 L demijohn). Water for about 1 minute with the tap fully open |
| Load cell | 20 kg bar type with an HX711 board, under the tank |
| Display | 20x4 LCD, I2C, 5 V |

AW500S datasheet curve (approximate, read from the graph):

| Head | 0 m | 1 m | 2 m | 3 m | 4 m | 5.2 m |
|---|---|---|---|---|---|---|
| Flow (L/min) | 13.3 | 10.3 | ~8.0 | ~6.3 | ~3.3 | 0 |
| Pressure (bar, ≈) | 0 | 0.10 | 0.20 | 0.29 | 0.39 | 0.51 |

Result: the pressure sensor output stays below about 0.67 V. It is read without a voltage divider in the
most sensitive ESP32 range (0 dB) and protected by a series resistor.

## 2. Decisions

| Topic | Decision |
|---|---|
| Pump control | ON/OFF at a fixed 24 V. No speed control (2-wire pump) |
| Pump switch | **Relay module** (2026-12-22; the first idea was a MOSFET). 5 V coil, COM/NO contacts, flyback diode. The trigger level is set with `PUMP_RELAY` in the firmware |
| Tap and leak water | **Separate container** (2026-12-23). Only the return line goes back to the tank |
| Tank level | **Load cell** (2026-12-23). The estimate stays as the fallback when the load cell cannot be read |
| Features without hardware (wetness sensor, valve) | **Not deleted, kept as comments.** Database columns and tables stay. Final decision in phase 8 |
| Features that need no hardware | Kept (users, several devices, e-mail, reports, night flow) |
| Accuracy target for the leak amount | None yet; the measured accuracy will be reported |

### Pins

| Function | GPIO | Note |
|---|---|---|
| Flow 1 (tap) | 27 | Interrupt input, 10k/20k divider |
| Flow 2 (return) | 26 | Same |
| Pressure | 34 | ADC1 (works together with WiFi), 0 dB, no divider |
| Pump relay | 25 | Floating during reset → relay released, pump off |
| Load cell HX711 DT | 32 | Data |
| Load cell HX711 SCK | 33 | Clock |
| Display SDA / SCL | 21 / 22 | I2C, 10k from each line to GND |

Details and wiring: `docs/WIRING.md`.

### How the tank level and the leak are measured

| | Estimate | Load cell |
|---|---|---|
| Water in the tank | Start volume − water that left (calculated) | Measured by weight (1 g ≈ 1 mL) |
| Dry-run protection | Pressure and both flows ~0, and the estimated level | The same, with the real level |
| Leak | Only from pressure and flows | Also directly: `q_leak = tank drop rate − q_tap` |
| Watch out for | Errors add up over time | Pump vibration, moving water, hoses pulling on the tank, calibration |

The load cell can measure the leak only because tap and leak water go to a **separate container**. If the
water ran back into the tank, its weight would not change.

## 3. Phases

| Phase | Content | State |
|---|---|---|
| 0 | Environment, Docker, tests, healthcheck fix | Done |
| 1 | Data model and a migration that keeps all data | Done |
| 2 | Device API and data processing (two flows, pump state) | Done |
| 3 | Pump control and safety | Done |
| 4 | Physical simulator, firmware, wiring | Done; firmware not run on the real board yet |
| 5 | Calibration on the real rig | **Open** |
| 6 | Leak estimate | Done in simulation; real check open |
| 7 | Reports and website | Open |
| 8 | End-to-end test, final decision on commented code | Open |

### Phase 1 — Data model and migration

- New `Reading` columns: `return_flow_lpm`, `return_volume_l`, `pump_state`, `tank_weight_g`, `tank_volume_l`,
  `leak_flow_est_lpm`, `leak_volume_est_l`.
- There is no separate `tap_flow_lpm` column: the existing `flow_rate` holds the tap flow and `volume_liters`
  the tap volume, so the website keeps working. The API returns both names, and the board may send either.
- The `leak_sensor` column stays because it is `NOT NULL`: without it in the model MySQL would refuse new rows.
- New `Device` columns for the pump and the tank, and a new `pump_commands` table. `valve_commands` stays untouched.
- `migrations/001_hardware_integration.sql` only adds columns and tables, it drops nothing.

### Phase 2 — Device API and data processing

- New payload: `tap_flow_lpm`, `return_flow_lpm`, `pressure`, `tap_volume_l`, `return_volume_l`, `pump_state`,
  `tank_weight_g`, `rssi`, `firmware`.
- Consumption is calculated from the tap flow only; the return line is not consumption.
- The `leak_sensor` check and the `WATER_DETECTED` rule became comments.

### Phase 3 — Pump control

- `services/pump.py`: ON/OFF queue, delivery, acknowledgement.
- A critical finding stops the pump; it is started again by hand only.
- Alerts when the pressure does not rise after ON or does not fall after OFF.
- Dry-run protection: pump on, pressure and both flows ~0 for some seconds → stop and alert.
- The pump stops at a low tank level. A load cell that cannot be read falls back to the estimate with a warning.
- Pump runtime and energy (22 W).
- Added 2026-12-24: an ON command expires after 30 s; the board stops the pump after 30 s without the server; a
  disconnected pressure sensor gives a warning instead of a false leak.

### Phase 4 — Simulator, firmware and wiring

- `tools/simulate_esp32.py`: physical model with the datasheet pump curve, return line, both taps, tank and load
  cell. Scenarios: normal, tap use, leak, leak with tap, dry run, pump fault, load cell fault.
- Firmware: two interrupt inputs, averaged pressure with zero calibration, pump relay, local dry-run protection
  without the server, load cell, display, https server, network in its own task. Not flashed to the board yet.
- Finding in simulation: opening the tap lowers the pressure by about 40 % (0.25 → 0.15 bar), the leak tap by about
  20 %. The old `PRESSURE_DROP` rule stopped the pump on normal tap use and missed the leak. **Solved in phase 6.**

### Phase 5 — Calibration on the real rig

- Pressure zero point (pump off).
- Pulses per litre of both flow sensors, with a measuring cup.
- Load cell: tare with the empty tank, then a known weight. Check the noise while the pump runs.
- Pump curve with `tools/calibrate_leak.py`.

### Phase 6 — Leak estimate (approved 2026-12-23)

- `leak = f(pressure) − tap − return`. f is measured on the rig with the leak tap closed.
- `leak = tank drop rate − tap` from the load cell.
- The load cell gives the amount, the pump curve reacts faster; for an early stop both must agree.
- A fixed baseline was not used: it would treat a leak that was always there as normal.
- Simulation results: `tests/test_leak_estimate.py`.
- Open: real calibration, and a check with leak water collected in a measuring cup.

### Phase 7 — Reports and website

- Show the leak amount, return flow, pump runtime and energy on the website.
- API changes for the website team: `docs/API_CHANGES.md`.

### Phase 8 — Closing

- End-to-end test with the real rig, full run with Docker, all tests.
- Final decision on commented code and unused columns (with approval).

## 4. Open points

- Model and trigger level of the relay module.
- Voltages of the flow sensors and the display before the ESP32 is connected.
- Accuracy target for the leak amount.
- Weight of the empty tank and the position of the pump relative to the tank (suction hose).
