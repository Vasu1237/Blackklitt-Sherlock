# Blacklitt Sherlock Case System

## 1. Purpose

Blacklitt Sherlock is a provenance-first research system for listed Indian
companies. It is designed to retrieve exchange disclosures, organise the
source material, extract financial and narrative evidence from annual reports,
apply sector-specific parameter definitions, and prepare cited observations for
comparison across years, companies and configured reference rules.

The current case scope covers three sectors:

- Auto
- Realty
- Capital Goods

The system is deliberately evidence-led. Every stored document, financial fact,
observation and comparison can be traced back to an original source file and,
where extracted from a report, to a page number.

## 2. What the system accepts

### Company input

The starting input is a plain-text or CSV list of exact company names. A
plain-text list has one company name per line. Names are resolved against
`company_universe.csv`, which contains the company name, NSE symbol, ISIN,
sector and industry classification.

```text
input/
  company_names.txt
```

This exact-name requirement prevents the system from collecting reports for a
similarly named but different company.

### Parameter definitions

The system uses sector-specific parameter definition files:

| Sector | Definition file | Current definitions |
| --- | --- | ---: |
| Auto | `auto_parameters_v6_1.json` | 57 |
| Realty | `realty_parameters_v6_1.json` | 65 |
| Capital Goods | `capital_goods_parameters_v6_1.json` | 54 |

Each file contains definitions only for its own sector. These V6.1 registries are the only active sector registries. Definitions that are
relevant to more than one sector are held separately within every applicable
sector file, so a sector run does not mix unrelated definitions.

Each definition specifies:

- the accounting, operating, audit, governance or external topic to examine;
- the sector and sub-sector to which it applies;
- the value type, units and, where relevant, allowed dropdown values;
- search terms and preferred document types;
- the evidence question to answer;
- comparison settings for time, peers and configured reference rules;
- confidence thresholds and review conditions; and
- version and effective-date information.

## 3. Current source coverage

### Connected production sources

The main collection process retrieves public filings and announcements from:

- National Stock Exchange of India (NSE)
- BSE Ltd. (BSE)

It currently classifies and collects the following exchange document classes:

- annual reports;
- financial results;
- investor presentations;
- earnings-call transcripts;
- related-party transaction disclosures;
- auditor appointment, change and resignation notices; and
- credit-rating notices.

Annual reports are required for a collection run to be ready for extraction.
The other classes are retained where found and are recorded as unavailable
where no suitable filing is located.

### Isolated source staging

A separate staging area has been created for Statements on Impact of Audit
Qualifications obtained from NSE and BSE financial-result filings. This area
is intentionally separate from the main document catalogue and the research
outputs. A staged source is retained with its source link and file hash, but is
not used by the main processing flow until it has passed a separate integration
and validation step.

```text
source_staging/
  audit_qualification_impact/
  runs/<RUN_ID>/
```

The following sources are not yet connected to the system: RERA records, Vahan
registrations, vehicle dispatches and exports, tender and contract-award data,
courts and tribunals, government incentive records, standalone audit filings,
shareholding filings, corporate-governance filings and company website
disclosures.

## 4. End-to-end operating flow

```text
Exact company list
       |
       v
Identity resolution from company universe
       |
       v
NSE/BSE collection and document classification
       |
       v
File, provenance and coverage verification
       |
       v
Annual-report text, page ledger and statement extraction
       |
       v
Financial validation and deterministic issue checks
       |
       v
Evidence search using sector parameter definitions
       |
       v
Observation cards and company-year financial workbooks
       |
       v
Time, peer and configured-reference comparisons
       |
       v
Structured research outputs and review queue
```

Each stage writes its own run folder. A later stage reads a completed run from
the preceding stage, rather than overwriting prior evidence. This makes every
result reproducible and auditable.

## 5. Collection and classification

For each submitted company, the system uses its saved NSE symbol and ISIN to
query the exchanges. It captures document metadata before classifying a filing.
Classification uses filing titles, categories and document context to assign a
document type.

The collector is conservative. It does not substitute a loosely related file
when an expected document is missing. For example, an invitation to an analyst
call is not stored as an earnings-call transcript.

Both exchange copies are retained when available. Where the same document is
received from both exchanges, the file hash identifies duplicates without
removing provenance.

## 6. Document and provenance storage

Collected source files are stored outside the application code in a consistent
company, period, document-type and exchange hierarchy.

