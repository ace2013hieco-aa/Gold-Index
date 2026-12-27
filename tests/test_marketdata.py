"""Tests for the Phase 1 market-data layer: admission, aggregation, storage safety.

All fixtures are local temporary SQLite files; no network access is used.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gsi.marketdata import (
    GoldApiSnapshotProvider,
    ModeIsolationError,
    StorageError,
    admit_observations,
    aggregate_candles,
    evaluate_cycle,
    parse_aware_timestamp,
    validate_price,
    validate_timeframe,
)
from gsi.marketdata.candles import DEFAULT_MAX_SOURCE_AGE_SECONDS, TIMEFRAMES

UTC = timezone.utc
BASE = datetime(2026, 12, 23, 0, 0, 0, tzinfo=UTC)
_UNSET = object()


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def make_cycle(
    completed: datetime | str,
    *,
    updated: object = _UNSET,
    price: object = 5200.5,
    currency: object = "USD",
    symbol: object = "XAU",
    endpoint_key: str = "gold_usd",
    ok: bool = True,
    row_id: int = 1,
    payload_override: object | None = None,
    raw_payload: str | None = None,
) -> dict:
    if raw_payload is not None:
        payload: object = raw_payload
    elif payload_override is not None:
        payload = payload_override
    else:
        if updated is _UNSET:
            base_dt = completed if isinstance(completed, datetime) else BASE
            updated = base_dt - timedelta(seconds=5) if ok else None
        payload = {
            "endpoints": {
                endpoint_key: {
                    "ok": ok,
                    "http_status": 200 if ok else 503,
                    "error": None if ok else "provider timeout",
                    "payload": {
                        "symbol": symbol,
                        "price": price,
                        "currency": currency,
                        "updatedAt": iso(updated) if isinstance(updated, datetime) else updated,
                    },
                }
            }
        }
    return {
        "id": row_id,
        "completed_at": iso(completed) if isinstance(completed, datetime) else completed,
        "payload": payload,
    }


def make_many(start: datetime, count: int, *, step_seconds: float = 30.0, price0: float = 5200.0) -> list[dict]:
    return [
        make_cycle(start + timedelta(seconds=i * step_seconds), price=price0 + i, row_id=i + 1)
        for i in range(count)
    ]


def run_series(
    cycles: list[dict],
    *,
    timeframe: str = "5m",
    cutoff: datetime,
    from_utc: datetime | None = None,
    to_utc: datetime | None = None,
    limit: int = 2000,
    **admit_kwargs,
) -> dict:
    admission = admit_observations(cycles, cutoff=cutoff, **admit_kwargs)
    return aggregate_candles(
        admission["observations"],
        admission["rejections"],
        admission["summary"],
        timeframe=timeframe,
        cutoff=cutoff,
        from_utc=from_utc,
        to_utc=to_utc,
        limit=limit,
    )


def create_store(
    path: Path,
    cycles: list[dict] | None = None,
    *,
    stored_mode: str | None = "LIVE",
    meta_table: bool = True,
    mode_rows: list[str] | None = None,
    cycles_table: bool = True,
) -> Path:
    conn = sqlite3.connect(str(path))
    try:
        if meta_table:
            # No PRIMARY KEY so duplicate mode rows can be tested.
            conn.execute("CREATE TABLE meta (key TEXT, value TEXT NOT NULL)")
            rows = mode_rows if mode_rows is not None else ([stored_mode] if stored_mode is not None else [])
            for value in rows:
                conn.execute("INSERT INTO meta(key, value) VALUES ('mode', ?)", (value,))
        if cycles_table:
            conn.execute(
                "CREATE TABLE raw_cycles (id INTEGER PRIMARY KEY, completed_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            for cycle in cycles or []:
                payload = cycle.get("payload")
                text = payload if isinstance(payload, str) else json.dumps(payload)
                conn.execute(
                    "INSERT INTO raw_cycles(id, completed_at, payload) VALUES (?, ?, ?)",
                    (cycle.get("id", 1), cycle.get("completed_at"), text),
                )
        conn.commit()
    finally:
        conn.close()
    return path


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ===========================================================================
# INPUT VALIDATION
# ===========================================================================


def test_valid_xau_usd_observation_accepted() -> None:
    completed = BASE
    updated = completed - timedelta(seconds=5)
    result = admit_observations(
        [make_cycle(completed, updated=updated, price=5219.08)], cutoff=completed
    )
    assert result["summary"]["accepted_unique"] == 1
    assert result["summary"]["rejected_total"] == 0
    obs = result["observations"][0]
    assert obs["price"] == 5219.08
    assert obs["observation_time"] == completed
    assert obs["source_time"] == updated
    assert obs["symbol"] == "XAUUSD"
    assert obs["source_endpoint_key"] == "gold_usd"
    assert obs["payload_currency"] == "USD"
    assert obs["provenance"] == "LIVE_SNAPSHOT"


def test_aware_offset_timestamp_converted_to_utc() -> None:
    completed = datetime(2026, 12, 23, 0, 0, 0, tzinfo=UTC)
    updated_offset = "2026-12-23T05:30:00+05:30"  # == 00:00:00Z
    result = admit_observations(
        [make_cycle(completed, updated=updated_offset, price=5200.0)], cutoff=completed
    )
    assert result["summary"]["accepted_unique"] == 1
    assert result["observations"][0]["source_time"] == completed


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        ({"symbol": "XAG"}, "symbol_mismatch"),
        ({"symbol": "xau"}, "symbol_mismatch"),
        ({"symbol": None}, "symbol_mismatch"),
        ({"currency": "CAD"}, "currency_mismatch"),
        ({"currency": "usd"}, "currency_mismatch"),
        ({"currency": None}, "currency_mismatch"),
        ({"ok": False}, "endpoint_failed"),
        ({"endpoint_key": "cad_per_usd"}, "endpoint_missing"),
    ],
)
def test_wrong_instrument_currency_or_endpoint_rejected(kwargs: dict, reason: str) -> None:
    cycle = make_cycle(BASE, **kwargs)
    result = admit_observations([cycle], cutoff=BASE + timedelta(minutes=5))
    assert result["observations"] == []
    assert result["summary"]["accepted_unique"] == 0
    assert result["summary"]["rejection_reasons"][reason] == 1
    assert result["rejections"][0]["reason"] == reason


@pytest.mark.parametrize(
    "cycle,reason",
    [
        (make_cycle(BASE, payload_override={"endpoints": {}}), "endpoint_missing"),
        (make_cycle(BASE, payload_override={"endpoints": {"gold_usd": "bad"}}), "endpoint_missing"),
        (
            make_cycle(BASE, payload_override={"endpoints": {"gold_usd": {"ok": True, "payload": []}}}),
            "payload_not_object",
        ),
        (make_cycle(BASE, raw_payload="{not json"), "invalid_cycle_payload"),
        (make_cycle(BASE, payload_override=[]), "invalid_cycle_payload"),
        (make_cycle(BASE, payload_override={"endpoints": {"gold_usd": {"ok": "true", "payload": {}}}}), "endpoint_failed"),
    ],
)
def test_malformed_payload_rejected(cycle: dict, reason: str) -> None:
    result = admit_observations([cycle], cutoff=BASE + timedelta(minutes=5))
    assert result["observations"] == []
    assert result["summary"]["rejection_reasons"][reason] == 1


@pytest.mark.parametrize(
    "price",
    [None, "5200", True, False, [5200], {"value": 5200}, 0, 0.0, -1, -0.01, float("nan"), float("inf"), float("-inf")],
)
def test_missing_or_malformed_price_rejected(price: object) -> None:
    assert validate_price(price) is None
    cycle = make_cycle(BASE, price=price)
    result = admit_observations([cycle], cutoff=BASE + timedelta(minutes=5))
    assert result["observations"] == []
    assert result["summary"]["rejection_reasons"]["invalid_price"] == 1


def test_price_key_missing_rejected() -> None:
    payload = {
        "endpoints": {
            "gold_usd": {
                "ok": True,
                "payload": {"symbol": "XAU", "currency": "USD", "updatedAt": iso(BASE - timedelta(seconds=5))},
            }
        }
    }
    cycle = make_cycle(BASE, payload_override=payload)
    result = admit_observations([cycle], cutoff=BASE + timedelta(minutes=5))
    assert result["summary"]["rejection_reasons"]["invalid_price"] == 1


@pytest.mark.parametrize(
    "updated",
    [None, "", "not-a-time", "2026-12-23T00:00:00", "2026-12-23", "2026-12-23 00:00:00", 1700000000, "2026-13-40T00:00:00Z"],
)
def test_invalid_or_timezone_naive_timestamp_rejected(updated: object) -> None:
    cycle = make_cycle(BASE, updated=updated)
    result = admit_observations([cycle], cutoff=BASE + timedelta(minutes=5))
    assert result["observations"] == []
    assert result["summary"]["rejection_reasons"]["invalid_updated_at"] == 1


def test_parse_aware_timestamp_rejects_naive() -> None:
    with pytest.raises(ValueError):
        parse_aware_timestamp("2026-12-23T00:00:00")
    assert parse_aware_timestamp("2026-12-23T00:00:00Z") == BASE
    assert parse_aware_timestamp("2026-12-22T19:00:00-05:00") == BASE


def test_future_timestamp_beyond_tolerance_rejected() -> None:
    within = make_cycle(BASE, updated=BASE + timedelta(seconds=5), price=5200.0)
    beyond = make_cycle(BASE, updated=BASE + timedelta(seconds=5.001), price=5200.0, row_id=2)
    far = make_cycle(BASE, updated=BASE + timedelta(seconds=6), price=5200.0, row_id=3)
    result = admit_observations([within, beyond, far], cutoff=BASE)
    assert result["summary"]["accepted_unique"] == 1
    assert result["observations"][0]["cycle_id"] == 1
    assert result["summary"]["rejection_reasons"]["future_timestamp"] == 2


def test_stale_observation_beyond_90_seconds_rejected() -> None:
    at_limit = make_cycle(BASE, updated=BASE - timedelta(seconds=90), price=5200.0, row_id=1)
    beyond = make_cycle(BASE, updated=BASE - timedelta(seconds=90.001), price=5200.0, row_id=2)
    old = make_cycle(BASE, updated=BASE - timedelta(seconds=120), price=5200.0, row_id=3)
    result = admit_observations([at_limit, beyond, old], cutoff=BASE)
    assert result["summary"]["accepted_unique"] == 1
    assert result["summary"]["rejection_reasons"]["stale_source"] == 2
    assert DEFAULT_MAX_SOURCE_AGE_SECONDS == 90.0


def test_stricter_source_age_override_rejects_stale() -> None:
    cycle = make_cycle(BASE, updated=BASE - timedelta(seconds=45), price=5200.0)
    default = admit_observations([cycle], cutoff=BASE)
    strict = admit_observations([cycle], cutoff=BASE, max_source_age_seconds=30.0)
    assert default["summary"]["accepted_unique"] == 1
    assert strict["summary"]["accepted_unique"] == 0
    assert strict["summary"]["rejection_reasons"]["stale_source"] == 1


def test_exact_timestamp_duplicates_deduplicated_keep_earliest() -> None:
    updated = BASE - timedelta(seconds=5)
    first = make_cycle(BASE + timedelta(seconds=10), updated=updated, price=100.0, row_id=1)
    second = make_cycle(BASE + timedelta(seconds=40), updated=updated, price=200.0, row_id=2)
    # Reversed input order must not change which observation is kept.
    result = admit_observations([second, first], cutoff=BASE + timedelta(minutes=5))
    assert result["summary"]["accepted_unique"] == 1
    assert result["summary"]["rejection_reasons"]["duplicate_source_timestamp"] == 1
    obs = result["observations"][0]
    assert obs["price"] == 100.0
    assert obs["observation_time"] == BASE + timedelta(seconds=10)
    assert obs["cycle_id"] == 1


def test_duplicate_tie_break_uses_id_when_completed_equal() -> None:
    updated = BASE - timedelta(seconds=5)
    c5 = make_cycle(BASE, updated=updated, price=100.0, row_id=5)
    c2 = make_cycle(BASE, updated=updated, price=200.0, row_id=2)
    result = admit_observations([c5, c2], cutoff=BASE + timedelta(minutes=5))
    assert result["summary"]["accepted_unique"] == 1
    assert result["observations"][0]["cycle_id"] == 2
    assert result["observations"][0]["price"] == 200.0
    assert result["rejections"][0]["cycle_id"] == 5


def test_invalid_cycle_completed_at_rejected_with_diagnostic() -> None:
    good = make_cycle(BASE, price=5200.0, row_id=1)
    bad = make_cycle("2026-12-23T00:00:00", price=5200.0, row_id=2)
    result = admit_observations([good, bad], cutoff=BASE + timedelta(minutes=5))
    assert result["summary"]["accepted_unique"] == 1
    assert result["summary"]["rejection_reasons"]["invalid_cycle_completed_at"] == 1
    assert result["rejections"][0]["completed_at"] is None


def test_missing_source_data_yields_empty_admission() -> None:
    result = admit_observations([], cutoff=BASE)
    assert result["observations"] == []
    assert result["rejections"] == []
    assert result["summary"]["accepted_unique"] == 0
    assert result["summary"]["rejected_total"] == 0
    assert result["summary"]["cycles_considered"] == 0


# ===========================================================================
# AGGREGATION
# ===========================================================================


def test_correct_ohlc_values_and_metadata() -> None:
    times = [10, 60, 120, 180]
    prices = [100.0, 105.0, 95.0, 102.0]
    cycles = [
        make_cycle(BASE + timedelta(seconds=t), price=p, row_id=i + 1)
        for i, (t, p) in enumerate(zip(times, prices))
    ]
    series = run_series(cycles, cutoff=BASE + timedelta(minutes=5))
    assert series["state"] == "AVAILABLE"
    assert series["forming_candle"] is None
    assert len(series["candles"]) == 1
    candle = series["candles"][0]
    assert candle["open"] == 100.0
    assert candle["high"] == 105.0
    assert candle["low"] == 95.0
    assert candle["close"] == 102.0
    assert candle["volume"] is None
    assert candle["sample_count"] == 4
    assert candle["unique_valid_samples"] == 4
    assert candle["occupied_slots"] == 4
    assert candle["nominal_samples"] == 10
    assert candle["coverage_ratio"] == 0.4
    assert candle["is_closed"] is True
    assert candle["is_complete"] is False
    assert candle["is_forming"] is False
    assert "incomplete" in candle["quality"]["flags"]
    assert "forming" not in candle["quality"]["flags"]
    assert candle["bar_basis"] == "periodic_last_price_snapshots"
    assert candle["source_class"] == "sample-derived"
    assert candle["is_exchange_ohlc"] is False
    assert candle["provenance"] == "DERIVED_FROM_STORED_POLL_SNAPSHOTS"
    q = candle["quality"]
    assert q["missing_slots"] == 6
    assert q["first_sample_utc"] == iso(BASE + timedelta(seconds=10))
    assert q["last_sample_utc"] == iso(BASE + timedelta(seconds=180))
    assert q["first_source_time_utc"] == iso(BASE + timedelta(seconds=5))
    assert q["last_source_time_utc"] == iso(BASE + timedelta(seconds=175))
    assert q["max_gap_seconds"] == 60.0
    assert q["rejected_sample_count"] == 0
    assert series["gaps"] == []


def test_forming_versus_completed_candles() -> None:
    cycles = [
        make_cycle(BASE + timedelta(seconds=10), price=100.0, row_id=1),
        make_cycle(BASE + timedelta(seconds=60), price=101.0, row_id=2),
    ]
    forming = run_series(cycles, cutoff=BASE + timedelta(seconds=180))
    assert forming["candles"] == []
    assert forming["forming_candle"] is not None
    fc = forming["forming_candle"]
    assert fc["bucket_start_utc"] == iso(BASE)
    assert fc["bucket_end_utc"] == iso(BASE + timedelta(minutes=5))
    assert fc["is_closed"] is False
    assert fc["is_forming"] is True
    assert fc["is_complete"] is False
    assert "forming" in fc["quality"]["flags"]

    closed = run_series(cycles, cutoff=BASE + timedelta(minutes=5))
    assert closed["forming_candle"] is None
    assert len(closed["candles"]) == 1
    assert closed["candles"][0]["is_closed"] is True


def test_complete_candle_requires_all_nominal_slots() -> None:
    cycles = make_many(BASE, 10, price0=100.0)
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    candle = series["candles"][0]
    assert candle["sample_count"] == 10
    assert candle["occupied_slots"] == 10
    assert candle["nominal_samples"] == 10
    assert candle["coverage_ratio"] == 1.0
    assert candle["is_complete"] is True
    assert candle["quality"]["flags"] == []
    assert candle["open"] == 100.0
    assert candle["high"] == 109.0
    assert candle["low"] == 100.0
    assert candle["close"] == 109.0


@pytest.mark.parametrize(
    "timeframe,obs_dt,bucket_start",
    [
        ("5m", BASE + timedelta(minutes=4, seconds=59), BASE),
        ("5m", BASE + timedelta(minutes=5), BASE + timedelta(minutes=5)),
        ("15m", BASE + timedelta(minutes=16), BASE + timedelta(minutes=15)),
        ("1h", BASE + timedelta(hours=5, minutes=30), BASE + timedelta(hours=5)),
        ("4h", BASE + timedelta(hours=3, minutes=59), BASE),
        ("4h", BASE + timedelta(hours=4), BASE + timedelta(hours=4)),
        ("1D", BASE + timedelta(hours=23, minutes=59, seconds=30), BASE),
        ("1D", BASE + timedelta(days=1), BASE + timedelta(days=1)),
    ],
)
def test_utc_bucket_boundaries(timeframe: str, obs_dt: datetime, bucket_start: datetime) -> None:
    cutoff = bucket_start + timedelta(seconds=TIMEFRAMES[timeframe])
    series = run_series(
        [make_cycle(obs_dt, price=5200.0)],
        timeframe=timeframe,
        cutoff=cutoff,
        from_utc=bucket_start,
        to_utc=bucket_start + timedelta(seconds=TIMEFRAMES[timeframe]),
    )
    assert series["state"] == "AVAILABLE"
    assert len(series["candles"]) == 1
    assert series["candles"][0]["bucket_start_utc"] == iso(bucket_start)
    assert series["candles"][0]["timeframe"] == timeframe


def test_boundary_sample_belongs_to_next_bucket() -> None:
    cycles = [
        make_cycle(BASE + timedelta(minutes=4, seconds=59), price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=5, seconds=0), price=200.0, row_id=2),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=10))
    assert [c["bucket_start_utc"] for c in series["candles"]] == [
        iso(BASE),
        iso(BASE + timedelta(minutes=5)),
    ]
    assert series["candles"][0]["close"] == 100.0
    assert series["candles"][1]["open"] == 200.0


@pytest.mark.parametrize("timeframe,nominal", [("5m", 10), ("15m", 30), ("1h", 120), ("4h", 480), ("1D", 2880)])
def test_all_five_supported_intervals(timeframe: str, nominal: int) -> None:
    cycle = make_cycle(BASE, price=5200.0)
    series = run_series([cycle], timeframe=timeframe, cutoff=BASE + timedelta(seconds=30))
    forming = series["forming_candle"]
    assert forming is not None
    assert forming["timeframe"] == timeframe
    assert forming["nominal_samples"] == nominal
    assert forming["occupied_slots"] == 1
    assert forming["coverage_ratio"] == round(1 / nominal, 6)


@pytest.mark.parametrize("timeframe", ["1m", "25tick", "500tick", "5M", "D", "", None, 5])
def test_unsupported_timeframes_rejected(timeframe: object) -> None:
    with pytest.raises(ValueError):
        validate_timeframe(timeframe)
    with pytest.raises(ValueError):
        aggregate_candles([], [], None, timeframe=timeframe, cutoff=BASE)  # type: ignore[arg-type]


def test_empty_intervals_reported_as_gaps_not_candles() -> None:
    cycles = [
        make_cycle(BASE, price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=15), price=200.0, row_id=2),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=15, seconds=30))
    assert [c["bucket_start_utc"] for c in series["candles"]] == [iso(BASE)]
    assert series["forming_candle"] is not None
    assert series["forming_candle"]["bucket_start_utc"] == iso(BASE + timedelta(minutes=15))
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE + timedelta(minutes=5)),
            "end_utc": iso(BASE + timedelta(minutes=15)),
            "buckets_missing": 2,
            "timeframe": "5m",
        }
    ]
    assert series["quality_summary"]["gap_count"] == 1
    assert series["quality_summary"]["missing_buckets"] == 2
    starts = {c["bucket_start_utc"] for c in series["candles"] + [series["forming_candle"]]}
    assert iso(BASE + timedelta(minutes=5)) not in starts
    assert iso(BASE + timedelta(minutes=10)) not in starts


def test_sparse_observation_single_sample_flag() -> None:
    series = run_series([make_cycle(BASE + timedelta(seconds=30), price=5200.0)], cutoff=BASE + timedelta(minutes=5))
    candle = series["candles"][0]
    assert candle["sample_count"] == 1
    assert candle["open"] == candle["high"] == candle["low"] == candle["close"] == 5200.0
    assert "single_sample" in candle["quality"]["flags"]
    assert "incomplete" in candle["quality"]["flags"]
    assert candle["coverage_ratio"] == 0.1


def test_large_internal_gap_flagged_without_hiding_candle() -> None:
    cycles = [
        make_cycle(BASE, price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=4), price=110.0, row_id=2),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    candle = series["candles"][0]
    assert candle["quality"]["max_gap_seconds"] == 240.0
    assert "sampling_gap" in candle["quality"]["flags"]
    assert candle["is_complete"] is False
    assert len(series["candles"]) == 1


def test_no_interpolation_or_forward_fill() -> None:
    cycles = [
        make_cycle(BASE, price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=20), price=200.0, row_id=2),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=20, seconds=1))
    assert len(series["candles"]) == 1
    assert series["candles"][0]["open"] == series["candles"][0]["close"] == 100.0
    forming = series["forming_candle"]
    assert forming["bucket_start_utc"] == iso(BASE + timedelta(minutes=20))
    assert forming["open"] == forming["close"] == 200.0
    assert forming["sample_count"] == 1
    assert forming["coverage_ratio"] == 0.1
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE + timedelta(minutes=5)),
            "end_utc": iso(BASE + timedelta(minutes=20)),
            "buckets_missing": 3,
            "timeframe": "5m",
        }
    ]


def test_availability_time_used_for_bucketing_and_preserved() -> None:
    completed = BASE + timedelta(minutes=5)
    updated = completed - timedelta(seconds=10)
    cycle = make_cycle(completed, updated=updated, price=101.0)
    future = make_cycle(BASE + timedelta(minutes=7), price=999.0, row_id=2)
    series = run_series([cycle, future], timeframe="5m", cutoff=BASE + timedelta(minutes=6))
    assert series["state"] == "AVAILABLE"
    assert series["candles"] == []
    forming = series["forming_candle"]
    assert forming["bucket_start_utc"] == iso(BASE + timedelta(minutes=5))
    assert forming["open"] == forming["high"] == forming["low"] == forming["close"] == 101.0
    q = forming["quality"]
    assert q["first_sample_utc"] == iso(completed)
    assert q["last_sample_utc"] == iso(completed)
    assert q["first_source_time_utc"] == iso(updated)
    assert q["last_source_time_utc"] == iso(updated)
    assert series["quality_summary"]["unique_valid_samples"] == 1


def test_cycle_after_cutoff_excluded_causally() -> None:
    cycle = make_cycle(BASE + timedelta(minutes=7), price=999.0)
    cutoff = BASE + timedelta(minutes=6)
    admission = admit_observations([cycle], cutoff=cutoff)
    assert admission["summary"]["accepted_unique"] == 0
    assert admission["summary"]["cycles_excluded_after_cutoff"] == 1
    series = aggregate_candles(
        admission["observations"], admission["rejections"], admission["summary"],
        timeframe="5m", cutoff=cutoff,
    )
    assert series["state"] == "NO_DATA_IN_RANGE"
    assert series["candles"] == []
    assert series["forming_candle"] is None


def test_duplicates_do_not_inflate_ohlc_or_coverage() -> None:
    updated = BASE - timedelta(seconds=5)
    cycles = [
        make_cycle(BASE + timedelta(seconds=10), updated=updated, price=100.0, row_id=1),
        make_cycle(BASE + timedelta(seconds=40), updated=updated, price=9999.0, row_id=2),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    candle = series["candles"][0]
    assert candle["open"] == candle["high"] == candle["low"] == candle["close"] == 100.0
    assert candle["sample_count"] == 1
    assert candle["occupied_slots"] == 1
    assert candle["coverage_ratio"] == 0.1
    assert candle["quality"]["duplicate_rejected_count"] == 1
    assert candle["quality"]["rejected_sample_count"] == 1


def test_rejected_observations_excluded_from_ohlc_and_disclosed() -> None:
    cycles = [
        make_cycle(BASE + timedelta(seconds=10), price=100.0, row_id=1),
        make_cycle(
            BASE + timedelta(seconds=40),
            updated=BASE - timedelta(seconds=200),
            price=9999.0,
            row_id=2,
        ),
        make_cycle(BASE + timedelta(seconds=70), price=8888.0, ok=False, row_id=3),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    candle = series["candles"][0]
    assert candle["open"] == candle["high"] == candle["low"] == candle["close"] == 100.0
    assert candle["sample_count"] == 1
    assert candle["coverage_ratio"] == 0.1
    q = candle["quality"]
    assert q["rejected_sample_count"] == 2
    assert q["stale_rejected_count"] == 1
    assert q["endpoint_failure_count"] == 1
    assert series["quality_summary"]["rejected_samples_by_reason"]["stale_source"] == 1
    assert series["quality_summary"]["rejected_samples_by_reason"]["endpoint_failed"] == 1
    text = json.dumps(series)
    assert "9999.0" not in text
    assert "8888.0" not in text


def test_all_observations_rejected_reports_no_valid_observations() -> None:
    cycles = [
        make_cycle(BASE + timedelta(seconds=10), updated=BASE - timedelta(seconds=300), price=100.0, row_id=1),
    ]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    assert series["state"] == "NO_VALID_OBSERVATIONS"
    assert series["candles"] == []
    assert series["forming_candle"] is None
    assert series["gaps"] == []
    assert series["quality_summary"]["rejected_samples_by_reason"]["stale_source"] == 1
    assert any("no valid gold_usd observations" in w for w in series["warnings"])


def test_empty_range_state_and_no_candles() -> None:
    series = run_series([], timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    assert series["state"] == "NO_DATA_IN_RANGE"
    assert series["candles"] == []
    assert series["forming_candle"] is None
    assert series["gaps"] == []
    assert series["range"] is None
    assert series["quality_summary"]["observed_buckets"] == 0


def test_from_to_range_and_limit_truncation() -> None:
    cycles = [
        make_cycle(BASE + timedelta(minutes=5 * i), price=100.0 + i, row_id=i + 1)
        for i in range(4)
    ]
    cutoff = BASE + timedelta(minutes=15, seconds=30)
    full = run_series(cycles, timeframe="5m", cutoff=cutoff)
    assert [c["bucket_start_utc"] for c in full["candles"]] == [
        iso(BASE), iso(BASE + timedelta(minutes=5)), iso(BASE + timedelta(minutes=10))
    ]
    assert full["forming_candle"]["bucket_start_utc"] == iso(BASE + timedelta(minutes=15))

    limited = run_series(cycles, timeframe="5m", cutoff=cutoff, limit=2)
    assert limited["truncated"] is True
    assert limited["total_observed_buckets_in_range"] == 4
    assert [c["bucket_start_utc"] for c in limited["candles"]] == [iso(BASE + timedelta(minutes=10))]
    assert limited["forming_candle"]["bucket_start_utc"] == iso(BASE + timedelta(minutes=15))
    assert limited["range"] == {
        "from_utc": iso(BASE + timedelta(minutes=10)),
        "to_utc": iso(BASE + timedelta(minutes=20)),
    }
    assert any("truncated" in w for w in limited["warnings"])

    ranged = run_series(
        cycles,
        timeframe="5m",
        cutoff=cutoff,
        from_utc=BASE + timedelta(minutes=5),
        to_utc=BASE + timedelta(minutes=15),
    )
    assert [c["bucket_start_utc"] for c in ranged["candles"]] == [
        iso(BASE + timedelta(minutes=5)),
        iso(BASE + timedelta(minutes=10)),
    ]
    assert ranged["forming_candle"] is None
    assert ranged["range"] == {
        "from_utc": iso(BASE + timedelta(minutes=5)),
        "to_utc": iso(BASE + timedelta(minutes=15)),
    }

    empty = run_series(
        cycles,
        timeframe="5m",
        cutoff=cutoff,
        from_utc=BASE + timedelta(minutes=30),
        to_utc=BASE + timedelta(minutes=35),
    )
    assert empty["state"] == "NO_DATA_IN_RANGE"
    assert empty["candles"] == []
    assert empty["range"] is None


def test_leading_gap_reported_when_from_precedes_first_observation() -> None:
    cycles = [
        make_cycle(BASE + timedelta(minutes=15), price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=25), price=110.0, row_id=2),
    ]
    series = run_series(
        cycles,
        timeframe="5m",
        cutoff=BASE + timedelta(minutes=35),
        from_utc=BASE,
        to_utc=BASE + timedelta(minutes=30),
    )
    assert [c["bucket_start_utc"] for c in series["candles"]] == [
        iso(BASE + timedelta(minutes=15)),
        iso(BASE + timedelta(minutes=25)),
    ]
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE),
            "end_utc": iso(BASE + timedelta(minutes=15)),
            "buckets_missing": 3,
            "timeframe": "5m",
        },
        {
            "start_utc": iso(BASE + timedelta(minutes=20)),
            "end_utc": iso(BASE + timedelta(minutes=25)),
            "buckets_missing": 1,
            "timeframe": "5m",
        },
    ]
    assert series["range"] == {
        "from_utc": iso(BASE),
        "to_utc": iso(BASE + timedelta(minutes=30)),
    }
    assert series["quality_summary"]["missing_buckets"] == 4
    assert series["quality_summary"]["gap_count"] == 2
    assert series["quality_summary"]["largest_gap_seconds"] == 900.0


def test_gap_never_includes_forming_cutoff_bucket() -> None:
    cycles = [make_cycle(BASE, price=100.0, row_id=1)]
    series = run_series(
        cycles,
        timeframe="5m",
        cutoff=BASE + timedelta(minutes=12),
        to_utc=BASE + timedelta(minutes=30),
    )
    assert series["forming_candle"] is None
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE + timedelta(minutes=5)),
            "end_utc": iso(BASE + timedelta(minutes=10)),
            "buckets_missing": 1,
            "timeframe": "5m",
        }
    ]
    assert series["range"] == {
        "from_utc": iso(BASE),
        "to_utc": iso(BASE + timedelta(minutes=10)),
    }
    assert series["quality_summary"]["gap_count"] == 1
    assert series["quality_summary"]["missing_buckets"] == 1


def test_gap_does_not_extend_past_aligned_cutoff() -> None:
    cycles = [make_cycle(BASE, price=100.0, row_id=1)]
    series = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=15))
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE + timedelta(minutes=5)),
            "end_utc": iso(BASE + timedelta(minutes=15)),
            "buckets_missing": 2,
            "timeframe": "5m",
        }
    ]
    assert series["range"] == {
        "from_utc": iso(BASE),
        "to_utc": iso(BASE + timedelta(minutes=15)),
    }


def test_empty_bounded_window_reports_gap_not_candles() -> None:
    cycles = [make_cycle(BASE, price=100.0, row_id=1)]
    series = run_series(
        cycles,
        timeframe="5m",
        cutoff=BASE + timedelta(minutes=25),
        from_utc=BASE + timedelta(minutes=10),
        to_utc=BASE + timedelta(minutes=20),
    )
    assert series["state"] == "NO_DATA_IN_RANGE"
    assert series["candles"] == []
    assert series["forming_candle"] is None
    assert series["gaps"] == [
        {
            "start_utc": iso(BASE + timedelta(minutes=10)),
            "end_utc": iso(BASE + timedelta(minutes=20)),
            "buckets_missing": 2,
            "timeframe": "5m",
        }
    ]
    assert series["quality_summary"]["gap_count"] == 1
    assert series["quality_summary"]["missing_buckets"] == 2
    assert series["range"] == {
        "from_utc": iso(BASE + timedelta(minutes=10)),
        "to_utc": iso(BASE + timedelta(minutes=20)),
    }


def test_no_candles_and_no_gaps_keeps_range_null() -> None:
    # Empty store: no observed candles and no elapsed closed buckets.
    empty_store = run_series([], timeframe="5m", cutoff=BASE + timedelta(minutes=5))
    assert empty_store["candles"] == []
    assert empty_store["forming_candle"] is None
    assert empty_store["gaps"] == []
    assert empty_store["range"] is None

    # Bounded window entirely after the cutoff: no candles and no gaps.
    after_cutoff = run_series(
        [make_cycle(BASE, price=100.0, row_id=1)],
        timeframe="5m",
        cutoff=BASE + timedelta(minutes=5),
        from_utc=BASE + timedelta(minutes=30),
        to_utc=BASE + timedelta(minutes=40),
    )
    assert after_cutoff["state"] == "NO_DATA_IN_RANGE"
    assert after_cutoff["candles"] == []
    assert after_cutoff["gaps"] == []
    assert after_cutoff["range"] is None


def test_rejection_summary_is_scoped_to_requested_window() -> None:
    cycles = [
        make_cycle(BASE, updated=BASE - timedelta(seconds=300), price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=5, seconds=5), price=101.0, row_id=2),
        make_cycle(BASE + timedelta(minutes=5, seconds=10), ok=False, row_id=3),
        make_cycle(BASE + timedelta(minutes=10, seconds=10), ok=False, row_id=4),
    ]
    series = run_series(
        cycles,
        timeframe="5m",
        cutoff=BASE + timedelta(minutes=15),
        from_utc=BASE + timedelta(minutes=5),
        to_utc=BASE + timedelta(minutes=10),
    )
    assert series["state"] == "AVAILABLE"
    assert [c["bucket_start_utc"] for c in series["candles"]] == [iso(BASE + timedelta(minutes=5))]
    reasons = series["quality_summary"]["rejected_samples_by_reason"]
    assert reasons["endpoint_failed"] == 1
    assert reasons["stale_source"] == 0
    # The candle's own bucket-scoped rejection count is unchanged.
    assert series["candles"][0]["quality"]["endpoint_failure_count"] == 1

    unbounded = run_series(cycles, timeframe="5m", cutoff=BASE + timedelta(minutes=15))
    all_reasons = unbounded["quality_summary"]["rejected_samples_by_reason"]
    assert all_reasons["stale_source"] == 1
    assert all_reasons["endpoint_failed"] == 2


def test_invalid_aggregate_parameters_rejected() -> None:
    with pytest.raises(ValueError):
        run_series([], timeframe="5m", cutoff=BASE, limit=0)
    with pytest.raises(ValueError):
        run_series([], timeframe="5m", cutoff=BASE, limit=-1)
    with pytest.raises(ValueError):
        run_series([], timeframe="5m", cutoff=BASE, limit=10001)
    with pytest.raises(ValueError):
        aggregate_candles([], [], None, timeframe="5m", cutoff=BASE, limit="5")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run_series(
            [], timeframe="5m", cutoff=BASE,
            from_utc=BASE + timedelta(minutes=10), to_utc=BASE,
        )
    with pytest.raises(ValueError):
        run_series([], timeframe="5m", cutoff=BASE, from_utc=BASE.replace(tzinfo=None))


# ===========================================================================
# PROVIDER, STORAGE AND MODE ISOLATION
# ===========================================================================


def live_store(tmp_path: Path, name: str = "market.sqlite3", **kwargs) -> Path:
    cycles = kwargs.pop(
        "cycles",
        [make_cycle(BASE + timedelta(seconds=i * 30), price=5200.0 + i, row_id=i + 1) for i in range(4)],
    )
    return create_store(tmp_path / name, cycles, **kwargs)


def test_provider_live_store_status_and_candles(tmp_path: Path) -> None:
    path = live_store(tmp_path)
    before_hash = sha256_file(path)
    before_entries = sorted(p.name for p in tmp_path.iterdir())
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    now = BASE + timedelta(seconds=120)

    status = provider.status(now)
    assert status["schema_version"] == "gsi.market-status/0.1"
    assert status["ok"] is True
    assert status["symbol"] == "XAUUSD"
    assert status["provider_id"] == "gold-api-snapshot-store"
    assert status["data_mode"] == "LIVE"
    assert status["simulated"] is False
    assert status["price_included"] is False
    assert status["data_state"] == "AVAILABLE"
    assert status["bar_basis"] == "periodic_last_price_snapshots"
    assert status["source_class"] == "sample-derived"
    assert status["is_exchange_ohlc"] is False
    assert status["volume_supported"] is False
    assert "SAMPLE-DERIVED" in status["disclosure"]
    assert status["source"]["endpoint_key"] == "gold_usd"
    assert status["source"]["endpoint_url"] == "https://api.gold-api.com/price/XAU"
    assert status["source"]["expected_currency"] == "USD"
    assert status["capabilities"]["supports_tick"] is False
    assert status["capabilities"]["supports_historical_ohlc"] is False
    assert status["capabilities"]["supports_volume"] is False
    assert status["capabilities"]["observation_cadence_seconds"] == 30
    assert status["capabilities"]["update_mechanism"] == "polled_snapshots"
    assert status["timeframes_supported"] == ["5m", "15m", "1h", "4h", "1D"]
    assert status["storage"] == {
        "read_only": True,
        "sqlite_uri_mode": "ro",
        "query_only": True,
        "required_stored_mode": "LIVE",
        "stored_mode": "LIVE",
        "mode_source": "meta.mode",
    }
    assert status["freshness"]["state"] == "LIVE"
    assert status["freshness"]["age_seconds"] == 35.0
    assert status["freshness"]["limit_seconds"] == 90.0
    assert status["freshness"]["latest_accepted_observation_utc"] == iso(BASE + timedelta(seconds=90))
    assert status["freshness"]["latest_accepted_source_time_utc"] == iso(BASE + timedelta(seconds=85))
    assert status["connection"]["state"] == "CONNECTED"
    assert status["connection"]["consecutive_failures"] == 0
    assert status["connection"]["last_error"] is None
    assert status["connection"]["last_attempt_utc"] == iso(BASE + timedelta(seconds=90))
    assert status["connection"]["last_success_utc"] == iso(BASE + timedelta(seconds=90))
    assert status["observations"]["cycles_considered"] == 4
    assert status["observations"]["accepted_unique"] == 4
    assert status["observations"]["rejected_total"] == 0
    assert status["observations"]["observation_time_field"] == "cycle_completed_at"
    assert status["observations"]["source_timestamp_field"] == "updatedAt"
    assert status["latest_observation"]["observation_time_utc"] == iso(BASE + timedelta(seconds=90))
    assert status["latest_observation"]["source_time_utc"] == iso(BASE + timedelta(seconds=85))
    assert "price" not in status["latest_observation"]
    status_text = json.dumps(status)
    assert "5200.0" not in status_text
    assert "5203.0" not in status_text

    series = provider.candles("5m", now=now)
    assert series["schema_version"] == "gsi.chart-candles/0.1"
    assert series["ok"] is True
    assert series["symbol"] == "XAUUSD"
    assert series["timeframe"] == "5m"
    assert series["interval_seconds"] == 300
    assert series["state"] == "AVAILABLE"
    assert series["bar_basis"] == "periodic_last_price_snapshots"
    assert series["source_class"] == "sample-derived"
    assert series["is_exchange_ohlc"] is False
    assert series["volume_supported"] is False
    assert series["data_mode"] == "LIVE"
    assert series["simulated"] is False
    assert "SAMPLE-DERIVED" in series["disclosure"]
    assert series["request"] == {"timeframe": "5m", "from_utc": None, "to_utc": None, "limit": 2000}
    assert series["storage"]["read_only"] is True
    assert series["freshness"]["state"] == "LIVE"
    forming = series["forming_candle"]
    assert forming["open"] == 5200.0
    assert forming["high"] == 5203.0
    assert forming["low"] == 5200.0
    assert forming["close"] == 5203.0
    assert forming["volume"] is None
    assert forming["is_closed"] is False
    assert forming["is_complete"] is False
    assert "forming" in forming["quality"]["flags"]
    assert series["candles"] == []
    assert series["gaps"] == []

    assert sha256_file(path) == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


def test_provider_status_stale_freshness_and_boundary(tmp_path: Path) -> None:
    # The fixture's source timestamp (updatedAt) is BASE - 5 s.
    path = live_store(tmp_path, cycles=[make_cycle(BASE, price=5200.0, row_id=1)])
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    fresh = provider.status(BASE + timedelta(seconds=85))
    assert fresh["freshness"]["state"] == "LIVE"
    assert fresh["freshness"]["age_seconds"] == 90.0
    assert fresh["freshness"]["latest_accepted_source_time_utc"] == iso(BASE - timedelta(seconds=5))
    assert fresh["connection"]["state"] == "CONNECTED"
    stale = provider.status(BASE + timedelta(seconds=120))
    assert stale["freshness"]["state"] == "STALE"
    assert stale["freshness"]["age_seconds"] == 125.0
    assert stale["connection"]["state"] == "STALE"
    assert stale["data_state"] == "AVAILABLE"
    assert any("STALE" in w for w in stale["warnings"])
    series = provider.candles("5m", now=BASE + timedelta(seconds=120))
    assert series["freshness"]["state"] == "STALE"


def test_freshness_age_is_measured_from_source_timestamp(tmp_path: Path) -> None:
    # The poll cycle completed at BASE with an 80 s old source timestamp, so the
    # observation is admitted. At BASE + 20 s the observation is only 20 s old
    # but the source data is 100 s old and must be STALE.
    cycle = make_cycle(BASE, updated=BASE - timedelta(seconds=80), price=5200.0, row_id=1)
    path = live_store(tmp_path, cycles=[cycle])
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    status = provider.status(BASE + timedelta(seconds=20))
    assert status["observations"]["accepted_unique"] == 1
    assert status["freshness"]["state"] == "STALE"
    assert status["freshness"]["age_seconds"] == 100.0
    assert status["freshness"]["latest_accepted_observation_utc"] == iso(BASE)
    assert status["freshness"]["latest_accepted_source_time_utc"] == iso(BASE - timedelta(seconds=80))
    assert status["connection"]["state"] == "STALE"
    boundary = provider.status(BASE + timedelta(seconds=10))
    assert boundary["freshness"]["state"] == "LIVE"
    assert boundary["freshness"]["age_seconds"] == 90.0


def test_provider_empty_store_and_missing_database_unavailable(tmp_path: Path) -> None:
    empty_path = create_store(tmp_path / "empty.sqlite3", [], stored_mode="LIVE")
    provider = GoldApiSnapshotProvider(empty_path, expected_stored_mode="LIVE")
    now = BASE + timedelta(seconds=10)
    status = provider.status(now)
    assert status["data_state"] == "UNAVAILABLE"
    assert status["connection"]["state"] == "UNAVAILABLE"
    assert status["freshness"]["state"] == "UNAVAILABLE"
    assert status["observations"]["accepted_unique"] == 0
    assert status["latest_observation"] is None
    assert status["storage"]["stored_mode"] == "LIVE"
    assert any("No stored market data" in w for w in status["warnings"])
    series = provider.candles("1D", now=now)
    assert series["state"] == "UNAVAILABLE"
    assert series["candles"] == []
    assert series["forming_candle"] is None
    assert series["gaps"] == []
    assert series["range"] is None
    assert series["quality_summary"]["observed_buckets"] == 0
    assert any("No stored market data" in w for w in series["warnings"])

    missing_path = tmp_path / "does-not-exist.sqlite3"
    missing = GoldApiSnapshotProvider(missing_path, expected_stored_mode="LIVE")
    missing_status = missing.status(now)
    assert missing_status["data_state"] == "UNAVAILABLE"
    assert missing_status["storage"]["stored_mode"] is None
    missing_series = missing.candles("5m", now=now)
    assert missing_series["state"] == "UNAVAILABLE"
    assert not missing_path.exists()
    assert not (tmp_path / "does-not-exist.sqlite3-wal").exists()


def test_provider_diagnostics_for_trailing_rejections(tmp_path: Path) -> None:
    cycles = [
        make_cycle(BASE, price=5200.0, row_id=1),
        make_cycle(BASE + timedelta(seconds=30), price=5201.0, ok=False, row_id=2),
    ]
    path = create_store(tmp_path / "diag.sqlite3", cycles, stored_mode="LIVE")
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    status = provider.status(BASE + timedelta(seconds=35))
    assert status["data_state"] == "AVAILABLE"
    assert status["observations"]["accepted_unique"] == 1
    assert status["observations"]["rejected_total"] == 1
    assert status["observations"]["rejection_reasons"]["endpoint_failed"] == 1
    assert status["observations"]["trailing_rejected_cycles"] == 1
    assert status["observations"]["last_rejection_reason"] == "endpoint_failed"
    assert status["connection"]["state"] == "CONNECTED"
    assert status["connection"]["consecutive_failures"] == 1
    assert status["connection"]["last_error"] == "endpoint_failed"
    assert status["connection"]["last_attempt_utc"] == iso(BASE + timedelta(seconds=30))
    assert status["connection"]["last_success_utc"] == iso(BASE)
    assert any("endpoint_failed" in w for w in status["warnings"])

    only_bad = create_store(
        tmp_path / "allbad.sqlite3",
        [make_cycle(BASE, price=5200.0, ok=False, row_id=1)],
        stored_mode="LIVE",
    )
    bad_provider = GoldApiSnapshotProvider(only_bad, expected_stored_mode="LIVE")
    bad_status = bad_provider.status(BASE + timedelta(seconds=35))
    assert bad_status["data_state"] == "NO_VALID_OBSERVATIONS"
    assert bad_status["connection"]["state"] == "UNAVAILABLE"
    assert bad_status["freshness"]["state"] == "UNAVAILABLE"
    assert bad_status["observations"]["rejected_total"] == 1
    series = bad_provider.candles("5m", now=BASE + timedelta(seconds=35))
    assert series["state"] == "NO_VALID_OBSERVATIONS"
    assert series["candles"] == []


def test_provider_excludes_cycles_after_cutoff(tmp_path: Path) -> None:
    cycles = [
        make_cycle(BASE, price=100.0, row_id=1),
        make_cycle(BASE + timedelta(minutes=10), price=999.0, row_id=2),
    ]
    path = create_store(tmp_path / "causal.sqlite3", cycles, stored_mode="LIVE")
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    now = BASE + timedelta(minutes=2)
    status = provider.status(now)
    assert status["observations"]["cycles_excluded_after_cutoff"] == 1
    assert status["observations"]["accepted_unique"] == 1
    series = provider.candles("5m", now=now)
    assert series["forming_candle"]["close"] == 100.0
    assert "999.0" not in json.dumps(series["candles"]) + json.dumps(series["forming_candle"])


def test_provider_stricter_source_age_policy(tmp_path: Path) -> None:
    path = live_store(
        tmp_path,
        cycles=[make_cycle(BASE, updated=BASE - timedelta(seconds=45), price=5200.0, row_id=1)],
    )
    default = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    strict = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE", max_source_age_seconds=30.0)
    assert default.status(BASE)["observations"]["accepted_unique"] == 1
    strict_status = strict.status(BASE)
    assert strict_status["observations"]["accepted_unique"] == 0
    assert strict_status["observations"]["rejection_reasons"]["stale_source"] == 1
    assert strict_status["observations"]["max_source_age_seconds"] == 30.0


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        ({"meta_table": False}, "no meta table"),
        ({"mode_rows": []}, "meta.mode"),
        ({"mode_rows": ["SIMULATED"]}, "SIMULATED"),
        ({"mode_rows": ["live"]}, "meta.mode"),
        ({"mode_rows": [" LIVE"]}, "meta.mode"),
        ({"mode_rows": ["LIVE "]}, "meta.mode"),
        ({"mode_rows": [""]}, "meta.mode"),
        ({"mode_rows": ["PROD"]}, "meta.mode"),
        ({"mode_rows": ["LIVE", "LIVE"]}, "malformed"),
    ],
)
def test_provider_rejects_missing_or_malformed_mode_metadata(
    tmp_path: Path, kwargs: dict, reason: str
) -> None:
    path = create_store(tmp_path / "badmode.sqlite3", [make_cycle(BASE, price=5200.0, row_id=1)], **kwargs)
    before = sha256_file(path)
    entries = sorted(p.name for p in tmp_path.iterdir())
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    with pytest.raises(ModeIsolationError) as excinfo:
        provider.status(BASE + timedelta(seconds=10))
    assert reason in str(excinfo.value)
    with pytest.raises(ModeIsolationError):
        provider.candles("5m", now=BASE + timedelta(seconds=10))
    assert sha256_file(path) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == entries


def test_provider_rejects_simulated_database_for_live_data(tmp_path: Path) -> None:
    # Filename is never trusted: a file named live.sqlite3 with stored
    # meta.mode SIMULATED must still be rejected for live data.
    path = live_store(tmp_path, name="live.sqlite3", stored_mode="SIMULATED")
    before = sha256_file(path)
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    with pytest.raises(ModeIsolationError) as excinfo:
        provider.status(BASE + timedelta(seconds=10))
    message = str(excinfo.value)
    assert "SIMULATED" in message
    assert "'LIVE'" in message
    assert "filename/path is not trusted" in message
    with pytest.raises(ModeIsolationError):
        provider.candles("5m", now=BASE + timedelta(seconds=10))
    assert sha256_file(path) == before

    # A LIVE-labelled database named simulated.sqlite3 is accepted by a live provider.
    live_named_sim = live_store(tmp_path, name="simulated.sqlite3", stored_mode="LIVE")
    ok_provider = GoldApiSnapshotProvider(live_named_sim, expected_stored_mode="LIVE")
    assert ok_provider.status(BASE + timedelta(seconds=120))["observations"]["accepted_unique"] == 4


def test_provider_rejects_live_database_for_simulated_mode(tmp_path: Path) -> None:
    path = live_store(tmp_path, name="simulated.sqlite3", stored_mode="LIVE")
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="SIMULATED")
    with pytest.raises(ModeIsolationError) as excinfo:
        provider.status(BASE + timedelta(seconds=10))
    assert "LIVE" in str(excinfo.value)
    assert "SIMULATED" in str(excinfo.value)


def test_provider_rejects_missing_raw_cycles_table_and_non_sqlite_file(tmp_path: Path) -> None:
    no_cycles = create_store(tmp_path / "nocycles.sqlite3", [], stored_mode="LIVE", cycles_table=False)
    provider = GoldApiSnapshotProvider(no_cycles, expected_stored_mode="LIVE")
    with pytest.raises(StorageError):
        provider.status(BASE)
    with pytest.raises(StorageError):
        provider.candles("5m", now=BASE)

    garbage = tmp_path / "garbage.sqlite3"
    garbage.write_bytes(b"this is not a sqlite database")
    before = sha256_file(garbage)
    garbage_provider = GoldApiSnapshotProvider(garbage, expected_stored_mode="LIVE")
    with pytest.raises(StorageError):
        garbage_provider.status(BASE)
    with pytest.raises(StorageError):
        garbage_provider.candles("5m", now=BASE)
    assert sha256_file(garbage) == before


def test_provider_simulated_mode_labels_and_isolated_read(tmp_path: Path) -> None:
    path = live_store(tmp_path, stored_mode="SIMULATED")
    before_hash = sha256_file(path)
    entries = sorted(p.name for p in tmp_path.iterdir())
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="SIMULATED")
    now = BASE + timedelta(seconds=120)
    status = provider.status(now)
    assert status["data_mode"] == "SIMULATED"
    assert status["simulated"] is True
    assert status["storage"]["stored_mode"] == "SIMULATED"
    assert status["storage"]["required_stored_mode"] == "SIMULATED"
    assert any("SIMULATED" in w for w in status["warnings"])
    assert status["observations"]["accepted_unique"] == 4
    series = provider.candles("5m", now=now)
    assert series["data_mode"] == "SIMULATED"
    assert series["simulated"] is True
    assert series["forming_candle"]["provenance"] == "SIMULATED"
    assert any("SIMULATED" in w for w in series["warnings"])
    assert any("SAMPLE-DERIVED" in w for w in series["warnings"])
    assert sha256_file(path) == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == entries


def test_provider_read_only_hash_and_entries_unchanged(tmp_path: Path) -> None:
    path = live_store(tmp_path)
    before_hash = sha256_file(path)
    entries = sorted(p.name for p in tmp_path.iterdir())
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    now = BASE + timedelta(seconds=120)
    provider.load_cycles_readonly()
    provider.status(now)
    provider.candles("5m", now=now)
    provider.candles("15m", now=now, from_utc=BASE, to_utc=BASE + timedelta(minutes=15), limit=5)
    assert sha256_file(path) == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == entries


def test_provider_rejects_naive_now_and_invalid_arguments(tmp_path: Path) -> None:
    path = live_store(tmp_path)
    provider = GoldApiSnapshotProvider(path, expected_stored_mode="LIVE")
    with pytest.raises(ValueError):
        provider.status(BASE.replace(tzinfo=None))
    with pytest.raises(ValueError):
        provider.candles("1m", now=BASE)
    with pytest.raises(ValueError):
        provider.candles("5m", now=BASE, limit=0)
    with pytest.raises(ValueError):
        provider.candles("5m", now=BASE, limit=10001)
    with pytest.raises(ValueError):
        provider.candles("5m", now=BASE, from_utc=BASE + timedelta(minutes=5), to_utc=BASE)
    with pytest.raises(ValueError):
        GoldApiSnapshotProvider(path, expected_stored_mode="OTHER")
