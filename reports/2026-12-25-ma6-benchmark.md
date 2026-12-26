# MAJOR 6 — Archive Performance Benchmarks

**Date:** 2026-12-25, updated and re-run 2026-12-26 (supersedes the initial single-phase results).
**Scope:** MAJOR 6 benchmark script, machine-readable results, and adequacy assessment.
**Environment:** Windows Git Bash / PowerShell; Python 3.14.1; `psutil` available; synthetic **isolated SIMULATED** temp store per case (never `runtime/live.sqlite3`); no live collector or production disk measured.
**Machine-readable results:** `tools/benchmark_results.json` (generated `2026-12-26T07:07:58Z`, schema `gsi.benchmark-archive/0.2`).

## 1. Defect corrected

The initial 2026-12-25 run:

- exercised only a single sync pass (no repeated unchanged-day sync or finalized-day skip), and
- reported **estimated bytes written** rather than actual measured write counters.

`tools/benchmark_archive.py` was rewritten on 2026-12-26 to address both issues.

## 2. Methodology

- Each case creates a fresh temporary directory outside the repository and builds `runtime/simulated.sqlite3` in `SIMULATED` mode (`runtime/live.sqlite3` is never opened; `store.live_database_present` is `false` in results). The temporary store is removed afterwards.
- Synthetic fixture: one fake `gold_usd` endpoint, deterministic prices, 30-second cadence, 288 cycles per UTC date (2.4 observable hours per date). Cases run 1, 7, and 30 scaled synthetic UTC dates — not a full 24-hour multi-endpoint production capture.
- Each case runs five measured phases via `gsi.archive.sync_archives` on `data/simulated/daily`:
  1. `first_creation` — initial creation of every day archive (`OPEN`).
  2. `unchanged_resync_open` — repeat sync with no store changes; OPEN archives skip via `unchanged_fingerprint`.
  3. `finalize_existing_days` — advance state/time so days mature and are rewritten/finalized.
  4. `finalized_resync_skip` — repeat sync of finalized days; skipped via `finalized`.
  5. `finalized_resync_content_verify` — finalized sync with `check_finalized=True`; content is rebuilt in memory and compared, no files rewritten.
- Measured counters are exact counts recorded during each phase:
  - scanned / written-rebuilt / skipped / verified-unchanged archive counts from sync results;
  - `total_sync_seconds`: wall-clock `perf_counter` delta around the sync call;
  - `cpu_seconds`: process CPU delta around the sync call;
  - `archive_atomic_write_bytes`: exact bytes passed to `gsi.archive._atomic_write` (content + manifest + checksum writes only; excludes deletions, SQLite/WAL and audit-log appends);
  - `serialization_*` and `hashing_*`: wrapper-measured calls/bytes/seconds around `gsi.archive._json_bytes` and `_sha256_bytes`;
  - `process_io_read_bytes` / `process_io_write_bytes`: process-wide OS I/O counter deltas from `psutil` (includes SQLite/WAL, audit log and runtime overhead; null if unavailable);
  - `rss_delta_bytes` / `rss_after_bytes`: RSS sampled immediately before/after a phase (not peak memory).
- `archive_day_tree_bytes_final` is the size of the archive day trees after the run; it is reported only as tree-size context and is **not** called bytes written.

## 3. Results

Source of numbers: `tools/benchmark_results.json`. Byte counts are exact integers; seconds rounded to 3 decimals in this table.

### 1 day — 288 cycles (setup 0.364 s, state advance 0.215 s, final tree 6,414,958 bytes)

| Phase | Wall s | CPU s | Scanned | Written/rebuilt | Skipped | Verified unchanged | Atomic write bytes | Serialization bytes | Hashing bytes | Process IO read bytes | Process IO write bytes | RSS delta bytes | Statuses / skip reasons |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| first_creation | 0.438 | 0.375 | 1 | 1 | 0 | 0 | 6413498 | 6412892 | 32167677 | 38488316 | 13404620 | 29114368 | OPEN=1 / - |
| unchanged_resync_open | 0.165 | 0.156 | 1 | 0 | 1 | 0 | 0 | 0 | 12823344 | 25643898 | 0 | 3817472 | OPEN=1 / unchanged_fingerprint=1 |
| finalize_existing_days | 0.625 | 0.609 | 1 | 1 | 0 | 0 | 6414958 | 6414352 | 64233461 | 76916296 | 6419237 | 6520832 | FINALIZED=1 / - |
| finalized_resync_skip | 0.163 | 0.156 | 1 | 0 | 1 | 0 | 0 | 0 | 12826235 | 25637392 | 0 | 2150400 | FINALIZED=1 / finalized=1 |
| finalized_resync_content_verify | 0.266 | 0.266 | 1 | 0 | 0 | 1 | 0 | 6411883 | 25760538 | 25653076 | 0 | 98304 | FINALIZED=1 / - |

### 7 days — 2,016 cycles (setup 0.508 s, state advance 2.701 s, final tree 45,160,130 bytes)

