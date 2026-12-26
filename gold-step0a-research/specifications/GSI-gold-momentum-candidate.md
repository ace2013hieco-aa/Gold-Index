# GSI Gold Momentum Candidate — Research Specification v0.1

**Candidate ID:** `GSI-gold-momentum-candidate@0.1.0`  
**Deliverable date:** 2026-12-25  
**Work package:** Gold Sentiment Index (GSI) Step 0A historical research (offline, exploratory)  
**Status:** **NOT VALIDATED / NO-GO — research-only; not approved for production, paper trading, or any live use.**

> **Decision:** 0 of 13 tested gold-momentum configurations pass the six pre-registered gates. The GSI gold-momentum baseline proxy has no demonstrated directional edge on 5-minute gold bars, and no tested configuration survives realistic round-trip costs. This specification documents the candidate definitions and the failed evaluation for reproducibility. It is **not** a deployment instruction, **not** an approved model, and **not** a production weight proposal. The frozen `gsi-step0a` prototype and its `PROVISIONAL_RESEARCH_NOT_V1` baseline status were not modified.

---

## 1. Purpose and scope

This document records:

1. the data inputs, sample construction and split protocol approved for this exploratory work package;
2. the definition of the GSI gold-momentum proxy and the 13 candidate strategy/horizon configurations;
3. the execution, cost and statistical inference protocol;
4. the six pre-registered gates that every candidate had to pass to be considered validated;
5. the observed gate results and the resulting decision.

**Non-goals and prohibitions followed during the work:**

- No cTrader API, broker connection, credentials, order routing, paid data or automated trading was used or contacted.
- No change was made to the raw input files, the frozen `gsi-step0a` source/configs/exports/reports/git history, or production weights.
- This is a **gold-only** study on 50-tick-bar-derived 5-minute data. It cannot validate the full composite GSI, the USD-basket factor, silver confirmation, order-flow factors, or true tick execution.
- The candidate is **research-only**. The holdout window (2023-01-01 to 2026-09-07) was evaluated once during this work package and is now **consumed**; no further tuning on it is permitted.

---

## 2. Data inputs and sample construction

| Item | Value |
|---|---|
| Primary raw input | `C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv` (offline; read-only; not modified) |
| Raw input size | 438,698,340 bytes |
| Raw input SHA-256 | `8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6` |
| Raw rows / header | 6,595,047 rows; `OpenTimeUtc, Open, High, Low, Close, TickVolume, Spread` |
| Raw coverage (UTC) | 2013-07-24T06:00:59.224Z to 2026-09-07T11:33:20.159Z |
| Bar cadence | 50-tick bars (mean row spacing 62.79 s), **not** true tick data |
| Placeholder fields | `TickVolume` = 50 for 6,595,046 rows (15 on the final row); `Spread` = 0.0 for all rows. Neither is usable as volume/activity or cost information. |
| Derived bar grid | UTC 5-minute buckets of raw bar start timestamps: 896,690 filled bars over 1,380,451 calendar slots (64.956% overall; 97.128% inside active segments; 26,515 missing slots inside segments; 3,569 active segments split at gaps >30 min) |
| Raw-bar count per 5m bar | min 1, median 6, mean 7.355, p95 20, p99 25, max 84; the only usable activity proxy (`raw_bar_count`) |
| Intraday holes | 20,915 5-30 minute gaps (2.332% of 5m transitions), concentrated in 2013-2015 |
| Data quality posture | For **exploratory 5-minute research only**; not fit for tick-level execution, spread/slippage calibration, or true volume/order-flow inference. See `reports/2026-12-25-gold-historical-data-audit.md`. |

**Comparison-only sources** (read-only, not part of the primary research grid):

