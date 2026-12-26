# Gold Historical Data Audit — XAUUSD Tick50 Export

**Deliverable date:** 2026-12-25  
**Work package:** Gold Sentiment Index (GSI) Step 0A historical research (offline)  
**Scope:** Offline audit of the supplied `XAUUSD_Tick50_All.csv` and comparisons with the supplied M5 and Tick25 exports. No broker/API access, no credentials, no paid data, no changes to raw inputs, and no changes to the frozen `gsi-step0a` prototype.

**Overall assessment:** the Tick50 export is structurally clean and usable for **exploratory 5-minute research** after aggregation, but it is **not true tick data**, has **placeholder volume and spread fields**, is **non-contiguous** with substantial gaps in early years, and shows **material close discrepancies with the supplied M5 file**. It is not sufficient for execution-cost validation, live-trading claims, or validation of the multi-factor GSI composite.

---

## 1. Input inventory and integrity

| Item | Value |
|---|---|
| Raw file | `C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv` |
| Size | 438,698,340 bytes |
| SHA-256 | `8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6` |
| Header | `OpenTimeUtc, Open, High, Low, Close, TickVolume, Spread` |
| Rows | 6,595,047 (excluding header) |
| Malformed / parse / NaN rows | 0 / 0 / 0 |
| OHLC violations / non-positive prices | 0 / 0 |
| Duplicate timestamps / non-monotonic rows | 0 / 0 |
| Coverage (UTC) | `2013-07-24T06:00:59.224Z` to `2026-09-07T11:33:20.159Z` |
| Coverage (ET) | 2013-07-24 02:00:59 EDT to 2026-09-07 07:33:20 EDT |
| Trading-day buckets (17:00 ET rollover) | 3,381 (2013-07-24 to 2026-09-07) |
| First / last close | 1,341.77 / 4,384.17 |
| Close range / high-low envelope | 1,046.37 to 5,596.18 / 1,046.37 to 5,597.91 |

The raw file was read only; its hash and byte count were unchanged after all runs.

### 1.1 Field semantics and placeholder findings

- **`OpenTimeUtc`** is a UTC ISO timestamp with millisecond precision. Rows are sorted and unique.
- **`TickVolume`** is effectively a constant placeholder: 50 in 6,595,046 rows and 15 in the final row only (`unique_tick_volume = 2`). It is the only field that distinguishes the last row. It cannot be used as an activity or liquidity series.
- **`Spread`** is `0.0` in all 6,595,047 rows (`unique_spread = 1`). It cannot be used to model transaction costs or liquidity.
- The file is **50-tick bar data**, not individual ticks: the mean spacing between row timestamps is 62.79 seconds, not sub-second. The final row's `TickVolume = 15` suggests an incomplete 50-tick bar at the end of the export, but no other row exposes its tick count. Aggregated 5-minute bars therefore represent the number of raw 50-tick bars per bucket (mean 7.355, median 6, p95 20, p99 25, max 84), which is a cadence/activity proxy only.

### 1.2 Gaps and calendar coverage

- Intervals >120 seconds: **341,402**.
- Intervals >1 hour: **3,487**; intervals >24 hours: **697**.
- Gap categories (audit): 121-300 s: 288,841; 301-1800 s: 48,975; 0.5-2 h: 2,784 (of which 99 are 1801-3600 s and 2,685 are >1-2 h); 2-24 h: 105; >24 h: 697. The 99 gaps in the 1801-3600 s range are longer than 30 minutes but not longer than 1 hour, so they make up the difference between the 2,784 "0.5-2 h" label and the 3,487 intervals >1 hour (2,685 + 105 + 697).
- **44 weekdays** with no trading-day buckets (holiday/closure gaps inferred from data; no external exchange calendar was used).
- Largest gap: **2013-11-15T21:53:57Z to 2013-11-24T23:00:39Z (9.04 days)**; next largest are Christmas/New Year breaks (2015-12-24 to 2015-12-27; 2015-12-31 to 2016-01-03).
- Day-start timestamps cluster at 18:00 ET (81 days), reflecting the 17:00 ET trading-day rollover plus overnight gap; day-end timestamps cluster at 16:58 ET (55 days). This supports the 17:00 ET rollover convention and shows the export end time varies by a few minutes around the close.

### 1.3 Large short-interval moves

The largest absolute close-to-close moves over intervals <=120 seconds are:

