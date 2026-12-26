# Implementation Report — Permanent Daily Research Archive (Step 0A)

**Date:** 2026-12-25 (UTC)
**Scope:** ROADMAP.md Step 0A requirement: permanent daily research archive, historical dashboard navigation/comparisons, lifecycle, integrity, tests, docs, sample archive, screenshots.
**Status:** Complete and verified within Step 0A. No new paid data source, no broker/trading code, no weight optimisation, no Step 1 work, and no advance of the ROADMAP beyond Step 0A.

> **Later status note (2026-12-26):** The test count (170), Docker/network note, and repository status in this 2026-12-25 report reflect that date and are superseded for current status. Current full suite: **199 passed, 88 subtests passed in 52.56s** (174 unittest cases). Docker 29.10.2 is available; simulated archive persistence/image exclusion are verified, while valid LIVE real-observation persistence inside Docker remains **unverified** due to container TLS timeout (`0/8` endpoints). Remote `origin` is configured (`https://github.com/ace2013hieco-aa/Gold-Index.git`, branch `main`); prior commits through `caa2334` and the 2026-12-26 correction commit were pushed. The original historical CSV is absent, so `gold-history-analysis/out/*` remain legacy/unvalidated. **Step 0A remains pending owner review and NOT approved.** See `reports/2026-12-26-step0a-audit-corrections.md`.

---

## 1. What was built

### 1.1 Storage and core module

- New `gsi/archive.py`:
  - Paths: live `data/daily/`, simulated `data/simulated/daily/` (separate `_audit/` and `_revisions/`).
  - Canonical record builders from SQLite for `raw_market_data.jsonl`, `factor_observations.jsonl`, `gsi_snapshots.jsonl`, `forward_outcomes.jsonl`, `source_health.jsonl`, and frozen `configuration.json`.
  - Stable record IDs (`raw:<cycle>:<endpoint>`, `health:<cycle>:<endpoint>`, `factor:<cfg>:<cycle>:<factor>`, `snapshot:<cfg>:<cycle>`, `outcome:<cfg>:<cycle>:<horizon>`).
  - Deterministic sorted JSONL, atomic folder writes, `manifest.json` and `checksums.sha256`, checkpoint in SQLite meta `archive_checkpoint:<date>`.
  - Lifecycle `OPEN` → `PROVISIONAL` → `FINALIZED` / `INTEGRITY_ERROR`, with finalization only after next UTC midnight + max horizon (60 min) + tolerance (90 s) + 1 s.
  - Read-only `verify_archive`, `list_archives`, `read_day`, `compare_archives`, `export_day` (JSON/CSV/ZIP).
  - Finalized immutability: changed canonical content writes `_revisions/<date>/<revision-id>/` (lifecycle `REVISION`, provenance `RECALCULATED_REVISION`) plus audit `revision_recorded`; original folder is untouched.
  - Damaged `OPEN`/`PROVISIONAL` archive is repaired from SQLite (`recovered_after_interruption`). Damaged/protected archive (including a finalized manifest or unreadable manifest next to a checksum file) reports `INTEGRITY_ERROR`, logs `integrity_error_detected`, and is not overwritten.
  - Explicit deterministic `regenerate_day` from SQLite with audit `regenerated` (previous checksum hash, previous errors, new content hash, lifecycle).
- Rebuild run identifier: `pipeline.rebuild_state` now assigns `run_id` (returned in its summary and stored in SQLite meta `last_rebuild_run_id`).

### 1.2 Automatic archival integration

- `gsi/collector.py`: every successful poll/rebuild syncs the observed UTC day archive (archive errors logged, collection continues).
- `gsi/simulate.py`: simulated fixture generation writes its isolated archive and returns an `archive` summary.
- `gsi/cli.py`: `import-raw`, `rebuild`, `export` sync archives; `run` performs a startup catch-up sync before serving; new subcommand `archive [--simulated] [--date] [--verify] [--regenerate] [--now] [--json]`.
- `gsi/server.py`: read-only file-only routes `GET /api/archive/dates`, `/api/archive/day`, `/api/archive/compare`, `/api/archive/export`; no SQLite access on these routes.

### 1.3 Dashboard historical research section

