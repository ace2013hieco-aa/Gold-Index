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
