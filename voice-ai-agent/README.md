# 🎙️ VoiceAgent — Appointment Reminder AI

An outbound voice AI agent that calls patients to remind them about upcoming appointments and collects confirmation, cancellation, or rescheduling intent — all powered by **Vapi.ai**.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        Browser / UI                             │
│  Single-page HTML (frontend/index.html)                         │
│  • Phone + appointment form                                     │
│  • Live call status (polling)                                   │
│  • Call history table + transcript viewer                       │
└────────────────────────┬────────────────────────────────────────┘
                         │ HTTP REST
┌────────────────────────▼────────────────────────────────────────┐
│                  FastAPI Backend (port 8000)                     │
│                                                                 │
│  POST /api/calls            ← initiate outbound call            │
│  GET  /api/calls            ← list call history                 │
│  GET  /api/calls/{id}       ← get call status + transcript      │
│  POST /api/calls/{id}/end   ← hang up active call               │
│  GET  /api/scenarios        ← list available scenarios          │
│  POST /api/webhooks/vapi    ← receive Vapi lifecycle events     │
│  GET  /api/health           ← system health check               │
└─────────────┬────────────────────────┬──────────────────────────┘
              │ REST (httpx)            │ Webhooks
┌─────────────▼────────────────────────▼──────────────────────────┐
│                        Vapi.ai Platform                         │
│                                                                 │
│  ┌──────────┐   ┌───────────────┐   ┌────────────────────────┐  │
│  │ Deepgram │   │  GPT-4o-mini  │   │  ElevenLabs "Rachel"   │  │
│  │  nova-2  │   │  (OpenAI)     │   │  (TTS — natural voice) │  │
│  │  (STT)   │   │  (LLM)        │   │                        │  │
│  └──────────┘   └───────────────┘   └────────────────────────┘  │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  Telephony (Twilio PSTN — outbound PSTN call)            │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

### Data Flow

```
User fills form → POST /api/calls
  → CallManager.create_call()           (local record, status=PENDING)
  → vapi_service.initiate_outbound_call()
      → Vapi POST /call/phone            (inline assistant config)
  → CallManager.set_vapi_call_id()      (status=QUEUED)
  ← returns { call_id, vapi_call_id, status }

Vapi dials patient:
  → webhook: call-started               (status → RINGING)
  → webhook: status-update              (status → IN-PROGRESS)
  → [conversation happens]
  → webhook: call-ended                 (transcript + analysis)
      → outcome inferred from transcript
      → CallManager.update_from_vapi_end_report()

UI polls GET /api/calls/{id} every 3s   (live status display)
```

---

## Project Structure

```
voice-ai-agent/
├── backend/
│   ├── main.py                 # FastAPI app, lifespan, routing, static serving
│   ├── config.py               # Pydantic settings (reads .env)
│   ├── requirements.txt
│   ├── models/
│   │   └── schemas.py          # All Pydantic request/response models
│   ├── routers/
│   │   ├── calls.py            # POST/GET/DELETE /api/calls
│   │   ├── scenarios.py        # GET /api/scenarios
│   │   └── webhooks.py         # POST /api/webhooks/vapi
│   └── services/
│       ├── vapi_service.py     # Vapi REST client (initiate, fetch, end calls)
│       └── call_manager.py     # In-memory call state store
├── frontend/
│   └── index.html              # Single-page UI (vanilla JS, no build step)
├── .env.example
└── README.md
```

---

## Setup Instructions

### 1. Prerequisites

