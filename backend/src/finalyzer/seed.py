"""Seed loader — reads data/ CSV+YAML files into the fact store.

Invoked via ``finalyzer-lite seed`` or programmatically at the start of each test.
"""

from __future__ import annotations

import csv

import yaml

from .audit import audit
from .config import PROJECT_ROOT
from .db import session_scope
from .models import (
    Entity,
    GLAccount,
    NTBFact,
    Period,
    TaxonomyNode,
    TBFact,
)

DATA_DIR = PROJECT_ROOT / "data"


def _infer_note_no(grouping_label: str, l3: str, l4: str) -> int | None:
    """Heuristic: derive Ind AS note number from the taxonomy hierarchy labels."""
    txt = " ".join([grouping_label or "", l3 or "", l4 or ""]).lower()
    if "property, plant" in txt or "gross block" in txt or "right-of-use" in txt or "intangible" in txt or "capital work" in txt:
        return 2
    if "trade receivable" in txt:
        return 7
    if "trade payable" in txt:
        return 18
    if "borrowing" in txt and "non current" in txt:
        return 14
    if "borrowing" in txt and "current" in txt:
        return 17
    if "inventor" in txt:
        return 6
    if "investment" in txt:
        return 3
    if "provision" in txt:
        return 15
    if "deferred tax" in txt:
        return 16
    if "revenue from operation" in txt or "revenue" in txt:
        return 21
    if "other income" in txt:
        return 22
    if "cost of material" in txt or "purchase" in txt:
        return 23
    if "employee" in txt and "benefit" in txt:
        return 24
    if "finance cost" in txt:
        return 25
    if "depreciation" in txt:
        return 26
    if "other expense" in txt:
        return 27
    return None


def _infer_statement(l1: str) -> str:
    l1 = (l1 or "").lower()
    if "balance" in l1:
        return "BS"
    if "profit" in l1 or "p&l" in l1 or "pl" in l1:
        return "PL"
    return "Other"


def _sign_from_nature(nature: str, is_contra: bool) -> int:
    """+1 for assets/expenses, -1 for liabilities/equity/revenue; flip for contra."""
    base = 1 if (nature or "").lower().strip() in ("asset", "expense") else -1
    return -base if is_contra else base


def load_taxonomy() -> int:
    path = DATA_DIR / "taxonomy.csv"
    n = 0
    with session_scope() as s, path.open() as f:
        reader = csv.DictReader(f)
        for row in reader:
            consol = (row.get("consol_code") or "").strip()
            if not consol:
                continue
            label = (row.get("grouping_label") or row.get("trim_label") or "").strip()
            is_contra = "accumulated depreciation" in label.lower() or label.lower().startswith("ad,")
            node = TaxonomyNode(
                consol_code=consol,
                name=(row.get("trim_label") or label).strip(),
                statement=_infer_statement(row.get("l1", "")),
                note_no=_infer_note_no(label, row.get("l3", ""), row.get("l4", "")),
                category=(row.get("account_nature") or "").strip() or "Other",
                subcategory=(row.get("l4") or row.get("l5") or "").strip() or None,
                parent_code=(row.get("parent") or "").strip() or None,
                sign=_sign_from_nature(row.get("account_nature", ""), is_contra),
                is_contra=int(is_contra),
                extra={"level": row.get("level", "")},
            )
            s.merge(node)
            n += 1
    return n


def load_entity_and_period(entity_code: str, entity_name: str, period_code: str, period_year: int) -> tuple[int, int]:
    """Upsert entity + period, return their IDs."""
    with session_scope() as s:
        ent = s.query(Entity).filter_by(code=entity_code).first()
        if not ent:
            ent = Entity(code=entity_code, name=entity_name, currency="INR", scale="crore")
            s.add(ent)
            s.flush()
        per = s.query(Period).filter_by(entity_id=ent.id, code=period_code).first()
        if not per:
            per = Period(entity_id=ent.id, code=period_code, year=period_year, status="OPEN")
            s.add(per)
            s.flush()
        audit("system", ent.id, per.id, "ENTITY_PERIOD_SEED", f"{entity_code}:{period_code}", {}, session=s)
        return ent.id, per.id


def load_gl_master(entity_code: str, csv_name: str = "tvs_gl_master.csv") -> int:
    path = DATA_DIR / csv_name
    n = 0
    with session_scope() as s:
        ent = s.query(Entity).filter_by(code=entity_code).one()
        with path.open() as f:
            reader = csv.DictReader(f)
            for row in reader:
                gl_code = (row.get("gl_code") or "").strip()
                if not gl_code:
                    continue
                existing = s.query(GLAccount).filter_by(entity_id=ent.id, gl_code=gl_code).first()
                consol = (row.get("consol_code") or "").strip() or None
                if existing:
                    existing.gl_name = row.get("gl_description", existing.gl_name) or existing.gl_name
                    if consol:
                        existing.consol_code = consol
                        existing.mapping_confidence = 1.0
                        existing.mapped_by = "seed"
                else:
                    s.add(
                        GLAccount(
                            entity_id=ent.id,
                            gl_code=gl_code,
                            gl_name=row.get("gl_description", "") or "",
                            consol_code=consol,
                            mapping_confidence=1.0 if consol else 0.0,
                            mapped_by="seed" if consol else "unmapped",
                        )
                    )
                n += 1
    return n


