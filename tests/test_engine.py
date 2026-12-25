import copy
import math
import unittest
from datetime import datetime, timedelta, timezone

from tests.helpers import ROOT, entry_gold, make_cycle, make_cycles  # noqa: F401

from gsi.config import load_configs
from gsi.engine import evaluate_all, normalize_cycles, validate_snapshot_invariants, warmup_diagnostics
from gsi.timeutil import format_utc

UTC = timezone.utc
T0 = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)  # 09:00 EST -> overlap session


def all_snapshots(evals, configs):
    out = []
    for cfg in configs:
        out.extend(evals[cfg["config_id"]])
    return out


class TestEngineNormalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")
        cls.by_id = {c["config_id"]: c for c in cls.configs}
        cls.cycles = make_cycles(165, start=T0, vary=True)
        cls.normalized = normalize_cycles(
            [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cls.cycles)]
        )
        cls.evals = evaluate_all(
            [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cls.cycles)],
            cls.configs,
        )
        cls.comp = cls.evals["gsi-free-composite@0.1.0"]
        cls.base = cls.evals["gsi-momentum-baseline@0.1.0"]

    def test_normalization_shape(self):
        self.assertEqual(len(self.normalized), 165)
        n0 = self.normalized[0]
        self.assertEqual(n0["as_of"], "2026-12-23T14:00:00.000000Z")
        self.assertTrue(n0["all_known_endpoints_ok"])
        self.assertIn("gold_usd", n0["assets"])
        self.assertIn("silver_usd", n0["assets"])
        self.assertIn("synthetic_usd_index", n0["assets"])
        self.assertIn("Synthetic USD basket", n0["assets"]["synthetic_usd_index"]["note"])
        self.assertEqual(n0["assets"]["gold_usd"]["value"], entry_gold(self.cycles[0]))
        self.assertAlmostEqual(n0["assets"]["gold_usd"]["source_age_seconds"], 2.0, places=6)

    def test_warmup_requires_30_prior_samples(self):
        # 60m warm-up for 15-60m returns: first raw valid sample at i=120.
        # It needs 30 strictly-prior valid samples -> first score at i=150.
        for snaps in (self.comp, self.base):
            for i in range(150):
                self.assertFalse(snaps[i]["evaluated"], f"index {i} should not be evaluated yet")
                self.assertTrue(snaps[i]["suppressed"])
                self.assertIsNone(snaps[i]["raw_gsi"])
                self.assertIsNone(snaps[i]["smoothed_gsi"])
                codes = {r["code"] for r in snaps[i]["suppression_reasons"]}
                self.assertTrue(codes, f"index {i} suppressed without disclosed reasons")
                if i < 120:
                    # Before the 60-minute window fills: anchors are unavailable.
                    self.assertIn("anchor_unavailable", codes)
                else:
                    # Anchors exist, but fewer than 30 strictly-prior samples.
                    self.assertIn("insufficient_baseline", codes)
            self.assertTrue(snaps[150]["evaluated"], "index 150 should be first valid score")
            self.assertEqual(snaps[150]["session"]["name"], "overlap")
        # Confirm the count at the boundary.
        g = next(f for f in self.comp[149]["factors"] if f["id"] == "gold_momentum")
        s = next(x for x in g["subfeatures"] if x["id"] == "gold_ret_15_60m")
        self.assertEqual(s["baseline_n"], 29)
        self.assertEqual(s["baseline_required"], 30)
        # Once all features are ready, every later cycle in this dataset scores.
        for i in range(150, 165):
            self.assertTrue(self.comp[i]["evaluated"], f"composite {i}")
            self.assertTrue(self.base[i]["evaluated"], f"baseline {i}")

    def test_baseline_rolls_continuously_across_session_boundaries(self):
        # 2026-12-23 20:30Z = 15:30 EST (new_york bucket). The coarse session
        # changes to off_hours at 17:00 EST = 22:00Z, which is cycle 180.
        start = datetime(2026, 12, 23, 20, 30, tzinfo=UTC)
        cycles = make_cycles(220, start=start, vary=True)
        rows = [
            {
                "id": i + 1,
                "received_at": c["cycle_received_at"],
                "completed_at": c["cycle_completed_at"],
                "payload": c,
            }
            for i, c in enumerate(cycles)
        ]
        evals = evaluate_all(rows, self.configs)
        for cid in ("gsi-free-composite@0.1.0", "gsi-momentum-baseline@0.1.0"):
            snaps = evals[cid]
            self.assertEqual(snaps[150]["session"]["name"], "new_york", cid)
            self.assertEqual(snaps[180]["session"]["name"], "off_hours", cid)
            # Old same-session baselines went empty at cycle 180 and needed
            # 15 minutes to refill. Continuous pooling must score every cycle
            # from warm-up completion straight through the session boundary.
            for i in range(150, 220):
                self.assertTrue(snaps[i]["evaluated"], f"{cid} index {i}")
                self.assertNotIn(
                    "insufficient_baseline",
                    {r["code"] for r in snaps[i]["suppression_reasons"]},
                    f"{cid} index {i}",
                )
            boundary = snaps[180]
            self.assertFalse(boundary["normalization_policy"]["same_session_class"])
            self.assertTrue(boundary["smoothing"]["applied"])
            self.assertFalse(boundary["smoothing"]["reset"])
            self.assertAlmostEqual(boundary["smoothing"]["delta_seconds"], 30.0)
            gold = next(f for f in boundary["factors"] if f["id"] == "gold_momentum")
            for sub in gold["subfeatures"]:
                self.assertEqual(sub["baseline_scope"], "all_sessions")
                self.assertEqual(sub["baseline_n"], 30)
                self.assertEqual(sub["baseline_session"], "off_hours")

    def test_snapshot_invariants_and_formula(self):
        self.assertEqual(validate_snapshot_invariants(all_snapshots(self.evals, self.configs)), [])
        for snap in self.comp[150:]:
            factors = snap["factors"]
            self.assertEqual([f["id"] for f in factors], ["gold_momentum", "synthetic_usd", "silver_confirmation"])
            self.assertAlmostEqual(sum(f["weight"] for f in factors), 1.0, places=12)
            contribs = [f["weighted_contribution_points"] for f in factors]
            self.assertAlmostEqual(sum(contribs), snap["raw_gsi"] - 50.0, places=5)
            self.assertGreaterEqual(snap["raw_gsi"], 0.0)
            self.assertLessEqual(snap["raw_gsi"], 100.0)
            for f in factors:
                self.assertEqual(f["status"], "OK")
                self.assertGreaterEqual(f["F"], -1.0)
                self.assertLessEqual(f["F"], 1.0)
                self.assertAlmostEqual(f["factor_reading"], 50.0 + 50.0 * f["F"], places=5)
                self.assertAlmostEqual(f["weighted_contribution_points"], 50.0 * f["weight"] * f["F"], places=5)
                # Factor signal is direction * weighted sum of subfeature clipped signals.
                sub_signal = sum(s["internal_weight"] * s["f"] for s in f["subfeatures"])
                self.assertAlmostEqual(f["F"], max(-1.0, min(1.0, f["direction"] * sub_signal)), places=6)

    def test_subfeature_normalization_formula_and_clipping(self):
        floor_seen = 0
        for snap in self.base[150:]:
            for factor in snap["factors"]:
                for s in factor["subfeatures"]:
                    self.assertEqual(s["status"], "OK")
                    self.assertGreaterEqual(s["baseline_n"], 30)
                    self.assertLessEqual(s["baseline_n"], 30)
                    self.assertEqual(s["baseline_session"], "overlap")
                    self.assertEqual(s["baseline_scope"], "all_sessions")
                    self.assertGreaterEqual(s["scale_denominator"], s["scale_floor"] - 1e-15)
                    expected_denom = max(1.4826 * s["mad"], s["scale_floor"])
                    self.assertAlmostEqual(s["scale_denominator"], expected_denom, delta=1e-8)
                    self.assertEqual(s["zero_mad_fallback_used"], (1.4826 * s["mad"]) <= s["scale_floor"])
                    if s["zero_mad_fallback_used"]:
                        self.assertAlmostEqual(s["scale_denominator"], s["scale_floor"], places=12)
                        floor_seen += 1
                    # Display fields are rounded to 10 decimals; allow for that.
                    expected_z = (s["raw_return"] - s["median"]) / s["scale_denominator"]
                    self.assertAlmostEqual(s["z"], expected_z, delta=2e-6)
                    self.assertAlmostEqual(s["z_over_clip"], expected_z / 3.0, delta=2e-6)
                    expected_f = max(-1.0, min(1.0, expected_z / 3.0))
                    self.assertAlmostEqual(s["f"], expected_f, delta=2e-6)
                    if abs(expected_z) > 3.0:
                        self.assertEqual(abs(s["f"]), 1.0)
        self.assertGreater(floor_seen, 0, "expected zero-MAD/floor fallback somewhere in this fixture")

    def test_clipping_in_extreme_single_cycle(self):
        # A one-cycle +0.9% gold spike stays under the 3% sanity limit but is a
        # >3 MAD move, so the 0-5m subfeature must clip to +1 without touching
        # the cash score (raw GSI remains within [0, 100]).
        cycles = make_cycles(165, start=T0, vary=True)
        cycles[160]["endpoints"]["gold_usd"]["payload"]["price"] *= 1.009
        rows = [
            {"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c}
            for i, c in enumerate(cycles)
        ]
        evals = evaluate_all(rows, self.configs)
        snap = evals["gsi-momentum-baseline@0.1.0"][160]
        self.assertTrue(snap["evaluated"])
        sub = next(s for s in snap["factors"][0]["subfeatures"] if s["id"] == "gold_ret_0_5m")
        self.assertEqual(sub["status"], "OK")
        self.assertGreater(sub["z"], 3.0)
        self.assertGreater(sub["z_over_clip"], 1.0)
        self.assertEqual(sub["f"], 1.0)
        self.assertGreater(snap["factors"][0]["F"], 0.0)
        self.assertLessEqual(snap["factors"][0]["F"], 1.0)
        self.assertGreaterEqual(snap["raw_gsi"], 0.0)
        self.assertLessEqual(snap["raw_gsi"], 100.0)

    def test_causal_median_mad_matches_last_30_prior_samples(self):
        # Independently recompute for one subfeature and snapshot using the raw
        # feature history exposed on each snapshot (strictly prior samples only).
        idx = 160
        snap = self.base[idx]
        gold_factor = snap["factors"][0]
        sub = next(s for s in gold_factor["subfeatures"] if s["id"] == "gold_ret_15_60m")
        prior_returns = []
        for j in range(120, idx):
            ev = next(
                x for f in self.base[j]["factors"] if f["id"] == "gold_momentum" for x in f["subfeatures"] if x["id"] == "gold_ret_15_60m"
            )
            # Raw returns exist once anchors are available; baseline sufficiency
            # (status OK) only starts later and must NOT gate the sample set.
            if ev["raw_return"] is not None:
                prior_returns.append(ev["raw_return"])
        window = prior_returns[-30:]
        # Valid raw returns exist from index 120; idx 160 sees 40 prior values,
        # of which the most recent 30 (strictly before the current cycle) are used.
        self.assertEqual(len(prior_returns), 40)
        self.assertEqual(len(window), 30)
        sm = sorted(window)
        med = (sm[14] + sm[15]) / 2.0
        dev = sorted(abs(v - med) for v in window)
        mad = (dev[14] + dev[15]) / 2.0
        self.assertAlmostEqual(sub["median"], med, delta=1e-8)
        self.assertAlmostEqual(sub["mad"], mad, delta=1e-8)
        # The current sample must not have entered its own baseline.
        current_ret = sub["raw_return"]
        self.assertNotIn(current_ret, window)
        self.assertEqual(sub["baseline_n"], 30)

    def test_warmup_diagnostics(self):
        d = warmup_diagnostics(self.comp[140])
        self.assertFalse(d["ready"])
        self.assertEqual(d["factor_total"], 3)
        self.assertEqual(len(d["features"]), 9)
        d2 = warmup_diagnostics(self.comp[155])
        self.assertTrue(d2["ready"])
        self.assertEqual(d2["factor_ready"], 3)
        self.assertTrue(all(f["status"] == "OK" for f in d2["features"]))

    def test_expected_signs_in_trending_fixture(self):
        # Gold rises and silver rises strongly; USD (per-USD FX) also rises, but
        # the USD factor is applied with inverse sign. Check at an evaluated point
        # that every factor's sign follows direction times its weighted sub-signal.
        snap = self.comp[160]
        for f in snap["factors"]:
            sub_sig = sum(s["internal_weight"] * s["f"] for s in f["subfeatures"])
            if abs(sub_sig) > 1e-9:
                self.assertEqual(math.copysign(1.0, f["F"]), math.copysign(1.0, f["direction"] * sub_sig))


class TestCausalityAndNoLookahead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")

    def test_future_mutation_does_not_change_past_snapshots(self):
        cycles = make_cycles(165, start=T0, vary=True)
        rows = lambda cs: [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cs)]
        base = evaluate_all(rows(cycles), self.configs)
        mutated = copy.deepcopy(cycles)
        # Shock gold at cycle 160 and every later cycle; snapshots before 160
        # must be bit-for-bit unaffected.
        for c in mutated[160:]:
            c["endpoints"]["gold_usd"]["payload"]["price"] *= 1.02
        after = evaluate_all(rows(mutated), self.configs)
        for cid in base:
            for i in range(160):
                self.assertEqual(base[cid][i], after[cid][i], f"{cid} snapshot {i} changed when future data changed")
            self.assertNotEqual(base[cid][160], after[cid][160])

    def test_future_cycle_addition_does_not_change_existing_snapshots(self):
        cycles = make_cycles(162, start=T0, vary=True)
        rows = lambda cs: [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cs)]
        ev1 = evaluate_all(rows(cycles), self.configs)
        extra = make_cycles(165, start=T0, vary=True)[162:]
        ev2 = evaluate_all(rows(cycles + extra), self.configs)
        for cid in ev1:
            self.assertEqual(ev1[cid], ev2[cid][:162])


