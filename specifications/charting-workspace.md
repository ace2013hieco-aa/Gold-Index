# Integrated Candlestick Charting Workspace — Technical Design Proposal

**Status:** Corrected design approved by the owner; **Phase 1 — Data Layer ONLY implemented and verified (2026-12-26), audited and OWNER-ACCEPTED on 2026-12-27** (implementation commit `d739e9f3c8b8d3b69820049864286eb06f383358`; audit corrections `96a7958e7770c7d62fa773e3664ca1866452a53f` and `ca2b94fbf676055429dc8a83dfd69d14110fe6a0`; acceptance in `reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`). **Phase 1 acceptance does not authorize Phase 2. Phases 2–6 are NOT approved and NOT started.** Step 0A is COMPLETED and OWNER-APPROVED on 2026-12-27 as a feasibility prototype only. Step 0B is NOT approved and NOT started.
**Date:** 2026-12-26, revised 2026-12-27
**Revision:** 2026-12-26 audit correction, then 2026-12-26 Phase 1 data-layer implementation (§20; implementation commit `d739e9f3c8b8d3b69820049864286eb06f383358` on baseline `41e76d66f85e17b106b1c17ac06ac9680caddbd1`), then 2026-12-27 Phase 1 audit corrections (§20.6; commit `96a7958e7770c7d62fa773e3664ca1866452a53f`), then a 2026-12-27 final range-metadata correction (§20.6; commit `ca2b94fbf676055429dc8a83dfd69d14110fe6a0`), then 2026-12-27 owner acceptance of Step 0A (feasibility prototype only) and of Phase 1 (`reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`).
**Scope:** Owner-requested dashboard capability: an interactive XAUUSD candlestick workspace integrated with the existing Gold Sentiment Index (GSI). Only the Phase 1 data layer described in §20 is implemented.
**Non-scope:** No chart UI or chart library, no indicators, no drawing tools, no workspace persistence, no exhaustion ring/classifier, no five-timeframe summary or GSI panel UI. No GSI model, weight, factor, normalization or production-scoring change. No new market-data source. No cTrader connection, broker credentials, OAuth, paid feed or trading/execution feature. No change to historical research results. No Phase 2–6 work has been started or approved.

This document was written against repository `main` at `46cccf3` (which contains the prior Step 0A prototype at `8387acd` plus the committed `gold-step0a-research/` NO-GO research package) and was initially delivered as the design commit `4b60240e5954a9b8a7b95120014a8d56c9e81951`. The 2026-12-26 audit corrections are recorded in `reports/2026-12-26-charting-workspace-design-audit-corrections.md`; the LIVE/SIMULATED inventory correction is in `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md`. On 2026-12-26 the owner approved the corrected design and authorized **Phase 1 — Data Layer ONLY**; the grounded implementation is recorded in §20 and `reports/2026-12-26-charting-workspace-phase1-data-layer.md`; the 2026-12-27 correction of three Phase 1 audit defects, plus the final `range`-with-gaps-only correction, is recorded in §20.6 and `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`. Design findings below that were inspected on `8387acd` remain accurate for the unchanged GSI pipeline; `46cccf3` only adds `gold-step0a-research/`. On 2026-12-27 the owner approved Step 0A as a completed feasibility prototype and accepted Phase 1; neither approval authorizes GSI v1.0, Step 0B or Phase 2.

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

- A historical **GSI display** panel in a separate panel **directly beneath** the candlestick chart.
- It follows the currently selected candlestick timeframe by downsampling stored global-GSI observations onto that display bucket grid; it is **not** a separate timeframe-specific GSI calculation.
- A compact summary strip shows all five chart timeframe labels (`5m`, `15m`, `1h`, `4h`, `1D`) separately, each clearly labelled with the underlying model identity, original observation timestamp and calculation horizons (§11.3). These are views of the same stored global GSI observation, not five independently calculated sentiment models.
- No blending of the five displayed entries into one aggregate number.

### 1.8 Multi-timeframe interpretation

