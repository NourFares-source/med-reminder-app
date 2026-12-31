from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import DailyMedicationLog, LogStatus, Medication, User


def resolve_user_today(user_timezone: str | None) -> date:
    if not user_timezone:
        return datetime.now(ZoneInfo("UTC")).date()
    try:
        tz = ZoneInfo(user_timezone)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    return datetime.now(tz).date()


def generate_daily_logs_for_date(
    db: Session,
    patient: User,
    target_date: date,
) -> list[DailyMedicationLog]:
    """
    Idempotently materializes daily_medication_logs for `patient` on `target_date`
    from active medications scheduled for `target_date.weekday()` (0=Mon..6=Sun).
    Stores label & photo snapshots so later edits/deletions do not mutate past logs.
    """
    weekday = target_date.weekday()

    active_meds = (
        db.query(Medication)
        .filter(
            Medication.patient_id == patient.id,
            Medication.is_active.is_(True),
        )
        .order_by(Medication.time_of_day.asc(), Medication.id.asc())
        .all()
    )

    scheduled_meds = [m for m in active_meds if weekday in (m.days_of_week or [])]

    existing_logs = (
        db.query(DailyMedicationLog)
        .filter(
            DailyMedicationLog.patient_id == patient.id,
            DailyMedicationLog.log_date == target_date,
        )
        .all()
    )
    existing_by_med_id = {
        log.medication_id: log for log in existing_logs if log.medication_id is not None
    }

    created_any = False
    for med in scheduled_meds:
        if med.id in existing_by_med_id:
            continue

        log = DailyMedicationLog(
            patient_id=patient.id,
            medication_id=med.id,
            medication_label_snapshot=med.label,
            photo_snapshot=med.photo_path,
            log_date=target_date,
            scheduled_time=med.time_of_day,
            status=LogStatus.pending,
            consumed_at=None,
            reminder_sent_at=None,
        )
        db.add(log)
        created_any = True

    if created_any:
        try:
            db.commit()
        except IntegrityError:
            # Safe under concurrent requests hitting the unique constraint
            db.rollback()

    return (
        db.query(DailyMedicationLog)
        .filter(
            DailyMedicationLog.patient_id == patient.id,
            DailyMedicationLog.log_date == target_date,
        )
        .order_by(DailyMedicationLog.scheduled_time.asc(), DailyMedicationLog.id.asc())
        .all()
    )