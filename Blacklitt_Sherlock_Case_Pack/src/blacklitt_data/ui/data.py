"""Read-only access to pipeline run folders for the web UI.

Every reader resolves paths inside a known store and rejects identifiers that
could escape it. Nothing here modifies collection, analysis or parameter
outputs; the only writes go to the separate ``ui_store`` folder.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.&\-]{0,80}$")
DECISIONS = ("supported", "ambiguous", "unsupported")
STORE_KINDS = ("collection", "analysis", "parameter")
NUMERIC_CHANGE = 0.20  # relative year-on-year move that marks a numeric cell as changed


class NotFound(LookupError):
    """Raised when a run, company or record does not exist."""


def _safe(value: str, what: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.match(value) or ".." in value:
        raise NotFound(f"Invalid {what}: {value!r}")
    return value


def _inside(base: Path, *parts: str) -> Path:
    path = base.joinpath(*parts).resolve()
    if path != base.resolve() and base.resolve() not in path.parents:
        raise NotFound("Path outside store")
    return path


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in lines if line.strip()]


def _value(card: dict[str, Any]) -> float | None:
    """Common-basis number only, as the pipeline's comparisons use (V6.1).

    A raw reported figure is never compared, and a multi-measure value (a dict
    of named components) is not a single number.
    """
    candidate = card.get("value", {}).get("normalized_value")
    if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
        return float(candidate)
    return None


def _mode(definition: dict[str, Any]) -> str:
    spec = definition.get("calculation_spec") or definition.get("source_spec", {}).get("calculation_spec") or {}
    return spec.get("mode") or ("legacy_formula" if spec else "none")


@dataclass
class Workspace:
    """The set of store folders one UI session reads from."""

    document_store: Path = Path("document_store")
    analysis_store: Path = Path("analysis_store")
    parameter_store: Path = Path("parameter_store")
    ui_store: Path = Path("ui_store")
    _cache: dict[tuple[str, float], Any] = field(default_factory=dict, repr=False)

    # ----- runs -------------------------------------------------------------
    def _store(self, kind: str) -> Path:
        return {"collection": self.document_store, "analysis": self.analysis_store,
                "parameter": self.parameter_store}[kind]

    def run_dir(self, kind: str, run_id: str = "latest") -> Path:
        runs = self._store(kind) / "runs"
        if run_id == "latest":
            marker = runs / "LATEST"
            if not marker.exists():
                raise NotFound(f"No {kind} runs yet")
            run_id = marker.read_text(encoding="utf-8").strip()
        path = _inside(runs, _safe(run_id, "run id"))
        if not (path / "summary.json").exists():
            raise NotFound(f"{kind} run not found: {run_id}")
        return path

    def list_runs(self, kind: str) -> list[dict[str, Any]]:
        runs = self._store(kind) / "runs"
        if not runs.exists():
            return []
        latest = (runs / "LATEST").read_text(encoding="utf-8").strip() if (runs / "LATEST").exists() else None
        rows = []
        for path in sorted(runs.iterdir(), reverse=True):
            summary = _read_json(path / "summary.json") if path.is_dir() else None
            if summary is None:
                continue
            rows.append({"run_id": path.name, "latest": path.name == latest,
                         "created_at": summary.get("created_at"), "headline": _headline(kind, summary)})
        return rows

    def overview(self) -> dict[str, Any]:
        result: dict[str, Any] = {"stores": {}}
        for kind in STORE_KINDS:
            runs = self.list_runs(kind)
            entry: dict[str, Any] = {"path": str(self._store(kind).resolve()), "runs": runs}
            if runs:
                summary = _read_json(self.run_dir(kind) / "summary.json", {})
                entry["latest"] = {"run_id": next((r["run_id"] for r in runs if r["latest"]), runs[0]["run_id"]),
                                   "headline": _headline(kind, summary)}
            result["stores"][kind] = entry
        return result

    # ----- collection -------------------------------------------------------
    def coverage(self, run_id: str = "latest") -> dict[str, Any]:
        import csv
        run = self.run_dir("collection", run_id)
        rows: list[dict[str, Any]] = []
        if (run / "coverage.csv").exists():
            with (run / "coverage.csv").open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        return {"run_id": run.name, "summary": _read_json(run / "summary.json", {}),
                "verification": _read_json(run / "verification.json"), "coverage": rows,
                "errors": _read_jsonl(run / "errors.jsonl")}

    # ----- analysis ---------------------------------------------------------
    def analysis_companies(self, run_id: str = "latest") -> dict[str, Any]:
        run = self.run_dir("analysis", run_id)
        summary = _read_json(run / "summary.json", {})
        rows = []
        for result in summary.get("results", []):
            symbol, period = result["symbol"], result["period"]
            folder = run / "companies" / symbol / period
            flags = _read_json(folder / "red_flags.json", [])
            scorecard = result.get("scorecard") or _read_json(folder / "scorecard.json", {})
            rows.append({
                "symbol": symbol, "period": period,
                "ready": bool(scorecard.get("ready_for_agent_analysis")),
                "gates": scorecard.get("gates", {}), "metrics": scorecard.get("metrics", {}),
                "red_flags": len(flags),
                "high_flags": sum(1 for flag in flags if flag.get("severity") == "high"),
                "pages": (result.get("text") or {}).get("pages"),
            })
        return {"run_id": run.name, "ingestion_run": summary.get("ingestion_run"),
                "created_at": summary.get("created_at"),
                "analyzed": summary.get("annual_reports_analyzed"), "ready": summary.get("ready"),
                "rows": rows}

    def _company_folder(self, run_id: str, symbol: str, period: str) -> Path:
        run = self.run_dir("analysis", run_id)
        folder = _inside(run / "companies", _safe(symbol, "symbol"), _safe(period, "period"))
        if not folder.exists():
            raise NotFound(f"No analysis for {symbol} {period}")
        return folder

    def company_year(self, run_id: str, symbol: str, period: str) -> dict[str, Any]:
        folder = self._company_folder(run_id, symbol, period)
        statements = _read_json(folder / "statements" / "statements.json", {}) or {}
        facts = [
            {key: fact.get(key) for key in ("scope", "statement", "line_item", "value_1", "value_2", "page", "row_index")}
            for fact in statements.get("facts", [])
        ]
        comparisons = sorted(p.stem for p in (folder.parent / "comparisons").glob("*_to_*.json")) \
            if (folder.parent / "comparisons").exists() else []
        periods = sorted(p.name for p in folder.parent.iterdir() if p.is_dir() and p.name != "comparisons")
        return {
            "symbol": symbol, "period": period, "periods": periods,
            "scorecard": _read_json(folder / "scorecard.json", {}),
            "red_flags": _read_json(folder / "red_flags.json", []),
            "invariants": _read_json(folder / "validation" / "invariants.json"),
            "document": _read_json(folder / "document" / "document_metadata.json"),
            "statement_status": statements.get("status"),
            "statement_summaries": statements.get("summaries", {}),
            "facts": facts, "comparisons": comparisons,
        }

    def page(self, run_id: str, symbol: str, period: str, page: int) -> dict[str, Any]:
        folder = self._company_folder(run_id, symbol, period)
        pages = _read_json(folder / "document" / "pages.json", []) or []
        for item in pages:
            if int(item.get("page", 0)) == int(page):
                return {"symbol": symbol, "period": period, "page": int(page),
                        "page_count": len(pages), "text": item.get("text", "")}
        raise NotFound(f"Page {page} not found for {symbol} {period}")

    def paragraph_comparison(self, run_id: str, symbol: str, name: str) -> dict[str, Any]:
        run = self.run_dir("analysis", run_id)
        path = _inside(run / "companies", _safe(symbol, "symbol"), "comparisons", _safe(name, "comparison") + ".json")
        data = _read_json(path)
        if data is None:
            raise NotFound(f"Comparison not found: {name}")
        return data

    # ----- parameters -------------------------------------------------------
    def _cached_jsonl(self, path: Path) -> list[dict[str, Any]]:
        try:
            key = (str(path), path.stat().st_mtime)
        except FileNotFoundError:
            return []
        if key not in self._cache:
            self._cache = {k: v for k, v in self._cache.items() if k[0] != str(path)}
            self._cache[key] = _read_jsonl(path)
        return self._cache[key]

    def parameter_summary(self, run_id: str = "latest") -> dict[str, Any]:
        run = self.run_dir("parameter", run_id)
        definitions = self._cached_jsonl(run / "parameter_definitions.jsonl")
        cards = self._cached_jsonl(run / "observations" / "observation_cards.jsonl")
        by_param: dict[str, Counter] = defaultdict(Counter)
        for card in cards:
            by_param[card["parameter"]["id"]][card["status"]] += 1
        params = [
            {"parameter_id": d["parameter_id"], "name": d["name"], "category": d.get("category"),
             "mode": _mode(d), "methods": len(d.get("acceptable_methods") or []),
             "description": d.get("description"), "data_type": d.get("value_spec", {}).get("data_type"),
             "status": d.get("version", {}).get("status"),
             "peer": d.get("comparison_spec", {}).get("peer"), "time_series": d.get("comparison_spec", {}).get("time_series"),
             "cards": sum(by_param[d["parameter_id"]].values()), "status_counts": dict(by_param[d["parameter_id"]])}
            for d in definitions
        ]
        companies = sorted({(c["company"]["symbol"], c["company"]["name"], c["company"]["sector"],
                             c["company"].get("subsector")) for c in cards})
        return {"run_id": run.name, "summary": _read_json(run / "summary.json", {}), "parameters": params,
                "companies": [{"symbol": s, "name": n, "sector": sec, "subsector": sub} for s, n, sec, sub in companies],
                "periods": sorted({c["period"]["financial_year"] for c in cards})}

    def definition(self, run_id: str, parameter_id: str) -> dict[str, Any]:
        run = self.run_dir("parameter", run_id)
        for item in self._cached_jsonl(run / "parameter_definitions.jsonl"):
            if item["parameter_id"] == parameter_id:
                return item
        raise NotFound(f"Parameter not found: {parameter_id}")

    def observations(self, run_id: str = "latest", *, symbol: str | None = None,
                     parameter_id: str | None = None, status: str | None = None,
                     period: str | None = None) -> list[dict[str, Any]]:
        run = self.run_dir("parameter", run_id)
        cards = self._cached_jsonl(run / "observations" / "observation_cards.jsonl")
        return [
            card for card in cards
            if (not symbol or card["company"]["symbol"] == symbol)
            and (not parameter_id or card["parameter"]["id"] == parameter_id)
            and (not status or card["status"] == status)
            and (not period or card["period"]["financial_year"] == period)
        ]

    def card(self, run_id: str, card_id: str) -> dict[str, Any]:
        for card in self.observations(run_id):
            if card["card_id"] == card_id:
                return card
        raise NotFound(f"Card not found: {card_id}")

    def peer_matrix(self, run_id: str, parameter_id: str, scope: str | None = None) -> dict[str, Any]:
        """Company x year view of one parameter with peer-deviation and change markers.

        Peers are companies in the same sub-group. A categorical value is marked
        ``minority`` when fewer than a quarter of the sub-group's reporting companies
        share it that year. A numeric value is marked ``outlier`` when it sits more
        than three scaled median absolute deviations from the sub-group median. A
        cell is marked ``changed`` when its code differs from the prior year or its
        number moved by at least ``NUMERIC_CHANGE``.
        """
        definition = self.definition(run_id, parameter_id)
        cards = [c for c in self.observations(run_id, parameter_id=parameter_id)
                 if not scope or c["period"]["scope"] == scope]
        periods = sorted({c["period"]["financial_year"] for c in cards})
        groups: dict[str, dict[str, Any]] = {}
        for card in cards:
            company = card["company"]
            row = groups.setdefault(company["symbol"], {
                "symbol": company["symbol"], "name": company["name"], "sector": company["sector"],
                "subsector": company.get("subsector"), "cells": {}})
            cell = {
                "card_id": card["card_id"], "status": card["status"], "scope": card["period"]["scope"],
                "code": card["value"].get("normalized_code"), "value": _value(card),
                "confidence": card["quality"]["confidence"], "requires_review": card["quality"]["requires_review"],
                "evidence_count": len(card.get("evidence", [])), "markers": [],
            }
            existing = row["cells"].get(card["period"]["financial_year"])
            # Prefer standalone, then the more confident card, when two scopes exist.
            if existing is None or (cell["scope"] == "standalone" and existing["scope"] != "standalone") or \
                    (cell["scope"] == existing["scope"] and cell["confidence"] > existing["confidence"]):
                row["cells"][card["period"]["financial_year"]] = cell

        # Peers are the companies in the same sub-group (for example passenger-vehicle
        # OEMs vs two-wheeler OEMs); comparing across sub-groups would flag business
        # differences as accounting differences.
        stats: dict[str, dict[str, Any]] = {}
        subgroups = sorted({row.get("subsector") or row["sector"] for row in groups.values()})
        for period in periods:
            stats[period] = {}
            for subgroup in subgroups:
                found = [row["cells"][period] for row in groups.values()
                         if (row.get("subsector") or row["sector"]) == subgroup
                         and period in row["cells"] and row["cells"][period]["status"] == "found"]
                codes = Counter(cell["code"] for cell in found if cell["code"])
                numbers = [cell["value"] for cell in found if cell["value"] is not None]
                entry: dict[str, Any] = {"reporting": len(found), "codes": dict(codes)}
                if numbers:
                    median = statistics.median(numbers)
                    mad = statistics.median(abs(v - median) for v in numbers) * 1.4826
                    entry.update({"median": median, "mad": mad, "min": min(numbers), "max": max(numbers)})
                stats[period][subgroup] = entry
                for cell in found:
                    cell["peer_median"] = entry.get("median")
                    if cell["code"] and len(found) >= 4 and codes[cell["code"]] / len(found) < 0.25:
                        cell["markers"].append("minority")
                    if cell["value"] is not None and len(numbers) >= 4 and entry.get("mad"):
                        if abs(cell["value"] - entry["median"]) / entry["mad"] > 3:
                            cell["markers"].append("outlier")
        for row in groups.values():
            previous = None
            for period in periods:
                cell = row["cells"].get(period)
                if not cell or cell["status"] != "found":
                    continue
                if previous and previous["code"] and cell["code"] and previous["code"] != cell["code"]:
                    cell["markers"].append("changed")
                elif previous and previous["value"] and cell["value"] is not None and \
                        abs(cell["value"] - previous["value"]) / abs(previous["value"]) >= NUMERIC_CHANGE:
                    cell["markers"].append("changed")
                previous = cell
            row["flags"] = sorted({m for cell in row["cells"].values() for m in cell["markers"]})
        rows = sorted(groups.values(), key=lambda r: (r.get("subsector") or r["sector"], -len(r["flags"]), r["symbol"]))
        return {"parameter": {k: definition.get(k) for k in ("parameter_id", "name", "description", "category")},
                "data_type": definition.get("value_spec", {}).get("data_type"),
                "allowed_values": definition.get("value_spec", {}).get("allowed_values", []),
                "periods": periods, "subgroups": subgroups, "stats": stats, "rows": rows}

    def engine(self, run_id: str = "latest") -> dict[str, Any]:
        """What the V6.1 engine did in this run: modes, outcomes and their reasons."""
        run = self.run_dir("parameter", run_id)
        definitions = self._cached_jsonl(run / "parameter_definitions.jsonl")
        cards = self._cached_jsonl(run / "observations" / "observation_cards.jsonl")
        summary = _read_json(run / "summary.json", {})
        modes = Counter(_mode(d) for d in definitions)
        mode_of = {d["parameter_id"]: _mode(d) for d in definitions}
        outcomes: Counter = Counter()
        reasons: Counter = Counter()
        examples: dict[str, str] = {}
        calculated = diagnostics = 0
        for card in cards:
            outcomes[(mode_of.get(card["parameter"]["id"], "none"), card["status"])] += 1
            for reason in card["quality"].get("review_reasons", []):
                reasons[(reason, card["status"])] += 1
                examples.setdefault(reason, card["card_id"])
            calculated += bool(card.get("provenance", {}).get("calculation"))
            diagnostics += bool(card.get("provenance", {}).get("calculation_diagnostic"))
        missing_inputs = Counter(
            input_id for card in cards
            for input_id in card.get("provenance", {}).get("calculation_diagnostic", {}).get("missing_input_ids", []))
        return {
            "run_id": run.name, "registry_id": summary.get("registry_id"),
            "registry_version": summary.get("registry_version"),
            "modes": dict(modes), "definitions": len(definitions),
            "methods_listed": sum(bool(d.get("acceptable_methods")) for d in definitions),
            "cards": len(cards), "status_counts": dict(Counter(c["status"] for c in cards)),
            "outcomes": [{"mode": m, "status": s, "cards": n} for (m, s), n in sorted(outcomes.items())],
            "reasons": [{"reason": r, "status": s, "cards": n, "example_card": examples.get(r)}
                        for (r, s), n in reasons.most_common()],
            "calculated": calculated, "diagnostics": diagnostics,
            "top_missing_inputs": [{"input_id": k, "cards": v} for k, v in missing_inputs.most_common(8)],
            "financial_processing": summary.get("financial_processing"),
            "ai_review": summary.get("ai_review"), "counts": summary.get("counts", {}),
        }

    def comparisons(self, run_id: str, kind: str, *, symbol: str | None = None,
                    parameter_id: str | None = None) -> list[dict[str, Any]]:
        files = {"time": "time.jsonl", "peers": "peers.jsonl", "norms": "norms.jsonl"}
        if kind not in files:
            raise NotFound(f"Unknown comparison type: {kind}")
        run = self.run_dir("parameter", run_id)
        rows = self._cached_jsonl(run / "comparisons" / files[kind])
        return [r for r in rows if (not symbol or r.get("symbol") == symbol)
                and (not parameter_id or r.get("parameter_id") == parameter_id)]

    def leads(self, run_id: str = "latest") -> list[dict[str, Any]]:
        """Triage list: every place the outputs suggest an analyst should look."""
        run = self.run_dir("parameter", run_id)
        names = {d["parameter_id"]: d["name"] for d in self._cached_jsonl(run / "parameter_definitions.jsonl")}
        leads: list[dict[str, Any]] = []
        for row in self.comparisons(run_id, "time"):
            changed = row.get("category_changed") is True
            pct = row.get("percentage_change")
            if changed or (isinstance(pct, (int, float)) and abs(pct) >= 0.5):
                leads.append({"kind": "practice_change", "symbol": row["symbol"], "company_name": row.get("company_name"),
                              "parameter_id": row["parameter_id"], "parameter": names.get(row["parameter_id"]),
                              "period": row["newer_period"],
                              "detail": f"{row['older_period']}: {row['older_value']} → {row['newer_period']}: {row['newer_value']}",
                              "weight": 3 if changed else 2})
        for row in self.comparisons(run_id, "norms"):
            if row.get("norm_status") == "outside_norm":
                leads.append({"kind": "outside_norm", "symbol": row["symbol"], "company_name": row.get("company_name"),
                              "parameter_id": row["parameter_id"], "parameter": names.get(row["parameter_id"]),
                              "period": row["period"], "detail": f"{row.get('value')} — {row.get('norm_detail')}", "weight": 2})
        minority: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in self.comparisons(run_id, "peers"):
            if row.get("status") == "compared" and row.get("category_count") is not None and row.get("peer_count"):
                if row["peer_count"] >= 4 and row["category_count"] / row["peer_count"] < 0.25:
                    minority[(row["symbol"], row["parameter_id"])].append(row)
        for (symbol, parameter_id), rows in minority.items():
            latest = max(rows, key=lambda r: r["period"])
            leads.append({"kind": "peer_deviation", "symbol": symbol, "company_name": latest.get("company_name"),
                          "parameter_id": parameter_id, "parameter": names.get(parameter_id), "period": latest["period"],
                          "detail": f"'{latest['value']}' held by {latest['category_count']} of {latest['peer_count']} in {latest['peer_group']} ({len(rows)} yr)",
                          "weight": 3})
        try:
            analysis = self.analysis_companies("latest")
        except NotFound:
            analysis = {"rows": []}
        for row in analysis["rows"]:
            if row["red_flags"]:
                leads.append({"kind": "red_flag", "symbol": row["symbol"], "company_name": None, "parameter_id": None,
                              "parameter": f"{row['red_flags']} deterministic flag(s)", "period": row["period"],
                              "detail": "See company-year page", "weight": 2 if row["high_flags"] else 1})
        score = Counter()
        for lead in leads:
            score[lead["symbol"]] += lead["weight"]
        for lead in leads:
            lead["company_score"] = score[lead["symbol"]]
        return sorted(leads, key=lambda l: (-l["company_score"], l["symbol"], -l["weight"], l["period"] or ""))

    # ----- review -----------------------------------------------------------
    def _decisions_file(self) -> Path:
        return self.ui_store / "review_decisions.jsonl"

    def decisions(self, run_id: str) -> dict[str, dict[str, Any]]:
        run = self.run_dir("parameter", run_id).name
        latest: dict[str, dict[str, Any]] = {}
        for row in _read_jsonl(self._decisions_file()):
            if row.get("parameter_run_id") == run:
                latest[row["queue_id"]] = row
        return latest

    def review_queue(self, run_id: str = "latest") -> list[dict[str, Any]]:
        run = self.run_dir("parameter", run_id)
        decided = self.decisions(run.name)
        items = []
        for item in self._cached_jsonl(run / "review" / "review_queue.jsonl"):
            merged = dict(item)
            decision = decided.get(item["queue_id"])
            merged["decision"] = decision
            merged["ui_status"] = decision["decision"] if decision else "pending"
            items.append(merged)
        return items

    def record_decision(self, run_id: str, queue_id: str, *, decision: str, code: str | None = None,
                        note: str = "", reviewer: str = "") -> dict[str, Any]:
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
        run = self.run_dir("parameter", run_id).name
        item = next((i for i in self.review_queue(run) if i["queue_id"] == queue_id), None)
        if item is None:
            raise NotFound(f"Review item not found: {queue_id}")
        allowed = {v["code"] for v in item.get("allowed_values", [])}
        if code and allowed and code not in allowed:
            raise ValueError(f"code must be one of {', '.join(sorted(allowed))}")
        record = {"parameter_run_id": run, "queue_id": queue_id, "card_id": item["card_id"],
                  "decision": decision, "code": code or None, "note": note.strip()[:2000],
                  "reviewer": reviewer.strip()[:80] or None,
                  "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.ui_store.mkdir(parents=True, exist_ok=True)
        ignore = self.ui_store / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        with self._decisions_file().open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record


def _headline(kind: str, summary: dict[str, Any]) -> dict[str, Any]:
    if kind == "collection":
        keys = ("requested_companies", "annual_reports", "ready_for_extraction", "source")
        return {k: summary.get(k) for k in keys if k in summary}
    if kind == "analysis":
        return {"annual_reports_analyzed": summary.get("annual_reports_analyzed"), "ready": summary.get("ready"),
                "ingestion_run": summary.get("ingestion_run")}
    counts = summary.get("counts", {})
    return {"registry_id": summary.get("registry_id"), "sector": summary.get("sector_filter"),
            "observation_cards": counts.get("observation_cards"), "review_queue": counts.get("review_queue"),
            "peer_comparisons": counts.get("peer_comparisons"), "analysis_run_id": summary.get("analysis_run_id")}


def iter_ids(values: Iterable[str]) -> list[str]:
    return [v for v in values if _SAFE_ID.match(v)]
