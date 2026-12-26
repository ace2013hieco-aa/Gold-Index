"""MAJOR 6 - archive performance benchmarks on an isolated SIMULATED store.

This is a deterministic synthetic microbenchmark. It never opens or writes the
LIVE database: each case creates a throwaway root under the system temp folder,
builds ``runtime/simulated.sqlite3`` in SIMULATED mode and archives into
``data/simulated/daily``. The temporary store is deleted after the case.

Workloads are scaled synthetic day counts (1, 7 and 30 UTC dates) with a fixed
number of 30-second observable cycles per date and a single synthetic gold
endpoint. Measurements cover:

- first creation of all day archives,
- repeated unchanged-day sync of open archives (SQLite fingerprint skip),
- advancing state so the days become FINALIZED,
- finalized-day sync (manifest skip) and finalized content-verification sync.

Bytes are reported with two explicit methodologies so a final archive tree size
is never mislabelled as bytes written:
- ``process_io_*``: process-wide OS I/O counters if psutil is available;
- ``archive_atomic_write_bytes``: bytes passed to gsi.archive._atomic_write
  during the measured phase (content, manifest and checksum writes only).
Serialization/hashing time and bytes are measured with lightweight wrappers
around gsi.archive._json_bytes / _sha256_bytes active only during each phase.
"""
from __future__ import annotations

import contextlib
import csv
import gc
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT_PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_PROJECT))
import gsi.archive as archive  # noqa: E402
import gsi.config as config  # noqa: E402
import gsi.db as db  # noqa: E402
import gsi.pipeline as pipeline  # noqa: E402
from gsi.timeutil import parse_utc  # noqa: E402

try:  # optional; CPU/memory/IO metrics gracefully report null if unavailable
    import psutil  # type: ignore
except Exception:  # noqa: BLE001
    psutil = None  # type: ignore

CYCLES_PER_DAY = 288
BASE_DAY_START_UTC = "2026-12-01T00:00:00Z"
METHODOLOGY = {
    "kind": "synthetic_microbenchmark_isolated_simulated_store",
    "temporary_store": "fresh tempfile directory per case outside the repository",
    "database": "runtime/simulated.sqlite3 (SIMULATED mode; never runtime/live.sqlite3)",
    "archive_root": "data/simulated/daily",
    "workload_scale": (
        f"{CYCLES_PER_DAY} one-endpoint cycles per UTC date on a 30-second cadence "
        "(2.4 observable hours per date), scaled synthetic dates, not a full 24-hour "
        "multi-endpoint production capture"
    ),
    "sync_calls": "gsi.archive.sync_archives(root, conn, configs, db.MODE_SIMULATED, ...)",
    "wall_clock": "time.perf_counter delta around the sync call (includes instrumentation wrappers)",
    "cpu": "time.process_time delta around the sync call (psutil unavailable falls back to process_time only)",
    "memory": "psutil process RSS sampled immediately before/after the phase; not a peak measurement",
    "process_io": (
        "psutil.Process.io_counters read_bytes/write_bytes delta around the phase "
        "(process-wide; includes SQLite/WAL, audit log, archive staging and runtime overhead; "
        "null if psutil or the counters are unavailable)"
    ),
    "archive_atomic_write_bytes": (
        "exact bytes passed to gsi.archive._atomic_write during the phase; counts staged "
        "content/manifest/checksum writes, not deleted prior trees, audit-log appends or SQLite writes"
    ),
    "serialization": "time and bytes inside gsi.archive._json_bytes wrappers during the phase",
    "hashing": "time and bytes inside gsi.archive._sha256_bytes wrappers during the phase",
    "archive_day_tree_bytes_after": (
        "sum of file sizes under data/simulated/daily/<YYYY-MM-DD> after the phase; "
        "reported as tree size context only, never as bytes written"
    ),
}


