from pathlib import Path

from blacklitt_data.catalog import DocumentRecord, connect, load_companies, status_summary, upsert_document


def test_catalog_loads_universe_and_upserts_document(tmp_path: Path):
    universe = tmp_path / "companies.csv"
    universe.write_text(
        "sector,company_name,nse_symbol,isin,nse_industry_tag\n"
        "Auto,Example Motors Ltd.,EXAMPLE,INE000000001,Automobile and Auto Components\n",
        encoding="utf-8",
    )
    db = connect(tmp_path / "catalog.sqlite3")
    assert load_companies(db, universe) == 1
    record = DocumentRecord(
        isin="INE000000001",
        source="bse",
        source_record_id="NEWS-1",
        document_type="annual-reports",
        title="Annual Report FY2025",
        source_url="https://example.test/report.pdf",
        status="listed_not_downloaded",
    )
    upsert_document(db, record)
    upsert_document(db, record)
    summary = status_summary(db)
    assert summary["companies"] == 1
    assert summary["documents"] == 1


def test_universe_is_idempotent(tmp_path: Path):
    universe = tmp_path / "companies.csv"
    universe.write_text(
        "sector,company_name,nse_symbol,isin,nse_industry_tag\n"
        "Realty,Example Realty Ltd.,EXREAL,INE000000002,Realty\n",
        encoding="utf-8",
    )
    db = connect(tmp_path / "catalog.sqlite3")
    load_companies(db, universe)
    load_companies(db, universe)
    assert status_summary(db)["companies"] == 1

