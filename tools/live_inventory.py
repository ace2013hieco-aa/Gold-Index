"""Read-only aggregate inventory of stored LIVE Gold-API observations.

Usage:
  python tools/live_inventory.py [--db runtime/live.sqlite3]
      [--cutoff 2026-12-25T15:04:21.576181Z] [--max-source-age 90]
      [--gap-threshold 120] [--usable-threshold 120] [--details 1D] [--json]

The tool reads ``raw_cycles`` from a local SQLite store in SQLite read-only
URI mode (``mode=ro``) with ``PRAGMA query_only = ON``. Before selecting any
rows it reads the database's own ``meta`` table and requires the stored
``meta.mode`` value to be exactly ``LIVE``. The supplied filename/path is
never trusted: a database labelled ``SIMULATED``, missing ``meta.mode``,
missing the ``meta`` table, or carrying any malformed/unknown mode value is
rejected fail-closed with an explicit error and no report. The tool never
initializes, migrates, repairs or modifies the supplied database.

For an admitted LIVE database it filters cycles to the requested cutoff (or
the latest stored cycle when omitted), validates the ``gold_usd`` endpoint
(``https://api.gold-api.com/price/XAU``) using the project's existing
freshness/skew convention, groups accepted observations into real UTC buckets
for 5m/15m/1h/4h/1D, and prints **aggregate metadata only**: counts, coverage
ratios, gap statistics and timestamps. It never prints or writes prices, never
modifies the database and never creates a missing database.

Definitions (also printed in the JSON ``policy`` block):
  * Accepted observation: cycle endpoint ``gold_usd`` present with ``ok=true``,
    payload object with ``symbol == "XAU"`` and ``currency == "USD"``, finite
    positive numeric ``price``, parseable ``updatedAt`` no more than the future
    skew tolerance (5 s) after ``cycle_completed_at`` and no older than
    ``--max-source-age`` (default 90 s, matching the existing model config).
  * Duplicate handling: accepted observations are deduplicated by exact source
    ``updatedAt``; only the earliest by (cycle_completed_at, id) is kept so
    repeated polls of an unchanged upstream price cannot inflate coverage.
  * Observation time: ``cycle_completed_at`` (availability time), never the
    provider ``updatedAt``, for gaps and bucket assignment.
  * Coverage: each bucket of ``interval`` seconds has ``interval / 30`` nominal
    30-second slots. A slot counts only if at least one accepted unique
    observation is available in it; coverage = occupied slots / nominal slots
    (bounded 0..1). Sample counts are reported separately.
  * Complete bucket: time-closed at the cutoff (``bucket_end <= cutoff``) and
    every nominal 30-second slot occupied. No forward-fill or interpolation.
  * Usable data time: sum of consecutive accepted-observation intervals whose
    duration is <= the usable threshold (default 120 s, matching the existing
    ``max_gap_seconds`` quality rule); longer gaps contribute zero.

Exit codes: 0 on success, 2 on usage, mode-isolation or data-access errors
(including a missing database, a non-LIVE/missing/invalid stored mode, or
read errors, which are reported explicitly and never fabricated). No report is
printed on failure.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gsi.timeutil import FUTURE_SKEW_TOLERANCE_SECONDS, format_utc, parse_utc  # noqa: E402

SCHEMA_VERSION = "gsi.live-inventory/0.1"
DEFAULT_DB = ROOT / "runtime" / "live.sqlite3"
CADENCE_SECONDS = 30
DEFAULT_MAX_SOURCE_AGE_SECONDS = 90.0
DEFAULT_GAP_THRESHOLD_SECONDS = 120.0
DEFAULT_USABLE_THRESHOLD_SECONDS = 120.0
USABLE_THRESHOLDS = (60.0, 90.0, 120.0, 180.0, 300.0)
TIMEFRAMES: dict[str, int] = {
    "5m": 5 * 60,
    "15m": 15 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "1D": 24 * 60 * 60,
}
GOLD_ENDPOINT_KEY = "gold_usd"
GOLD_ENDPOINT_URL = "https://api.gold-api.com/price/XAU"
EXPECTED_SYMBOL = "XAU"
EXPECTED_CURRENCY = "USD"
EXPECTED_STORED_MODE = "LIVE"
GAP_BIN_UPPER_BOUNDS: tuple[float | None, ...] = (30.0, 60.0, 90.0, 120.0, 180.0, 300.0, 900.0, 3600.0, None)
REJECTION_REASONS = (
    "invalid_cycle_payload",
    "endpoint_missing",
    "endpoint_failed",
    "payload_not_object",
    "symbol_mismatch",
    "currency_mismatch",
    "invalid_price",
    "invalid_updated_at",
    "future_timestamp",
    "stale_source",
    "duplicate_source_timestamp",
)

UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


class InventoryError(RuntimeError):
    """Raised when the store cannot be read or inventory inputs are invalid."""


def _r(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _epoch_us(dt: datetime) -> int:
    return (dt - _EPOCH) // _MICROSECOND


def _from_epoch_us(value: int) -> datetime:
    return _EPOCH + timedelta(microseconds=value)


def percentile(sorted_values: list[float], p: float) -> float | None:
    """Linear-interpolation percentile with rank = (n - 1) * p."""
    if not sorted_values:
        return None
    if not 0.0 <= p <= 1.0:
        raise ValueError("percentile p must be in [0, 1]")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (len(sorted_values) - 1) * float(p)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(sorted_values[lower])
    weight = rank - lower
    return float(sorted_values[lower]) * (1.0 - weight) + float(sorted_values[upper]) * weight


def summarize(values: Iterable[float]) -> dict[str, Any]:
    data = sorted(float(v) for v in values)
    if not data:
        return {
            "count": 0,
            "min": None,
            "median": None,
            "mean": None,
            "p95": None,
            "max": None,
        }
    return {
        "count": len(data),
        "min": _r(data[0]),
        "median": _r(statistics.median(data)),
        "mean": _r(sum(data) / len(data)),
        "p95": _r(percentile(data, 0.95)),
        "max": _r(data[-1]),
    }


def gap_distribution(gaps: Iterable[float]) -> list[dict[str, Any]]:
    """Full gap distribution over fixed bins; counts sum to the gap count."""
    values = list(gaps)
    bins: list[dict[str, Any]] = []
    lower: float | None = None
    for upper in GAP_BIN_UPPER_BOUNDS:
        if lower is None:
            label = f"<= {upper:g}s"
            count = sum(1 for g in values if g <= upper)
        elif upper is None:
            label = f"> {lower:g}s"
            count = sum(1 for g in values if g > lower)
        else:
            label = f"({lower:g}, {upper:g}]s"
            count = sum(1 for g in values if lower < g <= upper)
        bins.append({"label": label, "lower_exclusive": lower, "upper_inclusive": upper, "count": count})
        lower = upper
    return bins


def _gap_list_entry(a: datetime, b: datetime) -> dict[str, Any]:
    return {
        "from_utc": format_utc(a),
        "to_utc": format_utc(b),
        "seconds": _r((b - a).total_seconds()),
    }


def validate_stored_mode(value: Any) -> str:
    """Return ``LIVE`` only when stored ``meta.mode`` is exactly ``LIVE``.

    Pure, fail-closed validation used by the read-only database loader.
    ``SIMULATED``, missing/None, wrong case, whitespace, non-string and any
    unknown/malformed value raise ``InventoryError``. The filename/path or a
    caller's claim is never considered.
    """
    if isinstance(value, str) and value == EXPECTED_STORED_MODE:
        return EXPECTED_STORED_MODE
    if isinstance(value, str) and value == "SIMULATED":
        raise InventoryError(
            "refusing live inventory: database stored meta.mode is 'SIMULATED' "
            "(only exact stored mode 'LIVE' is accepted; filename/path is not trusted)"
        )
    if value is None:
        raise InventoryError(
            "refusing live inventory: database stored meta.mode is missing/empty "
            "(only exact stored mode 'LIVE' is accepted; filename/path is not trusted)"
        )
    raise InventoryError(
        "refusing live inventory: database stored meta.mode is invalid/unrecognized: "
        f"{value!r} (only exact stored mode 'LIVE' is accepted; filename/path is not trusted)"
    )


def _parse_price(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        return None
    return x


def evaluate_cycle(
    cycle: dict[str, Any],
    *,
    max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
    future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
) -> dict[str, Any]:
    """Validate one stored cycle's ``gold_usd`` endpoint.

    Returns a dict with ``reason`` (None when valid), ``completed_at``,
    ``updated_at`` and ``source_age_seconds``. The price is validated but never
    included in the returned metadata used by the inventory report.
    """
    completed_at = parse_utc(cycle["completed_at"])
    payload = cycle.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        return {"reason": "invalid_cycle_payload", "completed_at": completed_at}
    endpoints = payload.get("endpoints")
    if not isinstance(endpoints, dict) or GOLD_ENDPOINT_KEY not in endpoints:
        return {"reason": "endpoint_missing", "completed_at": completed_at}
    entry = endpoints.get(GOLD_ENDPOINT_KEY)
    if not isinstance(entry, dict):
        return {"reason": "endpoint_missing", "completed_at": completed_at}
    if entry.get("ok") is not True:
        return {"reason": "endpoint_failed", "completed_at": completed_at}
    body = entry.get("payload")
    if not isinstance(body, dict):
        return {"reason": "payload_not_object", "completed_at": completed_at}
    if body.get("symbol") != EXPECTED_SYMBOL:
        return {"reason": "symbol_mismatch", "completed_at": completed_at}
    if body.get("currency") != EXPECTED_CURRENCY:
        return {"reason": "currency_mismatch", "completed_at": completed_at}
    if _parse_price(body.get("price")) is None:
        return {"reason": "invalid_price", "completed_at": completed_at}
    raw_updated_at = body.get("updatedAt")
    try:
        updated_at = parse_utc(raw_updated_at)
    except Exception:  # noqa: BLE001 - any unparseable provider timestamp is invalid
        return {"reason": "invalid_updated_at", "completed_at": completed_at}
    age = (completed_at - updated_at).total_seconds()
    if age < -float(future_tolerance_seconds):
        return {
            "reason": "future_timestamp",
            "completed_at": completed_at,
            "updated_at": updated_at,
            "source_age_seconds": age,
        }
    if age > float(max_source_age_seconds):
        return {
            "reason": "stale_source",
            "completed_at": completed_at,
            "updated_at": updated_at,
            "source_age_seconds": age,
        }
    return {
        "reason": None,
        "completed_at": completed_at,
        "updated_at": updated_at,
        "source_age_seconds": age,
    }


def _bucket_analysis(
    observations: list[dict[str, Any]],
    timeframe: str,
    interval_seconds: int,
    cutoff: datetime,
    *,
    cadence_seconds: int,
    gap_threshold_seconds: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    nominal_samples = interval_seconds // cadence_seconds
    if interval_seconds % cadence_seconds != 0 or nominal_samples < 1:
        raise InventoryError(f"timeframe {timeframe!r} interval is not aligned to cadence")
    interval_us = interval_seconds * 1_000_000
    slot_us = cadence_seconds * 1_000_000
    cutoff_us = _epoch_us(cutoff)

    buckets: dict[int, dict[str, Any]] = {}
    for obs in observations:
        obs_us = _epoch_us(obs["completed_at"])
        bucket_start_us = (obs_us // interval_us) * interval_us
        bucket = buckets.get(bucket_start_us)
        if bucket is None:
            bucket = {
                "bucket_start_us": bucket_start_us,
                "times_us": [],
                "slots": set(),
            }
            buckets[bucket_start_us] = bucket
        bucket["times_us"].append(obs_us)
        bucket["slots"].add((obs_us - bucket_start_us) // slot_us)

    details: list[dict[str, Any]] = []
    sample_counts: list[float] = []
    occupied_counts: list[float] = []
    coverage_ratios: list[float] = []
    sample_ratios: list[float] = []
    max_internal_gaps: list[float] = []
    closed_buckets = 0
    forming_buckets = 0
    complete_buckets = 0
    incomplete_closed_buckets = 0
    buckets_with_gap_gt_threshold = 0

    for bucket_start_us in sorted(buckets):
        bucket = buckets[bucket_start_us]
        bucket_start = _from_epoch_us(bucket_start_us)
        bucket_end = bucket_start + timedelta(seconds=interval_seconds)
        bucket_end_us = bucket_start_us + interval_us
        times = sorted(bucket["times_us"])
        sample_count = len(times)
        occupied_slots = len(bucket["slots"])
        coverage_ratio = occupied_slots / nominal_samples
        sample_ratio = sample_count / nominal_samples
        internal_gaps = [
            (times[i] - times[i - 1]) / 1_000_000.0 for i in range(1, len(times))
        ]
        max_internal_gap = max(internal_gaps) if internal_gaps else 0.0
        start_gap = (times[0] - bucket_start_us) / 1_000_000.0
        end_gap = (bucket_end_us - times[-1]) / 1_000_000.0
        time_closed = bucket_end_us <= cutoff_us
        forming = not time_closed
        complete = time_closed and occupied_slots == nominal_samples
        if time_closed:
            closed_buckets += 1
            if not complete:
                incomplete_closed_buckets += 1
        else:
            forming_buckets += 1
        if complete:
            complete_buckets += 1
        if max_internal_gap > gap_threshold_seconds:
            buckets_with_gap_gt_threshold += 1

        sample_counts.append(float(sample_count))
        occupied_counts.append(float(occupied_slots))
        coverage_ratios.append(coverage_ratio)
        sample_ratios.append(sample_ratio)
        max_internal_gaps.append(max_internal_gap)

        details.append(
            {
                "bucket_start_utc": format_utc(bucket_start),
                "bucket_end_utc": format_utc(bucket_end),
                "sample_count": sample_count,
                "occupied_slots": occupied_slots,
                "nominal_samples": nominal_samples,
                "coverage_ratio": _r(coverage_ratio),
                "sample_to_nominal_ratio": _r(sample_ratio),
                "missing_slots": nominal_samples - occupied_slots,
                "time_closed": time_closed,
                "forming": forming,
                "complete": complete,
                "max_internal_gap_seconds": _r(max_internal_gap),
                "start_gap_seconds": _r(start_gap),
                "end_gap_seconds": _r(end_gap),
            }
        )

    summary = {
        "interval_seconds": interval_seconds,
        "nominal_samples": nominal_samples,
        "buckets_observed": len(details),
        "closed_buckets": closed_buckets,
        "forming_buckets": forming_buckets,
        "complete_buckets": complete_buckets,
        "incomplete_closed_buckets": incomplete_closed_buckets,
        "partial_buckets": len(details) - complete_buckets,
        "sample_count": summarize(sample_counts),
        "occupied_slots": summarize(occupied_counts),
        "coverage_ratio": summarize(coverage_ratios),
        "sample_to_nominal_ratio": summarize(sample_ratios),
        "max_internal_gap_seconds": summarize(max_internal_gaps),
        "buckets_with_internal_gap_gt_threshold": buckets_with_gap_gt_threshold,
    }
    return summary, details


def analyze_cycles(
    cycles: list[dict[str, Any]],
    *,
    cutoff: str | datetime | None = None,
    cutoff_source: str = "max_completed_at",
    max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
    future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
    gap_threshold_seconds: float = DEFAULT_GAP_THRESHOLD_SECONDS,
    usable_threshold_seconds: float = DEFAULT_USABLE_THRESHOLD_SECONDS,
    cadence_seconds: int = CADENCE_SECONDS,
    detail_timeframes: Iterable[str] = ("1D",),
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the aggregate inventory report from in-memory cycle rows."""
    if cadence_seconds <= 0:
        raise InventoryError("cadence_seconds must be positive")
    if max_source_age_seconds < 0:
        raise InventoryError("max_source_age_seconds must be non-negative")
    if gap_threshold_seconds < 0 or usable_threshold_seconds < 0:
        raise InventoryError("thresholds must be non-negative")
    detail_set = set(detail_timeframes)
    unknown_timeframes = detail_set - set(TIMEFRAMES)
    if unknown_timeframes:
        raise InventoryError(f"unknown detail timeframes: {sorted(unknown_timeframes)}")

    parsed_cycles: list[dict[str, Any]] = []
    for row in cycles:
        try:
            completed_at = parse_utc(row["completed_at"])
        except Exception as exc:  # noqa: BLE001
            raise InventoryError(
                f"stored cycle id={row.get('id')!r} has invalid completed_at: {row.get('completed_at')!r}"
            ) from exc
        parsed_cycles.append(
            {
                "id": row.get("id"),
                "completed_at": completed_at,
                "raw_completed_at": row["completed_at"],
                "payload": row.get("payload"),
            }
        )
    if not parsed_cycles:
        raise InventoryError("no stored raw cycles to inventory")
    parsed_cycles.sort(key=lambda c: (c["completed_at"], c["id"] if c["id"] is not None else -1))

    if cutoff is None:
        cutoff_dt = parsed_cycles[-1]["completed_at"]
        cutoff_source = "max_completed_at"
    else:
        try:
            cutoff_dt = parse_utc(cutoff)
        except Exception as exc:  # noqa: BLE001
            raise InventoryError(f"invalid cutoff timestamp: {cutoff!r}") from exc
    in_scope = [c for c in parsed_cycles if c["completed_at"] <= cutoff_dt]
    excluded = len(parsed_cycles) - len(in_scope)
    if not in_scope:
        raise InventoryError(f"no stored raw cycles at or before cutoff {format_utc(cutoff_dt)}")

    first_cycle = in_scope[0]["completed_at"]
    last_cycle = in_scope[-1]["completed_at"]
    elapsed_seconds = (last_cycle - first_cycle).total_seconds()

    rejection_counts: dict[str, int] = {code: 0 for code in REJECTION_REASONS}
    per_day_cycles: dict[str, dict[str, int]] = {}
    accepted_candidates: list[dict[str, Any]] = []
    seen_source_timestamps: set[datetime] = set()
    unique_accepted: list[dict[str, Any]] = []
    source_ages: list[float] = []

    for cycle in in_scope:
        day = cycle["completed_at"].date().isoformat()
        day_counts = per_day_cycles.setdefault(
            day, {"cycles": 0, "accepted_observations": 0, "rejected_cycles": 0}
        )
        day_counts["cycles"] += 1
        evaluation = evaluate_cycle(
            cycle,
            max_source_age_seconds=max_source_age_seconds,
            future_tolerance_seconds=future_tolerance_seconds,
        )
        reason = evaluation["reason"]
        if reason is None:
            accepted_candidates.append(
                {
                    "completed_at": evaluation["completed_at"],
                    "updated_at": evaluation["updated_at"],
                    "source_age_seconds": evaluation["source_age_seconds"],
                }
            )
            if evaluation["updated_at"] in seen_source_timestamps:
                reason = "duplicate_source_timestamp"
            else:
                seen_source_timestamps.add(evaluation["updated_at"])
                unique_accepted.append(accepted_candidates[-1])
                source_ages.append(evaluation["source_age_seconds"])
                day_counts["accepted_observations"] += 1
        if reason is not None:
            rejection_counts[reason] = rejection_counts.get(reason, 0) + 1
            day_counts["rejected_cycles"] += 1

    duplicates_removed = rejection_counts["duplicate_source_timestamp"]
    accepted_before_dedupe = len(accepted_candidates)

    # Gaps between all stored cycles in scope.
    cycle_times = [c["completed_at"] for c in in_scope]
    cycle_gaps = [
        (cycle_times[i] - cycle_times[i - 1]).total_seconds() for i in range(1, len(cycle_times))
    ]
    cycle_gap_list = [
        _gap_list_entry(cycle_times[i - 1], cycle_times[i]) for i in range(1, len(cycle_times))
    ]
    cycle_gaps_gt = [
        entry for entry in cycle_gap_list if entry["seconds"] is not None and entry["seconds"] > gap_threshold_seconds
    ]

    # Gaps between unique accepted observations (availability time).
    accepted_times = [o["completed_at"] for o in unique_accepted]
    accepted_gaps = [
        (accepted_times[i] - accepted_times[i - 1]).total_seconds()
        for i in range(1, len(accepted_times))
    ]
    accepted_gap_list = [
        _gap_list_entry(accepted_times[i - 1], accepted_times[i])
        for i in range(1, len(accepted_times))
    ]
    accepted_gaps_gt = [
        entry
        for entry in accepted_gap_list
        if entry["seconds"] is not None and entry["seconds"] > gap_threshold_seconds
    ]

    # Per-UTC-day rows over the covered span (including zero-cycle days).
    per_utc_day: list[dict[str, Any]] = []
    day_date = first_cycle.date()
    last_date = last_cycle.date()
    while day_date <= last_date:
        day_start = datetime(day_date.year, day_date.month, day_date.day, tzinfo=UTC)
        day_end = day_start + timedelta(days=1)
        overlap_start = max(first_cycle, day_start)
        overlap_end = min(last_cycle, day_end)
        overlap_seconds = max(0.0, (overlap_end - overlap_start).total_seconds())
        counts = per_day_cycles.get(
            day_date.isoformat(),
            {"cycles": 0, "accepted_observations": 0, "rejected_cycles": 0},
        )
        per_utc_day.append(
            {
                "date": day_date.isoformat(),
                "cycles": counts["cycles"],
                "accepted_observations": counts["accepted_observations"],
                "rejected_cycles": counts["rejected_cycles"],
                "overlap_seconds": _r(overlap_seconds),
                "nominal_slots": _r(overlap_seconds / cadence_seconds),
                "full_day_nominal_slots": _r(86400.0 / cadence_seconds),
            }
        )
        day_date += timedelta(days=1)

    nominal_slots_total = elapsed_seconds / cadence_seconds

    # Usable-data time estimates under several continuity thresholds.
    by_threshold: dict[str, dict[str, Any]] = {}
    threshold_values = sorted(set(float(t) for t in (*USABLE_THRESHOLDS, float(usable_threshold_seconds))))
    accepted_span_seconds = (
        (accepted_times[-1] - accepted_times[0]).total_seconds() if len(accepted_times) >= 2 else 0.0
    )
    for threshold in threshold_values:
        usable = sum(g for g in accepted_gaps if g <= threshold)
        excluded_gap = sum(g for g in accepted_gaps if g > threshold)
        by_threshold[f"{threshold:g}"] = {
            "threshold_seconds": _r(threshold),
            "usable_seconds": _r(usable),
            "usable_hours": _r(usable / 3600.0),
            "usable_fraction_of_accepted_span": _r(usable / accepted_span_seconds)
            if accepted_span_seconds > 0
            else 0.0,
            "excluded_gap_seconds": _r(excluded_gap),
            "excluded_gap_count": sum(1 for g in accepted_gaps if g > threshold),
        }
    primary_threshold = by_threshold[f"{float(usable_threshold_seconds):g}"]
    usable_data = {
        "definition": (
            "Sum of consecutive accepted-observation intervals <= threshold; "
            "longer intervals contribute zero. Not nominal slots, not calendar time, "
            "not a price-series or trading-time measure."
        ),
        "threshold_seconds": _r(float(usable_threshold_seconds)),
        "usable_seconds": primary_threshold["usable_seconds"],
        "usable_hours": primary_threshold["usable_hours"],
        "usable_fraction_of_accepted_span": primary_threshold["usable_fraction_of_accepted_span"],
        "accepted_span_seconds": _r(accepted_span_seconds),
        "excluded_gap_seconds": primary_threshold["excluded_gap_seconds"],
        "excluded_gap_count": primary_threshold["excluded_gap_count"],
        "by_threshold": by_threshold,
    }

    # Bucket analyses per timeframe.
    timeframes_out: dict[str, dict[str, Any]] = {}
    details_by_timeframe: dict[str, list[dict[str, Any]]] = {}
    for timeframe, interval_seconds in TIMEFRAMES.items():
        summary, details = _bucket_analysis(
            unique_accepted,
            timeframe,
            interval_seconds,
            cutoff_dt,
            cadence_seconds=cadence_seconds,
            gap_threshold_seconds=gap_threshold_seconds,
        )
        timeframes_out[timeframe] = summary
        details_by_timeframe[timeframe] = details
        if timeframe in detail_set:
            timeframes_out[timeframe]["buckets"] = details

    # UTC dates inside the span with no accepted observation at all.
    dates_in_span: list[str] = []
    cursor = first_cycle.date()
    while cursor <= last_date:
        dates_in_span.append(cursor.isoformat())
        cursor += timedelta(days=1)
    observed_dates = {t.date().isoformat() for t in accepted_times}
    missing_dates = [d for d in dates_in_span if d not in observed_dates]
    daily_summary = timeframes_out["1D"]
    daily_details = details_by_timeframe["1D"]
    # Include any fully missing UTC day as an incomplete daily bucket for the
    # completeness conclusion (it is intentionally not added to observed
    # bucket counts, which report only buckets with accepted observations).
    complete_daily_starts = [
        d["bucket_start_utc"] for d in daily_details if d["complete"]
    ]
    daily_completeness = {
        "complete_daily_candles": len(complete_daily_starts),
        "complete_daily_bucket_starts": complete_daily_starts,
        "observed_daily_buckets": daily_summary["buckets_observed"],
        "closed_daily_buckets": daily_summary["closed_buckets"],
        "forming_daily_buckets": daily_summary["forming_buckets"],
        "incomplete_closed_daily_buckets": daily_summary["incomplete_closed_buckets"],
        "utc_dates_in_span": dates_in_span,
        "utc_dates_without_any_observation": missing_dates,
        "criterion": (
            "A daily candle is genuinely complete only when its UTC bucket is time-closed "
            "at the cutoff and all 2,880 nominal 30-second slots are occupied by accepted "
            "unique observations; missing dates never become candles."
        ),
    }
    if complete_daily_starts:
        daily_completeness["conclusion"] = (
            f"{len(complete_daily_starts)} genuinely complete UTC daily candle(s) observed."
        )
    else:
        daily_completeness["conclusion"] = (
            "0 genuinely complete UTC daily candles: "
            f"{daily_summary['buckets_observed']} day bucket(s) observed with accepted samples "
            f"({daily_summary['closed_buckets']} closed but incomplete, "
            f"{daily_summary['forming_buckets']} forming at cutoff)"
            + (
                f"; {len(missing_dates)} UTC date(s) in span have no accepted observation"
                if missing_dates
                else ""
            )
            + "."
        )

    generated = generated_at or datetime.now(UTC)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": format_utc(generated),
        "aggregate_only": True,
        "contains_raw_prices": False,
        "read_only_source": True,
        "cutoff": {
            "utc": format_utc(cutoff_dt),
            "source": cutoff_source,
            "cycles_after_cutoff_excluded": excluded,
        },
        "policy": {
            "required_stored_mode": EXPECTED_STORED_MODE,
            "stored_mode_source": "meta.mode",
            "mode_validation": (
                "database's own stored meta.mode must be exactly 'LIVE'; "
                "filename/path is not trusted; reject SIMULATED/missing/invalid"
            ),
            "endpoint_key": GOLD_ENDPOINT_KEY,
            "endpoint_url": GOLD_ENDPOINT_URL,
            "expected_symbol": EXPECTED_SYMBOL,
            "expected_currency": EXPECTED_CURRENCY,
            "require_endpoint_ok": True,
            "price_rule": "JSON number, finite and > 0",
            "max_source_age_seconds": _r(float(max_source_age_seconds)),
            "future_tolerance_seconds": _r(float(future_tolerance_seconds)),
            "source_age_rule": (
                "source_age = cycle_completed_at - updatedAt; accept when "
                "-future_tolerance <= source_age <= max_source_age_seconds"
            ),
            "observation_time_field": "cycle_completed_at",
            "source_timestamp_field": "updatedAt",
            "duplicate_source_timestamp_rule": (
                "deduplicate accepted observations by exact updatedAt; keep the earliest "
                "by (cycle_completed_at, id); duplicates are rejected, not merged"
            ),
            "bucket_alignment": "UTC epoch-aligned floor of cycle_completed_at",
            "cadence_seconds": cadence_seconds,
            "gap_threshold_seconds": _r(float(gap_threshold_seconds)),
            "usable_threshold_seconds": _r(float(usable_threshold_seconds)),
            "gap_percentile_method": "linear interpolation, rank = (n - 1) * p",
            "coverage_rule": (
                "occupied 30-second nominal slots / (interval_seconds / cadence_seconds); "
                "a slot counts once when at least one accepted unique observation is in it"
            ),
            "complete_bucket_rule": (
                "bucket_end <= cutoff and occupied_slots == nominal_samples; "
                "never forward-filled or interpolated"
            ),
            "timeframes": list(TIMEFRAMES),
            "timeframe_intervals_seconds": dict(TIMEFRAMES),
            "nominal_samples_by_timeframe": {
                tf: interval // cadence_seconds for tf, interval in TIMEFRAMES.items()
            },
            "no_forward_fill_or_interpolation": True,
        },
        "cycles": {
            "total_in_scope": len(in_scope),
            "first_completed_at_utc": format_utc(first_cycle),
            "last_completed_at_utc": format_utc(last_cycle),
            "elapsed_seconds": _r(elapsed_seconds),
            "elapsed_hours": _r(elapsed_seconds / 3600.0),
            "elapsed_days": _r(elapsed_seconds / 86400.0),
            "utc_dates_touched": [d["date"] for d in per_utc_day if d["cycles"] > 0],
            "utc_date_count": sum(1 for d in per_utc_day if d["cycles"] > 0),
            "nominal_slots_total": _r(nominal_slots_total),
            "per_utc_day": per_utc_day,
        },
        "observations": {
            "accepted_before_dedupe": accepted_before_dedupe,
            "duplicates_removed": duplicates_removed,
            "unique_accepted": len(unique_accepted),
            "rejected_cycles": sum(rejection_counts.values()),
            "rejection_reasons": rejection_counts,
            "first_accepted_utc": format_utc(accepted_times[0]) if accepted_times else None,
            "last_accepted_utc": format_utc(accepted_times[-1]) if accepted_times else None,
            "accepted_span_seconds": _r(accepted_span_seconds),
            "distinct_source_timestamps": len(seen_source_timestamps),
            "source_age_seconds": summarize(source_ages),
            "updated_at_duplicates": duplicates_removed,
        },
        "cycle_gaps": {
            "count": len(cycle_gaps),
            "seconds": summarize(cycle_gaps),
            "distribution": gap_distribution(cycle_gaps),
            "greater_than_gap_threshold_count": len(cycle_gaps_gt),
            "greater_than_gap_threshold_intervals": cycle_gaps_gt,
        },
        "accepted_observation_gaps": {
            "count": len(accepted_gaps),
            "seconds": summarize(accepted_gaps),
            "distribution": gap_distribution(accepted_gaps),
            "greater_than_gap_threshold_count": len(accepted_gaps_gt),
            "greater_than_gap_threshold_intervals": accepted_gaps_gt,
        },
        "usable_data": usable_data,
        "timeframes": timeframes_out,
        "daily_completeness": daily_completeness,
    }


