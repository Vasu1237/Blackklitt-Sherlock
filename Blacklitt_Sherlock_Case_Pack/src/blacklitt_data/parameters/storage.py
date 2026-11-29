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
    financial_facts: list[dict[str, Any]], observations: list[dict[str, Any]],
    review_queue: list[dict[str, Any]], time_rows: list[dict[str, Any]],
    peer_rows: list[dict[str, Any]], norm_rows: list[dict[str, Any]],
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
            CREATE TABLE IF NOT EXISTS financial_facts (
                fact_id TEXT PRIMARY KEY, symbol TEXT, period TEXT, scope TEXT, statement TEXT,
                line_item TEXT, reported_value REAL, reported_unit TEXT, normalized_value_inr REAL,
                source_page INTEGER, record_json TEXT NOT NULL
            );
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
            "INSERT OR REPLACE INTO financial_facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(r["fact_id"], r["symbol"], r["period"], r["scope"], r["statement"], r["line_item"], r["reported_value"], r["reported_unit"], r["normalized_value_inr"], r["source_page"], _json(r)) for r in financial_facts],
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


def _flatten_observation(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "card_id": card["card_id"], "symbol": card["company"]["symbol"],
        "company_name": card["company"]["name"], "sector": card["company"]["sector"],
        "subsector": card["company"]["subsector"], "period": card["period"]["financial_year"],
        "scope": card["period"]["scope"], "parameter_id": card["parameter"]["id"],
        "parameter_name": card["parameter"]["name"], "status": card["status"],
        "normalized_code": card["value"].get("normalized_code"), "raw_value": card["value"].get("raw_value"),
        "reported_value": card["value"].get("reported_value"), "normalized_value": card["value"].get("normalized_value"),
        "unit": card["value"].get("unit"), "currency": card["value"].get("currency"),
        "confidence": card["quality"]["confidence"], "requires_review": card["quality"]["requires_review"],
        "review_reasons": "; ".join(card["quality"].get("review_reasons", [])),
        "source_pages": "; ".join(str(e["page"]) for e in card["evidence"]),
        "source_files": "; ".join(e["source_file"] for e in card["evidence"]),
    }


def _flatten_definition(definition: dict[str, Any]) -> dict[str, Any]:
    return {
        "parameter_id": definition["parameter_id"], "name": definition["name"],
        "description": definition["description"], "category": definition["category"],
        "sectors": "; ".join(definition["applicability"]["sectors"]),
        "subsectors": "; ".join(definition["applicability"]["subsectors"]),
        "data_type": definition["value_spec"]["data_type"],
        "allowed_values": "; ".join(item["code"] for item in definition["value_spec"].get("allowed_values", [])),
        "source_strategy": definition["source_spec"]["strategy"],
        "financial_line_item": definition["source_spec"].get("financial_line_item"),
        "search_terms": "; ".join(definition["source_spec"].get("search_terms", [])),
        "time_series": definition["comparison_spec"]["time_series"],
        "peer": definition["comparison_spec"]["peer"], "norm": definition["comparison_spec"]["norm"],
        "definition_version": definition["version"]["definition_version"],
        "status": definition["version"]["status"],
    }


def write_workbook(
    path: Path, *, definitions: list[dict[str, Any]], financial_facts: list[dict[str, Any]],
    observations: list[dict[str, Any]], review_queue: list[dict[str, Any]],
    time_rows: list[dict[str, Any]], peer_rows: list[dict[str, Any]], norm_rows: list[dict[str, Any]],
) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    workbook.remove(workbook.active)

    def add_sheet(name: str, rows: list[dict[str, Any]]) -> None:
        sheet = workbook.create_sheet(name)
        if not rows:
            sheet.append(["No records"])
            return
        headers = list(rows[0].keys())
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
        for row in rows:
            sheet.append([_json(row.get(header)) if isinstance(row.get(header), (dict, list)) else row.get(header) for header in headers])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, header in enumerate(headers, start=1):
            sample = [str(header)] + [str(row.get(header, "")) for row in rows[:100]]
            sheet.column_dimensions[get_column_letter(index)].width = min(max(len(value) for value in sample) + 2, 45)

    financial_columns = [
        "fact_id", "symbol", "company_name", "sector", "subsector", "period", "scope",
        "statement", "line_item", "reported_value", "reported_unit", "currency",
        "scale_multiplier", "normalized_value_inr", "value_origin", "source_page", "source_file",
    ]
    add_sheet("Financial_Data", [{key: row.get(key) for key in financial_columns} for row in financial_facts])
    add_sheet("Observation_Cards", [_flatten_observation(card) for card in observations])
    add_sheet("Parameter_Definitions", [_flatten_definition(definition) for definition in definitions])
    add_sheet("Review_Queue", review_queue)
    add_sheet("Time_Comparison", time_rows)
    add_sheet("Peer_Comparison", peer_rows)
    add_sheet("Norm_Comparison", norm_rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
