from blacklitt_data.analysis.comparison import compare_paragraphs
from blacklitt_data.analysis.evaluation import evaluate
from blacklitt_data.analysis.red_flags import detect_red_flags
from blacklitt_data.analysis.orchestrator import _annual_reports
from blacklitt_data.analysis.full_statements import _heading_pairs, _parse_rows
from blacklitt_data.analysis.statements import FALLBACK_ROWS, _fallback_facts
import json


def test_paragraph_comparison_separates_changes_and_additions():
    old = ["Revenue increased because domestic volume expanded significantly during the full financial year."]
    new = [
        "Revenue increased because export volume expanded significantly during the full financial year.",
        "Management opened a second manufacturing facility and disclosed the capacity added during the year.",
    ]
    result = compare_paragraphs(old, new)
    assert len(result.changed) == 1
    assert len(result.added) == 1


def test_cash_conversion_red_flag_has_page_evidence():
    facts = [
        {"line_item": "Profit for the Year", "value_1": 100.0, "page": 120},
        {"line_item": "Net Cash from Operating Activities", "value_1": -20.0, "page": 127},
    ]
    flags = detect_red_flags(facts)
    assert flags[0]["rule_id"] == "RF-CF-001"
    assert {e["page"] for e in flags[0]["evidence"]} == {120, 127}


def test_scorecard_requires_citations_and_invariants():
    extraction = {
        "status": "ok",
        "facts": [{"line_item": "Revenue", "page": 10}],
        "summaries": {"profit_and_loss": {"rows_standardized": 1}},
    }
    score = evaluate(extraction, {"status": "ok", "ok": True, "counts": {"passed": 2, "failed": 0}}, [])
    assert score["hard_gate_passed"] is True
    assert score["ready_for_agent_analysis"] is True


def test_annual_report_selector_rejects_exchange_link_letters(tmp_path):
    rows = [
        {"document_type": "annual_report", "status": "downloaded", "symbol": "ABC",
         "reporting_period": "FY2025-26", "sha256": "real", "source": "nse"},
        {"document_type": "annual_report", "status": "downloaded", "symbol": "ABC",
         "reporting_period": "Published-2026", "sha256": "letter", "source": "bse"},
    ]
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    selected = _annual_reports(manifest, None)
    assert [row["sha256"] for row in selected] == ["real"]


def test_statement_fallback_prefers_complete_statement_pages(monkeypatch, tmp_path):
    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class Reader:
        def __init__(self, _path):
            self.pages = [
                Page("Balance Sheet\nTotal Assets 31 2026"),
                Page(
                    "Standalone Balance Sheet\n"
                    "Total Assets 1,000 900\nTotal Equity 600 550\n"
                    "Total Equity and Liabilities 1,000 900"
                ),
                Page(
                    "Standalone Statement of Profit and Loss\n"
                    "Revenue from operations 1 2,000 1,800\nProfit before tax 300 250\n"
                    "Total tax expense 60 50\nNet profit after tax 240 200"
                ),
                Page(
                    "Standalone Cash Flow Statement\n"
                    "Net cash generated from operating activities 200 180\n"
                    "Net cash used in investing activities (50) (40)\n"
                    "Net cash used in financing activities (100) (90)\n"
                    "Net increase/(decrease) in cash 50 50"
                ),
            ]

    monkeypatch.setattr("pypdf.PdfReader", Reader)
    facts = _fallback_facts(tmp_path / "report.pdf")
    values = {fact["line_item"]: fact for fact in facts}
    assert values["Total Assets"]["value_1"] == 1000
    assert values["Total Assets"]["page"] == 2
    assert values["Total Liabilities"]["value_1"] == 400
    assert values["Profit for the Year"]["value_1"] == 240
    assert values["Net Cash from Investing Activities"]["value_1"] == -50


def test_full_statement_rows_preserve_scope_detail_and_nil_values(tmp_path):
    text = (
        "Standalone Balance Sheet as at March 31, 2026\n"
        "Property, plant and equipment   2   9,354.83   9,155.12\n"
        "Trade payables   20   -   50.00\n"
        "Total assets   100,000.00   90,000.00"
    )
    assert _heading_pairs(text) == [("standalone", "balance_sheet")]
    assert _heading_pairs(
        "Notes to the Standalone Financial Statements: Statement of Cash Flows disclosure"
    ) == []

    rows = _parse_rows(
        text,
        scope="standalone",
        statement="balance_sheet",
        page=10,
        region=1,
        source_file=tmp_path / "report.pdf",
        standard_patterns=FALLBACK_ROWS,
    )
    by_label = {row["line_item"]: row for row in rows}
    assert by_label["Property, plant and equipment"]["value_1"] == 9354.83
    assert by_label["Trade payables"]["value_1"] is None
    assert by_label["Trade payables"]["value_2"] == 50
    assert by_label["Total assets"]["scope"] == "standalone"
