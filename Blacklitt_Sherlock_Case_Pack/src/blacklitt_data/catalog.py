from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS companies (
    isin TEXT PRIMARY KEY,
    sector TEXT NOT NULL,
    company_name TEXT NOT NULL,
    nse_symbol TEXT NOT NULL UNIQUE,
    nse_industry_tag TEXT,
    bse_scrip_code TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    document_id INTEGER PRIMARY KEY AUTOINCREMENT,
    isin TEXT NOT NULL REFERENCES companies(isin),
    source TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    document_type TEXT NOT NULL,
    title TEXT NOT NULL,
    published_at TEXT,
    reporting_period TEXT,
    source_url TEXT NOT NULL,
    local_path TEXT,
    sha256 TEXT,
    fetched_at TEXT NOT NULL,
    status TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(source, source_record_id)
);

CREATE INDEX IF NOT EXISTS idx_documents_company_type
ON documents(isin, document_type, published_at);

CREATE TABLE IF NOT EXISTS fetch_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL,
    requested_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}'
);
"""


@dataclass(frozen=True)
class DocumentRecord:
    isin: str
    source: str
    source_record_id: str
    document_type: str
    title: str
    source_url: str
    status: str
    published_at: str | None = None
    reporting_period: str | None = None
    local_path: str | None = None
    sha256: str | None = None
    metadata: dict[str, Any] | None = None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_companies(db: sqlite3.Connection, universe_csv: Path) -> int:
    now = utc_now()
    rows = []
    with universe_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            rows.append(
                (
                    row["isin"].strip(),
                    row["sector"].strip(),
                    row["company_name"].strip(),
                    row["nse_symbol"].strip(),
                    row.get("nse_industry_tag", "").strip(),
                    now,
                )
            )
    db.executemany(
        """
        INSERT INTO companies
            (isin, sector, company_name, nse_symbol, nse_industry_tag, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(isin) DO UPDATE SET
            sector=excluded.sector,
            company_name=excluded.company_name,
            nse_symbol=excluded.nse_symbol,
            nse_industry_tag=excluded.nse_industry_tag,
            updated_at=excluded.updated_at
        """,
        rows,
    )
    db.commit()
    return len(rows)


def selected_companies(
    db: sqlite3.Connection, symbols: Iterable[str] | None = None
) -> list[sqlite3.Row]:
    wanted = [s.strip().upper() for s in symbols or [] if s.strip()]
    if not wanted:
        return list(db.execute("SELECT * FROM companies ORDER BY sector, company_name"))
    placeholders = ",".join("?" for _ in wanted)
    return list(
        db.execute(
            f"SELECT * FROM companies WHERE UPPER(nse_symbol) IN ({placeholders}) "
            "ORDER BY sector, company_name",
            wanted,
        )
    )


def set_bse_code(db: sqlite3.Connection, isin: str, code: str) -> None:
    db.execute(
        "UPDATE companies SET bse_scrip_code=?, updated_at=? WHERE isin=?",
        (code, utc_now(), isin),
    )
    db.commit()


def upsert_document(db: sqlite3.Connection, record: DocumentRecord) -> None:
    db.execute(
        """
        INSERT INTO documents (
            isin, source, source_record_id, document_type, title,
            published_at, reporting_period, source_url, local_path, sha256,
            fetched_at, status, metadata_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source, source_record_id) DO UPDATE SET
            isin=excluded.isin,
            document_type=excluded.document_type,
            title=excluded.title,
            published_at=excluded.published_at,
            reporting_period=excluded.reporting_period,
            source_url=excluded.source_url,
            local_path=excluded.local_path,
            sha256=excluded.sha256,
            fetched_at=excluded.fetched_at,
            status=excluded.status,
            metadata_json=excluded.metadata_json
        """,
        (
            record.isin,
            record.source,
            record.source_record_id,
            record.document_type,
            record.title,
            record.published_at,
            record.reporting_period,
            record.source_url,
            record.local_path,
            record.sha256,
            utc_now(),
            record.status,
            json.dumps(record.metadata or {}, sort_keys=True),
        ),
    )
    db.commit()


def start_run(db: sqlite3.Connection, source: str, requested: dict[str, Any]) -> int:
    cursor = db.execute(
        "INSERT INTO fetch_runs(source, started_at, status, requested_json) VALUES (?, ?, ?, ?)",
        (source, utc_now(), "running", json.dumps(requested, sort_keys=True)),
    )
    db.commit()
    return int(cursor.lastrowid)


def finish_run(
    db: sqlite3.Connection, run_id: int, status: str, result: dict[str, Any]
) -> None:
    db.execute(
        "UPDATE fetch_runs SET completed_at=?, status=?, result_json=? WHERE run_id=?",
        (utc_now(), status, json.dumps(result, sort_keys=True), run_id),
    )
    db.commit()


def status_summary(db: sqlite3.Connection) -> dict[str, Any]:
    return {
        "companies": db.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
        "documents": db.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
        "by_source": [
            dict(row)
            for row in db.execute(
                "SELECT source, status, COUNT(*) AS count FROM documents "
                "GROUP BY source, status ORDER BY source, status"
            )
        ],
    }

