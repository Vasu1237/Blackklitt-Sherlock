"""Confidence-gated review handoff for evidence-backed observation cards."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Callable

from ..gemini import DEFAULT_MODEL, GeminiError, generate


DEFAULT_CONFIDENCE_THRESHOLD = 0.72

# These are data-processing diagnostics, not questions of interpretation.  A
# language model cannot safely resolve them without a defined calculation or an
# authorised unit/FX rule, so they stay in the local review queue instead.
NON_MODEL_REVIEW_REASONS = {
    "derived_metric_calculation_required",
    "financial_line_item_not_found",
    "unit_unknown",
    "scope_unknown",
    "accounting_validation_failed",
    "reported_value_missing",
    "calculation_input_ambiguous",
    "calculation_inputs_missing",
    "calculation_not_possible",
    "calculation_not_comparable",
}


def _eligible(card: dict[str, Any], threshold: float) -> bool:
    return (
        card["status"] == "review_required"
        and bool(card["evidence"])
        and float(card["quality"]["confidence"]) < threshold
        and not (set(card["quality"].get("review_reasons", [])) & NON_MODEL_REVIEW_REASONS)
    )


def _prompt(card: dict[str, Any], definition: dict[str, Any]) -> str:
    options = [
        {"code": item["code"], "label": item["label"], "definition": item.get("definition", "")}
        for item in definition["value_spec"].get("allowed_values", [])
    ]
    evidence = [
        {
            "source_file": item["source_file"], "page": item["page"],
            "excerpt": item["excerpt"][:400],
        }
        for item in card["evidence"][:1]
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
    generate_fn: Callable[..., str] = generate, batch_size: int = 25,
) -> list[dict[str, Any]]:
    """Call Gemini only for cited, low-confidence cards in rate-limit-safe batches."""
    if not 0 < threshold <= 1:
        raise ValueError("AI confidence threshold must be greater than 0 and no more than 1")
    if batch_size < 1:
        raise ValueError("batch_size must be at least one")
    records: list[dict[str, Any]] = []
    eligible = [card for card in cards if _eligible(card, threshold)]
    quota_exhausted = False
    for start in range(0, len(eligible), batch_size):
        batch = eligible[start:start + batch_size]
        request_id = f"review-{start // batch_size + 1:04d}"
        prompt = (
            "Review each accounting observation below using only its supplied evidence. "
            "For every CARD ID, return exactly one line in this format: "
            "CARD_ID | supported-or-ambiguous-or-unsupported | page number. "
            "Do not add facts not present in the excerpts or any explanation.\n\n"
            + "\n\n".join(
                f"CARD ID: {card['card_id']}\n{_prompt(card, definitions[card['parameter']['id']])}"
                for card in batch
            )
        )
        record = {
            "request_id": request_id,
            "card_count": len(batch),
            "cards": [
                {
                    "card_id": card["card_id"],
                    "symbol": card["company"]["symbol"],
                    "period": card["period"]["financial_year"],
                    "parameter_id": card["parameter"]["id"],
                    "confidence": card["quality"]["confidence"],
                }
                for card in batch
            ],
            "threshold": threshold,
            "model": model,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if quota_exhausted:
            record["status"] = "deferred"
            record["error"] = "Model quota exhausted; review deferred for retry after quota reset."
        else:
            try:
                record["response"] = generate_fn(prompt, model=model)
                record["status"] = "received"
            except (GeminiError, RuntimeError) as exc:
                record["status"] = "error"
                record["error"] = str(exc)
                quota_exhausted = isinstance(exc, GeminiError) and exc.status == 429 and "quota" in exc.message.casefold()
        records.append(record)
    return records
