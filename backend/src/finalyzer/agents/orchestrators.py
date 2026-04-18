"""Tier-1 orchestrators: Onboarding, Period, Quality, Learning."""

from __future__ import annotations

from typing import Any

from .. import fact_store as fs
from ..db import session_scope
from ..models import (
    AgentRun,
    ComputedFact,
    DisclosurePattern,
    GLAccount,
    NarrativeTemplate,
    QualityFinding,
    TextualFact,
)
from .base import AgentContext, BaseAgent, run_agent
from .domain import (
    AssetDomainAgent,
    BorrowDomainAgent,
    ComplianceAgent,
    GLMatchingAgent,
    TRDomainAgent,
)


# ---------------------------------------------------------------------------
#  Onboarding Orchestrator — for a new entity, ingest GL master, auto-COA map,
#  propose new taxonomy nodes for unknowns. In POC, GLs are pre-seeded but we
#  still invoke GL Matching for any with confidence<0.8.
# ---------------------------------------------------------------------------
class OnboardingOrchestrator(BaseAgent):
    name = "OnboardingOrchestrator"
    tier = 1

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            total_gls = s.query(GLAccount).filter_by(entity_id=ctx.entity_id).count()
            unmapped = s.query(GLAccount).filter(
                GLAccount.entity_id == ctx.entity_id,
                (GLAccount.consol_code.is_(None)) | (GLAccount.mapping_confidence < 0.5),
            ).count()
        gl_match = run_agent(GLMatchingAgent(), ctx)
        return {
            "total_gls": total_gls,
            "unmapped_before": unmapped,
            "gl_matching": gl_match,
            "coa_coverage_pct": round(100 * (total_gls - max(0, unmapped - gl_match.get("mapped", 0))) / max(1, total_gls), 2),
            "_confidence": gl_match.get("_confidence", 1.0),
        }


# ---------------------------------------------------------------------------
#  Period Orchestrator — fan out to domain agents, assemble, then invoke
#  Quality Orchestrator.
# ---------------------------------------------------------------------------
class PeriodOrchestrator(BaseAgent):
    name = "PeriodOrchestrator"
    tier = 1

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        # Idempotency: clear derived rows for this entity/period so repeat runs
        # don't accumulate stale QualityFindings, AgentRuns, TextualFacts, or
        # ComputedFacts in downstream outputs.
        with session_scope() as s:
            for model in (QualityFinding, AgentRun, TextualFact, ComputedFact):
                s.query(model).filter_by(
                    entity_id=ctx.entity_id, period_id=ctx.period_id
                ).delete()

        asset = run_agent(AssetDomainAgent(), ctx)
        tr = run_agent(TRDomainAgent(), ctx)
        borrow = run_agent(BorrowDomainAgent(), ctx)
        compliance = run_agent(ComplianceAgent(), ctx)

        ctx.shared["asset"] = asset
        ctx.shared["tr"] = tr
        ctx.shared["borrow"] = borrow
        ctx.shared["compliance"] = compliance

        quality = run_agent(QualityOrchestrator(), ctx)
        learning = run_agent(LearningOrchestrator(), ctx)

        return {
            "asset": asset, "tr": tr, "borrow": borrow, "compliance": compliance,
            "quality": quality, "learning": learning,
            "_llm_calls": sum(v.get("_llm_calls", 0) for v in [asset, tr, borrow, compliance]),
            "_tokens_in": sum(v.get("_tokens_in", 0) for v in [asset, tr, borrow, compliance]),
            "_tokens_out": sum(v.get("_tokens_out", 0) for v in [asset, tr, borrow, compliance]),
            "_confidence": min(v.get("_confidence", 1.0) for v in [asset, tr, borrow, compliance, quality]),
        }


