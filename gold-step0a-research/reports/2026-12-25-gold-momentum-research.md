# Gold Momentum Research Report — GSI Step 0A Historical Work Package

**Deliverable date:** 2026-12-25  
**Data:** supplied `XAUUSD_Tick50_All.csv` aggregated to UTC 5-minute bars (see `reports/2026-12-25-gold-historical-data-audit.md`)  
**Scope:** exploratory, offline, gold-only historical research. No broker connectivity, credentials, paid data, automated trading, production weight changes, or modifications to the frozen `gsi-step0a` prototype.  
**Bottom line:** **No validated gold-momentum edge and no candidate approved.** All 13 tested strategy/horizon configurations fail the pre-registered gate set (**0 GO / 13 NO-GO**). The GSI gold-momentum proxy's directional hit rate is below 50% and below the unconditional up-share in every split and horizon; its mean executable return before costs is at most +0.092 bps/trade and is negative net of even 1 bp in every split. Only one statistical effect — a variance ratio below 1 at 15 minutes — survives global FDR in all three splits, and it is a microstructure/mean-reversion property, not a cost-surviving trading rule. The holdout (2023-01-01 to 2026-09-07) was evaluated once in this suite and is now consumed; no further tuning on it is permitted.

---

## 1. Scope, questions and decision context

The work package asked whether the supplied 2013-2026 Tick50 gold history contains a robust, exploitable intraday momentum effect, and whether the frozen prototype's gold-momentum baseline (`gsi-momentum-baseline@0.1.0`, status `PROVISIONAL_RESEARCH_NOT_V1`) has directional or return-predictive value once proxy-implemented on 5-minute bars and evaluated out of sample.

Rules followed:

- Chronological train/validation/holdout split, 60-minute embargo at split boundaries, same-split target endpoints, non-overlapping evaluation subsets.
- No look-ahead: all features/baselines are trailing; regime/quintile thresholds are set on train only and applied unchanged out of sample.
- Day-block bootstrap confidence intervals for clustered intraday observations; global Benjamini-Hochberg FDR ledger across all tests; replication screen; era/year stability; tail sensitivity.
- Costs are explicit scenarios (0.5/1/2/3/5 bps round trip per traded leg) because `Spread` is a 0.0 placeholder.
- Theoretical close-to-close returns are distinguished from executable returns (entry at next bar open, exit at horizon bar close).
- Results are exploratory and gold-only; they cannot validate the USD-basket, silver-confirmation, or full composite GSI performance.

**Holdout disclosure:** the holdout window was evaluated once during this work package for the pre-registered candidate set and studies. It is now used evidence; any further search on it would be in-sample and is prohibited for this research line. Any future confirmatory work requires fresh data not used here.

---

## 2. Data and sample construction

The raw file has 6,595,047 rows spanning 2013-07-24T06:00:59Z to 2026-09-07T11:33:20Z. It is 50-tick bar data, not true ticks; `TickVolume` is 50 for every row except the final row (15), and `Spread` is 0.0 throughout. Raw-bar count per 5-minute bucket (mean 7.355, median 6) is the only activity proxy.

Key data findings (full detail in the audit report):

- 5-minute grid: 1,380,451 calendar slots, 896,690 filled (64.956%); 3,569 active segments; fill inside active segments 97.128%; 26,515 missing active-segment slots; 20,915 intraday 5-30 minute gaps (2.332% of transitions), heavily concentrated in 2013-2015.
- 5-minute close-to-close returns (n=872,206): mean 0.01114 bps, std 6.21299 bps, excess kurtosis 64.68, min -385.83 bps, max +298.25 bps.
- Daily (17:00 ET rollover, full days only: 3,337): 1,334.09 -> 4,420.83 (+231.374%); mean +0.0411%/day, std 1.0129%, annualized vol 16.08%, max drawdown -26.67%; worst day 2026-01-30 -11.387% (a 16:54:58 ET discontinuity), best day 2026-02-03 +5.86%.
- Source disagreement: Tick50 and Tick25 agree closely (common 5m returns r=0.9795; 213-day close difference mean 2.10 bps), while M5 differs materially on a few closing prints (5m returns r=0.9337; mean absolute close difference 1.13 bps; max 202.29 bps on 2026-01-30 16:50 ET). Which print is authoritative is unresolved offline; 2026-01-30 is isolated in tail sensitivity.

Chronological splits (UTC):

| Split | Window | 5m bars | Notes |
|---|---|---:|---|
| Train | 2013-07-24 to 2018-12-31 | 354,090 | 60m embargo before end |
| Validation | 2019-01-01 to 2022-12-31 | 282,187 | 60m embargo at both boundaries |
| Holdout | 2023-01-01 to 2026-09-07 | 260,413 | 60m embargo after start; consumed |

Feature grid: 36 causal features plus targets `fwd_15m`, `fwd_30m`, `fwd_60m` (close-to-close, requiring contiguous filled slots). Definitions are in `data-sources/historical-recorder-data-dictionary.md` and machine-readable in `out/feature_dictionary.json`. Targets are valid on 844,754 / 817,699 / 778,939 bars respectively.

