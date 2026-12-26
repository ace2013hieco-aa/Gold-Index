"""Method tests for DST/session/trading-day helpers, selection and BH-FDR."""
from __future__ import annotations

import math
import sys
import unittest
from array import array
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import research_common as rc  # noqa: E402
import research_lib as rl  # noqa: E402


def utc(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp()


class CalendarAndSessionTests(unittest.TestCase):
    def test_dst_offsets_2024(self):
        # US DST 2024: begins 2024-03-10 07:00 UTC, ends 2024-11-03 06:00 UTC.
        self.assertEqual(rc.et_offset(utc(2024, 3, 10, 6, 59, 59)), -5 * 3600)
        self.assertEqual(rc.et_offset(utc(2024, 3, 10, 7, 0, 0)), -4 * 3600)
        self.assertEqual(rc.et_offset(utc(2024, 11, 3, 5, 59, 59)), -4 * 3600)
        self.assertEqual(rc.et_offset(utc(2024, 11, 3, 6, 0, 0)), -5 * 3600)
        self.assertEqual(rc.et_iso(utc(2024, 1, 8, 14, 30)), "2024-01-08 09:30:00 EST")
        self.assertEqual(rc.et_iso(utc(2024, 7, 8, 13, 30)), "2024-07-08 09:30:00 EDT")

    def test_session_boundaries_summer_and_winter(self):
        # Monday 2024-01-08 (EST, UTC-5): 03:00 ET = 08:00 UTC, 08:00 ET = 13:00 UTC, etc.
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 7, 59)), 1)   # 02:59 ET asia
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 8, 0)), 2)    # 03:00 ET london
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 12, 59)), 2)
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 13, 0)), 3)   # 08:00 ET overlap
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 16, 59)), 3)
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 17, 0)), 4)   # 12:00 ET new_york
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 21, 59)), 4)
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 22, 0)), 5)   # 17:00 ET off_hours
        self.assertEqual(rc.session_id(utc(2024, 1, 8, 23, 59)), 5)
        self.assertEqual(rc.session_id(utc(2024, 1, 9, 0, 0)), 1)    # 19:00 ET asia
        # Monday 2024-07-08 (EDT, UTC-4): 03:00 ET = 07:00 UTC.
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 6, 59)), 1)
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 7, 0)), 2)
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 12, 0)), 3)
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 16, 0)), 4)
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 21, 0)), 5)
        self.assertEqual(rc.session_id(utc(2024, 7, 8, 23, 0)), 1)

    def test_weekend_and_sunday_session_mapping(self):
        # Friday 2024-07-12 17:00 EDT is closed.
        self.assertEqual(rc.session_id(utc(2024, 7, 12, 21, 0)), 0)
        self.assertEqual(rc.session_id(utc(2024, 7, 12, 20, 59)), 4)
        # Saturday is closed; Sunday before 17:00 ET is closed, then off_hours, then asia.
        self.assertEqual(rc.session_id(utc(2024, 7, 13, 15, 0)), 0)
        self.assertEqual(rc.session_id(utc(2024, 7, 14, 20, 59)), 0)  # 16:59 EDT Sunday
        self.assertEqual(rc.session_id(utc(2024, 7, 14, 21, 0)), 5)   # 17:00 EDT Sunday
        self.assertEqual(rc.session_id(utc(2024, 7, 14, 22, 59)), 5)
        self.assertEqual(rc.session_id(utc(2024, 7, 14, 23, 0)), 1)   # 19:00 EDT Sunday
        # Sunday 23:59 EDT is still asia and belongs to Monday's trading day.
        self.assertEqual(rc.session_id(utc(2024, 7, 15, 3, 59)), 1)
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 7, 15, 3, 59))), "2024-07-15")

    def test_trading_day_rolls_at_1700_et(self):
        # Friday 2024-01-05 16:59 EST / 17:00 EST (21:59 / 22:00 UTC).
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 5, 21, 59, 59))), "2024-01-05")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 5, 22, 0, 0))), "2024-01-06")
        # Sunday 2024-01-07 16:59 / 17:00 / 18:59 / 19:00 EST (21:59, 22:00, 23:59, 00:00 UTC).
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 7, 21, 59, 59))), "2024-01-07")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 7, 22, 0, 0))), "2024-01-08")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 7, 23, 59, 59))), "2024-01-08")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 1, 8, 0, 0, 0))), "2024-01-08")
        # DST switch: 2024-03-10 17:00 EDT is 21:00 UTC, and 17:00 EST would be 22:00 UTC.
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 3, 10, 20, 59))), "2024-03-10")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 3, 10, 21, 0))), "2024-03-11")
        # 2024-11-03 17:00 EST is 22:00 UTC (after DST ends at 06:00 UTC).
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 11, 3, 21, 59))), "2024-11-03")
        self.assertEqual(rc.day_str(rc.trading_dayno(utc(2024, 11, 3, 22, 0))), "2024-11-04")


