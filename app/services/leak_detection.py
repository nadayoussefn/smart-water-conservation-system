"""Rule-based leak detection.

`detect_leaks` is a pure function (no database), so it is easy to test and to
measure accuracy against labelled scenarios. Each rule returns a Finding.

Rules
-----
(WATER_DETECTED   critical  the moisture/leak sensor is wet -- REMOVED HARDWARE: the rig has
                            no wetness sensor; the rule is kept below as a comment, decision in Faz 8)
BURST_HIGH_FLOW   critical  flow above the device's max_flow_lpm (pipe burst)
PRESSURE_DROP     critical  pressure fell suddenly vs. recent average while water flows
                  warning   same drop with no flow (supply problem, not a leak)
LOW_PRESSURE      warning   pressure below min_pressure_bar
CONTINUOUS_FLOW   warning   water has flowed without stopping for continuous_flow_minutes
                            (running toilet, dripping tap, hidden leak)
NIGHT_FLOW        warning   flow during the night window when nobody should use water
"""
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Iterable, Optional

CRITICAL = "critical"
WARNING = "warning"


@dataclass
class Finding:
    type: str
    severity: str
    message: str

    def to_dict(self):
        return asdict(self)


@dataclass
class LeakSettings:
    max_flow_lpm: float = 20.0
    min_pressure_bar: float = 1.0
    pressure_drop_percent: float = 30.0
    continuous_flow_minutes: int = 30
    min_flow_lpm: float = 0.2
    night_start_hour: int = 1
    night_end_hour: int = 5
    night_flow_lpm: float = 0.5

    @classmethod
    def from_device(cls, device):
        return cls(**{f: getattr(device, f) for f in cls.__dataclass_fields__})


def _in_night_window(hour, start, end):
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end  # window crosses midnight, e.g. 23 -> 5


def detect_leaks(
    flow_rate: float,
    pressure: float,
    leak_sensor: bool,
    settings: LeakSettings,
    local_time: datetime,
    recent_pressures: Iterable[float] = (),
    flowing_since: Optional[datetime] = None,
    now: Optional[datetime] = None,
):
    """Return a list of Findings (empty list = no problem).

    recent_pressures: pressures of the last few readings (before this one).
    flowing_since:    UTC time when the current uninterrupted flow started, or None.
    now:              current UTC time (needed with flowing_since).
    """
    s = settings
    findings = []
    flowing = flow_rate >= s.min_flow_lpm

    # REMOVED HARDWARE: wetness sensor. The `leak_sensor` argument is kept so callers
    # do not break; it no longer creates a finding. Decision in Faz 8.
    # if leak_sensor:
    #     findings.append(Finding("WATER_DETECTED", CRITICAL, "Water detected by the leak sensor"))

    if flow_rate > s.max_flow_lpm:
        findings.append(Finding(
            "BURST_HIGH_FLOW", CRITICAL,
            f"Abnormally high flow {flow_rate:.1f} L/min (limit {s.max_flow_lpm:g} L/min)"))

    recent = [p for p in recent_pressures if p is not None]
    if len(recent) >= 3:
        avg = sum(recent) / len(recent)
        if avg > 0:
            drop = (avg - pressure) / avg * 100
            if drop >= s.pressure_drop_percent:
                if flowing:
                    findings.append(Finding(
                        "PRESSURE_DROP", CRITICAL,
                        f"Sudden pressure drop of {drop:.0f}% while water is flowing"))
                else:
                    findings.append(Finding(
                        "PRESSURE_DROP", WARNING,
                        f"Sudden pressure drop of {drop:.0f}% (no flow, check supply)"))

    if pressure < s.min_pressure_bar and not any(f.type == "PRESSURE_DROP" for f in findings):
        findings.append(Finding(
            "LOW_PRESSURE", WARNING,
            f"Low pressure {pressure:.2f} bar (minimum {s.min_pressure_bar:g} bar)"))

    if flowing and flowing_since is not None and now is not None:
        minutes = (now - flowing_since).total_seconds() / 60
        if minutes >= s.continuous_flow_minutes:
            findings.append(Finding(
                "CONTINUOUS_FLOW", WARNING,
                f"Water has been flowing non-stop for {minutes:.0f} minutes"))

    if flow_rate >= s.night_flow_lpm and _in_night_window(
            local_time.hour, s.night_start_hour, s.night_end_hour):
        findings.append(Finding(
            "NIGHT_FLOW", WARNING,
            f"Water flow of {flow_rate:.1f} L/min during night hours"))

    return findings


def should_close_valve(findings):
    return any(f.severity == CRITICAL for f in findings)
