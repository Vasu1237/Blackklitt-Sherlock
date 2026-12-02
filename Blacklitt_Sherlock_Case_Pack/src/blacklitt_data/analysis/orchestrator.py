from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from ..classification import parse_document_types
from .comparison import compare_paragraphs, paragraphs
from .document import extract_document
from .evaluation import evaluate
from .red_flags import detect_red_flags
from .statements import extract_statements
from .validation import validate_statements


def _run_dir(store: Path, run_id: str) -> Path:
    if run_id.lower() == "latest":
        run_id = (store / "runs" / "LATEST").read_text(encoding="utf-8").strip()
    return store / "runs" / run_id


def _annual_reports(manifest: Path, symbol: str | None) -> list[dict[str, Any]]:
    entries = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    entries = [
        e for e in entries
        if e.get("document_type") == "annual_report"
        and e.get("status") == "downloaded"
        and str(e.get("reporting_period", "")).startswith("FY")
    ]
    if symbol:
        entries = [e for e in entries if str(e.get("symbol", "")).upper() == symbol.upper()]
    selected: dict[tuple[str, str, str], dict[str, Any]] = {}
    for entry in sorted(entries, key=lambda e: (0 if e.get("source") == "nse" else 1)):
        key = (entry["symbol"], entry["reporting_period"], entry["sha256"])
        selected.setdefault(key, entry)
    by_period: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in selected.values():
        by_period.setdefault((entry["symbol"], entry["reporting_period"]), entry)
    return sorted(by_period.values(), key=lambda e: (e["symbol"], e["reporting_period"]))


def _ingestion_scope(source_run: Path) -> tuple[str, ...] | None:
    """Document scope recorded by a restricted collection run, if any."""
    summary = source_run / "summary.json"
    if not summary.exists():
        return None
    return parse_document_types(json.loads(summary.read_text(encoding="utf-8")).get("document_types"))


def _select_documents(manifest: Path, symbol: str | None, document_types: Iterable[str]) -> list[dict[str, Any]]:
    """One entry per unique downloaded file for non-annual-report categories (NSE copy preferred)."""
    wanted = set(document_types)
    entries = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    entries = [e for e in entries if e.get("status") == "downloaded" and e.get("document_type") in wanted]
    if symbol:
        entries = [e for e in entries if str(e.get("symbol", "")).upper() == symbol.upper()]
    chosen: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in sorted(entries, key=lambda e: (0 if e.get("source") == "nse" else 1)):
        chosen.setdefault((entry["symbol"], entry["sha256"]), entry)
    return sorted(
        chosen.values(),
        key=lambda e: (e["symbol"], e["document_type"], str(e.get("published_at") or ""), e["sha256"]),
    )


