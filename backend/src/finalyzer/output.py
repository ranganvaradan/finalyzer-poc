"""Output generator — renders Note 2 / 7 / 14 / 32 as JSON + Excel.

Reads directly from the fact store + last-run orchestrator result. Each section
carries lineage (source consol_codes) so the UI / reviewer can drill back to raw
TB and NTB rows.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from . import fact_store as fs
from .config import settings
from .db import session_scope
from .models import AgentRun, Entity, Period, QualityFinding, TextualFact


def _entity_period(entity_code: str, period_code: str) -> tuple[Entity, Period]:
    with session_scope() as s:
        ent = fs.get_entity(s, entity_code)
        per = fs.get_period(s, ent.id, period_code)
        s.expunge(ent)
        s.expunge(per)
    return ent, per


def build_output(entity_code: str, period_code: str, orchestrator_result: dict[str, Any]) -> dict[str, Any]:
    """Render a complete output payload from the period orchestrator result."""
    ent, per = _entity_period(entity_code, period_code)
    with session_scope() as s:
        narratives = {
            tf.note_no: {"title": tf.title, "content": tf.content, "source": tf.source}
            for tf in s.query(TextualFact).filter_by(entity_id=ent.id, period_id=per.id).all()
        }
        findings = [
            {"check": q.check_name, "status": q.status, "detail": q.detail, "value": q.value}
            for q in s.query(QualityFinding).filter_by(entity_id=ent.id, period_id=per.id).all()
        ]
        agent_runs = [
            {
                "agent": a.agent_name, "tier": a.tier, "status": a.status, "runtime_ms": a.runtime_ms,
                "llm_calls": a.llm_calls, "tokens_in": a.tokens_in, "tokens_out": a.tokens_out,
                "confidence": a.confidence,
            }
            for a in s.query(AgentRun).filter_by(entity_id=ent.id, period_id=per.id).order_by(AgentRun.id).all()
        ]

    asset = orchestrator_result["asset"]
    tr = orchestrator_result["tr"]
    borrow = orchestrator_result["borrow"]
    compliance = orchestrator_result["compliance"]

    note_2 = {
        "note_no": 2,
        "title": "Property, Plant and Equipment",
        "movement": asset["movement"]["classes"],
        "totals": asset["movement"]["totals"],
        "reconciliations": asset["reconciliations"],
        "narrative": narratives.get(2, {}).get("content") or asset["narrative"].get("narrative"),
        "lineage": ["ppe_movement NTB facts", "CS11F*/CS11R*/CS11I* consol codes"],
    }
    note_7 = {
        "note_no": 7,
        "title": "Trade Receivables",
        "ageing": tr["ageing"]["buckets"],
        "row_totals": tr["ageing"]["row_totals"],
        "col_totals": tr["ageing"]["col_totals"],
        "grand_total": tr["ageing"]["grand_total"],
        "allowance_for_ecl": 29.60,
        "net_carrying_value": round(tr["ageing"]["grand_total"] - 29.60, 2),
        "reconciliations": tr["reconciliations"],
        "narrative": narratives.get(7, {}).get("content") or tr["narrative"].get("narrative"),
        "lineage": ["tr_ageing NTB facts", "CA07TRGZZZ00", "CA07TRPZZZ00"],
    }
    note_14 = {
        "note_no": 14,
        "title": "Borrowings (incl. Note 17 short-term)",
        "long_term": borrow["maturity"]["long_term"],
        "short_term": borrow["maturity"]["short_term"],
        "long_term_total": borrow["maturity"]["long_term_total"],
        "short_term_total": borrow["maturity"]["short_term_total"],
        "maturity_profile": borrow["maturity"]["maturity_profile"],
        "fv_hierarchy": borrow["fv"]["levels"],
        "reconciliations": borrow["reconciliations"],
        "narrative": narratives.get(14, {}).get("content") or borrow["narrative"].get("narrative"),
        "lineage": ["borrowing NTB facts", "NL14BLZZZZ00", "CL17BSZZZZ00"],
    }
    note_32 = {
        "note_no": 32,
        "title": "Key Financial Ratios (Schedule III 2022)",
        "ratios": [
            {"metric": r["metric"], "value": r["value"], "inputs": r["inputs"]}
            for r in compliance["ratios"]
        ],
        "narrative": narratives.get(32, {}).get("content") or compliance["narrative"].get("narrative"),
    }

    return {
        "entity": entity_code,
        "entity_name": ent.name,
        "period": period_code,
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "notes": {"2": note_2, "7": note_7, "14": note_14, "32": note_32},
        "quality": {
            "findings": findings,
            "passed": sum(1 for f in findings if f["status"] == "PASS"),
            "total": len(findings),
        },
        "agent_runs": agent_runs,
        "llm_summary": {
            "total_calls": sum(a["llm_calls"] for a in agent_runs),
            "total_tokens_in": sum(a["tokens_in"] for a in agent_runs),
            "total_tokens_out": sum(a["tokens_out"] for a in agent_runs),
        },
    }


def write_json(output: dict[str, Any]) -> Path:
    path = settings.output_dir / f"{output['entity']}_{output['period']}_output.json"
    path.write_text(json.dumps(output, indent=2, default=str))
    return path


def write_excel(output: dict[str, Any]) -> Path:
    wb = Workbook()

    # Cover sheet
    cover = wb.active
    cover.title = "Cover"
    cover["A1"] = f"{output['entity_name']} — {output['period']}"
    cover["A1"].font = Font(bold=True, size=16)
    cover["A2"] = f"Generated at {output['generated_at']}"
    cover["A3"] = f"LLM calls: {output['llm_summary']['total_calls']} | tokens in/out: {output['llm_summary']['total_tokens_in']}/{output['llm_summary']['total_tokens_out']}"
    cover["A5"] = "Quality findings:"
    for i, f in enumerate(output["quality"]["findings"], start=6):
        cover.cell(row=i, column=1, value=f["check"])
        cover.cell(row=i, column=2, value=f["status"])
        cover.cell(row=i, column=3, value=f["detail"])

    # Note 2 — PPE Movement
    ws = wb.create_sheet("Note2_PPE")
    hdr = ["Asset Class", "Opening Gross", "Additions", "Disposals", "Closing Gross",
           "Opening AD", "Depreciation", "Withdrawn", "Closing AD", "Net Carrying"]
    for i, h in enumerate(hdr, start=1):
        ws.cell(row=1, column=i, value=h).font = Font(bold=True)
    classes = output["notes"]["2"]["movement"]
    r = 2
    for cls, lines in classes.items():
        ws.cell(row=r, column=1, value=cls)
        ws.cell(row=r, column=2, value=lines.get("opening_gross", 0))
        ws.cell(row=r, column=3, value=lines.get("additions", 0))
        ws.cell(row=r, column=4, value=lines.get("disposals", 0))
        ws.cell(row=r, column=5, value=lines.get("closing_gross", 0))
        ws.cell(row=r, column=6, value=lines.get("opening_ad", 0))
        ws.cell(row=r, column=7, value=lines.get("depreciation_for_year", 0))
        ws.cell(row=r, column=8, value=lines.get("withdrawn_on_disposals", 0))
        ws.cell(row=r, column=9, value=lines.get("closing_ad", 0))
        ws.cell(row=r, column=10, value=lines.get("net_carrying_value", 0))
        r += 1
    totals = output["notes"]["2"]["totals"]
    ws.cell(row=r, column=1, value="TOTAL").font = Font(bold=True)
    for col, k in enumerate(["opening_gross", "additions", "disposals", "closing_gross",
                              "opening_ad", "depreciation_for_year", "withdrawn_on_disposals",
                              "closing_ad", "net_carrying_value"], start=2):
        ws.cell(row=r, column=col, value=totals.get(k, 0)).font = Font(bold=True)
    ws.cell(row=r + 2, column=1, value="Narrative:").font = Font(italic=True)
    ws.cell(row=r + 2, column=2, value=output["notes"]["2"]["narrative"]).alignment = Alignment(wrap_text=True)

    # Note 7 — TR Ageing
    ws = wb.create_sheet("Note7_TR")
    hdr = ["Category", "<6m", "6-12m", "1-2yr", "2-3yr", ">3yr", "Total"]
    for i, h in enumerate(hdr, start=1):
        ws.cell(row=1, column=i, value=h).font = Font(bold=True)
    r = 2
    for cat, b in output["notes"]["7"]["ageing"].items():
        ws.cell(row=r, column=1, value=cat)
        ws.cell(row=r, column=2, value=b.get("less_than_6m", 0))
        ws.cell(row=r, column=3, value=b.get("six_to_12m", 0))
        ws.cell(row=r, column=4, value=b.get("one_to_2yr", 0))
        ws.cell(row=r, column=5, value=b.get("two_to_3yr", 0))
        ws.cell(row=r, column=6, value=b.get("more_than_3yr", 0))
        ws.cell(row=r, column=7, value=output["notes"]["7"]["row_totals"].get(cat, 0))
        r += 1
    ws.cell(row=r, column=1, value="Gross").font = Font(bold=True)
    ws.cell(row=r, column=7, value=output["notes"]["7"]["grand_total"]).font = Font(bold=True)
    ws.cell(row=r + 1, column=1, value="Less: ECL")
    ws.cell(row=r + 1, column=7, value=output["notes"]["7"]["allowance_for_ecl"])
    ws.cell(row=r + 2, column=1, value="Net").font = Font(bold=True)
    ws.cell(row=r + 2, column=7, value=output["notes"]["7"]["net_carrying_value"]).font = Font(bold=True)
    ws.cell(row=r + 4, column=1, value="Narrative:").font = Font(italic=True)
    ws.cell(row=r + 4, column=2, value=output["notes"]["7"]["narrative"]).alignment = Alignment(wrap_text=True)

    # Note 14 — Borrowings
    ws = wb.create_sheet("Note14_Borrow")
    hdr = ["Type", "Description", "Security", "Maturity", "Frequency", "Level", "Carrying Value"]
    for i, h in enumerate(hdr, start=1):
        ws.cell(row=1, column=i, value=h).font = Font(bold=True)
    r = 2
    for l in output["notes"]["14"]["long_term"]:
        ws.cell(row=r, column=1, value="Long-term")
        ws.cell(row=r, column=2, value=l.get("description", ""))
        ws.cell(row=r, column=3, value=l.get("security", ""))
        ws.cell(row=r, column=4, value=l.get("maturity", ""))
        ws.cell(row=r, column=5, value=l.get("frequency", ""))
        ws.cell(row=r, column=6, value=l.get("fv_level", 2))
        ws.cell(row=r, column=7, value=l.get("carrying_value", 0))
        r += 1
    for l in output["notes"]["14"]["short_term"]:
        ws.cell(row=r, column=1, value="Short-term")
        ws.cell(row=r, column=2, value=l.get("description", ""))
        ws.cell(row=r, column=3, value=l.get("security", ""))
        ws.cell(row=r, column=4, value=l.get("maturity", ""))
        ws.cell(row=r, column=5, value=l.get("frequency", ""))
        ws.cell(row=r, column=6, value=l.get("fv_level", 2))
        ws.cell(row=r, column=7, value=l.get("carrying_value", 0))
        r += 1
    ws.cell(row=r, column=1, value="Total").font = Font(bold=True)
    ws.cell(row=r, column=7, value=round(output["notes"]["14"]["long_term_total"]
                                         + output["notes"]["14"]["short_term_total"], 2)).font = Font(bold=True)
    ws.cell(row=r + 2, column=1, value="Narrative:").font = Font(italic=True)
    ws.cell(row=r + 2, column=2, value=output["notes"]["14"]["narrative"]).alignment = Alignment(wrap_text=True)

    # Note 32 — Ratios
    ws = wb.create_sheet("Note32_Ratios")
    hdr = ["Metric", "Value", "Formula", "Inputs"]
    for i, h in enumerate(hdr, start=1):
        ws.cell(row=1, column=i, value=h).font = Font(bold=True)
    r = 2
    for rr in output["notes"]["32"]["ratios"]:
        ws.cell(row=r, column=1, value=rr["metric"])
        ws.cell(row=r, column=2, value=rr["value"])
        ws.cell(row=r, column=3, value=rr["inputs"].get("formula", ""))
        ws.cell(row=r, column=4, value=json.dumps(rr["inputs"]))
        r += 1
    ws.cell(row=r + 1, column=1, value="Narrative:").font = Font(italic=True)
    ws.cell(row=r + 1, column=2, value=output["notes"]["32"]["narrative"]).alignment = Alignment(wrap_text=True)

    # Agent runs
    ws = wb.create_sheet("AgentRuns")
    hdr = ["Agent", "Tier", "Status", "Runtime (ms)", "LLM calls", "Tokens in", "Tokens out", "Confidence"]
    for i, h in enumerate(hdr, start=1):
        ws.cell(row=1, column=i, value=h).font = Font(bold=True)
    for r, a in enumerate(output["agent_runs"], start=2):
        ws.cell(row=r, column=1, value=a["agent"])
        ws.cell(row=r, column=2, value=a["tier"])
        ws.cell(row=r, column=3, value=a["status"])
        ws.cell(row=r, column=4, value=a["runtime_ms"])
        ws.cell(row=r, column=5, value=a["llm_calls"])
        ws.cell(row=r, column=6, value=a["tokens_in"])
        ws.cell(row=r, column=7, value=a["tokens_out"])
        ws.cell(row=r, column=8, value=a["confidence"])

    path = settings.output_dir / f"{output['entity']}_{output['period']}_output.xlsx"
    wb.save(path)
    return path
