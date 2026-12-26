"""Feature dictionary, sample and GSI proxy tests (synthetic + metadata)."""
from __future__ import annotations

import csv
import json
import math
import sys
import tempfile
import unittest
from array import array
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import research_lib as rl  # noqa: E402

OUT = ROOT / "out"
NAN = math.nan

FEATURE_NAMES = [
    "ret_1m", "ret_3m", "ret_5m", "ret_10m", "ret_15m", "ret_30m", "ret_60m", "ret_120m",
    "accel_5_15", "accel_5_30", "rv_60m", "rv_5h", "rv_6h", "rv_12h", "rv_ratio_1h_12h",
    "atr_14_bps", "bb_width_20_bps", "rsi_14", "range_60m_bps", "dist_high_60m_bps",
    "dist_low_60m_bps", "dist_day_high_bps", "dist_day_low_bps", "breakout_60m",
    "failed_breakout_60m", "run_len", "ema5_20_sep_bps", "ema20_slope_60m_bps",
    "ema50_slope_60m_bps", "macd_line_bps", "macd_hist_bps", "tod_vol_bps",
    "activity_ratio_60m", "ret_5m_over_rv60", "ret_30m_over_rv60", "ret_60m_over_rv60",
]
TARGET_NAMES = ["fwd_15m", "fwd_30m", "fwd_60m"]


def make_fake_data(r5, r15, r60, ts, gc=None, gidx=None, prefix=None):
    n = len(ts)
    if gc is None:
        gc = array("d", [100.0]) * n
    if gidx is None:
        gidx = array("i", range(n))
    if prefix is None:
        prefix = array("i", range(n + 1))
    d = rl.Data.__new__(rl.Data)
    d.n_bars = n
    d.ts = array("d", ts)
    d.sess = bytearray([1] * n)
    d.gidx = array("i", gidx)
    d.gc = array("d", gc)
    d.prefix = array("i", prefix)
    d.F = {
        "ret_5m": array("d", r5),
        "ret_15m": array("d", r15),
        "ret_60m": array("d", r60),
    }
    return d


def run_derived(d):
    """Run Data.compute_derived() with OUT redirected to a temp directory."""
    old_out = rl.OUT
    with tempfile.TemporaryDirectory() as td:
        rl.OUT = Path(td)
        try:
            payload = d.compute_derived()
        finally:
            rl.OUT = old_out
    return payload