The workspace helps the owner judge whether a short-term bearish move is a real regime change or a pullback inside a bullish market. The normal analysis set is `5m`, `15m`, `1h`, `4h`, with `1D` for context. No fixed hierarchy (higher timeframe always overriding lower) may be imposed. The workspace must make timeframe direction, disagreement, transitions and price structure visible. Price structure comes from the chart; directional context comes from the GSI; interpretation and trading decisions stay with the owner. Genuinely timeframe-specific GSI models are a separate future methodology/research requirement (§11.5), not produced by this design.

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
| Provider | Gold-API.com, 8 no-key endpoints (`XAU`, `XAG`, and six `XAU/<CCY>` FX rates). The future chart input is restricted to the stored `gold_usd` endpoint only: `GET https://api.gold-api.com/price/XAU`. |
| Cadence | Poll at `:15` and `:45` UTC (30-second cadence), 8 sequential GETs spaced 0.25 s. Gold-API documents real-time `/price` as free with a 6 requests/second limit, prices updating every 30 s, and client caching for 30 s ([Gold-API docs](https://gold-api.com/docs), [Gold-API llms.txt](https://gold-api.com/llms.txt), accessed 2026-12-26; see §19). |
| Chart input policy | Read only the `gold_usd` record from each stored cycle; validate its payload `symbol == "XAU"` and `currency == "USD"`, finite positive numeric `price`, `ok is true`, valid `updatedAt`, future-skew and source-age bounds (§3.1). Never substitute another endpoint (for example `cad_per_usd`) and never infer currency from the endpoint key. |
| Storage | SQLite `raw_cycles` table stores each raw poll cycle (JSON payload, `received_at`, `completed_at`, `source`, dedupe key); `snapshots` stores per-model evaluations; `outcomes` stores forward outcomes; `meta` holds counters. |
| Observation time | The engine uses `cycle_completed_at` as the observation time and keeps provider `updatedAt` as the source timestamp, with age/skew/future-timestamp quality gates. |
| Mode isolation | Live `runtime/live.sqlite3` and simulated `runtime/simulated.sqlite3` are separate and label-guarded. |

### 2.3 Actual Gold-API payload fields and currency identity

A stored live cycle inspected in `runtime/live.sqlite3` contains, under endpoint key **`cad_per_usd`** (`GET https://api.gold-api.com/price/XAU/CAD`), a payload like:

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

**Endpoint clarification:** the `"currency":"CAD"` example above is the **`cad_per_usd` FX cross-rate payload** from `/price/XAU/CAD`, one of the eight endpoints already collected for the synthetic USD basket. It is **not** chart input and must not be shown as an XAUUSD candle source. The future chart workspace reads only endpoint key **`gold_usd`**, which corresponds to `GET https://api.gold-api.com/price/XAU` (no currency suffix; the provider's default price currency is USD). Each `gold_usd` payload is validated to declare `"currency":"USD"` and `"symbol":"XAU"`; the chart must never choose `cad_per_usd` or any other endpoint instead, and must not infer payload currency from the endpoint key. This validation rule is normative for candle construction (§3.1, §6.2). The provider documents `/price/<SYMBOL>` as the real-time price endpoint, documents currency suffix endpoints (for example `/price/XAU/CAD`), and states that USD is the default currency when no currency suffix is given ([Gold-API docs](https://gold-api.com/docs), [Gold-API FAQs](https://gold-api.com/faqs), accessed 2026-12-26; see §19).

The payload contains a **single current price** and an update timestamp. It contains **no open/high/low, no volume, no bid/ask, no trade tape and no OHLC history**. Gold-API's `/history` and `/ohlc` endpoints require an API key; its FAQ and pricing page document the free plan as 10 requests/hour shared between the price-history API and the OHLC endpoint, and Premium as unlimited history/OHLC requests and aggregations ([Gold-API FAQs](https://gold-api.com/faqs), [Gold-API pricing](https://gold-api.com/pricing), accessed 2026-12-26; see §19). The project does not send an API key, does not bypass the key requirement and does not call key-gated endpoints unless the owner separately authorizes them; history remains accumulated by polling only. Do not describe history/OHLC as exclusively paid: the free tier exists but is key-gated and rate-limited, and the project still avoids it.

### 2.4 API and update cadence

- `gsi/server.py` is a `ThreadingHTTPServer` exposing read-only `GET`/`HEAD` routes only: `/api/health`, `/api/dashboard`, `/api/history`, `/api/snapshot`, `/api/evidence`, `/api/export`, `/api/context`, `/api/sources`, `/api/config`, `/api/meta`, `/api/archive/dates`, `/api/archive/day`, `/api/archive/compare`, `/api/archive/export`. All other methods return JSON 405 with `Allow: GET, HEAD`.
- All GET handlers are side-effect free: they do not fetch external data, write caches, resolve outcomes or commit state.
- Data changes only when the collector or an explicit CLI write path runs (about every 30 seconds in live mode).
- Provider cadence and access: Gold-API documentation says live `/price` updates every 30 seconds, timestamps are UTC, `updatedAt` on a live price is when that price was last fetched, `/price` is free with a 6 requests/second limit, and clients should cache `/price` for 30 seconds ([Gold-API docs](https://gold-api.com/docs), [Gold-API FAQs](https://gold-api.com/faqs), [Gold-API llms.txt](https://gold-api.com/llms.txt), accessed 2026-12-26). The existing collector polls 8 endpoints at `:15`/`:45` UTC with sequential requests spaced 0.25 s and sends no API key. Chart APIs are read-only and perform no provider polling. `/history` and `/ohlc` are key-gated and are not called ([Gold-API FAQs](https://gold-api.com/faqs), accessed 2026-12-26).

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

### 2.6 Existing data volume (reconciled historical availability evidence)

Measured read-only from the local, gitignored `runtime/live.sqlite3` on 2026-12-26 using `python tools/live_inventory.py --cutoff 2026-12-25T15:04:21.576181Z` (aggregate metadata only; raw prices never printed; later cycles excluded; SQLite `mode=ro`):

| Measure | Reconciled value |
|---|---|
| Raw poll cycles in scope | 3,900 |
| First cycle (UTC) | 2026-12-23T17:12:13.919925Z |
| Last cycle / reported cutoff (UTC) | 2026-12-25T15:04:21.576181Z |
| Cycles after cutoff excluded | 0 |
| Exact elapsed time | 165,127.656256 s = 45.868793 h = **1.9112 days** |
| UTC calendar dates touched | **3** (2026-12-23, 2026-12-24, 2026-12-25) |
| Cycles / unique accepted observations / rejected cycles per UTC day | 2026-12-23: 816 / 816 / 0; 2026-12-24: 1,949 / 1,944 / 5; 2026-12-25: 1,135 / 1,122 / 13 |
| Accepted unique observations | **3,882** (3,882 before deduplication; 0 duplicate source timestamps) |
| Rejected cycles | 18, all `endpoint_failed` (0 stale, future, currency, symbol, price, `updatedAt` or duplicate rejects) |
| Nominal 30-second slots over elapsed span | 5,504.255209 (elapsed seconds ÷ 30), **not** a sample count or coverage measure |
| Per-day cycle overlap / nominal 30-second slots | 2026-12-23: 24,466.080075 s / 815.536003; 2026-12-24: 86,400 s / 2,880; 2026-12-25: 54,261.576181 s / 1,808.719206 |
| Source age `cycle_completed_at − updatedAt` (s) | n=3,882; min 4.919925; median 9.459108; mean 10.227346; p95 13.760809; max 44.577957 |
| Cycle-gap distribution (3,899 gaps), bins `≤30 / (30,60] / (60,90] / (90,120] / (120,180] / (180,300] / (300,900] / (900,3600] / >3600` s | 1,888 / 1,951 / 49 / 2 / 0 / 3 / 2 / 3 / 1 |
| Cycle gaps > 120 s | **9** of 3,899 (min 12.495805; median 30.006014; mean 42.351284; p95 33.858747; max 38,167.639802 s) |
| Consecutive accepted-observation gaps > 120 s | **11** of 3,881 (adds two 179.58 s / 179.75 s within-day gaps between accepted observations; max 38,167.639802 s) |
| Estimated usable-data time at ≤120 s continuity | **119,643.963858 s = 33.234434 h** (72.4554% of accepted span; 11 excluded gaps totaling 45,483.692398 s); definition in §4 |
| Evaluated snapshots | 6,526 of 7,800 model-snapshot rows (two models) |

The simulated fixture has 600 cycles (300 minutes) on 2026-12-23 and is excluded from all live inventory figures. The read-only inventory helper is `tools/live_inventory.py` with tests in `tests/test_live_inventory.py`; it accepts only a database whose own stored `meta.mode` is exactly `LIVE` (never trusting the filename; `SIMULATED`, missing, invalid or malformed mode metadata is rejected fail-closed with exit 2 and no report). Usage is documented in §4 and `README.md`.

---

## 3. Assessment: what the current data source can actually provide

**Conclusion: the current provider supplies periodic last-price observations only. It does not supply genuine OHLC candles, volume or tick data.**

Consequences:

1. **Candles must be sample-derived.** A candle is constructed only from admitted, unique `gold_usd` observations inside each UTC bucket. It must be labelled as sample-derived, never as exchange/broker OHLC. Missing or rejected samples are gaps, not filled points.
2. **What is preserved:** the observed sequence of admitted prices (first, last, max, min of the unique valid samples), `sample_count` (unique admitted observations), occupied nominal slots, coverage ratio, internal gaps, rejection/staleness metadata and source timestamps.
3. **What is lost:**
   - **True intraperiod high/low:** extremes between polls (up to ~30 s + poll latency) are missed. Real wicks can be shorter than actual market extremes.
   - **True open/close:** the first/last sample is not the exchange bucket open/close; it is the first/last polled snapshot.
   - **Volume and tick count:** not provided. The candle can carry `sample_count` only; `volume` must stay `null` and must not be relabelled as market volume.
   - **Bid/ask and spread:** not provided.
   - **Tick-by-tick movement:** not available; live updates are periodic snapshots.
4. **Provider timestamp nuance:** `updatedAt` has one-second resolution and can repeat when the upstream price has not changed. Bucket assignment, gaps and coverage use the existing engine convention `cycle_completed_at` (when the observation became available to this system), so chart candles stay causally consistent with GSI snapshots and outcomes (the same effective-availability rule corrected in Step 0A audit MAJOR 7). The provider `updatedAt` is preserved as source metadata, validated for staleness/future skew and used only for exact-timestamp deduplication (§3.1); it is never the availability timestamp.
5. **Gaps and failures:** failed, missing, invalid, future-dated or stale samples are excluded from OHLC and disclosed in aggregate quality/rejection metadata. A bucket with missing samples gets no invented data. Empty buckets are returned as gaps, and low-coverage buckets are flagged. Repeated polling of an unchanged source timestamp is deduplicated and cannot inflate coverage or sample counts.

### 3.1 Proposed derivation, admission and quality rules (implemented in Phase 1; see §20)

**Input admission (normative):**

1. **Endpoint identity:** the chart provider reads only endpoint key `gold_usd` in a stored cycle, corresponding to `GET https://api.gold-api.com/price/XAU`. It never selects another endpoint key, never falls back to `cad_per_usd` or another asset/FX endpoint, and never fetches the provider. `ok` must be exactly `true`; the endpoint payload must be a JSON object.
2. **Payload identity and price:** require `symbol == "XAU"` and payload `currency == "USD"` (explicit value check, not inferred from the endpoint key). Require the price to be a JSON number (not boolean/string), finite and strictly positive.
3. **Source timestamp and age:** require a parseable timezone-aware `updatedAt`. Compute `source_age = cycle_completed_at − updatedAt`. Reuse the existing canonical engine quality convention: `FUTURE_SKEW_TOLERANCE_SECONDS = 5 s` and the active model's `max_source_age_seconds` (currently 90 s; see `configs/gsi-free-composite@0.1.0.json`). Accept only samples satisfying `-5 s <= source_age <= max_source_age`. A stricter policy may be owner-approved later, but it must be documented and versioned; this proposal does not silently loosen the canonical rule.
4. **Exclusions:** missing endpoint, failed endpoint, non-object payload, symbol or currency mismatch, invalid/non-finite/non-positive price, missing/invalid `updatedAt`, future-dated beyond the 5 s tolerance, and stale samples older than the limit are rejected. They are **never** inputs to open/high/low/close, sample counts, occupied slots or coverage. Failed/stale/invalid observations may be shown only as disclosure or quality metadata (rejection reason counts); they are never forward-filled, interpolated or substituted into a candle. A stale prior price is not carried forward to cover a missing slot.
5. **Availability time and deduplication:** use `cycle_completed_at` as the observation's availability timestamp for bucket assignment, gaps and coverage; preserve `updatedAt` as source metadata. Deduplicate admitted observations by exact source timestamp `updatedAt`: keep the earliest by `(cycle_completed_at, id)`; later observations with the same `updatedAt` are rejected as `duplicate_source_timestamp`. Repeated polling of unchanged upstream data therefore cannot increase `sample_count`, occupied slots or coverage.

For admitted unique observations, with `interval = {5m: 300 s, 15m: 900 s, 1h: 3600 s, 4h: 14400 s, 1D: 86400 s}` and cadence 30 s:

```text
bucket_start = floor_utc(observation_cycle_completed_at, interval)
bucket_end   = bucket_start + interval
open  = price of the earliest admitted unique sample in [bucket_start, bucket_end)
close = price of the latest admitted unique sample in [bucket_start, bucket_end)
high  = max(admitted unique sample prices in bucket)
low   = min(admitted unique sample prices in bucket)
sample_count = number of admitted unique samples in bucket
unique_valid_samples = sample_count
nominal_samples = interval / 30 s            # 10, 30, 120, 480, 2880
occupied_slots = number of distinct 30-second nominal slots containing >=1 admitted unique sample
coverage_ratio = occupied_slots / nominal_samples   # bounded 0..1; never counts a slot twice
volume = null
is_closed = (cutoff >= bucket_end)
is_complete = is_closed and occupied_slots == nominal_samples
```

- **Sample count versus coverage:** `sample_count`/`unique_valid_samples` counts admitted unique observations; `occupied_slots` counts nominal 30-second positions occupied at least once. Two admitted observations in the same 30-second slot contribute 2 samples but only 1 occupied slot. Coverage is always based on occupied slots, bounded at 1.0, and is reported separately from `sample_count`/`sample_to_nominal_ratio`; multiple samples in one slot cannot inflate coverage. A bucket with no admitted samples is omitted and recorded as a gap, never filled.
- **Missing-sample effect:** every unoccupied nominal slot lowers `coverage_ratio` and raises `missing_slots`; a time-closed bucket missing any nominal slot is incomplete. An omitted/empty bucket creates a gap entry in the series. Missing samples never trigger forward-fill, interpolation, volume fabrication or borrowing from another timeframe/provider.
- **Forming versus completed:** the current bucket at the cutoff has `is_closed=false`, is the `forming_candle`, and is never labelled complete even if every elapsed slot so far is occupied. A completed candle requires `bucket_end <= cutoff`; it is `complete` only when `occupied_slots == nominal_samples` and is otherwise `closed but incomplete` (partial). For a `1D` candle, that requires all 2,880 nominal 30-second slots occupied.

Quality flags/fields per candle (quality metadata is separate from OHLC inputs):

| Flag / field | Meaning |
|---|---|
| `forming` / `partial` | `is_closed` is false (forming candle; updates as new snapshots arrive). Never complete. |
| `single_sample` | `unique_valid_samples == 1` (`open = high = low = close`); not a completeness claim. |
| `low_coverage` | `coverage_ratio` below a configurable fraction (to be owner-confirmed); report `unique_valid_samples`, `nominal_samples`, `occupied_slots`, `coverage_ratio` and `missing_slots` explicitly. |
| `sampling_gap` | Internal gap between consecutive admitted bucket observations exceeds the configured limit (default 120 s); report `max_internal_gap_seconds`. |
| `stale_source_observations` / `rejected_samples` | Counts of source observations rejected for staleness, future timestamp, invalid payload/price/timestamp, currency/symbol mismatch, duplicate timestamp or endpoint failure. Disclosure only; rejected samples are excluded from OHLC and coverage. |
| `endpoint_errors` | One or more endpoint polls failed in the bucket. |
| `simulated` | Candle built from the isolated simulated store. |

Recommended quality labels (owner to confirm): `QUALITY_OK`, `LOW_SAMPLE_COVERAGE`, `GAP_DETECTED`, `FORMING`, `NO_DATA_GAP`. The UI badge must always state `SAMPLE-DERIVED OHLC — last-price snapshots, not exchange OHLC` (or equivalent), plus source, last update time, unique sample count/coverage and freshness. Stale/rejected samples are disclosed as source-quality metadata and are never OHLC inputs.

**Phase 1 implementation note (2026-12-26):** the admission, deduplication, UTC bucketing, coverage, forming/completed and gap rules above are implemented in `gsi/marketdata/` (§20). Only non-hiding factual flags are emitted (`forming`, `incomplete`, `single_sample`, `sampling_gap` using the existing 120 s `max_gap_seconds` convention). The `low_coverage` coverage-fraction threshold and the display quality labels (`QUALITY_OK`, `LOW_SAMPLE_COVERAGE`, `GAP_DETECTED`, `FORMING`, `NO_DATA_GAP`) are **not implemented**; they remain owner decisions for a later phase. No candle is hidden or dropped based on a coverage threshold.

### 3.2 How 4-hour and daily history accumulate

- No backfill is permitted or attempted. Gold-API `/history` and `/ohlc` require an API key; the free plan offers 10 requests/hour shared between them and Premium ($10/month) offers unlimited history/OHLC access ([Gold-API FAQs](https://gold-api.com/faqs), [Gold-API pricing](https://gold-api.com/pricing), accessed 2026-12-26). The project avoids key-gated endpoints unless the owner separately authorizes them, so history is accumulated by live 30-second polling only.
- `4h` candles fill one bucket per 4 hours UTC (six possible bucket starts per UTC day). A complete 4h bucket requires all 480 nominal 30-second slots occupied (`cycle_completed_at` availability time, unique admitted `gold_usd` observations). At the measured cutoff the store has 10 observed 4h buckets: 9 closed and 1 forming, **only 1 complete** (`2026-12-23T20:00:00Z`–`2026-12-24T00:00:00Z`), and 9 incomplete/partial because polling began inside a 4h bucket, took a long gap around 2026-12-25T00:00Z, and continues into the forming bucket. The forming bucket is never complete.
- `1D` candles fill one bucket per UTC day. A complete daily bucket requires all 2,880 nominal 30-second slots occupied and the bucket closed at the cutoff. Measured: 3 UTC-day buckets observed (2026-12-23, 2026-12-24, 2026-12-25), consisting of **2 closed but incomplete** buckets and **1 forming** bucket; there are **0 genuinely complete UTC daily candles**. Polling started mid-day on 2026-12-23, has real gaps on 2026-12-24/25, and stopped mid-day on 2026-12-25. Missing slots are never filled, and a bucket that merely touches a UTC date is not a complete day.
- A brand-new installation has **zero** candles until polling starts. The first complete `1D` candle requires a full UTC day with zero missing 30-second slots (2,880 unique admitted slots across all 24 hours). Even if every day were complete, daily indicator warm-up (for example 26 closed bars for MACD) therefore needs about 26 days of accumulation. `4h` indicators need complete 4h buckets, of which there is currently one; `1h` has 14 complete of 37 observed, `15m` 90 of 141, `5m` 331 of 409.
- A day boundary is UTC midnight (proposed). The existing GSI session classes use U.S. Eastern time buckets; the mismatch must be disclosed on the chart. Alternative "market day" boundaries are an owner decision (the existing project has no exchange calendar).

---

## 4. Historical data availability and warm-up limitations (launch view)

Reconciled from the local read-only live store at cutoff `2026-12-25T15:04:21.576181Z` with `tools/live_inventory.py` (3,900 cycles; exact elapsed **1.9112 days** = 45.868793 h; **3 UTC dates touched**; **3,882 unique admitted observations**; 18 failed-endpoint cycles; 5,504.255209 nominal 30-second slots over the elapsed span). These are observed chart-bucket counts, not a promise of future completeness:

| Timeframe | Buckets observed | Closed (forming) | Complete | Partial / incomplete | Unique samples per bucket (min / median / max) | Coverage `occupied_slots / nominal_samples` (min / median / max) |
|---|---:|---:|---:|---:|---|---|
| `5m` (10 nominal slots) | 409 | 408 (1) | 331 | 78 | 1 / 10 / 11 | 0.100000 / 1.000000 / 0.943521 |
| `15m` (30 nominal slots) | 141 | 140 (1) | 90 | 51 | 1 / 30 / 30 | 0.033333 / 1.000000 / 0.912293 |
| `1h` (120 nominal slots) | 37 | 36 (1) | 14 | 23 | 6 / 119 / 120 | 0.050000 / 0.991667 / 0.869144 |
| `4h` (480 nominal slots) | 10 | 9 (1) | 1 | 9 | 232 / 386.5 / 480 | 0.483333 / 0.800000 / 0.803958 |
| `1D` (2,880 nominal slots) | 3 | 2 (1) | **0** | 3 | 816 / 1,122 / 1,944 | 0.283333 / 0.386458 / 0.446644 |

**Daily bucket detail (UTC):**

| UTC bucket | Samples | Occupied slots / nominal | Coverage | Missing slots | Max internal gap (s) | Start gap (s) | End gap (s) | State |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2026-12-23 | 816 | 816 / 2,880 | 0.283333 | 2,064 | 33.630157 | 61,933.919925 | 12.404064 | closed, incomplete (polling began 17:12Z) |
| 2026-12-24 | 1,944 | 1,930 / 2,880 | 0.670139 | 950 | 3,020.489157 | 43.337493 | 18,277.814074 | closed, incomplete (gaps/end) |
| 2026-12-25 | 1,122 | 1,113 / 2,880 | 0.386458 | 1,767 | 179.748889 | 19,889.825728 | 32,138.423823 | forming at cutoff, incomplete |

**Definitions and distinctions (do not conflate):**

- **Dates touched vs elapsed time:** 3 UTC calendar dates are touched (23, 24, 25 December) but the polling span is only 1.9112 days because it starts on 23 December at 17:12Z and ends on 25 December at 15:04Z. Reporting "3 days" as elapsed history is misleading.
- **Nominal slots vs actual observations vs coverage:** elapsed time divided by 30 s gives 5,504.255209 nominal slots. Actual unique admitted observations are 3,882. Occupied nominal slots and coverage are computed inside each real UTC bucket; `coverage_ratio = occupied 30-second slots / nominal slots` and is always ≤1. A bucket's `sample_count` can exceed its occupied slots, but coverage never counts a slot twice. Total cycles divided by nominal samples is not coverage.
- **Completed vs partial buckets:** a bucket is **complete** only if it is time-closed at the cutoff and every nominal 30-second slot is occupied. The forming bucket is never complete. Completed 4h buckets: 1; completed daily candles: **0**. Closed 4h buckets with missing slots: 8; closed daily buckets with missing slots: 2.
- **Estimated usable-data time (a separate continuity measure):** sum of consecutive accepted-observation intervals ≤120 s = **119,643.963858 s = 33.234434 h**, which is 72.4554% of the 165,127.656256 s accepted span, excluding 11 gaps totaling 45,483.692398 s. Sensitivity: ≤60 s → 115,798.065825 s / 32.166129 h (68 excluded); ≤90 s → 119,163.599984 s / 33.101000 h (16 excluded); ≤180 s → 120,003.295991 s / 33.334249 h (9 excluded); ≤300 s → 120,570.757969 s / 33.491877 h (6 excluded). This is **not** coverage, not a count of complete buckets, not calendar time and not trading time. There are 9 cycle gaps >120 s among 3,899 cycle intervals, but 11 accepted-observation gaps >120 s among 3,881 intervals because rejected cycles create two additional >120 s gaps between accepted observations.

**Read-only inventory tool:** `tools/live_inventory.py` reads `raw_cycles` with SQLite URI `mode=ro` and `PRAGMA query_only=ON`, prints aggregate metadata only (never prices), and does not write, initialize, migrate, repair or create a database. Before selecting any rows it reads the database's own `meta` table and requires the stored `meta.mode` value to be exactly `LIVE`; it never trusts the filename or path, so a `SIMULATED` database (for example `runtime/simulated.sqlite3`), a database with no `meta` table or no `meta.mode` row, or any unknown/malformed/invalid mode value is rejected fail-closed with exit code 2, an explicit error and no stdout report. Reproduce the reconciled figures with:

```sh
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z --details "4h,1D" --json
```

Quote `"4h,1D"` in PowerShell (an unquoted comma is parsed as an argument separator). The optional flags are `--max-source-age` (default 90 s), `--gap-threshold` (default 120 s), `--usable-threshold` (default 120 s) and `--details "none"`; tests are in `tests/test_live_inventory.py`. If the database is absent, not stored-labelled `LIVE`, lacks `meta.mode`, or has an invalid/malformed mode value, the tool reports that explicitly and computes nothing — withdraw all measured-history figures rather than substituting demo/simulated data.

Implications:

- The chart must show honest empty/gap states rather than stretching or interpolating.
- Indicators that lack sufficient closed candles must state `insufficient history (n of k bars)` and not draw values. Currently even `1D` has zero complete candles.
- Per-timeframe GSI display entries may be `UNAVAILABLE`/suppressed during warm-up or gaps; downsampled global readings must be labelled with their model identity and original timestamp, never presented as independently calculated timeframe-specific GSI.
- The simulated fixture is for UI testing only and must remain clearly labelled `SIMULATED`.

---

## 5. Proposed architecture and component boundaries

Design principles: keep the server read-only; keep data, model and presentation separate; keep the existing provider behind a new interface; keep GSI scoring untouched; keep the workspace state in the browser unless the owner approves a server write path.

### 5.1 Architecture diagram

```text
┌──────────────────────────────┐        ┌──────────────────────────────────────┐
│ Gold-API.com (8 endpoints;   │        │ Existing GSI pipeline (UNCHANGED)    │
│ chart reads only gold_usd)   │        │ collector → raw_cycles → engine →    │
│ free /price snapshots ~30 s  │        │ snapshots / outcomes                 │
│ last-price snapshots ONLY    │        │                                      │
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
│   ├─ GoldApiSnapshotProvider   ← reads stored raw_cycles (no new polling;     │
│   │                              only gold_usd /price/XAU, USD payload check) │
│   └─ CtraderAdapter (FUTURE, design only; never connected here)                │
│                                                                               │
│  Normalizers: PriceObservation · Candle · CandleSeries · Quality · Freshness  │
│  Candle builder: admitted unique observations → sample-derived candles;       │
│    rejects failed/stale/invalid/duplicate samples; buckets use                 │
│    cycle_completed_at; empty buckets stay gaps (no forward-fill/interpolation) │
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
│   ├─ GSI history panel (downsampled global GSI display; not timeframe calc)   │
│   ├─ 5-timeframe summary strip (same stored global GSI read, each entry      │
│   │   labelled with model identity, original timestamp, horizons; no total)  │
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
  - Per-timeframe summary entries are separate views of the same stored global GSI reading, each labelled with model identity, original observation timestamp and feature horizons (15/30/60 m). They are not independently calculated timeframe-specific GSI models; genuine multi-timeframe models require a separate future methodology (§11.5).
  - Exhaustion classification reads prices only; GSI engine never reads exhaustion.
  - Drawings/workspace never enter SQLite or archives unless owner approves a write API.
```

### 5.2 Component boundaries (future files)

| Component | Proposed path | Responsibility |
|---|---|---|
| Provider interface | `gsi/marketdata/base.py` | Dataclasses/protocols for observations, candles, capabilities, status, freshness, quality |
| Gold-API adapter | `gsi/marketdata/gold_api.py` | Read stored `raw_cycles`; expose observations/candles; no network calls; select only endpoint key `gold_usd` and validate USD/XAU payload identity (§3.1) |
| Candle builder | `gsi/marketdata/candles.py` | Admission/staleness/future-skew validation, duplicate-`updatedAt` deduplication, UTC bucketing on `cycle_completed_at`, sample-derived OHLC, occupied-slot coverage, flags, gap descriptors, rejection counts, incomplete-candle handling |
| cTrader adapter | `gsi/marketdata/ctrader.py` | **Design placeholder only** (not created/connected in this scope) |
| Indicator engine | `gsi/indicators.py` | Pure standard indicators; deterministic; parameters validated; no I/O |
| Exhaustion classifier | `gsi/exhaustion.py` | Price-only, GSI-independent classification behind a versioned config |
| Chart API handlers | `gsi/server.py` (extend) + `gsi/chart_api.py` | Read-only GET routes for candles/status/indicators/exhaustion; strict validation |
| Frontend chart modules | `web/chart/*.js` | Chart adapter, panes, crosshair, live update, provenance badges |
| Frontend drawing layer | `web/chart/drawings.js` | Coordinate conversion, hit-testing, editing, cross-timeframe rendering |
| Frontend workspace store | `web/workspace.js` | Versioned persistence, validation, migration, corruption recovery, export/import |
| GSI panel + gauge ring | `web/app.js` (extend) | History panel under chart (downsampled global GSI display, not timeframe-specific calculation), five-timeframe summary (same stored reading with model identity/timestamp/horizons), outer gauge ring + legend |
| Vendored chart library | `web/vendor/lightweight-charts/` | Pinned standalone bundle + LICENSE + NOTICE + hash record |

**Phase 1 status (2026-12-26):** `gsi/marketdata/base.py`, `gsi/marketdata/candles.py`, `gsi/marketdata/gold_api.py` and `gsi/chart_api.py` are implemented; `gsi/server.py` is extended with only the two read-only market routes. Not created: `gsi/marketdata/ctrader.py` (placeholder only), `gsi/indicators.py`, `gsi/exhaustion.py`, `web/chart/*`, `web/workspace.js`, `web/vendor/*`. Phase 1 was audited and owner-accepted on 2026-12-27; acceptance does not authorize Phase 2. Phases 2–6 are not approved or started (§20).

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
| `symbol` | string | `XAUUSD`; payload metadata must be `symbol == "XAU"` |
| `source_endpoint_key` | string | Must be `gold_usd`; never `cad_per_usd` or any other key |
| `source_url` | string | Must be `https://api.gold-api.com/price/XAU` |
| `payload_currency` | string | Must be payload value `"USD"` (checked explicitly; never inferred from endpoint key) |
| `observation_time_utc` | ISO-8601 UTC | Effective availability time (`cycle_completed_at`), used for buckets/gaps/coverage |
| `source_time_utc` | ISO-8601 UTC | Provider `updatedAt`; validated for parseability, future skew (≤5 s) and staleness (≤ active model `max_source_age_seconds`, default 90 s) |
| `price` | number | Last-price snapshot; must be finite, strictly positive JSON number |
| `bid`, `ask` | number or null | Null for Gold-API |
| `source_id` | string | e.g. `gold-api.com:price/XAU` |
| `provenance` | string | `LIVE_SNAPSHOT` / `HISTORICAL_STORED` / `SIMULATED` |
| `quality` | object | `{ok, flags[], source_age_seconds, rejection_reason?}`; rejected samples are metadata only, never emitted as admitted observations |

**Candle**

| Field | Type | Notes |
|---|---|---|
| `symbol` | string | `XAUUSD` |
| `timeframe` | enum | `5m`, `15m`, `1h`, `4h`, `1D` only |
| `bucket_start_utc`, `bucket_end_utc` | ISO-8601 UTC | UTC-aligned |
| `open`, `high`, `low`, `close` | number | Sample-derived from admitted unique observations; missing/rejected/failed/stale observations never enter OHLC |
| `sample_count` | integer | `unique_valid_samples`: admitted unique observations in bucket (deduplicated by exact `updatedAt`) |
| `occupied_slots` | integer | Distinct 30-second nominal slots containing ≥1 admitted unique observation |
| `nominal_samples` | integer | `interval / 30 s` → 10 / 30 / 120 / 480 / 2,880 |
| `coverage_ratio` | number | `occupied_slots / nominal_samples`, bounded 0..1; separate from `sample_count` and never inflated by duplicate samples |
| `volume` | null | Not provided; never fabricated |
| `bar_basis` | string | `periodic_last_price_snapshots` |
| `source_class` | string | `sample-derived` |
| `is_exchange_ohlc` | boolean | Always `false` for Gold-API |
| `is_closed` | boolean | False for the forming candle (`bucket_end > cutoff`) |
| `is_complete` | boolean | `is_closed and occupied_slots == nominal_samples`; forming candle is never complete |
| `source_id`, `provenance` | string | Source identity and mode |
| `quality` | object | `{flags[], sample_count, unique_valid_samples, nominal_samples, occupied_slots, missing_slots, coverage_ratio, max_gap_seconds, first_sample_utc, last_sample_utc, rejected_sample_count, stale_rejected_count, duplicate_rejected_count, endpoint_failure_count}` — rejected/stale counts are disclosure metadata only |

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
| `quality_summary` | object | `{unique_valid_samples, rejected_samples_by_reason, nominal_slots, occupied_slots, coverage_ratio, gap_count, max_gap_seconds}`; rejected/stale/failed counts are disclosure only |
| `freshness` | object | Age, limit, state |
| `warnings` | [string] | e.g. sample-derived disclosure, short history, zero complete daily candles |

**TimeframeSummaryEntry (display-only downsampled global GSI view)**

| Field | Type | Notes |
|---|---|---|
| `display_timeframe` | enum | `5m`, `15m`, `1h`, `4h`, `1D` label requested by the strip |
| `reading_kind` | enum | `GLOBAL_GSI_DOWNSAMPLED_VIEW` or `UNAVAILABLE` / `SUPPRESSED`; never `timeframe_specific_gsi` |
| `underlying_model_id`, `underlying_model_version` | string | Actual stored global model identity/version |
| `observation_time_utc` | ISO-8601 UTC | Original stored observation timestamp; never fabricated per timeframe |
| `model_feature_horizons` | array | Existing model horizons only (`15m`, `30m`, `60m`); not the display timeframe |
| `display_bucket_start_utc`, `display_bucket_end_utc` | ISO-8601 UTC | Bucket grid used for downsampling/display |
| `reading` | number or null | Last valid stored smoothed GSI in bucket; null when unavailable/suppressed |
| `direction_label`, `freshness` | string / object | Display-only direction and age |

**Missing / incomplete handling rules (normative for future implementation):**

1. Never interpolate, forward-fill or invent a candle. A stale prior sample is not carried forward.
2. Empty buckets are omitted from `candles` and described in `gaps`; the chart renders empty space. Missing samples lower occupied-slot coverage and are recorded as gap/quality metadata.
3. The current bucket is `forming_candle` with `is_closed=false`, `partial` flag, `is_complete=false`, updated on refresh. Only time-closed buckets can be complete, and only when every nominal 30-second slot is occupied.
4. Indicators use closed candles; a value for the forming candle may be shown only when explicitly marked provisional.
5. All timeframes outside the five-value enum are rejected with HTTP 400, including tick formats.
6. Every response carries source identity, `bar_basis`, freshness and quality metadata so the UI can label them without extra state.
7. Admission and deduplication follow §3.1 exactly: `gold_usd` only, USD/XAU payload identity, finite positive price, valid `updatedAt` within future-skew/staleness bounds; duplicate exact source timestamps keep only the earliest by `(cycle_completed_at, id)`; availability/bucket time is `cycle_completed_at`.
8. Five-timeframe summary/GSI panel entries are separate labelled views of the same stored global GSI observation with its actual model identity, original timestamp and calculation horizons. They must never be presented as independently validated timeframe-specific GSI models; genuine multi-timeframe models require the separate methodology in §11.5.

### 6.3 Future cTrader adapter (architectural only)

A future `CtraderAdapter` would implement the same interface and map true broker quotes/candles into the same normalized models, with its own `source_class` (e.g. `broker-ohlc`), source identity, licensing notes and freshness rules. Conditions before any such work: separate explicit owner approval, broker/terms review, credentials handled outside the repository, no trading/execution code. **Not implemented, not connected, no credentials or OAuth in this scope.**

---

## 7. Chart library comparison and recommendation

Evaluated against the required features (candlestick, five timeframes, pan/zoom, crosshair, indicators, drawings, persistence, local bundling under strict CSP, licence for a public repository).

| Option | Licence / attribution | Candlesticks, pan/zoom, crosshair | Indicators | Drawings | Bundling / CSP | Verdict |
|---|---|---|---|---|---|---|
| **TradingView Lightweight Charts v5** (evaluated release `v5.4.0`) | Apache-2.0 ([LICENSE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/LICENSE)); [NOTICE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE) requires the TradingView attribution notice/link (or `attributionLogo` on the chart). | Yes: candlestick/bar/line series, canvas rendering, pan/zoom (`handleScroll`/`handleScale`), crosshair, time/price scales, v5 panes, price lines ([API docs](https://tradingview.github.io/lightweight-charts/docs/api), [panes](https://tradingview.github.io/lightweight-charts/docs/panes)). | None built in; examples exist. We implement indicators ourselves. | Primitives (custom series/pane drawings) exist ([plugins/primitives](https://tradingview.github.io/lightweight-charts/docs/plugins/intro)); drawing tools/editing built by us. | Single standalone JS bundle can be vendored locally and served from `/...` (`script-src 'self'`). No eval expected; verify. No CDN. | **Recommended** |
| **KLineChart v10** (evaluated release `v10.1.1`) | Apache-2.0 ([LICENSE](https://github.com/klinecharts/KLineChart/blob/main/LICENSE)); no on-screen credit required. | Yes: candles, pan/zoom, crosshair, panes ([quick start](https://klinecharts.com/en-US/guide/quick-start)). | 27 built-in indicators (MA/EMA/SMA/BOLL/MACD/RSI/KDJ/DMI etc.), configurable defaults ([indicator docs](https://klinecharts.com/en-US/guide/indicator)). | 16 built-in overlays incl. straight/segment/price lines; rectangle/zone as custom overlays ([overlay docs](https://klinecharts.com/en-US/guide/overlay)). | Zero-dependency standalone bundle; local vendoring possible. | Strong alternative if built-in indicators/drawings preferred |
| **Apache ECharts 6** | Apache-2.0 + NOTICE. | `candlestick` series, dataZoom, axisPointer; grid panes. | No built-in standard indicators. | `graphic`/`brush`/markLine; drawing persistence custom. | Large general-purpose library; modular build possible; local vendoring possible. | Workable but heavier and more custom glue |
| **uPlot** | MIT. | OHLC bars (not true candle bodies); zoom/pan. | None. | None. | Very small; local vendoring. | Not suitable without custom candle rendering |
| **Chart.js + chartjs-chart-financial** | MIT (both). | Candlestick plugin; zoom/pan via extra plugin. | None. | None. | Local vendoring. | Less suited for dense financial interaction |
| **TradingView Advanced Charts / Charting Library** | Proprietary licence; official [quick-start](https://www.tradingview.com/charting-library-docs/latest/quick-start) states the library is not redistributable and is prohibited for use in public repositories; free-offering/agreement restrictions apply ([product](https://www.tradingview.com/advanced-charts/), [docs](https://www.tradingview.com/charting-library-docs/)). | Full pro chart features. | Built-in. | Built-in. | Cannot be vendored in this public repository. | **Rejected (licensing)** |
| **Highcharts Stock** | Commercial/proprietary licensing. | Full. | Built-in. | Built-in. | Licence dependency; not open source. | Not selected |
| **Extend existing custom Canvas 2D** | No third-party dependency or attribution. | Must build candles, pan/zoom, crosshair, scales, panes. | Must build all. | Must build all. | Fully compatible by construction. | **Fallback**; highest build and QA cost |

### Recommendation

**Use TradingView Lightweight Charts v5, pinned and vendored locally under `web/vendor/lightweight-charts/`, combined with our own pure-Python standard-indicator engine and our own drawing/workspace model.**

Why:

1. It gives the hardest-to-build interaction layer (fast canvas candles, pan/zoom, crosshair, scales, panes, price lines) with a small, mature, locally bundleable dependency and a permissive licence compatible with this public repository.
2. It has **no** built-in indicators or drawing tools, which sounds like a drawback but fits the requirements better: indicator definitions stay standard, transparent, documented, per-timeframe and unit-tested in our Python code; drawings use our own canonical time/price model instead of a library-specific format, so cross-timeframe sharing and versioned persistence are under our control.
3. Local bundling keeps the strict CSP (`script-src 'self'`, `connect-src 'self'`), no CDN, no npm/build step. Add the library `LICENSE` and `NOTICE`, show the required TradingView attribution notice and link (or enable `attributionLogo`), and record the pinned version and SHA-256 in `web/vendor/lightweight-charts/VENDOR.md`.
4. KLineChart is the main alternative if the owner prefers built-in indicators and drawing overlays. Trade-offs: its indicator math/defaults (e.g. DMI instead of ADX, KDJ instead of Stochastic) must be reconciled with standard definitions; its drawing/overlay persistence needs conversion into our workspace schema; and its CSS/styling footprint needs review. It still requires custom rectangle/zone overlays.

Conditions at implementation time (Phase 2 gate): verify the exact pinned release (currently evaluated: Lightweight Charts `v5.4.0`; KLineChart `v10.1.1`) supports CSP without `eval`, verify that release's `LICENSE`/`NOTICE` and attribution placement, and benchmark rendering with the largest expected series (see §12). Primary-source links for the comparison are listed in §19; they are summaries of the public terms, not legal advice.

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
│  Five-timeframe summary (separate cards, all views of the SAME stored        │
│  global GSI reading — NOT timeframe-specific GSI models; no aggregate)       │
│  each card: GSI reading · model id/version · original observation time      │
│             · model feature horizons 15/30/60m · display timeframe label     │
├────────────────────────────────────────────────────────────────────────────┤
│  Sentiment reading example (per card, not five model outputs):               │
│  5m view: GSI 47.2 Bearish · model gsi-free-composite@0.1.0 ·               │
│           obs 2026-12-25T15:04:20Z · horizons 15/30/60m · age 6s            │
└────────────────────────────────────────────────────────────────────────────┘
```

### 11.2 GSI history panel

- Placed **directly beneath** the candlestick chart as its own panel with its own canvas/axes.
- **Follows the selected candlestick timeframe** only as a **display bucket grid**. Data source: existing stored global GSI snapshots (smoothed and raw at the engine's existing 30-second observation cadence), **downsampled** onto the selected chart bucket. This is a historical display of the existing global GSI observation, **not** a timeframe-specific GSI calculation or transform of the model.
- Display rule (proposed): for each bucket, show the **last valid evaluated smoothed GSI** in that bucket, with the original snapshot timestamp in the tooltip and a count of observations in the bucket; suppressed buckets show a suppression band/marker and no value. Never invent a reading for a bucket with no stored observation, never forward-fill, never blend across buckets/timeframes and never imply the GSI was computed on the chart timeframe.
- Every panel label/tooltip identifies the underlying model id/version, original observation timestamp and the engine's actual model feature horizons (`15m`, `30m`, `60m` as currently configured), not the chart timeframe. The engine does **not** produce independently validated `5m`, `15m`, `1h`, `4h` or `1D` GSI models; duplicating the global reading under five timeframe labels must not be read as five timeframe-specific sentiment calculations. A genuine multi-timeframe model is a separate future methodology (§11.5).
- The existing `#history` section and historical archive remain unchanged.

### 11.3 Five-timeframe summary strip

- Five separate cards/labels: `5m`, `15m`, `1h`, `4h`, `1D`.
- Each card displays the latest available reading from the **same stored global GSI smoothed series** mapped to that display timeframe grid. It is labelled explicitly as a downsampled global GSI view (not a timeframe-specific GSI model) and shows:
  - the **actual model identity/version** (`gsi-free-composite@0.1.0`, etc.);
  - the **original observation timestamp** of the stored reading and its age/freshness;
  - the **model calculation horizons actually used** (currently `15m`, `30m`, `60m` feature/outcome horizons), not the selected chart timeframe;
  - the display bucket context and a direction transition marker only when a prior stored bucket reading exists.
- Never label a downsampled global GSI observation as "5m sentiment", "4h sentiment", "daily sentiment" or equivalent timeframe-specific sentiment. The timeframe label is only the display grid. The UI must state plainly that one global GSI series is being viewed, that GSI observation frequency differs from model feature horizons and chart timeframe, and that independently validated timeframe-specific GSI models are not produced by the current engine.
- If a card has no fresh usable stored reading (or the display bucket is unmapped/empty), show `UNAVAILABLE`/`SUPPRESSED` with reason; never borrow from another timeframe, interpolate or fabricate a per-timeframe value.
- Explicitly **not** averaged, weighted or merged into one aggregate number. Differences between cards (if any) arise only from which stored global observation lies in each display grid; an optional disagreement indicator must be worded as a difference between displayed snapshots of the same global GSI, not as disagreement among five independent models. No fixed timeframe hierarchy is imposed.

### 11.4 Interpretation helpers (display only)

- Price structure comes from the chart and the owner's drawings (e.g. a 4h resistance zone visible on all timeframes).
- GSI context shows each display grid's mapped reading with its true model identity, original timestamp and horizons; the interface must not suggest five independently calculated timeframe sentiments.
- The UI includes a neutral note: no fixed timeframe hierarchy is assumed; the owner interprets the market and makes decisions. No trading signals or recommendations.

### 11.5 Future multi-timeframe GSI methodology requirement (separate approval; out of scope)

If the owner later wants genuinely timeframe-specific GSI models rather than a downsampled global display, that is a **separate future research/design scope**, not authorized or designed here. It would require at minimum: an owner-approved methodology defining per-timeframe features, horizons, sampling frequency, normalization and weighting; explicit data requirements (including sufficient history per timeframe — current local history has zero complete daily candles, §4); no use of legacy 0–40 thresholds or score-42 observations; out-of-sample/test design and validation with honest uncertainty; a fresh holdout not consumed from existing research if applicable; implementation and regression tests; versioned configs/models; and dated reports. No such model, claim, validation or implementation exists now, and none may be implied by the five-timeframe summary strip.

---

## 12. Security and dependency considerations

| Area | Requirement |
|---|---|
| CSP | Keep `default-src 'self'`; no CDN, no external fonts/images/scripts; verify the vendored library works without `'unsafe-eval'`; any CSP change needs explicit review. Lightweight Charts `v5.4.0` is the evaluated release ([release](https://github.com/tradingview/lightweight-charts/releases/tag/v5.4.0), [docs](https://tradingview.github.io/lightweight-charts/docs)); CSP compatibility is a Phase 2 check, not a measured claim. |
| Static serving | Add vendored asset paths explicitly to the static whitelist (no directory traversal, correct content types). |
| Third-party code | Pin exact version (evaluated: Lightweight Charts `v5.4.0`; KLineChart is the alternative evaluated at `v10.1.1`); vendor unmodified production bundle; include `LICENSE` + `NOTICE` ([Lightweight Charts LICENSE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/LICENSE), [NOTICE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE); [KLineChart LICENSE](https://github.com/klinecharts/KLineChart/blob/main/LICENSE)); record version, source URL and SHA-256 in `VENDOR.md`; include the required TradingView attribution notice/link. |
| Read-only API | New chart/indicator/exhaustion routes are `GET`/`HEAD` only, side-effect free, no external fetch, no writes, consistent security headers and `Cache-Control: no-store`. Unsupported methods stay 405. |
| Input validation | Strict allow-list: symbol, timeframe enum (five values only), indicator types/parameter ranges, numeric bounds, request size/limits. Reject unknown query parameters or invalid values with JSON 400. |
| Workspace data | Treat imported/localStorage data as untrusted: schema validation, length/type limits, labels rendered via `textContent` (never HTML), no URLs/scripts accepted in drawing fields; no secrets stored. |
| XSS | Any drawing labels, indicator names and provenance text are escaped; no `innerHTML` with user data. |
| Persistence | Browser-local only; no server-side write endpoint added unless owner explicitly approves it. Quarantine corrupted data rather than deleting it. |
| Data licensing | Gold-API [terms](https://gold-api.com/terms) (effective 2026-09-10; commercial use permitted; no accuracy warranty), [docs](https://gold-api.com/docs), [FAQs](https://gold-api.com/faqs) and [pricing](https://gold-api.com/pricing) stay as already recorded; no paid/keyed/historical endpoint is added — `/history` and `/ohlc` require a key (free plan: 10 req/hour shared) and the project avoids them unless separately authorized. Serialized candles carry disclosure that they are sample-derived, not exchange OHLC and not for redistribution as exchange data. |
| Scope guards | No cTrader code, credentials, OAuth, trading or order execution; no new provider; no broker data. |

---

## 13. Performance considerations

| Area | Assessment / design rule |
|---|---|
| Data volume | Live polling yields up to 2,880 cycles/day, but actual stored observations, occupied 30-second slots and complete candles are lower whenever polls fail/stale/repeat or gaps occur. Reconciled local inventory at cutoff `2026-12-25T15:04:21.576181Z`: 3,900 cycles over 165,127.656256 s (1.9112 days, 3 UTC dates touched), 3,882 unique admitted observations, coverage examples `5m` 331/409 complete, `15m` 90/141, `1h` 14/37, `4h` 1/10, `1D` **0/3** (§4). Illustrative future accumulation if all polls were valid: after 30 days ~86,400 observations → 8,640 5m, 2,880 15m, 720 1h, 180 4h, 30 1D; these are upper bounds, not a completeness promise. |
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
   - Candle builder: UTC bucket boundaries for each timeframe; open/high/low/close selection; single-sample, empty bucket, gap descriptor, forming candle, duplicate/out-of-order samples; **reject missing/failed endpoint, non-USD currency, wrong symbol, invalid/future/stale `updatedAt`, non-finite/non-positive price; exact-`updatedAt` deduplication must not inflate sample_count/occupied slots/coverage; missing samples must lower coverage and never be forward-filled/interpolated**; `sample-derived` labels; rejection of tick/unsupported timeframes.
   - Read-only inventory tool (`tools/live_inventory.py`, tests `tests/test_live_inventory.py`): aggregate-only output (no raw prices), SQLite `mode=ro`, missing DB explicit failure without creating a file, stored `meta.mode == LIVE` isolation (reject `SIMULATED`, missing `meta`/`meta.mode`, unknown/malformed/invalid modes and `runtime/simulated.sqlite3` regardless of filename, with exit 2 and no report), cutoff exclusion, per-day overlap/nominal slots, gap bins/percentiles, usable-data-time thresholds, occupied-slot coverage and complete-bucket rules, daily completeness, endpoint/currency/price/freshness/duplicate admission, and DB immutability during both successful and rejected reads.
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

## 15. Phased implementation plan (Phase 1 accepted; every later phase requires separate owner approval and none is started)

| Phase | Deliverable | Key outputs | Exit gate |
|---|---|---|---|
| **0 (this task)** | Design proposal | `specifications/charting-workspace.md`, ROADMAP entry, dated report | Independent adversarial audit + owner approval of design and §16 decisions |
| **Phase 1** | Data layer — **implemented 2026-12-26** (owner-authorized Phase 1 ONLY; see §20) | Provider interface, Gold-API snapshot adapter over `raw_cycles`, candle builder, read-only `/api/market/status` and `/api/market/candles`, provenance/freshness/quality payloads, unit tests | API contract tests pass; no scoring files changed; owner reviews sample responses |
| **Phase 2** | Candlestick workspace UI | Vendored pinned chart library (licence/attribution verified), five timeframes, live updates at existing cadence, zoom/pan/crosshair, price/time inspection, source/freshness/quality labels | Browser checks and screenshots; CSP clean |
| **Phase 3** | Indicators | Pure-Python indicator engine, read-only `/api/indicators`, UI add/configure/remove per timeframe, overlays and separate panes, golden-vector tests | Indicator tests pass; defaults documented as non-recommendations |
| **Phase 4** | Drawings + persistence | Four drawing tools, canonical time/price model, cross-timeframe rendering, versioned browser workspace store with corruption/migration handling, export/import | Reload/restart persistence and cross-timeframe browser checks |
| **Phase 5** | GSI integration | Outer exhaustion ring + legend with owner-approved classifier/thresholds (or explicit not-configured state), GSI history panel below the chart following timeframe, five-timeframe summary strip | Independence tests pass; legend covers every colour; no aggregate number |
| **Phase 6** | Hardening & delivery | Performance measurement, accessibility, docs/README/spec updates, browser QA, dated report | Independent adversarial audit before milestone acceptance |

Each phase ships with tests, updated docs, a dated report, no changes to production GSI scoring, and no new data sources. Phase 0 design approval and written authorization for Phase 1 were given by the owner on 2026-12-26; **Phase 1 is implemented, audited and owner-accepted on 2026-12-27, and Phases 2–6 are NOT approved and NOT started.** Phase 1 acceptance does not authorize Phase 2. No further phase may start without a separate written authorization.

---

## 16. Explicit decisions requiring owner approval

**Status note (2026-12-26):** the owner approved the corrected design and gave written authorization for **Phase 1 — Data Layer ONLY** (item 1 and item 10 in part; Phase 1 is implemented in §20). Items 2–9 remain open owner decisions for later phases; **Phase 2–6 are not approved or started**. This approval does not approve Step 0A, Step 0B or GSI v1.0. **Status note (2026-12-27):** the owner completed Step 0A (feasibility prototype only) and accepted Phase 1. Acceptance does not approve Step 0B, GSI v1.0 or any Phase 2–6 work; items 2–9 remain open owner decisions.

1. **Design approval and permission to start Phase 1.** Satisfied for Phase 1 only: corrected design approved and Phase 1 authorized 2026-12-26.
2. **Chart library choice:** vendored TradingView Lightweight Charts v5 (Apache-2.0 + required attribution notice/link) with our own indicator and drawing layers — or prefer KLineChart (built-in indicators/overlays), or stay dependency-free with custom Canvas. This decides whether a third-party file enters `web/vendor/`.
3. **Exhaustion classifier and thresholds:** the method and numeric cut points for OVERBOUGHT / NEUTRAL / OVERSOLD are not approved. Owner must approve a classifier (price-only, independent of GSI) and thresholds, or explicitly accept an unconfigured ring until then. Legacy 0–40/score-42 values must not be used.
4. **Candle semantics and admission:** confirm UTC bucket boundaries, observation/availability time = `cycle_completed_at`, sample-derived OHLC labels, `volume: null`, `gold_usd`-only input with explicit USD/XAU payload validation, duplicate-`updatedAt` handling, source-age/future-skew limits (canonical 90 s / 5 s or stricter), and the quality-flag thresholds (low-coverage fraction, sampling-gap limit, minimum samples for a usable candle).
5. **Gap display and "usable" candle policy:** confirm that empty buckets are empty space (never filled), missing samples reduce occupied-slot coverage, and whether low-quality/closed-but-incomplete candles should be hidden, dimmed, or shown with a warning by default.
6. **Persistence location:** confirm browser-local persistence (IndexedDB/localStorage, mode-namespaced) with JSON export/import, or require server-side persistence (which needs a new write API, CSRF/auth review and changes to the read-only server posture).
7. **Per-timeframe GSI display and scope:** confirm that the summary cards and GSI panel are **downsampled views of one stored global GSI observation**, each labelled with actual model identity/version, original observation timestamp and existing model calculation horizons (`15m`/`30m`/`60m`), never labelled timeframe-specific sentiment and never blended. Confirm whether genuinely timeframe-specific GSI models should be pursued later only through a separate approved methodology/scope (§11.5), with new data/testing/validation requirements.
8. **Indicator defaults and computation side:** confirm the conventional default parameters in §8.1 and the server-side pure-Python indicator service (vs client-side JS computation).
9. **Daily boundary:** UTC day (proposed, consistent with the existing system) vs another market-day definition (would need an exchange/holiday calendar, currently absent).
10. **Scope boundary for the next stage:** written approval of a bounded phase (e.g. Phase 1 only) with explicit non-goals; GSI v1.0 and Step 0B remain separate approvals.

---

## 17. Risks, limitations and unresolved questions

### 17.1 Risks and limitations

- **Approximate candles by nature:** every candle is sample-derived from ~30-second last-price snapshots. Highs/lows can miss true extremes; opens/closes are first/last admitted unique samples; no volume, bid/ask or tick data. Failed/stale/invalid/duplicate samples are excluded from OHLC and coverage and disclosed only as metadata. Must stay labelled everywhere.
- **Very limited reconciled history at launch:** 3 UTC calendar dates touched but only **1.9112 elapsed days** (165,127.656256 s); 3,882 unique admitted observations; occupied-slot coverage yields 331/409 complete `5m`, 90/141 `15m`, 14/37 `1h`, **1/10 `4h`** and **0/3 `1D`** buckets (2 closed-but-incomplete dailies, 1 forming; no genuinely complete UTC daily candle). High-timeframe indicators and daily history only accumulate with time; no backfill is allowed.
- **Sampling gaps:** live store has 9 cycle gaps >120 s among 3,899 intervals and 11 accepted-observation gaps >120 s among 3,881 intervals; estimated usable-data time at ≤120 s continuity is 33.234434 h (72.4554% of accepted span). Failed polls or downtime produce flagged incomplete candles and empty buckets; indicators across gaps depend on available bars and must disclose warm-up.
- **Five-timeframe summary honesty:** the engine currently produces one global GSI observation series and supports the existing 15/30/60m model feature/outcome horizons. It does **not** produce independently validated 5m/15m/1h/4h/daily GSI models. Re-labelling downsampled global readings as timeframe-specific sentiment would misrepresent the model; the summary and panel must show model identity, original observation timestamp and actual horizons, and any genuine multi-timeframe methodology is a separate unapproved future scope (§11.5).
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
10. Is a downsampled global-GSI view sufficient for the five-timeframe summary (with model identity, original timestamp and 15/30/60m horizons clearly labelled), or does the owner want to commission a separate future multi-timeframe GSI methodology (§11.5) with its own data/testing/validation scope?

---

## 18. Data provenance disclosures to carry into any implementation

Every chart surface must display:

- `Source: Gold-API.com (aggregator, ~30 s polled snapshots; not exchange-level data); chart input only endpoint gold_usd /price/XAU (payload currency USD)`.
- `Candles: SAMPLE-DERIVED OHLC from periodic last-price observations — not exchange/broker OHLC; no volume`.
- `Missing/failed/stale/duplicate samples are excluded from candles and coverage; empty buckets are gaps, never filled or interpolated`.
- `Freshness: updated X s ago · LIVE / STALE / UNAVAILABLE / SIMULATED` (matching existing labels).
- `Indicator defaults are conventional starting points, not trading recommendations`.
- `GSI is directional sentiment (0–100), not a probability or trading signal. Exhaustion classification is separate from the GSI direction.`
- `Five-timeframe summary entries are downsampled views of one stored global GSI observation (model id/version, original timestamp, feature horizons 15/30/60m); not independently calculated timeframe-specific GSI models.`
- `LIVE` vs `SIMULATED` mode labels and the persistent simulated banner remain in force.

---

## 19. References (primary sources accessed 2026-12-26)

These are the primary public sources used for the provider and library claims above. Access date: **2026-12-26**. Licensing summaries are not legal advice; the pinned vendored release's own `LICENSE` and `NOTICE` files must be included and re-checked at Phase 2.

**Gold-API.com**

| Ref | Primary source | Material claims supported |
|---|---|---|
| G1 | [API documentation](https://gold-api.com/docs) | Base URL `https://api.gold-api.com`; `/symbols`, `/price/<SYMBOL>` (USD default; currency suffix endpoints such as `/price/XAU/CAD`), history and OHLC endpoint documentation |
| G2 | [FAQs](https://gold-api.com/faqs) | `/price` free with 6 requests/second; prices update every 30 s; `/history` and `/ohlc` require an API key; free plan 10 requests/hour shared between history and OHLC; `updatedAt` meaning and currency suffix support |
| G3 | [Pricing](https://gold-api.com/pricing) | Free: real-time up to 6 req/s and 10 requests/hour to price history API **or** OHLC endpoint; Premium $10/month: unlimited requests incl. history and OHLC, minute/hour aggregations |
| G4 | [Terms of Service](https://gold-api.com/terms) | Effective 2026-09-10; commercial use permitted; no accuracy warranty |
| G5 | [llms.txt](https://gold-api.com/llms.txt) | `updatedAt` is last-fetch ISO UTC; ~30 s price update cadence, 30 s client cache guidance, 6 req/s limit, UTC history groupings |

**TradingView Lightweight Charts (evaluated release v5.4.0)**

| Ref | Primary source | Material claims supported |
|---|---|---|
| L1 | [Repository](https://github.com/tradingview/lightweight-charts) · [v5.4.0 release](https://github.com/tradingview/lightweight-charts/releases/tag/v5.4.0) | Evaluated release/version |
| L2 | [LICENSE v5.4.0](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/LICENSE) · [NOTICE v5.4.0](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE) | Apache-2.0 licence and required TradingView attribution notice/link |
| L3 | [Docs](https://tradingview.github.io/lightweight-charts/docs) · [API reference](https://tradingview.github.io/lightweight-charts/docs/api) | Pan/zoom (`handleScroll`/`handleScale`), crosshair, time/price scales and series APIs |
| L4 | [Panes](https://tradingview.github.io/lightweight-charts/docs/panes) · [Plugins/primitives intro](https://tradingview.github.io/lightweight-charts/docs/plugins/intro) · [Plugins index](https://tradingview.github.io/lightweight-charts/plugins) | v5 panes, custom series/primitives; no built-in standard indicators or drawing tools observed in docs |

**KLineChart (evaluated release v10.1.1)**

| Ref | Primary source | Material claims supported |
|---|---|---|
| K1 | [Repository](https://github.com/klinecharts/KLineChart) · [v10.1.1 release](https://github.com/klinecharts/KLineChart/releases/tag/v10.1.1) · [LICENSE](https://github.com/klinecharts/KLineChart/blob/main/LICENSE) | Evaluated release/version; Apache-2.0 |
| K2 | [Quick start](https://klinecharts.com/en-US/guide/quick-start) · [Indicator guide](https://klinecharts.com/en-US/guide/indicator) · [Overlay guide](https://klinecharts.com/en-US/guide/overlay) | Candle, pan/zoom, crosshair, panes; built-in indicators incl. MA/EMA/SMA/BOLL/MACD/RSI/KDJ/DMI; built-in straight/segment/price-line overlays; Pro link |
| K3 | [Pro docs](https://pro.klinecharts.com/en-US) | Additional Pro features are separate; not required for the evaluated open-source alternative |

**TradingView Advanced Charts / Charting Library (rejected on licensing)**

| Ref | Primary source | Material claims supported |
|---|---|---|
| T1 | [Product page](https://www.tradingview.com/advanced-charts/) · [Documentation](https://www.tradingview.com/charting-library-docs/) | Proprietary product and official distribution channel |
| T2 | [Quick start](https://www.tradingview.com/charting-library-docs/latest/quick-start) | Library is not redistributable and is prohibited from use in public repositories; free-offering/agreement restrictions apply |

---

## 20. Phase 1 implementation record (2026-12-26)

**Status:** Owner approved the corrected design and authorized **Phase 1 — Data Layer ONLY**. Phase 1 is implemented, tested and pushed (implementation commit `d739e9f3c8b8d3b69820049864286eb06f383358` on baseline `41e76d66f85e17b106b1c17ac06ac9680caddbd1`), with three targeted audit corrections and one final `range` correction pushed on 2026-12-27 (commits `96a7958e7770c7d62fa773e3664ca1866452a53f` and `ca2b94fbf676055429dc8a83dfd69d14110fe6a0`; §20.6). **Phase 1 is OWNER-ACCEPTED on 2026-12-27; acceptance does not authorize Phase 2. Phases 2–6 remain NOT approved and NOT started.** Step 0A is COMPLETED and OWNER-APPROVED on 2026-12-27 as a feasibility prototype only; Step 0B is NOT approved and NOT started. The implementation report is `reports/2026-12-26-charting-workspace-phase1-data-layer.md`; the correction report is `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`; the owner-approval record is `reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md`.

### 20.1 Implemented files

| File | Role | Status |
|---|---|---|
| `gsi/marketdata/base.py` | `MarketDataProvider` interface, error types, schema version constants | Implemented |
| `gsi/marketdata/candles.py` | Pure admission, rejection/deduplication, UTC bucket aggregation, quality and gap metadata | Implemented |
| `gsi/marketdata/gold_api.py` | `GoldApiSnapshotProvider`: read-only SQLite `raw_cycles` access, stored `meta.mode` enforcement, status and candle payloads | Implemented |
| `gsi/marketdata/__init__.py` | Package exports | Implemented |
| `gsi/chart_api.py` | Strict query validation and payload builders for the two endpoints | Implemented |
| `gsi/server.py` | Adds `GET`/`HEAD /api/market/status` and `GET`/`HEAD /api/market/candles`; `AppContext.market_provider()`; config-derived freshness limit. Existing routes, static whitelist, CSP, security headers and method policy unchanged | Extended |
| `tests/test_marketdata.py` | Input admission, aggregation, storage/mode-isolation and provider tests (pytest) | Implemented |
| `tests/test_chart_api.py` | HTTP tests for status, candles, errors, HEAD, methods, stale/unavailable/simulated and mode rejection (unittest) | Implemented |

Not created or changed: `gsi/marketdata/ctrader.py` (not created), `gsi/indicators.py`, `gsi/exhaustion.py`, frontend modules, vendored chart libraries, `web/`, `configs/`, engine, collector, `gsi/db.py` schema, historical research package, runtime databases. No new data source, network call, polling change or trading code exists.

### 20.2 API contract (read-only; Phase 1)

**`GET`/`HEAD /api/market/status`** — no parameters; any query parameter returns JSON 400. The payload includes schema version, `ok`, `generated_at_utc`, `cutoff_utc`, `symbol` (`XAUUSD`), provider/source identity (endpoint key `gold_usd`, endpoint URL, expected symbol/currency, `bar_basis: periodic_last_price_snapshots`, `source_class: sample-derived`, `is_exchange_ohlc: false`), `capabilities`, `volume_supported: false`, `disclosure`, `data_mode` (`LIVE`/`SIMULATED`), `simulated`, `price_included: false`, `storage` (`read_only: true`, `sqlite_uri_mode: "ro"`, `query_only: true`, `stored_mode`, required stored mode, `mode_source: "meta.mode"`), `data_state` (`AVAILABLE` / `NO_VALID_OBSERVATIONS` / `UNAVAILABLE`), `freshness` (`state`: `LIVE`/`STALE`/`UNAVAILABLE`, `age_seconds` measured from the latest accepted observation's source `updatedAt`, `latest_accepted_observation_utc`, `latest_accepted_source_time_utc` and limit seconds), `connection` (`CONNECTED`/`STALE`/`UNAVAILABLE`, last attempt/success, trailing rejected cycles, last error), `observations` (cycles considered, excluded after cutoff, accepted unique, rejected total, rejection reasons, trailing rejections, observation-time field `cycle_completed_at`, source-timestamp field `updatedAt`, dedupe rule, limits), `latest_observation` (timestamps and source age only), and `warnings`. No raw price is included.

**`GET`/`HEAD /api/market/candles`** — query parameters:

- `timeframe` (required): exactly one of `5m`, `15m`, `1h`, `4h`, `1D`. Tick formats and all other timeframes are rejected with JSON 400.
- `from`, `to` (optional): timezone-aware ISO-8601 timestamps. Filter by bucket start: `from <= bucket_start < to`. Naive timestamps, invalid timestamps and `from > to` return JSON 400.
- `limit` (optional): integer 1–10,000; default 2,000. When more observed buckets match, the most recent `limit` observed buckets are returned and `truncated` is `true`.

Unknown or repeated query parameters return JSON 400. The payload includes schema version, `ok`, `generated_at_utc`, `cutoff_utc`, `symbol`, `timeframe`, `interval_seconds`, provider/source metadata, `bar_basis`, `source_class`, `is_exchange_ohlc: false`, `volume_supported: false`, `disclosure`, `data_mode`, `simulated`, `request` (`timeframe`, `from_utc`, `to_utc`, `limit`), `storage`, `state` (`AVAILABLE` / `NO_DATA_IN_RANGE` / `NO_VALID_OBSERVATIONS` / `UNAVAILABLE`), `range`, `candles` (closed buckets ascending), `forming_candle` (current bucket or `null`, never in `candles`), `gaps` (`start_utc`, `end_utc`, `buckets_missing`, `timeframe`), `truncated`, `total_observed_buckets_in_range`, `quality_summary`, `observations`, `freshness`, and `warnings`. `gaps` lists missing closed buckets inside the effective span: from the requested `from` bucket boundary when `from` is supplied (unless `limit` truncation removes earlier buckets, then from the first returned observed bucket), otherwise from the first returned observed bucket; the span ends at the last closed bucket allowed by the cutoff and `to`, so an unclosed forming bucket is never reported as missing. `range` covers returned observed buckets (including a forming candle) and reported gap buckets; when no observed candles are returned but gaps are reported, `range` is the combined gap extent (`from_utc` = first gap `start_utc`, `to_utc` = last gap `end_utc`); when neither candles nor gaps are returned, `range` is `null`. `quality_summary.rejected_samples_by_reason` is scoped to the requested `from`/`to` window (cutoff-scoped for unbounded requests, including unplaceable timestamps only when unbounded); `observations.rejection_reasons` remains cutoff-wide.

Each candle contains: `symbol`, `timeframe`, `bucket_start_utc`, `bucket_end_utc`, `open`, `high`, `low`, `close`, `volume: null`, `sample_count`/`unique_valid_samples`, `occupied_slots`, `nominal_samples`, `coverage_ratio`, `bar_basis`, `source_class`, `is_exchange_ohlc: false`, `is_closed`, `is_complete`, `is_forming`, `source_id`, `provenance`, and `quality` (`flags`, sample/occupied/nominal/missing counts, coverage, sample-to-nominal ratio, internal/start/end gaps, first/last observation availability times, first/last source times, rejected/stale/duplicate/endpoint-failure/other rejection counts).

Storage/mode failures (missing/malformed `meta.mode`, mode mismatch, missing `raw_cycles`, unreadable database) return JSON 503 with `error_code: MARKET_DATA_STORAGE_REJECTED`; missing database or empty store returns 200 with explicit `UNAVAILABLE` state and warnings. Other HTTP methods on both routes return the existing JSON 405 with `Allow: GET, HEAD`. Existing static/CSP/security headers are unchanged; both routes use `Cache-Control: no-store`.

### 20.3 Data-quality behaviour implemented vs deferred

Implemented exactly as §3.1: `gold_usd` only; explicit `ok`/payload/symbol/currency/price/`updatedAt` validation; timezone-aware `updatedAt` required (naive rejected); future > 5 s and stale > 90 s rejected (limit taken as the stricter positive `quality.max_source_age_seconds` across active configs; canonical value currently 90 s); exact-`updatedAt` deduplication keeping earliest `(cycle_completed_at, id)`; `cycle_completed_at` as availability time and UTC bucket assignment; causal exclusion of cycles after the cutoff; rejection reason codes; gaps with `buckets_missing` inside the effective span and never for an unclosed forming bucket; forming candle never complete; non-hiding quality flags `forming`, `incomplete`, `single_sample`, `sampling_gap` (existing 120 s `max_gap_seconds` convention); `coverage_ratio = occupied 30 s slots / nominal samples`; no interpolation/forward-fill/volume fabrication. Rejected observations never enter OHLC, sample counts or coverage; they appear only in diagnostics. `quality_summary.rejected_samples_by_reason` is window-scoped (`from <= bucket_start < to`); freshness is measured from the latest accepted observation's source `updatedAt` (not `cycle_completed_at`), with `LIVE` when `age_seconds <= limit_seconds` and `STALE` otherwise.

Deferred (owner decisions still open; proposal only, not implemented): `low_coverage` coverage-fraction threshold, display quality labels (`QUALITY_OK`, `LOW_SAMPLE_COVERAGE`, `GAP_DETECTED`, `FORMING`, `NO_DATA_GAP`), any UI rule for low-quality candles, and cached layer/performance tuning.

### 20.4 Verification evidence

- `python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short` → **124 passed, 32 subtests passed** (117 before the 2026-12-27 audit corrections; 123 before the final range correction).
- `python -m pytest tests/ -q --tb=short` → **377 passed, 120 subtests passed** (baseline before Phase 1: 253 passed, 88 subtests passed; 370 before the 2026-12-27 audit corrections; 376 before the final range correction).
- `python -m unittest discover -s tests -t . -p "test_*.py"` → **Ran 187 tests, OK** (baseline: 174; unchanged by the 2026-12-27 corrections, whose new tests are pytest functions).
- `git diff --check` clean; scope check: only the 8 Phase 1 code/test files changed in the implementation commit; documentation, ROADMAP and report in the follow-up documentation commit.
- Read-only smoke against the local gitignored `runtime/live.sqlite3`: SHA-256 and directory entries unchanged after `status` and `candles` calls; 3,882 unique accepted observations, 18 rejected cycles, status `AVAILABLE`/`STALE` at the current clock, 3 closed incomplete 1D candles with **0 complete**.
- No test or tool uses the real network; no runtime database is committed.

### 20.5 Known limitations and scope boundary

- Candles are sample-derived from ~30 s last-price snapshots; they are not exchange/broker OHLC and have no volume, bid/ask or tick data.
- Accumulated history is short: at the last reconciled cutoff there were 0 genuinely complete UTC daily candles and 1 complete 4h bucket. Indicators that need closed bars are Phase 3 and not started.
- When stored data stops before the request cutoff, missing closed buckets up to the start of the cutoff bucket are reported in `gaps`; the unclosed forming bucket is never reported as missing, and the forming candle is `null` if the cutoff bucket has no observations.
- Unbounded requests do not describe periods before the first returned observed bucket as gaps; bounded requests start the gap span at the requested `from` bucket boundary unless `limit` truncation removes earlier buckets.
- An empty bounded window whose closed buckets have elapsed reports its gap extent in `range` even though `candles` is `[]`; `range` is `null` only when neither candles nor gaps are returned. No candles are generated for missing buckets.
- Simulated mode is supported only through the isolated simulated store with `meta.mode == "SIMULATED"` and explicit `SIMULATED` labels; a live provider rejects it and vice versa.
- **Phase 1 acceptance does not authorize Phase 2 or any later phase.** No chart UI/library, indicators, drawings, workspace persistence, exhaustion ring/classifier, GSI scoring/model change, new data source, collector cadence change, cTrader/broker connection, credentials/OAuth, paid/keyed endpoint or trading code exists. Phases 2–6 remain NOT approved and NOT started. Step 0A is COMPLETED and OWNER-APPROVED on 2026-12-27 as a feasibility prototype only; Step 0B is NOT approved and NOT started.

### 20.6 Audit correction record (2026-12-27)

Three targeted defects in commit `76e8a84` were corrected in commit `96a7958e7770c7d62fa773e3664ca1866452a53f` and pushed (`76e8a84..96a7958 main -> main`). A fourth, remaining defect in the same `aggregate_candles` `range` construction was corrected in commit `ca2b94fbf676055429dc8a83dfd69d14110fe6a0` (`fix(charting): report range from gap buckets when no candles are returned`); full details are in `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`.

| Location | Correction |
|---|---|
| Gap reporting (`candles.py`, `aggregate_candles`) | Gaps now start at the requested `from` bucket boundary when `from` is supplied and not truncated (otherwise the first returned observed bucket), and end at the last closed bucket allowed by the cutoff and `to`. An unclosed forming bucket is never reported as missing, so gap `end_utc` never passes the cutoff. Empty bounded windows with elapsed closed buckets report gaps. |
| Final `range` correction (`candles.py`, `aggregate_candles`) | `range` is no longer assigned only when observed candles are returned. When no candles are returned but gaps are reported, `range` is the combined gap extent (`from_utc` = first gap `start_utc`, `to_utc` = last gap `end_utc`); when neither candles nor gaps are returned, `range` stays `null`. Observed-candle behavior, UTC alignment, `from`/`to` filtering, cutoff handling, forming-bucket exclusion, limit truncation, gap compression and counts are unchanged. No candles are generated for missing periods. |
| Rejection summary (`candles.py`, `aggregate_candles`) | `quality_summary.rejected_samples_by_reason` is scoped to the requested `from`/`to` window (`from <= bucket_start < to`) and matches the window rejection state; unbounded requests keep cutoff-wide counts including unplaceable timestamps. Per-candle counts remain bucket-scoped; `observations.rejection_reasons` remains cutoff-wide. |
| Freshness (`gold_api.py`, `_freshness`) | `freshness.age_seconds = max(0, now - latest accepted source updatedAt)`, `state = LIVE` when `age_seconds <= limit_seconds` else `STALE`; `latest_accepted_source_time_utc` added; `latest_accepted_observation_utc` remains `cycle_completed_at`. |

Verification after the final correction: `python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short` → **124 passed, 32 subtests passed**; `python -m pytest tests/ -q --tb=short` → **377 passed, 120 subtests passed**; `python -m unittest discover -s tests -t . -p "test_*.py"` → **Ran 187 tests, OK**; `git diff --check` clean. The final correction changed only `gsi/marketdata/candles.py` and `tests/test_marketdata.py` (2 files, 33 insertions, 1 deletion); earlier correction commit `96a7958` changed `gsi/marketdata/candles.py`, `gsi/marketdata/gold_api.py`, `tests/test_marketdata.py` and `tests/test_chart_api.py`. Phase 1 was audited and OWNER-ACCEPTED on 2026-12-27; Phase 1 acceptance does not authorize Phase 2; Phases 2–6 remain NOT approved and NOT started; Step 0A is COMPLETED and OWNER-APPROVED on 2026-12-27 as a feasibility prototype only; Step 0B is NOT approved and NOT started.