| File | Size | SHA-256 | Role |
|---|---:|---|---|
| `C:\Users\Administrator\Documents\Default Project\XAUUSD_Minute5_All.csv` | 10,419,757 bytes | `E7A259CEC1DD7F7DEDC9E59B368047B036ACE6A195EEEC1FADA6B45EA58D6CE0` | M5 comparison; spans 2024-07-17T22:00Z to 2026-09-11T20:50Z; shows material closing-print discrepancies vs Tick50 (max 202.29 bps on 2026-01-30 16:50 ET) |
| `C:\XAUUSD_Tick25_All.csv` | 121,716,315 bytes | `5B038F5BEB2D84FD76498411A32EB4EF8368C35BE6F30EFC96DD6E8758A7C29A` | Tick25 comparison; spans 2025-06-15T23:55Z to 2026-04-15T02:50Z in 5m buckets; agrees much more closely with Tick50 (5m return r=0.9795) |

The which-source-is-authoritative question for the 2026-01-30 and a few other closing prints is **unresolved offline**. Tick50/Tick25 agreement is not independent confirmation because both are 50/25-tick-family exports. The discrepancy is disclosed, not silently overridden; the 2026-01-30 tail is isolated in sensitivity analysis (`L_tail_sensitivity.csv`).

### 2.1 Calendar, session and split definitions

- **Timezone:** US Eastern Time with full 2007-2026 DST rules (DST begins second Sunday of March 07:00 UTC; ends first Sunday of November 06:00 UTC).
- **Trading day:** rolls at **17:00 ET**; `trading_dayno = floor((ET_epoch + 7h) / 86400)`; a trading day is labelled by the calendar date on which it starts at 17:00 ET.
- **Sessions (coarse, no external holiday calendar):** `closed` (0), `asia` 19:00-03:00 ET (1), `london` 03:00-08:00 ET (2), `overlap` 08:00-12:00 ET (3), `new_york` 12:00-17:00 ET (4), `off_hours` 17:00-19:00 ET (5). Weekends/Friday-after-17:00 are `closed`; the 44 missing weekdays are inferred from absent data.
- **Chronological splits (UTC):**

| Split | Window (UTC) | 5m bars | Embargo |
|---|---|---:|---|
| Train | 2013-07-24 to 2018-12-31 | 354,090 | 60 minutes before split end |
| Validation | 2019-01-01 to 2022-12-31 | 282,187 | 60 minutes at both boundaries |
| Holdout | 2023-01-01 to 2026-09-07 | 260,413 | 60 minutes after split start; **consumed** |

- **Leakage controls:** signals must lie inside the split after embargo and their forward target bar must lie in the same split; non-overlapping samples are spaced at least `k` 5-minute slots apart (k = 3, 6, 12 for 15m, 30m, 60m horizons). Thresholds are set on train only and applied unchanged out of sample.

---

## 3. Feature and GSI proxy definitions

### 3.1 Causal feature set

The feature grid (`out/features_5m.pkl`, 896,690 bars x 36 features) uses only information available at each bar's close. All rolling windows require contiguous filled 5-minute grid slots; missing inputs produce `NaN`, never imputation. Definitions are in `data-sources/historical-recorder-data-dictionary.md` and `out/feature_dictionary.json`. Key groups:

- trailing returns: `ret_1m`, `ret_3m` (aligned to the last 1-minute slot of the bucket via the 1m grid), `ret_5m`, `ret_10m`, `ret_15m`, `ret_30m`, `ret_60m`, `ret_120m`; acceleration `accel_5_15`, `accel_5_30`;
- realized volatility and range: `rv_60m`, `rv_5h`, `rv_6h`, `rv_12h`, `rv_ratio_1h_12h`, `atr_14_bps`, `bb_width_20_bps`, `range_60m_bps`, `tod_vol_bps`;
- location/trend: `dist_high_60m_bps`, `dist_low_60m_bps`, `dist_day_high_bps`, `dist_day_low_bps`, `ema5_20_sep_bps`, `ema20_slope_60m_bps`, `ema50_slope_60m_bps`, `macd_line_bps`, `macd_hist_bps`;
- events/oscillators: `rsi_14`, `breakout_60m`, `failed_breakout_60m`, `run_len`;
- activity and normalized momentum: `activity_ratio_60m`, `ret_5m_over_rv60`, `ret_30m_over_rv60`, `ret_60m_over_rv60`.

