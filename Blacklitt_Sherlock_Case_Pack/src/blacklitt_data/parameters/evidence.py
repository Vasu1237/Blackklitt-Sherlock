from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable


def load_company_universe(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return {
        row["nse_symbol"]: {
            "name": row["company_name"],
            "symbol": row["nse_symbol"],
            "isin": row["isin"],
            "sector": row["sector"],
            "subsector": row.get("nse_industry_tag") or row["sector"],
        }
        for row in rows
    }


def _chunks(text: str, max_chars: int = 1800) -> list[tuple[str, str]]:
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    section = next((line for line in lines[:8] if len(line) <= 160), lines[0][:160])
    result: list[tuple[str, str]] = []
    current: list[str] = []
    current_size = 0
    for line in lines:
        if current and current_size + len(line) + 1 > max_chars:
            result.append((section, "\n".join(current)))
            current, current_size = [], 0
        current.append(line)
        current_size += len(line) + 1
    if current:
        result.append((section, "\n".join(current)))
    return result


def _chunk_id(source_file: str, page: int, index: int) -> str:
    value = f"{source_file}|{page}|{index}".encode("utf-8")
    return hashlib.sha256(value).hexdigest()[:20]


def _page_records(
    pages: Iterable[dict[str, Any]], *, company: dict[str, str], period: str,
    document_type: str, source: str, source_file: str, analysis_run_id: str,
) -> list[dict[str, Any]]:
    records = []
    for page in pages:
        for index, (section, text) in enumerate(_chunks(str(page.get("text") or "")), start=1):
            records.append(
                {
                    "chunk_id": _chunk_id(source_file, int(page["page"]), index),
                    "symbol": company["symbol"],
                    "company_name": company["name"],
                    "sector": company["sector"],
                    "subsector": company["subsector"],
                    "period": period,
                    "document_type": document_type,
                    "source": source,
                    "source_file": source_file,
                    "page": int(page["page"]),
                    "section": section,
                    "text": text,
                    "analysis_run_id": analysis_run_id,
                }
            )
    return records


def build_evidence_chunks(
    analysis_summary: dict[str, Any], companies: dict[str, dict[str, str]],
    *, document_scope: str = "analyzed", ingestion_store: Path = Path("document_store"),
    document_types: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    analysis_run_id = analysis_summary["analysis_run_id"]
    records: list[dict[str, Any]] = []
    indexed_files: set[str] = set()
    seen_hashes: set[str] = set()
    annual_allowed = document_types is None or "annual_report" in document_types
    for result in analysis_summary["results"] if annual_allowed else []:
        symbol = result["symbol"]
        if symbol not in companies:
            continue
        source_file = str(Path(result["source_pdf"]).resolve())
        pages_path = Path(result["output"]) / "document" / "pages.json"
        pages = json.loads(pages_path.read_text(encoding="utf-8"))
        records.extend(
            _page_records(
                pages, company=companies[symbol], period=result["period"],
                document_type="annual_report", source="analysis", source_file=source_file,
                analysis_run_id=analysis_run_id,
            )
        )
        indexed_files.add(source_file.casefold())

    # Other categories already read by a restricted analysis run (page ledger reused,
    # so these files are not extracted a second time).
    for item in analysis_summary.get("documents", []):
        if item["symbol"] not in companies:
            continue
        if document_types is not None and item["document_type"] not in document_types:
            continue
        pages_path = Path(item["output"]) / "document" / "pages.json"
        if not pages_path.exists():
            continue
        source_file = str(Path(item["source_pdf"]).resolve())
        records.extend(
            _page_records(
                json.loads(pages_path.read_text(encoding="utf-8")), company=companies[item["symbol"]],
                period=str(item.get("period") or "unknown"), document_type=item["document_type"],
                source=str(item.get("source") or "analysis"), source_file=source_file,
                analysis_run_id=analysis_run_id,
            )
        )
        indexed_files.add(source_file.casefold())
        seen_hashes.add(str(item.get("sha256") or source_file.casefold()))

    if document_scope != "all":
        return records

    ingestion_run = analysis_summary["ingestion_run"]
    manifest = ingestion_store / "runs" / ingestion_run / "manifest.jsonl"
    if not manifest.exists():
        return records
    from pypdf import PdfReader

    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if item.get("status") != "downloaded" or item.get("symbol") not in companies:
            continue
        if document_types is not None and item.get("document_type") not in document_types:
            continue
        source_file = str(Path(item["local_path"]).resolve())
        digest = str(item.get("sha256") or source_file.casefold())
        if source_file.casefold() in indexed_files or digest in seen_hashes:
            continue
        seen_hashes.add(digest)
        try:
            reader = PdfReader(source_file)
            pages = [
                {"page": number, "text": (page.extract_text() or "").strip()}
                for number, page in enumerate(reader.pages, start=1)
            ]
        except Exception:
            continue
        records.extend(
            _page_records(
                pages, company=companies[item["symbol"]],
                period=str(item.get("reporting_period") or "unknown"),
                document_type=str(item.get("document_type") or "other"),
                source=str(item.get("source") or "unknown"), source_file=source_file,
                analysis_run_id=analysis_run_id,
            )
        )
    return records


def rank_evidence(
    chunks: list[dict[str, Any]], *, symbol: str, period: str,
    search_terms: list[str], preferred_documents: list[str], limit: int = 5,
) -> list[dict[str, Any]]:
    ranked = []
    terms = [term.casefold() for term in search_terms if term.strip()]
    for chunk in chunks:
        if chunk["symbol"] != symbol or chunk["period"] != period:
            continue
        haystack = f"{chunk['section']}\n{chunk['text']}".casefold()
        matched = [term for term in terms if term in haystack]
        if not matched:
            continue
        score = sum(2 + min(len(term) / 30, 1) for term in matched)
        if chunk["document_type"] in preferred_documents:
            score += 1
        ranked.append({**chunk, "search_score": round(score, 4), "matched_terms": matched})
    return sorted(ranked, key=lambda row: (-row["search_score"], row["page"]))[:limit]


def infer_scale(page_text: str) -> tuple[str, str, float]:
    text = page_text.casefold()
    patterns = [
        (r"(?:₹|rs\.?|inr|`|\bi\b)?\s*(?:in\s+)?crores?", "INR crore", 10_000_000.0),
        (r"(?:₹|rs\.?|inr|`|\bi\b)?\s*(?:in\s+)?lakhs?", "INR lakh", 100_000.0),
        (r"(?:₹|rs\.?|inr|`|\bi\b)?\s*(?:in\s+)?millions?", "INR million", 1_000_000.0),
        (r"(?:₹|rs\.?|inr|`|\bi\b)?\s*(?:in\s+)?thousands?", "INR thousand", 1_000.0),
    ]
    for pattern, unit, multiplier in patterns:
        if re.search(pattern, text):
            return unit, "INR", multiplier
    return "unknown", "INR", 1.0


def infer_scope(page_text: str) -> str:
    text = page_text.casefold()
    if "standalone" in text and "consolidated" in text:
        return "mixed"
    if "standalone" in text:
        return "standalone"
    if "consolidated" in text:
        return "consolidated"
    return "unknown"
