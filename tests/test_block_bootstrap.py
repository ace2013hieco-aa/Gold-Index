"""MAJOR 8 — block-bootstrap regression tests for dependent binary outcomes.

These tests exercise the research statistics helper and the evidence-table
sensitivity builder on synthetic data. They do NOT revalidate the original
historical conclusions: the original CSV is not in the workspace, and the
checked-in historical outputs remain legacy artefacts until recomputed.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "gold-history-analysis" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import common  # noqa: E402
import gsi_evidence  # noqa: E402


def _width(interval: dict) -> float:
    return interval["exploratory_interval_high"] - interval["exploratory_interval_low"]


def test_block_bootstrap_interval_is_near_observed_on_independent_flips() -> None:
    import random

    rng = random.Random(1)
    n = 400
    hits = [int(rng.random() < 0.5) for _ in range(n)]
    trials = [1] * n
    out = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=500, seed=1)
    assert out["observed_rate"] == pytest.approx(sum(hits) / n, abs=1e-6)
    assert out["exploratory_interval_low"] <= out["observed_rate"] <= out["exploratory_interval_high"]
    # For iid flips a short-block interval should be reasonably narrow.
    assert _width(out) < 0.20
    assert "exploratory" in out["interpretation"].lower()
    assert "significance" in out["interpretation"].lower()
    # The old misleading inferential names must not be emitted.
    assert "ci_low" not in out and "ci_high" not in out
    assert "resampled_trials_total" not in out


def test_block_bootstrap_is_sensitive_to_block_length_on_serial_dependence() -> None:
    # Two long runs create strong serial dependence. Block length 1 treats
    # observations as independent; long blocks preserve dependence and must
    # yield a visibly wider exploratory interval.
    hits = [0] * 50 + [1] * 50
    trials = [1] * 100
    short = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=300, seed=7)
    long = common.block_bootstrap_hit_interval(hits, trials, block_length=50, reps=300, seed=7)
    assert short["block_length"] == 1
    assert long["block_length"] == 50
    assert short["observed_rate"] == pytest.approx(0.5)
    assert long["observed_rate"] == pytest.approx(0.5)
    assert _width(long) > _width(short) * 3.0
    assert _width(long) > 0.35
    assert "resampling_unit" in short and "50 observations" in long["resampling_unit"]


def test_block_bootstrap_gap_segments_never_bridge_long_missing_gaps() -> None:
    # Segment 1 = observations 0..2, segment 2 = observations 3..5. A gap of
    # 1000 s lies between them. A 4-observation block cannot fit inside either
    # segment, so the call must fail instead of bridging the gap.
    timestamps = [0.0, 30.0, 60.0, 1200.0, 1230.0, 1260.0]
    with pytest.raises(ValueError, match="segment"):
        common.block_bootstrap_hit_interval(
            [0, 0, 0, 1, 1, 1], [1] * 6, block_length=4, reps=20, seed=1,
            timestamps=timestamps, max_gap_seconds=300.0,
        )
    # Without the gap segmentation the same arrays produce a valid result.
    no_gap = common.block_bootstrap_hit_interval(
        [0, 0, 0, 1, 1, 1], [1] * 6, block_length=4, reps=20, seed=1,
    )
    assert no_gap["segment_count"] == 1

    # With enough observations on each side, blocks are drawn only from inside
    # each segment; the number of segments is reported.
    ts = [0.0, 30.0, 60.0, 90.0, 1200.0, 1230.0, 1260.0, 1290.0]
    hits = [0, 0, 0, 0, 1, 1, 1, 1]
    res = common.block_bootstrap_hit_interval(
        hits, [1] * 8, block_length=4, reps=200, seed=2,
        timestamps=ts, max_gap_seconds=300.0,
    )
    assert res["segment_count"] == 2
    assert res["n"] == 8
    # With all-zero and all-one segments, any 2-block draw is 0, 0.5 or 1.
    assert res["exploratory_interval_low"] == pytest.approx(0.0)
    assert res["exploratory_interval_high"] == pytest.approx(1.0)
    assert res["mean_rate"] == pytest.approx(0.5, abs=0.2)


def test_block_bootstrap_resampled_total_trials_counts_trials_not_replicates() -> None:
    # Every resample collects n=12 observations and each observation carries
    # one trial, so total resampled trials must be valid_resamples * 12, not
    # merely the number of valid replicates.
    hits = [0, 1] * 6
    trials = [1] * 12
    out = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=100, seed=3)
    assert out["valid_resamples"] == 100
    assert out["total_trials"] == 12
    assert out["resampled_total_trials"] == 100 * 12
    assert out["resampled_total_trials"] != out["valid_resamples"]


def test_block_bootstrap_explicit_zero_trial_observations_are_not_counted_as_trials() -> None:
    # Neutral/unresolved/excluded observations can be represented as trials=0
    # (or omitted by the caller, which reports counts separately).
    hits = [1, 0, 1, 0, 1, 0]
    trials = [1, 0, 1, 0, 1, 0]
    out = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=200, seed=5)
    assert out["total_trials"] == 3
    assert out["observed_rate"] == pytest.approx(1.0)
    assert out["exploratory_interval_low"] == pytest.approx(1.0)
    assert out["exploratory_interval_high"] == pytest.approx(1.0)
    assert out["valid_resamples"] > 0
    # Most resamples include zero-trial observations, so fewer than n*reps
    # trials are counted; the field is a trial count, not a replicate count.
    assert out["resampled_total_trials"] > out["valid_resamples"]
    assert out["resampled_total_trials"] <= out["valid_resamples"] * 6


def test_block_bootstrap_validates_lengths_indicators_and_parameters() -> None:
    hits = [0, 1, 1, 0]
    trials = [1, 1, 1, 1]
    bad_calls = [
        (([0, 1], [1]), {"block_length": 1}),  # length mismatch
        (([], []), {"block_length": 1}),  # empty
        (([0, 2, 1, 0], trials), {"block_length": 1}),  # non-binary hit
        (([0, 1, 1, 0], [1, 1, 0, 1]), {"block_length": 1}),  # hit > trial
        ((hits, trials), {"block_length": 0}),
        ((hits, trials), {"block_length": -2}),
        ((hits, trials), {"block_length": 5}),  # exceeds n
        ((hits, trials), {"block_length": True}),  # bool is not a valid length
        ((hits, trials), {"block_length": 1, "reps": 0}),
        ((hits, trials), {"block_length": 1, "reps": -4}),
        ((hits, trials), {"block_length": 1, "reps": True}),
        ((hits, trials), {"block_length": 1, "seed": 1.5}),
        ((hits, trials), {"block_length": 1, "max_gap_seconds": 0}),
        ((hits, trials), {"block_length": 1, "max_gap_seconds": float("nan")}),
    ]
    for (h, t), kwargs in bad_calls:
        with pytest.raises(ValueError):
            common.block_bootstrap_hit_interval(h, t, **kwargs)

    with pytest.raises(ValueError):
        common.block_bootstrap_hit_interval([0, 1, 0], [1, 1, 1], block_length=1, timestamps=[0, 1])
    with pytest.raises(ValueError, match="strictly increasing|chronological"):
        common.block_bootstrap_hit_interval(
            [0, 1, 0], [1, 1, 1], block_length=1, timestamps=[0.0, 10.0, 10.0]
        )
    with pytest.raises(ValueError, match="chronological"):
        common.block_bootstrap_hit_interval(
            [0, 1, 0], [1, 1, 1], block_length=1, timestamps=[0.0, 20.0, 10.0]
        )
    with pytest.raises(ValueError):
        common.block_bootstrap_hit_interval(
            [0, 1, 0], [1, 1, 1], block_length=1, timestamps=[0.0, float("nan"), 10.0]
        )


def test_wilson_ci_remains_descriptive_only() -> None:
    hits = [1] * 50 + [0] * 50
    trials = [1] * 100
    lo, hi = common.wilson_ci(sum(hits), sum(trials))
    observed = sum(hits) / sum(trials)
    assert math.isfinite(lo) and lo <= observed <= hi
    note = common.wilson_ci_overlapping_invalid_note()
    assert "not" in note.lower()
    assert "overlapping" in note.lower()
    assert "block_bootstrap_hit_interval" in note


def test_bootstrap_sensitivity_rows_emit_required_metadata_and_sensitivity() -> None:
    # Serial dependence plus a long gap and explicit excluded counts, mirroring
    # how gsi_evidence.py calls the helper.
    hits = [0] * 40 + [1] * 40
    timestamps = [i * 30.0 for i in range(80)]
    # Insert a 20-minute gap in the middle; timestamps stay strictly increasing.
    timestamps = [t if i < 40 else t + 1200.0 for i, t in enumerate(timestamps)]
    rows = gsi_evidence.bootstrap_sensitivity_rows(
        "same_session", 60, "all_directional", hits, timestamps,
        excluded_not_evaluated=7, excluded_unresolved=11, excluded_neutral=3,
        block_lengths=[1, 40], reps=250, seed=99,
    )
    assert [r["block_length_observations"] for r in rows] == [1, 40]
    for row in rows:
        assert row["sample_n"] == 80
        assert row["total_trials"] == 80
        assert row["included_directional"] == 80
        assert row["excluded_not_evaluated"] == 7
        assert row["excluded_unresolved"] == 11
        assert row["excluded_neutral"] == 3
        assert row["repetitions"] == 250
        assert row["seed"] == 99
        assert row["segment_count"] == 2  # gap divides the sample
        assert row["status"] == "ok"
        assert row["observed_hit_rate_pct"] == pytest.approx(50.0)
        assert "contiguous chronological blocks" in row["resampling_unit"]
        assert "exploratory" in row["interval_interpretation"].lower()
        assert "not proof" in row["interval_interpretation"].lower()
        assert row["exploratory_interval_low_pct"] <= 50.0 <= row["exploratory_interval_high_pct"]
    width_short = rows[0]["exploratory_interval_high_pct"] - rows[0]["exploratory_interval_low_pct"]
    width_long = rows[1]["exploratory_interval_high_pct"] - rows[1]["exploratory_interval_low_pct"]
    assert width_long > width_short * 2.0


def test_bootstrap_sensitivity_rows_handle_empty_and_validate_lengths() -> None:
    rows = gsi_evidence.bootstrap_sensitivity_rows(
        "same_session", 15, "nonoverlap_directional", [], [],
        excluded_not_evaluated=4, excluded_unresolved=2, excluded_neutral=1,
        excluded_not_in_sample=9,
    )
    assert len(rows) == 1
    row = rows[0]
    assert row["sample_n"] == 0
    assert row["status"] == "unavailable_no_included_directional_resolved_observations"
    assert row["excluded_neutral"] == 1
    assert row["excluded_not_in_sample"] == 9
    assert row["exploratory_interval_low_pct"] is None

    # Explicit block lengths larger than the sample are rejected, not silently
    # clamped; mismatched timestamp arrays are also rejected.
    with pytest.raises(ValueError):
        gsi_evidence.bootstrap_sensitivity_rows(
            "same_session", 15, "all_directional", [1, 0, 1], [0.0, 30.0, 60.0],
            excluded_not_evaluated=0, excluded_unresolved=0, excluded_neutral=0,
            block_lengths=[5],
        )
    with pytest.raises(ValueError):
        gsi_evidence.bootstrap_sensitivity_rows(
            "same_session", 15, "all_directional", [1, 0, 1], [0.0, 30.0],
            excluded_not_evaluated=0, excluded_unresolved=0, excluded_neutral=0,
            block_lengths=[1],
        )
