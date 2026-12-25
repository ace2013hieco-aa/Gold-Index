# Historical Research Dashboard — Read-Only Archive Views

**Applies to:** GSI Step 0A (`v0.1.0`). This section is a permanent part of the dashboard. It reads only the daily archive files; it never recalculates old scores with current model parameters and never changes historical records.

---

## 1. Where to find it

Open the dashboard (live `http://127.0.0.1:8765/` or simulated `http://127.0.0.1:8770/`), then click **Historical archive** in the navigation or open `#archive`.

The section is labelled **“PERMANENT DAILY RESEARCH ARCHIVE · READ-ONLY”** and the header carries a **Read-only historical view** badge, the mode/date badges (`SIMULATED` or `HISTORICAL` + date + lifecycle). Simulated archives always show the persistent SIMULATED banner; live archives are labelled `HISTORICAL`, never as live readings.

---

## 2. What the owner can do

| Control | Behaviour |
|---|---|
| **Today (UTC)** / **Yesterday (UTC)** buttons | Select today's or yesterday's UTC archive when it exists. Today's live archive is `OPEN` while collection continues. |
| **Archived date** selector | Lists every available day folder (newest first) with its lifecycle status, e.g. `2026-12-24 · FINALIZED`. |
| **Reading model** selector | Select any model configuration recorded for that day (config ID, version and hash). Suppressed and scored observations are both available. |
| **Summary cards** | Archived UTC day, lifecycle (`OPEN`/`PROVISIONAL`/`FINALIZED`/`INTEGRITY_ERROR`) with timestamps, total records with counts, model configurations, source health (endpoints/freshness/OK), integrity status. |
| **Chart** | Archived GSI composite and momentum-only baseline (0–100), plus gold price in USD/oz below. Lines break at suppressed snapshots and data gaps; nothing is interpolated or recalculated. |
| **Historical readings table** | Paginated newest-first rows (UTC time, cycle, session, status, raw/smoothed GSI, composite vs momentum-only baseline, spread, gold, 15/30/60 m outcome badges). A row can be inspected. |
| **Inspect observation selector** | Choose any archived model × cycle, including suppressed cycles early in the day, to view its original factor contributions. |
| **Archived factor contributions** | Per active factor: weight, direction, contribution points, status; every subfeature's raw return, historical median, MAD, scale floor, baseline sample count, Z, normalized signal, note and weight. Shows the original archived model version and `ORIGINAL_STORED` provenance, plus config SHA-256. Missing values appear as `MISSING`—never imputed. |
| **Data gaps & suppressed readings** | Counts and reasons for suppressed snapshots (`anchor_unavailable`, `insufficient_baseline`, etc.), a sample list of suppressed observations with reason badges, and gaps longer than 120 s. |
| **Source health (archived day)** | Per endpoint: observations, OK, failed, stale, invalid, last success. |
| **CSV / JSON / ZIP exports** | Download the selected day's dataset from archived files. ZIP contains all eight archive files (including manifest and checksums). |
| **Historical comparisons** | See §4. |

---

## 3. Read-only guarantees

- All `/api/archive/*` routes open archive files only; they never open SQLite, run the collector, resolve outcomes or write any file. The UI uses only `GET` requests.
- Historical views never recompute a score with the current config. Every snapshot/factor record comes from the archive and carries its own `config_id`, `config_sha256`, `model_version`, `calculation_provenance` (`ORIGINAL_STORED` or `RECALCULATED_REVISION`) and suppression reasons.
- Suppressed readings are blank, not zero or interpolated. Gold line breaks follow actual gaps.
- If an archive fails integrity verification, the UI shows an integrity warning/error and refuses to display or export the damaged day as valid data. Deterministic repair is an explicit CLI operation (`archive --regenerate --date`) recorded in the audit log.
- Old days are never updated in place after `FINALIZED`. Late data is preserved as a revision folder/audit record, visible separately from the original archive.

---

## 4. Historical comparisons

The comparison card compares two archive selections:

- **Different days** — `Day A` vs `Day B`.
- **Different intraday sessions** — filter each side by session (`all`, `overlap`, `new_york`, `london`, `asia`, `off_hours`).
- **Composite vs momentum-only** — choose distinct model configurations.
- **Different model configuration versions** — any config ID/version recorded in either day.

Matching rules (no interpolation):

- Same calendar day: observations must match by **exact `as_of` UTC timestamp** (same cycle).
- Different days: observations must match by **exact UTC time-of-day**. Disjoint sessions yield 0 matched observations.
- Outcome metrics compare both sides only on the **intersection of matched observations that were scored on both sides** and have the requested horizon row; runs longer than the overlap are not extrapolated. Pending and `UNRESOLVED` outcomes are shown as counts and are never filled in.

The result always displays both configuration versions (config ID, model version and SHA-256), session filters, match key, counts for each side and the number of comparable observations (`matched` and `comparable scored on both sides`), per-horizon counts and directional agreement, plus matched-only mean smoothed GSI and spread. A warning states that these are exploratory comparisons of overlapping, non-independent observations and not validation.

---

## 5. Archive API reference

All endpoints are read-only, return `Cache-Control: no-store` and the standard security headers, and support `GET`/`HEAD` only. Invalid query parameters return JSON `400`; unknown dates return JSON `404`.

| Endpoint | Purpose |
|---|---|
| `GET /api/archive/dates` | Mode, `today_utc`, `yesterday_utc`, `read_only`, list of archived days with lifecycle, integrity, timestamps, counts, config hashes. |
| `GET /api/archive/day?date=YYYY-MM-DD` | Day manifest, model summaries, snapshots (metadata rows), derived series (gold price, composite/baseline), suppressed readings, gaps, source health summary, factor summary. Supports `include_raw=1` (raw observations) and `include_factors=1&config_id=...&cycle_id=...` (full factor record). |
| `GET /api/archive/compare?a=&b=&model_a=&model_b=[&session_a=&session_b=]` | Matched-observation comparison payload. `model_a`/`model_b` accept a config ID (or `@version`) recorded on that day. |
| `GET /api/archive/export?date=YYYY-MM-DD&format=json\|csv\|zip` | `json` = full day payload with raw/factors; `csv` = snapshot rows; `zip` = all archive files. |

Exports include the archived configuration and record data as stored; `format=csv` has neutralized spreadsheet-formula-like strings.

---

## 6. Screenshots

- `screenshots/sim-archive.png` — simulated historical day selection (`2026-12-23`, FINALIZED) with chart, readings, factor contributions, gaps, health and export buttons.
- `screenshots/sim-archive-compare.png` — simulated composite vs momentum-baseline comparison with matched counts and configuration hashes.
- `screenshots/live-archive.png` — live archive day selection with multiple archived days in the selector (today `OPEN`, prior days `FINALIZED`).
- `screenshots/live-archive-compare.png` — live comparison view.

New captures can be made with `python tools/ui_archive_check.py URL MODE OUTDIR` (add `--no-screens` for checks only). The tool verifies date selection, read-only labels, chart/factor/gap/health rendering, suppressed observations, exports, matched comparison, second-date selection and console cleanliness. `tools/check_ui.sh` runs it after the smoke and chart checks.
