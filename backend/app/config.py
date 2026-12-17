"""Application configuration loaded strictly from environment / .env."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_DATA_PATH = PROJECT_ROOT / "data" / "incidents.json"


class Settings(BaseSettings):
    """Runtime settings for Déjà Vu backend."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    hindsight_base_url: str = Field(default="http://localhost:8888", alias="HINDSIGHT_BASE_URL")
    hindsight_api_key: str | None = Field(default=None, alias="HINDSIGHT_API_KEY")
    hindsight_bank_id: str = Field(default="deja-vu-incidents", alias="HINDSIGHT_BANK_ID")

    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_MODEL")

    incidents_data_path: Path = Field(default=DEFAULT_DATA_PATH)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
