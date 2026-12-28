# Reviewer guide — GSI Step 0A

This is a short map of the project for an outside reviewer who has no repository access. The full detail is in `README.md` and `specifications/GSI-browser-prototype-methodology.md`.

## What the project is

A local, read-only prototype of a Gold Sentiment Index (GSI). It polls free Gold-API.com endpoints, scores the data causally, stores it in SQLite, and shows a browser dashboard with a provisional 0–100 sentiment reading. It never trades and is not a probability.

Runtime needs only Python 3.12 standard library, SQLite and a browser. No pip install.

## Key files

| Path | Purpose |
| --- | --- |
| `run.py`, `gsi/cli.py` | Entry point and CLI (`run`, `rebuild`, `export`, ...). |
| `gsi/providers.py`, `gsi/collector.py` | Fetch and poll 8 free endpoints at `:15`/`:45` UTC; store raw cycles first. |
| `gsi/engine.py` | Causal scoring: rolling 30-sample baseline, median/MAD normalization, quality gates, EMA smoothing (half-life 5 min). |
| `gsi/db.py` | SQLite schema, snapshots, outcomes, cache generation counters. |
| `gsi/outcomes.py`, `gsi/evidence.py` | Forward gold returns (15/30/60 min), counts, Spearman correlation, buckets, leave-one-factor-out ablation. |
| `gsi/dashboard.py` | Builds dashboard payloads and history series, including `reason_codes` for suppressed points. |
| `gsi/server.py` | Read-only HTTP API and static file server (default `127.0.0.1:8765`); includes the Phase 1 `GET`/`HEAD /api/market/status` and `/api/market/candles` routes. |
| `gsi/marketdata/`, `gsi/chart_api.py` | Phase 1 data layer only: `MarketDataProvider` interface, pure sample-derived UTC candle builder (`gold_usd` admission, rejection/dedupe, gaps, quality metadata), read-only `GoldApiSnapshotProvider` over stored `raw_cycles` with strict stored `meta.mode` enforcement, and strict query validation for the two market endpoints. No chart UI/library, indicators, drawings, persistence or exhaustion classifier. See `specifications/charting-workspace.md` §20. |
| `gsi/context.py`, `gsi/export.py`, `gsi/simulate.py` | Context data, CSV/JSON exports + manifest, isolated simulated data. |
| `gsi/archive.py` | Permanent daily archive: UTC day folders (`data/daily/`, `data/simulated/daily/`), lifecycle, checksums, revisions/audit, verification, regeneration, read-only day access and matched comparisons. |
| `configs/*.json` | Versioned model parameters (weights, gates, smoothing, horizons). Config hash is tracked. |
| `web/index.html`, `web/app.js`, `web/styles.css` | Vanilla JS dashboard. `app.js` holds the chart, interaction and tooltip code. |
| `tests/` | 467 pytest tests + 175 subtests (`python -m unittest discover` sees 285 unittest cases). No network access. `tests/test_marketdata.py` and `tests/test_chart_api.py` cover the Phase 1 market-data layer and endpoints; `tests/test_database_component.py` covers WP-1 standalone database snapshot components using disposable synthetic databases only in the marked synthetic-source namespace. |
| `tools/ui_smoke.py`, `tools/ui_chart_check.py`, `tools/ui_archive_check.py`, `tools/ui_screens.py`, `tools/cdp_client.py` | Headless Chrome smoke, chart and historical-archive checks, screenshot capture. |
| `tools/live_inventory.py` | Read-only, aggregate-only inventory strictly for databases whose own stored `meta.mode` is `LIVE` (filename never trusted; `SIMULATED`/missing/unknown/malformed rejected with exit 2 and no report; SQLite `mode=ro`, no raw prices, no writes/DB creation); 54 tests in `tests/test_live_inventory.py`; usage in README and `specifications/charting-workspace.md` §4. |
| `tools/verify_archive.py` | Verifies any archive folder, including the committed sample `data/sample/daily/2026-12-23/`. |
| `specifications/`, `reports/`, `ROADMAP.md`, `data-sources/` | Methodology spec, archive storage and historical dashboard specs, charting-workspace design and Phase 1 data-layer record, dated reports, roadmap, source register. |
| `exports/`, `screenshots/`, `data/sample/` | Generated CSV/JSON exports, dashboard and archive captures, verified SIMULATED sample archive. |

## Architecture

```
Gold-API.com (8 endpoints)
        |
   providers.py  ->  collector.py  ->  raw cycles in SQLite (db.py)
                                            |
                                       engine.py (two models: composite + momentum baseline)
                                            |
                                  snapshots + outcomes (outcomes.py)
                                            |
                    dashboard.py / evidence.py  ->  server.py (read-only GET/HEAD API)
                                            |          |
                                       web/app.js (dashboard)   exports/ (CSV, JSON, manifest)
```

