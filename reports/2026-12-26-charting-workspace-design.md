# GSI Step 0A — Integrated Candlestick Charting Workspace: Technical Design Report

**Date:** 2026-12-26 (design report; audit corrections applied 2026-12-26)
**Status:** Documentation, feasibility design and documentation/tooling audit corrections only. **Step 0A remains pending owner review and NOT approved.** No chart implementation, no chart workspace, no Phase 1 or later phase, no Step 0B, no GSI v1.0, no model/weight/scoring change, no new data source, no cTrader connection, no broker credentials/OAuth/trading, no paid/keyed feed, no historical holdout use, and no promotion of legacy 0–40 or score-42 observations.
**Repository state:** `main`, remote `origin` = `https://github.com/ace2013hieco-aa/Gold-Index.git`. Remote base commit `46cccf3` (`docs(step0a-research): add gold historical audit and momentum research package (NO-GO)`), which extends `8387acd` with the `gold-step0a-research/` package. The initial design was committed and pushed as `4b60240e5954a9b8a7b95120014a8d56c9e81951`; this audit-correction revision sits on top of that design commit. It adds no implementation.
**Correction record:** `reports/2026-12-26-charting-workspace-design-audit-corrections.md` documents the four audit defects, exact corrections, evidence/calculations and remaining owner decisions.

---

## 1. What was inspected

| Area | Inspected | Evidence |
|---|---|---|
| Repository structure | File tree, `ix map .`, `ix explain`/`ix impact` for `gsi/server.py`, `gsi/collector.py`, `web/app.js` | `ix map` ingested 69 files / 19 regions; `server.py` is a small container imported by `cli.py`; `collector.py` used by `cli.py` and `test_archive.py`; `app.js` has 170 members |
| Current frontend | `web/index.html`, `web/styles.css`, `web/app.js` | 4,485-line vanilla JS; Canvas 2D `drawGauge()` for the 0–100 gauge and `drawChart()` for stacked GSI/gold history lines; in-memory `state` only; **no** `localStorage`/`sessionStorage`/`indexedDB` usage anywhere |
| Collector / providers | `gsi/providers.py`, `gsi/collector.py`, `gsi/db.py` | 8 no-key Gold-API endpoints; poll slots `:15`/`:45` UTC (30 s); sequential GETs spaced 0.25 s; raw cycles stored in SQLite with `cycle_received_at` / `cycle_completed_at`; payload fields are `price`, `symbol`, `updatedAt`, `updatedAtReadable`, `currency`, `exchangeRate` — no OHLC, volume, bid/ask or tick data. `gold_usd` maps to `https://api.gold-api.com/price/XAU`; the `currency: "CAD"` payload belongs to `cad_per_usd` (`https://api.gold-api.com/price/XAU/CAD`) |
| Engine / models | `gsi/engine.py`, both `configs/*@0.1.0.json`, `gsi/timeutil.py` | Causal 30-sample baseline, median/MAD normalization, fixed weights, suppression, EMA smoothing; observed uses `cycle_completed_at` as observation time with source-age/skew gates (`FUTURE_SKEW_TOLERANCE_SECONDS = 5 s`, active model `max_source_age_seconds = 90 s`, `max_gap_seconds = 120 s`); model feature/outcome horizons are 15/30/60 m only |
| API / server | `gsi/server.py` | Read-only `GET`/`HEAD` routes only; non-GET methods return JSON 405; static whitelist of 5 files; CSP `default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'` |
| Accumulated history | Local gitignored `runtime/live.sqlite3` and `runtime/simulated.sqlite3` via read-only aggregate inventory (`tools/live_inventory.py`) | Reconciled live inventory at cutoff `2026-12-25T15:04:21.576181Z`: 3,900 cycles from `2026-12-23T17:12:13.919925Z`; elapsed `165,127.656256 s` = `45.868793 h` = **1.9112 days**; 3 UTC dates touched; 3,882 unique admitted observations (18 rejected cycles, all `endpoint_failed`, 0 duplicates); 9 cycle gaps and 11 accepted-observation gaps >120 s; usable-data time at ≤120 s continuity = **33.234434 h** (72.4554%); 0 complete UTC daily candles, 1 complete 4h bucket; 6,526 of 7,800 model-snapshot rows evaluated. Simulated fixture: 600 cycles over 300 minutes on 2026-12-23 (excluded from live figures) |
| Existing docs / research | `README.md`, `ROADMAP.md`, `REVIEWER_GUIDE.md`, `specifications/*.md`, `data-sources/source-register.md`, `data-sources/historical-input-manifest.json`, `gold-history-analysis/out/LEGACY_UNVALIDATED.md`, `reports/2026-12-26-step0a-audit-corrections.md`, `gold-step0a-research/README.md`, `gold-step0a-research/ROADMAP.md` | Source register records Gold-API `/history` and `/ohlc` as requiring an API key (free plan 10 req/hour shared; Premium unlimited) and not used; historical research outputs are legacy/unvalidated; original CSV absent; `gold-step0a-research/` package is **0 GO / 13 NO-GO**, gold-only, with its holdout consumed |
| Tooling / tests | `tools/` listing, pytest/unittest suite definitions, new `tools/live_inventory.py` and `tests/test_live_inventory.py` | No JS test runner or npm; headless Chrome checks exist (`ui_smoke.py`, `ui_chart_check.py`, `ui_archive_check.py`). New read-only inventory helper is stdlib-only, aggregate-only, SQLite `mode=ro`, requires stored `meta.mode == 'LIVE'` (filename not trusted); 54 new pytest tests |
| Chart libraries and provider terms (primary sources accessed 2026-12-26) | Gold-API docs/FAQs/pricing/terms/llms.txt; Lightweight Charts v5.4.0 repo/release/LICENSE/NOTICE/docs/API/panes/plugins; KLineChart v10.1.1 repo/LICENSE/docs; TradingView Advanced Charts product/docs/quick-start | Full clickable URLs in specification §19; summaries and links in §4.4 below |

