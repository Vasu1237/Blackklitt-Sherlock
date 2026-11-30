from __future__ import annotations

import hashlib
import io
import json
import multiprocessing
import os
import queue
import re
import sqlite3
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from pypdf import PdfReader

from .classification import infer_period
from .collector import (
    NSE_ANNOUNCEMENTS_URL,
    Company,
    _json,
    _safe,
    _source_id,
    exact_companies,
    http_session,
    read_company_names,
)


DEFAULT_STAGING_STORE = Path("source_staging")
AUDIT_QUALIFICATION_IMPACT = "audit_qualification_impact"
STAGED_SOURCES = (AUDIT_QUALIFICATION_IMPACT,)

_IMPACT_PATTERN = re.compile(
    r"statement\s+on\s+(?:the\s+)?impact\s+of\s+audit\s+qualifications?"
    r"|impact\s+of\s+audit\s+qualifications?"
    r"|statement\s+on\s+modified\s+opinions?",
    re.I,
)
_FINANCIAL_RESULT_PATTERN = re.compile(
    r"financial\s+results?|integrated\s+filing|audited\s+(?:standalone\s+|consolidated\s+)?results?",
    re.I,
)
_ANNUAL_RESULT_PATTERN = re.compile(
    r"\bannual\b|\baudited\b|year\s+ended|quarter\s+and\s+year|fourth\s+quarter|4th\s+quarter|"
    r"31(?:st)?\s+march|march\s+31",
    re.I,
)


def is_audit_qualification_impact(*values: object) -> bool:
    return bool(_IMPACT_PATTERN.search(" ".join(str(value or "") for value in values)))


def _is_candidate(*values: object) -> bool:
    text = " ".join(str(value or "") for value in values)
    return is_audit_qualification_impact(text) or bool(
        _FINANCIAL_RESULT_PATTERN.search(text) and _ANNUAL_RESULT_PATTERN.search(text)
    )


def _pdf_contains_impact(content: bytes) -> bool:
    try:
        reader = PdfReader(io.BytesIO(content))
        return any(_impact_text_is_substantive(page.extract_text() or "") for page in reader.pages)
    except Exception:
        return False


def _impact_text_is_substantive(text: str) -> bool:
    if not is_audit_qualification_impact(text):
        return False
    compact = " ".join(text.split())
    markers = (
        r"details?\s+of\s+audit\s+qualification",
        r"type\s+of\s+audit\s+qualification",
        r"frequency\s+of\s+qualification",
        r"adjusted\s+figures?",
        r"management(?:'s|s)?\s+views?",
        r"qualified\s+opinion|disclaimer\s+of\s+opinion|adverse\s+opinion",
    )
    return sum(bool(re.search(marker, compact, re.I)) for marker in markers) >= 2


def _pdf_payloads(content: bytes, filename: str) -> list[tuple[str, bytes]]:
    if content.startswith(b"%PDF-"):
        return [(Path(filename).with_suffix(".pdf").name, content)]
    if not content.startswith(b"PK"):
        return []
    payloads = []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for index, info in enumerate(archive.infolist(), start=1):
            member = Path(info.filename)
            if member.is_absolute() or ".." in member.parts:
                raise ValueError("unsafe path in ZIP attachment")
            if member.suffix.lower() != ".pdf":
                continue
            data = archive.read(info)
            if data.startswith(b"%PDF-"):
                payloads.append((f"{Path(filename).stem}__{index}_{_safe(member.name)}", data))
    return payloads


def _period(text: str, published: object) -> str:
    match = re.search(r"(20\d{2})", str(published or ""))
    return infer_period(text, int(match.group(1)) if match else None)


def _destination(
    store: Path, company: Company, period: str, source: str, filename: str,
) -> Path:
    return (
        store / AUDIT_QUALIFICATION_IMPACT / "companies" / _safe(company.nse_symbol)
        / _safe(period) / source / _safe(filename)
    )


def _write_pdf(content: bytes, destination: Path) -> Path:
    if not content.startswith(b"%PDF-"):
        raise ValueError("staged attachment is not a PDF")
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(destination.suffix + ".part")
    part.write_bytes(content)
    os.replace(part, destination)
    return destination


def _entry(
    *, store: Path, company: Company, source: str, source_record_id: str,
    title: str, published_at: object, period: str, source_url: str,
    local_path: Path, matched_by: str,
) -> dict[str, Any]:
    content = local_path.read_bytes()
    return {
        "company_name": company.company_name,
        "symbol": company.nse_symbol,
        "isin": company.isin,
        "staged_source": AUDIT_QUALIFICATION_IMPACT,
        "source": source,
        "source_record_id": source_record_id,
        "title": title,
        "published_at": str(published_at or ""),
        "reporting_period": period,
        "source_url": source_url,
        "local_path": local_path.resolve().as_posix(),
        "store_path": local_path.relative_to(store).as_posix(),
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "status": "downloaded",
        "matched_by": matched_by,
        "downstream_enabled": False,
    }


