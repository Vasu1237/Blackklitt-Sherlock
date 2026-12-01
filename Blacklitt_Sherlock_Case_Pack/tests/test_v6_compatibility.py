import json
from pathlib import Path

import pytest

from blacklitt_data.parameters.registry import load_registry, validate_definition
from blacklitt_data.parameters.observations import _calculated_financial_cards, _eval_expression
from blacklitt_data.parameters.review import review_low_confidence_cards


ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("filename,expected", [
    ("auto_parameters_v6_1.json", 57),
    ("realty_parameters_v6_1.json", 65),
    ("capital_goods_parameters_v6_1.json", 54),
])
def test_v6_1_sector_registries_validate(filename, expected):
    registry = load_registry(ROOT / filename, active_only=False)
    assert registry["registry_version"] == "6.1.0"
    assert len(registry["parameters"]) == expected


def test_all_v6_calculation_modes_are_accepted():
    registries = [
        load_registry(ROOT / name, active_only=False)
        for name in ("auto_parameters_v6_1.json", "realty_parameters_v6_1.json", "capital_goods_parameters_v6_1.json")
    ]
    modes = {p["calculation_spec"]["mode"] for r in registries for p in r["parameters"]}
    assert modes == {"derived", "direct_extraction", "not_applicable"}


@pytest.mark.parametrize("operation,values,expected", [
    ("divide", [12, 3], 4),
    ("multiply", [2, 3, 4], 24),
    ("add", [2, 3, 4], 9),
    ("subtract", [20, 3, 2], 15),
])
def test_expression_tree_arithmetic(operation, values, expected):
    ids = [f"x{i}" for i in range(len(values))]
    expression = {"operation": operation, "arguments": [{"input": item} for item in ids]}
    assert _eval_expression(expression, dict(zip(ids, values)), "") == expected


def test_expression_tree_scale_factor_is_applied_by_calculation_engine():
    definition = {
        "parameter_id": "ratio", "name": "Ratio", "description": "Test ratio.",
        "applicability": {"sectors": ["Auto"], "subsectors": ["*"]},
        "category": "financial_statement",
        "value_spec": {"data_type": "percentage", "unit": "percent", "missing_statuses": ["not_disclosed"]},
        "source_spec": {"strategy": "financial_statement", "financial_line_item": "Ratio",
                        "preferred_documents": [], "evidence_required": True},
        "comparison_spec": {"time_series": False, "peer": False, "norm": False, "peer_group": "sector"},
        "quality_spec": {"minimum_confidence": 0.8, "human_review_when": []},
        "version": {"definition_version": "6.1.0", "status": "active", "effective_from": "FY2025-26"},
        "calculation_spec": {
            "mode": "derived", "engine": "expression_tree_v1",
            "inputs": [
                {"input_id": "a", "label": "Revenue", "source_search_terms": ["revenue"]},
                {"input_id": "b", "label": "Other Income", "source_search_terms": ["other income"]},
            ],
            "expression": {"operation": "divide", "arguments": [{"input": "b"}, {"input": "a"}]},
            "scale_factor": 100, "output_unit": "percent", "missing_input_status": "not_disclosed",
            "denominator_rule": "if_zero_or_negative_return_not_comparable", "guards": [], "aggregation": "none",
        },
    }
    companies = {"X": {"name": "X Ltd", "symbol": "X", "isin": "X", "sector": "Auto", "subsector": "OEM"}}
    facts = []
    for fid, label, value in [("f1", "Revenue", 200), ("f2", "Other Income", 10)]:
        facts.append({
            "fact_id": fid, "symbol": "X", "period": "FY2025-26", "scope": "consolidated",
            "statement": "profit_and_loss", "line_item": label, "standardized_line_item": label,
            "normalized_value_inr_crore": value, "value_origin": "reported_current_period",
            "source_file": "report.pdf", "source_page": 3, "source_excerpt": f"{label} {value}",
        })
    summary = {"analysis_run_id": "run", "results": [{"symbol": "X", "period": "FY2025-26"}]}
    cards = _calculated_financial_cards(definition, facts, companies, summary, "6.1.0")
    assert len(cards) == 1
    assert cards[0]["value"]["normalized_value"] == 5
    assert [
        (item["input_id"], item["fact_id"])
        for item in cards[0]["provenance"]["calculation"]["input_facts"]
    ] == [("a", "f1"), ("b", "f2")]
    assert cards[0]["provenance"]["calculation"]["input_facts"][0]["normalized_value_inr_crore"] == 200


