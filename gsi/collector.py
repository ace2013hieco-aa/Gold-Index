"""Live Gold-API poller loop with idempotent ingest and immediate rebuild."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import archive, db, pipeline, providers
from .timeutil import format_utc, next_poll_slot, now_utc, parse_utc


def log_line(message: str) -> None:
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S%z")
    print(f"[{stamp}] {message}", flush=True)


def collect_once(root: Path, configs: list[dict[str, Any]], cycle: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fetch one live cycle, insert it, rebuild snapshots and resolve outcomes."""
    root = Path(root)
    paths = db.paths_for_mode(root, db.MODE_LIVE)
    if cycle is None:
        cycle = providers.fetch_cycle()
    conn = db.connect(paths["db"], mode=db.MODE_LIVE)
    try:
        row_id, inserted = db.insert_raw_cycle(conn, cycle, source="gold-api-live")
        conn.commit()
        now_dt = now_utc()
        rebuild = pipeline.rebuild_state(conn, configs, now=now_dt)
        db.set_meta(conn, "last_collect_utc", format_utc(now_dt))
        db.set_meta(conn, "collector_source", "gold-api-live")
        conn.commit()
        # Refresh the in-process read cache after the write commits so browser
        # requests are served warm. In the live server the collector runs in the
        # same process as the HTTP handlers and shares this cache.
        try:
            db.warm_read_cache(conn, [c["config_id"] for c in configs])
        except Exception:  # noqa: BLE001 - warming is only a performance aid
            pass
        # Persist the day's archive continuously as observations arrive. The
        # archive is rebuilt from committed SQLite records and written
        # atomically; an archive failure must never stop live collection.
        archive_summary: dict[str, Any] | None = None
        archive_error: str | None = None
        try:
            observed_date = parse_utc(cycle["cycle_completed_at"]).date().isoformat()
            archive_summary = archive.sync_archives(
                root,
                conn,
                configs,
                db.MODE_LIVE,
                now=now_dt,
                dates=[observed_date],
                resolve=False,
                check_finalized=True,
            )
        except Exception as exc:  # noqa: BLE001 - archive errors are reported, not hidden
            archive_error = f"{type(exc).__name__}: {exc}"
            log_line(f"archive error: {archive_error}")
        ok_count = sum(1 for v in (cycle.get("endpoints") or {}).values() if isinstance(v, dict) and v.get("ok"))
        return {
            "row_id": row_id,
            "inserted": inserted,
            "completed_at": cycle.get("cycle_completed_at"),
            "endpoints_ok": ok_count,
            "endpoints_total": len(cycle.get("endpoints") or {}),
            "rebuild": rebuild,
            "archive": archive_summary,
            "archive_error": archive_error,
        }
    finally:
        conn.close()


def collector_loop(
    root: Path,
    configs: list[dict[str, Any]],
    stop_event: threading.Event,
    poll_fn: Callable[[], dict[str, Any]] | None = None,
    on_cycle: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """Wait for :15/:45 UTC slots, ingest a live cycle, rebuild, repeat."""
    poll_fn = poll_fn or providers.fetch_cycle
    root = Path(root)
    while not stop_event.is_set():
        now_dt = now_utc()
        slot = next_poll_slot(now_dt, lead_seconds=4.0)
        wait_seconds = max(0.0, (slot - now_dt).total_seconds())
        if stop_event.wait(wait_seconds):
            break
        if stop_event.is_set():
            break
        try:
            cycle = poll_fn()
            summary = collect_once(root, configs, cycle=cycle)
            message = (
                f"live poll {summary['completed_at']} | endpoints {summary['endpoints_ok']}/{summary['endpoints_total']} | "
                f"{'inserted' if summary['inserted'] else 'duplicate'} | valid snapshots {summary['rebuild']['valid_snapshots']}"
            )
            log_line(message)
            if on_cycle:
                on_cycle(summary)
        except Exception as exc:  # noqa: BLE001 - collector must keep running and log failures
            log_line(f"collector error: {type(exc).__name__}: {exc}")
    log_line("collector stopped")
