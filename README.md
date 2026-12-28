# GSI Step 0A — Browser-Based Intraday Gold Sentiment Feasibility Prototype

**Status:** Step 0A feasibility prototype (`v0.1.0`) · **Step 0A completed and owner-approved 2026-12-27 as a feasibility prototype only** · **provisional research, not GSI v1.0, not a probability, not investment advice, no trading**
**Modes:** `LIVE` (real free observations from Gold-API.com) and an isolated, persistently labelled `SIMULATED` synthetic demo
**Runtime:** Python 3.12 standard library only + SQLite + vanilla HTML/CSS/JS (no pip install, no CDN, no external JS/CSS/fonts)

![Live dashboard overview](screenshots/live-overview.png)

The Gold Sentiment Index (GSI) is a bounded **directional sentiment reading on a 0–100 scale** (`50` neutral, endpoints reachable, **not a probability**). Step 0A asks one narrow feasibility question: can a browser-based, fully transparent intraday GSI be fed only by free, access-respecting data sources, with honest handling of warm-up, missing data, staleness, and forward-outcome evidence?

This repository is the working answer: a live collector, causal scoring engine, versioned configs, exploratory evidence and offline ablation, SQLite storage, a permanent daily research archive, read-only JSON/CSV API, and a seven-section dashboard with provenance labels and a persistent simulated-mode banner.

---

## What is in the box

- **Live data collection:** 8 no-key Gold-API.com endpoints (gold, silver, six per-USD FX rates), polled at `:15`/`:45` UTC, raw cycles stored before evaluation.
- **Two independently evaluated models:**
  - **Free-Data Composite GSI** — gold momentum `0.60` (`+1`), synthetic USD basket `0.25` (`−1`), silver confirmation `0.15` (`+1`).
  - **Gold Momentum Baseline** — gold momentum `1.00` (`+1`).
- **Transparent engine:** causal 30-sample rolling baseline pooled across sessions, median/MAD normalization with feature-specific floors, clipping, factor breakdown with contribution points, explicit quality gates and no imputation, irregular-time EMA smoothing (half-life 5 min) with raw and smoothed values separate.
- **Forward outcomes (exploratory):** simple gold returns at 15/30/60 minutes from the first stored tick at/after the target within a 90-second tolerance; pending/unresolved/frozen rules; no look-ahead.
- **Evidence:** per-model/horizon counts, directional agreement, Spearman rank correlation, fixed score buckets, and offline leave-one-factor-out ablation (research diagnostic only; live weights never change).
- **Dashboard:** Overview, Factor breakdown, Market & context, History/Observation browser, **Historical research archive**, Evidence, Methodology & disclosures — with `LIVE`, `DELAYED`, `HISTORICAL`, `STALE`, `UNAVAILABLE`, `SIMULATED` labels.
- **Permanent daily archive:** automatic UTC day folders `data/daily/YYYY-MM-DD/` (live) and `data/simulated/daily/YYYY-MM-DD/` (simulated), each with raw data, factor observations, GSI snapshots, forward outcomes, source health, frozen configuration, manifest and SHA-256 checksums; lifecycle `OPEN` → `PROVISIONAL` → `FINALIZED`; audited revisions; deterministic regeneration from SQLite.
- **Exports:** CSV and JSON history, latest dashboard, latest snapshots, evidence, context snapshot and a SHA-256 manifest under `exports/live/` and `exports/simulated/`; per-day archive exports (CSV/JSON/ZIP).
- **Docs & verification:** methodology specification, archive storage and historical dashboard specs, charting-workspace technical design and Phase 1 data-layer record, source register, dated reports, roadmap, screenshots, 467 pytest tests (plus 175 subtests; 285 unittest cases), WP-1 standalone database snapshot component (`gsi/database_component.py`; database-only, namespace durability UNPROVEN, not a complete OD-10 backup), read-only aggregate live-inventory helper (`tools/live_inventory.py`, 54 tests), Phase 1 read-only market-data endpoints (`/api/market/status`, `/api/market/candles`; no chart UI), headless-Chrome smoke/archive/screenshot tools, benchmark and Docker persistence evidence.

![Simulated dashboard overview (clearly labelled)](screenshots/sim-overview.png)

---

## Quick start

**Requirements:** Python 3.12+ (tested on 3.12.10, Windows; SQLite 3.49 bundled with Python), a modern browser, and ordinary internet access to `api.gold-api.com` for live mode. No third-party Python packages are needed.

### Windows

```bat
start.bat
```

