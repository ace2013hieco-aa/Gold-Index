# Integrated Candlestick Charting Workspace — Technical Design Proposal

**Status:** Design proposal only. **NOT approved. NOT started.** Step 0A remains pending owner review.
**Date:** 2026-12-26
**Scope:** Owner-requested future dashboard capability: an interactive XAUUSD candlestick workspace integrated with the existing Gold Sentiment Index (GSI).
**Non-scope:** No implementation in this document. No GSI model, weight, factor, normalization or production-scoring change. No new market-data source. No cTrader connection, broker credentials, OAuth, paid feed or trading/execution feature. No change to historical research results.

This document is written against repository `main` at `46cccf3` (which contains the prior Step 0A prototype at `8387acd` plus the committed `gold-step0a-research/` NO-GO research package). The task brief's verified commit `46cccf3581b9ad9a7866350f8f96f398d913b6fb` is the remote base of this work; the local checkout was initially one commit behind and was rebased before delivery. Code findings below were inspected on `8387acd`; `46cccf3` only adds `gold-step0a-research/`.

---

## 1. Product requirements (owner-approved)

### 1.1 Candlestick chart

The dashboard must eventually include a fully interactive **XAUUSD** candlestick chart with **exactly** these timeframes:

- 5 minutes (`5m`)
- 15 minutes (`15m`)
- 1 hour (`1h`)
- 4 hours (`4h`)
- Daily (`1D`)

**Explicitly excluded:** 25-tick and 500-tick charts, and any other tick-based or non-listed timeframe. The API must reject unsupported timeframes (including tick strings).

Required behaviour:

- Live price updates from the existing dashboard's price provider (initially the Gold-API collector).
- Historical navigation (pan/zoom through stored history).
- Zoom and pan.
- Crosshair with price and time inspection.
- Standard candlestick display (body, wicks).
- Clear, always-visible indication of **data source**, **freshness** and **candle quality**.

The data source polls on a 30-second cadence. It does **not** supply tick-by-tick updates. The UI must not claim tick-by-tick updates; live refresh must be described as periodic snapshot updates (30-second cadence).

### 1.2 Price-provider abstraction

The chart must not depend directly on one provider. A normalized market-data interface must cover:

- Live price observations.
- Historical OHLC candles.
- Candle timestamps and timeframe.
- Source identity and data-quality metadata.
- Connection status and freshness.
- Missing-data and incomplete-candle handling.

Initial provider: the existing Gold-API-based collector/store.
Future possible provider: cTrader Open API, as a **separate adapter only** (design consideration, never connected in this scope).

### 1.3 Standard technical indicators

Standard indicators only; no custom cTrader indicator ports:

| Group | Indicators |
|---|---|
| Trend | SMA, EMA, MACD, ADX |
| Momentum | RSI, Stochastic |
| Volatility | ATR, Bollinger Bands |

Requirements: configurable and removable; overlays on the price chart and separate indicator panels where appropriate; parameters independently configurable **per timeframe**; sensible documented defaults (not trading recommendations).

### 1.4 Drawing tools

Only these four tools:

- Trendlines.
- Horizontal price lines.
- Rectangles.
- Support/resistance zones.

Drawings are anchored to chart **time and price** coordinates. Drawings must be shared across **all** timeframes (a zone drawn on 4h is visible on 15m and 5m).

### 1.5 Persistence

Automatically save and restore at least: drawings, drawing coordinates and styles, indicator selections, indicator parameters per timeframe, selected timeframe, chart configuration and workspace layout. A refresh or dashboard restart must not silently erase the workspace. Versioned format with safe handling of corrupted or outdated state.

### 1.6 GSI gauge integration

- The existing large circular sentiment gauge remains the main visual identity.
- The main GSI number stays on its 0–100 scale and continues to represent directional sentiment.
- Add **overbought / neutral / oversold** as a coloured outer ring or arc around the **same** circular gauge.
- Outer colour represents market-exhaustion classification.
- A nearby legend explains every colour.
- **No** second numeric overbought/oversold score, **no** second gauge.
- Directional sentiment and exhaustion classification must be **mathematically independent**.
- The historical 0–40 bucket and the apparent score-42 observation are **not** approved thresholds and must not be used.

### 1.7 GSI history panel

- A historical GSI chart in a separate panel **directly beneath** the candlestick chart.
- It follows the currently selected candlestick timeframe.
- A compact sentiment summary shows all five timeframes (`5m`, `15m`, `1h`, `4h`, `1D`) separately.
- No blending of all timeframe readings into one aggregate number.

### 1.8 Multi-timeframe interpretation

The workspace helps the owner judge whether a short-term bearish move is a real regime change or a pullback inside a bullish market. The normal analysis set is `5m`, `15m`, `1h`, `4h`, with `1D` for context. No fixed hierarchy (higher timeframe always overriding lower) may be imposed. The workspace must make timeframe direction, disagreement, transitions and price structure visible. Price structure comes from the chart; directional context comes from the GSI; interpretation and trading decisions stay with the owner.

---

## 2. Technical investigation: current repository state

### 2.1 Frontend architecture and rendering

| Item | Finding (at `8387acd`) |
|---|---|
| Stack | Python 3.12 standard library, SQLite, vanilla HTML/CSS/JS. No build step, no npm, no CDN, no web fonts. |
| Files | `web/index.html`, `web/styles.css` (883 lines), `web/app.js` (4,485 lines), `web/favicon.svg`. |
| Charts | Hand-written Canvas 2D rendering. `drawGauge()` draws the 0–100 circular gauge from `#gaugeCanvas`. `drawChart()` draws the stacked history line chart (GSI above gold) with tooltip, range presets and drag zoom. |
| State | One in-memory `state` object in `app.js`. **No `localStorage`, `sessionStorage` or `indexedDB` usage anywhere** in `gsi/`, `web/`, `tests/` or `tools/` (grep verified). |
| Static routes | `gsi/server.py` `STATIC_FILES` whitelist: `/`, `/index.html`, `/styles.css`, `/app.js`, `/favicon.svg`; plus `/configs/<active-config>`. |

### 2.2 Price collector and storage

| Item | Finding |
|---|---|
| Provider | Gold-API.com, 8 no-key endpoints (`XAU`, `XAG`, and six `XAU/<CCY>` FX rates). |
| Cadence | Poll at `:15` and `:45` UTC (30-second cadence), 8 sequential GETs spaced 0.25 s. |
| Storage | SQLite `raw_cycles` table stores each raw poll cycle (JSON payload, `received_at`, `completed_at`, `source`, dedupe key); `snapshots` stores per-model evaluations; `outcomes` stores forward outcomes; `meta` holds counters. |
| Observation time | The engine uses `cycle_completed_at` as the observation time and keeps provider `updatedAt` as the source timestamp, with age/skew/future-timestamp quality gates. |
| Mode isolation | Live `runtime/live.sqlite3` and simulated `runtime/simulated.sqlite3` are separate and label-guarded. |

### 2.3 Actual Gold-API payload fields

A stored live cycle (`runtime/live.sqlite3`, latest at inspection) has endpoint payloads like:

```json
{
  "symbol": "XAU",
  "name": "Gold",
  "price": 5219.080635650001,
  "currency": "CAD",
  "currencySymbol": "CA$",
  "exchangeRate": 1.435,
  "updatedAt": "2026-12-25T15:04:12Z",
  "updatedAtReadable": "a few seconds ago"
}
```

The payload contains a **single current price** and an update timestamp. It contains **no open/high/low, no volume, no bid/ask, no trade tape and no OHLC history**. Minute/hour OHLC history is key/premium gated and is not used (documented in `data-sources/source-register.md`).

