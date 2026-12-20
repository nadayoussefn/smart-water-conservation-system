"""Email notifications for alerts, sent in a background thread so the ESP32
response is never delayed by SMTP."""
import logging
import smtplib
import threading
from email.message import EmailMessage

from flask import current_app

from ..extensions import db
from ..models import Alert

log = logging.getLogger(__name__)


def _send(app, alert_ids):
    with app.app_context():
        cfg = app.config
        for alert_id in alert_ids:
            alert = db.session.get(Alert, alert_id)
            if alert is None:
                continue
            owner = alert.device.owner
            if not owner.notify_email:
                continue
            msg = EmailMessage()
            msg["Subject"] = f"[Smart Water] {alert.severity.upper()}: {alert.alert_type} on {alert.device.name}"
            msg["From"] = cfg["MAIL_SENDER"]
            msg["To"] = owner.email
            msg.set_content(
                f"Hello {owner.name},\n\n"
                f"Device: {alert.device.name} ({alert.device.location or 'no location'})\n"
                f"Alert: {alert.message}\n"
                f"Severity: {alert.severity}\n"
                f"Time (UTC): {alert.created_at:%Y-%m-%d %H:%M:%S}\n"
                # f"Valve: {alert.device.valve_state}\n\n"   # REMOVED HARDWARE: valve
                f"Pump: {alert.device.pump_state}\n\n"
                "Open the app to acknowledge this alert.\n"
            )
            try:
                with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=10) as smtp:
                    if cfg["MAIL_USE_TLS"]:
                        smtp.starttls()
                    if cfg["MAIL_USERNAME"]:
                        smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
                    smtp.send_message(msg)
                alert.email_sent = True
                db.session.commit()
            except Exception:  # never crash the app because of email
                db.session.rollback()
                log.exception("Could not send alert email %s", alert_id)


def notify_alerts(alert_ids):
    if not alert_ids or not current_app.config.get("MAIL_ENABLED"):
        return
    app = current_app._get_current_object()
    threading.Thread(target=_send, args=(app, list(alert_ids)), daemon=True).start()
