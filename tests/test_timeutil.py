import unittest
from datetime import datetime, timedelta, timezone

from tests.helpers import ROOT  # noqa: F401  (adds project root to sys.path)

from gsi import timeutil
from gsi.timeutil import (
    format_utc,
    is_us_eastern_dst,
    next_poll_slot,
    ny_session_name,
    parse_utc,
    session_info,
    to_new_york,
    us_eastern_dst_bounds_utc,
)

UTC = timezone.utc


class TestParsing(unittest.TestCase):
    def test_parse_and_format_roundtrip(self):
        dt = parse_utc("2026-12-23T18:00:00Z")
        self.assertEqual(dt, datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC))
        self.assertEqual(format_utc(dt), "2026-12-23T18:00:00.000000Z")
        self.assertEqual(parse_utc("2026-12-23T18:00:00.250000Z").microsecond, 250000)
        self.assertEqual(parse_utc("2026-12-23T20:00:00+02:00"), dt)
        # Naive timestamps are treated as UTC by convention (documented behavior).
        self.assertEqual(parse_utc(datetime(2026, 12, 23, 18, 0, 0)), dt)

    def test_parse_rejects_garbage(self):
        for bad in ("", "not-a-date", None, 123):
            with self.assertRaises(ValueError):
                parse_utc(bad)


class TestDst(unittest.TestCase):
    def test_2026_bounds(self):
        start, end = us_eastern_dst_bounds_utc(2026)
        self.assertEqual(start, datetime(2026, 3, 8, 7, 0, tzinfo=UTC))
        self.assertEqual(end, datetime(2026, 11, 1, 6, 0, tzinfo=UTC))

    def test_2027_bounds(self):
        start, end = us_eastern_dst_bounds_utc(2027)
        self.assertEqual(start, datetime(2027, 3, 14, 7, 0, tzinfo=UTC))
        self.assertEqual(end, datetime(2027, 11, 7, 6, 0, tzinfo=UTC))

    def test_offset_switch_boundaries(self):
        self.assertFalse(is_us_eastern_dst(datetime(2026, 3, 8, 6, 59, 59, tzinfo=UTC)))
        self.assertTrue(is_us_eastern_dst(datetime(2026, 3, 8, 7, 0, 0, tzinfo=UTC)))
        self.assertTrue(is_us_eastern_dst(datetime(2026, 11, 1, 5, 59, 59, tzinfo=UTC)))
        self.assertFalse(is_us_eastern_dst(datetime(2026, 11, 1, 6, 0, 0, tzinfo=UTC)))
        self.assertEqual(to_new_york(datetime(2026, 1, 15, 17, 0, tzinfo=UTC)).hour, 12)
        self.assertEqual(to_new_york(datetime(2026, 7, 15, 16, 0, tzinfo=UTC)).hour, 12)
        info_winter = session_info(datetime(2026, 1, 15, 17, 0, tzinfo=UTC))
        info_summer = session_info(datetime(2026, 7, 15, 16, 0, tzinfo=UTC))
        self.assertEqual(info_winter["utc_offset_label"], "UTC-5 (EST)")
        self.assertEqual(info_summer["utc_offset_label"], "UTC-4 (EDT)")