GSI proxy: implemented from the frozen config as subfeatures 0-5m (weight 0.4, floor 2 bps), 5-15m (0.35, floor 3 bps), 15-60m (0.25, floor 5 bps), each robustly z-scored against the prior 30 same-session-class observations (median/MAD with 1.4826 consistency constant and floor), clipped to +/-3, combined, then smoothed by a 5-minute half-life EMA that resets after gaps >15 minutes. First valid value 2013-07-24T09:30Z; 778,814 valid smoothed values (86.85% of bars; by-year counts in `out/gsi_proxy_meta.json`). This is a bar-based proxy, not the live 30-second prototype engine.

---

## 3. Methods and pre-registered gates

- **Horizon samples:** 15m/30m/60m targets use 3/6/12 five-minute slots. Study B and K select non-overlapping signals by spacing samples at least k slots apart; other studies state their spacing explicitly in each tidy table's JSON method field and table notes.
- **Inference:** day-block bootstrap percentile intervals (minimum 10 days; B=200-500 depending on study) for means/ICs; cluster-robust standard errors where shown; two-sided p-values. Global FDR applies Benjamini-Hochberg across all 222 p-values per split collected from studies A-K (666 tests total), with the caveat that some underlying tests are serially correlated and use naive p-values; results are therefore screening evidence, not exact family-wise guarantees. In tables A-K the `q` column is the study-local BH adjustment computed across that study's own tests in that split; the 222-test-per-split global ledger is reported separately in `L_multiple_testing_ledger.csv`, `L_global_fdr_survivors.csv`, and `L_candidate_gates.csv` (`q_global`). Text labels local q and global q explicitly where the distinction matters.
- **Executable return:** for direction `d` (+1 long, -1 short) on a signal bar at grid index `gi`, `d * (close[gi+k] / open[gi+1] - 1) * 1e4` bps. Theoretical return uses `close[gi+k]/close[gi] - 1`. Entry/exit excludes the signal bar's close-to-next-open move; no slippage or market impact is modeled beyond the explicit cost scenarios.
- **Cost scenarios:** 0.5, 1.0, 2.0, 3.0, 5.0 bps round trip per trade; break-even cost = gross executable mean bps. Net bps per trade = gross executable - cost.
- **Pre-registered gates (all six required for GO):**
  - **G1:** mean gross executable return > 0 in validation AND holdout.
  - **G2:** day-block bootstrap 95% CI lower bound > 0 in validation AND holdout.
  - **G3:** net of 1.0 bp round-trip cost > 0 in validation AND holdout.
  - **G4:** global BH q < 0.05 in validation AND holdout, with the same sign as train.
  - **G5:** at least 200 trades per split AND positive mean in at least 2 of the 4 holdout calendar years (2023, 2024, 2025, 2026 partial through 2026-09-07).
  - **G6:** same sign of gross executable mean in train, validation and holdout.
- **Candidate set:** 13 strategy/horizon configurations spanning the GSI proxy, raw momentum, reversal, quintiles, breakouts, failed-breakout short, and high-volatility momentum: `gsi_mom_smooth` 15m/30m/60m, `mom30_sign` 30m, `mom60_sign` 60m, `rev30_sign` 30m, `mom30_quintile` 30m, `gsi_mom_smooth_quintile` 30m, `breakout30_longshort` 30m, `breakout60_longshort` 30m/60m, `failed_breakout60_short` 30m, `mom30_highvol_sign` 30m. Thresholds: train quintiles for momentum/GSI; train 66th percentile of `rv_60m` for high-vol; failed-breakout definition from `failed_breakout_60m`.

---

## 4. Study results

All numbers below are rounded for readability; exact values are in the named tables under `out/tables/` and in `out/results_*.json`. "n/s" means not significant after the stated adjustment.

### A. Short-horizon persistence, variance ratios, sign transitions

- Lag-1 5-minute return autocorrelation: train -0.01926, validation -0.02519, holdout +0.00133 (p=0.498). Lag-5: -0.00845 / +0.00450 / +0.00175. Lag-12: +0.00361 / +0.00238 / +0.00062. The negative short-lag autocorrelation is strong in train/validation but vanishes in holdout.
- Variance ratios (variance of k-bar returns / k x 1-bar variance; <1 indicates mean reversion): k=2 0.9775 / 0.9722 / 0.9971; k=3 0.9771 / 0.9502 / 0.9659; k=6 0.9848 / 0.9295 / 0.9624; k=12 1.0230 / 0.9554 / 0.9456; k=24 1.0903 / 0.9567 / 0.9285 (train/validation/holdout). k=3 is below 1 in all splits and is the only effect reaching global q<0.05 in all three (train q≈0, validation q≈0, holdout q≈0; z=-5.02 train, -10.16 validation, -6.71 holdout).
- Sign transitions: P(next up | up) 48.28% / 49.16% / 49.58%; P(next up | down) 51.47% / 51.48% / 51.53%; unconditional up share 49.88% / 50.31% / 50.54%. There is a slight short-horizon reversal tendency, not momentum.
- Run continuation after three consecutive down bars: mean next 5m return +0.1178 / +0.1913 / +0.1207 bps (p 0.00025 / ~0 / 0.0129); sign-continuation frequency only 45.7% / 46.6% / 47.3% (below 50%), so the positive mean comes from larger up-moves after declines, not directional persistence. After three up bars: -0.0999 / -0.0554 / +0.0674 bps (sign flips). Economically negligible before costs and fails global q in holdout (q=0.160).

