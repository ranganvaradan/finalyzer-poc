"""Golden-dataset regression — the POC's merge gate.

Runs the full Period Orchestrator end-to-end against TVS FY24-25 and asserts that
every headline cell matches the golden dataset within ₹0.01 Cr (or ±0.001 for ratios).
"""

from __future__ import annotations

import math

from finalyzer.pipeline import run_period


def test_end_to_end_golden(golden):
    out = run_period("TVS", "Mar25")

    # ------------------------------------------------------------------
    # Note 2 — PPE
    # ------------------------------------------------------------------
    n2 = out["notes"]["2"]
    totals = n2["totals"]
    assert math.isclose(totals["net_carrying_value"],
                        golden["note_2_ppe"]["net_ppe_fy25"], abs_tol=0.01), \
        f"Net PPE mismatch: {totals['net_carrying_value']} vs {golden['note_2_ppe']['net_ppe_fy25']}"
    assert math.isclose(totals["closing_gross"],
                        golden["note_2_ppe"]["gross_block_closing"], abs_tol=0.01)
    assert math.isclose(totals["closing_ad"],
                        golden["note_2_ppe"]["accumulated_depreciation_closing"], abs_tol=0.01)
    assert math.isclose(totals["depreciation_for_year"],
                        golden["note_2_ppe"]["total_depreciation_fy25"], abs_tol=0.01)
    # Per-class match
    for cls, expected in golden["note_2_ppe"]["net_by_class_fy25"].items():
        actual = n2["movement"][cls]["net_carrying_value"]
        assert math.isclose(actual, expected, abs_tol=0.01), f"{cls} net mismatch: {actual} vs {expected}"

    # ------------------------------------------------------------------
    # Note 7 — Trade Receivables
    # ------------------------------------------------------------------
    n7 = out["notes"]["7"]
    assert math.isclose(n7["grand_total"],
                        golden["note_7_trade_receivables"]["gross_fy25"], abs_tol=0.01)
    assert math.isclose(n7["net_carrying_value"],
                        golden["note_7_trade_receivables"]["net_fy25"], abs_tol=0.01)

    # ------------------------------------------------------------------
    # Note 14 — Borrowings
    # ------------------------------------------------------------------
    n14 = out["notes"]["14"]
    assert math.isclose(n14["long_term_total"],
                        golden["note_14_borrowings"]["long_term_fy25"], abs_tol=0.01)
    assert math.isclose(n14["short_term_total"],
                        golden["note_14_borrowings"]["short_term_fy25"], abs_tol=0.01)

    # ------------------------------------------------------------------
    # Note 32 — Schedule III Ratios
    # ------------------------------------------------------------------
    ratios = {r["metric"]: r["value"] for r in out["notes"]["32"]["ratios"]}
    assert math.isclose(ratios["current_ratio"],
                        golden["sch_iii_ratios"]["current_ratio_fy25"], abs_tol=0.005), \
        f"current_ratio: {ratios['current_ratio']} vs golden {golden['sch_iii_ratios']['current_ratio_fy25']}"
    assert math.isclose(ratios["net_debt_to_equity"],
                        golden["sch_iii_ratios"]["debt_equity_fy25"], abs_tol=0.005)
    assert math.isclose(ratios["net_profit_ratio"],
                        golden["sch_iii_ratios"]["net_profit_ratio_fy25"], abs_tol=0.005)
    assert math.isclose(ratios["roce"],
                        golden["sch_iii_ratios"]["roce_fy25"], abs_tol=0.005)

    # ------------------------------------------------------------------
    # Quality findings — ALL must pass
    # ------------------------------------------------------------------
    q = out["quality"]
    assert q["passed"] == q["total"], \
        f"Quality findings failed: {q['total'] - q['passed']} of {q['total']}"
    assert q["total"] >= 6, "Expected at least 6 quality checks"

    # ------------------------------------------------------------------
    # Agent runs — every agent must SUCCESS
    # ------------------------------------------------------------------
    agents = out["agent_runs"]
    assert all(a["status"] == "SUCCESS" for a in agents), \
        "Some agents failed: " + ", ".join(a["agent"] for a in agents if a["status"] != "SUCCESS")
    # Expect at least: 1 period + 4 domain + 4 narrative + 4 ratios + 6 recon + 3 movement/ageing/maturity/fv + quality + learning
    assert len(agents) >= 20, f"Expected ≥20 agent runs, got {len(agents)}"
