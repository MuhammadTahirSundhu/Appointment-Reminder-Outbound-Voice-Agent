"""
Call Manager — in-memory store for active & historical call records.

In production, replace with Redis + a relational DB (PostgreSQL via asyncpg
or SQLAlchemy async). The interface is kept thin so swapping is trivial.
"""

import uuid
from datetime import datetime
from typing import Optional
from models.schemas import (
    CallRecord, CallStatus, ConfirmationOutcome,
    AppointmentDetails, ScenarioType,
)


class CallManager:
    def __init__(self):
        # Primary store keyed by our internal call_id
        self._calls: dict[str, CallRecord] = {}
        # Secondary index: vapi_call_id → internal call_id
        self._vapi_index: dict[str, str] = {}

    # ─── Write ────────────────────────────────────────────────────────────────

    def create_call(
        self,
        phone_number: str,
        scenario_type: ScenarioType,
        appointment_details: Optional[AppointmentDetails] = None,
    ) -> CallRecord:
        call_id = str(uuid.uuid4())
        record = CallRecord(
            call_id=call_id,
            phone_number=phone_number,
            scenario_type=scenario_type,
            status=CallStatus.PENDING,
            started_at=datetime.utcnow(),
            appointment_details=appointment_details,
        )
        self._calls[call_id] = record
        return record

    def set_vapi_call_id(self, call_id: str, vapi_call_id: str) -> None:
        if call_id in self._calls:
            self._calls[call_id].vapi_call_id = vapi_call_id
            self._vapi_index[vapi_call_id] = call_id

    def update_status(
        self,
        call_id: str,
        status: CallStatus,
        error_message: Optional[str] = None,
    ) -> Optional[CallRecord]:
        record = self._calls.get(call_id)
        if not record:
            return None
        record.status = status
        if error_message:
            record.error_message = error_message
        if status in (
            CallStatus.COMPLETED,
            CallStatus.FAILED,
            CallStatus.CANCELLED,
            CallStatus.NO_ANSWER,
            CallStatus.BUSY,
        ):
            record.ended_at = datetime.utcnow()
            if record.started_at and record.ended_at:
                delta = record.ended_at - record.started_at
                record.duration_seconds = int(delta.total_seconds())
        return record

    def update_from_vapi_end_report(
        self,
        vapi_call_id: str,
        status: CallStatus,
        transcript: Optional[list[dict]],
        summary: Optional[str],
        outcome: Optional[ConfirmationOutcome],
        duration_seconds: Optional[int],
    ) -> Optional[CallRecord]:
        call_id = self._vapi_index.get(vapi_call_id)
        if not call_id:
            return None
        record = self._calls.get(call_id)
        if not record:
            return None

        record.status = status
        record.ended_at = datetime.utcnow()
        record.transcript = transcript
        record.summary = summary
        record.outcome = outcome or ConfirmationOutcome.UNKNOWN
        if duration_seconds is not None:
            record.duration_seconds = duration_seconds
        return record

    # ─── Read ─────────────────────────────────────────────────────────────────

    def get_by_id(self, call_id: str) -> Optional[CallRecord]:
        return self._calls.get(call_id)

    def get_by_vapi_id(self, vapi_call_id: str) -> Optional[CallRecord]:
        call_id = self._vapi_index.get(vapi_call_id)
        return self._calls.get(call_id) if call_id else None

    def list_calls(
        self,
        limit: int = 50,
        offset: int = 0,
        status_filter: Optional[CallStatus] = None,
    ) -> tuple[list[CallRecord], int]:
        all_calls = sorted(
            self._calls.values(),
            key=lambda c: c.started_at,
            reverse=True,
        )
        if status_filter:
            all_calls = [c for c in all_calls if c.status == status_filter]

        total = len(all_calls)
        page = all_calls[offset: offset + limit]
        return page, total

    def delete_call(self, call_id: str) -> bool:
        record = self._calls.pop(call_id, None)
        if record and record.vapi_call_id:
            self._vapi_index.pop(record.vapi_call_id, None)
        return record is not None


# Singleton — one instance shared across the app lifetime
call_manager = CallManager()