| Timestamp (UTC) | ET | Move | From -> To | Interval |
|---|---|---:|---|---:|
| 2026-01-30T21:54:58.274Z | 2026-01-30 16:54:58 EST | -2.00245% | 4,883.52 -> 4,785.73 | 14.19 s |
| 2014-01-06T15:14:07.253Z | 2014-01-06 10:14:07 EST | -1.84747% | 1,246.03 -> 1,223.01 | 77.91 s |
| 2026-04-10T20:54:29.150Z | 2026-04-10 16:54:29 EDT | -1.82246% | 4,749.63 -> 4,663.07 | 20.80 s |
| 2022-02-25T21:53:08.014Z | 2022-02-25 16:53:08 EST | +1.81589% | 1,887.78 -> 1,922.06 | 94.36 s |
| 2015-07-20T01:28:38.901Z | 2015-07-19 21:28:38 EDT | -1.75804% | 1,129.67 -> 1,109.81 | 44.95 s |

These are concentrated near session boundaries/rollover and must be treated as discontinuities rather than tradable microsecond moves; the 50-tick cadence cannot resolve the path within the interval.

---

## 2. 5-minute bar construction and quality

The raw rows were bucketed on a UTC 5-minute grid (`bucket_start_utc = floor(timestamp / 300) * 300`). OHLC is the first open, running max high, running min low, and last close within each bucket; `tick_volume_placeholder = 50 * raw_bar_count` is retained only for traceability and is flagged as a placeholder. `raw_bar_count` is the only usable volume/activity field.

### 2.1 Grid fill and contiguity

| Metric | Value |
|---|---:|
| Calendar 5m slots from first to last bucket | 1,380,451 |
| Filled 5m slots | 896,690 (64.956%) |
| Active segments (split at gaps >30 minutes) | 3,569 |
| Slots inside active segments | 923,205 |
| Missing slots inside active segments | 26,515 |
| Fill inside active segments | 97.128% |
| Segment length median / max | 276 / 287 slots |
| Bars with OHLC violations | 0 |
| Raw 50-tick bars per 5m bar (min / median / mean / max) | 1 / 6 / 7.355 / 84 |

Intraday holes of 5-30 minutes: **20,915 transitions** (2.332% of all 5m transitions) accounting for 26,515 missing slots. Gap rate by year falls sharply after 2013-2015:

| Year | 5m bars | 5-30m gaps | Gap rate | Daily/holiday gaps | Long gaps |
|---:|---:|---:|---:|---:|---:|
| 2013 | 27,190 | 2,034 | 7.48% | 85 | 25 |
| 2014 | 57,969 | 7,487 | 12.92% | 339 | 67 |
| 2015 | 61,045 | 6,322 | 10.36% | 198 | 81 |
| 2016 | 68,183 | 2,068 | 3.03% | 205 | 59 |
| 2017 | 69,501 | 942 | 1.36% | 200 | 58 |
| 2018 | 70,202 | 486 | 0.69% | 198 | 64 |
| 2019 | 70,355 | 373 | 0.53% | 200 | 61 |
| 2020 | 70,833 | 193 | 0.27% | 202 | 58 |
| 2021 | 70,375 | 367 | 0.52% | 200 | 59 |
| 2022 | 70,624 | 265 | 0.38% | 199 | 59 |
| 2023 | 70,291 | 299 | 0.43% | 198 | 59 |
| 2024 | 71,044 | 75 | 0.11% | 199 | 61 |
| 2025 | 70,835 | 3 | 0.00% | 198 | 60 |
| 2026 | 48,243 | 1 | 0.00% | 136 | 40 |

The full per-year table is `out/tables/quality_by_year.csv`. Early-sample results (especially 2013-2015) are therefore more exposed to gap-fill and survivor-selection effects; the 2013-2015 era is reported separately in Study L.

### 2.2 Timeframe completeness

Three definitions are reported so they are not conflated:

- `out/bars_meta.json` 1-minute grid: 6,902,254 calendar 1m slots, 3,456,179 filled (50.073% of all slots), 3,839,687 slots inside 1m active segments, 90.012% fill inside those segments, and 1,718,010 slots containing more than one raw 50-tick bar start. The 50-tick cadence means a 1-minute bucket may contain zero or several raw bars and is **not** a tradeable 1-minute bar series.
- `out/tables/timeframe_completeness.csv` and `quality_summary.json` (inside 5m-active segments): 1m fill 77.087% (3,456,179 of 4,483,450 expected), 5m 97.128%, 15m 99.829%, 30m 100.000%, 60m 99.972%, 120m 99.871%.

**Conclusion:** 5-minute bars are the primary research grid. 1-minute analysis is limited by cadence and missingness and is not used as the primary grid.

### 2.3 Return and daily-price characteristics

5-minute close-to-close returns (within contiguous filled grid slots, n=872,206): mean 0.01114 bps, std 6.21299 bps, skew -0.5266, excess kurtosis 64.6759, p01 -17.205, p50 0, p99 16.945, min -385.8259, max 298.2482 bps. Heavy tails and near-zero median returns are consistent with a sparse 50-tick sampling grid.

