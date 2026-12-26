# GSI Step 0A — Integrated Candlestick Charting Workspace: Technical Design Report

**Date:** 2026-12-26
**Status:** Documentation and feasibility design only. **Step 0A remains pending owner review and NOT approved.** No chart implementation, no Step 0B, no GSI v1.0, no model/weight/scoring change, no new data source, no cTrader connection, no broker credentials/OAuth/trading, no paid feed.
**Repository state:** `main`, remote `origin` = `https://github.com/ace2013hieco-aa/Gold-Index.git`. Remote base commit `46cccf3` (`docs(step0a-research): add gold historical audit and momentum research package (NO-GO)`), which extends `8387acd` with the `gold-step0a-research/` package. The design commit was rebased onto `46cccf3` before push.
**Commit note:** the initial local checkout reported `8387acd` and did not contain `46cccf3`; `git fetch` showed remote `main` at `46cccf3` (the task brief's verified commit). The documentation commit was rebased cleanly onto `46cccf3`; no code files differed between `8387acd` and `46cccf3` (the new commit only adds `gold-step0a-research/`).

---

## 1. What was inspected

| Area | Inspected | Evidence |
|---|---|---|
| Repository structure | File tree (167 paths), `ix map .`, `ix explain`/`ix impact` for `gsi/server.py`, `gsi/collector.py`, `web/app.js` | `ix map` ingested 69 files / 19 regions; `server.py` is a small container imported by `cli.py`; `collector.py` used by `cli.py` and `test_archive.py`; `app.js` has 170 members |
| Current frontend | `web/index.html`, `web/styles.css`, `web/app.js` | 4,485-line vanilla JS; Canvas 2D `drawGauge()` for the 0–100 gauge and `drawChart()` for stacked GSI/gold history lines; in-memory `state` only; **no** `localStorage`/`sessionStorage`/`indexedDB` usage anywhere |
| Collector / providers | `gsi/providers.py`, `gsi/collector.py`, `gsi/db.py` | 8 no-key Gold-API endpoints; poll slots `:15`/`:45` UTC (30 s); sequential GETs spaced 0.25 s; raw cycles stored in SQLite with `cycle_received_at` / `cycle_completed_at`; payload fields are `price`, `symbol`, `updatedAt`, `updatedAtReadable`, `currency`, `exchangeRate` — no OHLC, volume, bid/ask or tick data |
| Engine / models | `gsi/engine.py`, both `configs/*@0.1.0.json` | Causal 30-sample baseline, median/MAD normalization, fixed weights, suppression, EMA smoothing; observed uses `cycle_completed_at` as observation time with source-age/skew gates |
| API / server | `gsi/server.py` | Read-only `GET`/`HEAD` routes only; non-GET methods return JSON 405; static whitelist of 5 files; CSP `default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'` |
| Accumulated history | Local `runtime/live.sqlite3` and `runtime/simulated.sqlite3` (gitignored local state) | Live: 3,900 cycles, 2026-12-23T17:12:13Z → 2026-12-25T15:04:21Z; per day 816 / 1,949 / 1,135 cycles; 9 gaps > 120 s in 3,899 intervals; 6,526 evaluated snapshots. Simulated: 600 cycles over 300 minutes on 2026-12-23 |
| Existing docs / research | `README.md`, `ROADMAP.md`, `REVIEWER_GUIDE.md`, `specifications/*.md`, `data-sources/source-register.md`, `data-sources/historical-input-manifest.json`, `gold-history-analysis/out/LEGACY_UNVALIDATED.md`, `reports/2026-12-26-step0a-audit-corrections.md`, `gold-step0a-research/README.md`, `gold-step0a-research/ROADMAP.md` | Source register: minute/hour Gold-API history is key/premium-gated and not used; historical research outputs are legacy/unvalidated; original CSV absent; `gold-step0a-research/` package is **0 GO / 13 NO-GO**, gold-only, with its holdout consumed |
| Tooling | `tools/` listing, existing pytest/unittest suite definitions | No JS test runner or npm; headless Chrome checks exist (`ui_smoke.py`, `ui_chart_check.py`, `ui_archive_check.py`) |
| Chart libraries (web research) | TradingView Lightweight Charts licence/attribution and plugin docs; TradingView Advanced Charts licence agreement §2.4/§2.5 and docs; KLineChart indicator/overlay docs; Apache ECharts licence; uPlot and chartjs-chart-financial licences | See §4 below |

`ix` notes: `ix map .` warned that 1 of 27 file patches failed to commit to its internal graph; it still produced a structural map. `ix impact gsi/server.py` reported low risk, localized impact (1 importer, 3 downstream dependents at depth 3). No code was changed, so these were informational only.

---

## 2. What was documented

Created:

1. `specifications/charting-workspace.md` — full implementation-ready technical design covering all required sections:
   - product requirements;
   - architecture and component boundaries with an ASCII architecture diagram;
   - normalized market-data interface and candle/observation/series models;
   - assessment of the current data source's real candle capabilities;
   - launch-time historical availability and warm-up limits;
   - chart library comparison (licences, features, bundling, CSP, maintenance) and justified recommendation;
   - standard indicator architecture and documented default parameters;
   - drawing model, cross-timeframe behaviour and versioned workspace persistence with corruption/migration handling;
   - GSI gauge + independent exhaustion outer ring design;
   - multi-timeframe dashboard layout, GSI history panel and five-timeframe summary;
   - security/dependency and performance considerations;
   - testing strategy;
   - phased implementation plan (Phases 1–6, none started);
   - explicit owner-approval decisions, risks, limitations and unresolved questions;
   - provenance disclosures for any future implementation.
2. `reports/2026-12-26-charting-workspace-design.md` — this dated report.
3. `ROADMAP.md` — added a clearly marked "Owner-requested future scope — integrated charting workspace (design proposal only; NOT approved; NOT started)" entry and a decision-log row. **Step 0A remains marked pending owner review and NOT approved.** No later stage is marked started or approved.

No source code, configs, tests, model logic, scoring logic, historical research outputs or data were modified.

---

## 3. Why the design decisions were proposed

1. **Sample-derived candle labelling instead of claiming OHLC candles.** The provider returns only last-price snapshots with `updatedAt`. Genuine OHLC/volume cannot be derived. The design therefore separates `source_class: sample-derived`, `bar_basis: periodic_last_price_snapshots`, `volume: null`, `is_exchange_ohlc: false` and quality flags, and requires a visible disclosure. Using `cycle_completed_at` as observation availability keeps the chart consistent with the engine's causal timing convention corrected in Step 0A audit MAJOR 7.
2. **Provider abstraction over existing stored cycles, no new polling.** A `MarketDataProvider` interface with an initial `GoldApiSnapshotProvider` reads `raw_cycles`; it adds no HTTP calls, no new provider and no rate-limit risk. A future cTrader adapter is described only as a separate future implementation boundary, never connected.
3. **Read-only chart API, browser-local versioned persistence.** The existing server is strictly GET/HEAD and side-effect free. Putting candles, indicators and exhaustion behind read-only GET routes keeps that guarantee. Workspace state (drawings, indicator settings, layout) is stored browser-side under a versioned envelope with validation, migration, last-known-good backup, quarantine of corrupt/future-version data and JSON export/import. Server-side persistence is left as an explicit owner decision.
4. **Recommended locally vendored Lightweight Charts v5, with our own indicators and drawing model.** It supplies the costly canvas interaction layer (candles, pan/zoom, crosshair, scales, panes, price lines) under Apache-2.0 and can be served from `script-src 'self'` without a CDN. Because it has no built-in indicators or drawing tools, standard indicator definitions stay in a transparent, pure-Python, unit-tested module and drawings use our own time/price model that works across all five timeframes. KLineChart (Apache-2.0, built-in indicators/overlays) is the main alternative; ECharts is heavier with more custom glue; uPlot and Chart.js+financial lack required features; TradingView Advanced Charts is rejected because its proprietary agreement prohibits public-repository hosting and redistribution; custom Canvas remains the dependency-free fallback.
5. **Exhaustion ring separated from GSI scoring.** The main number stays the 0–100 directional sentiment. The outer ring is produced by a separate price-only classifier with its own versioned config; the GSI engine never reads it and it never reads GSI scores. Thresholds/method are explicitly unapproved; the legacy 0–40 bucket and score-42 observation are excluded from use. Without owner-approved thresholds, the ring stays in an explicit `NOT_CONFIGURED` state rather than inventing categories.
6. **GSI history panel and five-timeframe summary without a blended number.** The panel downsamples existing stored snapshots to the selected timeframe bucket using the last valid reading with its original timestamp; the summary shows five separate timeframe readings with freshness/transition, never a weighted or averaged aggregate. No timeframe hierarchy is encoded.

---

## 4. Evidence supporting technical claims

### 4.1 Current data source has no genuine OHLC

Stored live cycle payload (latest at inspection, `runtime/live.sqlite3`):

```json
{"symbol":"XAU","name":"Gold","price":5219.080635650001,"currency":"CAD",
 "currencySymbol":"CA$","exchangeRate":1.435,
 "updatedAt":"2026-12-25T15:04:12Z","updatedAtReadable":"a few seconds ago"}
```

No open/high/low/close/volume/bid/ask fields exist. `gsi/providers.py` requests only `https://api.gold-api.com/price/<SYMBOL>` endpoints. The source register records that Gold-API minute/hour history is key/premium-gated and not used.

### 4.2 Launch-time history limits (measured local state, not committed)

```
runtime/live.sqlite3: cycles 3900, 2026-12-23T17:12:13.919925Z .. 2026-12-25T15:04:21.576181Z
  days: 2026-12-23: 816, 2026-12-24: 1949, 2026-12-25: 1135
  gaps > 120 s: 9 of 3899 intervals
  snapshots: 7800 rows, 6526 evaluated
runtime/simulated.sqlite3: cycles 600, 2026-12-23T16:00:00Z .. 20:59:30Z
```

Upper bounds for completed chart buckets: 5m ≈ 390, 15m ≈ 130, 1h ≈ 32, 4h ≈ 8, 1D = 3 partial UTC days. This directly supports the warm-up and availability limitations in the spec.

### 4.3 CSP and dependency constraints

`gsi/server.py`:

```python
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
)
STATIC_FILES = {"/", "/index.html", "/styles.css", "/app.js", "/favicon.svg"}
```

Any future chart library must be a local static asset under `'self'` and must work without `'unsafe-eval'`. CSP verification is listed as a Phase 2 gate.

### 4.4 Library licensing evidence (web-verified 2026-12-26)

- **Lightweight Charts:** GitHub repository states Apache License 2.0, with the additional requirement to specify TradingView as product creator, add the attribution notice from the `NOTICE` file and a link to `https://tradingview.com/` on a public page; docs describe panes (v5), custom series and series/pane primitives for drawing/annotations.
- **KLineChart:** GitHub repository states Apache-2.0; docs list built-in indicators (MA, EMA, SMA, BOLL, MACD, RSI, KDJ/DMI and others) and built-in overlays (straight line, segment, price line, price channel, annotation, etc.); rectangle/zone are not listed as built-in overlays and would need custom overlays.
- **Apache ECharts:** Apache-2.0 with NOTICE attribution obligation; general-purpose library with a `candlestick` series.
- **uPlot:** MIT; OHLC bars and time series, no built-in candlestick library features or drawings.
- **chartjs-chart-financial:** MIT; candlestick/OHLC module for Chart.js.
- **TradingView Advanced Charts / Charting Library:** agreement §2.5(a) prohibits hosting in a public code repository or public-facing platform and §2.4 restricts free licensing to public free offerings (not private/internal use); docs state the library is not redistributable and must only come from official TradingView sources. Rejected for this public repository.
- **Highcharts Stock:** proprietary/commercial licensing; not selected.

These are licence summaries, not legal advice; the pinned version's own `LICENSE`/`NOTICE` must be checked when vendoring.

### 4.5 Persistence gap in current UI

Grep for `localStorage|sessionStorage|indexedDB` across `gsi`, `web`, `tests`, `tools` returned no matches. The current UI has no persistence, confirming the need for the workspace store design.

---

## 5. Tests or validation performed for this task

Documentation/design task only; no implementation exists to test.

| Check | Result |
|---|---|
| Existing test suite (unchanged code) — `python -m pytest tests/ -q --tb=short` | Run on 2026-12-26 after the documentation-only change: **199 passed, 88 subtests passed in 53.57s** (exit 0). No source, config, test or model file changed. The rebase onto `46cccf3` introduced only the separate `gold-step0a-research/` package; it does not touch `tests/` or `gsi/`. |
| `git diff --check` | Clean (no whitespace errors). |
| Scope check (`git status` / `git diff --name-only`) | Only `specifications/charting-workspace.md`, `reports/2026-12-26-charting-workspace-design.md`, `ROADMAP.md` changed; no source, config, test, model or data file touched. |
| ROADMAP status check | Step 0A still marked pending owner review and NOT approved; future charting workspace marked design proposal only, not approved, not started. |
| Local markdown path/link check for new/updated docs | All referenced **existing** repository paths (`specifications/`, `reports/`, `configs/`, `gsi/`, etc.) resolve. A scripted check also listed proposed future paths (`gsi/marketdata/*`, `gsi/indicators.py`, `gsi/exhaustion.py`, `web/chart/*`, `web/vendor/lightweight-charts/*`, `configs/gsi-exhaustion@<version>.json`) and glob placeholders; these are explicitly labelled proposal-only in the specification and are not created. |

No network/browser checks were needed; no chart was implemented.

---

## 6. Known issues and unresolved decisions

### Known issues / limits

1. The initial local checkout was one commit behind remote `main`; it was rebased onto `46cccf3` before delivery (see Commit note above).
2. Current candles can only be **sample-derived** from ~30 s last-price snapshots: no genuine OHLC, no volume, no bid/ask, no tick data; intraperiod highs/lows can be missed.
3. Launch history is very short (about 2.9 UTC days with gaps): 4h has ~8 candles and 1D has 3 partial candles; high-timeframe indicators need weeks of accumulation; no backfill is allowed.
4. The charting workspace is not implemented. Performance, CSP compatibility of the vendored library, and browser storage behaviour are design expectations until measured in later phases.
5. Exhaustion classification is unapproved; legacy 0–40/score-42 findings are unvalidated and excluded.
6. `ix map .` reported one file patch not committed to its internal graph; this did not affect the design findings.

### Decisions requiring owner approval (exact next approval)

1. **Approve this design** (`specifications/charting-workspace.md`) and the documentation-only milestone, after the required independent adversarial audit.
2. **Decide chart library:** vendored Lightweight Charts v5 with attribution vs KLineChart vs dependency-free custom Canvas.
3. **Approve or defer the exhaustion classifier and thresholds** (price-only, independent of GSI, not from legacy research); confirm the `NOT_CONFIGURED` fallback if deferred.
4. **Confirm candle semantics and quality policy:** UTC buckets, `cycle_completed_at` availability time, sample-derived labels, `volume: null`, coverage/gap thresholds, and how low-quality candles display.
5. **Confirm persistence location:** browser-local versioned workspace with export/import, or a separately approved server-side write path.
6. **Confirm per-timeframe GSI reading/display rules** (last valid stored reading per bucket, no blending, no aggregate number) and the daily boundary (UTC proposed).
7. **Confirm indicator defaults and server-side pure-Python computation.**
8. **Authorize a bounded next implementation phase in writing** (e.g. Phase 1 data layer only). No implementation phase may start without that approval; GSI v1.0 / Step 0B remain separate, later approvals.

**Step 0A remains pending owner review and is NOT approved by this work. No later implementation stage has been started.**
