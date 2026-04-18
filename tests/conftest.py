"""Shared test fixtures — builds a clean DB and seeds it once per session."""

from __future__ import annotations

import os
from pathlib import Path

# Force mock mode for the entire test session (no API key needed).
os.environ["LLM_MODE"] = "mock"

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def _isolated_db(tmp_path_factory):
    """Use a per-session SQLite file so tests don't corrupt dev DB."""
    db_path = tmp_path_factory.mktemp("db") / "finalyzer_test.sqlite"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    # Re-import settings so the new env var is picked up
    from finalyzer import config as _config
    _config.settings = _config.Settings()
    import importlib

    from finalyzer import db as _db
    importlib.reload(_db)
    import finalyzer.models
    _db.Base = finalyzer.models.Base  # type: ignore[attr-defined]
    # Re-import pipeline and models so they bind to the new engine
    import finalyzer.pipeline as _pipeline
    importlib.reload(_pipeline)
    _pipeline.bootstrap()
    yield


@pytest.fixture
def golden():
    import yaml
    return yaml.safe_load((REPO_ROOT / "data" / "golden" / "tvs_fy2425.yaml").read_text())
