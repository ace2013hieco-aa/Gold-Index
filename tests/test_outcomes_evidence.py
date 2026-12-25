import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import BASE_FX, make_cycle, make_cycles

from gsi import db, pipeline
from gsi.config import load_configs
from gsi.evidence import (
    _bucket_stats,
    _stats_for_rows,
    average_ranks,
    compute_evidence,
    pearson,
    render_evidence_markdown,
    spearman,
)
from gsi.outcomes import resolve_outcomes
from gsi.simulate import create_simulated_database
from gsi.timeutil import format_utc

UTC = timezone.utc
T0 = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)
BASE_END = T0 + timedelta(seconds=30 * 159)  # 15:19:30Z
S0_TS = T0 + timedelta(seconds=30 * 150)  # 15:15:00Z first scored snapshot
S0_AS_OF = "2026-12-23T15:15:00.000000Z"
CID_COMP = "gsi-free-composite@0.1.0"
CID_BASE = "gsi-momentum-baseline@0.1.0"


class TestStatsHelpers(unittest.TestCase):
    def test_average_ranks_with_ties(self):
        self.assertEqual(average_ranks([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])
        self.assertEqual(average_ranks([5, 5, 5]), [2.0, 2.0, 2.0])
        self.assertEqual(average_ranks([3, 1, 2]), [3.0, 1.0, 2.0])

    def test_pearson(self):
        self.assertAlmostEqual(pearson([1, 2, 3], [2, 4, 6]), 1.0, places=12)
        self.assertAlmostEqual(pearson([1, 2, 3], [6, 4, 2]), -1.0, places=12)
        self.assertIsNone(pearson([1, 1, 1], [1, 2, 3]))
        self.assertIsNone(pearson([1, 2], [1, 2, 3]))
        self.assertIsNone(pearson([1], [1]))
        self.assertAlmostEqual(pearson([1, 2], [2, 4]), 1.0, places=12)

    def test_spearman_rank_correlation(self):
        rho, reason = spearman([1, 2, 3, 4], [10, 20, 30, 40])
        self.assertIsNone(reason)
        self.assertAlmostEqual(rho, 1.0, places=12)
        rho, reason = spearman([1, 2, 3, 4], [40, 30, 20, 10])
        self.assertAlmostEqual(rho, -1.0, places=12)
        # Ties handled by average ranks; monotone with ties remains 1.
        rho, reason = spearman([1, 2, 2, 3], [2, 4, 4, 9])
        self.assertIsNone(reason)
        self.assertAlmostEqual(rho, 1.0, places=12)
        # Not affected by monotone nonlinear rescaling (rank-based).
        rho, _ = spearman([1, 2, 3, 4], [1, 4, 9, 100])
        self.assertAlmostEqual(rho, 1.0, places=12)
        self.assertEqual(spearman([1, 2], [1, 2]), (None, "fewer_than_3_resolved_observations"))
        self.assertEqual(spearman([1, 2, 3], [5, 5, 5]), (None, "constant_return_series"))
        self.assertEqual(spearman([5, 5, 5], [1, 2, 3]), (None, "constant_score_series"))

    def test_bucket_boundaries(self):
        rows = [
            {"score": 44.999, "forward_return": -0.01},
            {"score": 45.0, "forward_return": 0.01},
            {"score": 49.999, "forward_return": 0.02},
            {"score": 50.0, "forward_return": 0.03},
            {"score": 54.999, "forward_return": 0.04},
            {"score": 55.0, "forward_return": 0.05},
            {"score": 55.1, "forward_return": -0.05},
        ]
        buckets = _bucket_stats(rows, "score", "forward_return")
        self.assertEqual([b["label"] for b in buckets], ["<45", "45–<50", "50–<55", "≥55"])
        self.assertEqual([b["n"] for b in buckets], [1, 2, 2, 2])
        self.assertAlmostEqual(buckets[0]["mean_forward_return"], -0.01)
        self.assertAlmostEqual(buckets[1]["mean_forward_return"], 0.015)
        self.assertAlmostEqual(buckets[2]["mean_forward_return"], 0.035)
        self.assertAlmostEqual(buckets[3]["mean_forward_return"], 0.0)
        self.assertAlmostEqual(buckets[1]["positive_rate"], 1.0)
        self.assertAlmostEqual(buckets[3]["positive_rate"], 0.5)

    def test_stats_for_rows_directional_and_neutral(self):
        rows = [
            {"score": 60.0, "forward_return": 0.002, "hit": 1, "prediction_direction": "BULLISH", "outcome_direction": "UP"},
            {"score": 40.0, "forward_return": -0.001, "hit": 1, "prediction_direction": "BEARISH", "outcome_direction": "DOWN"},
            {"score": 55.0, "forward_return": 0.0, "hit": None, "prediction_direction": "BULLISH", "outcome_direction": "FLAT"},
            {"score": 50.0, "forward_return": -0.003, "hit": None, "prediction_direction": "NEUTRAL", "outcome_direction": "DOWN"},
            {"score": 52.0, "forward_return": -0.002, "hit": 0, "prediction_direction": "BULLISH", "outcome_direction": "DOWN"},
        ]
        s = _stats_for_rows(rows, "score", "forward_return", "hit")
        self.assertEqual(s["resolved_n"], 5)
        self.assertEqual(s["directional_n"], 3)
        self.assertEqual(s["directional_hits"], 2)
        self.assertEqual(s["directional_misses"], 1)
        self.assertAlmostEqual(s["directional_agreement"], 2 / 3, places=8)
        self.assertEqual(s["neutral_predictions_n"], 1)
        self.assertEqual(s["flat_outcomes_n"], 1)
        self.assertAlmostEqual(s["mean_forward_return"], (0.002 - 0.001 + 0.0 - 0.003 - 0.002) / 5)
        self.assertEqual(s["spearman_n"], 5)


class OutcomeTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(Path(__file__).resolve().parents[1] / "configs")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "runtime" / "simulated.sqlite3"
        self.conn = db.connect(self.db_path, mode=db.MODE_SIMULATED)
        self.base_cycles = make_cycles(160, start=T0, vary=True)
        self.gold_by_ts = {}
        for cyc in self.base_cycles:
            ts = cyc["cycle_completed_at"]
            self.gold_by_ts[ts] = cyc["endpoints"]["gold_usd"]["payload"]["price"]
            db.insert_raw_cycle(self.conn, cyc, source="test")
        self.conn.commit()
        pipeline.rebuild_state(self.conn, self.configs, now=BASE_END)
        self.s0 = next(s for s in db.load_snapshots(self.conn, [CID_COMP]) if s["as_of"] == S0_AS_OF)
        self.s0_cycle_id = int(self.s0["_cycle_id"])
        self.entry = self.gold_by_ts["2026-12-23T15:15:00.000000Z"]
        self.target15 = S0_TS + timedelta(minutes=15)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def add_tick(self, when: datetime, gold: float):
        cyc = make_cycle(when, gold, 42.0, dict(BASE_FX))
        _, inserted = db.insert_raw_cycle(self.conn, cyc, source="test")
        self.conn.commit()
        return inserted

    def outcome(self, horizon=15, config_id=CID_COMP):
        row = self.conn.execute(
            "SELECT * FROM outcomes WHERE cycle_id=? AND config_id=? AND horizon_minutes=?",
            (self.s0_cycle_id, config_id, horizon),
        ).fetchone()
        return dict(row) if row else None


def append_future_snapshot(conn, future_ts: datetime) -> tuple[int, dict[str, int]]:
    """Append a raw cycle and a valid evaluated snapshot dated in the future."""
    cycle = make_cycle(future_ts, 3650.0, 42.0, dict(BASE_FX))
    future_cid, inserted = db.insert_raw_cycle(conn, cycle, source="test")
    if not inserted:
        raise AssertionError("future cycle was not inserted")
    conn.commit()
    existing = db.load_snapshots(conn, [CID_COMP])
    payloads = [
        {k: v for k, v in snap.items() if k not in ("_cycle_id", "_evaluated")}
        for snap in existing
    ]
    future_snap = dict(payloads[-1])
    future_snap["cycle_id"] = future_cid
    future_snap["as_of"] = format_utc(future_ts)
    summary = db.persist_snapshots(conn, payloads + [future_snap])
    return future_cid, summary


class TestOutcomeResolution(OutcomeTestBase):
    def test_initial_state_is_pending_with_target_not_reached(self):
        oc = self.outcome(15)
        self.assertIsNotNone(oc)
        self.assertEqual(oc["resolution_status"], "PENDING")
        self.assertEqual(oc["resolution_reason"], "target_not_reached")
        self.assertAlmostEqual(oc["entry_price"], self.entry, places=6)
        self.assertEqual(oc["prediction_direction"], "BULLISH" if self.s0["smoothed_gsi"] > 50 else ("BEARISH" if self.s0["smoothed_gsi"] < 50 else "NEUTRAL"))
        self.assertEqual(oc["target_ts"], "2026-12-23T15:30:00.000000Z")
        self.assertIsNone(oc["resolved_ts"])
        self.assertIsNone(oc["forward_return"])
        self.assertIsNone(oc["directional_hit"])

    def test_pending_then_grace_then_unresolved_without_tick(self):
        # Just before target: pending (target_not_reached).
        resolve_outcomes(self.conn, self.configs, now=self.target15 - timedelta(seconds=1))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "PENDING")
        self.assertEqual(oc["resolution_reason"], "target_not_reached")
        # Target reached, tolerance window still open: still pending.
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=30))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "PENDING")
        self.assertEqual(oc["resolution_reason"], "awaiting_tick_within_tolerance")
        # Exactly at tolerance boundary: still pending.
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=90))
        self.assertEqual(self.outcome(15)["resolution_status"], "PENDING")
        # Past tolerance with no tick: unresolved, never filled.
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=91))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "UNRESOLVED")
        self.assertEqual(oc["resolution_reason"], "no_observation_within_tolerance_after_target")
        self.assertIsNone(oc["exit_price"])
        self.assertIsNone(oc["forward_return"])
        self.assertIsNone(oc["outcome_direction"])
        self.assertIsNone(oc["directional_hit"])

    def test_pre_target_tick_is_not_used(self):
        self.add_tick(self.target15 - timedelta(seconds=30), self.entry * 1.02)
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=30))
        self.assertEqual(self.outcome(15)["resolution_status"], "PENDING")
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=91))
        self.assertEqual(self.outcome(15)["resolution_status"], "UNRESOLVED")

    def test_tolerance_boundaries(self):
        # A tick exactly at target+90s resolves, target+91s does not.
        self.add_tick(self.target15 + timedelta(seconds=90), self.entry * 1.01)
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=200))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "RESOLVED")
        self.assertEqual(oc["resolved_ts"], "2026-12-23T15:31:30.000000Z")
        self.assertAlmostEqual(oc["forward_return"], 0.01, places=9)
        # Fresh snapshot row check via second database scenario.
        self.tearDown()
        self.setUp()
        self.add_tick(self.target15 + timedelta(seconds=91), self.entry * 1.01)
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=200))
        self.assertEqual(self.outcome(15)["resolution_status"], "UNRESOLVED")

    def test_exact_target_tick_resolves(self):
        self.add_tick(self.target15, self.entry * 1.005)
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=120))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "RESOLVED")
        self.assertEqual(oc["resolved_ts"], "2026-12-23T15:30:00.000000Z")
        self.assertAlmostEqual(oc["forward_return"], 0.005, places=9)
        self.assertEqual(oc["outcome_direction"], "UP")
        self.assertEqual(oc["directional_hit"], 1 if oc["prediction_direction"] == "BULLISH" else 0)

    def test_first_tick_after_target_is_used_and_frozen(self):
        first_price = self.entry * 0.994
        second_price = self.entry * 1.05
        self.add_tick(self.target15 + timedelta(seconds=20), first_price)
        self.add_tick(self.target15 + timedelta(seconds=50), second_price)
        # Future relative to evaluation time: tick at +20s must not resolve at now=+10s.
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=10))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "PENDING")
        self.assertEqual(oc["resolution_reason"], "awaiting_tick_within_tolerance")
        # At now=+25s the first tick is visible. It, not the later tick, is the exit.
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=25))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "RESOLVED")
        self.assertEqual(oc["resolved_ts"], "2026-12-23T15:30:20.000000Z")
        self.assertAlmostEqual(oc["exit_price"], first_price, places=6)
        self.assertAlmostEqual(oc["forward_return"], first_price / self.entry - 1.0, places=9)
        self.assertEqual(oc["outcome_direction"], "DOWN")
        self.assertEqual(oc["directional_hit"], 0 if oc["prediction_direction"] != "BEARISH" else 1)
        # Later ticks cannot alter a frozen resolved outcome.
        self.add_tick(self.target15 + timedelta(seconds=30), self.entry * 9.0)
        self.add_tick(self.target15 + timedelta(seconds=120), self.entry * 0.5)
        counts = resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(hours=3))
        oc2 = self.outcome(15)
        self.assertEqual(oc2["resolved_ts"], oc["resolved_ts"])
        self.assertEqual(oc2["exit_price"], oc["exit_price"])
        self.assertEqual(oc2["forward_return"], oc["forward_return"])
        self.assertGreaterEqual(counts["frozen_resolved"], 1)

    def test_all_three_horizons_resolve_independently(self):
        prices = {
            15: self.entry * 1.002,
            30: self.entry * 1.004,
            60: self.entry * 0.999,
        }
        offsets = {15: 10, 30: 20, 60: 30}
        for h in (15, 30, 60):
            self.add_tick(S0_TS + timedelta(minutes=h, seconds=offsets[h]), prices[h])
        resolve_outcomes(self.conn, self.configs, now=S0_TS + timedelta(hours=2))
        for h in (15, 30, 60):
            oc = self.outcome(h)
            self.assertEqual(oc["resolution_status"], "RESOLVED", h)
            expected_ts = S0_TS + timedelta(minutes=h, seconds=offsets[h])
            self.assertEqual(oc["resolved_ts"], expected_ts.strftime("%Y-%m-%dT%H:%M:%S.000000Z"))
            self.assertAlmostEqual(oc["exit_price"], prices[h], places=6)
            self.assertAlmostEqual(oc["forward_return"], prices[h] / self.entry - 1.0, places=9)
            self.assertEqual(oc["outcome_direction"], "UP" if prices[h] > self.entry else "DOWN")

    def test_future_snapshot_is_ignored_until_clock_reaches_it(self):
        future_ts = BASE_END + timedelta(hours=2)
        future_cid, summary = append_future_snapshot(self.conn, future_ts)
        self.assertEqual(summary, {"snapshots_written": 1, "outcomes_cleared": 0})
        resolve_outcomes(self.conn, self.configs, now=BASE_END)
        rows = [
            o for o in db.load_outcomes(self.conn, [CID_COMP, CID_BASE])
            if int(o["cycle_id"]) == future_cid
        ]
        self.assertEqual(rows, [])
        # At/after its observation timestamp the stored snapshot is visible
        # and produces its three pending horizon rows.
        resolve_outcomes(self.conn, self.configs, now=future_ts)
        rows = [
            o for o in db.load_outcomes(self.conn, [CID_COMP])
            if int(o["cycle_id"]) == future_cid
        ]
        self.assertEqual(sorted(o["horizon_minutes"] for o in rows), [15, 30, 60])
        self.assertTrue(all(o["resolution_status"] == "PENDING" for o in rows))

    def test_flat_outcome_excluded_from_directional_stats(self):
        self.add_tick(self.target15 + timedelta(seconds=10), self.entry)
        resolve_outcomes(self.conn, self.configs, now=self.target15 + timedelta(seconds=120))
        oc = self.outcome(15)
        self.assertEqual(oc["resolution_status"], "RESOLVED")
        self.assertEqual(oc["outcome_direction"], "FLAT")
        self.assertIsNone(oc["directional_hit"])
        self.assertEqual(oc["forward_return"], 0.0)


class TestEvidenceEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(Path(__file__).resolve().parents[1] / "configs")

    def test_simulated_evidence_counts_ablation_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            end = datetime(2026, 12, 23, 17, 0, 0, tzinfo=UTC)
            summary = create_simulated_database(root, self.configs, end=end, minutes=225, seed=123, now=end + timedelta(hours=2))
            self.assertEqual(summary["cycles"], 450)
            self.assertTrue(summary["simulated"])
            # 150 warm-up cycles are suppressed per model; the remaining 300 per
            # model (600 total across both models) are evaluated.
            self.assertEqual(summary["rebuild"]["valid_snapshots"], 600)
            conn = db.connect(root / "runtime" / "simulated.sqlite3", mode=db.MODE_SIMULATED)
            try:
                now = end + timedelta(hours=3)
                ev = compute_evidence(conn, self.configs, now=now, resolve=True)
                self.assertEqual(ev["schema_version"], "gsi.evidence/0.1")
                self.assertEqual(ev["mode"], "SIMULATED")
                self.assertTrue(ev["simulated"])
                self.assertTrue(ev["exploratory_only"])
                self.assertTrue(any("SIMULATED DATA" in w for w in ev["warnings"]))
                self.assertEqual(set(ev["models"]), {CID_COMP, CID_BASE})
                self.assertEqual(ev["policy"]["horizons_minutes"], [15, 30, 60])
                self.assertEqual(ev["policy"]["score_used"], "smoothed_gsi")
                for cid, model in ev["models"].items():
                    self.assertEqual(set(model["horizons"]), {"15", "30", "60"})
                    for h, stats in model["horizons"].items():
                        self.assertEqual(stats["scored_n"], 300, f"{cid} {h}")
                        self.assertEqual(stats["resolved_n"] + stats["pending_n"] + stats["unresolved_n"], stats["scored_n"])
                        self.assertGreater(stats["resolved_n"], 0, f"{cid} {h} expected some resolved outcomes")
                        self.assertGreater(stats["unresolved_n"], 0, f"{cid} {h} expected tail outcomes unresolved")
                        self.assertEqual(sum(b["n"] for b in stats["buckets"]), stats["resolved_n"])
                        self.assertEqual(len(stats["buckets"]), 4)
                        self.assertEqual(stats["directional_n"], stats["directional_hits"] + stats["directional_misses"])
                        if stats["spearman"] is not None:
                            self.assertGreaterEqual(stats["spearman"], -1.0)
                            self.assertLessEqual(stats["spearman"], 1.0)
                            self.assertEqual(stats["spearman_n"], stats["resolved_n"])
                        self.assertGreaterEqual(stats["directional_n"], 0)
                        self.assertLessEqual(stats["directional_n"], stats["resolved_n"])

                ablation = ev["ablation"]
                self.assertTrue(ablation["offline_research_only"])
                self.assertFalse(ablation["live_weights_renormalized"])
                self.assertIn("research", ablation["description"].lower())
                self.assertEqual(set(ablation["models"]), {CID_COMP})  # baseline has one factor
                comp_ab = ablation["models"][CID_COMP]
                self.assertEqual(set(comp_ab), {"gold_momentum", "synthetic_usd", "silver_confirmation"})
                expected_remaining = {"gold_momentum": 0.4, "synthetic_usd": 0.75, "silver_confirmation": 0.85}
                for omitted, per_h in comp_ab.items():
                    self.assertEqual(set(per_h), {"15", "30", "60"})
                    for h, stats in per_h.items():
                        self.assertEqual(stats["omitted_factor"], omitted)
                        self.assertAlmostEqual(stats["remaining_weight_sum"], expected_remaining[omitted], places=8)
                        self.assertLessEqual(stats["resolved_n"], 300)
                        self.assertEqual(sum(b["n"] for b in stats["buckets"]), stats["resolved_n"])

                # Second call is idempotent after resolution/freeze.
                ev2 = compute_evidence(conn, self.configs, now=now + timedelta(minutes=1), resolve=True)
                for cid in ev["models"]:
                    for h in ("15", "30", "60"):
                        a = ev["models"][cid]["horizons"][h]
                        b = ev2["models"][cid]["horizons"][h]
                        for key in ("scored_n", "resolved_n", "pending_n", "unresolved_n", "directional_hits", "directional_misses", "mean_forward_return", "spearman"):
                            self.assertEqual(a[key], b[key], f"{cid} {h} {key} changed on re-run")

                md = render_evidence_markdown(ev)
                self.assertIn("# GSI Step 0A — Exploratory Evidence Summary", md)
                self.assertIn("SIMULATED", md)
                self.assertIn("Free-Data Composite GSI", md)
                self.assertIn("Offline leave-one-factor-out ablation", md)
                self.assertIn("No predictive claim", md.replace("no predictive claim", "No predictive claim"))
                self.assertIn("not statistically independent", md)
            finally:
                conn.close()

    def test_future_snapshot_excluded_from_evidence_and_ablation(self):
        # OutcomeTestBase-style live store with 160 cycles ending at BASE_END.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(Path(tmp) / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
            try:
                for cyc in make_cycles(160, start=T0, vary=True):
                    db.insert_raw_cycle(conn, cyc, source="test")
                conn.commit()
                pipeline.rebuild_state(conn, self.configs, now=BASE_END)
                before = compute_evidence(conn, self.configs, now=BASE_END, resolve=False)
                self.assertEqual(before["models"][CID_COMP]["horizons"]["15"]["scored_n"], 10)
                future_ts = BASE_END + timedelta(hours=2)
                future_cid, summary = append_future_snapshot(conn, future_ts)
                self.assertEqual(summary, {"snapshots_written": 1, "outcomes_cleared": 0})
                after = compute_evidence(conn, self.configs, now=BASE_END, resolve=False)
                self.assertEqual(after["models"], before["models"])
                self.assertEqual(after["ablation"], before["ablation"])
                later = compute_evidence(conn, self.configs, now=future_ts, resolve=False)
                self.assertEqual(later["models"][CID_COMP]["horizons"]["15"]["scored_n"], 11)
            finally:
                conn.close()

    def test_live_mode_evidence_has_no_simulated_banner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "runtime" / "live.sqlite3"
            conn = db.connect(db_path, mode=db.MODE_LIVE)
            try:
                cycles = make_cycles(160, start=T0, vary=True)
                for cyc in cycles:
                    db.insert_raw_cycle(conn, cyc, source="test")
                conn.commit()
                pipeline.rebuild_state(conn, self.configs, now=BASE_END)
                ev = compute_evidence(conn, self.configs, now=BASE_END + timedelta(hours=2), resolve=True)
                self.assertEqual(ev["mode"], "LIVE")
                self.assertFalse(ev["simulated"])
                self.assertFalse(any("SIMULATED DATA" in w for w in ev["warnings"]))
                self.assertEqual(ev["models"][CID_COMP]["horizons"]["15"]["scored_n"], 10)
                # No future ticks exist at all -> every outcome eventually unresolved.
                for h in ("15", "30", "60"):
                    stats = ev["models"][CID_COMP]["horizons"][h]
                    self.assertEqual(stats["resolved_n"], 0)
                    self.assertEqual(stats["unresolved_n"], 10)
                    self.assertIsNone(stats["directional_agreement"])
                    self.assertIsNone(stats["spearman"])
                for omitted, per_h in ev["ablation"]["models"][CID_COMP].items():
                    for h, stats in per_h.items():
                        self.assertEqual(stats["resolved_n"], 0)
                        self.assertIsNone(stats["mean_forward_return"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
