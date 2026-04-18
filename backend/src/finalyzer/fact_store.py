"""Fact-store CRUD helpers — the single source of truth for all agents."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .audit import audit
from .models import ComputedFact, Entity, NTBFact, Period, TaxonomyNode, TBFact, TextualFact


def get_entity(s: Session, code: str) -> Entity:
    return s.query(Entity).filter_by(code=code).one()


def get_period(s: Session, entity_id: int, period_code: str) -> Period:
    return s.query(Period).filter_by(entity_id=entity_id, code=period_code).one()


def tb_sum(s: Session, entity_id: int, period_id: int, consol_codes: list[str]) -> float:
    if not consol_codes:
        return 0.0
    rows = (
        s.query(TBFact)
        .filter(TBFact.entity_id == entity_id, TBFact.period_id == period_id, TBFact.consol_code.in_(consol_codes))
        .all()
    )
    return round(sum(abs(r.amount) for r in rows), 4)


def tb_value(s: Session, entity_id: int, period_id: int, consol_code: str) -> float:
    row = (
        s.query(TBFact)
        .filter_by(entity_id=entity_id, period_id=period_id, consol_code=consol_code)
        .first()
    )
    return row.amount if row else 0.0


def ntb_query(s: Session, entity_id: int, period_id: int, fact_type: str,
              consol_code: str | None = None) -> list[NTBFact]:
    q = s.query(NTBFact).filter_by(entity_id=entity_id, period_id=period_id, fact_type=fact_type)
    if consol_code:
        q = q.filter_by(consol_code=consol_code)
    return q.all()


def write_computed(s: Session, entity_id: int, period_id: int, metric: str, value: float,
                   formula: str = "", inputs: dict | None = None) -> None:
    s.add(ComputedFact(
        entity_id=entity_id, period_id=period_id, metric=metric, value=value,
        formula=formula, inputs_json=inputs or {},
    ))
    audit("agent:compute", entity_id, period_id, "COMPUTED_FACT_WRITE", metric, {"value": value}, session=s)


def write_textual(s: Session, entity_id: int, period_id: int, note_no: int, kind: str,
                  title: str, content: str, source: str = "agent") -> None:
    s.add(TextualFact(
        entity_id=entity_id, period_id=period_id, note_no=note_no, kind=kind,
        title=title, content=content, source=source,
    ))
    audit(source, entity_id, period_id, "TEXTUAL_FACT_WRITE", f"Note{note_no}:{title}", {}, session=s)


def get_taxonomy_node(s: Session, consol_code: str) -> TaxonomyNode | None:
    return s.query(TaxonomyNode).filter_by(consol_code=consol_code).first()


def nodes_for_note(s: Session, note_no: int) -> list[TaxonomyNode]:
    return s.query(TaxonomyNode).filter_by(note_no=note_no).all()
