"""Base agent primitives: context, logging wrapper, helpers."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..db import session_scope
from ..models import AgentRun


@dataclass
class AgentContext:
    entity_id: int
    period_id: int
    entity_code: str
    period_code: str
    tier: int = 2
    # Carries cross-agent shared state (e.g. mapping results, primitives output)
    shared: dict[str, Any] = field(default_factory=dict)


class BaseAgent:
    name: str = "BaseAgent"
    tier: int = 2

    def run(self, ctx: AgentContext) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError


def run_agent(agent: BaseAgent, ctx: AgentContext) -> dict[str, Any]:
    """Run an agent inside an ``AgentRun`` log envelope.

    Captures runtime, status, and (optional) LLM counters exposed on the output dict.
    """
    start = time.perf_counter()
    status = "SUCCESS"
    error = ""
    output: dict[str, Any] = {}
    try:
        output = agent.run(ctx)
    except Exception as exc:  # pragma: no cover - defensive
        status = "FAILURE"
        error = str(exc)[:1800]
        raise
    finally:
        runtime_ms = int((time.perf_counter() - start) * 1000)
        with session_scope() as s:
            s.add(AgentRun(
                entity_id=ctx.entity_id,
                period_id=ctx.period_id,
                agent_name=agent.name,
                tier=agent.tier,
                status=status,
                runtime_ms=runtime_ms,
                input_summary=str(ctx.shared.keys())[:1900],
                output_summary=str({k: str(v)[:50] for k, v in output.items()})[:1900],
                llm_calls=output.get("_llm_calls", 0),
                tokens_in=output.get("_tokens_in", 0),
                tokens_out=output.get("_tokens_out", 0),
                confidence=output.get("_confidence", 1.0),
                error=error,
            ))
    return output
