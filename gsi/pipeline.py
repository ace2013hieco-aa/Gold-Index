"""Orchestration helpers shared by the CLI, collector and server."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import db
from .config import load_configs
from .engine import evaluate_all, validate_snapshot_invariants
from .outcomes import resolve_outcomes
from .timeutil import format_utc, now_utc, parse_utc


def load_project_configs(root: Path) -> list[dict[str, Any]]:
    return load_configs(Path(root) / "configs")


def rebuild_state(conn, configs: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """Re-evaluate all cycles from raw data, persist snapshots, resolve outcomes."""
    now_dt = parse_utc(now) if now is not None else now_utc()
    cycles = db.load_cycles(conn)
    evaluated = evaluate_all(cycles, configs, now=now_dt) if cycles else {cfg["config_id"]: [] for cfg in configs}
    all_snaps = [s for cfg in configs for s in evaluated.get(cfg["config_id"], [])]
    problems = validate_snapshot_invariants(all_snaps)
    if problems:
        raise RuntimeError("snapshot invariant failure: " + "; ".join(problems[:5]))
    persist_summary = db.persist_snapshots(conn, all_snaps)
    outcome_counts = resolve_outcomes(conn, configs, now=now_dt)
    return {
        "cycles": len(cycles),
        "snapshots_written": persist_summary["snapshots_written"],
        "outcomes_cleared": persist_summary["outcomes_cleared"],
        "valid_snapshots": sum(1 for s in all_snaps if s.get("evaluated")),
        "outcomes": outcome_counts,
    }


def rebuild_mode(conn, configs: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    return rebuild_state(conn, configs, now=now)


def mark_rebuild_meta(conn, now: datetime | None = None) -> None:
    db.set_meta(conn, "last_rebuild_utc", format_utc(parse_utc(now) if now is not None else datetime.now().astimezone()))
    conn.commit()
