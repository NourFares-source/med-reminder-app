from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_role
from app.database import get_db
from app.models import LinkStatus, Notification, SupervisorLink, User, UserRole
from app.schemas import NotificationResponse, SupervisorLinkResponse, SupervisorSummary

router = APIRouter(tags=["supervisors"])


class PatientLinkItem(BaseModel):
    link_id: int
    patient_id: int
    patient_name: str
    patient_email: str
    patient_timezone: str
    status: LinkStatus
    created_at: datetime
    responded_at: datetime | None


@router.get("/supervisors/available", response_model=list[SupervisorSummary])
def list_available_supervisors(
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    return (
        db.query(User)
        .filter(User.role == UserRole.supervisor)
        .order_by(User.full_name.asc(), User.id.asc())
        .all()
    )


@router.post(
    "/supervisors/{supervisor_id}/request",
    response_model=SupervisorLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_supervisor(
    supervisor_id: int,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    supervisor = (
        db.query(User)
        .filter(User.id == supervisor_id, User.role == UserRole.supervisor)
        .first()
    )
    if not supervisor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supervisor not found.")

    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.patient_id == current_user.id,
            SupervisorLink.supervisor_id == supervisor_id,
        )
        .first()
    )

    if link is None:
        link = SupervisorLink(
            patient_id=current_user.id,
            supervisor_id=supervisor_id,
            status=LinkStatus.pending,
            responded_at=None,
        )
        db.add(link)
    elif link.status == LinkStatus.accepted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Already subscribed to this supervisor.",
        )
    elif link.status == LinkStatus.pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Supervisor request is already pending.",
        )
    else:
        # Re-requesting after a previous removal
        link.status = LinkStatus.pending
        link.responded_at = None

    notif = Notification(
        user_id=supervisor.id,
        type="link_request",
        message=f"Patient {current_user.full_name} ({current_user.email}) requested you as a supervisor.",
    )
    db.add(notif)
    db.commit()
    db.refresh(link)
    return link


@router.get("/supervisors/subscribed", response_model=list[SupervisorLinkResponse])
def list_subscribed_supervisors(
    include_removed: bool = False,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    query = db.query(SupervisorLink).filter(SupervisorLink.patient_id == current_user.id)
    if not include_removed:
        query = query.filter(SupervisorLink.status.in_([LinkStatus.pending, LinkStatus.accepted]))
    return query.order_by(SupervisorLink.created_at.desc()).all()


@router.delete("/supervisors/{supervisor_id}", response_model=SupervisorLinkResponse)
def remove_supervisor(
    supervisor_id: int,
    current_user: User = Depends(require_role(UserRole.patient)),
    db: Session = Depends(get_db),
):
    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.patient_id == current_user.id,
            SupervisorLink.supervisor_id == supervisor_id,
        )
        .first()
    )
    if not link or link.status == LinkStatus.removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active supervisor link not found.")

    was_accepted = link.status == LinkStatus.accepted
    link.status = LinkStatus.removed
    link.responded_at = datetime.now(timezone.utc)

    msg = (
        f"Patient {current_user.full_name} removed you as a supervisor. "
        "You will no longer receive their daily medication reports."
        if was_accepted
        else f"Patient {current_user.full_name} cancelled their supervisor request."
    )
    db.add(
        Notification(
            user_id=supervisor_id,
            type="supervisor_removed",
            message=msg,
        )
    )
    db.commit()
    db.refresh(link)
    return link


@router.get("/supervisors/requests", response_model=list[PatientLinkItem])
def list_supervisor_requests(
    current_user: User = Depends(require_role(UserRole.supervisor)),
    db: Session = Depends(get_db),
):
    links = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.supervisor_id == current_user.id,
            SupervisorLink.status.in_([LinkStatus.pending, LinkStatus.accepted]),
        )
        .order_by(SupervisorLink.created_at.desc())
        .all()
    )

    items: list[PatientLinkItem] = []
    for link in links:
        patient = link.patient
        if patient is None:
            continue
        items.append(
            PatientLinkItem(
                link_id=link.id,
                patient_id=patient.id,
                patient_name=patient.full_name,
                patient_email=patient.email,
                patient_timezone=patient.timezone,
                status=link.status,
                created_at=link.created_at,
                responded_at=link.responded_at,
            )
        )
    return items


@router.post("/supervisors/requests/{link_id}/accept", response_model=SupervisorLinkResponse)
def accept_supervisor_request(
    link_id: int,
    current_user: User = Depends(require_role(UserRole.supervisor)),
    db: Session = Depends(get_db),
):
    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.id == link_id,
            SupervisorLink.supervisor_id == current_user.id,
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found.")
    if link.status == LinkStatus.removed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Request was already removed.")

    link.status = LinkStatus.accepted
    link.responded_at = datetime.now(timezone.utc)

    db.add(
        Notification(
            user_id=link.patient_id,
            type="link_accepted",
            message=f"Supervisor {current_user.full_name} accepted your request.",
        )
    )
    db.commit()
    db.refresh(link)
    return link


@router.post("/supervisors/requests/{link_id}/decline", response_model=SupervisorLinkResponse)
def decline_supervisor_request(
    link_id: int,
    current_user: User = Depends(require_role(UserRole.supervisor)),
    db: Session = Depends(get_db),
):
    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.id == link_id,
            SupervisorLink.supervisor_id == current_user.id,
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found.")

    link.status = LinkStatus.removed
    link.responded_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(link)
    return link


@router.get("/notifications", response_model=list[NotificationResponse])
def list_notifications(
    unread_only: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Notification).filter(Notification.user_id == current_user.id)
    if unread_only:
        query = query.filter(Notification.read_at.is_(None))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc()).all()


@router.post("/notifications/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    notif = (
        db.query(Notification)
        .filter(Notification.id == notification_id, Notification.user_id == current_user.id)
        .first()
    )
    if not notif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")

    if notif.read_at is None:
        notif.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notif)
    return notif