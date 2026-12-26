# GSI Gold Research Roadmap — Step 0A Historical Work Package

**Roadmap date:** 2026-12-25  
**Work package:** Gold Sentiment Index (GSI) Step 0A historical research (standalone folder `gold-step0a-research/`)  
**Status:** **Research complete; candidate NOT VALIDATED / NO-GO; no further work authorized or started.**  
**Relationship to the prototype:** This folder is standalone. The frozen `gsi-step0a/` prototype (commit `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`, clean, baseline status `PROVISIONAL_RESEARCH_NOT_V1`) was read only as a reference and was **not modified**. The earlier `gold-history-analysis/` and `m5-quality-check/` folders and their zip remain unchanged.

---

## 1. Decision

- The 13 tested gold-momentum configurations are **0 GO / 13 NO-GO** under the pre-registered gates (`out/tables/L_candidate_gates.csv`).
- The frozen prototype's gold-momentum baseline, proxy-implemented on 5-minute bars, shows **no validated directional edge**: hit rate is below 50% and below the unconditional up-share in every split and horizon; gross executable means are at most +0.0920 bps/trade (30m holdout) and negative net of 1.0 bp in every split.
- The only effect surviving global FDR in all three splits is short-horizon mean reversion (`variance_ratio_k3 < 1` in train/validation/holdout). Its economic magnitude is tiny, it is not a momentum strategy, and no cost-surviving implementation exists. Isolated holdout-positive patterns fail replication and/or costs.
- The 2023-01-01 to 2026-09-07 holdout was evaluated once in this work package and is now **consumed**. No threshold, feature, horizon or candidate search may be tuned on it.
- No production weights, configs, broker/API connections, credentials, paid data or automated trading were changed or used.

**Canonical evidence:** `reports/2026-12-25-gold-momentum-research.md`, `reports/2026-12-25-gold-historical-data-audit.md`, `specifications/GSI-gold-momentum-candidate.md`, `out/tables/L_candidate_gates.csv`, `out/tables/L_multiple_testing_ledger.csv`.

---

## 2. Completed work package (offline, exploratory)

| Phase | Scope | Outputs | Status |
|---|---|---|---|
| Data audit | Raw Tick50 integrity, placeholders, gaps, calendar, 5m grid, 1m limitation, Tick50 vs M5 vs Tick25 comparison | `out/audit_tick50.json`, `bars_meta.json`, `quality_summary.json`, `source_comparison.json`, 8 quality CSVs, audit report | Complete |
| Bar and feature construction | UTC 5m bars; 36 causal features; 3 forward targets; 1m-aligned short returns; non-imputed missingness | `scripts/research_common.py`, `build_bars.py`, `research_features.py`; `out/bars5m.csv`, `features_5m.pkl`, `feature_dictionary.json` | Complete |
| GSI proxy | Causal prototype `gsi-momentum-baseline@0.1.0` proxy on 5m bars (session-class robust z-scores + irregular EMA) and 4h trailing return | `scripts/gsi_proxy.py`, `out/derived_features.pkl`, `gsi_proxy_meta.json` | Complete |
| Studies A–B | Short-horizon persistence, variance ratios, sign transitions, horizon ICs/conditionals | `out/results_ab.json`, `A_*.csv`, `B_*.csv` | Complete (no validated momentum edge) |
| Studies C–D | Breakouts/failed breakouts, acceleration/pullback events and ICs | `out/results_cd.json`, `C_*.csv`, `D_*.csv` | Complete (holdout-only, non-replicated) |
| Studies E–F | Volatility regimes and ICs; session/hour profiles, momentum ICs and hit rates | `out/results_ef.json`, `E_*.csv`, `F_*.csv` | Complete (unstable/noisy) |
| Studies G–H | GSI proxy, RSI extremes, quintiles; gaps and daily reopenings | `out/results_gh.json`, `G_*.csv`, `H_*.csv` | Complete (null; holdout gap-continuation hypothesis only) |
| Studies I–J | 4h and daily momentum; activity-ratio / raw-bar-count proxy | `out/results_ij.json`, `I_*.csv`, `J_*.csv` | Complete (null/inconsistent) |
| Study K | Theoretical vs executable returns, 5 cost scenarios, break-even, equity curves | `out/results_k.json` not produced by design; `K_cost_sensitivity.csv`, `K_equity_curves.csv` | Complete (no row positive net of 1 bp) |
| Study L | Global FDR ledger (222 tests/split, 666 total), replication, era/year/tail robustness, pre-registered gates | `out/results_l.json`, `L_*.csv` | Complete (all 13 NO-GO) |
| Charts and reporting | 10 SVG charts; data audit and momentum research reports; candidate spec; data dictionary; manifest | `out/charts/`, `reports/`, `specifications/`, `data-sources/` | Complete |
| Verification and packaging | Stdlib tests, raw/frozen/prior hash checks, portable zip (regenerable intermediates excluded) | `tests/`, `gold-step0a-research-deliverables.zip` + external `.sha256` | Complete |

---

## 3. Pre-registered candidate gates and outcome

