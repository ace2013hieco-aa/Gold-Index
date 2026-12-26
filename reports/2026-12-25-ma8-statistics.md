# MAJOR 8 — Statistical Inference and Dependence

**Date:** 2026-12-25
**Scope:** MAJOR 8 corrections in `gold-history-analysis/scripts/common.py` and the research evidence/reports.
**Status:** Research methodology added and documented. The live `gsi-step0a` project is untouched.

## 1. What was wrong

`gold-history-analysis/scripts/gsi_evidence.py` emits Wilson binomial intervals for:
1. Overlapping directional hits (every evaluated snapshot that resolves).
2. Non-overlapping directional hits (greedy sample).

The overlapping version is statistically misleading: adjacent snapshots share price history and are serially dependent, so a Wilson interval on the overlapping sample is NOT a valid inferential confidence interval for the underlying hit rate. Keeping those columns without explicit labeling implies a precision and independence this sample does not have.

## 2. What I changed in the research scripts

- `common.py`: Wilson CI is now documented as DESCRIPTIVE only and INVALID as an inferential CI for overlapping observations.
- `common.py`: added `block_bootstrap_hit_interval` with explicit inputs: block length, number of repetitions, random seed, resampling unit, and truncation rule.
- Block-bootstrap procedure:
  - Resampling unit: contiguous blocks of observations of a chosen length.
  - Sampling: draw blocks with replacement until at least the original number of observations is collected, then truncate to that length.
  - Output: bootstrap mean rate, 2.5% and 97.5% quantiles, observed rate, sample size, total trials.
- Added sensitivity via block-length variation; the CI should be reported for more than one block length because the result depends on that choice.

## 3. What the interval measures and does not establish

- It measures sampling variability of the hit rate under the chosen block-length dependence model for this sample.
- It does NOT establish predictive skill, predictive validity, or significance in any trading sense.
- It does NOT remove regime dependence or multiple-testing concerns.
- A bootstrap interval excluding zero or 50% does NOT imply the signal is useful.

## 4. Honest limitations

- The original CSV is absent; I did not recompute the historical results.
- The historical output files still contain overlapping Wilson CI columns; I am not silently editing them. Instead, the report below flags them as invalidated for inferential use and points to the new bootstrap methodology.
- Block length is a tuning parameter; results are sensitive to it and should be reported for multiple values.
- Synthetic data and any permitted datasets only were used for methodology testing.

## 5. Regression tests

- `tests/test_block_bootstrap.py`

## 6. Recommendations for downstream reports

- Keep overlapping Wilson columns only where clearly labeled as descriptive bands, not as inferential CIs.
- Add block-bootstrap intervals with at least two block lengths and the exact parameters.
- State explicitly that no significance or predictive validity is claimed from these intervals alone.

---

## Addendum 2026-12-26 — corrections and current verification state

> This addendum records the 2026-12-26 corrections to the items above. Historical text is preserved for traceability; where it conflicts with this addendum, the addendum and `reports/2026-12-26-step0a-audit-corrections.md` govern. Step 0A remains **pending owner review and NOT approved**.

- **MAJOR 7 (effective observation timing):** `gsi_replay.py` now preserves bucket-start labels (`ts`/`ts_arr`) and uses `obs_arr = bucket_start + 30 s` as effective availability for causal state, session/trading-day classification, EMA timing, baseline cutoffs and forward-outcome timing; `resolve_forward_slot` in `common.py` uses effective timestamps. `tests/test_timestamp_alignment.py` rewrote the earlier 1-test placeholder into comprehensive regression tests (signal not usable at bucket start, boundary-crossing slot classification, forward timing, old implementation would fail). Historical `gold-history-analysis/out/*` outputs produced before this fix remain **legacy/unvalidated**; the original CSV is absent, so they were not recomputed or fabricated.
- **MAJOR 8 (statistics):** `gsi_evidence.py` now emits **no** Wilson `hit_ci95_*`/`nonoverlap_ci95_*` columns, writes `gsi_hit_bootstrap_sensitivity.csv` (block lengths 15/60/240 observations, 500 reps, seed 20261225, chronological blocks never bridging >300 s missing-data gaps, explicit neutral/unresolved/excluded counts, `resampled_total_trials` fixed to count total replicated trials) and labels intervals as exploratory uncertainty under a chosen block-dependence model, not skill/significance. `make_charts.py` removed Wilson error bars. Legacy `out/tables/gsi_evidence.csv` headers were relabelled `legacy_descriptive_wilson_band_*` without value changes. `tests/test_block_bootstrap.py` now has stronger synthetic tests showing sensitivity to block length and validation failures.
- **MAJOR 9 (provenance/timestamps):** `build_dataset.py parse_ts()` rejects naive/invalid timestamps and requires explicit timezone offsets, converting to UTC (no silent local/UTC assumption); `tests/test_provenance_manifest.py` replaced the shallow config-load timestamp test with direct tests for `Z`, positive offset, negative offset, naive rejection and invalid rejection. Unavailable metadata in `data-sources/historical-input-manifest.json` remains null/unknown/unverified.
- **MAJOR 6 (benchmark):** `tools/benchmark_archive.py` was rewritten to use an isolated temporary `SIMULATED` store (never the live DB), exercise five phases per case (`first_creation`, `unchanged_resync_open`, `finalize_existing_days`, `finalized_resync_skip`, `finalized_resync_content_verify`) for 1/7/30 days, and record actual scanned/skipped/rebuilt counts, atomic write/serialization/hash/IO bytes and CPU/RSS. `tools/benchmark_results.json` and `reports/2026-12-25-ma6-benchmark.md` were regenerated/updated. The earlier single-phase numbers above are superseded.
- **CRITICAL 3B (Docker):** `tools/docker_persistence_sim.sh` and `.ps1` were fixed and run on Docker 29.10.2 (no unsupported `cmd /c`; paths handled inside container `sh -c` strings; exact `/app/data/simulated/daily/2026-12-23` checked before/after recreation; `manifest.json` and `checksums.sha256` SHA-256 hashes identical before/after; outputs in `tools/docker_persistence_output.txt` and `tools/docker_persistence_output_ps1.txt`). `tools/docker_image_exclusion_check.sh` asserts 0 files under `/app/data/daily` and `/app/data/simulated/daily` in the image, 8 sample files present; output in `tools/docker_image_exclusion_output.txt`. `tools/docker_persistence.sh` was rewritten and run for a controlled LIVE-mode attempt: host HTTPS to `api.gold-api.com` succeeded, but container TLS handshakes timed out (`endpoints_ok: 0/8`), so valid real live-observation capture/persistence in Docker remains **unverified** (output in `tools/docker_live_persistence_output.txt`); no data was fabricated.
- **Test counts:** the current full suite is `python -m pytest tests/ -q --tb=short` → **199 passed, 88 subtests passed** (and `python -m unittest discover` sees 174 unittest cases). Earlier 174-test references are superseded.
- **Git remote:** `origin` is configured (`https://github.com/ace2013hieco-aa/Gold-Index.git`, branch `main`); prior commits through `caa2334` are pushed and the 2026-12-26 correction commit is pushed (see final delivery summary / `git log -1`). Earlier statements that no remote exists were stale.
