"""Forward-outcome resolution for exploratory evidence.

Outcomes are simple gold returns from the snapshot observation to the first
stored observation at or after t + horizon. A future observation is used only
if it is at or after the target and within the config's resolution tolerance;
no interpolation, no pre-target observation and no gap filling are allowed.

Pending/unresolved semantics:
  * PENDING    target time has not yet been reached, or the tolerance window is
               still open (a qualifying future observation could still arrive).
  * RESOLVED   a qualifying future gold observation exists (its timestamp is in
               the past relative to the `now` passed to the resolver).
  * UNRESOLVED the tolerance window has closed without a qualifying tick; it is
               left unresolved rather than filled from a later observation.
"""
from __future__ import annotations

import bisect
from datetime import datetime, timedelta
from typing import Any

from . import db
from .timeutil import format_utc, is_future_beyond_tolerance, now_utc, parse_utc


def _clean(value: float | None, digits: int = 10) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def resolve_outcomes(conn, configs: list[dict[str, Any]], now: datetime | None = None) -> dict[str, int]:
    """Resolve mature forward outcomes and persist them. Idempotent.

    Resolved outcomes are frozen. Pending rows are re-evaluated as time passes;
    an unresolved row can still become resolved only if a qualifying backfill
    observation with timestamp in [target, target+tolerance] is later added.
    """
    now = parse_utc(now) if now is not None else now_utc()
    cfg_by_id = {cfg["config_id"]: cfg for cfg in configs}
    cycles = db.load_cycles(conn)
    normalized = db.load_normalized_cycles(conn) if cycles else []
    # Future-dated raw cycles (relative to `now`) are ignored, preventing any
    # look-ahead even if a caller supplies them.
    gold_times: list[datetime] = []
    gold_values: list[float] = []
    cycle_asset_values: dict[int, dict[str, float]] = {}
    for cyc in normalized:
        if is_future_beyond_tolerance(cyc["ts"], now):
            continue
        vals: dict[str, float] = {}
        for asset, obs in cyc["assets"].items():
            vals[asset] = float(obs["value"])
        cycle_asset_values[cyc["cycle_id"]] = vals
        g = cyc["assets"].get("gold_usd")
        if g is not None:
            gold_times.append(cyc["ts"])
            gold_values.append(float(g["value"]))

    snapshots = db.load_snapshots(conn, list(cfg_by_id.keys()))
    existing = db.outcomes_by_key(conn, list(cfg_by_id.keys()))
    existing_by_cycle: dict[tuple[str, int], dict[int, dict[str, Any]]] = {}
    for (cid, cycle_id, horizon), row in existing.items():
        existing_by_cycle.setdefault((cid, cycle_id), {})[horizon] = row

    rows_to_write: list[dict[str, Any]] = []
    counts = {"resolved_now": 0, "pending": 0, "unresolved": 0, "frozen_resolved": 0}

    for snap in snapshots:
        if not snap.get("_evaluated") or snap.get("smoothed_gsi") is None or snap.get("raw_gsi") is None:
            continue
        as_of = parse_utc(snap["as_of"])
        if is_future_beyond_tolerance(as_of, now):
            continue
        config_id = snap["config_id"]
        cfg = cfg_by_id.get(config_id)
        if not cfg:
            continue
        evidence = cfg["evidence"]
        horizons = [int(h) for h in evidence["horizons_minutes"]]
        tolerance = float(evidence["resolution_tolerance_seconds"])
        cycle_id = int(snap["_cycle_id"])
        entry_price = cycle_asset_values.get(cycle_id, {}).get(evidence.get("forward_price_asset", "gold_usd"))
        if entry_price is None:
            continue
        smoothed = float(snap["smoothed_gsi"])
        if smoothed > 50.0:
            prediction = "BULLISH"
        elif smoothed < 50.0:
            prediction = "BEARISH"
        else:
            prediction = "NEUTRAL"
        prior_for_snap = existing_by_cycle.get((config_id, cycle_id), {})

        for horizon in horizons:
            prior = prior_for_snap.get(horizon)
            if prior and prior.get("resolution_status") == "RESOLVED":
                counts["frozen_resolved"] += 1
                continue
            target = as_of + timedelta(minutes=horizon)
            out: dict[str, Any] = {
                "cycle_id": cycle_id,
                "config_id": config_id,
                "horizon_minutes": horizon,
                "target_ts": format_utc(target),
                "resolution_status": "PENDING",
                "resolved_ts": None,
                "entry_price": _clean(entry_price, 8),
                "exit_price": None,
                "forward_return": None,
                "prediction_direction": prediction,
                "outcome_direction": None,
                "directional_hit": None,
                "resolution_reason": None,
                "computed_at": format_utc(now),
            }

            if target > now:
                out["resolution_reason"] = "target_not_reached"
                counts["pending"] += 1
                _maybe_queue(rows_to_write, prior, out)
                continue

            # Candidate must be at or after target, at or before now, and
            # within tolerance. gold_times is sorted because cycles are sorted.
            pos = bisect.bisect_left(gold_times, target)
            candidate_ts = gold_times[pos] if pos < len(gold_times) else None
            candidate_val = gold_values[pos] if pos < len(gold_values) else None
            within_tolerance = (
                candidate_ts is not None
                and candidate_ts <= now
                and (candidate_ts - target).total_seconds() <= tolerance
            )
            if within_tolerance:
                fwd = candidate_val / entry_price - 1.0
                if fwd > 0:
                    outcome_dir = "UP"
                elif fwd < 0:
                    outcome_dir = "DOWN"
                else:
                    outcome_dir = "FLAT"
                if prediction == "NEUTRAL" or outcome_dir == "FLAT":
                    hit: int | None = None
                elif prediction == "BULLISH":
                    hit = 1 if outcome_dir == "UP" else 0
                else:
                    hit = 1 if outcome_dir == "DOWN" else 0
                out.update(
                    {
                        "resolution_status": "RESOLVED",
                        "resolved_ts": format_utc(candidate_ts),
                        "exit_price": _clean(candidate_val, 8),
                        "forward_return": _clean(fwd, 10),
                        "outcome_direction": outcome_dir,
                        "directional_hit": hit,
                        "resolution_reason": "first_future_observation_at_or_after_target",
                    }
                )
                counts["resolved_now"] += 1
            elif now <= target + timedelta(seconds=tolerance):
                # Target has passed but a tick inside the tolerance window
                # could still arrive. Do not call it unresolved yet.
                out["resolution_status"] = "PENDING"
                out["resolution_reason"] = "awaiting_tick_within_tolerance"
                counts["pending"] += 1
            else:
                out["resolution_status"] = "UNRESOLVED"
                out["resolution_reason"] = "no_observation_within_tolerance_after_target"
                counts["unresolved"] += 1
            _maybe_queue(rows_to_write, prior, out)

    if rows_to_write:
        db.upsert_outcomes(conn, rows_to_write)
        conn.commit()
    return counts


def _maybe_queue(
    rows_to_write: list[dict[str, Any]],
    prior: dict[str, Any] | None,
    out: dict[str, Any],
) -> None:
    """Queue an outcome write only when something other than the audit
    timestamp would change. This keeps unchanged pending rows from causing a
    commit (and a cache invalidation) on every read-triggered resolution."""
    if prior is not None:
        prior_horizon = int(prior["horizon_minutes"]) if prior.get("horizon_minutes") is not None else out["horizon_minutes"]
        same = prior_horizon == out["horizon_minutes"] and all(
            prior.get(k) == v for k, v in out.items() if k != "computed_at"
        )
        if same:
            return
    rows_to_write.append(out)