### B. Horizon ICs and sign conditionals

Non-overlapping Spearman ICs of trailing returns with forward returns are slightly negative in train/validation and near zero in holdout (e.g., `ret_60m` -> 30m horizon: -0.0400 / -0.0269 / -0.0128; Pearson +0.0130 / +0.0041 / -0.0001). `ret_120m` -> 30m Pearson +0.0188 train (p=0.0003, local q=0.0013, global q=0.0044), +0.0063 validation, -0.0130 holdout (p=0.0108, local q=0.081, global q=0.160). Hit rates are 47.8-49.7% across feature/horizon/split cells. Sign-conditioned means (up30 minus down30): 30m horizon +0.013 / -0.0266 / +0.1015 bps (p 0.915 / 0.841 / 0.519); 60m horizon +0.3286 / +0.1944 / -0.0184 bps (p 0.218 / 0.507 / 0.957). No usable directional edge.

### C. Breakouts and failed breakouts

- 30m horizon, `breakout_60m`: -0.1468 / -0.2440 / +0.2215 bps (train/val/holdout); `failed_breakout_60m` (short event; its short side is the positive of the quoted event mean): +0.3319 / +0.2819 / -0.6287 (holdout p=0.0349, local q=0.233, global q=0.240); `near_high_60m`: -0.0654 / -0.0242 / +0.2019 (holdout p=0.0245, local q=0.233, global q=0.240); `near_low_60m`: -0.0636 / +0.1060 / +0.1160; `breakout_30m`: -0.3379 / -0.1615 / +0.3799; `breakdown_30m`: -0.1210 / +0.3867 / -0.0009; `breakdown_120m`: +0.4798 / +0.5658 / -0.6742. None survives local or global FDR; signs flip across splits.
- 60m horizon, train `breakdown_15m`: -1.0125 bps (p=0.0022, local q=0.0441, global q=0.0244) is the only Study C test with local q<0.05, but validation is +0.0918 and holdout +0.0599. No other 60m-horizon event reaches local q<0.05 (all other 60m local q-values exceed 0.23), and the only other 60m test with p<0.05 is holdout `near_high_60m` (+0.4653 bps, p=0.0144, local q=0.2329, global q=0.1602), also non-significant after FDR.
- Holdout failed-breakout reversal (short event, 30m) is +0.6356 bps gross executable with CI [0.0502, 1.2509] and 4/4 positive holdout years, but it is negative in train/validation (-0.2768 validation, -0.3369 train), global q=0.240 (local q=0.423), net of 1 bp = -0.3644 bps, and fails 5 of 6 gates. It is a post-hoc holdout pattern, not a validated rule.

### D. Acceleration and pullback

30m acceleration ICs: `accel_5_15` -0.0072 / -0.0112 / +0.0065; `accel_5_30` -0.0048 / -0.0084 / +0.0095 (validation p=0.0180 and 0.0768, local q 0.0719 and 0.1535; holdout p=0.184 and 0.0525, local q 0.368 and 0.210); no acceleration IC has local or global q<0.05. 60m `accel_5_30` train +0.0168 (p=0.016, local q=0.064), validation -0.0003, holdout +0.0061. Event `up30_up5` holdout 30m +0.3762 (p=0.0043, local q=0.068, global q=0.105); `pullback_minus_acceleration_up` 30m +0.3426 / +0.2492 / -0.5206 (p 0.0747 / 0.215 / 0.0228; local q 0.398 / 0.492 / 0.091; holdout global q=0.240); no consistent cost-surviving pattern.

### E. Volatility regimes

Train-tercile volatility regimes applied out of sample, 30m forward means (low/mid/high vol): train -0.0837 / -0.0188 / -0.0190; validation -0.0316 / +0.0703 / +0.0629; holdout +0.0795 / +0.2000 / +0.0793; all 30m local q>=0.20 (smallest is holdout mid-vol, p=0.0667, local q=0.200, global q=0.374). At 60m, holdout mid-vol mean is +0.5687 (p=0.0142, local q=0.0854, global q=0.160) while all other 60m regime q-values exceed 0.71. Within-regime momentum ICs are mixed and non-significant after FDR: train mid -0.0170 (p=0.0425, local q=0.127), validation low -0.0183 (p=0.0282, local q=0.085), holdout low -0.0083 (p=0.395), high -0.0001 (p=0.990). `bb_width_20` 30m IC: train +0.0228 (p=1e-5, local q=8e-5, global q=0.0004), validation -0.0024 (p=0.628), holdout +0.0171 (p=0.00078, local q=0.011, global q=0.058); the validation sign flip makes the relation non-monotone across splits. Most remaining volume/volatility tests have local q>0.3.