`ix` notes: `ix map .` warned that 1 of 27 file patches failed to commit to its internal graph; it still produced a structural map. `ix impact gsi/server.py` reported low risk, localized impact (1 importer, 3 downstream dependents at depth 3). No code was changed, so these were informational only.

---

## 2. What was documented and corrected

Created or revised in the initial design and this audit-correction pass:

1. `specifications/charting-workspace.md` — full technical design and corrected revision covering:
   - product requirements, provider abstraction, standard indicators, drawing tools, persistence and GSI gauge integration;
   - corrected five-timeframe summary/GSI-panel semantics: downsampled views of one stored global GSI observation, labelled with model identity, original timestamp and calculation horizons (15/30/60 m), never presented as independently calculated timeframe-specific sentiment; separate future multi-timeframe methodology requirement added (§11.5);
   - clarified actual Gold-API payload fields, including why the inspected `"currency":"CAD"` payload is the `cad_per_usd` (`/price/XAU/CAD`) endpoint and not chart input; `gold_usd` (`/price/XAU`) with explicit `currency == "USD"` validation is the only chart input;
   - normative candle admission/deduplication/coverage/quality rules (finite positive price, valid `updatedAt`, future-skew/staleness bounds, exact-`updatedAt` dedupe, occupied-slot coverage, no forward-fill/interpolation/volume fabrication);
   - reconciled historical-availability evidence with exact elapsed time, per-day counts, gap distributions, bucket completeness and usable-data time (§2.6, §3.2, §4, §13, §17.1);
   - architecture, normalized models, library comparison with primary-source links, security, performance, testing strategy, phased plan (Phases 1–6, none started), owner decisions, risks/limitations and provenance disclosures;
   - primary-source references with clickable URLs and access date (§19).
