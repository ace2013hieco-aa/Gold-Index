# XAUUSD Historical Data — Quality Audit, First-Pass Analysis, and GSI Baseline Replay

**Date:** 2026-12-25 (legacy output; not recomputed)
**Input:** `C:\XAUUSD_Tick25_All.csv` (absent from the current workspace; prior reported size 121,716,315 bytes, not verified here; not copied or redistributed)
**Work folder:** `gold-history-analysis/`
**Status:** Research analysis only, **LEGACY / UNVALIDATED under corrected timing semantics**. Nothing in the frozen `gsi-step0a` prototype, configs, exports, or tests was changed.

> **LEGACY / UNVALIDATED NOTICE (added 2026-12-26).** The results in this report were produced before the MAJOR 7 correction to effective observation timing and before the MAJOR 8/9 statistical/provenance corrections. The original CSV is absent from the workspace, so outputs under `out/` were **not recomputed** and no numbers were fabricated or overwritten. Treat all results below as exploratory legacy artefacts pending recomputation from the original source. The corrected scripts (`gsi_replay.py`, `gsi_evidence.py`, `common.py`, `build_dataset.py`) are validated only by synthetic regression tests, not against this historical dataset. Wilson intervals appearing in the old outputs are legacy descriptive bands only and are not emitted by the corrected evidence generator; the misleading `ci95` column headers in `out/tables/gsi_evidence.csv` were relabelled `legacy_descriptive_wilson_band_*` without changing values. See `out/LEGACY_UNVALIDATED.md` and `reports/2026-12-26-step0a-audit-corrections.md`.

---

## 1. Bottom line

1. **The file is usable and internally clean, with two important caveats.** It has 1,829,776 rows covering 2025-06-15 23:59 UTC (19:59 ET) to 2026-04-15 02:53 UTC (2026-04-14 22:53 ET) with zero parse, duplicate-timestamp, monotonic-order, or OHLC-consistency errors. However, **`TickVolume` is always 25 and `Spread` is always 0.0**, so neither field can support volume, liquidity, or spread analysis. The symbol/source is inferred from the filename, not verified inside the file.
2. **The sample is a strong uptrend with violent corrections.** From the first completed daily close (3,387.06 on 2025-06-16) to the last completed one (4,840.27 on 2026-04-14), gold rose **42.9%**. Annualised daily-close volatility was **27.9%**, maximum drawdown was **−19.25%** (peak 2026-01-28 → trough 2026-03-26), and the worst day was **−11.45%** on 2026-01-30, a move that persisted into the Sunday reopen rather than reverting as a bad print.
3. **Intraday volatility is concentrated in the 08:00–11:00 ET window.** Mean hourly realised volatility peaks at 09:00–10:59 ET (43.6–43.9 bps); the quietest hours are 23:00–00:59 ET (20.2–21.9 bps). The London/NY overlap session has the highest 30-second and 60-minute return dispersion; the 18:00–19:00 ET reopen hour is also unusually volatile.
4. **Running the current GSI gold-momentum baseline (0.1.0 rules) on this history exposes a session-boundary blackout.** On 582,564 quoted 30-second cycles, the current same-session baseline scored **95.69%** of cycles. After **every one of 214 daily/weekend/holiday reopens**, the first score arrived **min 60.0 / mean 60.1 / median 60.0 / max 80.0 minutes after the first post-reopen grid slot (100% ≥ 55 min, 0% ≤ 2 min)**. The `off_hours` bucket received **0 scores out of 23,872 cycles**. In practice, on a typical full session the last scored bucket is labelled **16:58:30 ET** and the next is **19:01:00 ET** (Asia) — a 122.5-minute gap — and the same ≥60-minute warm-up follows every weekend/holiday reopen, because the 15–60-minute subfeature needs a quote about 60 minutes earlier while the market has been closed for ~62 minutes.
5. **Switching to a continuous rolling baseline barely helps.** A research-only continuous baseline (30 prior samples pooled across all sessions) scored **95.71%** of cycles — only **90 more cycles** over ten months (+0.016 percentage points), all from the first-ever London/overlap/New York warm-ups; every other cycle has the same scored/unscored status. It does **not** remove the daily reopen blackout. If session-boundary stops are the problem, the baseline key is not the main cause; the 60-minute feature window versus the daily quote break is.
6. **The GSI momentum signal shows no reliable short-horizon directional edge in this sample.** Same-session hit rates were **49.43% / 49.96% / 49.65%** at 15 / 30 / 60 minutes, versus drift-adjusted no-skill baselines of 49.89% / 49.90% / 49.90% (edges **−0.47 / +0.05 / −0.25 pp**). Greedy non-overlapping samples gave 49.75% / 49.95% / 49.70%. Score-to-forward-return correlation was **0.0045–0.0103**. The continuous baseline gives the same picture (49.51% / 50.05% / 49.80%).
7. **One exploratory calibration finding:** the lowest score bucket (0–40) was followed by a higher price 57.06% of the time at 60 minutes (bearish-call hit rate 42.90%, mean return +0.65 bps). That is a short-term reversal after very weak momentum, not momentum continuation. It is a small bucket (5.3% of resolved 60-minute outcomes), overlaps heavily, and sits inside a strong bull market — treat as a hypothesis, not a trading rule.
8. **Limits:** this file contains XAUUSD only. It cannot test the synthetic USD-basket (25%) or silver-confirmation (15%) factors, and therefore cannot validate the live 0.1.0 composite. The period also ends eight months before the Step 0A live export window.