### F. Session and hour effects

- 30m session means: off_hours +0.8345 / -0.0788 / +0.9212 bps (train p=0.0011, local q=0.0058, global q=0.017; validation n/s; holdout p=0.0068, local q=0.034, global q=0.122) — large but inconsistent in validation and based on thin off-hours samples; asia -0.0622 / +0.1187 / +0.1799; new_york +0.0184 / -0.1245 / +0.0798; london -0.0244 / -0.1091 / +0.2451.
- Momentum IC (`ret_30m` vs forward 30m) within session: asia -0.0066 / -0.0063 / +0.0309 (holdout p=0.00015, local q_ic=0.0009, global q=0.017 — a holdout-only sign flip); new_york +0.0300 (train local q_ic=0.0288, global q=0.043) / -0.0489 (validation local q_ic=2e-5, global q≈0) / -0.0324 (holdout local q_ic=0.0096, global q=0.101) — strong sign reversal; overlap train -0.00745 / validation +0.03156 (local q_ic=0.0124, global q=0.076) / holdout -0.00361. Session hit rates lie between 46.51% and 50.94%. No stable session-momentum edge.
- Hourly profile: holdout 30m forward means vary widely by ET hour (e.g., +0.921 bps 18:00 ET, +0.902 at 20:00, -0.574 at 16:00); hourly momentum hit rates span 41.0-51.2% across all hour/split cells (holdout 46.8-51.0%). These are descriptive, not pre-registered tradable claims. `F_hourly.csv` contains all 24 hours per split.

### G. Normalized momentum, RSI and the GSI proxy

- GSI smooth proxy IC vs 30m forward: -0.00219 / -0.00262 / +0.00616 (p 0.650 / 0.586 / 0.216; all local q>0.4). 15m horizon validation IC -0.00983 (p=0.00376, local q=0.0188) but holdout +0.00389 (p=0.267). 60m near zero. No positive robust IC.
- RSI extremes: train 60m `rsi_ge_75` +1.8373 (p=0.0153, local q=0.173), `rsi_le_25` -1.2710 (p=0.0288, local q=0.173); holdout 30m `rsi_ge_70` +0.5742 (p=0.0132, local q=0.158), `rsi_le_25` -0.4913 (local q=0.373); all local q>0.15 and signs unstable between extremes and horizons.
- Top-vs-bottom quintile spreads: 30m train `gsi_mom_raw` -0.2424, smooth -0.0896; validation -0.1722, -0.0468; holdout +0.6299 (p=0.0324, local q=0.162, global q=0.240) and +0.2898 (p=0.325). All non-significant after global FDR; the holdout sign differs from train/validation.
- **GSI proxy directional test (long if smooth score >0, short if <0; forward close-to-close signed return):**

| Split | Horizon | Trades | Mean signed bps | 95% day-block CI | p | Hit % | Unconditional up-share % |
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

The hit rate is **below 50% and below the unconditional up-share in every split and horizon**. Bullish share of signals is close to 50% (49.5-50.5%), so the low hit rate is not explained by signal skew. Holdout 15m mean has a CI barely above zero in theoretical close-to-close terms, but the executable version gives +0.0800 bps with CI [-0.0068, 0.1612], and net of 1 bp is -0.92 bps. Validation 15m is significantly negative theoretically (-0.0743 bps, CI [-0.142, -0.0022]). Overall the proxy has no reliable directional edge and no cost-surviving return.

### H. Gaps and reopenings

- Intraday gaps (5-60 minute hole inside a contiguous forward window, continuation = sign(gap) x forward from gap-bar open, sampled >=60 minutes apart): train n=2,899, mean absolute gap 0.356 bps, corr with fwd30 0.026 (p=0.160), continuation30 +0.1977 bps (p=0.447), continuation60 +0.2718; large gaps n=1,449 +0.2473. Validation n=462: corr -0.0819, continuation30 -0.0006, continuation60 +0.345. Holdout n=149 (136 days, mean absolute gap 0.167): corr 0.2204 (p=0.0068), continuation30 +1.3979 (CI [0.1276, 2.731], p=0.0344), continuation60 +2.9165 (CI [1.0055, 4.9111], p=0.0037), large n=19 +1.8322 (p=0.177). The holdout gap-continuation result is not replicated in train/validation and is based on only 149 events; treat as a hypothesis, not an edge.
- Daily reopenings: train n=419, mean absolute gap 0.575 bps, continuation hour -0.1525, day +1.222 (p=0.747); validation n=778, mean absolute gap 0.582, hour -0.0162, day -1.7947; holdout n=840, mean absolute gap 0.634, corr with first hour 0.1031 (p=0.0028, local q=0.101, global q=0.101) but continuation hour -0.0944 (p=0.906), day +0.8646 (p=0.846), large gaps (n=319) continuation hour -0.1578 (p=0.919). No robust reopening edge.

### I. Higher timeframes and daily momentum