def _collect_nse(
    company: Company, *, store: Path, years: int, entries: list[dict[str, Any]],
    errors: list[dict[str, Any]], session: Any, progress: Callable[[str], None],
) -> None:
    progress(f"NSE staged source: {company.company_name}")
    today = date.today()
    first_year = today.year - years + 1
    seen: set[str] = set()
    for calendar_year in range(first_year, today.year + 1):
        end = today if calendar_year == today.year else date(calendar_year, 12, 31)
        try:
            announcements = _json(
                session,
                NSE_ANNOUNCEMENTS_URL,
                {
                    "index": "equities", "symbol": company.nse_symbol,
                    "from_date": f"01-01-{calendar_year}", "to_date": end.strftime("%d-%m-%Y"),
                },
            )
            if isinstance(announcements, dict):
                announcements = announcements.get("data", [])
        except Exception as exc:
            errors.append({"company_name": company.company_name, "source": "nse", "year": calendar_year, "error": str(exc)})
            continue
        for row in announcements or []:
            url = str(row.get("attchmntFile") or row.get("attFilePath") or "").strip()
            title = str(row.get("attchmntText") or row.get("desc") or "NSE filing").strip()
            category = str(row.get("desc") or "")
            if not url or url in seen or not _is_candidate(category, title, url):
                continue
            seen.add(url)
            try:
                response = session.get(url, timeout=90)
                response.raise_for_status()
                filename = Path(urlparse(url).path).name or _source_id("nse-impact", url)
                payloads = _pdf_payloads(response.content, filename)
                for index, (payload_name, content) in enumerate(payloads, start=1):
                    metadata_match = is_audit_qualification_impact(category, title, url)
                    if not metadata_match and not _pdf_contains_impact(content):
                        continue
                    published = row.get("an_dt") or row.get("exchdisstime") or calendar_year
                    period = _period(f"{title} {url}", published)
                    local = _write_pdf(content, _destination(store, company, period, "nse", payload_name))
                    entries.append(
                        _entry(
                            store=store, company=company, source="nse",
                            source_record_id=f"{_source_id('nse-impact', str(row.get('seq_id') or url))}-{index}",
                            title=title, published_at=published, period=period, source_url=url,
                            local_path=local, matched_by="metadata" if metadata_match else "pdf_text",
                        )
                    )
            except Exception as exc:
                errors.append({"company_name": company.company_name, "source": "nse", "url": url, "error": str(exc)})


def _collect_bse(
    company: Company, *, store: Path, years: int, entries: list[dict[str, Any]],
    errors: list[dict[str, Any]], progress: Callable[[str], None],
) -> None:
    from engine import BSEClient, resolve
    from engine.fetcher import download_filing, filing_attachment_url, list_all_filings

    progress(f"BSE staged source: {company.company_name}")
    client = BSEClient()
    try:
        candidates = []
        for query in (company.isin, company.nse_symbol, company.company_name):
            try:
                candidates.extend(resolve(query, client))
            except Exception:
                pass
        unique = {candidate.scrip_code: candidate for candidate in candidates}
        chosen = next(
            (candidate for candidate in unique.values() if (candidate.isin or "").upper() == company.isin.upper()),
            None,
        )
        if chosen is None:
            raise ValueError("no exact ISIN match returned by BSE")
        for filing in list_all_filings(chosen.scrip_code, [], years, client, everything=True):
            context = f"{filing.folder} {filing.category} {filing.headline} {filing.attachment}"
            if not _is_candidate(context):
                continue
            try:
                content = None
                last_error = None
                for attempt in range(1, 3):
                    try:
                        content = download_filing(filing, client)
                        break
                    except Exception as exc:
                        last_error = exc
                        if attempt < 2:
                            time.sleep(2)
                if content is None:
                    raise last_error or RuntimeError("BSE attachment download failed")
                filename = f"{filing.date}_{filing.news_id}.pdf"
                payloads = _pdf_payloads(content, filename)
                for index, (payload_name, payload) in enumerate(payloads, start=1):
                    metadata_match = is_audit_qualification_impact(context)
                    if not metadata_match and not _pdf_contains_impact(payload):
                        continue
                    period = _period(f"{filing.headline} {filing.attachment}", filing.date)
                    local = _write_pdf(payload, _destination(store, company, period, "bse", payload_name))
                    entries.append(
                        _entry(
                            store=store, company=company, source="bse",
                            source_record_id=f"{filing.news_id}-{index}", title=filing.headline,
                            published_at=filing.date, period=period,
                            source_url=filing_attachment_url(filing), local_path=local,
                            matched_by="metadata" if metadata_match else "pdf_text",
                        )
                    )
            except Exception as exc:
                errors.append({"company_name": company.company_name, "source": "bse", "filing": str(filing.news_id), "error": str(exc)})
    finally:
        client.close()


def _bse_worker(company: Company, store: Path, years: int, output: Any) -> None:
    entries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    try:
        _collect_bse(
            company, store=store, years=years, entries=entries, errors=errors,
            progress=lambda _message: None,
        )
    except Exception as exc:
        errors.append({"company_name": company.company_name, "source": "bse", "error": str(exc)})
    output.put({"entries": entries, "errors": errors})


