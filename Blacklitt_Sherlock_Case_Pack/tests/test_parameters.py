import json
import sqlite3
from pathlib import Path

import pytest
from openpyxl import load_workbook

from blacklitt_data.parameters.pipeline import build_parameter_layer
from blacklitt_data.parameters.observations import _calculated_financial_cards, _financial_search_cards
from blacklitt_data.parameters.comparison import peer_comparisons
from blacklitt_data.parameters.registry import applies_to, load_registry, validate_definition


def _definition(parameter_id, *, strategy, data_type, line_item=None, allowed_values=None):
    return {
        "parameter_id": parameter_id,
        "name": parameter_id.replace("_", " ").title(),
        "description": f"A sufficiently detailed description for {parameter_id}.",
        "applicability": {"sectors": ["Realty"], "subsectors": ["*"]},
        "category": "financial_statement" if strategy == "financial_statement" else "accounting_policy",
        "value_spec": {
            "data_type": data_type,
            "unit": "reported_currency" if data_type == "currency" else None,
            "allowed_values": allowed_values or [],
            "missing_statuses": ["not_disclosed", "not_applicable", "ambiguous", "review_required"],
        },
        "source_spec": {
            "strategy": strategy,
            "financial_line_item": line_item,
            "preferred_documents": ["annual_report"],
            "search_terms": ["revenue recognition", "transfer of control"] if strategy == "evidence_search" else [],
            "extraction_question": "When is revenue recognised?" if strategy == "evidence_search" else "",
            "evidence_required": True,
            "minimum_evidence_items": 1,
        },
        "comparison_spec": {
            "time_series": True, "peer": True, "norm": False,
            "peer_group": "subsector", "direction": "neutral", "norm_rule": None,
        },
        "quality_spec": {"minimum_confidence": 0.8, "human_review_when": ["low_confidence"]},
        "version": {
            "definition_version": "1.0.0", "status": "active",
            "effective_from": "FY2024-25", "owner": "test", "notes": "",
        },
    }


def test_categorical_definition_requires_dropdown_values():
    definition = _definition("policy_method", strategy="evidence_search", data_type="categorical")
    with pytest.raises(ValueError, match="allowed_values"):
        validate_definition(definition)


def test_supplied_auto_parameter_registry_is_valid_and_can_include_drafts():
    parameter_file = Path(__file__).parents[1] / "auto_parameters_v6_1.json"
    registry = load_registry(parameter_file, active_only=False)
    assert registry["registry_id"] == "blacklitt_auto_parameters"
    assert len(registry["parameters"]) == 57
    assert {item["version"]["status"] for item in registry["parameters"]} == {"draft"}
    assert {tuple(item["applicability"]["sectors"]) for item in registry["parameters"]} == {("Auto",)}


def test_supplied_realty_parameter_list_is_valid_and_can_include_drafts():
    parameter_file = Path(__file__).parents[1] / "realty_parameters_v6_1.json"
    registry = load_registry(parameter_file, active_only=False)
    assert registry["registry_id"] == "blacklitt_realty_parameters"
    assert len(registry["parameters"]) == 65
    assert {item["version"]["status"] for item in registry["parameters"]} == {"draft"}
    assert {tuple(item["applicability"]["sectors"]) for item in registry["parameters"]} == {("Realty",)}


def test_supplied_capital_goods_parameter_registry_is_valid_and_can_include_drafts():
    parameter_file = Path(__file__).parents[1] / "capital_goods_parameters_v6_1.json"
    registry = load_registry(parameter_file, active_only=False)
    assert registry["registry_id"] == "blacklitt_capital_goods_parameters"
    assert len(registry["parameters"]) == 54
    assert {item["version"]["status"] for item in registry["parameters"]} == {"draft"}
    assert {tuple(item["applicability"]["sectors"]) for item in registry["parameters"]} == {("Capital Goods",)}


