from __future__ import annotations

import json
from pathlib import Path
from typing import Any


LABEL_MAP = {
    "Revenue from Operations": ("is", "revenue"),
    "Cost of Materials Consumed": ("is", "cogs"),
    "Profit Before Tax": ("is", "pretax_income"),
    "Profit for the Year": ("is", "net_income"),
    "Total Tax Expense": ("is", "tax"),
    "Total Assets": ("bs", "total_assets"),
    "Total Equity": ("bs", "total_equity"),
    "Total Liabilities": ("bs", "total_liabilities"),
    "Net Cash from Operating Activities": ("cf", "cfo"),
    "Net Cash from Investing Activities": ("cf", "cfi"),
    "Net Cash from Financing Activities": ("cf", "cff"),
    "Net Increase/(Decrease) in Cash": ("cf", "net_change_in_cash"),
}


def validate_statements(facts: list[dict[str, Any]], period: str, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        from finvariant import Statements, check
    except ImportError:
        result = {"status": "dependency_missing", "message": "Install with pip install -e .[analysis]"}
        (output_dir / "invariants.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    tables = {"is": {}, "bs": {}, "cf": {}}
    for fact in facts:
        mapping = LABEL_MAP.get(str(fact.get("line_item") or ""))
        value = fact.get("value_1")
        if mapping and isinstance(value, (int, float)):
            tables[mapping[0]][mapping[1]] = float(value)
    statements = Statements(
        periods=[period],
        income_statement={period: tables["is"]},
        balance_sheet={period: tables["bs"]},
        cash_flow={period: tables["cf"]},
    )
    report = check(statements)
    result = {"status": "ok", **report.to_dict()}
    (output_dir / "invariants.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
