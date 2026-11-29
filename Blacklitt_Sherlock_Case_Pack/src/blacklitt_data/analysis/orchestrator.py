from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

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


def analyze_ingestion_run(
    ingestion_store: Path = Path("document_store"), output_store: Path = Path("analysis_store"),
    run_id: str = "latest", symbol: str | None = None, use_docling: bool = True,
    progress: Callable[[str], None] = print,
) -> dict[str, Any]:
    source_run = _run_dir(ingestion_store, run_id)
    manifest = source_run / "manifest.jsonl"
    if not manifest.exists():
        raise ValueError(f"Ingestion manifest not found: {manifest}")
    reports = _annual_reports(manifest, symbol)
    if not reports:
        raise ValueError("No downloaded annual reports found for analysis")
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
        document_types = {e.get("document_type") for e in all_manifest if e.get("symbol") == symbol_name}
        flags = detect_red_flags(statement_data.get("facts", []), document_types)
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
    summary = {
        "analysis_run_id": analysis_id,
        "ingestion_run": source_run.name,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "annual_reports_analyzed": len(results),
        "ready": sum(1 for r in results if r["scorecard"]["ready_for_agent_analysis"]),
        "results": results,
        "output": str(analysis_run.resolve()),
    }
    analysis_run.mkdir(parents=True, exist_ok=True)
    (analysis_run / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (output_store / "runs" / "LATEST").write_text(analysis_id, encoding="utf-8")
    return summary
