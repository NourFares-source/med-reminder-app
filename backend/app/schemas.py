from datetime import date, datetime, time
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import LinkStatus, LogStatus, UserRole


# --- Auth & Users ---
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: UserRole
    full_name: str = Field(min_length=1, max_length=150)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    role: UserRole
    full_name: str
    timezone: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# --- Medications (Permanent Schedule) ---
class MedicationCreate(BaseModel):
    label: str = Field(min_length=1, max_length=150)
    days_of_week: list[int] = Field(min_length=1)
    time_of_day: time

    @field_validator("days_of_week")
    @classmethod
    def validate_days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days_of_week values must be between 0 (Mon) and 6 (Sun)")
        return sorted(set(v))


class MedicationUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=150)
    days_of_week: list[int] | None = Field(default=None, min_length=1)
    time_of_day: time | None = None
    is_active: bool | None = None

    @field_validator("days_of_week")
    @classmethod
    def validate_days(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return v
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days_of_week values must be between 0 (Mon) and 6 (Sun)")
        return sorted(set(v))


class MedicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    label: str
    photo_path: str | None
    days_of_week: list[int]
    time_of_day: time
    is_active: bool
    updated_at: datetime


# --- Daily Medication Logs ---
class DailyLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    medication_id: int | None
    medication_label_snapshot: str
    photo_snapshot: str | None
    log_date: date
    scheduled_time: time
    status: LogStatus
    consumed_at: datetime | None


# --- Supervisors & Links ---
class SupervisorSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: EmailStr


class SupervisorLinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    supervisor_id: int
    status: LinkStatus
    created_at: datetime
    responded_at: datetime | None
    supervisor: SupervisorSummary | None = None


# --- Reports & Notifications ---
class DailyReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    report_date: date
    summary_json: dict[str, Any]
    generated_at: datetime


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    type: str
    message: str
    read_at: datetime | None
    created_at: datetime