# ---------------------------------------------------------------------------
#  Quality Orchestrator — arithmetic tie-ups, sanity checks, variance flags.
# ---------------------------------------------------------------------------
class QualityOrchestrator(BaseAgent):
    name = "QualityOrchestrator"
    tier = 1

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        findings: list[dict] = []
        # Roll up reconciliations from each domain
        for domain in ("asset", "tr", "borrow"):
            dom = ctx.shared.get(domain, {})
            for recon in dom.get("reconciliations", []):
                findings.append(recon)

        # Balance sheet tie: TA = TE + TL (using TB facts sum)
        with session_scope() as s:
            asset_codes = ["CS11FAGZZZ00","CS11FBGZZZ00","CS11FBAZZZ00","CS11FJGZZZ00","CS11FJAZZZ00",
                           "CS11FGGZZZ00","CS11FGAZZZ00","CS11FKGZZZ00","CS11FKAZZZ00","CS11FIGZZZ00",
                           "CS11FIAZZZ00","CS11RBGZZZ00","CS11RBAZZZ00","CS11CAGZZZ00","CS11IBGZZZ00",
                           "CS11IBAZZZ00","CS11ICGZZZ00","CS11ICAZZZ00","CS11CDGZZZ00",
                           "CA03NCIZZZZZ0","CA05OFAZZZZ00","CA05ONCAZZZZ0",
                           "CA06INVZZZZ0","CA03CIZZZZZZ0","CA07TRGZZZ00","CA07TRPZZZ00",
                           "CA08CBZZZZZ00","CA09BBZZZZZ00","CA10OFAZZZZ00","CA11OCAZZZZ00"]
            liability_equity_codes = ["CE12EQZZZZZZ0","CE13OEZZZZZZ0","NL14BLZZZZ00","NL14LLZZZZZ00",
                                       "NL15PRZZZZZZ0","NL16DTZZZZZ00","NL16ONLZZZZ00",
                                       "CL17BSZZZZ00","CL17LLZZZZZ00","CL18TPMZZZZ00","CL18TPOZZZZ00",
                                       "CL19OFLZZZZ00","CL20OCLZZZZ00","CL15PRZZZZZZ0","CL15TXZZZZZ00"]
            ta = sum(fs.tb_value(s, ctx.entity_id, ctx.period_id, c) for c in asset_codes)
            tel = -sum(fs.tb_value(s, ctx.entity_id, ctx.period_id, c) for c in liability_equity_codes)
            bs_tie = {"check": "BS tie: TA = TE + TL", "lhs": round(ta, 4), "rhs": round(tel, 4),
                      "diff": round(ta - tel, 4), "status": "PASS" if abs(ta - tel) <= 0.5 else "FAIL"}
            findings.append(bs_tie)
            for f in findings:
                s.add(QualityFinding(
                    entity_id=ctx.entity_id, period_id=ctx.period_id,
                    check_name=f["check"], status=f["status"],
                    detail=f"lhs={f['lhs']} rhs={f['rhs']} diff={f['diff']}", value=f.get("diff", 0),
                ))
        passed = sum(1 for f in findings if f["status"] == "PASS")
        return {"findings": findings, "passed": passed, "total": len(findings),
                "_confidence": 1.0 if passed == len(findings) else 0.5}


# ---------------------------------------------------------------------------
#  Learning Orchestrator — capture patterns from the run into knowledge stores.
# ---------------------------------------------------------------------------
class LearningOrchestrator(BaseAgent):
    name = "LearningOrchestrator"
    tier = 1

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        with session_scope() as s:
            # Disclosure patterns per note
            for note_no, shape_key in [(2, "ppe_movement"), (7, "tr_ageing"),
                                        (14, "borrowings_maturity"), (32, "sch_iii_ratios")]:
                s.merge(DisclosurePattern(
                    id=note_no * 10 + 1,
                    entity_scope=ctx.entity_code,
                    note_no=note_no,
                    shape_json={"shape": shape_key},
                ))
            # Narrative templates (idempotent via merge on template_key)
            for note_no, tmpl_key, tmpl in [
                (2, "ppe_policy", "Property plant and equipment is stated at cost less accumulated depreciation and impairment losses..."),
                (7, "tr_policy", "Trade receivables are initially measured at transaction price and subsequently at amortised cost, net of ECL as per Ind AS 109."),
                (14, "borrow_policy", "Borrowings are measured at amortised cost using the effective interest method."),
            ]:
                existing = s.query(NarrativeTemplate).filter_by(template_key=tmpl_key).first()
                if existing:
                    existing.note_no = note_no
                    existing.template = tmpl
                else:
                    s.add(NarrativeTemplate(note_no=note_no, template_key=tmpl_key, template=tmpl))
        return {"patterns_saved": 4, "templates_saved": 3, "_confidence": 1.0}