### 2.4 API and update cadence

- `gsi/server.py` is a `ThreadingHTTPServer` exposing read-only `GET`/`HEAD` routes only: `/api/health`, `/api/dashboard`, `/api/history`, `/api/snapshot`, `/api/evidence`, `/api/export`, `/api/context`, `/api/sources`, `/api/config`, `/api/meta`, `/api/archive/dates`, `/api/archive/day`, `/api/archive/compare`, `/api/archive/export`. All other methods return JSON 405 with `Allow: GET, HEAD`.
- All GET handlers are side-effect free: they do not fetch external data, write caches, resolve outcomes or commit state.
- Data changes only when the collector or an explicit CLI write path runs (about every 30 seconds in live mode).

### 2.5 Content Security Policy and dependency constraints

`gsi/server.py` sends on HTML responses:

```text
default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'
```

Implications for a future chart library:

- It must be served from local `/...` routes under `script-src 'self'`. A CDN is not allowed and would violate project constraints.
- Inline scripts are blocked; inline styles are allowed; no external fonts/images.
- Browser persistence (`localStorage`/`IndexedDB`) is allowed by this CSP (no directive restricts it).
- The library must not rely on `eval` or `new Function` (blocked by `script-src 'self'` without `'unsafe-eval'`). This must be verified at implementation time.

### 2.6 Existing data volume (evidence for historical availability)

Measured from the local, gitignored `runtime/live.sqlite3` on 2026-12-26:

| Measure | Value |
|---|---|
| Raw poll cycles | 3,900 |
| First cycle (UTC) | 2026-12-23T17:12:13.919925Z |
| Last cycle (UTC) | 2026-12-25T15:04:21.576181Z |
| Cycles per UTC day | 2026-12-23: 816 · 2026-12-24: 1,949 · 2026-12-25: 1,135 |
| Gaps > 120 s between cycles | 9 of 3,899 intervals |
| Evaluated snapshots | 6,526 of 7,800 model-snapshot rows (two models) |

The simulated fixture has 600 cycles (300 minutes) on 2026-12-23.

---

## 3. Assessment: what the current data source can actually provide

**Conclusion: the current provider supplies periodic last-price observations only. It does not supply genuine OHLC candles, volume or tick data.**

Consequences:

1. **Candles must be sample-derived.** A candle can be constructed from stored observations inside each UTC bucket. It must be labelled as sample-derived, never as exchange/broker OHLC.
2. **What is preserved:** the observed sequence of prices (first, last, max, min of the samples), the number of samples, sample timestamps and source timestamps.
3. **What is lost:**
   - **True intraperiod high/low:** extremes between polls (up to ~30 s + poll latency) are missed. Real wicks can be shorter than actual market extremes.
   - **True open/close:** the first/last sample is not the exchange bucket open/close; it is the first/last polled snapshot.
   - **Volume and tick count:** not provided. The candle can carry `sample_count` only; `volume` must stay `null` and must not be relabelled as market volume.
   - **Bid/ask and spread:** not provided.
   - **Tick-by-tick movement:** not available; live updates are periodic snapshots.
4. **Provider timestamp nuance:** `updatedAt` has one-second resolution and can repeat when the upstream price has not changed. Bucket assignment should use the existing engine convention (`cycle_completed_at`, when the observation became available to this system) so that chart candles stay causally consistent with GSI snapshots and outcomes (the same effective-availability rule corrected in Step 0A audit MAJOR 7). The provider `updatedAt` is stored as secondary metadata for freshness checks.
5. **Gaps and failures:** failed or stale endpoints are already stored as failed cycles. A bucket with missing samples gets no invented data. Empty buckets are returned as gaps, and low-coverage buckets are flagged.

### 3.1 Proposed derivation rules (design, not implemented)

For `interval = {5m: 300 s, 15m: 900 s, 1h: 3600 s, 4h: 14400 s, 1D: 86400 s}`:

```text
bucket_start = floor_utc(observation_available_time, interval)
bucket_end   = bucket_start + interval
open  = price of the earliest sample in [bucket_start, bucket_end)
close = price of the latest sample in [bucket_start, bucket_end)
high  = max(sample prices in bucket)
low   = min(sample prices in bucket)
sample_count = number of valid gold samples in bucket
volume = null
is_closed = (now_utc >= bucket_end)
```

Quality flags per candle (any can be present):

| Flag | Meaning |
|---|---|
| `partial` | `is_closed` is false (forming candle; updates as new snapshots arrive) |
| `single_sample` | Only one sample in the bucket (`open = high = low = close`) |
| `low_coverage` | `sample_count` below a configurable fraction of nominal samples (~interval / 30 s) |
| `sampling_gap` | Internal gap between consecutive bucket samples above the configured limit (e.g. 120 s) |
| `stale_samples` | One or more samples failed the existing freshness/quality gates |
| `endpoint_errors` | One or more endpoint polls failed in the bucket |
| `simulated` | Candle built from the isolated simulated store |

Recommended quality labels (owner to confirm): `QUALITY_OK`, `LOW_SAMPLE_COVERAGE`, `GAP_DETECTED`, `FORMING`, `NO_DATA_GAP`. The UI badge must always state `SAMPLE-DERIVED OHLC — last-price snapshots, not exchange OHLC` (or equivalent), plus source, last update time and freshness.

### 3.2 How 4-hour and daily history accumulate

- No backfill is permitted or attempted (provider history is key/premium gated; no paid feeds).
- `4h` candles fill one bucket per 4 hours (6 per UTC day). At the measured 3,900 cycles (~2.9 UTC days with gaps) there are at most ~8 completed 4h buckets.
- `1D` candles fill one bucket per UTC day. At measurement: 3 UTC-day buckets (2026-12-23, 2026-12-24, 2026-12-25), each partial because polling started mid-day on 2026-12-23 and stopped at 15:04 UTC on 2026-12-25; only fully polled days become complete daily candles.
- A brand-new installation has **zero** candles until polling starts. First complete `1D` candle needs 24 hours of continuous polling. Daily indicator warm-up (e.g. 26 bars for MACD) therefore needs about 26 days of accumulation.
- A day boundary is UTC midnight (proposed). The existing GSI session classes use U.S. Eastern time buckets; the mismatch must be disclosed on the chart. Alternative "market day" boundaries are an owner decision (existing project has no exchange calendar).

---

## 4. Historical data availability and warm-up limitations (launch view)

Snapshot at design time (local live store):

| Timeframe | Upper bound of completed candles from measured data | Notes |
|---|---|---|
| 5m | ≈ 390 possible buckets (fewer with gaps) | ~32.5 h of samples; good for short intraday view |
| 15m | ≈ 130 possible buckets | ~2 days |
| 1h | ≈ 32 possible buckets | Too short for 26–50 bar indicator ranges |
| 4h | ≈ 8 possible buckets | MACD/ADX/BB/Stochastic unusable until days accumulate |
| 1D | 3 partial UTC-day buckets | No complete daily candle yet; daily indicators unavailable for weeks |

Implications:

- The chart must show honest empty/gap states rather than stretching or interpolating.
- Indicators that lack sufficient closed candles must state `insufficient history (n of k bars)` and not draw values.
- Per-timeframe GSI summary entries may be `UNAVAILABLE`/suppressed during warm-up or gaps; they must not borrow values from another timeframe.
- The simulated fixture is for UI testing only and must remain clearly labelled `SIMULATED`.

---

## 5. Proposed architecture and component boundaries

