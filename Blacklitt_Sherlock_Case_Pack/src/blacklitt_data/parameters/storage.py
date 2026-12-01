from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def write_database(
    path: Path, *, definitions: list[dict[str, Any]], evidence: list[dict[str, Any]],
    observations: list[dict[str, Any]], review_queue: list[dict[str, Any]],
    time_rows: list[dict[str, Any]], peer_rows: list[dict[str, Any]],
    norm_rows: list[dict[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS parameter_definitions (
                parameter_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                definition_version TEXT NOT NULL, definition_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS evidence_chunks (
                chunk_id TEXT PRIMARY KEY, symbol TEXT, period TEXT, document_type TEXT,
                source_file TEXT, page INTEGER, section TEXT, text TEXT, record_json TEXT NOT NULL
            );
            DROP TABLE IF EXISTS financial_facts;
            CREATE TABLE IF NOT EXISTS observations (
                card_id TEXT PRIMARY KEY, symbol TEXT, period TEXT, scope TEXT, parameter_id TEXT,
                status TEXT, normalized_code TEXT, reported_value REAL, normalized_value REAL,
                confidence REAL, requires_review INTEGER, record_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS review_queue (
                queue_id TEXT PRIMARY KEY, card_id TEXT, status TEXT, record_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS comparisons (
                comparison_type TEXT, symbol TEXT, parameter_id TEXT, period TEXT, record_json TEXT NOT NULL
            );
            """
        )
        connection.executemany(
            "INSERT OR REPLACE INTO parameter_definitions VALUES (?, ?, ?, ?, ?)",
            [(d["parameter_id"], d["name"], d["category"], d["version"]["definition_version"], _json(d)) for d in definitions],
        )
        connection.executemany(
            "INSERT OR REPLACE INTO evidence_chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(r["chunk_id"], r["symbol"], r["period"], r["document_type"], r["source_file"], r["page"], r["section"], r["text"], _json(r)) for r in evidence],
        )
        connection.executemany(
            "INSERT OR REPLACE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                r["card_id"], r["company"]["symbol"], r["period"]["financial_year"], r["period"]["scope"],
                r["parameter"]["id"], r["status"], r["value"].get("normalized_code"),
                r["value"].get("reported_value"), r["value"].get("normalized_value"),
                r["quality"]["confidence"], int(r["quality"]["requires_review"]), _json(r),
            ) for r in observations],
        )
        connection.executemany(
            "INSERT OR REPLACE INTO review_queue VALUES (?, ?, ?, ?)",
            [(r["queue_id"], r["card_id"], r["status"], _json(r)) for r in review_queue],
        )
        comparison_rows = []
        for kind, rows in (("time", time_rows), ("peer", peer_rows), ("norm", norm_rows)):
            comparison_rows.extend(
                (kind, row.get("symbol"), row.get("parameter_id"), row.get("period") or row.get("newer_period"), _json(row))
                for row in rows
            )
        connection.executemany("INSERT INTO comparisons VALUES (?, ?, ?, ?, ?)", comparison_rows)
        connection.commit()
    finally:
        connection.close()


def _source_folder(source_file: str) -> str:
    parts = {part.lower() for part in Path(source_file).parts}
    for source in ("nse", "bse", "calibration"):
        if source in parts:
            return source
    return "unknown_source"


def write_financial_workbooks(
    document_store: Path, financial_facts: list[dict[str, Any]],
) -> list[Path]:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    statement_sheets = [
        ("standalone", "balance_sheet", "Standalone BS"),
        ("standalone", "profit_and_loss", "Standalone P&L"),
        ("standalone", "cash_flow", "Standalone CF"),
        ("consolidated", "balance_sheet", "Consolidated BS"),
        ("consolidated", "profit_and_loss", "Consolidated P&L"),
        ("consolidated", "cash_flow", "Consolidated CF"),
    ]
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for fact in financial_facts:
        key = (fact["symbol"], fact["period"], _source_folder(fact["source_file"]))
        grouped.setdefault(key, []).append(fact)

    written: list[Path] = []
    for (symbol, period, source), facts in sorted(grouped.items()):
        available = {(fact["scope"], fact["statement"]) for fact in facts}
        required = {(scope, statement) for scope, statement, _sheet in statement_sheets}
        if source == "calibration":
            required = {("consolidated", statement) for statement in ("balance_sheet", "profit_and_loss", "cash_flow")}
        missing = required - available
        if missing:
            # The fictional calibration packs contain comparative figures from the
            # preceding financial year in some annual reports.  Those comparative
            # extracts are not a complete primary statement set, so do not create
            # a misleading partial workbook or block the observation-card run.
            if source == "calibration":
                continue
            labels = ", ".join(f"{scope} {statement}" for scope, statement in sorted(missing))
            raise ValueError(
                f"Incomplete primary statements for {symbol} {period} ({source}): {labels}"
            )
        workbook = Workbook()
        workbook.remove(workbook.active)
        for scope, statement, sheet_name in statement_sheets:
            if (scope, statement) not in available:
                continue
            sheet = workbook.create_sheet(sheet_name)
            sheet.append(["Line Item", "Value"])
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
            for fact in facts:
                if fact["scope"] != scope or fact["statement"] != statement:
                    continue
                value = fact["reported_value"] if fact["reported_value"] is not None else "-"
                sheet.append([fact["line_item"], value])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            sheet.column_dimensions["A"].width = 45
            sheet.column_dimensions["B"].width = 18
            for cell in sheet["B"][1:]:
                cell.number_format = '#,##0.00;[Red](#,##0.00);-'

        path = (
            document_store / "companies" / symbol / period / "financial_statements" / source
            / f"{symbol}_{period}_financial_statements.xlsx"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
        written.append(path)
    return written


def write_company_metadata(
    document_store: Path, financial_facts: list[dict[str, Any]], financial_rules: dict[str, Any],
) -> list[Path]:
    """Write a compact, auditable statement-processing profile per company."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for fact in financial_facts:
        grouped.setdefault(fact["symbol"], []).append(fact)
    written: list[Path] = []
    presentation = financial_rules["sector_analysis_presentation"]
    for symbol, facts in sorted(grouped.items()):
        company = facts[0]
        periods: dict[str, dict[str, Any]] = {}
        for fact in facts:
            period = periods.setdefault(fact["period"], {
                "reported_units": set(), "currencies": set(), "scopes": set(),
                "scope_assumed_consolidated": False, "normalization_statuses": set(),
            })
            period["reported_units"].add(fact["reported_unit"])
            period["currencies"].add(fact["currency"])
            period["scopes"].add(fact["scope"])
            period["scope_assumed_consolidated"] |= bool(fact["scope_assumed"] and fact["scope"] == "consolidated")
            period["normalization_statuses"].add(fact["normalization_status"])
        metadata = {
            "schema_version": "1.0",
            "company": {key: company[key] for key in ("symbol", "company_name", "isin", "sector", "subsector")},
            "sector_analysis_presentation": {
                "currency": presentation["currency"], "unit": presentation["unit"],
                "inr_per_unit": presentation["inr_per_unit"],
            },
            "scope_default_when_unlabelled": financial_rules["scope_resolution"]["default_when_unlabelled"],
            "periods": [
                {
                    "financial_year": period,
                    "reported_units": sorted(values["reported_units"]),
                    "currencies": sorted(values["currencies"]),
                    "scopes": sorted(values["scopes"]),
                    "scope_assumed_consolidated": values["scope_assumed_consolidated"],
                    "normalization_statuses": sorted(values["normalization_statuses"]),
                }
                for period, values in sorted(periods.items())
            ],
        }
        path = document_store / "companies" / symbol / "company_metadata.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        written.append(path)
    return written
