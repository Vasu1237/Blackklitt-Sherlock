from blacklitt_data.classification import classify_document, fiscal_period, infer_period


def test_strong_exchange_labels_are_classified():
    assert classify_document(source="nse", category="Investor Presentation", title="") == "investor_presentation"
    assert classify_document(source="nse", category="Credit Rating", title="") == "credit_rating"
    assert classify_document(source="nse", category="Change in Auditors", title="Change in Statutory Auditors") == "auditor_change"
    assert classify_document(source="bse", category="quarterly Result", title="Financial Results") == "financial_results"


def test_meeting_notice_is_not_misclassified_as_transcript():
    assert classify_document(
        source="nse",
        category="Analysts/Institutional Investor Meet/Con. Call Updates",
        title="Intimation of investor call on 5 May",
    ) is None
    assert classify_document(
        source="nse",
        category="Analysts/Institutional Investor Meet/Con. Call Updates",
        title="Transcript of earnings call",
    ) == "earnings_call_transcript"


def test_period_helpers():
    assert fiscal_period("2024", "2025") == "FY2024-25"
    assert infer_period("Results Q1 FY2025-26") == "FY2025-26"
    assert infer_period("Annual Report for the financial year 2025-26") == "FY2025-26"
    assert infer_period("notice", 2025) == "Published-2025"


def test_annual_report_web_link_letter_is_not_treated_as_report():
    assert classify_document(
        source="bse",
        title="Issuance of letter providing Web-link of the Annual Report for FY 2025-26",
    ) is None
