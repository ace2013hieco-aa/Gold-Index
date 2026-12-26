"""Tests for the read-only aggregate live-observation inventory tool."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import live_inventory as li  # noqa: E402

UTC = timezone.utc
BASE = datetime(2026, 12, 23, 0, 0, 0, tzinfo=UTC)
LIVE_DB = ROOT / "runtime" / "live.sqlite3"


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def init_test_db(
    path: Path,
    *,
    mode: str | None = "LIVE",
    include_meta_table: bool = True,
    raw_cycles: bool = True,
) -> None:
    """Create a small test DB; ``meta.mode`` is stored exactly as given."""
    conn = sqlite3.connect(path)
    try:
        if include_meta_table:
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            if mode is not None:
                conn.execute("INSERT INTO meta(key, value) VALUES ('mode', ?)", (mode,))
        if raw_cycles:
            conn.execute(
                "CREATE TABLE raw_cycles (id INTEGER PRIMARY KEY, completed_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )
        conn.commit()
    finally:
        conn.close()


def make_cycle(
    completed: datetime,
    *,
    updated: datetime | None = None,
    price: float = 5200.123456789,
    currency: str = "USD",
    symbol: str = "XAU",
    endpoint_key: str = "gold_usd",
    ok: bool = True,
    row_id: int | None = None,
    payload_override: object | None = None,
) -> dict:
    if payload_override is not None:
        payload = payload_override
    else:
        if ok and updated is None:
            updated = completed - timedelta(seconds=5)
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
                        "updatedAt": iso(updated) if updated is not None else None,
                    },
                }
            }
        }
    return {
        "id": row_id if row_id is not None else 1,
        "completed_at": iso(completed),
        "payload": payload,
    }


def make_many(start: datetime, count: int, step_seconds: float = 30.0) -> list[dict]:
    cycles = []
    for i in range(count):
        completed = start + timedelta(seconds=i * step_seconds)
        cycles.append(make_cycle(completed, row_id=i + 1))
    return cycles


def test_valid_cycle_accepted_and_price_never_emitted() -> None:
    price = 5219.080635650001
    cycles = [make_cycle(BASE, price=price, row_id=1)]
    report = li.analyze_cycles(cycles)
    assert report["observations"]["unique_accepted"] == 1
    assert report["observations"]["rejected_cycles"] == 0
    assert report["observations"]["first_accepted_utc"] == iso(BASE)
    assert report["aggregate_only"] is True
    assert report["contains_raw_prices"] is False
    serialized = json.dumps(report)
    assert "5219.080635650001" not in serialized
    assert "price" not in report["observations"]
    assert report["policy"]["endpoint_key"] == "gold_usd"
    assert report["policy"]["endpoint_url"] == "https://api.gold-api.com/price/XAU"
    assert report["policy"]["expected_currency"] == "USD"


def test_uses_only_gold_usd_endpoint_not_other_endpoints() -> None:
    completed = BASE
    updated = completed - timedelta(seconds=5)
    # Valid payload exists only under cad_per_usd; gold_usd is failed.
    cycle = {
        "id": 1,
        "completed_at": iso(completed),
        "payload": {
            "endpoints": {
                "gold_usd": {"ok": False, "error": "timeout"},
                "cad_per_usd": {
                    "ok": True,
                    "payload": {
                        "symbol": "XAU",
                        "price": 5219.08,
                        "currency": "CAD",
                        "updatedAt": iso(updated),
                    },
                },
            }
        },
    }
    report = li.analyze_cycles([cycle])
    assert report["observations"]["unique_accepted"] == 0
    assert report["observations"]["rejection_reasons"]["endpoint_failed"] == 1
    assert report["timeframes"]["5m"]["buckets_observed"] == 0


def test_currency_is_validated_from_payload_not_endpoint_key() -> None:
    cycles = [
        make_cycle(BASE, currency="CAD", row_id=1),
        make_cycle(BASE + timedelta(seconds=30), currency="USD", row_id=2),
    ]
    report = li.analyze_cycles(cycles)
    assert report["observations"]["unique_accepted"] == 1
    assert report["observations"]["rejection_reasons"]["currency_mismatch"] == 1


@pytest.mark.parametrize(
    "kwargs, expected_reason",
    [
        ({"endpoint_key": "cad_per_usd"}, "endpoint_missing"),
        ({"ok": False}, "endpoint_failed"),
        ({"symbol": "XAG"}, "symbol_mismatch"),
        ({"currency": "EUR"}, "currency_mismatch"),
        ({"price": 0}, "invalid_price"),
        ({"price": -1.0}, "invalid_price"),
        ({"price": math.nan}, "invalid_price"),
        ({"price": math.inf}, "invalid_price"),
        ({"price": True}, "invalid_price"),
        ({"price": "5200.0"}, "invalid_price"),
    ],
)
def test_invalid_cycles_rejected_with_reason(kwargs: dict, expected_reason: str) -> None:
    if "endpoint_key" in kwargs:
        cycle = make_cycle(BASE, row_id=1, **kwargs)
    else:
        cycle = make_cycle(BASE, row_id=1, **kwargs)
    report = li.analyze_cycles([cycle])
    assert report["observations"]["unique_accepted"] == 0
    assert report["observations"]["rejection_reasons"][expected_reason] == 1


def test_invalid_payload_shapes_and_timestamps_rejected() -> None:
    cycles = [
        {"id": 1, "completed_at": iso(BASE), "payload": "{not json"},
        {"id": 2, "completed_at": iso(BASE + timedelta(seconds=30)), "payload": ["not", "object"]},
        {
            "id": 3,
            "completed_at": iso(BASE + timedelta(seconds=60)),
            "payload": {
                "endpoints": {
                    "gold_usd": {
                        "ok": True,
                        "payload": {
                            "symbol": "XAU",
                            "price": 5200.0,
                            "currency": "USD",
                            "updatedAt": "not-a-timestamp",
                        },
                    }
                }
            },
        },
        {
            "id": 4,
            "completed_at": iso(BASE + timedelta(seconds=90)),
            "payload": {
                "endpoints": {
                    "gold_usd": {
                        "ok": True,
                        "payload": {
                            "symbol": "XAU",
                            "price": 5200.0,
                            "currency": "USD",
                        },
                    }
                }
            },
        },
        {
            "id": 5,
            "completed_at": iso(BASE + timedelta(seconds=120)),
            "payload": {"endpoints": {"gold_usd": {"ok": True, "payload": "not-object"}}},
        },
    ]
    report = li.analyze_cycles(cycles)
    reasons = report["observations"]["rejection_reasons"]
    assert reasons["invalid_cycle_payload"] == 2
    assert reasons["invalid_updated_at"] == 2
    assert reasons["payload_not_object"] == 1
    assert reasons["endpoint_missing"] == 0
    assert report["observations"]["unique_accepted"] == 0


def test_missing_gold_endpoint_is_rejected_without_borrowing_another() -> None:
    cycle = {
        "id": 1,
        "completed_at": iso(BASE),
        "payload": {
            "endpoints": {
                "silver_usd": {
                    "ok": True,
                    "payload": {
                        "symbol": "XAG",
                        "price": 30.0,
                        "currency": "USD",
                        "updatedAt": iso(BASE - timedelta(seconds=5)),
                    },
                }
            }
        },
    }
    report = li.analyze_cycles([cycle])
    assert report["observations"]["rejection_reasons"]["endpoint_missing"] == 1
    assert report["observations"]["unique_accepted"] == 0


def test_future_timestamp_tolerance_and_staleness_boundaries() -> None:
    # updatedAt = completed + 5.0 s is within tolerance (age = -5).
    ok_future = make_cycle(
        BASE, updated=BASE + timedelta(seconds=5), row_id=1
    )
    too_future = make_cycle(
        BASE + timedelta(seconds=30),
        updated=BASE + timedelta(seconds=30 + 5.001),
        row_id=2,
    )
    age_90 = make_cycle(
        BASE + timedelta(seconds=60),
        updated=BASE + timedelta(seconds=60 - 90),
        row_id=3,
    )
    age_90_001 = make_cycle(
        BASE + timedelta(seconds=90),
        updated=BASE + timedelta(seconds=90 - 90.001),
        row_id=4,
    )
    report = li.analyze_cycles(
        [ok_future, too_future, age_90, age_90_001],
        max_source_age_seconds=90.0,
    )
    reasons = report["observations"]["rejection_reasons"]
    assert reasons["future_timestamp"] == 1
    assert reasons["stale_source"] == 1
    assert report["observations"]["unique_accepted"] == 2
    assert report["observations"]["source_age_seconds"]["min"] == -5.0
    assert report["observations"]["source_age_seconds"]["max"] == 90.0


def test_duplicate_source_timestamp_does_not_inflate_samples_or_coverage() -> None:
    completed1 = BASE + timedelta(seconds=15)
    updated = BASE + timedelta(seconds=10)
    cycles = [
        make_cycle(completed1, updated=updated, row_id=1),
        make_cycle(completed1 + timedelta(seconds=30), updated=updated, row_id=2),
        make_cycle(completed1 + timedelta(seconds=60), updated=updated, row_id=3),
    ]
    report = li.analyze_cycles(cycles)
    assert report["observations"]["accepted_before_dedupe"] == 3
    assert report["observations"]["duplicates_removed"] == 2
    assert report["observations"]["unique_accepted"] == 1
    assert report["observations"]["updated_at_duplicates"] == 2
    assert report["observations"]["distinct_source_timestamps"] == 1
    assert report["observations"]["rejection_reasons"]["duplicate_source_timestamp"] == 2
    tf = report["timeframes"]["5m"]
    assert tf["buckets_observed"] == 1
    assert tf["sample_count"]["max"] == 1.0
    assert tf["occupied_slots"]["max"] == 1.0
    assert tf["coverage_ratio"]["max"] == 0.1


def test_two_observations_in_same_30s_slot_do_not_double_coverage() -> None:
    # Different updatedAt timestamps but both land in the first 30 s slot.
    c1 = make_cycle(BASE + timedelta(seconds=2), updated=BASE + timedelta(seconds=1), row_id=1)
    c2 = make_cycle(BASE + timedelta(seconds=20), updated=BASE + timedelta(seconds=19), row_id=2)
    report = li.analyze_cycles([c1, c2])
    tf = report["timeframes"]["5m"]
    assert tf["sample_count"]["max"] == 2.0
    assert tf["occupied_slots"]["max"] == 1.0
    assert tf["coverage_ratio"]["max"] == round(1 / 10, 6)


def test_cutoff_excludes_later_cycles_and_sets_forming_bucket() -> None:
    cycles = make_many(BASE + timedelta(seconds=10), 4, step_seconds=30.0)
    # cycle times: 00:00:10, 00:00:40, 00:01:10, 00:01:40
    cutoff = BASE + timedelta(seconds=40)
    report = li.analyze_cycles(
        cycles,
        cutoff=cutoff,
        cutoff_source="argument",
        detail_timeframes=("5m",),
    )
    assert report["cutoff"]["utc"] == iso(cutoff)
    assert report["cutoff"]["source"] == "argument"
    assert report["cutoff"]["cycles_after_cutoff_excluded"] == 2
    assert report["cycles"]["total_in_scope"] == 2
    assert report["cycles"]["elapsed_seconds"] == 30.0
    assert report["observations"]["unique_accepted"] == 2
    # Cutoff is inside the 00:00-00:05 bucket: the only bucket is forming.
    tf = report["timeframes"]["5m"]
    assert tf["buckets_observed"] == 1
    assert tf["forming_buckets"] == 1
    assert tf["closed_buckets"] == 0
    assert tf["complete_buckets"] == 0
    assert tf["buckets"][0]["forming"] is True


def test_complete_and_partial_utc_buckets_and_daily_not_complete() -> None:
    # 10 observations filling every 30 s slot of the 00:00-00:05 bucket:
    # 00:00:13, 00:00:43, ..., 00:04:43 (slots 0..9), distinct source times.
    cycles = []
    for i in range(10):
        completed = BASE + timedelta(seconds=13 + 30 * i)
        cycles.append(make_cycle(completed, row_id=i + 1))
    cutoff = BASE + timedelta(minutes=5)
    report = li.analyze_cycles(cycles, cutoff=cutoff, detail_timeframes=("5m", "1D"))
    tf = report["timeframes"]["5m"]
    assert tf["buckets_observed"] == 1
    assert tf["closed_buckets"] == 1
    assert tf["complete_buckets"] == 1
    assert tf["buckets"][0]["complete"] is True
    assert tf["buckets"][0]["coverage_ratio"] == 1.0
    assert tf["buckets"][0]["sample_count"] == 10
    # 1D bucket has only 10 of 2,880 slots -> partial and forming at cutoff.
    daily = report["timeframes"]["1D"]
    assert daily["buckets_observed"] == 1
    assert daily["complete_buckets"] == 0
    assert report["daily_completeness"]["complete_daily_candles"] == 0
    assert "0 genuinely complete UTC daily candles" in report["daily_completeness"]["conclusion"]


def test_one_missing_slot_makes_a_closed_bucket_incomplete() -> None:
    cycles = []
    for slot in range(10):
        if slot == 4:
            continue
        # observation near the start of each slot
        completed = BASE + timedelta(seconds=slot * 30 + 5)
        cycles.append(make_cycle(completed, row_id=slot + 1))
    cutoff = BASE + timedelta(minutes=5)
    report = li.analyze_cycles(cycles, cutoff=cutoff, detail_timeframes=("5m",))
    tf = report["timeframes"]["5m"]
    assert tf["closed_buckets"] == 1
    assert tf["complete_buckets"] == 0
    assert tf["incomplete_closed_buckets"] == 1
    bucket = tf["buckets"][0]
    assert bucket["sample_count"] == 9
    assert bucket["occupied_slots"] == 9
    assert bucket["missing_slots"] == 1
    assert bucket["coverage_ratio"] == 0.9
    assert bucket["complete"] is False


def test_full_day_of_observations_is_a_complete_daily_candle() -> None:
    # One observation in every 30-second slot of a UTC day: 2880 accepted samples.
    cycles = []
    for i in range(2880):
        completed = BASE + timedelta(seconds=15 + 30 * i)
        # updatedAt distinct and 5 s older than completion
        t = make_cycle(completed, updated=completed - timedelta(seconds=5), row_id=i + 1)
        cycles.append(t)
    cutoff = BASE + timedelta(days=1)
    report = li.analyze_cycles(cycles, cutoff=cutoff, detail_timeframes=("1D",))
    daily = report["timeframes"]["1D"]
    assert daily["buckets_observed"] == 1
    assert daily["closed_buckets"] == 1
    assert daily["complete_buckets"] == 1
    assert daily["coverage_ratio"]["max"] == 1.0
    assert report["daily_completeness"]["complete_daily_candles"] == 1
    assert report["daily_completeness"]["complete_daily_bucket_starts"] == [iso(BASE)]


def test_gap_distribution_usable_time_and_percentile_method() -> None:
    assert li.percentile([10.0, 20.0, 30.0, 40.0], 0.95) == pytest.approx(38.5)
    assert li.percentile([], 0.95) is None
    # accepted gaps: 30, 30, 200, 30
    times = [
        BASE,
        BASE + timedelta(seconds=30),
        BASE + timedelta(seconds=60),
        BASE + timedelta(seconds=260),
        BASE + timedelta(seconds=290),
    ]
    cycles = [
        make_cycle(t, updated=t - timedelta(seconds=5), row_id=i + 1)
        for i, t in enumerate(times)
    ]
    report = li.analyze_cycles(cycles, usable_threshold_seconds=120.0)
    gaps = report["accepted_observation_gaps"]
    assert gaps["count"] == 4
    assert gaps["seconds"]["min"] == 30.0
    assert gaps["seconds"]["median"] == 30.0
    assert gaps["seconds"]["max"] == 200.0
    assert gaps["greater_than_gap_threshold_count"] == 1
    assert sum(b["count"] for b in gaps["distribution"]) == 4
    usable = report["usable_data"]
    assert usable["usable_seconds"] == 90.0
    assert usable["excluded_gap_seconds"] == 200.0
    assert usable["excluded_gap_count"] == 1
    assert usable["accepted_span_seconds"] == 290.0
    assert usable["by_threshold"]["60"]["usable_seconds"] == 90.0
    assert usable["by_threshold"]["60"]["excluded_gap_seconds"] == 200.0


def test_empty_buckets_are_not_filled_or_observed() -> None:
    cycles = [
        make_cycle(BASE + timedelta(seconds=15), row_id=1),
        make_cycle(BASE + timedelta(minutes=20), row_id=2),
    ]
    report = li.analyze_cycles(
        cycles, cutoff=BASE + timedelta(minutes=25), detail_timeframes=("5m", "1D")
    )
    tf = report["timeframes"]["5m"]
    # Observed buckets only (00:00 and 00:20), not the empty 00:05/00:10/00:15 buckets.
    assert tf["buckets_observed"] == 2
    assert [b["bucket_start_utc"] for b in tf["buckets"]] == [iso(BASE), iso(BASE + timedelta(minutes=20))]
    assert tf["complete_buckets"] == 0
    assert tf["buckets"][0]["sample_count"] == 1
    assert tf["buckets"][1]["sample_count"] == 1
    assert report["cycles"]["nominal_slots_total"] == 39.5


def test_per_day_overlaps_nominal_slots_and_dates_touched() -> None:
    # Spans two UTC dates: 23:59:00 to 00:01:00 (120 s elapsed, 2 dates touched).
    start = datetime(2026, 12, 23, 23, 59, 0, tzinfo=UTC)
    cycles = make_many(start, 5, step_seconds=30.0)  # 23:59:00 .. 00:01:00
    report = li.analyze_cycles(cycles)
    cycles_meta = report["cycles"]
    assert cycles_meta["total_in_scope"] == 5
    assert cycles_meta["elapsed_seconds"] == 120.0
    assert cycles_meta["utc_dates_touched"] == ["2026-12-23", "2026-12-24"]
    assert cycles_meta["utc_date_count"] == 2
    assert cycles_meta["nominal_slots_total"] == 4.0
    rows = {row["date"]: row for row in cycles_meta["per_utc_day"]}
    assert rows["2026-12-23"]["cycles"] == 2  # 23:59:00, 23:59:30
    assert rows["2026-12-24"]["cycles"] == 3  # 00:00:00, 00:00:30, 00:01:00
    assert rows["2026-12-23"]["overlap_seconds"] == 60.0
    assert rows["2026-12-24"]["overlap_seconds"] == 60.0
    assert rows["2026-12-23"]["nominal_slots"] == 2.0
    assert rows["2026-12-24"]["nominal_slots"] == 2.0


def test_missing_database_is_explicit_and_not_created(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "does-not-exist.sqlite3"
    with pytest.raises(li.InventoryError) as exc_info:
        li.load_live_cycles(missing)
    assert "not found" in str(exc_info.value)
    assert not missing.exists()
    code = li.main(["--db", str(missing)])
    assert code == 2
    assert not missing.exists()
    err = capsys.readouterr().err
    assert "not found" in err
    assert "no inventory computed" in err


def test_cli_json_and_database_read_only(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "live.sqlite3"
    init_test_db(db_path, mode="LIVE")
    conn = sqlite3.connect(db_path)
    price = 5234.567891234
    for i in range(3):
        completed = BASE + timedelta(seconds=10 + 30 * i)
        cycle = make_cycle(completed, price=price, row_id=i + 1)
        conn.execute(
            "INSERT INTO raw_cycles(id, completed_at, payload) VALUES (?, ?, ?)",
            (i + 1, cycle["completed_at"], json.dumps(cycle["payload"])),
        )
    # A cycle after the explicit cutoff must be excluded.
    later = BASE + timedelta(days=2)
    later_cycle = make_cycle(later, row_id=99)
    conn.execute(
        "INSERT INTO raw_cycles(id, completed_at, payload) VALUES (?, ?, ?)",
        (99, later_cycle["completed_at"], json.dumps(later_cycle["payload"])),
    )
    conn.commit()
    conn.close()
    before_bytes = db_path.read_bytes()
    before_hash = hashlib.sha256(before_bytes).hexdigest()
    before_entries = sorted(p.name for p in tmp_path.iterdir())

    cutoff = iso(BASE + timedelta(seconds=100))
    code = li.main(["--db", str(db_path), "--cutoff", cutoff, "--json"])
    assert code == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["schema_version"] == li.SCHEMA_VERSION
    assert report["cutoff"]["cycles_after_cutoff_excluded"] == 1
    assert report["cycles"]["total_in_scope"] == 3
    assert report["observations"]["unique_accepted"] == 3
    assert "5234.567891234" not in out
    assert report["source_database"]["sqlite_uri_mode"] == "ro"
    assert report["source_database"]["stored_mode"] == "LIVE"
    assert report["source_database"]["stored_mode_source"] == "meta.mode"
    assert report["source_database"]["query_only"] is True
    assert report["policy"]["required_stored_mode"] == "LIVE"
    assert report["policy"]["stored_mode_source"] == "meta.mode"

    # Text mode also works and never prints the price.
    code = li.main(["--db", str(db_path), "--cutoff", cutoff])
    assert code == 0
    text = capsys.readouterr().out
    assert "aggregate metadata only" in text
    assert "stored mode LIVE from meta.mode" in text
    assert "5234.567891234" not in text
    assert "Daily completeness:" in text

    after_bytes = db_path.read_bytes()
    assert hashlib.sha256(after_bytes).hexdigest() == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


def test_invalid_arguments_raise_or_exit_2(tmp_path: Path, capsys) -> None:
    with pytest.raises(li.InventoryError):
        li.analyze_cycles([])
    with pytest.raises(li.InventoryError):
        li.analyze_cycles([{"id": 1, "completed_at": "bad", "payload": {}}])
    with pytest.raises(li.InventoryError):
        li.analyze_cycles([make_cycle(BASE)], detail_timeframes=("2m",))
    code = li.main(["--db", str(tmp_path / "missing.sqlite3"), "--cutoff", "bad"])
    assert code == 2
    assert "error:" in capsys.readouterr().err


# --- LIVE/SIMULATED stored-mode isolation -----------------------------------

RAW_PRICE = 5999.123456789


def add_test_cycle(path: Path, price: float = RAW_PRICE) -> None:
    cycle = make_cycle(BASE, price=price, row_id=1)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO raw_cycles(id, completed_at, payload) VALUES (?, ?, ?)",
            (1, cycle["completed_at"], json.dumps(cycle["payload"])),
        )
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "bad_mode",
    ["SIMULATED", "simulated", "live", " LIVE", "LIVE ", "", "TEST", "UNKNOWN", 0, 1, True],
)
def test_validate_stored_mode_rejects_everything_except_exact_live(bad_mode: object) -> None:
    assert li.validate_stored_mode("LIVE") == "LIVE"
    with pytest.raises(li.InventoryError):
        li.validate_stored_mode(bad_mode)


def test_validate_stored_mode_rejects_missing_value() -> None:
    with pytest.raises(li.InventoryError) as exc_info:
        li.validate_stored_mode(None)
    assert "missing" in str(exc_info.value)
    assert "filename/path is not trusted" in str(exc_info.value)


def test_live_db_accepted_and_simulated_db_rejected_regardless_of_filename(
    tmp_path: Path,
) -> None:
    # The database's own stored meta.mode is authoritative, never its filename.
    live_named_simulated = tmp_path / "simulated.sqlite3"
    init_test_db(live_named_simulated, mode="LIVE")
    add_test_cycle(live_named_simulated)
    assert len(li.load_live_cycles(live_named_simulated)) == 1

    simulated_named_live = tmp_path / "live.sqlite3"
    init_test_db(simulated_named_live, mode="SIMULATED")
    add_test_cycle(simulated_named_live)
    with pytest.raises(li.InventoryError) as exc_info:
        li.load_live_cycles(simulated_named_live)
    assert "SIMULATED" in str(exc_info.value)
    assert "meta.mode" in str(exc_info.value)
    assert str(RAW_PRICE) not in str(exc_info.value)


def test_simulated_database_is_rejected_by_cli_without_report_or_modification(
    tmp_path: Path, capsys
) -> None:
    db_path = tmp_path / "simulated.sqlite3"
    init_test_db(db_path, mode="SIMULATED")
    add_test_cycle(db_path)
    before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
    before_entries = sorted(p.name for p in tmp_path.iterdir())

    with pytest.raises(li.InventoryError) as exc_info:
        li.build_report(db_path)
    assert "SIMULATED" in str(exc_info.value)

    code = li.main(["--db", str(db_path), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "error:" in captured.err
    assert "SIMULATED" in captured.err
    assert "only exact stored mode 'LIVE' is accepted" in captured.err
    assert str(RAW_PRICE) not in captured.err
    assert str(RAW_PRICE) not in captured.out

    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


def test_database_without_meta_table_is_rejected(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "no-meta.sqlite3"
    init_test_db(db_path, include_meta_table=False)
    add_test_cycle(db_path)
    before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
    before_entries = sorted(p.name for p in tmp_path.iterdir())

    code = li.main(["--db", str(db_path)])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "no meta table" in captured.err
    assert str(RAW_PRICE) not in captured.err
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


def test_database_without_meta_mode_row_is_rejected(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "no-mode.sqlite3"
    init_test_db(db_path, mode=None)
    add_test_cycle(db_path)
    before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
    before_entries = sorted(p.name for p in tmp_path.iterdir())

    code = li.main(["--db", str(db_path), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "meta.mode is missing" in captured.err
    assert str(RAW_PRICE) not in captured.err
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


@pytest.mark.parametrize("mode", ["TEST", "live", " LIVE", "UNKNOWN", ""])
def test_database_with_unrecognized_mode_is_rejected(
    tmp_path: Path, capsys, mode: str
) -> None:
    db_path = tmp_path / "unknown-mode.sqlite3"
    init_test_db(db_path, mode=mode)
    add_test_cycle(db_path)
    before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()
    before_entries = sorted(p.name for p in tmp_path.iterdir())

    code = li.main(["--db", str(db_path), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "invalid/unrecognized" in captured.err
    assert str(RAW_PRICE) not in captured.err
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before_hash
    assert sorted(p.name for p in tmp_path.iterdir()) == before_entries


def test_database_with_duplicate_mode_rows_is_rejected(tmp_path: Path, capsys) -> None:
    # Malformed meta schema with two mode rows: fail closed, never pick one.
    db_path = tmp_path / "dup-mode.sqlite3"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE meta (key TEXT, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta(key, value) VALUES ('mode', 'LIVE')")
        conn.execute("INSERT INTO meta(key, value) VALUES ('mode', 'LIVE')")
        conn.execute(
            "CREATE TABLE raw_cycles (id INTEGER PRIMARY KEY, completed_at TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()
    add_test_cycle(db_path)
    before_hash = hashlib.sha256(db_path.read_bytes()).hexdigest()

    code = li.main(["--db", str(db_path), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "malformed" in captured.err
    assert str(RAW_PRICE) not in captured.err
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before_hash


def test_rejected_mode_check_never_creates_database(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "simulated.sqlite3"
    code = li.main(["--db", str(missing), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "not found" in captured.err
    assert not missing.exists()


SIMULATED_DB = ROOT / "runtime" / "simulated.sqlite3"


@pytest.mark.skipif(
    not SIMULATED_DB.is_file(), reason="local gitignored runtime/simulated.sqlite3 not present"
)
def test_runtime_simulated_database_arg_is_rejected(capsys) -> None:
    before_hash = hashlib.sha256(SIMULATED_DB.read_bytes()).hexdigest()
    before_entries = sorted(p.name for p in SIMULATED_DB.parent.iterdir())
    code = li.main(
        [
            "--db",
            str(SIMULATED_DB),
            "--cutoff",
            "2026-12-25T15:04:21.576181Z",
            "--details",
            "4h,1D",
            "--json",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "SIMULATED" in captured.err
    assert "meta.mode" in captured.err
    assert hashlib.sha256(SIMULATED_DB.read_bytes()).hexdigest() == before_hash
    assert sorted(p.name for p in SIMULATED_DB.parent.iterdir()) == before_entries


def test_live_database_mode_metadata_reported_after_success(tmp_path: Path) -> None:
    db_path = tmp_path / "labelled-live.sqlite3"
    init_test_db(db_path, mode="LIVE")
    add_test_cycle(db_path)
    report = li.build_report(db_path, cutoff=iso(BASE + timedelta(seconds=30)))
    assert report["source_database"]["stored_mode"] == "LIVE"
    assert report["source_database"]["stored_mode_source"] == "meta.mode"
    assert report["observations"]["unique_accepted"] == 1
    assert report["policy"]["required_stored_mode"] == "LIVE"
    assert report["policy"]["stored_mode_source"] == "meta.mode"
    # Stored mode is reported, never the raw price.
    serialized = json.dumps(report)
    assert str(RAW_PRICE) not in serialized
    assert "LIVE" in serialized


@pytest.mark.skipif(not LIVE_DB.is_file(), reason="local gitignored runtime/live.sqlite3 not present")
def test_local_live_database_reconciles_reported_inventory() -> None:
    """Reconciliation against the original local live store (skipped when absent)."""
    cutoff = "2026-12-25T15:04:21.576181Z"
    report = li.build_report(LIVE_DB, cutoff=cutoff)
    assert report["cutoff"]["cycles_after_cutoff_excluded"] == 0
    cycles = report["cycles"]
    assert cycles["total_in_scope"] == 3900
    assert cycles["first_completed_at_utc"] == "2026-12-23T17:12:13.919925Z"
    assert cycles["last_completed_at_utc"] == cutoff
    assert cycles["elapsed_seconds"] == 165127.656256
    assert cycles["elapsed_days"] == 1.9112
    assert cycles["utc_date_count"] == 3
    assert cycles["nominal_slots_total"] == 5504.255209
    assert cycles["per_utc_day"] == [
        {
            "date": "2026-12-23",
            "cycles": 816,
            "accepted_observations": 816,
            "rejected_cycles": 0,
            "overlap_seconds": 24466.080075,
            "nominal_slots": 815.536003,
            "full_day_nominal_slots": 2880.0,
        },
        {
            "date": "2026-12-24",
            "cycles": 1949,
            "accepted_observations": 1944,
            "rejected_cycles": 5,
            "overlap_seconds": 86400.0,
            "nominal_slots": 2880.0,
            "full_day_nominal_slots": 2880.0,
        },
        {
            "date": "2026-12-25",
            "cycles": 1135,
            "accepted_observations": 1122,
            "rejected_cycles": 13,
            "overlap_seconds": 54261.576181,
            "nominal_slots": 1808.719206,
            "full_day_nominal_slots": 2880.0,
        },
    ]
    obs = report["observations"]
    assert obs["unique_accepted"] == 3882
    assert obs["duplicates_removed"] == 0
    assert obs["rejected_cycles"] == 18
    assert obs["rejection_reasons"]["endpoint_failed"] == 18
    assert obs["rejection_reasons"]["currency_mismatch"] == 0
    assert obs["rejection_reasons"]["stale_source"] == 0
    assert obs["rejection_reasons"]["future_timestamp"] == 0

    gaps = report["cycle_gaps"]
    assert gaps["count"] == 3899
    assert gaps["seconds"] == {
        "count": 3899,
        "min": 12.495805,
        "median": 30.006014,
        "mean": 42.351284,
        "p95": 33.858747,
        "max": 38167.639802,
    }
    assert [b["count"] for b in gaps["distribution"]] == [1888, 1951, 49, 2, 0, 3, 2, 3, 1]
    assert gaps["greater_than_gap_threshold_count"] == 9

    usable = report["usable_data"]
    assert usable["usable_seconds"] == 119643.963858
    assert usable["usable_hours"] == 33.234434
    assert usable["excluded_gap_count"] == 11

    expected = {
        "5m": (409, 408, 1, 331),
        "15m": (141, 140, 1, 90),
        "1h": (37, 36, 1, 14),
        "4h": (10, 9, 1, 1),
        "1D": (3, 2, 1, 0),
    }
    for tf, (observed, closed, forming, complete) in expected.items():
        t = report["timeframes"][tf]
        assert (
            t["buckets_observed"],
            t["closed_buckets"],
            t["forming_buckets"],
            t["complete_buckets"],
        ) == (observed, closed, forming, complete)

    daily = report["daily_completeness"]
    assert daily["complete_daily_candles"] == 0
    assert daily["complete_daily_bucket_starts"] == []
    buckets = report["timeframes"]["1D"]["buckets"]
    assert [b["sample_count"] for b in buckets] == [816, 1944, 1122]
    assert [b["occupied_slots"] for b in buckets] == [816, 1930, 1113]
    assert [b["coverage_ratio"] for b in buckets] == [0.283333, 0.670139, 0.386458]
    assert [b["complete"] for b in buckets] == [False, False, False]
    assert [b["time_closed"] for b in buckets] == [True, True, False]
    # Aggregate metadata only; raw prices are never included.
    serialized = json.dumps(report)
    assert report["contains_raw_prices"] is False
    assert report["aggregate_only"] is True
    assert "5219.08" not in serialized