Forward targets are close-to-close: `fwd_15m = (close[gi+3]/close[gi] - 1)*1e4`, `fwd_30m` with k=6, `fwd_60m` with k=12, each requiring every intervening 5m slot to be filled. Valid counts: 844,754 / 817,699 / 778,939.

### 3.2 GSI gold-momentum proxy (`gsi_mom_smooth`)

The proxy re-implements, as closely as a 5-minute bar grid permits, the frozen prototype config `gsi-step0a/configs/gsi-momentum-baseline@0.1.0.json` (status `PROVISIONAL_RESEARCH_NOT_V1`; model `gsi-momentum-baseline@0.1.0`). It is a **bar-based proxy**, not the live 30-second prototype engine, and the frozen prototype was not modified or executed with live data.

1. **Subfeatures** (positive momentum over three horizons), computed only when the constituent returns are valid:

| Subfeature | Formula | Weight | Zero-MAD scale floor |
|---|---|---:|---:|
| `mom_0_5` | `ret_5m` | 0.40 | 2 bps |
| `mom_5_15` | `ret_15m - ret_5m` | 0.35 | 3 bps |
| `mom_15_60` | `ret_60m - ret_15m` | 0.25 | 5 bps |

2. **Causal robust normalization:** for each subfeature and each session class (0-5), z-score the value against the prior (strictly earlier) 30 observations of the same session class only: `z = clip((v - median) / max(1.4826 * MAD, floor), -3, +3)`, where median and MAD are the 30-sample median and median absolute deviation. The history is a rolling 30-observation window per subfeature per session class; the first z-score is available after 30 same-session-class observations. The current observation is added to history after scoring.
3. **Raw score:** `gsi_raw = 0.40*z1 + 0.35*z2 + 0.25*z3`, defined only when all three z-scores are valid.
4. **Smoothing:** a 5-minute half-life EMA of `gsi_raw`. At a gap in valid raw values, at a non-contiguous bar (time since last valid raw > 15 minutes), or at the first valid value, the smoother resets to the current raw value; otherwise with `delta_min = (t - last_t)/60` and `alpha = 1 - 2^(-delta_min/5)`, `smooth = alpha * raw + (1 - alpha) * previous_smooth`.
5. **Validity:** 778,814 smoothed values (86.85% of bars), first valid 2013-07-24T09:30:00Z; valid counts by year are in `out/gsi_proxy_meta.json`.
6. **Directional reading tested:** long (+1) when `gsi_smooth > 0`, short (-1) when `< 0`, flat when missing or exactly zero.

References: `scripts/research_lib.py` (`Data.compute_derived`), `scripts/gsi_proxy.py`, `out/gsi_proxy_meta.json`, `out/derived_features.pkl`.

---

## 4. Candidate configurations

All configurations are evaluated on the non-overlapping signal samples (`scripts/research_lib.py`, `Data.select`): signals are scanned in time within each split and accepted if eligible (valid target, same-split endpoint, 60-minute boundary embargo) and at least `k` 5m slots after the previously accepted signal. Trade direction is 0/±1 by the rules below. Entry is at the **open of bar `gi+1`**, exit at the **close of bar `gi+k`**.

Thresholds (train split only; from `K_cost_sensitivity` inputs):
`ret_30m` 20th/80th percentile = **-7.8309 / +7.6230 bps**;
`gsi_smooth` 20th/80th percentile = **-0.4486 / +0.4413**;
`rv_60m` 66th percentile = **4.8031 bps**.

