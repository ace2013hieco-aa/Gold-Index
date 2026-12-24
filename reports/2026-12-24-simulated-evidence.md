# GSI Step 0A — Exploratory Evidence Summary

- Generated (UTC): `2026-12-24T07:08:12.368586Z`
- Data mode: **SIMULATED** — SIMULATED / not real market evidence
- Status: **Exploratory only; no predictive claim; not GSI v1.0**
- Score: `smoothed_gsi`; forward return: simple gold return; horizons: 15m, 30m, 60m
- Outcome tolerance: 90s after target; gaps stay unresolved

## Warnings

- SIMULATED DATA — synthetic cycles generated for software demonstration. These statistics are not evidence about real gold markets.
- Exploratory only: 30-second observations overlap across horizons and are serially dependent, not independent trials.
- Forward outcomes are simple gold returns resolved only from stored future ticks at or after the target time, within a 90-second tolerance; gaps remain unresolved.
- This is a short, single-session Step 0A sample. N is small, no significance tests are claimed, and nothing here validates predictive skill.
- Daily Treasury and Frankfurter context are excluded from the live composite and from these outcome statistics.

## Free-Data Composite GSI (`gsi-free-composite@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Spearman N | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 450 | 420 | 0 | 30 | 420 | 50.2% (211/420) | -0.176 | 420 | -0.039% |
| 30m | 450 | 390 | 0 | 60 | 390 | 50.0% (195/390) | -0.229 | 390 | -0.058% |
| 60m | 450 | 330 | 0 | 120 | 330 | 39.4% (130/330) | -0.392 | 330 | -0.064% |

- 15m buckets — <45: n=58, mean=0.055%; 45–<50: n=182, mean=-0.058%; 50–<55: n=114, mean=-0.055%; ≥55: n=66, mean=-0.043%
- 30m buckets — <45: n=51, mean=0.177%; 45–<50: n=166, mean=-0.105%; 50–<55: n=107, mean=-0.050%; ≥55: n=66, mean=-0.135%
- 60m buckets — <45: n=48, mean=0.063%; 45–<50: n=156, mean=-0.065%; 50–<55: n=95, mean=-0.107%; ≥55: n=31, mean=-0.122%

## Gold Momentum Baseline (`gsi-momentum-baseline@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Spearman N | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 450 | 420 | 0 | 30 | 420 | 53.8% (226/420) | -0.141 | 420 | -0.039% |
| 30m | 450 | 390 | 0 | 60 | 390 | 54.4% (212/390) | -0.190 | 390 | -0.058% |
| 60m | 450 | 330 | 0 | 120 | 330 | 44.5% (147/330) | -0.290 | 330 | -0.064% |

- 15m buckets — <45: n=67, mean=0.043%; 45–<50: n=182, mean=-0.069%; 50–<55: n=94, mean=-0.047%; ≥55: n=77, mean=-0.033%
- 30m buckets — <45: n=60, mean=0.139%; 45–<50: n=166, mean=-0.116%; 50–<55: n=88, mean=-0.037%; ≥55: n=76, mean=-0.111%
- 60m buckets — <45: n=56, mean=0.040%; 45–<50: n=159, mean=-0.068%; 50–<55: n=74, mean=-0.115%; ≥55: n=41, mean=-0.099%

## Offline leave-one-factor-out ablation (research only)

Offline leave-one-factor-out renormalization of the remaining fixed weights, computed from stored factor signals for research comparison only. The live model never renormalizes weights when data are missing.

| Model | Omitted factor | Horizon | Remaining weight | Resolved N | Directional N | Agreement | Spearman ρ |
|---|---|---:|---:|---:|---:|---:|---:|
| gsi-free-composite@0.1.0 | gold_momentum | 15m | 0.40 | 420 | 420 | 50.2% (211/420) | -0.024 |
| gsi-free-composite@0.1.0 | gold_momentum | 30m | 0.40 | 390 | 390 | 48.2% (188/390) | -0.168 |
| gsi-free-composite@0.1.0 | gold_momentum | 60m | 0.40 | 330 | 330 | 33.9% (112/330) | -0.292 |
| gsi-free-composite@0.1.0 | synthetic_usd | 15m | 0.75 | 420 | 420 | 53.6% (225/420) | 0.041 |
| gsi-free-composite@0.1.0 | synthetic_usd | 30m | 0.75 | 390 | 390 | 51.3% (200/390) | -0.094 |
| gsi-free-composite@0.1.0 | synthetic_usd | 60m | 0.75 | 330 | 330 | 47.9% (158/330) | -0.071 |
| gsi-free-composite@0.1.0 | silver_confirmation | 15m | 0.85 | 420 | 420 | 48.6% (204/420) | -0.111 |
| gsi-free-composite@0.1.0 | silver_confirmation | 30m | 0.85 | 390 | 390 | 49.2% (192/390) | -0.185 |
| gsi-free-composite@0.1.0 | silver_confirmation | 60m | 0.85 | 330 | 330 | 38.2% (126/330) | -0.269 |

---

These figures are descriptive diagnostics over overlapping 30-second observations from a single short session. They are not statistically independent samples, not out-of-sample validation, and not a basis for trading or claims about future gold prices.
