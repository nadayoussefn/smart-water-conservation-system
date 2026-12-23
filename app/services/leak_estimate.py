"""Leak estimate for the pump rig (Faz 6). Pure functions, no database.

The leak branch has no flow sensor, so its flow is what is missing in a balance:

"scale"  Load cell under the tank, and tap/leak water goes to a separate container:
             leak = how fast the tank gets lighter - tap flow
         Needs no pump calibration. If the water runs back into the tank its weight does not
         change, so this method cannot be used.
"curve"  leak = f(pressure) - tap flow - return flow
         f is how much water the pump delivers at a pressure. Every pump and sensor differs, so f is
         measured once on the rig with the leak tap closed (fit_curve). It then also contains the
         calibration errors of the flow and pressure sensors, which cancel out.
Both     The scale gives the amount (it is more exact), the pump curve reacts faster. The pump is
         stopped early when the curve sees a leak and the last seconds of the scale agree, so a pump
         curve that no longer fits cannot stop the pump on its own.
None     No calibration and no usable scale: the amount is unknown. A sudden pressure drop that the
         flow sensors cannot explain still gives a LEAK_SUSPECTED warning.

Findings
--------
LEAK_DETECTED   critical  estimated leak >= leak_alarm_lpm
LEAK_SUSPECTED  warning   estimated leak >= leak_warn_lpm, or an unexplained pressure drop.
                          Below about 1 L/min a YF-S201 reads 0, so a tap that is only just open
                          looks the same as a small leak. That is why this is only a warning.
"""
from dataclasses import dataclass, field
from statistics import mean, median
from typing import List, Optional

from .leak_detection import CRITICAL, WARNING, Finding

WINDOW = 5                  # steady readings used for one estimate (about 10 s)
STEADY_BAR = 0.03           # a bigger pressure step between two readings = something is being opened/closed
DEAD_BAND_LPM = 0.3         # estimates below this are noise and shown as 0
UNEXPLAINED_DROP = 0.15     # uncalibrated: pressure drop that needs an explanation ...
MISSING_FLOW_LPM = 0.3      # ... opening the tap raises tap + return flow, a leak lowers it by more than this
SCALE_SECONDS = 30          # the scale needs a longer window than the pump curve
SCALE_MIN_SECONDS = 20
QUICK_SECONDS = 10          # short look at the scale, only to confirm what the pump curve says
SCALE_JUMP_G = 150          # weight rising by this much = the tank is being filled

CAL_MIN_READINGS = 30
CAL_MIN_SPAN_BAR = 0.05     # pressure range between "tap closed" and "tap open"
CAL_MAX_SPREAD_LPM = 1.0


@dataclass
class Sample:
    """One reading with the pump ON. t in seconds; flows in L/min; oldest first in lists."""
    t: float
    pressure: float
    tap: float
    ret: float
    tap_volume: float = 0.0
    weight_g: Optional[float] = None


@dataclass
class Estimate:
    flow_lpm: Optional[float] = None    # None = unknown
    source: Optional[str] = None        # "scale" / "curve" / None
    findings: List[Finding] = field(default_factory=list)


class CalibrationError(ValueError):
    """The readings cannot be used; the message says what to do."""


# ------------------------------------------------------------------ pump curve

def _solve(m, v):
    """Gaussian elimination for the small least-squares systems below."""
    n = len(v)
    a = [row[:] + [x] for row, x in zip(m, v)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(a[r][i]))
        a[i], a[p] = a[p], a[i]
        for r in range(n):
            if r != i:
                k = a[r][i] / a[i][i]
                a[r] = [x - k * y for x, y in zip(a[r], a[i])]
    return [a[i][n] / a[i][i] for i in range(n)]


def supply(curve, pressure):
    """Water the pump delivers (L/min) at this pressure. Straight line outside the measured range."""
    c, lo, hi = curve["coef"], curve["p_min"], curve["p_max"]
    p = min(max(pressure, lo), hi)
    x = p - curve["p_ref"]
    value = sum(k * x ** i for i, k in enumerate(c))
    slope = sum(i * k * x ** (i - 1) for i, k in enumerate(c) if i)
    return max(0.0, value + slope * (pressure - p))


def _steady(samples):
    """Readings without a pressure step before them: the flow sensors report the average since the
    last reading, but the pressure is a momentary value, so they do not match during a change."""
    return [b for a, b in zip(samples, samples[1:]) if abs(b.pressure - a.pressure) <= STEADY_BAR]


