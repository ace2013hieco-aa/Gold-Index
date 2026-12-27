"""Sample-derived OHLC candles from stored Gold-API last-price snapshots.

This module is pure and performs no I/O. It admits only the stored
``gold_usd`` endpoint payload (XAU/USD), rejects invalid/stale/future/duplicate
observations with explicit reason codes, and aggregates admitted unique
observations into UTC-aligned candles. Candles are SAMPLE-DERIVED from periodic
last-price snapshots: they are not exchange or broker OHLC, and volume is null.
Missing observations are never forward-filled, interpolated or invented.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from ..timeutil import FUTURE_SKEW_TOLERANCE_SECONDS, format_utc

UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)

CADENCE_SECONDS = 30
TIMEFRAMES: dict[str, int] = {
    "5m": 5 * 60,
    "15m": 15 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "1D": 24 * 60 * 60,
}
DEFAULT_MAX_SOURCE_AGE_SECONDS = 90.0
DEFAULT_GAP_THRESHOLD_SECONDS = 120.0
DEFAULT_LIMIT = 2000
MAX_LIMIT = 10000
SYMBOL = "XAUUSD"
GOLD_ENDPOINT_KEY = "gold_usd"
GOLD_ENDPOINT_URL = "https://api.gold-api.com/price/XAU"
EXPECTED_SYMBOL = "XAU"
EXPECTED_CURRENCY = "USD"
BAR_BASIS = "periodic_last_price_snapshots"
SOURCE_CLASS = "sample-derived"
SOURCE_ID = "gold-api.com:price/XAU"
SAMPLE_DERIVED_DISCLOSURE = (
    "SAMPLE-DERIVED OHLC from periodic last-price snapshots (~30 s polled); "
    "not exchange or broker OHLC; volume is not available"
)
REJECTION_REASONS: tuple[str, ...] = (
    "invalid_cycle_completed_at",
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
STATE_VALUES: tuple[str, ...] = (
    "AVAILABLE",
    "NO_DATA_IN_RANGE",
    "NO_VALID_OBSERVATIONS",
    "UNAVAILABLE",
)


def _r(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _epoch_us(dt: datetime) -> int:
    return (dt - _EPOCH) // _MICROSECOND


def _from_epoch_us(value: int) -> datetime:
    return _EPOCH + timedelta(microseconds=value)


def require_aware_utc(value: Any, *, field: str = "timestamp") -> datetime:
    """Return a timezone-aware datetime converted to UTC, or raise ValueError."""
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a timezone-aware datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include timezone information")
    return value.astimezone(UTC)


def parse_aware_timestamp(value: Any, *, field: str = "timestamp") -> datetime:
    """Parse an ISO-8601 timestamp that must carry an explicit timezone.

    Timezone-naive strings are rejected (unlike the permissive ``parse_utc``
    helper used for internal canonical storage fields).
    """
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string with timezone")
    text = value.strip()
    if not text:
        raise ValueError(f"{field} is empty")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} is not valid ISO-8601: {value!r}") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset or Z: {value!r}")
    return dt.astimezone(UTC)


def validate_timeframe(timeframe: Any) -> str:
    """Return one of the five supported timeframes, or raise ValueError."""
    if not isinstance(timeframe, str) or timeframe not in TIMEFRAMES:
        supported = ", ".join(TIMEFRAMES)
        raise ValueError(
            f"unsupported timeframe: {timeframe!r}; supported timeframes: {supported} "
            "(tick-based timeframes are not supported)"
        )
    return timeframe


def validate_price(value: Any) -> float | None:
    """Return a finite, strictly positive JSON-number price, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    price = float(value)
    if not math.isfinite(price) or price <= 0.0:
        return None
    return price


