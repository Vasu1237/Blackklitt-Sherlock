from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import time
import zipfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .catalog import DocumentRecord, set_bse_code, upsert_document
from .classification import DOCUMENT_TYPES, classify_document, fiscal_period, infer_period, parse_document_types


NSE_ANNUAL_URL = "https://www.nseindia.com/api/annual-reports"
NSE_ANNOUNCEMENTS_URL = "https://www.nseindia.com/api/corporate-announcements"
DEFAULT_STORE = Path("document_store")


@dataclass(frozen=True)
class Company:
    isin: str
    company_name: str
    nse_symbol: str
    sector: str
    bse_scrip_code: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe(value: str, fallback: str = "document") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned[:160] or fallback


def _source_id(source: str, value: str) -> str:
    return f"{source}-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:24]}"


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def read_company_names(path: Path) -> list[str]:
    if not path.exists():
        raise ValueError(f"Company list not found: {path}")
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames or "company_name" not in reader.fieldnames:
                raise ValueError("CSV input must contain a company_name column")
            names = [str(row.get("company_name") or "").strip() for row in reader]
    else:
        names = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()]
        names = [name for name in names if name and not name.startswith("#")]
    names = list(dict.fromkeys(names))
    if not names:
        raise ValueError("The company list is empty")
    return names


def exact_companies(db: sqlite3.Connection, names: Iterable[str]) -> list[Company]:
    requested = list(names)
    rows = {
        row["company_name"]: row
        for row in db.execute("SELECT * FROM companies ORDER BY company_name")
    }
    missing = [name for name in requested if name not in rows]
    if missing:
        hints: dict[str, list[str]] = {}
        for name in missing:
            words = {word.lower() for word in re.findall(r"[A-Za-z0-9]+", name) if len(word) > 3}
            scored = []
            for candidate in rows:
                overlap = len(words & {w.lower() for w in re.findall(r"[A-Za-z0-9]+", candidate)})
                if overlap:
                    scored.append((overlap, candidate))
            hints[name] = [candidate for _, candidate in sorted(scored, reverse=True)[:3]]
        detail = "; ".join(
            f"{name!r}" + (f" (possible exact names: {', '.join(hints[name])})" if hints[name] else "")
            for name in missing
        )
        raise ValueError(f"Exact company name not found: {detail}")
    return [
        Company(
            isin=rows[name]["isin"],
            company_name=name,
            nse_symbol=rows[name]["nse_symbol"],
            sector=rows[name]["sector"],
            bse_scrip_code=rows[name]["bse_scrip_code"],
        )
        for name in requested
    ]


def http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=4, connect=4, read=4, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
        }
    )
    return session


def _json(session: requests.Session, url: str, params: dict[str, str]) -> Any:
    response = session.get(url, params=params, timeout=45)
    response.raise_for_status()
    return response.json()


def _write_pdf(content: bytes, destination: Path) -> Path:
    if not content.startswith(b"%PDF-"):
        raise ValueError("download is not a PDF")
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(destination.suffix + ".part")
    part.write_bytes(content)
    os.replace(part, destination)
    return destination


def pdfs_from_download(content: bytes, destination: Path) -> list[Path]:
    """Validate PDF/ZIP bytes and write only safe PDF members."""
    if content.startswith(b"%PDF-"):
        return [_write_pdf(content, destination.with_suffix(".pdf"))]
    if not content.startswith(b"PK"):
        raise ValueError("download is neither a PDF nor a ZIP")
    output: list[Path] = []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = [info for info in archive.infolist() if info.filename.lower().endswith(".pdf")]
        for index, info in enumerate(members, start=1):
            member = Path(info.filename)
            if member.is_absolute() or ".." in member.parts:
                raise ValueError("unsafe path in ZIP attachment")
            data = archive.read(info)
            name = f"{destination.stem}__{index}_{_safe(member.name)}"
            output.append(_write_pdf(data, destination.with_name(name).with_suffix(".pdf")))
    if not output:
        raise ValueError("ZIP attachment contains no PDF")
    return output


def _download_url(session: requests.Session, url: str, destination: Path) -> list[Path]:
    response = session.get(url, timeout=90)
    response.raise_for_status()
    return pdfs_from_download(response.content, destination)


def _destination(store: Path, company: Company, period: str, document_type: str, source: str, filename: str) -> Path:
    return store / "companies" / _safe(company.nse_symbol) / _safe(period) / document_type / source / _safe(filename)