- Intraday 4-hour momentum (`ret_240m` vs next 60m): train Pearson +0.0252 (p=0.0024, q=0.0024, CI [-0.0019, 0.0468]), validation +0.0010, holdout +0.0049 (q=0.530). `ret_60m` train +0.0270 (p=0.0001, q=0.00015), validation -0.0016, holdout +0.0080; `ret_120m` train +0.0297, validation +0.0115, holdout -0.0046. Train-only weak positive IC does not replicate.
- Daily momentum (3,337 full-day closes, 2013-07-25 to 2026-09-04; lag-1 return observations n=3,335: train 1,354, validation 1,033, holdout 948; lag-1 IC): train -0.0529 (CI [-0.1074, 0.0003], naive p=0.0515, local q=0.206), validation +0.0269, holdout -0.0088 (local q=0.786). Lag-5: +0.0183 / -0.0503 / -0.0097; lag-20: -0.0229 / -0.0500 / -0.0706 (holdout naive p=0.0298, local q=0.119); lag-60: -0.0295 / -0.0204 / -0.0318; hit rates 47.3-54.1%. Daily spreads (top vs bottom quintile by prior 5d/20d return) all have p>0.12 and CIs spanning zero widely (e.g., 5d: train +3.20 bps CI [-12.56, 17.25]; validation -17.28 CI [-40.18, 2.53]; holdout +2.83 CI [-19.37, 21.27]). No robust daily momentum.

### J. Activity proxy

- IC of `activity_ratio_60m` with 30m forward: train +0.00469 (p=0.331), validation +0.01496 (p=0.00193, local q=0.0077), holdout -0.00108 (p=0.828); sign flip. Raw 50-tick bar count: train +0.00911 (p=0.0397, local q=0.159), validation +0.00712, holdout -0.00970 (p=0.0459); 60m horizon near zero. No stable activity IC.
- Events (30m): low activity ratio train -0.2160 (p=0.123), validation -0.3392 (p=0.0144, local q=0.173), holdout -0.0740; low raw count train -0.2483, validation -0.3662 (p=0.0457), holdout +0.2499 (sign flip); high activity ratio train +0.0077, validation +0.2203, holdout +0.0432. Weak and inconsistent, with no cost-surviving rule.

### K. Execution and cost sensitivity

Break-even gross executable return (mean bps/trade) never exceeds **0.6356 bps** across all 39 strategy x horizon x split rows; every row is negative net of 1.0 bp (best is -0.3644 bps). At 0.5 bp only the holdout `failed_breakout60_short` row is positive (+0.1356 bps), while its train and validation rows are negative. Key results for the three primary proxy/sign candidates (gross executable bps, hit %, net 1 bp):

| Strategy | Horizon | Split | Trades | Gross exec bps | 95% CI | Hit % | Net 1 bp | Break-even bps |
|---|---|---:|---:|---:|---|---:|---:|---:|
| gsi_mom_smooth | 15m | Train | 87,194 | +0.0095 | [-0.0583, 0.0737] | 47.56 | -0.9905 | 0.0095 |
| gsi_mom_smooth | 15m | Validation | 86,818 | -0.0731 | [-0.1436, -0.0035] | 48.50 | -1.0731 | -0.0731 |
| gsi_mom_smooth | 15m | Holdout | 81,544 | +0.0800 | [-0.0068, 0.1612] | 49.18 | -0.9200 | 0.0800 |
| gsi_mom_smooth | 30m | Train | 42,782 | +0.0249 | [-0.0985, 0.1419] | 48.07 | -0.9751 | 0.0249 |
| gsi_mom_smooth | 30m | Validation | 42,978 | +0.0297 | [-0.0989, 0.1564] | 48.62 | -0.9703 | 0.0297 |
| gsi_mom_smooth | 30m | Holdout | 40,339 | +0.0920 | [-0.1022, 0.2695] | 49.03 | -0.9080 | 0.0920 |
| gsi_mom_smooth | 60m | Train | 20,641 | +0.1621 | [-0.0894, 0.4269] | 48.66 | -0.8379 | 0.1621 |
| gsi_mom_smooth | 60m | Validation | 21,062 | +0.1143 | [-0.1543, 0.3659] | 49.01 | -0.8857 | 0.1143 |
| gsi_mom_smooth | 60m | Holdout | 19,734 | +0.0188 | [-0.3125, 0.3369] | 49.40 | -0.9812 | 0.0188 |
| mom30_sign | 30m | Train | 45,933 | +0.0006 | [-0.1121, 0.1210] | 47.65 | -0.9994 | 0.0006 |
| mom30_sign | 30m | Validation | 44,100 | -0.0105 | [-0.1247, 0.1172] | 48.93 | -1.0105 | -0.0105 |
| mom30_sign | 30m | Holdout | 41,267 | +0.0547 | [-0.1079, 0.2147] | 48.78 | -0.9453 | 0.0547 |
| failed_breakout60_short | 30m | Train | 2,688 | -0.3369 | [-0.9348, 0.2921] | 53.12 | -1.3369 | -0.3369 |
| failed_breakout60_short | 30m | Validation | 3,197 | -0.2768 | [-0.7792, 0.2173] | 49.48 | -1.2768 | -0.2768 |
| failed_breakout60_short | 30m | Holdout | 3,107 | +0.6356 | [0.0502, 1.2509] | 51.85 | -0.3644 | 0.6356 |

