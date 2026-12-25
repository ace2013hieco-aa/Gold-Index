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
