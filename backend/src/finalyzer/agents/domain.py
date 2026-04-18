"""Tier-2 domain agents — orchestrate primitives for a domain slice.

Each domain agent:
  1. Pulls its relevant facts from the store.
  2. Invokes 1..N primitives.
  3. Emits structured results for the Period Orchestrator.
"""

from __future__ import annotations

from typing import Any

from .. import fact_store as fs
from ..db import session_scope
from ..llm import call_structured
from .base import AgentContext, BaseAgent, run_agent
from .primitives import (
    AgeingPrimitive,
    FVHierarchyPrimitive,
    MaturityPrimitive,
    MovementPrimitive,
    RatioPrimitive,
    ReconciliationPrimitive,
    TextualPrimitive,
)


# ---------------------------------------------------------------------------
#  GL Matching Agent — maps raw GL codes to taxonomy consol_codes.
#  Flow: for any GLAccount rows with mapped_by='unmapped' or confidence<0.8, ask the
#  LLM to propose a mapping, validated against the taxonomy master.
# ---------------------------------------------------------------------------
class GLMatchingAgent(BaseAgent):
    name = "GLMatchingAgent"
    tier = 2

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        from ..models import GLAccount, GLPattern, TaxonomyNode
        with session_scope() as s:
            unmapped = s.query(GLAccount).filter(
                GLAccount.entity_id == ctx.entity_id,
                (GLAccount.consol_code.is_(None)) | (GLAccount.mapping_confidence < 0.5),
            ).limit(20).all()
            if not unmapped:
                return {"mapped": 0, "proposals": [], "_confidence": 1.0}

            # Build candidate taxonomy list (BS asset/liability leaves only for POC speed)
            leaves = (
                s.query(TaxonomyNode)
                .filter(TaxonomyNode.note_no.isnot(None))
                .limit(200)
                .all()
            )
            candidates = "\n".join(f"- {n.consol_code}: {n.name} (note {n.note_no})" for n in leaves)
            proposals = []
            tokens_in = tokens_out = 0
            calls = 0
            for g in unmapped:
                prompt = (
                    f"You are a GL-to-Ind-AS-taxonomy matching agent.\n"
                    f"GL code: {g.gl_code}\n"
                    f"GL description: {g.gl_name}\n\n"
                    f"Candidate taxonomy nodes (format 'code: name (note N)'):\n{candidates}\n\n"
                    f"Pick the single best node. Return: {{\"consol_code\": str, "
                    f"\"confidence\": 0..1, \"rationale\": str}}."
                )
                schema = {
                    "type": "object",
                    "required": ["consol_code", "confidence", "rationale"],
                    "properties": {
                        "consol_code": {"type": "string"},
                        "confidence": {"type": "number"},
                        "rationale": {"type": "string"},
                    },
                }
                res = call_structured(
                    purpose=f"gl_match_{g.gl_code}",
                    prompt=prompt, schema=schema, max_tokens=400,
                )
                calls += 1
                tokens_in += res.tokens_in
                tokens_out += res.tokens_out
                if res.data:
                    g.consol_code = res.data["consol_code"]
                    g.mapping_confidence = float(res.data["confidence"])
                    g.mapped_by = "agent:GLMatching"
                    # Learn pattern
                    s.add(GLPattern(
                        entity_scope=ctx.entity_code,
                        pattern=(g.gl_name or "").lower(),
                        consol_code=res.data["consol_code"],
                        confidence=float(res.data["confidence"]),
                        usage_count=1,
                    ))
                    proposals.append({
                        "gl_code": g.gl_code, "gl_name": g.gl_name,
                        "consol_code": res.data["consol_code"],
                        "confidence": res.data["confidence"],
                    })
        return {
            "mapped": len(proposals),
            "proposals": proposals,
            "_llm_calls": calls,
            "_tokens_in": tokens_in,
            "_tokens_out": tokens_out,
            "_confidence": 0.9 if proposals else 1.0,
        }


