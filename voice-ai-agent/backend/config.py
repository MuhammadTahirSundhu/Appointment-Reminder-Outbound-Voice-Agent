from pathlib import Path
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Vapi Configuration
    VAPI_API_KEY: str = ""
    VAPI_PHONE_NUMBER_ID: str = ""

    # App Configuration
    APP_BASE_URL: str = "http://localhost:8000"
    APP_ENV: str = "development"
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:8000", "*"]

    # Default clinic info (can be overridden per request)
    DEFAULT_CLINIC_NAME: str = "HealthFirst Medical Center"
    DEFAULT_DOCTOR_NAME: str = "Dr. Johnson"

    class Config:
        env_file = Path(__file__).resolve().parent.parent / ".env"
        env_file_encoding = "utf-8"



@lru_cache()
def get_settings() -> Settings:
    return Settings()
