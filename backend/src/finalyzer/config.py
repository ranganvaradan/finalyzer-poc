"""Runtime configuration pulled from env vars."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

def _detect_project_root() -> Path:
    """Locate repo root (the dir containing 'data/'). Falls back to CWD in installed envs."""
    here = Path(__file__).resolve()
    for parent in [*here.parents]:
        if (parent / "data" / "taxonomy.csv").exists():
            return parent
    # Installed package fallback: honour $PROJECT_ROOT or CWD.
    import os
    env_root = os.environ.get("PROJECT_ROOT")
    if env_root and (Path(env_root) / "data" / "taxonomy.csv").exists():
        return Path(env_root)
    return Path.cwd()


PROJECT_ROOT = _detect_project_root()
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings loaded from env or .env file."""

    database_url: str = "sqlite:///./finalyzer.sqlite"
    llm_mode: str = "mock"  # "mock" | "claude"
    anthropic_api_key: str = ""
    claude_model: str = "claude-3-5-sonnet-20241022"
    log_level: str = "INFO"
    data_dir: Path = DATA_DIR
    output_dir: Path = PROJECT_ROOT / "out"
    llm_log_dir: Path = PROJECT_ROOT / "runs" / "llm_responses"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
settings.output_dir.mkdir(parents=True, exist_ok=True)
settings.llm_log_dir.mkdir(parents=True, exist_ok=True)
