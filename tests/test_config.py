import copy
import json
import unittest
from pathlib import Path

from tests.helpers import ROOT

from gsi.config import ConfigError, load_config, load_configs, public_config, validate_config


class TestProjectConfigs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")
        cls.by_id = {c["config_id"]: c for c in cls.configs}

    def test_two_versioned_configs_present_and_distinct(self):
        self.assertEqual(
            sorted(self.by_id),
            ["gsi-free-composite@0.1.0", "gsi-momentum-baseline@0.1.0"],
        )
        hashes = {c["_sha256"] for c in self.configs}
        self.assertEqual(len(hashes), 2)
        for cfg in self.configs:
            self.assertEqual(len(cfg["_sha256"]), 64)
            self.assertEqual(cfg["config_id"], f"{cfg['model_id']}@{cfg['model_version']}")
            self.assertEqual(cfg["status"], "PROVISIONAL_RESEARCH_NOT_V1")
            self.assertEqual(cfg["score"]["neutral"], 50.0)
            self.assertEqual(cfg["score"]["span"], 50.0)
            self.assertEqual(cfg["score"]["clip_z"], 3.0)
            self.assertEqual(cfg["normalization"]["baseline_samples"], 30)
            self.assertEqual(cfg["normalization"]["min_baseline_samples"], 30)
            self.assertEqual(cfg["normalization"]["max_baseline_samples"], 30)
            self.assertEqual(cfg["normalization"]["lookback_days"], 60)
            self.assertFalse(cfg["normalization"]["same_session_class"])
            self.assertTrue(cfg["normalization"]["strictly_prior"])
            self.assertEqual(cfg["smoothing"]["half_life_minutes"], 5.0)
            self.assertEqual(cfg["smoothing"]["reset_gap_minutes"], 15.0)
            self.assertEqual(cfg["quality"]["max_source_age_seconds"], 90)
            self.assertEqual(cfg["quality"]["max_cross_endpoint_skew_seconds"], 5)
            self.assertEqual(cfg["quality"]["anchor_max_lag_seconds"], 90)
            self.assertEqual(cfg["quality"]["max_gap_seconds"], 120)
            self.assertEqual(cfg["evidence"]["horizons_minutes"], [15, 30, 60])
            self.assertEqual(cfg["evidence"]["resolution_tolerance_seconds"], 90)
            self.assertAlmostEqual(sum(f["weight"] for f in cfg["factors"]), 1.0, places=12)
            for factor in cfg["factors"]:
                self.assertAlmostEqual(sum(s["internal_weight"] for s in factor["subfeatures"]), 1.0, places=12)

    def test_composite_weights_and_exclusions(self):
        cfg = self.by_id["gsi-free-composite@0.1.0"]
        weights = {f["id"]: (f["weight"], f["direction"]) for f in cfg["factors"]}
        self.assertEqual(
            weights,
            {"gold_momentum": (0.6, 1), "synthetic_usd": (0.25, -1), "silver_confirmation": (0.15, 1)},
        )
        excluded_ids = [e["id"] for e in cfg["excluded_factors"]]
        self.assertEqual(excluded_ids, ["order_flow", "treasury_yields_live", "safe_haven"])
        for e in cfg["excluded_factors"]:
            self.assertTrue(e["reason"])
        # Excluded factors carry no weight.
        self.assertNotIn("order_flow", [f["id"] for f in cfg["factors"]])

    def test_baseline_is_gold_only(self):
        cfg = self.by_id["gsi-momentum-baseline@0.1.0"]
        self.assertEqual(len(cfg["factors"]), 1)
        f = cfg["factors"][0]
        self.assertEqual(f["id"], "gold_momentum")
        self.assertEqual(f["weight"], 1.0)
        self.assertEqual(f["direction"], 1)
        self.assertEqual(f["asset"], "gold_usd")
        self.assertEqual(f["required_endpoints"], ["gold_usd"])

    def test_internal_weights_floors_and_sanity(self):
        cfg = self.by_id["gsi-free-composite@0.1.0"]
        got = {
            f["id"]: {
                s["interval_minutes_ago"][0]: (s["internal_weight"], s["scale_floor"], s["sanity_max_abs_return"])
                for s in f["subfeatures"]
            }
            for f in cfg["factors"]
        }
        self.assertEqual(got["gold_momentum"], {0.0: (0.4, 0.0002, 0.03), 5.0: (0.35, 0.0003, 0.04), 15.0: (0.25, 0.0005, 0.06)})
        self.assertEqual(got["synthetic_usd"], {0.0: (0.4, 0.0001, 0.02), 5.0: (0.35, 0.00015, 0.03), 15.0: (0.25, 0.00025, 0.04)})
        self.assertEqual(got["silver_confirmation"], {0.0: (0.35, 0.0004, 0.05), 5.0: (0.35, 0.0005, 0.07), 15.0: (0.3, 0.0008, 0.1)})

    def test_public_config_exposes_hash_and_no_private_keys(self):
        pub = public_config(self.by_id["gsi-free-composite@0.1.0"])
        self.assertEqual(pub["config_sha256"], self.by_id["gsi-free-composite@0.1.0"]["_sha256"])
        self.assertEqual(pub["source_file"], "gsi-free-composite@0.1.0.json")
        self.assertFalse(any(k.startswith("_") for k in pub))

    def test_hash_is_canonical_and_independent_of_file_formatting(self):
        raw_path = ROOT / "configs" / "gsi-free-composite@0.1.0.json"
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        cfg = load_config(raw_path)
        reformatted = json.dumps(raw, indent=8, sort_keys=True)
        self.assertEqual(
            __import__("hashlib").sha256(json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest(),
            cfg["_sha256"],
        )
        self.assertTrue(len(reformatted) > 0)


class TestConfigValidation(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads((ROOT / "configs" / "gsi-free-composite@0.1.0.json").read_text(encoding="utf-8"))
        self.baseline = json.loads((ROOT / "configs" / "gsi-momentum-baseline@0.1.0.json").read_text(encoding="utf-8"))

    def assertInvalid(self, raw, needle):
        with self.assertRaises(ConfigError) as ctx:
            validate_config(raw, source="test.json")
        self.assertIn(needle, str(ctx.exception))

    def test_valid_raw_configs_accepted(self):
        validate_config(copy.deepcopy(self.raw), "composite")
        validate_config(copy.deepcopy(self.baseline), "baseline")
        for session_scoped in (True, False):
            raw = copy.deepcopy(self.raw)
            raw["normalization"]["same_session_class"] = session_scoped
            validate_config(raw, "composite")

    def test_weights_must_sum_to_one(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["weight"] = 0.5
        self.assertInvalid(raw, "factor weights sum")

    def test_internal_weights_must_sum_to_one(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][0]["internal_weight"] = 0.5
        self.assertInvalid(raw, "internal weights sum")

    def test_config_id_must_match_model_and_version(self):
        raw = copy.deepcopy(self.raw)
        raw["config_id"] = "wrong@0.1.0"
        self.assertInvalid(raw, "config_id must equal")

    def test_duplicate_factor_and_subfeature_ids_rejected(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][1]["id"] = raw["factors"][0]["id"]
        self.assertInvalid(raw, "duplicate factor id")
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][1]["id"] = raw["factors"][0]["subfeatures"][0]["id"]
        self.assertInvalid(raw, "duplicate subfeature id")

    def test_non_contiguous_or_unsorted_intervals_rejected(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][1]["interval_minutes_ago"] = [6, 15]
        self.assertInvalid(raw, "contiguous")
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][0]["interval_minutes_ago"] = [1, 5]
        self.assertInvalid(raw, "first subfeature interval must start at 0")
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][2]["interval_minutes_ago"] = [60, 15]
        self.assertInvalid(raw, "start < end")

    def test_required_endpoints_must_match_asset(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["required_endpoints"] = ["gold_usd", "silver_usd"]
        self.assertInvalid(raw, "required_endpoints must match")
        raw = copy.deepcopy(self.baseline)
        raw["factors"][0]["required_endpoints"] = ["gold_usd", "silver_usd"]
        self.assertInvalid(raw, "required_endpoints must match")

    def test_direction_must_be_plus_or_minus_one(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][1]["direction"] = 0
        self.assertInvalid(raw, "direction must be -1 or 1")

    def test_policy_fields_are_enforced(self):
        mutations = [
            ("score", "aggregation", "weighted_average", "aggregation"),
            ("score", "missing_factor_policy", "renormalize", "missing_factor_policy"),
            ("score", "missing_subfeature_policy", "neutral_fill", "missing_subfeature_policy"),
            ("normalization", "strictly_prior", False, "strictly_prior"),
            ("normalization", "same_session_class", "yes", "must be a boolean"),
            ("normalization", "zero_mad_fallback", "zero", "zero_mad_fallback"),
            ("normalization", "mad_consistency_constant", 1.0, "mad_consistency_constant"),
            ("normalization", "baseline_samples", 29, "baseline_samples"),
        ]
        for section, key, value, needle in mutations:
            with self.subTest(section=section, key=key):
                raw = copy.deepcopy(self.raw)
                raw[section][key] = value
                self.assertInvalid(raw, needle)

    def test_missing_or_negative_numeric_parameters_rejected(self):
        for section, key, value in [
            ("score", "clip_z", 0),
            ("normalization", "lookback_days", 0),
            ("normalization", "min_baseline_samples", 0),
            ("smoothing", "half_life_minutes", -1),
            ("quality", "max_source_age_seconds", 0),
            ("quality", "max_gap_seconds", -5),
            ("evidence", "resolution_tolerance_seconds", 0),
        ]:
            with self.subTest(key=key):
                raw = copy.deepcopy(self.raw)
                raw[section][key] = value
                self.assertInvalid(raw, key)

    def test_evidence_horizons_positive_nonempty(self):
        raw = copy.deepcopy(self.raw)
        raw["evidence"]["horizons_minutes"] = []
        self.assertInvalid(raw, "horizons_minutes")
        raw = copy.deepcopy(self.raw)
        raw["evidence"]["horizons_minutes"] = [15, 0, 60]
        self.assertInvalid(raw, "horizons_minutes")
        raw = copy.deepcopy(self.raw)
        raw["evidence"]["forward_return"] = "log"
        self.assertInvalid(raw, "forward_return")

    def test_scale_floor_and_sanity_must_be_positive(self):
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][0]["scale_floor"] = 0
        self.assertInvalid(raw, "scale_floor must be positive")
        raw = copy.deepcopy(self.raw)
        raw["factors"][0]["subfeatures"][0]["sanity_max_abs_return"] = -0.1
        self.assertInvalid(raw, "sanity_max_abs_return must be positive")

    def test_excluded_factors_require_reasons(self):
        raw = copy.deepcopy(self.raw)
        raw["excluded_factors"][0]["reason"] = ""
        self.assertInvalid(raw, "excluded factor needs id, label and reason")

    def test_load_config_rejects_malformed_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)


if __name__ == "__main__":
    unittest.main()
