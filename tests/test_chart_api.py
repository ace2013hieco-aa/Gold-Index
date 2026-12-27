"""HTTP tests for the read-only Phase 1 market status and candle API."""
from __future__ import annotations

import http.client
import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import FAKE_CONTEXT_FETCHERS, ROOT
from tests.test_server import ServerBase, counting_fetchers

from gsi import db, server as server_mod
from gsi.config import load_configs
from gsi.timeutil import format_utc

UTC = timezone.utc
BASE = datetime(2026, 12, 23, 0, 0, 0, tzinfo=UTC)

ROWS = [
    (BASE - timedelta(minutes=15), 5000.0),                  # 23:45 bucket, 1 sample
    (BASE - timedelta(minutes=5), 5100.0),                   # 23:55 bucket, 2 samples
    (BASE - timedelta(minutes=4, seconds=30), 5120.0),
    (BASE + timedelta(seconds=0), 5200.0),                   # 00:00 bucket, 4 samples (forming)
    (BASE + timedelta(seconds=30), 5210.0),
    (BASE + timedelta(seconds=60), 5190.0),
    (BASE + timedelta(seconds=90), 5205.0),
]


def seed_rows(root: Path, mode: str, rows: list[tuple[datetime, float]]) -> None:
    path = db.paths_for_mode(root, mode)["db"]
    conn = db.connect(path, mode=mode)
    try:
        for i, (completed, price) in enumerate(rows):
            cycle = {
                "cycle_received_at": completed - timedelta(seconds=2),
                "cycle_completed_at": completed,
                "endpoints": {
                    "gold_usd": {
                        "ok": True,
                        "http_status": 200,
                        "error": None,
                        "payload": {
                            "symbol": "XAU",
                            "currency": "USD",
                            "price": float(price),
                            "updatedAt": format_utc(completed - timedelta(seconds=5)),
                        },
                    }
                },
            }
            _, inserted = db.insert_raw_cycle(conn, cycle, source="test-live")
            assert inserted, f"row {i} was not inserted"
        conn.commit()
    finally:
        conn.close()


