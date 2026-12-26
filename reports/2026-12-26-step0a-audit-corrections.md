# GSI Step 0A — Audit Corrections (MAJOR 6–9 and CRITICAL 3B)

**Date:** 2026-12-26
**Status:** Corrections implemented, tested, and committed for independent review. **Step 0A remains pending owner review and is NOT approved.** No Step 1 work, GSI v1.0 approval, live trading, broker/credential use, paid data, or model-weight change is authorized or claimed.
**Prevailing prior commit:** `caa2334` (not rewritten).

## 1. Defects addressed

### MAJOR 7 — Bucket-start label vs effective availability time
- **Defect:** the historical replay treated a 30-second grid slot's bucket-start label `t` as the time its close/signal was available, though a slot labelled `t` covers `[t, t+30s)` and is only complete at `t+30s`. That made signal, session/day classification, EMA timing, baseline lookbacks and forward timing look up to 30 seconds early, and misclassified boundary-crossing slots.
- **Fix:**
  - `gold-history-analysis/scripts/common.py`: explicit `bucket_start_epoch` / `effective_observation_epoch` (`bucket start + 30s`) helpers; `resolve_forward_slot` resolves future outcomes against effective availability times and target tolerance.
  - `gold-history-analysis/scripts/gsi_replay.py`: preserves original bucket-start labels in `ts`/`ts_arr`; carries `obs_arr` (effective availability); uses `obs` for causal baseline cutoff, deque availability timestamps, session/trading-day classification, EMA elapsed time/reset gap and stored timing metadata.
  - `gold-history-analysis/scripts/gsi_evidence.py`: computes evidence timing from effective availability timestamps (`obs_arr`), not bucket-start labels.
- **Regression tests (`tests/test_timestamp_alignment.py`, 7 tests):** effective observation = bucket start + 30s; payload keeps both arrays separate; boundary-crossing slot (`21:59:30Z` bucket / `22:00:00Z` effective = 17:00 ET boundary) is classified by effective time and the subsequent engine warm-up outcome differs; an explicit test runs the old bucket-start classification and proves the new engine expectation fails under it; EMA reset uses effective obs gap, not 30s bucket labels; forward slot resolution skips a slot available before the effective target; evidence generation uses effective times and has no Wilson `ci95` columns.
- **Historical limitation:** the original CSV `C:\XAUUSD_Tick25_All.csv` is absent. Existing `gold-history-analysis/out/*` outputs predate this correction and are retained as **legacy/unvalidated**; they were not recomputed, overwritten with fabricated values, or treated as validated under corrected timing. See `gold-history-analysis/out/LEGACY_UNVALIDATED.md` and `data-sources/historical-input-manifest.json`.

### MAJOR 8 — Statistical dependence and misleading Wilson intervals
- **Defect:** evidence output emitted Wilson binomial intervals (`hit_ci95_low_pct`, `hit_ci95_high_pct`, `nonoverlap_ci95_low_pct`, `nonoverlap_ci95_high_pct`) for overlapping, serially dependent 30-second observations, implying inferential precision/independence not present. `resampled_total_trials` also counted valid resamples rather than replicated trials.
- **Fix:**
  - `gold-history-analysis/scripts/gsi_evidence.py`: evidence CSV no longer contains `hit_ci95_*` / `nonoverlap_ci95_*` columns; adds `bootstrap_sensitivity_file` pointer; writes `out/tables/gsi_hit_bootstrap_sensitivity.csv` with one row per mode/horizon/sample/block length.
  - `gold-history-analysis/scripts/common.py`: validated block bootstrap `block_bootstrap_hit_interval` (indicators/lengths/order/parameter validation; contiguous chronological blocks sampled with replacement and truncated to `n`; samples split at gaps > 300s and blocks never bridge a long gap; explicit excluded neutral/unresolved/not-evaluated/not-in-sample counts carried by caller). `resampled_total_trials` sums trials across valid resamples (not the number of resamples). Intervals are labeled exploratory uncertainty under a chosen block-dependence model, not skill/significance/validated coverage.
  - Sensitivity parameters: block lengths `15, 60, 240` observation indices (30s slots; adaptive fallback when segments are shorter), `500` repetitions, seed `20261225`, max gap `300s`; all recorded in every row and summary metadata.
  - `gold-history-analysis/scripts/make_charts.py`: removed Wilson error bars from the hit-rate chart and points to the bootstrap sensitivity CSV instead.
  - Legacy `gold-history-analysis/out/tables/gsi_evidence.csv`: misleading headers relabelled `legacy_descriptive_wilson_band_*` / `legacy_descriptive_nonoverlap_wilson_band_*` with **no value changes and no recomputation**; `REPORT.md` table heading and legacy notice updated. Outputs remain legacy/unvalidated.
