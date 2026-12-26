# GSI Step 0A — Data Source Register

**Project:** GSI Step 0A — browser-based intraday Gold Sentiment Index feasibility prototype
**Register date:** 2026-12-24 (discovery and verification 2026-12-23 to 2026-12-24 UTC); updated 2026-12-26 for charting-workspace audit wording on key-gated Gold-API history/OHLC (free-tier vs Premium limits)
**Scope:** free, keyless, publicly accessible sources only. No paid subscriptions, no broker/OAuth credentials, no access-control bypass, and no trading integration.
**Live mirror of most of this register:** `GET /api/sources` (assembled from `gsi/providers.py`, `gsi/context.py` and the active configs).

This register records what is used, what is explicitly context-only, what was rejected, and why. Source status in the app uses the labels `LIVE`, `DELAYED`, `HISTORICAL`, `STALE`, `UNAVAILABLE` and `SIMULATED` (plus `SCHEDULED` for forward-looking official calendar events). The six dashboard provenance labels are described at the end.

---

## 1. Live scoring inputs (used in GSI)

| Provider | Role | Status label in app | Used in score? | Endpoints / URL | Refresh | Access notes |
|---|---|---|---|---|---|---|
| **Gold-API.com** | Eight no-key public price endpoints: gold, silver and six per-USD FX rates | `LIVE` — `HISTORICAL` in stored history rows | Yes (only live input source) | `https://api.gold-api.com/price/XAU`, `/price/XAG`, `/price/XAU/EUR`, `/price/XAU/GBP`, `/price/XAU/JPY`, `/price/XAU/CAD`, `/price/XAU/CHF`, `/price/XAU/SEK` | Provider description: about every 30 seconds. Collector polls at `:15` and `:45` UTC (30-second cadence) | Free, no API key. Described as an aggregator of unnamed upstream providers, **not exchange-level** data and not COMEX order flow. The service's inbound rate guidance (max 6 requests/second) is respected: collector issues 8 sequential GETs spaced ~0.25 s apart (well under 6 req/s) and sends a project-specific User-Agent. |

**Derived series computed locally from the same Gold-API poll cycle**

| Derived series | Construction | Live input coverage | Explicit disclosure |
|---|---|---|---|
| **Synthetic USD basket** | Official ICE U.S. Dollar Index formula applied to the six live per-USD FX rates in the same cycle: `50.14348112 × EURUSD^(−0.576) × USDJPY^(0.136) × GBPUSD^(−0.119) × USDCAD^(0.091) × USDSEK^(0.042) × USDCHF^(0.036)` | `XAU/EUR`, `XAU/GBP`, `XAU/JPY`, `XAU/CAD`, `XAU/CHF`, `XAU/SEK` | Always labelled **“Synthetic USD basket — not official ICE DXY.”** No ICE quote is fetched or redistributed. Formula attribution: ICE USDX FAQ, `https://www.ice.com/publicdocs/USDX_FAQ.pdf` (documentation reference only; fetched as methodology research, not as live data). |

**Why no pre-seeded minute history:** Gold-API `/history` and `/ohlc` require an API key (not exclusively paid: the free plan includes 10 requests/hour shared between the price-history API and the OHLC endpoint, while Premium at $10/month offers unlimited history/OHLC with minute/hour aggregations — see `https://gold-api.com/faqs` and `https://gold-api.com/pricing`, accessed 2026-12-26). That gate was not bypassed and no key was used. The prototype therefore accumulates its intraday history only through its own live 30-second polling. The first ~150 cycles (about 75 minutes) are warm-up during which every score is suppressed (`insufficient_baseline`) until 60-minute returns exist and 30 strictly prior valid subfeature observations exist per factor. The baseline rolls continuously across session classes, so session transitions do not restart warm-up.

**Live cycle quality checks (config-driven):** each required endpoint must be finite and positive, source age ≤ 90 s relative to the cycle evaluation instant, within-cycle source skew ≤ 5 s, cross-endpoint skew ≤ 5 s, anchors within 90 s of their cutoffs, no gaps > 120 s between window anchors, returns within sanity limits, and each subfeature needs 30 prior baseline samples pooled across sessions. Failures suppress the whole model score; nothing is imputed or back-filled. See `specifications/GSI-browser-prototype-methodology.md`.

---

## 2. Context-only sources (never enter the live GSI score)

