import calendar
import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    DailyMedicationLog,
    DailyReport,
    LinkStatus,
    LogStatus,
    Notification,
    SupervisorLink,
    User,
    UserRole,
)
from app.services.daily_logs import generate_daily_logs_for_date
from app.services.mailer import send_daily_report_email_guarded, send_raw_email

logger = logging.getLogger(__name__)


def _user_zone(tz_name: str | None) -> ZoneInfo:
    if not tz_name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def run_due_reminders(db: Session, now_utc: datetime | None = None) -> int:
    """
    Minute-level reminder runner. Deduplicates per log via reminder_sent_at.
    """
    ref_utc = now_utc or datetime.now(timezone.utc)
    patients = db.query(User).filter(User.role == UserRole.patient).all()
    sent_count = 0

    for patient in patients:
        local_now = ref_utc.astimezone(_user_zone(patient.timezone))
        today_local = local_now.date()
        current_hm = (local_now.hour, local_now.minute)

        logs = generate_daily_logs_for_date(db=db, patient=patient, target_date=today_local)
        patient_changed = False

        for log in logs:
            if log.status != LogStatus.pending or log.reminder_sent_at is not None:
                continue
            if (log.scheduled_time.hour, log.scheduled_time.minute) != current_hm:
                continue

            msg = (
                f"Reminder: time to take {log.medication_label_snapshot} "
                f"(scheduled for {log.scheduled_time.strftime('%H:%M')})."
            )
            db.add(
                Notification(
                    user_id=patient.id,
                    type="reminder",
                    message=msg,
                )
            )
            log.reminder_sent_at = ref_utc
            patient_changed = True
            sent_count += 1

            send_raw_email(
                to_email=patient.email,
                subject=f"Medication Reminder: {log.medication_label_snapshot}",
                body=msg,
            )

        if patient_changed:
            db.commit()

    return sent_count


def generate_and_dispatch_daily_report(
    db: Session,
    patient: User,
    report_date: date,
    send_emails: bool = True,
) -> DailyReport:
    """
    Materializes any missing logs for report_date, flips remaining pending logs
    to missed, saves/updates DailyReport.summary_json, and emails only accepted supervisors.
    """
    logs = generate_daily_logs_for_date(db=db, patient=patient, target_date=report_date)

    for log in logs:
        if log.status == LogStatus.pending:
            log.status = LogStatus.missed

    consumed_count = sum(1 for l in logs if l.status == LogStatus.consumed)
    missed_count = sum(1 for l in logs if l.status == LogStatus.missed)

    summary = {
        "date": report_date.isoformat(),
        "timezone": patient.timezone,
        "total": len(logs),
        "consumed": consumed_count,
        "missed": missed_count,
        "items": [
            {
                "log_id": l.id,
                "medication_id": l.medication_id,
                "label": l.medication_label_snapshot,
                "photo_snapshot": l.photo_snapshot,
                "scheduled_time": l.scheduled_time.strftime("%H:%M"),
                "status": l.status.value,
                "consumed_at": l.consumed_at.isoformat() if l.consumed_at else None,
            }
            for l in logs
        ],
    }

    report = (
        db.query(DailyReport)
        .filter(
            DailyReport.patient_id == patient.id,
            DailyReport.report_date == report_date,
        )
        .first()
    )
    if report is None:
        report = DailyReport(
            patient_id=patient.id,
            report_date=report_date,
            summary_json=summary,
        )
        db.add(report)
    else:
        report.summary_json = summary
        report.generated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(report)

    if send_emails:
        accepted_links = (
            db.query(SupervisorLink)
            .filter(
                SupervisorLink.patient_id == patient.id,
                SupervisorLink.status == LinkStatus.accepted,
            )
            .all()
        )
        for link in accepted_links:
            supervisor = link.supervisor
            if supervisor is None:
                continue
            send_daily_report_email_guarded(
                db=db,
                patient=patient,
                supervisor=supervisor,
                report_date_str=report_date.isoformat(),
                summary=summary,
            )

    return report


def run_end_of_day_reports_job(now_utc: datetime | None = None) -> int:
    ref_utc = now_utc or datetime.now(timezone.utc)
    db = SessionLocal()
    processed = 0
    try:
        patients = db.query(User).filter(User.role == UserRole.patient).all()
        for patient in patients:
            local_now = ref_utc.astimezone(_user_zone(patient.timezone))
            # Run around 23:55 local time (or when triggered manually via API/CLI)
            if (local_now.hour, local_now.minute) == (23, 55):
                generate_and_dispatch_daily_report(
                    db=db,
                    patient=patient,
                    report_date=local_now.date(),
                    send_emails=True,
                )
                processed += 1
        return processed
    finally:
        db.close()


def run_reminders_job() -> None:
    db = SessionLocal()
    try:
        run_due_reminders(db=db)
    finally:
        db.close()


def month_bounds(month_str: str) -> tuple[date, date]:
    year_s, month_s = month_str.split("-")
    year, month = int(year_s), int(month_s)
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)