- **Regression tests (`tests/test_block_bootstrap.py`, 9 tests):** independent-flip sanity; serially dependent synthetic data shows meaningful interval sensitivity to block length; long gaps are segmented and never bridged; `resampled_total_trials` is total trials, not replicate count; explicit zero-trial observations excluded from trial count; invalid lengths/indicators/params raise; legacy Wilson helper is descriptive-only; sensitivity-row metadata/sensitivity; empty sample row handling and validation.

### MAJOR 9 — Timestamp parsing policy and provenance
- **Defect:** `build_dataset.py parse_ts()` used `datetime.fromisoformat(...).astimezone(timezone.utc)`, which silently interprets naive timestamps using host-local timezone and had no clear rejection/validation. The previous provenance test did not actually test timestamp parsing.
- **Fix:**
  - `gold-history-analysis/scripts/build_dataset.py`: `parse_ts()` validates non-empty string input, rejects naive timestamps without explicit offset and invalid ISO-8601 values with clear `ValueError`s, converts explicit-offset timestamps (`Z`, positive or negative offsets) to UTC epoch. No silent local/UTC assumption; original strings preserved by callers where practical.
  - `tests/test_provenance_manifest.py`: replaced the shallow config-load timestamp test with direct tests covering `Z`, positive offset, negative offset, naive rejection (including date-only and fractional seconds), and invalid timestamps.
  - `data-sources/historical-input-manifest.json`: updated script purposes and legacy-output correction notes while keeping unavailable metadata (`sha256`, `file_size_bytes`, recorder, license, timezone verification, script hashes) null/unknown/unverified. No metadata invented.

### MAJOR 6 — Archive benchmark methodology and measurements
- **Defect:** initial benchmark used a single sync pass, never tested unchanged-day skips/finalized-day skips/content verification, and reported "estimated bytes written" from tree-size estimates; `simulated:true` cycles had been considered against the LIVE DB in an earlier iteration.
- **Fix:** `tools/benchmark_archive.py` rewritten to create an **isolated temporary SIMULATED store** per case (`runtime/simulated.sqlite3`; `runtime/live.sqlite3` never present/opened), run five phases for 1/7/30 synthetic days (`first_creation`, `unchanged_resync_open`, `finalize_existing_days`, `finalized_resync_skip`, `finalized_resync_content_verify`), and record actual scanned/written-rebuilt/skipped/verified counts with explicit methodology: wall clock, CPU time, process-wide I/O bytes (`psutil`), sampled RSS, wrapper-measured serialization/hashing calls+bytes+seconds, exact bytes passed to `gsi.archive._atomic_write`, and final day-tree size only as context (never called bytes written).
- **Measured results** (`tools/benchmark_results.json` generated `2026-12-26T07:07:58Z`; full tables in `reports/2026-12-25-ma6-benchmark.md`):
  - Every synthetic day scanned in every phase.
  - `first_creation`: 1/7/30 days written (`OPEN`), 0 skipped; wall 0.438 / 0.810 / 2.868s; atomic write bytes 6,413,498 / 8,837,874 / 18,142,225.
  - `unchanged_resync_open`: 1/7/30 skipped via `unchanged_fingerprint`, 0 writes; wall 0.165 / 0.262 / 0.613s.
  - `finalize_existing_days`: 1/7/30 written and finalized; wall 0.625 / 3.913 / 17.102s; atomic write bytes 6,414,958 / 45,160,130 / 193,710,018.
  - `finalized_resync_skip`: 1/7/30 skipped via `finalized`, 0 writes; wall 0.163 / 1.223 / 5.380s.
  - `finalized_resync_content_verify`: 1/7/30 verified unchanged with 0 writes; serialized content in memory (6.4 MB / 45.1 MB / 193.6 MB), wall 0.266 / 2.085 / 9.807s.