---

## 2. Dataset audit

### 2.1 File and integrity checks

| Check | Result |
|---|---|
| Rows / columns | 1,829,776 rows; 7 columns (`OpenTimeUtc, Open, High, Low, Close, TickVolume, Spread`) |
| Time range (UTC) | 2025-06-15 23:59:43.576 → 2026-04-15 02:53:15.107 (303.1 days; ends 2026-04-14 22:53 ET) |
| Parse failures / bad rows | 0 |
| OHLC violations | 0 |
| Non-positive prices | 0 |
| Duplicate timestamps | 0 |
| Non-monotonic timestamps | 0 |
| Raw tick interval | median 8.15 s; p95 18.21 s; p99 28.21 s; max 262,928 s |
| Price range (raw high/low) | 3,246.35 – 5,597.91 |
| `TickVolume` | **single value `25` on every row** |
| `Spread` | **single value `0.0` on every row** |

**Interpretation.** Price/time fields are clean enough for research after resampling, but volume and spread are placeholders and must not be used. The dataset follows a New York gold calendar: the daily maintenance gap starts at **16:58 ET** in all 164 cases and ends at **18:01 ET** in 162 (two end at 18:02–18:03 ET); it typically spans 20:58–22:01 UTC in EDT and 21:58–23:01 UTC in EST. Coverage starts late on Sunday 2025-06-15 at **19:59:43 ET** (not the 18:01 ET reopen) and runs to **2026-04-14 22:53:15 ET** (= 2026-04-15 02:53 UTC). The 17:00-ET trading-day bucket labelled 2026-04-15 contains only that final partial session and is excluded from daily statistics. The first labelled day (2025-06-16) starts at 19:59 ET rather than 18:01 ET but is **not** flagged partial: it still has 2,498 bars against a 1,648-bar (60%-of-median) threshold.

### 2.2 Resampling and gaps

Raw ticks were streamed once into a 30-second UTC close grid: slot `t` covers `[t, t + 30 s)` and stores the last raw close inside the slot, or is blank if there was no bar. Gaps inside active segments are rare:

| Measure | Value |
|---|---|
| 30-second grid slots | 872,988 |
| Filled slots / cycles | 582,564 |
| Active segments (split at gaps > 120 s) | 224 |
| Fill ratio inside active segments | **99.28%** |
| Median active segment length | 2,756 slots (22 h 58 min) |
| Full raw gaps > 120 s | 224 |

| Gap category | Count | What it is |
|---|---:|---|
| 121–300 s | 5 | Brief intraday quote outages |
| 301–1,800 s | 5 | Longer non-maintenance outages (up to ~22.5 min) on 2025-08-20, 2025-09-03, 2025-11-28, 2025-12-07, 2026-03-24 |
| 0.5–2 h | 164 | Daily maintenance break: starts 16:58 ET in all 164 cases; 162 end at 18:01 ET, two at 18:02–18:03 ET (median 3,732.9 s) |
| 2–24 h | 5 | Early-close US holidays: last trade ~14:29 ET, reopen ~18:01 ET |
| > 24 h | 45 | Weekends, holiday closures and holiday-weekend combinations; median 49.1 h (range 27.1–73.0 h) |

Open gaps after these closures are mostly small but have a fat tail: weekday-session reopen gap mean absolute **3.1 bps** (median 1.9 bps, max 29.9 bps), while weekend / ≥2-day gaps average **9.2 bps** (median 4.4 bps, max 42.2 bps).

### 2.3 Data flags and anomalies