2. `reports/2026-12-26-charting-workspace-design-audit-corrections.md` — dated audit-correction report covering Defects 1–4, exact changes, evidence/calculations, inventory-tool usage/tests, remaining limitations and owner decisions.
3. `reports/2026-12-26-charting-workspace-design.md` — this dated design report, updated for the reconciled evidence and references.
4. `tools/live_inventory.py` — small read-only, aggregate-metadata-only historical inventory helper (SQLite `mode=ro`, no writes, no database creation, explicit failure if DB missing, requires stored `meta.mode == "LIVE"` and rejects `SIMULATED`/missing/unknown/malformed modes with no report, never prints raw prices); tests in `tests/test_live_inventory.py` (54 tests).
5. Documentation status/count updates in `ROADMAP.md`, `README.md`, `REVIEWER_GUIDE.md` and key-gating wording in `data-sources/source-register.md`.
6. Follow-up targeted audit correction `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md` — LIVE/SIMULATED stored-mode guard for the inventory helper; no change to historical figures, GSI scoring or implementation status.

No score implementation, model configs, scoring/engine logic, historical research outputs, runtime database or production data were modified. No chart workspace code exists.

---

## 3. Why the design decisions were proposed

1. **Sample-derived candle labelling instead of claiming OHLC candles.** The provider returns only last-price snapshots with `updatedAt`. Genuine OHLC/volume cannot be derived. The design therefore separates `source_class: sample-derived`, `bar_basis: periodic_last_price_snapshots`, `volume: null`, `is_exchange_ohlc: false` and quality flags, and requires a visible disclosure. Using `cycle_completed_at` as observation availability keeps the chart consistent with the engine's causal timing convention corrected in Step 0A audit MAJOR 7. Failed/stale/invalid/duplicate samples are excluded from OHLC and coverage and disclosed only as metadata.
2. **Provider abstraction over existing stored cycles, no new polling.** A `MarketDataProvider` interface with an initial `GoldApiSnapshotProvider` reads `raw_cycles`; it adds no HTTP calls, no new provider and no rate-limit risk. It reads only endpoint key `gold_usd` (`/price/XAU`) and validates payload `symbol == "XAU"` and `currency == "USD"` explicitly (never inferred from endpoint key, never substituting `cad_per_usd` or another endpoint). A future cTrader adapter is described only as a separate future implementation boundary, never connected.
3. **Read-only chart API, browser-local versioned persistence.** The existing server is strictly GET/HEAD and side-effect free. Putting candles, indicators and exhaustion behind read-only GET routes keeps that guarantee. Workspace state (drawings, indicator settings, layout) is stored browser-side under a versioned envelope with validation, migration, last-known-good backup, quarantine of corrupt/future-version data and JSON export/import. Server-side persistence is left as an explicit owner decision.
4. **Recommended locally vendored Lightweight Charts v5, with our own indicators and drawing model.** The evaluated release is v5.4.0: it supplies the costly canvas interaction layer (candles, pan/zoom, crosshair, scales, panes, price lines) under Apache-2.0 and can be served from `script-src 'self'` without a CDN, with the required LICENSE/NOTICE attribution. Because it has no built-in indicators or drawing tools, standard indicator definitions stay in a transparent, pure-Python, unit-tested module and drawings use our own time/price model that works across all five timeframes. KLineChart v10.1.1 (Apache-2.0, built-in indicators/overlays) is the main alternative; ECharts is heavier with more custom glue; uPlot and Chart.js+financial lack required features; TradingView Advanced Charts is rejected because official docs state its proprietary library is not redistributable and is prohibited from use in public repositories; custom Canvas remains the dependency-free fallback.
5. **Exhaustion ring separated from GSI scoring.** The main number stays the 0–100 directional sentiment. The outer ring is produced by a separate price-only classifier with its own versioned config; the GSI engine never reads it and it never reads GSI scores. Thresholds/method are explicitly unapproved; the legacy 0–40 bucket and score-42 observation are excluded from use. Without owner-approved thresholds, the ring stays in an explicit `NOT_CONFIGURED` state rather than inventing categories.
6. **GSI history panel and five-timeframe summary without a blended number or false timeframe-specific claims.** The panel downsamples existing stored snapshots to the selected chart bucket using the last valid reading with its original timestamp; the summary shows five separate cards that are views of the same stored global GSI observation series, each labelled with actual model identity/version, original observation timestamp and model feature horizons (15/30/60 m). The engine does not produce independently validated 5m/15m/1h/4h/daily GSI models; genuinely timeframe-specific models are a separate unapproved future methodology/scope (§11.5). Nothing is averaged, weighted, interpolated or merged into one aggregate number.
7. **Audit corrections grounded in reconciled local evidence and primary sources.** The historical availability figures were recomputed with `tools/live_inventory.py` from SQLite `mode=ro` at a fixed cutoff so later cycles cannot contaminate the snapshot. The tool reports actual accepted-observation UTC buckets, occupied-slot coverage, complete vs partial buckets and estimated usable-data time rather than nominal-slot upper bounds; no raw prices are emitted. Provider and library claims link to primary sources accessed 2026-12-26.

