# GSI Step 0A — Exploratory Evidence Summary

- Generated (UTC): `2026-12-24T07:08:02.807410Z`
- Data mode: **LIVE**
- Status: **Exploratory only; no predictive claim; not GSI v1.0**
- Score: `smoothed_gsi`; forward return: simple gold return; horizons: 15m, 30m, 60m
- Outcome tolerance: 90s after target; gaps stay unresolved

## Warnings

- Exploratory only: 30-second observations overlap across horizons and are serially dependent, not independent trials.
- Forward outcomes are simple gold returns resolved only from stored future ticks at or after the target time, within a 90-second tolerance; gaps remain unresolved.
- This is a short, single-session Step 0A sample. N is small, no significance tests are claimed, and nothing here validates predictive skill.
- Daily Treasury and Frankfurter context are excluded from the live composite and from these outcome statistics.

## Free-Data Composite GSI (`gsi-free-composite@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Spearman N | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 1165 | 1112 | 22 | 31 | 1044 | 51.8% (541/1044) | 0.009 | 1112 | 0.023% |
| 30m | 1165 | 1072 | 40 | 53 | 1032 | 54.9% (567/1032) | 0.133 | 1072 | 0.048% |
| 60m | 1165 | 985 | 74 | 106 | 985 | 70.8% (697/985) | 0.348 | 985 | 0.097% |

- 15m buckets — <45: n=41, mean=0.071%; 45–<50: n=445, mean=0.018%; 50–<55: n=547, mean=0.018%; ≥55: n=79, mean=0.058%
- 30m buckets — <45: n=44, mean=0.026%; 45–<50: n=432, mean=0.030%; 50–<55: n=517, mean=0.064%; ≥55: n=79, mean=0.057%
- 60m buckets — <45: n=44, mean=-0.037%; 45–<50: n=394, mean=0.030%; 50–<55: n=500, mean=0.151%; ≥55: n=47, mean=0.200%

## Gold Momentum Baseline (`gsi-momentum-baseline@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Spearman N | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 1171 | 1118 | 22 | 31 | 1050 | 52.3% (549/1050) | 0.022 | 1118 | 0.023% |
| 30m | 1171 | 1078 | 40 | 53 | 1038 | 56.0% (581/1038) | 0.140 | 1078 | 0.048% |
| 60m | 1171 | 991 | 74 | 106 | 991 | 72.4% (717/991) | 0.385 | 991 | 0.096% |

- 15m buckets — <45: n=114, mean=0.083%; 45–<50: n=365, mean=0.004%; 50–<55: n=479, mean=0.021%; ≥55: n=160, mean=0.031%
- 30m buckets — <45: n=118, mean=0.076%; 45–<50: n=351, mean=0.012%; 50–<55: n=464, mean=0.060%; ≥55: n=145, mean=0.069%
- 60m buckets — <45: n=111, mean=0.064%; 45–<50: n=317, mean=-0.003%; 50–<55: n=453, mean=0.145%; ≥55: n=110, mean=0.210%

## Offline leave-one-factor-out ablation (research only)

Offline leave-one-factor-out renormalization of the remaining fixed weights, computed from stored factor signals for research comparison only. The live model never renormalizes weights when data are missing.

| Model | Omitted factor | Horizon | Remaining weight | Resolved N | Directional N | Agreement | Spearman ρ |
|---|---|---:|---:|---:|---:|---:|---:|
| gsi-free-composite@0.1.0 | gold_momentum | 15m | 0.40 | 1112 | 1043 | 49.1% (512/1043) | -0.048 |
| gsi-free-composite@0.1.0 | gold_momentum | 30m | 0.40 | 1072 | 1029 | 51.4% (529/1029) | 0.007 |
| gsi-free-composite@0.1.0 | gold_momentum | 60m | 0.40 | 985 | 982 | 58.5% (574/982) | 0.056 |
| gsi-free-composite@0.1.0 | synthetic_usd | 15m | 0.75 | 1112 | 1044 | 46.9% (490/1044) | -0.108 |
| gsi-free-composite@0.1.0 | synthetic_usd | 30m | 0.75 | 1072 | 1032 | 51.1% (527/1032) | -0.021 |
| gsi-free-composite@0.1.0 | synthetic_usd | 60m | 0.75 | 985 | 985 | 62.4% (615/985) | 0.100 |
| gsi-free-composite@0.1.0 | silver_confirmation | 15m | 0.85 | 1112 | 1044 | 46.3% (483/1044) | -0.114 |
| gsi-free-composite@0.1.0 | silver_confirmation | 30m | 0.85 | 1072 | 1032 | 50.9% (525/1032) | -0.030 |
| gsi-free-composite@0.1.0 | silver_confirmation | 60m | 0.85 | 985 | 985 | 61.5% (606/985) | 0.095 |

---

These figures are descriptive diagnostics over overlapping 30-second observations from a single short session. They are not statistically independent samples, not out-of-sample validation, and not a basis for trading or claims about future gold prices.
