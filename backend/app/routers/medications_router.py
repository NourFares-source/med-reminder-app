import json
from datetime import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_role
from app.database import get_db
from app.models import Medication, User, UserRole
from app.schemas import MedicationResponse
from app.storage import delete_photo_file, resolve_photo_path, save_medication_photo

router = APIRouter(prefix="/medications", tags=["medications"])


def _parse_days_of_week(raw: str) -> list[int]:
    parsed: list[int]
    try:
        candidate = json.loads(raw)
        if not isinstance(candidate, list):
            raise ValueError
        parsed = [int(x) for x in candidate]
    except Exception:
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if not parts:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="days_of_week must be a non-empty list of weekday integers (0=Mon..6=Sun).",
            )
        try:
            parsed = [int(p) for p in parts]
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="days_of_week must contain integers between 0 and 6.",
            )

    if not parsed or any(d < 0 or d > 6 for d in parsed):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="days_of_week values must be between 0 (Mon) and 6 (Sun).",
        )
    return sorted(set(parsed))


def _parse_time_of_day(raw: str) -> time:
    try:
        return time.fromisoformat(raw.strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="time_of_day must be HH:MM or HH:MM:SS.",
        )


@router.get("", response_model=list[MedicationResponse])
def list_medications(
    include_inactive: bool = False,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    query = db.query(Medication).filter(Medication.patient_id == current_user.id)
    if not include_inactive:
        query = query.filter(Medication.is_active.is_(True))
    return query.order_by(Medication.time_of_day.asc(), Medication.id.asc()).all()


@router.post("", response_model=MedicationResponse, status_code=status.HTTP_201_CREATED)
async def create_medication(
    label: str = Form(..., min_length=1, max_length=150),
    days_of_week: str = Form(...),
    time_of_day: str = Form(...),
    photo: UploadFile | None = File(default=None),
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    days = _parse_days_of_week(days_of_week)
    sched_time = _parse_time_of_day(time_of_day)

    photo_path = None
    if photo is not None and photo.filename:
        photo_path = await save_medication_photo(photo, current_user.id)

    med = Medication(
        patient_id=current_user.id,
        label=label.strip(),
        photo_path=photo_path,
        days_of_week=days,
        time_of_day=sched_time,
        is_active=True,
    )
    db.add(med)
    db.commit()
    db.refresh(med)
    return med


@router.patch("/{medication_id}", response_model=MedicationResponse)
async def update_medication(
    medication_id: int,
    label: str | None = Form(default=None),
    days_of_week: str | None = Form(default=None),
    time_of_day: str | None = Form(default=None),
    is_active: bool | None = Form(default=None),
    remove_photo: bool = Form(default=False),
    photo: UploadFile | None = File(default=None),
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    med = (
        db.query(Medication)
        .filter(Medication.id == medication_id, Medication.patient_id == current_user.id)
        .first()
    )
    if not med:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medication not found.")

    if label is not None:
        cleaned = label.strip()
        if not cleaned:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Label cannot be empty.")
        med.label = cleaned

    if days_of_week is not None:
        med.days_of_week = _parse_days_of_week(days_of_week)

    if time_of_day is not None:
        med.time_of_day = _parse_time_of_day(time_of_day)

    if is_active is not None:
        med.is_active = is_active

    if photo is not None and photo.filename:
        old_photo = med.photo_path
        med.photo_path = await save_medication_photo(photo, current_user.id)
        delete_photo_file(old_photo)
    elif remove_photo:
        delete_photo_file(med.photo_path)
        med.photo_path = None

    db.commit()
    db.refresh(med)
    return med


@router.delete("/{medication_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_medication(
    medication_id: int,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    med = (
        db.query(Medication)
        .filter(Medication.id == medication_id, Medication.patient_id == current_user.id)
        .first()
    )
    if not med:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medication not found.")

    # Soft-deactivate instead of hard-deleting row if logs reference it, or delete cleanly
    # while keeping historical snapshots in daily_medication_logs intact.
    med.is_active = False
    db.commit()
    return None


@router.get("/photos/{patient_id}/{filename}")
def get_medication_photo(
    patient_id: int,
    filename: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Patients can read their own photos; accepted supervisors can read linked patient photos
    if current_user.role == UserRole.patient and current_user.id != patient_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    if current_user.role == UserRole.supervisor:
        from app.models import LinkStatus, SupervisorLink

        has_link = (
            db.query(SupervisorLink)
            .filter(
                SupervisorLink.patient_id == patient_id,
                SupervisorLink.supervisor_id == current_user.id,
                SupervisorLink.status == LinkStatus.accepted,
            )
            .first()
        )
        if not has_link:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not an active supervisor.")

    safe_name = Path(filename).name
    if safe_name != filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    full_path = resolve_photo_path(f"patient_{patient_id}/{safe_name}")
    return FileResponse(path=full_path)