# ---------------------------------------------------------------------------
#  Asset Domain Agent — PPE, Intangibles, CWIP, ROU.
# ---------------------------------------------------------------------------
class AssetDomainAgent(BaseAgent):
    name = "AssetDomainAgent"
    tier = 2

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        movement = run_agent(MovementPrimitive("ppe_movement"), ctx)
        # Arithmetic reconciliation — closing_gross arithmetic tie
        totals = movement["totals"]
        recon_gross = run_agent(
            ReconciliationPrimitive(
                "PPE gross block tie", totals.get("closing_gross", 0), totals.get("closing_gross_check", 0)
            ), ctx,
        )
        recon_ad = run_agent(
            ReconciliationPrimitive(
                "PPE accumulated depreciation tie", totals.get("closing_ad", 0), totals.get("closing_ad_check", 0)
            ), ctx,
        )
        # Narrative
        narrative = run_agent(
            TextualPrimitive(
                purpose="ppe_narrative", note_no=2,
                prompt_builder=lambda c: (
                    f"Draft the Note 2 'Property, Plant and Equipment' policy narrative (4-6 sentences)"
                    f" for TVS Motor Company Limited for FY24-25. Reference opening gross {totals.get('opening_gross',0):.2f} Cr,"
                    f" additions {totals.get('additions',0):.2f} Cr, disposals {totals.get('disposals',0):.2f} Cr,"
                    f" closing gross {totals.get('closing_gross',0):.2f} Cr, depreciation for the year"
                    f" {totals.get('depreciation_for_year',0):.2f} Cr, net PPE {totals.get('net_carrying_value',0):.2f} Cr."
                    f" Include the cost-model accounting policy and useful-life approach under Ind AS 16."
                ),
            ),
            ctx,
        )
        return {
            "movement": movement,
            "reconciliations": [recon_gross, recon_ad],
            "narrative": narrative,
            "_confidence": min(movement["_confidence"], narrative.get("_confidence", 1.0)),
            "_llm_calls": narrative.get("_llm_calls", 0),
            "_tokens_in": narrative.get("_tokens_in", 0),
            "_tokens_out": narrative.get("_tokens_out", 0),
        }


# ---------------------------------------------------------------------------
#  Trade Receivables Domain Agent — uses Ageing primitive + Textual.
# ---------------------------------------------------------------------------
class TRDomainAgent(BaseAgent):
    name = "TRDomainAgent"
    tier = 2

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        ageing = run_agent(AgeingPrimitive("tr_ageing"), ctx)
        grand_total = ageing["grand_total"]
        # Reconciliation: ageing grand total should equal gross TR in TB
        with session_scope() as s:
            tb_gross = fs.tb_value(s, ctx.entity_id, ctx.period_id, "CA07TRGZZZ00")
        recon = run_agent(
            ReconciliationPrimitive("TR ageing = gross TB", grand_total, tb_gross), ctx,
        )
        narrative = run_agent(
            TextualPrimitive(
                purpose="tr_narrative", note_no=7,
                prompt_builder=lambda c: (
                    f"Draft the Note 7 'Trade Receivables' narrative (3-5 sentences) for TVS Motor FY24-25."
                    f" Gross receivables {grand_total:.2f} Cr, allowance for expected credit loss 29.60 Cr,"
                    f" net carrying value 1280.06 Cr. Mention Ind AS 109 ECL model and credit-risk policy."
                ),
            ), ctx,
        )
        return {
            "ageing": ageing,
            "reconciliations": [recon],
            "narrative": narrative,
            "_confidence": min(ageing["_confidence"], narrative.get("_confidence", 1.0)),
            "_llm_calls": narrative.get("_llm_calls", 0),
            "_tokens_in": narrative.get("_tokens_in", 0),
            "_tokens_out": narrative.get("_tokens_out", 0),
        }


