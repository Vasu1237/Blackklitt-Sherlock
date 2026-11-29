# Blacklitt analysis pipeline

## End-to-end flow

1. `collect` resolves exact company names and downloads official NSE/BSE files.
2. `verify` checks file integrity, provenance and required annual-report coverage.
3. `analyze` selects one annual report per company and reporting period.
4. The document reader creates full text and a page-by-page citation ledger.
5. The statement reader extracts every row from both standalone and
   consolidated balance sheets, profit-and-loss statements and cash-flow
   statements, including the current and prior-year values.
6. Finvariant checks only complete accounting equations. Incomplete subtotals
   are not treated as failures.
7. Deterministic red-flag rules run over the cited facts and collected document
   classes.
8. The scorecard blocks downstream agent work unless facts exist, citation
   coverage is at least 95%, and the accounting checks pass.
9. When two periods are available, paragraph-level year-on-year changes are
   written to the company comparison folder.
10. `parameterize` loads the approved Parameter Definition Cards and creates
    cited evidence chunks from the collected documents.
11. Every line item from the standalone and consolidated balance sheet,
    profit-and-loss statement and cash-flow statement is written to one Excel
    workbook per company, financial year and source; narrative parameters
    become structured observation cards.
12. Narrative conclusions that need interpretation are placed in the review
    queue for AI-assisted classification and human approval.
    Formula-based financial parameters are also placed there with their cited
    component evidence when an exact value cannot yet be calculated safely.
13. The system generates time, peer and configured-norm comparisons, then
    writes research JSONL and SQLite outputs to `parameter_store/`. Financial
    Excel files are stored inside each company's `document_store/` folder.

The parameter layer, its input format and its output folders are documented in
`PARAMETER_SYSTEM.md`.

## Reused public components

- `annual-report-extraction-tool`: Schedule III table extraction and OCR fallback.
- `finvariant`: deterministic financial-statement consistency checks.
- `Docling`: optional richer PDF structure; the normal MVP path uses the faster
  page ledger and does not require this large dependency.

The following repositories informed Blacklitt-owned modules rather than being
copied wholesale:

- `edgar-insight-agent`: paragraph-level comparison design.
- `financial-red-flag-auditor-skill`: explicit, evidence-backed rule design.
- `LEDGER`: hard gates, scorecards and file-based stage handoffs.

Pinned repository versions and license details are in
`THIRD_PARTY_NOTICES.md`.

## Readiness contract

`scorecard.json` is the handoff contract for later agents. A report is ready
only when all of the following are true:

- at least one financial fact was extracted;
- every extracted fact identifies its source page;
- balance-sheet, profit-and-loss and cash-flow coverage is recorded;
- every applicable complete accounting equation passes.

Red flags do not fail extraction. They are review leads and always carry the
specific figures and pages that triggered them.
