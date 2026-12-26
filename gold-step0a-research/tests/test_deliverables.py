"""Deliverable, gate, ledger, manifest and archive consistency tests."""
from __future__ import annotations

import csv
import hashlib
import json
import unittest
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
TABLES = OUT / "tables"
CHARTS = OUT / "charts"
MANIFEST = ROOT / "data-sources" / "historical-input-manifest.json"
ZIP_PATH = ROOT / "gold-step0a-research-deliverables.zip"
ZIP_SHA = ROOT / "gold-step0a-research-deliverables.sha256"
ZIP_PREFIX = "gold-step0a-research/"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def read_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def gate_codes(text: str):
    return {part.split("_", 1)[0] for part in text.split(";") if part}


class RequiredFilesTests(unittest.TestCase):
    def test_required_deliverables_exist(self):
        required = [
            "README.md", "ROADMAP.md",
            "reports/2026-12-25-gold-historical-data-audit.md",
            "reports/2026-12-25-gold-momentum-research.md",
            "specifications/GSI-gold-momentum-candidate.md",
            "data-sources/historical-recorder-data-dictionary.md",
            "data-sources/historical-input-manifest.json",
            "scripts/research_common.py", "scripts/research_lib.py",
            "scripts/research_features.py", "scripts/gsi_proxy.py",
            "scripts/audit_input.py", "scripts/build_bars.py", "scripts/quality_report.py",
            "scripts/compare_sources.py", "scripts/study_ab.py", "scripts/study_cd.py",
            "scripts/study_ef.py", "scripts/study_gh.py", "scripts/study_ij.py",
            "scripts/study_k.py", "scripts/study_l.py", "scripts/make_charts.py",
            "scripts/make_manifest.py", "scripts/package_deliverables.py",
            "tests/test_data_integrity.py", "tests/test_methods.py",
            "tests/test_features_and_proxy.py", "tests/test_deliverables.py",
            "out/results_ab.json", "out/results_cd.json", "out/results_ef.json",
            "out/results_gh.json", "out/results_ij.json", "out/results_l.json",
            "out/audit_tick50.json", "out/bars_meta.json", "out/quality_summary.json",
            "out/source_comparison.json", "out/feature_dictionary.json", "out/gsi_proxy_meta.json",
            "out/tables/L_candidate_gates.csv", "out/tables/L_multiple_testing_ledger.csv",
        ]
        for rel in required:
            with self.subTest(rel=rel):
                p = ROOT / rel
                self.assertTrue(p.exists(), f"missing deliverable {rel}")
                self.assertGreater(p.stat().st_size, 0, rel)
        self.assertEqual(len(list(TABLES.glob("*.csv"))), 43)
        self.assertEqual(len(list(CHARTS.glob("*.svg"))), 10)

    def test_reports_and_spec_decision_language(self):
        spec = (ROOT / "specifications/GSI-gold-momentum-candidate.md").read_text(encoding="utf-8")
        research = (ROOT / "reports/2026-12-25-gold-momentum-research.md").read_text(encoding="utf-8")
        audit = (ROOT / "reports/2026-12-25-gold-historical-data-audit.md").read_text(encoding="utf-8")
        roadmap = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("NOT VALIDATED / NO-GO", spec)
        self.assertIn("0 of 13", spec)
        self.assertIn("0 GO / 13 NO-GO", research)
        self.assertIn("consumed", research)
        self.assertIn("0 GO / 13 NO-GO", roadmap)
        self.assertIn("not a git repository", roadmap)
        self.assertIn("0 GO / 13 NO-GO", readme)
        self.assertIn("50-tick bar data", audit)
        self.assertIn("not individual ticks", audit)
        self.assertIn("placeholder", audit.lower())
        for name, text in [("spec", spec), ("research", research), ("audit", audit),
                           ("roadmap", roadmap), ("readme", readme)]:
            self.assertNotIn("TODO", text, name)
            self.assertNotIn("FIXME", text, name)


