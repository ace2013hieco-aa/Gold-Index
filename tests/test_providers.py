import io
import json
import math
import unittest
import urllib.error
from unittest import mock

from tests.helpers import BASE_FX, ROOT  # noqa: F401

from gsi import providers


class TestSyntheticUsdFormula(unittest.TestCase):
    def test_matches_official_ice_formula(self):
        fx = dict(BASE_FX)
        expected = (
            50.14348112
            * (1 / fx["eur_per_usd"]) ** -0.576
            * fx["jpy_per_usd"] ** 0.136
            * (1 / fx["gbp_per_usd"]) ** -0.119
            * fx["cad_per_usd"] ** 0.091
            * fx["sek_per_usd"] ** 0.042
            * fx["chf_per_usd"] ** 0.036
        )
        got = providers.synthetic_usd_index(fx)
        self.assertAlmostEqual(got, expected, places=12)
        # Sanity: a normal December 2026-like reading sits near 106, far from
        # any hard-coded DXY quote (synthetic basket, not official DXY).
        self.assertGreater(got, 90.0)
        self.assertLess(got, 125.0)

    def test_higher_foreign_currency_per_usd_means_stronger_usd_basket(self):
        weak = dict(BASE_FX)
        strong = {k: v * 1.02 for k, v in BASE_FX.items()}
        # Every currency buys 2% more USD? No: more foreign currency per USD
        # means USD strengthened against each currency -> index must rise.
        self.assertGreater(providers.synthetic_usd_index(strong), providers.synthetic_usd_index(weak))

    def test_missing_invalid_nonpositive_or_nonfinite_rates_raise(self):
        for key in BASE_FX:
            fx = dict(BASE_FX)
            del fx[key]
            with self.assertRaises(ValueError):
                providers.synthetic_usd_index(fx)
        for bad in (0, -1, float("nan"), float("inf"), None, "abc"):
            fx = dict(BASE_FX)
            fx["eur_per_usd"] = bad
            with self.assertRaises(ValueError):
                providers.synthetic_usd_index(fx)

    def test_fx_pairs_from_per_usd(self):
        pairs = providers.fx_pairs_from_per_usd({"eur_per_usd": 0.8, "gbp_per_usd": 0.5, "jpy_per_usd": 150.0, "cad_per_usd": 1.4, "chf_per_usd": 0.9, "sek_per_usd": 10.0})
        self.assertAlmostEqual(pairs["EURUSD"], 1.25)
        self.assertAlmostEqual(pairs["GBPUSD"], 2.0)
        self.assertEqual(pairs["USDJPY"], 150.0)
        self.assertEqual(pairs["USDCAD"], 1.4)
        self.assertEqual(pairs["USDCHF"], 0.9)
        self.assertEqual(pairs["USDSEK"], 10.0)

    def test_disclosure_wording(self):
        self.assertIn("Synthetic USD basket", providers.SYNTHETIC_USD_DISCLOSURE)
        self.assertIn("not official ICE DXY", providers.SYNTHETIC_USD_DISCLOSURE)

    def test_endpoint_map_has_eight_free_gold_api_urls(self):
        self.assertEqual(len(providers.ENDPOINTS), 8)
        for key, url in providers.ENDPOINTS.items():
            self.assertTrue(url.startswith("https://api.gold-api.com/price/"), key)
            self.assertEqual(providers.ENDPOINT_LABELS[key] != "", True)


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestFetchEndpoint(unittest.TestCase):
    def test_success_parses_json(self):
        body = json.dumps({"price": 3600.5, "updatedAt": "2026-12-23T18:00:00Z"}).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(body, 200)):
            res = providers.fetch_endpoint("gold_usd", "https://example.invalid/x")
        self.assertTrue(res["ok"])
        self.assertEqual(res["http_status"], 200)
        self.assertEqual(res["payload"]["price"], 3600.5)
        self.assertGreaterEqual(res["latency_ms"], 0)
        self.assertNotIn("error", res)

    def test_invalid_json_is_reported_not_raised(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b"<html>not json", 200)):
            res = providers.fetch_endpoint("gold_usd", "https://example.invalid/x")
        self.assertFalse(res["ok"])
        self.assertEqual(res["http_status"], 200)
        self.assertIn("invalid JSON", res["error"])

    def test_http_error_is_recorded_without_exception(self):
        err = urllib.error.HTTPError("https://example.invalid/x", 403, "Forbidden", {}, io.BytesIO(b""))
        self.addCleanup(err.close)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            res = providers.fetch_endpoint("gold_usd", "https://example.invalid/x")
        self.assertFalse(res["ok"])
        self.assertEqual(res["http_status"], 403)
        self.assertIn("HTTPError 403", res["error"])

    def test_network_exception_is_recorded(self):
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            res = providers.fetch_endpoint("gold_usd", "https://example.invalid/x")
        self.assertFalse(res["ok"])
        self.assertIn("TimeoutError", res["error"])

    def test_fetch_cycle_shape_and_spacing(self):
        calls = []

        def fake_fetch(key, url, timeout=12.0):
            calls.append((key, url))
            return {"ok": True, "http_status": 200, "latency_ms": 1, "payload": {"updatedAt": "2026-12-23T18:00:00Z"}}

        with mock.patch("gsi.providers.fetch_endpoint", side_effect=fake_fetch):
            cycle = providers.fetch_cycle(endpoint_spacing_seconds=0.0)
        self.assertEqual([c[0] for c in calls], list(providers.ENDPOINTS.keys()))
        self.assertEqual(list(cycle["endpoints"].keys()), list(providers.ENDPOINTS.keys()))
        self.assertIn("cycle_received_at", cycle)
        self.assertIn("cycle_completed_at", cycle)
        self.assertGreaterEqual(
            providers.synthetic_usd_index({"eur_per_usd": 1, "gbp_per_usd": 1, "jpy_per_usd": 1, "cad_per_usd": 1, "chf_per_usd": 1, "sek_per_usd": 1}),
            0,
        )


if __name__ == "__main__":
    unittest.main()