- **2026-01-30 flash move is not a bad tick.** At 21:54:58 UTC (16:54:58 ET, final minutes before the Friday close) the raw bar dropped from 4,883.24 to 4,782.95 in 7.6 seconds (−2.05%), then the market closed. The Sunday reopen was 4,785.93 (+0.06% versus the crash close), so the repricing persisted. The daily close-to-close loss was **−11.45%** (session open 5,399.05, high 5,450.32, low 4,697.43, close 4,782.95; high-low range 15.74%). Treat it as a real tail event: winsorise only under an explicit policy and never silently delete it.
- **Other large last-second moves cluster right before the daily close.** **11 of the 20 largest ≤120-second close-to-close steps** occurred between **16:49 and 16:58 ET**, inside the final 11 minutes before the 17:00 ET close, including the top three (2026-01-30, 2026-04-10 and 2026-02-27, all near 16:54:55 ET). Whatever the cause, execution and risk controls around the close need to allow for gap risk.
- **Close-only resampling loses bid/ask and true high/low.** We kept raw high/low only for the raw audit; daily and intraday statistics use 30-second closes. Spread and true path range are unavailable because `Spread` is constant zero.
- **No source/licence metadata in the file.** Confirm the provider, symbol definition (spot XAU/USD vs futures vs CFD), timezone intent, and redistribution rights before publishing derived outputs.

---

## 3. Market behaviour

### 3.1 Price path and daily statistics

| Metric | Value |
|---|---:|
| Trading-day buckets / completed days / daily returns | 215 / 214 / 213 |
| First → last completed daily close | 3,387.06 (2025-06-16) → 4,840.27 (2026-04-14), **+42.9%** |
| Highest / lowest completed daily close | 5,425.74 (2026-01-28) / 3,275.49 (2025-07-30) |
| Mean / median daily return | +0.184% / +0.316% |
| Daily return std / annualised (252 days) | 1.761% / **27.9%** |
| Daily return skew | **−1.50** |
| Worst / best day | **−11.45%** (2026-01-30) / **+6.01%** (2026-02-03) |
| Up / down days | 127 / 86 |
| Maximum drawdown (daily close) | **−19.25%** (2026-01-28 → 2026-03-26) |
| Daily 1st / 99th percentile | −4.56% / +4.59% |

*The 215th bucket (2026-04-15) is partial and excluded from stats. The 214 completed days yield 213 close-to-close returns because the first completed day has no prior close. The first day (2025-06-16) starts at 19:59 ET rather than 18:01 ET but is not flagged partial (2,498 bars).*

![Daily close and drawdown](out/charts/price_drawdown.svg)

### 3.2 Monthly returns

| Month | Return | Range (low–high) | Note |
|---|---:|---:|---|
| 2025-06 | — | 3,246.66–3,450.69 | Partial month (data starts Jun 15) |
| 2025-07 | −0.42% | 3,268.07–3,438.65 | |
| 2025-08 | +4.73% | 3,281.80–3,453.75 | |
| 2025-09 | +12.01% | 3,437.44–3,871.53 | |
| 2025-10 | +3.27% | 3,821.02–4,380.94 | |
| 2025-11 | +6.15% | 3,929.33–4,244.34 | |
| 2025-12 | +2.35% | 4,166.50–4,549.46 | |
| 2026-01 | +10.47% | 4,311.07–5,593.88 | Includes Jan 30 crash at month-end |
| 2026-02 | +11.95% | 4,405.96–5,354.50 | |
| 2026-03 | −12.57% | 4,103.61–5,418.99 | Largest monthly decline; 32.1% range |
| 2026-04 | +3.39% | 4,555.10–4,851.98 | Partial month through Apr 14 |

![Monthly returns](out/charts/monthly_returns.svg)

### 3.3 Return horizon distribution (30-second-grid returns, bps)

| Horizon | n | Mean | Std | Skew | 1st pct | 99th pct | Min / max |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 min | 574,919 | +0.011 | 4.75 | −0.90 | −13.6 | +13.1 | −244 / +142 |
| 5 min | 559,349 | +0.048 | 10.61 | −0.99 | −31.2 | +28.5 | −423 / +297 |
| 15 min | 538,727 | +0.159 | 18.34 | −0.84 | −54.2 | +48.8 | −548 / +459 |
| 30 min | 519,035 | +0.290 | 26.22 | −1.19 | −79.3 | +70.5 | −689 / +475 |
| 60 min | 490,813 | +0.509 | 37.50 | −1.55 | −119.9 | +97.3 | −755 / +471 |