def fit_curve(samples):
    """Fit f(pressure) to readings taken with the leak tap closed and the tap in several positions."""
    used = _steady(samples)
    if len(used) < CAL_MIN_READINGS:
        raise CalibrationError(f"Only {len(used)} steady readings, at least {CAL_MIN_READINGS} are needed. "
                               "Keep the pump running and wait about 20 s in each tap position.")
    ps = [s.pressure for s in used]
    qs = [s.tap + s.ret for s in used]
    order = sorted(ps)
    cut = len(order) // 20                         # ignore single outliers at both ends
    p_min, p_max = order[cut], order[-1 - cut]
    if p_max - p_min < CAL_MIN_SPAN_BAR:
        raise CalibrationError(f"The pressure only changed by {p_max - p_min:.3f} bar. Measure with the tap closed, "
                               "half open and fully open.")
    levels = {}
    for p in ps:
        levels[round((p - p_min) / 0.02)] = levels.get(round((p - p_min) / 0.02), 0) + 1
    degree = 2 if sum(1 for n in levels.values() if n >= 5) >= 3 else 1
    p_ref = mean(ps)
    xs = [p - p_ref for p in ps]
    n = degree + 1
    coef = _solve([[sum(x ** (i + j) for x in xs) for j in range(n)] for i in range(n)],
                  [sum(q * x ** i for x, q in zip(xs, qs)) for i in range(n)])
    curve = {"coef": coef, "p_ref": p_ref, "p_min": p_min, "p_max": p_max, "readings": len(used)}
    spread = (sum((q - supply(curve, p)) ** 2 for p, q in zip(ps, qs)) / len(used)) ** 0.5
    curve["spread_lpm"] = spread
    if supply(curve, p_min) - supply(curve, p_max) < 0.5:
        raise CalibrationError("More water did not lower the pressure. Check the pressure sensor and that the "
                               "leak tap stayed closed.")
    if spread > CAL_MAX_SPREAD_LPM:
        raise CalibrationError(f"The readings scatter too much ({spread:.2f} L/min). Look for air in the hoses or a "
                               "leak tap that was not closed, and repeat.")
    return curve


# ------------------------------------------------------------------ estimates

def by_curve(samples, curve):
    used = _steady(samples)[-WINDOW:]
    if len(used) < WINDOW:
        return None
    return median(supply(curve, s.pressure) - s.tap - s.ret for s in used)


def by_scale(samples, seconds=SCALE_SECONDS, min_seconds=SCALE_MIN_SECONDS, min_readings=8):
    """Rate at which the tank gets lighter (straight line through the weights) minus the tap flow."""
    end = samples[-1].t
    used = [s for s in samples if s.weight_g is not None and end - s.t <= seconds]
    if len(used) < min_readings or used[-1] is not samples[-1] or used[-1].t - used[0].t < min_seconds:
        return None
    if any(b.weight_g - a.weight_g > SCALE_JUMP_G for a, b in zip(used, used[1:])):
        return None
    # The scale cannot see where the water went, so take the measured tap water out first.
    water, total = [], 0.0
    for i, s in enumerate(used):
        total += s.tap_volume if i else 0.0
        water.append(s.weight_g / 1000.0 + total)
    t0, w0 = mean(s.t for s in used), mean(water)
    slope = (sum((s.t - t0) * (w - w0) for s, w in zip(used, water))
             / sum((s.t - t0) ** 2 for s in used))
    return -slope * 60.0


def unexplained_drop(samples):
    """Pressure fell clearly, twice in a row, and less water passes the flow sensors than before."""
    if len(samples) < 5:
        return None
    before = samples[-7:-2]
    p0 = median(s.pressure for s in before)
    q0 = median(s.tap + s.ret for s in before)
    if p0 <= 0:
        return None
    drops = []
    for s in samples[-2:]:
        drop = (p0 - s.pressure) / p0
        if drop < UNEXPLAINED_DROP or s.tap + s.ret > q0 - MISSING_FLOW_LPM:
            return None
        drops.append(drop)
    return min(drops)


def evaluate(samples, curve, scale_usable, warn_lpm, alarm_lpm):
    """Leak estimate and findings for the newest of `samples` (pump ON, oldest first)."""
    flow = source = None
    fast = by_curve(samples, curve) if curve else None
    if scale_usable and samples and samples[-1].weight_g is not None:
        flow, source = by_scale(samples), "scale"
        if fast is not None and fast >= alarm_lpm and (flow is None or flow < alarm_lpm):
            now = by_scale(samples, QUICK_SECONDS, QUICK_SECONDS - 3, 4)
            if now is not None and now >= alarm_lpm / 2:
                flow, source = fast, "curve"
        if flow is None:            # pump just started or tank being filled: the scale can say more in a moment
            return Estimate()
    else:
        flow, source = fast, "curve"
    if flow is None:
        drop = None if curve else unexplained_drop(samples)
        findings = [] if drop is None else [Finding(
            "LEAK_SUSPECTED", WARNING,
            f"Pressure fell by {drop * 100:.0f}% and less water passes the flow sensors: possible leak. "
            "Calibrate the leak estimate to see the amount")]
        return Estimate(None, None, findings)

    flow = flow if flow >= DEAD_BAND_LPM else 0.0
    findings = []
    if flow >= alarm_lpm:
        findings.append(Finding("LEAK_DETECTED", CRITICAL, f"Leak of about {flow:.1f} L/min"))
    elif flow >= warn_lpm:
        findings.append(Finding(
            "LEAK_SUSPECTED", WARNING,
            f"About {flow:.1f} L/min is missing: a small leak, or a tap that is only just open"))
    return Estimate(flow, source, findings)
