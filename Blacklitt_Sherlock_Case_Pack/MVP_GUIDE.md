# NSE/BSE document collection MVP

This MVP accepts exact company names from `company_universe.csv`, resolves each
company by its saved NSE symbol and ISIN, collects official NSE and BSE filings,
classifies them before download, and validates the resulting PDF files.

## Included document classes

- Annual reports (required coverage check)
- Financial results
- Investor presentations
- Earnings-call transcripts
- Related-party transaction disclosures
- Auditor appointment, change or resignation notices
- Credit-rating notices

The collector deliberately ignores weak matches. For example, an invitation to
an analyst call is not filed as a transcript. A missing optional class appears as
`not_found` in `coverage.csv` instead of being filled with a guessed document.

## Company input

Copy `input/company_names.example.txt` to `input/company_names.txt`, then edit it,
keeping one exact name per line. Names must match
the `company_name` column in `company_universe.csv`. A CSV is also accepted when
it has a `company_name` column.

## Output

Downloaded data is kept outside the source code under `document_store/`:

```text
document_store/
  companies/<NSE_SYMBOL>/<REPORTING_PERIOD>/<DOCUMENT_TYPE>/<SOURCE>/*.pdf
  runs/<RUN_ID>/
    input/                 copy of the submitted company list
    companies.json         resolved identities
    manifest.jsonl         provenance, hashes and classifications
    coverage.csv           required and optional document coverage
    errors.jsonl           retryable failures, if any
    summary.json           run result and extraction readiness
    verification.json      produced by the verify command
  runs/LATEST              ID of the newest run
```

Both exchange copies are preserved. Identical files are marked by SHA-256 in the
manifest, so downstream extraction can use one copy without losing provenance.
The whole `document_store/` folder is ignored by Git.

## Run from the VS Code terminal

```powershell
Set-Location "C:\Users\DELL\Desktop\Blacklitt Case Comp\Blacklitt_Sherlock_Case_Pack"
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[analysis,dev]"
.venv\Scripts\blacklitt-data.exe init
Copy-Item input\company_names.example.txt input\company_names.txt
# Edit input\company_names.txt before running the next command.
.venv\Scripts\blacklitt-data.exe collect --companies-file input\company_names.txt --years 5
```

The collection command returns exit code `0` only when the requested annual
report coverage is complete and there are no download errors.

## Check the result

```powershell
.venv\Scripts\blacklitt-data.exe verify --run latest
Get-Content document_store\runs\$(Get-Content document_store\runs\LATEST)\summary.json
Import-Csv document_store\runs\$(Get-Content document_store\runs\LATEST)\coverage.csv | Format-Table -AutoSize
.venv\Scripts\python.exe -m pytest -q
```

Do not start extraction unless `ready_for_extraction` in `summary.json` and
`passed` in `verification.json` are both `true`.

## Run the extraction and checking pipeline

After collection and verification pass, analyze every annual report in the
latest ingestion run:

```powershell
.venv\Scripts\blacklitt-data.exe analyze --run latest --no-docling
```

To test one company first, use its NSE symbol:

```powershell
.venv\Scripts\blacklitt-data.exe analyze --run latest --no-docling --symbol MARUTI
```

The command returns exit code `0` only when every selected report passes the
extraction and accounting checks. Results are written under:

```text
analysis_store/
  runs/<RUN_ID>/
    summary.json
    companies/<SYMBOL>/<REPORTING_PERIOD>/
      document/document.md             full extracted text
      document/pages.json              page-by-page citation ledger
      statements/statements.json       structured financial facts
      statements/financial_statements.xlsx
      validation/invariants.json       accounting equation checks
      red_flags.json                   deterministic review flags
      scorecard.json                   readiness decision
  runs/LATEST
```

The pipeline uses the annual-report extractor when needed and a Blacklitt
reader for exchange PDFs that contain two printed pages per PDF page. Every
financial fact keeps its source PDF and page number. Do not send a report to the
later agent stages unless `ready_for_agent_analysis` is `true` in its
`scorecard.json`.

Docling is optional for richer document structure and is deliberately kept out
of the default install because it is large. Install `.[docling]` and omit
`--no-docling` only when that extra structure is required.

## Re-running

Re-running is safe: source records are updated in the SQLite catalog and files
are written atomically. Each run has a separate audit folder, while documents
remain grouped by company and reporting period.
