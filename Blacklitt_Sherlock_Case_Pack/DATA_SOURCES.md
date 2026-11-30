# Isolated source staging

The case requires public information from exchanges, auditor reports,
regulatory and legal sources, credit-rating rationales and sector-specific
outside data. New sources are integrated one at a time.

## Isolation rule

New connectors write only to `source_staging/`. This directory is not read by
the document catalogue, analysis pipeline, parameter pipeline, SQLite research
database or AI review queue. Each staged file has a source URL, fetch metadata
and SHA-256 hash in a separate run manifest. A source can move into the normal
pipeline only after an explicit integration change and validation.

Verification fails if a downloaded file is missing or altered, or if either
exchange reports a collection error. An incomplete source run is therefore not
silently treated as complete coverage.

## Integrated staged sources

### Statement on Impact of Audit Qualifications

The first staged connector searches NSE and BSE financial-result filings for a
dedicated Statement on Impact of Audit Qualifications or a statement contained
inside a results attachment. It stores only matching PDFs.

```powershell
.venv\Scripts\blacklitt-data.exe stage-source `
  --source audit_qualification_impact `
  --companies-file input\company_names.txt `
  --years 5

.venv\Scripts\blacklitt-data.exe verify-staged --run latest
```

Output:

```text
source_staging/
  audit_qualification_impact/companies/<SYMBOL>/<PERIOD>/<NSE_OR_BSE>/*.pdf
  runs/<RUN_ID>/manifest.jsonl
  runs/<RUN_ID>/errors.jsonl
  runs/<RUN_ID>/summary.json
  runs/<RUN_ID>/verification.json
```

## Case-source queue

1. Statement on Impact of Audit Qualifications.
2. NSE/BSE XBRL filings.
3. SEBI and NFRA orders and MCA records.
4. State RERA project registrations, progress updates and orders.
5. Vahan retail registrations, monthly dispatches and export data.
6. Public tender awards, arbitration and court/tribunal outcomes.
7. Credit-rating rationales and relevant industry data.