Design principles: keep the server read-only; keep data, model and presentation separate; keep the existing provider behind a new interface; keep GSI scoring untouched; keep the workspace state in the browser unless the owner approves a server write path.

### 5.1 Architecture diagram

```text
┌──────────────────────────────┐        ┌──────────────────────────────────────┐
│ Gold-API.com (8 endpoints)   │        │ Existing GSI pipeline (UNCHANGED)    │
│ free, no key, ~30 s updates  │        │ collector → raw_cycles → engine →    │
│ last-price snapshots ONLY    │        │ snapshots / outcomes                 │
└──────────────┬───────────────┘        └──────────────────┬───────────────────┘
               │ HTTP (existing 30 s poll)                 │
               ▼                                           │
┌──────────────────────────────────────────────┐           │
│ gsi/collector.py (existing, unchanged)       │           │
│ writes raw_cycles to runtime/live.sqlite3    │           │
└──────────────┬───────────────────────────────┘           │
               │                                           │
               ▼                                           ▼
┌───────────────────────────────────────────────────────────────────────────────┐
│ Market-data provider abstraction (NEW, future implementation)                 │
│                                                                               │
│  MarketDataProvider (interface)                                               │
│   ├─ GoldApiSnapshotProvider   ← reads stored raw_cycles (no new polling)      │
│   └─ CtraderAdapter (FUTURE, design only; never connected here)                │
│                                                                               │
│  Normalizers: PriceObservation · Candle · CandleSeries · Quality · Freshness  │
│  Candle builder: stored observations → sample-derived candles per timeframe    │
└──────────────┬────────────────────────────────────────────────────────────────┘
               │ normalized candles / status / metadata
               ▼
┌──────────────────────────────────────────────┐    ┌───────────────────────────┐
│ Read-only chart API (NEW routes, GET/HEAD)   │    │ Indicator service (NEW)   │
│  /api/market/status                          │    │  pure Python math, standard│
│  /api/market/candles?timeframe=5m|15m|1h|4h|1D│◄───│  indicators, per-request   │
│  /api/indicators?... (standard indicators)   │    │  params, golden-vector test│
│  /api/exhaustion?... (separate classifier)   │    └───────────────────────────┘
└──────────────┬───────────────────────────────┘
               │ JSON (no writes, no external fetch)
               ▼
┌───────────────────────────────────────────────────────────────────────────────┐
│ Browser (web/, NEW chart workspace modules; CSP default-src 'self')            │
│                                                                               │
│  Presentation                                                                 │
│   ├─ Candlestick chart view (vendored chart library adapter)                  │
│   ├─ Drawing overlay (time/price-anchored model: trendline, h-line, rect, zone)│
│   ├─ Indicator panes / overlays                                               │
│   ├─ GSI history panel (follows selected timeframe; separate from chart data)  │
│   ├─ 5-timeframe sentiment summary strip (separate readings, no aggregate)     │
│   └─ GSI hero gauge + outer exhaustion ring + legend (classifier result only)   │
│                                                                               │
│  Domain (client-side, pure modules)                                           │
│   ├─ Workspace store: versioned schema, validation, migration, autosave       │
│   │  (IndexedDB/localStorage namespaced by mode LIVE|SIMULATED)               │
│   └─ Drawing editor: create/select/edit/delete in (time, price) coordinates   │
└───────────────────────────────────────────────────────────────────────────────┘

Data-boundary rules:
  - Candles, observations, indicators and status are read-only API data.
  - GSI readings come from existing GSI endpoints/snapshots, never from candle math.
  - Exhaustion classification reads prices only; GSI engine never reads exhaustion.
  - Drawings/workspace never enter SQLite or archives unless owner approves a write API.
```

### 5.2 Component boundaries (future files)

| Component | Proposed path | Responsibility |
|---|---|---|
| Provider interface | `gsi/marketdata/base.py` | Dataclasses/protocols for observations, candles, capabilities, status, freshness, quality |
| Gold-API adapter | `gsi/marketdata/gold_api.py` | Read stored `raw_cycles`; expose observations/candles; no network calls |
| Candle builder | `gsi/marketdata/candles.py` | UTC bucketing, sample-derived OHLC, flags, gap descriptors, incomplete-candle handling |
| cTrader adapter | `gsi/marketdata/ctrader.py` | **Design placeholder only** (not created/connected in this scope) |
| Indicator engine | `gsi/indicators.py` | Pure standard indicators; deterministic; parameters validated; no I/O |
| Exhaustion classifier | `gsi/exhaustion.py` | Price-only, GSI-independent classification behind a versioned config |
| Chart API handlers | `gsi/server.py` (extend) + `gsi/chart_api.py` | Read-only GET routes for candles/status/indicators/exhaustion; strict validation |
| Frontend chart modules | `web/chart/*.js` | Chart adapter, panes, crosshair, live update, provenance badges |
| Frontend drawing layer | `web/chart/drawings.js` | Coordinate conversion, hit-testing, editing, cross-timeframe rendering |
| Frontend workspace store | `web/workspace.js` | Versioned persistence, validation, migration, corruption recovery, export/import |
| GSI panel + gauge ring | `web/app.js` (extend) | History panel under chart, 5-timeframe summary, outer gauge ring + legend |
| Vendored chart library | `web/vendor/lightweight-charts/` | Pinned standalone bundle + LICENSE + NOTICE + hash record |

Server-side candle/indicator/exhaustion computation is recommended because the project has a Python test suite and no JavaScript test runner; the pure functions become testable with existing pytest infrastructure. The browser stays a renderer plus interaction/state layer. Trade-off: each indicator parameter change makes a small local GET instead of an instant client recompute; acceptable for a local single-user server (see §12).

---

## 6. Data-provider interface and normalized candle model

### 6.1 Interface (language-neutral description; Python protocol recommended)

```text
MarketDataProvider
  provider_id                  : str
  capabilities()               -> ProviderCapabilities
  connection_status()          -> ConnectionStatus
  list_symbols()               -> [SymbolInfo]
  latest_observation(symbol)   -> PriceObservation | None
  get_observations(symbol, start_utc, end_utc, limit) -> ObservationPage
  get_candles(symbol, timeframe, start_utc, end_utc, limit) -> CandleSeries
```

`ProviderCapabilities`:

```json
{
  "provider_id": "gold-api-snapshot-store",
  "symbol": "XAUUSD",
  "supports_live_observations": true,
  "supports_historical_ohlc": false,
  "supports_volume": false,
  "supports_tick": false,
  "supports_bid_ask": false,
  "observation_cadence_seconds": 30,
  "update_mechanism": "polled_snapshots",
  "bar_basis": "periodic_last_price_snapshots",
  "source_class": "sample-derived",
  "timeframes_supported": ["5m", "15m", "1h", "4h", "1D"],
  "provenance": "DERIVED_FROM_STORED_POLL_SNAPSHOTS",
  "notes": "Aggregator of unnamed upstream providers; not exchange-level data."
}
```

`ConnectionStatus`:

```json
{
  "provider_id": "gold-api-snapshot-store",
  "state": "CONNECTED",
  "state_values": ["CONNECTED", "DEGRADED", "STALE", "DISCONNECTED", "UNAVAILABLE", "SIMULATED"],
  "last_attempt_utc": "2026-12-25T15:04:15Z",
  "last_success_utc": "2026-12-25T15:04:21Z",
  "consecutive_failures": 0,
  "last_error": null,
  "freshness_seconds": 6.0,
  "freshness_limit_seconds": 90,
  "data_mode": "LIVE"
}
```

### 6.2 Normalized models

