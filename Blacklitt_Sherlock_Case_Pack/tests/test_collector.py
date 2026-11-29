import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from blacklitt_data.catalog import connect
from blacklitt_data.collector import exact_companies, pdfs_from_download, read_company_names, verify_run


def _company_db(tmp_path: Path):
    db = connect(tmp_path / "catalog.sqlite3")
    db.execute(
        "INSERT INTO companies(isin,sector,company_name,nse_symbol,nse_industry_tag,updated_at) VALUES(?,?,?,?,?,?)",
        ("INE000A01001", "Auto", "Example Motors Ltd.", "EXAMPLE", "Auto", "now"),
    )
    db.commit()
    return db


def test_company_name_must_match_exactly(tmp_path):
    db = _company_db(tmp_path)
    try:
        assert exact_companies(db, ["Example Motors Ltd."])[0].nse_symbol == "EXAMPLE"
        with pytest.raises(ValueError, match="Exact company name not found"):
            exact_companies(db, ["Example Motors Limited"])
    finally:
        db.close()


def test_company_input_supports_text_and_csv(tmp_path):
    text_file = tmp_path / "names.txt"
    text_file.write_text("# note\nExample Motors Ltd.\n", encoding="utf-8")
    assert read_company_names(text_file) == ["Example Motors Ltd."]
    csv_file = tmp_path / "names.csv"
    csv_file.write_text("company_name\nExample Motors Ltd.\n", encoding="utf-8")
    assert read_company_names(csv_file) == ["Example Motors Ltd."]


def test_zip_download_extracts_only_valid_pdf(tmp_path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("folder/report.pdf", b"%PDF-1.4\ntest")
        archive.writestr("readme.txt", b"ignored")
    paths = pdfs_from_download(stream.getvalue(), tmp_path / "filing.zip")
    assert len(paths) == 1
    assert paths[0].read_bytes().startswith(b"%PDF-")


def test_verify_checks_hash_and_required_coverage(tmp_path):
    store = tmp_path / "store"
    run = store / "runs" / "run1"
    run.mkdir(parents=True)
    pdf = store / "companies" / "EXAMPLE" / "FY2024-25" / "annual_report" / "nse" / "report.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF-1.4\ntest")
    manifest = {"local_path": str(pdf), "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest()}
    (run / "manifest.jsonl").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    with (run / "coverage.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["required", "status"])
        writer.writeheader(); writer.writerow({"required": True, "status": "complete"})
    (store / "runs" / "LATEST").write_text("run1", encoding="utf-8")
    assert verify_run(store)["passed"] is True
