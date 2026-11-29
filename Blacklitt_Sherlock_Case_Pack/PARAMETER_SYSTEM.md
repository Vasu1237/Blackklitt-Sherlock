# Sector parameter and comparison system

## What it produces

The `parameterize` command converts an analysis run into one connected research
dataset:

- a searchable, page-cited evidence store;
- a normalized table containing every extracted financial line item;
- one observation card for each applicable company, year and parameter;
- a queue for AI or human review of narrative parameters;
- time, peer and norm comparison tables;
- a SQLite database for reliable machine use; and
- an Excel workbook for review, filtering and charts.

## Define sector parameters

Copy `config/parameters/mvp_parameters.json` and edit the copy. Every parameter
must follow `config/parameters/parameter_definition.schema.json`.

Use `financial_statement` when a parameter maps to an exact standardized line
item. Use `evidence_search` for policies, explanations and disclosures. Use
`external_data` for a source that has not yet been connected.

Categorical parameters must define mutually exclusive dropdown values. Missing
information is recorded as a status (`not_disclosed`, `not_applicable`,
`ambiguous` or `review_required`) and is not treated as a dropdown value.

## Run it

From the `Blacklitt_Sherlock_Case_Pack` folder:

```powershell
.venv\Scripts\blacklitt-data.exe parameterize `
  --parameters config\parameters\mvp_parameters.json `
  --analysis-run latest `
  --documents analyzed
```

Use `--documents all` when the evidence index should include every unique PDF
downloaded in the linked ingestion run. The faster `analyzed` option indexes the
annual reports already processed by the analysis pipeline.

## Output

```text
parameter_store/runs/<RUN_ID>/
  summary.json
  parameter_definitions.jsonl
  warehouse.sqlite3
  evidence/evidence_chunks.jsonl
  financial/financial_facts.jsonl
  observations/observation_cards.jsonl
  review/review_queue.jsonl
  comparisons/time.jsonl
  comparisons/peers.jsonl
  comparisons/norms.jsonl
  workbooks/blacklitt_analysis_dataset.xlsx
```

The Excel workbook is the human review surface. SQLite and JSONL remain the
machine-readable source so that manual spreadsheet changes cannot silently
alter the evidence record.

## Where AI is used

The system fills verified financial cards without AI. Narrative cards are first
populated with candidate evidence and a suggested dropdown code. Those cards
enter `review_queue.jsonl`, where an AI model can confirm the classification and
write a short explanation. Low-confidence, conflicting or unsupported cases
remain pending for a person. Calculations, allowed-value validation, citations
and comparisons stay deterministic.