```text
document_store/
  companies/
    <NSE_SYMBOL>/
      <REPORTING_PERIOD>/
        <DOCUMENT_TYPE>/
          nse/*.pdf
          bse/*.pdf
  runs/
    <RUN_ID>/
      input/
      companies.json
      manifest.jsonl
      coverage.csv
      errors.jsonl
      summary.json
      verification.json
```

The collection manifest records, for every retrieved file:

- company identity and reporting period;
- exchange and source record identifier;
- filing title, type and classification basis;
- original source link;
- local storage path;
- file size and SHA-256 hash; and
- download status.

`data/catalog.sqlite3` holds collection metadata and document catalogue
information. It does not replace the original files: the original PDFs remain
the primary evidence.

## 7. Collection readiness checks

Before annual-report processing begins, the system verifies:

- the submitted companies were resolved exactly;
- each required annual report was found;
- downloaded files are valid PDFs;
- stored hashes match the recorded hashes;
- the manifest and coverage report are present; and
- download errors are recorded rather than ignored.

A collection run is ready only when its `summary.json` and
`verification.json` show successful coverage and file verification.

## 8. Annual-report processing

The processing stage selects an annual report for each company and financial
year in the completed collection run. It produces a page-level working record
for each report.

```text
analysis_store/
  runs/<RUN_ID>/
    summary.json
    companies/<NSE_SYMBOL>/<FINANCIAL_YEAR>/
      document/
        document.md
        pages.json
      statements/
        statements.json
        financial_statements.xlsx
      validation/
        invariants.json
      red_flags.json
      scorecard.json
      comparison/
```

### Document record

The document reader creates:

- full extracted text for the report; and
- a page-by-page text ledger in `pages.json`.

The page ledger is the citation layer. Any later evidence item can retain the
source report, page number and excerpt rather than relying on an uncited
summary.

### Financial-statement extraction

The statement reader extracts all available line items, in report order, from:

- standalone balance sheet;
- standalone statement of profit and loss;
- standalone cash-flow statement;
- consolidated balance sheet;
- consolidated statement of profit and loss; and
- consolidated cash-flow statement.

For each line item, the system retains both current-year and comparative values
where disclosed, the reporting scope, statement type, raw label, standardised
label where available, source page, row position and source file.

## 9. Company-year financial workbooks

Financial statement values are written to one Excel workbook for every
company, financial year and source location.

```text
document_store/companies/<NSE_SYMBOL>/<FINANCIAL_YEAR>/financial_statements/<SOURCE>/
  <NSE_SYMBOL>_<FINANCIAL_YEAR>_financial_statements.xlsx
```

Every workbook uses six detailed, vertical sheets:

1. `Standalone BS`
2. `Standalone P&L`
3. `Standalone CF`
4. `Consolidated BS`
5. `Consolidated P&L`
6. `Consolidated CF`

Each row represents one financial-statement line item and has only two columns:
`Line Item` and `Value`. This keeps the workbook directly usable for numerical
inspection while preserving one company and one year per file.

Financial statements are kept in these Excel workbooks and source PDFs. They
are not stored in the research database.

## 10. Financial validation and issue checks

The system tests complete accounting relationships where all required values
are available. Examples include the balance-sheet equation and statement links.
It does not treat incomplete subtotals or unavailable items as a failed check.

It also applies deterministic issue checks to extracted figures and collected
document classes. These checks create review leads with the figures and pages
that caused the result; they do not alter source data or replace evidence.

Each company-year receives a scorecard. Downstream parameter processing is
allowed only when the scorecard confirms that:

- financial facts were extracted;
- all extracted facts have page citations;
- financial-statement coverage is recorded; and
- applicable complete accounting relationships pass.

## 11. Evidence search and observation cards

After a report has passed its scorecard, the parameter layer creates a
searchable evidence index from the selected documents. It searches the
page-cited text using the terms and preferred document types set in the
appropriate sector parameter file.

For every applicable company, year, scope and parameter, the system creates an
observation card. The card is the standard unit used for narrative findings and
standardised numerical observations.

An observation card records:

- company, symbol, ISIN, sector and sub-sector;
- financial year and standalone or consolidated scope;
- parameter ID, name and definition version;
- finding status: found, not disclosed, not applicable, ambiguous or review
  required;
- raw and normalised values, units, currency and explanation where relevant;
- allowed dropdown code for categorical parameters where identified;
- page-cited evidence excerpts;
- confidence, extraction method and review reasons; and
- run, definition and creation provenance.

Observation cards are written as JSONL so each card can be read, checked and
compared independently.