class TestSessions(unittest.TestCase):
    def test_winter_weekday_buckets(self):
        # Wednesday 2026-12-23 (EST = UTC-5)
        cases = [
            (datetime(2026, 12, 23, 13, 0, tzinfo=UTC), "overlap"),   # 08:00 ET
            (datetime(2026, 12, 23, 16, 59, 59, tzinfo=UTC), "overlap"),
            (datetime(2026, 12, 23, 17, 0, tzinfo=UTC), "new_york"),  # 12:00 ET
            (datetime(2026, 12, 23, 21, 59, tzinfo=UTC), "new_york"),
            (datetime(2026, 12, 23, 22, 0, tzinfo=UTC), "off_hours"),  # 17:00 ET
            (datetime(2026, 12, 23, 23, 59, tzinfo=UTC), "off_hours"),
            (datetime(2026, 12, 24, 0, 0, tzinfo=UTC), "asia"),  # 19:00 ET Wed
            (datetime(2026, 12, 23, 8, 0, tzinfo=UTC), "london"),  # 03:00 ET -> check
            (datetime(2026, 12, 23, 7, 59, 59, tzinfo=UTC), "asia"),
            (datetime(2026, 12, 23, 12, 59, 59, tzinfo=UTC), "london"),
        ]
        for dt, expected in cases:
            with self.subTest(dt=dt):
                self.assertEqual(ny_session_name(dt), expected)

    def test_dst_moves_session_clock(self):
        # 16:30Z is 11:30 EST (overlap) in winter but 12:30 EDT (new_york) in summer.
        self.assertEqual(ny_session_name(datetime(2026, 1, 15, 16, 30, tzinfo=UTC)), "overlap")
        self.assertEqual(ny_session_name(datetime(2026, 7, 15, 16, 30, tzinfo=UTC)), "new_york")

    def test_weekend_and_sunday_handling(self):
        # 2026-12-26 is Saturday, 2026-12-27 Sunday, 2026-12-25 Friday.
        self.assertEqual(ny_session_name(datetime(2026, 12, 26, 15, 0, tzinfo=UTC)), "closed")
        self.assertEqual(ny_session_name(datetime(2026, 12, 25, 22, 30, tzinfo=UTC)), "closed")  # Fri 17:30 ET
        self.assertEqual(ny_session_name(datetime(2026, 12, 25, 21, 59, tzinfo=UTC)), "new_york")  # Fri 16:59 ET
        self.assertEqual(ny_session_name(datetime(2026, 12, 27, 15, 0, tzinfo=UTC)), "closed")  # Sun 10:00 ET
        self.assertEqual(ny_session_name(datetime(2026, 12, 27, 22, 0, tzinfo=UTC)), "off_hours")  # Sun 17:00 ET
        self.assertEqual(ny_session_name(datetime(2026, 12, 27, 23, 59, tzinfo=UTC)), "off_hours")  # Sun 18:59 ET
        self.assertEqual(ny_session_name(datetime(2026, 12, 28, 0, 0, tzinfo=UTC)), "asia")  # Sun 19:00 ET

    def test_low_liquidity_flags_and_labels(self):
        for name, low in (("overlap", False), ("new_york", False), ("london", False),
                          ("asia", True), ("off_hours", True), ("closed", True)):
            self.assertEqual(name in timeutil.LOW_LIQUIDITY_SESSIONS, low)
        info = session_info(datetime(2026, 12, 28, 0, 0, tzinfo=UTC))
        self.assertEqual(info["name"], "asia")
        self.assertTrue(info["low_liquidity"])
        self.assertEqual(info["label"], "Asia")
        self.assertIn("not an exchange calendar", info["note"])


class TestNextPollSlot(unittest.TestCase):
    def test_slots(self):
        base = datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC)
        cases = [
            (base.replace(minute=10, second=50), 15, 0),   # 10:50 -> 10:15? no, 11:15? handled below
        ]
        # 10:50 -> next :15 is 11:15 (25s away)
        self.assertEqual(next_poll_slot(base.replace(minute=10, second=50)), base.replace(minute=11, second=15))
        # 14:59 -> 15:15
        self.assertEqual(next_poll_slot(base.replace(minute=14, second=59)), base.replace(minute=15, second=15))
        # 15:00 -> 15:15
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=0)), base.replace(minute=15, second=15))
        # 15:11 -> 15:15 (4s >= lead 4)
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=11)), base.replace(minute=15, second=15))
        # 15:11.001 is less than 4s before :15 -> :45
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=11, microsecond=1000)), base.replace(minute=15, second=45))
        # 15:30 -> 15:45
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=30)), base.replace(minute=15, second=45))
        # 15:41.5 -> :45 with lead=4 would be 3.5s -> skip to next :15
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=41, microsecond=500000)), base.replace(minute=16, second=15))
        # Hour rollover: 45:42? 18:59:50 -> 19:00:15
        self.assertEqual(next_poll_slot(base.replace(minute=59, second=50)), base.replace(hour=19, minute=0, second=15))
        # lead_seconds=0 allows exactly now slot
        self.assertEqual(next_poll_slot(base.replace(minute=15, second=15), lead_seconds=0), base.replace(minute=15, second=15))


if __name__ == "__main__":
    unittest.main()