**PriceObservation**

| Field | Type | Notes |
|---|---|---|
| `symbol` | string | `XAUUSD` |
| `observation_time_utc` | ISO-8601 UTC | Effective availability time (`cycle_completed_at`) |
| `source_time_utc` | ISO-8601 UTC or null | Provider `updatedAt` |
| `price` | number | Last-price snapshot |
| `bid`, `ask` | number or null | Null for Gold-API |
| `source_id` | string | e.g. `gold-api.com:price/XAU` |
| `provenance` | string | `LIVE_SNAPSHOT` / `HISTORICAL_STORED` / `SIMULATED` |
| `quality` | object | `{ok, flags[], source_age_seconds}` |

**Candle**

| Field | Type | Notes |
|---|---|---|
| `symbol` | string | `XAUUSD` |
| `timeframe` | enum | `5m`, `15m`, `1h`, `4h`, `1D` only |
| `bucket_start_utc`, `bucket_end_utc` | ISO-8601 UTC | UTC-aligned |
| `open`, `high`, `low`, `close` | number | Sample-derived |
| `sample_count` | integer | Number of valid observations used |
| `volume` | null | Not provided; never fabricated |
| `bar_basis` | string | `periodic_last_price_snapshots` |
| `source_class` | string | `sample-derived` |
| `is_exchange_ohlc` | boolean | Always `false` for Gold-API |
| `is_closed` | boolean | False for the forming candle |
| `source_id`, `provenance` | string | Source identity and mode |
| `quality` | object | `{flags[], sample_count, nominal_samples, coverage, max_gap_seconds, first_sample_utc, last_sample_utc}` |

**CandleSeries**

| Field | Type | Notes |
|---|---|---|
| `schema_version` | string | e.g. `gsi.chart-candles/0.1` |
| `symbol`, `timeframe` | string | Requested series |
| `source_id`, `provider_id`, `bar_basis`, `source_class` | string | Provenance |
| `generated_at` | ISO-8601 UTC | |
| `candles` | [Candle] | Ascending bucket time; closed buckets |
| `forming_candle` | Candle or null | Current incomplete bucket |
| `gaps` | [Gap] | `{start_utc, end_utc, buckets_missing}` — never filled |
| `quality_summary` | object | Counts, gap count, coverage stats |
| `freshness` | object | Age, limit, state |
| `warnings` | [string] | e.g. sample-derived disclosure, short history |

**Missing / incomplete handling rules (normative for future implementation):**

1. Never interpolate, forward-fill or invent a candle.
2. Empty buckets are omitted from `candles` and described in `gaps`; the chart renders empty space.
3. The current bucket is `forming_candle` with `is_closed=false`, `partial` flag, updated on refresh.
4. Indicators use closed candles; a value for the forming candle may be shown only when explicitly marked provisional.
5. All timeframes outside the five-value enum are rejected with HTTP 400, including tick formats.
6. Every response carries source identity, `bar_basis`, freshness and quality metadata so the UI can label them without extra state.

### 6.3 Future cTrader adapter (architectural only)

A future `CtraderAdapter` would implement the same interface and map true broker quotes/candles into the same normalized models, with its own `source_class` (e.g. `broker-ohlc`), source identity, licensing notes and freshness rules. Conditions before any such work: separate explicit owner approval, broker/terms review, credentials handled outside the repository, no trading/execution code. **Not implemented, not connected, no credentials or OAuth in this scope.**

---

## 7. Chart library comparison and recommendation

Evaluated against the required features (candlestick, five timeframes, pan/zoom, crosshair, indicators, drawings, persistence, local bundling under strict CSP, licence for a public repository).

| Option | Licence / attribution | Candlesticks, pan/zoom, crosshair | Indicators | Drawings | Bundling / CSP | Verdict |
|---|---|---|---|---|---|---|
| **TradingView Lightweight Charts v5** | Apache-2.0. Requires “attribution notice” from NOTICE + link to tradingview.com on a public page (or `attributionLogo` on the chart). | Yes: candlestick/bar/line series, canvas rendering, pan/zoom, crosshair, time/price scales, v5 panes, price lines. | None built in; examples exist. We implement indicators ourselves. | Primitives (series/pane custom drawing) exist; drawing tools/editing built by us. | Single standalone JS bundle can be vendored locally and served from `/...` (`script-src 'self'`). No eval expected; verify. No CDN. | **Recommended** |
| **KLineChart v10** | Apache-2.0, no on-screen credit required. | Yes: candles, pan/zoom, crosshair, panes. | 27 built-in indicators (MA/EMA/SMA/BOLL/MACD/RSI/KDJ/DMI etc.), configurable defaults. | 16 built-in overlays incl. straight/segment/price lines; rectangle/zone as custom overlays. | Zero-dependency standalone bundle; local vendoring possible. | Strong alternative if built-in indicators/drawings preferred |
| **Apache ECharts 6** | Apache-2.0 + NOTICE. | `candlestick` series, dataZoom, axisPointer; grid panes. | No built-in standard indicators. | `graphic`/`brush`/markLine; drawing persistence custom. | Large general-purpose library; modular build possible; local vendoring possible. | Workable but heavier and more custom glue |
| **uPlot** | MIT. | OHLC bars (not true candle bodies); zoom/pan. | None. | None. | Very small; local vendoring. | Not suitable without custom candle rendering |
| **Chart.js + chartjs-chart-financial** | MIT (both). | Candlestick plugin; zoom/pan via extra plugin. | None. | None. | Local vendoring. | Less suited for dense financial interaction |
| **TradingView Advanced Charts / Charting Library** | Proprietary “FreeAdvancedChartsAgreement”: not redistributable; prohibited in public code repositories (§2.5(a)); free-offering-only, not for private/internal use (§2.4). | Full pro chart features. | Built-in. | Built-in. | Cannot be vendored in this public repository. | **Rejected (licensing)** |
| **Highcharts Stock** | Commercial/proprietary licensing. | Full. | Built-in. | Built-in. | Licence dependency; not open source. | Not selected |
| **Extend existing custom Canvas 2D** | No third-party dependency or attribution. | Must build candles, pan/zoom, crosshair, scales, panes. | Must build all. | Must build all. | Fully compatible by construction. | **Fallback**; highest build and QA cost |

### Recommendation

**Use TradingView Lightweight Charts v5, pinned and vendored locally under `web/vendor/lightweight-charts/`, combined with our own pure-Python standard-indicator engine and our own drawing/workspace model.**

Why:

1. It gives the hardest-to-build interaction layer (fast canvas candles, pan/zoom, crosshair, scales, panes, price lines) with a small, mature, locally bundleable dependency and a permissive licence compatible with this public repository.
2. It has **no** built-in indicators or drawing tools, which sounds like a drawback but fits the requirements better: indicator definitions stay standard, transparent, documented, per-timeframe and unit-tested in our Python code; drawings use our own canonical time/price model instead of a library-specific format, so cross-timeframe sharing and versioned persistence are under our control.
3. Local bundling keeps the strict CSP (`script-src 'self'`, `connect-src 'self'`), no CDN, no npm/build step. Add the library `LICENSE` and `NOTICE`, show the required TradingView attribution notice and link (or enable `attributionLogo`), and record the pinned version and SHA-256 in `web/vendor/lightweight-charts/VENDOR.md`.
4. KLineChart is the main alternative if the owner prefers built-in indicators and drawing overlays. Trade-offs: its indicator math/defaults (e.g. DMI instead of ADX, KDJ instead of Stochastic) must be reconciled with standard definitions; its drawing/overlay persistence needs conversion into our workspace schema; and its CSS/styling footprint needs review. It still requires custom rectangle/zone overlays.

