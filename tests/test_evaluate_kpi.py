"""The K1/K2 tool: scoring, the test sheet and two simulated scenarios."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import evaluate_kpi as kpi  # noqa: E402


def row(label, alert, stopped=0):
    return {"scenario": "x", "label": label, "alert": alert, "delay_s": None, "pump_stopped": stopped}


def test_score():
    s = kpi.score([row("leak", 1)] * 3 + [row("leak", 0)] + [row("normal", 0)] * 5 + [row("normal", 1, 1)])
    assert (s["TP"], s["FN"], s["FP"], s["TN"]) == (3, 1, 1, 5)
    assert s["accuracy"] == 0.8 and s["false_alarm_rate"] == 0.25 and s["sensitivity"] == 0.75
    assert s["false_pump_stops"] == 1


def test_sheet(tmp_path):
    sheet = tmp_path / "sheet.csv"
    sheet.write_text("scenario,label,alert,delay_s,pump_stopped\nleak_full,leak,1,8,1\ntap_full,normal,0,,0\n")
    rows = kpi.read_sheet(sheet)
    assert rows[0]["delay_s"] == 8 and rows[1]["delay_s"] is None
    assert kpi.score(rows)["accuracy"] == 1
    assert "100.0 %" in kpi.report(rows, "test")
    sheet.write_text("scenario,label,alert\nleak_full,leek,1\n")
    with pytest.raises(SystemExit):
        kpi.read_sheet(sheet)


def test_simulation_goes_through_the_backend():
    rows = kpi.simulate(2, 1, ["tap_full", "leak_full"])
    assert [r["alert"] for r in rows] == [0, 0, 1, 1]
    assert [r["pump_stopped"] for r in rows] == [0, 0, 1, 1]
    assert all(r["delay_s"] <= 30 for r in rows[2:])
