"""
/api/calls  —  outbound call lifecycle management
"""

import logging
from fastapi import APIRouter, HTTPException, Query, Path
from fastapi.responses import JSONResponse

from config import get_settings
from models.schemas import (
    InitiateCallRequest, InitiateCallResponse,
    CallRecord, CallListResponse, CallStatus,
    AppointmentDetails,
)
from services.call_manager import call_manager
from services import vapi_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/calls", tags=["Calls"])


# ─── Default appointment for demo purposes ─────────────────────────────────────

def _default_appointment(settings) -> AppointmentDetails:
    return AppointmentDetails(
        patient_name="Valued Patient",
        appointment_date="Wednesday, June 4th, 2025",
        appointment_time="2:00 PM",
        doctor_name=settings.DEFAULT_DOCTOR_NAME,
        clinic_name=settings.DEFAULT_CLINIC_NAME,
        appointment_type="General Checkup",
        clinic_address="123 Health Street, Suite 200",
        clinic_phone="(555) 123-4567",
    )


# ─── POST /calls — initiate a new outbound call ────────────────────────────────

@router.post(
    "",
    response_model=InitiateCallResponse,
    status_code=201,
    summary="Initiate an outbound call",
    description=(
        "Creates an outbound call via Vapi. Returns immediately with a call_id "
        "that can be polled for status updates."
    ),
)
async def initiate_call(body: InitiateCallRequest) -> InitiateCallResponse:
    settings = get_settings()

    # Validate API key is set
    if not settings.VAPI_API_KEY or not settings.VAPI_PHONE_NUMBER_ID:
        raise HTTPException(
            status_code=503,
            detail="Vapi credentials not configured. Set VAPI_API_KEY and VAPI_PHONE_NUMBER_ID in .env",
        )

    # Use provided appointment details or fall back to defaults
    appointment = body.appointment_details or _default_appointment(settings)

    # Create local record first
    record = call_manager.create_call(
        phone_number=body.phone_number,
        scenario_type=body.scenario_type,
        appointment_details=appointment,
    )

    # Build the webhook URL Vapi will POST events to
    webhook_url = f"{settings.APP_BASE_URL}/api/webhooks/vapi"

    try:
        vapi_response = await vapi_service.initiate_outbound_call(
            phone_number=body.phone_number,
            appointment=appointment,
            webhook_url=webhook_url,
            metadata={"internal_call_id": record.call_id},
        )

        vapi_call_id: str = vapi_response.get("id", "")
        call_manager.set_vapi_call_id(record.call_id, vapi_call_id)
        call_manager.update_status(record.call_id, CallStatus.QUEUED)

        logger.info("Call %s queued as Vapi call %s", record.call_id, vapi_call_id)

        return InitiateCallResponse(
            call_id=record.call_id,
            vapi_call_id=vapi_call_id,
            status=CallStatus.QUEUED,
            message=f"Outbound call initiated to {body.phone_number}. Vapi call ID: {vapi_call_id}",
        )

    except Exception as exc:
        logger.exception("Failed to initiate call for record %s", record.call_id)
        call_manager.update_status(
            record.call_id,
            CallStatus.FAILED,
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=502,
            detail=f"Failed to initiate call via Vapi: {str(exc)}",
        ) from exc


# ─── GET /calls — list all calls ──────────────────────────────────────────────

@router.get(
    "",
    response_model=CallListResponse,
    summary="List all calls",
)
async def list_calls(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: CallStatus | None = Query(default=None),
) -> CallListResponse:
    calls, total = call_manager.list_calls(
        limit=limit, offset=offset, status_filter=status
    )
    return CallListResponse(calls=calls, total=total)


# ─── GET /calls/{call_id} — get a single call ─────────────────────────────────

@router.get(
    "/{call_id}",
    response_model=CallRecord,
    summary="Get call details",
)
async def get_call(
    call_id: str = Path(..., description="Internal call UUID"),
) -> CallRecord:
    record = call_manager.get_by_id(call_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Call {call_id} not found")
    return record


# ─── POST /calls/{call_id}/end — hang up an active call ───────────────────────

@router.post(
    "/{call_id}/end",
    summary="End an active call",
    description="Sends a hang-up signal to Vapi for the specified call.",
)
async def end_call(
    call_id: str = Path(..., description="Internal call UUID"),
) -> JSONResponse:
    record = call_manager.get_by_id(call_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Call {call_id} not found")

    if record.status in (CallStatus.COMPLETED, CallStatus.FAILED, CallStatus.CANCELLED):
        raise HTTPException(
            status_code=409,
            detail=f"Call is already in terminal state: {record.status}",
        )

    if not record.vapi_call_id:
        raise HTTPException(status_code=422, detail="No Vapi call ID associated with this record")

    try:
        await vapi_service.end_call(record.vapi_call_id)
        call_manager.update_status(call_id, CallStatus.CANCELLED)
        return JSONResponse({"message": "Call ended successfully", "call_id": call_id})
    except Exception as exc:
        logger.exception("Failed to end call %s", call_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ─── DELETE /calls/{call_id} — remove from history ────────────────────────────

@router.delete(
    "/{call_id}",
    summary="Delete a call record",
    status_code=204,
)
async def delete_call(
    call_id: str = Path(..., description="Internal call UUID"),
) -> None:
    deleted = call_manager.delete_call(call_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Call {call_id} not found")