def _result(
    *,
    accepted: bool,
    reason: str | None,
    cycle_id: Any,
    completed_at: datetime | None = None,
    updated_at: datetime | None = None,
    price: float | None = None,
    source_age_seconds: float | None = None,
) -> dict[str, Any]:
    return {
        "accepted": accepted,
        "reason": reason,
        "cycle_id": cycle_id,
        "completed_at": completed_at,
        "updated_at": updated_at,
        "price": price,
        "source_age_seconds": source_age_seconds,
    }


def evaluate_cycle(
    cycle: dict[str, Any],
    *,
    max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
    future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
) -> dict[str, Any]:
    """Validate one stored cycle's ``gold_usd`` endpoint payload.

    Admission requires: ``ok is True``; JSON-object payload; payload
    ``symbol == "XAU"`` and ``currency == "USD"``; finite strictly positive
    numeric price; parseable timezone-aware ``updatedAt``; and
    ``-future_tolerance <= cycle_completed_at - updatedAt <= max_source_age``.
    The observation's availability time is ``cycle_completed_at``.
    """
    cycle_id = cycle.get("id")
    try:
        completed_at = parse_aware_timestamp(cycle.get("completed_at"), field="cycle completed_at")
    except ValueError:
        return _result(accepted=False, reason="invalid_cycle_completed_at", cycle_id=cycle_id)

    payload = cycle.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        return _result(accepted=False, reason="invalid_cycle_payload", cycle_id=cycle_id, completed_at=completed_at)
    endpoints = payload.get("endpoints")
    if not isinstance(endpoints, dict) or GOLD_ENDPOINT_KEY not in endpoints:
        return _result(accepted=False, reason="endpoint_missing", cycle_id=cycle_id, completed_at=completed_at)
    entry = endpoints.get(GOLD_ENDPOINT_KEY)
    if not isinstance(entry, dict):
        return _result(accepted=False, reason="endpoint_missing", cycle_id=cycle_id, completed_at=completed_at)
    if entry.get("ok") is not True:
        return _result(accepted=False, reason="endpoint_failed", cycle_id=cycle_id, completed_at=completed_at)
    body = entry.get("payload")
    if not isinstance(body, dict):
        return _result(accepted=False, reason="payload_not_object", cycle_id=cycle_id, completed_at=completed_at)
    if body.get("symbol") != EXPECTED_SYMBOL:
        return _result(accepted=False, reason="symbol_mismatch", cycle_id=cycle_id, completed_at=completed_at)
    if body.get("currency") != EXPECTED_CURRENCY:
        return _result(accepted=False, reason="currency_mismatch", cycle_id=cycle_id, completed_at=completed_at)
    price = validate_price(body.get("price"))
    if price is None:
        return _result(accepted=False, reason="invalid_price", cycle_id=cycle_id, completed_at=completed_at)
    try:
        updated_at = parse_aware_timestamp(body.get("updatedAt"), field="updatedAt")
    except ValueError:
        return _result(accepted=False, reason="invalid_updated_at", cycle_id=cycle_id, completed_at=completed_at)
    age = (completed_at - updated_at).total_seconds()
    if age < -float(future_tolerance_seconds):
        return _result(
            accepted=False,
            reason="future_timestamp",
            cycle_id=cycle_id,
            completed_at=completed_at,
            updated_at=updated_at,
            source_age_seconds=age,
        )
    if age > float(max_source_age_seconds):
        return _result(
            accepted=False,
            reason="stale_source",
            cycle_id=cycle_id,
            completed_at=completed_at,
            updated_at=updated_at,
            source_age_seconds=age,
        )
    return _result(
        accepted=True,
        reason=None,
        cycle_id=cycle_id,
        completed_at=completed_at,
        updated_at=updated_at,
        price=price,
        source_age_seconds=age,
    )