Adjacent 30-second returns have a small negative lag-1 autocorrelation (−0.0185), and 30-second returns are nearly symmetric (std 3.41 bps, mean absolute 1.97 bps, 50.66% up). At longer horizons, negative skew grows sharply: crash days dominate the left tail.

### 3.4 Intraday and session profile (New York local time)

| ET session (GSI bucket) | Share of 30 s returns | 30 s std (bps) | 60 m std (bps) | Comment |
|---|---:|---:|---:|---|
| Asia 19:00–03:00 | 35.1% | 3.13 | 36.9 | Quietest late evening, picks up after 01:00 ET |
| London 03:00–08:00 | 22.1% | 2.97 | 32.6 | Lowest 30 s dispersion |
| Overlap 08:00–12:00 | 17.7% | **4.36** | **45.9** | Highest 30 s and 60 m dispersion |
| New York 12:00–17:00 | 21.1% | 3.22 | 32.7 | Morning US hours dominate |
| Off-hours 17:00–19:00 | 3.9% | 4.08 | 42.1 | **Only 18:01–19:00 ET has quotes; this is the reopen hour** |

Mean hourly realised volatility peaks at **09:00–10:59 ET (43.6–43.9 bps)** and falls to **20.2–21.9 bps at 23:00–00:59 ET**; the 18:00 ET reopen hour averages 32.5 bps. Hourly stats use ET local hours so DST does not smear the profile.

![Hourly realised volatility](out/charts/hourly_vol_et.svg)

### 3.5 Is there short-horizon momentum?

| Signal | Sample | n | Corr(trailing, forward) | Same-sign hit rate |
|---|---|---:|---:|---:|
| 15 m → 15 m | all overlapping | 519,035 | −0.002 | 48.9% |
| 15 m → 15 m | greedy non-overlapping | 17,556 | −0.003 | 48.7% |
| 15 m → 60 m | all overlapping | 479,211 | −0.013 | 49.5% |
| 60 m → 15 m | all overlapping | 479,211 | −0.015 | 48.9% |
| 60 m → 60 m | all overlapping | 447,828 | **−0.040** | **48.4%** |
| 60 m → 60 m | greedy non-overlapping | 3,871 | **−0.026** | **48.9%** |

Simple price momentum is, if anything, slightly **negative** at 60 minutes in this sample: down moves are followed by slightly higher average forward returns (+0.75 bps after a down 60 m vs +0.18 bps after an up 60 m). This is consistent with dip-buying inside a strong bull trend and with the GSI bucket result in §5.3.

---

## 4. GSI baseline replay: method and coverage

### 4.1 What was replayed

A research replica of `configs/gsi-momentum-baseline@0.1.0.json` was run over the 582,564 quoted 30-second cycles:

- Subfeatures: **0–5 m return (weight 0.40)**, **5–15 m (0.35)**, **15–60 m (0.25)**; weights fixed, no renormalisation.
- Anchors and gates: the latest filled grid slot at or before each cutoff, maximum lag **3 grid slots (90 s)**; no segment break (>120 s quote gap) inside the feature window; sanity limits 3% / 4% / 6%; otherwise the **whole model is suppressed**.
- Baseline: **30 strictly prior valid raw samples within 60 days**, per subfeature; median/MAD normalisation `(x − median) / max(1.4826·MAD, floor)`; z clipped at ±3; feature score clipped to ±1.
- Score: `GSI = 50 + 50 × (0.40·f₁ + 0.35·f₂ + 0.25·f₃)`; **5-minute half-life irregular EMA**, reset when the gap from the previous scored cycle exceeds 15 minutes.
- Outcomes: simple close-to-close forward return at **+15 / +30 / +60 min**, resolved at the first filled grid slot at or after the target slot within 3 slots (≤90 s on the grid; unresolved otherwise).
- Session buckets and US-Eastern DST logic are copied from `gsi-step0a/gsi/timeutil.py` (Asia 19–03, London 03–08, overlap 08–12, New York 12–17, off-hours 17–19, weekend closed ET). The corrected replay assigns each slot to session/trading-day using its effective observation time (bucket start + 30 s), not its bucket-start label.

Two baseline-key variants were compared:

| Mode | Baseline samples |
|---|---|
| `same_session` | 30 prior valid raw samples from the **same coarse session bucket** (current 0.1.0 rule) |
| `continuous` | 30 prior valid raw samples **pooled across all sessions** (research sensitivity) |