def load_live_cycles(db_path: str | Path) -> list[dict[str, Any]]:
    """Read raw_cycles from a LIVE SQLite store in read-only URI mode.

    Verifies the database's own stored ``meta.mode == 'LIVE'`` before any
    ``raw_cycles`` row is selected. Never creates, initializes, migrates,
    repairs or modifies a database.
    """
    path = Path(db_path)
    if not path.is_file():
        raise InventoryError(
            f"live SQLite database not found: {path} (no inventory computed; nothing fabricated)"
        )
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise InventoryError(f"cannot open SQLite database read-only: {path}: {exc}") from exc
    try:
        conn.execute("PRAGMA query_only = ON")
        try:
            meta_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
            ).fetchone()
        except sqlite3.Error as exc:
            raise InventoryError(
                f"cannot inspect metadata in SQLite database read-only: {path}: {exc}"
            ) from exc
        if meta_table is None:
            raise InventoryError(
                f"refusing live inventory: database has no meta table: {path} "
                "(only exact stored meta.mode 'LIVE' is accepted; filename/path is not trusted)"
            )
        try:
            mode_rows = conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchall()
        except sqlite3.Error as exc:
            raise InventoryError(
                f"cannot read meta.mode from SQLite database read-only: {path}: {exc}"
            ) from exc
        if not mode_rows:
            raise InventoryError(
                f"refusing live inventory: database meta.mode is missing: {path} "
                "(only exact stored mode 'LIVE' is accepted; filename/path is not trusted)"
            )
        if len(mode_rows) != 1:
            raise InventoryError(
                f"refusing live inventory: database meta.mode is malformed "
                f"({len(mode_rows)} rows): {path} "
                "(only exact stored mode 'LIVE' is accepted; filename/path is not trusted)"
            )
        try:
            validate_stored_mode(mode_rows[0][0])
        except InventoryError as exc:
            raise InventoryError(f"{exc} [database: {path}]") from exc
        try:
            rows = conn.execute(
                "SELECT id, completed_at, payload FROM raw_cycles ORDER BY completed_at ASC, id ASC"
            ).fetchall()
        except sqlite3.Error as exc:
            raise InventoryError(f"cannot read raw_cycles from {path}: {exc}") from exc
    finally:
        conn.close()
    cycles: list[dict[str, Any]] = []
    for row_id, completed_at, payload_text in rows:
        try:
            payload: Any = json.loads(payload_text)
        except (TypeError, ValueError):
            payload = None
        cycles.append({"id": row_id, "completed_at": completed_at, "payload": payload})
    return cycles