- Python 3.11+
- A [Vapi.ai](https://vapi.ai) account
- A Vapi **phone number** (provisioned in the Vapi dashboard)
- (For production webhook delivery) a public URL — use [ngrok](https://ngrok.com) for local dev

### 2. Clone & install

```bash
git clone https://github.com/your-org/voice-ai-agent.git
cd voice-ai-agent

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r backend/requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:

```env
VAPI_API_KEY=your_vapi_api_key
VAPI_PHONE_NUMBER_ID=your_phone_number_id
APP_BASE_URL=https://your-public-url.ngrok.io   # or http://localhost:8000 (webhooks won't work locally)
```

**Getting Vapi credentials:**
1. Sign up at [vapi.ai](https://vapi.ai) → Settings → API Keys → copy key
2. Dashboard → Phone Numbers → Buy a number → copy the ID

### 4. (Local dev) Expose webhooks with ngrok

```bash
ngrok http 8000
# Copy the https URL e.g. https://abc123.ngrok.io
# Set APP_BASE_URL=https://abc123.ngrok.io in .env
```

### 5. Run

```bash
cd backend
uvicorn main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.

API docs: **http://localhost:8000/api/docs**

---

## Scenario: Appointment Reminder

### Agent Persona
**Name:** Sarah  
**Role:** Patient coordinator at the clinic  
**Tone:** Warm, professional, concise

### Conversation Flow

```
Sarah: "Hello, may I speak with [Patient Name]? This is Sarah calling from [Clinic]."

  ┌── "Speaking" / "That's me"
  │     Sarah: Mentions appointment details, asks to confirm
  │       ┌── "Yes, I'll be there" → Thanks + arrival instructions
  │       ├── "I need to cancel"   → Notes it, says coordinator will follow up
  │       └── "Can I reschedule?"  → Notes it, 24hr callback promise
  │
  ├── "They're not available"
  │     Sarah: Asks if she can leave a message, leaves voicemail-style details
  │
  └── Voicemail reached
        Sarah: Delivers scripted voicemail message, hangs up
```

### Outcome Detection

The backend infers call outcome from the transcript using keyword matching:

| Outcome | Trigger keywords |
|---------|-----------------|
| `confirmed` | "yes", "confirm", "i'll be there", "see you then" |
| `cancelled` | "cancel", "cannot make it", "can't make it" |
| `rescheduled` | "reschedule", "different time", "change the date" |
| `voicemail` | "voicemail", "leave a message" |
| `unknown` | (fallback) |

---

## Design Decisions

### Why Vapi?
Vapi provides a managed end-to-end voice pipeline (STT → LLM → TTS → telephony) with a single API call. This eliminates the need to orchestrate Deepgram/Whisper, an LLM, and ElevenLabs separately, dramatically reducing latency and complexity. The architecture is intentionally modular so `vapi_service.py` can be swapped for a custom pipeline.

### Why in-memory state?
The `CallManager` is a thin wrapper around a Python dict. For a take-home task it's perfect — zero dependencies. For production: drop-in Redis (via `aioredis`) or PostgreSQL (via `asyncpg` + SQLAlchemy async). The interface is deliberately minimal to make this swap trivial.

### Why polling instead of WebSocket?
The UI polls `/api/calls/{id}` every 3 seconds. This is simpler to reason about than a WebSocket, avoids connection management complexity, and is perfectly adequate for calls that rarely update more than once every few seconds. For production at scale, adding a `/api/calls/{id}/stream` SSE endpoint would be easy.

### Why inline assistant (not a persisted Vapi assistant)?
Using an inline assistant config per call means every call is fully parameterized with patient-specific context — no shared assistant state to manage. Vapi supports both patterns; this one is cleaner for multi-tenant use.

### FastAPI structure
- Thin **routers** — only request parsing and response shaping
- Business logic isolated in **services** — easy to test independently
- **Pydantic models** with validators for all I/O — type safety throughout

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/calls` | Initiate outbound call |
| `GET` | `/api/calls` | List all calls (paginated) |
| `GET` | `/api/calls/{id}` | Get call details + transcript |
| `POST` | `/api/calls/{id}/end` | Hang up active call |
| `DELETE` | `/api/calls/{id}` | Remove from history |
| `GET` | `/api/scenarios` | List available scenarios |
| `GET` | `/api/scenarios/{type}` | Scenario details + example payload |
| `POST` | `/api/webhooks/vapi` | Vapi event receiver |
| `GET` | `/api/health` | System health check |

Full interactive docs at `/api/docs` (Swagger UI).

---

## Extending the System

**Add a new scenario** (e.g. payment follow-up):
1. Add `PAYMENT_FOLLOWUP` to `ScenarioType` enum in `models/schemas.py`
2. Add a prompt builder in `services/vapi_service.py`
3. Register it in `routers/scenarios.py`
4. Update the frontend dropdown

The system is designed to be scenario-agnostic at the router level — all scenario-specific logic lives in the service layer.