---

## 4. Evidence supporting technical claims

### 4.1 Current data source has no genuine OHLC; CAD payload endpoint clarification

A stored live cycle inspected in `runtime/live.sqlite3` contains, under endpoint key **`cad_per_usd`** (`GET https://api.gold-api.com/price/XAU/CAD`), a payload like:

```json
{"symbol":"XAU","name":"Gold","price":5219.080635650001,"currency":"CAD",
 "currencySymbol":"CA$","exchangeRate":1.435,
 "updatedAt":"2026-12-25T15:04:12Z","updatedAtReadable":"a few seconds ago"}
```

**Clarification:** the `"currency":"CAD"` payload above is the `cad_per_usd` FX cross-rate from `/price/XAU/CAD` (one of the eight endpoints collected for the synthetic USD basket). It is **not** chart input and must not be displayed as XAUUSD. The chart input endpoint is **`gold_usd`** = `GET https://api.gold-api.com/price/XAU` (no currency suffix; USD is the provider's default currency), and the chart must validate payload `symbol == "XAU"` and `currency == "USD"` rather than infer currency from the endpoint key. No open/high/low/close/volume/bid/ask fields exist in either payload.

`gsi/providers.py` requests only `https://api.gold-api.com/price/<SYMBOL>` endpoints. Gold-API's [FAQ](https://gold-api.com/faqs) states real-time `/price` is free (limited to 6 requests/second), prices update every 30 s, `/history` and `/ohlc` require an API key, and the free plan includes 10 requests/hour shared between the price-history API and the OHLC endpoint; [pricing](https://gold-api.com/pricing) lists Premium at $10/month with unlimited history/OHLC requests and aggregations. The project does not describe history/OHLC as exclusively paid and still avoids key-gated endpoints unless separately authorized by the owner. Primary sources: [docs](https://gold-api.com/docs), [FAQs](https://gold-api.com/faqs), [pricing](https://gold-api.com/pricing), [terms](https://gold-api.com/terms), [llms.txt](https://gold-api.com/llms.txt) (accessed 2026-12-26; full list in specification §19).

### 4.2 Launch-time history limits (reconciled read-only local evidence, not committed)

Reproduce with `python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z` (read-only SQLite URI `mode=ro`, aggregate metadata only, no raw prices):

```
Live local store at cutoff 2026-12-25T15:04:21.576181Z:
  cycles: 3,900 from 2026-12-23T17:12:13.919925Z to cutoff (0 cycles after cutoff)
  elapsed: 165,127.656256 s = 45.868793 h = 1.9112 days; 3 UTC calendar dates touched
  per UTC day (cycles / accepted / rejected / overlap s / nominal 30s slots):
    2026-12-23:   816 /  816 /  0 / 24,466.080075 /   815.536003
    2026-12-24: 1,949 / 1,944 /  5 / 86,400.000000 / 2,880.000000
    2026-12-25: 1,135 / 1,122 / 13 / 54,261.576181 / 1,808.719206
  accepted unique observations: 3,882 (0 duplicate source timestamps);
    rejected cycles 18, all endpoint_failed
  source age (cycle_completed_at - updatedAt, s): n=3,882;
    min 4.919925; median 9.459108; mean 10.227346; p95 13.760809; max 44.577957
  cycle gaps (n=3,899): min 12.495805; median 30.006014; mean 42.351284;
    p95 33.858747; max 38,167.639802; 9 gaps > 120 s
  accepted-observation gaps (n=3,881): 11 gaps > 120 s (includes two
    ~179.6 s within-session gaps on 2026-12-25 beyond the 9 cycle gaps)
  estimated usable-data time (consecutive accepted gaps <= 120 s):
    119,643.963858 s = 33.234434 h = 72.4554% of accepted span (11 gaps excluded,
    totalling 45,483.692398 s)
  snapshots: 7,800 rows, 6,526 evaluated (two models)
Simulated fixture: 600 cycles over 300 minutes on 2026-12-23 (excluded above)
```

Reconciled chart buckets (occupied 30-second slots / nominal slots; a bucket is complete only when closed and every nominal slot is occupied; the forming bucket is never complete):

| Timeframe | Buckets observed | Closed (forming) | Complete | Partial/incomplete | Samples per bucket min/median/max | Coverage min/median/max |
|---|---:|---:|---:|---:|---|---|
| `5m` (10 slots) | 409 | 408 (1) | 331 | 78 | 1 / 10 / 11 | 0.100000 / 1.000000 / 0.943521 |
| `15m` (30 slots) | 141 | 140 (1) | 90 | 51 | 1 / 30 / 30 | 0.033333 / 1.000000 / 0.912293 |
| `1h` (120 slots) | 37 | 36 (1) | 14 | 23 | 6 / 119 / 120 | 0.050000 / 0.991667 / 0.869144 |
| `4h` (480 slots) | 10 | 9 (1) | **1** | 9 | 232 / 386.5 / 480 | 0.483333 / 0.800000 / 0.803958 |
| `1D` (2,880 slots) | 3 | 2 (1) | **0** | 3 | 816 / 1,122 / 1,944 | 0.283333 / 0.386458 / 0.446644 |

Daily detail: 2026-12-23 closed incomplete (816 occupied/2,880, coverage 0.283333, 2,064 missing, max internal gap 33.63 s); 2026-12-24 closed incomplete (1,930/2,880, 0.670139, 950 missing, max internal gap 3,020.49 s); 2026-12-25 forming incomplete (1,113/2,880, 0.386458, 1,767 missing, max internal gap 179.75 s). The only complete 4h bucket is `2026-12-23T20:00:00Z`–`2026-12-24T00:00:00Z` (480/480). **There are 0 genuinely complete UTC daily candles.** These reconciled figures replace the earlier nominal-slot estimates (`~390/130/32/8` and "3 partial days"); the earlier numbers were not actual bucket/coverage counts.

### 4.3 CSP and dependency constraints

`gsi/server.py`:

```python
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
)
STATIC_FILES = {"/", "/index.html", "/styles.css", "/app.js", "/favicon.svg"}
```

Any future chart library must be a local static asset under `'self'` and must work without `'unsafe-eval'`. CSP verification is listed as a Phase 2 gate; it has not been measured because no chart library has been vendored.

### 4.4 Library licensing evidence (primary sources accessed 2026-12-26)

Full clickable reference list: specification §19. Summaries are not legal advice; the exact pinned release's `LICENSE`/`NOTICE` must be included when vendoring.

- **TradingView Lightweight Charts v5.4.0:** [repository](https://github.com/tradingview/lightweight-charts) and [v5.4.0 release](https://github.com/tradingview/lightweight-charts/releases/tag/v5.4.0); [LICENSE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/LICENSE) is Apache License 2.0; [NOTICE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE) requires the TradingView attribution notice/link. [Docs](https://tradingview.github.io/lightweight-charts/docs) / [API](https://tradingview.github.io/lightweight-charts/docs/api) describe pan/zoom (`handleScroll`/`handleScale`), crosshair, time/price scales; [panes](https://tradingview.github.io/lightweight-charts/docs/panes) and [plugins/primitives intro](https://tradingview.github.io/lightweight-charts/docs/plugins/intro) describe v5 panes and custom series/pane primitives; no built-in standard indicators or drawing tools are listed, so those remain our own implementation.
- **KLineChart v10.1.1:** [repository](https://github.com/klinecharts/KLineChart) and [v10.1.1 release](https://github.com/klinecharts/KLineChart/releases/tag/v10.1.1); [LICENSE](https://github.com/klinecharts/KLineChart/blob/main/LICENSE) is Apache-2.0. [Quick start](https://klinecharts.com/en-US/guide/quick-start) covers chart/candle/pan/zoom/crosshair/panes; [indicator docs](https://klinecharts.com/en-US/guide/indicator) list built-in indicators (MA, EMA, SMA, BOLL, MACD, RSI, KDJ/DMI and others); [overlay docs](https://klinecharts.com/en-US/guide/overlay) list built-in overlays including straight/segment/price lines; rectangle/zone are not listed as built-in and would need custom overlays. [Pro docs](https://pro.klinecharts.com/en-US) are separate.
- **TradingView Advanced Charts / Charting Library:** proprietary product ([product page](https://www.tradingview.com/advanced-charts/), [docs](https://www.tradingview.com/charting-library-docs/)); official [quick start](https://www.tradingview.com/charting-library-docs/latest/quick-start) states the library is not redistributable and is prohibited from use in public repositories, with free-offering/agreement restrictions. Rejected for this public repository.
- **Apache ECharts, uPlot, Chart.js + chartjs-chart-financial, Highcharts Stock:** as summarized in specification §7 (Apache-2.0/modular but heavy; MIT/no candles; MIT plugin; commercial/proprietary respectively); not selected.

### 4.5 Persistence gap in current UI

Grep for `localStorage|sessionStorage|indexedDB` across `gsi`, `web`, `tests`, `tools` returned no matches at design inspection time (the new inventory tool uses none). The current UI has no persistence, confirming the need for the workspace store design.

---

## 5. Tests or validation performed for this task

Documentation/design/inventory-tool task only; no chart implementation exists to test.

| Check | Result |
|---|---|
| Full pytest suite after corrections and new inventory tests (`python -m pytest tests/ -q --tb=short`) | **253 passed, 88 subtests passed** (exit 0; previously 199 passed + 88 subtests before the 54 new inventory tests, including 25 added for stored-mode LIVE/SIMULATED isolation). No GSI source, config, scoring/model or data file changed. |
| New inventory tests (`python -m pytest tests/test_live_inventory.py -q --tb=short`) | **54 passed**, covering admission/rejection (endpoint, currency, symbol, price, `updatedAt`, future skew, staleness, duplicates), cutoff exclusion, UTC bucket coverage/completeness, daily completeness, gap distribution/percentiles/usable time, missing DB explicit failure without creation, CLI text/JSON and no raw price output, DB immutability, and stored `meta.mode == LIVE` isolation (`SIMULATED`, missing `meta`/`meta.mode`, unknown/malformed/invalid modes and `runtime/simulated.sqlite3` rejected with exit 2, no report and no DB modification). |
| Unittest runner (`python -m unittest discover -s tests -t . -p "test_*.py"`) | **Ran 174 tests, OK** (new inventory tests are pytest-style functions). |
| `git diff --check` | Clean (no whitespace errors). |
| Scope check (`git status` / `git diff --name-only`) | Only documentation/report/ROADMAP/README/REVIEWER_GUIDE/source-register files changed plus new `tools/live_inventory.py` and `tests/test_live_inventory.py`; no chart implementation, no GSI model/scoring/config change, no new data source, no runtime DB committed. |
| ROADMAP status check | Step 0A still marked pending owner review and NOT approved; charting workspace still design proposal only, not approved, not started. |
| Local markdown path/link validation for new/updated docs | Existing referenced repository paths resolve; primary-source URLs checked against provider/library sites accessed 2026-12-26; explicitly proposed future paths are labelled proposal-only and are not created. |

No browser/chart checks were run because no chart exists; provider/library URL fetches were documentation research only, not application network access.

---

## 6. Known issues and unresolved decisions

### Known issues / limits

1. Current candles can only be **sample-derived** from ~30 s last-price snapshots: no genuine OHLC, no volume, no bid/ask, no tick data; intraperiod highs/lows can be missed. Failed/stale/invalid/duplicate samples must be excluded from OHLC/coverage and disclosed only as metadata.
2. Reconciled launch history is short: 3 UTC dates touched over only **1.9112 elapsed days**, 3,882 unique admitted observations, **1 complete 4h bucket and 0 complete 1D candles** (2 closed-but-incomplete dailies, 1 forming). High-timeframe indicators need weeks of accumulation; no backfill is allowed.
3. The engine produces one global GSI observation series with existing 15/30/60 m model horizons and does **not** produce independently validated timeframe-specific GSI models. The five-timeframe summary/GSI panel must remain honestly labelled downsampled views; genuine multi-timeframe models require a separate approved methodology (§11.5).
4. The charting workspace is not implemented. Performance, CSP compatibility of the vendored library, and browser storage behaviour remain design expectations until measured in later phases.
5. Exhaustion classification is unapproved; legacy 0–40/score-42 findings are unvalidated and excluded.
6. `ix map .` reported one file patch not committed to its internal graph; this did not affect the findings.
7. The original historical CSV is absent; legacy outputs under `gold-history-analysis/out/` remain legacy/unvalidated. Docker live-observation persistence remains unverified (never changed by this correction).

### Decisions requiring owner approval (exact next approval)

1. **Approve this corrected design** (`specifications/charting-workspace.md`) and the documentation-only milestone after the required independent audit.
2. **Decide chart library:** vendored Lightweight Charts v5 (Apache-2.0 + required attribution notice/link) with our own indicators/drawings vs KLineChart vs dependency-free custom Canvas.
3. **Approve or defer the exhaustion classifier and thresholds** (price-only, independent of GSI, not from legacy research); confirm the `NOT_CONFIGURED` fallback if deferred.
4. **Confirm candle admission/semantics/quality policy:** `gold_usd`-only input with explicit USD/XAU payload validation, UTC buckets, `cycle_completed_at` availability time, sample-derived labels, `volume: null`, duplicate-`updatedAt` handling, source-age/future-skew bounds, coverage/gap thresholds, and how low-quality/closed-but-incomplete candles display.
5. **Confirm persistence location:** browser-local versioned workspace with export/import, or a separately approved server-side write path.
6. **Confirm the five-timeframe display scope:** downsampled global-GSI views labelled with model identity, original timestamp and 15/30/60 m horizons (no timeframe-specific claims, no aggregate), or authorize a separate future multi-timeframe methodology (§11.5) with new approval/data/testing/validation.
7. **Confirm indicator defaults and server-side pure-Python computation**; confirm daily UTC boundary.
8. **Authorize a bounded next implementation phase in writing** (e.g. Phase 1 data layer only). No implementation phase may start without that approval; GSI v1.0 / Step 0B remain separate, later approvals.

**Step 0A remains pending owner review and is NOT approved by this work. No later implementation stage has been started.**
