"""Pump command queue (AW500S, on/off only).

The ESP32 receives the newest open command in the response to each reading (or
by polling /api/device/commands) and confirms it with
/api/device/commands/<id>/ack. Flow: PENDING -> SENT -> EXECUTED / FAILED,
or SUPERSEDED when a newer command replaces one that was not executed yet.
An ON command that the board did not confirm in time becomes EXPIRED: otherwise the
pump would start by surprise when the board is back online. OFF never expires.

The pump is never switched ON automatically: after an automatic stop a person
has to check the rig and start it again from the app."""
from datetime import timedelta

from ..extensions import db
from ..models import PumpCommand, utcnow

OPEN_STATUSES = ("PENDING", "SENT")
VALID_COMMANDS = ("ON", "OFF")
ON_EXPIRES_AFTER = timedelta(seconds=30)


def queue_command(device, command, source, reason=None, user_id=None):
    """Create a command and supersede older ones that were not executed yet."""
    if command not in VALID_COMMANDS:
        raise ValueError("command must be ON or OFF")
    (PumpCommand.query
        .filter(PumpCommand.device_id == device.id, PumpCommand.status.in_(OPEN_STATUSES))
        .update({"status": "SUPERSEDED"}, synchronize_session=False))
    cmd = PumpCommand(device_id=device.id, command=command, source=source,
                      reason=reason, requested_by=user_id)
    db.session.add(cmd)
    db.session.flush()
    return cmd


def _newest_open(device):
    return (PumpCommand.query
            .filter(PumpCommand.device_id == device.id, PumpCommand.status.in_(OPEN_STATUSES))
            .order_by(PumpCommand.id.desc())
            .first())


def _expired(cmd):
    return cmd.command == "ON" and utcnow() - cmd.created_at > ON_EXPIRES_AFTER


def open_command(device):
    cmd = _newest_open(device)
    return None if cmd is None or _expired(cmd) else cmd


def deliver_command(device):
    """Return the command the ESP32 should run now (resent until acknowledged)."""
    cmd = _newest_open(device)
    if cmd is None:
        return None
    if _expired(cmd):
        cmd.status = "EXPIRED"
        return None
    if cmd.status == "PENDING":
        cmd.status = "SENT"
        cmd.sent_at = utcnow()
    return cmd


def command_payload(cmd):
    if cmd is None:
        return None
    return {"id": cmd.id, "action": cmd.command, "source": cmd.source, "reason": cmd.reason}


def acknowledge(device, command_id, success, pump_state=None):
    cmd = PumpCommand.query.filter_by(id=command_id, device_id=device.id).first()
    if cmd is None:
        return None
    if cmd.status in OPEN_STATUSES:
        cmd.status = "EXECUTED" if success else "FAILED"
        cmd.executed_at = utcnow()
    if pump_state:
        device.pump_state = pump_state
    elif success:
        device.pump_state = cmd.command  # "ON" / "OFF"
    return cmd


def stop_automatically(device, reason):
    """Queue an AUTO OFF unless the pump is already off or an OFF is already waiting."""
    if device.pump_state == "OFF":
        return None
    current = open_command(device)
    if current is not None and current.command == "OFF":
        return None
    return queue_command(device, "OFF", "AUTO", reason=reason[:255])