`out/tables/K_equity_curves.csv` contains the daily cumulative gross/1bp/2bp equity curves for every strategy x horizon. The `q` column in `K_cost_sensitivity.csv` is Study K's local BH adjustment across its own tests; the global ledger q-values for the same strategy rows are in `out/tables/L_candidate_gates.csv` (`train_q_global`, `validation_q_global`, `holdout_q_global`) and `L_multiple_testing_ledger.csv`. Because costs are per-trade and trade counts are very high for the GSI proxy (42,782-87,194 per split), even a small per-trade cost dominates: gross means are near zero and cumulative net curves are steeply negative.

### L. Robustness, multiple testing and replication

- **Global ledger:** 222 tests per split; 666 total. Train: 42 p<0.05 (expected 11.1 false positives at 0.05), 25 q<0.05. Validation: 27 p<0.05, 9 q<0.05. Holdout: 35 p<0.05, 2 q<0.05. Global q<0.05 survivors by split: 25 train, 9 validation, 2 holdout (36 rows; see `out/tables/L_global_fdr_survivors.csv`).
- **Holdout global survivors (2):**
  1. `A variance_ratio_k3` (VR-1 = -0.03415, q≈0) — also survives all splits.
  2. `F session_asia_ic_ret30_fwd30` (+0.03087, p=0.00015, q=0.01665) — train IC -0.0066, validation -0.0063, a holdout-only sign flip; not replicated.
- **Replication screen:** 222 effects are present in all three splits; 51 are sign-consistent; only 2 have p<0.05 with the same sign in all three (`A run_continuation_after_3_down`, `A variance_ratio_k3`). Only `A variance_ratio_k3` passes global q<0.05 in all three splits (and in validation+holdout). This is a statistical property of the 50-tick 5-minute return series (negative serial dependence / mean reversion), not a tradable strategy after costs (no cost-bearing rule reaches positive net at 1 bp; reversal at 30m is -0.0547 bps holdout gross for `rev30_sign`). Its economic magnitude is tiny (VR deviation 2-5%).
- **Tail sensitivity:** the positive GSI 30m holdout mean (+0.0920 bps) is fragile: median -0.1976, 1/99 winsorized mean +0.0449, trimmed mean -0.0119, excluding trading day 2026-01-30 mean +0.0891 (43 trades on that day), top 1% of trades sum to 31,741.8 bps vs total +3,711.4 bps (share 855%; percentages above 100% simply mean the top 1% outweigh the net total). The failed-breakout holdout mean (+0.6356) is more robust within holdout (median +0.4412, winsor +0.6241, trim +0.5948, ex-2026-01-30 +0.6471) but still fails out-of-split consistency and costs.
- **Era robustness (2013-2015 vs 2016-2026):** GSI smooth IC fwd30 +0.0032 (n=13,452) vs +0.0004 (n=112,647); GSI directional exec +0.0637 vs +0.0461 bps; `mom30_sign` exec +0.0246 vs +0.0125 bps; ret_60m IC +0.0354 vs +0.0062. Any early-era signal is weaker in the modern era.
- **Year-by-year stability:** GSI directional exec 30m by year (bps): 2013 +0.166, 2014 +0.142, 2015 -0.050, 2016 +0.365, 2017 -0.168, 2018 -0.136, 2019 +0.022, 2020 -0.059, 2021 -0.021, 2022 +0.177, 2023 +0.011, 2024 -0.015, 2025 -0.045, 2026 +0.566 (partial). `mom30_sign` 30m: 2013 +0.234, 2014 +0.150, 2015 -0.183, 2016 +0.161, 2017 -0.046, 2018 -0.130, 2019 +0.025, 2020 -0.058, 2021 +0.066, 2022 -0.074, 2023 -0.039, 2024 -0.187, 2025 +0.164, 2026 +0.383. The positive 2026 figure is a partial year and coincides with the 2026-01-30 tail event; it is not evidence of a stable edge.
- **Best-in-sample check:** ranking strategies by train gross executable return shows the ranking does not hold out. Rank 1 `breakout60_longshort` 60m: train +0.3290, validation -0.4901, holdout +0.3032 (net 1 bp -1.4901 / -0.6968). Rank 2 `gsi_mom_smooth` 60m: +0.1621 / +0.1143 / +0.0188. Rank 3 `mom60_sign` 60m: +0.0412 / +0.0196 / -0.0142. Rank 4 `gsi_mom_smooth` 30m: +0.0249 / +0.0297 / +0.0920. Rank 5 `gsi_mom_smooth` 15m: +0.0095 / -0.0731 / +0.0800. Picking the train winner would have selected the worst validation performer.

### Candidate gate results (all 13 NO-GO)

Pre-registered gates G1-G6 are defined in Section 3. Passed gates per candidate:

