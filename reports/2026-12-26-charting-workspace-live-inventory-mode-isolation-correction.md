# GSI Step 0A — LIVE/SIMULATED Inventory Isolation Correction Report

**Date:** 2026-12-26
**Baseline:** `main` at commit `5a125cbabd382f57f304c558bbf66283e6c6b245` (`docs(charting): apply workspace design audit corrections`), on `origin` `https://github.com/ace2013hieco-aa/Gold-Index.git`.
**Status:** Targeted documentation/tooling safety correction only. **Step 0A remains pending owner review and is NOT approved.** No chart workspace or Phase 1 implementation was started, no cTrader/API/broker credential or OAuth was used, no paid or keyed data was introduced, no live collector or database schema was modified, no GSI score/weight/factor/config was changed, no historical inventory figure was altered, and the private runtime databases were neither committed nor modified.

## 1. Additional adversarial audit finding

An independent adversarial audit of the charting-workspace design corrections identified one defect in the newly added read-only inventory helper:

- **File/function:** `tools/live_inventory.py`, `load_live_cycles()`.
- **Defect:** the function opened the supplied `--db` path in SQLite read-only URI mode and selected `raw_cycles` without checking the database's stored `meta.mode`. Since the CLI accepts a custom `--db`, an operator could pass `runtime/simulated.sqlite3` and the helper would compute a "live" inventory from simulated observations, violating strict LIVE/SIMULATED isolation.
- **Why it matters:** the project's isolation rule is that simulated data must never be presented or processed as live evidence. Trusting a filename, path or caller claim is not sufficient; the database's own stored mode must be authoritative.

## 2. Resolution

1. Added pure fail-closed validation function `validate_stored_mode(value)` in `tools/live_inventory.py`:
   - accepts only the exact string `"LIVE"`;
   - rejects `"SIMULATED"`, missing/`None`, empty, wrong-case, whitespace-padded, non-string, unknown and malformed values with an explicit `InventoryError`.
2. Hardened `load_live_cycles()` so that, before selecting any `raw_cycles` rows, it:
   - opens the file read-only with SQLite URI `mode=ro` and retains `PRAGMA query_only = ON`;
   - checks the database has a `meta` table;
   - reads `meta.mode` and requires exactly one row;
   - calls `validate_stored_mode()` and refuses any value other than exact `LIVE`.
3. The filename/path is never trusted as evidence of mode. A database named `simulated.sqlite3` is accepted only if its own stored mode is `LIVE`; a database named `live.sqlite3` is rejected if its stored mode is `SIMULATED`.
4. Failure raises `InventoryError`; the CLI exits **2**, writes an explicit error to stderr, writes **nothing** to stdout, and produces **no report**. Raw prices are never included in error or success output.
5. Successful output records `source_database.stored_mode = "LIVE"` and `stored_mode_source = "meta.mode"`; the JSON policy block records the required stored mode, the `meta.mode` source and that filename/path is not trusted.
6. The tool never initializes, migrates, repairs, creates or modifies the supplied database on success or rejection.

## 3. Evidence

Read-only checks on the local gitignored databases (no raw prices printed):

- `runtime/live.sqlite3` has stored `meta.mode = LIVE`; running the helper with `--cutoff 2026-12-25T15:04:21.576181Z` exits 0, reports `stored_mode: LIVE` / `stored_mode_source: meta.mode`, `contains_raw_prices: false`, 3,900 cycles in scope, and leaves the database byte-for-byte unchanged.
- `runtime/simulated.sqlite3` has stored `meta.mode = SIMULATED`; passing it through `--db` exits 2 with empty stdout and the explicit error:
  `error: refusing live inventory: database stored meta.mode is 'SIMULATED' (only exact stored mode 'LIVE' is accepted; filename/path is not trusted) [database: runtime\simulated.sqlite3]`
  while the database remains byte-for-byte unchanged.

Reconciled historical inventory figures were not recalculated or changed: this correction fixes an isolation guard, not a calculation.

## 4. Regression tests added

`tests/test_live_inventory.py` was updated so temporary DB fixtures carry stored `meta.mode` metadata, and 25 new tests were added (29 → **54** inventory tests):

- pure `validate_stored_mode()` accepts exact `LIVE` and rejects `SIMULATED`, wrong case, whitespace variants, empty, unknown and non-string values, plus missing/`None` with an explicit error;
- LIVE-labelled database succeeds; SIMULATED database is rejected; filenames are not trusted (LIVE named `simulated.sqlite3` accepted, SIMULATED named `live.sqlite3` rejected);
- CLI and `build_report()` reject SIMULATED with exit 2, empty stdout, explicit stderr and no report;
- database with no `meta` table is rejected;
- database with no `meta.mode` row is rejected;
- database with unrecognized/invalid mode value is rejected (parametrized);
- database with duplicate/malformed `meta.mode` rows is rejected;
- passing actual `runtime/simulated.sqlite3` through `--db` cannot generate a live inventory;
- rejected mode checks never create a missing database;
- error output never contains raw prices;
- successful and rejected reads leave database SHA-256 hash and database directory entries unchanged (read-only guarantees).

## 5. Verification

| Check | Result |
|---|---|
| Inventory tests (`python -m pytest tests/test_live_inventory.py -q --tb=short`) | **54 passed** |
| Full pytest suite (`python -m pytest tests/ -q --tb=short`) | **253 passed, 88 subtests passed** |
| Unittest runner (`python -m unittest discover -s tests -t . -p "test_*.py"`) | **Ran 174 tests, OK** |
| LIVE/SIMULATED isolation checks | LIVE DB accepted; SIMULATED DB (temp fixture and actual `runtime/simulated.sqlite3`) rejected with exit 2 and no stdout report |
| Database immutability checks | SHA-256 and directory entries unchanged for live and rejected databases; missing DB not created |
| `git diff --check` | Clean |
| Scope check | Only documentation/report files plus `tools/live_inventory.py` and `tests/test_live_inventory.py`; no chart implementation, no GSI scoring/model/config change, no collector/schema change, no runtime DB committed |

## 6. Files updated

- `tools/live_inventory.py` — stored-mode validation and read-only metadata check before row selection.
- `tests/test_live_inventory.py` — LIVE metadata in fixtures and 25 new mode-isolation/immutability/error-safety tests.
- `README.md` — inventory-helper description requires stored `meta.mode == LIVE` and documents fail-closed rejection.
- `REVIEWER_GUIDE.md` — reviewer description/usage updated.
- `specifications/charting-workspace.md` — inventory helper description and testing strategy updated (no figure changes).
- `ROADMAP.md` — records this additional audit correction; existing pending/unapproved status preserved.
- `reports/2026-12-26-charting-workspace-design.md` — updated tool description and test counts.
- `reports/2026-12-26-charting-workspace-design-audit-corrections.md` — dated addendum (§7) describing this additional finding and resolution.
- `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md` — this report.

## 7. Known issues and boundaries

- No new known issue was introduced. Databases lacking `meta.mode` or carrying malformed/unknown values now fail closed instead of being processed; that is intentional. Temporary test fixtures were updated to carry valid `LIVE` metadata rather than weakening the guard.
- Previous known limitations remain unchanged: sample-derived candles only; short reconciled history (3 UTC dates, 0 complete UTC daily candles, 1 complete 4h bucket); no independently validated timeframe-specific GSI models; exhaustion classifier/thresholds unapproved; chart workspace not implemented; legacy 0–40/score-42 evidence and legacy historical outputs remain excluded/unvalidated; Docker live-observation persistence unverified.
- **Step 0A remains pending owner review and is NOT approved. No implementation phase has started.**