def test_auto_taxonomy_matches_the_current_company_universe():
    definition = _definition("auto_policy", strategy="evidence_search", data_type="categorical", allowed_values=[
        {"code": "yes", "label": "Yes", "definition": "The policy applies."}
    ])
    definition["applicability"] = {
        "sectors": ["Auto"],
        "subsectors": ["component_maker", "passenger_vehicle_oem", "two_wheeler_oem"],
    }
    assert applies_to(definition, "Auto", "Automobile and Auto Components") is True
    assert applies_to(definition, "Auto", "Passenger Vehicle OEM") is True


def test_coarse_realty_taxonomy_is_conservative():
    definition = _definition("realty_policy", strategy="evidence_search", data_type="categorical", allowed_values=[
        {"code": "yes", "label": "Yes", "definition": "The policy applies."}
    ])
    definition["applicability"] = {"sectors": ["Realty"], "subsectors": ["residential_developer"]}
    assert applies_to(definition, "Realty", "Realty") is True
    definition["applicability"] = {"sectors": ["Realty"], "subsectors": ["reit"]}
    assert applies_to(definition, "Realty", "Realty") is False


def test_formula_parameter_creates_cited_review_card():
    definition = _definition(
        "warranty_ratio", strategy="financial_statement", data_type="percentage",
        line_item="Closing provision for warranty / prior-year revenue from operations",
    )
    definition["applicability"] = {"sectors": ["Auto"], "subsectors": ["all"]}
    companies = {
        "MARUTI": {
            "name": "Maruti Suzuki India Ltd.", "symbol": "MARUTI", "isin": "INE585B01010",
            "sector": "Auto", "subsector": "Automobile and Auto Components",
        }
    }
    chunks = [{
        "chunk_id": "chunk-1", "symbol": "MARUTI", "period": "FY2025-26",
        "document_type": "annual_report", "source_file": "report.pdf", "page": 100,
        "text": "The closing provision for warranty is disclosed in the provision movement.",
        "section": "Provisions",
    }]
    summary = {"analysis_run_id": "analysis-1", "results": [{"symbol": "MARUTI", "period": "FY2025-26"}]}
    cards = _financial_search_cards(definition, chunks, companies, summary, "1.0.0", [])
    assert len(cards) == 1
    assert cards[0]["status"] == "review_required"
    assert cards[0]["evidence"][0]["page"] == 100
    assert "derived_metric_calculation_required" in cards[0]["quality"]["review_reasons"]


def test_explicit_calculation_spec_is_calculated_locally_from_exact_rows():
    definition = _definition(
        "other_income_to_pbt", strategy="financial_statement", data_type="percentage",
        line_item="Other income / Profit before tax",
    )
    definition["applicability"] = {"sectors": ["Auto"], "subsectors": ["all"]}
    definition["calculation_spec"] = {
        "operation": "ratio", "multiplier": 100, "unit": "percentage",
        "inputs": [
            {"financial_line_item": "Other Income", "statement": "profit_and_loss"},
            {"financial_line_item": "Profit Before Tax", "statement": "profit_and_loss"},
        ],
    }
    company = {"CAL-001": {
        "name": "Quorin Cars Ltd", "symbol": "CAL-001", "isin": "CAL-001",
        "sector": "Auto", "subsector": "Passenger Vehicle OEM",
    }}
    facts = [
        {
            "fact_id": "other-income", "symbol": "CAL-001", "period": "FY2025-26", "scope": "consolidated",
            "statement": "profit_and_loss", "line_item": "Other Income", "standardized_line_item": "Other Income",
            "normalized_value_inr_crore": 25.0, "value_origin": "reported_current_period",
            "source_file": "report.pdf", "source_page": 12, "source_excerpt": "Other income 25",
        },
        {
            "fact_id": "pbt", "symbol": "CAL-001", "period": "FY2025-26", "scope": "consolidated",
            "statement": "profit_and_loss", "line_item": "Profit Before Tax", "standardized_line_item": "Profit Before Tax",
            "normalized_value_inr_crore": 100.0, "value_origin": "reported_current_period",
            "source_file": "report.pdf", "source_page": 12, "source_excerpt": "Profit before tax 100",
        },
    ]
    summary = {"analysis_run_id": "analysis-1", "results": [{"symbol": "CAL-001", "period": "FY2025-26"}]}
    cards = _calculated_financial_cards(definition, facts, company, summary, "1.0.0")
    assert len(cards) == 1
    assert cards[0]["status"] == "found"
    assert cards[0]["value"]["normalized_value"] == 25.0
    assert cards[0]["quality"]["requires_review"] is False


