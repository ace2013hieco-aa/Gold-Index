"""Data integrity tests for the GSI Step 0A gold research work package.

Uses only the Python standard library. Raw inputs and the 5m bar CSV are
read-only; nothing is modified.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
OUT = ROOT / "out"
TABLES = OUT / "tables"
CHARTS = OUT / "charts"

RAW_EXPECTED = {
    "tick50": {
        "path": WORKSPACE / "XAUUSD_Tick50_All.csv",
        "size_bytes": 438698340,
        "sha256": "8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6",
        "header": "OpenTimeUtc,Open,High,Low,Close,TickVolume,Spread",
    },
    "m5": {
        "path": WORKSPACE / "XAUUSD_Minute5_All.csv",
        "size_bytes": 10419757,
        "sha256": "E7A259CEC1DD7F7DEDC9E59B368047B036ACE6A195EEEC1FADA6B45EA58D6CE0",
        "header": "OpenTimeUtc,Open,High,Low,Close,TickVolume,Spread",
    },
    "tick25": {
        "path": Path(r"C:\XAUUSD_Tick25_All.csv"),
        "size_bytes": 121716315,
        "sha256": "5B038F5BEB2D84FD76498411A32EB4EF8368C35BE6F30EFC96DD6E8758A7C29A",
        "header": "OpenTimeUtc,Open,High,Low,Close,TickVolume,Spread",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class DataIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audit = load_json(OUT / "audit_tick50.json")
        cls.bars_meta = load_json(OUT / "bars_meta.json")
        cls.quality = load_json(OUT / "quality_summary.json")
        cls.source = load_json(OUT / "source_comparison.json")

    def test_raw_inputs_exist_and_match_hashes(self):
        for name, exp in RAW_EXPECTED.items():
            with self.subTest(raw=name):
                p = exp["path"]
                self.assertTrue(p.exists(), f"missing raw input {p}")
                self.assertEqual(p.stat().st_size, exp["size_bytes"])
                with p.open("r", encoding="utf-8-sig", newline="") as fh:
                    header = fh.readline().strip()
                self.assertEqual(header, exp["header"])
                self.assertEqual(sha256_file(p), exp["sha256"])

    def test_tick50_raw_row_and_placeholder_audit(self):
        a = self.audit
        self.assertEqual(a["rows"], 6_595_047)
        self.assertEqual(a["bytes"], 438_698_340)
        for key in ("bad_len", "bad_parse", "bad_nan", "ohlc_violations", "nonpositive",
                    "duplicate_timestamps", "nonmonotonic"):
            self.assertEqual(a[key], 0, key)
        self.assertEqual(a["header"], ["OpenTimeUtc", "Open", "High", "Low", "Close", "TickVolume", "Spread"])
        self.assertEqual(a["first_utc"], "2013-07-24T06:00:59.224000+00:00")
        self.assertEqual(a["last_utc"], "2026-09-07T11:33:20.159000+00:00")
        self.assertEqual(a["first_close"], 1341.77)
        self.assertEqual(a["last_close"], 4384.17)
        self.assertEqual(a["first_row"][0], "2013-07-24T06:00:59.2240000Z")
        self.assertEqual(a["last_row"][0], "2026-09-07T11:33:20.1590000Z")
        self.assertEqual(a["last_row"][5], "15")
        # TickVolume is a placeholder: 50 everywhere except the final 15-tick partial row.
        self.assertEqual(a["unique_tick_volume"], 2)
        self.assertEqual(a["tick_volume_top"], [[50, 6_595_046], [15, 1]])
        self.assertEqual(a["tick_volume_min"], 15)
        self.assertEqual(a["tick_volume_max"], 50)
        # Spread is a placeholder: 0.0 for every row.
        self.assertEqual(a["unique_spread"], 1)
        self.assertEqual(a["spread_top"], [[0.0, 6_595_047]])
        self.assertEqual(a["trading_days"], 3381)
        self.assertEqual(len(a["missing_weekdays"]), 44)
        self.assertAlmostEqual(a["mean_interval_s"], 62.794882846154515, places=9)
        self.assertEqual(a["gaps_over_120s"], 341_402)
        self.assertEqual(a["gaps_over_3600s"], 3_487)
        self.assertEqual(a["gaps_over_day"], 697)

    def test_bars_meta_and_1m_grid_counts(self):
        b = self.bars_meta
        self.assertEqual(b["rows"], 6_595_047)
        self.assertEqual(b["raw_volume_values"], {"50": 6_595_046, "15": 1})
        self.assertEqual(b["bars5m"], 896_690)
        self.assertEqual(b["bucket_1m_start_utc"], "2013-07-24T06:00:00Z")
        self.assertEqual(b["bucket_1m_end_utc"], "2026-09-07T11:33:00Z")
        self.assertEqual(b["one_minute_slots"], 6_902_254)
        self.assertEqual(b["one_minute_filled"], 3_456_179)
        self.assertAlmostEqual(b["one_minute_fill_of_all_slots"], 0.50073, places=5)
        self.assertEqual(b["one_minute_active_segments"], 233_047)
        self.assertEqual(b["one_minute_active_slots"], 3_839_687)
        self.assertAlmostEqual(b["one_minute_fill_in_active_segments"], 0.90012, places=5)
        self.assertEqual(b["one_minute_slots_with_gt1_rawbar"], 1_718_010)

    def test_quality_summary_grid_and_returns(self):
        q = self.quality
        g = q["grid_5m"]
        self.assertEqual(g["grid_start_utc"], "2013-07-24T06:00:00Z")
        self.assertEqual(g["grid_end_utc"], "2026-09-07T11:30:00Z")
        self.assertEqual(g["grid_slots"], 1_380_451)
        self.assertEqual(g["filled_slots"], 896_690)
        self.assertEqual(g["blank_slots"], 1_380_451 - 896_690)
        self.assertAlmostEqual(g["fill_of_all_calendar_slots"], 0.64956, places=5)
        self.assertEqual(g["segments_gap_gt_30m"], 3_569)
        self.assertEqual(g["active_segment_slots"], 923_205)
        self.assertEqual(g["missing_slots_inside_segments"], 26_515)
        self.assertAlmostEqual(g["fill_inside_segments"], 0.971279, places=6)
        self.assertEqual(g["segment_len_min_slots"], 1)
        self.assertEqual(g["segment_len_median_slots"], 276)
        self.assertEqual(g["segment_len_max_slots"], 287)
        gaps = q["gaps_5m"]
        self.assertEqual(gaps["gaps_5_to_30m"], 20_915)
        self.assertAlmostEqual(gaps["gaps_5_to_30m_share_of_transitions"], 0.02332, places=5)
        self.assertEqual(gaps["gaps_5_to_30m_total_missing_slots"], 26_515)
        self.assertEqual(q["bars_5m_integrity"]["bars"], 896_690)
        self.assertEqual(q["bars_5m_integrity"]["ohlc_violations"], 0)
        self.assertEqual(q["bars_5m_integrity"]["raw_bars_per_5m_min"], 1)
        self.assertEqual(q["bars_5m_integrity"]["raw_bars_per_5m_max"], 84)
        self.assertEqual(q["bars_5m_integrity"]["raw_bars_per_5m_p99"], 25.0)
        self.assertAlmostEqual(q["bars_5m_integrity"]["raw_bars_per_5m_mean"], 7.355, places=3)
        r5 = q["returns_5m_bps"]
        self.assertEqual(r5["n"], 872_206)
        self.assertAlmostEqual(r5["mean"], 0.01114, places=5)
        self.assertAlmostEqual(r5["std"], 6.21299, places=5)
        self.assertAlmostEqual(r5["excess_kurt"], 64.6759, places=4)
        self.assertEqual(r5["min"], -385.8259)
        self.assertEqual(r5["max"], 298.2482)
        d = q["daily"]
        self.assertEqual(d["trading_day_buckets"], 3_381)
        self.assertEqual(d["full_days"], 3_337)
        self.assertEqual(d["partial_days"], 44)
        self.assertEqual(d["daily_returns_n"], 3_336)
        self.assertEqual(d["first_full_day"], "2013-07-25")
        self.assertEqual(d["last_full_day"], "2026-09-04")
        self.assertEqual(d["first_close"], 1334.09)
        self.assertEqual(d["last_close"], 4420.83)
        self.assertAlmostEqual(d["total_return_pct"], 231.374, places=3)
        self.assertEqual(d["up_days"] + d["down_days"], 3_335)
        self.assertEqual(d["min_pct"], -11.387)
        self.assertEqual(d["max_pct"], 5.86)
        self.assertAlmostEqual(d["max_drawdown_pct"], -26.667, places=3)
        self.assertEqual(q["daily_bar_counts"]["counts_lt_200"], 44)
        self.assertEqual(q["daily_bar_counts"]["max"], 276)

    def test_quality_tables(self):
        with (TABLES / "quality_by_year.csv").open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 14)
        self.assertEqual(sum(int(r["bars_5m"]) for r in rows), 896_690)
        self.assertEqual(sum(int(r["gaps_5_30m"]) for r in rows), 20_915)
        by_year = {r["year"]: r for r in rows}
        self.assertEqual(by_year["2013"]["gaps_5_30m"], "2034")
        self.assertEqual(by_year["2014"]["gaps_5_30m"], "7487")
        self.assertEqual(by_year["2025"]["gaps_5_30m"], "3")
        self.assertEqual(by_year["2026"]["gaps_5_30m"], "1")
        self.assertAlmostEqual(float(by_year["2014"]["gap_5_30m_pct"]), 12.92, places=2)
        with (TABLES / "timeframe_completeness.csv").open(encoding="utf-8", newline="") as fh:
            tf = {r["timeframe_min"]: r for r in csv.DictReader(fh)}
        self.assertEqual(len(tf), 6)
        self.assertEqual(tf["1"]["fill_inside_segments_pct"], "77.087")
        self.assertEqual(tf["1"]["missing_slots"], "1027271")
        self.assertEqual(tf["1"]["expected_slots_in_5m_segments"], "4483450")
        self.assertEqual(tf["1"]["bars"], "3456179")
        self.assertEqual(tf["5"]["fill_inside_segments_pct"], "97.128")
        self.assertAlmostEqual(float(tf["30"]["fill_inside_segments_pct"]), 100.0, places=6)
        with (TABLES / "quality_by_session.csv").open(encoding="utf-8", newline="") as fh:
            sess = {r["session"]: r for r in csv.DictReader(fh)}
        self.assertEqual(sess["asia"]["bars_5m"], "308340")
        self.assertEqual(sess["new_york"]["bars_5m"], "190422")
        self.assertEqual(sess["off_hours"]["bars_5m"], "35180")
        self.assertEqual(sess["closed"]["bars_5m"], "7")
        self.assertEqual(sum(int(r["bars_5m"]) for r in sess.values()), 896_690)

    def test_cross_source_comparison(self):
        s = self.source
        m5 = s["tick50_vs_m5"]
        self.assertEqual(m5["common_5m_buckets"], 151_469)
        self.assertEqual(m5["m5_only_inside_tick50_span"], 14)
        self.assertEqual(m5["tick50_only_inside_m5_span"], 0)
        self.assertEqual(m5["consecutive_5m_returns_n"], 150_911)
        self.assertAlmostEqual(m5["return_pearson"], 0.933651, places=6)
        self.assertAlmostEqual(m5["volume_m5_vs_t50_rawbars_corr"], 0.997202, places=6)
        self.assertEqual(m5["m5_vol_over_t50_rawbars_median"], 100.0)
        t25 = s["tick50_vs_tick25"]
        self.assertEqual(t25["common_5m_buckets"], 58_765)
        self.assertEqual(t25["consecutive_5m_returns_n"], 58_547)
        self.assertAlmostEqual(t25["return_pearson"], 0.979539, places=6)
        self.assertAlmostEqual(t25["close_abs_diff_bps"]["mean"], 0.73789, places=5)
        self.assertEqual(t25["close_abs_diff_bps"]["max"], 49.2235)
        daily = s["daily_close_comparison"]
        self.assertEqual(daily["common_full_days"], 213)
        self.assertAlmostEqual(daily["m5_minus_t50_abs_bps"]["mean"], 14.13194, places=5)
        self.assertAlmostEqual(daily["m5_minus_t25_abs_bps"]["max"], 208.219, places=3)

    def test_bars5m_csv_invariants(self):
        path = OUT / "bars5m.csv"
        self.assertTrue(path.exists(), "out/bars5m.csv must exist for the full test suite")
        expected_header = ["bucket_start_utc", "open", "high", "low", "close",
                           "tick_volume_placeholder", "raw_bar_count", "first_raw_utc", "last_raw_utc"]
        count = 0
        total_raw = 0
        min_raw = 10 ** 9
        max_raw = 0
        first_bucket = last_bucket = None
        prev_ts = None
        with path.open("r", encoding="utf-8", newline="") as fh:
            r = csv.DictReader(fh)
            self.assertEqual(r.fieldnames, expected_header)
            for row in r:
                ts = datetime.fromisoformat(row["bucket_start_utc"].replace("Z", "+00:00")).timestamp()
                self.assertEqual(ts % 300, 0)
                if prev_ts is not None:
                    self.assertGreater(ts, prev_ts)
                else:
                    first_bucket = row["bucket_start_utc"]
                prev_ts = ts
                last_bucket = row["bucket_start_utc"]
                o = float(row["open"]); h = float(row["high"]); l = float(row["low"]); c = float(row["close"])
                self.assertTrue(all(math.isfinite(x) and x > 0 for x in (o, h, l, c)))
                self.assertGreaterEqual(h, max(o, c))
                self.assertLessEqual(l, min(o, c))
                self.assertGreaterEqual(h, l)
                nraw = int(row["raw_bar_count"])
                self.assertGreaterEqual(nraw, 1)
                self.assertEqual(int(row["tick_volume_placeholder"]), 50 * nraw)
                fraw = datetime.fromisoformat(row["first_raw_utc"].replace("Z", "+00:00")).timestamp()
                lraw = datetime.fromisoformat(row["last_raw_utc"].replace("Z", "+00:00")).timestamp()
                self.assertGreaterEqual(fraw, ts)
                self.assertLess(fraw, ts + 300)
                self.assertGreaterEqual(lraw, fraw)
                self.assertLess(lraw, ts + 300)
                count += 1
                total_raw += nraw
                min_raw = min(min_raw, nraw)
                max_raw = max(max_raw, nraw)
        self.assertEqual(count, 896_690)
        self.assertEqual(total_raw, 6_595_047)
        self.assertEqual(min_raw, 1)
        self.assertEqual(max_raw, 84)
        self.assertEqual(first_bucket, "2013-07-24T06:00:00Z")
        self.assertEqual(last_bucket, "2026-09-07T11:30:00Z")

    def test_required_artifacts_and_json_parse(self):
        json_files = sorted(OUT.glob("*.json"))
        self.assertGreaterEqual(len(json_files), 12)
        for p in json_files:
            with self.subTest(json=p.name):
                data = load_json(p)
                self.assertIsInstance(data, (dict, list))
        tables = sorted(TABLES.glob("*.csv"))
        charts = sorted(CHARTS.glob("*.svg"))
        self.assertEqual(len(tables), 43)
        self.assertEqual(len(charts), 10)
        for p in tables:
            with self.subTest(table=p.name):
                with p.open("r", encoding="utf-8", newline="") as fh:
                    header = next(csv.reader(fh))
                self.assertGreater(len(header), 0)
        for p in charts:
            with self.subTest(chart=p.name):
                text = p.read_text(encoding="utf-8")
                self.assertIn("<svg", text[:1000])
                self.assertGreater(p.stat().st_size, 2000)
        for name in ("results_ab.json", "results_cd.json", "results_ef.json",
                     "results_gh.json", "results_ij.json", "results_l.json"):
            self.assertTrue((OUT / name).exists(), name)
        self.assertFalse((OUT / "results_k.json").exists(),
                         "Study K writes CSVs read by Study L; results_k.json is intentionally absent")
        with (OUT / "features_5m_sample.csv").open(encoding="utf-8", newline="") as fh:
            samples = list(csv.DictReader(fh))
        self.assertEqual(len(samples), 5000)
        self.assertEqual(samples[0]["ts_utc"], "2013-07-24T06:00:00Z")


if __name__ == "__main__":
    unittest.main()
