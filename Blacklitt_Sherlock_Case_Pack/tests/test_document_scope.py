"""Opt-in document-category scope: default behaviour unchanged, restricted runs enforced end to end."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from blacklitt_data.analysis.orchestrator import _select_documents, analyze_ingestion_run
from blacklitt_data.classification import DOCUMENT_TYPES, parse_document_types
from blacklitt_data.collector import Company, _write_run, verify_run
from blacklitt_data.parameters.evidence import build_evidence_chunks
from blacklitt_data.parameters.pipeline import build_parameter_layer

PACK = Path(__file__).resolve().parents[1]
SCOPE = ("financial_results", "auditor_change")


def _minimal_pdf(text: str, path: Path) -> Path:
    """Write a one-page PDF with extractable text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def _entry(pdf: Path, document_type: str, sha: str, *, source="nse", period="Published-2026", symbol="DIACABS"):
    return {
        "symbol": symbol, "isin": "INE989C01038", "company_name": "Diamond Power Infrastructure Ltd.",
        "document_type": document_type, "status": "downloaded", "source": source, "sha256": sha,
        "reporting_period": period, "local_path": str(pdf), "source_record_id": f"{source}-{sha}",
        "title": f"{document_type} filing", "published_at": "2026-02-01",
    }


# ---------------------------------------------------------------- parsing

def test_parse_document_types_validates_and_defaults_to_unrestricted():
    assert parse_document_types(None) is None
    assert parse_document_types("") is None
    assert parse_document_types(",".join(DOCUMENT_TYPES)) is None  # every category == no restriction
    assert parse_document_types("auditor_change, financial_results") == SCOPE  # canonical order
    with pytest.raises(ValueError, match="Unknown document type"):
        parse_document_types("financial_results,balance_sheets")


# ------------------------------------------------------------- collection

def _coverage(run_dir: Path) -> dict[str, dict[str, str]]:
    with (run_dir / "coverage.csv").open(encoding="utf-8-sig") as stream:
        return {row["document_type"]: row for row in csv.DictReader(stream)}


def _company() -> Company:
    return Company(isin="INE989C01038", company_name="Diamond Power Infrastructure Ltd.",
                   nse_symbol="DIACABS", sector="Capital Goods")


def test_unrestricted_run_keeps_original_coverage_rules(tmp_path):
    pdf = _minimal_pdf("annual", tmp_path / "ar.pdf")
    entries = [_entry(pdf, "annual_report", "a1", period="FY2025-26")]
    summary = _write_run(tmp_path, "r1", [_company()], 1, entries, [])
    rows = _coverage(tmp_path / "runs" / "r1")
    assert rows["annual_report"]["required"] == "True" and rows["annual_report"]["status"] == "complete"
    assert rows["financial_results"]["status"] == "not_found"
    assert summary["ready_for_extraction"] is True
    assert "document_types" not in summary  # unchanged summary shape


def test_restricted_run_requires_financial_results_not_annual_reports(tmp_path):
    pdf = _minimal_pdf("results", tmp_path / "fr.pdf")
    with_results = _write_run(tmp_path, "r1", [_company()], 5, [_entry(pdf, "financial_results", "f1")], [], SCOPE)
    rows = _coverage(tmp_path / "runs" / "r1")
    assert rows["annual_report"]["status"] == "excluded"
    assert rows["credit_rating"]["status"] == "excluded"
    assert rows["financial_results"]["required"] == "True" and rows["financial_results"]["status"] == "complete"
    assert rows["auditor_change"]["status"] == "not_found"  # optional, so not a failure
    assert with_results["document_types"] == list(SCOPE)
    assert with_results["annual_report_coverage_complete"] is None
    assert with_results["ready_for_extraction"] is True

    empty = _write_run(tmp_path, "r2", [_company()], 5, [], [], SCOPE)
    assert empty["ready_for_extraction"] is False  # readiness is never vacuous


def test_verify_passes_for_restricted_run(tmp_path):
    pdf = _minimal_pdf("results", tmp_path / "companies" / "DIACABS" / "fr.pdf")
    entry = _entry(pdf, "financial_results", "ignored")
    import hashlib
    entry["sha256"] = hashlib.sha256(pdf.read_bytes()).hexdigest()
    _write_run(tmp_path, "r1", [_company()], 5, [entry], [], SCOPE)
    (tmp_path / "runs" / "LATEST").write_text("r1", encoding="utf-8")
    assert verify_run(tmp_path)["passed"] is True


# --------------------------------------------------------------- analysis

def test_select_documents_dedupes_by_hash_prefers_nse_and_honours_scope(tmp_path):
    pdf = _minimal_pdf("x", tmp_path / "x.pdf")
    rows = [
        _entry(pdf, "financial_results", "same", source="bse"),
        _entry(pdf, "financial_results", "same", source="nse"),
        _entry(pdf, "auditor_change", "aud"),
        _entry(pdf, "credit_rating", "rating"),
        _entry(pdf, "financial_results", "other-company", symbol="ABC"),
    ]
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    picked = _select_documents(manifest, "DIACABS", SCOPE)
    assert [(p["document_type"], p["sha256"], p["source"]) for p in picked] == [
        ("auditor_change", "aud", "nse"), ("financial_results", "same", "nse"),
    ]