class TestChartApiLive(ServerBase, unittest.TestCase):
    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = BASE + timedelta(minutes=2)
        seed_rows(cls.root, cls.mode, ROWS)
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    # ---- status ----------------------------------------------------------
    def test_status_contract_and_read_only_metadata(self):
        status, headers, body = self.request("/api/market/status")
        self.assertEqual(status, 200, body[:300])
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assert_security_headers(headers)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["schema_version"], "gsi.market-status/0.1")
        self.assertIs(data["ok"], True)
        self.assertEqual(data["symbol"], "XAUUSD")
        self.assertEqual(data["provider_id"], "gold-api-snapshot-store")
        self.assertEqual(data["data_mode"], "LIVE")
        self.assertIs(data["simulated"], False)
        self.assertIs(data["price_included"], False)
        self.assertEqual(data["data_state"], "AVAILABLE")
        self.assertEqual(data["bar_basis"], "periodic_last_price_snapshots")
        self.assertEqual(data["source_class"], "sample-derived")
        self.assertIs(data["is_exchange_ohlc"], False)
        self.assertIs(data["volume_supported"], False)
        self.assertIn("SAMPLE-DERIVED", data["disclosure"])
        self.assertEqual(data["source"]["endpoint_key"], "gold_usd")
        self.assertEqual(data["source"]["endpoint_url"], "https://api.gold-api.com/price/XAU")
        self.assertEqual(data["source"]["expected_currency"], "USD")
        caps = data["capabilities"]
        self.assertIs(caps["supports_tick"], False)
        self.assertIs(caps["supports_historical_ohlc"], False)
        self.assertIs(caps["supports_volume"], False)
        self.assertEqual(caps["observation_cadence_seconds"], 30)
        self.assertEqual(caps["update_mechanism"], "polled_snapshots")
        self.assertEqual(caps["timeframes_supported"], ["5m", "15m", "1h", "4h", "1D"])
        self.assertEqual(data["timeframes_supported"], ["5m", "15m", "1h", "4h", "1D"])
        self.assertEqual(
            data["storage"],
            {
                "read_only": True,
                "sqlite_uri_mode": "ro",
                "query_only": True,
                "required_stored_mode": "LIVE",
                "stored_mode": "LIVE",
                "mode_source": "meta.mode",
            },
        )
        self.assertEqual(data["freshness"]["state"], "LIVE")
        self.assertEqual(data["freshness"]["age_seconds"], 35.0)
        self.assertEqual(data["freshness"]["limit_seconds"], 90.0)
        self.assertEqual(data["freshness"]["latest_accepted_observation_utc"], "2026-12-23T00:01:30.000000Z")
        self.assertEqual(data["freshness"]["latest_accepted_source_time_utc"], "2026-12-23T00:01:25.000000Z")
        self.assertEqual(data["connection"]["state"], "CONNECTED")
        self.assertEqual(data["connection"]["consecutive_failures"], 0)
        self.assertIsNone(data["connection"]["last_error"])
        self.assertEqual(data["observations"]["cycles_considered"], 7)
        self.assertEqual(data["observations"]["accepted_unique"], 7)
        self.assertEqual(data["observations"]["rejected_total"], 0)
        self.assertEqual(data["observations"]["observation_time_field"], "cycle_completed_at")
        self.assertEqual(data["observations"]["source_timestamp_field"], "updatedAt")
        self.assertEqual(data["observations"]["max_source_age_seconds"], 90.0)
        self.assertEqual(data["observations"]["future_tolerance_seconds"], 5.0)
        self.assertEqual(data["latest_observation"]["source_time_utc"], "2026-12-23T00:01:25.000000Z")
        self.assertNotIn("price", data["latest_observation"])
        self.assertGreaterEqual(len(data["warnings"]), 1)
        # Status never exposes raw prices.
        text = body.decode("utf-8")
        for price in ("5000.0", "5100.0", "5120.0", "5200.0", "5210.0", "5190.0", "5205.0"):
            self.assertNotIn(price, text)

    # ---- candles ---------------------------------------------------------
    def test_candles_contract_sample_derived_labels_and_quality(self):
        data = self.get_json("/api/market/candles?timeframe=5m")
        self.assertEqual(data["schema_version"], "gsi.chart-candles/0.1")
        self.assertIs(data["ok"], True)
        self.assertEqual(data["symbol"], "XAUUSD")
        self.assertEqual(data["timeframe"], "5m")
        self.assertEqual(data["interval_seconds"], 300)
        self.assertEqual(data["provider_id"], "gold-api-snapshot-store")
        self.assertEqual(data["source_id"], "gold-api.com:price/XAU")
        self.assertEqual(data["source"]["endpoint_key"], "gold_usd")
        self.assertEqual(data["bar_basis"], "periodic_last_price_snapshots")
        self.assertEqual(data["source_class"], "sample-derived")
        self.assertIs(data["is_exchange_ohlc"], False)
        self.assertIs(data["volume_supported"], False)
        self.assertEqual(data["data_mode"], "LIVE")
        self.assertIs(data["simulated"], False)
        self.assertIn("SAMPLE-DERIVED", data["disclosure"])
        self.assertEqual(
            data["request"],
            {"timeframe": "5m", "from_utc": None, "to_utc": None, "limit": 2000},
        )
        self.assertEqual(data["storage"]["stored_mode"], "LIVE")
        self.assertIs(data["storage"]["read_only"], True)
        self.assertEqual(data["state"], "AVAILABLE")

        # Two closed-but-incomplete candles and one forming candle.
        self.assertEqual(len(data["candles"]), 2)
        first, second = data["candles"]
        self.assertEqual(first["bucket_start_utc"], "2026-12-22T23:45:00.000000Z")
        self.assertEqual(first["open"], 5000.0)
        self.assertEqual(first["high"], 5000.0)
        self.assertEqual(first["low"], 5000.0)
        self.assertEqual(first["close"], 5000.0)
        self.assertIsNone(first["volume"])
        self.assertEqual(first["sample_count"], 1)
        self.assertEqual(first["nominal_samples"], 10)
        self.assertEqual(first["coverage_ratio"], 0.1)
        self.assertIs(first["is_closed"], True)
        self.assertIs(first["is_complete"], False)
        self.assertIs(first["is_forming"], False)
        self.assertIn("incomplete", first["quality"]["flags"])
        self.assertIn("single_sample", first["quality"]["flags"])
        self.assertEqual(first["bar_basis"], "periodic_last_price_snapshots")
        self.assertEqual(first["source_class"], "sample-derived")
        self.assertIs(first["is_exchange_ohlc"], False)

        self.assertEqual(second["bucket_start_utc"], "2026-12-22T23:55:00.000000Z")
        self.assertEqual(second["open"], 5100.0)
        self.assertEqual(second["high"], 5120.0)
        self.assertEqual(second["low"], 5100.0)
        self.assertEqual(second["close"], 5120.0)
        self.assertEqual(second["sample_count"], 2)
        self.assertEqual(second["occupied_slots"], 2)
        self.assertEqual(second["coverage_ratio"], 0.2)
        self.assertEqual(second["quality"]["first_sample_utc"], "2026-12-22T23:55:00.000000Z")
        self.assertEqual(second["quality"]["first_source_time_utc"], "2026-12-22T23:54:55.000000Z")

        forming = data["forming_candle"]
        self.assertIsNotNone(forming)
        self.assertEqual(forming["bucket_start_utc"], "2026-12-23T00:00:00.000000Z")
        self.assertEqual(forming["bucket_end_utc"], "2026-12-23T00:05:00.000000Z")
        self.assertEqual(forming["open"], 5200.0)
        self.assertEqual(forming["high"], 5210.0)
        self.assertEqual(forming["low"], 5190.0)
        self.assertEqual(forming["close"], 5205.0)
        self.assertIsNone(forming["volume"])
        self.assertEqual(forming["sample_count"], 4)
        self.assertEqual(forming["occupied_slots"], 4)
        self.assertEqual(forming["nominal_samples"], 10)
        self.assertEqual(forming["coverage_ratio"], 0.4)
        self.assertIs(forming["is_closed"], False)
        self.assertIs(forming["is_complete"], False)
        self.assertIs(forming["is_forming"], True)
        self.assertIn("forming", forming["quality"]["flags"])
        self.assertEqual(forming["quality"]["first_sample_utc"], "2026-12-23T00:00:00.000000Z")
        self.assertEqual(forming["quality"]["last_sample_utc"], "2026-12-23T00:01:30.000000Z")
        self.assertEqual(forming["quality"]["rejected_sample_count"], 0)

        self.assertEqual(
            data["gaps"],
            [
                {
                    "start_utc": "2026-12-22T23:50:00.000000Z",
                    "end_utc": "2026-12-22T23:55:00.000000Z",
                    "buckets_missing": 1,
                    "timeframe": "5m",
                }
            ],
        )
        summary = data["quality_summary"]
        self.assertEqual(summary["observed_buckets"], 3)
        self.assertEqual(summary["missing_buckets"], 1)
        self.assertEqual(summary["unique_valid_samples"], 7)
        self.assertEqual(summary["nominal_slots"], 30)
        self.assertEqual(summary["occupied_slots"], 7)
        self.assertEqual(summary["coverage_ratio"], round(7 / 30, 6))
        self.assertEqual(summary["gap_count"], 1)
        self.assertEqual(summary["largest_gap_seconds"], 300.0)
        self.assertEqual(summary["max_internal_gap_seconds"], 30.0)
        self.assertEqual(summary["rejected_samples_by_reason"]["stale_source"], 0)
        self.assertEqual(data["observations"]["accepted_unique"], 7)
        self.assertEqual(data["freshness"]["state"], "LIVE")
        self.assertGreaterEqual(len(data["warnings"]), 1)
        self.assertTrue(any("SAMPLE-DERIVED" in w for w in data["warnings"]))

    def test_fifteen_minute_interval_merges_observations(self):
        data = self.get_json("/api/market/candles?timeframe=15m")
        self.assertEqual(data["timeframe"], "15m")
        self.assertEqual(data["interval_seconds"], 900)
        self.assertEqual(len(data["candles"]), 1)
        closed = data["candles"][0]
        self.assertEqual(closed["bucket_start_utc"], "2026-12-22T23:45:00.000000Z")
        self.assertEqual(closed["sample_count"], 3)
        self.assertEqual(closed["open"], 5000.0)
        self.assertEqual(closed["high"], 5120.0)
        self.assertEqual(closed["low"], 5000.0)
        self.assertEqual(closed["close"], 5120.0)
        forming = data["forming_candle"]
        self.assertEqual(forming["bucket_start_utc"], "2026-12-23T00:00:00.000000Z")
        self.assertEqual(forming["nominal_samples"], 30)
        self.assertEqual(forming["sample_count"], 4)
        self.assertEqual(forming["open"], 5200.0)
        self.assertEqual(forming["high"], 5210.0)
        self.assertEqual(forming["low"], 5190.0)
        self.assertEqual(forming["close"], 5205.0)
        self.assertEqual(forming["coverage_ratio"], round(4 / 30, 6))

    def test_range_and_limit_parameters(self):
        ranged = self.get_json(
            "/api/market/candles?timeframe=5m&from=2026-12-22T23:55:00Z&to=2026-12-23T00:00:00Z"
        )
        self.assertEqual(ranged["state"], "AVAILABLE")
        self.assertEqual(len(ranged["candles"]), 1)
        self.assertEqual(ranged["candles"][0]["bucket_start_utc"], "2026-12-22T23:55:00.000000Z")
        self.assertIsNone(ranged["forming_candle"])
        self.assertEqual(ranged["gaps"], [])
        self.assertEqual(
            ranged["range"],
            {"from_utc": "2026-12-22T23:55:00.000000Z", "to_utc": "2026-12-23T00:00:00.000000Z"},
        )
        self.assertEqual(ranged["request"]["from_utc"], "2026-12-22T23:55:00.000000Z")
        self.assertEqual(ranged["request"]["to_utc"], "2026-12-23T00:00:00.000000Z")

        limited = self.get_json("/api/market/candles?timeframe=5m&limit=1")
        self.assertIs(limited["truncated"], True)
        self.assertEqual(limited["total_observed_buckets_in_range"], 3)
        self.assertEqual(limited["candles"], [])
        self.assertEqual(limited["forming_candle"]["bucket_start_utc"], "2026-12-23T00:00:00.000000Z")
        self.assertEqual(
            limited["range"],
            {"from_utc": "2026-12-23T00:00:00.000000Z", "to_utc": "2026-12-23T00:05:00.000000Z"},
        )
        self.assertEqual(limited["request"]["limit"], 1)
        self.assertTrue(any("truncated" in w for w in limited["warnings"]))

    def test_empty_historical_range(self):
        data = self.get_json(
            "/api/market/candles?timeframe=5m&from=2027-01-01T00:00:00Z&to=2027-01-02T00:00:00Z"
        )
        self.assertEqual(data["state"], "NO_DATA_IN_RANGE")
        self.assertEqual(data["candles"], [])
        self.assertIsNone(data["forming_candle"])
        self.assertEqual(data["gaps"], [])
        self.assertIsNone(data["range"])
        self.assertIs(data["truncated"], False)
        self.assertEqual(data["quality_summary"]["observed_buckets"], 0)
        self.assertEqual(data["quality_summary"]["unique_valid_samples"], 0)
        self.assertTrue(any("No stored observations" in w for w in data["warnings"]))

        after_cutoff = self.get_json(
            "/api/market/candles?timeframe=1D&from=2026-12-23T01:00:00Z&to=2026-12-24T00:00:00Z"
        )
        self.assertEqual(after_cutoff["state"], "NO_DATA_IN_RANGE")
        self.assertEqual(after_cutoff["candles"], [])

    def test_head_requests_have_no_body(self):
        for path in ("/api/market/status", "/api/market/candles?timeframe=5m"):
            status, headers, body = self.request(path, method="HEAD")
            self.assertEqual(status, 200, path)
            self.assertEqual(body, b"", path)
            self.assertTrue(headers["Content-Type"].startswith("application/json"))
            self.assertGreater(int(headers["Content-Length"]), 10)
            self.assertEqual(headers.get("Cache-Control"), "no-store")
            self.assert_security_headers(headers)

    def test_invalid_timeframes_and_parameters_return_json_400(self):
        paths = [
            "/api/market/candles",
            "/api/market/candles?timeframe=",
            "/api/market/candles?timeframe=1m",
            "/api/market/candles?timeframe=25tick",
            "/api/market/candles?timeframe=500tick",
            "/api/market/candles?timeframe=5M",
            "/api/market/candles?timeframe=5m&timeframe=15m",
            "/api/market/candles?timeframe=5m&unknown=1",
            "/api/market/candles?timeframe=5m&from=2026-12-23T00:00:00",
            "/api/market/candles?timeframe=5m&from=not-a-time",
            "/api/market/candles?timeframe=5m&to=2026-12-23",
            "/api/market/candles?timeframe=5m&from=2026-12-24T00:00:00Z&to=2026-12-23T00:00:00Z",
            "/api/market/candles?timeframe=5m&limit=0",
            "/api/market/candles?timeframe=5m&limit=-1",
            "/api/market/candles?timeframe=5m&limit=10001",
            "/api/market/candles?timeframe=5m&limit=abc",
            "/api/market/candles?timeframe=5m&limit=1.5",
            "/api/market/candles?timeframe=5m&limit=",
            "/api/market/status?x=1",
            "/api/market/status?timeframe=5m",
        ]
        for path in paths:
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 400, body[:200])
                self.assertTrue(headers["Content-Type"].startswith("application/json"))
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assert_security_headers(headers)
                payload = json.loads(body.decode("utf-8"))
                self.assertIs(payload["ok"], False)
                self.assertEqual(payload["status"], 400)
                self.assertTrue(payload["error"])

    def test_no_write_methods_accepted_and_state_unchanged(self):
        before = self.db_state()
        calls_before = len(self.fetch_calls)
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            for path in ("/api/market/status", "/api/market/candles?timeframe=5m"):
                with self.subTest(method=method, path=path):
                    status, headers, body = self.request(path, method=method)
                    self.assertEqual(status, 405)
                    self.assertEqual(headers.get("Allow"), "GET, HEAD")
                    self.assertTrue(headers["Content-Type"].startswith("application/json"))
                    self.assertEqual(headers.get("Cache-Control"), "no-store")
                    self.assert_security_headers(headers)
                    payload = json.loads(body.decode("utf-8"))
                    self.assertIs(payload["ok"], False)
                    self.assertIn(f"{method} is not supported", payload["error"])
        for method in ("TRACE", "CONNECT"):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            try:
                conn.request(method, "/api/market/candles?timeframe=5m")
                resp = conn.getresponse()
                body = resp.read()
                self.assertEqual(resp.status, 405)
            finally:
                conn.close()
            self.assertIn(f"{method} is not supported", json.loads(body.decode("utf-8"))["error"])

        # Valid and invalid GETs must not write either.
        for path in (
            "/api/market/status",
            "/api/market/candles?timeframe=5m",
            "/api/market/candles?timeframe=1D&limit=10",
            "/api/market/candles?timeframe=1m",
            "/api/market/candles?timeframe=5m&from=2026-12-22T23:55:00Z&to=2026-12-23T00:00:00Z",
        ):
            self.request(path)
        self.assertEqual(self.fetch_calls[calls_before:], [])
        self.assertEqual(self.db_state(), before)

    def test_unknown_market_route_returns_404(self):
        status, headers, body = self.request("/api/market/unknown")
        self.assertEqual(status, 404)
        payload = json.loads(body.decode("utf-8"))
        self.assertIs(payload["ok"], False)
        self.assertIn("unknown API endpoint", payload["error"])


