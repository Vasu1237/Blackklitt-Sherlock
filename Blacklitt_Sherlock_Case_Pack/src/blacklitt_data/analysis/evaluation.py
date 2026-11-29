from __future__ import annotations

from typing import Any


def evaluate(extraction: dict[str, Any], validation: dict[str, Any], red_flags: list[dict[str, Any]]) -> dict[str, Any]:
    facts = extraction.get("facts", []) if extraction.get("status") == "ok" else []
    statement_count = len([v for v in extraction.get("summaries", {}).values() if v.get("rows_standardized", 0)])
    cited = sum(1 for fact in facts if fact.get("page"))
    citation_coverage = cited / len(facts) if facts else 0.0
    counts = validation.get("counts", {}) if validation.get("status") == "ok" else {}
    checked = int(counts.get("passed", 0)) + int(counts.get("failed", 0))
    invariant_pass_rate = int(counts.get("passed", 0)) / checked if checked else None
    hard_gate = extraction.get("status") == "ok" and bool(facts) and citation_coverage >= 0.95
    return {
        "hard_gate_passed": hard_gate,
        "ready_for_agent_analysis": hard_gate and validation.get("ok") is not False,
        "metrics": {
            "facts_extracted": len(facts),
            "statement_types_found": statement_count,
            "statement_coverage": round(statement_count / 3, 4),
            "citation_coverage": round(citation_coverage, 4),
            "invariant_pass_rate": None if invariant_pass_rate is None else round(invariant_pass_rate, 4),
            "red_flags": len(red_flags),
        },
        "gates": {
            "statements_extracted": extraction.get("status") == "ok" and bool(facts),
            "citations_complete": citation_coverage >= 0.95,
            "accounting_invariants": validation.get("ok"),
        },
    }