def _manifest_entry(
    *, company: Company, source: str, source_record_id: str, document_type: str,
    title: str, published_at: str | None, period: str, source_url: str,
    local_path: Path, metadata: dict[str, Any], store: Path,
) -> dict[str, Any]:
    content = local_path.read_bytes()
    return {
        "company_name": company.company_name,
        "symbol": company.nse_symbol,
        "isin": company.isin,
        "source": source,
        "source_record_id": source_record_id,
        "document_type": document_type,
        "title": title,
        "published_at": published_at,
        "reporting_period": period,
        "source_url": source_url,
        "local_path": local_path.resolve().as_posix(),
        "store_path": local_path.relative_to(store).as_posix(),
        "sha256": _sha256_bytes(content),
        "bytes": len(content),
        "status": "downloaded",
        "classified_before_download": True,
        "metadata": metadata,
    }


def _catalog_entry(db: sqlite3.Connection, company: Company, entry: dict[str, Any]) -> None:
    upsert_document(
        db,
        DocumentRecord(
            isin=company.isin,
            source=entry["source"],
            source_record_id=entry["source_record_id"],
            document_type=entry["document_type"],
            title=entry["title"],
            published_at=entry["published_at"],
            reporting_period=entry["reporting_period"],
            source_url=entry["source_url"],
            local_path=entry["local_path"],
            sha256=entry["sha256"],
            status="downloaded",
            metadata=entry["metadata"],
        ),
    )


def _collect_nse(
    db: sqlite3.Connection, company: Company, store: Path, years: int,
    entries: list[dict[str, Any]], errors: list[dict[str, Any]], session: requests.Session,
    progress: Callable[[str], None], allowed: tuple[str, ...] | None = None,
) -> None:
    progress(f"NSE: {company.company_name}")
    reports: list[dict[str, Any]] = []
    if allowed is None or "annual_report" in allowed:
        payload = _json(session, NSE_ANNUAL_URL, {"index": "equities", "symbol": company.nse_symbol})
        reports = payload.get("data", payload if isinstance(payload, list) else [])
        reports = sorted(reports, key=lambda row: str(row.get("toYr", "")), reverse=True)[:years]
    for row in reports:
        url = str(row.get("fileName") or "").strip()
        if not url:
            continue
        period = fiscal_period(row.get("fromYr"), row.get("toYr"))
        title = f"Annual Report {period}"
        doc_type = classify_document(source="nse", category="annual report", title=title, url=url)
        if doc_type != "annual_report":
            continue
        record_id = _source_id("nse-annual", url)
        filename = Path(urlparse(url).path).name or record_id
        destination = _destination(store, company, period, doc_type, "nse", filename)
        try:
            for index, local in enumerate(_download_url(session, url, destination), start=1):
                entry = _manifest_entry(
                    company=company, source="nse", source_record_id=f"{record_id}-{index}",
                    document_type=doc_type, title=title, published_at=row.get("broadcast_dttm"),
                    period=period, source_url=url, local_path=local,
                    metadata={"exchange_company_name": row.get("companyName"), "submission_type": row.get("submission_type")},
                    store=store,
                )
                entries.append(entry); _catalog_entry(db, company, entry)
        except Exception as exc:
            errors.append({"company_name": company.company_name, "source": "nse", "url": url, "error": str(exc)})

    today = date.today()
    first_year = today.year - years + 1
    seen: set[str] = set()
    for calendar_year in range(first_year, today.year + 1):
        end = today if calendar_year == today.year else date(calendar_year, 12, 31)
        try:
            announcements = _json(
                session, NSE_ANNOUNCEMENTS_URL,
                {"index": "equities", "symbol": company.nse_symbol,
                 "from_date": f"01-01-{calendar_year}", "to_date": end.strftime("%d-%m-%Y")},
            )
            if isinstance(announcements, dict):
                announcements = announcements.get("data", [])
        except Exception as exc:
            errors.append({"company_name": company.company_name, "source": "nse", "period": str(calendar_year), "error": str(exc)})
            continue
        for row in announcements:
            url = str(row.get("attchmntFile") or row.get("attFilePath") or "").strip()
            if not url or url in seen:
                continue
            title = str(row.get("attchmntText") or row.get("desc") or "NSE filing").strip()
            category = str(row.get("desc") or "")
            doc_type = classify_document(source="nse", category=category, title=title, url=url)
            if not doc_type or doc_type == "annual_report":
                continue
            if allowed is not None and doc_type not in allowed:
                continue
            seen.add(url)
            published = str(row.get("an_dt") or row.get("exchdisstime") or "")
            match = re.search(r"(20\d{2})", published)
            period = infer_period(f"{title} {url}", int(match.group(1)) if match else calendar_year)
            record_id = _source_id("nse-announcement", str(row.get("seq_id") or url))
            filename = Path(urlparse(url).path).name or record_id
            destination = _destination(store, company, period, doc_type, "nse", filename)
            try:
                for index, local in enumerate(_download_url(session, url, destination), start=1):
                    entry = _manifest_entry(
                        company=company, source="nse", source_record_id=f"{record_id}-{index}",
                        document_type=doc_type, title=title, published_at=published, period=period,
                        source_url=url, local_path=local,
                        metadata={"exchange_category": category, "seq_id": row.get("seq_id")}, store=store,
                    )
                    entries.append(entry); _catalog_entry(db, company, entry)
            except Exception as exc:
                errors.append({"company_name": company.company_name, "source": "nse", "url": url, "error": str(exc)})