def analyze_ingestion_run(
    ingestion_store: Path = Path("document_store"), output_store: Path = Path("analysis_store"),
    run_id: str = "latest", symbol: str | None = None, use_docling: bool = True,
    progress: Callable[[str], None] = print, document_types: Iterable[str] | str | None = None,
) -> dict[str, Any]:
    source_run = _run_dir(ingestion_store, run_id)
    manifest = source_run / "manifest.jsonl"
    if not manifest.exists():
        raise ValueError(f"Ingestion manifest not found: {manifest}")
    # Scope: explicit flag, else the scope recorded by a restricted collection run,
    # else None = the original behaviour (annual reports only).
    scope = parse_document_types(document_types) or _ingestion_scope(source_run)
    reports = _annual_reports(manifest, symbol) if scope is None or "annual_report" in scope else []
    extra_types = tuple(kind for kind in scope if kind != "annual_report") if scope else ()
    documents = _select_documents(manifest, symbol, extra_types) if extra_types else []
    if not reports and not documents:
        raise ValueError(
            "No downloaded annual reports found for analysis" if scope is None
            else f"No downloaded documents found for analysis in scope: {', '.join(scope)}"
        )
    analysis_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    analysis_run = output_store / "runs" / analysis_id
    results: list[dict[str, Any]] = []
    all_manifest = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    for entry in reports:
        symbol_name, period = entry["symbol"], entry["reporting_period"]
        progress(f"Analyzing {symbol_name} {period}")
        destination = analysis_run / "companies" / symbol_name / period
        pdf = Path(entry["local_path"])
        text_meta = extract_document(pdf, destination / "document", use_docling=use_docling)
        statement_data = extract_statements(pdf, destination / "statements")
        validation = validate_statements(statement_data.get("facts", []), period, destination / "validation")
        manifest_types = {e.get("document_type") for e in all_manifest if e.get("symbol") == symbol_name}
        flags = detect_red_flags(statement_data.get("facts", []), manifest_types)
        (destination / "red_flags.json").write_text(json.dumps(flags, indent=2), encoding="utf-8")
        scorecard = evaluate(statement_data, validation, flags)
        (destination / "scorecard.json").write_text(json.dumps(scorecard, indent=2), encoding="utf-8")
        results.append({"symbol": symbol_name, "period": period, "source_pdf": str(pdf),
                        "text": text_meta, "statements": statement_data.get("status"),
                        "scorecard": scorecard, "output": str(destination.resolve())})

    for company in sorted({r["symbol"] for r in results}):
        company_results = sorted([r for r in results if r["symbol"] == company], key=lambda r: r["period"])
        for older, newer in zip(company_results, company_results[1:]):
            old_text = Path(older["output"]) / "document" / "document.md"
            new_text = Path(newer["output"]) / "document" / "document.md"
            comparison = compare_paragraphs(
                paragraphs(old_text.read_text(encoding="utf-8")),
                paragraphs(new_text.read_text(encoding="utf-8")),
            ).to_dict()
            comparison.update({"symbol": company, "older_period": older["period"], "newer_period": newer["period"]})
            target = analysis_run / "companies" / company / "comparisons"
            target.mkdir(parents=True, exist_ok=True)
            (target / f"{older['period']}_to_{newer['period']}.json").write_text(
                json.dumps(comparison, indent=2), encoding="utf-8"
            )
    # Non-annual categories (e.g. quarterly results, auditor notices) get a page-cited
    # text ledger only. Annual-report statement extraction and scorecards do not apply
    # to them, so they are kept out of `results`, which the parameter layer treats as
    # annual reports.
    document_records: list[dict[str, Any]] = []
    for entry in documents:
        pdf = Path(entry["local_path"])
        destination = (
            analysis_run / "companies" / entry["symbol"] / "documents"
            / entry["document_type"] / entry["sha256"][:12]
        )
        progress(f"Reading {entry['symbol']} {entry['document_type']} {entry.get('reporting_period')} ({pdf.name})")
        try:
            text_meta = extract_document(pdf, destination / "document", use_docling=use_docling)
        except Exception as exc:
            text_meta = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]}
        document_records.append({
            "symbol": entry["symbol"], "document_type": entry["document_type"],
            "period": entry.get("reporting_period"), "source": entry.get("source"),
            "source_record_id": entry.get("source_record_id"), "title": entry.get("title"),
            "published_at": entry.get("published_at"), "sha256": entry["sha256"],
            "source_pdf": str(pdf), "text": text_meta, "output": str(destination.resolve()),
        })
    summary = {
        "analysis_run_id": analysis_id,
        "ingestion_run": source_run.name,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "annual_reports_analyzed": len(results),
        "ready": sum(1 for r in results if r["scorecard"]["ready_for_agent_analysis"]),
        "results": results,
        "output": str(analysis_run.resolve()),
    }
    if scope is not None:
        summary["document_types"] = list(scope)
        summary["documents_analyzed"] = len(document_records)
        summary["documents_failed"] = sum(1 for d in document_records if d["text"].get("status") != "ok")
        summary["documents"] = document_records
    analysis_run.mkdir(parents=True, exist_ok=True)
    (analysis_run / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (output_store / "runs" / "LATEST").write_text(analysis_id, encoding="utf-8")
    return summary
