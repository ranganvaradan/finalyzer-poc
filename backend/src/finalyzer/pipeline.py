"""End-to-end pipeline helpers used by CLI, API, and tests."""

from __future__ import annotations

from typing import Any

from . import fact_store as fs
from .agents.base import AgentContext, run_agent
from .agents.orchestrators import OnboardingOrchestrator, PeriodOrchestrator
from .db import init_db, session_scope
from .mocks import register_all_mocks
from .output import build_output, write_excel, write_json
from .seed import seed_all

# Register mock LLM responses at import time so any entry point (CLI, tests,
# FastAPI) has them available when LLM_MODE=mock.
register_all_mocks()


def bootstrap(entity_code: str = "TVS", entity_name: str = "TVS Motor Company Limited",
              period_code: str = "Mar25", period_year: int = 2025) -> dict[str, Any]:
    """Initialise DB, load data, register mocks. Idempotent."""
    init_db()
    register_all_mocks()
    counts = seed_all(entity_code, entity_name, period_code, period_year)
    return counts


def ctx_for(entity_code: str, period_code: str) -> AgentContext:
    with session_scope() as s:
        ent = fs.get_entity(s, entity_code)
        per = fs.get_period(s, ent.id, period_code)
        return AgentContext(
            entity_id=ent.id, period_id=per.id,
            entity_code=ent.code, period_code=per.code, tier=1,
        )


def run_onboarding(entity_code: str = "TVS", period_code: str = "Mar25") -> dict[str, Any]:
    ctx = ctx_for(entity_code, period_code)
    return run_agent(OnboardingOrchestrator(), ctx)


def run_period(entity_code: str = "TVS", period_code: str = "Mar25") -> dict[str, Any]:
    ctx = ctx_for(entity_code, period_code)
    result = run_agent(PeriodOrchestrator(), ctx)
    output = build_output(entity_code, period_code, result)
    write_json(output)
    write_excel(output)
    return output