def admit_observations(
    cycles: Iterable[dict[str, Any]],
    *,
    cutoff: datetime,
    max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
    future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
    provenance: str = "LIVE_SNAPSHOT",
) -> dict[str, Any]:
    """Admit, reject and deduplicate stored cycles causally at ``cutoff``.

    Cycles after ``cutoff`` are excluded from aggregation (no look-ahead).
    Accepted observations are deduplicated by exact source timestamp
    (``updatedAt``), keeping the earliest by ``(cycle_completed_at, id)``;
    later observations with the same ``updatedAt`` are rejected as
    ``duplicate_source_timestamp``. Rejected observations never enter OHLC,
    sample counts or coverage; they appear only in diagnostics.
    """
    cutoff_dt = require_aware_utc(cutoff, field="cutoff")
    cutoff_us = _epoch_us(cutoff_dt)

    parsed: list[tuple[datetime, int, dict[str, Any]]] = []
    invalid_completed: list[dict[str, Any]] = []
    for cycle in cycles:
        try:
            completed_at = parse_aware_timestamp(cycle.get("completed_at"), field="cycle completed_at")
        except ValueError:
            invalid_completed.append(evaluate_cycle(cycle))
            continue
        raw_id = cycle.get("id")
        sort_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else -1
        parsed.append((completed_at, sort_id, cycle))
    parsed.sort(key=lambda item: (item[0], item[1]))

    rejection_counts: dict[str, int] = {code: 0 for code in REJECTION_REASONS}
    rejections: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    seen_source_times: set[datetime] = set()
    evaluated_sequence: list[dict[str, Any]] = []
    cycles_considered = 0
    excluded_after_cutoff = 0
    last_cycle: datetime | None = None

    for completed_at, _sort_id, cycle in parsed:
        if _epoch_us(completed_at) > cutoff_us:
            excluded_after_cutoff += 1
            continue
        cycles_considered += 1
        last_cycle = completed_at
        evaluation = evaluate_cycle(
            cycle,
            max_source_age_seconds=max_source_age_seconds,
            future_tolerance_seconds=future_tolerance_seconds,
        )
        if evaluation["accepted"]:
            updated_at = evaluation["updated_at"]
            if updated_at in seen_source_times:
                evaluation = _result(
                    accepted=False,
                    reason="duplicate_source_timestamp",
                    cycle_id=evaluation["cycle_id"],
                    completed_at=evaluation["completed_at"],
                    updated_at=updated_at,
                    source_age_seconds=evaluation["source_age_seconds"],
                )
            else:
                seen_source_times.add(updated_at)
                observations.append(
                    {
                        "cycle_id": evaluation["cycle_id"],
                        "observation_time": evaluation["completed_at"],
                        "source_time": updated_at,
                        "price": evaluation["price"],
                        "source_age_seconds": evaluation["source_age_seconds"],
                        "symbol": SYMBOL,
                        "source_endpoint_key": GOLD_ENDPOINT_KEY,
                        "payload_currency": EXPECTED_CURRENCY,
                        "provenance": provenance,
                    }
                )
        evaluated_sequence.append(evaluation)
        if not evaluation["accepted"]:
            reason = str(evaluation["reason"])
            rejection_counts[reason] = rejection_counts.get(reason, 0) + 1
            rejections.append(
                {
                    "cycle_id": evaluation["cycle_id"],
                    "completed_at": evaluation["completed_at"],
                    "reason": reason,
                }
            )

    for evaluation in invalid_completed:
        reason = str(evaluation["reason"])
        rejection_counts[reason] = rejection_counts.get(reason, 0) + 1
        rejections.append(
            {
                "cycle_id": evaluation["cycle_id"],
                "completed_at": evaluation["completed_at"],
                "reason": reason,
            }
        )

    trailing_rejected = 0
    last_rejection_reason: str | None = None
    for evaluation in reversed(evaluated_sequence):
        if evaluation["accepted"]:
            break
        trailing_rejected += 1
        if last_rejection_reason is None:
            last_rejection_reason = evaluation["reason"]

    last_accepted = observations[-1] if observations else None
    summary = {
        "cutoff_utc": format_utc(cutoff_dt),
        "cycles_considered": cycles_considered,
        "cycles_excluded_after_cutoff": excluded_after_cutoff,
        "accepted_unique": len(observations),
        "rejected_total": len(rejections),
        "rejection_reasons": rejection_counts,
        "trailing_rejected_cycles": trailing_rejected,
        "last_rejection_reason": last_rejection_reason,
        "last_cycle_completed_at_utc": format_utc(last_cycle) if last_cycle is not None else None,
        "last_accepted_observation_utc": (
            format_utc(last_accepted["observation_time"]) if last_accepted is not None else None
        ),
        "last_accepted_source_time_utc": (
            format_utc(last_accepted["source_time"]) if last_accepted is not None else None
        ),
        "last_accepted_source_age_seconds": (
            _r(last_accepted["source_age_seconds"]) if last_accepted is not None else None
        ),
    }
    return {"observations": observations, "rejections": rejections, "summary": summary}