```text
parameter_store/runs/<RUN_ID>/observations/observation_cards.jsonl
```

## 12. Parameter output store

Each parameter run writes an independent output folder.

```text
parameter_store/
  runs/<RUN_ID>/
    summary.json
    parameter_definitions.jsonl
    evidence/evidence_chunks.jsonl
    observations/observation_cards.jsonl
    review/review_queue.jsonl
    comparisons/time.jsonl
    comparisons/peers.jsonl
    comparisons/norms.jsonl
    warehouse.sqlite3
```

The JSONL files provide transparent records for each definition, evidence
chunk, observation and comparison. `warehouse.sqlite3` is a convenient
research index for parameter definitions, evidence, observation cards, review
items and comparisons. It does not contain the extracted financial statements.

## 13. Comparisons

The system produces three forms of comparison from standardised observation
cards:

- **Time comparison:** identifies changes for the same company and parameter
  across financial years.
- **Peer comparison:** compares companies within the configured peer group and
  sector context.
- **Configured-reference comparison:** tests an observation against a defined
  comparison rule where the parameter supplies one.

Comparison rows retain the underlying observation references, so differences
can be traced back to the cited card rather than treated as standalone claims.

## 14. Run identifiers and reproducibility

Every collection, analysis and parameter operation creates a timestamped run
folder. The latest completed run is recorded in a `LATEST` marker under the
corresponding `runs` directory.

This structure allows the same company list and parameter definitions to be
run again without replacing the earlier result. It also supports direct review
of the source material, extraction record, validation result and final card for
any finding.

## 15. Main commands

Run the following from the `Blacklitt_Sherlock_Case_Pack` folder.

### Set up the local environment

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[analysis,dev]"
.venv\Scripts\blacklitt-data.exe init
```

### Collect exchange documents

```powershell
.venv\Scripts\blacklitt-data.exe collect `
  --companies-file input\company_names.txt `
  --years 5
```

### Verify a collection run

```powershell
.venv\Scripts\blacklitt-data.exe verify --run latest
```

### Process annual reports

```powershell
.venv\Scripts\blacklitt-data.exe analyze --run latest --no-docling
```

### Build Auto parameter outputs

```powershell
.venv\Scripts\blacklitt-data.exe parameterize `
  --parameters auto_parameters_v6_1.json `
  --analysis-run latest `
  --documents all `
  --sector Auto `
  --include-drafts
```

Replace the parameter file and sector with `realty_parameters_v6_1.json` / `Realty`
or `capital_goods_parameters_v6_1.json` / `Capital Goods` for the other sector
runs.

### Verify isolated audit-qualification staging

```powershell
.venv\Scripts\blacklitt-data.exe stage-source `
  --source audit_qualification_impact `
  --companies-file input\company_names.txt `
  --years 5

.venv\Scripts\blacklitt-data.exe verify-staged --run latest
```

### Restrict a run to chosen document categories (optional)

`collect`, `analyze` and `parameterize` accept `--document-types`, a comma-separated
list of categories. Without it, every stage behaves as before. A restricted
collection records its scope in `summary.json`, and `analyze` and `parameterize`
inherit it, so the flag only needs to be given once.

```powershell
.venv\Scripts\blacklitt-data.exe collect `
  --companies-file input\company_names_other_electrical.txt `
  --years 3 --document-types financial_results,auditor_change

.venv\Scripts\blacklitt-data.exe verify --run latest
.venv\Scripts\blacklitt-data.exe analyze --run latest --no-docling
.venv\Scripts\blacklitt-data.exe parameterize `
  --parameters capital_goods_parameters_v6_1.json --analysis-run latest `
  --documents all --sector "Capital Goods" --include-drafts
```

In a restricted run:

- annual reports are not downloaded, and `financial_results` becomes the required
  coverage type; excluded categories show as `excluded` in `coverage.csv`;
- categories other than annual reports get a page-cited text ledger only, and the
  parameter layer indexes that ledger as evidence;
- annual-report statement extraction does not run, so no financial facts or V6.1
  observation cards are produced. The registries and calculation logic are unchanged.

## 16. Current system boundary

The system currently provides a complete path from exact company names to
exchange filings, source-organised storage, annual-report extraction,
company-year financial workbooks, parameter observation cards and comparison
outputs for the connected sources.

Every output is designed to retain its original source path, document context,
page citation and run identifier. This ensures that the case analysis remains
grounded in the collected disclosures and can be checked at every stage.
