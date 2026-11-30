import hashlib
import json
from pathlib import Path

from blacklitt_data.cli import parser
from blacklitt_data.collector import Company
from blacklitt_data.staging import (
    AUDIT_QUALIFICATION_IMPACT,
    _collect_nse,
    _impact_text_is_substantive,
    _is_candidate,
    is_audit_qualification_impact,
    verify_staged_run,
)


def test_audit_qualification_statement_match_is_specific():
    assert is_audit_qualification_impact("Statement on Impact of Audit Qualifications")
    assert is_audit_qualification_impact("Statement on modified opinion")
    assert not is_audit_qualification_impact("Audited financial results with unmodified opinion")


def test_template_heading_marked_not_applicable_is_not_staged():
    assert not _impact_text_is_substantive(
        "Statement on Impact of Audit Qualifications for annual filing - Not Applicable"
    )


def test_only_annual_results_are_content_scanned():
    assert _is_candidate("Audited Financial Results for the year ended March 31, 2026")
    assert _is_candidate("Statement on Impact of Audit Qualifications")
    assert not _is_candidate("Unaudited financial results for quarter ended December 31, 2025")
    assert _impact_text_is_substantive(
        "Statement on Impact of Audit Qualifications. Details of Audit Qualification: inventory "
        "could not be verified. Type of Audit Qualification: Qualified Opinion. "
        "Management's Views: the matter is under review."
    )


def test_staged_source_cli_is_explicit():
    args = parser().parse_args(
        [
            "stage-source", "--source", AUDIT_QUALIFICATION_IMPACT,
            "--companies-file", "input/company_names.txt",
        ]
    )
    assert args.output == Path("source_staging")
    assert args.source == AUDIT_QUALIFICATION_IMPACT
    assert args.bse_timeout == 180


def test_nse_staging_writes_only_to_isolated_store(monkeypatch, tmp_path):
    company = Company(
        isin="INE271C01023", company_name="DLF Ltd.", nse_symbol="DLF", sector="Realty"
    )
    pdf = b"%PDF-1.4\n%%EOF\n"

    def fake_json(_session, _url, _params):
        return [{
            "attchmntFile": "https://example.test/impact.pdf",
            "attchmntText": "Statement on Impact of Audit Qualifications",
            "desc": "Financial Results",
            "seq_id": "123",
            "an_dt": "30-Nov-2026",
        }]

    class Response:
        content = pdf

        def raise_for_status(self):
            return None

    class Session:
        def get(self, _url, timeout):
            assert timeout == 90
            return Response()

    monkeypatch.setattr("blacklitt_data.staging._json", fake_json)
    entries, errors = [], []
    _collect_nse(
        company, store=tmp_path / "source_staging", years=1,
        entries=entries, errors=errors, session=Session(), progress=lambda _message: None,
    )
    assert errors == []
    assert len(entries) == 1
    assert entries[0]["downstream_enabled"] is False
    assert "source_staging" in entries[0]["local_path"]
    assert not (tmp_path / "document_store").exists()


def test_staged_verification_checks_hash_and_isolation(tmp_path):
    store = tmp_path / "source_staging"
    run = store / "runs" / "run-1"
    run.mkdir(parents=True)
    pdf = store / AUDIT_QUALIFICATION_IMPACT / "companies" / "DLF" / "FY2025-26" / "nse" / "impact.pdf"
    pdf.parent.mkdir(parents=True)
    content = b"%PDF-1.4\n%%EOF\n"
    pdf.write_bytes(content)
    entry = {
        "local_path": str(pdf),
        "sha256": hashlib.sha256(content).hexdigest(),
        "downstream_enabled": False,
    }
    (run / "manifest.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    (run / "errors.jsonl").write_text("", encoding="utf-8")
    (store / "runs" / "LATEST").write_text("run-1", encoding="utf-8")
    result = verify_staged_run(store)
    assert result == {
        "run_id": "run-1", "files_checked": 1, "file_failures": [],
        "collection_errors": [], "passed": True,
    }
