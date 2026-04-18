"""SQLAlchemy ORM models — the fact store, taxonomy, knowledge stores, and audit log."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ---------- Entities, Periods, GL Master ----------

class Entity(Base):
    __tablename__ = "entity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)  # e.g. "TVS"
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    scale: Mapped[str] = mapped_column(String(20), default="crore")  # crore|lakh|thousand|unit
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Period(Base):
    __tablename__ = "period"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))  # e.g. "Mar25", "Mar24"
    year: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")  # OPEN|RUNNING|COMPLETED
    __table_args__ = (UniqueConstraint("entity_id", "code", name="uq_period_entity_code"),)


class GLAccount(Base):
    __tablename__ = "gl_account"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    gl_code: Mapped[str] = mapped_column(String(50), index=True)
    gl_name: Mapped[str] = mapped_column(String(255))
    consol_code: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    mapping_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    mapped_by: Mapped[str] = mapped_column(String(50), default="unmapped")  # agent|user|pattern
    __table_args__ = (UniqueConstraint("entity_id", "gl_code", name="uq_gl_entity_code"),)


# ---------- Taxonomy (Ind AS master) ----------

class TaxonomyNode(Base):
    __tablename__ = "taxonomy_node"
    consol_code: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    statement: Mapped[str] = mapped_column(String(20))  # BS|PL|CF|Notes
    note_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[str] = mapped_column(String(50))  # Asset|Liability|Revenue|Expense|Equity
    subcategory: Mapped[str | None] = mapped_column(String(100), nullable=True)
    parent_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sign: Mapped[int] = mapped_column(Integer, default=1)  # +1 asset/expense, -1 liab/revenue
    is_contra: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------- Fact Store (TB, NTB, Computed, Textual) ----------

class TBFact(Base):
    """Trial-Balance-derived fact: consolidated balance per taxonomy node per period."""
    __tablename__ = "tb_fact"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    consol_code: Mapped[str] = mapped_column(String(50), index=True)
    amount: Mapped[float] = mapped_column(Float)
    scale: Mapped[str] = mapped_column(String(20), default="crore")
    source_gls: Mapped[list] = mapped_column(JSON, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    __table_args__ = (
        UniqueConstraint("entity_id", "period_id", "consol_code", name="uq_tb_fact"),
    )


class NTBFact(Base):
    """Non-TB fact (movement schedules, ageing buckets, maturity, FV levels, etc.)."""
    __tablename__ = "ntb_fact"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    fact_type: Mapped[str] = mapped_column(String(50), index=True)  # movement|ageing|maturity|fv|rpt
    consol_code: Mapped[str] = mapped_column(String(50), index=True)
    dim_json: Mapped[dict] = mapped_column(JSON, default=dict)  # e.g. {"bucket":"0-6m","class":"Buildings"}
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(100), default="upload")
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ComputedFact(Base):
    """Derived numbers (ratios, subtotals, reconciliation lines)."""
    __tablename__ = "computed_fact"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    metric: Mapped[str] = mapped_column(String(100), index=True)  # e.g. "debt_equity_ratio"
    value: Mapped[float] = mapped_column(Float)
    formula: Mapped[str] = mapped_column(String(500), default="")
    inputs_json: Mapped[dict] = mapped_column(JSON, default=dict)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TextualFact(Base):
    """Narrative / qualitative disclosures."""
    __tablename__ = "textual_fact"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    note_no: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(50))  # narrative|policy|footnote
    title: Mapped[str] = mapped_column(String(200), default="")
    content: Mapped[str] = mapped_column(String(8000))
    source: Mapped[str] = mapped_column(String(100), default="agent")
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------- Knowledge stores ----------

class GLPattern(Base):
    """Learned GL → consol mapping patterns."""
    __tablename__ = "gl_pattern"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_scope: Mapped[str] = mapped_column(String(50))  # "global" or entity_code
    pattern: Mapped[str] = mapped_column(String(500))  # keyword / regex / exact
    consol_code: Mapped[str] = mapped_column(String(50))
    confidence: Mapped[float] = mapped_column(Float, default=0.9)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DisclosurePattern(Base):
    """Learned disclosure shape for a given note type."""
    __tablename__ = "disclosure_pattern"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_scope: Mapped[str] = mapped_column(String(50))
    note_no: Mapped[int] = mapped_column(Integer)
    shape_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NarrativeTemplate(Base):
    """Template library used by Textual primitive for consistent wording."""
    __tablename__ = "narrative_template"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    note_no: Mapped[int] = mapped_column(Integer, index=True)
    template_key: Mapped[str] = mapped_column(String(100))
    template: Mapped[str] = mapped_column(String(4000))


# ---------- Agent runs + audit-lite ----------

class AgentRun(Base):
    """Per-agent invocation log with inputs, outputs, runtime, tokens, confidence."""
    __tablename__ = "agent_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    agent_name: Mapped[str] = mapped_column(String(100), index=True)
    tier: Mapped[int] = mapped_column(Integer)  # 1|2|3
    status: Mapped[str] = mapped_column(String(20))  # SUCCESS|FAILURE|RETRIED
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    runtime_ms: Mapped[int] = mapped_column(Integer, default=0)
    input_summary: Mapped[str] = mapped_column(String(2000), default="")
    output_summary: Mapped[str] = mapped_column(String(2000), default="")
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    error: Mapped[str] = mapped_column(String(2000), default="")


class AuditEvent(Base):
    """Audit-lite ledger — who/what/when on any state change."""
    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    actor: Mapped[str] = mapped_column(String(100))  # "agent:Asset" | "user:admin"
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(100))  # "TB_LOAD" | "NTB_UPLOAD" | "RUN_START"
    target: Mapped[str] = mapped_column(String(200))
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)


class QualityFinding(Base):
    """Quality-Orchestrator checks per run."""
    __tablename__ = "quality_finding"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("period.id"), index=True)
    check_name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10))  # PASS|FAIL|WARN
    detail: Mapped[str] = mapped_column(String(1000), default="")
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
