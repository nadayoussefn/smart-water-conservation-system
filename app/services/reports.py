"""Consumption reports, savings estimates and device uptime.

Aggregation is done in Python (grouped by local date), which works the same
on MySQL and SQLite and is fast enough for a project-sized dataset."""
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import current_app

from ..extensions import db
from ..models import Alert, Reading, utcnow

PERIODS = ("daily", "weekly", "monthly")


def _tz():
    return ZoneInfo(current_app.config["TIMEZONE"])


def to_local(dt_utc):
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(_tz())


def local_midnight_utc(d: date):
    """UTC (naive) datetime for local midnight of date d."""
    local = datetime(d.year, d.month, d.day, tzinfo=_tz())
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _bucket_start(d: date, period):
    if period == "daily":
        return d
    if period == "weekly":
        return d - timedelta(days=d.weekday())  # Monday
    return d.replace(day=1)


def _next_bucket(d: date, period):
    if period == "daily":
        return d + timedelta(days=1)
    if period == "weekly":
        return d + timedelta(days=7)
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _prev_bucket(d: date, period):
    if period == "daily":
        return d - timedelta(days=1)
    if period == "weekly":
        return d - timedelta(days=7)
    return (d - timedelta(days=1)).replace(day=1)


def _measured_day_fraction(day, first_reading, now):
    """Part of this local day (0-1) that the device was measuring: from its first reading ever
    until now. 1.0 for a normal finished day."""
    day_start, day_end = local_midnight_utc(day), local_midnight_utc(day + timedelta(days=1))
    seconds = (min(day_end, now) - max(day_start, first_reading)).total_seconds()
    return max(0.0, seconds / (day_end - day_start).total_seconds())


def consumption_report(device_ids, period="daily", count=7, baselines=None):
    """Buckets of water use for the given devices, newest last.

    baselines: {device_id: litres per day before the system}, or None for no savings.
    Savings only count days on which the device sent readings, so days before it was
    installed (or when it was switched off) are not reported as saved water."""
    if period not in PERIODS:
        raise ValueError("period must be daily, weekly or monthly")
    count = max(1, min(int(count), 366))
    now = utcnow()
    today = to_local(now).date()

    starts = [_bucket_start(today, period)]
    for _ in range(count - 1):
        starts.insert(0, _prev_bucket(starts[0], period))
    range_start = local_midnight_utc(starts[0])
    range_end = local_midnight_utc(_next_bucket(starts[-1], period))

    buckets = OrderedDict()
    for s in starts:
        buckets[s] = {"liters": 0.0, "peak_flow_lpm": 0.0, "readings": 0, "alerts": 0, "baseline": 0.0}
    measured_days = set()  # (device id, local date) with at least one reading

    if device_ids:
        rows = (db.session.query(Reading.device_id, Reading.recorded_at, Reading.volume_liters, Reading.flow_rate)
                .filter(Reading.device_id.in_(device_ids),
                        Reading.recorded_at >= range_start, Reading.recorded_at < range_end))
        for device_id, recorded_at, liters, flow in rows:
            day = to_local(recorded_at).date()
            b = buckets.get(_bucket_start(day, period))
            if b is None:
                continue
            measured_days.add((device_id, day))
            b["liters"] += liters or 0.0
            b["readings"] += 1
            b["peak_flow_lpm"] = max(b["peak_flow_lpm"], flow)
        alerts = (db.session.query(Alert.created_at)
                  .filter(Alert.device_id.in_(device_ids),
                          Alert.created_at >= range_start, Alert.created_at < range_end))
        for (created_at,) in alerts:
            b = buckets.get(_bucket_start(to_local(created_at).date(), period))
            if b is not None:
                b["alerts"] += 1

    if baselines and measured_days:
        first_readings = dict(db.session.query(Reading.device_id, db.func.min(Reading.recorded_at))
                              .filter(Reading.device_id.in_(device_ids)).group_by(Reading.device_id).all())
        for device_id, day in measured_days:
            buckets[_bucket_start(day, period)]["baseline"] += (
                baselines[device_id] * _measured_day_fraction(day, first_readings[device_id], now))

    price = current_app.config["WATER_PRICE_PER_M3"]
    out = []
    total_liters = total_saved = 0.0
    for s, b in buckets.items():
        end = _next_bucket(s, period)
        item = {
            "period_start": s.isoformat(),
            "period_end": (end - timedelta(days=1)).isoformat(),
            "liters": round(b["liters"], 2),
            "cubic_meters": round(b["liters"] / 1000, 4),
            "cost": round(b["liters"] / 1000 * price, 2),
            "peak_flow_lpm": round(b["peak_flow_lpm"], 2),
            "readings": b["readings"],
            "alerts": b["alerts"],
        }
        if baselines:
            expected = b["baseline"]
            saved = expected - b["liters"]
            item["baseline_liters"] = round(expected, 2)
            item["saved_liters"] = round(saved, 2)
            item["saved_percent"] = round(saved / expected * 100, 1) if expected else 0.0
            item["saved_cost"] = round(saved / 1000 * price, 2)
            total_saved += saved
        total_liters += b["liters"]
        out.append(item)

    summary = {
        "total_liters": round(total_liters, 2),
        "total_cost": round(total_liters / 1000 * price, 2),
        "average_per_period_liters": round(total_liters / len(out), 2),
        "currency_per_m3": price,
    }
    if baselines:
        summary["total_saved_liters"] = round(total_saved, 2)
        summary["total_saved_cost"] = round(total_saved / 1000 * price, 2)
    return {"period": period, "buckets": out, "summary": summary}