def _utc_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fake_cycle(i: int, completed_epoch: float) -> dict[str, Any]:
    stamp = _utc_iso(completed_epoch)
    return {
        "cycle_completed_at": stamp,
        "cycle_received_at": stamp,
        "endpoints": {
            "gold_usd": {
                "ok": True,
                "http_status": 200,
                "latency_ms": 5,
                "payload": {
                    "currency": "USD",
                    "currencySymbol": "$",
                    "exchangeRate": 1.0,
                    "name": "Gold",
                    "price": round(3000.0 + (i % 100) * 0.1 + (i // 100) * 0.01, 6),
                    "symbol": "XAU",
                    "updatedAt": stamp,
                    "updatedAtReadable": stamp,
                },
                "simulated": True,
            }
        },
        "simulated": True,
        "simulation_seed": 20261223,
    }


def _make_configs() -> list[dict[str, Any]]:
    return config.load_configs(ROOT_PROJECT / "configs")


def _insert_cycles(conn: sqlite3.Connection, cycles: list[dict[str, Any]]) -> int:
    n = 0
    for cyc in cycles:
        db.insert_raw_cycle(conn, cyc, source="benchmark-simulated")
        n += 1
    conn.commit()
    return n


def _day_tree_bytes(root: Path, days: int, base_epoch: float) -> int:
    total = 0
    for d in range(days):
        date_str = datetime.fromtimestamp(base_epoch + d * 86400, tz=timezone.utc).date().isoformat()
        day_dir = root / "data" / "simulated" / "daily" / date_str
        if day_dir.is_dir():
            for p in day_dir.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
    return total


def _rss_bytes() -> int | None:
    if psutil is None:
        return None
    try:
        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001
        return None


def _io_counters() -> tuple[int | None, int | None]:
    if psutil is None:
        return None, None
    try:
        c = psutil.Process().io_counters()
        return int(c.read_bytes), int(c.write_bytes)
    except Exception:  # noqa: BLE001
        return None, None


@contextlib.contextmanager
def _instrument_archive() -> Iterator[dict[str, Any]]:
    """Count serialization/hash/archive-write operations only during a phase."""
    counters: dict[str, Any] = {
        "serialization_calls": 0,
        "serialization_bytes": 0,
        "serialization_seconds": 0.0,
        "hashing_calls": 0,
        "hashing_bytes": 0,
        "hashing_seconds": 0.0,
        "archive_atomic_write_calls": 0,
        "archive_atomic_write_bytes": 0,
        "archive_atomic_write_seconds": 0.0,
    }
    orig_json = archive._json_bytes
    orig_sha = archive._sha256_bytes
    orig_atomic = archive._atomic_write

    def json_wrapper(obj: Any, indent: int | None = None) -> bytes:
        t0 = time.perf_counter()
        data = orig_json(obj, indent)
        counters["serialization_seconds"] += time.perf_counter() - t0
        counters["serialization_calls"] += 1
        counters["serialization_bytes"] += len(data)
        return data

    def sha_wrapper(data: bytes) -> str:
        t0 = time.perf_counter()
        out = orig_sha(data)
        counters["hashing_seconds"] += time.perf_counter() - t0
        counters["hashing_calls"] += 1
        counters["hashing_bytes"] += len(data)
        return out

    def atomic_wrapper(path: Path, data: bytes) -> None:
        t0 = time.perf_counter()
        orig_atomic(path, data)
        counters["archive_atomic_write_seconds"] += time.perf_counter() - t0
        counters["archive_atomic_write_calls"] += 1
        counters["archive_atomic_write_bytes"] += len(data)

    archive._json_bytes = json_wrapper  # type: ignore[assignment]
    archive._sha256_bytes = sha_wrapper  # type: ignore[assignment]
    archive._atomic_write = atomic_wrapper  # type: ignore[assignment]
    try:
        yield counters
    finally:
        archive._json_bytes = orig_json  # type: ignore[assignment]
        archive._sha256_bytes = orig_sha  # type: ignore[assignment]
        archive._atomic_write = orig_atomic  # type: ignore[assignment]


def _count_results(summary: dict[str, Any]) -> dict[str, Any]:
    results = summary.get("results") or []
    statuses = Counter(str(r.get("status")) for r in results)
    skipped_values = Counter(str(r.get("skipped")) for r in results if r.get("skipped"))
    wrote = sum(1 for r in results if r.get("wrote"))
    revision_recorded = sum(1 for r in results if r.get("revision_recorded"))
    skipped_unchanged_fp = sum(1 for r in results if r.get("skipped") == "unchanged_fingerprint")
    skipped_finalized = sum(1 for r in results if r.get("skipped") == "finalized")
    verified_unchanged = sum(
        1 for r in results
        if not r.get("wrote") and not r.get("skipped") and not r.get("revision_recorded")
        and r.get("changed") is False
    )
    integrity_errors = sum(1 for r in results if r.get("status") == archive.LIFECYCLE_INTEGRITY_ERROR)
    return {
        "archives_scanned": len(results),
        "archives_written_rebuilt": wrote,
        "archives_skipped_total": sum(1 for r in results if r.get("skipped")),
        "archives_not_written_total": sum(1 for r in results if not r.get("wrote")),
        "archives_skipped_unchanged_fingerprint": skipped_unchanged_fp,
        "archives_skipped_finalized": skipped_finalized,
        "archives_verified_unchanged_content": verified_unchanged,
        "archives_revision_recorded": revision_recorded,
        "archives_integrity_error": integrity_errors,
        "skip_reasons": dict(sorted(skipped_values.items())),
        "statuses": dict(sorted(statuses.items())),
        "sync_summary_written": int(summary.get("written", 0)),
        "sync_summary_unchanged": int(summary.get("unchanged", 0)),
        "sync_summary_revisions": int(summary.get("revisions", 0)),
        "sync_summary_integrity_errors": int(summary.get("integrity_errors", 0)),
    }


def _measure_phase(
    name: str,
    fn: Callable[[], dict[str, Any]],
    root: Path,
    days: int,
    base_epoch: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    gc.collect()
    rss_before = _rss_bytes()
    io_r_before, io_w_before = _io_counters()
    t0 = time.perf_counter()
    cpu0 = time.process_time()
    with _instrument_archive() as counters:
        result = fn()
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    rss_after = _rss_bytes()
    io_r_after, io_w_after = _io_counters()
    phase = {
        "phase": name,
        "total_sync_seconds": round(wall, 6),
        "cpu_seconds": round(cpu, 6),
        "serialization_calls": counters["serialization_calls"],
        "serialization_bytes": counters["serialization_bytes"],
        "serialization_seconds": round(counters["serialization_seconds"], 6),
        "hashing_calls": counters["hashing_calls"],
        "hashing_bytes": counters["hashing_bytes"],
        "hashing_seconds": round(counters["hashing_seconds"], 6),
        "archive_atomic_write_calls": counters["archive_atomic_write_calls"],
        "archive_atomic_write_bytes": counters["archive_atomic_write_bytes"],
        "archive_atomic_write_seconds": round(counters["archive_atomic_write_seconds"], 6),
        "unaccounted_sync_seconds": round(
            max(0.0, wall - counters["serialization_seconds"] - counters["hashing_seconds"]
                - counters["archive_atomic_write_seconds"]), 6
        ),
        "rss_before_bytes": rss_before,
        "rss_after_bytes": rss_after,
        "rss_delta_bytes": (rss_after - rss_before) if (rss_after is not None and rss_before is not None) else None,
        "process_io_read_bytes": (
            (io_r_after - io_r_before) if (io_r_after is not None and io_r_before is not None) else None
        ),
        "process_io_write_bytes": (
            (io_w_after - io_w_before) if (io_w_after is not None and io_w_before is not None) else None
        ),
        "archive_day_tree_bytes_after": _day_tree_bytes(root, days, base_epoch),
        "measurement_limits": {
            "rss": "before/after samples only; not peak memory",
            "process_io": "process-wide OS counters (includes SQLite/WAL, audit log and runtime)",
            "atomic_write_bytes": "content/manifest/checksum writes only; not SQLite/audit or deletions",
        },
    }
    phase.update(_count_results(result))
    return phase, result


def _run_case(
    name: str,
    days: int,
    tmp: Path | None = None,
    configs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    configs = configs if configs is not None else _make_configs()
    base_epoch = int(parse_utc(BASE_DAY_START_UTC).timestamp())
    root = Path(tempfile.mkdtemp(prefix=f"gsi-bench-{name}-"))
    try:
        db_path = root / "runtime" / "simulated.sqlite3"
        live_path = root / "runtime" / "live.sqlite3"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = db.connect(db_path, mode=db.MODE_SIMULATED)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        try:
            db.set_meta(conn, "simulated", "true")
            db.set_meta(conn, "generation_note", "synthetic benchmark fixture only")
            conn.commit()
            # Populate the isolated SIMULATED store.
            t_pop0 = time.perf_counter()
            cycles: list[dict[str, Any]] = []
            for d in range(days):
                day_start = base_epoch + d * 86400
                for i in range(CYCLES_PER_DAY):
                    cycles.append(_fake_cycle(i, day_start + i * 30))
            inserted = _insert_cycles(conn, cycles)
            now_first = parse_utc(_utc_iso(base_epoch + 3 * 3600))
            first_rebuild = pipeline.rebuild_state(conn, configs, now=now_first)
            populate_seconds = time.perf_counter() - t_pop0
            assert inserted == len(cycles)
            assert db.get_meta(conn, "mode") == db.DATA_MODE_SIMULATED
            assert mode_is_simulated(conn)

            now_final = parse_utc(_utc_iso(base_epoch + days * 86400 + 4 * 3600))
            phases: list[dict[str, Any]] = []

            # Phase 1: create every archive day for the first time (OPEN).
            p1, _ = _measure_phase(
                "first_creation",
                lambda: archive.sync_archives(
                    root, conn, configs, db.MODE_SIMULATED, now=now_first, check_finalized=False
                ),
                root, days, base_epoch,
            )
            phases.append(p1)

            # Phase 2: repeat the same sync with no store changes; OPEN days
            # should be skipped by the SQLite fingerprint checkpoint.
            p2, _ = _measure_phase(
                "unchanged_resync_open",
                lambda: archive.sync_archives(
                    root, conn, configs, db.MODE_SIMULATED, now=now_first, check_finalized=False
                ),
                root, days, base_epoch,
            )
            phases.append(p2)

            # Advance time/state so every day is matured and FINALIZED-ready.
            t_adv0 = time.perf_counter()
            gc.collect()
            io_r0, io_w0 = _io_counters()
            cpu0 = time.process_time()
            advance_rebuild = pipeline.rebuild_state(conn, configs, now=now_final)
            state_advance = {
                "wall_seconds": round(time.perf_counter() - t_adv0, 6),
                "cpu_seconds": round(time.process_time() - cpu0, 6),
                "rebuild": advance_rebuild,
                "process_io_read_bytes": (
                    (_io_counters()[0] - io_r0) if io_r0 is not None and _io_counters()[0] is not None else None
                ),
                "process_io_write_bytes": (
                    (_io_counters()[1] - io_w0) if io_w0 is not None and _io_counters()[1] is not None else None
                ),
            }

            # Phase 3: existing OPEN archives transition to FINALIZED because
            # the canonical store content changed after time advanced.
            p3, _ = _measure_phase(
                "finalize_existing_days",
                lambda: archive.sync_archives(
                    root, conn, configs, db.MODE_SIMULATED, now=now_final, check_finalized=False
                ),
                root, days, base_epoch,
            )
            phases.append(p3)

            # Phase 4: finalized-day sync with default settings: FINALIZED
            # manifests are skipped without rebuilding content.
            p4, _ = _measure_phase(
                "finalized_resync_skip",
                lambda: archive.sync_archives(
                    root, conn, configs, db.MODE_SIMULATED, now=now_final, check_finalized=False
                ),
                root, days, base_epoch,
            )
            phases.append(p4)

            # Phase 5: finalized-day sync with check_finalized=True: content is
            # rebuilt in memory and compared, but no files are rewritten.
            p5, _ = _measure_phase(
                "finalized_resync_content_verify",
                lambda: archive.sync_archives(
                    root, conn, configs, db.MODE_SIMULATED, now=now_final, check_finalized=True
                ),
                root, days, base_epoch,
            )
            phases.append(p5)

            return {
                "case": name,
                "days": days,
                "cycles_per_day": CYCLES_PER_DAY,
                "total_cycles": len(cycles),
                "configs": [c["config_id"] for c in configs],
                "store": {
                    "mode": db.get_meta(conn, "mode"),
                    "isolated_temp_store": True,
                    "database_filename": db_path.name,
                    "live_database_present": live_path.exists(),
                },
                "setup": {
                    "populate_and_first_rebuild_seconds": round(populate_seconds, 6),
                    "inserted_cycles": inserted,
                    "inserted_cycles_simulated": True,
                    "first_rebuild": first_rebuild,
                    "initial_lifecycle_statuses": {
                        "first_creation": p1["statuses"],
                    },
                },
                "state_advance": state_advance,
                "phases": phases,
                "archive_day_tree_bytes_final": _day_tree_bytes(root, days, base_epoch),
            }
        finally:
            conn.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def mode_is_simulated(conn: sqlite3.Connection) -> bool:
    mode = db.get_meta(conn, "mode")
    rows = conn.execute("SELECT payload FROM raw_cycles").fetchall()
    if not rows or mode != db.DATA_MODE_SIMULATED:
        return False
    for row in rows:
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            return False
        if not isinstance(payload, dict) or payload.get("simulated") is not True:
            return False
    return True


def main() -> None:
    cases = []
    configs = _make_configs()
    for name, days in (("1_day", 1), ("7_days", 7), ("30_days", 30)):
        case = _run_case(name, days=days, configs=configs)
        cases.append(case)
        print(
            f"{name}: days={days} cycles={case['total_cycles']} "
            f"phases={[(p['phase'], p['archives_scanned'], p['archives_written_rebuilt'], p['archives_skipped_total'], p['total_sync_seconds']) for p in case['phases']]}",
            flush=True,
        )
    report = {
        "schema_version": "gsi.benchmark-archive/0.2",
        "generated_utc": _utc_iso(time.time()),
        "synthetic": True,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "psutil_available": psutil is not None,
        "methodology": METHODOLOGY,
        "dataset_note": (
            f"Synthetic deterministic fixture: {CYCLES_PER_DAY} cycles per UTC date, "
            "single fake gold_usd endpoint, 30-second cadence, one seeded deterministic path; "
            "SIMULATED mode only in a fresh temporary directory per case."
        ),
        "cases": cases,
        "interpretation": (
            "Measurements are for the synthetic workload only. Counts show whether first "
            "creation, unchanged open-day fingerprint skips, finalized manifest skips and "
            "finalized content verification perform as designed. No production throughput, "
            "live collector disk activity, or full-size dataset performance is claimed."
        ),
    }
    out = Path(__file__).resolve().parent / "benchmark_results.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["cases"][0]["phases"][0], indent=2))
    print("\nWROTE", out)


if __name__ == "__main__":
    main()
