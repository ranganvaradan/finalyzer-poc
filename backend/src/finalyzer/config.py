"""Runtime configuration pulled from env vars."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings loaded from env or .env file."""

    database_url: str = "sqlite:///./finalyzer.sqlite"
    llm_mode: str = "mock"  # "mock" | "claude"
    anthropic_api_key: str = ""
    claude_model: str = "claude-3-5-sonnet-20241022"
    log_level: str = "INFO"
    output_dir: Path = PROJECT_ROOT / "out"
    llm_log_dir: Path = PROJECT_ROOT / "runs" / "llm_responses"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
settings.output_dir.mkdir(parents=True, exist_ok=True)
settings.llm_log_dir.mkdir(parents=True, exist_ok=True)
