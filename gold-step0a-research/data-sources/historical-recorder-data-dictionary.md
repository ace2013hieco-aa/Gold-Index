# Historical Recorder Data Dictionary — Gold Step 0A Research

**Deliverable date:** 2026-12-25  
**Scope:** Field-level definitions, units, formulas, missingness and caveats for the offline gold data used in the GSI Step 0A historical research work package.  
**Status of the research:** exploratory, gold-only, `GSI-gold-momentum-candidate@0.1.0` is **NOT VALIDATED / NO-GO**.  
**Working directory (host):** `C:\Users\Administrator\Documents\Default Project`  
**Research folder (standalone):** `gold-step0a-research\` — the frozen `gsi-step0a\` prototype and the earlier `gold-history-analysis\` and `m5-quality-check\` deliverables are separate and unchanged.

This dictionary covers:

1. raw recorder exports (schema, units, placeholders, integrity);
2. UTC 5-minute research bars and grid/segment metadata;
3. calendar, session, trading-day and split fields;
4. the 36 causal features and 3 forward targets;
5. the GSI gold-momentum proxy and `ret_240m`;
6. return, cost, and candidate threshold definitions;
7. storage formats of large regenerable intermediates;
8. caveats and units.

---

## 1. Conventions and units

| Term | Meaning |
|---|---|
| Timestamp | UTC ISO-8601 (`...Z`) in files/JSON; US Eastern Time (ET) with 2007-2026 DST rules for session and trading-day logic |
| Price | XAUUSD, USD per troy ounce, decimal; no adjustment for splits/rollovers (not applicable) |
| Return units | Unless stated otherwise, returns are in **basis points (bps)**: `(a/b - 1) * 1e4`. One bp = 0.01% |
| Volatility units | bps for `rv_*`, ATR, Bollinger width, range; bps per bar |
| Bar index `gi` | Zero-based index on the contiguous 5-minute UTC grid starting at 2013-07-24T06:00Z (`bars_meta.json`/`quality_summary.json`: 1,380,451 slots) |
| Bar index `bi` | Zero-based index over the 896,690 **filled** bars (`bars5m.csv`/`features_5m.pkl`) |
| `NaN` / empty | Missing or not computable; never imputed. Pickle arrays use IEEE NaN; CSV sample/metadata uses empty string / `null` |
| Placeholder | Field retained for schema compatibility with no usable information (`TickVolume`, `Spread` in Tick50) |

Rounding in reports is for readability; the machine-readable CSVs/JSONs retain the computed values. Percentages are 0-100 in tables (e.g., `48.5` means 48.5%).

---

## 2. Raw inputs

### 2.1 Primary research input — `XAUUSD_Tick50_All.csv`

| Property | Value |
|---|---|
| Host path | `C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv` |
| Size / rows | 438,698,340 bytes; 6,595,047 data rows + 1 header |
| SHA-256 | `8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6` |
| Coverage (UTC) | 2013-07-24T06:00:59.224Z to 2026-09-07T11:33:20.159Z |
| Coverage (ET) | 2013-07-24 02:00:59 EDT to 2026-09-07 07:33:20 EDT |
| Encoding / delimiter | UTF-8 (BOM tolerated), comma-separated |
| Writer-leave status | Read-only; hash verified after all runs; never modified |

**Raw schema:**

| Column | Type / example | Definition | Integrity / usability |
|---|---|---|---|
| `OpenTimeUtc` | ISO-8601 UTC string, e.g. `2013-07-24T06:00:59.2240000Z` | Timestamp assigned to the **first tick in the 50-tick bar**; OHLC spans the ticks within that bar | Strictly increasing, unique; 0 duplicates, 0 non-monotonic, 0 parse failures. Millisecond precision in file; seconds-level mean spacing 62.79 s |
| `Open` | Decimal price | First traded price in the 50-tick bar | Positive, finite; 0 OHLC violations across open/high/low/close |
| `High` | Decimal price | Maximum price in the 50-tick bar | `High >= max(Open, Close)`; envelope max 5,597.91 |
| `Low` | Decimal price | Minimum price in the 50-tick bar | `Low <= min(Open, Close)`; envelope min 1,046.37 |
| `Close` | Decimal price | Last traded price in the 50-tick bar | Range 1,046.37-5,596.18; first 1,341.77; last 4,384.17 |
| `TickVolume` | Integer | Nominal tick count of the bar | **Placeholder / not usable:** 50 in 6,595,046 rows, 15 in the final row only (`unique = 2`, 0 nulls). Confirms 50-tick bars; does not measure activity beyond bar count |
| `Spread` | Decimal | Quoted spread at bar time (nominal) | **Placeholder / not usable:** 0.0 in every row (`unique = 1`); cannot be used for cost/liquidity inference |

Data-quality checks: malformed rows 0; parse errors 0; NaN rows 0; OHLC violations 0; non-positive prices 0; duplicate timestamps 0; non-monotonic timestamps 0.

**Interval/gap summary (between consecutive raw `OpenTimeUtc`):** mean 62.79 s; gaps >120 s: 341,402; >1 hour: 3,487; >24 h: 697; largest gap 2013-11-15T21:53:57Z to 2013-11-24T23:00:39Z (about 9.04 days). 3,381 trading-day buckets (17:00 ET rollover); 44 weekdays absent (inferred holiday/closure gaps; no external calendar). Largest <=120 s close moves: 2026-01-30 16:54:58 ET -2.00245% (4,883.52 to 4,785.73, 14.19 s); 2014-01-06 10:14:07 ET -1.84747%; 2026-04-10 16:54:29 ET -1.82246%; 2022-02-25 16:53:08 ET +1.81589%; 2015-07-19 21:28:38 ET -1.75804% (see audit report).

### 2.2 Comparison-only inputs

| File | Schema | Coverage / notes | Role |
|---|---|---|---|
| `C:\Users\Administrator\Documents\Default Project\XAUUSD_Minute5_All.csv` (10,419,757 bytes; SHA-256 `E7A259CEC1DD7F7DEDC9E59B368047B036ACE6A195EEEC1FADA6B45EA58D6CE0`) | `OpenTimeUtc, Open, High, Low, Close, TickVolume, Spread` at 5-minute bucket starts (e.g., 2024-07-17T22:00:00Z); `Spread=0` | 5m bucket span 2024-07-17T22:00Z to 2026-09-11T20:50Z; 151,469 common 5m buckets with Tick50; 14 M5-only buckets inside Tick50 span; 0 Tick50-only inside M5 span; M5 `TickVolume` behaves like tick counts (~100x Tick50 raw-bar count; correlation 0.9972 with raw-bar count; ratio median 100.0) | Comparison only; **not** part of the primary research grid. Close disagreements up to 202.29 bps (2026-01-30 16:50 ET: M5 4,882.54 vs Tick50 4,785.73) |
| `C:\XAUUSD_Tick25_All.csv` (121,716,315 bytes; SHA-256 `5B038F5BEB2D84FD76498411A32EB4EF8368C35BE6F30EFC96DD6E8758A7C29A`) | Same seven-column schema as Tick50; 25-tick bars (e.g., `TickVolume=25`, `Spread=0`) | Aggregated to 5m buckets: span 2025-06-15T23:55Z to 2026-04-15T02:50Z; 58,765 common 5m buckets with Tick50; 5m return r=0.9795; close abs diff mean 0.738 bps, max 49.22 bps; raw-bar count corr 0.9973 (median ratio 2.0) | Comparison only; **not** part of the primary grid; shares the tick-bar family with Tick50, so agreement is not independent confirmation |

**Unresolved source discrepancy:** On 2026-01-30 16:50 ET, Tick25 closes at 4,782.95 and Tick50 at 4,785.73, while M5 prints 4,882.54 (a +202 bps gap). Similar source-specific closing-print gaps recur on 2026-04-10 and 2026-09-04. The correct disposition is to flag the discrepancy and not silently override either source; all conclusions sensitive to 2026-01-30 must be reported with and without that day (`L_tail_sensitivity.csv`). Across 213 common full days, M5-Tick50 mean absolute close difference is 14.13 bps (median 5.96, max 202.29); Tick25-Tick50 is 2.10 bps (median 0.66, max 33.13 on 2025-12-24).

---

## 3. Derived 5-minute research bars (`out/bars5m.csv`)

**Construction rule:** for each raw row, `bucket_start_utc = floor(raw_timestamp / 300) * 300` (UTC 5-minute bucket of the raw row's `OpenTimeUtc`, i.e., of its first tick). For each bucket: `open` = first raw row's Open (in time order), `high` = max High, `low` = min Low, `close` = last raw row's Close, `raw_bar_count` = number of raw rows in the bucket, `tick_volume_placeholder = 50 * raw_bar_count`, `first_raw_utc`/`last_raw_utc` = first/last raw `OpenTimeUtc` in the bucket. Empty buckets are omitted from the CSV (not forward-filled).

**Grid metadata:** first bucket 2013-07-24T06:00:00Z; last bucket 2026-09-07T11:30:00Z; 1,380,451 calendar slots; 896,690 filled (64.956%); 3,569 active segments split at gaps >30 minutes; 923,205 slots inside active segments; 26,515 missing slots inside segments; fill inside segments 97.128%; segment length min/median/max 1/276/287 slots; 0 OHLC violations. 20,915 intraday holes of 5-30 min (2.332% of transitions) accounting for 26,515 missing slots; gap rate by year 7.48% (2013), 12.92% (2014), 10.36% (2015), 3.03% (2016), 1.36% (2017), 0.69% (2018), 0.53% (2019), 0.27% (2020), 0.52% (2021), 0.38% (2022), 0.43% (2023), 0.11% (2024), 0.00% (2025), 0.00% (2026).

**File schema (`out/bars5m.csv`, 896,690 rows + header; regenerable, excluded from portable zip):**

| Column | Type | Definition / units | Validity |
|---|---|---|---|
| `bucket_start_utc` | UTC ISO string `YYYY-MM-DDTHH:MM:SSZ` | Start of the 5-minute UTC bucket | Strictly increasing, 300 s multiples; 896,690 unique |
| `open` | Float price | Open of the first raw 50-tick row in the bucket | Positive; `low <= open, close <= high` |
| `high` | Float price | Max raw High in the bucket | `>= low` |
| `low` | Float price | Min raw Low in the bucket | `<= high` |
| `close` | Float price | Close of the last raw 50-tick row in the bucket | Positive |
| `tick_volume_placeholder` | Integer | `50 * raw_bar_count` | **Placeholder**; do not use as activity |
| `raw_bar_count` | Integer | Number of raw 50-tick bars whose start timestamp falls in the bucket | **Only usable activity/cadence proxy**; min 1, median 6, mean 7.355, p95 20, p99 25, max 84 |
| `first_raw_utc` / `last_raw_utc` | UTC ISO string | First/last raw bar timestamp in the bucket | Inside the bucket's 5-minute window |

**1-minute grid limitation:** from raw timestamps at 1-minute bucket starts: 6,902,254 calendar slots 2013-07-24T06:00Z to 2026-09-07T11:33Z; 3,456,179 filled (50.073% of all 1m slots). Of the 6,902,254 slots, 3,839,687 lie inside 1-minute-active segments, with 90.012% fill; inside 5-minute-active segments the expected count is 4,483,450 slots, of which 3,456,179 are filled (77.087%; 1,027,271 missing), and 1,718,010 1m slots contain more than one raw 50-tick bar start. Because of the 50-tick cadence, a 1-minute bucket can contain zero or several raw bars; **there is no true 1-minute bar series** and 1-minute analysis is limited to `ret_1m`/`ret_3m` features and diagnostics. Timeframe fill inside 5m-active segments: 1m 77.087%, 5m 97.128%, 15m 99.829%, 30m 100.000%, 60m 99.972%, 120m 99.871% (`out/tables/timeframe_completeness.csv`).

**5-minute close-to-close returns (within contiguous filled grid slots):** n=872,206; mean 0.01114 bps; std 6.21299; skew -0.5266; excess kurtosis 64.6759; min -385.8259; p01 -17.205; p50 0; p99 16.945; max +298.2482 bps.

**Daily bars (17:00 ET trading-day buckets over 5m bars):** 3,381 buckets; 44 partial (including first and last days); 3,337 full; 3,336 daily returns (2013-07-25 close 1,334.09 to 2026-09-04 close 4,420.83, +231.374%); mean +0.0411%/day, std 1.0129%, ann. vol 16.079% (`sqrt(252)`), skew -0.4347, 1,748 up / 1,587 down; min -11.387% (2026-01-30), max +5.86% (2026-02-03); max drawdown -26.667% (2026-01-28 close 5,425.39 to 2026-07-16 close 3,978.61); 5m-bar count per full day min 6, median 274, mean 265.21, p95 276, max 276; 44 days with <200 bars.

---

## 4. Calendar, session, trading-day and split definitions

All functions live in `scripts/research_common.py`; they operate on UTC epoch seconds `t` and return ET-derived fields.

| Field | Definition | Values / notes |
|---|---|---|
| ET offset | DST from second Sunday of March 07:00 UTC to first Sunday of November 06:00 UTC for years 2007-2026; otherwise UTC-5 | Hard-coded rules for 2007-2026; no external tz database or holiday calendar |
| `et_epoch(t)` | `t + offset` (seconds) | ET wall-clock seconds since 1970-01-01 |
| `trading_dayno(t)` (`dayno`) | `floor((et_epoch(t) + 7*3600) / 86400)` | Rolls at **17:00 ET**; label `day_str(dayno)` = `1970-01-01 + dayno days` (calendar date on which the trading day starts at 17:00 ET; Sunday 18:00 ET belongs to Monday's label; Friday 16:59 ET belongs to Friday's label). Used to assign trades/days, daily bars and gap events |
| `session_id(t)` (`sess`) | Coarse ET clock mapping, Monday-Friday; copied from `gsi-step0a/gsi/timeutil.py` | `0=closed`: Saturday all day; Sunday before 17:00 ET; Friday from 17:00 ET onward. `1=asia`: Sun 19:00 ET-Mon 03:00 ET, Tue-Fri 03:00? see table below; `2=london` 03:00-08:00 ET; `3=overlap` 08:00-12:00 ET; `4=new_york` 12:00-17:00 ET; `5=off_hours` 17:00-19:00 ET; `1=asia` 19:00-24:00 ET and 00:00-03:00 ET |
| `split` | `0` if UTC bar time < 2019-01-01T00:00:00Z; `1` if < 2023-01-01T00:00:00Z; else `2` | Train `0`, Validation `1`, Holdout `2`; stored as `bytearray` in `features_5m.pkl`; UTC boundaries used for split assignment |
| Embargo | 3,600 s at split boundaries | Eligibility requires signal `t >= split_start + 3600` (validation/holdout), `t + k*300 <= split_end - 3600` (train/validation), target bar inside same split (`Data.eligible`). Holdout end is the last bar + 300 s |
| Non-overlapping selection | `Data.select(k, split)` | Scans bars in time; accepts first eligible bar, then next with `gi >= previous_gi + k`; requires valid target for that horizon and same-split endpoint. This is the signal sample for Study K, Study L tail sensitivity, and the candidate gates |

**Session ID mapping (exact code logic):**

| Day / ET minutes since midnight | Session ID (name) |
|---|---|
| Mon-Fri `00:00-03:00` | 1 (`asia`) |
| Mon-Fri `03:00-08:00` | 2 (`london`) |
| Mon-Fri `08:00-12:00` | 3 (`overlap`) |
| Mon-Fri `12:00-17:00` | 4 (`new_york`) |
| Mon-Fri `17:00-19:00` | 5 (`off_hours`) |
| Mon-Fri `19:00-24:00` | 1 (`asia`) |
| Friday `>=17:00` | 0 (`closed`) |
| Saturday any time | 0 (`closed`) |
| Sunday before `17:00` | 0 (`closed`) |
| Sunday `17:00-19:00` | 5 (`off_hours`) |
| Sunday `>=19:00` | 1 (`asia`) |

These are coarse clock buckets, not an exchange calendar: holidays, early closes and halts are not special-cased; missing data simply produces absent bars/gaps. `quality_by_session.csv` bar counts: asia 308,340; london 200,939; overlap 161,802; new_york 190,422; off_hours 35,180; closed 7.

---

## 5. Feature and target schema (`out/features_5m.pkl`, `out/feature_dictionary.json`)

**Pickle object:** dict with keys `ts` (array `d`, UTC epoch seconds), `gidx` (array `i`, grid index), `sess` (bytearray, session ID), `dayno` (array `i`, trading-day number), `split` (bytearray 0/1/2), `features` (dict of 36 arrays `d` over filled bars, NaN for missing), `targets` (dict of 3 arrays `d`), `feature_names` (list of 36 names), `split_bounds_utc` (`["2013-07-24","2019-01-01","2023-01-01","2026-09-07"]`), `n_bars` (896,690). File size 295,909,808 bytes; excluded from the portable zip (regenerable with `scripts/research_features.py`). A 5,000-row sample is in `out/features_5m_sample.csv` (selected columns).

**Conventions:** all features use only information available at the close of the current 5m bar (`gi`); they never use future bars. "Contiguous `n` slots ending at `gi`" means every grid slot `gi-n+1..gi` is filled. Returns/volatilities in bps unless noted. Missing inputs yield `NaN`.

### 5.1 Features (36)

| # | Feature | Definition / formula | Warm-up / validity / notes |
|---:|---|---|---|
| 1 | `ret_1m` | `(C1[t+4m] / C1[t+3m] - 1) * 1e4` where `C1` is the last raw close in each 1-minute bucket and `t` is the 5m bucket start | NaN if either 1m slot missing; uses last 1m slot inside the bucket (not bucket close) |
| 2 | `ret_3m` | `(C1[t+4m] / C1[t+1m] - 1) * 1e4` | NaN if either 1m slot missing |
| 3 | `ret_5m` | `(close[gi] / close[gi-1] - 1) * 1e4` | Requires 2 contiguous filled slots `gi-1..gi` |
| 4 | `ret_10m` | `(close[gi] / close[gi-2] - 1) * 1e4` | 3 contiguous slots |
| 5 | `ret_15m` | `(close[gi] / close[gi-3] - 1) * 1e4` | 4 contiguous slots |
| 6 | `ret_30m` | `(close[gi] / close[gi-6] - 1) * 1e4` | 7 contiguous slots |
| 7 | `ret_60m` | `(close[gi] / close[gi-12] - 1) * 1e4` | 13 contiguous slots |
| 8 | `ret_120m` | `(close[gi] / close[gi-24] - 1) * 1e4` | 25 contiguous slots |
| 9 | `accel_5_15` | `ret_5m - ret_15m/3` (bps per 5m step) | Both returns valid |
| 10 | `accel_5_30` | `ret_5m - ret_30m/6` | Both returns valid |
| 11 | `rv_60m` | Population std (bps) of the last 12 one-bar 5m returns ending at `gi`: `sqrt(max(0, E[r^2] - E[r]^2)) * 1e4` | 12 valid consecutive returns (13 contiguous closes ending at `gi`) |
| 12 | `rv_5h` | Same std over last 60 one-bar returns | 61 contiguous slots |
| 13 | `rv_6h` | Same std over last 72 one-bar returns | 73 contiguous slots. 24h (288-bar) contiguous window is structurally impossible in a <=23h trading session, so `rv_6h` replaced a proposed `rv_24h`; recorded in `feature_dictionary.json` |
| 14 | `rv_12h` | Same std over last 144 one-bar returns | 145 contiguous slots (may rarely be valid only around contiguous multi-day stretches) |
| 15 | `rv_ratio_1h_12h` | `rv_60m / rv_12h` | Both valid and `rv_12h > 0` |
| 16 | `atr_14_bps` | `(sum of 14 true ranges)/14 / close[gi] * 1e4`; `TR = max(H-L, |H - prev_close|, |L - prev_close|)` when previous slot filled, else `H-L` | 14 contiguous slots ending at `gi`, with previous close used when available |
| 17 | `bb_width_20_bps` | `4 * stdev(close over 20 bars) / mean(close over 20 bars) * 1e4` | 20 contiguous closes ending at `gi` |
| 18 | `rsi_14` | Simple-average RSI over 14 one-bar returns: `AG = mean(positive returns)`, `AL = mean(|negative returns|)`; 50 if `AG == 0 and AL == 0`; 100 if `AL == 0` with `AG > 0`; else `100 - 100/(1 + AG/AL)` | 14 consecutive valid returns (15 contiguous closes); not Wilder-smoothed |
| 19 | `range_60m_bps` | `(max high - min low over last 12 contiguous bars incl. current) / close[gi] * 1e4` | 12 contiguous slots |
| 20 | `dist_high_60m_bps` | `(close[gi] / max high over last 12 contiguous bars - 1) * 1e4` | <= 0; 12 contiguous slots |
| 21 | `dist_low_60m_bps` | `(close[gi] / min low over last 12 contiguous bars - 1) * 1e4` | >= 0; 12 contiguous slots |
| 22 | `dist_day_high_bps` | `(close[gi] / running trading-day high - 1) * 1e4` | Running high includes current bar and resets at `trading_dayno` change; <= 0 |
| 23 | `dist_day_low_bps` | `(close[gi] / running trading-day low - 1) * 1e4` | >= 0 |
| 24 | `breakout_60m` | 1 if `close[gi] > max(high[gi-12..gi-1])`, else 0 | 13 contiguous slots; NaN if unavailable |
| 25 | `failed_breakout_60m` | 1 if `high[gi-1] > max(high[gi-13..gi-2])` and `close[gi] < max(high[gi-13..gi-2])`, else 0 | 14 contiguous slots; prior bar high broke prior 60m high, current close fell back below that high; NaN if unavailable |
| 26 | `run_len` | Signed length of consecutive same-sign one-bar 5m returns ending at `gi` (positive run = +n, negative run = -n; 0 at zero return) | Resets to 0 after a missing/blank slot or zero return; integer stored as float |
| 27 | `ema5_20_sep_bps` | `(EMA5 - EMA20) / close[gi] * 1e4` | EMAs seeded with first close after a gap, reset at blank grid slots; both valid |
| 28 | `ema20_slope_60m_bps` | `(EMA20[gi] / EMA20[gi-12] - 1) * 1e4` | 13 contiguous slots; both EMA values valid |
| 29 | `ema50_slope_60m_bps` | `(EMA50[gi] / EMA50[gi-12] - 1) * 1e4` | 13 contiguous slots; EMA50 valid at both |
| 30 | `macd_line_bps` | `(EMA12 - EMA26) / close[gi] * 1e4` | Both EMAs valid |
| 31 | `macd_hist_bps` | `macd_line - EMA9(macd_line)` | Signal EMA(9) reset at blank slots; both valid |
| 32 | `tod_vol_bps` | Causal expanding RMS of 5m returns for the same ET 5-minute slot (288 slots/day): `sqrt(sum prior r^2 / count) * 1e4` | Uses only strictly prior observations accumulated over history (not same-day); NaN until >=20 prior observations; current return added after computing the feature |
| 33 | `activity_ratio_60m` | `raw_bar_count[gi] / mean(raw_bar_count over gi-11..gi)` (12-bar window ending at current bar, includes current) | 12 contiguous slots; NaN if window not contiguous or mean 0. The `<current>/<12-bar mean>` form; see note below |
| 34 | `ret_5m_over_rv60` | `ret_5m / rv_60m` | Both valid; `rv_60m > 0` |
| 35 | `ret_30m_over_rv60` | `ret_30m / rv_60m` | Both valid; `rv_60m > 0` |
| 36 | `ret_60m_over_rv60` | `ret_60m / rv_60m` | Both valid; `rv_60m > 0` |

Note on `activity_ratio_60m`: `out/feature_dictionary.json` and `scripts/research_features.py` describe this as "raw 50-tick bar count / mean raw 50-tick bar count over the 12-bar window ending at the current bar (includes current bar)". The denominator uses the 12-bar window `gi-11..gi`; it is not a mean of 12 strictly prior bars.

### 5.2 Targets (3)

| Target | Formula | Valid bars | Notes |
|---|---|---:|---|
| `fwd_15m` | `(close[gi+3] / close[gi] - 1) * 1e4` | 844,754 | Requires grid slots `gi..gi+3` all filled (4 contiguous slots) |
| `fwd_30m` | `(close[gi+6] / close[gi] - 1) * 1e4` | 817,699 | Requires 7 contiguous filled slots `gi..gi+6` |
| `fwd_60m` | `(close[gi+12] / close[gi] - 1) * 1e4` | 778,939 | Requires 13 contiguous filled slots `gi..gi+12` |

Targets are close-to-close and **not executable**; this is why Study K distinguishes them from next-open-executable returns (Section 6).

---

## 6. GSI proxy and derived features (`out/derived_features.pkl`, `out/gsi_proxy_meta.json`)

**Pickle object:** dict with keys `gsi_raw` (array `d`, length `n_bars`), `gsi_smooth` (array `d`), `ret_240m` (array `d`), `meta` (dict). File size 21,521,265 bytes; excluded from the portable zip (regenerable with `scripts/gsi_proxy.py` after `research_features.py`).

The proxy implements the frozen prototype's gold-momentum baseline (`gsi-step0a/configs/gsi-momentum-baseline@0.1.0.json`, model `gsi-momentum-baseline@0.1.0`, status `PROVISIONAL_RESEARCH_NOT_V1`) on 5-minute bars. It is a **research proxy**, not the live 30-second engine and not a production model.

| Element | Definition |
|---|---|
| Subfeature 1 `mom_0_5` | `ret_5m`; weight 0.40; zero-MAD floor 2 bps |
| Subfeature 2 `mom_5_15` | `ret_15m - ret_5m`; weight 0.35; floor 3 bps |
| Subfeature 3 `mom_15_60` | `ret_60m - ret_15m`; weight 0.25; floor 5 bps |
| History | Rolling last 30 observations, per subfeature, per session class (IDs 0-5) |
| Normalization | `z = clip((v - median(prior 30)) / max(1.4826 * MAD(prior 30), floor), -3, +3)`; first z when 30 prior obs exist; current observation appended after scoring; missing subfeature value skipped (and not added to history) |
| Raw score `gsi_raw` | `0.40*z1 + 0.35*z2 + 0.25*z3`; NaN unless all three z-scores valid |
| Smoother | 5-minute half-life EMA; as-of irregular spacing: `alpha = 1 - 2^(-delta_min/5)`, `smooth = alpha*raw + (1-alpha)*prev`. Reset to raw after any invalid raw value or when time since last valid raw >15 min; first valid = raw |
| Validity | `gsi_raw` valid 778,814 bars; `gsi_smooth` valid 778,814 bars (86.85%); first valid 2013-07-24T09:30:00Z; smooth mean -0.0038, std 0.5665 |
| Valid `gsi_smooth` by year | 2013: 18,266; 2014: 31,236; 2015: 37,525; 2016: 55,965; 2017: 60,545; 2018: 64,729; 2019: 65,152; 2020: 66,540; 2021: 65,559; 2022: 66,077; 2023: 65,867; 2024: 67,520; 2025: 67,714; 2026: 46,119 |
| Directional reading | +1 long if `gsi_smooth > 0`; -1 short if `< 0`; flat if NaN or exactly 0 |
| `ret_240m` | `(close[gi] / close[gi-48] - 1) * 1e4`, requires 49 contiguous filled slots (`gi-48..gi`); used in Study I (4h trailing return) |

---

## 7. Strategy, return and cost fields (Study K / L)

| Term | Definition |
|---|---|
| Signal sample | `Data.select(k, split)`: non-overlapping bars spaced >= k grid slots, valid target, 60-min embargo, same-split target endpoint. Strategy then filters to nonzero direction |
| Direction `d` | +1 long, -1 short, 0 flat per the rules in `specifications/GSI-gold-momentum-candidate.md` |
| Theoretical return | `d * (close[gi+k]/close[gi] - 1) * 1e4` bps |
| Gross executable return | `d * (close[gi+k]/open[gi+1] - 1) * 1e4` bps (enter next bar open; exit horizon close) |
| `entry_drag_bps` | `mean(gross_executable) - mean(theoretical)` |
| Cost scenario `c` | Round-trip cost in bps per completed trade: 0.5, 1.0, 2.0, 3.0, 5.0. **Assumptions**, not observed; `Spread=0` placeholder is unusable |
| `net_<c>_bps` | `gross_executable_mean - c` per trade |
| `net_annual_<c>_bps` | `(gross_executable_mean - c) * trades / split_years`; crude sum, not compounded |
| `break_even_cost_bps` | `gross_executable_mean` per trade |
| `hit_pct` | 100 * count(gross_executable > 0) / trades |
| Day-block bootstrap CI | Percentile 95% CI from resampling whole trading days with replacement; `B_STRAT=500`, seed `20261225` (Study K); other studies B=200-400 |
| Day-clustered SE / p | Influence-function SE across trading days; two-sided normal p |
| `q` in tables A-K | Study-local BH FDR across that study's tests in that split (unless explicitly labelled) |
| `q_global` | BH FDR across all 222 p-values per split pooled from Studies A-K (666 total); see `L_multiple_testing_ledger.csv`, `L_global_fdr_survivors.csv`, `L_candidate_gates.csv` |
| Candidate thresholds (train only) | `ret_30m` q20 = -7.8309 bps, q80 = +7.6230 bps; `gsi_smooth` q20 = -0.4486, q80 = +0.4413; `rv_60m` q66 = 4.8031 bps |

**Trade lifecycle and data fields used:** signal at bar close `gi`; entry next bar open `gi+1`; exit bar close `gi+k`; trade attributed to trading day `dayno[gi]`; sample requires filled slots `gi..gi+k` (guaranteed by valid target). For the daily-block bootstrap, days are trading days (`dayno`). No overnight financing, slippage, partial fill, latency, queue or impact model is included beyond the explicit per-trade cost `c`.

---

## 8. Large regenerable intermediates and exclusions

| File | Size (bytes) | SHA-256 (generated) | Rows/elements | Included in deliverables zip? |
|---|---:|---|---|---|
| `out/bars5m.csv` | 106,006,824 | see manifest | 896,690 | **No** — regenerable with `scripts/build_bars.py` |
| `out/features_5m.pkl` | 295,909,808 | see manifest | 896,690 bars x 36 features + 3 targets | **No** — regenerable with `scripts/research_features.py` (~5 min) |
| `out/derived_features.pkl` | 21,521,265 | see manifest | 896,690 x 3 arrays | **No** — regenerable with `scripts/gsi_proxy.py` (~45 s) |
| `out/features_5m_sample.csv` | 670,145 | see manifest | 5,000 rows x 15 columns | **No** (sample; optional) |
| Raw inputs (Tick50, M5, Tick25) | 438,698,340 / 10,419,757 / 121,716,315 | raw hashes in Section 2 and manifest | — | **No** — raw inputs are external read-only source data, never copied into the research folder |

The manifest `data-sources/historical-input-manifest.json` records hashes/sizes for all files, including excluded intermediates, and lists the zip inclusion rules. All analysis scripts are Python 3.12 standard library only.

---

## 9. Missingness, gaps and handling rules

| Situation | Handling |
|---|---|
| Missing 5m bucket inside a session/grid | Slot remains empty (`gfilled=0`); features requiring contiguous slots are NaN; no interpolation/forward fill |
| Active segment split | Filled bars separated by >6 grid slots (>30 min) start a new segment; used for descriptive gap counts and quality reporting; `rv`/returns already require contiguity |
| Gap of 5-30 minutes | Counted as gap in descriptive tables; causes affected trailing/forward windows to be NaN |
| Missing 1m slot | `ret_1m`/`ret_3m` NaN; 1m grid is diagnostic only |
| Missing/zero `gsi_raw` | Smoother resets; next valid raw restarts EMA at its own value; no carry-forward |
| Not enough history | NaN until the stated lookback is satisfied (30 same-session-class obs for proxy z-scores; 20 obs for `tod_vol_bps`; rolling windows as listed) |
| Non-positive/zero returns | `run_len` reset to 0; RSI special cases (Section 5); direction rules flat at exactly 0 |
| 2026-01-30 / tail days | Not removed from primary computations; explicitly isolated in `L_tail_sensitivity.csv` and charts; source discrepancy unresolved |
| Trimming/winsorizing | Only in Study L tail sensitivity (1st/99th percentiles); never used for primary reported means |

---

## 10. Known caveats and units checklist

- **50-tick bars ≠ ticks.** Mean spacing 62.79 s; intrabar path, quote spread, queue and true tick-by-tick order flow are unobservable. The 1-minute grid is diagnostic only.
- **`TickVolume` and `Spread` are placeholders** in the Tick50 input (50 except final 15; 0.0 everywhere). `tick_volume_placeholder` in `bars5m.csv` is `50 * raw_bar_count` and must not be used as a real volume/activity series. Use `raw_bar_count` as a cadence proxy only.
- **No holiday/exchange calendar.** Session buckets are clock-based; missing weekdays (44) are inferred; early closes/halts are not specially handled.
- **DST rules cover 2007-2026 only.** Data spans 2013-2026, covered; do not reuse `et_offset` outside that range.
- **Cross-source discrepancy** at some closing prints (M5 vs Tick50/Tick25; see Section 2.2). Which is authoritative is unresolved; the study does not silently choose M5 or Tick50.
- **Multiple testing:** BH q-values include correlated/naive-p tests; treat FDR survivors as screening evidence. See `L_multiple_testing_ledger.csv` and `L_replication_screen.csv`.
- **Gold-only scope:** no USD-basket, silver, order-flow or full-composite GSI data; no broker/API/credentials; no execution engine.
- **Holdout consumed:** 2023-01-01 to 2026-09-07 was evaluated once for the pre-registered candidates and studies; no further tuning on it is permitted.
- **Symbol/contract:** XAUUSD spot gold against USD; no futures roll, financing, storage or contract multiplier.
- **All timestamps:** UTC in stored data unless explicitly suffixed ET. `bucket_start_utc` is the start of the 5-minute interval; a bar's close is final at bucket_start + 5 minutes; features at bar `gi` use the close of that bar.

---

## 11. Related files

| File | Purpose |
|---|---|
| `reports/2026-12-25-gold-historical-data-audit.md` | Raw-file audit, bar construction, quality, cross-source comparison |
| `reports/2026-12-25-gold-momentum-research.md` | Full A-L research methods/results, limitations, synthesis |
| `specifications/GSI-gold-momentum-candidate.md` | Candidate definitions, gates, NO-GO decision |
| `data-sources/historical-input-manifest.json` | File inventory, hashes, sizes, exclusions, verification status |
| `out/audit_tick50.json`, `out/bars_meta.json`, `out/quality_summary.json`, `out/source_comparison.json`, `out/feature_dictionary.json`, `out/gsi_proxy_meta.json` | Machine-readable metadata |
| `out/tables/*.csv` | 43 tidy tables backing every reported number and chart |
| `scripts/*.py` | Reproduction scripts (stdlib only) |
