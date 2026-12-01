# Analyst UI

A local web UI over the pipeline's run folders. It reads `document_store/`,
`analysis_store/` and `parameter_store/` and never writes to them. Reviewer
decisions are written to a separate `ui_store/review_decisions.jsonl`, which
ignores itself in Git.

It uses only the Python standard library and a static front end, so it needs
no extra install beyond the package itself.

## Start it

Run from the `Blacklitt_Sherlock_Case_Pack` folder after at least one
`analyze` or `parameterize` run:

```powershell
.venv\Scripts\python.exe -m blacklitt_data.ui
```

Then open <http://127.0.0.1:8765>. Use `--port` to change the port, and
`--analysis-store`, `--parameter-store` or `--document-store` to point at other
folders, for example a calibration run:

```powershell
.venv\Scripts\python.exe -m blacklitt_data.ui `
  --document-store calibration_store\passenger_vehicle_oem\document_store
```

It listens on `127.0.0.1` only. Pass `--host` only if you mean to share it on
your network.

## Views

| View | What it shows | Built from |
| --- | --- | --- |
| Overview | The pipeline for the selected run as six stages (collect → read and check → normalise → card → compare → review), plus every store's latest run | each store's `runs/*/summary.json` |
| Engine | What the V6.1 engine did: definitions per calculation mode (derived, not applicable, direct extraction), how many cards were found, not disclosed or sent for review, what was recorded for each reason, and which inputs were most often missing | `observation_cards.jsonl`, `parameter_definitions.jsonl`, `summary.json` |
| Leads | A triage list ordered by company, combining category changes year on year, practices held by under a quarter of peers, values outside a configured norm, and deterministic red flags | `comparisons/*.jsonl`, `red_flags.json` |
| Peer map | One parameter as a company × year grid. Minority practices and numeric outliers (more than 3 scaled MADs from the sub-group median) are shaded; changes from the prior year are marked. Only normalised values are compared, as in the pipeline | `observation_cards.jsonl` |
| Companies | Every analysed report and its readiness gates. Each company-year page shows red flags, observation cards, the extracted statements with page links, and paragraph-level text changes between years | `analysis_store/runs/<RUN_ID>/companies/` |
| Review queue | Cards the pipeline could not settle. Read the cited evidence, then mark the card supported, ambiguous or unsupported, optionally with the correct code | `review/review_queue.jsonl` plus `ui_store/` |

Every value links to its observation card, and every citation opens the cited
page from the analysis run's `pages.json` ledger.

A card calculated by the V6.1 engine shows its expression tree with each
resolved input in INR crore, plus a table of inputs with their reported value,
unit, fact ID and page. A card whose calculation could not run shows the
engine's local diagnostic: the reason, and which inputs were missing or
ambiguous. A parameter's definition shows its calculation mode, its expression
with each input's period, and its accepted methods. Those methods are listed in
the registry but not yet checked automatically.

Press `⌘K` (or `Ctrl+K`, or `/`) to jump to any view, company or parameter.
`g` followed by `o`, `e`, `l`, `p`, `c` or `r` opens Overview, Engine, Leads,
Peer map, Companies or Review.

## API

The front end uses a small JSON API, which is also handy for notebooks:

| Route | Returns |
| --- | --- |
| `GET /api/overview` | Runs in every store |
| `GET /api/analysis/<run>/companies` | Analysed company-years with gates and red-flag counts |
| `GET /api/analysis/<run>/company/<symbol>/<period>` | Scorecard, red flags, invariants and statement facts |
| `GET /api/analysis/<run>/page/<symbol>/<period>/<page>` | Text of one cited page |
| `GET /api/analysis/<run>/paragraphs/<symbol>/<older>_to_<newer>` | Paragraph changes between two years |
| `GET /api/parameters/<run>/summary` | Parameters with card counts, companies and periods |
| `GET /api/parameters/<run>/matrix/<parameter_id>` | Peer map for one parameter |
| `GET /api/parameters/<run>/observations?symbol=&parameter=&status=&period=` | Filtered observation cards |
| `GET /api/parameters/<run>/card/<card_id>` | One card |
| `GET /api/parameters/<run>/comparisons/{time,peers,norms}` | Comparison rows |
| `GET /api/parameters/<run>/leads` | The triage list |
| `GET /api/parameters/<run>/engine` | Calculation modes, outcomes, recorded reasons and most-missed inputs |
| `GET /api/parameters/<run>/review` | The review queue merged with saved decisions |
| `POST /api/parameters/<run>/review/<queue_id>` | Saves `{decision, code?, note?, reviewer?}` |

`<run>` is a run ID or `latest`.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q tests\test_ui.py
```
