import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from blacklitt_data.ui.data import NotFound, Workspace
from blacklitt_data.ui.server import serve

RUN_A, RUN_P = "20260101_000000", "20260101_010000"
CODES = {"dispatch_to_dealer": "On dispatch", "retail_to_customer": "On retail"}


def _jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _card(symbol: str, year: str, code: str | None = None, value: float | None = None,
          parameter: str = "rev_trigger", status: str = "found", review: bool = False) -> dict:
    return {
        "card_id": f"{symbol}-{year}-{parameter}",
        "company": {"name": f"{symbol} Ltd", "symbol": symbol, "isin": symbol, "sector": "Auto", "subsector": "pv_oem"},
        "period": {"financial_year": year, "scope": "standalone"},
        "parameter": {"id": parameter, "name": parameter.replace("_", " "), "definition_version": "1.0"},
        "status": status,
        "value": {"data_type": "categorical" if code else "number", "normalized_code": code,
                  "normalized_value": value, "reported_value": value},
        "evidence": [{"document_type": "annual_report", "source_file": "x.pdf", "page": 2, "excerpt": "Revenue is recognised"}],
        "quality": {"confidence": 0.6 if review else 0.9, "extraction_method": "rule_assisted",
                    "requires_review": review, "review_reasons": ["confidence_below_minimum"] if review else []},
        "provenance": {"analysis_run_id": RUN_A, "parameter_registry_version": "1", "created_at": "x"},
    }


@pytest.fixture()
def ws(tmp_path: Path) -> Workspace:
    analysis = tmp_path / "analysis_store" / "runs" / RUN_A
    results = []
    for symbol in ("AAA", "BBB"):
        for year in ("FY2024-25", "FY2025-26"):
            folder = analysis / "companies" / symbol / year
            (folder / "document").mkdir(parents=True)
            (folder / "document" / "pages.json").write_text(json.dumps(
                [{"page": 1, "text": "Cover"}, {"page": 2, "text": "Revenue is recognised on dispatch."}]))
            (folder / "statements").mkdir()
            (folder / "statements" / "statements.json").write_text(json.dumps({"status": "ok", "facts": [
                {"scope": "standalone", "statement": "profit_and_loss", "line_item": "Revenue from Operations",
                 "value_1": 100.0, "value_2": 90.0, "page": 2}]}))
            flags = [{"rule_id": "RF-CF-001", "severity": "high", "title": "t", "detail": "d", "evidence": []}] \
                if symbol == "BBB" and year == "FY2025-26" else []
            (folder / "red_flags.json").write_text(json.dumps(flags))
            scorecard = {"ready_for_agent_analysis": True, "gates": {"statements_extracted": True},
                         "metrics": {"facts_extracted": 1, "citation_coverage": 1.0}}
            (folder / "scorecard.json").write_text(json.dumps(scorecard))
            results.append({"symbol": symbol, "period": year, "scorecard": scorecard, "text": {"pages": 2}})
    (analysis / "summary.json").write_text(json.dumps({"analysis_run_id": RUN_A, "ingestion_run": "ing",
                                                       "annual_reports_analyzed": 4, "ready": 4, "results": results}))
    (analysis.parent / "LATEST").write_text(RUN_A)

    param = tmp_path / "parameter_store" / "runs" / RUN_P
    definition = {"parameter_id": "rev_trigger", "name": "rev trigger", "category": "accounting_policy",
                  "value_spec": {"data_type": "categorical",
                                 "allowed_values": [{"code": c, "label": l} for c, l in CODES.items()]},
                  "comparison_spec": {"peer": True, "time_series": True}, "version": {"status": "draft"}}
    cards = []
    for symbol in ("AAA", "BBB", "CCC", "DDD", "EEE"):
        for year in ("FY2024-25", "FY2025-26"):
            code = "retail_to_customer" if symbol == "EEE" else "dispatch_to_dealer"
            if symbol == "BBB" and year == "FY2025-26":
                code = "retail_to_customer"
            cards.append(_card(symbol, year, code=code, review=(symbol == "DDD")))
    _jsonl(param / "parameter_definitions.jsonl", [definition])
    _jsonl(param / "observations" / "observation_cards.jsonl", cards)
    _jsonl(param / "review" / "review_queue.jsonl", [
        {"queue_id": f"review_{c['card_id']}", "card_id": c["card_id"], "symbol": c["company"]["symbol"],
         "period": c["period"]["financial_year"], "parameter_id": "rev_trigger", "question": "When?",
         "allowed_values": definition["value_spec"]["allowed_values"], "suggested_code": c["value"]["normalized_code"],
         "review_reasons": c["quality"]["review_reasons"], "evidence": c["evidence"], "status": "pending"}
        for c in cards if c["quality"]["requires_review"]])
    _jsonl(param / "comparisons" / "time.jsonl", [
        {"symbol": "BBB", "company_name": "BBB Ltd", "parameter_id": "rev_trigger", "older_period": "FY2024-25",
         "newer_period": "FY2025-26", "older_value": "dispatch_to_dealer", "newer_value": "retail_to_customer",
         "category_changed": True}])
    _jsonl(param / "comparisons" / "peers.jsonl", [
        {"symbol": "EEE", "company_name": "EEE Ltd", "parameter_id": "rev_trigger", "period": y, "peer_group": "pv_oem",
         "peer_count": 5, "value": "retail_to_customer", "category_count": 1, "status": "compared"}
        for y in ("FY2024-25",)])
    _jsonl(param / "comparisons" / "norms.jsonl", [])
    (param / "summary.json").write_text(json.dumps({"parameter_run_id": RUN_P, "counts": {"observation_cards": len(cards)}}))
    (param.parent / "LATEST").write_text(RUN_P)
    return Workspace(tmp_path / "document_store", tmp_path / "analysis_store", tmp_path / "parameter_store", tmp_path / "ui_store")


