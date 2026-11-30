"""Confidence-gated review handoff for evidence-backed observation cards."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Callable

from ..gemini import DEFAULT_MODEL, GeminiError, generate


DEFAULT_CONFIDENCE_THRESHOLD = 0.72


def _eligible(card: dict[str, Any], threshold: float) -> bool:
    return (
        card["status"] == "review_required"
        and bool(card["evidence"])
        and float(card["quality"]["confidence"]) < threshold
    )


def _prompt(card: dict[str, Any], definition: dict[str, Any]) -> str:
    options = [
        {"code": item["code"], "label": item["label"], "definition": item.get("definition", "")}
        for item in definition["value_spec"].get("allowed_values", [])
    ]
    evidence = [
        {
            "source_file": item["source_file"], "page": item["page"],
            "excerpt": item["excerpt"][:700],
        }
        for item in card["evidence"][:3]
    ]
    return (
        "Review this evidence-only accounting observation. Do not add facts not present in the excerpts. "
        "State whether the proposed value is supported, ambiguous, or unsupported, and cite the supplied page number.\n\n"
        f"Parameter: {definition['name']}\nQuestion: {definition['source_spec'].get('extraction_question', '')}\n"
        f"Allowed values: {options}\nCurrent card value: {card['value'].get('normalized_code') or card['value'].get('raw_value')}\n"
        f"Evidence: {evidence}"
    )


def review_low_confidence_cards(
    cards: list[dict[str, Any]], definitions: dict[str, dict[str, Any]], *,
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD, model: str = DEFAULT_MODEL,
    generate_fn: Callable[..., str] = generate,
) -> list[dict[str, Any]]:
    """Call Gemini only for cited, low-confidence cards and preserve card output unchanged."""
    if not 0 < threshold <= 1:
        raise ValueError("AI confidence threshold must be greater than 0 and no more than 1")
    records: list[dict[str, Any]] = []
    for card in cards:
        if not _eligible(card, threshold):
            continue
        definition = definitions[card["parameter"]["id"]]
        prompt = _prompt(card, definition)
        record = {
            "card_id": card["card_id"],
            "symbol": card["company"]["symbol"],
            "period": card["period"]["financial_year"],
            "parameter_id": card["parameter"]["id"],
            "confidence": card["quality"]["confidence"],
            "threshold": threshold,
            "model": model,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        try:
            record["response"] = generate_fn(prompt, model=model)
            record["status"] = "received"
        except (GeminiError, RuntimeError) as exc:
            record["status"] = "error"
            record["error"] = str(exc)
        records.append(record)
    return records
