from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


DATA_TYPES = {"categorical", "number", "percentage", "currency", "boolean", "date", "text"}
STRATEGIES = {"financial_statement", "evidence_search", "external_data"}
CATEGORIES = {
    "financial_statement", "accounting_policy", "operating_metric", "auditor",
    "governance", "litigation", "external_data",
}
MISSING_STATUSES = {"not_disclosed", "not_applicable", "ambiguous", "review_required"}
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def _required(obj: dict[str, Any], fields: set[str], where: str) -> None:
    missing = sorted(fields - obj.keys())
    if missing:
        raise ValueError(f"{where} is missing required fields: {', '.join(missing)}")


def validate_definition(definition: dict[str, Any]) -> None:
    _required(
        definition,
        {"parameter_id", "name", "description", "applicability", "category", "value_spec",
         "source_spec", "comparison_spec", "quality_spec", "version"},
        "parameter definition",
    )
    parameter_id = str(definition["parameter_id"])
    if not ID_PATTERN.fullmatch(parameter_id):
        raise ValueError(f"Invalid parameter_id: {parameter_id}")
    if definition["category"] not in CATEGORIES:
        raise ValueError(f"{parameter_id}: invalid category {definition['category']}")

    applicability = definition["applicability"]
    _required(applicability, {"sectors", "subsectors"}, f"{parameter_id}.applicability")
    if not applicability["sectors"] or not applicability["subsectors"]:
        raise ValueError(f"{parameter_id}: sectors and subsectors cannot be empty")

    value_spec = definition["value_spec"]
    _required(value_spec, {"data_type", "missing_statuses"}, f"{parameter_id}.value_spec")
    data_type = value_spec["data_type"]
    if data_type not in DATA_TYPES:
        raise ValueError(f"{parameter_id}: invalid data_type {data_type}")
    invalid_statuses = set(value_spec["missing_statuses"]) - MISSING_STATUSES
    if invalid_statuses:
        raise ValueError(f"{parameter_id}: invalid missing statuses {sorted(invalid_statuses)}")
    allowed = value_spec.get("allowed_values", [])
    if data_type == "categorical" and not allowed:
        raise ValueError(f"{parameter_id}: categorical parameters require allowed_values")
    codes = [item.get("code") for item in allowed]
    if len(codes) != len(set(codes)) or any(not code for code in codes):
        raise ValueError(f"{parameter_id}: allowed value codes must be present and unique")

    source_spec = definition["source_spec"]
    _required(source_spec, {"strategy", "preferred_documents", "evidence_required"}, f"{parameter_id}.source_spec")
    strategy = source_spec["strategy"]
    if strategy not in STRATEGIES:
        raise ValueError(f"{parameter_id}: invalid source strategy {strategy}")
    if strategy == "financial_statement" and not source_spec.get("financial_line_item"):
        raise ValueError(f"{parameter_id}: financial_statement strategy requires financial_line_item")
    if strategy == "evidence_search":
        if not source_spec.get("search_terms") or not source_spec.get("extraction_question"):
            raise ValueError(f"{parameter_id}: evidence_search requires search_terms and extraction_question")

    calculation = definition.get("calculation_spec") or source_spec.get("calculation_spec")
    if calculation is not None:
        if not isinstance(calculation, dict):
            raise ValueError(f"{parameter_id}: calculation_spec must be an object")
        if calculation.get("operation") not in {"add", "subtract", "multiply", "divide", "ratio"}:
            raise ValueError(f"{parameter_id}: calculation_spec has an invalid operation")
        inputs = calculation.get("inputs")
        if not isinstance(inputs, list) or len(inputs) < 2:
            raise ValueError(f"{parameter_id}: calculation_spec needs at least two inputs")
        if any(not isinstance(item, dict) or not item.get("financial_line_item") for item in inputs):
            raise ValueError(f"{parameter_id}: each calculation input needs financial_line_item")

    comparison = definition["comparison_spec"]
    _required(comparison, {"time_series", "peer", "norm", "peer_group"}, f"{parameter_id}.comparison_spec")
    if comparison["norm"] and not comparison.get("norm_rule"):
        raise ValueError(f"{parameter_id}: norm comparison requires norm_rule")

    quality = definition["quality_spec"]
    _required(quality, {"minimum_confidence", "human_review_when"}, f"{parameter_id}.quality_spec")
    if not 0 <= float(quality["minimum_confidence"]) <= 1:
        raise ValueError(f"{parameter_id}: minimum_confidence must be between 0 and 1")

    version = definition["version"]
    _required(version, {"definition_version", "status", "effective_from"}, f"{parameter_id}.version")
    if version["status"] not in {"draft", "active", "retired"}:
        raise ValueError(f"{parameter_id}: invalid definition status")


def load_registry(path: Path, active_only: bool = True) -> dict[str, Any]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(loaded, list):
        registry = {
            "registry_id": f"{path.stem}_registry",
            "registry_version": "1.0.0",
            "description": f"Parameter definitions loaded from {path.name}.",
            "parameters": loaded,
        }
    elif isinstance(loaded, dict):
        registry = loaded
    else:
        raise ValueError("parameter registry must be a JSON object or a list of definitions")
    _required(registry, {"registry_id", "registry_version", "parameters"}, "parameter registry")
    ids: set[str] = set()
    selected = []
    for definition in registry["parameters"]:
        validate_definition(definition)
        parameter_id = definition["parameter_id"]
        if parameter_id in ids:
            raise ValueError(f"Duplicate parameter_id: {parameter_id}")
        ids.add(parameter_id)
        if not active_only or definition["version"]["status"] == "active":
            selected.append(definition)
    if not selected:
        suffix = "; use --include-drafts to test draft cards" if active_only else ""
        raise ValueError(f"No parameter definitions were selected{suffix}")
    return {**registry, "parameters": selected}


def applies_to(definition: dict[str, Any], sector: str, subsector: str) -> bool:
    applicability = definition["applicability"]
    sectors = {str(value).casefold() for value in applicability["sectors"]}
    subsectors = {str(value).casefold() for value in applicability["subsectors"]}
    sector_match = bool({"*", "all"} & sectors) or sector.casefold() in sectors
    subsector_match = bool({"*", "all"} & subsectors) or subsector.casefold() in subsectors
    normalized_subsector = re.sub(r"[^a-z0-9]+", "_", subsector.casefold()).strip("_")
    auto_groups = {"component_maker", "passenger_vehicle_oem", "two_wheeler_oem"}
    if (
        sector.casefold() == "auto"
        and normalized_subsector == "automobile_and_auto_components"
        and auto_groups.issubset(subsectors)
    ):
        subsector_match = True
    if sector.casefold() == "realty" and subsector.casefold() == "realty":
        subsector_match = "residential_developer" in subsectors
    if sector.casefold() == "auto" and normalized_subsector in auto_groups:
        subsector_match = normalized_subsector in subsectors or bool({"*", "all"} & subsectors)
    return sector_match and subsector_match