def test_raw_financial_values_are_not_used_for_peer_comparison():
    definitions = {"amount": {"comparison_spec": {"peer": True, "peer_group": "subsector"}}}
    observations = [
        {
            "card_id": "a", "parameter": {"id": "amount"}, "status": "found",
            "company": {"symbol": "A", "name": "A", "sector": "Auto", "subsector": "OEM"},
            "period": {"financial_year": "FY2025-26", "scope": "consolidated"},
            "value": {"reported_value": 100.0, "normalized_value": None, "normalized_code": None},
        },
        {
            "card_id": "b", "parameter": {"id": "amount"}, "status": "found",
            "company": {"symbol": "B", "name": "B", "sector": "Auto", "subsector": "OEM"},
            "period": {"financial_year": "FY2025-26", "scope": "consolidated"},
            "value": {"reported_value": 200.0, "normalized_value": None, "normalized_code": None},
        },
    ]
    assert peer_comparisons(observations, definitions) == []


def test_parameter_pipeline_builds_company_year_excels_cards_and_comparisons(tmp_path):
    analysis_store = tmp_path / "analysis_store"
    run = analysis_store / "runs" / "analysis_1"
    company_output = run / "companies" / "DLF" / "FY2025-26"
    (company_output / "document").mkdir(parents=True)
    (company_output / "statements").mkdir(parents=True)
    pages = [
        {
            "page": 10,
            "text": "Standalone Balance Sheet (` in lakhs)\nRevenue recognition policy\nRevenue is recognised at a point in time upon transfer of control.",
        },
        {
            "page": 11,
            "text": "Consolidated Balance Sheet (` in lakhs)",
        },
    ]
    (company_output / "document" / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    statements = {
        "status": "ok",
        "facts": [
            {
                "statement": "profit_and_loss", "line_item": "Revenue from Operations",
                "scope": "standalone",
                "value_1": 100.0, "value_2": 80.0, "page": 10,
                "raw_label": "Revenue from operations 100 80", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
            {
                "statement": "balance_sheet", "line_item": "Total Assets",
                "scope": "standalone",
                "value_1": 500.0, "value_2": 450.0, "page": 10,
                "raw_label": "Total assets 500 450", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
            {
                "statement": "cash_flow", "line_item": "Net Cash from Operating Activities",
                "scope": "standalone",
                "value_1": 40.0, "value_2": 35.0, "page": 10,
                "raw_label": "Net cash from operating activities 40 35", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
            {
                "statement": "profit_and_loss", "line_item": "Revenue from Operations",
                "scope": "consolidated",
                "value_1": 120.0, "value_2": 90.0, "page": 11,
                "raw_label": "Revenue from operations 120 90", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
            {
                "statement": "balance_sheet", "line_item": "Total Assets",
                "scope": "consolidated",
                "value_1": 600.0, "value_2": 520.0, "page": 11,
                "raw_label": "Total assets 600 520", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
            {
                "statement": "cash_flow", "line_item": "Net Cash from Operating Activities",
                "scope": "consolidated",
                "value_1": 50.0, "value_2": 42.0, "page": 11,
                "raw_label": "Net cash from operating activities 50 42", "match": "test",
                "source_file": str(tmp_path / "nse" / "DLF.pdf"),
            },
        ],
    }
    (company_output / "statements" / "statements.json").write_text(json.dumps(statements), encoding="utf-8")
    summary = {
        "analysis_run_id": "analysis_1", "ingestion_run": "ingestion_1",
        "results": [
            {
                "symbol": "DLF", "period": "FY2025-26", "source_pdf": str(tmp_path / "DLF.pdf"),
                "output": str(company_output),
                "scorecard": {"gates": {"accounting_invariants": True}},
            }
        ],
    }
    (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (analysis_store / "runs" / "LATEST").write_text("analysis_1", encoding="utf-8")

    universe = tmp_path / "universe.csv"
    universe.write_text(
        "sector,company_name,nse_symbol,isin,nse_industry_tag\n"
        "Realty,DLF Ltd.,DLF,INE271C01023,Developers\n",
        encoding="utf-8",
    )
    financial = _definition(
        "revenue_from_operations", strategy="financial_statement", data_type="currency",
        line_item="Revenue from Operations",
    )
    qualitative = _definition(
        "revenue_recognition_method", strategy="evidence_search", data_type="categorical",
        allowed_values=[
            {
                "code": "point_in_time", "label": "Point in time",
                "definition": "Revenue is recognised when control transfers.",
                "aliases": ["point in time", "transfer of control"],
            },
            {
                "code": "over_time", "label": "Over time",
                "definition": "Revenue is recognised over time.", "aliases": ["over time"],
            },
        ],
    )
    registry_file = tmp_path / "parameters.json"
    registry_file.write_text(
        json.dumps(
            {
                "registry_id": "test_registry", "registry_version": "1.0.0",
                "parameters": [financial, qualitative],
            }
        ),
        encoding="utf-8",
    )
    output_store = tmp_path / "parameter_store"
    document_store = tmp_path / "document_store"
    result = build_parameter_layer(
        parameter_file=registry_file, analysis_store=analysis_store,
        output_store=output_store, universe_file=universe, ingestion_store=document_store,
        document_scope="analyzed", progress=lambda _message: None,
    )

    assert result["counts"]["financial_facts"] == 12
    assert result["counts"]["observation_cards"] == 5
    assert result["counts"]["financial_cards_ready"] == 4
    assert result["counts"]["review_queue"] == 0
    assert result["counts"]["time_comparisons"] == 2
    assert result["counts"]["evidence_chunks"] >= 1
    current_workbook = (
        document_store / "companies" / "DLF" / "FY2025-26" / "financial_statements" / "nse"
        / "DLF_FY2025-26_financial_statements.xlsx"
    )
    assert current_workbook.exists()
    workbook = load_workbook(current_workbook, data_only=False)
    assert workbook.sheetnames == [
        "Standalone BS", "Standalone P&L", "Standalone CF",
        "Consolidated BS", "Consolidated P&L", "Consolidated CF",
    ]
    assert list(workbook["Standalone BS"].values) == [("Line Item", "Value"), ("Total Assets", 500)]
    assert list(workbook["Standalone P&L"].values) == [("Line Item", "Value"), ("Revenue from Operations", 100)]
    assert list(workbook["Standalone CF"].values) == [
        ("Line Item", "Value"), ("Net Cash from Operating Activities", 40)
    ]
    assert list(workbook["Consolidated BS"].values) == [("Line Item", "Value"), ("Total Assets", 600)]
    assert list(workbook["Consolidated P&L"].values) == [
        ("Line Item", "Value"), ("Revenue from Operations", 120)
    ]
    assert list(workbook["Consolidated CF"].values) == [
        ("Line Item", "Value"), ("Net Cash from Operating Activities", 50)
    ]

    cards_path = output_store / "runs" / result["parameter_run_id"] / "observations" / "observation_cards.jsonl"
    cards = [json.loads(line) for line in cards_path.read_text(encoding="utf-8").splitlines()]
    financial_card = next(
        card for card in cards
        if card["parameter"]["id"] == "revenue_from_operations"
        and card["period"]["financial_year"] == "FY2025-26"
        and card["period"]["scope"] == "standalone"
    )
    qualitative_card = next(card for card in cards if card["parameter"]["id"] == "revenue_recognition_method")
    assert financial_card["value"]["normalized_value"] == 1.0
    assert financial_card["value"]["unit"] == "INR crore"
    metadata = json.loads((document_store / "companies" / "DLF" / "company_metadata.json").read_text(encoding="utf-8"))
    assert metadata["sector_analysis_presentation"] == {"currency": "INR", "unit": "crore", "inr_per_unit": 10_000_000}
    assert qualitative_card["status"] == "found"
    assert qualitative_card["value"]["normalized_code"] == "point_in_time"

    database = Path(result["outputs"]["parameter_database"])
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 5
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "financial_facts" not in tables