- **Conclusion:** existing skip/finalize paths behave as designed and measured costs scale roughly linearly with days. No speculative optimization added. Synthetic scaled workload (288 one-endpoint cycles/date), not production disk/live-collector activity or a load test.

### CRITICAL 3B — Docker persistence verification
- **Defects fixed:**
  - `tools/docker_persistence_sim.ps1`: removed unsupported `cmd /c` container checks and PowerShell/shell quoting that failed to expand `$sampleDate`; paths handled inside container `sh -c` strings; verifies exact `/app/data/simulated/daily/2026-12-23` directory; verifies container-side before/after recreation; compares `manifest.json` and `checksums.sha256` SHA-256 content; retains image-exclusion check (zero generated files, 8 committed sample files).
  - `tools/docker_persistence_sim.sh`: aligned with same container-side checks, exact date folder, hash comparison, `sh -c` path handling avoiding MSYS path conversion issues.
  - `tools/docker_persistence_sim.cmd`: rewritten to use Linux `sh -c` (no `cmd /c` or host symlink), same exact-folder/verify/hash/image-exclusion flow.
  - `tools/docker_image_exclusion_check.sh`: asserts `0` files under `/app/data/daily` and `/app/data/simulated/daily` and `8` committed sample files, failing otherwise. Output `tools/docker_image_exclusion_output.txt` shows `PASS`.
  - `tools/docker_persistence.sh`: rewritten as a controlled LIVE-mode attempt using the approved free Gold-API.com collector on fresh named volumes, exact archive date folder verification, container-side before/after recreation verify and hash comparison.
- **Simulated persistence results (Docker 29.10.2, Linux containers):**
  - `sh tools/docker_persistence_sim.sh` exit 0: archive `FINALIZED`, `ok=True errors=0`, records `factor_observations 2400, forward_outcomes 2700, gsi_snapshots 1200, raw_market_data 4800, source_health 4800`; before/after recreation hashes identical (manifest `3fc26110…`, checksums `6d40a9a1…`). Output: `tools/docker_persistence_output.txt`.
  - `powershell -File tools/docker_persistence_sim.ps1` exit 0: same verification/counts; hashes identical within run (manifest `0ce36296…`, checksums `59b17436…`). Output: `tools/docker_persistence_output_ps1.txt`.
  - `cmd /c tools\docker_persistence_sim.cmd` exit 0: same verification/counts; hashes identical within run (manifest `56623727…`, checksums `a02d07ac…`). Output: `tools/docker_persistence_output_cmd.txt`.
  - Hashes differ between separate runs because generated manifest timestamps differ; each run proves byte identity across container recreation on the same named volume. Volumes cleaned up after each run.
- **LIVE-mode controlled attempt result:** `tools/docker_persistence.sh` ran; the host HTTPS request to the approved Gold-API.com endpoint succeeded, but inside the container outbound TLS handshakes timed out (`endpoints_ok: 0/8`, `URLError: handshake operation timed out`). The LIVE archive path/recreation mechanics produced `/app/data/daily/2026-12-26` (`mode=LIVE`, lifecycle `OPEN`, `ok=True errors=0`) with identical manifest (`e65bb199…`) and checksum (`bb22098e…`) hashes before/after recreation, but **no valid real live market observations were captured**. Therefore **capture and persistence of valid LIVE real observations inside Docker remains UNVERIFIED**; no live data was fabricated and the no-valid-snapshot archive is not evidence of live-market data persistence. Output: `tools/docker_live_persistence_output.txt`.