class HelperTests(unittest.TestCase):
    def test_contiguous_prefix_helper(self):
        # filled slots: 0,1,2,3, (4 blank), 5,6, (7 blank)
        prefix = array("i", [0, 1, 2, 3, 4, 4, 5, 6, 6])
        self.assertTrue(rc.contiguous(prefix, 0, 3))
        self.assertTrue(rc.contiguous(prefix, 2, 3))
        self.assertTrue(rc.contiguous(prefix, 5, 6))
        self.assertFalse(rc.contiguous(prefix, 0, 4))
        self.assertFalse(rc.contiguous(prefix, 4, 4))
        self.assertFalse(rc.contiguous(prefix, 3, 5))
        self.assertFalse(rc.contiguous(prefix, -1, 1))
        self.assertFalse(rc.contiguous(prefix, 0, 8))
        self.assertFalse(rc.contiguous(prefix, 5, 4))

    def test_bh_fdr_known_vector_and_none(self):
        ps = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, None]
        q = rl.bh_fdr(ps)
        expected = [0.008, 0.032, 0.0672, 0.0672, 0.0672, 0.08, 0.074 * 8 / 7, 0.205]
        for got, exp in zip(q[:8], expected):
            self.assertAlmostEqual(got, exp, places=10)
        self.assertIsNone(q[8])
        self.assertEqual(len(q), len(ps))

    def test_bh_fdr_monotonic_and_assign_q(self):
        q = rl.bh_fdr([0.01, 0.02, 0.03, 0.04])
        for got in q:
            self.assertAlmostEqual(got, 0.04, places=12)
        rows = [{"p": 0.01}, {"p": 0.04}, {"p": 0.03}, {"p": 0.002}, {"p": None}]
        rl.assign_q(rows)
        self.assertAlmostEqual(rows[0]["q"], 0.02, places=12)
        self.assertAlmostEqual(rows[1]["q"], 0.04, places=12)
        self.assertAlmostEqual(rows[2]["q"], 0.04, places=12)
        self.assertAlmostEqual(rows[3]["q"], 0.008, places=12)
        self.assertIsNone(rows[4]["q"])

    def test_quantile_pearson_spearman(self):
        self.assertEqual(rl.pctile([4, 1, 3, 2], 0.5), 2.5)
        self.assertAlmostEqual(rl.pctile([1, 2, 3, 4], 0.25), 1.75, places=12)
        self.assertAlmostEqual(rc.pearson([1, 2, 3, 4], [2, 4, 6, 8]), 1.0, places=12)
        self.assertAlmostEqual(rc.pearson([1, 2, 3], [-1, -2, -3]), -1.0, places=12)
        self.assertAlmostEqual(rc.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0, places=12)
        # Ranks with a tie: x ranks [1, 2, 2, 4], y ranks [1, 2, 3, 4].
        self.assertIsNotNone(rc.spearman([1, 2, 2, 4], [1, 2, 3, 4]))
        lo, hi = rc.wilson_ci(50, 100)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)


class SelectionProtocolTests(unittest.TestCase):
    def setUp(self):
        base = utc(2024, 1, 1, 0, 0)
        n = 220
        n_grid = 260
        d = rl.Data.__new__(rl.Data)
        d.ts = array("d", [base + i * 300.0 for i in range(n)])
        d.gidx = array("i", range(n))
        d.n_bars = n
        d.n_grid = n_grid
        d.split = bytearray([0] * 100 + [1] * 100 + [2] * 20)
        d.T = {name: array("d", [1.0]) * n for name in ("fwd_15m", "fwd_30m", "fwd_60m")}
        d.bar_at = array("i", list(range(n)) + [-1] * (n_grid - n))
        d.prefix = array("i", range(n_grid + 1))
        d.split_starts = [base, base + 100 * 300.0, base + 200 * 300.0]
        d.split_ends = [base + 100 * 300.0, base + 200 * 300.0, base + 220 * 300.0]
        d._sel_cache = {}
        self.d = d

    def test_embargo_and_same_split_endpoint(self):
        d = self.d
        # Train hi = b1 - 3600s: i=85 ends exactly at hi; i=86 ends 5m into embargo.
        self.assertTrue(d.eligible(85, 0, 3))
        self.assertFalse(d.eligible(86, 0, 3))
        # Validation lo = b1 + 3600s: i=112 starts exactly at lo; i=111 is in embargo.
        self.assertTrue(d.eligible(112, 1, 3))
        self.assertFalse(d.eligible(111, 1, 3))
        # Holdout lo = b2 + 3600s: i=212 starts exactly at lo; i=211 is in embargo.
        self.assertTrue(d.eligible(212, 2, 3))
        self.assertFalse(d.eligible(211, 2, 3))

    def test_select_is_non_overlapping_and_embargoed(self):
        d = self.d
        train = d.select(3, 0)
        self.assertEqual(train, list(range(0, 85, 3)))
        self.assertEqual(train[-1], 84)
        self.assertTrue(all(b - a >= 3 for a, b in zip(train, train[1:])))
        self.assertTrue(all(i <= 85 for i in train))
        val = d.select(3, 1)
        self.assertEqual(val, list(range(112, 185, 3)))
        self.assertEqual(val[-1], 184)
        self.assertTrue(all(b - a >= 3 for a, b in zip(val, val[1:])))
        hold = d.select(3, 2)
        self.assertEqual(hold, [212, 215])
        self.assertTrue(all(b - a >= 3 for a, b in zip(hold, hold[1:])))
        # Cached result is the same object/list content.
        self.assertEqual(d.select(3, 0), train)

    def test_select_drops_missing_targets(self):
        d = self.d
        d.T["fwd_15m"][6] = math.nan
        train = d.select(3, 0)
        self.assertIn(0, train)
        self.assertIn(3, train)
        self.assertNotIn(6, train)
        # After skipping 6, the next eligible anchor is 7 (still non-overlapping with 3).
        self.assertIn(7, train)
        self.assertEqual(train[:4], [0, 3, 7, 10])
        self.assertTrue(all(b - a >= 3 for a, b in zip(train, train[1:])))
        self.assertTrue(all(i <= 85 for i in train))


if __name__ == "__main__":
    unittest.main()
