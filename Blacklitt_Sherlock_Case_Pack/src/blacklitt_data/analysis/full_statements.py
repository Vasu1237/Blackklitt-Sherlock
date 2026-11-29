from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable


SCOPES = ("standalone", "consolidated")
STATEMENTS = ("balance_sheet", "profit_and_loss", "cash_flow")

_HEADING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "balance_sheet",
        re.compile(r"\bbalance\s+sheet(?:\s+as\s+at)?\b", re.I),
    ),
    (
        "profit_and_loss",
        re.compile(r"\bstatement\s+of\s+profit\s+and\s+loss\b|\bprofit\s*&\s*loss\s+account\b", re.I),
    ),
    (
        "cash_flow",
        re.compile(r"\bstatement\s+of\s+cash\s+flows?\b|\bcash\s+flows?\s+statement\b", re.I),
    ),
]

_CONTENT_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "balance_sheet": tuple(
        re.compile(pattern, re.I)
        for pattern in (
            r"\bassets\b", r"\bequity\s+and\s+liabilit", r"\bnon-current assets\b",
            r"\bcurrent liabilities\b", r"\btotal assets\b", r"\bequity share capital\b",
        )
    ),
    "profit_and_loss": tuple(
        re.compile(pattern, re.I)
        for pattern in (
            r"\brevenue from operations\b", r"\btotal income\b", r"\bexpenses\b",
            r"\bprofit before tax\b", r"\btax expense\b", r"\bearnings per (?:equity )?share\b",
        )
    ),
    "cash_flow": tuple(
        re.compile(pattern, re.I)
        for pattern in (
            r"\boperating activities\b", r"\binvesting activities\b", r"\bfinancing activities\b",
            r"\bcash and cash equivalents\b", r"\bnet cash\b", r"\bworking capital\b",
        )
    ),
}

_IGNORE_LABEL = re.compile(
    r"^(?:particulars?|notes?|note\s+no\.?|page\s+no\.?|as at|year ended|"
    r"march\s+31|31\s+march|material accounting policies|the accompanying notes|"
    r"for and on behalf|as per report|membership number|din|udin|page)$",
    re.I,
)


def _heading_pairs(text: str) -> list[tuple[str, str]]:
    flattened = " ".join(text.split())
    pairs: list[tuple[str, str]] = []
    for scope in SCOPES:
        for statement, pattern in _HEADING_PATTERNS:
            combined = re.compile(rf"{scope}\s+(?:{pattern.pattern})", re.I)
            if combined.search(flattened):
                pairs.append((scope, statement))
    return pairs


def _infer_statement(text: str) -> tuple[str | None, int]:
    scores = {
        statement: sum(1 for pattern in patterns if pattern.search(text))
        for statement, patterns in _CONTENT_PATTERNS.items()
    }
    statement = max(scores, key=scores.get)
    return (statement, scores[statement]) if scores[statement] >= 2 else (None, scores[statement])


def _scope(text: str, full_pairs: list[tuple[str, str]]) -> str | None:
    lowered = text.lower()
    found = [scope for scope in SCOPES if scope in lowered]
    if len(found) == 1:
        return found[0]
    page_scopes = {scope for scope, _statement in full_pairs}
    return next(iter(page_scopes)) if len(page_scopes) == 1 else None


def _standardized_label(
    label: str,
    statement: str,
    patterns: Iterable[tuple[str, str, re.Pattern[str]]],
) -> str | None:
    for pattern_statement, standard_label, pattern in patterns:
        if pattern_statement == statement and pattern.search(label):
            return standard_label
    return None


