from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repo root (.env) reliably regardless of working directory or Docker
REPO_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    APP_NAME: str = "MedReminder API"
    SECRET_KEY: str = "dev-secret-change-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    DATABASE_URL: str = "postgresql+psycopg2://postgres:secretpassword@localhost:5432/med_reminder"
    ALLOWED_ORIGINS: str = (
        "https://nourfares-source.github.io,http://127.0.0.1:5500,http://localhost:5500"
    )
    UPLOAD_DIR: str = "uploads"

    REPORT_HOUR_LOCAL: int = 23
    REPORT_MINUTE_LOCAL: int = 55

    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT_ENV),
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


settings = Settings()