| Strategy | Horizon | Train gross exec bps | Validation gross exec bps | Holdout gross exec bps | Holdout net 1bp | Gates passed | Status |
|---|---:|---:|---:|---:|---:|---|---|
| gsi_mom_smooth | 15m | +0.0095 | -0.0731 | +0.0800 | -0.9200 | 1/6 (G5) | NO-GO |
| gsi_mom_smooth | 30m | +0.0249 | +0.0297 | +0.0920 | -0.9080 | 3/6 (G1, G5, G6) | NO-GO |
| gsi_mom_smooth | 60m | +0.1621 | +0.1143 | +0.0188 | -0.9812 | 2/6 (G1, G6) | NO-GO |
| gsi_mom_smooth_quintile | 30m | -0.0528 | -0.0242 | +0.1440 | -0.8560 | 1/6 (G5) | NO-GO |
| mom30_sign | 30m | +0.0006 | -0.0105 | +0.0547 | -0.9453 | 1/6 (G5) | NO-GO |
| mom60_sign | 60m | +0.0412 | +0.0196 | -0.0142 | -1.0142 | 1/6 (G5) | NO-GO |
| mom30_quintile | 30m | -0.0756 | -0.0372 | +0.2003 | -0.7997 | 1/6 (G5) | NO-GO |
| mom30_highvol_sign | 30m | +0.0095 | -0.0099 | +0.2065 | -0.7935 | 1/6 (G5) | NO-GO |
| rev30_sign | 30m | -0.0006 | +0.0105 | -0.0547 | -1.0547 | 1/6 (G5) | NO-GO |
| breakout30_longshort | 30m | -0.1184 | -0.2654 | +0.2039 | -0.7961 | 1/6 (G5) | NO-GO |
| breakout60_longshort | 30m | -0.1692 | -0.3154 | +0.2175 | -0.7825 | 1/6 (G5) | NO-GO |
| breakout60_longshort | 60m | +0.3290 | -0.4901 | +0.3032 | -0.6968 | 1/6 (G5) | NO-GO |
| failed_breakout60_short | 30m | -0.3369 | -0.2768 | +0.6356 | -0.3644 | 1/6 (G5) | NO-GO |

No candidate passes G2 (CI above zero in validation and holdout), G3 (positive net of 1 bp), or G4 (global FDR q<0.05 in validation and holdout with train-consistent sign). Only `gsi_mom_smooth` 30m passes G1 and G6, and it still fails G2, G3, and G4; its holdout mean is positive only in 2 of 4 calendar years (2023 +0.0109, 2024 -0.0150, 2025 -0.0451, 2026 +0.5664 bps).

---

## 5. What was learned (honest synthesis)

1. **The GSI gold-momentum baseline proxy does not demonstrate directional skill on 5-minute gold bars.** Directional hit rate is below 50% and below the unconditional up-share in every split/horizon; mean signed returns before costs are tiny (<=+0.09 bps/trade in holdout for 30m, +0.08 bps for 15m) and negative in validation at 15m.
2. **No strategy survives realistic round-trip costs.** Break-even cost is <=0.64 bps everywhere; all rows are negative at 1 bp, and even 0.5 bps leaves only one holdout row positive (`failed_breakout60_short`) whose train/validation signs are negative.
3. **The one robust statistical regularity is mean reversion at very short horizons (variance ratio <1 at k=3 / 15 minutes), not momentum.** It is consistent across splits and survives global FDR, but is a microstructure property of the 50-tick 5-minute series with tiny magnitude and no cost-surviving implementation.
4. **Holdout-only positives are not evidence.** `failed_breakout60_short` (30m), intraday gap continuation, Asian-session momentum IC, and GSI quintile spread all show positive holdout values but fail replication or global FDR, and some flip sign in train/validation. They are hypotheses for fresh data, not findings to deploy.
5. **Session, hour, volatility-regime, RSI-extreme and activity effects do not replicate.** Where large means occur (off-hours, 2022/2026), they are sparse, unstable across neighboring splits, or concentrated in tail periods.
6. **The 2026-01-30 tail matters.** It is the worst daily move and the largest close discontinuity; its source treatment remains unresolved between M5 and Tick50/Tick25. Mean returns are skewed by the top 1% of trades, and median/trimmed returns are typically negative.

**Decision:** GSI gold-momentum candidate `GSI-gold-momentum-candidate@0.1.0` is **NOT VALIDATED / NO-GO** for any production or trading use. The frozen `gsi-step0a` prototype remains unchanged; its baseline status remains `PROVISIONAL_RESEARCH_NOT_V1`; no production weights were modified. This is a successful null result: the research rejected the hypothesis rather than promoting an in-sample artifact.

---

## 6. Limitations and threats to validity

