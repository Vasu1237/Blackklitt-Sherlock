# Third-party components

Blacklitt uses small adapters around the following public projects.
Full upstream repositories are not copied into this repository.

| Component | Upstream commit | Reused capability |
|---|---|---|
| Docling | `01f7db4097b6050e691898d6656b537cbf627540` | Optional structured PDF conversion |
| annual-report-extraction-tool | `deef491bccd3e633f46fd88a54d2d2b6c9686e16` | Indian statement location, parsing and Schedule III mapping |
| edgar-insight-agent | `2db0082229a675f6df1e55afdf973da4d77d9a77` | Paragraph-level year-over-year comparison design |
| financial-red-flag-auditor-skill | `48468c515f4045de43d13da2333292da7630aaea` | Deterministic red-flag rule design |
| finvariant | `77dd4048ecab5567047acfea067cc79cc0e816d6` | Accounting invariant validation |
| LEDGER | `03ae4514d501238cdfae73078ec8815d0ed6b046` | Hard-gate, data-closure and scorecard evaluation design |
| sentence-transformers | upstream semantic-search example | Local page-cited semantic retrieval and ranking |
| Financial_Multi_Agent | `9eae931b9603b1d9fbab16f7107d3902bede4fdf` | Persistent Chroma vector-store structure for page-cited chunks |

The first six projects and `Financial_Multi_Agent` are MIT-licensed.
`sentence-transformers` is Apache License 2.0. Copyright remains with the
respective authors.
The exact commit pins above make the integration reproducible and auditable.