class TestChartApiStale(ServerBase, unittest.TestCase):
    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = BASE + timedelta(seconds=120)
        seed_rows(cls.root, cls.mode, [(BASE, 5200.0)])
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_stale_status_and_candles_clearly_reported(self):
        status = self.get_json("/api/market/status")
        self.assertEqual(status["data_state"], "AVAILABLE")
        self.assertEqual(status["freshness"]["state"], "STALE")
        self.assertEqual(status["freshness"]["age_seconds"], 125.0)
        self.assertEqual(status["freshness"]["limit_seconds"], 90.0)
        self.assertEqual(status["connection"]["state"], "STALE")
        self.assertTrue(any("STALE" in w for w in status["warnings"]))
        candles = self.get_json("/api/market/candles?timeframe=5m")
        self.assertEqual(candles["freshness"]["state"], "STALE")
        self.assertEqual(candles["state"], "AVAILABLE")
        self.assertEqual(candles["forming_candle"]["close"], 5200.0)


class TestChartApiEmpty(ServerBase, unittest.TestCase):
    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = BASE + timedelta(seconds=30)
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_unavailable_status_and_empty_candles(self):
        status = self.get_json("/api/market/status")
        self.assertEqual(status["data_state"], "UNAVAILABLE")
        self.assertEqual(status["connection"]["state"], "UNAVAILABLE")
        self.assertEqual(status["freshness"]["state"], "UNAVAILABLE")
        self.assertEqual(status["observations"]["accepted_unique"], 0)
        self.assertIsNone(status["latest_observation"])
        self.assertEqual(status["storage"]["stored_mode"], "LIVE")
        self.assertTrue(any("No stored market data" in w for w in status["warnings"]))

        candles = self.get_json("/api/market/candles?timeframe=1D")
        self.assertEqual(candles["state"], "UNAVAILABLE")
        self.assertEqual(candles["candles"], [])
        self.assertIsNone(candles["forming_candle"])
        self.assertEqual(candles["gaps"], [])
        self.assertEqual(candles["quality_summary"]["observed_buckets"], 0)
        self.assertTrue(any("No stored market data" in w for w in candles["warnings"]))