Session quality (`out/tables/quality_by_session.csv`; session classification is the coarse DST-aware ET bucket set):

| Session | 5m bars | Gap 5-30m rate | Mean 5m return (bps) | Std (bps) |
|---|---:|---:|---:|---:|
| asia | 308,340 | 3.69% | 0.0154 | 5.064 |
| london | 200,939 | 0.78% | 0.0030 | 5.456 |
| overlap | 161,802 | 0.13% | 0.0016 | 8.926 |
| new_york | 190,422 | 2.74% | 0.0100 | 5.836 |
| off_hours | 35,180 | 8.02% | 0.0836 | 5.665 |
| closed | 7 | - | - | - |

Daily bars (17:00 ET trading-day buckets, 5m bars aggregated): 3,381 buckets, 44 partial (including the first and last days), 3,337 full. On full days, 2013-07-25 close 1,334.09 -> 2026-09-04 close 4,420.83 (+231.374%). Daily statistics: 3,336 returns, mean 0.0411%, std 1.0129%, annualized volatility (sqrt(252)) 16.079%, skew -0.4347, 1,748 up days / 1,587 down days, min -11.387%, max +5.86%, p01 -2.816%, p99 +2.752%, max drawdown -26.667% (2026-01-28 close 5,425.39 -> 2026-07-16 close 3,978.61).

Largest daily moves: 2026-01-30 -11.387% (close 4,785.73), 2026-02-03 +5.860%, 2020-08-11 -5.766%, 2016-06-24 +5.507%, 2025-10-21 -5.348%, 2020-03-24 +5.084%, 2026-01-28 +4.926%. The 2026-01-30 move coincides with the 16:54:58 ET close discontinuity above and is the single dominant tail observation.

Daily bar counts: median 274, p05 222, p95 276, max 276; 44 days have fewer than 200 5m bars (minimum 6), 2,422 days have at least 270. Daily bar counts in `audit_tick50.json` (`day_bar_counts`, raw 50-tick bars per day) are on a different scale and should not be compared with the 5-minute bar counts in `quality_summary.json`.

---

## 3. Cross-source comparison

The supplied M5 file (`XAUUSD_Minute5_All.csv`) and Tick25 file (`C:\XAUUSD_Tick25_All.csv`) were compared with Tick50-derived 5-minute bars. These files were read only and are not part of the primary research grid.

### 3.1 Tick50 vs M5

- Common 5-minute buckets: **151,469**; M5-only buckets inside the Tick50 span: **14**; Tick50-only buckets inside the M5 span: **0**. M5 extends beyond Tick50 to 2026-09-11.
- Close absolute difference (bps): mean 1.126, median 0.694, p95 3.405, p99 6.601, max 202.29.
- Consecutive 5-minute return Pearson correlation: **0.93365** (n=150,911).
- M5 volume vs Tick50 raw-bar count correlation: **0.9972**; M5 volume / Tick50 raw-bar-count median 100.0 (p05 93.43, p95 107.58), consistent with M5 volume being reported in a different unit (hundreds of ticks) and not directly comparable.
- Largest close mismatches: 2026-01-30 16:50 ET (M5 4,882.54 vs Tick50 4,785.73; 202.29 bps), 2026-04-10 16:50 ET (M5 4,748.66 vs Tick50 4,663.07; 183.55 bps), 2026-09-04 08:25 ET (175.23 bps), 2025-04-22 16:55 ET (156.20 bps).
- Across 213 common full days, M5 minus Tick50 close absolute difference averaged 14.13 bps (median 5.96, max 202.29).

### 3.2 Tick50 vs Tick25

- Tick25 span: `2025-06-15T23:59:43.576Z` to `2026-04-15T02:53:15.107Z`; common 5-minute buckets: **58,765**; no one-sided buckets inside the overlap.
- Close absolute difference (bps): mean 0.738, median 0.325, p95 2.684, p99 5.683, max 49.22.
- Consecutive 5-minute return Pearson correlation: **0.97954** (n=58,547); raw-bar-count correlation 0.9973; Tick25/Tick50 raw-bar-count median 2.0.
- Across 213 common full days (all three sources), Tick25 minus Tick50 close difference averaged 2.10 bps (median 0.66, max 33.13 on 2025-12-24).

### 3.3 Interpretation and unresolved issue

Tick50 and Tick25 agree far more closely than Tick50 and M5. On 2026-01-30, Tick25's closing print is 4,782.95, close to Tick50's 4,785.73, while M5 prints 4,882.54 (a +202 bps gap). The same pattern appears on 2026-04-10 and 2026-09-04. This points to a source-specific last-print/timestamp problem in the supplied M5 file, **not** a confirmed error in Tick50; however, with no independent authoritative bar feed, the correct disposition is to **flag the discrepancy and not silently override either source**. Any conclusion that depends on the 2026-01-30 move (including tail sensitivity and any single-day performance) must be reported both with and without that day. Study L does this for mean executable returns; the 2026-01-30 move remains a material uncertainty.