def _restricted_ingestion(tmp_path: Path) -> Path:
    store = tmp_path / "document_store"
    run = store / "runs" / "r1"
    run.mkdir(parents=True)
    fr = _minimal_pdf("Limited review report. Basis for qualified conclusion.", store / "fr.pdf")
    aud = _minimal_pdf("Intimation of change of statutory auditor.", store / "aud.pdf")
    excluded = _minimal_pdf("Investor presentation slides.", store / "ip.pdf")
    rows = [
        _entry(fr, "financial_results", "fr1"), _entry(aud, "auditor_change", "au1"),
        _entry(excluded, "investor_presentation", "ip1"),
    ]
    (run / "manifest.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    (run / "summary.json").write_text(json.dumps({"document_types": list(SCOPE)}), encoding="utf-8")
    (store / "runs" / "LATEST").write_text("r1", encoding="utf-8")
    return store


def test_analyze_inherits_scope_and_reads_only_permitted_documents(tmp_path):
    store = _restricted_ingestion(tmp_path)
    out = tmp_path / "analysis_store"
    summary = analyze_ingestion_run(
        ingestion_store=store, output_store=out, use_docling=False, progress=lambda _m: None,
    )
    assert summary["document_types"] == list(SCOPE)
    assert summary["results"] == [] and summary["annual_reports_analyzed"] == 0
    assert {d["document_type"] for d in summary["documents"]} == set(SCOPE)  # presentation never read
    assert summary["documents_failed"] == 0
    for record in summary["documents"]:
        pages = json.loads((Path(record["output"]) / "document" / "pages.json").read_text(encoding="utf-8"))
        assert pages[0]["page"] == 1 and pages[0]["text"]  # page-cited ledger written


def test_analyze_with_nothing_in_scope_raises(tmp_path):
    store = _restricted_ingestion(tmp_path)
    with pytest.raises(ValueError, match="No downloaded documents found"):
        analyze_ingestion_run(
            ingestion_store=store, output_store=tmp_path / "a", document_types="credit_rating",
            use_docling=False, progress=lambda _m: None,
        )


# ---------------------------------------------------------- parameterize

def test_evidence_uses_page_ledger_and_filters_by_scope(tmp_path):
    store = _restricted_ingestion(tmp_path)
    summary = analyze_ingestion_run(
        ingestion_store=store, output_store=tmp_path / "analysis_store", use_docling=False,
        progress=lambda _m: None,
    )
    companies = {"DIACABS": {"name": "Diamond Power", "symbol": "DIACABS", "isin": "x",
                             "sector": "Capital Goods", "subsector": "Capital Goods"}}
    everything = build_evidence_chunks(summary, companies, document_scope="analyzed")
    assert {c["document_type"] for c in everything} == set(SCOPE)
    only_auditor = build_evidence_chunks(
        summary, companies, document_scope="analyzed", document_types=("auditor_change",),
    )
    assert {c["document_type"] for c in only_auditor} == {"auditor_change"}
    # 'all' scope must not re-extract an excluded category from the manifest
    scanned = build_evidence_chunks(
        summary, companies, document_scope="all", ingestion_store=store, document_types=SCOPE,
    )
    assert "investor_presentation" not in {c["document_type"] for c in scanned}
    assert len(scanned) == len(everything)  # nothing indexed twice


def test_parameterize_restricted_run_indexes_evidence_and_leaves_registry_untouched(tmp_path):
    store = _restricted_ingestion(tmp_path)
    analysis = analyze_ingestion_run(
        ingestion_store=store, output_store=tmp_path / "analysis_store", use_docling=False,
        progress=lambda _m: None,
    )
    registry = PACK / "capital_goods_parameters_v6_1.json"
    before = registry.read_bytes()
    summary = build_parameter_layer(
        parameter_file=registry, analysis_store=tmp_path / "analysis_store",
        analysis_run_id=analysis["analysis_run_id"], output_store=tmp_path / "parameter_store",
        universe_file=PACK / "company_universe.csv", ingestion_store=store,
        document_scope="all", include_drafts=True, sector_filter="Capital Goods",
        financial_rules_file=PACK / "config" / "financial_processing_rules.json",
        progress=lambda _m: None,
    )
    assert summary["document_types"] == list(SCOPE)  # inherited from the analysis run
    assert summary["counts"]["evidence_chunks"] > 0
    assert summary["counts"]["financial_facts"] == 0  # annual-report facts are out of scope
    assert summary["counts"]["observation_cards"] == 0
    assert registry.read_bytes() == before