@pytest.mark.parametrize("denominator", [0, -2])
def test_zero_or_negative_denominator_is_not_calculated(denominator):
    with pytest.raises(ZeroDivisionError):
        _eval_expression({"operation": "divide", "arguments": [{"input": "a"}, {"input": "b"}]},
                         {"a": 10, "b": denominator}, "if_zero_or_negative_return_not_comparable")


def test_missing_and_ambiguous_inputs_are_local_diagnostics():
    from blacklitt_data.parameters.observations import _resolve_calculation_input
    spec = {"input_id": "sales", "label": "Revenue", "source_search_terms": ["revenue"]}
    assert _resolve_calculation_input(spec, [], scope="consolidated")[1] == "missing"
    facts = [
        {"fact_id": "1", "scope": "consolidated", "normalized_value_inr_crore": 10,
         "value_origin": "reported_current_period", "line_item": "Revenue"},
        {"fact_id": "2", "scope": "consolidated", "normalized_value_inr_crore": 20,
         "value_origin": "reported_current_period", "line_item": "Revenue"},
    ]
    assert _resolve_calculation_input(spec, facts, scope="consolidated")[1] == "ambiguous"


def test_financial_processing_diagnostics_never_handoff_to_model():
    card = {
        "card_id": "c1", "company": {"symbol": "X"}, "period": {"financial_year": "FY2025-26"},
        "parameter": {"id": "p"}, "status": "review_required",
        "value": {"normalized_code": None, "raw_value": None},
        "quality": {"confidence": 0.1, "review_reasons": ["calculation_input_ambiguous"]},
        "evidence": [{"source_file": "r.pdf", "page": 1, "excerpt": "Evidence"}],
    }
    calls = []
    result = review_low_confidence_cards([card], {"p": {}}, generate_fn=lambda *a, **k: calls.append(a))
    assert result == []
    assert calls == []


def test_registry_rejects_unknown_expression_input():
    path = ROOT / "auto_parameters_v6_1.json"
    registry = json.loads(path.read_text())
    definition = next(p for p in registry["parameters"] if p["calculation_spec"]["mode"] == "derived")
    definition["calculation_spec"]["expression"] = {"input": "missing_id"}
    with pytest.raises(ValueError, match="unknown input"):
        validate_definition(definition)


def test_direct_extraction_and_not_applicable_use_normal_evidence_path():
    from blacklitt_data.parameters.observations import build_observations

    auto = load_registry(ROOT / "auto_parameters_v6_1.json", active_only=False)
    direct = next(p for p in auto["parameters"] if p["calculation_spec"]["mode"] == "direct_extraction")
    ordinary = next(p for p in auto["parameters"] if p["calculation_spec"]["mode"] == "not_applicable")
    company = {"X": {"name": "X Ltd", "symbol": "X", "isin": "X",
                     "sector": "Auto", "subsector": "Passenger Vehicle OEM"}}
    search_text = " ".join(
        term for definition in (direct, ordinary)
        for term in definition["source_spec"].get("search_terms", [])
    )
    chunk = {
        "chunk_id": "c1", "symbol": "X", "period": "FY2025-26",
        "document_type": "annual_report", "source_file": "report.pdf",
        "page": 8, "text": search_text + " Useful life of tooling is stated in the accounting policy.",
        "section": "Accounting policies",
    }
    summary = {"analysis_run_id": "run", "results": [{"symbol": "X", "period": "FY2025-26"}]}
    registry = {**auto, "parameters": [direct, ordinary]}
    cards = build_observations(registry, summary, company, [chunk], [])
    assert {card["parameter"]["id"] for card in cards} == {
        direct["parameter_id"], ordinary["parameter_id"]
    }
    assert all(card["evidence"] for card in cards)