---

## 4. Calendar, session and split definitions

All session logic is DST-aware US Eastern Time using the standard rules for 2007-2026: DST starts the second Sunday of March at 07:00 UTC and ends the first Sunday of November at 06:00 UTC.

- **Trading-day rollover:** 17:00 ET. `trading_dayno = floor((ET_epoch + 7h) / 86400)`. A trading day is labelled by the calendar date on which it starts at 17:00 ET (so Sunday 18:00 ET belongs to Monday's trading day; Friday 16:59 ET belongs to Friday's).
- **Session buckets (coarse, not an exchange calendar):** asia 19:00-03:00 ET; london 03:00-08:00 ET; overlap 08:00-12:00 ET; new_york 12:00-17:00 ET; off_hours 17:00-19:00 ET; closed on weekends and Friday after 17:00 ET. Holidays are not special-cased; the 44 missing weekdays simply have no bars.
- **Chronological splits (UTC boundaries):**
  - Train: 2013-07-24 to 2018-12-31
  - Validation: 2019-01-01 to 2022-12-31
  - Holdout: 2023-01-01 to 2026-09-07
- **Leakage controls:** 60-minute embargo at both split boundaries; target endpoints must lie in the same split as the signal; non-overlapping samples are spaced by the horizon (3/6/12 five-minute slots for 15/30/60 minutes). The holdout was evaluated once in this work package and is now consumed for this candidate family; no further tuning on it is permitted.

Split bar counts: train 354,090; validation 282,187; holdout 260,413 (total 896,690).

---

## 5. Fitness for purpose and limitations

**Fit for:** exploratory descriptive statistics, non-overlapping 5-minute momentum/mean-reversion studies, calendar/seasonality descriptions, and proxy tests of the prototype's gold-momentum baseline, provided every result is labelled exploratory and cost assumptions are explicit.

**Not fit for:** tick-level execution, true volume/order-flow inference, spread or slippage calibration, validation of the full GSI composite (which requires USD-basket and silver data not present here), or any claim of live-trading profitability.

Key limitations:

1. **50-tick cadence, not true ticks.** Microstructure at sub-minute horizons is not observable; 1-minute analysis is limited to 77% fill inside 5-minute-active segments and a 50% calendar fill.
2. **Placeholder activity and spread.** `TickVolume` and `Spread` carry no information; raw 50-tick bar count is the only usable activity proxy and does not distinguish 15 ticks from 50 within a partial row.
3. **Missingness.** 2013-2015 has 7.5-12.9% intraday 5-30 minute gap rates versus 0.00-0.53% in 2019-2026; gap-filling is not performed; forward windows require contiguous filled slots.
4. **Calendar approximation.** No external holiday calendar; missing weekdays are inferred from data. Session buckets are coarse and do not model early closes, daylight-saving anomalies beyond the standard rule, or exchange halts.
5. **Source divergence.** M5 closes disagree materially on a few event-day closing prints; Tick50 and Tick25 agree closely but both derive from the same 50/25-tick family and are not independent. The 2026-01-30 tail is the dominant single observation.
6. **Placeholder cost modeling.** Because spread is 0.0, Study K reports explicit round-trip cost scenarios (0.5/1/2/3/5 bps); these are assumptions, not observed execution costs.
7. **Offline only.** No connectivity, credentials, order routing, or production system was touched.

---

## 6. Artifacts and verification

| Artifact | Purpose |
|---|---|
| `out/audit_tick50.json` | Raw file structural audit and gap summaries |
| `out/bars_meta.json` | 5m/1m grid construction metadata |
| `out/quality_summary.json` | 5m grid, sessions, timeframe, daily and return quality statistics |
| `out/source_comparison.json` | Tick50 vs M5 vs Tick25 metrics and mismatch examples |
| `out/tables/quality_by_year.csv`, `quality_by_session.csv`, `timeframe_completeness.csv`, `daily_bars.csv`, `monthly_returns.csv`, `yearly_returns.csv`, `session_5m_returns.csv`, `hourly_5m_returns.csv` | Tidy backing tables |
| `out/bars5m.csv` | 896,690 UTC 5-minute bars (regenerable, excluded from portable zip) |
| `scripts/audit_input.py`, `build_bars.py`, `quality_report.py`, `compare_sources.py` | Reproduction scripts |

Raw input SHA-256 and byte count were verified against the manifest in `data-sources/historical-input-manifest.json`. The frozen `gsi-step0a` prototype was not modified.
