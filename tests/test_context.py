import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import (
    FAKE_CONTEXT_FETCHERS,
    FRANKFURTER_FIXTURE,
    TREASURY_CSV_FIXTURE,
    fake_bea_fetcher,
    fake_bea_events,
    fake_fomc_events,
    fake_fomc_fetcher,
    fake_frankfurter_fetcher,
    fake_treasury_fetcher,
)

from gsi import context, db
from gsi.providers import synthetic_usd_index
from gsi.timeutil import format_utc

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC)


class _NoCommitConn:
    """Proxy that fails on commit(), proving read-only paths write nothing."""

    def __init__(self, conn):
        self._conn = conn

    def commit(self):
        raise AssertionError("read-only context path must not commit")

    def __getattr__(self, name):
        return getattr(self._conn, name)

FOMC_HTML = """
<html><body>
<h3><a href="#2025">2025 FOMC Meetings</a></h3>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Dec</strong></div>
  <div class="fomc-meeting__date">21</div>
</div>
<h3><a href="#2026">2026 FOMC Meetings</a></h3>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Jan/Feb</strong></div>
  <div class="fomc-meeting__date">27-28</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Mar</strong></div>
  <div class="fomc-meeting__date">17-18*</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Apr/May</strong></div>
  <div class="fomc-meeting__date">30-1</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Jun</strong></div>
  <div class="fomc-meeting__date">16-17</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Jul</strong></div>
  <div class="fomc-meeting__date">28-29</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Sep</strong></div>
  <div class="fomc-meeting__date">15-16</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Oct/Nov</strong></div>
  <div class="fomc-meeting__date">27-28</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Dec</strong></div>
  <div class="fomc-meeting__date">8-9*</div>
</div>
<h3><a href="#2027">2027 FOMC Meetings</a></h3>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Jan/Feb</strong></div>
  <div class="fomc-meeting__date">Apr/May 30-1</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Mar</strong></div>
  <div class="fomc-meeting__date">Mar 16-17</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Apr</strong></div>
  <div class="fomc-meeting__date">27-28</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Jun</strong></div>
  <div class="fomc-meeting__date">15-16</div>
</div>
<div class="row fomc-meeting">
  <div class="fomc-meeting__month"><strong>Bogus</strong></div>
  <div class="fomc-meeting__date">1-2</div>
</div>
</body></html>
"""


class TestTreasuryParser(unittest.TestCase):
    def test_parses_latest_previous_spread_and_skips_bad_rows(self):
        data = context.parse_treasury_csv(TREASURY_CSV_FIXTURE)
        self.assertEqual(data["latest"], {"date": "2026-12-22", "two_year_pct": 3.5, "ten_year_pct": 4.1, "spread_10y_2y_bp": 60.0})
        self.assertEqual(data["previous"]["date"], "2026-12-19")
        self.assertAlmostEqual(data["previous"]["spread_10y_2y_bp"], 57.0)
        self.assertAlmostEqual(data["spread_change_bp"], 3.0)
        self.assertEqual([r["date"] for r in data["recent"]], ["2026-12-19", "2026-12-22"])

    def test_rejects_header_only_or_malformed_csv(self):
        for bad in ("", "Date,1 Mo\n12/01/2026,1.0\n", "no commas at all"):
            with self.subTest(bad=bad[:20]):
                with self.assertRaises(ValueError):
                    context.parse_treasury_csv(bad)

    def test_row_with_missing_yields_is_skipped(self):
        text = "Date,2 Yr,10 Yr\n12/22/2026,,4.1\n12/21/2026,3.5,4.0\n"
        data = context.parse_treasury_csv(text)
        self.assertEqual(data["latest"]["date"], "2026-12-21")
        self.assertIsNone(data["previous"])
        self.assertIsNone(data["spread_change_bp"])