- `web/index.html`, `web/styles.css`, `web/app.js`: new `#archive` section with nav link **Historical archive**:
  - Today (UTC), Yesterday (UTC), archived-date selector, reading-model selector.
  - Summary cards (archived date, lifecycle/timestamps, record counts, model configurations, source health, integrity).
  - Stacked canvas chart: archived composite vs momentum-only baseline (0–100) above gold price (USD/oz), lines break at suppressed snapshots/gaps, no interpolation.
  - Historical GSI readings table with 15/30/60 m outcome badges and per-row inspection.
  - Observation selector and factor contributions card (weight, direction, contribution points, raw features, median/MAD, scale floors, baseline counts, Z/signals, notes) using the original archived configuration and hash, `MISSING` for absent values.
  - Data gaps and suppressed readings panel, archived source health table.
  - CSV / JSON / ZIP exports for the selected day.
  - Historical comparisons: day A/B, session A/B, model A/B; matched observations only; result shows both configuration versions/hashes and matched/comparable counts.
- Historical views are read-only and use only `GET`; they never recalculate old scores with current model parameters.

### 1.4 Docs, sample archive, tests and QA tools

- Updated `ROADMAP.md` (status date, Step 0A deliverable row, tests count, archive constraint, decision-log entries). Step 0A remains the current stage; Step 1 is not started or authorized.
- Updated `specifications/GSI-browser-prototype-methodology.md` (archive API rows, rebuild run ID, sections 14–15 on archive and historical views/comparisons).
- New `specifications/daily-research-archive.md` (storage architecture, records, manifest, lifecycle, immutability/revisions, integrity, commands/API, sample, restore/access on another machine).
- New `specifications/historical-dashboard.md` (controls, read-only guarantees, comparison matching rules, archive API, screenshots).
- Updated `README.md` (feature summary, dashboard guide row, archive section, CLI, tests/QA, layout, API, limitations, docs map, sample archive/restore notes).
- Sample archive: `data/sample/daily/2026-12-23/` — verified FINALIZED SIMULATED archive from the deterministic 82-minute fixture (`--seed 7 --end 2026-12-23T17:00:00Z`).
- New `tools/verify_archive.py` to verify any archive folder (including the sample).
- New `tools/ui_archive_check.py`; `tools/check_ui.sh` now runs it after smoke/chart checks; `tools/ui_screens.py` includes `#archive`.
- New screenshots: `screenshots/sim-archive.png`, `screenshots/sim-archive-compare.png`, `screenshots/live-archive.png`, `screenshots/live-archive-compare.png`.

---

## 2. Daily archive format implemented

Every `data/<mode>/.../YYYY-MM-DD/` folder contains exactly:

```text
manifest.json
raw_market_data.jsonl
factor_observations.jsonl
gsi_snapshots.jsonl
forward_outcomes.jsonl
source_health.jsonl
configuration.json
checksums.sha256
```

- Raw data keeps source timestamp and receipt timestamp separately (`source_ts`/`observed_at` vs `received_at`/`ingested_at`), instrument/symbol, source identification, HTTP/quality status, original payload.
- Factor records keep raw feature values (`subfeatures`), normalized signals/Z, median/MAD, scale floors, baseline sample counts, factor weights, weighted contribution points, missing reasons, config ID/hash/model version.
- Snapshot records keep raw and smoothed composite, momentum-only baseline raw/smoothed values, model config ID/hash, suppression reason codes/reasons, provenance, session.
- Outcome records keep entry timestamp/price, 15/30/60 m return, exit price, resolution timestamp, status `RESOLVED`/`PENDING`/`UNRESOLVED`, reason, `target_ts`, `crosses_midnight`.
- Source health keeps endpoint availability, HTTP status/error, source age/freshness, collection failure flag, last successful update.
- Manifest keeps UTC archive date, created/updated/finalized timestamps, lifecycle, record counts/total, DB schema version, model config hashes, application version, file sizes/SHA-256, mode/simulated flags, checkpoint and source health summary.
- `checksums.sha256` lists SHA-256 for the seven files plus `manifest.json`.

---

## 3. Verification performed

