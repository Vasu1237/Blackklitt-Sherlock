# V6.1 Compatibility Implementation Report

## Scope

Adapted the parameter-processing layer to the three supplied V6.1 sector registries. No full company/data/parameter run was started. The three V6.1 JSON registries were not substantively edited.

## Changes

- `src/blacklitt_data/parameters/registry.py`
  - Validates `not_applicable`, `direct_extraction`, and `derived`.
  - Validates expression-tree input references, operations, multi-measure components, and `sum_over_period`.
  - Retains backward compatibility for legacy calculation specs.
- `src/blacklitt_data/parameters/observations.py`
  - Evaluates V6.1 derived expressions locally.
  - Supports divide, multiply, add, subtract, average, sum-over-period, scale factors, and multi-measure expressions.
  - Resolves facts only within the same company, financial year, and scope, and only when normalized to INR crore.
  - Records missing and ambiguous input diagnostics locally.
  - Preserves input fact IDs, raw reported values, units, normalized values, and source page/file provenance.
  - Routes direct-extraction mode through the evidence/document extraction path using its V6.1 search terms and instructions.
  - Leaves `not_applicable` parameters on their ordinary extraction path.
- `src/blacklitt_data/parameters/review.py`
  - Blocks calculation-not-comparable diagnostics from Gemini review.
- `config/financial_processing_rules.json`
  - Documents the V6.1 expression-tree format and supported operations.
- `README.md`, `PARAMETER_SYSTEM.md`
  - Updated sector registry references and commands to V6.1.
  - Documented calculation modes and local diagnostic behaviour.
- `tests/test_parameters.py`
  - Replaced V5 registry references/counts with V6.1.
- `tests/test_v6_compatibility.py`
  - Added focused V6.1 validation and calculation-engine tests.

## Registry status

- Auto: 57 definitions
- Realty: 65 definitions
- Capital Goods: 54 definitions
- Total: 176 definitions
- All three V6.1 registries validate.
- No V5 registry files were present in the uploaded repository, so none were deleted.
- No calibration outputs or case-pack data were modified.

## Tests

- `pytest -q --ignore=tests/test_analysis.py`: **47 passed**
- Full `pytest -q`: **52 passed, 1 failed**
- The remaining failure is environmental and unrelated to these changes: `tests/test_analysis.py::test_full_statement_rows_preserve_scope_detail_and_nil_values` cannot import `arx` (`ModuleNotFoundError: No module named 'arx'`). The uploaded environment does not have the optional annual-report extraction dependency installed.
- `compileall` completed successfully.

## Remaining limitations

- The local calculation resolver deliberately uses standardised financial-statement facts. Inputs disclosed only in narrative notes or project/contract schedules cannot yet be extracted into these facts; they produce local `not_disclosed` diagnostics rather than guessed values.
- Project/contract identity guards are retained in diagnostics but cannot be proven by the current standardised primary-statement fact model.
- Multi-measure calculations are preserved as structured values; they are not treated as single numeric values in peer/time comparisons.
- No real annual-report extraction or full parameter run was performed, as requested.

## Git

The uploaded ZIP did not include `.git` metadata. Therefore no commit or push was possible. No commit hash is claimed. Re-run the full suite in the Desktop repository after installing the missing analysis dependency; commit and push only after that test passes.
