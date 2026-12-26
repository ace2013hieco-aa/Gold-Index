"""Strict request validation and payload builders for the read-only market API.

Only Phase 1 endpoints are covered:
  * GET/HEAD /api/market/status
  * GET/HEAD /api/market/candles?timeframe=5m|15m|1h|4h|1D[&from=...&to=...&limit=...]

Unknown or repeated query parameters and unsupported timeframes are rejected
with ValueError so the server returns JSON 400. No writes, no network calls.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

from .marketdata.base import MarketDataProvider
from .marketdata.candles import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    parse_aware_timestamp,
    validate_timeframe,
)
from .timeutil import ensure_utc

CANDLES_QUERY_PARAMS = frozenset({"timeframe", "from", "to", "limit"})
STATUS_QUERY_PARAMS: frozenset[str] = frozenset()


def _single_value(query: Mapping[str, Sequence[str]], name: str, *, required: bool = False) -> str | None:
    values = query.get(name)
    if values is None:
        if required:
            raise ValueError(f"missing required query parameter: {name}")
        return None
    if len(values) != 1:
        raise ValueError(f"query parameter {name!r} must be given exactly once")
    value = values[0]
    if required and value == "":
        raise ValueError(f"query parameter {name!r} must not be empty")
    return value


def validate_status_query(query: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    unknown = sorted(set(query) - STATUS_QUERY_PARAMS)
    if unknown:
        raise ValueError(
            "unknown query parameter(s): " + ", ".join(unknown) + "; this endpoint takes no parameters"
        )
    return {}


def parse_candles_query(
    query: Mapping[str, Sequence[str]],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate candles query parameters and return parsed values."""
    unknown = sorted(set(query) - CANDLES_QUERY_PARAMS)
    if unknown:
        raise ValueError(
            "unknown query parameter(s): " + ", ".join(unknown)
            + "; allowed parameters: from, limit, timeframe, to"
        )
    timeframe = validate_timeframe(_single_value(query, "timeframe", required=True))

    from_dt: datetime | None = None
    to_dt: datetime | None = None
    from_raw = _single_value(query, "from")
    to_raw = _single_value(query, "to")
    if from_raw is not None:
        try:
            from_dt = parse_aware_timestamp(from_raw, field="from")
        except ValueError as exc:
            raise ValueError(f"invalid 'from' parameter: {exc}") from exc
    if to_raw is not None:
        try:
            to_dt = parse_aware_timestamp(to_raw, field="to")
        except ValueError as exc:
            raise ValueError(f"invalid 'to' parameter: {exc}") from exc
    if from_dt is not None and to_dt is not None and from_dt > to_dt:
        raise ValueError("'from' must not be after 'to'")

    limit_raw = _single_value(query, "limit")
    if limit_raw is None:
        limit = DEFAULT_LIMIT
    else:
        if not limit_raw.isdigit():
            raise ValueError("limit must be a positive integer")
        limit = int(limit_raw)
        if limit < 1 or limit > MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    return {"timeframe": timeframe, "from_utc": from_dt, "to_utc": to_dt, "limit": limit}


def build_status_payload(
    provider: MarketDataProvider,
    query: Mapping[str, Sequence[str]],
    now: datetime,
) -> dict[str, Any]:
    validate_status_query(query)
    return provider.status(ensure_utc(now))


def build_candles_payload(
    provider: MarketDataProvider,
    query: Mapping[str, Sequence[str]],
    now: datetime,
) -> dict[str, Any]:
    params = parse_candles_query(query, now=now)
    return provider.candles(
        params["timeframe"],
        now=ensure_utc(now),
        from_utc=params["from_utc"],
        to_utc=params["to_utc"],
        limit=params["limit"],
    )