- Two models run independently: a Free-Data Composite (gold 0.60, synthetic USD basket 0.25, silver 0.15) and a Gold Momentum Baseline (gold 1.00).
- Every read endpoint is side-effect free: no fetching, no writes, no outcome resolution. The collector or an explicit CLI write refreshes caches. The Phase 1 market endpoints (`/api/market/status`, `/api/market/candles`) read `raw_cycles` through a separate SQLite read-only connection (`mode=ro`, `PRAGMA query_only=ON`) and never fetch market data; candles are `sample-derived` from periodic last-price snapshots, never exchange OHLC, with `volume: null`.
- Live and simulated modes use separate SQLite stores, separate exports and separate daily archive trees (`data/daily/` vs `data/simulated/daily/`). Simulated data cannot enter live. The read-only inventory helper additionally requires the selected database's own stored `meta.mode` to be exactly `LIVE`; it never trusts the filename and rejects `SIMULATED`, missing, unknown or malformed mode metadata.
- Daily archives are deterministic exports of committed SQLite records with lifecycle `OPEN` → `PROVISIONAL` → `FINALIZED`; finalized days are immutable (changes go to audited `_revisions/`), and the dashboard's Historical archive section reads archive files only.
- When any quality gate fails, the score is suppressed and the line breaks. Nothing is interpolated.

## Run and test

```sh
# Unit and integration tests (no network, temp stores)
python -m pytest tests/ -q --tb=short
python -m unittest discover -s tests -t . -p 'test_*.py'

# Phase 1 market-data layer tests only
python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short

# Start the live dashboard on http://127.0.0.1:8765/
python run.py run

# Start the simulated demo on http://127.0.0.1:8770/ (separate store)
python run.py run --simulated --port 8770

# Optional browser checks against a running server (needs Chrome)
python tools/ui_smoke.py http://127.0.0.1:8770/
python tools/ui_screens.py http://127.0.0.1:8770/ sim runtime/screens
python tools/ui_archive_check.py http://127.0.0.1:8770/ sim runtime/screens

# Verify a daily archive folder (sample included)
python tools/verify_archive.py data/sample/daily/2026-12-23

# Optional read-only aggregate live-store inventory
# (stored meta.mode must be LIVE; no raw prices; no writes)
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z --details "4h,1D"
```

Options: `--port`, `--host`, `--no-collector`. `start.sh` and `start.bat` wrap `run.py run`.

## Known limits

1. **Exploratory only; Step 0A accepted as a feasibility prototype.** Step 0A is completed and owner-approved on 2026-12-27 as a feasibility prototype only. This does not approve GSI v1.0, Step 0B or any claim of predictive validity. Evidence is a short overlapping 30-second sample from one window. No significance tests or skill claims. See `reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md` and `reports/2026-12-26-step0a-audit-corrections.md`.
2. **Not a probability or signal.** 0–100 is directional sentiment; 50 is neutral.
3. **Source quality.** Gold-API.com is an aggregator (~30 s updates), not exchange data. Staleness and skew gates reduce risk but do not remove it.
4. **No warm-start history.** Live scores start after ~75 minutes of warm-up (150 cycles). History exists only from polling; key-gated history (free tier 10 requests/hour shared between history and OHLC; Premium unlimited) is not used.
5. **Composite is provisional.** Order flow, live Treasury yields and safe-haven signals are excluded (no verified free source). The synthetic USD basket is not DXY.
6. **Context gaps.** BLS CPI/NFP calendar is unavailable (HTTP 403, not bypassed). Treasury/Frankfurter data are daily context only and never enter the live score. Sessions are time buckets, not a holiday calendar.
7. **Outcome gaps.** A missing tick in the 90-second tolerance gives `UNRESOLVED`; gaps are not filled.
8. **Security scope.** Local server, no authentication, no multi-user support, no broker or trading code. Do not expose it to untrusted networks.
9. **Simulated data is never evidence.** It exists only for UI demonstration.
10. **Archives are local files.** Generated archive trees under `data/daily/` and `data/simulated/daily/` are gitignored local evidence and are never auto-deleted; copy them explicitly to restore history on another machine (see `specifications/daily-research-archive.md`). Docker simulated persistence and image exclusion are verified; valid live observation capture inside Docker remains unverified because container TLS handshakes to Gold-API timed out on 2026-12-26.
11. **Historical research outputs are legacy/unvalidated.** `gold-history-analysis/out/*` predates the corrected effective-observation timing semantics. The original CSV is absent, so nothing was recomputed; do not treat those historical results as validated under the corrected timing.
12. **Charting workspace: Phase 1 data layer only.** The owner approved the corrected design and authorized Phase 1 — Data Layer ONLY. Phase 1 is implemented, audited and owner-accepted on 2026-12-27; acceptance does not authorize Phase 2. The market status/candles endpoints exist, but there is no chart UI, chart library, indicators, drawings, workspace persistence, exhaustion ring or GSI scoring change; Phases 2–6 are not approved and not started. Candles are sample-derived from ~30 s last-price snapshots (no volume, no exchange OHLC) and `low_coverage`/display quality labels are not implemented. Step 0A is completed and owner-approved on 2026-12-27 as a feasibility prototype only; Step 0B is not approved and not started. Owner approval: `reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`. See `specifications/charting-workspace.md` §20 and `reports/2026-12-26-charting-workspace-phase1-data-layer.md`; the 2026-12-27 audit corrections (gap reporting, window-scoped rejection summary, source-timestamp freshness, and `range` from gap extent when no observed candles are returned) are in §20.6 and `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`.

## Zip contents

The review zip is made from committed files. It has no `.git`, `runtime/` database, logs or `.env`. The live and simulated exports and screenshots are included as samples.