Conditions at implementation time (Phase 2 gate): verify the exact pinned release supports CSP without `eval`, verify licence text and attribution placement, and benchmark rendering with the largest expected series (see §12).

### Decision to verify before adoption: is a vendored third-party JS file acceptable?

The current project is deliberately dependency-free in the browser (`web/app.js` only). Vendoring one pinned, audited, Apache-2.0 chart library is a deliberate, contained exception; the fallback (custom Canvas) avoids it entirely at higher implementation cost. **Owner decision required (§16).**

---

## 8. Indicator architecture

### 8.1 Scope and defaults

| Group | Indicator | Pane | Proposed default parameters (starting points, not advice) |
|---|---|---|---|
| Trend | SMA | Price overlay | period 20 |
| Trend | EMA | Price overlay | period 50 |
| Trend | MACD | Separate pane | fast 12, slow 26, signal 9 (line, signal line, histogram) |
| Trend | ADX | Separate pane | period 14, with +DI and −DI (Wilder smoothing) |
| Momentum | RSI | Separate pane | period 14 (Wilder smoothing) |
| Momentum | Stochastic | Separate pane | %K 14, %K smoothing 3, %D 3 |
| Volatility | ATR | Separate pane | period 14 (Wilder smoothing) |
| Volatility | Bollinger Bands | Price overlay | period 20, standard deviations 2 (middle, upper, lower) |

These are conventional defaults only. Every parameter is editable, every indicator is removable, and every instance is independently configured per timeframe. The UI must say defaults are conventional starting points, not recommendations.

### 8.2 Architecture

- One pure module `gsi/indicators.py`: input is an ascending list of closed candles plus validated parameters; output is `{series, warmup_required, computed_count, status, algorithm_version}`. No I/O, no globals, deterministic, finite-number checks.
- Pure Python standard library only (matches project constraint). Every indicator has hand-verified golden-vector tests (including flat data, zero-range data, short series, numeric edge cases) and standard definitions documented in the spec.
- Server endpoint (`GET /api/indicators`): accepts `symbol`, `timeframe` (restricted to the five values), indicator specs (type + parameters per instance), and range/limit. It computes from the same candle series as the chart and returns arrays aligned to candle bucket starts, plus per-indicator status (`OK`, `INSUFFICIENT_HISTORY`, `INVALID_PARAMS`) and warm-up counts. Read-only GET, validated, bounded input size, HTTP 400 on unknown indicator/parameter/timeframe.
- Why server-side: testable in pytest, single implementation shared with future exports, no duplicate JS math, no JS test toolchain needed. The chart client caches the last response per `(timeframe, params, data_generation)` and refetches on change (debounced). Indicator computation only reads closed candles; a provisional last point may be computed from the forming candle only if flagged `provisional: true` and labelled.
- The indicator service is isolated from GSI scoring: `gsi/engine.py` and model configs are not imported or changed. Indicator parameter defaults are chart-workspace settings and must not be described as trading recommendations.

---

## 9. Drawing and persistence architecture

### 9.1 Canonical drawing model (library-independent)

Coordinates are stored as **absolute UTC time (epoch ms) and price**, never as pixel positions or bar indices, so drawings survive timeframe switches, zoom/pan, reloads and new candle data.

```json
{
  "schema_version": 1,
  "drawings": [
    {
      "id": "dr_01J...",
      "type": "trendline",
      "symbol": "XAUUSD",
      "anchors": [
        {"time_ms": 1798039200000, "price": 5120.4},
        {"time_ms": 1798042800000, "price": 5182.75}
      ],
      "extend": {"left": false, "right": false},
      "style": {"color": "#e8b44a", "width": 1.5, "dash": [], "fill_opacity": 0.0},
      "label": "Fri high break",
      "z": 10,
      "created_at": "2026-12-26T10:00:00Z",
      "updated_at": "2026-12-26T10:00:00Z"
    },
    {
      "id": "dr_01J...",
      "type": "horizontal_line",
      "anchors": [{"time_ms": null, "price": 5219.08}],
      "style": {"color": "#6cb6ff", "width": 1.5, "dash": [6, 4]},
      "label": "Resistance",
      "z": 11
    },
    {
      "id": "dr_01J...",
      "type": "rectangle",
      "anchors": [
        {"time_ms": 1798020000000, "price": 5150.0},
        {"time_ms": 1798040000000, "price": 5220.0}
      ],
      "style": {"color": "#c4a1ff", "width": 1.2, "fill_opacity": 0.12},
      "label": "Range box",
      "z": 12
    },
    {
      "id": "dr_01J...",
      "type": "support_resistance_zone",
      "anchors": [
        {"time_ms": null, "price": 5170.0},
        {"time_ms": null, "price": 5185.0}
      ],
      "style": {"color": "#3ecf96", "width": 1.0, "fill_opacity": 0.15},
      "label": "Support zone",
      "z": 13
    }
  ]
}
```

Definitions:

- `trendline`: two time/price anchors.
- `horizontal_line`: one price; time is not required.
- `rectangle`: two time/price corners (time bounds + price bounds).
- `support_resistance_zone`: a price band (optionally with time bounds); rendered as a horizontal zone across the visible time range when time anchors are null or wider than the viewport.

### 9.2 Timeframe switching and history navigation

- Drawings are projected on every timeframe with `time_ms → chart time coordinate` and `price → price coordinate`. No conversion or copy per timeframe; one drawing set is the source of truth.
- A 4h resistance zone stays visible on 15m/5m at the same price; its time extent, if any, maps to the exact timestamps, not to bar indices.
- If a drawing intersects the visible time/price range, it renders (clipped to the viewport as needed). If both anchors and the shape are completely outside the visible range, it simply does not render; coordinates are unchanged.
- Coarser timeframes (e.g. 1D) map intraday timestamps to exact positions inside daily bars; a narrow intraday drawing may become tiny on 1D. It is not snapped or stretched. Owner can zoom or use a finer timeframe.
- Panning/zooming changes only the viewport, never drawing coordinates.
- Optional magnet/snap-to-OHLC is **off** by default so stored coordinates remain exact; if offered later it is an explicit toggle.
- Editing: select drawing → drag anchor/handle → update canonical coordinates → autosave. Delete and style edits likewise.

### 9.3 Persistence design

**Storage location (recommendation): browser-local persistence** (`IndexedDB` primary, with a small synchronous `localStorage` mirror for the last-known-good workspace), namespaced by data mode:

- `gsi.workspace.v1:LIVE`
- `gsi.workspace.v1:SIMULATED`

This preserves the server's read-only API and CSP. A server-side store would require new write routes, CSRF/auth consideration and a decision about the prototype remaining read-only; it is listed as an owner decision.

**Versioned envelope:**

```json
{
  "schema_version": 1,
  "app": "gsi-chart-workspace",
  "mode": "LIVE",
  "revision": 42,
  "saved_at": "2026-12-26T10:05:00Z",
  "chart": {
    "symbol": "XAUUSD",
    "timeframe": "15m",
    "visible_range": {"from_ms": 1798020000000, "to_ms": 1798042800000},
    "price_scale": {"auto": true},
    "pane_layout": {"price_ratio": 0.62, "indicator_ratio": 0.38}
  },
  "indicators": {
    "5m": [
      {"id": "ind_sma_1", "type": "sma", "pane": "price", "visible": true, "params": {"period": 20}, "style": {"color": "#e8b44a"}},
      {"id": "ind_rsi_1", "type": "rsi", "pane": "separate", "visible": true, "params": {"period": 14}, "style": {}}
    ],
    "15m": [], "1h": [], "4h": [], "1D": []
  },
  "drawings": [],
  "ui": {"grid_columns": 1, "last_section": "chart-workspace", "tool": "select"}
}
```