class TestFrankfurterParser(unittest.TestCase):
    def test_parses_rates_and_synthetic_basket(self):
        data = context.parse_frankfurter(FRANKFURTER_FIXTURE)
        self.assertEqual(data["date"], "2026-12-22")
        self.assertEqual(data["base"], "USD")
        self.assertAlmostEqual(data["fx_pairs"]["EURUSD"], 1.0 / 0.92)
        self.assertAlmostEqual(data["fx_pairs"]["USDJPY"], 150.0)
        self.assertAlmostEqual(data["fx_pairs"]["USDSEK"], 10.20)
        expected = synthetic_usd_index(
            {"eur_per_usd": 0.92, "gbp_per_usd": 0.78, "jpy_per_usd": 150.0,
             "cad_per_usd": 1.40, "chf_per_usd": 0.88, "sek_per_usd": 10.20}
        )
        self.assertAlmostEqual(data["synthetic_usd_basket_reference"], round(expected, 6))
        self.assertIn("not official ICE DXY", data["synthetic_disclosure"])
        self.assertIn("DELAYED", data["note"])

    def test_accepts_json_string_and_rejects_invalid(self):
        ok = context.parse_frankfurter(json.dumps(FRANKFURTER_FIXTURE))
        self.assertEqual(ok["date"], "2026-12-22")
        mutations = [
            ({"base": "EUR"}, "base is not USD"),
            ({"rates": {"EUR": 0.92}}, "missing or invalid"),
            ({"rates": {"EUR": 0, "GBP": 0.78, "JPY": 150, "CAD": 1.4, "CHF": 0.88, "SEK": 10.2}}, "missing or invalid"),
            ({"date": "22/12/2026"}, "valid date"),
            ({"rates": "nope"}, "no rates object"),
        ]
        for mutate, needle in mutations:
            with self.subTest(needle=needle):
                payload = json.loads(json.dumps(FRANKFURTER_FIXTURE))
                payload.update(mutate)
                with self.assertRaises(ValueError) as ctx:
                    context.parse_frankfurter(payload)
                self.assertIn(needle, str(ctx.exception))
        with self.assertRaises(ValueError):
            context.parse_frankfurter([1, 2, 3])


class TestFomcParser(unittest.TestCase):
    def test_parses_year_sections_ranges_wildcards_and_rollovers(self):
        events = context.parse_fomc_html(FOMC_HTML)
        ids = [e["id"] for e in events]
        self.assertEqual(len(events), len(set(ids)))
        by_id = {e["id"]: e for e in events}
        expected_2026 = {
            "fomc-2026-02-28", "fomc-2026-03-18", "fomc-2026-05-01", "fomc-2026-06-17",
            "fomc-2026-07-29", "fomc-2026-09-16", "fomc-2026-11-28", "fomc-2026-12-09",
        }
        self.assertTrue(expected_2026.issubset(by_id))
        # Jan/Feb 27-28 spans months.
        feb = by_id["fomc-2026-02-28"]
        self.assertEqual((feb["start_date"], feb["end_date"]), ("2026-01-27", "2026-02-28"))
        self.assertEqual(feb["title"], "FOMC meeting — Jan 27–Feb 28, 2026")
        self.assertFalse(feb["seps"])
        # Wildcard footnote sets seps.
        mar = by_id["fomc-2026-03-18"]
        self.assertTrue(mar["seps"])
        self.assertEqual(mar["title"], "FOMC meeting — March 17–18, 2026")
        # Apr/May 30-1 crosses a month boundary within one year.
        may = by_id["fomc-2026-05-01"]
        self.assertEqual((may["start_date"], may["end_date"]), ("2026-04-30", "2026-05-01"))
        self.assertEqual(may["title"], "FOMC meeting — Apr 30–May 1, 2026")
        dec = by_id["fomc-2026-12-09"]
        self.assertTrue(dec["seps"])
        self.assertEqual(dec["title"], "FOMC meeting — December 8–9, 2026")
        # 2027 rows include an embedded month prefix and plain month prefix.
        self.assertEqual(by_id["fomc-2027-05-01"]["title"], "FOMC meeting — Apr 30–May 1, 2027")
        self.assertEqual(by_id["fomc-2027-03-17"]["title"], "FOMC meeting — March 16–17, 2027")
        # The bogus month row is skipped, never guessed.
        self.assertNotIn("fomc-2027-02-01", by_id)
        # Sorted by start date.
        starts = [e["start_date"] for e in events]
        self.assertEqual(starts, sorted(starts))
        for e in events:
            self.assertEqual(e["type"], "FOMC")
            self.assertIn("14:00", e["decision_time_note"])
            self.assertEqual(e["source_url"], context.FOMC_URL)

    def test_year_filter_and_single_day(self):
        events_2025 = context.parse_fomc_html(FOMC_HTML, years=[2025])
        self.assertEqual(len(events_2025), 1)
        e = events_2025[0]
        self.assertEqual((e["start_date"], e["end_date"]), ("2025-12-21", "2025-12-21"))
        self.assertEqual(e["title"], "FOMC meeting — December 21, 2025")
        events_2027 = context.parse_fomc_html(FOMC_HTML, years=[2027])
        self.assertEqual(
            [e["id"] for e in events_2027],
            ["fomc-2027-03-17", "fomc-2027-04-28", "fomc-2027-05-01", "fomc-2027-06-16"],
        )
        self.assertEqual(context.parse_fomc_html("<html>no meetings</html>"), [])


