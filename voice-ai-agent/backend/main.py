"""
Voice AI Agent — FastAPI Application
=====================================
Outbound appointment-reminder calling agent powered by Vapi.ai

Entry point: uvicorn main:app --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from config import get_settings
from routers import calls, scenarios, webhooks

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ─── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("🚀 Voice AI Agent starting up")
    logger.info("   Environment : %s", settings.APP_ENV)
    logger.info("   Base URL    : %s", settings.APP_BASE_URL)
    logger.info(
        "   Vapi key    : %s",
        ("✓ configured" if settings.VAPI_API_KEY else "✗ MISSING — set in .env"),
    )
    logger.info(
        "   Phone ID    : %s",
        ("✓ configured" if settings.VAPI_PHONE_NUMBER_ID else "✗ MISSING — set in .env"),
    )
    yield
    logger.info("Voice AI Agent shutting down")


# ─── App ──────────────────────────────────────────────────────────────────────

settings = get_settings()

app = FastAPI(
    title="Voice AI Agent",
    description=(
        "Outbound appointment-reminder AI calling agent. "
        "Powered by Vapi (STT: Deepgram · LLM: GPT-4o-mini · TTS: ElevenLabs)."
    ),
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# ─── CORS ─────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── API Routers ──────────────────────────────────────────────────────────────

app.include_router(calls.router,     prefix="/api")
app.include_router(scenarios.router, prefix="/api")
app.include_router(webhooks.router,  prefix="/api")


# ─── Health check ─────────────────────────────────────────────────────────────

@app.get("/api/health", tags=["System"])
async def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "environment": s.APP_ENV,
        "vapi_configured": bool(s.VAPI_API_KEY and s.VAPI_PHONE_NUMBER_ID),
    }


# ─── Serve frontend ───────────────────────────────────────────────────────────

_frontend_dir = Path(__file__).parent.parent / "frontend"

if _frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_frontend_dir)), name="static")

    @app.get("/", include_in_schema=False)
    async def serve_frontend():
        return FileResponse(str(_frontend_dir / "index.html"))

    @app.get("/{full_path:path}", include_in_schema=False)
    async def catch_all(full_path: str):
        # SPA fallback — serve index.html for any non-API route
        index = _frontend_dir / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return {"detail": "Not found"}