Opens the live dashboard at [http://127.0.0.1:8765/](http://127.0.0.1:8765/). `start.bat` uses `py -3` or `python` from `PATH`; set the `PYTHON` environment variable to point at a specific interpreter if needed.

### macOS / Linux

```sh
chmod +x start.sh
./start.sh
```

or directly:

```sh
python3 run.py run
```

Options: `--port 8770`, `--host 127.0.0.1` (default bind is loopback only), `--no-collector` (serve stored data without polling).

### First live run

- `run.py run` creates `runtime/live.sqlite3` if missing, warms the read cache, starts the background collector and serves the dashboard.
- The **first 150 cycles (~75 minutes)** are warm-up: every score is suppressed until each subfeature has 30 strictly prior valid samples across all sessions. The baseline rolls continuously across session boundaries, so session changes do not reset warm-up. The dashboard shows explicit warm-up/staleness/quality explanations rather than inventing a score.
- Live history is **accumulated by polling only**. Gold-API `/history` and `/ohlc` require an API key (free plan: 10 requests/hour shared between them; Premium: unlimited history/OHLC and aggregations), and the project avoids key-gated endpoints unless separately authorized; key-gated history is not used.
- Closing the terminal stops both server and collector. Re-running resumes from the accumulated store.

### Simulated demo (explicit opt-in)

Simulated data is synthetic, lives in `runtime/simulated.sqlite3`, never mixes with live data, always shows a persistent non-dismissible banner and `SIMULATED` badges, and exports only to `exports/simulated/`.

```sh
# Option A: auto-generate a now-aligned synthetic fixture and serve it
python run.py run --simulated --port 8770

# Option B: reproduce the pinned fixture used for the shipped screenshots/exports
python run.py simulate --minutes 300 --seed 20261223 --end 2026-12-23T21:00:00Z --export
python run.py run --simulated --port 8770

# The simulated run also writes its isolated archive under data/simulated/daily/.

The shipped fixture has 600 cycles (300 minutes at 30-second cadence), 1,200 snapshots, 900 evaluated snapshots (450 per model) and 2,280 resolved / 420 unresolved outcomes. The live mode can never fall back to it.

---

## Dashboard guide

| Section | What it shows |
|---|---|
| **Overview** | Headline model (`Free-Data Composite GSI`), raw vs smoothed reading, 0–100 gauge, status explanation, alerts, current market tape (gold, silver, synthetic USD basket, session/low-liquidity flag), model comparison, live mock tape of accumulated observations. |
| **Factor breakdown** | Per-active model: each factor with weight, direction, factor value `F`, **contribution points** `50 × w × F`, and every subfeature's return window, raw return, baseline median/MAD, Z, clipped signal, baseline sample count and status. |
| **Market & context** | Gold/silver/FX table with source timestamps and provenance, **synthetic USD basket** disclosure (“not official ICE DXY”), compare table vs dampened daily context sources, Treasury 2Y/10Y/spread, daily ECB/Frankfurter cross-check, official FOMC/BEA calendar events, and disclosed gaps (BLS CPI/NFP HTTP 403). |
| **History** | Custom canvas chart with **stacked panels** — causal GSI (composite vs baseline, 0–100, smoothed with optional raw overlay) above an independently scaled gold $/oz panel — with suppression bands/ticks, session labels and UTC time ticks, a separate-scale legend with latest values, range presets (30m/2h/6h/12h/24h/All), drag-to-zoom / double-click reset, and a hover tooltip with exact values, composite-minus-baseline spread and suppression reason codes. Lines break across suppressed snapshots and data gaps; nothing is interpolated. Below it: a filterable/paginated **observation browser** (model, status, session) with per-row 15m/30m/60m outcomes, resolution status/reason, forward return and provenance; click any row for full snapshot detail. |
| **Historical archive (read-only)** | Select Today (UTC), Yesterday (UTC), or any archived UTC day; choose a model configuration; view archived composite vs momentum-only baseline and gold price; inspect historical readings and individual factor contributions (including suppressed cycles) with the original config version and hash; view 15/30/60 m outcomes, gaps and suppressed reasons, source health; export the day as CSV/JSON/ZIP; compare days, intraday sessions, composite vs baseline or different model versions on matched observations only (no interpolation), showing configuration versions and comparable counts. Historical views never recalculate old scores with current configs. |
| **Evidence** | Per-model/horizon exploratory stats (scored, resolved, pending, unresolved, directional agreement, Spearman ρ, score buckets) and the offline leave-one-factor-out ablation table, with “not validation” warnings. |
| **Methodology & disclosures** | Formula cards, weights, gates, excluded factors, outcome/smoothing/session rules, source register, status-label glossary and limitations. |

A strict `Content-Security-Policy` (`default-src 'self'`) is sent with the app; all charts are drawn with local Canvas code and no external assets are loaded.

---

## How the index is calculated (summary)

```
GSI = 50 + 50 × Σ_i (w_i × F_i)          active weights sum to 1, F_i ∈ [−1, +1]
F_i = direction_i × Σ_j (v_j × clip(Z_j / 3, −1, +1))
Z_j = (X_j − median(B_j)) / max(1.4826 × MAD(B_j), scale_floor_j)
alpha = 1 − 2^(−Δt / 5 min)              smoothed_t = alpha × raw_t + (1 − alpha) × smoothed_{t−1}
```

- **Subfeatures:** non-overlapping returns `0–5m`, `5–15m`, `15–60m` with factor-specific sub-weights (gold `0.40/0.35/0.25`, USD `0.40/0.35/0.25`, silver `0.35/0.35/0.30`).
- **Baseline:** the 30 most recent valid strictly prior raw subfeature observations pooled across all coarse sessions within 60 days (`same_session_class = false`); `min = max = 30`; MAD floor falls back to the feature-specific `scale_floor`.
- **No neutral imputation:** any missing/rejected subfeature makes the whole factor `MISSING`; any required factor or quality failure suppresses the **entire model score** for that cycle. Missing subfeatures/factors/endpoints are disclosed with reasons. Active weights are fixed and never renormalized at runtime.
- **Quality limits:** `max_source_age_seconds=90`, `max_cross_endpoint_skew_seconds=5`, `anchor_max_lag_seconds=90`, `max_gap_seconds=120`; finite positive payloads; composite requires all 8 endpoints, baseline requires gold only; sanity limits per subfeature reject outlier returns. Source/anchor/cycle timestamps later than a 5-second clock-skew tolerance are treated as future-dated and rejected; the required endpoint set is also checked against the max source age.
- **Smoothing:** resets to raw on the first valid score or after gaps > 15 minutes; suppressed snapshots never update smoothing state. Raw and smoothed values are always shown separately; evidence uses `smoothed_gsi`.
- **Sessions:** custom U.S. Eastern DST logic (no tz database), coarse time-of-day buckets — `overlap` 08–12, `new_york` 12–17, `london` 03–08, `asia` 19–03, `off_hours` 17–19, `closed` Fri 17:00–Sun 17:00 ET — with `asia`/`off_hours`/`closed` flagged low-liquidity. Not an exchange calendar; not holiday-aware.
- **Forward outcomes:** entry at the snapshot's cycle; target `t + 15/30/60m`; exit = first stored future gold observation at/after target within 90 s; simple return; `PENDING` until the target passed and inside grace, `RESOLVED` frozen once found, `UNRESOLVED` after grace without a qualifying tick. No interpolation, no look-ahead. Future-dated raw cycles and snapshots beyond the 5-second skew tolerance are ignored by the evaluator, outcome resolver, evidence and dashboard at their evaluation clock.
- **Synthetic USD basket:** official ICE USDX formula applied to the six live Gold-API per-USD FX rates, always labelled **“Synthetic USD basket — not official ICE DXY.”**

The authoritative rules, tables and edge cases are in [`specifications/GSI-browser-prototype-methodology.md`](specifications/GSI-browser-prototype-methodology.md). Numeric parameters live in the two versioned JSON configs; the engine reads them from config rather than hard-coding.

---

## Data sources, provenance and access controls

| Source | Use | Status |
|---|---|---|
| **Gold-API.com** 8 endpoints (`XAU`, `XAG`, `XAU/EUR`, `XAU/GBP`, `XAU/JPY`, `XAU/CAD`, `XAU/CHF`, `XAU/SEK`) | Only live scoring input; 30-second polls; aggregator of unnamed providers, not exchange-level | `LIVE` / `HISTORICAL` when stored |
| ICE USDX FAQ formula | Methodology attribution for synthetic USD basket | documentation reference only |
| U.S. Treasury daily par yield curve | 2Y/10Y/spread context | `HISTORICAL`, excluded from score |
| Frankfurter API (ECB daily reference rates) | Daily FX cross-check | `DELAYED`, excluded from score |
| Federal Reserve FOMC calendar, BEA release schedule JSON | Official scheduled events | `SCHEDULED`, context only |
| BLS CPI/NFP calendar | Blocked by HTTP 403; not bypassed | `UNAVAILABLE`, disclosed gap |
| COMEX order flow, intraday Treasury yields, live ES/VIX | No verified free permissioned source | excluded in configs, `UNAVAILABLE` |

Rejected candidates included Yahoo Finance (terms restrict automated collection), Stooq (JS verification wall), Massive/Polygon (keyed, delayed), cTrader (broker credentials), FRED (keyed), Deriv public WebSocket (no USDSEK, unclear terms), Gold-API historical minute data (premium/key-gated) and BLS (403). **No access control was bypassed and no paid/keyed source is used.** Full details: [`data-sources/source-register.md`](data-sources/source-register.md).

---

## CLI reference

Run from the project root (`python run.py <command> ...`). All commands accept `--root`; data-mode commands accept `--simulated` where noted. JSON output is available with `--json` on most commands.

| Command | Purpose |
|---|---|
| `run` | Serve dashboard. Live + collector by default; `--simulated` uses the isolated demo store; `--host`, `--port`, `--no-collector`, `--regenerate-simulated`, `--simulate-minutes`, `--simulate-seed`. |
| `collect` | Poll Gold-API once (`--once`, default) or repeatedly and rebuild the live store. |
| `import-raw` | Idempotently import raw JSONL poll cycles into the live store (default `runtime/raw_polls.jsonl`); rejects simulated-labelled cycles. |
| `rebuild` | Re-evaluate all raw cycles, persist snapshots (incremental append when unchanged) and resolve outcomes; `--simulated` supported. |
| `evidence` | Recompute exploratory forward-outcome evidence; `--now`, `--markdown PATH`, `--simulated`, `--json`. |
| `export` | Write CSV/JSON exports + manifest to `exports/live` or `exports/simulated`; `--out-dir`, `--no-context`. Also syncs daily archives. |
| `archive` | Write, verify or regenerate permanent daily archives: `--date YYYY-MM-DD`, `--verify`, `--regenerate --date`, `--simulated`, `--now`, `--json`. Collector, `import-raw`, `rebuild`, `export` and `run` startup also sync archives. |
| `simulate` | Generate the isolated synthetic fixture (`--minutes`, `--seed`, `--end`, `--export`); never touches the live store. |
| `status` | Show store, meta, latest score status for live (and simulated summary). |

Examples:

```sh
python run.py collect --once
python run.py archive
python run.py archive --verify
python run.py rebuild
python run.py evidence --markdown reports/live-evidence.md
python run.py export
python run.py export --simulated
python run.py status
```

Exit codes: `0` success, `130` interrupt, `2` CLI usage/validation errors handled by the CLI.

---

## Exports

`python run.py export` writes to `exports/live/`; `--simulated` writes only to `exports/simulated/`. Each directory contains:

- `gsi_history.csv`, `gsi_history.json` — one row per model per stored cycle with status, scores, session, provenance, factors and 15/30/60m outcomes;
- `gsi_latest_dashboard.json` — full dashboard payload at export time;
- `gsi_latest_snapshots.json` — latest evaluated snapshots for both models;
- `evidence.json`, `evidence_summary.md` — exploratory forward-outcome stats, ablation and warnings;
- `context_snapshot.json` — context sources/provenance at export time;
- `export_manifest.json` — schema, timestamp, mode, row count, file sizes and SHA-256 hashes.

Simulated exports additionally carry `mode: "SIMULATED"`, `simulated: true` and explicit “SIMULATED DATA — synthetic, not real market observations” warnings. Live exports are never mixed with simulated data.

---

## Permanent daily research archive

Every UTC day the application collects data, the complete research record is kept in a self-contained folder:

- **Live:** `data/daily/YYYY-MM-DD/`
- **Simulated:** `data/simulated/daily/YYYY-MM-DD/` (isolated tree; never mixed with live)

Each folder contains eight files: `manifest.json`, `raw_market_data.jsonl`, `factor_observations.jsonl`, `gsi_snapshots.jsonl`, `forward_outcomes.jsonl`, `source_health.jsonl`, `configuration.json` and `checksums.sha256`. SQLite remains the authoritative store; the archive is a deterministic, idempotent export of committed records with stable record IDs and export checkpoints, so retries and interruptions do not duplicate records.

Lifecycle: `OPEN` (current day, continuously updated) → `PROVISIONAL` (UTC day ended, some outcomes still pending) → `FINALIZED` (all 15/30/60-minute outcomes are `RESOLVED` or explicitly `UNRESOLVED`), or `INTEGRITY_ERROR` when verification fails. A finalized archive is immutable: late data or a rebuild never overwrites it; changed content is stored under `_revisions/<date>/<revision-id>/` with an audit entry in `_audit/audit.jsonl`. Damaged `OPEN`/`PROVISIONAL` folders are repaired from SQLite and audited; damaged finalized folders are reported and require the explicit, audited `python run.py archive --regenerate --date YYYY-MM-DD`. Archives are never deleted automatically.

A verified sample archive built from the deterministic simulated fixture is included at `data/sample/daily/2026-12-23/` (SIMULATED, FINALIZED, 3,692 records). Check it with:

```sh
python tools/verify_archive.py data/sample/daily/2026-12-23
```

Storage details, record IDs, finalization rules, API routes and **restore/access steps on another machine** are in [`specifications/daily-research-archive.md`](specifications/daily-research-archive.md). Historical dashboard controls and comparison rules are in [`specifications/historical-dashboard.md`](specifications/historical-dashboard.md). Generated live/simulated archive trees are local research evidence and are gitignored; the committed sample is under `data/sample/`.

### Read-only live inventory (aggregate metadata)

`tools/live_inventory.py` is a read-only, stdlib-only inventory helper for databases whose **own stored `meta.mode` is exactly `LIVE`**. It opens SQLite with `mode=ro` and `PRAGMA query_only=ON`, never creates or modifies a database, and prints **aggregate metadata only — never raw prices**. Before selecting any rows it reads the database's own `meta` table and requires `meta.mode == "LIVE"`; the supplied filename/path is never trusted, so a `SIMULATED` database (including `runtime/simulated.sqlite3`), a database with no `meta` table or no `meta.mode` row, and any unknown, malformed or invalid mode value are rejected fail-closed with exit code 2 and no report. It groups **admitted unique `gold_usd` observations** (`symbol == "XAU"`, `currency == "USD"`, finite positive price, valid `updatedAt` within the canonical future-skew/staleness bounds, deduplicated by exact source timestamp, bucketed by `cycle_completed_at`) into real UTC buckets, reports occupied 30-second slot coverage, complete vs partial/forming buckets, gap bins, source age and estimated usable-data time. A bucket is complete only when closed at the cutoff and all nominal 30-second slots are occupied; there are no forward-fill or interpolation claims.

```sh
# Reconciled live inventory at the reported cutoff (aggregate figures only)
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z

# JSON output with details for selected timeframes (quote the comma list in PowerShell)
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z --details "4h,1D" --json

# New inventory tests
python -m pytest tests/test_live_inventory.py -q --tb=short
```

Optional flags: `--max-source-age` (default 90 s), `--gap-threshold` (default 120 s), `--usable-threshold` (default 120 s), `--details "none"` or a quoted comma list (default `1D`). If the database is absent, is not labelled `LIVE` in its own stored `meta.mode`, lacks that metadata, or has an invalid/malformed mode, the tool exits 2 with an explicit message, writes nothing to stdout and computes nothing — measured-history figures must not be replaced with simulated/demo data. Definitions and the reconciled evidence are in [`specifications/charting-workspace.md`](specifications/charting-workspace.md) §§2.6, 4, [`reports/2026-12-26-charting-workspace-design-audit-corrections.md`](reports/2026-12-26-charting-workspace-design-audit-corrections.md) and [`reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md`](reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md).

### Read-only market-data API (Phase 1 data layer)

The owner approved the charting-workspace design and authorized **Phase 1 — Data Layer ONLY**. It adds a normalized market-data provider interface, a read-only Gold-API snapshot adapter over stored `raw_cycles` (`gold_usd` only), sample-derived UTC candles for exactly `5m`, `15m`, `1h`, `4h`, `1D`, and two read-only endpoints:

- `GET`/`HEAD /api/market/status` — provider/source identity, capabilities, freshness, connection state and observation/rejection diagnostics. No raw prices.
- `GET`/`HEAD /api/market/candles?timeframe=5m[&from=<ISO>&to=<ISO>&limit=<1..10000>]` — sample-derived OHLC candles (`open`/`high`/`low`/`close` from admitted unique last-price snapshots, `volume: null`, `source_class: sample-derived`, `bar_basis: periodic_last_price_snapshots`, `is_exchange_ohlc: false`), closed candles plus a separate forming candle, explicit gaps (`buckets_missing`, never filled) and quality metadata. Invalid parameters/unsupported timeframes (including tick formats) return JSON 400; mode/metadata storage failures return JSON 503; other methods remain JSON 405.

Both endpoints read the SQLite store read-only (`mode=ro`, `PRAGMA query_only=ON`), never initialize or modify it, and require the database's own stored `meta.mode` to match the server mode (`LIVE` for live, `SIMULATED` for the isolated simulated fixture). Freshness uses the active config's `quality.max_source_age_seconds` (90 s) and is measured from the latest accepted observation's source `updatedAt`; observations with a future timestamp beyond 5 s, stale beyond that limit, invalid payload/price/timestamp, wrong symbol/currency or duplicate exact `updatedAt` are rejected and never enter OHLC or coverage. **No chart UI, chart library, indicators, drawings, workspace persistence, exhaustion ring, GSI scoring change or new data source exists.** Phase 1 was audited and owner-accepted on 2026-12-27; acceptance does not authorize Phase 2 or later phases, which remain not approved and not started. Step 0A is completed and owner-approved on 2026-12-27 as a feasibility prototype only; this does not approve GSI v1.0 or Step 0B. Details: [`specifications/charting-workspace.md`](specifications/charting-workspace.md) §20 and [`reports/2026-12-26-charting-workspace-phase1-data-layer.md`](reports/2026-12-26-charting-workspace-phase1-data-layer.md), and the 2026-12-27 correction of three Phase 1 audit defects in [`reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`](reports/2026-12-27-charting-workspace-phase1-audit-corrections.md). Owner approval is recorded in [`reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`](reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md).

```sh
python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short
```

---

## Configuration & versioning

- `configs/gsi-free-composite@0.1.0.json` — SHA-256 `d3a5e4e385fc9b26da477da54956fa8344417e5382a2df0f5382bc1d2004e002`
- `configs/gsi-momentum-baseline@0.1.0.json` — SHA-256 `6974a4d1081acb60f3e243508cdd40456a2fa3e457e71e5d8803adce9c887a36`

Configs carry weights, direction, subfeature windows/weights/scale floors/sanity limits, baseline parameters, quality limits, smoothing half-life/reset, session definitions, outcome horizons/tolerance and provenance metadata. Changing methodology parameters changes the config SHA-256; the stored config identity for a `config_id` is immutable, so a changed hash for the same `config_id` is rejected (`ConfigIdentityError`). Give changed parameters a new `model_version` and `config_id` (new config file) instead of editing a config in place. With an unchanged hash, new snapshots are appended incrementally and existing resolved outcomes stay frozen. If a same-hash rebuild changes or removes a previously stored snapshot, outcomes for those changed/removed cycles are invalidated while outcomes for unchanged snapshots remain valid. The read cache is invalidated via committed generation counters (safe across WAL reuse/checkpoints) and never caches uncommitted reads.

---

## Tests, browser QA and screenshots

```sh
# 467 pytest tests + 175 subtests (temp stores only; no network required)
python -m pytest tests/ -q --tb=short
# Equivalent stdlib runner: 285 unittest test cases
python -m unittest discover -s tests -t . -p 'test_*.py'

# Headless-Chrome visual/console smoke + screenshots against a running server
python tools/ui_smoke.py http://127.0.0.1:8770/
python tools/ui_screens.py http://127.0.0.1:8770/ sim runtime/screens
python tools/ui_smoke.py http://127.0.0.1:8765/
python tools/ui_screens.py http://127.0.0.1:8765/ live runtime/screens
```

`tools/ui_smoke.py` and `tools/ui_screens.py` launch a local headless Chrome/Chromium via the Chrome DevTools Protocol (`tools/cdp_client.py`; set `CHROME_PATH` if Chrome is not auto-detected). They check history loading, section rendering, console errors, mode banners and horizontal overflow, and save section/full-page screenshots. The shipped screenshots in [`screenshots/`](screenshots/) are captures of the live and simulated dashboards (`live-*.png`, `sim-*.png`).

### Chart interaction checks

```sh
# Tooltip (suppressed reason codes + scored values), range presets, raw overlay,
# drag zoom, Reset zoom, double-click reset, console errors
python tools/ui_chart_check.py http://127.0.0.1:8770/ sim runtime/screens
python tools/ui_chart_check.py http://127.0.0.1:8765/ live runtime/screens

# Smoke check + chart check in one command (stops on first failure, no screenshots)
tools/check_ui.sh http://127.0.0.1:8770/ sim
```

`tools/ui_chart_check.py` prints `PASS` or `FAIL` for each check and exits with code 1 when any check fails. Add `--no-screens` to skip screenshot output. `tools/check_ui.sh [URL] [mode] [outdir]` runs `ui_smoke.py`, then `ui_chart_check.py`, then `ui_archive_check.py` against a running server.

### Historical archive checks

```sh
# Archive section: date selection, read-only labels, chart, readings, factors,
# gaps, health, exports, suppressed observations, matched comparison
python tools/ui_archive_check.py http://127.0.0.1:8770/ sim runtime/screens
python tools/ui_archive_check.py http://127.0.0.1:8765/ live runtime/screens
```

`tools/ui_archive_check.py` exits 1 on any failed check. It prints `SKIP` for the archive checks when the server has no archived day yet (use `--require-archive` to make that a failure).

Tests cover config validation, time/DST/session logic, causal normalization and factor invariants, quality gates and suppression (including future-timestamp rejection and required-set freshness), smoothing, outcomes/freeze/tolerance, evidence/Spearman/buckets/ablation, persistence/incremental snapshots/outcome invalidation/cache invalidation, data-mode isolation and rejection of simulated data from live imports, context parsing/cache-only reads, CSV formula-injection neutralization, exports, CLI and read-only HTTP API/security headers/method handling. `tests/test_archive.py` covers automatic daily folders, UTC date rollover, continuous writing, interruption recovery, idempotent export/no duplicates, manifest consistency, SHA-256 verification, corruption detection, regeneration, outcomes crossing midnight, provisional-to-finalized lifecycle, historical dashboard selection/read-only/config preservation, and live/simulated archive isolation. No test touches the real network; the running live collector is independent. `tests/test_live_inventory.py` additionally covers read-only live-inventory admission/rejection, stored-`meta.mode == "LIVE"` validation (rejecting `SIMULATED`, missing metadata, unknown/malformed modes and `runtime/simulated.sqlite3` regardless of filename), aggregate-only output without raw prices, and database immutability. `tests/test_marketdata.py` and `tests/test_chart_api.py` (Phase 1) cover `gold_usd` admission/rejection (instrument/currency, price, timezone-aware timestamp, future skew, staleness, exact-timestamp dedupe, malformed/missing data), OHLC aggregation for all five UTC timeframes (forming/completed, complete, sparse, empty buckets, gaps, no interpolation/forward-fill, null volume, availability-time bucketing), read-only storage hash/entry immutability, LIVE/SIMULATED stored-mode isolation and malformed mode rejection, and the read-only HTTP status/candles endpoints (GET/HEAD, 400 validation, 405 write-method rejection, 503 mode rejection, empty/stale/unavailable states, quality metadata).

---

## Docker

```sh
docker build -t gsi-step0a:0.1.0 .
docker run --rm -p 127.0.0.1:8765:8765 -v gsi-step0a-runtime:/app/runtime gsi-step0a:0.1.0
```

The image is pinned to `python:3.12.10-slim-bookworm` and runs as the non-root user `10001:10001`; `/app/runtime`, `/app/exports` and `/app/data` are created writable for that user. The server runs LIVE mode inside the container, binding `0.0.0.0:8765`; publish the host port on loopback only as shown above (the API is unauthenticated, so do not publish it on untrusted networks).

The persistent volumes are:

- `/app/runtime` — the live SQLite store (`/app/runtime/live.sqlite3`) and raw poll cycles. Without this volume the container starts a fresh warm-up on every run.
- `/app/data` — the permanent daily research archives under `/app/data/daily/` (LIVE) and `/app/data/simulated/daily/` (SIMULATED), plus the `_audit/` and `_revisions/` folders. Both `/app/data/daily/` and `/app/data/simulated/daily/` are written by the container and must be on a volume that survives `--rm` recreation.

The full run command mounts both volumes:

```sh
docker run --rm -p 127.0.0.1:8765:8765 \
  -v gsi-step0a-runtime:/app/runtime \
  -v gsi-step0a-data:/app/data \
  gsi-step0a:0.1.0
```

If you mount only `/app/runtime`, the database survives but every daily archive the container wrote is lost on recreation. Mount a writable volume at `/app/exports` as well if you need host-visible exports.

The Dockerfile declares both volumes:

```
VOLUME ["/app/runtime", "/app/data"]
```

The `.dockerignore` keeps the generated local trees `data/daily/` and `data/simulated/daily/` out of the image, so a built image ships only source and the committed sample archive under `data/sample/`. It does not ship your accumulated research archives.

Simulated mode in Docker (explicit): `docker run --rm -p 127.0.0.1:8770:8765 gsi-step0a:0.1.0 python run.py run --simulated --host 0.0.0.0 --port 8765` (add `--regenerate-simulated` to rebuild the synthetic store; exports inside the container go to `/app/exports/simulated`). Simulated daily archives are written under `/app/data/simulated/daily/` and are preserved by the same `/app/data` volume.

Docker is optional; the project runs directly with Python 3.12 alone. Docker 29.10.2 is available in this environment and the committed verification scripts were run on 2026-12-26 (outputs under `tools/`):

- `tools/docker_persistence_sim.sh`, `tools/docker_persistence_sim.ps1` and `tools/docker_persistence_sim.cmd`: build the image, generate the isolated SIMULATED store and final archive onto fresh named volumes, verify the exact `/app/data/simulated/daily/2026-12-23` archive inside containers with `tools/verify_archive.py`, recreate the container on the same volumes, then prove `manifest.json` and `checksums.sha256` SHA-256 hashes are identical before/after. Outputs: `tools/docker_persistence_output.txt`, `tools/docker_persistence_output_ps1.txt`, `tools/docker_persistence_output_cmd.txt`.
- `tools/docker_image_exclusion_check.sh`: asserts zero files under `/app/data/daily` and `/app/data/simulated/daily` in the image and presence of the committed sample archive. Output: `tools/docker_image_exclusion_output.txt`.
- `tools/docker_persistence.sh`: controlled LIVE-mode attempt with the approved free Gold-API.com collector on fresh named volumes. On 2026-12-26 the host HTTPS request succeeded, but container TLS handshakes to `api.gold-api.com` timed out (`endpoints_ok: 0/8`). The LIVE-mode archive path and recreation mechanics ran and matched hashes, but **capture and persistence of valid real live observations inside Docker remains unverified**; no data was fabricated. Output: `tools/docker_live_persistence_output.txt`.
- Earlier 2026-12-25 checks showed the simulated command starting, reporting `SIMULATED`, and passing `tools/ui_chart_check.py` (12/12); the default live command started, served `/api/health` (`LIVE`) and persisted `/app/runtime/live.sqlite3` across restarts. The Dockerfile was not changed.

---

## Sharing and repository status

- The project is self-contained: copy the folder and run `start.bat` / `./start.sh` on a machine with Python 3.12+. A portable zip of the source tree is produced at `dist/gsi-step0a-portable.zip` when available.
- `runtime/` (databases, WAL/SHM, logs, PIDs, raw import files) is local state and is excluded from git/zip sharing; exports, screenshots, reports, docs and the verified sample archive (`data/sample/daily/2026-12-23/`) are included.
- Generated daily archives (`data/daily/`, `data/simulated/daily/`) are local research evidence. Copy those folders explicitly (same relative paths) to see your full history on another machine; see [`specifications/daily-research-archive.md`](specifications/daily-research-archive.md) §11 for verify/restore steps.
- **GitHub remote:** `origin` is `https://github.com/ace2013hieco-aa/Gold-Index.git` on branch `main`. Prior commits through `caa2334` were pushed; the 2026-12-26 audit-correction commit is recorded in the delivery summary and `git log -1`. Step 0A is completed and owner-approved on 2026-12-27 as a feasibility prototype only; Phase 1 is owner-accepted on 2026-12-27. Neither approval authorizes GSI v1.0, Step 0B or Phase 2. No credentials or broker access are stored in the repository.
- Historical research outputs under `gold-history-analysis/out/` were produced before the MAJOR 7 timestamp-alignment fix and are retained only as **legacy/unvalidated** artefacts. The original CSV is absent, so they were not recomputed or overwritten with fabricated results; see `data-sources/historical-input-manifest.json` and `gold-history-analysis/README.md`.

---

## Project layout

```
gsi-step0a/
├─ run.py                     CLI entry point
├─ start.bat, start.sh        one-command local launchers (live by default)
├─ Dockerfile, .dockerignore, .gitignore
├─ configs/                   versioned model configs (weights, gates, outcomes, provenance)
├─ gsi/
│  ├─ providers.py            Gold-API endpoints, synthetic USD index, safe HTTP GET
│  ├─ collector.py            aligned 30s polling loop
│  ├─ timeutil.py             UTC + custom U.S. Eastern DST/session buckets
│  ├─ db.py                   SQLite schema, storage, incremental snapshots, read cache
│  ├─ engine.py               causal features, normalization, factors, GSI, smoothing
│  ├─ outcomes.py             forward-outcome resolution/freeze
│  ├─ evidence.py             exploratory stats + offline leave-one-factor-out ablation
│  ├─ context.py              context-only sources, parsing, caching, register
│  ├─ pipeline.py             rebuild orchestration
│  ├─ dashboard.py            dashboard/history/snapshot payload builders
│  ├─ export.py               CSV/JSON exports + manifest
│  ├─ archive.py              permanent daily archive writer, lifecycle, verify, revisions, comparisons
│  ├─ simulate.py             deterministic, labelled synthetic fixture
│  ├─ marketdata/             Phase 1 read-only provider interface, candle builder, Gold-API snapshot adapter (base.py, candles.py, gold_api.py)
│  ├─ chart_api.py            Phase 1 strict market API query validation and payload builders
│  ├─ server.py               ThreadingHTTPServer read-only API + static files + CSP
│  └─ cli.py                  argparse CLI
├─ web/                       index.html, app.js, styles.css, favicon.svg
├─ tests/                     467 pytest tests (plus 175 subtests; 285 unittest cases)
├─ tools/                     ui_smoke.py, ui_chart_check.py, ui_archive_check.py, check_ui.sh, ui_screens.py, verify_archive.py, live_inventory.py, cdp_client.py
├─ specifications/            GSI-browser-prototype-methodology.md, daily-research-archive.md, historical-dashboard.md, charting-workspace.md
├─ data-sources/              source-register.md
├─ reports/                   dated feasibility report, daily archive report and live evidence markdown
├─ exports/live/              real-data exports + manifest
├─ exports/simulated/         isolated simulated exports + manifest
├─ screenshots/               live-*.png and sim-*.png captures (including *-archive*.png)
├─ data/sample/daily/         committed verified sample archive (SIMULATED 2026-12-23)
├─ runtime/                   local stores/logs (gitignored, created at run time)
├─ README.md, ROADMAP.md
```

HTTP API: `GET /api/health`, `/api/dashboard`, `/api/history`, `/api/snapshot`, `/api/evidence`, `/api/export`, `/api/context`, `/api/sources`, `/api/config`, `/api/meta`, `/api/archive/dates`, `/api/archive/day`, `/api/archive/compare`, `/api/archive/export`, `/api/market/status`, `/api/market/candles`; static routes `/`, `/index.html`, `/styles.css`, `/app.js`, `/favicon.svg`, `/configs/<active-config>`. Only read-only `GET` and `HEAD` are supported; other methods return JSON `405` with `Allow: GET, HEAD`. `GET /api/context?refresh=1` is rejected with JSON `400`: GET handlers never fetch context sources, write caches, resolve outcomes or commit state; cached context is reported as `OK`, `STALE` or `UNAVAILABLE`. Cache refreshes happen only through explicit local write paths (collector, rebuild, export/CLI). Unknown API routes return JSON `404`. Responses use `Cache-Control: no-store` (static: `no-cache`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a strict CSP; Python version disclosure is suppressed. Internal storage keys (`_cycle_id`, `_evaluated`) are stripped from public API payloads. CSV exports prefix string fields beginning with `=`, `+`, `-`, `@`, tab or CR with `'` to neutralize spreadsheet formulas while keeping numeric/boolean fields machine-readable.

---

## Limitations and guardrails (read before interpreting anything)

1. **Exploratory only.** Evidence is a short, non-independent, overlapping 30-second sample from one accumulation window. No significance tests, predictive claims or skill validation are made. Step 0A is owner-approved on 2026-12-27 as a feasibility prototype only. Nothing here approves GSI v1.0 or authorizes Step 0B or any later stage.
2. **Not a probability.** The 0–100 scale is directional sentiment; `50` is neutral. It is not a forecast, confidence score, expected return or trade signal.
3. **Source quality.** Gold-API.com is an aggregator of unnamed upstream providers with ~30-second updates, not exchange-level data or COMEX order flow. Timestamp skew/staleness gates mitigate but do not eliminate source risk.
4. **No intraday warm-start history.** Gold-API `/history` and `/ohlc` require an API key; the free plan includes 10 requests/hour shared between them and Premium offers unlimited history/OHLC, but the project avoids key-gated/paid endpoints. Live scores exist only after accumulated warm-up (~75 minutes of 30-second cycles to form 60-minute returns and 30 prior baseline samples; baselines roll continuously across sessions and do not reset at session boundaries).
5. **Composite is provisional.** Order flow, live Treasury yields and live safe-haven/vol signals are excluded due to lack of verified free sources; the three active factors are not a final factor set. Synthetic USD basket is not official ICE DXY.
6. **Context gaps.** BLS CPI/NFP calendar is unavailable (HTTP 403, not bypassed). Treasury/Frankfurter data are daily context and never enter the live score. Sessions are coarse, DST-aware time buckets, not an exchange holiday calendar.
7. **Outcome gaps are real.** A missing tick inside the 90-second tolerance yields `UNRESOLVED`; gaps are not filled or interpolated. Pending outcomes remain pending until the target has passed.
8. **Prototype security/operational scope.** Read-only local server bound to `127.0.0.1` by default; no authentication, multi-user support, broker connectivity, order execution, database migration framework or high-availability guarantees. No paid feeds, API keys, broker OAuth or order execution are implemented.
9. **Simulated data is never evidence.** It is deterministic synthetic data for UI/software demonstration only, isolated in its own store, archive and exports, with persistent banners and warnings.
10. **Archives are local evidence files.** Daily archives live on local disk under `data/daily/` and `data/simulated/daily/`, are never deleted automatically, and are not a remote backup service. Copy the folders (or use your own backup) to keep them on another machine; see the restore steps in `specifications/daily-research-archive.md`.

---

## Documentation map

- [`specifications/GSI-browser-prototype-methodology.md`](specifications/GSI-browser-prototype-methodology.md) — full formulas, gates, outcome/evidence/session rules, data modes, archive rules.
- [`specifications/daily-research-archive.md`](specifications/daily-research-archive.md) — daily archive storage layout, file schemas, lifecycle, integrity, revisions, restore/access on another machine.
- [`specifications/historical-dashboard.md`](specifications/historical-dashboard.md) — read-only historical views, comparisons, archive API and screenshots.
- [`data-sources/source-register.md`](data-sources/source-register.md) — included, context-only, excluded and rejected sources; access-control notes; polling policy.
- [`reports/2026-12-24-gsi-step0a-feasibility-report.md`](reports/2026-12-24-gsi-step0a-feasibility-report.md) — dated report with final live/simulated counts, evidence highlights, verification and repository status.
- [`reports/2026-12-25-daily-research-archive.md`](reports/2026-12-25-daily-research-archive.md) — dated report on the permanent daily research archive implementation and verification.
- [`reports/2026-12-25-step0a-adversarial-audit-continuation.md`](reports/2026-12-25-step0a-adversarial-audit-continuation.md) — 2026-12-25 audit corrections (with 2026-12-26 addendum).
- [`reports/2026-12-26-step0a-audit-corrections.md`](reports/2026-12-26-step0a-audit-corrections.md) — dated report for MAJOR 6–9 and CRITICAL 3B corrections, verification results, benchmark/Docker evidence and limits.
- [`reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`](reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md) — owner approval record for Step 0A (completed, feasibility prototype only) and Charting Workspace Phase 1 (accepted), with acceptance boundaries and the next governance gate.
- [`ROADMAP.md`](ROADMAP.md) — current stage, owner approvals, decision history, gates and work that explicitly requires further approval.