def _collect_bse(
    db: sqlite3.Connection, company: Company, store: Path, years: int,
    entries: list[dict[str, Any]], errors: list[dict[str, Any]], progress: Callable[[str], None],
    allowed: tuple[str, ...] | None = None,
) -> None:
    from engine import BSEClient, resolve
    from engine.fetcher import download_filing, filing_attachment_url, list_all_filings

    progress(f"BSE: {company.company_name}")
    client = BSEClient()
    try:
        candidates = []
        for query in (company.isin, company.nse_symbol, company.company_name):
            try:
                candidates.extend(resolve(query, client))
            except Exception:
                pass
        unique = {candidate.scrip_code: candidate for candidate in candidates}
        chosen = next((candidate for candidate in unique.values() if (candidate.isin or "").upper() == company.isin.upper()), None)
        if chosen is None:
            raise ValueError("no exact ISIN match returned by BSE")
        set_bse_code(db, company.isin, chosen.scrip_code)
        filings = list_all_filings(chosen.scrip_code, [], years, client, everything=True)
        for filing in filings:
            context = f"{filing.folder} {filing.category}"
            doc_type = classify_document(source="bse", category=context, title=filing.headline, url=filing.attachment)
            if not doc_type or (allowed is not None and doc_type not in allowed):
                continue
            match = re.search(r"(20\d{2})", str(filing.date))
            period = infer_period(f"{filing.headline} {filing.attachment}", int(match.group(1)) if match else None)
            url = filing_attachment_url(filing)
            record_id = str(filing.news_id)
            destination = _destination(store, company, period, doc_type, "bse", f"{filing.date}_{record_id}.pdf")
            try:
                local = _write_pdf(download_filing(filing, client), destination)
                entry = _manifest_entry(
                    company=company, source="bse", source_record_id=record_id,
                    document_type=doc_type, title=filing.headline, published_at=filing.date,
                    period=period, source_url=url, local_path=local,
                    metadata={"bse_scrip_code": chosen.scrip_code, "exchange_category": filing.category,
                              "exchange_folder": filing.folder}, store=store,
                )
                entries.append(entry); _catalog_entry(db, company, entry)
            except Exception as exc:
                errors.append({"company_name": company.company_name, "source": "bse", "url": url, "error": str(exc)})
    finally:
        client.close()