def liters_since(device_ids, since_utc):
    if not device_ids:
        return 0.0
    total = (db.session.query(db.func.coalesce(db.func.sum(Reading.volume_liters), 0.0))
             .filter(Reading.device_id.in_(device_ids), Reading.recorded_at >= since_utc)
             .scalar())
    return round(float(total or 0.0), 2)


def uptime(device, hours=24):
    """Percent of minutes in the window that had at least one reading
    (counted from when the device was registered, if that is later)."""
    now = utcnow()
    start = max(now - timedelta(hours=hours), device.created_at)
    total_minutes = max(int((now - start).total_seconds() // 60), 1)
    times = (db.session.query(Reading.recorded_at)
             .filter(Reading.device_id == device.id, Reading.recorded_at >= start))
    minutes = {int((t - start).total_seconds() // 60) for (t,) in times}
    covered = min(len(minutes), total_minutes)
    return {
        "window_hours": hours,
        "minutes_expected": total_minutes,
        "minutes_with_data": covered,
        "uptime_percent": round(covered / total_minutes * 100, 2),
    }


# range name -> (window, bucket size)
CHART_RANGES = {
    "1h": (timedelta(hours=1), timedelta(minutes=1)),
    "6h": (timedelta(hours=6), timedelta(minutes=5)),
    "24h": (timedelta(hours=24), timedelta(minutes=15)),
    "7d": (timedelta(days=7), timedelta(hours=1)),
    "30d": (timedelta(days=30), timedelta(hours=6)),
}


def chart_series(device_id, range_name="24h"):
    """Time series for charts: one point per bucket with average/max flow,
    average/min pressure and litres used. Buckets without data have null values
    (the chart can show a gap = device offline)."""
    if range_name not in CHART_RANGES:
        raise ValueError("range must be one of " + ", ".join(CHART_RANGES))
    window, step = CHART_RANGES[range_name]
    step_s = step.total_seconds()
    now = utcnow()
    # Align buckets to whole steps so points do not shift on every refresh.
    epoch = datetime(2000, 1, 1)
    end = epoch + timedelta(seconds=((now - epoch).total_seconds() // step_s + 1) * step_s)
    start = end - window
    n = int(window.total_seconds() // step_s)

    acc = [None] * n
    rows = (db.session.query(Reading.recorded_at, Reading.flow_rate, Reading.pressure, Reading.volume_liters)
            .filter(Reading.device_id == device_id, Reading.recorded_at >= start, Reading.recorded_at < end))
    for t, flow, pressure, liters in rows:
        i = int((t - start).total_seconds() // step_s)
        if not 0 <= i < n:
            continue
        a = acc[i]
        if a is None:
            a = acc[i] = {"n": 0, "flow": 0.0, "max_flow": 0.0, "p": 0.0, "min_p": None, "liters": 0.0}
        a["n"] += 1
        a["flow"] += flow
        a["max_flow"] = max(a["max_flow"], flow)
        a["p"] += pressure
        a["min_p"] = pressure if a["min_p"] is None else min(a["min_p"], pressure)
        a["liters"] += liters or 0.0

    points = []
    for i in range(n):
        t = start + step * i
        a = acc[i]
        points.append({
            "time": to_local(t).isoformat(),
            "avg_flow_lpm": round(a["flow"] / a["n"], 2) if a else None,
            "max_flow_lpm": round(a["max_flow"], 2) if a else None,
            "avg_pressure_bar": round(a["p"] / a["n"], 2) if a else None,
            "min_pressure_bar": round(a["min_p"], 2) if a else None,
            "liters": round(a["liters"], 2) if a else 0.0,
            "readings": a["n"] if a else 0,
        })
    return {
        "range": range_name,
        "bucket_seconds": int(step_s),
        "timezone": current_app.config["TIMEZONE"],
        "total_liters": round(sum(p["liters"] for p in points), 2),
        "points": points,
    }


def pump_runtime(device, hours=24):
    """How long the pump ran in the window and the energy it used (from PUMP_POWER_W).

    Each reading reported with pump_state ON counts until the next reading, capped
    like the volume estimate, so a device that went offline does not add hours."""
    now = utcnow()
    start = max(now - timedelta(hours=hours), device.created_at)
    interval = current_app.config["DEVICE_REPORT_INTERVAL_SECONDS"]
    cap = max(10, interval * 5)
    rows = (db.session.query(Reading.recorded_at, Reading.pump_state)
            .filter(Reading.device_id == device.id, Reading.recorded_at >= start)
            .order_by(Reading.recorded_at.asc(), Reading.id.asc()).all())
    seconds = 0.0
    starts = 0
    previous = None
    for (t, state), nxt in zip(rows, rows[1:] + [None]):
        if state == "ON":
            if nxt is not None:
                seconds += min((nxt[0] - t).total_seconds(), cap)
            if previous != "ON":
                starts += 1
        previous = state
    power = current_app.config["PUMP_POWER_W"]
    return {
        "window_hours": hours,
        "runtime_minutes": round(seconds / 60, 2),
        "starts": starts,
        "energy_wh": round(seconds / 3600 * power, 2),
        "power_w": power,
    }
