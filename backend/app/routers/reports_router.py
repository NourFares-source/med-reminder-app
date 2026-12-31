from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import DailyMedicationLog, DailyReport, LinkStatus, SupervisorLink, User, UserRole
from app.schemas import DailyLogResponse, DailyReportResponse
from app.services.daily_logs import generate_daily_logs_for_date, resolve_user_today
from app.services.scheduler import generate_and_dispatch_daily_report, month_bounds

router = APIRouter(tags=["reports"])


class CalendarDayItem(BaseModel):
    date: date
    has_report: bool
    summary: dict[str, Any]


class CalendarResponse(BaseModel):
    patient_id: int
    month: str
    days: list[CalendarDayItem]


def _authorize_patient_access(db: Session, current_user: User, patient_id: int | None) -> User:
    if current_user.role == UserRole.patient:
        if patient_id is not None and patient_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
        return current_user

    if patient_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Supervisors must specify patient_id.",
        )

    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.patient_id == patient_id,
            SupervisorLink.supervisor_id == current_user.id,
            SupervisorLink.status == LinkStatus.accepted,
        )
        .first()
    )
    if not link:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active accepted supervision link for this patient.",
        )

    patient = db.query(User).filter(User.id == patient_id, User.role == UserRole.patient).first()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")
    return patient


@router.get("/reports/calendar", response_model=CalendarResponse)
def get_calendar_reports(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    patient_id: int | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        start_date, end_date = month_bounds(month)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid month.")

    patient = _authorize_patient_access(db, current_user, patient_id)

    reports = (
        db.query(DailyReport)
        .filter(
            DailyReport.patient_id == patient.id,
            DailyReport.report_date >= start_date,
            DailyReport.report_date <= end_date,
        )
        .order_by(DailyReport.report_date.asc())
        .all()
    )
    report_by_date = {r.report_date: r for r in reports}

    # Also include live logs for dates without a finalized DailyReport yet
    logs = (
        db.query(DailyMedicationLog)
        .filter(
            DailyMedicationLog.patient_id == patient.id,
            DailyMedicationLog.log_date >= start_date,
            DailyMedicationLog.log_date <= end_date,
        )
        .order_by(DailyMedicationLog.log_date.asc(), DailyMedicationLog.scheduled_time.asc())
        .all()
    )
    logs_by_date: dict[date, list[DailyMedicationLog]] = {}
    for log in logs:
        logs_by_date.setdefault(log.log_date, []).append(log)

    all_dates = sorted(set(report_by_date.keys()) | set(logs_by_date.keys()))
    days: list[CalendarDayItem] = []

    for d in all_dates:
        if d in report_by_date:
            days.append(
                CalendarDayItem(
                    date=d,
                    has_report=True,
                    summary=report_by_date[d].summary_json,
                )
            )
        else:
            day_logs = logs_by_date[d]
            days.append(
                CalendarDayItem(
                    date=d,
                    has_report=False,
                    summary={
                        "date": d.isoformat(),
                        "total": len(day_logs),
                        "consumed": sum(1 for l in day_logs if l.status.value == "consumed"),
                        "missed": sum(1 for l in day_logs if l.status.value == "missed"),
                        "pending": sum(1 for l in day_logs if l.status.value == "pending"),
                        "items": [
                            {
                                "log_id": l.id,
                                "label": l.medication_label_snapshot,
                                "scheduled_time": l.scheduled_time.strftime("%H:%M"),
                                "status": l.status.value,
                            }
                            for l in day_logs
                        ],
                    },
                )
            )

    return CalendarResponse(patient_id=patient.id, month=month, days=days)


@router.post("/reports/generate", response_model=DailyReportResponse)
def trigger_daily_report(
    report_date: date | None = Query(default=None, alias="date"),
    send_emails: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != UserRole.patient:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patients only.")
    effective_date = report_date or resolve_user_today(current_user.timezone)
    return generate_and_dispatch_daily_report(
        db=db,
        patient=current_user,
        report_date=effective_date,
        send_emails=send_emails,
    )


@router.get("/supervisors/patients/{patient_id}/today", response_model=list[DailyLogResponse])
def supervisor_view_patient_today(
    patient_id: int,
    target_date: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    patient = _authorize_patient_access(db, current_user, patient_id)
    effective_date = target_date or resolve_user_today(patient.timezone)
    return generate_daily_logs_for_date(db=db, patient=patient, target_date=effective_date)