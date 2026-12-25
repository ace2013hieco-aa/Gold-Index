import csv
import hashlib
import http.client
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import FAKE_CONTEXT_FETCHERS, ROOT, make_cycles

from gsi import context as context_mod
from gsi import db, pipeline, server as server_mod
from gsi.config import load_configs
from gsi.dashboard import display_status_for_snapshot
from gsi.simulate import create_simulated_database
from gsi.timeutil import format_utc, now_utc

UTC = timezone.utc
CID_COMP = "gsi-free-composite@0.1.0"
CID_BASE = "gsi-momentum-baseline@0.1.0"


def counting_fetchers(fetchers):
    """Wrap offline fetchers so tests can prove GETs never call them."""
    calls = []

    def wrap(name, fn):
        def wrapped(now=None):
            calls.append(name)
            return fn(now)
        return wrapped

    return calls, {k: wrap(k, v) for k, v in fetchers.items()}


class ServerBase:
    """Mixin: temp project root (copied configs + web) and a live HTTP server."""

    mode = "live"
    now0: datetime

    @classmethod
    def _prepare_root(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        shutil.copytree(ROOT / "configs", cls.root / "configs")
        shutil.copytree(ROOT / "web", cls.root / "web")
        cls.configs = load_configs(cls.root / "configs")

    @classmethod
    def _start_server(cls):
        fetchers = getattr(cls, "server_fetchers", FAKE_CONTEXT_FETCHERS)
        cls.server = server_mod.create_server(
            cls.root,
            cls.mode,
            host="127.0.0.1",
            port=0,
            context_fetchers=fetchers,
            now_fn=lambda: cls.now0,
        )
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        cls.thread.start()

    @classmethod
    def _stop_server(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        # Windows can hold the SQLite file handle for a few milliseconds after
        # the last request thread exits; retry the temp-dir cleanup briefly.
        for attempt in range(20):
            try:
                cls._tmp.cleanup()
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.25)

    def request(self, path, method="GET"):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, dict(exc.headers.items()), exc.read()
            finally:
                exc.close()

    def get_json(self, path):
        status, headers, body = self.request(path)
        self.assertEqual(status, 200, f"GET {path} -> {status}: {body[:300]!r}")
        self.assertTrue(headers.get("Content-Type", "").startswith("application/json"))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        return json.loads(body.decode("utf-8"))

    def assert_security_headers(self, headers):
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")

    def db_state(self):
        """Content digest for the four state tables and meta, read directly."""
        path = db.paths_for_mode(self.root, self.mode)["db"]
        conn = sqlite3.connect(str(path))
        try:
            state = {}
            for table in ("raw_cycles", "snapshots", "outcomes", "context_cache"):
                rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                digest = hashlib.sha256(
                    json.dumps(rows, default=str, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                state[table] = (len(rows), digest)
            meta = conn.execute("SELECT key, value FROM meta ORDER BY key").fetchall()
            state["meta"] = meta
            return state
        finally:
            conn.close()

    @staticmethod
    def seed_context_cache(root: Path, mode: str, now_dt: datetime) -> None:
        """Populate context_cache through the explicit write path (not via GET)."""
        path = db.paths_for_mode(root, mode)["db"]
        conn = db.connect(path, mode=mode)
        try:
            context_mod.get_context(
                conn, now=now_dt, fetchers=FAKE_CONTEXT_FETCHERS, refresh=True
            )
            conn.commit()
        finally:
            conn.close()


class TestSimulatedServer(ServerBase, unittest.TestCase):
    mode = "simulated"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        # Pinned to a Wednesday 08:15-11:05 ET window (single 'overlap' session)
        # and a fixed server clock so scored counts never depend on wall time.
        cls.now0 = datetime(2026, 12, 25, 18, 0, 0, tzinfo=UTC)
        end = datetime(2026, 12, 23, 16, 5, 0, tzinfo=timezone.utc)
        summary = create_simulated_database(
            cls.root, cls.configs, end=end, minutes=170, seed=7, now=cls.now0
        )
        cls.sim_cycles = summary["cycles"]
        cls.sim_summary = summary
        cls.seed_context_cache(cls.root, cls.mode, cls.now0)
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    # ---- static & headers ------------------------------------------------
    def test_static_assets_headers_and_banner(self):
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-eval", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-cache")
        html = body.decode("utf-8")
        self.assertIn("GSI Step 0A — Intraday Gold Sentiment Feasibility", html)
        self.assertIn('id="simBanner"', html)
        self.assertIn("not real market observations", html)
        status, _, body2 = self.request("/index.html")
        self.assertEqual(status, 200)
        self.assertEqual(body, body2)

        for path, ctype in (("/app.js", "application/javascript"), ("/styles.css", "text/css"), ("/favicon.svg", "image/svg+xml")):
            s, h, b = self.request(path)
            self.assertEqual(s, 200, path)
            self.assertTrue(h["Content-Type"].startswith(ctype), path)
            self.assertGreater(len(b), 100, path)
            self.assertEqual(h["Cache-Control"], "no-cache")
        self.assertNotIn("Content-Security-Policy", self.request("/app.js")[1], "CSP only needed on HTML documents")

    def test_favicon_ico_unknown_static_and_traversal(self):
        status, _, body = self.request("/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")
        status, headers, body = self.request("/does-not-exist.txt")
        self.assertEqual(status, 404)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        status, _, _ = self.request("/configs/%2e%2e%2f%2e%2e%2fruntime%2fsimulated.sqlite3")
        self.assertEqual(status, 404)
        status, _, body = self.request("/configs/")
        self.assertEqual(status, 404)

    def test_configs_route_serves_allowlisted_files_only(self):
        for name in ("gsi-free-composite@0.1.0.json", "gsi-momentum-baseline@0.1.0.json"):
            status, headers, body = self.request("/configs/" + name)
            self.assertEqual(status, 200, name)
            self.assertTrue(headers["Content-Type"].startswith("application/json"))
            self.assertEqual(body, (ROOT / "configs" / name).read_bytes())
        status, _, body = self.request("/configs/unknown.json")
        self.assertEqual(status, 404)
        status, _, body = self.request("/configs/runtime%2Flive.sqlite3")
        self.assertEqual(status, 404)

    def test_post_is_rejected_and_head_has_no_body(self):
        status, headers, body = self.request("/api/dashboard", method="POST")
        self.assertEqual(status, 405)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(headers.get("Allow"), "GET, HEAD")
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assert_security_headers(headers)
        payload = json.loads(body.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertIn("POST is not supported", payload["error"])
        self.assertIn("read-only", payload["error"])
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            with self.subTest(method=method):
                status, headers, body = self.request("/api/dashboard", method=method)
                self.assertEqual(status, 405)
                self.assertTrue(headers["Content-Type"].startswith("application/json"))
                self.assertEqual(headers.get("Allow"), "GET, HEAD")
                self.assert_security_headers(headers)
                payload = json.loads(body.decode("utf-8"))
                self.assertFalse(payload["ok"])
                self.assertIn(f"{method} is not supported", payload["error"])
        for method in ("TRACE", "CONNECT"):
            with self.subTest(method=method):
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
                try:
                    conn.request(method, "/api/health")
                    resp = conn.getresponse()
                    body = resp.read()
                    headers = dict(resp.getheaders())
                    self.assertEqual(resp.status, 405)
                finally:
                    conn.close()
                self.assertEqual(headers.get("Allow"), "GET, HEAD")
                self.assert_security_headers(headers)
                payload = json.loads(body.decode("utf-8"))
                self.assertIn(f"{method} is not supported", payload["error"])
        status, headers, body = self.request("/api/health", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["Content-Length"]), 10)
        self.assert_security_headers(headers)
        status, headers, body = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Server"), "GSI-Step0A/0.1.0")
        self.assertNotIn("Python", headers.get("Server", ""))
        self.assertIsNone(headers.get("X-Powered-By"))

    def test_unknown_api_endpoint_returns_json_404(self):
        status, headers, body = self.request("/api/nope")
        self.assertEqual(status, 404)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assert_security_headers(headers)
        payload = json.loads(body.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertIn("unknown API endpoint", payload["error"])

    def test_get_endpoints_are_read_only(self):
        first = self.get_json("/api/history?page_size=1")["rows"][0]
        before_state = self.db_state()
        calls_before = len(self.fetch_calls)
        paths = [
            "/api/health",
            "/api/dashboard",
            "/api/history?page_size=5",
            "/api/evidence",
            "/api/context",
            f"/api/snapshot?cycle_id={first['cycle_id']}&config_id={first['config_id']}",
            "/api/export?dataset=latest&format=json",
            "/api/export?dataset=history&format=csv",
            "/api/export?dataset=evidence&format=json",
            "/api/export?dataset=context&format=json",
            "/api/sources",
            "/api/config",
            "/api/meta",
        ]
        for path in paths:
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 200, body[:200])
                self.assert_security_headers(headers)
        self.assertEqual(self.fetch_calls[calls_before:], [])
        self.assertEqual(self.db_state(), before_state)

    # ---- meta routes -----------------------------------------------------
    def test_health(self):
        h = self.get_json("/api/health")
        self.assertTrue(h["ok"])
        self.assertEqual(h["mode"], "SIMULATED")
        self.assertTrue(h["simulated"])
        self.assertEqual(h["app"], "GSI Step 0A")
        self.assertEqual(h["version"], "0.1.0")
        self.assertEqual(h["database"]["mode"], "SIMULATED")
        self.assertEqual(h["database"]["cycles"], 340)
        self.assertEqual(h["database"]["snapshots"], 680)
        self.assertEqual(h["database"]["evaluated_snapshots"], 380)
        self.assertEqual({c["config_id"] for c in h["configs"]}, {CID_COMP, CID_BASE})
        for c in h["configs"]:
            self.assertEqual(len(c["config_sha256"]), 64)

    def test_meta_config_sources(self):
        meta = self.get_json("/api/meta")
        self.assertEqual(meta["mode"], "SIMULATED")
        self.assertTrue(meta["simulated"])
        self.assertEqual(set(meta["status_labels"]), {"LIVE", "DELAYED", "HISTORICAL", "STALE", "UNAVAILABLE", "SIMULATED"})

        cfg = self.get_json("/api/config")
        self.assertEqual(cfg["mode"], "SIMULATED")
        self.assertEqual([m["config_id"] for m in cfg["models"]], [CID_COMP, CID_BASE])
        for m in cfg["models"]:
            self.assertFalse(any(k.startswith("_") for k in m), "private keys must not leak")
            self.assertEqual(len(m["config_sha256"]), 64)
            self.assertEqual(m["source_file"], f"{m['config_id']}.json")
        self.assertIn("not official ICE DXY", cfg["synthetic_usd_disclosure"])
        self.assertEqual(cfg["methodology_document"], "specifications/GSI-browser-prototype-methodology.md")

        sources = self.get_json("/api/sources")
        self.assertEqual(sources["mode"], "SIMULATED")
        self.assertEqual(len(sources["sources"]), 10)
        ids = {s["id"] for s in sources["sources"]}
        self.assertIn("gold-api", ids)
        self.assertIn("bls-calendar", ids)
        self.assertEqual([e["id"] for e in sources["excluded_factors"]], ["order_flow", "treasury_yields_live", "safe_haven"])
        self.assertTrue(any("not a probability" in x for x in sources["limitations"]))
        self.assertTrue(any("not the official ICE DXY" in x for x in sources["limitations"]))

    # ---- dashboard -------------------------------------------------------
    def test_dashboard_payload_simulated_contract(self):
        d = self.get_json("/api/dashboard")
        self.assertEqual(d["schema_version"], "gsi.dashboard/0.1")
        self.assertEqual(d["mode"], "SIMULATED")
        self.assertTrue(d["simulated"])
        self.assertEqual(d["data_provenance"], "SIMULATED")
        self.assertEqual(d["headline_model_id"], "gsi-free-composite")
        self.assertEqual(d["headline_status"]["display_status"], "SIMULATED")
        self.assertEqual([m["config_id"] for m in d["models"]], [CID_COMP, CID_BASE])
        for m in d["models"]:
            self.assertEqual(m["observation_count"], 340)
            self.assertEqual(m["scored_count"], 190)
            self.assertEqual(m["suppressed_count"], 150)
            self.assertEqual(m["latest_status"]["display_status"], "SIMULATED")
            self.assertEqual(m["latest"]["display"]["display_status"], "SIMULATED")
            self.assertTrue(m["latest"]["evaluated"])
            self.assertIsNotNone(m["latest"]["raw_gsi"])
            self.assertIsNotNone(m["latest"]["smoothed_gsi"])
            self.assertTrue(0.0 <= m["latest"]["raw_gsi"] <= 100.0)
            self.assertFalse(any(k.startswith("_") for k in m["latest"]))
            self.assertEqual(m["latest"]["cycle_id"], 340)
            self.assertEqual(len(m["latest"]["factors"]), 3 if m["config_id"] == CID_COMP else 1)
        # Series: 340 points, suppressed points are null breaks, not carried values.
        self.assertEqual(len(d["series"]["gold"]), 340)
        for cid in (CID_COMP, CID_BASE):
            pts = d["series"]["models"][cid]
            self.assertEqual(len(pts), 340)
            self.assertEqual(sum(1 for p in pts if p["evaluated"]), 190)
            self.assertTrue(all(p["raw"] is None and p["smoothed"] is None for p in pts if p["suppressed"]))
            self.assertTrue(all(p["raw"] is not None and p["smoothed"] is not None for p in pts if p["evaluated"]))
            self.assertTrue(all(isinstance(p["reason_codes"], list) for p in pts))
            self.assertTrue(all(p["reason_codes"] for p in pts if p["suppressed"]))
            self.assertTrue(all(p["reason_codes"] == [] for p in pts if p["evaluated"]))
        market = d["market"]
        self.assertIsNotNone(market["gold"])
        self.assertIsNotNone(market["silver"])
        self.assertIsNotNone(market["synthetic_usd_index"])
        self.assertIn("not official ICE DXY", market["synthetic_usd_disclosure"])
        self.assertEqual(market["all_known_endpoints_ok"], True)
        self.assertEqual(len(market["endpoints"]), 8)
        self.assertEqual(market["gold"]["value"], d["series"]["gold"][-1]["v"])
        self.assertEqual(d["cycles"]["count"], 340)
        self.assertEqual(d["cycles"]["endpoint_count"], 8)
        self.assertTrue(d["quality_overview"]["all_known_endpoints_ok"])
        self.assertEqual(len(d["quality_overview"]["required_endpoints"]), 8)
        # Context: fetched from offline fakes and strictly excluded from score.
        ctx = d["context"]
        self.assertTrue(ctx["excluded_from_score"])
        self.assertEqual(ctx["treasury"]["status"], "OK")
        self.assertEqual(ctx["frankfurter"]["status"], "OK")
        self.assertEqual(ctx["events"]["status"], "OK")
        self.assertIn("comparison", ctx)
        self.assertIsNotNone(ctx["comparison"]["live_synthetic_usd_index"])
        self.assertIsNotNone(ctx["comparison"]["daily_reference_synthetic_usd_index"])
        self.assertAlmostEqual(
            ctx["comparison"]["difference_points"],
            ctx["comparison"]["live_synthetic_usd_index"] - ctx["comparison"]["daily_reference_synthetic_usd_index"],
            places=9,
        )
        self.assertEqual([e["id"] for e in d["excluded_factors"]], ["order_flow", "treasury_yields_live", "safe_haven"])
        self.assertEqual(len(d["sources"]), 10)
        self.assertTrue(any(a["level"] == "simulated" and "SIMULATED DATA" in a["title"] for a in d["alerts"]))
        self.assertTrue(any("not GSI v1.0" in x for x in d["limitations"]))
        self.assertIn("research_only", d["disclaimers"])
        self.assertEqual(d["evidence_policy"]["horizons_minutes"], [15, 30, 60])
        self.assertEqual(d["evidence_policy"]["score_used"], "smoothed_gsi")

    # ---- history & snapshot ---------------------------------------------
    def test_history_default_pagination_and_rows(self):
        h = self.get_json("/api/history")
        self.assertEqual(h["schema_version"], "gsi.history/0.1")
        self.assertEqual(h["mode"], "SIMULATED")
        self.assertTrue(h["simulated"])
        self.assertEqual(h["total"], 680)
        self.assertEqual(h["page"], 1)
        self.assertEqual(h["page_size"], 25)
        self.assertEqual(h["total_pages"], 28)
        self.assertEqual(h["counts"], {"all": 680, "scored": 380, "suppressed": 300})
        self.assertEqual(h["filters"], {"model": "all", "status": "all", "session": "all"})
        self.assertEqual(len(h["rows"]), 25)
        self.assertEqual(h["horizons"], [15, 30, 60])
        stamps = [r["as_of"] for r in h["rows"]]
        self.assertEqual(stamps, sorted(stamps, reverse=True))
        first = h["rows"][0]
        for key in ("cycle_id", "as_of", "config_id", "model_id", "model_version", "display_name", "config_sha256",
                    "provenance", "data_mode", "evaluation_status", "raw_gsi", "smoothed_gsi", "session",
                    "session_label", "low_liquidity", "gold_price", "quality_gate_ok", "suppression_reasons",
                    "suppression_summary", "outcomes"):
            self.assertIn(key, first)
        self.assertIn("simulated", first["provenance"].lower())
        self.assertEqual(first["provenance"], "SIMULATED")
        self.assertEqual(first["data_mode"], "SIMULATED")
        self.assertEqual(first["evaluation_status"], "SCORED")
        self.assertEqual(set(first["outcomes"]), {"15", "30", "60"})
        # The synthetic series ends with the final cycle, so the newest forward
        # targets have no future ticks: they must be UNRESOLVED, never filled.
        self.assertEqual(first["outcomes"]["15"]["resolution_status"], "UNRESOLVED")
        self.assertEqual(first["outcomes"]["60"]["resolution_status"], "UNRESOLVED")
        self.assertIsNone(first["outcomes"]["15"]["forward_return"])
        self.assertEqual(first["gold_price"], self.get_json("/api/dashboard")["series"]["gold"][-1]["v"])

        h2 = self.get_json("/api/history?page=2&page_size=10")
        self.assertEqual((h2["page"], h2["page_size"], len(h2["rows"]), h2["total_pages"]), (2, 10, 10, 68))
        self.assertEqual(h2["rows"][0]["as_of"], h["rows"][10]["as_of"])
        # Page beyond range clamps to last page; page_size clamps at 200.
        h3 = self.get_json("/api/history?page=999&page_size=500")
        self.assertEqual((h3["page"], h3["page_size"], h3["total_pages"], len(h3["rows"])), (4, 200, 4, 80))
        h4 = self.get_json("/api/history?page=0&page_size=-5")
        self.assertEqual((h4["page"], h4["page_size"]), (1, 1))

    def test_history_filters(self):
        h = self.get_json("/api/history?model=gsi-free-composite@0.1.0&status=scored&page_size=200")
        self.assertEqual(h["total"], 190)
        # Counts are computed over the model filter, before the status filter.
        self.assertEqual(h["counts"], {"all": 340, "scored": 190, "suppressed": 150})
        self.assertEqual(h["filters"], {"model": CID_COMP, "status": "scored", "session": "all"})
        self.assertTrue(all(r["config_id"] == CID_COMP and r["evaluation_status"] == "SCORED" for r in h["rows"]))
        self.assertEqual(h["total_pages"], 1)
        h = self.get_json("/api/history?model=gsi-free-composite@0.1.0&status=suppressed&page_size=200")
        self.assertEqual(h["total"], 150)
        self.assertTrue(all(r["evaluation_status"] == "SUPPRESSED" for r in h["rows"]))
        self.assertTrue(all(r["raw_gsi"] is None and r["smoothed_gsi"] is None for r in h["rows"]))
        self.assertTrue(all(r["outcomes"]["15"] is None for r in h["rows"]))
        self.assertTrue(all(r["suppression_summary"] for r in h["rows"]))
        self.assertTrue(any("anchor_unavailable" in r["suppression_summary"] for r in h["rows"]))
        h = self.get_json("/api/history?model=gsi-momentum-baseline@0.1.0&page_size=5")
        self.assertEqual(h["total"], 340)
        self.assertTrue(all(r["config_id"] == CID_BASE for r in h["rows"]))
        # Session filter uses a session actually present in the data.
        sess = h["rows"][0]["session"]
        hs = self.get_json(f"/api/history?session={sess}&page_size=5")
        self.assertEqual(hs["filters"]["session"], sess)
        self.assertGreater(hs["total"], 0)
        self.assertTrue(all(r["session"] == sess for r in hs["rows"]))
        self.assertEqual(self.get_json("/api/history?session=does_not_exist")["total"], 0)

    def test_history_bad_parameters_return_400(self):
        for query, needle in (
            ("model=nope", "unknown model filter"),
            ("status=maybe", "unknown status filter"),
            ("page=abc", "page and page_size must be integers"),
            ("page_size=xyz", "page and page_size must be integers"),
        ):
            with self.subTest(query=query):
                status, headers, body = self.request("/api/history?" + query)
                self.assertEqual(status, 400)
                payload = json.loads(body.decode("utf-8"))
                self.assertFalse(payload["ok"])
                self.assertIn(needle, payload["error"])

    def test_snapshot_detail_scored_and_suppressed(self):
        h = self.get_json("/api/history?model=gsi-free-composite@0.1.0&status=scored&page_size=1")
        scored = h["rows"][0]
        snap = self.get_json(f"/api/snapshot?cycle_id={scored['cycle_id']}&config_id={CID_COMP}")
        self.assertEqual(snap["cycle_id"], scored["cycle_id"])
        self.assertEqual(snap["config_id"], CID_COMP)
        self.assertEqual(snap["as_of"], scored["as_of"])
        self.assertEqual(snap["display"]["display_status"], "SIMULATED")
        self.assertIn("outcomes", snap)
        for h in ("15", "30", "60"):
            self.assertEqual(snap["outcomes"][h]["resolution_status"], scored["outcomes"][h]["resolution_status"])
            self.assertEqual(snap["outcomes"][h]["forward_return"], scored["outcomes"][h]["forward_return"])
            self.assertEqual(snap["outcomes"][h]["entry_price"], scored["outcomes"][h]["entry_price"])
            self.assertEqual(snap["outcomes"][h]["target_ts"], scored["outcomes"][h]["target_ts"])
            self.assertEqual(snap["outcomes"][h]["resolution_reason"], scored["outcomes"][h]["resolution_reason"])
        self.assertEqual(len(snap["outcomes_list"]), 3)
        self.assertEqual([o["horizon_minutes"] for o in snap["outcomes_list"]], [15, 30, 60])
        for key in ("factors", "quality", "normalization_policy", "smoothing", "session", "suppression_reasons",
                    "model_status", "provisional"):
            self.assertIn(key, snap, key)
        self.assertTrue(snap["evaluated"])
        self.assertFalse(snap["suppressed"])
        self.assertEqual(snap["suppression_reasons"], [])
        self.assertEqual(snap["quality"]["limits"]["max_source_age_seconds"], 90.0)
        self.assertEqual(snap["normalization_policy"]["baseline_samples"], 30)
        self.assertEqual(len(snap["factors"]), 3)
        for f in snap["factors"]:
            self.assertEqual(f["status"], "OK")
            self.assertEqual(len(f["subfeatures"]), 3)
            for s in f["subfeatures"]:
                self.assertEqual(s["status"], "OK")
                self.assertEqual(s["baseline_n"], 30)
                self.assertIn("anchors", s)
                self.assertEqual(len(s["anchors"]), 2)
        # Suppressed first cycle.
        h_sup = self.get_json(f"/api/history?model={CID_COMP}&status=suppressed&page_size=200")
        sup_cycle = h_sup["rows"][-1]
        snap_sup = self.get_json(f"/api/snapshot?cycle_id={sup_cycle['cycle_id']}&config_id={CID_COMP}")
        self.assertFalse(snap_sup["evaluated"])
        self.assertTrue(snap_sup["suppressed"])
        self.assertIsNone(snap_sup["raw_gsi"])
        self.assertIsNone(snap_sup["smoothed_gsi"])
        self.assertEqual(snap_sup["smoothing"]["reason"], "score_suppressed")
        self.assertEqual(snap_sup["smoothing"]["applied"], False)
        self.assertTrue(snap_sup["suppression_reasons"])
        self.assertEqual(snap_sup["outcomes"], {})
        self.assertEqual(snap_sup["outcomes_list"], [])
        self.assertEqual(snap_sup["display"]["display_status"], "SIMULATED")
        # Unknown / invalid snapshot requests.
        status, _, body = self.request("/api/snapshot?cycle_id=999999&config_id=" + CID_COMP)
        self.assertEqual(status, 404)
        self.assertIn("snapshot not found", json.loads(body)["error"])
        status, _, _ = self.request(f"/api/snapshot?cycle_id={scored['cycle_id']}&config_id=unknown@0.1.0")
        self.assertEqual(status, 404)
        status, _, body = self.request("/api/snapshot?cycle_id=abc&config_id=" + CID_COMP)
        self.assertEqual(status, 400)
        status, _, body = self.request("/api/snapshot?config_id=" + CID_COMP)
        self.assertEqual(status, 400)

    # ---- evidence, exports, context -------------------------------------
    def test_evidence_endpoint(self):
        ev = self.get_json("/api/evidence")
        self.assertEqual(ev["schema_version"], "gsi.evidence/0.1")
        self.assertEqual(ev["mode"], "SIMULATED")
        self.assertTrue(ev["simulated"])
        self.assertTrue(ev["exploratory_only"])
        self.assertTrue(any("SIMULATED DATA" in w for w in ev["warnings"]))
        self.assertEqual(set(ev["models"]), {CID_COMP, CID_BASE})
        self.assertEqual(ev["policy"]["horizons_minutes"], [15, 30, 60])
        self.assertEqual(ev["policy"]["score_used"], "smoothed_gsi")
        self.assertEqual(ev["policy"]["forward_return"], "simple")
        self.assertEqual(ev["policy"]["resolution_tolerance_seconds"], 90.0)
        for cid, model in ev["models"].items():
            for h in ("15", "30", "60"):
                s = model["horizons"][h]
                self.assertEqual(s["scored_n"], 190, f"{cid} {h}")
                self.assertGreater(s["resolved_n"], 0)
                self.assertGreater(s["unresolved_n"], 0)
                self.assertEqual(s["resolved_n"] + s["pending_n"] + s["unresolved_n"], s["scored_n"])
                self.assertEqual(s["directional_n"], s["directional_hits"] + s["directional_misses"])
                self.assertEqual(len(s["buckets"]), 4)
                self.assertEqual(sum(b["n"] for b in s["buckets"]), s["resolved_n"])
                self.assertEqual([b["label"] for b in s["buckets"]], ["<45", "45–<50", "50–<55", "≥55"])
                if s["spearman"] is not None:
                    self.assertTrue(-1.0 <= s["spearman"] <= 1.0)
                    self.assertEqual(s["spearman_n"], s["resolved_n"])
                    self.assertIsNone(s["spearman_reason"])
        self.assertTrue(ev["ablation"]["offline_research_only"])
        self.assertFalse(ev["ablation"]["live_weights_renormalized"])
        self.assertEqual(list(ev["ablation"]["models"]), [CID_COMP])
        for omitted, weight in (("gold_momentum", 0.4), ("synthetic_usd", 0.75), ("silver_confirmation", 0.85)):
            for h in ("15", "30", "60"):
                ab = ev["ablation"]["models"][CID_COMP][omitted][h]
                self.assertEqual(ab["omitted_factor"], omitted)
                self.assertAlmostEqual(ab["remaining_weight_sum"], weight, places=8)
                self.assertLessEqual(ab["resolved_n"], 190)
                self.assertEqual(sum(b["n"] for b in ab["buckets"]), ab["resolved_n"])

    def test_export_endpoint_all_datasets(self):
        status, headers, body = self.request("/api/export?dataset=history&format=csv")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/csv"))
        self.assertIn('attachment; filename="gsi-history-simulated-', headers["Content-Disposition"])
        self.assertTrue(headers["Content-Disposition"].endswith('.csv"'))
        rows = list(csv.reader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual(len(rows[0]), 37)
        self.assertEqual(len(rows), 1 + 680)
        idx = {name: i for i, name in enumerate(rows[0])}
        self.assertEqual(rows[1][idx["as_of_utc"]], self.get_json("/api/history?page_size=1")["rows"][0]["as_of"])
        self.assertEqual(rows[1][idx["provenance"]], "SIMULATED")
        self.assertEqual(rows[1][idx["data_mode"]], "SIMULATED")

        status, headers, body = self.request("/api/export?dataset=history&format=csv&model=" + CID_BASE + "&status=suppressed")
        self.assertEqual(status, 200)
        rows_f = list(csv.reader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual(len(rows_f), 1 + 150)
        self.assertTrue(all(r[idx["evaluation_status"]] == "SUPPRESSED" for r in rows_f[1:]))
        self.assertIn("gsi-history-simulated-", headers["Content-Disposition"])

        status, headers, body = self.request("/api/export?dataset=history&format=json")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertIn('filename="gsi-history-simulated-', headers["Content-Disposition"])
        payload = json.loads(body)
        self.assertEqual(payload["schema_version"], "gsi.history-export/0.1")
        self.assertEqual(payload["mode"], "SIMULATED")
        self.assertTrue(payload["simulated"])
        self.assertIn("SIMULATED DATA", payload["warning"])
        self.assertEqual(payload["row_count"], 680)
        self.assertEqual(len(payload["rows"]), 680)
        self.assertEqual(payload["filters"], {"model": "all", "status": "all", "session": "all"})

        latest = self.get_json("/api/export?dataset=latest&format=json")
        self.assertTrue(latest["simulated"])
        self.assertEqual(latest["headline_status"]["display_status"], "SIMULATED")
        ev = self.get_json("/api/export?dataset=evidence&format=json")
        self.assertTrue(ev["simulated"])
        self.assertTrue(ev["exploratory_only"])
        ctx = self.get_json("/api/export?dataset=context&format=json")
        self.assertTrue(ctx["simulated"])
        self.assertEqual(ctx["mode"], "SIMULATED")
        self.assertTrue(ctx["context"]["excluded_from_score"])
        self.assertEqual(ctx["context"]["treasury"]["status"], "OK")

        for query, needle in (
            ("dataset=history&format=xml", "format must be csv or json"),
            ("dataset=bogus&format=json", "dataset must be history, latest, evidence or context"),
            ("dataset=latest&format=csv", "CSV export is available for dataset=history only"),
            ("dataset=evidence&format=csv", "CSV export is available for dataset=history only"),
            ("dataset=history&model=nope", "unknown model filter"),
        ):
            with self.subTest(query=query):
                status, _, body = self.request("/api/export?" + query)
                self.assertEqual(status, 400)
                self.assertIn(needle, json.loads(body)["error"])

    def test_context_endpoint_and_cache(self):
        ctx = self.get_json("/api/context")
        self.assertTrue(ctx["excluded_from_score"])
        self.assertEqual(ctx["treasury"]["status"], "OK")
        self.assertEqual(ctx["treasury"]["cache_age_seconds"], 0.0)
        self.assertEqual(ctx["frankfurter"]["provenance_label"], "DELAYED")
        self.assertEqual(ctx["events"]["fomc"]["provenance_label"], "SCHEDULED")
        self.assertEqual([e["relation"] for e in ctx["events"]["fomc"]["events"]], ["RECENT", "UPCOMING"])
        unavail = {u["id"]: u for u in ctx["events"]["unavailable"]}
        self.assertIn("cpi_nfp_calendar", unavail)
        # GET refresh is rejected with 400, never fetches or writes cache.
        before_state = self.db_state()
        calls_before = len(self.fetch_calls)
        status, headers, body = self.request("/api/context?refresh=1")
        self.assertEqual(status, 400)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assert_security_headers(headers)
        payload = json.loads(body.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertIn("read-only", payload["error"])
        self.assertIn("refresh=1 is not supported", payload["error"])
        self.assertEqual(self.fetch_calls[calls_before:], [])
        self.assertEqual(self.db_state(), before_state)
        for bad in ("true", "yes", "on"):
            status, _, _ = self.request(f"/api/context?refresh={bad}")
            self.assertEqual(status, 400, bad)
        # Ordinary cached reads still work and remain untouched.
        ctx2 = self.get_json("/api/context")
        self.assertEqual(ctx2["treasury"]["status"], "OK")
        self.assertEqual(ctx2["treasury"]["cache_age_seconds"], 0.0)
        self.assertEqual(self.fetch_calls[calls_before:], [])
        self.assertEqual(self.db_state(), before_state)


class TestLiveServer(ServerBase, unittest.TestCase):
    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.now0 = datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC)
        # 165 cycles ending 10 seconds before now0: 30 samples beyond the 60m
        # window for 30 prior ticks -> 15 scored snapshots per model, all recent.
        start = cls.now0 - timedelta(seconds=30 * 165) + timedelta(seconds=20)
        cycles = make_cycles(165, start=start, vary=True)
        cls.last_gold = float(cycles[-1]["endpoints"]["gold_usd"]["payload"]["price"])
        cls.cycles = cycles
        conn = db.connect(cls.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
        try:
            for cyc in cycles:
                db.insert_raw_cycle(conn, cyc, source="unit-test")
            conn.commit()
            cls.rebuild = pipeline.rebuild_state(conn, cls.configs, now=cls.now0)
            context_mod.get_context(
                conn, now=cls.now0, fetchers=FAKE_CONTEXT_FETCHERS, refresh=True
            )
            conn.commit()
        finally:
            conn.close()
        # Also create a simulated store beside it to prove live never falls back.
        cls.sim_summary = create_simulated_database(
            cls.root,
            cls.configs,
            end=cls.now0 - timedelta(hours=4),
            minutes=160,
            seed=99,
            now=cls.now0,
        )
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_health_is_live_and_not_simulated(self):
        h = self.get_json("/api/health")
        self.assertEqual(h["mode"], "LIVE")
        self.assertFalse(h["simulated"])
        self.assertEqual(h["database"]["mode"], "LIVE")
        self.assertEqual(h["database"]["cycles"], 165)
        self.assertEqual(h["database"]["snapshots"], 330)
        self.assertEqual(h["database"]["evaluated_snapshots"], 30)
        self.assertEqual(self.sim_summary["cycles"], 320)

    def test_dashboard_live_status_explanation_and_no_fallback(self):
        d = self.get_json("/api/dashboard")
        self.assertEqual(d["mode"], "LIVE")
        self.assertFalse(d["simulated"])
        self.assertEqual(d["data_provenance"], "LIVE")
        self.assertEqual(d["headline_status"]["display_status"], "LIVE")
        self.assertIn("all required inputs passed quality checks", d["headline_status"]["explanation"])
        self.assertNotIn("simulated", d["headline_status"]["explanation"].lower())
        self.assertFalse(any(a["level"] == "simulated" for a in d["alerts"]), "live mode must never present simulated alerts")
        self.assertEqual(d["cycles"]["count"], 165)
        self.assertEqual(len(d["series"]["gold"]), 165)
        self.assertEqual(d["series"]["gold"][-1]["v"], self.last_gold)
        self.assertEqual(d["market"]["gold"]["value"], self.last_gold)
        for m in d["models"]:
            self.assertEqual(m["observation_count"], 165)
            self.assertEqual(m["scored_count"], 15)
            self.assertEqual(m["suppressed_count"], 150)
            self.assertEqual(m["latest_status"]["display_status"], "LIVE")
            self.assertEqual(m["latest"]["display"]["display_status"], "LIVE")
            self.assertTrue(m["latest"]["evaluated"])
            self.assertIsNotNone(m["latest"]["smoothed_gsi"])
            self.assertGreaterEqual(m["latest"]["raw_gsi"], 0.0)
            self.assertLessEqual(m["latest"]["raw_gsi"], 100.0)
        self.assertEqual(len(d["series"]["models"][CID_COMP]), 165)
        self.assertEqual(sum(1 for p in d["series"]["models"][CID_COMP] if p["evaluated"]), 15)
        self.assertTrue(all(p["raw"] is None for p in d["series"]["models"][CID_COMP] if p["suppressed"]))
        # Headline is LIVE, so neither a simulated alert nor a warming alert exists.
        self.assertFalse(any(a["level"] == "simulated" for a in d["alerts"]))
        self.assertFalse(any("warming up" in a["title"] for a in d["alerts"]))
        ctx = d["context"]
        self.assertTrue(ctx["excluded_from_score"])
        self.assertEqual(ctx["treasury"]["status"], "OK")
        # The composite latest factors: all three OK with 30-sample baselines.
        comp = next(m for m in d["models"] if m["config_id"] == CID_COMP)
        for f in comp["latest"]["factors"]:
            self.assertEqual(f["status"], "OK")
            for s in f["subfeatures"]:
                self.assertEqual(s["status"], "OK")
                self.assertEqual(s["baseline_n"], 30)

    def test_history_and_export_live_provenance(self):
        h = self.get_json("/api/history?model=" + CID_COMP + "&status=scored&page_size=200")
        self.assertEqual(h["mode"], "LIVE")
        self.assertFalse(h["simulated"])
        self.assertEqual(h["total"], 15)
        self.assertEqual(h["counts"], {"all": 165, "scored": 15, "suppressed": 150})
        for r in h["rows"]:
            self.assertEqual(r["provenance"], "HISTORICAL")
            self.assertEqual(r["data_mode"], "LIVE")
            self.assertEqual(r["evaluation_status"], "SCORED")
            for key in ("15", "30", "60"):
                oc = r["outcomes"][key]
                self.assertEqual(oc["resolution_status"], "PENDING")
                self.assertEqual(oc["resolution_reason"], "target_not_reached")
                self.assertIsNone(oc["forward_return"])
        sup = self.get_json("/api/history?model=" + CID_COMP + "&status=suppressed&page_size=200")
        self.assertEqual(sup["total"], 150)
        self.assertTrue(all(r["raw_gsi"] is None for r in sup["rows"]))
        self.assertTrue(all(r["outcomes"]["15"] is None for r in sup["rows"]))
        self.assertTrue(all(r["provenance"] == "HISTORICAL" for r in sup["rows"]))

        status, headers, body = self.request("/api/export?dataset=history&format=csv")
        self.assertEqual(status, 200)
        self.assertIn('filename="gsi-history-live-', headers["Content-Disposition"])
        rows = list(csv.reader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual(len(rows), 1 + 330)
        idx = {name: i for i, name in enumerate(rows[0])}
        self.assertTrue(all(r[idx["data_mode"]] == "LIVE" for r in rows[1:]))
        self.assertTrue(all(r[idx["provenance"]] == "HISTORICAL" for r in rows[1:]))
        status, _, body = self.request("/api/export?dataset=evidence&format=json")
        ev = json.loads(body)
        self.assertEqual(ev["mode"], "LIVE")
        self.assertFalse(ev["simulated"])
        self.assertFalse(any("SIMULATED DATA" in w for w in ev["warnings"]))

    def test_evidence_live_pending_outcomes(self):
        ev = self.get_json("/api/evidence")
        self.assertEqual(ev["mode"], "LIVE")
        self.assertFalse(ev["simulated"])
        self.assertFalse(any("SIMULATED DATA" in w for w in ev["warnings"]))
        self.assertEqual(set(ev["models"]), {CID_COMP, CID_BASE})
        for cid, model in ev["models"].items():
            for h in ("15", "30", "60"):
                s = model["horizons"][h]
                self.assertEqual(s["scored_n"], 15)
                self.assertEqual(s["pending_n"], 15)
                self.assertEqual(s["resolved_n"], 0)
                self.assertEqual(s["unresolved_n"], 0)
                self.assertIsNone(s["directional_agreement"])
                self.assertIsNone(s["spearman"])
                self.assertEqual(s["spearman_reason"], "fewer_than_3_resolved_observations")
                self.assertEqual(s["spearman_n"], 0)
                self.assertTrue(all(b["n"] == 0 and b["mean_forward_return"] is None for b in s["buckets"]))
        for omitted in ("gold_momentum", "synthetic_usd", "silver_confirmation"):
            for h in ("15", "30", "60"):
                ab = ev["ablation"]["models"][CID_COMP][omitted][h]
                self.assertEqual(ab["resolved_n"], 0)
                self.assertEqual(ab["directional_n"], 0)
                self.assertIsNone(ab["directional_agreement"])
                self.assertIsNone(ab["spearman"])

    def test_snapshot_live_detail(self):
        h = self.get_json("/api/history?model=" + CID_COMP + "&status=scored&page_size=1")
        row = h["rows"][0]
        snap = self.get_json(f"/api/snapshot?cycle_id={row['cycle_id']}&config_id={CID_COMP}")
        self.assertEqual(snap["display"]["display_status"], "LIVE")
        self.assertEqual(snap["display"]["data_provenance"], "LIVE")
        self.assertEqual(snap["smoothed_gsi"], row["smoothed_gsi"])
        self.assertEqual(len(snap["outcomes_list"]), 3)
        self.assertTrue(all(o["resolution_status"] == "PENDING" for o in snap["outcomes_list"]))
        self.assertEqual(snap["outcomes"]["60"]["entry_price"], row["outcomes"]["60"]["entry_price"])
        self.assertAlmostEqual(snap["outcomes"]["60"]["entry_price"], self.last_gold, places=6)


class TestReadOnlyGetServer(ServerBase, unittest.TestCase):
    """GET endpoints must never fetch context, write cache, or resolve outcomes."""

    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        build_now = datetime(2026, 12, 23, 15, 19, 40, tzinfo=UTC)
        start = build_now - timedelta(seconds=30 * 165) + timedelta(seconds=10)
        cycles = make_cycles(165, start=start, vary=True)
        conn = db.connect(cls.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
        try:
            for cyc in cycles:
                db.insert_raw_cycle(conn, cyc, source="unit-test")
            conn.commit()
            pipeline.rebuild_state(conn, cls.configs, now=build_now)
        finally:
            conn.close()
        # Advance the server clock well past every outcome target: a
        # side-effecting GET resolver would rewrite stored PENDING outcomes.
        cls.build_now = build_now
        cls.now0 = build_now + timedelta(hours=2)
        cls.fetch_calls, cls.server_fetchers = counting_fetchers(FAKE_CONTEXT_FETCHERS)
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_get_paths_never_fetch_write_cache_or_resolve_outcomes(self):
        before = self.db_state()
        outcomes_before = before["outcomes"][0]
        cache_before = before["context_cache"][0]
        calls_before = len(self.fetch_calls)

        ctx = self.get_json("/api/context")
        self.assertEqual(ctx["treasury"]["status"], "UNAVAILABLE")
        self.assertIsNone(ctx["treasury"]["data"])
        self.assertIn("read-only", ctx["treasury"]["error"])
        self.assertEqual(ctx["frankfurter"]["status"], "UNAVAILABLE")
        self.assertEqual(ctx["events"]["status"], "UNAVAILABLE")

        dash = self.get_json("/api/dashboard")
        self.assertEqual(dash["mode"], "LIVE")
        self.assertEqual(dash["context"]["treasury"]["status"], "UNAVAILABLE")
        self.assertEqual(dash["context"]["events"]["status"], "UNAVAILABLE")

        for path in (
            "/api/health",
            "/api/history?page_size=200",
            "/api/evidence",
            "/api/export?dataset=latest&format=json",
            "/api/export?dataset=history&format=csv",
            "/api/export?dataset=history&format=json",
            "/api/export?dataset=evidence&format=json",
            "/api/export?dataset=context&format=json",
            "/api/sources",
            "/api/config",
            "/api/meta",
        ):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 200, body[:200])
                self.assert_security_headers(headers)

        # Stored outcomes stay exactly as written by rebuild (all PENDING;
        # resolving at the later server clock would have changed them).
        h = self.get_json(f"/api/history?model={CID_COMP}&status=scored&page_size=200")
        self.assertEqual(h["total"], 15)
        for row in h["rows"]:
            for hkey in ("15", "30", "60"):
                oc = row["outcomes"][hkey]
                self.assertEqual(oc["resolution_status"], "PENDING")
                self.assertEqual(oc["resolution_reason"], "target_not_reached")
        ev = self.get_json("/api/evidence")
        for cid, model in ev["models"].items():
            for hkey in ("15", "30", "60"):
                s = model["horizons"][hkey]
                self.assertEqual(s["scored_n"], 15, f"{cid} {hkey}")
                self.assertEqual(s["pending_n"], 15, f"{cid} {hkey}")
                self.assertEqual(s["resolved_n"], 0, f"{cid} {hkey}")
                self.assertEqual(s["unresolved_n"], 0, f"{cid} {hkey}")
        self.assertEqual(len(self.fetch_calls), calls_before)
        self.assertEqual(self.db_state(), before)
        self.assertEqual(self.db_state()["outcomes"][0], outcomes_before)
        self.assertEqual(self.db_state()["context_cache"][0], cache_before)

        # Refresh via GET is refused and remains side-effect free.
        status, headers, body = self.request("/api/context?refresh=1")
        self.assertEqual(status, 400)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assert_security_headers(headers)
        payload = json.loads(body.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertIn("read-only", payload["error"])
        self.assertEqual(len(self.fetch_calls), calls_before)
        self.assertEqual(self.db_state(), before)


class TestFutureDataServer(ServerBase, unittest.TestCase):
    """Future-dated cycles/snapshots are hidden or rejected by read routes."""

    mode = "live"

    @classmethod
    def setUpClass(cls):
        cls._prepare_root()
        cls.t0 = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)
        cycles = make_cycles(160, start=cls.t0, vary=True)
        base_end = cls.t0 + timedelta(seconds=30 * 159)
        conn = db.connect(cls.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
        try:
            for cyc in cycles:
                db.insert_raw_cycle(conn, cyc, source="unit-test")
            conn.commit()
            pipeline.rebuild_state(conn, cls.configs, now=base_end)
            # Server clock is 100 cycles in: cycles 101..160 and their
            # evaluated snapshots are future-dated relative to this instant.
            cls.now0 = cls.t0 + timedelta(seconds=30 * 100)
            context_mod.get_context(
                conn, now=cls.now0, fetchers=FAKE_CONTEXT_FETCHERS, refresh=True
            )
            conn.commit()
        finally:
            conn.close()
        cls._start_server()

    @classmethod
    def tearDownClass(cls):
        cls._stop_server()

    def test_dashboard_history_snapshot_and_evidence_reject_future(self):
        now_s = format_utc(self.now0)
        d = self.get_json("/api/dashboard")
        self.assertEqual(d["generated_at"], now_s)
        self.assertEqual(d["mode"], "LIVE")
        self.assertEqual(d["cycles"]["count"], 101)
        self.assertEqual(d["cycles"]["last_cycle_utc"], now_s)
        self.assertEqual(d["cycles"]["latest_cycle_age_seconds"], 0.0)
        self.assertEqual(len(d["series"]["gold"]), 101)
        self.assertEqual(d["series"]["gold"][-1]["t"], now_s)
        for m in d["models"]:
            self.assertEqual(m["observation_count"], 101)
            self.assertEqual(m["scored_count"], 0)
            self.assertEqual(m["suppressed_count"], 101)
            self.assertEqual(m["latest"]["as_of"], now_s)
            self.assertTrue(m["suppressed_marker"] if "suppressed_marker" in m else m["latest"]["suppressed"])
            self.assertEqual(m["latest_status"]["display_status"], "UNAVAILABLE")
            self.assertEqual(len(d["series"]["models"][m["config_id"]]), 101)
        self.assertEqual(d["headline_status"]["display_status"], "UNAVAILABLE")
        self.assertEqual(d["context"]["treasury"]["status"], "OK")

        h1 = self.get_json("/api/history?page_size=200")
        h2 = self.get_json("/api/history?page_size=200&page=2")
        self.assertEqual(h1["total"], 202)
        self.assertEqual(h1["generated_at"], now_s)
        rows = h1["rows"] + h2["rows"]
        self.assertEqual(len(rows), 202)
        self.assertTrue(all(r["as_of"] <= now_s for r in rows))
        self.assertTrue(all(r["evaluation_status"] == "SUPPRESSED" for r in rows))

        # Direct future snapshot requests are rejected as not found; the
        # boundary observation at now_s remains available (suppressed/warm-up).
        for cid in (102, 160):
            status, headers, body = self.request(
                f"/api/snapshot?cycle_id={cid}&config_id={CID_COMP}"
            )
            self.assertEqual(status, 404, cid)
            self.assertTrue(headers["Content-Type"].startswith("application/json"))
            self.assert_security_headers(headers)
            self.assertIn("snapshot not found", json.loads(body)["error"])
        snap = self.get_json(f"/api/snapshot?cycle_id=101&config_id={CID_COMP}")
        self.assertEqual(snap["as_of"], now_s)
        self.assertFalse(snap["evaluated"])

        ev = self.get_json("/api/evidence")
        self.assertEqual(ev["generated_at"], now_s)
        for cid, model in ev["models"].items():
            for hkey in ("15", "30", "60"):
                s = model["horizons"][hkey]
                self.assertEqual(s["scored_n"], 0, f"{cid} {hkey}")
                self.assertEqual(s["resolved_n"], 0, f"{cid} {hkey}")
                self.assertEqual(s["pending_n"], 0, f"{cid} {hkey}")
                self.assertEqual(s["unresolved_n"], 0, f"{cid} {hkey}")
        for omitted, per_h in ev["ablation"]["models"][CID_COMP].items():
            for hkey, stats in per_h.items():
                self.assertEqual(stats["resolved_n"], 0, f"{omitted} {hkey}")

        latest = self.get_json("/api/export?dataset=latest&format=json")
        self.assertEqual(latest["cycles"]["count"], 101)
        self.assertEqual(len(latest["series"]["gold"]), 101)


class TestDisplayStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")
        cls.cfg = cls.configs[0]
        cls.now = datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC)

    def _eval_snap(self, as_of, smoothed=55.0):
        return {"as_of": format_utc(as_of), "evaluated": True, "smoothed_gsi": smoothed, "suppression_reasons": []}

    def test_live_and_stale_by_age(self):
        live = display_status_for_snapshot(self._eval_snap(self.now - timedelta(seconds=30)), self.cfg, "live", self.now)
        self.assertEqual((live["display_status"], live["data_provenance"], live["current"]), ("LIVE", "LIVE", True))
        self.assertIn("30s old", live["explanation"])
        edge = display_status_for_snapshot(self._eval_snap(self.now - timedelta(seconds=90)), self.cfg, "live", self.now)
        self.assertEqual(edge["display_status"], "LIVE")
        stale = display_status_for_snapshot(self._eval_snap(self.now - timedelta(seconds=91)), self.cfg, "live", self.now)
        self.assertEqual((stale["display_status"], stale["data_provenance"], stale["current"]), ("STALE", "LIVE", False))
        self.assertIn("91s old", stale["explanation"])
        self.assertIn("not a live reading", stale["explanation"].lower())

    def test_simulated_always_labelled(self):
        for snap in (self._eval_snap(self.now - timedelta(days=300)), None):
            res = display_status_for_snapshot(snap, self.cfg, "simulated", self.now)
            self.assertEqual((res["display_status"], res["data_provenance"]), ("SIMULATED", "SIMULATED"))
        self.assertFalse(display_status_for_snapshot(None, self.cfg, "simulated", self.now)["current"])
        self.assertTrue(display_status_for_snapshot(self._eval_snap(self.now - timedelta(days=300)), self.cfg, "simulated", self.now)["current"])

    def test_suppressed_reasons_map_to_stale_or_unavailable(self):
        for code in (
            "stale_source", "source_skew", "required_set_skew_exceeded",
            "required_set_stale_source", "future_source_timestamp",
            "anchor_stale_source", "anchor_source_skew", "anchor_future_source_timestamp",
        ):
            snap = {"as_of": format_utc(self.now - timedelta(seconds=10)), "evaluated": False, "smoothed_gsi": None,
                    "suppression_reasons": [{"code": code}]}
            res = display_status_for_snapshot(snap, self.cfg, "live", self.now)
            self.assertEqual(res["display_status"], "STALE", code)
            self.assertIn("freshness", res["explanation"])
        for code in ("insufficient_baseline", "anchor_unavailable", "missing_endpoint", "gap_exceeded", "sanity_threshold_exceeded"):
            snap = {"as_of": format_utc(self.now - timedelta(seconds=10)), "evaluated": False, "smoothed_gsi": None,
                    "suppression_reasons": [{"code": code}]}
            res = display_status_for_snapshot(snap, self.cfg, "live", self.now)
            self.assertEqual(res["display_status"], "UNAVAILABLE", code)
            self.assertIn("UNAVAILABLE", res["explanation"])
        none_res = display_status_for_snapshot(None, self.cfg, "live", self.now)
        self.assertEqual(none_res["display_status"], "UNAVAILABLE")

    def test_future_snapshot_is_rejected_but_tolerance_boundary_allowed(self):
        future = display_status_for_snapshot(
            self._eval_snap(self.now + timedelta(seconds=30)), self.cfg, "live", self.now
        )
        self.assertEqual((future["display_status"], future["current"]), ("UNAVAILABLE", False))
        self.assertIn("future", future["explanation"].lower())
        within = display_status_for_snapshot(
            self._eval_snap(self.now + timedelta(seconds=5)), self.cfg, "live", self.now
        )
        self.assertEqual((within["display_status"], within["current"]), ("LIVE", True))
        self.assertIn("0s old", within["explanation"])


if __name__ == "__main__":
    unittest.main()
