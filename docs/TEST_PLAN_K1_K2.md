# Test plan: leak detection accuracy (K1) and false alarm rate (K2)

Responsible: Teoman Dakoğlu, Nada Youssef
Status: draft for team review. No measurements on the real rig yet.

## 1. What is measured

| KPI | Target | Definition |
|---|---|---|
| K1: leak detection accuracy | ≥ 90 % | (TP + TN) / all runs |
| K2: false alarm rate | ≤ 5 % (to be confirmed) | FP / (TP + FP): the share of alarms that were false |

Each run gives one result:

| | Leak alert | No leak alert |
|---|---|---|
| **Leak run** | true positive (TP) | false negative (FN) |
| **Normal run** | false positive (FP) | true negative (TN) |

Leak alerts are `LEAK_DETECTED`, `LEAK_SUSPECTED`, `NIGHT_FLOW`, `CONTINUOUS_FLOW`, `BURST_HIGH_FLOW` and
`PRESSURE_DROP`. Pump and tank alerts are not counted.

## 2. Before the tests

- Complete the first start and calibration in [WIRING.md](WIRING.md), section 3, including the leak calibration
  (`tools/calibrate_leak.py`). Runs made before the calibration are not valid.
- Prepare a stopwatch, a measuring cup and the test sheet (section 4).

## 3. Test cases

There are 11 scenarios. With 5 runs each this makes 55 runs, about 4 hours including refilling the tank.

| Scenario | Label | Action |
|---|---|---|
| `pump_only` | normal | Both taps closed |
| `tap_half` | normal | Tap half open for 1 minute |
| `tap_full` | normal | Tap fully open for 1 minute |
| `tap_barely_open` | normal | Tap only just open (below 1 L/min) for 1 minute |
| `night_pump_only` | normal | Both taps closed, night window active |
| `night_tap_1min` | normal | Tap open for 1 minute, night window active |
| `leak_full` | leak | Leak tap fully open |
| `leak_half` | leak | Leak tap about half open (about 1 L/min) |
| `leak_drip` | leak | Leak tap only just open (about 0.3 L/min) |
| `leak_during_tap` | leak | Tap open, then leak tap fully open |
| `night_leak` | leak | Leak tap fully open, night window active |

The night scenarios can be tested during the day: set `night_start_hour` and `night_end_hour` with
`PATCH /api/devices/<id>` so that the window contains the current hour. Restore the old values afterwards.

## 4. Procedure for one run

1. Fill the tank. Write the scenario and the label in the test sheet before the run starts.
2. Mark all open alerts as handled on the website. An open alert of the same type suppresses a new one for
   10 minutes.
3. Start the pump and wait 1 minute with both taps closed.
4. Carry out the action of the scenario. In a leak run, start the stopwatch when the leak tap opens.
5. Observe for 2 minutes, or until the pump stops. Record whether there was a leak alert, the time to the first
   alert, and whether the pump stopped.
6. For each leak tap position, measure the real leak flow once with the measuring cup and note it.

Test sheet (CSV; `alert` and `pump_stopped` are 0 or 1, `delay_s` may be empty):

```
scenario,label,alert,delay_s,pump_stopped
leak_full,leak,1,8,1
tap_full,normal,0,,0
```

Evaluation: `python tools/evaluate_kpi.py --sheet results.csv`

## 5. Preliminary results from simulation

`python tools/evaluate_kpi.py` sends simulated sensor readings through the real backend API. These results show
what to expect on the rig. They are **not** measured KPI values.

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

Full leaks were found in every run, and the pump never stopped without a leak. All errors come from three
scenarios that were included on purpose because they are difficult:

| Scenario | Result | Cause | Suggestion |
|---|---|---|---|
| `night_tap_1min` | False alarm in every run | `NIGHT_FLOW` reacts to a single reading | Alert only after 5 minutes of continuous flow |
| `tap_barely_open` | False warning in every run | The flow sensor reads 0 below about 1 L/min (see [WIRING.md](WIRING.md), section 5) | Document the limit |
| `leak_drip` | Not found in any run | 0.3 L/min is below the warning limit of 0.6 L/min | Define the smallest leak to be detected |

The totals depend on which scenarios are included, so the results per scenario matter more than the percentages.

A full leak was reported after about 8 seconds. The K3 target is 3 seconds, so this should be discussed with the
people responsible for K3.

## 6. Decisions needed from the team

1. Is ≤ 5 % the final target for K2?
2. Do warnings count as alarms for K2, or only critical alerts that stop the pump?
3. What is the smallest leak the system must detect?
4. Should `NIGHT_FLOW` wait for 5 minutes of continuous flow?
