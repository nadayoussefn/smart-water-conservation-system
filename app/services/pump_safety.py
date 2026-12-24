"""Pump and tank safety checks (Faz 3). Pure functions, no database.

This is NOT the leak algorithm (that stays in leak_detection.py, reworked in Faz 6).
These checks protect the hardware and tell whether the pump really does what it
was told, using only the sensors the rig has.

Findings
--------
PUMP_NO_PRESSURE   critical  pump reported ON, but pressure and both flows stayed ~0 for
                             dry_run_seconds: the tank is empty (dry run), the suction is
                             blocked, or the pump did not start. Stops the pump.
TANK_LOW           critical  tank level (measured or estimated) below tank_min_l while the
                             pump runs. Stops the pump before it runs dry.
PUMP_NOT_STOPPED   warning   pump reported OFF, but pressure stayed up for dry_run_seconds
                             (driver stuck on?). Alert only.
PUMP_LOCAL_STOP    warning   the board stopped the pump by itself (e.g. dry run while the
                             server was unreachable, or no contact with the server) and reports why.
PRESSURE_SENSOR_FAULT warning the board says the pressure sensor voltage is impossible (cable off,
                             no 5 V). The pressure is then unknown and not used for the leak estimate.
LOAD_CELL_FAULT    warning   scenario B selected, but the load cell reading is missing or
                             impossible; the estimate (scenario A) is used instead.
TANK_LEVEL_MISMATCH warning  load cell and estimate differ by more than tank_mismatch_l.

Tank level scenarios
--------------------
A  estimate  : the user sets the volume when filling (POST /api/devices/<id>/tank). When
               water_destination == "container" the tap water leaves the system, so the
               estimate goes down by the tap volume of every reading. With "tank" (water
               returns) or "unknown" the estimate stays where the user set it.
B  load_cell : volume = (weight - tank_empty_weight_g) / 1000  (1 g of water ~ 1 mL),
               median of the last 3 load cell values to ignore sloshing. If the reading is
               missing or impossible, scenario A is used and LOAD_CELL_FAULT is raised.
Both are always available; tank_level_source picks the primary one.
"""
from dataclasses import dataclass
from statistics import median
from typing import Iterable, Optional

from .leak_detection import CRITICAL, WARNING, Finding

# A load-cell volume this far outside 0..capacity is treated as a fault, not as water.
LOAD_CELL_TOLERANCE_L = 0.5

# local_stop_reason values of the firmware, in words
LOCAL_STOP_TEXT = {"DRY_RUN": "no pressure and no flow",
                   "NO_SERVER": "no contact with the server, so a leak could not be noticed"}


@dataclass
class TankLevel:
    volume_l: Optional[float]      # value used for decisions (None = unknown)
    source: Optional[str]          # "load_cell" / "estimate" / None
    estimate_l: Optional[float]    # new scenario A estimate (to store on the device)
    measured_l: Optional[float]    # scenario B value (None if not available)
    fault: Optional[str] = None    # load cell problem, if any


def update_estimate(estimate_l, water_destination, tap_volume_l):
    """Scenario A: tap and leak water leave the tank only when they go to a separate container."""
    if estimate_l is None:
        return None
    if water_destination == "container":
        return max(0.0, estimate_l - (tap_volume_l or 0.0))
    return estimate_l


def tank_level(device, tank_weight_g, tap_volume_l, recent_load_cell_l: Iterable[float] = ()):
    """Work out the tank level for one reading (both scenarios)."""
    estimate = update_estimate(device.tank_volume_est_l, device.water_destination, tap_volume_l)
    measured = None
    fault = None
    if device.tank_level_source == "load_cell":
        if tank_weight_g is None:
            fault = "no load cell value in the reading"
        else:
            raw = (tank_weight_g - device.tank_empty_weight_g) / 1000.0
            if raw < -LOAD_CELL_TOLERANCE_L or raw > device.tank_capacity_l + LOAD_CELL_TOLERANCE_L:
                fault = (f"impossible load cell value {tank_weight_g:.0f} g "
                         f"({raw:.2f} L for a {device.tank_capacity_l:g} L tank)")
            else:
                raw = min(max(raw, 0.0), device.tank_capacity_l)
                measured = median([raw, *list(recent_load_cell_l)[:2]])
    if measured is not None:
        return TankLevel(measured, "load_cell", estimate, measured, fault)
    if estimate is not None:
        return TankLevel(estimate, "estimate", estimate, None, fault)
    return TankLevel(None, None, None, None, fault)


