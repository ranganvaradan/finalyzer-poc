"""Registered LLM mock responses — used when LLM_MODE=mock."""

from __future__ import annotations

from .llm import register_mock


def register_all_mocks() -> None:
    register_mock("ppe_narrative", {
        "title": "Note 2 — Property, Plant and Equipment",
        "narrative": (
            "Property, plant and equipment are stated at cost less accumulated depreciation and impairment "
            "losses, consistent with Ind AS 16. During FY24-25, the Company added assets of ₹1,195.86 Cr, "
            "disposed ₹496.71 Cr, and recognised depreciation of ₹551.02 Cr. The closing net carrying value "
            "of ₹3,880.22 Cr reflects continued investment in plant and machinery and vehicles, with a "
            "straight-line depreciation policy applied over useful lives prescribed under Schedule II."
        ),
        "policy_note": "Assets are depreciated on a straight-line basis over estimated useful lives.",
    })
    register_mock("tr_narrative", {
        "title": "Note 7 — Trade Receivables",
        "narrative": (
            "Trade receivables are measured at amortised cost, net of expected credit losses estimated "
            "under the simplified approach of Ind AS 109. The gross carrying value as at 31-Mar-2025 was "
            "₹1,309.66 Cr against which an ECL allowance of ₹29.60 Cr has been recognised, yielding a net "
            "balance of ₹1,280.06 Cr. Credit-impaired disputed balances (₹29.60 Cr) are fully provided."
        ),
    })
    register_mock("borrow_narrative", {
        "title": "Note 14 — Borrowings",
        "narrative": (
            "Borrowings are measured at amortised cost using the effective-interest method. As at "
            "31-Mar-2025, long-term borrowings were ₹834.51 Cr and short-term borrowings ₹900.43 Cr, "
            "totalling ₹1,734.94 Cr. The weighted-average cost of funds was 7.2%, with all instruments "
            "classified as Level 2 in the fair-value hierarchy (Ind AS 113)."
        ),
    })
    register_mock("ratios_narrative", {
        "title": "Note 32 — Key Financial Ratios (Schedule III 2022)",
        "narrative": (
            "Operational efficiency improved during FY24-25: Net Profit Ratio rose from 6.56% to 7.48% on "
            "a 14% revenue increase, while Return on Capital Employed held broadly steady at 31.56%. The "
            "Debt Service Coverage Ratio more than doubled to 5.36x, reflecting lower principal repayment "
            "and higher EBITDA. Net Debt/Equity ticked up marginally to 0.145x."
        ),
    })
    # GL match mock — registered per-GL dynamically at call time