def test_overview_lists_runs_and_handles_missing_store(ws: Workspace) -> None:
    overview = ws.overview()
    assert overview["stores"]["collection"]["runs"] == []
    assert overview["stores"]["analysis"]["latest"]["run_id"] == RUN_A
    assert overview["stores"]["parameter"]["latest"]["headline"]["observation_cards"] == 10


def test_company_views_and_cited_page(ws: Workspace) -> None:
    rows = ws.analysis_companies()["rows"]
    assert {(r["symbol"], r["red_flags"]) for r in rows if r["period"] == "FY2025-26"} == {("AAA", 0), ("BBB", 1)}
    detail = ws.company_year("latest", "AAA", "FY2025-26")
    assert detail["facts"][0]["page"] == 2 and detail["periods"] == ["FY2024-25", "FY2025-26"]
    assert "dispatch" in ws.page("latest", "AAA", "FY2025-26", 2)["text"]
    with pytest.raises(NotFound):
        ws.page("latest", "AAA", "FY2025-26", 9)


@pytest.mark.parametrize("symbol", ["../etc", "..", "a/b", "", "x" * 200])
def test_unsafe_identifiers_are_rejected(ws: Workspace, symbol: str) -> None:
    with pytest.raises(NotFound):
        ws.company_year("latest", symbol, "FY2025-26")
    with pytest.raises(NotFound):
        ws.run_dir("analysis", "../../" + symbol)


def test_peer_matrix_marks_minority_practice_and_change(ws: Workspace) -> None:
    matrix = ws.peer_matrix("latest", "rev_trigger")
    rows = {r["symbol"]: r for r in matrix["rows"]}
    assert matrix["periods"] == ["FY2024-25", "FY2025-26"]
    assert "minority" in rows["EEE"]["cells"]["FY2024-25"]["markers"]
    assert "changed" in rows["BBB"]["cells"]["FY2025-26"]["markers"]
    assert rows["AAA"]["flags"] == []
    assert matrix["rows"][0]["symbol"] in {"BBB", "EEE"}  # flagged companies sort first