**This is not an official engine backtest.** The live engine consumes multi-endpoint snapshots with source-age/skew checks; here we only have one XAUUSD series resampled to 30-second last closes. Grid timestamps label **bucket starts**, not trade times: the close stored at label `t` is the last raw bar in `[t, t + 30 s)`, so the information is only complete at `t + 30 s`. The corrected replica preserves bucket-start labels for tracing and treats `t + 30 s` as the effective availability time for causal state, session/trading-day classification, EMA timing, baseline cutoffs and forward-outcome timing; anchor lags (90 s tolerance) are checked on the 30-second grid, an approximation of the live engine's exact snapshot-age checks. Within this timing convention the replay is causal (no future bucket is used), deterministic and reproducible from `gold-history-analysis/scripts/` once the original CSV is available; intra-bucket path and sub-30-second timing are not modelled. There are no silver, FX or synthetic-USD endpoints, so only the gold-momentum baseline can be examined. **The checked-in outputs under `out/` predate this correction and remain legacy/unvalidated.**

### 4.2 Coverage and suppression

| Mode | Cycles | Scored | Suppressed | Scored % | Suppressed quote time |
|---|---:|---:|---:|---:|---:|
| `same_session` | 582,564 | 557,480 | 25,084 | **95.69%** | 209.0 h |
| `continuous` | 582,564 | 557,570 | 24,994 | **95.71%** | 208.3 h |

*Suppressed quote time is suppressed cycles × 30 s, not wall-clock span; market closures are not quoted cycles.*

Suppression reasons (primary, first missing subfeature):

| Reason | same_session | Share of suppressed | continuous | Share of suppressed |
|---|---:|---:|---:|---:|
| `anchor_too_old` | 24,441 | **97.4%** | 24,487 | **98.0%** |
| `gap_exceeded` | 330 | 1.3% | 330 | 1.3% |
| `insufficient_baseline` | 216 | 0.9% | 80 | 0.3% |
| `anchor_unavailable` | 70 | 0.3% | 70 | 0.3% |
| `sanity_threshold_exceeded` | 27 | 0.1% | 27 | 0.1% |

`anchor_too_old` means the feature cutoff falls inside the daily/weekend quote gap: after an 18:01 ET reopen, the 60-minute anchor cutoff (t − 60 m) cannot find a quote within 90 seconds until the 19:01 ET bucket. `gap_exceeded` is rare because the daily gap is usually caught earlier by the 90-second anchor-lag rule.

### 4.3 Session coverage and the daily blackout

| Session bucket | Quoted cycles | `same_session` scored | `continuous` scored | First-ever score delay |
|---|---:|---:|---:|---:|
| Asia | 204,270 | 203,643 (99.69%) | 203,643 (99.69%) | 75 min (both, startup warm-up) |
| London | 128,185 | 127,924 (99.80%) | 127,954 (99.82%) | 15 min vs 0 min |
| Overlap | 102,629 | 102,392 (99.77%) | 102,422 (99.80%) | 15 min vs 0 min |
| New York | 123,608 | 123,521 (99.93%) | 123,551 (99.95%) | 15 min vs 0 min |
| **Off-hours** | **23,872** | **0 (0.00%)** | **0 (0.00%)** | none |

- **Reopens:** 214 raw gaps >30 minutes; all reopen in `off_hours`. Delay from the first post-reopen filled grid slot to the first score: **min/median/p90 = 60.0 min, mean 60.1 min, max 80.0 min; 100% ≥ 55 min, 0% ≤ 2 min** — identical for both modes.
- **Daily blackout:** on a typical full session the last scored bucket before the break is labelled **16:58:30 ET** (163 of 214 reopens; 39 end at 16:54:30 and the rest close earlier on holiday half-days or late-session gaps) and the next is **19:01:00 ET** (Asia) — a 122.5-minute no-score gap between bucket labels. The `off_hours` bucket (18:01–19:00 ET) is never scored. Early-close holidays have the same ≥60-minute warm-up after their earlier close; weekends and holiday closures have no quotes or cycles at all.
- **Intraday session switches:** excluding the off-hours→Asia handover, both modes are immediate on 99.1–100% of switches (lowest 99.07%, `same_session` overlap→New York). `same_session` adds a one-time 15-minute warm-up at the first-ever London, overlap, and New York sessions (3 × 30 cycles = 90 cycles). The continuous baseline scores those 90 cycles and no others; all other cycles have the same scored/unscored status.
- **Off-hours → Asia at 19:00 ET:** 0% immediate in both modes, median delay 60 s, p90 60 s; 7 dates >60 s (up to 1,260 s) when extra quote gaps or unfilled 30-second slots delayed the anchor around 18:01–19:01 (e.g. 2025-12-07).
- **Rare extra delays:** one overlap→New York switch was delayed 1,710 s (28.5 min) on 2025-08-20 because of a quote outage from 11:06 to 11:28 ET; remaining >60 s intraday delays are the one-time first-session warm-ups on 2025-06-16. These are data-gap or warm-up effects, not baseline-class effects.
- **Largest no-score spans** between scored-cycle labels: 4,442.5 min (2026-04-02 16:58:30 ET → 2026-04-05 19:01 ET, Good Friday closure + weekend), 3,241.5 min (Jul 4 weekend 2025), 3,136.5 min (Thanksgiving 2025). These include market-closed time. The recurring non-closure excess is the ~60-minute post-reopen wait.

