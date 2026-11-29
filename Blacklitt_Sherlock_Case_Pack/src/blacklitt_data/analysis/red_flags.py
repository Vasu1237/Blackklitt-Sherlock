from __future__ import annotations

from typing import Any


def _values(facts: list[dict[str, Any]]) -> dict[str, tuple[float, int | None]]:
    result = {}
    for fact in facts:
        value = fact.get("value_1")
        if isinstance(value, (int, float)) and fact.get("line_item"):
            result[str(fact["line_item"])] = (float(value), fact.get("page"))
    return result


def detect_red_flags(facts: list[dict[str, Any]], document_types: set[str] | None = None) -> list[dict[str, Any]]:
    """Deterministic first-pass red flags; every flag names its source inputs."""
    v = _values(facts)
    flags: list[dict[str, Any]] = []

    def add(rule: str, severity: str, title: str, labels: list[str], detail: str) -> None:
        flags.append(
            {
                "rule_id": rule,
                "severity": severity,
                "title": title,
                "detail": detail,
                "evidence": [
                    {"line_item": label, "value": v[label][0], "page": v[label][1]}
                    for label in labels if label in v
                ],
            }
        )

    if "Profit for the Year" in v and "Net Cash from Operating Activities" in v:
        profit, cfo = v["Profit for the Year"][0], v["Net Cash from Operating Activities"][0]
        if profit > 0 and cfo < 0:
            add("RF-CF-001", "high", "Profit is positive but operating cash flow is negative",
                ["Profit for the Year", "Net Cash from Operating Activities"],
                "Reported profit is not converting into operating cash in the extracted period.")
        elif profit > 0 and cfo / profit < 0.5:
            add("RF-CF-002", "medium", "Weak operating cash conversion",
                ["Profit for the Year", "Net Cash from Operating Activities"],
                f"Operating cash flow is {cfo / profit:.1%} of reported profit.")
    if "Trade Receivables" in v and "Revenue from Operations" in v:
        revenue = abs(v["Revenue from Operations"][0])
        if revenue and abs(v["Trade Receivables"][0]) / revenue > 0.30:
            add("RF-WC-001", "medium", "Receivables are high relative to revenue",
                ["Trade Receivables", "Revenue from Operations"],
                "The extracted receivables-to-revenue ratio exceeds the generic 30% review threshold; apply sector context.")
    if "Goodwill" in v and "Total Equity" in v:
        equity = abs(v["Total Equity"][0])
        if equity and abs(v["Goodwill"][0]) / equity > 0.30:
            add("RF-BS-001", "medium", "Goodwill is material relative to equity",
                ["Goodwill", "Total Equity"],
                "The extracted goodwill-to-equity ratio exceeds 30%; inspect impairment assumptions.")
    if document_types and "auditor_change" in document_types:
        flags.append({"rule_id": "RF-AUD-001", "severity": "high", "title": "Auditor change disclosure found",
                      "detail": "Review appointment/resignation timing, reasons and audit qualifications.", "evidence": []})
    return flags
