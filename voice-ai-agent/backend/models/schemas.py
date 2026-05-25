from pydantic import BaseModel, Field, field_validator
from typing import Optional
from datetime import datetime
from enum import Enum
import re


# ─── Enums ────────────────────────────────────────────────────────────────────

class CallStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NO_ANSWER = "no-answer"
    BUSY = "busy"


class ScenarioType(str, Enum):
    APPOINTMENT_REMINDER = "appointment_reminder"


class ConfirmationOutcome(str, Enum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"
    NO_ANSWER = "no_answer"
    VOICEMAIL = "voicemail"
    UNKNOWN = "unknown"


# ─── Sub-models ───────────────────────────────────────────────────────────────

class AppointmentDetails(BaseModel):
    patient_name: str = Field(..., min_length=2, max_length=100, examples=["Jane Doe"])
    appointment_date: str = Field(..., examples=["Monday, June 2nd, 2025"])
    appointment_time: str = Field(..., examples=["10:30 AM"])
    doctor_name: str = Field(..., examples=["Dr. Sarah Johnson"])
    clinic_name: str = Field(default="HealthFirst Medical Center")
    appointment_type: str = Field(default="General Checkup", examples=["Dental Cleaning", "Annual Physical"])
    clinic_address: str = Field(default="123 Health Street, Suite 200", examples=["456 Maple Ave, Springfield"])
    clinic_phone: str = Field(default="(555) 123-4567")
    prep_instructions: Optional[str] = Field(
        default=None,
        examples=["Please fast for 8 hours before your appointment."],
    )


# ─── Request Models ────────────────────────────────────────────────────────────

class InitiateCallRequest(BaseModel):
    phone_number: str = Field(..., examples=["+14155552671"])
    scenario_type: ScenarioType = ScenarioType.APPOINTMENT_REMINDER
    appointment_details: Optional[AppointmentDetails] = None

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        cleaned = re.sub(r"[\s\-\(\)]", "", v)
        if not cleaned.startswith("+"):
            cleaned = "+1" + cleaned.lstrip("1")
        if not re.match(r"^\+\d{7,15}$", cleaned):
            raise ValueError("Invalid phone number format. Use E.164 format e.g. +14155552671")
        return cleaned


# ─── Response / Record Models ──────────────────────────────────────────────────

class CallRecord(BaseModel):
    call_id: str
    phone_number: str
    scenario_type: ScenarioType
    status: CallStatus
    started_at: datetime
    ended_at: Optional[datetime] = None
    duration_seconds: Optional[int] = None
    transcript: Optional[list[dict]] = None
    outcome: Optional[ConfirmationOutcome] = None
    appointment_details: Optional[AppointmentDetails] = None
    vapi_call_id: Optional[str] = None
    error_message: Optional[str] = None
    summary: Optional[str] = None


class CallListResponse(BaseModel):
    calls: list[CallRecord]
    total: int


class InitiateCallResponse(BaseModel):
    call_id: str
    vapi_call_id: Optional[str] = None
    status: CallStatus
    message: str


# ─── Webhook Models ────────────────────────────────────────────────────────────

class VapiWebhookMessage(BaseModel):
    type: str
    call: Optional[dict] = None
    artifact: Optional[dict] = None
    analysis: Optional[dict] = None
    timestamp: Optional[str] = None

    class Config:
        extra = "allow"


# ─── Scenario Models ───────────────────────────────────────────────────────────

class ScenarioInfo(BaseModel):
    type: ScenarioType
    name: str
    description: str
    required_fields: list[str]
    example_payload: dict


class ScenariosResponse(BaseModel):
    scenarios: list[ScenarioInfo]