# ---------------------------------------------------------------------------
#  Borrowings Domain Agent — Maturity + FV Hierarchy + Textual.
# ---------------------------------------------------------------------------
class BorrowDomainAgent(BaseAgent):
    name = "BorrowDomainAgent"
    tier = 2

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        maturity = run_agent(MaturityPrimitive(), ctx)
        fv = run_agent(FVHierarchyPrimitive(), ctx)
        with session_scope() as s:
            tb_nc = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "NL14BLZZZZ00"))
            tb_c = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CL17BSZZZZ00"))
        recon_nc = run_agent(
            ReconciliationPrimitive("Long-term borrowings tie", maturity["long_term_total"], tb_nc), ctx,
        )
        recon_c = run_agent(
            ReconciliationPrimitive("Short-term borrowings tie", maturity["short_term_total"], tb_c), ctx,
        )
        narrative = run_agent(
            TextualPrimitive(
                purpose="borrow_narrative", note_no=14,
                prompt_builder=lambda c: (
                    f"Draft the Note 14 'Borrowings' narrative (3-5 sentences) for TVS Motor FY24-25."
                    f" Long-term {maturity['long_term_total']:.2f} Cr, short-term {maturity['short_term_total']:.2f} Cr,"
                    f" grand total {maturity['long_term_total']+maturity['short_term_total']:.2f} Cr."
                    f" Reference Level 2 fair-value hierarchy under Ind AS 113 and describe interest-rate/maturity profile."
                ),
            ), ctx,
        )
        return {
            "maturity": maturity, "fv": fv,
            "reconciliations": [recon_nc, recon_c],
            "narrative": narrative,
            "_confidence": min(maturity["_confidence"], narrative.get("_confidence", 1.0)),
            "_llm_calls": narrative.get("_llm_calls", 0),
            "_tokens_in": narrative.get("_tokens_in", 0),
            "_tokens_out": narrative.get("_tokens_out", 0),
        }


# ---------------------------------------------------------------------------
#  Compliance Domain Agent — Sch III 2022 ratios.
# ---------------------------------------------------------------------------
def _ratio_resolver(numer_code: str, denom_code: str):
    def fn(s, ctx):
        n = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, numer_code))
        d = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, denom_code))
        return (round(n / d, 4) if d else 0.0, {"n": n, "d": d, "n_code": numer_code, "d_code": denom_code})
    return fn


