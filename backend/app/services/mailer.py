import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.config import settings
from app.models import LinkStatus, SupervisorLink, User

logger = logging.getLogger(__name__)


def smtp_is_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_FROM_EMAIL)


def send_raw_email(to_email: str, subject: str, body: str) -> bool:
    if not smtp_is_configured():
        logger.info("SMTP not configured; skipping email to %s (%s)", to_email, subject)
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            server.starttls()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception:
        logger.exception("Failed to send email to %s", to_email)
        return False


def send_daily_report_email_guarded(
    db: Session,
    patient: User,
    supervisor: User,
    report_date_str: str,
    summary: dict,
) -> bool:
    """
    Double-checks SupervisorLink.status == accepted inside the sender function
    right before dispatching so a concurrent removal cannot leak a report.
    """
    active_link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.patient_id == patient.id,
            SupervisorLink.supervisor_id == supervisor.id,
            SupervisorLink.status == LinkStatus.accepted,
        )
        .first()
    )
    if active_link is None:
        logger.info(
            "Blocked report email: supervisor %s is no longer accepted for patient %s",
            supervisor.id,
            patient.id,
        )
        return False

    lines = [
        f"Daily Medication Report for {patient.full_name} ({report_date_str})",
        f"Total: {summary.get('total', 0)} | Consumed: {summary.get('consumed', 0)} | Missed: {summary.get('missed', 0)}",
        "",
        "Items:",
    ]
    for item in summary.get("items", []):
        lines.append(
            f"- [{item.get('status', '').upper()}] {item.get('scheduled_time', '')} — {item.get('label', '')}"
        )

    subject = f"Daily Med Report: {patient.full_name} ({report_date_str})"
    return send_raw_email(to_email=supervisor.email, subject=subject, body="\n".join(lines))