# GSI Step 0A — Charting Workspace Design Audit Corrections

**Date:** 2026-12-26
**Baseline:** design commit `4b60240e5954a9b8a7b95120014a8d56c9e81951` on `main` (`origin` = `https://github.com/ace2013hieco-aa/Gold-Index.git`), which sits on `46cccf3`.
**Status:** Documentation, design-specification and read-only inventory-tooling correction only. **Step 0A remains pending owner review and is NOT approved.** No chart workspace, chart API, Phase 1 or later phase, implementation, new data source, keyed/paid feed, cTrader connection, broker credential/OAuth, trading feature, GSI model/weight/scoring change, historical holdout use, or legacy 0–40/score-42 promotion is included or authorized.

This report records the four audit defects raised against the design proposal, the exact corrections applied, the supporting calculations/evidence, the new read-only inventory tool and tests, and the decisions still reserved to the owner.

---

## 1. Defects and corrections

| Defect | Problem in baseline design | Correction applied |
|---|---|---|
| **1 — Five-timeframe summary honesty** | The spec could be read as claiming five timeframe-specific GSI readings/models; it did not clearly distinguish GSI observation frequency, existing model horizons (15/30/60 m), chart timeframe, display downsampling and genuine timeframe-specific calculation. | Revised `specifications/charting-workspace.md` §§1.6–1.8, 5.1–5.2, 6.2, 11.1–11.4, added §11.5; revised §16.7, §17.1–17.2, §18 and design report. Explicitly: one stored global GSI series is downsampled for display; the engine does not produce independently validated 5m/15m/1h/4h/daily GSI models; every summary card/panel entry must show actual model identity/version, original observation timestamp and calculation horizons (15/30/60 m); no timeframe-specific sentiment label, no blend/aggregate. Added a clearly separate future multi-timeframe methodology requirement (approval, data, testing, validation). |
| **2 — Historical availability reconciliation** | Launch-history claims used misleading nominal-slot estimates (`≈390/130/32/8` buckets, “3 days”, “~32.5 h”, “upper bounds of completed candles”), did not distinguish dates touched vs elapsed time vs nominal slots vs valid coverage vs completed candles, and did not report full gap statistics or genuine completeness. | Added `tools/live_inventory.py` (read-only, aggregate-metadata-only, no raw prices) with 29 tests in `tests/test_live_inventory.py`; reconciled live availability from local `runtime/live.sqlite3` at cutoff `2026-12-25T15:04:21.576181Z` using SQLite `mode=ro`; rewrote `specifications/charting-workspace.md` §§2.6, 3.2, 4, 13, 17.1 and scaled design report §§1, 4.2, 5, 6. Exact figures: 3,900 cycles; elapsed 165,127.656256 s = 45.868793 h = **1.9112 days**; **3 UTC dates touched**; 3,882 unique admitted observations; 18 rejected cycles (all `endpoint_failed`); 5,504.255209 nominal 30-second slots over elapsed span; 9 cycle gaps >120 s, 11 accepted-observation gaps >120 s; estimated usable-data time ≤120 s continuity = 119,643.963858 s = **33.234434 h** (72.4554% of accepted span); bucket counts: 5m 409 observed/331 complete, 15m 141/90, 1h 37/14, 4h 10/**1**, 1D 3/**0** (2 closed-but-incomplete, 1 forming). |
| **3 — Candle input eligibility/currency validation** | Candle rules did not normatively restrict input to the `gold_usd` endpoint, require explicit payload currency `USD`, validate finite positive price and `updatedAt`, define stale/future rejection, distinguish `updatedAt` from availability time, define duplicate source-timestamp handling or missing-sample effects on coverage/quality. The raw payload example showed `"currency":"CAD"` without stating it belonged to a different endpoint. | Revised `specifications/charting-workspace.md` §§2.2–2.3, 3.1, 3.2, 5.1–5.2, 6.2, 14 and design report §§1, 3, 4.1, 6. Clarified the shown CAD payload is endpoint key `cad_per_usd` = `GET https://api.gold-api.com/price/XAU/CAD`, **not chart input**. Chart input is only endpoint key `gold_usd` = `GET https://api.gold-api.com/price/XAU`, validated for payload `symbol == "XAU"` and `currency == "USD"` explicitly (not inferred from endpoint key). Normative admission: `ok is true`, JSON object payload, finite positive JSON-number price, parseable timezone-aware `updatedAt`, `-5 s <= (cycle_completed_at − updatedAt) <= max_source_age_seconds` (reusing canonical `FUTURE_SKEW_TOLERANCE_SECONDS = 5 s` and active model `max_source_age_seconds = 90 s`; stricter versioned owner policy allowed). Rejections never enter OHLC/sample counts/occupied slots/coverage; stale/rejected observations may be disclosed only as metadata. Availability/bucket/gap time is `cycle_completed_at`; `updatedAt` is preserved as source metadata and used for exact-timestamp dedupe (keep earliest `(cycle_completed_at, id)`, later duplicates rejected as `duplicate_source_timestamp`). Coverage = occupied 30-second slots / nominal slots, bounded ≤1; sample_count reported separately; missing samples lower coverage and create gaps; never forward-fill/interpolate/invent OHLC or volume; forming bucket never complete; quality distinguishes unique valid samples, nominal slots, occupied slots/coverage, max internal gap, failed/stale/rejected counts, forming vs complete. |
| **4 — Primary-source references and Gold-API wording** | Claims about provider and chart-library licences/features and Gold-API history/pricing were not linked to primary sources; Gold-API `/history` and `/ohlc` were described as “key/premium-gated”, which could imply exclusively paid access and was imprecise. | Added clickable reference section `specifications/charting-workspace.md` §19 (accessed 2026-12-26) and inline source links in §§2–3, 7, 12, 18; updated design report §4.1/§4.4 and this report's §4 below. Correct wording: Gold-API real-time `/price` is free with a 6 requests/second limit and ~30-second updates; `/history` and `/ohlc` require an API key; the free plan includes 10 requests/hour shared between the price-history API and the OHLC endpoint; Premium ($10/month) gives unlimited requests incl. history/OHLC and minute/hour aggregations. The project still does not call key-gated endpoints unless the owner separately authorizes them. Lightweight Charts evaluated release `v5.4.0` (Apache-2.0, required TradingView NOTICE attribution), KLineChart evaluated release `v10.1.1` (Apache-2.0), TradingView Advanced Charts rejected because official docs state the library is not redistributable and is prohibited from use in public repositories. |

---

## 2. Historical availability reconciliation: exact evidence and definitions

All figures below were computed read-only from the local gitignored `runtime/live.sqlite3` with `tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z`. The tool opens SQLite read-only (`mode=ro`, `PRAGMA query_only=ON`), never writes/creates a database, never prints raw prices, and prints aggregate metadata only. The simulated fixture (600 cycles over 300 minutes on 2026-12-23) is excluded.

**Snapshots and cycles**

| Measure | Value |
|---|---|
| Cycles in scope / cycles after cutoff excluded | 3,900 / 0 |
| First cycle (UTC) | `2026-12-23T17:12:13.919925Z` |
| Last cycle / cutoff (UTC) | `2026-12-25T15:04:21.576181Z` |
| Exact elapsed time | 165,127.656256 s = 45.868793 h = **1.9112 days** |
| UTC calendar dates touched | **3** (2026-12-23, 2026-12-24, 2026-12-25) |
| Nominal 30-second slots over elapsed span | 5,504.255209 (elapsed seconds ÷ 30; not a sample count or coverage) |
| Accepted unique observations | 3,882 (before dedupe 3,882; duplicates removed 0) |
| Distinct source timestamps (`updatedAt`) | 3,882 |
| Rejected cycles | 18, all `endpoint_failed` (all other rejection reasons 0) |

Per UTC day:

| UTC date | Cycles | Accepted | Rejected | Overlap (s) | Nominal 30 s slots |
|---|---:|---:|---:|---:|---:|
| 2026-12-23 | 816 | 816 | 0 | 24,466.080075 | 815.536003 |
| 2026-12-24 | 1,949 | 1,944 | 5 | 86,400.000000 | 2,880.000000 |
| 2026-12-25 | 1,135 | 1,122 | 13 | 54,261.576181 | 1,808.719206 |

**Source age, gaps and usable-data time**

- Source age `cycle_completed_at − updatedAt` (s), n=3,882: min 4.919925; median 9.459108; mean 10.227346; p95 13.760809; max 44.577957.
- Cycle gaps n=3,899: min 12.495805; median 30.006014; mean 42.351284; p95 33.858747; max 38,167.639802. Bins `≤30 / (30,60] / (60,90] / (90,120] / (120,180] / (180,300] / (300,900] / (900,3600] / >3600` s: `1,888 / 1,951 / 49 / 2 / 0 / 3 / 2 / 3 / 1`; 9 gaps >120 s.
- Consecutive accepted-observation gaps n=3,881: min 12.495805; median 30.006572; mean 42.547708; p95 33.852127; max 38,167.639802. Bins: `1,876 / 1,937 / 52 / 5 / 2 / 3 / 2 / 3 / 1`; **11 gaps >120 s** (9 cycle gaps plus two ~179.6 s within-session gaps on 2026-12-25 between accepted observations).
- Estimated usable-data time = sum of consecutive accepted-observation intervals ≤120 s = **119,643.963858 s = 33.234434 h**, 72.4554% of accepted span (165,127.656256 s), excluding 11 gaps totalling 45,483.692398 s. Sensitivity: ≤60 s → 115,798.065825 s (32.166129 h; 68 excluded); ≤90 s → 119,163.599984 s (33.101000 h; 16 excluded); ≤180 s → 120,003.295991 s (33.334249 h; 9 excluded); ≤300 s → 120,570.757969 s (33.491877 h; 6 excluded). This is a continuity measure, **not** coverage, complete-bucket count, calendar time or trading time.

**Definitions**

- Observation availability/bucket assignment: `cycle_completed_at`.
- UTC bucket: `bucket_start = floor_utc(availability_time, interval)` with intervals 300/900/3600/14400/86400 s.
- Nominal samples per bucket: 10/30/120/480/2,880 (30 s slots).
- Occupied slot: a 30 s nominal slot in which at least one admitted unique observation falls; an occupied slot counts once regardless of duplicate samples. `coverage = occupied_slots / nominal_samples`, bounded 0..1; `sample_count` is reported separately.
- Complete bucket: `bucket_end <= cutoff` and all nominal slots occupied. Forming bucket (`bucket_end > cutoff`) is never complete. A daily bucket requires all 2,880 slots occupied.
- Usable-data time: sum of consecutive accepted-observation gaps below the chosen threshold (default 120 s matching config `max_gap_seconds`).
- Percentiles use linear interpolation at rank `(n−1)×p`.

**Timeframe bucket results**

| Timeframe | Observed buckets | Closed (forming) | Complete | Partial/incomplete | Samples per bucket min/median/mean/max | Coverage min/median/mean/max | Buckets with internal gap >120 s |
|---|---:|---:|---:|---:|---|---|---:|
| 5m | 409 | 408 (1) | 331 | 78 | 1 / 10 / 9.491443 / 11 | 0.100000 / 1.000000 / 0.943521 / 1.000000 | 2 |
| 15m | 141 | 140 (1) | 90 | 51 | 1 / 30 / 27.531915 / 30 | 0.033333 / 1.000000 / 0.912293 / 1.000000 | 5 |
| 1h | 37 | 36 (1) | 14 | 23 | 6 / 119 / 104.918919 / 120 | 0.050000 / 0.991667 / 0.869144 / 1.000000 | 3 |
| 4h | 10 | 9 (1) | 1 | 9 | 232 / 386.5 / 388.2 / 480 | 0.483333 / 0.800000 / 0.803958 / 1.000000 | 2 |
| 1D | 3 | 2 (1) | **0** | 3 | 816 / 1,122 / 1,294 / 1,944 | 0.283333 / 0.386458 / 0.446644 / 0.670139 | 2 |

Daily buckets: 2026-12-23 closed incomplete (816 samples, occupied 816/2,880, coverage 0.283333, 2,064 missing, max internal gap 33.630157 s, start gap 61,933.919925 s, end gap 12.404064 s); 2026-12-24 closed incomplete (1,944 samples, occupied 1,930/2,880, coverage 0.670139, 950 missing, max internal gap 3,020.489157 s, start gap 43.337493 s, end gap 18,277.814074 s); 2026-12-25 forming incomplete (1,122 samples, occupied 1,113/2,880, coverage 0.386458, 1,767 missing, max internal gap 179.748889 s, start gap 19,889.825728 s, end gap 32,138.423823 s). Only complete 4h bucket: `2026-12-23T20:00:00Z`–`2026-12-24T00:00:00Z` (480/480). **Conclusion: 0 genuinely complete UTC daily candles.**

**Tool usage** (quote `"4h,1D"` in PowerShell; use UTF-8 redirection if saving output):

```sh
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z
python tools/live_inventory.py --db runtime/live.sqlite3 --cutoff 2026-12-25T15:04:21.576181Z --details "4h,1D" --json
python -m pytest tests/test_live_inventory.py -q --tb=short
```

If `runtime/live.sqlite3` is absent, the tool exits 2 with an explicit message and creates nothing; measured-history figures must then be withdrawn rather than replaced with simulated/demo data. **Addendum (same date):** the tool now also requires the database's own stored `meta.mode == 'LIVE'` and rejects `SIMULATED`/missing/invalid metadata; see §7.

---

## 3. Candle admission/currency corrections (normative summary)

1. Read only stored endpoint key `gold_usd` = `https://api.gold-api.com/price/XAU`; never substitute `cad_per_usd` or any other endpoint. The `"currency":"CAD"` example is from `cad_per_usd` = `https://api.gold-api.com/price/XAU/CAD`.
2. Require `ok is True`, payload JSON object, `symbol == "XAU"`, payload `currency == "USD"`, finite strictly positive JSON-number `price`, parseable timezone-aware `updatedAt`.
3. Reuse canonical freshness/future-skew gates: `-5 s <= cycle_completed_at − updatedAt <= active max_source_age_seconds` (currently 90 s). A stricter policy may be approved/versioned later.
4. Rejected reasons in the inventory helper: `invalid_cycle_payload`, `endpoint_missing`, `endpoint_failed`, `payload_not_object`, `symbol_mismatch`, `currency_mismatch`, `invalid_price`, `invalid_updated_at`, `future_timestamp`, `stale_source`, `duplicate_source_timestamp`. Rejected/stale/failed observations never enter OHLC, sample counts, occupied slots or coverage; they may appear only as rejection/quality metadata.
5. Deduplicate admitted observations by exact `updatedAt`, keeping earliest `(cycle_completed_at, id)`. Repeated polling of an unchanged source timestamp cannot inflate samples or coverage.
6. Buckets/gaps use `cycle_completed_at`; `updatedAt` remains source metadata.
7. Missing samples lower occupied-slot coverage and create gaps; no forward-fill, interpolation, volume fabrication or borrowing from another timeframe/provider. Forming bucket is never complete.

---

## 4. Primary sources (accessed 2026-12-26)

- **Gold-API.com:** [docs](https://gold-api.com/docs), [FAQs](https://gold-api.com/faqs), [pricing](https://gold-api.com/pricing), [terms](https://gold-api.com/terms) (effective 2026-09-10; commercial use permitted; no accuracy warranty), [llms.txt](https://gold-api.com/llms.txt). Correct wording: live `/price` free with 6 req/s, ~30 s updates, 30 s cache guidance; `/history` and `/ohlc` require an API key; free plan 10 req/hour shared between price history and OHLC; Premium $10/month unlimited requests incl. history/OHLC and minute/hour aggregations. The project avoids key-gated endpoints unless separately authorized.
- **Lightweight Charts:** [repository](https://github.com/tradingview/lightweight-charts), [v5.4.0 release](https://github.com/tradingview/lightweight-charts/releases/tag/v5.4.0), [LICENSE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/LICENSE) (Apache-2.0), [NOTICE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE) (TradingView attribution notice/link), [docs](https://tradingview.github.io/lightweight-charts/docs), [API](https://tradingview.github.io/lightweight-charts/docs/api), [panes](https://tradingview.github.io/lightweight-charts/docs/panes), [plugins/primitives](https://tradingview.github.io/lightweight-charts/docs/plugins/intro), [plugins index](https://tradingview.github.io/lightweight-charts/plugins). Supports pan/zoom (`handleScroll`/`handleScale`), crosshair, v5 panes and primitives; no built-in standard indicators/drawing tools observed in docs, so indicators/drawings remain our own implementation.
- **KLineChart:** [repository](https://github.com/klinecharts/KLineChart), [v10.1.1 release](https://github.com/klinecharts/KLineChart/releases/tag/v10.1.1), [LICENSE](https://github.com/klinecharts/KLineChart/blob/main/LICENSE) (Apache-2.0), [quick start](https://klinecharts.com/en-US/guide/quick-start), [indicator docs](https://klinecharts.com/en-US/guide/indicator), [overlay docs](https://klinecharts.com/en-US/guide/overlay), [Pro docs](https://pro.klinecharts.com/en-US). Built-in indicators/overlays as listed; rectangle/zone still need custom overlays.
- **TradingView Advanced Charts:** [product](https://www.tradingview.com/advanced-charts/), [docs](https://www.tradingview.com/charting-library-docs/), [quick start](https://www.tradingview.com/charting-library-docs/latest/quick-start) — official docs state the library is not redistributable and is prohibited from use in public repositories; rejected for this public repository.

These are public-source summaries, not legal advice; pinned vendored release files must be re-checked at adoption time.

---

## 5. Tests and verification performed

| Check | Result |
|---|---|
| Full pytest suite (`python -m pytest tests/ -q --tb=short`) | **228 passed, 88 subtests passed** (baseline was 199 + 88 before the 29 new inventory tests) |
| New inventory tests (`python -m pytest tests/test_live_inventory.py -q --tb=short`) | **29 passed** — admission/rejection cases (endpoint/currency/symbol/price/`updatedAt`/future/stale/duplicate), cutoff exclusion, UTC bucket forming/closed/complete/daily rules, gap distribution/percentiles/usable time, empty bucket non-fill, missing DB explicit failure/no file creation, CLI text/JSON no raw prices, DB byte/hash unchanged, aggregate-only report |
| Unittest runner (`python -m unittest discover -s tests -t . -p "test_*.py"`) | **Ran 174 tests, OK** |
| `git diff --check` | Clean |
| Scope check | Only documentation/report/roadmap/README/reviewer-guide/source-register files plus new `tools/live_inventory.py` and `tests/test_live_inventory.py`; no chart implementation, no GSI scoring/model/config/test changes beyond new inventory tests, no runtime DB committed |
| Documentation link/path validation | Existing repository paths resolve; primary-source URLs checked; proposed future code paths remain clearly labelled proposal-only |
| Runtime DB safety | `runtime/live.sqlite3` opened read-only and unchanged; no raw price emitted in tool output |

**Later same-day addendum (§7):** after the additional adversarial audit finding on LIVE/SIMULATED isolation, the inventory helper now requires the database's own stored `meta.mode == 'LIVE'` before reading any rows. Inventory tests are now **54 passed** and the full pytest suite is **253 passed, 88 subtests passed**; unittest runner remains **Ran 174 tests, OK**. Reconciliation figures above are unchanged. See §7 and `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md`.

---

## 6. Remaining limitations and owner decisions

**Remaining limitations**

- Candle data remains sample-derived from ~30 s last-price snapshots; no genuine exchange OHLC, volume, bid/ask or tick data; intraperiod extremes can be missed.
- Reconciled live history is short (1.9112 elapsed days over 3 UTC dates; 0 complete UTC daily candles, 1 complete 4h bucket, 11 accepted-observation gaps >120 s; 33.234434 h estimated usable time at ≤120 s continuity).
- The engine has one global GSI observation series with 15/30/60 m feature horizons; no independently validated timeframe-specific GSI models exist. Downsampled display views must be labelled as such; genuine multi-timeframe models are a separate future scope.
- Chart workspace, indicators, drawings, persistence and browser checks are not implemented. Performance/CSP compatibility of a vendored library remain unverified until a later approved phase.
- Exhaustion classification and thresholds are unapproved; legacy 0–40/score-42 evidence remains excluded. Original historical CSV absent; legacy research outputs remain unvalidated. Docker live-observation persistence remains unverified.

**Owner decisions still required**

1. Approve or reject the corrected design; authorize (or not) a bounded next phase. No implementation starts without written approval.
2. Chart library: vendored Lightweight Charts v5 (Apache-2.0 + attribution) + own indicators/drawings vs KLineChart vs dependency-free Canvas.
3. Exhaustion classifier method/thresholds, or explicit `NOT_CONFIGURED` ring.
4. Candle semantics/admission/quality policy: `gold_usd`-only + explicit USD/XAU validation, UTC buckets, `cycle_completed_at` availability time, sample-derived labels, `volume: null`, duplicate handling, source-age/future-skew limits (canonical 90 s/5 s or stricter), coverage/gap thresholds, and display of low-quality/closed-incomplete candles.
5. Persistence location (browser-local versioned vs separately approved server-side write path).
6. Five-timeframe summary scope: downsampled global-GSI views labelled with model identity/original timestamp/15-30-60 m horizons (no aggregate, no timeframe-specific claims), and whether to authorize a separate future multi-timeframe methodology with new approval/data/testing/validation.
7. Indicator defaults, server-side pure-Python computation, daily UTC boundary.

**Step 0A remains pending owner review and is NOT approved. Nothing in the charting-workspace scope is approved, promised or started.**

---

## 7. Addendum — additional dated correction (2026-12-26): LIVE/SIMULATED stored-mode isolation

**Baseline for this addendum:** commit `5a125cbabd382f57f304c558bbf66283e6c6b245` on `main` (the original audit-correction commit containing the baseline four-defect correction and the inventory helper).

**Additional adversarial audit finding:** `tools/live_inventory.py`'s `load_live_cycles()` opened any supplied `--db` path in SQLite `mode=ro` and selected `raw_cycles` without verifying the database's own stored mode metadata. Because the CLI accepts an arbitrary `--db` path, an operator could pass `runtime/simulated.sqlite3` (which stores `meta.mode = 'SIMULATED'`) and the helper would process simulated observations as if they were real live observations, violating the project's strict LIVE/SIMULATED isolation. Relying on the filename or the caller's claim was not acceptable.

**Resolution applied:**

1. Added a pure fail-closed validator `validate_stored_mode(value)` in `tools/live_inventory.py`: returns only when the stored value is exactly the string `LIVE`; raises `InventoryError` for `SIMULATED`, missing/`None`, empty, wrong-case, whitespace-padded, non-string, unknown or malformed values.
2. Hardened `load_live_cycles()` so that, before selecting any `raw_cycles` row, it (a) checks the database has a `meta` table, (b) reads `meta.mode`, (c) rejects a missing row or multiple mode rows, and (d) validates the single stored value with `validate_stored_mode()`. The supplied filename/path is never consulted as evidence of mode.
3. Both the validator and loader keep SQLite in read-only URI mode (`mode=ro`) with `PRAGMA query_only = ON`; the database is never initialized, migrated, repaired, created or modified on either success or rejection.
4. Failures raise `InventoryError` and the CLI exits 2 with an explicit stderr message (naming the database and stored-mode requirement), prints nothing to stdout, and produces no report. Error text never contains raw prices.
5. Success output records `source_database.stored_mode = "LIVE"` and `stored_mode_source = "meta.mode"`; the JSON policy block states the required stored mode and that the filename/path is not trusted.
6. Updated existing temporary SQLite fixtures in `tests/test_live_inventory.py` to include valid `LIVE` metadata (no weakening of the guard), and added 25 regression tests covering: pure validator accept/reject cases; a LIVE-labelled DB succeeds even if named `simulated.sqlite3`; a SIMULATED DB is rejected even if named `live.sqlite3`; missing `meta` table; missing `meta.mode` row; unrecognized mode values; duplicate mode rows; CLI rejection with exit 2, empty stdout and no raw-price leakage; rejected DB byte-hash/entries unchanged; missing DB never created; and actual `runtime/simulated.sqlite3` rejected through `--db`.
7. Updated `README.md`, `REVIEWER_GUIDE.md`, `specifications/charting-workspace.md` §§2.6, 4, 14, `ROADMAP.md` (record of this correction only; status unchanged), `reports/2026-12-26-charting-workspace-design.md`, and created `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md`.

**Evidence:** the local gitignored stores self-identify as `runtime/live.sqlite3` → `meta.mode = LIVE` and `runtime/simulated.sqlite3` → `meta.mode = SIMULATED`; the helper now accepts only the former's stored mode and rejects the latter when passed via `--db` (regression test covers this and preserves both files byte-for-byte).

**Verification after the addendum:** inventory tests **54 passed**; full pytest **253 passed, 88 subtests passed**; unittest runner **Ran 174 tests, OK**; `git diff --check` clean; LIVE/SIMULATED isolation and DB immutability checks pass; reconciled live inventory figures are unchanged (no calculation defect was involved); no chart implementation, GSI model/weight/scoring/config change, schema/collector change, new data source or runtime DB commit.

**Status:** Step 0A remains pending owner review and is **NOT approved**. No implementation phase has started.