def check(pump_state, pressure, tap_flow, return_flow, settings, tank: TankLevel,
          no_pressure_for_s=0.0, pressure_while_off_for_s=0.0, local_stop_reason=None,
          pressure_fault=False):
    """Return a list of Findings for the pump and the tank.

    no_pressure_for_s:        how long (s) the pump has been ON with ~0 pressure and flow
    pressure_while_off_for_s: how long (s) the pump has been OFF with pressure still up
    settings: the Device (or any object with the same attribute names)."""
    s = settings
    findings = []
    running = pump_state == "ON"

    if running and no_pressure_for_s >= s.dry_run_seconds:
        cause = ("the tank looks empty (dry run)"
                 if tank.volume_l is not None and tank.volume_l < s.tank_min_l
                 else "dry run, blocked suction or the pump did not start")
        findings.append(Finding(
            "PUMP_NO_PRESSURE", CRITICAL,
            f"Pump is ON but there is no pressure ({pressure:.2f} bar) and no flow for "
            f"{no_pressure_for_s:.0f} s: {cause}"))

    if running and tank.volume_l is not None and tank.volume_l < s.tank_min_l:
        findings.append(Finding(
            "TANK_LOW", CRITICAL,
            f"Tank level {tank.volume_l:.2f} L is below the minimum {s.tank_min_l:g} L "
            f"({tank.source}); stopping the pump before it runs dry"))

    if pump_state == "OFF" and pressure_while_off_for_s >= s.dry_run_seconds:
        findings.append(Finding(
            "PUMP_NOT_STOPPED", WARNING,
            f"Pump is reported OFF but pressure is still {pressure:.2f} bar after "
            f"{pressure_while_off_for_s:.0f} s; check the pump driver"))

    if local_stop_reason:
        findings.append(Finding(
            "PUMP_LOCAL_STOP", WARNING,
            f"The board stopped the pump by itself: "
            + (f"{LOCAL_STOP_TEXT[local_stop_reason]} ({local_stop_reason})"
               if local_stop_reason in LOCAL_STOP_TEXT else local_stop_reason)))

    if pressure_fault:
        findings.append(Finding(
            "PRESSURE_SENSOR_FAULT", WARNING,
            "The pressure sensor gives no valid signal; check its cable and 5 V supply"))

    if tank.fault:
        findings.append(Finding(
            "LOAD_CELL_FAULT", WARNING,
            f"Load cell problem: {tank.fault}; using the estimate instead"))

    if (tank.measured_l is not None and tank.estimate_l is not None
            and abs(tank.measured_l - tank.estimate_l) > s.tank_mismatch_l):
        findings.append(Finding(
            "TANK_LEVEL_MISMATCH", WARNING,
            f"Load cell says {tank.measured_l:.2f} L but the estimate is {tank.estimate_l:.2f} L"))

    return findings


def no_pressure(pump_state, pressure, tap_flow, return_flow, settings):
    """True when this single reading looks like 'pump ON, nothing moves'."""
    s = settings
    return (pump_state == "ON" and pressure < s.pump_min_pressure_bar
            and tap_flow < s.no_flow_lpm and (return_flow or 0.0) < s.no_flow_lpm)


def pressure_while_off(pump_state, pressure, settings):
    return pump_state == "OFF" and pressure > settings.pump_off_max_pressure_bar


def stop_reasons(findings, device):
    """Messages of the findings that should switch the pump OFF."""
    reasons = []
    for f in findings:
        if f.type in ("PUMP_NO_PRESSURE", "TANK_LOW"):
            if device.dry_run_protection:
                reasons.append(f.message)
        elif f.severity == CRITICAL and device.auto_pump_stop:
            reasons.append(f.message)  # leak findings from leak_detection
    return reasons
