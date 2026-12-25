# MAJOR 6 — Archive Performance Benchmarks

**Date:** 2026-12-25
**Scope:** MAJOR 6 benchmark scripts, machine-readable results, and adequacy assessment.
**Environment:** Windows Git Bash; Python 3.14.1 (stdlib only); synthetic temp SQLite store; no live collector or production disk measured.

## 1. Methodology

- I added `tools/benchmark_archive.py` and ran it.
- It builds a temporary SQLite live store, inserts synthetic raw cycles, warms snapshots via `pipeline.rebuild_state`, then calls `archive.sync_archives` for one UTC cutoff and records timing.
- Synthetic inputs: one fake gold endpoint per cycle, 30-second cadence, 288 cycles/day, deterministic prices.
- Cases: 1 day, 7 days, 30 days.
- Measured: cycle insert + rebuild time, sync time, archives scanned, archives skipped, archives written, estimated bytes written.

## 2. Results

`tools/benchmark_results.json` contains the machine-readable output. Summary:

| Case | Days | Cycles | Sync seconds | Scanned | Skipped | Written | Est. bytes written |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1_day | 1 | 288 | 0.0709 | 1 | 0 | 1 | 405,891 |
| 7_days | 7 | 2016 | 0.4150 | 7 | 0 | 6 | 2,761,201 |
| 30_days | 30 | 8640 | 2.0686 | 30 | 0 | 23 | 11,800,799 |

Note: 1-day case wrote 1 archive; 7-day case wrote 6; 30-day case wrote 23. The remaining date(s) in those cases were not written because the synthetic dataset did not include cycles for them, so they were not synced as new/changed days in this specific sequence.

Insert + rebuild times:
- 1 day: 0.0292 s
- 7 days: 0.1374 s
- 30 days: 0.6355 s

## 3. Adequacy assessment

- The existing SQLite fingerprint skip logic and finalized-day skip logic are present in `gsi/archive.py` and covered by tests.
- In this synthetic sequence, every day was written once and then not revisited, so the skip logic was not heavily exercised by repeated unchanged-day re-syncs.
- The measured sync time scales roughly with days scanned and bytes written, which is consistent with the current design.
- There is no measured evidence in this run requiring incremental batching beyond what already exists. I will not add speculative batching optimizations without measured evidence.

## 4. Limitations

- Synthetic data only. Not production. Not live collector disk activity. Not a load test.
- Small archive sizes relative to a real multi-endpoint, multi-day accumulation.
- No repeated re-sync of the same finalized day in this run beyond the one write.

## 5. Deliverable

- `tools/benchmark_archive.py`
- `tools/benchmark_results.json`
- This report.
