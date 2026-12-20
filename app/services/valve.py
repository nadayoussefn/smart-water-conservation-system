"""REMOVED HARDWARE: valve command queue. The rig uses a pump instead (see pump.py).

The whole module is kept as comments so nothing is lost; nothing imports it any more.
Old rows in the valve_commands table are kept (models.ValveCommand). Decision in Faz 8.
"""

# """Valve command queue. The ESP32 receives the newest open command in the
# response to each reading (or by polling /api/device/commands) and confirms it
# with /api/device/commands/<id>/ack."""
# from ..extensions import db
# from ..models import ValveCommand, utcnow
#
# OPEN_STATUSES = ("PENDING", "SENT")
# VALID_COMMANDS = ("OPEN", "CLOSE")
#
#
# def queue_command(device, command, source, reason=None, user_id=None):
#     """Create a command and supersede older ones that were not executed yet."""
#     if command not in VALID_COMMANDS:
#         raise ValueError("command must be OPEN or CLOSE")
#     (ValveCommand.query
#         .filter(ValveCommand.device_id == device.id, ValveCommand.status.in_(OPEN_STATUSES))
#         .update({"status": "SUPERSEDED"}, synchronize_session=False))
#     cmd = ValveCommand(device_id=device.id, command=command, source=source,
#                        reason=reason, requested_by=user_id)
#     db.session.add(cmd)
#     db.session.flush()
#     return cmd
#
#
# def open_command(device):
#     return (ValveCommand.query
#             .filter(ValveCommand.device_id == device.id, ValveCommand.status.in_(OPEN_STATUSES))
#             .order_by(ValveCommand.id.desc())
#             .first())
#
#
# def deliver_command(device):
#     """Return the command the ESP32 should run now (resent until acknowledged)."""
#     cmd = open_command(device)
#     if cmd is None:
#         return None
#     if cmd.status == "PENDING":
#         cmd.status = "SENT"
#         cmd.sent_at = utcnow()
#     return cmd
#
#
# def command_payload(cmd):
#     if cmd is None:
#         return None
#     return {"id": cmd.id, "action": cmd.command, "source": cmd.source, "reason": cmd.reason}
#
#
# def acknowledge(device, command_id, success, valve_state=None):
#     cmd = ValveCommand.query.filter_by(id=command_id, device_id=device.id).first()
#     if cmd is None:
#         return None
#     if cmd.status in OPEN_STATUSES:
#         cmd.status = "EXECUTED" if success else "FAILED"
#         cmd.executed_at = utcnow()
#     if valve_state:
#         device.valve_state = valve_state
#     elif success:
#         device.valve_state = "CLOSED" if cmd.command == "CLOSE" else "OPEN"
#     return cmd
