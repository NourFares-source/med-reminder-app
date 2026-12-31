import enum
from datetime import datetime, date, time

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.database import Base


class UserRole(str, enum.Enum):
    patient = "patient"
    supervisor = "supervisor"


class LogStatus(str, enum.Enum):
    pending = "pending"
    consumed = "consumed"
    missed = "missed"


class LinkStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    removed = "removed"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(Enum(UserRole, name="user_role"), nullable=False)
    full_name = Column(String(150), nullable=False)
    timezone = Column(String(64), nullable=False, default="UTC")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    medications = relationship("Medication", back_populates="patient", cascade="all, delete-orphan")
    medication_logs = relationship("DailyMedicationLog", back_populates="patient", cascade="all, delete-orphan")
    daily_reports = relationship("DailyReport", back_populates="patient", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")

    patient_links = relationship(
        "SupervisorLink",
        foreign_keys="SupervisorLink.patient_id",
        back_populates="patient",
        cascade="all, delete-orphan",
    )
    supervisor_links = relationship(
        "SupervisorLink",
        foreign_keys="SupervisorLink.supervisor_id",
        back_populates="supervisor",
        cascade="all, delete-orphan",
    )


class Medication(Base):
    __tablename__ = "medications"

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    label = Column(String(150), nullable=False)
    photo_path = Column(String(500), nullable=True)
    # Store weekday indices [0..6] (0=Mon .. 6=Sun) as JSON for clean Postgres/SQLAlchemy portability
    days_of_week = Column(JSON, nullable=False)
    time_of_day = Column(Time, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    patient = relationship("User", back_populates="medications")
    logs = relationship("DailyMedicationLog", back_populates="medication")


class DailyMedicationLog(Base):
    __tablename__ = "daily_medication_logs"
    __table_args__ = (
        UniqueConstraint("patient_id", "medication_id", "log_date", name="uq_patient_med_log_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    medication_id = Column(Integer, ForeignKey("medications.id", ondelete="SET NULL"), nullable=True, index=True)

    # Historical snapshots so editing/deleting a permanent medication never rewrites past reports
    medication_label_snapshot = Column(String(150), nullable=False)
    photo_snapshot = Column(String(500), nullable=True)

    log_date = Column(Date, nullable=False, index=True)
    scheduled_time = Column(Time, nullable=False)
    status = Column(Enum(LogStatus, name="log_status"), nullable=False, default=LogStatus.pending)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    reminder_sent_at = Column(DateTime(timezone=True), nullable=True)

    patient = relationship("User", back_populates="medication_logs")
    medication = relationship("Medication", back_populates="logs")


class SupervisorLink(Base):
    __tablename__ = "supervisor_links"
    __table_args__ = (
        UniqueConstraint("patient_id", "supervisor_id", name="uq_patient_supervisor_link"),
    )

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    supervisor_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(Enum(LinkStatus, name="link_status"), nullable=False, default=LinkStatus.pending)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    responded_at = Column(DateTime(timezone=True), nullable=True)

    patient = relationship("User", foreign_keys=[patient_id], back_populates="patient_links")
    supervisor = relationship("User", foreign_keys=[supervisor_id], back_populates="supervisor_links")


class DailyReport(Base):
    __tablename__ = "daily_reports"
    __table_args__ = (
        UniqueConstraint("patient_id", "report_date", name="uq_patient_report_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    report_date = Column(Date, nullable=False, index=True)
    summary_json = Column(JSON, nullable=False)
    generated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    patient = relationship("User", back_populates="daily_reports")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    type = Column(String(64), nullable=False)  # e.g., "reminder", "supervisor_removed", "link_request"
    message = Column(Text, nullable=False)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="notifications")