class TestBeaParser(unittest.TestCase):
    PAYLOAD = {
        "Personal Income and Outlays": {
            "release_dates": [
                "2026-12-10T13:30:00Z", "2026-12-24T13:30:00Z",
                "2027-09-01T12:30:00Z", "garbage", 123, None,
            ]
        },
        "Gross Domestic Product": {"release_dates": ["2026-12-23T13:30:00"]},
        "Another Release": {"release_dates": ["2026-12-23T13:30:00Z"]},
        "Not a release": {"release_dates": "not-a-list"},
        "Other": "bad",
    }

    def test_filters_window_sorts_and_skips_invalid(self):
        data = context.parse_bea_json(self.PAYLOAD, NOW)
        events = data["events"]
        self.assertEqual([e["datetime_utc"] for e in events], [
            "2026-12-10T13:30:00.000000Z",
            "2026-12-23T13:30:00.000000Z",
            "2026-12-23T13:30:00.000000Z",
            "2026-12-24T13:30:00.000000Z",
        ])
        self.assertEqual([e["title"] for e in events], [
            "Personal Income and Outlays", "Gross Domestic Product", "Another Release", "Personal Income and Outlays",
        ])
        self.assertEqual(len({e["id"] for e in events}), 4)
        self.assertEqual(data["window"]["start_utc"], "2026-11-18T18:00:00.000000Z")
        self.assertEqual(data["window"]["end_utc"], "2027-03-03T18:00:00.000000Z")
        for e in events:
            self.assertEqual(e["type"], "BEA")
            self.assertEqual(e["source_url"], context.BEA_SCHEDULE_PAGE)
            self.assertEqual(e["date"], e["datetime_utc"][:10])

    def test_accepts_json_string_and_rejects_bad_payload(self):
        data = context.parse_bea_json(json.dumps(self.PAYLOAD), NOW)
        self.assertEqual(len(data["events"]), 4)
        with self.assertRaises(ValueError):
            context.parse_bea_json("not json", NOW)
        with self.assertRaises(ValueError):
            context.parse_bea_json("[1,2]", NOW)

    def test_empty_payload_yields_no_events(self):
        data = context.parse_bea_json({"empty": {}}, NOW)
        self.assertEqual(data["events"], [])