These are fetched server-side, cached in SQLite with a 6–12 hour TTL (refreshed through explicit local write paths such as the collector/rebuild/export CLI), and shown on the dashboard with explicit provenance labels. Browser GET endpoints are read-only and never fetch or mutate the cache. None is used in the live score, factor calculation, or forward-outcome statistics.

| Provider | Role | Status label | URL | Notes / access |
|---|---|---|---|---|
| **U.S. Treasury — Daily Treasury Par Yield Curve Rates** | Daily 2Y, 10Y yields and 10Y–2Y spread context | `HISTORICAL` (prior business day, official) | `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv` | Official public CSV, no key. Tries current year, then previous year. Context only; excluded from score because it is daily, not intraday. |
| **Frankfurter API — ECB daily reference rates** | Daily FX cross-check of the synthetic USD basket | `DELAYED` | `https://api.frankfurter.dev/v1/latest?base=USD&symbols=EUR,GBP,JPY,CAD,CHF,SEK` | Free, no key; mirrors ECB euro foreign exchange reference rates published once per TARGET business day (~16:00 CET). Not an intraday quote; context only. |
| **Federal Reserve Board — FOMC meeting calendar** | Official scheduled FOMC meeting dates | `SCHEDULED` (calendar) | `https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm` | Public HTML calendar parsed to date-level events. Context only; no expectation/surprise data. |
| **U.S. BEA — Release Schedule** | Official BEA statistical release dates (CPI/NFP are not BEA releases) | `SCHEDULED` (calendar) | Data: `https://apps.bea.gov/API/signup/release_dates.json`; page: `https://www.bea.gov/news/schedule` | Public machine-readable `release_dates.json` referenced from the BEA schedule page; no key. BEA releases only. |

**Context gap (disclosed in the app):** the **BLS CPI / NFP release calendar is `UNAVAILABLE`**. `https://www.bls.gov/schedule/` returned **HTTP 403** during discovery. The prototype does not bypass that access control, does not spoof headers or solve challenges, and does not invent dates or substitute a third-party scrape. The dashboard lists this gap in its calendar limitations.

**Context failure handling:** a context source that fails is shown as `STALE` (if previously cached) or `UNAVAILABLE`; it is never fabricated and never affects a GSI score. Live mode never falls back to simulated data.

---

## 3. Excluded factors (declared in both configs)

Both active configs declare these factors in `excluded_factors`; the dashboard, `/api/sources`, `/api/config` and exports list them. They are **not** proxied by price or by another asset. Excluding them reduces the active composite to three provisional factors; weights of the active factors are fixed and sum to 1. There is no runtime weight redistribution.

| Excluded id | Label | Reason | Status |
|---|---|---|---|
| `order_flow` | Order flow / liquidity | No verified free source for COMEX aggressor-side flow, depth or volume. Price-only proxies would misrepresent the factor. | `UNAVAILABLE` |
| `treasury_yields_live` | U.S. Treasury yields (live) | Official Treasury par yields are daily context only; no permitted keyless intraday yield feed was found. | `UNAVAILABLE` |
| `safe_haven` | Safe-haven / equity volatility | No verified free, redistribution-permitted live ES futures or VIX feed; no ETF or index proxy was substituted. | `UNAVAILABLE` |

---

## 4. Discovered and rejected sources

Discovery was performed only through ordinary HTTP requests and public documentation. Access controls, paywalls, credential prompts and JavaScript verification walls were respected and not circumvented. No source below is called by the running prototype.

| Candidate | Intended role | Outcome / reason for rejection |
|---|---|---|
| **Yahoo Finance** | Intraday gold / silver / FX / DXY proxies | Rejected. Terms of Service restrict automated collection/redistribution (cited during discovery as Yahoo Terms §2(d)(ix)); not scraped. No workaround attempted. |
| **Stooq** | Free historical/intraday CSV data | Rejected. Download endpoint sits behind a JavaScript verification/access wall; no bypass attempted. |
| **Massive / Polygon** | Intraday metals / FX aggregates | Rejected. Free tier is delayed (~30 minutes) and requires an API key; not suitable as live input for a 30-second prototype and key gating was not bypassed. |
| **cTrader / broker feeds** | Spot gold / FX / order-flow-adjacent data | Rejected. Requires broker account and OAuth/credentials; conflicts with the no-subscription/no-broker-credential constraint. No order execution integration is present or planned in Step 0A. |
| **FRED (St. Louis Fed)** | Treasury yields / macro series | Rejected for live use. Requires registration API key; daily series anyway. Treasury official CSV provides the daily context without a key. |
| **Deriv public WebSocket** | Live gold / FX ticks | Rejected. No USDSEK coverage for the synthetic USD basket and terms/redistribution were unclear for this use. Not connected by the prototype. |
| **BLS schedule pages** | CPI / NFP event dates | Returned HTTP 403. Not bypassed. Disclosed as `UNAVAILABLE` calendar gap. |
| **ICE official DXY quote feed** | Direct dollar index | Not used. Index quote redistribution is licensed; only the public methodology formula is applied to our synthetic basket and labelled as not official DXY. |
| **Gold-API minute/hour history** | Warm-start intraday history | Key-gated: `/history` and `/ohlc` require an API key. Free plan allows 10 requests/hour shared between price history and OHLC; Premium ($10/month) is unlimited. Not requested with credentials and not bypassed; the project avoids key-gated endpoints unless separately authorized, so history is accumulated by live polling only. |

