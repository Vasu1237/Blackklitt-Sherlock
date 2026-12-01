"""Rules for safe, repeatable financial-statement processing."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any


DEFAULT_RULES_PATH = Path("config/financial_processing_rules.json")
DEFAULT_RULES: dict[str, Any] = {
    "schema_version": "1.0",
    "sector_analysis_presentation": {"currency": "INR", "unit": "crore", "inr_per_unit": 10_000_000},
    "scope_resolution": {"default_when_unlabelled": "consolidated"},
}


def load_financial_processing_rules(path: Path = DEFAULT_RULES_PATH) -> dict[str, Any]:
    """Load the editable financial-processing policy and validate its essentials."""
    rules = deepcopy(DEFAULT_RULES)
    if path.exists():
        supplied = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(supplied, dict):
            raise ValueError("Financial processing rules must be a JSON object")
        rules.update(supplied)
    presentation = rules.get("sector_analysis_presentation", {})
    if presentation.get("currency") != "INR" or presentation.get("unit") != "crore":
        raise ValueError("The common sector presentation must be INR crore")
    if float(presentation.get("inr_per_unit", 0)) != 10_000_000:
        raise ValueError("INR crore must use 10,000,000 INR per unit")
    default_scope = rules.get("scope_resolution", {}).get("default_when_unlabelled")
    if default_scope not in {"standalone", "consolidated"}:
        raise ValueError("scope_resolution.default_when_unlabelled must be standalone or consolidated")
    return rules


def resolved_scope(reported_scope: str, *, default_scope: str) -> tuple[str, str]:
    """Return scope and how it was determined; never silently invent a label."""
    if reported_scope in {"standalone", "consolidated", "mixed"}:
        return reported_scope, "reported_or_detected"
    return default_scope, f"assumed_{default_scope}"


def normalised_inr_crore(
    value: float | None, *, currency: str, unit: str, multiplier: float | None,
) -> tuple[float | None, str]:
    """Normalise only proven INR scales; unsafe values stay raw and un-compared."""
    if value is None:
        return None, "reported_value_missing"
    if currency != "INR":
        return None, "foreign_currency_pending"
    if unit == "unknown" or multiplier is None:
        return None, "unit_unresolved"
    return value * multiplier / 10_000_000, "normalised_to_inr_crore"
