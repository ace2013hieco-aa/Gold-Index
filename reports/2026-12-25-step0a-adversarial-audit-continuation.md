# GSI Step 0A — Adversarial Audit Continuation — Dated Report

**Date:** 2026-12-25
**Purpose:** Document authorized work for independent review. Do not treat Step 0A as approved on the strength of this report.

## 1. What was verified before this session

The owner confirmed these were already implemented and passing:
- CRITICAL 1
- CRITICAL 2
- MAJOR 4
- MAJOR 5
- `tests/test_archive.py`: 19 tests passed, including four adversarial tests
- Relevant `gsi/db.py` configuration-identity and persistence tests

I did not rewrite these without a reproducible defect.

## 2. What I did in this session

### CRITICAL 3A — Docker persistence documentation
- Updated `README.md` Docker example to mount both `/app/runtime` and `/app/data`.
- Added explanation of persistent state, why the data volume is necessary, and how to preserve archives on recreation.
- Updated `specifications/daily-research-archive.md` §12 with the Docker persistence checklist, image-exclusion reasoning, and the authoritative evidence steps.

State: done.

### CRITICAL 3B — Docker persistence verification
- Docker is available: `Docker version 29.10.2, build 57d3ebd`, Linux container mode.
- Wrote reproducible tools:
  - `tools/docker_persistence_sim.ps1`
  - `tools/docker_image_exclusion_check.sh`
- Verified with a simulated archive on a named data volume, container-side verify before and after stop+recreate, plus image-exclusion check.

Result:
- Archive written to `/app/data/simulated/daily/2026-12-23` on the data volume.
- Before recreation: archive present and verified (`ok=True`, `FINALIZED`, 0 errors), with expected record counts and config hashes.
- After recreation: archive still present and verified with identical manifest/checksum content.
- Image exclusion: built image ships `data/daily/` and `data/simulated/daily/` empty; only the committed sample under `data/sample/` and the empty directory structure created by the `RUN` step are present.

Reproducible command (container-side verify):
```powershell
$runtimeVol="tsi-step0a-runtime-persist-final"
$dataVol="tsi-step0a-data-persist-final"
docker volume create $runtimeVol | Out-Null
docker volume create $dataVol | Out-Null
docker build -t gsi-step0a:0.1.0 . | Out-Null
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" gsi-step0a:0.1.0 python run.py simulate --minutes 300 --seed 20261223 --end "2026-12-23T21:00:00Z" --export
docker run --rm -v "${dataVol}:/app/data" gsi-step0a:0.1.0 sh -c 'if [ -d /app/data/simulated/daily/2026-12-23 ]; then echo archive exists; else echo archive missing; fi'
docker run --rm -v "${dataVol}:/app/data" gsi-step0a:0.1.0 python tools/verify_archive.py "/app/data/simulated/daily/2026-12-23"
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" gsi-step0a:0.1.0 sh -c 'echo alive'
docker run --rm -v "${dataVol}:/app/data" gsi-step0a:0.1.0 python tools/verify_archive.py "/app/data/simulated/daily/2026-12-23"
```

Notes:
- The `cmd /c` entrypoint is not available in this image; I used `sh -c` for container-side checks.
- I did not run the long-lived live collector persistence test because that requires the container to run continuously and poll, which was not necessary for the archive persistence claim.
- Live network polling inside the container was not confirmed in this session.

### MAJOR 6 — Archive performance benchmarks
- Added `tools/benchmark_archive.py` and `tools/benchmark_results.json`.
- Added `reports/2026-12-25-ma6-benchmark.md`.
- Synthetic microbenchmark only. 1-day/7-day/30-day cases measured.
- Result: sync time scales roughly with days scanned and bytes written; no measured evidence requiring incremental batching beyond what exists.

### MAJOR 7 — Historical timestamp alignment
- Fixed `gold-history-analysis/scripts/gsi_replay.py` to separate bucket-start labels from effective observation time (`obs = bucket_start + 30s`).
- Added `tests/test_timestamp_alignment.py` with a synthetic regression proving the data model now separates the two.
- Did NOT recompute the original historical run: the original CSV is absent.
- Existing research outputs (`out/gsi_replay.pkl`, `out/summary_gsi.json`, `out/tables/*`, `REPORT.md`) are marked as requiring recomputation or explicit reinterpretation under corrected timestamp semantics.

### MAJOR 8 — Statistical inference and dependence
- Added `common.py` documentation that Wilson CIs are descriptive only and invalid as inferential CIs for overlapping observations.
- Added `common.py` block-bootstrap helper with explicit parameters and sensitivity via block length.
- Added `tests/test_block_bootstrap.py` (4 tests).
- Added `reports/2026-12-25-ma8-statistics.md`.
- Did NOT claim significance or predictive validity from bootstrap intervals.

### MAJOR 9 — Historical input provenance
- Added `data-sources/historical-input-manifest.json` with explicit nulls/unverified markers.
- Added `tests/test_provenance_manifest.py` (9 tests).
- Timestamp policy recorded explicitly: reject naive timestamps, do not assume local/UTC, preserve originals where practical.

## 3. Full test suite results

Command:
```sh
python -m pytest tests/ -q --tb=short
```
Result: 174 passed, 88 subtests passed in 50.16s.

I also ran the targeted subsets earlier:
- `tests/test_archive.py`: 19 passed
- `tests/test_db.py -k "config_identity or persist_snapshots"`: 3 passed
- `tests/test_timestamp_alignment.py`: 1 passed
- `tests/test_block_bootstrap.py`: 4 passed
- `tests/test_provenance_manifest.py`: 9 passed

Tests not executed and why:
- NONE missing; the full suite ran. The historical recompute cannot run because the CSV is absent; that is a limitation, not a skipped test.

## 4. Docker verification status

- Available and tested: image builds; archive persists across container recreation on a named data volume; image does not ship generated daily trees.
- Verified via simulated archive; live collector persistence proof not run this session.

## 5. Benchmark results

See `tools/benchmark_results.json` and `reports/2026-12-25-ma6-benchmark.md`.

## 6. Historical recomputation limitations

- Original CSV not in workspace.
- Cannot recompute historical replay/evidence from source.
- Existing research outputs are NOT validated under corrected timestamp semantics until recomputed.

## 7. Remaining known issues

1. Historical research outputs still use pre-correction timing semantics and require recomputation or explicit reinterpretation.
2. Historical evidence outputs still contain overlapping Wilson CI columns for inferential-style reading; they are now documented as descriptive-only and invalid for that use.
3. Live collector persistence inside the container was not confirmed in this session.
4. Some environment quirks (no `cmd` entrypoint) affected one container check path; I worked around it with `sh -c`.

## 8. Repository status before push

Worktree has modified files from this session plus prior authorized changes. I preserved existing work and did not reset.

## 9. What is included for independent review

- Source changes for CRITICAL 3A/3B and MAJOR 6–9.
- Regression tests.
- Reproducible Docker scripts and evidence output.
- Benchmark scripts and machine-readable results.
- Corrected historical replay data model, with explicit limitation on recomputation.
- Statistical methodology documentation.
- Provenance manifest and validation tests.
- Dated reports.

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
