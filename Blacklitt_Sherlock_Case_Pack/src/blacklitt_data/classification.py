from __future__ import annotations

import re
from typing import Iterable


DOCUMENT_TYPES = (
    "annual_report",
    "financial_results",
    "investor_presentation",
    "earnings_call_transcript",
    "related_party_transactions",
    "auditor_change",
    "credit_rating",
)


def parse_document_types(value: str | Iterable[str] | None) -> tuple[str, ...] | None:
    """Validate an optional document-category restriction.

    Returns None when no restriction applies (nothing given, or every category
    named), so the default pipeline behaviour is unchanged.
    """
    if value is None:
        return None
    items = value.split(",") if isinstance(value, str) else list(value)
    items = [str(item).strip().lower() for item in items if str(item).strip()]
    if not items:
        return None
    unknown = [item for item in items if item not in DOCUMENT_TYPES]
    if unknown:
        raise ValueError(
            f"Unknown document type(s): {', '.join(unknown)}. Allowed: {', '.join(DOCUMENT_TYPES)}"
        )
    selected = tuple(kind for kind in DOCUMENT_TYPES if kind in items)
    return None if selected == DOCUMENT_TYPES else selected


def _text(*values: object) -> str:
    return " ".join(str(value or "") for value in values).lower()


def classify_document(*, source: str, category: str = "", title: str = "", url: str = "") -> str | None:
    """Return a canonical class only when the filing is unambiguous.

    Unknown/weak matches return None. This is intentional: the MVP must not put
    an ordinary analyst-meeting notice into the transcript folder, for example.
    """
    text = _text(category, title, url)
    compact = re.sub(r"[^a-z0-9]+", " ", text)

    if "annual report" in compact and any(phrase in compact for phrase in ("web link", "weblink", "providing link")):
        return None
    if "annual report" in compact or "reg 34 1" in compact:
        return "annual_report"
    if "related party" in compact or "regulation 23 9" in compact or "reg 23 9" in compact:
        return "related_party_transactions"
    if "credit rating" in compact or "rating revision" in compact:
        return "credit_rating"
    if re.search(r"\b(statutor(?:y|ily)|secretarial) auditor", compact) and re.search(
        r"\b(appointment|change|resignation|cessation|re appointment|reappointment)\b", compact
    ):
        return "auditor_change"
    if "change in auditors" in compact or "resignation of statutory auditor" in compact:
        return "auditor_change"
    if "investor presentation" in compact or "investor ppt" in compact or "investor ppts" in compact:
        return "investor_presentation"
    if "transcript" in compact and any(
        phrase in compact for phrase in ("earnings", "concall", "conference call", "investor", "analyst", "call")
    ):
        return "earnings_call_transcript"
    if source == "bse" and ("concalls" in compact or "earnings call transcript" in compact):
        return "earnings_call_transcript"
    if any(
        phrase in compact
        for phrase in (
            "financial results",
            "financial result updates",
            "integrated filing financial",
            "quarterly results",
            "annual results",
        )
    ):
        return "financial_results"
    if source == "bse" and re.search(r"\bquarterly\b", compact):
        return "financial_results"
    return None


def fiscal_period(from_year: object, to_year: object) -> str:
    start, end = str(from_year).strip(), str(to_year).strip()
    return f"FY{start}-{end[-2:]}" if start and end else "period_unknown"


def infer_period(text: str, published_year: int | None = None) -> str:
    value = text or ""
    match = re.search(
        r"(?i)\b(?:FY|financial\s+year)\s*([12]\d{3})\s*[-_/]\s*(?:[12]\d)?(\d{2})\b",
        value,
    )
    if match:
        return f"FY{match.group(1)}-{match.group(2)}"
    match = re.search(r"(?i)\bFY\s*(\d{2})\s*[-_/]\s*(\d{2})\b", value)
    if match:
        return f"FY20{match.group(1)}-{match.group(2)}"
    return f"Published-{published_year}" if published_year else "period_unknown"
