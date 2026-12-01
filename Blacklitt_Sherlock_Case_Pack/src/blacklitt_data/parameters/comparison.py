from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Any


def _value(card: dict[str, Any]) -> float | None:
    """Return only a common-basis number; never compare a raw statement value."""
    value = card["value"]
    candidate = value.get("normalized_value")
    if isinstance(candidate, (int, float)):
        return float(candidate)
    return None


def time_comparisons(
    observations: list[dict[str, Any]], definitions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for card in observations:
        definition = definitions[card["parameter"]["id"]]
        if definition["comparison_spec"]["time_series"] and card["status"] == "found":
            groups[(card["company"]["symbol"], card["parameter"]["id"], card["period"]["scope"])].append(card)
    rows = []
    for (symbol, parameter_id, scope), cards in groups.items():
        ordered = sorted(cards, key=lambda card: card["period"]["financial_year"])
        for older, newer in zip(ordered, ordered[1:]):
            old_number, new_number = _value(older), _value(newer)
            old_code, new_code = older["value"].get("normalized_code"), newer["value"].get("normalized_code")
            row = {
                "symbol": symbol,
                "company_name": newer["company"]["name"],
                "sector": newer["company"]["sector"],
                "subsector": newer["company"]["subsector"],
                "parameter_id": parameter_id,
                "scope": scope,
                "older_period": older["period"]["financial_year"],
                "newer_period": newer["period"]["financial_year"],
                "older_value": old_number if old_number is not None else old_code,
                "newer_value": new_number if new_number is not None else new_code,
                "absolute_change": None,
                "percentage_change": None,
                "category_changed": None,
            }
            if old_number is not None and new_number is not None:
                row["absolute_change"] = new_number - old_number
                row["percentage_change"] = None if old_number == 0 else (new_number - old_number) / abs(old_number)
            elif old_code is not None and new_code is not None:
                row["category_changed"] = old_code != new_code
            rows.append(row)
    return rows


def peer_comparisons(
    observations: list[dict[str, Any]], definitions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for card in observations:
        definition = definitions[card["parameter"]["id"]]
        if not definition["comparison_spec"]["peer"] or card["status"] != "found":
            continue
        peer_group = definition["comparison_spec"]["peer_group"]
        group_name = card["company"]["sector"] if peer_group == "sector" else card["company"]["subsector"]
        groups[(card["parameter"]["id"], card["period"]["financial_year"], card["period"]["scope"], group_name)].append(card)

    rows = []
    for (parameter_id, period, scope, group_name), cards in groups.items():
        numeric = [(card, _value(card)) for card in cards]
        numeric = [(card, value) for card, value in numeric if value is not None]
        if numeric:
            values = [value for _, value in numeric]
            ordered = sorted(numeric, key=lambda item: item[1], reverse=True)
            rank = {card["card_id"]: index for index, (card, _) in enumerate(ordered, start=1)}
            median = statistics.median(values)
            mean = statistics.fmean(values)
            for card, value in numeric:
                rows.append(
                    {
                        "symbol": card["company"]["symbol"], "company_name": card["company"]["name"],
                        "parameter_id": parameter_id, "period": period, "scope": scope,
                        "peer_group": group_name, "peer_count": len(values), "value": value,
                        "peer_median": median, "peer_mean": mean,
                        "rank_descending": rank[card["card_id"]] if len(values) >= 2 else None,
                        "status": "compared" if len(values) >= 2 else "insufficient_peers",
                    }
                )
            continue
        categorical_cards = [card for card in cards if card["value"].get("normalized_code")]
        if not categorical_cards:
            # These are numeric cards without a safely normalised value.  They
            # must not fall through into a meaningless categorical comparison.
            continue
        counts = Counter(card["value"]["normalized_code"] for card in categorical_cards)
        for card in categorical_cards:
            code = card["value"].get("normalized_code")
            rows.append(
                {
                    "symbol": card["company"]["symbol"], "company_name": card["company"]["name"],
                    "parameter_id": parameter_id, "period": period, "scope": scope,
                    "peer_group": group_name, "peer_count": len(cards), "value": code,
                    "peer_median": None, "peer_mean": None, "rank_descending": None,
                    "category_count": counts.get(code, 0),
                    "status": "compared" if len(cards) >= 2 else "insufficient_peers",
                }
            )
    return rows


def norm_comparisons(
    observations: list[dict[str, Any]], definitions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for card in observations:
        definition = definitions[card["parameter"]["id"]]
        spec = definition["comparison_spec"]
        rule = spec.get("norm_rule")
        if not spec["norm"] or not rule or card["status"] != "found":
            continue
        status, detail = "not_comparable", "No supported norm rule was applied."
        value = _value(card)
        if rule["type"] == "numeric_range" and value is not None:
            minimum, maximum = rule.get("minimum"), rule.get("maximum")
            inside = (minimum is None or value >= minimum) and (maximum is None or value <= maximum)
            status = "within_norm" if inside else "outside_norm"
            detail = f"Expected range: {minimum} to {maximum}."
        elif rule["type"] == "target" and value is not None:
            target, tolerance = float(rule["target"]), float(rule.get("tolerance", 0))
            inside = abs(value - target) <= tolerance
            status = "within_norm" if inside else "outside_norm"
            detail = f"Target: {target} ± {tolerance}."
        elif rule["type"] == "allowed_codes":
            code = card["value"].get("normalized_code")
            inside = code in rule.get("accepted_codes", [])
            status = "within_norm" if inside else "outside_norm"
            detail = f"Accepted codes: {', '.join(rule.get('accepted_codes', []))}."
        rows.append(
            {
                "symbol": card["company"]["symbol"], "company_name": card["company"]["name"],
                "parameter_id": card["parameter"]["id"], "period": card["period"]["financial_year"],
                "scope": card["period"]["scope"], "value": value if value is not None else card["value"].get("normalized_code"),
                "norm_status": status, "norm_detail": detail, "norm_source": rule.get("source"),
            }
        )
    return rows