class CandidateGateTests(unittest.TestCase):
    EXPECTED = {
        ("gsi_mom_smooth", "15m"): {"G5"},
        ("gsi_mom_smooth", "30m"): {"G1", "G5", "G6"},
        ("gsi_mom_smooth", "60m"): {"G1", "G6"},
        ("gsi_mom_smooth_quintile", "30m"): {"G5"},
        ("mom30_sign", "30m"): {"G5"},
        ("mom60_sign", "60m"): {"G5"},
        ("mom30_quintile", "30m"): {"G5"},
        ("mom30_highvol_sign", "30m"): {"G5"},
        ("rev30_sign", "30m"): {"G5"},
        ("breakout30_longshort", "30m"): {"G5"},
        ("breakout60_longshort", "30m"): {"G5"},
        ("breakout60_longshort", "60m"): {"G5"},
        ("failed_breakout60_short", "30m"): {"G5"},
    }

    def test_all_candidates_are_no_go_with_exact_gate_patterns(self):
        rows = read_csv(TABLES / "L_candidate_gates.csv")
        self.assertEqual(len(rows), 13)
        keys = [(r["strategy"], r["horizon"]) for r in rows]
        self.assertEqual(set(keys), set(self.EXPECTED))
        self.assertEqual(len(set(keys)), 13)
        all_gates = {"G1", "G2", "G3", "G4", "G5", "G6"}
        for r in rows:
            key = (r["strategy"], r["horizon"])
            with self.subTest(candidate=key):
                passed = gate_codes(r["gates_passed_list"])
                failed = gate_codes(r["gates_failed_list"])
                self.assertEqual(r["status"], "NO-GO")
                self.assertEqual(int(r["gates_total"]), 6)
                self.assertEqual(int(r["gates_passed"]), len(passed))
                self.assertLess(int(r["gates_passed"]), 6)
                self.assertEqual(passed, self.EXPECTED[key])
                self.assertEqual(failed, all_gates - passed)
                self.assertFalse(passed & failed)
                # G2/G3/G4 never pass for any candidate.
                self.assertFalse(passed & {"G2", "G3", "G4"})
                # Cross-check G1, G5 and G6 against the displayed numbers.
                tr = float(r["train_gross_exec_bps"])
                va = float(r["validation_gross_exec_bps"])
                ho = float(r["holdout_gross_exec_bps"])
                g1 = va > 0 and ho > 0
                self.assertEqual("G1" in passed, g1)
                trades = [int(r["trades_train"]), int(r["trades_validation"]), int(r["trades_holdout"])]
                yearly = {}
                for part in r["holdout_yearly_mean_bps"].split(";"):
                    y, v = part.split(":")
                    yearly[y] = float(v)
                self.assertEqual(sorted(yearly), ["2023", "2024", "2025", "2026"])
                pos_years = sum(1 for v in yearly.values() if v > 0)
                self.assertEqual(int(r["holdout_positive_years"]), pos_years)
                g5 = min(trades) >= 200 and pos_years >= 2
                self.assertEqual("G5" in passed, g5)
                g6 = (tr > 0 and va > 0 and ho > 0) or (tr < 0 and va < 0 and ho < 0)
                self.assertEqual("G6" in passed, g6)
                # G2 and G3 are also false in the displayed CIs/net columns.
                g2 = float(r["validation_ci_lo"]) > 0 and float(r["holdout_ci_lo"]) > 0
                self.assertFalse(g2)
                g3 = float(r["validation_net_1bp"]) > 0 and float(r["holdout_net_1bp"]) > 0
                self.assertFalse(g3)
                g4 = (float(r["validation_q_global"]) < 0.05 and
                      float(r["holdout_q_global"]) < 0.05 and
                      ((tr > 0 and va > 0 and ho > 0) or (tr < 0 and va < 0 and ho < 0)))
                self.assertFalse(g4)
                self.assertFalse(g4 and "G4" in passed)

        by_key = {(r["strategy"], r["horizon"]): r for r in rows}
        self.assertEqual(by_key[("gsi_mom_smooth", "30m")]["holdout_positive_years"], "2")
        self.assertEqual(by_key[("gsi_mom_smooth", "60m")]["holdout_positive_years"], "1")
        self.assertEqual(by_key[("gsi_mom_smooth", "15m")]["holdout_positive_years"], "4")
        self.assertEqual(by_key[("breakout60_longshort", "60m")]["validation_gross_exec_bps"], "-0.4901")

    def test_cost_sensitivity_cannot_cover_costs(self):
        rows = read_csv(TABLES / "K_cost_sensitivity.csv")
        self.assertEqual(len(rows), 39)
        gross = [float(r["gross_executable_bps"]) for r in rows]
        net1 = [float(r["net_1_0_bps"]) for r in rows]
        self.assertLessEqual(max(gross), 0.6356 + 1e-9)
        self.assertTrue(all(x < 0 for x in net1))
        self.assertAlmostEqual(max(net1), -0.3644, places=4)
        positive_half = [(r["strategy"], r["horizon"], r["split"]) for r in rows
                         if float(r["net_0_5_bps"]) > 0]
        self.assertEqual(positive_half, [("failed_breakout60_short", "30m", "holdout")])
        for r in rows:
            with self.subTest(row=(r["strategy"], r["horizon"], r["split"])):
                g = float(r["gross_executable_bps"])
                self.assertAlmostEqual(float(r["break_even_cost_bps"]), g, places=4)
                self.assertAlmostEqual(float(r["net_1_0_bps"]), g - 1.0, places=4)
                self.assertAlmostEqual(float(r["net_0_5_bps"]), g - 0.5, places=4)
                self.assertAlmostEqual(float(r["net_5_0_bps"]), g - 5.0, places=4)
        by_key = {(r["strategy"], r["horizon"], r["split"]): r for r in rows}
        v15 = by_key[("gsi_mom_smooth", "15m", "validation")]
        self.assertEqual(v15["gross_executable_bps"], "-0.0731")
        self.assertEqual(v15["ci_lo"], "-0.1436")
        self.assertEqual(v15["ci_hi"], "-0.0035")
        h30 = by_key[("gsi_mom_smooth", "30m", "holdout")]
        self.assertEqual(h30["gross_executable_bps"], "0.092")
        self.assertEqual(h30["net_1_0_bps"], "-0.908")
        self.assertGreater((OUT / "tables" / "K_equity_curves.csv").stat().st_size, 100_000)

    def test_gsi_proxy_directional_table_is_uninformative(self):
        rows = read_csv(TABLES / "G_gsi_proxy.csv")
        self.assertEqual(len(rows), 9)
        for r in rows:
            with self.subTest(split=r["split"], horizon=r["horizon"]):
                hit = float(r["hit_pct"])
                base = float(r["base_hit_pct"])
                self.assertLess(hit, 50.0)
                self.assertLess(hit, base)
                self.assertGreater(float(r["bullish_pct"]), 49.0)
                self.assertLess(float(r["bullish_pct"]), 51.5)
        by_key = {(r["split"], r["horizon"]): r for r in rows}
        v15 = by_key[("validation", "15m")]
        self.assertEqual(v15["mean_signed_bps"], "-0.0743")
        self.assertEqual(v15["ci_lo"], "-0.142")
        self.assertEqual(v15["ci_hi"], "-0.0022")
        h15 = by_key[("holdout", "15m")]
        self.assertEqual(h15["mean_signed_bps"], "0.0793")
        self.assertEqual(h15["ci_lo"], "0.0001")
        self.assertEqual(h15["hit_pct"], "49.25")
        self.assertEqual(h15["base_hit_pct"], "50.87")

    def test_global_multiple_testing_ledger_and_survivors(self):
        ledger = read_csv(TABLES / "L_multiple_testing_ledger.csv")
        self.assertEqual(len(ledger), 666)
        counts = Counter(r["split"] for r in ledger)
        self.assertEqual(counts, {"train": 222, "validation": 222, "holdout": 222})
        for split in ("train", "validation", "holdout"):
            rs = [r for r in ledger if r["split"] == split]
            self.assertEqual(len({(r["study"], r["effect"]) for r in rs}), 202)
        for split, exp_p, exp_q in (("train", 42, 25), ("validation", 27, 9), ("holdout", 35, 2)):
            rs = [r for r in ledger if r["split"] == split]
            self.assertEqual(sum(1 for r in rs if float(r["p"]) < 0.05), exp_p, split)
            self.assertEqual(sum(1 for r in rs if float(r["q_global"]) < 0.05), exp_q, split)
        surv = read_csv(TABLES / "L_global_fdr_survivors.csv")
        self.assertEqual(len(surv), 36)
        self.assertEqual(Counter(r["split"] for r in surv), {"train": 25, "validation": 9, "holdout": 2})
        holdout_surv = {(r["study"], r["effect"], r["metric"]) for r in surv if r["split"] == "holdout"}
        self.assertEqual(holdout_surv, {
            ("A", "variance_ratio_k3", "vr_minus_1"),
            ("F", "session_asia_ic_ret30_fwd30", "pearson"),
        })
        ledger_holdout_surv = {(r["study"], r["effect"], r["metric"]) for r in ledger
                               if r["split"] == "holdout" and float(r["q_global"]) < 0.05}
        self.assertEqual(ledger_holdout_surv, holdout_surv)

        repl = read_csv(TABLES / "L_replication_screen.csv")
        self.assertEqual(len(repl), 222)
        self.assertEqual(sum(1 for r in repl if r["sign_consistent"] == "True"), 51)
        sig_p = {(r["study"], r["effect"]) for r in repl if r["sig_all_three_p"] == "True"}
        self.assertEqual(sig_p, {("A", "run_continuation_after_3_down"), ("A", "variance_ratio_k3")})
        sig_q = {(r["study"], r["effect"]) for r in repl if r["sig_all_three_q_global"] == "True"}
        self.assertEqual(sig_q, {("A", "variance_ratio_k3")})

    def test_year_stability_and_tail_sensitivity(self):
        rows = read_csv(TABLES / "L_year_stability.csv")
        gsi30 = [r for r in rows if r["signal"] == "gsi_smooth_dir_exec_fwd30" and r["horizon"] == "30m"]
        self.assertEqual(len(gsi30), 14)
        pos = sorted(r["year"] for r in gsi30 if float(r["mean_signed_exec_bps"]) > 0)
        self.assertEqual(pos, ["2013", "2014", "2016", "2019", "2022", "2023", "2026"])
        for r in gsi30:
            if r["year"] in ("2023", "2024", "2025", "2026"):
                self.assertIn(r["year"], ("2023", "2024", "2025", "2026"))
        hold_by_year = {r["year"]: float(r["mean_signed_exec_bps"]) for r in gsi30
                        if r["year"] in ("2023", "2024", "2025", "2026")}
        self.assertEqual(sum(1 for v in hold_by_year.values() if v > 0), 2)
        self.assertAlmostEqual(hold_by_year["2026"], 0.5664, places=4)

        tail = read_csv(TABLES / "L_tail_sensitivity.csv")
        t = {(r["strategy"], r["horizon"], r["split"]): r for r in tail}
        g = t[("gsi_mom_smooth", "30m", "holdout")]
        self.assertEqual(g["mean_exec_bps"], "0.092")
        self.assertEqual(g["median_exec_bps"], "-0.1976")
        self.assertEqual(g["winsor_1_99_mean_bps"], "0.0449")
        self.assertEqual(g["trimmed_1_99_mean_bps"], "-0.0119")
        self.assertEqual(g["mean_ex_2026_01_30_bps"], "0.0891")
        self.assertEqual(g["n_2026_01_30"], "43")
        f = t[("failed_breakout60_short", "30m", "holdout")]
        self.assertEqual(f["mean_exec_bps"], "0.6356")
        self.assertEqual(f["median_exec_bps"], "0.4412")
        self.assertEqual(f["mean_ex_2026_01_30_bps"], "0.6471")
        self.assertEqual(f["trades"], "3107")


