"""Tier-3 primitives — deterministic computational building blocks.

Each primitive reads from the fact store and returns a structured dict; domain
agents compose them. Primitives do NOT call the LLM except ``TextualPrimitive``.
"""

from __future__ import annotations

from typing import Any

from .. import fact_store as fs
from ..db import session_scope
from ..llm import call_structured
from .base import AgentContext, BaseAgent


# ---------------------------------------------------------------------------
#  MovementPrimitive — build a PPE / Intangibles / CWIP movement table.
# ---------------------------------------------------------------------------
class MovementPrimitive(BaseAgent):
    name = "MovementPrimitive"
    tier = 3

    def __init__(self, fact_type: str = "ppe_movement") -> None:
        self.fact_type = fact_type

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            rows = fs.ntb_query(s, ctx.entity_id, ctx.period_id, self.fact_type)
            classes: dict[str, dict[str, float]] = {}
            for r in rows:
                cls = r.dim_json.get("class", "?")
                line = r.dim_json.get("line", "?")
                classes.setdefault(cls, {})[line] = r.amount

        # Recompute derived totals + tie-ups
        totals: dict[str, float] = {}
        for _cls, lines in classes.items():
            # arithmetic check per class: opening + additions - disposals = closing
            lines["closing_gross_check"] = round(
                lines.get("opening_gross", 0) + lines.get("additions", 0) - lines.get("disposals", 0), 4
            )
            lines["closing_ad_check"] = round(
                lines.get("opening_ad", 0) + lines.get("depreciation_for_year", 0)
                - lines.get("withdrawn_on_disposals", 0), 4
            )
            for k, v in lines.items():
                totals[k] = round(totals.get(k, 0.0) + v, 4)

        return {
            "classes": classes,
            "totals": totals,
            "_confidence": 1.0,
        }


# ---------------------------------------------------------------------------
#  AgeingPrimitive — bucketed ageing table (Trade Receivables, Trade Payables, CWIP).
# ---------------------------------------------------------------------------
class AgeingPrimitive(BaseAgent):
    name = "AgeingPrimitive"
    tier = 3

    def __init__(self, fact_type: str = "tr_ageing") -> None:
        self.fact_type = fact_type

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            rows = fs.ntb_query(s, ctx.entity_id, ctx.period_id, self.fact_type)
            buckets: dict[str, dict[str, float]] = {}
            for r in rows:
                cat = r.dim_json.get("category", "?")
                bucket = r.dim_json.get("bucket", "?")
                buckets.setdefault(cat, {})[bucket] = r.amount

        # Row totals + column totals
        col_totals: dict[str, float] = {}
        row_totals: dict[str, float] = {}
        for cat, b in buckets.items():
            row_totals[cat] = round(sum(b.values()), 4)
            for k, v in b.items():
                col_totals[k] = round(col_totals.get(k, 0.0) + v, 4)
        grand_total = round(sum(row_totals.values()), 4)

        return {
            "buckets": buckets,
            "row_totals": row_totals,
            "col_totals": col_totals,
            "grand_total": grand_total,
            "_confidence": 1.0,
        }


# ---------------------------------------------------------------------------
#  MaturityPrimitive — bucket borrowings by maturity.
# ---------------------------------------------------------------------------
class MaturityPrimitive(BaseAgent):
    name = "MaturityPrimitive"
    tier = 3

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            rows = fs.ntb_query(s, ctx.entity_id, ctx.period_id, "borrowing")
            long_term = [
                {**r.dim_json, "carrying_value": r.amount}
                for r in rows
                if r.consol_code == "NL14BLZZZZ00"
            ]
            short_term = [
                {**r.dim_json, "carrying_value": r.amount}
                for r in rows
                if r.consol_code == "CL17BSZZZZ00"
            ]
        # Maturity profile — total by year bucket
        profile: dict[str, float] = {"within_1yr": 0.0, "1_to_3yr": 0.0, "3_to_5yr": 0.0, "over_5yr": 0.0}
        profile["within_1yr"] = round(sum(l["carrying_value"] for l in short_term), 4)
        # Long-term: if maturity_month contains 2026, next yr; 2027, 1-3; etc — POC heuristic
        for l in long_term:
            mat = str(l.get("maturity", "")).lower()
            if "2026" in mat or "2027" in mat or "2028" in mat:
                profile["1_to_3yr"] += l["carrying_value"]
            elif "2029" in mat:
                profile["3_to_5yr"] += l["carrying_value"]
            else:
                profile["over_5yr"] += l["carrying_value"]
        for k in profile:
            profile[k] = round(profile[k], 4)

        return {
            "long_term": long_term,
            "short_term": short_term,
            "long_term_total": round(sum(l["carrying_value"] for l in long_term), 4),
            "short_term_total": round(sum(l["carrying_value"] for l in short_term), 4),
            "maturity_profile": profile,
            "_confidence": 1.0,
        }


