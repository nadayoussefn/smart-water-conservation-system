# Test plan: K1 leak detection accuracy, K2 false alarm rate

Owners in the KPI table: Teoman Dakoğlu, Nada Youssef. Status: draft for team review.

| KPI | Target | Definition |
|---|---|---|
| K1 leak detection accuracy | ≥ 90 % | (TP + TN) / all runs |
| K2 false alarm rate | ≤ 5 % (to be confirmed) | false alarms / all alarms = FP / (TP + FP) |

A run is one decision. Leak run: an alert after the leak starts = TP, no alert = FN.
Normal run: any leak alert = FP, no alert = TN. Leak alerts are `LEAK_DETECTED`, `LEAK_SUSPECTED`,
`NIGHT_FLOW`, `CONTINUOUS_FLOW`, `BURST_HIGH_FLOW` and `PRESSURE_DROP`; tank and pump alerts are not counted.

## 1. Before the test

Finish `docs/WIRING.md`, section 3: relay trigger level, flow sensors, load cell and the leak calibration
(`tools/calibrate_leak.py`). Without the calibration the results do not count.

## 2. Test cases

Each run takes about 3 minutes with the pump running. Open the tap or the leak tap after 1 minute.
Fill the tank before every run. Suggested: 5 runs per case, 55 runs, about 3–4 hours with refilling.

| Scenario | Label | What to do |
|---|---|---|
| `pump_only` | normal | Both taps closed |
| `tap_half` | normal | Tap half open for 1 minute |
| `tap_full` | normal | Tap fully open for 1 minute |
| `tap_barely_open` | normal | Tap just open (below 1 L/min) for 1 minute |
| `night_pump_only` | normal | Both taps closed, night window active* |
| `night_tap_1min` | normal | Tap open for 1 minute, night window active* |
| `leak_full` | leak | Leak tap fully open |
| `leak_half` | leak | Leak tap about half open (about 1 L/min) |
| `leak_drip` | leak | Leak tap just open (about 0.3 L/min) |
| `leak_during_tap` | leak | Tap open, then the leak tap fully open |
| `night_leak` | leak | Leak tap fully open, night window active* |

\* Set `night_start_hour` / `night_end_hour` with `PATCH /api/devices/<id>` so that the test hour is inside the
window, and set them back afterwards. For all other runs the window must not contain the test hour.

## 3. One run

1. Write scenario and label in the sheet **before** the run.
2. Mark all alerts as handled on the website. Otherwise the 10-minute cooldown hides a repeated alert.
3. Start the pump and wait 1 minute with both taps closed.
4. Do the action of the scenario. For a leak run, start a stopwatch when the leak tap opens.
5. Write down: alert (0/1), seconds to the first alert, pump stopped (0/1).
6. For leak runs, collect the leak water for 1 minute in a measuring cup to know the real leak flow.

Sheet (CSV):

```
scenario,label,alert,delay_s,pump_stopped
leak_full,leak,1,8,1
tap_full,normal,0,,0
```

Result: `python tools/evaluate_kpi.py --sheet results.csv`

## 4. Simulation results (not a KPI result)

`python tools/evaluate_kpi.py` sends the simulated rig through the backend, 6 runs per scenario, 66 runs:

```
K1 / K2 - SIMULATION, 6 runs per scenario, seed 497

K1 accuracy          72.7 %   (target >= 90 %)
K2 false alarm rate  33.3 %   (target <= 5 %, to be confirmed)
Sensitivity          80.0 %
Runs 66: TP 24, FN 6, FP 12, TN 24; pump stopped without a leak: 0

scenario          label      alert    stop   median delay
pump_only         normal       0/6     0/6              -
tap_half          normal       0/6     0/6              -
tap_full          normal       0/6     0/6              -
tap_barely_open   normal       6/6     0/6              -
night_pump_only   normal       0/6     0/6              -
night_tap_1min    normal       6/6     0/6              -
leak_full         leak         6/6     6/6            8 s
leak_half         leak         6/6     0/6           19 s
leak_drip         leak         0/6     0/6              -
leak_during_tap   leak         6/6     6/6           11 s
night_leak        leak         6/6     6/6            8 s
```

The percentages depend on the mix of scenarios. Three scenarios cause all errors:

| Scenario | Result | Reason | Proposal |
|---|---|---|---|
| `night_tap_1min` | always a false alarm | `NIGHT_FLOW` reacts to a single reading | Alert only after 5 minutes of flow |
| `tap_barely_open` | always a false warning | The YF-S201 reads 0 below about 1 L/min, so it looks like a leak (known limit, `docs/WIRING.md` section 5) | State the limit |
| `leak_drip` | never found | About 0.3 L/min is below the 0.6 L/min warning limit | State the smallest leak the system finds |

The time from leak to alert is about 8 s for a full leak, while K3 asks for ≤ 3 s. The estimate needs
several readings at a 2 s interval, so K3 needs a decision too.

## 5. Open questions

1. Is ≤ 5 % the target for K2?
2. Do warnings (`LEAK_SUSPECTED`, `NIGHT_FLOW`) count as alarms, or only alerts that stop the pump?
3. Which is the smallest leak the system must find?
4. Should `NIGHT_FLOW` wait 5 minutes?