def load_tb(entity_code: str, period_code: str, csv_name: str = "tvs_tb_mar25.csv") -> int:
    path = DATA_DIR / csv_name
    n = 0
    with session_scope() as s:
        ent = s.query(Entity).filter_by(code=entity_code).one()
        per = s.query(Period).filter_by(entity_id=ent.id, code=period_code).one()
        with path.open() as f:
            reader = csv.DictReader(filter(lambda ln: not ln.lstrip().startswith("#"), f))
            for row in reader:
                consol = (row.get("consol_code") or "").strip()
                if not consol:
                    continue
                amount = float(row.get("amount", 0) or 0)
                existing = s.query(TBFact).filter_by(
                    entity_id=ent.id, period_id=per.id, consol_code=consol
                ).first()
                if existing:
                    existing.amount = amount
                else:
                    s.add(
                        TBFact(
                            entity_id=ent.id,
                            period_id=per.id,
                            consol_code=consol,
                            amount=amount,
                            scale=row.get("scale", "crore") or "crore",
                            source_gls=[],
                        )
                    )
                n += 1
        audit("system", ent.id, per.id, "TB_LOAD", csv_name, {"rows": n}, session=s)
    return n


def load_ntb(entity_code: str, period_code: str, yaml_name: str = "tvs_ntb_mar25.yaml") -> int:
    path = DATA_DIR / yaml_name
    data = yaml.safe_load(path.read_text())
    n = 0
    with session_scope() as s:
        ent = s.query(Entity).filter_by(code=entity_code).one()
        per = s.query(Period).filter_by(entity_id=ent.id, code=period_code).one()

        # Idempotent: clear existing NTB facts for this entity/period before re-inserting.
        s.query(NTBFact).filter_by(entity_id=ent.id, period_id=per.id).delete()

        # PPE movement
        for ac in data.get("ppe_movement", {}).get("asset_classes", []):
            consol = ac["consol_gross"]
            for k in ("opening_gross", "additions", "disposals", "closing_gross",
                     "opening_ad", "depreciation_for_year", "withdrawn_on_disposals",
                     "closing_ad", "net_carrying_value"):
                s.add(NTBFact(
                    entity_id=ent.id, period_id=per.id, fact_type="ppe_movement",
                    consol_code=consol, dim_json={"class": ac["class"], "line": k},
                    amount=float(ac[k]), source="ntb_yaml",
                ))
                n += 1

        # TR ageing
        for b in data.get("tr_ageing", {}).get("buckets", []):
            for bucket_name in ("less_than_6m", "six_to_12m", "one_to_2yr", "two_to_3yr", "more_than_3yr"):
                s.add(NTBFact(
                    entity_id=ent.id, period_id=per.id, fact_type="tr_ageing",
                    consol_code="CA07TRGZZZ00",
                    dim_json={"category": b["category"], "bucket": bucket_name},
                    amount=float(b[bucket_name]), source="ntb_yaml",
                ))
                n += 1

        # Borrowings maturity
        for loan in data.get("borrowings", {}).get("loans", []):
            s.add(NTBFact(
                entity_id=ent.id, period_id=per.id, fact_type="borrowing",
                consol_code="NL14BLZZZZ00" if loan["type"] == "long_term" else "CL17BSZZZZ00",
                dim_json={
                    "description": loan["description"],
                    "security": loan["security"],
                    "maturity": loan["maturity_month"],
                    "frequency": loan["frequency"],
                    "remaining_instalments": loan["remaining_instalments"],
                    "fv_level": loan["level"],
                },
                amount=float(loan["carrying_value"]), source="ntb_yaml",
            ))
            n += 1

        # RPT
        for txn in data.get("related_parties", {}).get("transactions", []):
            s.add(NTBFact(
                entity_id=ent.id, period_id=per.id, fact_type="rpt",
                consol_code="NOTE36",
                dim_json={"party": txn["party"], "nature": txn["nature"]},
                amount=float(txn["amount"]), source="ntb_yaml",
            ))
            n += 1
        audit("system", ent.id, per.id, "NTB_LOAD", yaml_name, {"rows": n}, session=s)
    return n


def seed_all(entity_code: str = "TVS", entity_name: str = "TVS Motor Company Limited",
             period_code: str = "Mar25", period_year: int = 2025) -> dict[str, int]:
    """End-to-end seeding used by CLI + tests."""
    taxonomy_rows = load_taxonomy()
    load_entity_and_period(entity_code, entity_name, period_code, period_year)
    gl_rows = load_gl_master(entity_code)
    tb_rows = load_tb(entity_code, period_code)
    ntb_rows = load_ntb(entity_code, period_code)
    return {"taxonomy": taxonomy_rows, "gl": gl_rows, "tb": tb_rows, "ntb": ntb_rows}
