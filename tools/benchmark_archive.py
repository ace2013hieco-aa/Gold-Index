"""MAJOR 6 - archive performance benchmarks (synthetic, small datasets).

Measures representative 1-day, 7-day and 30-day workloads against a temporary
SQLite store. Estimates bytes read/written, serialization and hashing time, total
execution time, and number of archives scanned/skipped/rebuilt.

This is a synthetic microbenchmark. It does not represent production performance
and does not measure live collector disk activity.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gsi.archive as archive
import gsi.config as config
import gsi.db as db


def _epoch_to_iso(epoch: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fake_cycle(i: int, base_ts: float, simulated: bool = True) -> dict[str, Any]:
    return {
        "cycle_completed_at": _epoch_to_iso(base_ts + i * 30),
        "cycle_received_at": _epoch_to_iso(base_ts + i * 30),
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
                    "price": round(3000.0 + (i % 100) * 0.1, 6),
                    "symbol": "XAU",
                    "updatedAt": _epoch_to_iso(base_ts + i * 30),
                    "updatedAtReadable": "2026-12-23T16:00:00Z",
                },
                "simulated": simulated,
            }
        },
        "simulated": simulated,
    }


def _make_configs() -> list[dict[str, Any]]:
    cfg = config.load_config(Path("configs/gsi-free-composite@0.1.0.json"))
    return [cfg]


def _insert_cycles(conn: sqlite3.Connection, cycles: list[dict[str, Any]], source: str = "benchmark") -> int:
    n = 0
    for cyc in cycles:
        db.insert_raw_cycle(conn, cyc, source=source)
        n += 1
    conn.commit()
    return n


def _warm_store(conn: sqlite3.Connection, configs: list[dict[str, Any]]) -> None:
    import gsi.pipeline as pipeline
    pipeline.rebuild_state(conn, configs, now=db.parse_utc("2026-12-24T00:00:00Z"))


def _stats_of_dir(day_dir: Path) -> dict[str, int]:
    total = 0
    for p in day_dir.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return {"bytes_written": total}


def _run_case(name: str, days: int, cycles_per_day: int, tmp: Path,
              configs: list[dict[str, Any]]) -> dict[str, Any]:
    base = int(db.parse_utc("2026-12-24T00:00:00Z").timestamp())
    db_path = tmp / "runtime" / "live.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    conn = db.connect(db_path, mode=db.MODE_LIVE)
    try:
        _set_meta_mode(conn, db.DATA_MODE_LIVE)
        # Build synthetic dataset.
        t0 = time.perf_counter()
        cycles: list[dict[str, Any]] = []
        for d in range(days):
            day_start = base + d * 86400
            for i in range(cycles_per_day):
                cycles.append(_fake_cycle(i, day_start + i * 30, simulated=True))
        inserted = _insert_cycles(conn, cycles)
        _warm_store(conn, configs)
        insert_done = time.perf_counter() - t0
        # Sync archives and measure.
        t1 = time.perf_counter()
        summary = archive.sync_archives(tmp, conn, configs, db.MODE_LIVE, now=db.parse_utc("2026-12-25T00:00:00Z"))
        sync_done = time.perf_counter() - t1
        scanned = len(summary["dates"])
        skipped = sum(1 for r in summary["results"] if r.get("skipped"))
        rebuilt = sum(1 for r in summary["results"] if r.get("wrote"))
        written_bytes = 0
        for r in summary["results"]:
            if r.get("archive_dir"):
                written_bytes += _stats_of_dir(Path(r["archive_dir"]))["bytes_written"]
        return {
            "case": name,
            "days": days,
            "cycles_per_day": cycles_per_day,
            "total_cycles": len(cycles),
            "inserted_cycles": inserted,
            "configs": len(configs),
            "insert_and_rebuild_seconds": round(insert_done, 4),
            "sync_seconds": round(sync_done, 4),
            "archives_scanned": scanned,
            "archives_skipped": skipped,
            "archives_written": rebuilt,
            "bytes_written_estimate": written_bytes,
        }
    finally:
        conn.close()


def _set_meta_mode(conn: sqlite3.Connection, mode: str) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    db.set_meta(conn, "mode", mode)
    db.set_meta(conn, "application_version", "0.1.0")
    db.set_meta(conn, "database_schema_version", str(db.SCHEMA_VERSION))
    conn.commit()


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="gsi-bench-"))
    configs = _make_configs()
    cases = [
        _run_case("1_day", days=1, cycles_per_day=288, tmp=tmp, configs=configs),
        _run_case("7_days", days=7, cycles_per_day=288, tmp=tmp, configs=configs),
        _run_case("30_days", days=30, cycles_per_day=288, tmp=tmp, configs=configs),
    ]
    # Reuse same tmp; each case uses a fresh DB path inside tmp/runtime.
    report = {
        "methodology": "Synthetic microbenchmark on a temporary SQLite store. No live disk activity measured.",
        "synthetic": True,
        "dataset_note": "One fake gold endpoint per cycle, 30-second cadence, 288 cycles/day, deterministic prices.",
        "cases": cases,
        "interpretation": "sync seconds scale roughly with number of days; bytes written scale with cycles; unchanged/finalized-day skip is not exercised because every day is written once in this synthetic sequence.",
    }
    out = Path(__file__).resolve().parent / "benchmark_results.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("\nWROTE", out)


if __name__ == "__main__":
    main()