- **Data granularity:** 50-tick bars are not ticks; intrabar path, true bid/ask, queue dynamics, and most short-lived effects are unobservable.
- **Placeholder fields:** `TickVolume` and `Spread` are constant placeholders (50 and 0.0); raw 50-tick bar count is a coarse activity proxy and cost scenarios are assumptions.
- **Calendar/session approximation:** coarse DST-aware session buckets and 17:00 ET rollover; no external holiday calendar; 44 missing weekdays inferred from data; DST rules cover 2007-2026 only.
- **Missingness and fragmentation:** 2013-2015 has far more gaps; forward windows need contiguous filled slots, so sample selection is not independent of cadence. 1-minute analysis is not a true 1-minute series.
- **Source discrepancy:** Tick50 vs M5 mismatches at some closing prints, especially 2026-01-30 and 2026-04-10; Tick25 agreement reduces but does not eliminate the concern because Tick25 and Tick50 share cadence family.
- **Multiple testing and correlated tests:** global BH ledger uses reported naive p-values, some from overlapping or serially correlated tests; FDR survivors are screening evidence. Only one effect replicates across all splits.
- **Single holdout look:** the 2026 holdout is consumed; any further model development on this data would be in-sample. No untouched out-of-sample gold data exists in this work package.
- **Gold-only scope:** cannot validate USD-basket, silver-confirmation, order-flow, or full composite GSI behavior; those factors are absent.
- **Execution simplification:** fills at next bar open and horizon close, no slippage, no partial fills, no financing, no latency; costs are round-trip bps scenarios.
- **Tail/skew risk:** mean returns are sensitive to a few large days; medians and trimmed means are often negative.

---

## 7. Recommended next steps (require explicit owner authorization; none started)

1. **Accept the NO-GO and freeze this research line.** Do not modify `gsi-step0a` weights, configs, or status on the basis of these results.
2. **If further research is authorized:** resolve the Tick50/M5/Tick25 closing-print discrepancy with an authoritative independent source, obtain true tick/bid-ask data with a permissible license, and build an execution-cost model from observed spreads/slippage.
3. **Pre-register a new hypothesis and config version** before looking at fresh data; the current holdout must not be reused for tuning.
4. **Validate the full composite separately** with USD-basket and silver data and the frozen `gsi-momentum-baseline` plus composite methodology only after gold-only candidate gates are revisited.
5. **Operational/security:** maintain offline-only posture; no broker connections, credentials, automated trading, or production deployment.

---

## 8. Reproduction and artifact index

All scripts are Python 3.12 standard library only and use the host paths documented in `README.md` and the manifest. From `gold-step0a-research/` (with a Python 3.12 interpreter, e.g. the extracted `pyrun\python.exe` on this host):

```
python scripts/audit_input.py        # raw structural audit -> out/audit_tick50.json
python scripts/build_bars.py         # 5m bars -> out/bars5m.csv, out/bars_meta.json
python scripts/quality_report.py     # quality summary and tables
python scripts/compare_sources.py    # Tick50 vs M5 vs Tick25
python scripts/research_features.py  # causal features/targets -> out/features_5m.pkl
python scripts/gsi_proxy.py          # GSI proxy and 4h return -> out/derived_features.pkl
python scripts/study_ab.py
python scripts/study_cd.py
python scripts/study_ef.py
python scripts/study_gh.py
python scripts/study_ij.py
python scripts/study_k.py
python scripts/study_l.py
python scripts/make_charts.py        # 10 SVG charts -> out/charts/
python -m unittest discover -s tests -v
```

(The exact interpreter path on this host is `C:\Users\Administrator\AppData\Local\Temp\2\opencode\pyrun\python.exe`; heavy studies take several minutes in total. `out/results_k.json` is not produced because Study K writes its results to `K_cost_sensitivity.csv` and `K_equity_curves.csv`, which Study L reads.)

Key artifacts:

| Path | Contents |
|---|---|
| `out/results_ab.json`, `results_cd.json`, `results_ef.json`, `results_gh.json`, `results_ij.json`, `results_l.json` | Machine-readable study summaries |
| `out/tables/` | 43 tidy CSVs backing every table and chart (35 study tables + 8 quality tables) |
| `out/charts/` | 10 SVGs: price history, gaps by year, return distribution, autocorrelation, IC summary, cost sensitivity, equity curves, GSI proxy, session profile, year stability |
| `out/gsi_proxy_meta.json`, `feature_dictionary.json`, `quality_summary.json`, `source_comparison.json`, `audit_tick50.json`, `bars_meta.json` | Machine-readable metadata |
| `specifications/GSI-gold-momentum-candidate.md` | Research-only candidate specification (v0.1, NOT VALIDATED / NO-GO) |
| `reports/2026-12-25-gold-historical-data-audit.md` | Data audit report |
| `data-sources/historical-recorder-data-dictionary.md` | Data dictionary (raw, derived, features, targets, splits) |
| `data-sources/historical-input-manifest.json` | Hashes, sizes and artifact manifest |
| `ROADMAP.md` | Updated research roadmap and exit gates |
| `tests/` | Stdlib unit tests |
| `out/charts/*.svg` | Rendered charts |

No remote Git repository is configured for this workspace, and the system Git executable is not on PATH; commit/push could not be performed. See `ROADMAP.md` and the final delivery summary for the exact blocker; no remote was invented.