def _zero_rejections() -> dict[str, int]:
    return {"total": 0, "stale": 0, "duplicate": 0, "endpoint_failure": 0, "other": 0}


def aggregate_candles(
    observations: list[dict[str, Any]],
    rejections: list[dict[str, Any]],
    admission_summary: dict[str, Any] | None,
    *,
    timeframe: str,
    cutoff: datetime,
    limit: int = DEFAULT_LIMIT,
    from_utc: datetime | None = None,
    to_utc: datetime | None = None,
    gap_threshold_seconds: float = DEFAULT_GAP_THRESHOLD_SECONDS,
    cadence_seconds: int = CADENCE_SECONDS,
    provenance: str = "DERIVED_FROM_STORED_POLL_SNAPSHOTS",
    simulated: bool = False,
) -> dict[str, Any]:
    """Aggregate admitted observations into UTC sample-derived candles.

    Rules: bucket assignment uses observation availability time
    (``cycle_completed_at``); open/close are the first/last admitted sample in
    the bucket by availability time; high/low are the max/min admitted prices;
    volume is null; duplicate source timestamps are already rejected. Empty
    buckets are omitted from candles and reported in ``gaps``. The forming
    bucket at the cutoff is returned separately and is never complete.
    ``from``/``to`` filter by candle bucket start: ``from <= bucket_start < to``.
    """
    tf = validate_timeframe(timeframe)
    cutoff_dt = require_aware_utc(cutoff, field="cutoff")
    from_dt = require_aware_utc(from_utc, field="from") if from_utc is not None else None
    to_dt = require_aware_utc(to_utc, field="to") if to_utc is not None else None
    if from_dt is not None and to_dt is not None and from_dt > to_dt:
        raise ValueError("'from' must not be after 'to'")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_LIMIT:
        raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    if cadence_seconds <= 0:
        raise ValueError("cadence_seconds must be positive")
    if gap_threshold_seconds < 0:
        raise ValueError("gap_threshold_seconds must be non-negative")

    summary = admission_summary or {
        "cycles_considered": 0,
        "cycles_excluded_after_cutoff": 0,
        "accepted_unique": len(observations),
        "rejected_total": len(rejections),
        "rejection_reasons": {code: 0 for code in REJECTION_REASONS},
        "trailing_rejected_cycles": 0,
        "last_rejection_reason": None,
    }

    interval_seconds = TIMEFRAMES[tf]
    if interval_seconds % cadence_seconds != 0:
        raise ValueError(f"timeframe {tf!r} interval is not aligned to cadence")
    nominal_samples = interval_seconds // cadence_seconds
    interval_us = interval_seconds * 1_000_000
    slot_us = cadence_seconds * 1_000_000
    cutoff_us = _epoch_us(cutoff_dt)
    cutoff_idx = cutoff_us // interval_us
    # A bucket is closed only when its end is at or before the cutoff. The
    # bucket that contains a non-aligned cutoff is still forming and is never
    # reported as a missing whole bucket.
    last_closed_idx = cutoff_idx - 1
    from_us = _epoch_us(from_dt) if from_dt is not None else None
    to_us = _epoch_us(to_dt) if to_dt is not None else None
    requested_start_idx = -(-from_us // interval_us) if from_us is not None else None

    buckets: dict[int, list[dict[str, Any]]] = {}
    for obs in observations:
        obs_time = obs["observation_time"]
        if not isinstance(obs_time, datetime):
            raise ValueError("observation_time must be a timezone-aware datetime")
        obs_us = _epoch_us(require_aware_utc(obs_time, field="observation_time"))
        if obs_us > cutoff_us:
            continue
        buckets.setdefault(obs_us // interval_us, []).append(obs)

    bucket_rejections: dict[int, dict[str, int]] = {}
    window_rejections = 0
    window_rejection_reasons: dict[str, int] = {code: 0 for code in REJECTION_REASONS}
    unplaceable_rejections = 0
    unplaceable_rejection_reasons: dict[str, int] = {}
    for rej in rejections:
        completed = rej.get("completed_at")
        reason = str(rej.get("reason"))
        if not isinstance(completed, datetime):
            unplaceable_rejections += 1
            unplaceable_rejection_reasons[reason] = unplaceable_rejection_reasons.get(reason, 0) + 1
            continue
        completed_us = _epoch_us(require_aware_utc(completed, field="rejection completed_at"))
        if completed_us > cutoff_us:
            continue
        idx = completed_us // interval_us
        counts = bucket_rejections.setdefault(idx, _zero_rejections())
        counts["total"] += 1
        if reason == "stale_source":
            counts["stale"] += 1
        elif reason == "duplicate_source_timestamp":
            counts["duplicate"] += 1
        elif reason == "endpoint_failed":
            counts["endpoint_failure"] += 1
        else:
            counts["other"] += 1
        bucket_start_us = idx * interval_us
        if from_us is not None and bucket_start_us < from_us:
            continue
        if to_us is not None and bucket_start_us >= to_us:
            continue
        window_rejections += 1
        window_rejection_reasons[reason] = window_rejection_reasons.get(reason, 0) + 1

    observed_keys = sorted(buckets)
    candidate_keys = [
        key
        for key in observed_keys
        if (from_us is None or key * interval_us >= from_us) and (to_us is None or key * interval_us < to_us)
    ]
    total_in_range = len(candidate_keys)
    truncated = total_in_range > limit
    selected_keys = candidate_keys[-limit:] if truncated else candidate_keys

    def _build_candle(key: int) -> dict[str, Any]:
        bucket_start_us = key * interval_us
        bucket_end_us = bucket_start_us + interval_us
        bucket_start = _from_epoch_us(bucket_start_us)
        bucket_end = _from_epoch_us(bucket_end_us)
        items = sorted(
            buckets.get(key, []),
            key=lambda o: (_epoch_us(o["observation_time"]), o.get("cycle_id") if isinstance(o.get("cycle_id"), int) else -1),
        )
        prices = [float(o["price"]) for o in items]
        obs_us = [_epoch_us(o["observation_time"]) for o in items]
        sample_count = len(items)
        occupied_slots = len({(t - bucket_start_us) // slot_us for t in obs_us})
        coverage = occupied_slots / nominal_samples
        missing_slots = nominal_samples - occupied_slots
        internal_gaps = [(obs_us[i] - obs_us[i - 1]) / 1_000_000.0 for i in range(1, sample_count)]
        max_gap = max(internal_gaps) if internal_gaps else 0.0
        start_gap = (obs_us[0] - bucket_start_us) / 1_000_000.0
        end_gap = (bucket_end_us - obs_us[-1]) / 1_000_000.0
        is_closed = bucket_end_us <= cutoff_us
        is_complete = is_closed and occupied_slots == nominal_samples
        forming = not is_closed
        flags: list[str] = []
        if forming:
            flags.append("forming")
        elif not is_complete:
            flags.append("incomplete")
        if sample_count == 1:
            flags.append("single_sample")
        if max_gap > gap_threshold_seconds:
            flags.append("sampling_gap")
        rej_counts = bucket_rejections.get(key, _zero_rejections())
        quality = {
            "flags": flags,
            "sample_count": sample_count,
            "unique_valid_samples": sample_count,
            "nominal_samples": nominal_samples,
            "occupied_slots": occupied_slots,
            "missing_slots": missing_slots,
            "coverage_ratio": _r(coverage),
            "sample_to_nominal_ratio": _r(sample_count / nominal_samples),
            "max_gap_seconds": _r(max_gap),
            "start_gap_seconds": _r(start_gap),
            "end_gap_seconds": _r(end_gap),
            "first_sample_utc": format_utc(items[0]["observation_time"]),
            "last_sample_utc": format_utc(items[-1]["observation_time"]),
            "first_source_time_utc": format_utc(items[0]["source_time"]),
            "last_source_time_utc": format_utc(items[-1]["source_time"]),
            "rejected_sample_count": rej_counts["total"],
            "stale_rejected_count": rej_counts["stale"],
            "duplicate_rejected_count": rej_counts["duplicate"],
            "endpoint_failure_count": rej_counts["endpoint_failure"],
            "other_rejected_count": rej_counts["other"],
        }
        return {
            "symbol": SYMBOL,
            "timeframe": tf,
            "bucket_start_utc": format_utc(bucket_start),
            "bucket_end_utc": format_utc(bucket_end),
            "open": prices[0],
            "high": max(prices),
            "low": min(prices),
            "close": prices[-1],
            "volume": None,
            "sample_count": sample_count,
            "unique_valid_samples": sample_count,
            "occupied_slots": occupied_slots,
            "nominal_samples": nominal_samples,
            "coverage_ratio": _r(coverage),
            "bar_basis": BAR_BASIS,
            "source_class": SOURCE_CLASS,
            "is_exchange_ohlc": False,
            "is_closed": is_closed,
            "is_complete": is_complete,
            "is_forming": forming,
            "source_id": SOURCE_ID,
            "provenance": provenance,
            "quality": quality,
        }

    candles: list[dict[str, Any]] = []
    forming_candle: dict[str, Any] | None = None
    for key in selected_keys:
        candle = _build_candle(key)
        if key == cutoff_idx:
            forming_candle = candle
        else:
            candles.append(candle)

    # Gaps list missing buckets only inside the effective span: the requested
    # `from` boundary (unless `limit` truncation removes earlier buckets), or
    # the first observed bucket when `from` is absent. The span ends at the last
    # closed bucket allowed by the cutoff and `to`; a bucket that is still
    # forming at the cutoff is never reported as a missing whole bucket.
    if truncated:
        gap_span_start_idx = selected_keys[0] if selected_keys else None
    elif requested_start_idx is not None:
        gap_span_start_idx = requested_start_idx
    elif selected_keys:
        gap_span_start_idx = selected_keys[0]
    else:
        gap_span_start_idx = None
    gap_span_end_idx = last_closed_idx
    if to_us is not None:
        gap_span_end_idx = min(gap_span_end_idx, (to_us - 1) // interval_us)

    observed_set = set(candidate_keys)
    missing_indices: list[int] = []
    if gap_span_start_idx is not None and gap_span_end_idx >= gap_span_start_idx:
        missing_indices = [
            k for k in range(gap_span_start_idx, gap_span_end_idx + 1) if k not in observed_set
        ]
    gaps: list[dict[str, Any]] = []
    largest_gap_seconds = 0.0
    missing_buckets = len(missing_indices)
    run_start: int | None = None
    previous: int | None = None
    for idx in missing_indices + [None]:
        if idx is None or (previous is not None and idx != previous + 1):
            if run_start is not None and previous is not None:
                gap_start_us = run_start * interval_us
                gap_end_us = (previous + 1) * interval_us
                run_len = previous - run_start + 1
                gaps.append(
                    {
                        "start_utc": format_utc(_from_epoch_us(gap_start_us)),
                        "end_utc": format_utc(_from_epoch_us(gap_end_us)),
                        "buckets_missing": run_len,
                        "timeframe": tf,
                    }
                )
                largest_gap_seconds = max(largest_gap_seconds, (gap_end_us - gap_start_us) / 1_000_000.0)
            run_start = idx
        if idx is not None and run_start is None:
            run_start = idx
        previous = idx
    if selected_keys:
        # The returned span covers returned observed buckets (including a
        # forming candle) and every reported gap bucket. An unobserved forming
        # bucket at the cutoff is not part of the span.
        range_end_idx = max(selected_keys[-1], gap_span_end_idx)
        range_start_idx = (
            gap_span_start_idx if gap_span_start_idx is not None else selected_keys[0]
        )
        range_block = {
            "from_utc": format_utc(_from_epoch_us(range_start_idx * interval_us)),
            "to_utc": format_utc(_from_epoch_us((range_end_idx + 1) * interval_us)),
        }
    elif gaps:
        # No observed candles, but reported gap buckets still define the
        # effective returned span: from the first gap start to the last gap end.
        range_block = {
            "from_utc": gaps[0]["start_utc"],
            "to_utc": gaps[-1]["end_utc"],
        }
    else:
        range_block = None

    all_candles = list(candles) + ([forming_candle] if forming_candle is not None else [])
    total_samples = sum(c["sample_count"] for c in all_candles)
    total_nominal = sum(c["nominal_samples"] for c in all_candles)
    total_occupied = sum(c["occupied_slots"] for c in all_candles)
    max_internal_gap = max((c["quality"]["max_gap_seconds"] for c in all_candles), default=0.0)
    rejected_samples_by_reason = dict(window_rejection_reasons)
    if from_us is None and to_us is None:
        for code, count in unplaceable_rejection_reasons.items():
            rejected_samples_by_reason[code] = rejected_samples_by_reason.get(code, 0) + count
    quality_summary = {
        "observed_buckets": len(all_candles),
        "missing_buckets": missing_buckets,
        "unique_valid_samples": total_samples,
        "rejected_samples_by_reason": rejected_samples_by_reason,
        "nominal_slots": total_nominal,
        "occupied_slots": total_occupied,
        "coverage_ratio": _r(total_occupied / total_nominal) if total_nominal else None,
        "gap_count": len(gaps),
        "largest_gap_seconds": _r(largest_gap_seconds),
        "max_internal_gap_seconds": _r(max_internal_gap),
    }

    if selected_keys:
        state = "AVAILABLE"
    elif window_rejections > 0 or (from_us is None and to_us is None and unplaceable_rejections > 0):
        state = "NO_VALID_OBSERVATIONS"
    else:
        state = "NO_DATA_IN_RANGE"

    warnings: list[str] = [SAMPLE_DERIVED_DISCLOSURE]
    if simulated:
        warnings.append(
            "SIMULATED mode: synthetic fixture observations in an isolated store; never real market data."
        )
    if truncated:
        warnings.append(
            f"Response truncated to the most recent {limit} observed candles of "
            f"{total_in_range} in the requested range."
        )
    if state == "NO_VALID_OBSERVATIONS":
        warnings.append(
            "Stored cycles in the requested window had no valid gold_usd observations; "
            "see rejection diagnostics; no candles were built."
        )
    elif state == "NO_DATA_IN_RANGE":
        warnings.append("No stored observations exist in the requested window; no candles were built.")

    return {
        "state": state,
        "range": range_block,
        "candles": candles,
        "forming_candle": forming_candle,
        "gaps": gaps,
        "quality_summary": quality_summary,
        "truncated": truncated,
        "total_observed_buckets_in_range": total_in_range,
        "warnings": warnings,
    }