class TestGetContext(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(Path(self._tmp.name) / "live.sqlite3", mode=db.MODE_LIVE)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _counting(self, table):
        calls = []

        def wrap(key):
            def f(now=None):
                calls.append((key, now))
                return table[key](now)
            return f
        return calls, {k: wrap(k) for k in table}

    def test_full_context_shape_labels_and_relations(self):
        ctx = context.get_context(self.conn, now=NOW, fetchers=FAKE_CONTEXT_FETCHERS)
        self.assertTrue(ctx["excluded_from_score"])
        self.assertEqual(ctx["generated_at"], "2026-12-23T18:00:00.000000Z")
        self.assertIn("Synthetic USD basket", ctx["synthetic_disclosure"])
        self.assertIn("not official ICE DXY", ctx["synthetic_disclosure"])
        t = ctx["treasury"]
        self.assertEqual((t["status"], t["provenance_label"], t["stale"]), ("OK", "HISTORICAL", False))
        self.assertEqual(t["data"]["latest"]["date"], "2026-12-22")
        self.assertIn("excluded from live GSI", t["exclusion_note"])
        self.assertIn("basis points", t["significance_note"])
        self.assertEqual(t["fetched_at"], "2026-12-23T18:00:00.000000Z")
        f = ctx["frankfurter"]
        self.assertEqual((f["status"], f["provenance_label"], f["stale"]), ("OK", "DELAYED", False))
        self.assertEqual(f["data"]["date"], "2026-12-22")
        self.assertIn("DELAYED", f["exclusion_note"])
        self.assertIn("not official ICE DXY", f["synthetic_disclosure"])
        ev = ctx["events"]
        self.assertEqual(ev["status"], "OK")
        fomc = ev["fomc"]
        self.assertEqual(fomc["status"], "OK")
        self.assertEqual(fomc["provenance_label"], "SCHEDULED")
        rel = {e["id"]: e["relation"] for e in fomc["events"]}
        self.assertEqual(rel, {"fomc-2026-12-09": "RECENT", "fomc-2027-01-27": "UPCOMING"})
        bea = ev["bea"]
        self.assertEqual(bea["status"], "OK")
        self.assertEqual({e["id"]: e["relation"] for e in bea["events"]}, {
            "bea-20261210T1330-0": "RECENT", "bea-20261224T1330-1": "UPCOMING",
        })
        self.assertIn("BEA releases only", bea["note"])
        unavail = {u["id"]: u for u in ev["unavailable"]}
        self.assertEqual(unavail["cpi_nfp_calendar"]["status"], "UNAVAILABLE")
        self.assertIn("403", unavail["cpi_nfp_calendar"]["detail"])
        self.assertIn("Access controls were not bypassed", unavail["cpi_nfp_calendar"]["detail"])
        self.assertEqual(ctx["sources"]["treasury"]["provenance_label"], "HISTORICAL")
        self.assertEqual(ctx["sources"]["frankfurter"]["provenance_label"], "DELAYED")
        self.assertEqual(ctx["sources"]["fomc"]["provenance_label"], "SCHEDULED")
        self.assertEqual(ctx["sources"]["bea"]["provenance_label"], "SCHEDULED")

    def test_cache_prevents_refetch_within_ttl_and_refetches_after(self):
        calls, fetchers = self._counting(FAKE_CONTEXT_FETCHERS)
        ctx1 = context.get_context(self.conn, now=NOW, fetchers=fetchers)
        self.assertEqual(len(calls), 4)
        ctx2 = context.get_context(self.conn, now=NOW + timedelta(hours=1), fetchers=fetchers)
        self.assertEqual(len(calls), 4, "within TTL should use SQLite cache")
        self.assertEqual(ctx2["treasury"]["cache_age_seconds"], 3600.0)
        self.assertEqual(ctx2["treasury"]["status"], "OK")
        self.assertEqual(ctx1["treasury"]["data"], ctx2["treasury"]["data"])
        # Treasury TTL is 6h; FOMC/BEA 12h; Frankfurter 6h.
        ctx3 = context.get_context(self.conn, now=NOW + timedelta(hours=7), fetchers=fetchers)
        self.assertEqual(len(calls), 6, "expired treasury+frankfurter refetched; fomc/bea cached")
        self.assertEqual(ctx3["events"]["fomc"]["fetched_at"], "2026-12-23T18:00:00.000000Z")
        self.assertEqual(ctx3["events"]["fomc"]["status"], "OK")
        self.assertEqual(ctx3["events"]["fomc"]["events"], ctx2["events"]["fomc"]["events"])
        self.assertEqual(ctx3["treasury"]["cache_age_seconds"], 0.0)
        self.assertEqual(ctx3["treasury"]["fetched_at"], "2026-12-24T01:00:00.000000Z")
        self.assertEqual(ctx3["frankfurter"]["cache_age_seconds"], 0.0)
        self.assertEqual(ctx3["frankfurter"]["fetched_at"], "2026-12-24T01:00:00.000000Z")
        # Cross a 12h boundary as well: fomc/bea (cached at 18:00) now expire,
        # while treasury/frankfurter were refreshed at 01:00 and stay cached.
        ctx4 = context.get_context(self.conn, now=NOW + timedelta(hours=12, minutes=1), fetchers=fetchers)
        self.assertEqual(len(calls), 8, "fomc+bea expired after >12h; treasury/frankfurter still fresh")
        self.assertEqual(ctx4["events"]["fomc"]["fetched_at"], "2026-12-24T06:01:00.000000Z")
        self.assertEqual(ctx4["treasury"]["fetched_at"], "2026-12-24T01:00:00.000000Z")

    def test_read_only_cache_only_never_fetches_writes_or_commits(self):
        calls, fetchers = self._counting(FAKE_CONTEXT_FETCHERS)
        ctx = context.get_context(
            _NoCommitConn(self.conn), now=NOW, fetchers=fetchers, allow_fetch=False
        )
        self.assertEqual(calls, [])
        for key in ("treasury", "frankfurter"):
            self.assertEqual(ctx[key]["status"], "UNAVAILABLE", key)
            self.assertIsNone(ctx[key]["data"], key)
            self.assertFalse(ctx[key]["stale"], key)
            self.assertIn("read-only", ctx[key]["error"], key)
        self.assertEqual(ctx["events"]["status"], "UNAVAILABLE")
        self.assertEqual(ctx["events"]["fomc"]["status"], "UNAVAILABLE")
        self.assertEqual(ctx["events"]["bea"]["status"], "UNAVAILABLE")
        for key in ("treasury", "frankfurter", "fomc", "bea"):
            self.assertIsNone(db.cache_get(self.conn, key))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM context_cache").fetchone()["n"], 0)

    def test_read_only_uses_cache_only_and_discloses_stale_or_future_entries(self):
        first = context.get_context(self.conn, now=NOW, fetchers=FAKE_CONTEXT_FETCHERS)
        self.assertEqual(first["treasury"]["status"], "OK")
        calls, fetchers = self._counting(FAKE_CONTEXT_FETCHERS)
        proxy = _NoCommitConn(self.conn)

        # Fresh cache: OK without fetching or committing.
        fresh = context.get_context(
            proxy, now=NOW + timedelta(hours=1), fetchers=fetchers, allow_fetch=False
        )
        self.assertEqual(calls, [])
        for key in ("treasury", "frankfurter"):
            self.assertEqual(fresh[key]["status"], "OK", key)
            self.assertFalse(fresh[key]["stale"], key)
            self.assertEqual(fresh[key]["data"], first[key]["data"], key)
        self.assertEqual(fresh["events"]["status"], "OK")
        self.assertEqual(fresh["events"]["fomc"]["status"], "OK")
        self.assertEqual(len(fresh["events"]["fomc"]["events"]), 2)

        # Expired daily caches become STALE with old data preserved; the
        # 12h calendar caches are still fresh. Never fetch or commit.
        expired = context.get_context(
            proxy, now=NOW + timedelta(hours=7), fetchers=fetchers, allow_fetch=False
        )
        self.assertEqual(calls, [])
        for key in ("treasury", "frankfurter"):
            self.assertEqual(expired[key]["status"], "STALE", key)
            self.assertTrue(expired[key]["stale"], key)
            self.assertEqual(expired[key]["data"], first[key]["data"], key)
            self.assertIn("read-only", expired[key]["error"], key)
        self.assertEqual(expired["events"]["status"], "OK")
        self.assertEqual(expired["events"]["fomc"]["status"], "OK")

        # refresh=True cannot be honoured on a read-only path: cached data is
        # preserved but labelled STALE and no fetcher is called.
        refreshed = context.get_context(
            proxy, now=NOW, fetchers=fetchers, refresh=True, allow_fetch=False
        )
        self.assertEqual(calls, [])
        self.assertEqual(refreshed["treasury"]["status"], "STALE")
        self.assertTrue(refreshed["treasury"]["stale"])
        self.assertEqual(refreshed["treasury"]["data"], first["treasury"]["data"])
        self.assertIn("read-only", refreshed["treasury"]["error"])

        # A cache entry timestamped in the future beyond tolerance is not
        # trusted as fresh.
        db.cache_set(
            self.conn, "treasury", first["treasury"]["data"],
            format_utc(NOW + timedelta(seconds=30)),
        )
        self.conn.commit()
        future_cached = context.get_context(
            proxy, now=NOW, fetchers=fetchers, allow_fetch=False
        )
        self.assertEqual(calls, [])
        self.assertEqual(future_cached["treasury"]["status"], "STALE")
        self.assertTrue(future_cached["treasury"]["stale"])

    def test_refresh_forces_fetch(self):
        calls, fetchers = self._counting(FAKE_CONTEXT_FETCHERS)
        context.get_context(self.conn, now=NOW, fetchers=fetchers)
        context.get_context(self.conn, now=NOW + timedelta(seconds=30), fetchers=fetchers, refresh=True)
        self.assertEqual(len(calls), 8)

    def test_failed_refresh_with_cache_marks_stale_and_keeps_old_data(self):
        calls, fetchers = self._counting(FAKE_CONTEXT_FETCHERS)
        first = context.get_context(self.conn, now=NOW, fetchers=fetchers)
        old_treasury = first["treasury"]["data"]

        def boom(now=None):
            raise RuntimeError("upstream down")

        # TTL expiry path (no explicit refresh) and explicit refresh both fall
        # back to cached data and label it STALE. Only treasury fails here.
        fetchers_t = dict(FAKE_CONTEXT_FETCHERS, treasury=boom)
        ctx = context.get_context(self.conn, now=NOW + timedelta(hours=7), fetchers=fetchers_t)
        self.assertEqual(ctx["treasury"]["status"], "STALE")
        self.assertTrue(ctx["treasury"]["stale"])
        self.assertEqual(ctx["treasury"]["data"], old_treasury)
        self.assertEqual(ctx["treasury"]["fetched_at"], "2026-12-23T18:00:00.000000Z")
        self.assertIn("refresh failed", ctx["treasury"]["error"])
        self.assertIn("RuntimeError: upstream down", ctx["treasury"]["error"])
        self.assertIsNone(ctx["frankfurter"]["error"])
        self.assertEqual(ctx["frankfurter"]["cache_age_seconds"], 0.0)
        self.assertEqual(ctx["events"]["fomc"]["fetched_at"], "2026-12-23T18:00:00.000000Z")

        fetchers_f = dict(FAKE_CONTEXT_FETCHERS, fomc=boom)
        ctx2 = context.get_context(self.conn, now=NOW + timedelta(minutes=5), fetchers=fetchers_f, refresh=True)
        self.assertEqual(ctx2["events"]["fomc"]["status"], "STALE")
        self.assertEqual(ctx2["events"]["fomc"]["fetched_at"], "2026-12-23T18:00:00.000000Z")
        self.assertEqual(len([e for e in ctx2["events"]["fomc"]["events"]]), 2, "stale cached events are still shown, labelled")
        self.assertEqual(ctx2["events"]["fomc"]["status"], "STALE")
        self.assertEqual(ctx2["events"]["status"], "PARTIAL", "one stale calendar source is disclosed")
        self.assertIn("RuntimeError: upstream down", ctx2["events"]["fomc"]["error"])
        self.assertEqual(ctx2["treasury"]["fetched_at"], "2026-12-23T18:05:00.000000Z")
        self.assertEqual(ctx2["treasury"]["status"], "OK")

    def test_failed_fetch_without_cache_is_unavailable_not_fabricated(self):
        def boom(now=None):
            raise ValueError("blocked 403")

        fetchers = dict(FAKE_CONTEXT_FETCHERS, treasury=boom, fomc=boom)
        ctx = context.get_context(self.conn, now=NOW, fetchers=fetchers)
        self.assertEqual(ctx["treasury"]["status"], "UNAVAILABLE")
        self.assertIsNone(ctx["treasury"]["data"])
        self.assertIsNone(ctx["treasury"]["fetched_at"])
        self.assertFalse(ctx["treasury"]["stale"])
        self.assertIn("ValueError: blocked 403", ctx["treasury"]["error"])
        self.assertEqual(ctx["events"]["fomc"]["status"], "UNAVAILABLE")
        # BEA still works, so the merged calendar is PARTIAL.
        self.assertEqual(ctx["events"]["bea"]["status"], "OK")
        self.assertEqual(ctx["events"]["status"], "PARTIAL")
        self.assertEqual([e["id"] for e in ctx["events"]["bea"]["events"]], ["bea-20261210T1330-0", "bea-20261224T1330-1"])
        self.assertEqual(ctx["frankfurter"]["status"], "OK")

    def test_events_unavailable_when_both_calendars_fail(self):
        def boom(now=None):
            raise ConnectionError("offline")

        fetchers = dict(FAKE_CONTEXT_FETCHERS, fomc=boom, bea=boom)
        ctx = context.get_context(self.conn, now=NOW, fetchers=fetchers)
        self.assertEqual(ctx["events"]["status"], "UNAVAILABLE")
        self.assertEqual(ctx["events"]["fomc"]["events"], [])
        self.assertEqual(ctx["events"]["bea"]["events"], [])
        self.assertIn("ConnectionError", ctx["events"]["fomc"]["error"])
        self.assertIn("ConnectionError", ctx["events"]["bea"]["error"])

    def test_partial_calendar_when_only_fomc_fails(self):
        def boom(now=None):
            raise TimeoutError("slow")

        fetchers = dict(FAKE_CONTEXT_FETCHERS, fomc=boom)
        ctx = context.get_context(self.conn, now=NOW, fetchers=fetchers)
        self.assertEqual(ctx["events"]["status"], "PARTIAL")
        self.assertEqual(ctx["events"]["fomc"]["status"], "UNAVAILABLE")
        self.assertEqual(len(ctx["events"]["bea"]["events"]), 2)

    def test_event_relation_helper(self):
        rel = context._event_relation
        self.assertEqual(rel({"start_date": "2026-12-23", "end_date": "2026-12-23"}, NOW), "ONGOING")
        self.assertEqual(rel({"start_date": "2026-12-24", "end_date": "2026-12-24"}, NOW), "UPCOMING")
        self.assertEqual(rel({"start_date": "2026-12-22", "end_date": "2026-12-22"}, NOW), "RECENT")
        self.assertEqual(rel({"datetime_utc": "2026-12-23T18:00:01.000000Z"}, NOW), "UPCOMING")
        self.assertEqual(rel({"datetime_utc": "2026-12-23T17:59:59.000000Z"}, NOW), "RECENT")
        self.assertEqual(rel({}, NOW), "UNKNOWN")


class TestSourceRegister(unittest.TestCase):
    def test_register_entries_and_disclosures(self):
        reg = {s["id"]: s for s in context.SOURCE_REGISTER}
        expected = {
            "gold-api", "ice-usdx-formula", "treasury-yield-curve", "frankfurter",
            "fed-fomc-calendar", "bea-release-schedule", "bls-calendar", "order-flow",
            "live-treasury-yields", "safe-haven-live",
        }
        self.assertEqual(set(reg), expected)
        for s in context.SOURCE_REGISTER:
            self.assertTrue(s["name"] and s["role"] and s["detail"])
            self.assertIn(s["status"], {"LIVE", "DELAYED", "HISTORICAL", "SCHEDULED", "UNAVAILABLE"})
        used = {s["id"] for s in context.SOURCE_REGISTER if s["used_in_score"]}
        self.assertEqual(used, {"gold-api", "ice-usdx-formula"})
        self.assertIn("not official ICE DXY", reg["ice-usdx-formula"]["detail"])
        self.assertIn("aggregator", reg["gold-api"]["detail"])
        self.assertIn("403", reg["bls-calendar"]["detail"])
        self.assertIn("Access controls were not bypassed", reg["bls-calendar"]["detail"])
        self.assertEqual(reg["bls-calendar"]["status"], "UNAVAILABLE")
        self.assertEqual(reg["order-flow"]["status"], "UNAVAILABLE")
        self.assertEqual(reg["live-treasury-yields"]["status"], "UNAVAILABLE")
        self.assertEqual(reg["safe-haven-live"]["status"], "UNAVAILABLE")
        self.assertEqual(reg["treasury-yield-curve"]["status"], "HISTORICAL")
        self.assertEqual(reg["frankfurter"]["status"], "DELAYED")


if __name__ == "__main__":
    unittest.main()
