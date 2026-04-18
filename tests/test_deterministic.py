"""Unit tests for deterministic components — no LLM involved."""

from __future__ import annotations

import math

from finalyzer import fact_store as fs
from finalyzer.agents.primitives import (
    AgeingPrimitive,
    FVHierarchyPrimitive,
    MaturityPrimitive,
    MovementPrimitive,
    ReconciliationPrimitive,
)
from finalyzer.db import session_scope
from finalyzer.pipeline import ctx_for


def test_taxonomy_loaded():
    from finalyzer.models import TaxonomyNode
    with session_scope() as s:
        n = s.query(TaxonomyNode).count()
    assert n >= 450, "Master Ind AS taxonomy should load at least 450 nodes"


def test_tb_seeded():
    from finalyzer.models import TBFact
    with session_scope() as s:
        n = s.query(TBFact).count()
    assert n >= 40, "TB should have at least 40 facts"


def test_movement_primitive_arithmetic():
    """Opening + additions − disposals = closing (per class and totals)."""
    from finalyzer.agents.base import run_agent
    ctx = ctx_for("TVS", "Mar25")
    res = run_agent(MovementPrimitive("ppe_movement"), ctx)
    totals = res["totals"]
    derived = round(totals["opening_gross"] + totals["additions"] - totals["disposals"], 4)
    assert math.isclose(derived, totals["closing_gross"], abs_tol=0.01), \
        f"Gross block arithmetic failed: {derived} vs {totals['closing_gross']}"
    derived_ad = round(totals["opening_ad"] + totals["depreciation_for_year"]
                       - totals["withdrawn_on_disposals"], 4)
    assert math.isclose(derived_ad, totals["closing_ad"], abs_tol=0.01)


def test_ageing_primitive_sums():
    from finalyzer.agents.base import run_agent
    ctx = ctx_for("TVS", "Mar25")
    res = run_agent(AgeingPrimitive("tr_ageing"), ctx)
    assert math.isclose(res["grand_total"], 1309.66, abs_tol=0.01)


def test_maturity_primitive_totals():
    from finalyzer.agents.base import run_agent
    ctx = ctx_for("TVS", "Mar25")
    res = run_agent(MaturityPrimitive(), ctx)
    assert math.isclose(res["long_term_total"], 834.51, abs_tol=0.01)
    assert math.isclose(res["short_term_total"], 900.43, abs_tol=0.01)


def test_fv_hierarchy_all_level_2():
    from finalyzer.agents.base import run_agent
    ctx = ctx_for("TVS", "Mar25")
    res = run_agent(FVHierarchyPrimitive(), ctx)
    assert res["levels"]["level_1"] == 0
    assert math.isclose(res["levels"]["level_2"], 834.51 + 900.43, abs_tol=0.01)
    assert res["levels"]["level_3"] == 0


def test_reconciliation_pass_and_fail():
    from finalyzer.agents.base import run_agent
    ctx = ctx_for("TVS", "Mar25")
    ok = run_agent(ReconciliationPrimitive("test-pass", 100.00, 100.005), ctx)
    assert ok["status"] == "PASS"
    bad = run_agent(ReconciliationPrimitive("test-fail", 100.00, 101.00), ctx)
    assert bad["status"] == "FAIL"


def test_tb_values_match_fs():
    """Spot-check several TB rows against the Standalone FS."""
    with session_scope() as s:
        ent = fs.get_entity(s, "TVS")
        per = fs.get_period(s, ent.id, "Mar25")
        assert math.isclose(fs.tb_value(s, ent.id, per.id, "CS11FAGZZZ00"), 520.41, abs_tol=0.01)
        assert math.isclose(fs.tb_value(s, ent.id, per.id, "CA07TRGZZZ00"), 1309.66, abs_tol=0.01)
        assert math.isclose(fs.tb_value(s, ent.id, per.id, "NL14BLZZZZ00"), -834.51, abs_tol=0.01)
        assert math.isclose(fs.tb_value(s, ent.id, per.id, "CP21RVZZZZZ00"), -36251.32, abs_tol=0.01)