Persistence content: drawings, drawing coordinates and styles, indicator selections and per-timeframe parameters, selected timeframe, chart configuration and workspace layout. Excluded: credentials, raw market data (always fetched fresh from the API), transient drag/hover state.

**Robustness rules:**

1. **Validate before use:** schema type checks, allowed timeframe/indicator/drawing-type enumerations, finite numbers, coordinate bounds, count/size caps (e.g. max 2,000 drawings, 100 indicators, 2 MB workspace). Invalid entries are reported and skipped, never silently deleted without a visible message.
2. **Version migration:** `schema_version` is mandatory. A migration chain (`v1 → v2 → …`) runs on load. A workspace from a **newer** unknown version is not loaded or overwritten; it is preserved under a quarantine key and the user is told.
3. **Corruption handling:** if parsing/validation fails, try the last-known-good backup key; if that also fails, copy the raw payload to a quarantine key (`gsi.workspace.corrupt.<timestamp>`) and start with an empty workspace **with an explicit banner**; never silently erase stored data.
4. **Atomic writes:** write to a temporary key/record, then swap the active record; keep the previous good envelope as backup. Debounce autosave (e.g. 300–500 ms) and also save on `visibilitychange`/`pagehide`. Do not save during initial load.
5. **Quota/failure handling:** storage quota or write errors display a visible warning and offer workspace JSON export.
6. **Export/import:** download and upload a JSON file with the same versioned envelope (validated on import, no HTML/script execution; labels rendered as text). This is the manual backup/migration path across browsers or machines.
7. **Mode isolation:** LIVE and SIMULATED workspaces are separate; a simulated fixture never inherits live drawings or settings.

---

## 10. GSI gauge and exhaustion-ring design

### 10.1 Gauge change (visual)

Keep the existing `drawGauge()` main 0–100 arc, tick marks, centre number, direction label and caption as the primary reading. Add:

- An **outer ring band** around the same circular gauge (concentric, separated by a small visual gap), coloured by the exhaustion class of the current reading.
- A **nearby legend** that names each colour and category: `OVERBOUGHT`, `NEUTRAL`, `OVERSOLD`, plus a note that this is an exhaustion classification separate from the directional GSI number, and (if applicable) a distinct style for `INSUFFICIENT DATA` / `NOT CONFIGURED`.
- A short text label (e.g. `Exhaustion: Neutral — separate from direction`) without any number.
- **No** second numeric score, no second gauge, no needle on the outer ring.

Suggested distinct palette (to avoid confusion with the red→green directional arc): overbought = amber/orange, neutral = muted slate, oversold = blue/violet. Final colours are a styling detail; the legend must list and explain every colour, and colours must not rely on colour alone (include text label and accessible `aria-label`).

### 10.2 Independence from the GSI score (mathematical and code-level)

- The exhaustion classifier `gsi/exhaustion.py` takes **price observations and its own configuration only**. It must not read `snapshots`, GSI scores, weights, factors or smoothing state. `gsi/engine.py` must not import or read the classifier.
- Result object:

```json
{
  "schema_version": "gsi.exhaustion/0.1",
  "symbol": "XAUUSD",
  "state": "NEUTRAL",
  "state_values": ["OVERBOUGHT", "NEUTRAL", "OVERSOLD", "INSUFFICIENT_DATA", "NOT_CONFIGURED"],
  "method": "…",
  "method_version": "…",
  "config_id": "gsi-exhaustion@<version>",
  "config_sha256": "…",
  "inputs": {"…": "…"},
  "classification_status": "PROVISIONAL_UNVALIDATED",
  "computed_at": "2026-12-26T10:00:00Z",
  "data_freshness": {"age_seconds": 12.0, "limit_seconds": 90},
  "disclosure": "Exhaustion classification is separate from directional GSI and is not a trading signal."
}
```

- Configuration is a separate versioned JSON config (`configs/gsi-exhaustion@<version>.json`) with explicit thresholds, method description, `status: "PROVISIONAL_UNVALIDATED"` and a `research_basis` note stating it is **not** derived from the legacy 0–40 bucket or the score-42 observation.
- Candidate method (proposal only, **thresholds not approved**): a price-only stretch measure, e.g. the robust z-score or percentile of the current gold price versus a rolling mean (or the recent return normalised by ATR over a fixed window), classified with two owner-approved cut points. Whatever method is chosen, it must be documented, versioned, tested, and computed from price data independent of GSI.
- Until the owner approves a classifier and its thresholds, the implementation must show the outer ring in a neutral `NOT_CONFIGURED`/`INSUFFICIENT_DATA` state with an explanatory legend, rather than inventing categories.
- Tests will assert independence: changing GSI inputs/weights/scores cannot change the exhaustion state; changing price inputs cannot change the GSI score; the classifier has no GSI imports.
- Historical legacy findings: the committed `gold-history-analysis` package and the `gold-step0a-research/` package (gold-only offline audit and momentum research, **0 GO / 13 NO-GO**) are marked legacy/unvalidated and must not be used as evidence for thresholds. The `gold-step0a-research/` holdout (2023-01-01 to 2026-09-07) is consumed and must not be reused for tuning or threshold selection. Known audit concerns (session-normalisation mismatch against the current pooled baseline, approximate interval returns, possible causality timing leakage in the Tick50-to-5-minute aggregation, missing original raw inputs) remain. No threshold selection or validation may reuse them.

---

## 11. Multi-timeframe dashboard layout

### 11.1 Proposed section structure

New navigation section **Charting workspace** (owner-facing), keeping existing sections intact:

```text
┌─ Charting workspace ───────────────────────────────────────────────────────┐
│ [5m] [15m] [1h] [4h] [1D]   Indicators ▾   Drawings ▾   Zoom reset         │
│ Source: Gold-API.com · SAMPLE-DERIVED OHLC · Updated 12 s ago · LIVE       │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                            │
│                     XAUUSD candlestick chart                               │
│        (price structure, overlays: SMA/EMA/BOLL, drawings, crosshair)      │
│                                                                            │
│  ── separate indicator panel(s): MACD / RSI / ADX / Stochastic / ATR ──    │
├────────────────────────────────────────────────────────────────────────────┤
│  GSI history panel (follows selected timeframe; aligned time axis)         │
│  ── GSI composite vs baseline, suppression bands, gaps not filled ──       │
├────────────────────────────────────────────────────────────────────────────┤
│  Sentiment by timeframe (separate readings — no aggregate number)          │
│  5m: 47.2 Bearish · 15m: 44.8 Bearish · 1h: 56.1 Bullish ·                 │
│  4h: 61.4 Bullish · 1D: 58.0 Bullish   (each with timestamp/freshness)     │
└────────────────────────────────────────────────────────────────────────────┘
```

### 11.2 GSI history panel

- Placed **directly beneath** the candlestick chart as its own panel with its own canvas/axes.
- **Follows the selected candlestick timeframe** (one of the five).
- Data source: existing GSI snapshots (smoothed and raw), viewed on the selected bucket grid. Display rule (proposed): for each bucket, show the **last valid evaluated smoothed GSI** in that bucket, with the original snapshot timestamp in the tooltip and a count of observations in the bucket; suppressed buckets show a suppression band/marker and no value. This is downsampling of existing readings for display, not a new GSI computation and not blending across timeframes.
- Tooltip and labels state the original 30-second observation timestamps; gaps and suppressed readings are never interpolated.
- The existing `#history` section and historical archive remain unchanged.