class ManifestAndArchiveTests(unittest.TestCase):
    def _manifest(self):
        return load_json(MANIFEST)

    def test_manifest_hashes_match_files_and_disk_inventory(self):
        m = self._manifest()
        self.assertEqual(m["manifest_version"], "1.0")
        self.assertEqual(m["deliverable_date"], "2026-12-25")
        self.assertEqual(m["classification"]["status"], "NOT VALIDATED / NO-GO")
        # Raw inputs recorded in the manifest match the verified external inputs.
        raw_expected = {
            "tick50": (438_698_340, "8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6"),
            "m5": (10_419_757, "E7A259CEC1DD7F7DEDC9E59B368047B036ACE6A195EEEC1FADA6B45EA58D6CE0"),
            "tick25": (121_716_315, "5B038F5BEB2D84FD76498411A32EB4EF8368C35BE6F30EFC96DD6E8758A7C29A"),
        }
        raws = {r["id"]: r for r in m["raw_inputs"]}
        self.assertEqual(set(raws), set(raw_expected))
        for rid, (size, sha) in raw_expected.items():
            self.assertEqual(raws[rid]["size_bytes"], size)
            self.assertEqual(raws[rid]["sha256"], sha)
            self.assertTrue(raws[rid]["read_only"])
            self.assertFalse(raws[rid]["included_in_archive"])
        # Frozen reference metadata.
        fr = m["frozen_reference"]
        self.assertEqual(fr["git_commit"], "2a44d421283aad0094b06abe7dcc73c83e4b5f9d")
        self.assertEqual(fr["branch"], "main")
        self.assertTrue(fr["clean"])
        self.assertEqual(fr["remotes"], [])
        self.assertEqual(fr["portable_zip"]["size_bytes"], 11_823_270)
        self.assertEqual(fr["portable_zip"]["sha256"],
                         "CE1C81ABA9762D7A883B3A41F8D84D693415A7EB413766C3DFDFD3C0FFFB660A")
        # Excluded heavy intermediates are listed and deliberately not archive deliverables.
        excl = {e["path"] for e in m["excluded_intermediates"]}
        self.assertEqual(excl, {"out/bars5m.csv", "out/features_5m.pkl",
                                "out/derived_features.pkl", "out/features_5m_sample.csv"})
        for e in m["excluded_intermediates"]:
            p = ROOT / e["path"]
            self.assertEqual(p.stat().st_size, e["size_bytes"])
            self.assertEqual(sha256_file(p), e["sha256"])
            self.assertFalse(e["included_in_archive"])
        listed = {}
        for group, entries in m["deliverables"].items():
            for e in entries:
                rel = e["path"]
                with self.subTest(group=group, path=rel):
                    self.assertNotIn(rel, listed)
                    p = ROOT / rel
                    self.assertTrue(p.exists(), f"manifest path missing: {rel}")
                    self.assertEqual(p.stat().st_size, e["size_bytes"], rel)
                    self.assertEqual(sha256_file(p), e["sha256"], rel)
                    listed[rel] = e
        self.assertGreater(len(listed), 60)
        # Disk inventory must equal the manifest deliverable list (excluding self/archive/sidecars/pycache).
        disk = set()
        for rel in ("README.md", "ROADMAP.md"):
            disk.add(rel)
        for pattern in ("reports/*.md", "specifications/*.md", "scripts/*.py", "tests/*.py",
                        "out/*.json", "out/*.log", "out/tables/*.csv", "out/charts/*.svg"):
            for p in ROOT.glob(pattern):
                disk.add(p.relative_to(ROOT).as_posix())
        for rel in ("data-sources/historical-recorder-data-dictionary.md",
                    "out/daily_close_comparison.csv", "out/tick50_vs_m5_close_mismatches.csv"):
            disk.add(rel)
        self.assertEqual(set(listed), disk)
        # No excluded heavy file is listed as a deliverable.
        self.assertFalse(set(listed) & excl)

    def test_archive_if_present_is_consistent_and_excludes_heavy_files(self):
        if not ZIP_PATH.exists():
            self.skipTest("archive not built yet")
        m = self._manifest()
        actual_sha = sha256_file(ZIP_PATH)
        self.assertTrue(ZIP_SHA.exists(), "archive .sha256 sidecar missing")
        lines = ZIP_SHA.read_text(encoding="utf-8").strip().splitlines()
        self.assertGreaterEqual(len(lines), 2)
        self.assertEqual(lines[0].split()[0].upper(), actual_sha)
        self.assertEqual(lines[0].split()[1], ZIP_PATH.name)
        self.assertEqual(lines[1].split()[1], str(ZIP_PATH.stat().st_size))
        with zipfile.ZipFile(ZIP_PATH) as zf:
            bad = zf.testzip()
            self.assertIsNone(bad, f"corrupt zip member {bad}")
            names = set(zf.namelist())
            # Manifest itself is inside the archive and byte-identical to disk.
            mname = ZIP_PREFIX + "data-sources/historical-input-manifest.json"
            self.assertIn(mname, names)
            self.assertEqual(zf.read(mname), MANIFEST.read_bytes())
            # Every manifest deliverable is inside with matching size and hash.
            listed = {}
            for entries in m["deliverables"].values():
                for e in entries:
                    listed[e["path"]] = e
            for rel, e in listed.items():
                arc = ZIP_PREFIX + rel
                with self.subTest(zip_member=rel):
                    self.assertIn(arc, names)
                    data = zf.read(arc)
                    self.assertEqual(len(data), e["size_bytes"], rel)
                    self.assertEqual(hashlib.sha256(data).hexdigest().upper(), e["sha256"], rel)
            # Raw-heavy regenerable intermediates and raw inputs are absent.
            forbidden = ["out/bars5m.csv", "out/features_5m.pkl", "out/derived_features.pkl",
                         "out/features_5m_sample.csv", "XAUUSD_Tick50_All.csv",
                         "gold-step0a-research-deliverables.zip", "gold-step0a-research-deliverables.sha256"]
            for rel in forbidden:
                self.assertNotIn(ZIP_PREFIX + rel, names, rel)
            expected_members = {ZIP_PREFIX + rel for rel in listed} | {mname}
            self.assertEqual(names, expected_members)
        # Archive metadata in manifest explains why its own hash is external.
        arch = m["archive"]
        self.assertEqual(arch["filename"], "gold-step0a-research-deliverables.zip")
        self.assertEqual(arch["root_prefix"], ZIP_PREFIX)
        self.assertIsNone(arch["sha256"])
        self.assertIsNone(arch["size_bytes"])
        self.assertIn("external", arch["sha256_note"].lower())


if __name__ == "__main__":
    unittest.main()