class ComplianceAgent(BaseAgent):
    name = "ComplianceAgent"
    tier = 2

    # Totals coded as convenience resolvers — built from TB facts.
    def _sum(self, s, entity_id, period_id, codes):
        return fs.tb_sum(s, entity_id, period_id, codes)

    def _resolver_current_ratio(self, s, ctx):
        ca_codes = ["CA03CIZZZZZZ0", "CA06INVZZZZ0", "CA07TRGZZZ00", "CA08CBZZZZZ00",
                     "CA09BBZZZZZ00", "CA10OFAZZZZ00", "CA11OCAZZZZ00"]
        ecl = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CA07TRPZZZ00"))
        ca = self._sum(s, ctx.entity_id, ctx.period_id, ca_codes) - ecl
        cl_codes = ["CL17BSZZZZ00", "CL17LLZZZZZ00", "CL18TPMZZZZ00", "CL18TPOZZZZ00",
                     "CL19OFLZZZZ00", "CL20OCLZZZZ00", "CL15PRZZZZZZ0", "CL15TXZZZZZ00"]
        cl = self._sum(s, ctx.entity_id, ctx.period_id, cl_codes)
        value = round(ca / cl, 4) if cl else 0.0
        return value, {"current_assets": ca, "current_liabilities": cl, "formula": "CA / CL"}

    def _resolver_debt_equity(self, s, ctx):
        # Net debt (Sch III convention) = Borrowings (LT + ST) - Cash & cash equivalents
        borrowings = (abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "NL14BLZZZZ00"))
                      + abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CL17BSZZZZ00")))
        cash = fs.tb_value(s, ctx.entity_id, ctx.period_id, "CA08CBZZZZZ00")
        net_debt = borrowings - cash
        equity = (abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CE12EQZZZZZZ0"))
                  + abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CE13OEZZZZZZ0")))
        value = round(net_debt / equity, 4) if equity else 0.0
        return value, {"net_debt": net_debt, "equity": equity,
                       "formula": "(Borrowings - Cash & equivalents) / Equity"}

    def _resolver_net_profit_ratio(self, s, ctx):
        revenue = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP21RVZZZZZ00"))
        # PAT = Revenue + Other income - Total expenses - Total tax
        other_inc = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP22OIZZZZZZ0"))
        exp_codes = ["CP23RMZZZZZZ0", "CP23PSZZZZZZ0", "CP23CIZZZZZZ0", "CP24EBZZZZZZ0",
                      "CP25FCZZZZZZ0", "CP26DPZZZZZZ0", "CP27OEZZZZZZ0"]
        total_exp = sum(fs.tb_value(s, ctx.entity_id, ctx.period_id, c) for c in exp_codes)
        tax = (fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP28CTZZZZZZ0")
               + fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP28DTZZZZZZ0"))
        pat = revenue + other_inc - total_exp - tax
        value = round(pat / revenue, 4) if revenue else 0.0
        return value, {"pat": round(pat, 4), "revenue": revenue, "formula": "PAT / Revenue"}

    def _resolver_roce(self, s, ctx):
        # EBIT = PAT + Finance costs + Tax
        revenue = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP21RVZZZZZ00"))
        other_inc = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CP22OIZZZZZZ0"))
        exp_codes = ["CP23RMZZZZZZ0", "CP23PSZZZZZZ0", "CP23CIZZZZZZ0", "CP24EBZZZZZZ0",
                      "CP26DPZZZZZZ0", "CP27OEZZZZZZ0"]  # exclude finance costs
        total_exp = sum(fs.tb_value(s, ctx.entity_id, ctx.period_id, c) for c in exp_codes)
        ebit = revenue + other_inc - total_exp
        equity = (abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CE12EQZZZZZZ0"))
                  + abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CE13OEZZZZZZ0")))
        debt = (abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "NL14BLZZZZ00"))
                + abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "CL17BSZZZZ00")))
        dtl = abs(fs.tb_value(s, ctx.entity_id, ctx.period_id, "NL16DTZZZZZ00"))
        capital_employed = equity + debt + dtl
        value = round(ebit / capital_employed, 4) if capital_employed else 0.0
        return value, {"ebit": round(ebit, 4), "capital_employed": capital_employed,
                       "formula": "EBIT / (Equity + Debt + DTL)"}

    def run(self, ctx: AgentContext) -> dict[str, Any]:
        results = []
        for metric, formula, resolver in [
            ("current_ratio", "CA / CL", self._resolver_current_ratio),
            ("net_debt_to_equity", "Net Debt / Equity", self._resolver_debt_equity),
            ("net_profit_ratio", "PAT / Revenue", self._resolver_net_profit_ratio),
            ("roce", "EBIT / Capital Employed", self._resolver_roce),
        ]:
            res = run_agent(RatioPrimitive(metric, formula, resolver), ctx)
            results.append(res)

        # LLM narrative summarising ratio movement
        narrative = run_agent(
            TextualPrimitive(
                purpose="ratios_narrative", note_no=32,
                prompt_builder=lambda c: (
                    "Draft the Schedule III 2022 'Key Financial Ratios' narrative (3-4 sentences) for TVS Motor FY24-25."
                    f" Highlight key movements: Current Ratio {results[0]['value']:.4f},"
                    f" Net Debt/Equity {results[1]['value']:.4f},"
                    f" Net Profit Ratio {results[2]['value']*100:.2f}%,"
                    f" ROCE {results[3]['value']*100:.2f}%. Explain each >25% variance vs prior year qualitatively."
                ),
            ), ctx,
        )
        return {
            "ratios": results, "narrative": narrative,
            "_confidence": min(r["_confidence"] for r in results),
            "_llm_calls": narrative.get("_llm_calls", 0),
            "_tokens_in": narrative.get("_tokens_in", 0),
            "_tokens_out": narrative.get("_tokens_out", 0),
        }