### 11.3 Five-timeframe summary strip

- Five separate cards/labels: `5m`, `15m`, `1h`, `4h`, `1D`.
- Each shows its own latest available direction reading for gold (the existing composite GSI smoothed value and direction label), the timestamp of that reading, its age/freshness, and a direction transition marker versus the prior bucket if available.
- Explicitly **not** averaged, weighted or merged into one aggregate number. If a timeframe has no fresh usable reading, show `UNAVAILABLE`/`SUPPRESSED` with reason; never borrow another timeframe.
- A disagreement indicator (text/icon, not a score) highlights when the five timeframes differ, supporting the owner's interpretation without imposing a hierarchy.

### 11.4 Interpretation helpers (display only)

- Price structure comes from the chart and the owner's drawings (e.g. a 4h resistance zone visible on all timeframes).
- GSI context shows each timeframe's direction, transitions and disagreement.
- The UI includes a neutral note: no fixed timeframe hierarchy is assumed; the owner interprets the market and makes decisions. No trading signals or recommendations.

---

## 12. Security and dependency considerations

| Area | Requirement |
|---|---|
| CSP | Keep `default-src 'self'`; no CDN, no external fonts/images/scripts; verify the vendored library works without `'unsafe-eval'`; any CSP change needs explicit review. |
| Static serving | Add vendored asset paths explicitly to the static whitelist (no directory traversal, correct content types). |
| Third-party code | Pin exact version; vendor unmodified production bundle; include `LICENSE` + `NOTICE`; record version, source URL and SHA-256 in `VENDOR.md`; include the required TradingView attribution notice/link. |
| Read-only API | New chart/indicator/exhaustion routes are `GET`/`HEAD` only, side-effect free, no external fetch, no writes, consistent security headers and `Cache-Control: no-store`. Unsupported methods stay 405. |
| Input validation | Strict allow-list: symbol, timeframe enum (five values only), indicator types/parameter ranges, numeric bounds, request size/limits. Reject unknown query parameters or invalid values with JSON 400. |
| Workspace data | Treat imported/localStorage data as untrusted: schema validation, length/type limits, labels rendered via `textContent` (never HTML), no URLs/scripts accepted in drawing fields; no secrets stored. |
| XSS | Any drawing labels, indicator names and provenance text are escaped; no `innerHTML` with user data. |
| Persistence | Browser-local only; no server-side write endpoint added unless owner explicitly approves it. Quarantine corrupted data rather than deleting it. |
| Data licensing | Gold-API terms stay as already recorded; no paid/keyed/historical endpoint; serialized candles carry disclosure that they are sample-derived, not exchange OHLC and not for redistribution as exchange data. |
| Scope guards | No cTrader code, credentials, OAuth, trading or order execution; no new provider; no broker data. |

---

## 13. Performance considerations

| Area | Assessment / design rule |
|---|---|
| Data volume | Live polling yields 2,880 cycles/day. After 30 days: ~86,400 observations → 8,640 5m candles, 2,880 15m, 720 1h, 180 4h, 30 1D. After one year: ~105k 5m candles max. |
| Server aggregation | Build candles from `raw_cycles` ordered by `completed_at` (indexed). Cache per `(mode, symbol, timeframe, generation)` using the existing generation-counter cache pattern; on a new cycle, update only the forming bucket/tail. Bound response size (e.g. default last 2,000 candles, max 10,000; older range via `from`/`to` paging). Reject oversized requests. |
| Indicator computation | Pure Python over closed candles; linear O(n) per indicator; typical request is a few hundred to a few thousand bars, so sub-millisecond-to-few-milliseconds work. Cache per `(timeframe, params, generation)`. Request extra pre-roll bars before the visible range so values are correct at the left edge. |
| Browser rendering | Vendor library renders on canvas; cap visible candles (e.g. ≤ 2,000–3,000 bars) with pan/zoom; redraw only on new data/view change. Five timeframes are separate views (only one shown at a time); no simultaneous five-chart rendering. |
| Live updates | Follow the existing collector cadence (~30 s): the workbook refreshes from `/api/market/candles` and `/api/indicators` on the existing dashboard refresh timer or visibility change. **No extra provider polling.** No tick claim. |
| Indicator panels | Only visible/enabled indicators are requested and rendered; separate panes resized with the chart container; no hidden computation loops. |
| Persistence | Workspace JSON is small (drawings/indicators/settings typically well under 1 MB); debounced writes; IndexedDB transactions; avoid saving on every mouse move. |
| Performance validation | Phase 6 benchmark with synthetic long series (e.g. 50,000 candles server-side, 5,000 visible bars client-side, 5 indicators) and record timings before claiming acceptable performance. Current design does not claim measured chart performance. |

---

## 14. Testing strategy

1. **Unit tests (pytest, temp SQLite, no network):**
   - Candle builder: UTC bucket boundaries for each timeframe; open/high/low/close selection; single-sample, empty bucket, gap descriptor, forming candle, duplicate/out-of-order samples, stale/failed samples, `sample-derived` labels, rejection of tick/unsupported timeframes.
   - Provider interface: contract conformance for the Gold-API adapter (status, capabilities, freshness, observation/candle shapes); adapter never makes network calls.
   - Indicators: hand-computed golden vectors; warm-up counts; parameter validation; flat/zero-range/short series; per-timeframe parameter independence; removability; finite outputs.
   - Exhaustion classifier: independent of GSI (no GSI imports; changed GSI cannot move the state); states incl. `INSUFFICIENT_DATA`/`NOT_CONFIGURED`; config hash; no legacy threshold constants.
   - Workspace: schema validation, version migration, future-version quarantine, corrupt-data fallback, backup, caps, mode isolation (testable as pure-JS if extracted, or via browser checks).
   - API: GET/HEAD only; 405 for other methods; invalid query 400; response headings/security headers; CSP string; response includes provenance/freshness/quality metadata; read-only side-effect check (no DB writes on GET).
   - Static assets: vendored file present, pinned hash recorded, licence/notice present.
   - Regression: existing full suite must remain green; no changes to `gsi/engine.py`, model configs, outcomes or evidence logic.
2. **Browser checks (existing headless-Chrome tooling, against simulated fixture and live server):**
   - Timeframe buttons show exactly the five required timeframes; switching updates candles, indicators, drawings and GSI panel.
   - Crosshair shows price/time; zoom/pan work; forming candle updates.
   - Provenance/freshness/quality badges visible; sample-derived disclosure visible.
   - Add/configure/remove indicators per timeframe; overlays vs separate panels correct.
   - Create/edit/delete each drawing type; drawing persists across reload and appears on another timeframe; workspace restores after reload and server restart.
   - Corrupted workspace test (inject invalid payload into storage) shows warning and does not silently lose data.
   - GSI panel sits directly under the chart and follows the timeframe; 5-timeframe summary shows five separate readings, no aggregate; gauge ring and legend present with no second numeric score.
   - No console errors, no horizontal overflow; screenshots for the report.
3. **Documentation/validation in this task (already run, see report):** full existing pytest suite (unchanged code), `git diff --check`, link/path checks for this document.
4. **Not claimed:** no chart implementation tests exist yet because nothing is implemented.

---

## 15. Phased implementation plan (all phases require owner approval; none started)