# ---------------------------------------------------------------------------
#  FVHierarchyPrimitive — group borrowings (or investments) by Level 1/2/3.
# ---------------------------------------------------------------------------
class FVHierarchyPrimitive(BaseAgent):
    name = "FVHierarchyPrimitive"
    tier = 3

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            rows = fs.ntb_query(s, ctx.entity_id, ctx.period_id, "borrowing")
        levels: dict[str, float] = {"level_1": 0.0, "level_2": 0.0, "level_3": 0.0}
        for r in rows:
            lvl = r.dim_json.get("fv_level", 2)
            levels[f"level_{lvl}"] = round(levels.get(f"level_{lvl}", 0.0) + r.amount, 4)
        return {"levels": levels, "_confidence": 1.0}


# ---------------------------------------------------------------------------
#  RatioPrimitive — compute a Sch III ratio from TB facts.
# ---------------------------------------------------------------------------
class RatioPrimitive(BaseAgent):
    name = "RatioPrimitive"
    tier = 3

    def __init__(self, metric: str, formula: str, resolver) -> None:
        self.metric = metric
        self.formula = formula
        self.resolver = resolver  # callable(s, ctx) → (value, inputs_dict)

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            value, inputs = self.resolver(s, ctx)
            fs.write_computed(s, ctx.entity_id, ctx.period_id, self.metric, value, self.formula, inputs)
        return {"metric": self.metric, "value": value, "inputs": inputs, "_confidence": 1.0}


# ---------------------------------------------------------------------------
#  ReconciliationPrimitive — assert LHS ≈ RHS, emit a pass/fail record.
# ---------------------------------------------------------------------------
class ReconciliationPrimitive(BaseAgent):
    name = "ReconciliationPrimitive"
    tier = 3

    def __init__(self, name: str, lhs: float, rhs: float, tolerance: float = 0.01) -> None:
        self.check_name = name
        self.lhs = lhs
        self.rhs = rhs
        self.tolerance = tolerance

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        diff = round(self.lhs - self.rhs, 4)
        status = "PASS" if abs(diff) <= self.tolerance else "FAIL"
        return {"check": self.check_name, "lhs": self.lhs, "rhs": self.rhs,
                "diff": diff, "status": status, "_confidence": 1.0}


# ---------------------------------------------------------------------------
#  TextualPrimitive — LLM-generated narrative. Schema-validated, logged.
# ---------------------------------------------------------------------------
class TextualPrimitive(BaseAgent):
    name = "TextualPrimitive"
    tier = 3

    def __init__(self, purpose: str, note_no: int, prompt_builder) -> None:
        self.purpose = purpose
        self.note_no = note_no
        self.prompt_builder = prompt_builder

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        prompt = self.prompt_builder(ctx)
        schema = {
            "type": "object",
            "required": ["title", "narrative"],
            "properties": {
                "title": {"type": "string"},
                "narrative": {"type": "string", "minLength": 50},
                "policy_note": {"type": "string"},
            },
            "additionalProperties": True,
        }
        result = call_structured(
            purpose=self.purpose,
            prompt=prompt,
            schema=schema,
            system="You are a senior chartered accountant drafting Ind AS note narratives. Be precise and audit-ready.",
            max_tokens=800,
        )
        data = result.data
        if not data:
            data = {"title": f"Note {self.note_no}", "narrative": "Narrative generation failed — see LLM error log."}

        with session_scope() as s:
            fs.write_textual(
                s, ctx.entity_id, ctx.period_id, self.note_no, "narrative",
                title=data.get("title", f"Note {self.note_no}"),
                content=data.get("narrative", ""),
                source=f"agent:{self.name}",
            )
        return {
            **data,
            "_llm_calls": 1,
            "_tokens_in": result.tokens_in,
            "_tokens_out": result.tokens_out,
            "_confidence": result.confidence,
        }


# ---------------------------------------------------------------------------
#  ConcentrationPrimitive — top-N / % share analysis (used for RPT or
#  customer concentration disclosures).
# ---------------------------------------------------------------------------
class ConcentrationPrimitive(BaseAgent):
    name = "ConcentrationPrimitive"
    tier = 3

    def __init__(self, fact_type: str = "rpt", top_n: int = 3) -> None:
        self.fact_type = fact_type
        self.top_n = top_n

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            rows = fs.ntb_query(s, ctx.entity_id, ctx.period_id, self.fact_type)
        total = sum(r.amount for r in rows) or 1.0
        items = sorted(
            [{"party": r.dim_json.get("party"), "nature": r.dim_json.get("nature"),
              "amount": r.amount, "share_pct": round(100 * r.amount / total, 2)} for r in rows],
            key=lambda x: x["amount"], reverse=True,
        )
        top = items[: self.top_n]
        return {"items": items, "top_n": top,
                "concentration_pct": round(sum(t["share_pct"] for t in top), 2),
                "_confidence": 1.0}