---

## 5. Polling, caching and load policy

- **Live collector cadence:** one poll cycle at `:15` and `:45` UTC (every 30 s), aligning at least in part with the provider's ~30 s update cadence. Each cycle makes 8 sequential GETs with a 0.25 s gap (≈ 4 requests/s while active, zero between polls), under the provider's 6 req/s guidance. No parallel request bursts are used against the provider.
- **Cycle timestamps:** `cycle_received_at` is stamped before fetching; `cycle_completed_at` is stamped after the last endpoint returns. Both are stored with each raw cycle.
- **No silent fill:** a failed endpoint is stored as `ok=false` in the raw cycle and causes quality failure for any model requiring it. No value is carried forward, interpolated, or filled from a different source.
- **Context cache TTLs:** Treasury 6 h, Frankfurter 6 h, FOMC 12 h, BEA 12 h. Context is refreshed through explicit local write paths (collector/rebuild/export/CLI) when expired. Browser GET endpoints are read-only: `/api/context` serves cached data as `OK`/`STALE`/`UNAVAILABLE`, and `?refresh=1` is rejected with JSON `400`.
- **No UI third-party requests:** the browser app loads only local static files with a strict `Content-Security-Policy` (`default-src 'self'`); no CDN, web fonts, analytics, or external images.
- **No paid/keyed sources:** no API keys or credentials are stored or read anywhere in the project.

---

## 6. Provenance labels used in the app

| Label | Meaning |
|---|---|
| `LIVE` | Real Gold-API observation currently passing quality checks and fresh within the configured 90-second limit. |
| `DELAYED` | Real source with known slower cadence (e.g. daily ECB rates via Frankfurter); context only, never in the live score. |
| `HISTORICAL` | Stored older observation, prior-day official daily data, or historical row in the observation browser; not a current live reading. |
| `STALE` | Real data exists but freshness/skew checks failed, cached context refresh failed, or cached context is expired on a read-only GET; affected score is suppressed and not shown as live. |
| `UNAVAILABLE` | Missing required history, baseline or input, or a source that is blocked/not usable; no invention or substitution. |
| `SIMULATED` | Synthetic demonstration fixture stored only in the isolated simulated database; never real market observations. |
| `SCHEDULED` | Official forward-looking calendar events (FOMC, BEA) in context panels. |

---

## 7. Data-mode isolation and reproducibility notes

- Live store: `runtime/live.sqlite3`; simulated store: `runtime/simulated.sqlite3`. Each database carries a `meta.mode` label (`LIVE` or `SIMULATED`); `db.connect(path, mode)` raises `ModeMismatchError` and refuses to open a store under the wrong mode. Live mode never falls back to simulated data.
- Simulated data is generated only via `python run.py simulate ...` (or `run --simulated`), lives in its own store, shows a persistent non-dismissible banner and `SIMULATED` badges, always carries `simulated: true`/`SIMULATED` labels plus a `SIMULATED DATA` warning, and exports only to `exports/simulated/`.
- Live data can be re-ingested idempotently from raw JSONL (`python run.py import-raw --path runtime/raw_polls.jsonl`). Raw cycles are content-addressed by canonical payload hash.
- No raw API response bodies or credentials beyond the raw poll cycles are stored. Export manifests in `exports/live/export_manifest.json` and `exports/simulated/export_manifest.json` record file sizes and SHA-256 hashes.
- This register reflects discovery on 2026-12-23/24. Provider terms and endpoints can change; re-verify before any extension beyond Step 0A. Nothing here is legal advice or a redistribution license for third-party data.