| # | Configuration ID | Horizon (k slots) | Signal rule (direction) | Trades train / validation / holdout |
|---:|---|---|---|---:|
| 1 | `gsi_mom_smooth` | 15m (3) | `sign(gsi_smooth)`; flat if missing/0 | 87,194 / 86,818 / 81,544 |
| 2 | `gsi_mom_smooth` | 30m (6) | `sign(gsi_smooth)`; flat if missing/0 | 42,782 / 42,978 / 40,339 |
| 3 | `gsi_mom_smooth` | 60m (12) | `sign(gsi_smooth)`; flat if missing/0 | 20,641 / 21,062 / 19,734 |
| 4 | `gsi_mom_smooth_quintile` | 30m (6) | +1 if `gsi_smooth > 0.4413`; -1 if `< -0.4486`; else flat | 17,114 / 17,277 / 16,533 |
| 5 | `mom30_sign` | 30m (6) | `sign(ret_30m)`; flat if missing/0 | 45,933 / 44,100 / 41,267 |
| 6 | `mom60_sign` | 60m (12) | `sign(ret_60m)`; flat if missing/0 | 20,589 / 21,020 / 19,701 |
| 7 | `mom30_quintile` | 30m (6) | +1 if `ret_30m > 7.6230` bps; -1 if `< -7.8309` bps; else flat | 18,454 / 17,881 / 19,115 |
| 8 | `mom30_highvol_sign` | 30m (6) | `sign(ret_30m)` only if `rv_60m > 4.8031` bps; else flat | 14,238 / 14,587 / 17,330 |
| 9 | `rev30_sign` | 30m (6) | `-sign(ret_30m)`; flat if missing/0 | 45,933 / 44,100 / 41,267 |
| 10 | `breakout30_longshort` | 30m (6) | +1 if current close > max high of prior 6 contiguous bars; -1 if < min low; else flat | 9,932 / 10,399 / 9,937 |
| 11 | `breakout60_longshort` | 30m (6) | +1/-1 on breakout of prior 12 contiguous bars, as above | 6,163 / 6,935 / 6,846 |
| 12 | `breakout60_longshort` | 60m (12) | +1/-1 on breakout of prior 12 contiguous bars, as above | 3,032 / 3,544 / 3,441 |
| 13 | `failed_breakout60_short` | 30m (6) | -1 if `failed_breakout_60m == 1` (prior bar high exceeded the max high of the 12 preceding bars and current close fell back below that high); else flat | 2,688 / 3,197 / 3,107 |

The 13 configurations are grouped from 10 strategy families in `scripts/study_k.py`; all are evaluated identically on all three splits. Strategy code is fixed in `scripts/study_k.py` and referenced by Study L.

---

## 5. Evaluation protocol

### 5.1 Return definitions