## 2. Changed source, tests, docs and evidence

- Scripts: `gold-history-analysis/scripts/{build_dataset.py, common.py, gsi_evidence.py, gsi_replay.py, make_charts.py}`
- Tests: `tests/{test_timestamp_alignment.py, test_block_bootstrap.py, test_provenance_manifest.py}`
- Tools: `tools/{benchmark_archive.py, benchmark_results.json, docker_persistence_sim.sh, docker_persistence_sim.ps1, docker_persistence_sim.cmd, docker_persistence.sh, docker_image_exclusion_check.sh, docker_image_exclusion_output.txt}`
- Tool outputs: `tools/{docker_persistence_output.txt, docker_persistence_output_ps1.txt, docker_persistence_output_cmd.txt, docker_live_persistence_output.txt}` (stale `docker_persistence_output_before.txt` removed)
- Docs/status: `README.md`, `ROADMAP.md`, `REVIEWER_GUIDE.md`, `specifications/daily-research-archive.md`, `gold-history-analysis/README.md`, `gold-history-analysis/REPORT.md`, `gold-history-analysis/out/LEGACY_UNVALIDATED.md`, `gold-history-analysis/out/tables/gsi_evidence.csv` (header relabel only), `data-sources/historical-input-manifest.json`, `reports/2026-12-25-ma6-benchmark.md`, `reports/2026-12-25-ma8-statistics.md`, `reports/2026-12-25-step0a-adversarial-audit-continuation.md`.

## 3. Verification commands and results

```sh
# Full test suite (no network; temp stores)
python -m pytest tests/ -q --tb=short
# Result 2026-12-26 (after all code/test/doc edits): 199 passed, 88 subtests passed in 52.56s

# Equivalent stdlib discovery
python -m unittest discover -s tests -t . -p "test_*.py"
# Earlier 2026-12-26 run: Ran 174 tests, OK (unittest counts pytest test functions differently)

# Benchmark regeneration (isolated SIMULATED temp store)
python tools/benchmark_archive.py

# Docker scripts (Docker 29.10.2)
sh tools/docker_persistence_sim.sh
powershell -NoProfile -ExecutionPolicy Bypass -File tools/docker_persistence_sim.ps1
cmd /c tools\docker_persistence_sim.cmd
bash tools/docker_image_exclusion_check.sh
bash tools/docker_persistence.sh
```

- Targeted tests during development: `tests/test_timestamp_alignment.py` (7), `tests/test_block_bootstrap.py` (9), `tests/test_provenance_manifest.py` (9) all passing; full suite above covers the repository.
- Documentation/report checks: `git diff --check` clean after line-ending normalization.
- No test was skipped or claimed passed without execution. The historical recompute is not a skipped test: it is impossible without the absent original CSV and is recorded as unverified.

## 4. Known issues and limits

1. **Historical research outputs remain legacy/unvalidated.** Original CSV `C:\XAUUSD_Tick25_All.csv` is absent; no historical recomputation from source occurred. Do not cite `gold-history-analysis/out/*` or `REPORT.md` findings as validated under corrected timing/statistics.
2. **Docker LIVE real-observation persistence remains unverified** due to container outbound TLS timeout (`0/8` endpoints) although host HTTPS succeeded. Simulated archive persistence and image exclusion are verified.
3. **Benchmark is synthetic/scaled** (288 cycles/day, one fake endpoint, isolated temp store), single-run timings, process-wide I/O and sampled RSS; not production/live-collector performance.
4. **Evidence intervals are exploratory** under a chosen block-dependence model; no predictive skill, statistical significance or validated coverage is claimed.
5. **Step 0A is not approved.** Owner review is required before any acceptance or Step 1 work.
6. **Git state:** branch `main`, remote `origin` = `https://github.com/ace2013hieco-aa/Gold-Index.git`; prior commits through `caa2334` were pushed, and this 2026-12-26 correction commit was committed and pushed as recorded in the delivery summary and `git log -1`. No credentials/broker access stored.