def build_report(
    db_path: str | Path,
    *,
    cutoff: str | datetime | None = None,
    max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
    future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
    gap_threshold_seconds: float = DEFAULT_GAP_THRESHOLD_SECONDS,
    usable_threshold_seconds: float = DEFAULT_USABLE_THRESHOLD_SECONDS,
    detail_timeframes: Iterable[str] = ("1D",),
) -> dict[str, Any]:
    cycles = load_live_cycles(db_path)
    report = analyze_cycles(
        cycles,
        cutoff=cutoff,
        cutoff_source="argument" if cutoff is not None else "max_completed_at",
        max_source_age_seconds=max_source_age_seconds,
        future_tolerance_seconds=future_tolerance_seconds,
        gap_threshold_seconds=gap_threshold_seconds,
        usable_threshold_seconds=usable_threshold_seconds,
        detail_timeframes=detail_timeframes,
    )
    report["source_database"] = {
        "path": str(db_path),
        "sqlite_uri_mode": "ro",
        "query_only": True,
        "stored_mode": EXPECTED_STORED_MODE,
        "stored_mode_source": "meta.mode",
    }
    return report


def format_text(report: dict[str, Any]) -> str:
    cycles = report["cycles"]
    obs = report["observations"]
    gaps = report["cycle_gaps"]
    usable = report["usable_data"]
    daily = report["daily_completeness"]
    lines = [
        "Live observation inventory (aggregate metadata only; no raw prices)",
        f"Database: {report.get('source_database', {}).get('path')} "
        f"(read-only; stored mode {report.get('source_database', {}).get('stored_mode')} from meta.mode)",
        f"Cutoff: {report['cutoff']['utc']} ({report['cutoff']['source']}; "
        f"{report['cutoff']['cycles_after_cutoff_excluded']} later cycle(s) excluded)",
        f"Cycles: {cycles['total_in_scope']} over {cycles['first_completed_at_utc']} .. {cycles['last_completed_at_utc']}",
        f"Elapsed: {cycles['elapsed_seconds']} s = {cycles['elapsed_hours']} h = {cycles['elapsed_days']} days "
        f"(UTC dates touched: {cycles['utc_date_count']})",
        f"Nominal 30s slots over elapsed span: {cycles['nominal_slots_total']}",
        "Per UTC day:",
    ]
    for day in cycles["per_utc_day"]:
        lines.append(
            f"  {day['date']}: cycles={day['cycles']} accepted={day['accepted_observations']} "
            f"rejected={day['rejected_cycles']} overlap_s={day['overlap_seconds']} "
            f"nominal_slots={day['nominal_slots']}"
        )
    lines.extend(
        [
            f"Observations: unique_accepted={obs['unique_accepted']} "
            f"(before dedupe {obs['accepted_before_dedupe']}, duplicates={obs['duplicates_removed']}), "
            f"rejected={obs['rejected_cycles']}",
            f"Observation rejection reasons: {obs['rejection_reasons']}",
            f"Source age seconds (n={obs['source_age_seconds']['count']}): "
            f"min={obs['source_age_seconds']['min']} median={obs['source_age_seconds']['median']} "
            f"mean={obs['source_age_seconds']['mean']} max={obs['source_age_seconds']['max']}",
            f"Cycle gaps (n={gaps['count']}): min={gaps['seconds']['min']} "
            f"median={gaps['seconds']['median']} mean={gaps['seconds']['mean']} "
            f"p95={gaps['seconds']['p95']} max={gaps['seconds']['max']} "
            f"(>{report['policy']['gap_threshold_seconds']:g}s: {gaps['greater_than_gap_threshold_count']})",
            "Gap distribution: "
            + ", ".join(f"{b['label']}={b['count']}" for b in gaps["distribution"]),
            f"Estimated usable data time (<={usable['threshold_seconds']:g}s continuity): "
            f"{usable['usable_seconds']} s = {usable['usable_hours']} h "
            f"(accepted span {usable['accepted_span_seconds']} s; excluded gaps "
            f"{usable['excluded_gap_count']})",
            "Timeframes (buckets observed / closed / forming / complete):",
        ]
    )
    for tf in TIMEFRAMES:
        t = report["timeframes"][tf]
        lines.append(
            f"  {tf}: buckets={t['buckets_observed']} closed={t['closed_buckets']} "
            f"forming={t['forming_buckets']} complete={t['complete_buckets']} "
            f"partial={t['partial_buckets']} "
            f"samples[min={t['sample_count']['min']} med={t['sample_count']['median']} "
            f"mean={t['sample_count']['mean']} max={t['sample_count']['max']}] "
            f"coverage[min={t['coverage_ratio']['min']} med={t['coverage_ratio']['median']} "
            f"mean={t['coverage_ratio']['mean']} max={t['coverage_ratio']['max']}]"
        )
    lines.append(f"Daily completeness: {daily['conclusion']}")
    lines.append(
        "Note: coverage counts occupied nominal 30s slots from unique accepted observations; "
        "missing slots are gaps, never filled."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only aggregate inventory of stored LIVE Gold-API observations "
            "(metadata only; requires stored meta.mode == 'LIVE', filename not trusted)"
        )
    )
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB),
        help=(
            "local SQLite store whose own stored meta.mode is exactly LIVE "
            f"(default: {DEFAULT_DB}; SIMULATED/invalid rejected)"
        ),
    )
    parser.add_argument(
        "--cutoff",
        default=None,
        help="UTC cutoff (default: latest stored cycle); later cycles are excluded",
    )
    parser.add_argument(
        "--max-source-age",
        type=float,
        default=DEFAULT_MAX_SOURCE_AGE_SECONDS,
        help="maximum source age in seconds (default: 90)",
    )
    parser.add_argument(
        "--gap-threshold",
        type=float,
        default=DEFAULT_GAP_THRESHOLD_SECONDS,
        help="gap warning threshold in seconds (default: 120)",
    )
    parser.add_argument(
        "--usable-threshold",
        type=float,
        default=DEFAULT_USABLE_THRESHOLD_SECONDS,
        help="continuity threshold in seconds for usable-data time (default: 120)",
    )
    parser.add_argument(
        "--details",
        default="1D",
        help="comma-separated timeframes to include per-bucket metadata for (default: 1D; use 'none' for none)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)
    details = [item.strip() for item in args.details.split(",") if item.strip()]
    if details == ["none"]:
        details = []
    try:
        report = build_report(
            args.db,
            cutoff=args.cutoff,
            max_source_age_seconds=args.max_source_age,
            gap_threshold_seconds=args.gap_threshold,
            usable_threshold_seconds=args.usable_threshold,
            detail_timeframes=details,
        )
    except InventoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