def _parse_rows(
    text: str, *, scope: str, statement: str, page: int, region: int,
    source_file: Path, standard_patterns: Iterable[tuple[str, str, re.Pattern[str]]],
) -> list[dict[str, Any]]:
    from arx.parse.rows import split_text_line

    rows: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        if re.search(r"the accompanying notes are an integral part|as per report of even date|for and on behalf of the board", raw_line, re.I):
            break
        parsed = split_text_line(raw_line)
        if parsed is None:
            continue
        label, values = parsed
        label = " ".join(label.split()).strip(" :")
        label = re.sub(r"\s+(?:\d{1,3}(?:\([a-z]\))?|[A-Z]?\d{1,3}[A-Z])$", "", label, flags=re.I).strip()
        if len(values) < 2 or not label or len(label) > 300 or _IGNORE_LABEL.match(label):
            continue
        current, prior = values[-2], values[-1]
        rows.append(
            {
                "statement": statement,
                "scope": scope,
                "line_item": label,
                "standardized_line_item": _standardized_label(label, statement, standard_patterns),
                "value_1": current,
                "value_2": prior,
                "page": page,
                "region": region,
                "row_order": line_number,
                "raw_label": " ".join(raw_line.split())[:500],
                "match": "full_statement_layout",
                "source_file": str(source_file.resolve()),
            }
        )
    return rows


def extract_full_statement_facts(
    pdf_path: Path, standard_patterns: Iterable[tuple[str, str, re.Pattern[str]]],
) -> list[dict[str, Any]]:
    """Extract every visible row from six primary financial statements.

    Candidate pages are located from explicit standalone/consolidated statement
    headings. Landscape report pages are split into their printed left and
    right halves before rows are parsed, which prevents adjacent statements
    from being merged.
    """
    import pdfplumber
    from pypdf import PdfReader

    candidate_pages: list[int] = []
    for page_number, page in enumerate(PdfReader(str(pdf_path)).pages, start=1):
        text = page.extract_text() or ""
        if _heading_pairs(text):
            candidate_pages.append(page_number)

    facts: list[dict[str, Any]] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_number in candidate_pages:
            page = pdf.pages[page_number - 1]
            full_text = page.extract_text(layout=True) or page.extract_text() or ""
            full_pairs = _heading_pairs(full_text)
            if not full_pairs:
                continue
            if page.width / page.height >= 1.25:
                midpoint = page.width / 2
                regions = [page.crop((0, 0, midpoint, page.height)), page.crop((midpoint, 0, page.width, page.height))]
            else:
                regions = [page]
            for region_number, region in enumerate(regions, start=1):
                text = region.extract_text(layout=True) or region.extract_text() or ""
                region_pairs = _heading_pairs(text)
                inferred, score = _infer_statement(text)
                if region_pairs:
                    scope, statement = region_pairs[0]
                elif inferred is not None and score >= 2:
                    statement = inferred
                    scope = _scope(text, full_pairs)
                else:
                    continue
                if scope is None:
                    continue
                region_rows = _parse_rows(
                    text, scope=scope, statement=statement, page=page_number,
                    region=region_number, source_file=pdf_path,
                    standard_patterns=standard_patterns,
                )
                if len(region_rows) >= 2:
                    facts.extend(region_rows)

    page_counts: dict[tuple[str, str], dict[int, int]] = {}
    for fact in facts:
        group = (fact["scope"], fact["statement"])
        counts = page_counts.setdefault(group, {})
        counts[fact["page"]] = counts.get(fact["page"], 0) + 1
    selected_pages: dict[tuple[str, str], set[int]] = {}
    for group, counts in page_counts.items():
        anchor = max(counts, key=lambda page: (counts[page], -page))
        selected_pages[group] = {
            page for page, count in counts.items()
            if abs(page - anchor) <= 3 and count >= 2
        }

    facts = [
        fact for fact in facts
        if fact["page"] in selected_pages.get((fact["scope"], fact["statement"]), set())
    ]
    unique: dict[tuple[str, str, str, int, int, int], dict[str, Any]] = {}
    for fact in facts:
        key = (
            fact["scope"], fact["statement"], fact["line_item"].casefold(),
            fact["page"], fact["region"], fact["row_order"],
        )
        unique.setdefault(key, fact)
    return sorted(
        unique.values(),
        key=lambda row: (
            SCOPES.index(row["scope"]), STATEMENTS.index(row["statement"]),
            row["page"], row["region"], row["row_order"],
        ),
    )
