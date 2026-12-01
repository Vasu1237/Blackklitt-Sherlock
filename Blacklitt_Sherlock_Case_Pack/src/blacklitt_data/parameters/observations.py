from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evidence import infer_scale, infer_scope, rank_evidence
from .financial_rules import normalised_inr_crore, resolved_scope
from .registry import applies_to


def previous_financial_year(period: str) -> str | None:
    if not period.startswith("FY") or "-" not in period:
        return None
    try:
        start, end = period[2:].split("-", 1)
        start_year = int(start)
        end_year = int(end)
    except ValueError:
        return None
    return f"FY{start_year - 1:04d}-{(end_year - 1) % 100:02d}"


def _id(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:24]


def _page_lookup(result: dict[str, Any]) -> dict[int, str]:
    path = Path(result["output"]) / "document" / "pages.json"
    return {int(row["page"]): str(row.get("text") or "") for row in json.loads(path.read_text(encoding="utf-8"))}


def collect_financial_facts(
    analysis_summary: dict[str, Any], companies: dict[str, dict[str, str]], *,
    financial_rules: dict[str, Any],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for result in analysis_summary["results"]:
        symbol = result["symbol"]
        company = companies.get(symbol)
        if not company:
            continue
        pages = _page_lookup(result)
        report_text = "\n".join(pages.values())
        statements_path = Path(result["output"]) / "statements" / "statements.json"
        statement_data = json.loads(statements_path.read_text(encoding="utf-8"))
        for fact in statement_data.get("facts", []):
            page = int(fact.get("page") or 0)
            page_text = pages.get(page, "")
            unit, currency, multiplier = infer_scale(page_text)
            unit_source = "statement_page"
            if unit == "unknown":
                unit, currency, multiplier = infer_scale(report_text)
                unit_source = "report" if unit != "unknown" else "unresolved"
            detected_scope = str(fact.get("scope") or infer_scope(page_text))
            scope_source = "statement_fact_or_page"
            if detected_scope == "unknown":
                detected_scope = infer_scope(report_text)
                scope_source = "report" if detected_scope != "unknown" else "unresolved"
            scope, scope_resolution = resolved_scope(
                detected_scope,
                default_scope=financial_rules["scope_resolution"]["default_when_unlabelled"],
            )
            values = [
                (result["period"], fact.get("value_1"), "reported_current_period"),
                (previous_financial_year(result["period"]), fact.get("value_2"), "reported_comparative"),
            ]
            for period, value, origin in values:
                if period is None:
                    continue
                numeric_value = float(value) if isinstance(value, (int, float)) else None
                normalized_inr = numeric_value * multiplier if numeric_value is not None and unit != "unknown" else None
                normalized_crore, normalization_status = normalised_inr_crore(
                    numeric_value, currency=currency, unit=unit,
                    multiplier=multiplier if unit != "unknown" else None,
                )
                record = {
                    "fact_id": _id(
                        symbol, period, scope, fact["statement"], fact["line_item"],
                        page, fact.get("region"), fact.get("row_order"),
                    ),
                    "symbol": symbol,
                    "company_name": company["name"],
                    "isin": company["isin"],
                    "sector": company["sector"],
                    "subsector": company["subsector"],
                    "period": period,
                    "scope": scope,
                    "statement": fact["statement"],
                    "line_item": fact["line_item"],
                    "standardized_line_item": fact.get("standardized_line_item"),
                    "reported_value": numeric_value,
                    "reported_unit": unit,
                    "currency": currency,
                    "scale_multiplier": multiplier if unit != "unknown" else None,
                    "normalized_value_inr": normalized_inr,
                    "normalized_value_inr_crore": normalized_crore,
                    "normalization_status": normalization_status,
                    "unit_resolution_source": unit_source,
                    "scope_resolution_source": scope_source,
                    "scope_assumed": scope_resolution.startswith("assumed_"),
                    "value_origin": origin,
                    "source_file": fact.get("source_file") or result["source_pdf"],
                    "source_page": page,
                    "source_excerpt": str(fact.get("raw_label") or "")[:500],
                    "extraction_method": fact.get("match") or statement_data.get("extraction_method"),
                    "analysis_run_id": analysis_summary["analysis_run_id"],
                    "region": fact.get("region"),
                    "row_order": fact.get("row_order"),
                }
                records.append(record)
    scope_order = {"standalone": 0, "consolidated": 1, "mixed": 2, "unknown": 3}
    statement_order = {"balance_sheet": 0, "profit_and_loss": 1, "cash_flow": 2}
    return sorted(
        records,
        key=lambda row: (
            row["symbol"], row["period"], scope_order.get(row["scope"], 9),
            statement_order.get(row["statement"], 9), row["source_page"],
            row.get("region") or 0, row.get("row_order") or 0,
        ),
    )


def _base_card(
    definition: dict[str, Any], company: dict[str, str], period: str, scope: str,
    analysis_run_id: str, registry_version: str,
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "schema_version": "1.0",
        "card_id": _id(company["symbol"], period, scope, definition["parameter_id"], definition["version"]["definition_version"]),
        "company": company,
        "period": {"financial_year": period, "scope": scope},
        "parameter": {
            "id": definition["parameter_id"],
            "name": definition["name"],
            "definition_version": definition["version"]["definition_version"],
        },
        "status": "review_required",
        "value": {
            "data_type": definition["value_spec"]["data_type"],
            "normalized_code": None,
            "raw_value": None,
            "reported_value": None,
            "normalized_value": None,
            "unit": definition["value_spec"].get("unit"),
            "currency": None,
            "scale_multiplier": None,
            "explanation": None,
        },
        "evidence": [],
        "quality": {
            "confidence": 0.0,
            "extraction_method": "rule_assisted",
            "requires_review": True,
            "review_reasons": [],
        },
        "provenance": {
            "analysis_run_id": analysis_run_id,
            "parameter_registry_version": registry_version,
            "created_at": created_at,
            "model": None,
            "model_prompt_version": None,
        },
    }


def _financial_cards(
    definition: dict[str, Any], facts: list[dict[str, Any]], companies: dict[str, dict[str, str]],
    analysis_summary: dict[str, Any], registry_version: str,
) -> list[dict[str, Any]]:
    line_item = definition["source_spec"]["financial_line_item"]
    cards = []
    result_by_symbol = {result["symbol"]: result for result in analysis_summary["results"]}
    for fact in facts:
        comparable_label = fact.get("standardized_line_item") or fact["line_item"]
        if comparable_label.casefold() != line_item.casefold():
            continue
        company = companies[fact["symbol"]]
        if not applies_to(definition, company["sector"], company["subsector"]):
            continue
        card = _base_card(
            definition, company, fact["period"], fact["scope"],
            analysis_summary["analysis_run_id"], registry_version,
        )
        unit_unknown = fact["reported_unit"] == "unknown"
        validation_failed = not result_by_symbol[fact["symbol"]]["scorecard"]["gates"].get("accounting_invariants", False)
        reasons = []
        if unit_unknown:
            reasons.append("unit_unknown")
        if validation_failed:
            reasons.append("accounting_validation_failed")
        if fact["reported_value"] is None:
            reasons.append("reported_value_missing")
        card["status"] = "not_disclosed" if fact["reported_value"] is None else ("review_required" if reasons else "found")
        card["value"].update(
            {
                "raw_value": fact.get("reported_value"),
                "reported_value": fact.get("reported_value"),
                "normalized_value": fact["normalized_value_inr_crore"],
                "unit": "INR crore" if fact["normalized_value_inr_crore"] is not None else fact.get("reported_unit"),
                "currency": "INR" if fact["normalized_value_inr_crore"] is not None else fact.get("currency"),
                "scale_multiplier": 1.0 if fact["normalized_value_inr_crore"] is not None else fact["scale_multiplier"],
                "explanation": (
                    f"Reported as {fact['reported_value']:g} {fact['reported_unit']}."
                    if fact["reported_value"] is not None else "Reported as nil in the statement."
                ),
            }
        )
        card["evidence"] = [
            {
                "document_type": "annual_report",
                "source_file": fact.get("source_file"),
                "page": fact.get("source_page"),
                "excerpt": fact["source_excerpt"],
                "chunk_id": None,
            }
        ]
        card["provenance"]["financial_processing"] = {
            "reported_unit": fact.get("reported_unit"),
            "reported_currency": fact.get("currency"),
            "unit_resolution_source": fact["unit_resolution_source"],
            "normalization_status": fact.get("normalization_status"),
            "scope_resolution_source": fact["scope_resolution_source"],
            "scope_assumed_consolidated": fact["scope_assumed"] and fact["scope"] == "consolidated",
        }
        card["quality"] = {
            "confidence": 1.0 if not reasons else 0.7,
            "extraction_method": "financial_table",
            "requires_review": bool(reasons),
            "review_reasons": reasons,
        }
        cards.append(card)
    return cards



def _calculation_spec(definition: dict[str, Any]) -> dict[str, Any] | None:
    spec = definition.get("calculation_spec") or definition.get("source_spec", {}).get("calculation_spec")
    return spec if isinstance(spec, dict) else None


def _eval_expression(
    node: dict[str, Any], values: dict[str, float], denominator_rule: str,
    histories: dict[str, list[float]] | None = None,
) -> float:
    if "input" in node:
        return float(values[node["input"]])
    operation = node.get("operation")
    arguments = node.get("arguments", [])
    if operation == "sum_over_period":
        if len(arguments) != 2 or "input" not in arguments[0]:
            raise ValueError("sum_over_period requires an input reference and a years count")
        input_id, years = arguments[0]["input"], int(arguments[1]["years"])
        history = (histories or {}).get(input_id, [])
        if len(history) < years:
            raise ValueError(f"sum_over_period requires {years} annual observations; found {len(history)}")
        return sum(history[:years])
    if operation not in {"divide", "multiply", "add", "subtract", "average"}:
        raise ValueError(f"Unsupported expression operation: {operation}")
    if len(arguments) < 2:
        raise ValueError(f"{operation} requires at least two arguments")
    if operation == "divide" and len(arguments) != 2:
        raise ValueError("divide requires exactly two arguments")
    evaluated = [_eval_expression(arg, values, denominator_rule, histories) for arg in arguments]
    if operation == "add":
        return sum(evaluated)
    if operation == "subtract":
        return evaluated[0] - sum(evaluated[1:])
    if operation == "average":
        return sum(evaluated) / len(evaluated)
    if operation == "multiply":
        result = 1.0
        for value in evaluated:
            result *= value
        return result
    denominator = evaluated[1]
    if denominator_rule == "if_zero_or_negative_return_not_comparable" and denominator <= 0:
        raise ZeroDivisionError("denominator_zero_or_negative")
    if denominator == 0:
        raise ZeroDivisionError("denominator_zero")
    return evaluated[0] / denominator


def _resolve_calculation_input(
    input_spec: dict[str, Any], facts: list[dict[str, Any]], *, scope: str,
) -> tuple[dict[str, Any] | None, str]:
    label = str(input_spec.get("label") or "").casefold().strip()
    terms = [str(term).casefold().strip() for term in input_spec.get("source_search_terms", []) if str(term).strip()]
    statement = input_spec.get("statement")
    exact_candidates, term_candidates = [], []
    for fact in facts:
        if fact.get("scope") != scope or fact.get("normalized_value_inr_crore") is None:
            continue
        if fact.get("value_origin") != "reported_current_period":
            continue
        if statement and fact.get("statement") != statement:
            continue
        fact_label = str(fact.get("standardized_line_item") or fact.get("line_item") or "").casefold().strip()
        if label and fact_label == label:
            exact_candidates.append(fact)
        elif any(term in fact_label or fact_label in term for term in terms if len(term) >= 4):
            term_candidates.append(fact)
    candidates = exact_candidates or term_candidates
    candidates = list({fact["fact_id"]: fact for fact in candidates}.values())
    if not candidates:
        return None, "missing"
    if len(candidates) > 1:
        return None, "ambiguous"
    return candidates[0], "matched"


def _calculated_financial_cards(
    definition: dict[str, Any], facts: list[dict[str, Any]], companies: dict[str, dict[str, str]],
    analysis_summary: dict[str, Any], registry_version: str,
) -> list[dict[str, Any]]:
    spec = _calculation_spec(definition)
    if not spec:
        return []
    if spec.get("mode") is None:
        # Legacy registry support retained for existing custom parameter files.
        operation = spec["operation"]
        legacy_inputs = spec["inputs"]
        multiplier = float(spec.get("multiplier", 1))
        cards = []
        for result in analysis_summary["results"]:
            company = companies.get(result["symbol"])
            if not company or not applies_to(definition, company["sector"], company["subsector"]):
                continue
            current = [f for f in facts if f["symbol"] == company["symbol"] and f["period"] == result["period"]]
            for scope in sorted({f["scope"] for f in current}):
                selected, missing, ambiguous = [], False, False
                for item in legacy_inputs:
                    label = str(item["financial_line_item"]).casefold()
                    matches = [f for f in current if f["scope"] == scope
                               and (f.get("standardized_line_item") or f["line_item"]).casefold() == label
                               and (not item.get("statement") or f["statement"] == item["statement"])
                               and f["normalized_value_inr_crore"] is not None
                               and f["value_origin"] == "reported_current_period"]
                    if len(matches) == 1: selected.append(matches[0])
                    elif len(matches) > 1: ambiguous = True
                    else: missing = True
                card = _base_card(definition, company, result["period"], scope,
                                  analysis_summary["analysis_run_id"], registry_version)
                if not ambiguous and not missing and len(selected) == len(legacy_inputs):
                    values = [float(f["normalized_value_inr_crore"]) for f in selected]
                    if operation == "add": value = sum(values) * multiplier
                    elif operation == "subtract": value = (values[0] - sum(values[1:])) * multiplier
                    elif operation == "multiply":
                        value = 1.0
                        for x in values: value *= x
                        value *= multiplier
                    elif operation in {"divide", "ratio"} and len(values) == 2 and values[1] != 0:
                        value = values[0] / values[1] * multiplier
                    else: value = None
                    if value is not None:
                        card["status"] = "found"
                        card["value"].update({"raw_value": value, "normalized_value": value,
                                              "unit": spec.get("unit") or definition["value_spec"].get("unit"),
                                              "explanation": "Calculated locally from exact normalised statement inputs."})
                        card["evidence"] = [{"document_type":"annual_report","source_file":f["source_file"],
                                             "page":f["source_page"],"excerpt":f["source_excerpt"],"chunk_id":None}
                                            for f in selected]
                        card["quality"] = {"confidence":1.0,"extraction_method":"calculated_financial_statement",
                                           "requires_review":False,"review_reasons":[]}
                        card["provenance"]["calculation"] = {"operation":operation,"multiplier":multiplier,
                                                              "inputs":[f["fact_id"] for f in selected]}
                        cards.append(card)
                        continue
                reason = "calculation_input_ambiguous" if ambiguous else "calculation_inputs_missing"
                card["status"] = "review_required" if ambiguous else "not_disclosed"
                card["value"]["explanation"] = "Legacy calculation inputs were ambiguous or unavailable."
                card["quality"] = {"confidence":0.4 if ambiguous else 0.0,
                                   "extraction_method":"calculated_financial_statement",
                                   "requires_review":ambiguous,"review_reasons":[reason]}
                cards.append(card)
        return cards

    if spec.get("mode") != "derived":
        return []
    if spec.get("engine") != "expression_tree_v1":
        raise ValueError(f"{definition['parameter_id']}: unsupported calculation engine {spec.get('engine')}")
    inputs, expression = spec.get("inputs", []), spec.get("expression")
    cards = []
    for result in analysis_summary["results"]:
        company = companies.get(result["symbol"])
        if not company or not applies_to(definition, company["sector"], company["subsector"]):
            continue
        company_facts = [f for f in facts if f["symbol"] == company["symbol"]]
        current_facts = [f for f in company_facts if f["period"] == result["period"]]
        scopes = sorted({f["scope"] for f in current_facts if f["scope"] in {"standalone", "consolidated"}}) or ["consolidated"]
        for scope in scopes:
            resolved, histories, selected, selected_by_input = {}, {}, [], {}
            missing_ids, ambiguous_ids = [], []
            unique_inputs = {item["input_id"]: item for item in inputs}
            for input_id, item in unique_inputs.items():
                fact, outcome = _resolve_calculation_input(item, current_facts, scope=scope)
                if outcome == "missing": missing_ids.append(input_id)
                elif outcome == "ambiguous": ambiguous_ids.append(input_id)
                else:
                    selected.append(fact)
                    selected_by_input[input_id] = fact
                    resolved[input_id] = float(fact["normalized_value_inr_crore"])
                historical = []
                for period in sorted({f["period"] for f in company_facts}, reverse=True):
                    period_facts = [f for f in company_facts if f["period"] == period and f["scope"] == scope]
                    hist_fact, hist_outcome = _resolve_calculation_input(item, period_facts, scope=scope)
                    if hist_outcome == "matched":
                        historical.append(float(hist_fact["normalized_value_inr_crore"]))
                histories[input_id] = historical

            card = _base_card(definition, company, result["period"], scope,
                              analysis_summary["analysis_run_id"], registry_version)
            card["evidence"] = [{"document_type":"annual_report","source_file":f["source_file"],
                                 "page":f["source_page"],"excerpt":f["source_excerpt"],"chunk_id":None}
                                for f in selected]
            diagnostics = {"engine":spec["engine"],"missing_input_ids":missing_ids,
                           "ambiguous_input_ids":ambiguous_ids,"guards":spec.get("guards",[])}
            if ambiguous_ids:
                status, reason = "review_required", "calculation_input_ambiguous"
                explanation = "Multiple standardised statement rows match a calculation input; no candidate was selected."
            elif missing_ids:
                status, reason = spec.get("missing_input_status","not_disclosed"), "calculation_inputs_missing"
                explanation = "One or more calculation inputs are not uniquely available as normalised INR-crore statement rows."
            else:
                try:
                    if isinstance(expression, dict) and "components" in expression:
                        value = {}
                        for component in expression["components"]:
                            component_value = _eval_expression(
                                component["expression"], resolved, spec.get("denominator_rule",""), histories
                            )
                            value[component["name"]] = component_value * float(component.get("scale_factor", 1))
                    else:
                        value = _eval_expression(expression, resolved, spec.get("denominator_rule",""), histories)
                        value *= float(spec.get("scale_factor",1))
                except ZeroDivisionError as exc:
                    status, reason = "not_disclosed", "calculation_not_comparable"
                    explanation = f"Calculation not comparable: {exc}."
                except (KeyError,TypeError,ValueError) as exc:
                    status, reason = "not_disclosed", "calculation_not_possible"
                    explanation = f"Calculation could not be evaluated locally: {exc}."
                else:
                    card["status"] = "found"
                    card["value"].update({"raw_value":value,"normalized_value":value,
                                          "unit":spec.get("output_unit") or definition["value_spec"].get("unit"),
                                          "currency":"INR" if spec.get("output_unit") in {"INR","INR crore"} else None,
                                          "scale_multiplier":1.0,
                                          "explanation":"Calculated locally from same-company, same-year, same-scope financial facts normalised to INR crore."})
                    card["quality"] = {"confidence":1.0,"extraction_method":"calculated_financial_statement",
                                       "requires_review":False,"review_reasons":[]}
                    card["provenance"]["calculation"] = {
                        "engine":spec["engine"],"expression":expression,"scale_factor":spec.get("scale_factor",1),
                        "output_unit":spec.get("output_unit"),
                        "input_facts":[
                            {
                                "input_id": input_id,
                                "fact_id": fact["fact_id"],
                                "reported_value": fact.get("reported_value"),
                                "reported_unit": fact.get("reported_unit"),
                                "reported_currency": fact.get("currency"),
                                "normalized_value_inr_crore": fact["normalized_value_inr_crore"],
                                "normalization_status": fact.get("normalization_status"),
                                "source_file": fact.get("source_file"),
                                "source_page": fact.get("source_page"),
                            }
                            for input_id, fact in selected_by_input.items()
                        ],
                        "period_fact_ids":{key:[f["fact_id"] for f in company_facts
                                                  if f["scope"]==scope and f["period"] in sorted(
                                                      {x["period"] for x in company_facts},reverse=True)[:5]
                                                  and (f.get("standardized_line_item") or f["line_item"]).casefold()
                                                  == str(next(i for i in inputs if i["input_id"]==key).get("label","")).casefold()]
                                           for key in histories},
                    }
                    cards.append(card)
                    continue
            card["status"] = status
            card["value"]["explanation"] = explanation
            card["provenance"]["calculation_diagnostic"] = diagnostics | {"reason":reason}
            card["quality"] = {"confidence":0.0 if status=="not_disclosed" else 0.4,
                               "extraction_method":"calculated_financial_statement",
                               "requires_review":status=="review_required","review_reasons":[reason]}
            cards.append(card)
    return cards


def _categorical_candidate(definition: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[str | None, list[str]]:
    combined = "\n".join(item["text"] for item in evidence).casefold()
    matches: dict[str, int] = {}
    for option in definition["value_spec"].get("allowed_values", []):
        phrases = [
            str(option.get("label") or ""),
            str(option.get("code") or "").replace("_", " "),
            *option.get("aliases", []),
        ]
        aliases = {
            phrase.casefold().strip() for phrase in phrases
            if phrase and phrase.casefold().strip() not in {"other", "other or unclassified", "unclear"}
        }
        count = sum(combined.count(alias) for alias in aliases)
        if count:
            matches[option["code"]] = count
    if not matches:
        return None, ["no_dropdown_value_matched"]
    ordered = sorted(matches.items(), key=lambda item: (-item[1], item[0]))
    if len(ordered) > 1 and ordered[0][1] == ordered[1][1]:
        return None, ["multiple_dropdown_values_match"]
    return ordered[0][0], (["multiple_dropdown_values_match"] if len(matches) > 1 else [])


def _definition_search_terms(definition: dict[str, Any]) -> list[str]:
    source = definition["source_spec"]
    terms = [str(term).strip() for term in source.get("search_terms", []) if str(term).strip()]
    formula = str(source.get("financial_line_item") or "")
    if formula:
        parts = re.split(r"\s*(?:/|×|\bx\b|\bminus\b|\bplus\b)\s*", formula, flags=re.I)
        for part in parts:
            cleaned = re.sub(r"\([^)]*\)", " ", part)
            cleaned = re.sub(
                r"\b(?:average|closing|prior-year|gross|available years|in the year|during the year)\b",
                " ", cleaned, flags=re.I,
            )
            cleaned = " ".join(cleaned.strip(" ,.-").split())
            if len(cleaned) >= 5:
                terms.append(cleaned)
    name = re.sub(r"\b(?:share|ratio|rate|flag)\b", " ", definition["name"], flags=re.I)
    name = " ".join(name.split())
    if len(name) >= 5:
        terms.append(name)
    return list(dict.fromkeys(terms))


def _evidence_payload(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "document_type": item["document_type"],
            "source_file": item["source_file"],
            "page": item["page"],
            "excerpt": item["text"][:1200],
            "chunk_id": item["chunk_id"],
        }
        for item in evidence
    ]


def _rank_with_semantics(
    chunks: list[dict[str, Any]], *, symbol: str, period: str, search_terms: list[str],
    preferred_documents: list[str], semantic_index: Any | None,
) -> list[dict[str, Any]]:
    ranked = rank_evidence(
        chunks, symbol=symbol, period=period, search_terms=search_terms,
        preferred_documents=preferred_documents,
    )
    if semantic_index is None:
        return ranked
    query = " ".join(search_terms)
    semantic = semantic_index.search(symbol=symbol, period=period, query=query)
    merged = {item["chunk_id"]: item for item in ranked}
    for item in semantic:
        merged.setdefault(item["chunk_id"], item)
    return sorted(
        merged.values(),
        key=lambda item: (-float(item.get("search_score", 0)), -float(item.get("semantic_score", 0)), item["page"]),
    )[:5]


def _financial_search_cards(
    definition: dict[str, Any], chunks: list[dict[str, Any]], companies: dict[str, dict[str, str]],
    analysis_summary: dict[str, Any], registry_version: str, direct_cards: list[dict[str, Any]],
    semantic_index: Any | None = None,
) -> list[dict[str, Any]]:
    """Create a cited review card when a formula is not a single statement row."""
    cards = []
    existing = {
        (card["company"]["symbol"], card["period"]["financial_year"])
        for card in direct_cards
    }
    line_item = str(definition["source_spec"].get("financial_line_item") or "")
    is_formula = bool(re.search(r"/|×|\bx\b|\bminus\b|\bplus\b|\bdiffers?\b", line_item, re.I))
    terms = _definition_search_terms(definition)
    for result in analysis_summary["results"]:
        company = companies.get(result["symbol"])
        if (
            not company
            or not applies_to(definition, company["sector"], company["subsector"])
            or (company["symbol"], result["period"]) in existing
        ):
            continue
        evidence = _rank_with_semantics(
            chunks, symbol=company["symbol"], period=result["period"], search_terms=terms,
            preferred_documents=definition["source_spec"].get("preferred_documents", []),
            semantic_index=semantic_index,
        )
        scope = infer_scope("\n".join(item["text"] for item in evidence)) if evidence else "unknown"
        card = _base_card(
            definition, company, result["period"], scope,
            analysis_summary["analysis_run_id"], registry_version,
        )
        reasons = ["derived_metric_calculation_required" if is_formula else "financial_line_item_not_found"]
        if not evidence:
            reasons.append("no_direct_evidence")
        card["status"] = "review_required" if evidence else "not_disclosed"
        card["value"]["explanation"] = (
            "Candidate evidence for the formula components was located; the calculation requires verification."
            if evidence and is_formula
            else "The requested financial value could not be matched to a complete primary-statement row."
        )
        card["evidence"] = _evidence_payload(evidence)
        card["quality"] = {
            "confidence": 0.45 if evidence else 0.0,
            "extraction_method": "rule_assisted",
            "requires_review": True,
            "review_reasons": reasons,
        }
        cards.append(card)
    return cards


def _evidence_cards(
    definition: dict[str, Any], chunks: list[dict[str, Any]], companies: dict[str, dict[str, str]],
    analysis_summary: dict[str, Any], registry_version: str, semantic_index: Any | None = None,
) -> list[dict[str, Any]]:
    cards = []
    for result in analysis_summary["results"]:
        company = companies.get(result["symbol"])
        if not company or not applies_to(definition, company["sector"], company["subsector"]):
            continue
        evidence = _rank_with_semantics(
            chunks, symbol=company["symbol"], period=result["period"],
            search_terms=list(dict.fromkeys(
                definition["source_spec"].get("search_terms", [])
                + (_calculation_spec(definition) or {}).get("source_search_terms", [])
            )),
            preferred_documents=definition["source_spec"].get("preferred_documents", []),
            semantic_index=semantic_index,
        )
        scope = infer_scope("\n".join(item["text"] for item in evidence)) if evidence else "unknown"
        card = _base_card(
            definition, company, result["period"], scope,
            analysis_summary["analysis_run_id"], registry_version,
        )
        data_type = definition["value_spec"]["data_type"]
        calculation = _calculation_spec(definition) or {}
        direct_extraction = calculation.get("mode") == "direct_extraction"
        if direct_extraction:
            if evidence:
                card["status"] = "found"
                card["value"].update({
                    "raw_value": evidence[0]["text"][:1200],
                    "explanation": calculation.get("extraction_instruction") or "Direct disclosure excerpt captured with source citation.",
                    "unit": calculation.get("output_unit") or definition["value_spec"].get("unit"),
                })
                card["evidence"] = _evidence_payload(evidence)
                card["quality"] = {
                    "confidence": 0.75,
                    "extraction_method": "rule_assisted",
                    "requires_review": False,
                    "review_reasons": [],
                }
            else:
                card["status"] = "not_disclosed"
                card["quality"] = {
                    "confidence": 0.0, "extraction_method": "rule_assisted",
                    "requires_review": False, "review_reasons": ["no_direct_evidence"],
                }
            cards.append(card)
            continue
        candidate, candidate_reasons = (
            _categorical_candidate(definition, evidence)
            if data_type == "categorical" else (None, [])
        )
        semantic_score = None
        if candidate is None and data_type == "categorical" and semantic_index is not None:
            candidate, semantic_score, semantic_reasons = semantic_index.classify_dropdown(definition, evidence)
            candidate_reasons.extend(semantic_reasons)
        reasons = list(candidate_reasons)
        if not evidence:
            reasons.append("no_direct_evidence")
        if candidate is not None:
            option = next(item for item in definition["value_spec"]["allowed_values"] if item["code"] == candidate)
            card["value"].update(
                {
                    "normalized_code": candidate,
                    "raw_value": option["label"],
                    "explanation": (
                        f"Semantic dropdown candidate (similarity {semantic_score:.2f}); confirmation is required."
                        if semantic_score is not None else "Automatic dropdown candidate; confirmation is required."
                    ),
                }
            )
        elif evidence:
            reasons.append("value_extraction_required")
            if data_type == "text":
                card["value"]["raw_value"] = evidence[0]["text"][:1200]
            card["value"]["explanation"] = "Candidate evidence located; AI or human confirmation is required."
        confidence = (
            max(0.72, min(0.82, round(0.5 + 0.4 * semantic_score, 2)))
            if candidate and semantic_score is not None else (0.74 if candidate and not candidate_reasons else (0.4 if evidence else 0.0))
        )
        blocking_reasons = [reason for reason in candidate_reasons if reason != "semantic_dropdown_match"]
        confirmed_by_rules = candidate is not None and confidence >= 0.72 and not blocking_reasons
        card["status"] = "found" if confirmed_by_rules else ("review_required" if evidence else "not_disclosed")
        card["evidence"] = _evidence_payload(evidence)
        card["quality"] = {
            "confidence": confidence,
            "extraction_method": "semantic_assisted" if semantic_score is not None else "rule_assisted",
            "requires_review": not confirmed_by_rules,
            "review_reasons": sorted(set(reasons if not confirmed_by_rules else [])),
        }
        cards.append(card)
    return cards


def build_observations(
    registry: dict[str, Any], analysis_summary: dict[str, Any], companies: dict[str, dict[str, str]],
    chunks: list[dict[str, Any]], financial_facts: list[dict[str, Any]], semantic_index: Any | None = None,
) -> list[dict[str, Any]]:
    cards = []
    for definition in registry["parameters"]:
        strategy = definition["source_spec"]["strategy"]
        calculation = _calculation_spec(definition)
        if calculation and calculation.get("mode") == "derived":
            cards.extend(_calculated_financial_cards(
                definition, financial_facts, companies, analysis_summary, registry["registry_version"]
            ))
        elif strategy == "financial_statement":
            direct_cards = _financial_cards(
                definition, financial_facts, companies, analysis_summary, registry["registry_version"]
            )
            cards.extend(direct_cards)
            cards.extend(
                _financial_search_cards(
                    definition, chunks, companies, analysis_summary,
                    registry["registry_version"], direct_cards, semantic_index,
                )
            )
        elif strategy == "evidence_search":
            cards.extend(
                _evidence_cards(
                    definition, chunks, companies, analysis_summary, registry["registry_version"], semantic_index,
                )
            )
        else:
            for result in analysis_summary["results"]:
                company = companies.get(result["symbol"])
                if not company or not applies_to(definition, company["sector"], company["subsector"]):
                    continue
                card = _base_card(
                    definition, company, result["period"], "unknown",
                    analysis_summary["analysis_run_id"], registry["registry_version"],
                )
                card["quality"]["review_reasons"] = ["external_data_not_connected"]
                cards.append(card)
    cards = sorted(
        cards,
        key=lambda card: (
            card["company"]["symbol"], card["parameter"]["id"],
            card["period"]["financial_year"], card["period"]["scope"],
        ),
    )
    for card in cards:
        validate_observation_card(card)
    return cards


def validate_observation_card(card: dict[str, Any]) -> None:
    required = {
        "schema_version", "card_id", "company", "period", "parameter", "status",
        "value", "evidence", "quality", "provenance",
    }
    if set(card) != required:
        raise ValueError(f"Observation card fields differ from schema: {sorted(set(card) ^ required)}")
    if card["schema_version"] != "1.0":
        raise ValueError("Observation card schema_version must be 1.0")
    if card["status"] not in {"found", "not_disclosed", "not_applicable", "ambiguous", "review_required"}:
        raise ValueError(f"Invalid observation status: {card['status']}")
    if card["period"].get("scope") not in {"standalone", "consolidated", "mixed", "unknown"}:
        raise ValueError(f"Invalid observation scope: {card['period'].get('scope')}")
    confidence = card["quality"].get("confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise ValueError("Observation confidence must be between 0 and 1")
    if card["quality"].get("extraction_method") not in {
        "financial_table", "rule_assisted", "semantic_assisted", "ai_assisted", "human_verified",
        "calculated_financial_statement",
    }:
        raise ValueError("Invalid observation extraction_method")
    for evidence in card["evidence"]:
        missing = {"document_type", "source_file", "page", "excerpt"} - evidence.keys()
        if missing or not isinstance(evidence.get("page"), int) or evidence["page"] < 1:
            raise ValueError(f"Invalid observation evidence: missing={sorted(missing)}")


def build_review_queue(
    observations: list[dict[str, Any]], definitions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    queue = []
    for card in observations:
        if not card["quality"]["requires_review"]:
            continue
        definition = definitions[card["parameter"]["id"]]
        queue.append(
            {
                "queue_id": f"review_{card['card_id']}",
                "card_id": card["card_id"],
                "symbol": card["company"]["symbol"],
                "period": card["period"]["financial_year"],
                "parameter_id": card["parameter"]["id"],
                "question": definition["source_spec"].get("extraction_question") or (
                    f"Calculate or verify {definition['name']} from the cited evidence."
                ),
                "allowed_values": definition["value_spec"].get("allowed_values", []),
                "suggested_code": card["value"].get("normalized_code"),
                "review_reasons": card["quality"]["review_reasons"],
                "evidence": card["evidence"],
                "recommended_reviewer": "ai_then_human_if_uncertain",
                "status": "pending",
            }
        )
    return queue
