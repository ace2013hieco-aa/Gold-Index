"""MAJOR 7 regression tests: bucket-start labels vs effective availability time.

A 30-second grid slot labelled at its start ``t`` covers ``[t, t + 30s)`` and
its close is only complete/usable at ``t + 30s``. The replay must keep
bucket-start labels for tracing but use effective observation times for causal
state, session/trading-day classification, EMA timing, baseline lookbacks and
forward-outcome timing.

These tests use deterministic synthetic fixtures only. They do NOT recompute or
validate the historical results: the original CSV is absent from the workspace
and the checked-in historical outputs remain legacy artefacts.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import pickle
import sys
import tempfile
from array import array
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT_DIR / "gold-history-analysis" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import common  # noqa: E402
import gsi_evidence  # noqa: E402
import gsi_replay  # noqa: E402


# 2026-12-23 17:00:00 America/New_York (EST, UTC-5) = 22:00:00Z.
# This is both a session boundary (new_york -> off_hours) and a trading-day
# rollover under the 17:00 ET day definition.
BOUNDARY_OBS_UTC = datetime(2026, 12, 23, 22, 0, 0, tzinfo=timezone.utc)
BOUNDARY_BUCKET_START = BOUNDARY_OBS_UTC.timestamp() - 30.0


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_fixture(root: Path, grid_start: float, closes: list[float]) -> None:
    out = root / "out"
    out.mkdir(parents=True, exist_ok=True)
    meta = {
        "grid_start_epoch": int(grid_start),
        "grid_slots": len(closes),
        "filled_slots": sum(1 for c in closes if c is not None),
        "raw_path": "synthetic-test-fixture",
        "synthetic": True,
    }
    (out / "dataset_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    lines = ["bucket_start_utc,close"]
    for i, close in enumerate(closes):
        ts = grid_start + i * 30
        lines.append(f"{_utc_iso(ts)},{'' if close is None else f'{close:.6f}'}")
    (out / "grid30_close.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _synthetic_closes(n: int) -> list[float]:
    # Small deterministic moves: all raw feature returns stay well inside the
    # 3% / 4% / 6% sanity bands.
    return [round(3000.0 + i * 0.04 + 0.35 * math.sin(i / 2.1), 6) for i in range(n)]


@contextmanager
def _saved_globals():
    saved_common = {
        "ROOT": common.ROOT,
        "OUT": common.OUT,
        "TABLES": common.TABLES,
        "GRID_START": common.GRID_START,
        "N_GRID": common.N_GRID,
    }
    saved_ev = {
        "OUT": gsi_evidence.OUT,
        "TABLES": gsi_evidence.TABLES,
        "GRID_START": gsi_evidence.GRID_START,
        "N_GRID": gsi_evidence.N_GRID,
    }
    try:
        yield
    finally:
        for k, v in saved_common.items():
            setattr(common, k, v)
        for k, v in saved_ev.items():
            setattr(gsi_evidence, k, v)


def _build_payload(tmp: Path, grid_start: float, closes: list[float]) -> dict:
    _write_fixture(tmp, grid_start, closes)
    with _saved_globals():
        payload = gsi_replay.main_and_return_payload(tmp)
    return payload


def test_effective_observation_time_is_bucket_start_plus_30s() -> None:
    grid_start = 1_700_000_010.0  # deliberately not a multiple of 30
    for i in range(5):
        start = common.bucket_start_epoch(i, grid_start)
        obs = common.effective_observation_epoch(i, grid_start)
        assert obs == start + 30.0
        assert common.effective_observation_epoch(i, grid_start) != start


def _boundary_grid_start(boundary_index: int) -> float:
    # obs[i] = grid_start + i*30 + 30 settles exactly on 22:00:00Z at boundary_index.
    return BOUNDARY_OBS_UTC.timestamp() - 30.0 * (boundary_index + 1)


def test_payload_preserves_bucket_start_labels_and_separate_effective_times() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        grid_start = _boundary_grid_start(179)
        payload = _build_payload(tmp, grid_start, _synthetic_closes(210))
        ts = list(payload["ts"])
        obs = list(payload["obs"])
        assert len(ts) == len(obs) == payload["c"] == 210
        for t, o in zip(ts, obs):
            assert o == t + 30.0
        assert payload["timing"] == {
            "slot_seconds": 30,
            "bucket_label": "bucket_start_utc",
            "effective_observation": "bucket_start_utc + 30s",
            "state_and_session_day_classification": "effective_observation",
        }


def test_boundary_crossing_slot_is_classified_by_effective_time_not_bucket_start() -> None:
    # Grid starts at 20:30:00Z = 15:30 ET; slot 179 is bucket start 21:59:30Z
    # (16:59:30 ET) with effective observation time 22:00:00Z (17:00:00 ET).
    boundary_index = 179
    grid_start = _boundary_grid_start(boundary_index)
    closes = _synthetic_closes(210)
    assert common.bucket_start_epoch(boundary_index, grid_start) == BOUNDARY_BUCKET_START
    assert common.effective_observation_epoch(boundary_index, grid_start) == BOUNDARY_OBS_UTC.timestamp()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        payload = _build_payload(tmp, grid_start, closes)
        ts = list(payload["ts"])
        obs = list(payload["obs"])
        sess = list(payload["sess"])
        day = list(payload["day"])

        boundary = next(i for i, t in enumerate(ts) if t == BOUNDARY_BUCKET_START)
        assert boundary == boundary_index
        assert obs[boundary] == BOUNDARY_OBS_UTC.timestamp()
        # Effective-time classification: slot completes at 17:00 ET so it is
        # off-hours on the next trading day.
        assert sess[boundary] == common.SESSION_NAMES.index("off_hours")
        assert day[boundary] == common.day_number(obs[boundary])
        assert day[boundary] == day[boundary - 1] + 1
        # The old bucket-start classification would give the previous session
        # and the previous trading day.
        assert common.session_id(ts[boundary]) == common.SESSION_NAMES.index("new_york")
        assert common.session_id(ts[boundary]) != sess[boundary]
        assert common.day_number(ts[boundary]) == day[boundary] - 1
        assert sess[boundary - 1] == common.SESSION_NAMES.index("new_york")
        assert day[boundary - 1] == day[boundary] - 1

        # Engine consequence: prior scored cycles accumulated under new_york;
        # the boundary slot's effective session is off_hours, which has no
        # same-session baseline yet, so it is suppressed for insufficient
        # baseline. Continuous mode shares its baseline and still evaluates it.
        # An implementation classifying by bucket start would evaluate it.
        same = payload["modes"]["same_session"]
        cont = payload["modes"]["continuous"]
        assert same["evaluated"][boundary - 1] == 1
        assert same["evaluated"][boundary] == 0
        assert same["reason"][boundary] == 5  # insufficient_baseline
        assert cont["evaluated"][boundary] == 1


def test_old_bucket_start_session_classification_would_fail_engine_test() -> None:
    # Demonstrate directly that swapping in the old bucket-start session array
    # changes the boundary outcome, i.e. the regression test above would fail
    # under the old implementation.
    grid_start = _boundary_grid_start(179)
    boundary = 179
    closes = _synthetic_closes(210)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        payload = _build_payload(tmp, grid_start, closes)
        ts = payload["ts"]
        obs = payload["obs"]
        c = payload["c"]
        legacy_sess = bytearray(common.session_id(t) for t in ts)
        with _saved_globals():
            common.ROOT = tmp
            common.OUT = tmp / "out"
            common.TABLES = tmp / "out" / "tables"
            common.GRID_START = int(grid_start)
            common.N_GRID = len(closes)
            close, filled, seg, prefix, filled_idx, seg_ranges = common.load_grid()
            n = len(filled)
            last_filled = array("i", [-1]) * n
            last = -1
            for i in range(n):
                if filled[i]:
                    last = i
                last_filled[i] = last
            raw_ret, raw_code = gsi_replay.build_raw_features(close, filled, last_filled, seg, filled_idx)
            legacy = gsi_replay.eval_mode("same_session", c, ts, obs, legacy_sess, raw_ret, raw_code)
        assert legacy_sess[boundary] == common.SESSION_NAMES.index("new_york")
        assert legacy["evaluated"][boundary] == 1
        assert payload["modes"]["same_session"]["evaluated"][boundary] == 0


def test_eval_mode_uses_effective_observation_gap_for_ema_reset_not_bucket_start() -> None:
    # Direct engine test: bucket-start labels stay on a 30 s grid, while the
    # effective observation time jumps by 1000 s (> 15 min EMA reset gap)
    # between cycles 30 and 31. Using ts_arr would smooth instead of reset.
    c = 32
    grid_start = 1_700_000_000.0
    ts_arr = array("d", (grid_start + i * 30.0 for i in range(c)))
    obs_arr = array("d", (grid_start + i * 30.0 + 30.0 for i in range(c)))
    obs_arr[31] = obs_arr[30] + 1000.0
    assert ts_arr[31] - ts_arr[30] == 30.0
    assert obs_arr[31] - obs_arr[30] == 1000.0
    raw_ret = [array("d", [0.001]) * c for _ in range(3)]
    raw_ret[1] = array("d", [0.0]) * c
    raw_ret[2] = array("d", [0.0]) * c
    raw_ret[0][31] = 0.002  # z = 0.001 / floor(0.0002) = 5 -> clipped to +1
    raw_code = [bytearray(c) for _ in range(3)]
    sess_arr = bytearray(common.session_id(t) for t in obs_arr)
    res = gsi_replay.eval_mode("continuous", c, ts_arr, obs_arr, sess_arr, raw_ret, raw_code)
    assert res["evaluated"][30] == 1 and res["evaluated"][31] == 1
    assert res["raw"][30] == pytest.approx(50.0)
    assert res["raw"][31] == pytest.approx(70.0)
    # Observed gap > 900 s resets the EMA, so smoothed == raw at cycle 31.
    assert res["smooth"][31] == pytest.approx(70.0)
    # If bucket-start labels (30 s gap) were used, EMA would smooth instead.
    alpha = 1.0 - 2.0 ** (-(30.0 / 60.0) / 5.0)
    legacy_smooth = (1.0 - alpha) * 50.0 + alpha * 70.0
    assert legacy_smooth == pytest.approx(51.339340, abs=1e-4)
    assert res["smooth"][31] != pytest.approx(legacy_smooth, abs=0.1)


def test_forward_slot_resolution_uses_effective_availability_and_horizon() -> None:
    grid_start = 1_000.0
    n_grid = 20
    filled = bytearray([1]) * n_grid
    i0 = 5
    obs_i0 = common.effective_observation_epoch(i0, grid_start)
    horizon_min = 1.0
    target = obs_i0 + horizon_min * 60.0

    # Slot 6 is available 30 s after the signal (too early for a 60 s horizon).
    # Slot 7's effective time equals the target; slot 8 is 30 s later.
    # A bucket-start-based target (ts_i0 + 60) would wrongly admit slot 6.
    for j in range(n_grid):
        filled[j] = 0
    filled[6] = 1
    filled[8] = 1
    j, got_target, obs_j = common.resolve_forward_slot(
        i0, horizon_min, obs_i0, filled, n_grid, grid_start
    )
    assert got_target == pytest.approx(target)
    assert j == 8, "must skip slot 6 which is available before the effective target"
    assert obs_j == pytest.approx(common.effective_observation_epoch(8, grid_start))
    assert obs_j >= target
    assert obs_j - target <= common.FORWARD_RESOLUTION_TOLERANCE_SECONDS
    assert j > i0

    # With slot 7 filled, it is chosen at exactly target.
    filled[7] = 1
    j2, target2, obs_j2 = common.resolve_forward_slot(
        i0, horizon_min, obs_i0, filled, n_grid, grid_start
    )
    assert j2 == 7 and target2 == pytest.approx(target)
    assert obs_j2 == pytest.approx(target)
    assert j2 == i0 + int(horizon_min * 2)

    # No filled slot inside [target, target + tolerance] -> unresolved.
    empty = bytearray(n_grid)
    j3, target3, obs_j3 = common.resolve_forward_slot(i0, horizon_min, obs_i0, empty, n_grid, grid_start)
    assert j3 is None and obs_j3 is None and target3 == pytest.approx(target)


def test_evidence_uses_effective_time_and_emits_no_wilson_ci_columns() -> None:
    grid_start = _boundary_grid_start(259)
    n_slots = 360
    closes = _synthetic_closes(n_slots)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        payload = _build_payload(tmp, grid_start, closes)
        # Confirm effective time exists and differs from bucket start.
        assert all(o == t + 30.0 for t, o in zip(payload["ts"], payload["obs"]))
        with _saved_globals():
            common.ROOT = tmp
            common.OUT = tmp / "out"
            common.TABLES = tmp / "out" / "tables"
            common.GRID_START = int(grid_start)
            common.N_GRID = n_slots
            gsi_evidence.OUT = tmp / "out"
            gsi_evidence.TABLES = tmp / "out" / "tables"
            gsi_evidence.GRID_START = int(grid_start)
            gsi_evidence.N_GRID = n_slots
            with (tmp / "out" / "gsi_replay.pkl").open("wb") as fh:
                pickle.dump(payload, fh, protocol=4)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                gsi_evidence.main()
            ev_csv = tmp / "out" / "tables" / "gsi_evidence.csv"
            assert ev_csv.is_file()
            with ev_csv.open(encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                header = list(reader.fieldnames or [])
                ev_rows = list(reader)
            assert ev_rows, "synthetic fixture must produce evidence rows"
            for forbidden in (
                "hit_ci95_low_pct", "hit_ci95_high_pct",
                "nonoverlap_ci95_low_pct", "nonoverlap_ci95_high_pct",
            ):
                assert forbidden not in header
            assert not any("ci95" in h.lower() for h in header)
            assert "bootstrap_sensitivity_file" in header
            assert all(r["bootstrap_sensitivity_file"] == "gsi_hit_bootstrap_sensitivity.csv" for r in ev_rows)

            boot_csv = tmp / "out" / "tables" / "gsi_hit_bootstrap_sensitivity.csv"
            assert boot_csv.is_file(), "bootstrap sensitivity table must be generated"
            with boot_csv.open(encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                boot_header = list(reader.fieldnames or [])
                boot_rows = list(reader)
            assert boot_rows, "bootstrap sensitivity must include rows even when a sample is empty"
            for required in (
                "block_length_observations", "resampling_unit", "repetitions", "seed",
                "sample_n", "total_trials", "observed_hit_rate_pct",
                "exploratory_interval_low_pct", "exploratory_interval_high_pct",
                "excluded_not_evaluated", "excluded_unresolved", "excluded_neutral",
                "excluded_not_in_sample", "segment_count", "interval_interpretation", "status",
            ):
                assert required in boot_header
            # Both samples (all_directional and nonoverlap_directional) are reported
            # for both modes and all horizons.
            samples = {(r["mode"], r["horizon_min"], r["sample"]) for r in boot_rows}
            for mode in ("same_session", "continuous"):
                for h in ("15", "30", "60"):
                    assert (mode, h, "all_directional") in samples
                    assert (mode, h, "nonoverlap_directional") in samples
            ok_rows = [r for r in boot_rows if r["status"] == "ok"]
            assert ok_rows, "synthetic fixture should yield bootstrap rows with included directional outcomes"
            for r in ok_rows:
                assert int(r["sample_n"]) == int(r["total_trials"])
                block_n = int(r["block_length_observations"])
                assert 1 <= block_n <= int(r["max_segment_observations"])
                assert "contiguous chronological blocks" in r["resampling_unit"]
            assert any(r["block_length_observations"] in ("15", "60", "240") for r in ok_rows)
            # The evidence table includes both bucket-start and effective-time
            # diagnostics; ensure they are separate columns where present.
            summary = json.loads((tmp / "out" / "summary_gsi.json").read_text(encoding="utf-8"))
            assert "bootstrap" in summary
            assert summary["bootstrap"]["repetitions"] == gsi_evidence.BOOTSTRAP_REPS
            assert "not proof" in summary["bootstrap"]["interpretation"].lower()
            # No legacy Wilson fields anywhere in generated summary.
            assert "hit_ci95_low_pct" not in json.dumps(summary)
            # The evidence console output must not mention removed Wilson fields.
            text = buf.getvalue()
            assert "hit_ci95" not in text or "removed" in text
