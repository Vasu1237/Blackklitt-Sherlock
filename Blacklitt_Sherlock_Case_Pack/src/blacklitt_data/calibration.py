"""Import synthetic case packs into the normal, auditable document-run format."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter


_YEAR = re.compile(r"financial\s+year\s+ended\s+31\s+march\s+(20\d{2})", re.I)


def _period(end_year: int) -> str:
    return f"FY{end_year - 1:04d}-{end_year % 100:02d}"


def _spans(pdf: Path) -> list[tuple[str, int, int]]:
    reader = PdfReader(pdf)
    starts = []
    for index, page in enumerate(reader.pages):
        match = _YEAR.search(page.extract_text() or "")
        if match:
            starts.append((_period(int(match.group(1))), index))
    if not starts:
        raise ValueError(f"Could not find financial-year boundaries in {pdf}")
    return [
        (period, start, starts[index + 1][1] if index + 1 < len(starts) else len(reader.pages))
        for index, (period, start) in enumerate(starts)
    ]


def _write_slice(source: Path, destination: Path, start: int, end: int) -> None:
    reader, writer = PdfReader(source), PdfWriter()
    for page in reader.pages[start:end]:
        writer.add_page(page)
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(".part")
    with part.open("wb") as handle:
        writer.write(handle)
    part.replace(destination)


def _load_manifest(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["pack_id"]: row for row in csv.DictReader(handle)}


def import_calibration_packs(
    *, packs_root: Path, manifest_file: Path, pack_ids: list[str], output: Path,
    subsector: str,
) -> dict[str, Any]:
    manifest = _load_manifest(manifest_file)
    requested = list(dict.fromkeys(item.strip().upper() for item in pack_ids if item.strip()))
    missing = [pack_id for pack_id in requested if pack_id not in manifest]
    if missing:
        raise ValueError(f"Unknown calibration pack IDs: {', '.join(missing)}")
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    document_store = output / "document_store"
    run_dir = document_store / "runs" / run_id
    entries: list[dict[str, Any]] = []
    universe_rows: list[dict[str, str]] = []
    for pack_id in requested:
        row = manifest[pack_id]
        source = packs_root / pack_id / "annual_reports_FY2022_to_FY2026.pdf"
        if not source.exists():
            raise FileNotFoundError(f"Calibration report not found: {source}")
        symbol = pack_id
        company = row["company_name (fictional)"]
        universe_rows.append(
            {"sector": row["peer_group"], "company_name": company, "nse_symbol": symbol,
             "isin": symbol, "nse_industry_tag": subsector}
        )
        for period, start, end in _spans(source):
            destination = (
                document_store / "companies" / symbol / period / "annual_report" / "calibration"
                / f"{symbol}_{period}_annual_report.pdf"
            )
            _write_slice(source, destination, start, end)
            content = destination.read_bytes()
            entries.append(
                {
                    "company_name": company, "symbol": symbol, "isin": symbol,
                    "source": "calibration", "source_record_id": f"{pack_id}-{period}",
                    "document_type": "annual_report", "title": f"{company} annual report extract {period}",
                    "published_at": period, "reporting_period": period,
                    "source_url": source.resolve().as_uri(), "local_path": str(destination.resolve()),
                    "store_path": str(destination.relative_to(document_store)).replace("\\", "/"),
                    "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content),
                    "status": "downloaded", "classification_basis": "case_calibration_pack",
                    "duplicate_content": False, "duplicate_sources": [],
                }
            )
    run_dir.mkdir(parents=True, exist_ok=True)
    with (run_dir / "manifest.jsonl").open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
    (run_dir / "errors.jsonl").write_text("", encoding="utf-8")
    coverage = []
    for row in universe_rows:
        own = [entry for entry in entries if entry["symbol"] == row["nse_symbol"]]
        coverage.append(
            {"company_name": row["company_name"], "symbol": row["nse_symbol"],
             "document_type": "annual_report", "required": True, "expected_periods": 5,
             "documents": len(own), "distinct_periods": len({entry["reporting_period"] for entry in own}),
             "sources": "calibration", "status": "complete" if len(own) == 5 else "incomplete"}
        )
    with (run_dir / "coverage.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(coverage[0]))
        writer.writeheader(); writer.writerows(coverage)
    with (output / "company_universe.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["sector", "company_name", "nse_symbol", "isin", "nse_industry_tag"])
        writer.writeheader(); writer.writerows(universe_rows)
    summary = {
        "run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "case_calibration", "requested_companies": len(universe_rows),
        "annual_reports": len(entries), "ready_for_extraction": all(row["status"] == "complete" for row in coverage),
        "run_folder": str(run_dir.resolve()), "company_universe": str((output / "company_universe.csv").resolve()),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "companies.json").write_text(json.dumps(universe_rows, indent=2), encoding="utf-8")
    (document_store / "runs" / "LATEST").write_text(run_id, encoding="utf-8")
    return summary
