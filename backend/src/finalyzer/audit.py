"""Audit-lite ledger — one row per state change."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .db import session_scope
from .models import AuditEvent


def audit(actor: str, entity_id: int | None, period_id: int | None,
          action: str, target: str, payload: dict,
          session: Session | None = None) -> None:
    """Log an audit event. Pass an existing session to avoid nested transactions."""
    event = AuditEvent(
        actor=actor,
        entity_id=entity_id,
        period_id=period_id,
        action=action,
        target=target,
        payload_json=payload or {},
    )
    if session is not None:
        session.add(event)
        return
    with session_scope() as s:
        s.add(event)