class TestQualitySuppression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")
        cls.cid_comp = "gsi-free-composite@0.1.0"
        cls.cid_base = "gsi-momentum-baseline@0.1.0"

    def _eval(self, cycles):
        rows = [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cycles)]
        res = evaluate_all(rows, self.configs)
        return res[self.cid_comp], res[self.cid_base]

    def _base_cycles(self, n=165):
        return make_cycles(n, start=T0, vary=True)

    def test_missing_fx_endpoint_suppresses_composite_only(self):
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["sek_per_usd"] = {"ok": False, "http_status": 503, "latency_ms": 10, "error": "HTTPError 503"}
        comp, base = self._eval(cycles)
        self.assertFalse(comp[164]["evaluated"])
        self.assertIsNone(comp[164]["raw_gsi"])
        self.assertIsNone(comp[164]["smoothed_gsi"])
        self.assertFalse(comp[164]["quality"]["quality_gate_ok"])
        codes = {r["code"] for r in comp[164]["suppression_reasons"]}
        self.assertIn("missing_endpoint", codes)
        usd = next(f for f in comp[164]["factors"] if f["id"] == "synthetic_usd")
        self.assertEqual(usd["status"], "MISSING")
        self.assertIsNone(usd["F"])
        self.assertIn("missing_observation", {r["code"] for r in usd["missing_reasons"]})
        self.assertIn("sek_per_usd", json_dump(usd["missing_reasons"]))
        # No renormalization: other factors remain visible but no raw score.
        others = [f for f in comp[164]["factors"] if f["id"] != "synthetic_usd"]
        self.assertTrue(all(f["status"] == "OK" for f in others))
        # Baseline uses only gold and is unaffected.
        self.assertTrue(base[164]["evaluated"])
        self.assertIsNotNone(base[164]["raw_gsi"])
        # Suppression does not update smoothing state.
        self.assertFalse(comp[164]["smoothing"]["applied"])
        self.assertEqual(comp[164]["smoothing"]["reason"], "score_suppressed")

    def test_missing_gold_endpoint_suppresses_both_models(self):
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["gold_usd"] = {"ok": False, "http_status": 500, "error": "boom"}
        comp, base = self._eval(cycles)
        for snaps, cid in ((comp, self.cid_comp), (base, self.cid_base)):
            self.assertFalse(snaps[164]["evaluated"], cid)
            gold = next(f for f in snaps[164]["factors"] if f["id"] == "gold_momentum")
            self.assertEqual(gold["status"], "MISSING")
            self.assertIsNone(snaps[164]["raw_gsi"])
            # The model-level missing_endpoint reason is always disclosed.
            reasons = snaps[164]["suppression_reasons"]
            self.assertIn("missing_endpoint", {r["code"] for r in reasons})
            gold = next(f for f in snaps[164]["factors"] if f["id"] == "gold_momentum")
            self.assertEqual(gold["status"], "MISSING")
            self.assertIn("missing_observation", {r["code"] for r in gold["missing_reasons"]})

    def test_invalid_price_values_rejected(self):
        for bad in (0, -5, float("nan"), None, "abc"):
            with self.subTest(bad=bad):
                cycles = self._base_cycles()
                cycles[164]["endpoints"]["gold_usd"]["payload"]["price"] = bad
                comp, base = self._eval(cycles)
                self.assertFalse(comp[164]["evaluated"])
                self.assertFalse(base[164]["evaluated"])
                self.assertIn("missing_endpoint", {r["code"] for r in base[164]["suppression_reasons"]})

    def test_stale_source_suppresses_composite_and_marks_stale(self):
        cycles = self._base_cycles()
        # Silver quote is 100s old relative to the cycle... but all endpoints in
        # a cycle share observation time; age is computed from cycle timestamp.
        t = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC) + timedelta(seconds=30 * 164)
        cycles[164]["endpoints"]["silver_usd"]["payload"]["updatedAt"] = (t - timedelta(seconds=100)).isoformat().replace("+00:00", "Z")
        comp, base = self._eval(cycles)
        self.assertFalse(comp[164]["evaluated"])
        codes = {r["code"] for r in comp[164]["suppression_reasons"]}
        self.assertIn("stale_source", codes)
        silver = next(f for f in comp[164]["factors"] if f["id"] == "silver_confirmation")
        self.assertEqual(silver["status"], "MISSING")
        self.assertTrue(base[164]["evaluated"])  # gold-only baseline unaffected

    def test_endpoint_skew_suppresses_composite_only(self):
        cycles = self._base_cycles()
        t = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC) + timedelta(seconds=30 * 164)
        # One FX endpoint lags 12s behind the others; age is fine (<90s) but
        # cross-endpoint skew exceeds 5s.
        cycles[164]["endpoints"]["jpy_per_usd"]["payload"]["updatedAt"] = (t - timedelta(seconds=14)).isoformat().replace("+00:00", "Z")
        comp, base = self._eval(cycles)
        self.assertFalse(comp[164]["evaluated"])
        codes = {r["code"] for r in comp[164]["suppression_reasons"]}
        self.assertIn("source_skew", codes)
        self.assertIn("required_set_skew_exceeded", codes)
        self.assertGreater(comp[164]["quality"]["required_set_skew_seconds"], 5.0)
        self.assertTrue(base[164]["evaluated"])  # baseline checks gold only

    def test_required_set_max_source_age_suppresses_models_even_without_skew(self):
        cycles = self._base_cycles()
        t_last = T0 + timedelta(seconds=30 * 164)
        stale_ts = format_utc(t_last - timedelta(seconds=100))
        for ep in cycles[164]["endpoints"].values():
            ep["payload"]["updatedAt"] = stale_ts
        comp, base = self._eval(cycles)
        for snaps in (comp, base):
            snap = snaps[164]
            self.assertFalse(snap["evaluated"])
            codes = {r["code"] for r in snap["suppression_reasons"]}
            self.assertIn("stale_source", codes)
            self.assertIn("required_set_stale_source", codes)
            self.assertNotIn("required_set_skew_exceeded", codes)
            self.assertEqual(snap["quality"]["required_set_skew_seconds"], 0.0)
            self.assertEqual(snap["quality"]["required_set_max_source_age_seconds"], 100.0)

    def test_future_endpoint_timestamp_rejected_and_skew_boundary_allowed(self):
        t_last = T0 + timedelta(seconds=30 * 164)
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["gold_usd"]["payload"]["updatedAt"] = format_utc(
            t_last + timedelta(seconds=30)
        )
        comp, base = self._eval(cycles)
        for snaps in (comp, base):
            self.assertFalse(snaps[164]["evaluated"])
            codes = {r["code"] for r in snaps[164]["suppression_reasons"]}
            self.assertIn("future_source_timestamp", codes)
            self.assertIn("missing_endpoint", codes)
            self.assertFalse(snaps[164]["quality"]["endpoints"]["gold_usd"]["ok"])
        # Exactly at the 5s future-skew tolerance is allowed, never scored as
        # current when a source is further ahead than the tolerance.
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["gold_usd"]["payload"]["updatedAt"] = format_utc(
            t_last + timedelta(seconds=5)
        )
        comp, base = self._eval(cycles)
        self.assertTrue(base[164]["evaluated"])
        self.assertEqual(base[164]["quality"]["endpoints"]["gold_usd"]["age_seconds"], -5.0)
        self.assertNotIn(
            "future_source_timestamp", {r["code"] for r in base[164]["suppression_reasons"]}
        )
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["gold_usd"]["payload"]["updatedAt"] = format_utc(
            t_last + timedelta(seconds=5.001)
        )
        comp, base = self._eval(cycles)
        self.assertFalse(base[164]["evaluated"])
        self.assertIn(
            "future_source_timestamp", {r["code"] for r in base[164]["suppression_reasons"]}
        )

    def test_future_cycles_dropped_by_normalize_and_evaluate_all(self):
        cycles = self._base_cycles()
        rows = [
            {"id": i + 1, "received_at": c["cycle_received_at"],
             "completed_at": c["cycle_completed_at"], "payload": c}
            for i, c in enumerate(cycles)
        ]
        # Cycle 101 is at T0 + 30*100. Five seconds ahead is within tolerance;
        # one millisecond beyond the tolerance is excluded.
        at_tolerance = T0 + timedelta(seconds=30 * 100 - 5)
        self.assertEqual(len(normalize_cycles(rows, now=at_tolerance)), 101)
        beyond = at_tolerance - timedelta(seconds=0.001)
        normalized = normalize_cycles(rows, now=beyond)
        self.assertEqual(len(normalized), 100)
        self.assertEqual(normalized[-1]["as_of"], format_utc(T0 + timedelta(seconds=30 * 99)))

        evals = evaluate_all(rows, self.configs, now=at_tolerance)
        for cid in (self.cid_comp, self.cid_base):
            self.assertEqual(len(evals[cid]), 101, cid)
            self.assertEqual(evals[cid][-1]["as_of"], format_utc(T0 + timedelta(seconds=30 * 100)), cid)

    def test_sanity_threshold_suppression(self):
        cycles = self._base_cycles()
        cycles[164]["endpoints"]["gold_usd"]["payload"]["price"] *= 1.08  # > 3% 0-5m and >6% 15-60m
        comp, base = self._eval(cycles)
        for snaps in (comp, base):
            self.assertFalse(snaps[164]["evaluated"])
            gold = next(f for f in snaps[164]["factors"] if f["id"] == "gold_momentum")
            self.assertEqual(gold["status"], "MISSING")
            self.assertIn("sanity_threshold_exceeded", {r["code"] for r in gold["missing_reasons"]})

    def test_zero_mad_floor_fallback(self):
        # Pure geometric trends produce nearly constant raw returns; MAD falls
        # below floors and the denominator becomes the feature scale floor.
        cycles = make_cycles(156, start=T0, vary=False, fx_steps={k: 0.0 for k in ("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd")})
        comp, base = self._eval(cycles)
        self.assertTrue(base[150]["evaluated"])
        for snap in (base[150], comp[150]):
            for factor in snap["factors"]:
                for s in factor["subfeatures"]:
                    if s["status"] != "OK":
                        continue
                    self.assertTrue(s["zero_mad_fallback_used"], f"{s['id']} should use floor fallback")
                    self.assertAlmostEqual(s["scale_denominator"], s["scale_floor"], places=12)
                    self.assertLessEqual(s["robust_scale_1_4826"], s["scale_floor"])
        # With zero FX variation the synthetic USD signal is exactly neutral.
        usd = next(f for f in comp[150]["factors"] if f["id"] == "synthetic_usd")
        self.assertEqual(usd["status"], "OK")
        self.assertAlmostEqual(usd["F"], 0.0, places=9)
        self.assertAlmostEqual(usd["weighted_contribution_points"], 0.0, places=9)

    def test_boundary_reachability_with_full_clip(self):
        # Confidence check on the contract: if all F_i = +1 -> raw GSI 100 and
        # all F_i = -1 -> 0. Use the engine's factor outputs on extreme synthetic
        # signals only through arithmetic (not by fabricating market data).
        weights = [0.6, 0.25, 0.15]
        self.assertAlmostEqual(50.0 + 50.0 * sum(weights), 100.0)
        self.assertAlmostEqual(50.0 + 50.0 * sum(-w for w in weights), 0.0)


