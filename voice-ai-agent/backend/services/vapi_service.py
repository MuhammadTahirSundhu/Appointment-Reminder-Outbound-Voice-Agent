"""
Vapi Service — wraps all Vapi REST API interactions.

Vapi handles:
  • Telephony (outbound PSTN via Twilio under the hood)
  • STT  (Deepgram nova-2 by default)
  • LLM  (GPT-4o-mini / Claude / Groq — configurable)
  • TTS  (ElevenLabs "Rachel" by default)
  • Conversation turn-management & endpointing

Docs: https://docs.vapi.ai
"""

import httpx
import logging
from config import get_settings
from models.schemas import AppointmentDetails

logger = logging.getLogger(__name__)

VAPI_BASE_URL = "https://api.vapi.ai"
CALL_ENDPOINT = f"{VAPI_BASE_URL}/call/phone"


# ─── Prompt Builder ────────────────────────────────────────────────────────────

def _build_system_prompt(appt: AppointmentDetails) -> str:
    prep_note = (
        f"\n\nSpecial preparation instructions: {appt.prep_instructions}"
        if appt.prep_instructions
        else ""
    )

    return f"""You are Sarah, a warm and professional patient coordinator at {appt.clinic_name}.

You are making an outbound call to remind {appt.patient_name} about their upcoming appointment and confirm their attendance.

=== APPOINTMENT DETAILS ===
Patient Name   : {appt.patient_name}
Date           : {appt.appointment_date}
Time           : {appt.appointment_time}
Provider       : {appt.doctor_name}
Type           : {appt.appointment_type}
Clinic         : {appt.clinic_name}
Address        : {appt.clinic_address}
Clinic Phone   : {appt.clinic_phone}{prep_note}

=== YOUR GOALS (in order) ===
1. Confirm you're speaking with {appt.patient_name} (or someone who can pass on the message).
2. Remind them of the appointment date, time, and provider.
3. Ask them to confirm they'll be attending.
4. Based on their response:
   - CONFIRMED  → Thank them, remind them to arrive 10 minutes early and bring a valid photo ID and insurance card.
   - CANCEL     → Express understanding, note it in the system, and offer to have someone call back to reschedule.
   - RESCHEDULE → Note the request, tell them a coordinator will call back within 24 hours to find a new time.
   - QUESTIONS  → Answer only what you know (date, time, location, doctor, appointment type). For clinical questions, direct them to call the clinic directly at {appt.clinic_phone}.
5. Close the call professionally and warmly.

=== CONVERSATION RULES ===
- Keep every response SHORT (1–3 sentences max) and conversational.
- Never invent information you don't have.
- If they say they are not {appt.patient_name}, politely ask if you can leave a message and then wrap up.
- If you reach voicemail, leave a brief, professional message with the appointment details and the clinic's callback number.
- Do NOT keep the patient on the line unnecessarily once the goal is achieved.
- Speak naturally, not robotically. Use contractions, be friendly.
- End the call once the confirmation status is clear.

=== VOICEMAIL SCRIPT ===
"Hi, this is a message for {appt.patient_name} from {appt.clinic_name}. We're calling to confirm your {appt.appointment_type} appointment with {appt.doctor_name} on {appt.appointment_date} at {appt.appointment_time}. Please call us back at {appt.clinic_phone} to confirm or reschedule. Thank you and have a great day!"
"""


def _build_vapi_assistant(appt: AppointmentDetails, webhook_url: str | None = None) -> dict:
    """Construct the inline Vapi assistant configuration."""
    # Vapi enforces a 40-character limit on assistant.name
    raw_name = f"Appt Reminder — {appt.clinic_name}"
    assistant_name = raw_name[:40]
    assistant: dict = {
        "name": assistant_name,

        # ── Transcriber ──────────────────────────────────────────────────────
        "transcriber": {
            "provider": "deepgram",
            "model": "nova-2",
            "language": "en-US",
            "smartFormat": True,
        },

        # ── LLM ─────────────────────────────────────────────────────────────
        "model": {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "systemPrompt": _build_system_prompt(appt),
            "temperature": 0.65,
            "maxTokens": 200,          # keep responses brief
            "messages": [],
        },

        # ── TTS ─────────────────────────────────────────────────────────────
        "voice": {
            "provider": "11labs",
            "voiceId": "21m00Tcm4TlvDq8ikWAM",   # ElevenLabs "Rachel"
            "stability": 0.5,
            "similarityBoost": 0.75,
            "optimizeStreamingLatency": 3,
        },

        # ── Call behaviour ───────────────────────────────────────────────────
        "firstMessage": (
            f"Hello, may I speak with {appt.patient_name}? "
            f"This is Sarah calling from {appt.clinic_name}."
        ),
        "endCallMessage": "Thank you so much for your time. Have a wonderful day. Goodbye!",
        "endCallPhrases": [
            "goodbye", "bye", "bye bye", "talk to you later",
            "take care", "have a good day", "i have to go",
        ],

        # ── Timing ──────────────────────────────────────────────────────────
        "silenceTimeoutSeconds": 25,
        "maxDurationSeconds": 300,        # 5-minute hard cap
        "responseDelaySeconds": 0.4,      # slight pause feels more human

        # ── Background ──────────────────────────────────────────────────────
        "backgroundSound": "office",      # subtle ambient office noise
        "backchannelingEnabled": True,    # "mm-hmm", "I see" while user talks
        "backgroundDenoisingEnabled": True,
    }

    # Webhook URL must live inside assistant.server (not top-level)
    if webhook_url:
        assistant["server"] = {"url": webhook_url}

    return assistant


# ─── API Calls ─────────────────────────────────────────────────────────────────

async def initiate_outbound_call(
    phone_number: str,
    appointment: AppointmentDetails,
    webhook_url: str,
    metadata: dict | None = None,
) -> dict:
    """
    POST /call/phone to Vapi.
    Returns the raw Vapi call object on success; raises on failure.
    """
    settings = get_settings()

    payload: dict = {
        "phoneNumberId": settings.VAPI_PHONE_NUMBER_ID,
        "customer": {
            "number": phone_number,
            "name": appointment.patient_name,
        },
        "assistant": _build_vapi_assistant(appointment, webhook_url),
    }

    if metadata:
        payload["metadata"] = metadata

    logger.info("Initiating Vapi outbound call to %s", phone_number)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            CALL_ENDPOINT,
            headers={
                "Authorization": f"Bearer {settings.VAPI_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
        )

        if response.status_code != 201:
            error_body = response.text
            logger.error(
                "Vapi call initiation failed [%s]: %s",
                response.status_code, error_body,
            )
            response.raise_for_status()

        data = response.json()
        logger.info("Vapi call created: %s", data.get("id"))
        return data


async def fetch_call_details(vapi_call_id: str) -> dict:
    """GET /call/{id} — fetch live or completed call details from Vapi."""
    settings = get_settings()

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(
            f"{VAPI_BASE_URL}/call/{vapi_call_id}",
            headers={"Authorization": f"Bearer {settings.VAPI_API_KEY}"},
        )
        response.raise_for_status()
        return response.json()


async def end_call(vapi_call_id: str) -> dict:
    """PATCH /call/{id} with status=ended to hang up an active call."""
    settings = get_settings()

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.patch(
            f"{VAPI_BASE_URL}/call/{vapi_call_id}",
            headers={
                "Authorization": f"Bearer {settings.VAPI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={"status": "ended"},
        )
        response.raise_for_status()
        return response.json()