class FeatureDictionaryAndSampleTests(unittest.TestCase):
    def test_feature_dictionary_schema(self):
        fd = json.loads((OUT / "feature_dictionary.json").read_text(encoding="utf-8"))
        self.assertEqual(fd["n_bars"], 896_690)
        self.assertEqual(fd["n_grid"], 1_380_451)
        self.assertEqual(list(fd["features"].keys()), FEATURE_NAMES)
        self.assertEqual(len(fd["features"]), 36)
        self.assertEqual(list(fd["targets"].keys()), TARGET_NAMES)
        self.assertEqual(len(fd["targets"]), 3)
        self.assertEqual(fd["split_bounds_utc"], ["2013-07-24", "2019-01-01", "2023-01-01", "2026-09-07"])
        self.assertIn("12-bar window ending at the current bar", fd["features"]["activity_ratio_60m"])
        self.assertIn("close_{t+3}/close_t", fd["targets"]["fwd_15m"])
        self.assertIn("close_{t+6}/close_t", fd["targets"]["fwd_30m"])
        self.assertIn("close_{t+12}/close_t", fd["targets"]["fwd_60m"])
        # rv_6h replaced rv_24h because a contiguous 288-bar window is impossible intraday.
        self.assertIn("structurally impossible", fd["features"]["rv_6h"])

    def test_features_sample_csv(self):
        path = OUT / "features_5m_sample.csv"
        with path.open(encoding="utf-8", newline="") as fh:
            r = csv.DictReader(fh)
            self.assertEqual(r.fieldnames, [
                "ts_utc", "ret_1m", "ret_3m", "ret_5m", "ret_15m", "ret_30m", "ret_60m",
                "rv_60m", "atr_14_bps", "rsi_14", "dist_high_60m_bps", "dist_day_high_bps",
                "fwd_15m", "fwd_30m", "fwd_60m",
            ])
            rows = list(r)
        self.assertEqual(len(rows), 5000)
        self.assertEqual(rows[0]["ts_utc"], "2013-07-24T06:00:00Z")
        for col in ("ret_5m", "ret_15m", "ret_30m", "ret_60m"):
            # Warm-up bars at the start of the sample must be blank, not imputed.
            self.assertEqual(rows[0][col], "", col)
        # Forward targets are causal closes at t+3/t+6/t+12 and are already valid on bar 0.
        for col in ("fwd_15m", "fwd_30m", "fwd_60m"):
            self.assertNotEqual(rows[0][col], "", col)
            self.assertTrue(math.isfinite(float(rows[0][col])))
        self.assertEqual(rows[0]["fwd_15m"], "-3.132248")
        self.assertNotEqual(rows[100]["ret_5m"], "")
        self.assertTrue(math.isfinite(float(rows[100]["fwd_30m"])))

    def test_gsi_proxy_metadata(self):
        meta = json.loads((OUT / "gsi_proxy_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["valid_raw"], 778_814)
        self.assertEqual(meta["valid_smooth"], 778_814)
        self.assertEqual(meta["pct_smooth"], 86.85)
        self.assertEqual(meta["first_raw_utc"], "2013-07-24T09:30:00Z")
        self.assertEqual(meta["first_smooth_utc"], "2013-07-24T09:30:00Z")
        self.assertEqual(meta["smooth_mean"], -0.0038)
        self.assertEqual(meta["smooth_std"], 0.5665)
        by_year = meta["valid_smooth_by_year"]
        self.assertEqual(len(by_year), 14)
        self.assertEqual(sum(by_year.values()), 778_814)
        self.assertEqual(by_year["2013"], 18_266)
        self.assertEqual(by_year["2026"], 46_119)
        self.assertIn("prior 30 same-session-class", meta["definition"])
        self.assertIn("half-life 5 min", meta["definition"])


class ProxySyntheticTests(unittest.TestCase):
    def _main_scenario(self):
        """30 zero observations then deterministic values around a gap/reset."""
        n = 50
        base = datetime(2024, 1, 8, 14, 30, tzinfo=timezone.utc).timestamp()
        ts = [base + i * 300.0 for i in range(n)]
        r5 = [0.0] * n
        r15 = [0.0] * n
        r60 = [0.0] * n

        # Bar 30: valid raw score (all prior values are zero -> median 0, MAD 0 -> floors).
        r5[30], r15[30], r60[30] = 2.0, 4.0, 9.0
        # Bar 31: invalid subfeature -> no raw score, smoother resets.
        r5[31], r15[31], r60[31] = 0.0, NAN, 0.0
        # Bar 32: valid again; history includes bar 30 but skips bar 31.
        r5[32], r15[32], r60[32] = 4.0, 8.0, 19.0
        # Bars 33-34: zero raw values, regular 5m then irregular 10m spacing.
        r5[33] = r15[33] = r60[33] = 0.0
        r5[34] = r15[34] = r60[34] = 0.0
        # Bar 35 is 20 minutes after bar 34: smoother must reset (gap > 15m).
        ts[34] = ts[33] + 600.0
        ts[35] = ts[34] + 1200.0
        for i in range(36, n):
            ts[i] = ts[i - 1] + 300.0

        # 4h return test: gc[48]/gc[0] = 101/100 -> +100 bps at bar 48.
        gc = [100.0] * n
        gc[48] = 101.0
        gc[49] = 102.0
        d = make_fake_data(r5, r15, r60, ts, gc=gc)
        payload = run_derived(d)
        return payload, ts

    def test_proxy_warmup_robust_z_and_gap_reset(self):
        payload, ts = self._main_scenario()
        raw = payload["gsi_raw"]
        smooth = payload["gsi_smooth"]
        # First 30 bars have no prior history -> no z-scores and no raw/smoothed score.
        for i in range(30):
            self.assertTrue(math.isnan(raw[i]), i)
            self.assertTrue(math.isnan(smooth[i]), i)
        # First valid score at bar 30: z = (2/2, 2/3, 5/5) = (1, 2/3, 1).
        exp30 = 0.4 * 1.0 + 0.35 * (2.0 / 3.0) + 0.25 * 1.0
        self.assertAlmostEqual(raw[30], exp30, places=12)
        self.assertAlmostEqual(smooth[30], exp30, places=12)
        # Invalid bar 31: no raw, smoother reset.
        self.assertTrue(math.isnan(raw[31]))
        self.assertTrue(math.isnan(smooth[31]))
        # Bar 32: history = 29 zeros + bar 30, so median 0 and MAD 0 -> floors 2/3/5.
        exp32 = 0.4 * 2.0 + 0.35 * (4.0 / 3.0) + 0.25 * (11.0 / 5.0)
        self.assertAlmostEqual(raw[32], exp32, places=12)
        self.assertAlmostEqual(smooth[32], exp32, places=12)  # reset after invalid bar -> raw
        # Bar 33: raw = 0, delta = 5 min -> alpha = 0.5.
        self.assertAlmostEqual(raw[33], 0.0, places=12)
        self.assertAlmostEqual(smooth[33], 0.5 * exp32, places=12)
        # Bar 34: raw = 0, delta = 10 min -> alpha = 0.75, old weight 0.25.
        self.assertAlmostEqual(raw[34], 0.0, places=12)
        self.assertAlmostEqual(smooth[34], 0.25 * smooth[33], places=12)
        # Bar 35: 20-minute gap -> reset to current raw (0), not an EMA carry.
        self.assertAlmostEqual(raw[35], 0.0, places=12)
        self.assertAlmostEqual(smooth[35], 0.0, places=12)
        # First valid raw and smoothed timestamps are both bar 30 via the temp metadata.
        # (The main metadata file is checked separately; here verify the reset math.)
        self.assertGreater(ts[35] - ts[34], 15 * 60)

    def test_proxy_clips_z_scores_to_three(self):
        n = 31
        base = datetime(2024, 1, 8, 14, 30, tzinfo=timezone.utc).timestamp()
        ts = [base + i * 300.0 for i in range(n)]
        r5 = [0.0] * n
        r15 = [0.0] * n
        r60 = [0.0] * n
        r5[30], r15[30], r60[30] = 100.0, 200.0, 500.0
        payload = run_derived(make_fake_data(r5, r15, r60, ts))
        raw = payload["gsi_raw"]
        # subfeatures 100, 100, 300; floors 2, 3, 5 -> 50, 33.3, 60 -> clipped to 3.
        self.assertAlmostEqual(raw[30], 3.0, places=12)
        self.assertAlmostEqual(payload["gsi_smooth"][30], 3.0, places=12)

    def test_ret_240m_requires_49_contiguous_slots(self):
        payload, _ = self._main_scenario()
        r240 = payload["ret_240m"]
        for i in range(48):
            self.assertTrue(math.isnan(r240[i]), i)
        self.assertAlmostEqual(r240[48], 100.0, places=9)  # gc[48]/gc[0] = 101/100
        self.assertAlmostEqual(r240[49], 200.0, places=9)  # gc[49]/gc[1] = 102/100

        # Now make one slot in the lookback missing: gi=48 must become NaN.
        n = 49
        base = datetime(2024, 1, 8, 14, 30, tzinfo=timezone.utc).timestamp()
        ts = [base + i * 300.0 for i in range(n)]
        zeros = [0.0] * n
        d = make_fake_data(zeros, zeros, zeros, ts, gc=[100.0] * n)
        # prefix difference over gi-48..gi = 49 only if all 49 are filled; mark slot 10 absent.
        filled = [1] * n
        filled[10] = 0
        prefix = [0]
        for v in filled:
            prefix.append(prefix[-1] + v)
        d.prefix = array("i", prefix)
        payload2 = run_derived(d)
        self.assertTrue(math.isnan(payload2["ret_240m"][48]))


if __name__ == "__main__":
    unittest.main()
