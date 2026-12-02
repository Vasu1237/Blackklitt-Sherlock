from __future__ import annotations

import argparse
import json
from pathlib import Path

from .catalog import connect, load_companies, status_summary
from .collector import DEFAULT_STORE, collect_documents, verify_run
from .analysis import analyze_ingestion_run
from .calibration import import_calibration_packs
from .parameters import build_parameter_layer
from .staging import DEFAULT_STAGING_STORE, STAGED_SOURCES, stage_source, verify_staged_run


ROOT = Path.cwd()
DEFAULT_DB = Path("data/catalog.sqlite3")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="blacklitt-data")
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = p.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="load the supplied company universe")
    init.add_argument("--universe", type=Path, default=Path("company_universe.csv"))

    collect = sub.add_parser(
        "collect", help="collect and classify NSE/BSE documents for exact company names"
    )
    collect.add_argument("--companies-file", type=Path, required=True)
    collect.add_argument("--years", type=int, default=5)
    collect.add_argument("--store", type=Path, default=DEFAULT_STORE)
    collect.add_argument("--universe", type=Path, default=Path("company_universe.csv"))
    collect.add_argument(
        "--document-types", default=None,
        help="comma-separated categories to collect, for example financial_results,auditor_change "
             "(default: all categories)",
    )

    verify = sub.add_parser("verify", help="check downloaded PDFs, hashes and annual-report coverage")
    verify.add_argument("--run", default="latest")
    verify.add_argument("--store", type=Path, default=DEFAULT_STORE)

    analyze = sub.add_parser(
        "analyze", help="extract, validate, compare and score downloaded annual reports"
    )
    analyze.add_argument("--run", default="latest", help="ingestion run id or latest")
    analyze.add_argument("--store", type=Path, default=DEFAULT_STORE)
    analyze.add_argument("--output", type=Path, default=Path("analysis_store"))
    analyze.add_argument("--symbol")
    analyze.add_argument("--no-docling", action="store_true")
    analyze.add_argument(
        "--document-types", default=None,
        help="comma-separated categories to read (default: the scope recorded by the collection "
             "run, else annual reports only)",
    )

    calibration = sub.add_parser("calibration-import", help="split selected fictional case packs into annual-report runs")
    calibration.add_argument("--packs-root", type=Path, required=True)
    calibration.add_argument("--pack-ids", required=True, help="comma-separated IDs, for example CAL-001,CAL-008")
    calibration.add_argument("--manifest", type=Path, default=Path("calibration_packs/manifest.csv"))
    calibration.add_argument("--output", type=Path, default=Path("calibration_store/passenger_vehicle_oem"))
    calibration.add_argument("--subsector", default="Passenger Vehicle OEM")

    parameterize = sub.add_parser(
        "parameterize", help="build parameter cards, financial tables and comparison outputs"
    )
    parameterize.add_argument(
        "--parameters", type=Path, required=True, help="sector parameter registry JSON"
    )
    parameterize.add_argument("--analysis-store", type=Path, default=Path("analysis_store"))
    parameterize.add_argument("--analysis-run", default="latest")
    parameterize.add_argument("--output", type=Path, default=Path("parameter_store"))
    parameterize.add_argument("--universe", type=Path, default=Path("company_universe.csv"))
    parameterize.add_argument("--ingestion-store", type=Path, default=DEFAULT_STORE)
    parameterize.add_argument(
        "--documents", choices=("analyzed", "all"), default="analyzed",
        help="index analyzed annual reports or every unique downloaded PDF",
    )
    parameterize.add_argument(
        "--include-drafts", action="store_true",
        help="include draft parameter definitions in this run",
    )
    parameterize.add_argument(
        "--sector", help="only build cards for companies in this sector",
    )
    parameterize.add_argument(
        "--ai-review", action="store_true",
        help="send only cited cards below the confidence threshold to Gemini",
    )
    parameterize.add_argument(
        "--ai-confidence-threshold", type=float, default=0.72,
        help="Gemini handoff threshold; default is 0.72",
    )
    parameterize.add_argument("--ai-model", help="optional Gemini model override")
    parameterize.add_argument("--semantic-retrieval", action="store_true", help="use sentence-embedding retrieval for similarly worded evidence")
    parameterize.add_argument("--semantic-model", default="sentence-transformers/all-MiniLM-L6-v2")
    parameterize.add_argument(
        "--financial-rules", type=Path, default=Path("config/financial_processing_rules.json"),
        help="financial-statement unit, scope and calculation rules JSON",
    )
    parameterize.add_argument(
        "--document-types", default=None,
        help="comma-separated categories to index (default: the scope recorded by the analysis "
             "run, else everything)",
    )

    stage = sub.add_parser(
        "stage-source", help="download an isolated source without exposing it downstream"
    )
    stage.add_argument("--source", choices=STAGED_SOURCES, required=True)
    stage.add_argument("--companies-file", type=Path, required=True)
    stage.add_argument("--years", type=int, default=5)
    stage.add_argument(
        "--bse-timeout", type=int, default=180,
        help="maximum seconds allowed for each company's BSE history",
    )
    stage.add_argument("--output", type=Path, default=DEFAULT_STAGING_STORE)
    stage.add_argument("--universe", type=Path, default=Path("company_universe.csv"))

    verify_staged = sub.add_parser(
        "verify-staged", help="verify isolated staged files and their hashes"
    )
    verify_staged.add_argument("--run", default="latest")
    verify_staged.add_argument("--store", type=Path, default=DEFAULT_STAGING_STORE)

    sub.add_parser("status", help="show company and document coverage")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    db = connect(args.db)
    try:
        if args.command == "init":
            count = load_companies(db, args.universe)
            print(f"Loaded {count} companies into {args.db}")
            return 0
        if args.command == "status":
            print(json.dumps(status_summary(db), indent=2))
            return 0
        if args.command == "collect":
            if db.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0:
                load_companies(db, args.universe)
            result = collect_documents(
                db, args.companies_file, store=args.store, years=args.years, progress=print,
                document_types=args.document_types,
            )
            print(json.dumps(result, indent=2))
            return 0 if result["ready_for_extraction"] else 1
        if args.command == "verify":
            result = verify_run(args.store, args.run)
            print(json.dumps(result, indent=2))
            return 0 if result["passed"] else 1
        if args.command == "analyze":
            result = analyze_ingestion_run(
                ingestion_store=args.store,
                output_store=args.output,
                run_id=args.run,
                symbol=args.symbol,
                use_docling=not args.no_docling,
                progress=print,
                document_types=args.document_types,
            )
            print(json.dumps({k: v for k, v in result.items() if k != "documents"}, indent=2))
            return 0 if result["ready"] == result["annual_reports_analyzed"] and not result.get("documents_failed") else 1
        if args.command == "calibration-import":
            result = import_calibration_packs(
                packs_root=args.packs_root, manifest_file=args.manifest,
                pack_ids=args.pack_ids.split(","), output=args.output, subsector=args.subsector,
            )
            print(json.dumps(result, indent=2))
            return 0 if result["ready_for_extraction"] else 1
        if args.command == "parameterize":
            result = build_parameter_layer(
                parameter_file=args.parameters,
                analysis_store=args.analysis_store,
                analysis_run_id=args.analysis_run,
                output_store=args.output,
                universe_file=args.universe,
                ingestion_store=args.ingestion_store,
                document_scope=args.documents,
                include_drafts=args.include_drafts,
                sector_filter=args.sector,
                ai_review=args.ai_review,
                ai_confidence_threshold=args.ai_confidence_threshold,
                ai_model=args.ai_model,
                semantic_retrieval=args.semantic_retrieval,
                semantic_model=args.semantic_model,
                financial_rules_file=args.financial_rules,
                document_types=args.document_types,
                progress=print,
            )
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "stage-source":
            if db.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0:
                load_companies(db, args.universe)
            result = stage_source(
                db, args.companies_file, source_type=args.source,
                store=args.output, years=args.years,
                bse_timeout_seconds=args.bse_timeout, progress=print,
            )
            print(json.dumps(result, indent=2))
            return 0 if result["download_errors"] == 0 else 1
        if args.command == "verify-staged":
            result = verify_staged_run(args.store, args.run)
            print(json.dumps(result, indent=2))
            return 0 if result["passed"] else 1
    finally:
        db.close()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

