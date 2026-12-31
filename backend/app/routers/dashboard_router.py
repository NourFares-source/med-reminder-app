from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import require_role
from app.database import get_db
from app.models import DailyMedicationLog, LogStatus, User, UserRole
from app.schemas import DailyLogResponse
from app.services.daily_logs import generate_daily_logs_for_date, resolve_user_today

router = APIRouter(tags=["dashboard"])


class DashboardTodayResponse(BaseModel):
    date: date
    timezone: str
    total: int
    consumed: int
    pending: int
    missed: int
    logs: list[DailyLogResponse]


@router.get("/dashboard/today", response_model=DashboardTodayResponse)
def get_daily_dashboard(
    target_date: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    effective_date = target_date or resolve_user_today(current_user.timezone)
    logs = generate_daily_logs_for_date(db=db, patient=current_user, target_date=effective_date)

    consumed_count = sum(1 for l in logs if l.status == LogStatus.consumed)
    pending_count = sum(1 for l in logs if l.status == LogStatus.pending)
    missed_count = sum(1 for l in logs if l.status == LogStatus.missed)

    return DashboardTodayResponse(
        date=effective_date,
        timezone=current_user.timezone,
        total=len(logs),
        consumed=consumed_count,
        pending=pending_count,
        missed=missed_count,
        logs=[DailyLogResponse.model_validate(l) for l in logs],
    )


@router.post("/logs/{log_id}/consume", response_model=DailyLogResponse)
def mark_log_consumed(
    log_id: int,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    log = (
        db.query(DailyMedicationLog)
        .filter(
            DailyMedicationLog.id == log_id,
            DailyMedicationLog.patient_id == current_user.id,
        )
        .first()
    )
    if not log:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medication log not found.")

    if log.status == LogStatus.missed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot mark a missed historical log as consumed.",
        )

    if log.status != LogStatus.consumed:
        log.status = LogStatus.consumed
        log.consumed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(log)

    return log