"""MAJOR 8 — tests for block-bootstrap hit-interval and overlapping CI invalidation.

These tests use synthetic data and the research bootstrap helper. They do NOT
revalidate the original historical conclusions, because the original CSV is not
in the workspace and the historical outputs still carry overlapping Wilson CIs.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gold-history-analysis" / "scripts"))
import common


def approx_equal(a, b, tol=0.05):
    return abs(a - b) <= tol


def test_block_bootstrap_rate_is_near_observed_on_independent_flips() -> None:
    import random
    rng = random.Random(1)
    n = 200
    hits = [int(rng.random() < 0.5) for _ in range(n)]
    trials = [1] * n
    out = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=500, seed=1)
    assert approx_equal(out["observed_rate"], 0.5, tol=0.1)
    assert out["ci_low"] <= out["observed_rate"] <= out["ci_high"]


def test_block_bootstrap_respects_block_length() -> None:
    hits = [0] * 50 + [1] * 50
    trials = [1] * 100
    short = common.block_bootstrap_hit_interval(hits, trials, block_length=1, reps=200, seed=1)
    long = common.block_bootstrap_hit_interval(hits, trials, block_length=50, reps=200, seed=1)
    assert short["block_length"] == 1
    assert long["block_length"] == 50
    assert approx_equal(short["observed_rate"], 0.5)
    assert approx_equal(long["observed_rate"], 0.5)


def test_wilson_ci_observed_rate_within_band() -> None:
    hits = [1] * 50 + [0] * 50
    trials = [1] * 100
    lo, hi = common.wilson_ci(sum(hits), sum(trials))
    observed = sum(hits) / sum(trials)
    assert lo <= observed <= hi


def test_wilson_ci_documented_as_not_for_overlapping() -> None:
    note = common.wilson_ci_overlapping_invalid_note()
    assert "NOT" in note or "not" in note.lower()
    assert "overlapping" in note.lower()