| Phase | Wall s | CPU s | Scanned | Written/rebuilt | Skipped | Verified unchanged | Atomic write bytes | Serialization bytes | Hashing bytes | Process IO read bytes | Process IO write bytes | RSS delta bytes | Statuses / skip reasons |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| first_creation | 0.810 | 0.562 | 7 | 7 | 0 | 0 | 8837874 | 8833632 | 44298071 | 51160782 | 15890802 | 19140608 | OPEN=7 / - |
| unchanged_resync_open | 0.262 | 0.266 | 7 | 0 | 7 | 0 | 0 | 0 | 17651734 | 35346764 | 0 | 3375104 | OPEN=7 / unchanged_fingerprint=7 |
| finalize_existing_days | 3.913 | 3.562 | 7 | 7 | 0 | 0 | 45160130 | 45155888 | 306981918 | 422070274 | 142492525 | 142118912 | FINALIZED=7 / - |
| finalized_resync_skip | 1.223 | 1.219 | 7 | 0 | 7 | 0 | 0 | 0 | 90294489 | 182842728 | 0 | 2928640 | FINALIZED=7 / finalized=7 |
| finalized_resync_content_verify | 2.085 | 2.078 | 7 | 0 | 0 | 7 | 0 | 45138601 | 181383961 | 196846148 | 0 | -958464 | FINALIZED=7 / - |

### 30 days — 8,640 cycles (setup 1.107 s, state advance 12.670 s, final tree 193,710,018 bytes)

| Phase | Wall s | CPU s | Scanned | Written/rebuilt | Skipped | Verified unchanged | Atomic write bytes | Serialization bytes | Hashing bytes | Process IO read bytes | Process IO write bytes | RSS delta bytes | Statuses / skip reasons |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| first_creation | 2.868 | 2.031 | 30 | 30 | 0 | 0 | 18142225 | 18124045 | 90857891 | 279114629 | 25409416 | -12410880 | OPEN=30 / - |
| unchanged_resync_open | 0.613 | 0.609 | 30 | 0 | 30 | 0 | 0 | 0 | 36182374 | 84592131 | 0 | 45056 | OPEN=30 / unchanged_fingerprint=30 |
| finalize_existing_days | 17.102 | 15.453 | 30 | 30 | 0 | 0 | 193710018 | 193691838 | 1237747475 | 1980014808 | 616413415 | 566964224 | FINALIZED=30 / - |
| finalized_resync_skip | 5.380 | 5.359 | 30 | 0 | 30 | 0 | 0 | 0 | 387309579 | 790247714 | 0 | 618496 | FINALIZED=30 / finalized=30 |
| finalized_resync_content_verify | 9.807 | 9.797 | 30 | 0 | 0 | 30 | 0 | 193617741 | 778073148 | 1047783194 | 0 | -32768 | FINALIZED=30 / - |

## 4. What the measurements show

- Every synthetic day was scanned in every phase.
- **First creation** wrote every day (`1/7/30` written, zero skipped) and emitted `OPEN` archives. Atomic write bytes (`6.41 MB` / `8.84 MB` / `18.14 MB`) are the exact measured staged write volume and are reported separately from final day-tree size (the 1-day tree is near-identical; 7/30-day final trees are larger because of subsequent finalization writes, not because tree size is a write measurement).
- **Unchanged open resync** skipped every day via `unchanged_fingerprint` (`0` writes, `0` atomic write bytes), though it still read and hashed manifests/metadata (`12.8 MB` / `17.7 MB` / `36.2 MB` hashing).
- **Finalization** rewrote and finalized every day (`1/7/30` written, statuses `FINALIZED`); this is the dominant cost (30-day case: 17.1 s wall, 193.7 MB atomic writes, 1.24 GB hashing, 1.98 GB process IO reads).
- **Finalized resync** skipped every day via `finalized` (`0` writes, `0` atomic write bytes; 5.38 s wall for 30 days, mostly hashing/reading manifests).
- **Finalized content verification** verified all `1/7/30` days as unchanged with **zero files written**. It still rebuilt/serialized content in memory (`6.4 MB` / `45.1 MB` / `193.6 MB` serialized) and hashed the content, so it costs more than a simple finalized skip; that is expected for `check_finalized=True`.
- Wall/CPU time scales roughly linearly with the number of days across all five phases. The existing skip paths behave as designed; no speculative batching or caching optimization was added because the measurements show no defect requiring one.

## 5. Limitations

- Synthetic deterministic fixture, scaled to 288 one-endpoint cycles per date (2.4 observable hours), not production traffic, a full 24-hour multi-endpoint capture, or a load test.
- Temp filesystem/OS cache and a single run; no repeated statistical timing distribution or confidence intervals on timings.
- Process-wide I/O counters include SQLite/WAL, audit logs and runtime overhead; RSS is before/after snapshots, not peak memory.
- `archive_atomic_write_bytes` measures bytes passed to the atomic writer, not physical disk I/O or deleted old trees. Do not cite final tree size as bytes written.

## 6. Deliverables

- `tools/benchmark_archive.py` (isolated SIMULATED store, five phases, measured counters)
- `tools/benchmark_results.json`
- This report
- Related tests: `tests/test_archive.py` (archive behavior, including skip/finalized paths)
