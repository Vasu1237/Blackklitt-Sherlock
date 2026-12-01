# Sector parameter and comparison system

## What it produces

The `parameterize` command converts an analysis run into one connected research
dataset:

- a searchable, page-cited evidence store;
- a separate Excel financial-statement workbook for each company and year;
- one observation card for each applicable company, year and parameter;
- a queue for AI or human review of narrative parameters;
- time, peer and norm comparison tables;
- a SQLite database for non-financial research records only.

## Define sector parameters

Copy `config/parameters/mvp_parameters.json` and edit the copy. Every parameter
must follow `config/parameters/parameter_definition.schema.json`. The three
working registries are `auto_parameters_v6_1.json`, `realty_parameters_v6_1.json` and
`capital_goods_parameters_v6_1.json`. Each contains definitions for only its named
sector. The loader accepts a versioned registry object or a plain JSON list.

V6.1 calculation specifications use three explicit modes:

- `not_applicable`: no calculation is required; the parameter follows its normal extraction strategy.
- `direct_extraction`: extract the specified disclosure field using its source terms and extraction instruction.
- `derived`: evaluate the `expression_tree_v1` locally from uniquely matched, standardised financial facts normalised to INR crore.

The local evaluator supports `divide`, `multiply`, `add`, `subtract`, `average` and `sum_over_period`, plus multi-measure component expressions. Missing inputs are recorded as `not_disclosed`; ambiguous mappings are `review_required`. These diagnostics remain local and are not sent to Gemini. A derived value is only calculated when every required input can be resolved to the same company, financial year and scope. The current resolver uses standardised financial-statement facts; disclosures that exist only in narrative notes and cannot be mapped to such a fact remain unavailable for calculation.


Use `financial_statement` when a parameter maps to an exact standardized line
item. A financial formula may also use this strategy. When it includes an
explicit `calculation_spec`, the agent calculates it locally only from exact,
normalised statement rows; otherwise it records a local diagnostic rather than
inventing a result.
Use `evidence_search` for policies, explanations and disclosures. Use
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

Draft cards are excluded by default. To test the supplied Auto-sector draft
definitions against only Auto companies, run:

```powershell
.venv\Scripts\blacklitt-data.exe parameterize `
  --parameters auto_parameters_v6_1.json `
  --analysis-run latest `
  --documents all `
  --sector Auto `
  --include-drafts
```

## Output

```text
parameter_store/runs/<RUN_ID>/
  summary.json
  parameter_definitions.jsonl
  warehouse.sqlite3
  evidence/evidence_chunks.jsonl
  observations/observation_cards.jsonl
  review/review_queue.jsonl
  comparisons/time.jsonl
  comparisons/peers.jsonl
  comparisons/norms.jsonl

document_store/companies/<SYMBOL>/<FY>/financial_statements/<SOURCE>/
  <SYMBOL>_<FY>_financial_statements.xlsx
```

Every financial workbook contains six detailed vertical sheets: `Standalone
BS`, `Standalone P&L`, `Standalone CF`, `Consolidated BS`, `Consolidated P&L`
and `Consolidated CF`. Each sheet has only `Line Item` and `Value` columns,
with every primary-statement line item retained in annual-report order. The
SQLite database does not contain the extracted financial statements; it is
limited to parameter definitions, searchable evidence, observation cards,
review items and comparisons.

## Where AI is used

The system fills verified financial cards without AI. Narrative cards are first
populated with candidate evidence and a suggested dropdown code. Those cards
enter `review_queue.jsonl`, where an AI model can confirm the classification and
write a short explanation. Low-confidence, conflicting or unsupported cases
remain pending for a person. Calculations, allowed-value validation, citations
and comparisons stay deterministic.