- **Theoretical close-to-close return:** `direction * (close[gi+k] / close[gi] - 1) * 1e4` bps. This is the target `fwd_*` and is **not executable** (it includes the signal bar's close-to-next-open move).
- **Gross executable return:** `direction * (close[gi+k] / open[gi+1] - 1) * 1e4` bps. Entry at next bar open, exit at horizon bar close; no slippage, no partial fills, no financing, no market impact beyond the explicit cost scenarios.
- **Net return per trade:** `gross_executable - c` for round-trip cost scenarios `c ∈ {0.5, 1.0, 2.0, 3.0, 5.0}` bps. Costs are **assumptions**, not observed, because `Spread` is a 0.0 placeholder.
- **Break-even cost:** `gross_executable` mean in bps per trade.
- **Hit rate:** percentage of nonzero executable returns that are positive.

### 5.2 Statistical inference

- **Day-block bootstrap (K primary):** 500 resamples of trading days (`B_STRAT=500`, seed 2026-12-25), percentile 95% CIs for mean gross executable return.
- **Cluster-robust SE:** day-clustered influence-function SE for per-trade mean; two-sided normal p-values.
- **Multiple testing:** BH FDR within each study's own tests (`local q` in tables A-K), plus a **global ledger** pooling all 222 p-values per split across Studies A-K (666 tests total; `L_multiple_testing_ledger.csv`, `q_global`). Some tests are correlated (overlapping autocorrelation lags, shared signals, naive p-values for some daily ICs), so FDR survivors are screening evidence, not strict family-wise guarantees.
- **Tail sensitivity:** median, winsorized and trimmed means, mean excluding trading day 2026-01-30, and top-1% contribution (`L_tail_sensitivity.csv`).
- **Year stability and era robustness:** per-calendar-year and early (2013-2015) vs modern (2016-2026) means.
- **Best-in-sample check:** rank strategies by train gross executable return and inspect their validation/holdout performance (`L_best_in_sample.csv`).
- **Replication screen:** 222 effects shared by all three splits; sign consistency, p<0.05 and global q<0.05 across splits (`L_replication_screen.csv`).

### 5.3 Pre-registered gates (all six required for GO)

| Gate | Requirement |
|---|---|
| **G1** | Mean gross executable return > 0 in **validation AND holdout** |
| **G2** | Day-block bootstrap 95% CI lower bound > 0 in **validation AND holdout** |
| **G3** | Net of 1.0 bp round-trip cost > 0 in **validation AND holdout** |
| **G4** | Global BH `q < 0.05` in **validation AND holdout**, with the same sign as train |
| **G5** | At least 200 trades in each split AND positive mean gross executable return in at least 2 of the 4 holdout calendar years (2023, 2024, 2025, 2026 partial through 2026-09-07) |
| **G6** | Same sign of mean gross executable return in train, validation and holdout |

A candidate is **GO** only if all six gates are true; otherwise it is **NO-GO**. Gates were fixed before the holdout results were inspected.

---

## 6. Gate results and decision

### 6.1 All 13 configurations: NO-GO

| Configuration | Horizon | Train gross exec bps | Validation gross exec bps | Holdout gross exec bps | Holdout net 1 bp | Gates passed | Status |
|---|---|---:|---:|---:|---:|---|---|
| `gsi_mom_smooth` | 15m | +0.0095 | -0.0731 | +0.0800 | -0.9200 | 1/6 (G5) | NO-GO |
| `gsi_mom_smooth` | 30m | +0.0249 | +0.0297 | +0.0920 | -0.9080 | 3/6 (G1, G5, G6) | NO-GO |
| `gsi_mom_smooth` | 60m | +0.1621 | +0.1143 | +0.0188 | -0.9812 | 2/6 (G1, G6) | NO-GO |
| `gsi_mom_smooth_quintile` | 30m | -0.0528 | -0.0242 | +0.1440 | -0.8560 | 1/6 (G5) | NO-GO |
| `mom30_sign` | 30m | +0.0006 | -0.0105 | +0.0547 | -0.9453 | 1/6 (G5) | NO-GO |
| `mom60_sign` | 60m | +0.0412 | +0.0196 | -0.0142 | -1.0142 | 1/6 (G5) | NO-GO |
| `mom30_quintile` | 30m | -0.0756 | -0.0372 | +0.2003 | -0.7997 | 1/6 (G5) | NO-GO |
| `mom30_highvol_sign` | 30m | +0.0095 | -0.0099 | +0.2065 | -0.7935 | 1/6 (G5) | NO-GO |
| `rev30_sign` | 30m | -0.0006 | +0.0105 | -0.0547 | -1.0547 | 1/6 (G5) | NO-GO |
| `breakout30_longshort` | 30m | -0.1184 | -0.2654 | +0.2039 | -0.7961 | 1/6 (G5) | NO-GO |
| `breakout60_longshort` | 30m | -0.1692 | -0.3154 | +0.2175 | -0.7825 | 1/6 (G5) | NO-GO |
| `breakout60_longshort` | 60m | +0.3290 | -0.4901 | +0.3032 | -0.6968 | 1/6 (G5) | NO-GO |
| `failed_breakout60_short` | 30m | -0.3369 | -0.2768 | +0.6356 | -0.3644 | 1/6 (G5) | NO-GO |

Source: `out/tables/L_candidate_gates.csv`, `out/tables/K_cost_sensitivity.csv`.

Summary of gate failures:

- **0 of 13** configurations pass all six gates.
- **No** configuration passes G2 (bootstrap CI lower bound > 0 in validation and holdout), G3 (positive net of 1 bp), or G4 (global FDR q<0.05 in validation and holdout with train-consistent sign).
- Only `gsi_mom_smooth` 30m passes G1 and G6; it still fails G2, G3 and G4, and its holdout mean is positive in only 2 of 4 holdout calendar years (2023 +0.0109, 2024 -0.0150, 2025 -0.0451, 2026 +0.5664 bps).
- `gsi_mom_smooth` 60m passes G1 and G6 but fails G5 because only 1 of 4 holdout years is positive (2023 -0.0084, 2024 -0.1074, 2025 -0.1075, 2026 +0.4285 bps), and fails G2-G4.
- The other 11 configurations pass only G5 (trade count and year breadth); all have negative or mixed-sign validation and holdout results and fail G1/G2/G3/G4/G6.

### 6.2 Core evidence: the GSI proxy has no directional skill

Directional test of the frozen baseline's gold-momentum proxy (long if `gsi_smooth > 0`, short if `< 0`; theoretical close-to-close signed return in bps):

| Split | Horizon | Trades | Mean signed bps (theoretical) | 95% day-block CI | p | Hit % | Unconditional up-share % |
|---|---:|---:|---:|---|---:|---:|---:|
| Train | 15m | 87,194 | +0.0131 | [-0.0448, 0.0767] | 0.693 | 47.89 | 49.87 |
| Train | 30m | 42,782 | +0.0294 | [-0.0896, 0.1599] | 0.662 | 48.24 | 49.74 |
| Train | 60m | 20,641 | +0.1708 | [-0.1084, 0.4221] | 0.208 | 48.77 | 49.63 |
| Validation | 15m | 86,818 | -0.0743 | [-0.1420, -0.0022] | 0.0251 | 48.67 | 50.49 |
| Validation | 30m | 42,978 | +0.0296 | [-0.0799, 0.1627] | 0.662 | 48.73 | 50.69 |
| Validation | 60m | 21,062 | +0.1115 | [-0.1527, 0.3539] | 0.419 | 49.14 | 50.65 |
| Holdout | 15m | 81,544 | +0.0793 | [0.0001, 0.1547] | 0.0677 | 49.25 | 50.87 |
| Holdout | 30m | 40,339 | +0.0920 | [-0.0957, 0.2891] | 0.295 | 49.12 | 51.11 |
| Holdout | 60m | 19,734 | +0.0181 | [-0.3066, 0.2936] | 0.917 | 49.44 | 51.61 |

**Hit rate is below 50% and below the unconditional up-share in every split and horizon.** Bullish share of signals is 49.5-50.5%, so the low hit rate is not a signal-skew artifact. Gross executable results are no better: the best mean in any split is +0.0920 bps/trade (holdout 30m) and all are negative net of 1.0 bp (best -0.3644 bps, which is the failed-breakout holdout row; among the three GSI configurations, best net is -0.9080 bps).

### 6.3 Costs and sample-size reality

- Across all 39 strategy x horizon x split rows, gross executable mean never exceeds **+0.6356 bps/trade** and net of 1.0 bp is always negative (range -1.3369 to -0.3644 bps).
- At the 0.5 bp cost scenario, the only positive row is holdout `failed_breakout60_short` (+0.1356 bps); its train (-0.3369) and validation (-0.2768) rows are negative.
- The GSI proxy trades 81,544-87,194 times per split at 15m, 40,339-42,978 at 30m and 19,734-21,062 at 60m. Even a 1 bp round-trip cost swamps the near-zero gross means; cumulative net equity curves are steeply negative (`K_equity_curves.csv`, `out/charts/equity_curves.svg`).

### 6.4 Multiple testing, robustness and replication

- **Global FDR ledger:** 222 tests per split, 666 total. Train: 42 p<0.05, 25 global q<0.05. Validation: 27 p<0.05, 9 global q<0.05. Holdout: 35 p<0.05, 2 global q<0.05.
- **Holdout global survivors (2):**
  1. `A variance_ratio_k3` (VR-1 = -0.03415, q≈0; VR = 0.9771 / 0.9502 / 0.9659 train/validation/holdout). It is the only effect passing global q<0.05 in all three splits. It is a short-horizon negative serial-dependence/mean-reversion property of the 50-tick 5-minute series (VR deviation 2-5%), with no cost-surviving tradable implementation (`rev30_sign` holdout gross -0.0547 bps; break-even far below any cost).
  2. `F session_asia_ic_ret30_fwd30` (holdout IC +0.03087, p=0.00015, global q=0.01665; train -0.00663, validation -0.00631). A holdout-only sign flip; not replicated.
- **Replication screen:** of 222 effects tested in all three splits and 51 sign-consistent effects, only two have p<0.05 with the same sign in all three (`A run_continuation_after_3_down`, `A variance_ratio_k3`); only `A variance_ratio_k3` passes global q<0.05 in all splits. `run_continuation_after_3_down` is +0.1178 / +0.1913 / +0.1207 bps (p 0.00025 / ~0 / 0.0129) but fails global q in holdout (q=0.160) and its sign-continuation frequency is below 50%.
- **Tail sensitivity:** GSI 30m holdout mean +0.0920 bps has median -0.1976, 1/99 winsorized mean +0.0449, trimmed mean -0.0119, ex-2026-01-30 mean +0.0891 (43 trades on that trading day); the top 1% of trades sum to 31,741.8 bps vs a total of +3,711.4 bps (share 855%), showing the mean is dominated by the right tail. The failed-breakout holdout mean +0.6356 is more robust within holdout (median +0.4412, winsor +0.6241, trim +0.5948, ex-2026-01-30 +0.6471) but has negative train/validation means and fails costs and five gates.
- **Year stability:** GSI directional 30m executable mean by year ranges from -0.168 (2017) to +0.566 (2026 partial) and is positive in 7 of 14 calendar years (2013, 2014, 2016, 2019, 2022, 2023, 2026 partial) while negative in 2015, 2017, 2018, 2020, 2021, 2024 and 2025. The positive 2026 figure coincides with the 2026-01-30 tail event; it is not evidence of a stable edge.
- **Era robustness:** GSI smooth IC for fwd30 is +0.00321 (2013-2015, n=13,452) vs +0.00041 (2016-2026, n=112,647); GSI directional executable +0.0637 vs +0.0461 bps; `mom30_sign` +0.0246 vs +0.0125 bps. Any early-era signal is weaker in the modern era.
- **Best-in-sample check:** the top train performer `breakout60_longshort` 60m (+0.3290 bps train) is -0.4901 in validation and +0.3032 in holdout (net 1 bp -1.4901 / -0.6968); rank 2 `gsi_mom_smooth` 60m is +0.1621 / +0.1143 / +0.0188. Selecting the train winner would have picked one of the worst validation performers.

### 6.5 What is (and is not) left standing

**Not validated / rejected as a tradable edge:** GSI momentum baseline proxy, raw momentum signs, reversal, quintiles, breakout long/short, failed-breakout short, high-volatility momentum, Volatility-regime effects, session/hour effects, RSI extremes, acceleration/pullback events, higher-timeframe (4h) momentum, daily momentum, and activity-proxy effects. Where holdout-only positives appear (failed-breakout short, intraday gap continuation, Asian-session momentum IC, GSI quintile spread), they are not replicated in train/validation, usually not significant after global FDR, and/or tail-dependent. They are hypotheses for fresh data, not findings.

**Surviving statistical regularity:** mean reversion at very short horizons (`variance_ratio_k3 < 1` in all splits, global q≈0). It is a property of the sampled series, with an economically tiny magnitude that cannot cover costs. It is not a gold-momentum candidate and does not justify production changes.

---

## 7. Decision and restrictions

1. **Status:** `GSI-gold-momentum-candidate@0.1.0` is **NOT VALIDATED / NO-GO**. No configuration in this specification is approved for production, paper trading, or live trading.
2. **No production changes:** do not modify weights, risk limits, deployment configs, or model status in `gsi-step0a` on the basis of this research. The prototype's baseline remains `PROVISIONAL_RESEARCH_NOT_V1` and v1.0 is not approved.
3. **No holdout reuse:** the 2023-01-01 to 2026-09-07 holdout was consumed in this evaluation. Any further evaluation, threshold tweak, horizon addition, or feature selection on this data is in-sample and prohibited for this research line.
4. **No false promotion:** holdout-only positives, in-sample winners, conditional features, and short-horizon statistical regularities must not be promoted as validated edges.
5. **Offline security posture:** no broker connectivity, credentials, automated trading, or paid data acquisition. No remote Git repository is configured for the frozen `gsi-step0a` folder or this standalone research folder; no commit/push was performed and no remote was invented.
6. **Scope limits:** this is a gold-only proxy study. It does not validate the full composite GSI, the USD-basket factor, silver confirmation, order-flow/sentiment factors, or true-tick execution.

---

## 8. Prerequisites for any future re-validation

None of the following has been started; each requires explicit owner authorization and, where applicable, fresh data and budget.

1. **Fresh, untouched data:** a new out-of-sample gold series not used anywhere in this work package; the current holdout must not be reused for tuning.
2. **Source resolution:** an independent authoritative price/bar source to resolve the Tick50 vs M5 vs Tick25 closing-print discrepancy (especially 2026-01-30 and 2026-04-10), plus documented volume and spread semantics.
3. **True tick/quote data and an execution-cost model:** bid/ask, trade prints, observed spread, slippage and latency assumptions; the current `Spread=0.0` and `TickVolume=50` placeholders are unusable for cost validation.
4. **Pre-registration before data access:** a new hypothesis, feature set, candidate configurations, cost scenarios, and gate thresholds fixed in advance; only then evaluate on fresh validation/holdout splits with embargo/purging as in this protocol.
5. **Full-composite scope separately:** USD-basket and silver-confirmation data and a composite methodology validation are required before any claim about the full GSI; this is outside the gold-only work package.
6. **Governance:** owner sign-off, audit of any code/config change through a proper authorized repository and remote, and no live deployment without a fresh successful gate pass and separate approval.

---

## 9. References

- `reports/2026-12-25-gold-historical-data-audit.md` — raw input audit, grid construction, cross-source comparison, calendar and quality.
- `reports/2026-12-25-gold-momentum-research.md` — full survey of Studies A-L, methods, results and limitations.
- `data-sources/historical-recorder-data-dictionary.md` — field-level definitions for raw, derived bars, features, targets, proxy and candidate thresholds.
- `data-sources/historical-input-manifest.json` — hashes, sizes and inventory.
- `out/tables/L_candidate_gates.csv` — gate results for all 13 configurations.
- `out/tables/K_cost_sensitivity.csv`, `out/tables/K_equity_curves.csv` — per-trade theoretical/executable returns, cost scenarios and equity curves.
- `out/tables/G_gsi_proxy.csv` — GSI proxy directional tests.
- `out/tables/L_multiple_testing_ledger.csv`, `L_global_fdr_survivors.csv`, `L_replication_screen.csv`, `L_tail_sensitivity.csv`, `L_year_stability.csv`, `L_era_robustness.csv`, `L_best_in_sample.csv` — robustness and FDR evidence.
- Scripts: `scripts/research_lib.py`, `scripts/study_k.py`, `scripts/study_l.py`, `scripts/gsi_proxy.py`, `scripts/research_features.py`.
- Frozen reference (read-only, unchanged): `gsi-step0a/` at commit `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`; config `configs/gsi-momentum-baseline@0.1.0.json`.