![GSI blackout by ET half-hour](out/charts/gsi_blackout_clock.svg)

**Implication.** If the goal is “do not stop at session boundaries,” changing `same_session_class` to a rolling cross-session baseline would add only 90 scored cycles (+0.016%) in ten months and would **not** remove the 17:00–19:01 ET blackout. The driver is the 60-minute feature lookback against a market that is closed for ~62 minutes; after reopen, all three subfeatures are unavailable until 60 minutes of post-reopen history exist. Fixing that requires a deliberate policy change (session/closure handling, feature window semantics, or display semantics) and a versioned config/methodology update — not a silent baseline tweak.

---

## 5. GSI baseline evidence (exploratory)

### 5.1 Headline hit rates

Directional call: smoothed GSI > 50 predicts a positive forward return; < 50 predicts a negative return. No evaluated snapshot had a smoothed score of exactly 50. The Wilson 95% intervals in the legacy outputs are **too narrow** for overlapping serially dependent snapshots and are not valid inferential confidence intervals; treat them only as legacy descriptive ranges. Corrected `gsi_evidence.py` removes those columns and writes exploratory block-bootstrap sensitivity intervals (multiple block lengths, explicit resampling unit/seed/reps, gaps not bridged) that are not significance or predictive-skill claims; see `gsi_hit_bootstrap_sensitivity.csv` when regenerated from source. “No-skill” is the hit rate expected from randomly assigning the same mix of bull/bear calls given the sample's actual up- and down-move shares (zero-return outcomes count as misses).

| Mode | Horizon | Resolved | Hit rate | Legacy descriptive Wilson band (not inferential) | Forward up-share | No-skill | Edge vs no-skill | Non-overlap n / hit rate / edge |
|---|---:|---:|---:|---|---:|---:|---:|---|
| same_session | 15 m | 551,155 | 49.43% | 49.29–49.56% | 51.53% | 49.89% | **−0.47 pp** | 18,508 / 49.75% / −0.16 pp |
| same_session | 30 m | 544,986 | 49.96% | 49.82–50.09% | 51.78% | 49.90% | +0.05 pp | 9,153 / 49.95% / +0.09 pp |
| same_session | 60 m | 532,539 | 49.65% | 49.51–49.78% | 52.39% | 49.90% | **−0.25 pp** | 4,473 / 49.70% / −0.14 pp |
| continuous | 15 m | 551,245 | 49.51% | 49.38–49.64% | 51.52% | 49.89% | −0.38 pp | 18,510 / 49.90% / −0.01 pp |
| continuous | 30 m | 545,076 | 50.05% | 49.91–50.18% | 51.77% | 49.90% | +0.14 pp | 9,153 / 50.12% / +0.25 pp |
| continuous | 60 m | 532,629 | 49.80% | 49.67–49.94% | 52.38% | 49.90% | −0.09 pp | 4,473 / 50.12% / +0.29 pp |

*Non-overlapping samples are greedy: take a scored cycle, then skip ahead to the first scored cycle at or after its resolved outcome slot; adjacent intervals share only the boundary price. They are still in-sample.*

**Other evidence:**

| Mode | Horizon | Corr(smoothed GSI, forward return) | Mean forward return (all) | Mean after GSI>50 | Mean after GSI<50 | Bull−bear spread |
|---|---:|---:|---:|---:|---:|---:|
| same_session | 15 m | 0.0045 | +0.089 bps | +0.216 bps | −0.031 bps | +0.246 bps |
| same_session | 30 m | 0.0045 | +0.163 bps | +0.413 bps | −0.071 bps | +0.484 bps |
| same_session | 60 m | 0.0083 | +0.346 bps | +0.744 bps | −0.027 bps | +0.771 bps |
| continuous | 15 m | 0.0051 | +0.088 bps | +0.249 bps | −0.063 bps | +0.312 bps |
| continuous | 30 m | 0.0072 | +0.162 bps | +0.491 bps | −0.145 bps | +0.636 bps |
| continuous | 60 m | 0.0103 | +0.345 bps | +0.823 bps | −0.103 bps | +0.926 bps |

