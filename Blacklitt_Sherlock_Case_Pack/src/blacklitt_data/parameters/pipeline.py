from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..classification import parse_document_types
from .comparison import norm_comparisons, peer_comparisons, time_comparisons
from .evidence import build_evidence_chunks, load_company_universe
from .financial_rules import DEFAULT_RULES_PATH, load_financial_processing_rules
from .observations import build_observations, build_review_queue, collect_financial_facts
from .registry import load_registry
from .review import DEFAULT_CONFIDENCE_THRESHOLD, review_low_confidence_cards
from .semantic import DEFAULT_EMBEDDING_MODEL, SemanticEvidenceIndex
from .storage import write_company_metadata, write_database, write_financial_workbooks, write_jsonl


def _analysis_run(store: Path, run_id: str) -> Path:
    if run_id.lower() == "latest":
        run_id = (store / "runs" / "LATEST").read_text(encoding="utf-8").strip()
    path = store / "runs" / run_id
    if not (path / "summary.json").exists():
        raise ValueError(f"Analysis run not found: {path}")
    return path


def build_parameter_layer(
    *, parameter_file: Path, analysis_store: Path = Path("analysis_store"),
    analysis_run_id: str = "latest", output_store: Path = Path("parameter_store"),
    universe_file: Path = Path("company_universe.csv"), ingestion_store: Path = Path("document_store"),
    document_scope: str = "analyzed", include_drafts: bool = False,
    sector_filter: str | None = None, ai_review: bool = False,
    ai_confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ai_model: str | None = None, semantic_retrieval: bool = False,
    semantic_model: str = DEFAULT_EMBEDDING_MODEL, progress: Callable[[str], None] = print,
    financial_rules_file: Path = DEFAULT_RULES_PATH,
    document_types: Any = None,
) -> dict[str, Any]:
    if document_scope not in {"analyzed", "all"}:
        raise ValueError("document_scope must be 'analyzed' or 'all'")
    registry = load_registry(parameter_file, active_only=not include_drafts)
    financial_rules = load_financial_processing_rules(financial_rules_file)
    definitions = registry["parameters"]
    definition_map = {item["parameter_id"]: item for item in definitions}
    analysis_run = _analysis_run(analysis_store, analysis_run_id)
    analysis_summary = json.loads((analysis_run / "summary.json").read_text(encoding="utf-8"))
    # Scope: explicit flag, else the scope the analysis run was restricted to, else all.
    scope = parse_document_types(document_types) or parse_document_types(analysis_summary.get("document_types"))
    if scope is not None and "annual_report" not in scope:
        # Annual-report cards and financial facts are out of scope for this run.
        analysis_summary = {**analysis_summary, "results": []}
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = output_store / "runs" / run_id
    companies = load_company_universe(universe_file)
    if sector_filter:
        companies = {
            symbol: company for symbol, company in companies.items()
            if company["sector"].casefold() == sector_filter.casefold()
        }

    progress("Building searchable evidence records")
    evidence = build_evidence_chunks(
        analysis_summary, companies, document_scope=document_scope, ingestion_store=ingestion_store,
        document_types=scope,
    )
    progress("Standardizing financial facts and units")
    financial_facts = collect_financial_facts(analysis_summary, companies, financial_rules=financial_rules)
    semantic_index = None
    if semantic_retrieval:
        progress("Building semantic evidence index")
        semantic_index = SemanticEvidenceIndex(
            evidence, store=run_dir / "vector_store", model_name=semantic_model,
        )
    progress("Creating observation cards")
    observations = build_observations(
        registry, analysis_summary, companies, evidence, financial_facts, semantic_index,
    )
    review_queue = build_review_queue(observations, definition_map)
    ai_interactions: list[dict[str, Any]] = []
    if ai_review:
        progress(f"Reviewing cited cards below confidence {ai_confidence_threshold:.2f}")
        review_options: dict[str, Any] = {"threshold": ai_confidence_threshold}
        if ai_model:
            review_options["model"] = ai_model
        ai_interactions = review_low_confidence_cards(observations, definition_map, **review_options)
    progress("Building time, peer and norm comparisons")
    time_rows = time_comparisons(observations, definition_map)
    peer_rows = peer_comparisons(observations, definition_map)
    norm_rows = norm_comparisons(observations, definition_map)

    write_jsonl(run_dir / "parameter_definitions.jsonl", definitions)
    write_jsonl(run_dir / "evidence" / "evidence_chunks.jsonl", evidence)
    write_jsonl(run_dir / "evidence" / "semantic_matches.jsonl", semantic_index.audit_rows if semantic_index else [])
    write_jsonl(run_dir / "observations" / "observation_cards.jsonl", observations)
    write_jsonl(run_dir / "review" / "review_queue.jsonl", review_queue)
    write_jsonl(run_dir / "review" / "gemini_interactions.jsonl", ai_interactions)
    write_jsonl(run_dir / "comparisons" / "time.jsonl", time_rows)
    write_jsonl(run_dir / "comparisons" / "peers.jsonl", peer_rows)
    write_jsonl(run_dir / "comparisons" / "norms.jsonl", norm_rows)
    write_database(
        run_dir / "warehouse.sqlite3", definitions=definitions, evidence=evidence,
        observations=observations, review_queue=review_queue, time_rows=time_rows,
        peer_rows=peer_rows, norm_rows=norm_rows,
    )
    financial_workbooks = write_financial_workbooks(ingestion_store, financial_facts)
    company_metadata = write_company_metadata(ingestion_store, financial_facts, financial_rules)
    financial_cards = [card for card in observations if definition_map[card["parameter"]["id"]]["source_spec"]["strategy"] == "financial_statement"]
    summary = {
        "parameter_run_id": run_id,
        "analysis_run_id": analysis_summary["analysis_run_id"],
        "registry_id": registry["registry_id"],
        "registry_version": registry["registry_version"],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "document_scope": document_scope,
        "sector_filter": sector_filter,
        "included_drafts": include_drafts,
        "financial_processing_rules": str(financial_rules_file.resolve()),
        "financial_processing": {
            "sector_analysis_presentation": financial_rules["sector_analysis_presentation"],
            "facts_normalised_to_inr_crore": sum(
                fact["normalization_status"] == "normalised_to_inr_crore" for fact in financial_facts
            ),
            "facts_with_assumed_consolidated_scope": sum(
                fact["scope_assumed"] and fact["scope"] == "consolidated" for fact in financial_facts
            ),
        },
        "semantic_retrieval": {"enabled": semantic_retrieval, "model": semantic_model if semantic_retrieval else None,
                               "matches": len(semantic_index.audit_rows) if semantic_index else 0},
        "ai_review": {"enabled": ai_review, "confidence_threshold": ai_confidence_threshold,
                      "calls": len(ai_interactions),
                      "received": sum(item["status"] == "received" for item in ai_interactions),
                      "errors": sum(item["status"] == "error" for item in ai_interactions),
                      "deferred": sum(item["status"] == "deferred" for item in ai_interactions),
                      "cards_submitted": sum(item.get("card_count", 1) for item in ai_interactions)},
        "counts": {
            "parameter_definitions": len(definitions), "evidence_chunks": len(evidence),
            "applicable_parameter_definitions": len({card["parameter"]["id"] for card in observations}),
            "financial_facts": len(financial_facts), "observation_cards": len(observations),
            "financial_cards_ready": sum(1 for card in financial_cards if card["status"] == "found"),
            "review_queue": len(review_queue), "time_comparisons": len(time_rows),
            "peer_comparisons": len(peer_rows), "norm_comparisons": len(norm_rows),
        },
        "outputs": {
            "run_directory": str(run_dir.resolve()),
            "parameter_database": str((run_dir / "warehouse.sqlite3").resolve()),
            "financial_workbooks": [str(path.resolve()) for path in financial_workbooks],
            "company_metadata": [str(path.resolve()) for path in company_metadata],
            "observation_cards": str((run_dir / "observations" / "observation_cards.jsonl").resolve()),
            "semantic_matches": str((run_dir / "evidence" / "semantic_matches.jsonl").resolve()),
            "vector_store": str((run_dir / "vector_store").resolve()) if semantic_index else None,
            "review_queue": str((run_dir / "review" / "review_queue.jsonl").resolve()),
            "gemini_interactions": str((run_dir / "review" / "gemini_interactions.jsonl").resolve()),
        },
    }
    if scope is not None:
        summary["document_types"] = list(scope)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (output_store / "runs" / "LATEST").write_text(run_id, encoding="utf-8")
    return summary