def _collect_bse_with_timeout(
    company: Company, *, store: Path, years: int, entries: list[dict[str, Any]],
    errors: list[dict[str, Any]], progress: Callable[[str], None], timeout_seconds: int,
) -> None:
    progress(f"BSE staged source: {company.company_name}")
    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    process = context.Process(target=_bse_worker, args=(company, store, years, output))
    process.start()
    process.join(timeout_seconds)
    if process.is_alive():
        process.terminate()
        process.join(10)
        errors.append(
            {
                "company_name": company.company_name,
                "source": "bse",
                "error": f"BSE source time budget exceeded ({timeout_seconds} seconds)",
            }
        )
    elif process.exitcode != 0:
        errors.append(
            {
                "company_name": company.company_name,
                "source": "bse",
                "error": f"BSE source process exited with code {process.exitcode}",
            }
        )
    else:
        try:
            result = output.get(timeout=5)
            entries.extend(result["entries"])
            errors.extend(result["errors"])
        except queue.Empty:
            errors.append(
                {"company_name": company.company_name, "source": "bse", "error": "BSE source returned no result"}
            )
    output.close()


def _write_run(
    store: Path, run_id: str, source_type: str, companies: list[Company], years: int,
    entries: list[dict[str, Any]], errors: list[dict[str, Any]], companies_file: Path,
) -> dict[str, Any]:
    run_dir = store / "runs" / run_id
    (run_dir / "input").mkdir(parents=True, exist_ok=True)
    (run_dir / "input" / companies_file.name).write_bytes(companies_file.read_bytes())
    unique: dict[str, dict[str, Any]] = {}
    for entry in entries:
        unique.setdefault(entry["sha256"], entry)
    entries = sorted(unique.values(), key=lambda item: (item["symbol"], item["reporting_period"], item["source"], item["source_record_id"]))
    with (run_dir / "manifest.jsonl").open("w", encoding="utf-8") as stream:
        for entry in entries:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")
    with (run_dir / "errors.jsonl").open("w", encoding="utf-8") as stream:
        for error in errors:
            stream.write(json.dumps(error, sort_keys=True) + "\n")
    summary = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "staged_source": source_type,
        "requested_companies": len(companies),
        "requested_years": years,
        "downloaded_files": len(entries),
        "download_errors": len(errors),
        "isolated_staging": True,
        "downstream_enabled": False,
        "run_folder": run_dir.resolve().as_posix(),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (store / "runs" / "LATEST").write_text(run_id, encoding="utf-8")
    return summary


def stage_source(
    db: sqlite3.Connection, companies_file: Path, *, source_type: str,
    store: Path = DEFAULT_STAGING_STORE, years: int = 5,
    bse_timeout_seconds: int = 180,
    progress: Callable[[str], None] = print,
) -> dict[str, Any]:
    if source_type not in STAGED_SOURCES:
        raise ValueError(f"Unsupported staged source: {source_type}")
    if years < 1 or years > 10:
        raise ValueError("--years must be between 1 and 10")
    if bse_timeout_seconds < 10:
        raise ValueError("--bse-timeout must be at least 10 seconds")
    companies = exact_companies(db, read_company_names(companies_file))
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    entries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    store.mkdir(parents=True, exist_ok=True)
    session = http_session()
    try:
        for company in companies:
            _collect_nse(
                company, store=store, years=years, entries=entries, errors=errors,
                session=session, progress=progress,
            )
            _collect_bse_with_timeout(
                company, store=store, years=years, entries=entries, errors=errors,
                progress=progress, timeout_seconds=bse_timeout_seconds,
            )
    finally:
        session.close()
    return _write_run(store, run_id, source_type, companies, years, entries, errors, companies_file)


def verify_staged_run(store: Path = DEFAULT_STAGING_STORE, run_id: str = "latest") -> dict[str, Any]:
    if run_id.casefold() == "latest":
        marker = store / "runs" / "LATEST"
        if not marker.exists():
            raise ValueError("No completed staged-source run was found")
        run_id = marker.read_text(encoding="utf-8").strip()
    run_dir = store / "runs" / run_id
    manifest = run_dir / "manifest.jsonl"
    if not manifest.exists():
        raise ValueError(f"Staged-source run not found: {run_id}")
    failures = []
    checked = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        checked += 1
        path = Path(entry["local_path"])
        if not path.exists():
            failures.append({"path": str(path), "error": "missing"})
            continue
        content = path.read_bytes()
        if not content.startswith(b"%PDF-"):
            failures.append({"path": str(path), "error": "not_pdf"})
        elif hashlib.sha256(content).hexdigest() != entry["sha256"]:
            failures.append({"path": str(path), "error": "hash_mismatch"})
        elif entry.get("downstream_enabled") is not False:
            failures.append({"path": str(path), "error": "not_isolated"})
    errors_path = run_dir / "errors.jsonl"
    collection_errors = [
        json.loads(line) for line in errors_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ] if errors_path.exists() else []
    result = {
        "run_id": run_id,
        "files_checked": checked,
        "file_failures": failures,
        "collection_errors": collection_errors,
        "passed": not failures and not collection_errors,
    }
    (run_dir / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