class TestChartApiSimulated(ServerBase, unittest.TestCase):
    mode = "simulated"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = BASE + timedelta(minutes=1)
        seed_rows(cls.root, cls.mode, [(BASE, 4100.0), (BASE + timedelta(seconds=30), 4120.0)])
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_simulated_status_and_candles_are_labelled(self):
        status = self.get_json("/api/market/status")
        self.assertEqual(status["data_mode"], "SIMULATED")
        self.assertIs(status["simulated"], True)
        self.assertEqual(status["storage"]["stored_mode"], "SIMULATED")
        self.assertEqual(status["storage"]["required_stored_mode"], "SIMULATED")
        self.assertTrue(any("SIMULATED" in w for w in status["warnings"]))
        self.assertEqual(status["observations"]["accepted_unique"], 2)

        candles = self.get_json("/api/market/candles?timeframe=5m")
        self.assertEqual(candles["data_mode"], "SIMULATED")
        self.assertIs(candles["simulated"], True)
        self.assertEqual(candles["forming_candle"]["provenance"], "SIMULATED")
        self.assertEqual(candles["forming_candle"]["open"], 4100.0)
        self.assertEqual(candles["forming_candle"]["close"], 4120.0)
        warnings = " ".join(candles["warnings"])
        self.assertIn("SIMULATED", warnings)
        self.assertIn("SAMPLE-DERIVED", warnings)


class TestChartApiModeRejected(ServerBase, unittest.TestCase):
    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = BASE + timedelta(minutes=2)
        seed_rows(cls.root, cls.mode, ROWS)
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()
        # Simulate a store whose stored mode no longer matches live mode.
        path = db.paths_for_mode(cls.root, cls.mode)["db"]
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("UPDATE meta SET value = 'SIMULATED' WHERE key = 'mode'")
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_mismatched_stored_mode_rejected_with_503(self):
        before = self.db_state()
        for path in ("/api/market/status", "/api/market/candles?timeframe=5m"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 503, body[:300])
                self.assertTrue(headers["Content-Type"].startswith("application/json"))
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assert_security_headers(headers)
                payload = json.loads(body.decode("utf-8"))
                self.assertIs(payload["ok"], False)
                self.assertEqual(payload["status"], 503)
                self.assertEqual(payload["error_code"], "MARKET_DATA_STORAGE_REJECTED")
                self.assertIn("SIMULATED", payload["error"])
                self.assertIn("LIVE", payload["error"])
        self.assertEqual(self.db_state(), before)


if __name__ == "__main__":
    unittest.main()
