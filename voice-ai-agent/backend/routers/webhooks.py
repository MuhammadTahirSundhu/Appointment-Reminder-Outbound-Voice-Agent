"""
/api/webhooks/vapi  —  receives and processes Vapi event callbacks

Vapi posts server-sent events (SSEs) here throughout a call's lifecycle:
  • call-started          — call is being connected
  • call-ended            — call has terminated (includes transcript & analysis)
  • status-update         — intermediate status changes
  • transcript            — streaming transcript segments
  • function-call         — when the assistant invokes a tool (optional)

Docs: https://docs.vapi.ai/server-url
"""

import logging
from fastapi import APIRouter, Request, Response
from models.schemas import CallStatus, ConfirmationOutcome
from services.call_manager import call_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


# ─── Outcome Detection ─────────────────────────────────────────────────────────

_OUTCOME_KEYWORDS: dict[ConfirmationOutcome, list[str]] = {
    ConfirmationOutcome.CONFIRMED: [
        "confirm", "yes", "i'll be there", "i will attend",
        "see you then", "i'll make it", "appointment confirmed",
    ],
    ConfirmationOutcome.CANCELLED: [
        "cancel", "cannot make it", "can't make it",
        "won't be able", "would like to cancel", "need to cancel",
    ],
    ConfirmationOutcome.RESCHEDULED: [
        "reschedule", "different time", "another day",
        "move the appointment", "change the date",
    ],
    ConfirmationOutcome.VOICEMAIL: [
        "voicemail", "leave a message", "not available",
    ],
}


def _infer_outcome(transcript: list[dict] | None, summary: str | None) -> ConfirmationOutcome:
    """Best-effort outcome detection from transcript + summary text."""
    combined = ""
    if summary:
        combined += summary.lower()
    if transcript:
        for turn in transcript:
            combined += " " + turn.get("text", "").lower()

    for outcome, keywords in _OUTCOME_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            return outcome

    return ConfirmationOutcome.UNKNOWN


# ─── Status mapping ────────────────────────────────────────────────────────────

_VAPI_STATUS_MAP: dict[str, CallStatus] = {
    "queued": CallStatus.QUEUED,
    "ringing": CallStatus.RINGING,
    "in-progress": CallStatus.IN_PROGRESS,
    "forwarding": CallStatus.IN_PROGRESS,
    "ended": CallStatus.COMPLETED,
    "no-answer": CallStatus.NO_ANSWER,
    "busy": CallStatus.BUSY,
    "failed": CallStatus.FAILED,
    "cancelled": CallStatus.CANCELLED,
}


# ─── Webhook Handler ───────────────────────────────────────────────────────────

@router.post(
    "/vapi",
    summary="Vapi event webhook",
    description="Receives lifecycle events from Vapi for active calls.",
    include_in_schema=True,
)
async def vapi_webhook(request: Request) -> Response:
    try:
        payload: dict = await request.json()
    except Exception:
        logger.warning("Vapi webhook received non-JSON body")
        return Response(status_code=400)

    event_type: str = payload.get("message", {}).get("type", "") or payload.get("type", "")
    call_data: dict = (
        payload.get("message", {}).get("call", {})
        or payload.get("call", {})
        or {}
    )
    vapi_call_id: str = call_data.get("id", "") or payload.get("call", {}).get("id", "")

    logger.info("Vapi webhook [%s] for call %s", event_type, vapi_call_id)

    # ── call-started ──────────────────────────────────────────────────────────
    if event_type == "call-started":
        record = call_manager.get_by_vapi_id(vapi_call_id)
        if record:
            call_manager.update_status(record.call_id, CallStatus.RINGING)

    # ── status-update ─────────────────────────────────────────────────────────
    elif event_type == "status-update":
        vapi_status = call_data.get("status", "")
        mapped = _VAPI_STATUS_MAP.get(vapi_status)
        if mapped:
            record = call_manager.get_by_vapi_id(vapi_call_id)
            if record:
                call_manager.update_status(record.call_id, mapped)

    # ── call-ended  ───────────────────────────────────────────────────────────
    elif event_type == "call-ended":
        artifact: dict = payload.get("message", {}).get("artifact", {}) or {}
        analysis: dict = payload.get("message", {}).get("analysis", {}) or {}

        # Raw transcript (list of {role, message} dicts)
        raw_transcript: list[dict] = artifact.get("messages", [])
        # Simplified transcript
        transcript = [
            {"role": t.get("role", ""), "text": t.get("message", "")}
            for t in raw_transcript
            if t.get("message")
        ]

        summary: str = analysis.get("summary", "") or call_data.get("summary", "")

        # Duration
        duration: int | None = call_data.get("duration") or call_data.get("endedReason") and None

        # End reason → status
        end_reason: str = call_data.get("endedReason", "")
        if end_reason in ("customer-ended-call", "assistant-ended-call", "hangup"):
            final_status = CallStatus.COMPLETED
        elif end_reason in ("no-answer", "customer-did-not-answer"):
            final_status = CallStatus.NO_ANSWER
        elif end_reason in ("busy", "voicemail"):
            final_status = CallStatus.COMPLETED  # treat voicemail as completed
        else:
            final_status = _VAPI_STATUS_MAP.get(call_data.get("status", ""), CallStatus.COMPLETED)

        outcome = _infer_outcome(transcript, summary)

        call_manager.update_from_vapi_end_report(
            vapi_call_id=vapi_call_id,
            status=final_status,
            transcript=transcript,
            summary=summary,
            outcome=outcome,
            duration_seconds=duration,
        )

        logger.info(
            "Call %s ended. Outcome: %s | Duration: %ss",
            vapi_call_id, outcome, duration,
        )

    # Vapi expects 200 OK (any body is fine)
    return Response(status_code=200)
