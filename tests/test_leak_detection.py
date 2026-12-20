"""Unit tests for the detection rules, plus an accuracy check on labelled scenarios."""
from datetime import datetime, timedelta

from app.services.leak_detection import LeakSettings, detect_leaks, should_close_valve

S = LeakSettings()
DAY = datetime(2026, 12, 17, 14, 0)
NIGHT = datetime(2026, 12, 17, 3, 0)


def types(findings):
    return {f.type for f in findings}


def test_normal_reading_has_no_findings():
    assert detect_leaks(5, 3.0, False, S, DAY, [3.0, 3.1, 2.9]) == []


# REMOVED HARDWARE: wetness sensor (rule commented out in leak_detection.py). Decision in Faz 8.
# def test_leak_sensor_is_critical_and_closes_valve():
#     f = detect_leaks(5, 3.0, True, S, DAY)
#     assert types(f) == {"WATER_DETECTED"}
#     assert should_close_valve(f)


def test_leak_sensor_flag_is_ignored():
    assert detect_leaks(5, 3.0, True, S, DAY, [3.0, 3.1, 2.9]) == []


def test_burst_high_flow():
    f = detect_leaks(25, 3.0, False, S, DAY)
    assert "BURST_HIGH_FLOW" in types(f) and should_close_valve(f)


def test_sudden_pressure_drop_with_flow_is_critical():
    f = detect_leaks(8, 1.5, False, S, DAY, [3.0, 3.0, 3.1, 2.9])
    assert types(f) == {"PRESSURE_DROP"}
    assert should_close_valve(f)


def test_pressure_drop_without_flow_is_only_warning():
    f = detect_leaks(0, 1.5, False, S, DAY, [3.0, 3.0, 3.0])
    assert types(f) == {"PRESSURE_DROP"}
    assert not should_close_valve(f)


def test_low_pressure_warning():
    f = detect_leaks(3, 0.5, False, S, DAY)
    assert types(f) == {"LOW_PRESSURE"} and not should_close_valve(f)


def test_continuous_flow():
    now = DAY
    f = detect_leaks(1.0, 3.0, False, S, DAY, flowing_since=now - timedelta(minutes=45), now=now)
    assert types(f) == {"CONTINUOUS_FLOW"}
    f = detect_leaks(1.0, 3.0, False, S, DAY, flowing_since=now - timedelta(minutes=5), now=now)
    assert f == []


def test_night_flow_and_window_across_midnight():
    assert types(detect_leaks(1.0, 3.0, False, S, NIGHT)) == {"NIGHT_FLOW"}
    assert detect_leaks(0.1, 3.0, False, S, NIGHT) == []
    s = LeakSettings(night_start_hour=23, night_end_hour=5)
    assert types(detect_leaks(1.0, 3.0, False, s, datetime(2026, 1, 1, 23, 30))) == {"NIGHT_FLOW"}
    assert detect_leaks(1.0, 3.0, False, s, datetime(2026, 1, 1, 12, 0)) == []


def test_accuracy_on_labelled_scenarios():
    """Poster target: >= 90 % detection accuracy."""
    history = [3.0, 3.0, 3.1, 2.9, 3.0]
    # (flow, pressure, leak_sensor, time, flowing_minutes, is_leak)
    cases = [
        (0, 3.0, False, DAY, None, False),
        (4, 2.9, False, DAY, 2, False),
        (8, 2.8, False, DAY, 5, False),          # shower
        (12, 2.6, False, DAY, 10, False),        # washing machine
        (15, 2.5, False, DAY, 3, False),         # garden hose
        (0, 3.1, False, NIGHT, None, False),
        (0.1, 3.0, False, NIGHT, None, False),   # sensor noise at night
        (6, 2.7, False, DAY, 20, False),         # long dishwashing
        # (0, 3.0, True, DAY, None, True),       # floor wet -- REMOVED HARDWARE (wetness sensor)
        (30, 1.2, False, DAY, 1, True),          # burst pipe
        (22, 2.5, False, DAY, 1, True),          # very high flow
        (9, 1.4, False, DAY, 1, True),           # pressure collapse while flowing
        (0.8, 3.0, False, DAY, 90, True),        # running toilet
        (0.5, 3.0, False, DAY, 240, True),       # dripping tap
        (1.5, 3.0, False, NIGHT, 10, True),      # night flow
        (3, 3.0, False, NIGHT, 5, True),         # night flow
        (2, 3.0, True, NIGHT, 5, True),
        (5, 2.9, False, DAY, 31, True),          # 31 minutes non-stop
        (25, 2.9, False, NIGHT, 1, True),
        (7, 2.8, False, DAY, 12, False),
    ]
    correct = 0
    for flow, p, sensor, t, minutes, expected in cases:
        since = (t - timedelta(minutes=minutes)) if minutes is not None else None
        detected = bool(detect_leaks(flow, p, sensor, S, t, history, since, t))
        correct += detected == expected
    accuracy = correct / len(cases)
    assert accuracy >= 0.9, accuracy
