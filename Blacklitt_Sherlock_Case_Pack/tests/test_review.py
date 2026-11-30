from blacklitt_data.parameters.observations import _evidence_cards
from blacklitt_data.parameters.review import review_low_confidence_cards
from blacklitt_data.gemini import GeminiError


def _definition():
    return {
        "parameter_id": "revenue_method",
        "name": "Revenue method",
        "source_spec": {
            "extraction_question": "When is revenue recognised?",
            "search_terms": ["revenue"],
            "preferred_documents": ["annual_report"],
        },
        "value_spec": {
            "data_type": "categorical",
            "allowed_values": [
                {"code": "dispatch", "label": "On dispatch", "definition": "Control transfers on dispatch."},
                {"code": "delivery", "label": "On delivery", "definition": "Control transfers on delivery."},
            ],
        },
        "applicability": {"sectors": ["Auto"], "subsectors": ["*"]},
    }


def _card(confidence=0.7, evidence=True):
    return {
        "card_id": "card-1",
        "company": {"symbol": "CAL-001"},
        "period": {"financial_year": "FY2025-26"},
        "parameter": {"id": "revenue_method"},
        "status": "review_required",
        "value": {"normalized_code": None, "raw_value": None},
        "quality": {"confidence": confidence},
        "evidence": ([{"source_file": "report.pdf", "page": 4, "excerpt": "Revenue transfers on dispatch."}] if evidence else []),
    }


def test_only_cited_cards_below_point_72_are_sent_to_gemini():
    prompts = []

    def fake_generate(prompt, *, model):
        prompts.append((prompt, model))
        return "supported"

    records = review_low_confidence_cards(
        [_card(0.71), _card(0.72), _card(0.2, evidence=False)],
        {"revenue_method": _definition()}, threshold=0.72, generate_fn=fake_generate,
    )
    assert len(records) == 1
    assert records[0]["status"] == "received"
    assert records[0]["card_count"] == 1
    assert records[0]["cards"][0]["confidence"] == 0.71
    assert len(prompts) == 1


def test_routine_financial_diagnostics_stay_out_of_model_review():
    card = _card(0.45)
    card["quality"]["review_reasons"] = ["derived_metric_calculation_required"]
    records = review_low_confidence_cards(
        [card], {"revenue_method": _definition()}, threshold=0.72,
        generate_fn=lambda *_args, **_kwargs: "should not be called",
    )
    assert records == []


def test_review_calls_are_batched():
    prompts = []

    def fake_generate(prompt, *, model):
        prompts.append((prompt, model))
        return "supported"

    cards = [_card() for _ in range(3)]
    for index, card in enumerate(cards):
        card["card_id"] = f"card-{index}"
    records = review_low_confidence_cards(
        cards, {"revenue_method": _definition()}, threshold=0.72,
        generate_fn=fake_generate, batch_size=2,
    )
    assert [record["card_count"] for record in records] == [2, 1]
    assert len(prompts) == 2


def test_quota_error_defers_remaining_batches():
    calls = []

    def quota_limited(_prompt, *, model):
        calls.append(model)
        raise GeminiError(429, "Quota exceeded")

    cards = [_card() for _ in range(3)]
    for index, card in enumerate(cards):
        card["card_id"] = f"card-{index}"
    records = review_low_confidence_cards(
        cards, {"revenue_method": _definition()}, threshold=0.72,
        generate_fn=quota_limited, batch_size=2,
    )
    assert [record["status"] for record in records] == ["error", "deferred"]
    assert len(calls) == 1


def test_semantic_dropdown_mapping_is_kept_as_a_cited_candidate():
    definition = {
        **_definition(),
        "version": {"definition_version": "1.0.0"},
    }
    company = {
        "CAL-001": {"name": "Quorin Cars Ltd", "symbol": "CAL-001", "isin": "CAL-001",
                    "sector": "Auto", "subsector": "Passenger Vehicle OEM"}
    }
    summary = {"analysis_run_id": "run-1", "results": [{"symbol": "CAL-001", "period": "FY2025-26"}]}
    chunks = [{"chunk_id": "chunk-1", "symbol": "CAL-001", "period": "FY2025-26",
               "document_type": "annual_report", "source_file": "report.pdf", "page": 4,
               "text": "Revenue is recorded once cars are shipped to an authorised dealer.", "section": "Policy"}]

    class SemanticIndex:
        def search(self, **_kwargs):
            return chunks

        def classify_dropdown(self, _definition, _evidence):
            return "dispatch", 0.68, ["semantic_dropdown_match"]

    cards = _evidence_cards(definition, chunks, company, summary, "1.0.0", SemanticIndex())
    assert cards[0]["value"]["normalized_code"] == "dispatch"
    assert cards[0]["quality"]["confidence"] >= 0.72
    assert cards[0]["quality"]["extraction_method"] == "semantic_assisted"
    assert cards[0]["evidence"][0]["page"] == 4