def _write_run(store: Path, run_id: str, companies: list[Company], years: int,
               entries: list[dict[str, Any]], errors: list[dict[str, Any]],
               allowed: tuple[str, ...] | None = None) -> dict[str, Any]:
    run_dir = store / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        hashes.setdefault(entry["sha256"], []).append(entry)
    for group in hashes.values():
        duplicate = len(group) > 1
        for entry in group:
            entry["duplicate_content"] = duplicate
            entry["duplicate_sources"] = sorted({item["source"] for item in group}) if duplicate else []
    with (run_dir / "manifest.jsonl").open("w", encoding="utf-8") as stream:
        for entry in entries:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")
    with (run_dir / "errors.jsonl").open("w", encoding="utf-8") as stream:
        for error in errors:
            stream.write(json.dumps(error, sort_keys=True) + "\n")

    # Unrestricted runs require annual reports, exactly as before. A restricted run
    # requires its primary evidence type instead, so readiness is never vacuous.
    if allowed is None or "annual_report" in allowed:
        primary = "annual_report"
    else:
        primary = "financial_results" if "financial_results" in allowed else None
    coverage = []
    for company in companies:
        own = [entry for entry in entries if entry["isin"] == company.isin]
        for document_type in DOCUMENT_TYPES:
            if allowed is not None and document_type not in allowed:
                coverage.append(
                    {"company_name": company.company_name, "symbol": company.nse_symbol,
                     "document_type": document_type, "required": False, "expected_periods": "",
                     "documents": 0, "distinct_periods": 0, "sources": "", "status": "excluded"}
                )
                continue
            matching = [entry for entry in own if entry["document_type"] == document_type]
            required = document_type == primary
            expected = years if document_type == "annual_report" and required else ""
            if document_type == "annual_report" and required:
                status = "complete" if len({x["reporting_period"] for x in matching}) >= years else "incomplete"
            elif required:
                status = "complete" if matching else "incomplete"
            else:
                status = "found" if matching else "not_found"
            coverage.append(
                {"company_name": company.company_name, "symbol": company.nse_symbol,
                 "document_type": document_type, "required": required, "expected_periods": expected,
                 "documents": len(matching), "distinct_periods": len({x["reporting_period"] for x in matching}),
                 "sources": ",".join(sorted({x["source"] for x in matching})), "status": status}
            )
    with (run_dir / "coverage.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(coverage[0]) if coverage else [])
        if coverage:
            writer.writeheader(); writer.writerows(coverage)
    annual_complete = all(row["status"] == "complete" for row in coverage if row["required"])
    summary = {
        "run_id": run_id, "created_at": _now(), "requested_companies": len(companies),
        "requested_annual_report_years": years, "downloaded_files": len(entries),
        "unique_files": len(hashes), "duplicate_files": sum(len(group) - 1 for group in hashes.values()),
        "download_errors": len(errors), "annual_report_coverage_complete": annual_complete,
        "ready_for_extraction": annual_complete and not errors,
        "run_folder": run_dir.resolve().as_posix(),
    }
    if allowed is not None:
        # Restricted-scope run: record the scope so later stages inherit it.
        summary["document_types"] = list(allowed)
        summary["required_document_type"] = primary
        summary["annual_report_coverage_complete"] = annual_complete if primary == "annual_report" else None
        summary["required_coverage_complete"] = annual_complete
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "companies.json").write_text(json.dumps([asdict(c) for c in companies], indent=2), encoding="utf-8")
    (store / "runs" / "LATEST").write_text(run_id, encoding="utf-8")
    return summary


def collect_documents(db: sqlite3.Connection, companies_file: Path, store: Path = DEFAULT_STORE,
                      years: int = 5, progress: Callable[[str], None] = print,
                      document_types: Iterable[str] | str | None = None) -> dict[str, Any]:
    if years < 1 or years > 10:
        raise ValueError("--years must be between 1 and 10")
    allowed = parse_document_types(document_types)
    companies = exact_companies(db, read_company_names(companies_file))
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    entries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    store.mkdir(parents=True, exist_ok=True)
    (store / "runs" / run_id / "input").mkdir(parents=True, exist_ok=True)
    (store / "runs" / run_id / "input" / companies_file.name).write_bytes(companies_file.read_bytes())
    session = http_session()
    try:
        for company in companies:
            try:
                _collect_nse(db, company, store, years, entries, errors, session, progress, allowed)
            except Exception as exc:
                errors.append({"company_name": company.company_name, "source": "nse", "error": str(exc)})
            for attempt in range(1, 4):
                try:
                    _collect_bse(db, company, store, years, entries, errors, progress, allowed)
                    break
                except Exception as exc:
                    if attempt == 3:
                        errors.append({"company_name": company.company_name, "source": "bse", "error": str(exc)})
                    else:
                        progress(f"BSE connection retry {attempt}/2 for {company.nse_symbol}")
                        time.sleep(attempt * 2)
    finally:
        session.close()
    return _write_run(store, run_id, companies, years, entries, errors, allowed)


def verify_run(store: Path = DEFAULT_STORE, run_id: str = "latest") -> dict[str, Any]:
    if run_id.lower() == "latest":
        marker = store / "runs" / "LATEST"
        if not marker.exists():
            raise ValueError("No completed collection run was found")
        run_id = marker.read_text(encoding="utf-8").strip()
    run_dir = store / "runs" / run_id
    manifest = run_dir / "manifest.jsonl"
    if not manifest.exists():
        raise ValueError(f"Run not found: {run_id}")
    failures = []
    checked = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line); checked += 1
        path = Path(entry["local_path"])
        if not path.exists():
            failures.append({"path": str(path), "error": "missing"}); continue
        content = path.read_bytes()
        if not content.startswith(b"%PDF-"):
            failures.append({"path": str(path), "error": "not_pdf"})
        elif _sha256_bytes(content) != entry["sha256"]:
            failures.append({"path": str(path), "error": "hash_mismatch"})
    coverage_rows = list(csv.DictReader((run_dir / "coverage.csv").open("r", encoding="utf-8-sig")))
    incomplete = [row for row in coverage_rows if row["required"].lower() == "true" and row["status"] != "complete"]
    result = {"run_id": run_id, "files_checked": checked, "file_failures": failures,
              "incomplete_required_coverage": incomplete,
              "passed": not failures and not incomplete}
    (run_dir / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