| Check | Result |
|---|---|
| Full stdlib unit/integration suite (no network) | **170 tests passed** — `Ran 170 tests in 37.513s`, `OK` (log `runtime/test_all_archive.log`) |
| New archive suite | 15/15 tests in `tests/test_archive.py`: automatic new daily folders, UTC rollover, continuous writing, interruption recovery, idempotent export/no duplicates, manifest consistency, SHA-256 verification, corruption detection, regeneration from SQLite, outcomes crossing midnight, provisional→finalized lifecycle, historical dashboard selection/read-only/config preservation, live/simulated isolation |
| JS syntax | `node --check web/app.js` passed |
| Live archives generated from `runtime/live.sqlite3` and verified | `2026-12-23` FINALIZED ok (1,632 snapshots; 3,264 factor rows; 3,996 outcomes; 6,528 raw; 6,528 health); `2026-12-24` FINALIZED ok (3,898 snapshots; 7,796 factor rows; 10,383 outcomes; 15,592 raw; 15,592 health); `2026-12-25` OPEN ok (1,390 snapshots; 2,780 factor rows; 2,607 outcomes; 5,560 raw; 5,560 health). All verified `ok=True`; audit log has `finalized` events for 12-23 and 12-24 |
| Simulated archive generated and verified | `data/simulated/daily/2026-12-23` FINALIZED ok (1,200 snapshots; 2,400 factor rows; 2,700 outcomes; 4,800 raw; 4,800 health) |
| Sample archive | `python tools/verify_archive.py data/sample/daily/2026-12-23` → `ok=True lifecycle=FINALIZED errors=0`; 3,692 records (1,312 raw, 656 factor, 328 snapshots, 84 outcomes, 1,312 health); config hashes composite `d3a5e4e3…e002`, baseline `6974a4d1…87a36` (full hashes in manifest/checksums) |
| Headless Chrome archive check — simulated `http://127.0.0.1:8780/` | 17 passed, 0 failed: date list, read-only label, chart drawn with composite/baseline/gold legend, readings rows, factor contributions, export link, lifecycle/record summary, source health, gaps/suppressed panel, observation selector, matched comparison with config version/SHA-256/counts, zero console errors/warnings. Single archived date present, so second-date selection skipped on simulated run |
| Headless Chrome archive check — live `http://127.0.0.1:8781/` | 18 passed, 0 failed, including selecting another archived date (`2026-12-25` OPEN vs `2026-12-24` FINALIZED) and zero console errors/warnings |
| Simulated UI smoke | History loaded (25 rows), 9 cards, 2 evidence cards, 10 evidence tables, 1 ablation table, chart/gauge drawn, simulated banner visible, zero console events. Horizontal overflow only `heroScore` digit box and the intended horizontally scrollable archive table / table-scroll container |
| Screenshots | `screenshots/sim-archive.png`, `screenshots/sim-archive-compare.png`, `screenshots/live-archive.png`, `screenshots/live-archive-compare.png` captured from the running simulated/live servers (history day selection and comparison) |
| Archive sample check on another path | The sample folder verifies independently of SQLite or `runtime/`; restore steps are documented in `specifications/daily-research-archive.md` §11 |

Test servers used for QA were started on ports 8780 (simulated) and 8781 (live, `--no-collector`) so existing local servers were not disturbed.

---

## 4. Known limits and notes

- Generated live/simulated archive trees are local files: `data/daily/` (~112 MB for 3 live days) and `data/simulated/daily/` (~20 MB) are gitignored research evidence and are never auto-deleted. Copy them explicitly to another machine to move full history; the committed sample under `data/sample/` is a SIMULATED format example only.
- The archive keeps original payloads (including raw source payloads) in JSONL for self-containment; that is why live day folders are tens of MB. No automatic compression or deletion is implemented.
- Querying the archive endpoints re-verifies checksums on read; large days take a short time to read but all tested days loaded in the browser checks.
- Docker verification remains as reported on 2026-12-25 earlier (simulated container checks passed; live network polling could not be confirmed due TLS timeout). Archive writes inside a container work on the mounted `/app/runtime`; archive files under `/app/data` need a mounted volume if they must survive container removal. This was not re-tested inside Docker during this change.
- No remote is configured (`git remote -v` is empty). **No commit or push was made in this turn**, so the working tree contains the changes and nothing was published. To publish later: add an authorized remote, commit, then push.

---

## 5. Central acceptance condition

The owner can start the application tomorrow, open **Historical archive**, choose **Yesterday (UTC)** (or any archived date), and inspect that day's complete research record from the archive: raw observations, factor readings with historical baselines, composite vs momentum-only scores with original configuration hashes, 15/30/60-minute outcomes, source health, gaps and suppressed readings, and download CSV/JSON/ZIP — without recalculating old scores with current parameters and without overwriting the original day.

---

*Accompanying artefacts: `specifications/daily-research-archive.md`, `specifications/historical-dashboard.md`, `data/sample/daily/2026-12-23/`, `screenshots/{sim,live}-archive*.png`, `tests/test_archive.py`, `tools/verify_archive.py`, `tools/ui_archive_check.py`, `runtime/test_all_archive.log`.*