Day-level hit rates confirm the null: for same_session 60 m, the equal-weighted mean across the 215 day buckets was 49.61% (median 50.12%), with 51.6% of days above 50%; for 15 m the day mean was 49.43%. The conditional-mean spread between bull and bear buckets is below one basis point at every horizon, with no stable hit-rate advantage after accounting for the upward drift.

![GSI hit rates vs no-skill](out/charts/gsi_hit_rates.svg)

### 5.2 What the score distribution looks like

Smoothed GSI (`same_session`): mean 49.73, std 6.03, 1st/99th percentile 34.97 / 64.18, min 7.85, max 98.43; 48.37% > 50 and 51.63% < 50. Raw GSI: std 9.92. Continuous baseline smoothed: mean 49.72, std 5.90, 1st/99th 35.36 / 63.73. The score is slightly bearish-skewed in share but balanced in mean, as expected from causal robust normalisation around a rolling median.

### 5.3 Hit rate by 60-minute score bucket (`same_session`)

*Share is of the 532,539 resolved 60-minute outcomes.*

| Smoothed GSI bucket | n | Share | Model call | 60 m hit rate | Mean 60 m return |
|---|---:|---:|---|---:|---:|
| 0–40 | 28,182 | 5.3% | bearish | **42.90%** | +0.647 bps |
| 40–45 | 80,520 | 15.1% | bearish | 47.37% | −0.377 bps |
| 45–50 | 165,701 | 31.1% | bearish | 48.04% | +0.028 bps |
| 50–55 | 162,201 | 30.5% | bullish | 51.67% | +0.579 bps |
| 55–60 | 73,131 | 13.7% | bullish | 53.01% | +1.234 bps |
| 60–100 | 22,804 | 4.3% | bullish | 52.57% | +0.337 bps |

Read carefully: for buckets below 50, “hit rate” means the forward return was *negative*; for buckets above 50 it means *positive*. Thus the 0–40 bucket's 42.90% means gold rose 57.06% of the time and was unchanged 0.04% of the time after extreme bearish GSI readings (57.1% non-negative). High-score buckets were near the 52.4% unconditional up-share. The pattern is consistent with short-horizon reversal after sharp selloffs rather than momentum continuation; it is not a monotonic “higher score → higher hit rate” calibration.

![60-minute hit rate by score bucket](out/charts/gsi_bucket_hit.svg)

### 5.4 By session (60-minute horizon, `same_session`)

| Session | Resolved | Hit rate | Mean return |
|---|---:|---:|---:|
| Asia | 203,514 | 50.00% | +0.872 bps |
| London | 127,904 | 48.98% | −0.137 bps |
| Overlap | 102,331 | 49.42% | −0.191 bps |
| New York | 98,790 | 50.04% | +0.446 bps |
| Off-hours | 0 | — | — |

No session shows a materially positive hit-rate edge. The Asian-session mean is positive (+0.87 bps) while its directional hit rate is 50.0%, consistent with drift rather than directional skill; London and overlap have slightly negative hit rates and means.

---

## 6. Findings and implications for the GSI work

### What this dataset adds

- **A much longer, denser gold history than the Step 0A live window.** It allows testing of the gold-momentum baseline mechanics across 10 months, 214 completed trading days (plus a final partial day), 582k 30-second cycles, and multiple volatility regimes (including a −11.4% day).
- **A direct diagnostic of the session-boundary complaint.** The replay isolates why scores stop: after every daily/weekend/holiday reopen, the 60-minute feature window cannot be satisfied for 60 minutes; the off-hours bucket is 100% unscored. Same-session versus continuous baseline changes only 90 cycles over ten months.
- **A calibration check.** The gold-momentum baseline was effectively a coin flip at 15/30/60 minutes in this sample once drift is accounted for, with a hint of contrarian behaviour at extreme bearish scores. That is exactly the kind of null result an exploratory Step 0A prototype should surface rather than hide.

### What it does not establish

