"""LLM gateway — Claude structured-output wrapper with mock mode, schema validation, retry.

Every agent call funnels through :func:`call_structured`, which:
  * In ``mock`` mode returns a deterministic response from the registered mock table.
  * In ``claude`` mode calls the Anthropic Messages API, asks for JSON-only output,
    validates against the caller's JSONSchema, and retries once with a fallback prompt
    on parse / validation failure.

All calls are logged to ``runs/llm_responses/`` as JSONL for replay / debugging and,
if a DB session is provided, the agent_run row is updated with tokens + runtime.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from jsonschema import ValidationError, validate

from .config import settings


@dataclass
class LLMResult:
    data: dict[str, Any]
    runtime_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    mode: str = "mock"
    retried: bool = False
    raw: str = ""
    error: str = ""
    confidence: float = 1.0


# ---------------------------------------------------------------------------
#  Mock response registry — deterministic LLM outputs keyed by purpose
#  The POC's mock mode hands back these canned structures so the full agent
#  graph can be exercised in CI without an API key.
# ---------------------------------------------------------------------------
_MOCK_REGISTRY: dict[str, Any] = {}


def register_mock(purpose: str, response: Any) -> None:
    _MOCK_REGISTRY[purpose] = response


def _log_call(purpose: str, payload: dict[str, Any]) -> None:
    try:
        log_path = settings.llm_log_dir / f"{time.strftime('%Y%m%d')}.jsonl"
        with log_path.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "purpose": purpose, **payload}) + "\n")
    except Exception:
        pass


def _strip_json(text: str) -> str:
    """Claude sometimes wraps JSON in ```json ... ``` fences — strip them."""
    s = text.strip()
    if s.startswith("```"):
        first_nl = s.find("\n")
        if first_nl != -1:
            s = s[first_nl + 1 :]
        if s.endswith("```"):
            s = s[:-3]
    return s.strip()


def _call_claude(prompt: str, system: str = "", max_tokens: int = 1200) -> tuple[str, int, int]:
    """Raw call to Claude Messages API. Returns (text, tokens_in, tokens_out)."""
    if not settings.anthropic_api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is empty — set it in .env or switch LLM_MODE=mock")

    # Import lazily so mock-mode tests don't need anthropic installed at runtime
    from anthropic import Anthropic  # type: ignore[import-untyped]

    client = Anthropic(api_key=settings.anthropic_api_key)
    msg = client.messages.create(
        model=settings.claude_model,
        max_tokens=max_tokens,
        system=system or "You are a precise assistant. Always reply with JSON only that matches the requested schema.",
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(getattr(part, "text", "") for part in msg.content)
    tokens_in = getattr(msg.usage, "input_tokens", 0) or 0
    tokens_out = getattr(msg.usage, "output_tokens", 0) or 0
    return text, tokens_in, tokens_out


def call_structured(
    purpose: str,
    prompt: str,
    schema: dict[str, Any],
    system: str = "",
    fallback_prompt: str | None = None,
    max_tokens: int = 1500,
) -> LLMResult:
    """Structured-output call.

    Parameters
    ----------
    purpose : str
        Short tag like ``"ppe_narrative"``. Keys into the mock registry.
    prompt : str
        User prompt. In claude mode we append the schema and instruction to return JSON.
    schema : dict
        JSONSchema. Response is validated; violations trigger a single retry.
    system : str
        System-level instruction.
    fallback_prompt : str | None
        Alternate prompt used when first call fails validation.
    """
    start = time.perf_counter()

    # Mock mode — return registered response deterministically
    if settings.llm_mode == "mock":
        data = _MOCK_REGISTRY.get(purpose)
        if data is None:
            raise KeyError(f"Mock LLM has no registered response for purpose '{purpose}'")
        _log_call(purpose, {"mode": "mock", "response": data})
        runtime_ms = int((time.perf_counter() - start) * 1000)
        return LLMResult(data=data, runtime_ms=runtime_ms, mode="mock", confidence=0.95)

    # Claude mode
    schema_hint = json.dumps(schema, indent=2)
    full_prompt = (
        f"{prompt}\n\n"
        f"Respond with ONLY a JSON object that conforms to this schema — no prose, "
        f"no markdown fences:\n{schema_hint}"
    )

    raw, tokens_in, tokens_out = _call_claude(full_prompt, system=system, max_tokens=max_tokens)
    retried = False
    error = ""
    try:
        data = json.loads(_strip_json(raw))
        validate(instance=data, schema=schema)
    except (json.JSONDecodeError, ValidationError) as exc:
        # Retry with fallback prompt
        retried = True
        error = f"First attempt failed: {exc}"
        retry_prompt = fallback_prompt or full_prompt
        retry_prompt = (
            f"{retry_prompt}\n\nIMPORTANT: Previous attempt failed with error: {exc}\n"
            f"Return ONLY a JSON object matching the schema. No explanation."
        )
        raw2, tin2, tout2 = _call_claude(retry_prompt, system=system, max_tokens=max_tokens)
        tokens_in += tin2
        tokens_out += tout2
        try:
            data = json.loads(_strip_json(raw2))
            validate(instance=data, schema=schema)
            raw = raw2
            error = ""
        except Exception as exc2:
            error = f"Retry also failed: {exc2}"
            data = {}

    runtime_ms = int((time.perf_counter() - start) * 1000)
    result = LLMResult(
        data=data,
        runtime_ms=runtime_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        mode="claude",
        retried=retried,
        raw=raw,
        error=error,
        confidence=0.70 if retried else 0.92,
    )
    _log_call(purpose, {"mode": "claude", "tokens_in": tokens_in, "tokens_out": tokens_out, "retried": retried, "error": error})
    return result