def test_peer_matrix_compares_within_subgroup_and_marks_numeric_moves(tmp_path: Path) -> None:
    run = tmp_path / "parameter_store" / "runs" / RUN_P
    definition = {"parameter_id": "warranty_rate", "name": "warranty rate", "value_spec": {"data_type": "percentage"},
                  "comparison_spec": {"peer": True, "time_series": True}}
    cards = []
    # Four car makers near 1.25%, four two-wheeler makers near 0.7%: neither group is an outlier
    # inside its own sub-group, though cars would look high against a pooled median.
    for i, (sub, base) in enumerate([("pv_oem", 1.25)] * 4 + [("two_wheeler", 0.7)] * 4):
        for year, bump in (("FY2024-25", 0), ("FY2025-26", 0)):
            card = _card(f"C{i}", year, value=base + i * 0.01 + bump, parameter="warranty_rate")
            card["company"]["subsector"] = sub
            cards.append(card)
    cards[1]["value"]["normalized_value"] = 0.9  # C0 cuts its rate 28% in FY2025-26
    _jsonl(run / "parameter_definitions.jsonl", [definition])
    _jsonl(run / "observations" / "observation_cards.jsonl", cards)
    (run / "summary.json").write_text("{}")
    (run.parent / "LATEST").write_text(RUN_P)
    matrix = Workspace(parameter_store=tmp_path / "parameter_store").peer_matrix("latest", "warranty_rate")
    assert matrix["subgroups"] == ["pv_oem", "two_wheeler"]
    assert matrix["stats"]["FY2024-25"]["two_wheeler"]["median"] == pytest.approx(0.755)
    rows = {r["symbol"]: r for r in matrix["rows"]}
    assert all(not r["cells"]["FY2024-25"]["markers"] for r in rows.values())
    assert sorted(rows["C0"]["cells"]["FY2025-26"]["markers"]) == ["changed", "outlier"]


def test_leads_rank_changes_and_peer_deviations(ws: Workspace) -> None:
    leads = ws.leads()
    kinds = {(l["symbol"], l["kind"]) for l in leads}
    assert ("BBB", "practice_change") in kinds and ("EEE", "peer_deviation") in kinds and ("BBB", "red_flag") in kinds
    assert leads[0]["symbol"] == "BBB"


def test_review_decision_is_written_only_to_ui_store(ws: Workspace, tmp_path: Path) -> None:
    before = (tmp_path / "parameter_store" / "runs" / RUN_P / "review" / "review_queue.jsonl").read_text()
    queue = ws.review_queue()
    assert [i["ui_status"] for i in queue] == ["pending", "pending"]
    item = queue[0]
    with pytest.raises(ValueError):
        ws.record_decision("latest", item["queue_id"], decision="maybe")
    with pytest.raises(ValueError):
        ws.record_decision("latest", item["queue_id"], decision="supported", code="not_a_code")
    ws.record_decision("latest", item["queue_id"], decision="supported", code="dispatch_to_dealer", note=" ok ")
    assert ws.review_queue()[0]["ui_status"] == "supported"
    assert (tmp_path / "ui_store" / ".gitignore").read_text() == "*\n"
    after = (tmp_path / "parameter_store" / "runs" / RUN_P / "review" / "review_queue.jsonl").read_text()
    assert before == after