- It cannot validate or invalidate the **live composite** (gold 60% + synthetic USD 25% + silver 15%): silver and FX history were not supplied. A composite validation needs timestamp-aligned XAG/USD and FX (or an official DXY-like series, clearly labelled) plus the same cleanup.
- It does not reproduce the live feed's operational polling/endpoint gaps, so it does not measure that separate problem. It does show that even with 99.3% coverage inside active quote segments, the current methodology has a deterministic daily blackout.
- It is in-sample and regime-specific (a strong bull trend with two sharp crashes). Overlapping snapshots inflate apparent sample sizes; non-overlapping results are the more honest guide. No transaction costs, spreads, slippage or execution constraints are modelled (and the supplied spread field is unusable).
- The GSI replay is a research replica, not the official engine; results should not be pasted into the frozen Step 0A evidence register as a live result. They belong in a separate research annex like this folder.

### Suggested next steps (no code/config changes made here)

1. **Decide what “no stop at session ends” should mean.** The measured blackout is caused by the daily 16:58–18:01 ET closure plus the 15–60-minute feature requirement. Options include: (a) label the 16:58–19:01 ET no-score window explicitly as market closure plus warm-up rather than a data/pipeline fault; (b) version a methodology change for post-closure warm-up/session handling; or (c) accept the blackout. Changing only the baseline key is not sufficient.
2. **If you want to test the composite**, supply timestamp-aligned silver and FX history (or at least EUR/USD, GBP/USD, USD/JPY, USD/CAD, USD/CHF, USD/SEK) and, if possible, a data source with real volume/spread. Then rerun this pipeline with the three-factor config and compare composite versus gold-only baseline out of sample.
3. **Treat the GSI momentum output as descriptive sentiment, not a directional signal** until a stable, drift-adjusted edge survives non-overlapping tests and a held-out period. Investigate whether low-score extremes should be documented as contrarian/oversold conditions rather than “bearish”.
4. **Confirm provenance and field semantics.** Verify what `TickVolume=25`, `Spread=0` and the exact instrument are, and whether the data may be redistributed. Add a second independent price series to cross-check the 2026-01-30 flash event and the close-period jumps.
5. **Keep this analysis out of the frozen deliverable.** If adopted, create a new dated report/annex and regenerate the portable zip; do not silently edit `gsi-step0a` outputs.

---

## 7. Files and reproduction

All outputs are under `gold-history-analysis/`:

| Path | Contents |
|---|---|
| `README.md` | Folder overview and quick-start |
| `scripts/common.py` | Shared grid loading, session/ET helpers and statistics |
| `scripts/quick_scan.py`, `out/quick_scan.log` | One-pass raw integrity/cadence scan |
| `scripts/build_dataset.py`, `out/grid30_close.csv`, `out/gaps_over_120s.csv`, `out/dataset_meta.json` | 30-second grid and gap extraction |
| `scripts/anomaly_check.py`, `out/anomaly_check.json` | Extreme-move context scan |
| `scripts/analyze_market.py`, `out/summary_market.json`, `out/tables/` | Descriptive market, session, daily, monthly, momentum tables |
| `scripts/gsi_replay.py`, `out/gsi_replay.pkl` | Research replica of the GSI gold-momentum baseline, both baseline modes |
| `scripts/gsi_evidence.py`, `out/summary_gsi.json`, `out/tables/gsi_*.csv` | Coverage, suppression, boundary, hit-rate, bucket and session evidence (checked-in outputs are legacy/unvalidated) |
| `scripts/make_charts.py`, `out/charts/*.svg` | Charts embedded in this report |
| `out/all_gaps.csv`, `out/gsi_reopen_delays_*.csv`, `out/gsi_transition_delays_gt60s_*.csv` | Gap and delay detail |

All scripts are Python-standard-library only. Reproduce from `C:\Users\Administrator\Documents\Default Project`:

```powershell
$py = 'C:\Users\Administrator\AppData\Local\Temp\2\opencode\tools\python\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
& $py gold-history-analysis\scripts\quick_scan.py > gold-history-analysis\out\quick_scan.log
& $py gold-history-analysis\scripts\build_dataset.py
& $py gold-history-analysis\scripts\anomaly_check.py
& $py gold-history-analysis\scripts\analyze_market.py
& $py gold-history-analysis\scripts\gsi_replay.py
& $py gold-history-analysis\scripts\gsi_evidence.py
& $py gold-history-analysis\scripts\make_charts.py
```

The raw CSV was reported in a prior environment at `C:\XAUUSD_Tick25_All.csv`; it is **not present in the current workspace**, so these outputs remain legacy/unvalidated and were not recomputed.