| Phase | Deliverable | Key outputs | Exit gate |
|---|---|---|---|
| **0 (this task)** | Design proposal | `specifications/charting-workspace.md`, ROADMAP entry, dated report | Independent adversarial audit + owner approval of design and §16 decisions |
| **Phase 1** | Data layer | Provider interface, Gold-API snapshot adapter over `raw_cycles`, candle builder, read-only `/api/market/status` and `/api/market/candles`, provenance/freshness/quality payloads, unit tests | API contract tests pass; no scoring files changed; owner reviews sample responses |
| **Phase 2** | Candlestick workspace UI | Vendored pinned chart library (licence/attribution verified), five timeframes, live updates at existing cadence, zoom/pan/crosshair, price/time inspection, source/freshness/quality labels | Browser checks and screenshots; CSP clean |
| **Phase 3** | Indicators | Pure-Python indicator engine, read-only `/api/indicators`, UI add/configure/remove per timeframe, overlays and separate panes, golden-vector tests | Indicator tests pass; defaults documented as non-recommendations |
| **Phase 4** | Drawings + persistence | Four drawing tools, canonical time/price model, cross-timeframe rendering, versioned browser workspace store with corruption/migration handling, export/import | Reload/restart persistence and cross-timeframe browser checks |
| **Phase 5** | GSI integration | Outer exhaustion ring + legend with owner-approved classifier/thresholds (or explicit not-configured state), GSI history panel below the chart following timeframe, five-timeframe summary strip | Independence tests pass; legend covers every colour; no aggregate number |
| **Phase 6** | Hardening & delivery | Performance measurement, accessibility, docs/README/spec updates, browser QA, dated report | Independent adversarial audit before milestone acceptance |

Each phase ships with tests, updated docs, a dated report, no changes to production GSI scoring, and no new data sources. No phase may start until Phase 0 is approved in writing.

---

## 16. Explicit decisions requiring owner approval

1. **Design approval and permission to start Phase 1.** This document is a proposal only.
2. **Chart library choice:** vendored TradingView Lightweight Charts v5 (Apache-2.0 + required attribution notice/link) with our own indicator and drawing layers — or prefer KLineChart (built-in indicators/overlays), or stay dependency-free with custom Canvas. This decides whether a third-party file enters `web/vendor/`.
3. **Exhaustion classifier and thresholds:** the method and numeric cut points for OVERBOUGHT / NEUTRAL / OVERSOLD are not approved. Owner must approve a classifier (price-only, independent of GSI) and thresholds, or explicitly accept an unconfigured ring until then. Legacy 0–40/score-42 values must not be used.
4. **Candle semantics:** confirm UTC bucket boundaries, observation time = `cycle_completed_at` (existing causal convention), sample-derived OHLC labels, `volume: null`, and the quality-flag thresholds (e.g. low-coverage fraction, sampling-gap limit, minimum samples for a usable candle).
5. **Gap display and "usable" candle policy:** confirm that empty buckets are empty space (never filled) and whether low-quality candles should be hidden, dimmed, or shown with a warning by default.
6. **Persistence location:** confirm browser-local persistence (IndexedDB/localStorage, mode-namespaced) with JSON export/import, or require server-side persistence (which needs a new write API, CSRF/auth review and changes to the read-only server posture).
7. **Per-timeframe GSI reading and GSI panel downsampling:** confirm that the summary and the GSI panel use the last valid stored reading per bucket/timeframe (with timestamp) and never blend timeframes or compute a new GSI per timeframe.
8. **Indicator defaults and computation side:** confirm the conventional default parameters in §8.1 and the server-side pure-Python indicator service (vs client-side JS computation).
9. **Daily boundary:** UTC day (proposed, consistent with the existing system) vs another market-day definition (would need an exchange/holiday calendar, currently absent).
10. **Scope boundary for the next stage:** written approval of a bounded phase (e.g. Phase 1 only) with explicit non-goals; GSI v1.0 and Step 0B remain separate approvals.

---

## 17. Risks, limitations and unresolved questions

### 17.1 Risks and limitations

- **Approximate candles by nature:** every candle is sample-derived from ~30-second last-price snapshots. Highs/lows can miss true extremes; opens/closes are first/last samples; no volume, bid/ask or tick data. Must stay labelled everywhere.
- **Very limited history at launch:** 3 UTC days of live samples; 4h has ~8 candles and 1D has 3 partial candles. High-timeframe indicators and daily history only accumulate with time; no backfill is allowed.
- **Sampling gaps:** the live store already has 9 gaps > 120 s in ~3,900 intervals; failed polls or downtime produce flagged candles and empty buckets. Indicator values across gaps depend on available bars.
- **Single provider risk:** Gold-API is an aggregator with unnamed upstreams (~30 s updates). Freshness/skew gates help but source risk stays. The cTrader adapter is future-only and unvalidated.
- **Indicator parameter sensitivity:** defaults are conventional only; no parameter set is validated for this market or claimed profitable. Very small bar counts make indicator values unstable.
- **Exhaustion classification:** method and thresholds are unapproved; without approval the ring is unconfigured; legacy research cannot be used to choose thresholds.
- **Library risk:** Lightweight Charts v5 API/attribution/bundling must be verified under CSP and pinned; upgrade path and CSP compatibility must be re-checked. KLineChart/ECharts alternatives carry their own verification cost.
- **Persistence risk:** browser storage can be cleared by the user/browser; workspace is not synced across browsers/machines except via manual export/import; corrupted storage is quarantined, not recovered.
- **Weekend/holiday behaviour:** UTC daily candles include weekend flat periods or gaps; no exchange calendar exists in the project; session buckets are US-Eastern time labels, not an exchange schedule.
- **Read-only vs persistence tension:** browser-local persistence keeps the server read-only; if the owner wants cross-device or server-backed workspace state, a new write path and its security review become necessary.
- **Performance unmeasured for the new workspace:** timings must be measured in Phase 6 before claiming any responsiveness target.
- **Scope guard:** no cTrader connection, broker credentials, OAuth, paid feeds, order execution or model-weight change is part of this design.

### 17.2 Unresolved questions

1. Which exhaustion method does the owner want, and which thresholds (or should the ring stay `NOT_CONFIGURED` until a separate validation scope exists)?
2. Should the daily candle use UTC midnight or a market/session day?
3. Should low-quality candles be dimmed, hidden or shown with warnings by default?
4. Does the owner accept a vendored third-party chart bundle (Lightweight Charts) with the TradingView attribution notice, or prefer no third-party code?
5. Is browser-local workspace persistence enough, or is server-side/multi-device storage required?
6. Should the GSI history panel share the chart's exact visible range (linked zoom), or show the selected timeframe's own range?
7. How much history should be loaded by default (e.g. last N candles per timeframe) on a fresh open?
8. Should indicator values on the forming candle be shown as provisional, or closed candles only?
9. Should the 0–100 gauge's outer ring also show a legend only, or include a short reason/tooltip (e.g. reference period and class inputs) — without any numeric exhaustion score?

---

## 18. Data provenance disclosures to carry into any implementation

Every chart surface must display:

- `Source: Gold-API.com (aggregator, ~30 s polled snapshots; not exchange-level data)`.
- `Candles: SAMPLE-DERIVED OHLC from periodic last-price observations — not exchange/broker OHLC; no volume`.
- `Freshness: updated X s ago · LIVE / STALE / UNAVAILABLE / SIMULATED` (matching existing labels).
- `Indicator defaults are conventional starting points, not trading recommendations`.
- `GSI is directional sentiment (0–100), not a probability or trading signal. Exhaustion classification is separate from the GSI direction.`
- `LIVE` vs `SIMULATED` mode labels and the persistent simulated banner remain in force.