def test_http_api_round_trip(ws: Workspace) -> None:
    httpd = serve(ws, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never route localhost via a proxy
    try:
        def get(path: str):
            with opener.open(base + path) as res:
                return res.status, res.headers.get("Content-Type"), res.read()

        status, ctype, body = get("/")
        assert status == 200 and ctype.startswith("text/html") and b"Blacklitt" in body
        assert json.loads(get(f"/api/parameters/{RUN_P}/matrix/rev_trigger")[2])["parameter"]["parameter_id"] == "rev_trigger"
        assert get("/app.js")[1].startswith(("application/javascript", "text/javascript"))
        with pytest.raises(urllib.error.HTTPError) as err:
            get("/api/analysis/latest/company/AAA/..%2F..")
        assert err.value.code == 404
        queue = json.loads(get("/api/parameters/latest/review")[2])
        request = urllib.request.Request(
            f"{base}/api/parameters/latest/review/{queue[0]['queue_id']}", method="POST",
            data=json.dumps({"decision": "ambiguous"}).encode(), headers={"Content-Type": "application/json"})
        with opener.open(request) as res:
            assert res.status == 201
        bad = urllib.request.Request(f"{base}/api/parameters/latest/review/{queue[0]['queue_id']}", method="POST",
                                     data=b"decision=x", headers={"Content-Type": "text/plain"})
        with pytest.raises(urllib.error.HTTPError) as err:
            opener.open(bad)
        assert err.value.code == 415
        assert get("/../../etc/passwd")[2].startswith(b"<!doctype html>")  # falls back to the app shell
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_engine_summary_counts_modes_outcomes_and_diagnostics(tmp_path: Path) -> None:
    run = tmp_path / "parameter_store" / "runs" / RUN_P
    derived = {"parameter_id": "dso", "name": "dso", "value_spec": {"data_type": "number"},
               "comparison_spec": {"peer": True, "time_series": True},
               "acceptable_methods": [{"method_id": "avg", "method_name": "Average"}],
               "calculation_spec": {"mode": "derived", "engine": "expression_tree_v1",
                                    "expression": {"operation": "divide", "arguments": [{"input": "r"}, {"input": "s"}]}}}
    na = {"parameter_id": "policy", "name": "policy", "value_spec": {"data_type": "categorical"},
          "comparison_spec": {"peer": True, "time_series": True}, "calculation_spec": {"mode": "not_applicable"}}
    ok = _card("AAA", "FY2025-26", value=40.0, parameter="dso")
    ok["provenance"]["calculation"] = {"engine": "expression_tree_v1", "input_facts": [{"input_id": "r", "normalized_value_inr_crore": 10}]}
    missing = _card("BBB", "FY2025-26", parameter="dso", status="not_disclosed")
    missing["value"]["normalized_value"] = None
    missing["quality"]["review_reasons"] = ["calculation_inputs_missing"]
    missing["provenance"]["calculation_diagnostic"] = {"reason": "calculation_inputs_missing", "missing_input_ids": ["s"]}
    _jsonl(run / "parameter_definitions.jsonl", [derived, na])
    _jsonl(run / "observations" / "observation_cards.jsonl", [ok, missing, _card("AAA", "FY2025-26", code="x", parameter="policy")])
    (run / "summary.json").write_text(json.dumps({"registry_id": "auto_v6_1", "financial_processing": {"facts_normalised_to_inr_crore": 9}}))
    (run.parent / "LATEST").write_text(RUN_P)
    ws = Workspace(parameter_store=tmp_path / "parameter_store")
    engine = ws.engine()
    assert engine["modes"] == {"derived": 1, "not_applicable": 1} and engine["methods_listed"] == 1
    assert engine["calculated"] == 1 and engine["diagnostics"] == 1
    assert engine["top_missing_inputs"] == [{"input_id": "s", "cards": 1}]
    assert {"reason": "calculation_inputs_missing", "status": "not_disclosed", "cards": 1,
            "example_card": missing["card_id"]} in engine["reasons"]
    assert {p["parameter_id"]: p["mode"] for p in ws.parameter_summary()["parameters"]} == {"dso": "derived", "policy": "not_applicable"}


def test_peer_matrix_never_compares_raw_reported_values(tmp_path: Path) -> None:
    # V6.1 compares only common-basis (normalised) numbers; a raw figure must not enter peer stats.
    run = tmp_path / "parameter_store" / "runs" / RUN_P
    _jsonl(run / "parameter_definitions.jsonl", [{"parameter_id": "rev", "name": "rev", "value_spec": {"data_type": "number"},
                                                  "comparison_spec": {"peer": True, "time_series": True}}])
    cards = [_card(f"C{i}", "FY2025-26", value=100.0 + i, parameter="rev") for i in range(4)]
    cards[0]["value"]["normalized_value"] = None  # raw only (unknown unit) -> must be left out
    cards[0]["value"]["reported_value"] = 9_999_999.0
    multi = _card("C9", "FY2025-26", parameter="rev")
    multi["value"]["normalized_value"] = {"a": 1.0, "b": 2.0}
    _jsonl(run / "observations" / "observation_cards.jsonl", cards + [multi])
    (run / "summary.json").write_text("{}")
    (run.parent / "LATEST").write_text(RUN_P)
    matrix = Workspace(parameter_store=tmp_path / "parameter_store").peer_matrix("latest", "rev")
    stats = matrix["stats"]["FY2025-26"]["pv_oem"]
    assert stats["max"] == 103.0 and stats["min"] == 101.0
    rows = {r["symbol"]: r for r in matrix["rows"]}
    assert rows["C0"]["cells"]["FY2025-26"]["value"] is None and rows["C9"]["cells"]["FY2025-26"]["value"] is None