class TestGapsAndSmoothing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")
        cls.cid = "gsi-momentum-baseline@0.1.0"

    def _eval_base(self, cycles):
        rows = [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cycles)]
        return evaluate_all(rows, self.configs)[self.cid]

    def _find(self, snaps, when):
        target = f"{when.strftime('%Y-%m-%dT%H:%M:%S')}.000000Z"
        for s in snaps:
            if s["as_of"] == target:
                return s
        raise AssertionError(f"no snapshot at {target}")

    def test_gap_inside_window_marks_subfeature_missing(self):
        cycles = make_cycles(165, start=T0, vary=True)
        # Drop 5 cycles at indices 100..104 -> 180s observation gap.
        del cycles[100:105]
        snaps = self._eval_base(cycles)
        last = snaps[-1]
        gold = next(f for f in last["factors"] if f["id"] == "gold_momentum")
        s1560 = next(s for s in gold["subfeatures"] if s["id"] == "gold_ret_15_60m")
        self.assertEqual(s1560["status"], "MISSING")
        self.assertEqual(s1560["reason"]["code"], "gap_exceeded")
        self.assertIsNone(s1560["raw_return"])
        self.assertFalse(last["evaluated"])
        # 0-5m subfeature stays available (its window is after the gap).
        s05 = next(s for s in gold["subfeatures"] if s["id"] == "gold_ret_0_5m")
        self.assertEqual(s05["status"], "OK")

    def test_anchor_lag_over_90s_marks_missing(self):
        cycles = make_cycles(165, start=T0, vary=True)
        # Remove indices 132..135 (15:06:00..15:07:30). At idx145 (15:12:30),
        # the 0-5m end anchor cutoff 15:07:30 finds the latest kept tick at
        # 15:05:30 -> 120s lag > 90s.
        del cycles[132:136]
        snaps = self._eval_base(cycles)
        snap = self._find(snaps, T0 + timedelta(seconds=30 * 145))
        gold = next(f for f in snap["factors"] if f["id"] == "gold_momentum")
        s05 = next(s for s in gold["subfeatures"] if s["id"] == "gold_ret_0_5m")
        self.assertEqual(s05["status"], "MISSING")
        self.assertEqual(s05["reason"]["code"], "anchor_too_old")

    def test_smoothing_seed_and_irregular_alpha(self):
        cycles = make_cycles(165, start=T0, vary=True)
        snaps = self._eval_base(cycles)
        first = snaps[150]
        self.assertTrue(first["evaluated"])
        self.assertEqual(first["smoothing"]["reason"], "first_valid_score")
        self.assertFalse(first["smoothing"]["applied"])
        self.assertFalse(first["smoothing"]["reset"])
        self.assertEqual(first["smoothed_gsi"], first["raw_gsi"])
        for i in range(151, 165):
            s = snaps[i]
            prev = snaps[i - 1]
            self.assertTrue(s["evaluated"])
            alpha = 1.0 - 2.0 ** (-(30.0 / 60.0) / 5.0)
            self.assertAlmostEqual(s["smoothing"]["alpha"], alpha, places=9)
            expected = (1.0 - alpha) * prev["smoothed_gsi"] + alpha * s["raw_gsi"]
            self.assertAlmostEqual(s["smoothed_gsi"], expected, places=6)
            self.assertAlmostEqual(s["smoothing"]["previous_smoothed_gsi"], prev["smoothed_gsi"], places=7)
            self.assertAlmostEqual(s["smoothing"]["delta_seconds"], 30.0)
            self.assertTrue(s["smoothing"]["applied"])

    def test_suppressed_snapshot_does_not_update_smoothing_state(self):
        cycles = make_cycles(165, start=T0, vary=True)
        # Corrupt one cycle with a missing silver endpoint: composite suppressed
        # at idx160, resumes at idx161 using idx159 smoothed + delta 60s.
        cycles[160]["endpoints"]["silver_usd"] = {"ok": False, "error": "missing"}
        rows = [{"id": i + 1, "received_at": c["cycle_received_at"], "completed_at": c["cycle_completed_at"], "payload": c} for i, c in enumerate(cycles)]
        snaps = evaluate_all(rows, self.configs)["gsi-free-composite@0.1.0"]
        self.assertFalse(snaps[160]["evaluated"])
        self.assertIsNone(snaps[160]["smoothed_gsi"])
        self.assertEqual(snaps[160]["smoothing"]["reason"], "score_suppressed")
        resumed = snaps[161]
        self.assertTrue(resumed["evaluated"])
        delta = 60.0
        alpha = 1.0 - 2.0 ** (-(delta / 60.0) / 5.0)
        self.assertAlmostEqual(resumed["smoothing"]["delta_seconds"], delta)
        self.assertAlmostEqual(resumed["smoothing"]["alpha"], alpha, places=9)
        self.assertAlmostEqual(resumed["smoothing"]["previous_smoothed_gsi"], snaps[159]["smoothed_gsi"], places=7)
        expected = (1.0 - alpha) * snaps[159]["smoothed_gsi"] + alpha * resumed["raw_gsi"]
        self.assertAlmostEqual(resumed["smoothed_gsi"], expected, places=6)

    def test_gap_over_15_min_resets_smoothing_after_resume(self):
        cycles = make_cycles(165, start=T0, vary=True)
        # Resume at 15:40:00Z and run 70 minutes so fresh 60m anchors exist at 16:40.
        resume_start = T0 + timedelta(minutes=100)  # 15:40:00Z
        resumed = make_cycles(140, start=resume_start, vary=True)
        # Rebuild series state as if prices continued from the gap.
        snap_series = self._eval_base(cycles + resumed)
        # Last valid pre-gap score:
        pre = self._find(snap_series, T0 + timedelta(seconds=30 * 164))
        self.assertTrue(pre["evaluated"])
        # First cycle at 15:40 is suppressed (no fresh anchors).
        at_resume = self._find(snap_series, resume_start)
        self.assertFalse(at_resume["evaluated"])
        self.assertEqual(at_resume["smoothing"]["reason"], "score_suppressed")
        # At resume+60m = 16:40:00 all anchors are fresh; last smoothed state is
        # 78 minutes old -> reset to raw.
        after = self._find(snap_series, resume_start + timedelta(minutes=60))
        self.assertTrue(after["evaluated"], "expected valid score once 60m of post-gap ticks exist")
        self.assertTrue(after["smoothing"]["reset"])
        self.assertFalse(after["smoothing"]["applied"])
        self.assertEqual(after["smoothing"]["reason"], "gap_exceeded_reset")
        self.assertEqual(after["smoothed_gsi"], after["raw_gsi"])
        self.assertAlmostEqual(after["smoothing"]["previous_smoothed_gsi"], pre["smoothed_gsi"], places=7)


def json_dump(obj):
    import json
    return json.dumps(obj)


if __name__ == "__main__":
    unittest.main()