All six gates had to pass for GO: G1 gross executable mean > 0 in validation AND holdout; G2 day-block bootstrap 95% CI lower bound > 0 in validation AND holdout; G3 net of 1 bp > 0 in validation AND holdout; G4 global BH q < 0.05 in validation AND holdout with train-consistent sign; G5 >= 200 trades per split and positive mean in >= 2 of 4 holdout years; G6 same sign across train/validation/holdout.

| Outcome | Candidates |
|---|---|
| Pass all six (GO) | none |
| Pass 3/6 | `gsi_mom_smooth` 30m (G1, G5, G6); fails G2, G3, G4 |
| Pass 2/6 | `gsi_mom_smooth` 60m (G1, G6); fails G2–G5 |
| Pass 1/6 | other 11 configurations (G5 only); fail G1–G4 and G6 |
| NO-GO total | **13 of 13** |

No candidate passed G2, G3 or G4. Exact values are in `out/tables/L_candidate_gates.csv`; gate definitions are in `specifications/GSI-gold-momentum-candidate.md`.

---

## 4. Evidence discipline carried forward

- Chronological splits with 60-minute embargo at boundaries; target endpoints confined to the same split; non-overlapping evaluation samples for strategy tests.
- Thresholds set on train only and applied unchanged out of sample; no forward-looking features; gaps never imputed.
- `TickVolume` (50, final row 15) and `Spread` (0.0) are unusable placeholders; `raw_bar_count` is the only activity proxy and costs are explicit assumptions (0.5/1/2/3/5 bps round trip).
- Theoretical close-to-close and executable next-open returns are reported separately; break-even cost is the gross executable mean.
- Local study BH q and the global 222-test-per-split BH ledger are labelled separately; global q survivors are screening evidence because some underlying tests are correlated/naive.
- Tick50, Tick25 and M5 closing-print discrepancies (notably 2026-01-30) remain unresolved offline; tail sensitivity (median, winsorized, trimmed, ex-2026-01-30) is reported.
- Gold-only data cannot validate the USD-basket, silver-confirmation, order-flow or full composite GSI.

---

## 5. Exit gates for any future GSI gold research

Nothing below is authorized, funded or started. All items require explicit owner approval before work begins.

1. **Owner decision on this NO-GO:** accept and freeze this gold-momentum line, or authorize a new pre-registered research question. Do not reinterpret holdout-only positives as validated edges.
2. **Fresh data:** obtain an untouched out-of-sample gold history not used anywhere in this work package; the current holdout is consumed and must not be reused for tuning. Define a new train/validation/holdout split in advance.
3. **Data licensing and source resolution:** secure permissible data with documented provenance and resolve the M5 vs Tick50/Tick25 closing-print discrepancy using an independent authoritative source.
4. **True tick/quote and cost evidence:** obtain bid/ask, trade prints, observed spread and latency/slippage behavior sufficient to replace the current cost assumptions; do not use placeholder `Spread=0`.
5. **Pre-registration:** fix hypotheses, features, configurations, cost scenarios, sample rules and gates before accessing the fresh holdout, with the same embargo/purging, non-overlap, block-bootstrap and multiple-testing discipline.
6. **Full-composite separation:** if testing the full GSI, acquire USD-basket and silver-confirmation inputs and validate the composite separately; gold-only results cannot support composite-weight changes.
7. **Governance and repository:** use an authorized clean GSI repository with a configured remote and credentials supplied by the owner; code/config/weight changes require review, tests and approval. No live deployment without a fresh full gate pass and separate owner sign-off.
8. **Offline security posture:** no broker connections, credentials, automated trading or paid feeds without explicit authorization.

---

## 6. Repository / remote status

- `gsi-step0a/` is a clean git repository at commit `2a44d421283aad0094b06abe7dcc73c83e4b5f9d` on `main`, with **no remotes configured** (`git remote -v` empty). No commit or push was performed there.
- `gold-step0a-research/` is **not a git repository**; its parent workspace is also not a git repository. No git repository was initialized for the research folder and no remote was invented.
- Git is not on `PATH` in this environment; verification used a temporary MinGit 2.56.1.windows.2 extraction. The owner must supply an authorized repository and remote before any commit/push of the research artifacts; the portable zip is the delivery medium for this work package.

---

## 7. Where to look

| Need | File |
|---|---|
| Findings and limitations | `reports/2026-12-25-gold-momentum-research.md` |
| Raw data audit and source comparison | `reports/2026-12-25-gold-historical-data-audit.md` |
| Candidate definition and NO-GO decision | `specifications/GSI-gold-momentum-candidate.md` |
| Field definitions and units | `data-sources/historical-recorder-data-dictionary.md` |
| File hashes, sizes, exclusions and verification | `data-sources/historical-input-manifest.json` |
| Reproduction steps and archive contents | `README.md` |
| Gate results for every candidate | `out/tables/L_candidate_gates.csv` |
| Global multiple-testing ledger | `out/tables/L_multiple_testing_ledger.csv` |
| Cost sensitivity and equity curves | `out/tables/K_cost_sensitivity.csv`, `K_equity_curves.csv` |
