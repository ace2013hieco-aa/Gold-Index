import contextlib
import csv
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import (
    FAKE_CONTEXT_FETCHERS,
    ROOT,
    entry_gold,
    make_cycle,
    make_cycles,
)

from gsi import cli, db, export as export_mod, pipeline, simulate as simulate_mod
from gsi.config import load_configs
from gsi.timeutil import format_utc, parse_utc

UTC = timezone.utc
T0 = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)
CID_COMP = "gsi-free-composite@0.1.0"
CID_BASE = "gsi-momentum-baseline@0.1.0"


class TestPathsAndModeIsolation(unittest.TestCase):
    def test_paths_are_separate_per_mode(self):
        live = db.paths_for_mode(ROOT, db.MODE_LIVE)
        sim = db.paths_for_mode(ROOT, db.MODE_SIMULATED)
        self.assertEqual(live["db"], ROOT / "runtime" / "live.sqlite3")
        self.assertEqual(sim["db"], ROOT / "runtime" / "simulated.sqlite3")
        self.assertEqual(live["exports"], ROOT / "exports" / "live")
        self.assertEqual(sim["exports"], ROOT / "exports" / "simulated")
        self.assertNotEqual(live["db"], sim["db"])
        self.assertNotEqual(live["exports"], sim["exports"])
        with self.assertRaises(ValueError):
            db.paths_for_mode(ROOT, "paper")

    def test_connect_labels_database_and_refuses_wrong_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "live.sqlite3"
            conn = db.connect(p, mode=db.MODE_LIVE)
            try:
                self.assertEqual(db.get_meta(conn, "mode"), "LIVE")
                self.assertEqual(db.get_meta(conn, "schema_version"), "1")
            finally:
                conn.close()
            with self.assertRaises(db.ModeMismatchError) as ctx:
                db.connect(p, mode=db.MODE_SIMULATED)
            self.assertIn("refusing to open", str(ctx.exception))
            # The failed open must not have relabelled the database.
            conn = db.connect(p, mode=db.MODE_LIVE)
            try:
                self.assertEqual(db.get_meta(conn, "mode"), "LIVE")
            finally:
                conn.close()

    def test_simulated_and_live_databases_cannot_be_opened_as_each_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "simulated.sqlite3"
            conn = db.connect(p, mode=db.MODE_SIMULATED)
            try:
                self.assertEqual(db.get_meta(conn, "mode"), "SIMULATED")
            finally:
                conn.close()
            with self.assertRaises(db.ModeMismatchError):
                db.connect(p, mode=db.MODE_LIVE)


class TestRawCycleStorage(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(Path(self._tmp.name) / "live.sqlite3", mode=db.MODE_LIVE)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_insert_is_idempotent_by_canonical_payload(self):
        cycle = make_cycle(T0, 3600.0, 42.0, {"eur_per_usd": 0.93, "gbp_per_usd": 0.78, "jpy_per_usd": 160.0, "cad_per_usd": 1.43, "chf_per_usd": 0.86, "sek_per_usd": 10.5})
        id1, ins1 = db.insert_raw_cycle(self.conn, cycle, source="test")
        self.assertTrue(ins1)
        self.assertGreater(id1, 0)
        self.conn.commit()
        # Same content with different key order / shorter timestamp format -> duplicate.
        same = json.loads(json.dumps(cycle))
        same["cycle_completed_at"] = "2026-12-23T14:00:00Z"
        id2, ins2 = db.insert_raw_cycle(self.conn, same, source="another-source")
        self.assertFalse(ins2)
        self.assertEqual(id1, id2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM raw_cycles").fetchone()["n"], 1)
        # Changed payload -> new row.
        changed = json.loads(json.dumps(cycle))
        changed["endpoints"]["gold_usd"]["payload"]["price"] = 3601.0
        id3, ins3 = db.insert_raw_cycle(self.conn, changed, source="test")
        self.assertTrue(ins3)
        self.assertNotEqual(id3, id1)
        self.conn.commit()
        loaded = db.load_cycles(self.conn)
        self.assertEqual([c["id"] for c in loaded], [id1, id3])
        self.assertEqual(loaded[0]["payload"]["cycle_completed_at"], "2026-12-23T14:00:00.000000Z")
        self.assertEqual(loaded[0]["source"], "test")

    def test_invalid_cycles_rejected(self):
        good = make_cycle(T0, 3600.0, 42.0, dict.fromkeys(("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"), 1.0))
        bads = [
            "not a dict",
            {"endpoints": {}},
            {"cycle_completed_at": "2026-12-23T14:00:00Z"},
            {"cycle_completed_at": "not-a-time", "endpoints": good["endpoints"]},
            {**good, "cycle_received_at": "2026-12-23T14:05:00Z", "cycle_completed_at": "2026-12-23T14:00:00Z"},
        ]
        for bad in bads:
            with self.subTest(bad=str(bad)[:40]):
                with self.assertRaises(ValueError):
                    db.insert_raw_cycle(self.conn, bad)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM raw_cycles").fetchone()["n"], 0)

    def test_import_jsonl_counts_and_errors(self):
        good = make_cycle(T0, 3600.0, 42.0, dict.fromkeys(("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"), 1.0))
        second = make_cycle(T0 + timedelta(seconds=30), 3601.0, 42.0, dict.fromkeys(("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"), 1.0))
        p = Path(self._tmp.name) / "raw.jsonl"
        lines = [
            json.dumps(good),
            json.dumps(good),
            "{broken json",
            json.dumps({"endpoints": {}, "cycle_completed_at": "2026-12-23T14:00:00Z"}),
            "",
            json.dumps(second),
        ]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        summary = db.import_jsonl(self.conn, p)
        self.assertEqual(summary["inserted"], 2)
        self.assertEqual(summary["duplicates"], 1)
        self.assertEqual(summary["invalid"], 2)
        self.assertEqual([e["line"] for e in summary["errors"]], [3, 4])
        self.assertIn("invalid JSON", summary["errors"][0]["error"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM raw_cycles").fetchone()["n"], 2)

    def _snapshot(self, cycle_id, as_of, config_id=CID_COMP, raw=55.0, smoothed=54.0, sha="a" * 64, suppressed=False):
        return {
            "cycle_id": cycle_id, "config_id": config_id, "as_of": as_of, "config_sha256": sha,
            "raw_gsi": None if suppressed else raw, "smoothed_gsi": None if suppressed else smoothed,
            "suppressed": suppressed, "evaluated": not suppressed,
        }

    def _outcome_row(self, cycle_id, config_id=CID_COMP):
        return {
            "cycle_id": cycle_id, "config_id": config_id, "horizon_minutes": 15,
            "target_ts": "2026-12-23T15:05:00.000000Z", "resolution_status": "PENDING",
            "resolved_ts": None, "entry_price": 3600.0, "exit_price": None, "forward_return": None,
            "prediction_direction": "BULLISH", "outcome_direction": None, "directional_hit": None,
            "resolution_reason": "target_not_reached", "computed_at": "2026-12-23T14:50:00.000000Z",
        }

    def test_persist_snapshots_clears_outcomes_only_on_config_hash_change(self):
        a = make_cycle(T0, 3600.0, 42.0, dict.fromkeys(("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"), 1.0))
        b = make_cycle(T0 + timedelta(seconds=30), 3601.0, 42.0, dict.fromkeys(("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"), 1.0))
        ida, _ = db.insert_raw_cycle(self.conn, a)
        idb, _ = db.insert_raw_cycle(self.conn, b)
        self.conn.commit()
        snaps = [self._snapshot(ida, format_utc(T0)), self._snapshot(idb, format_utc(T0 + timedelta(seconds=30)), suppressed=True)]
        res = db.persist_snapshots(self.conn, snaps)
        self.assertEqual(res, {"snapshots_written": 2, "outcomes_cleared": 0})
        meta = db.load_snapshots_meta(self.conn, [CID_COMP])
        self.assertEqual([m["evaluated"] for m in meta], [1, 0])
        self.assertEqual(meta[0]["raw_gsi"], 55.0)
        self.assertIsNone(meta[1]["smoothed_gsi"])
        loaded = db.load_snapshots(self.conn, [CID_COMP])
        self.assertEqual([s["_evaluated"] for s in loaded], [True, False])
        self.assertEqual(loaded[0]["_cycle_id"], ida)

        db.upsert_outcomes(self.conn, [self._outcome_row(ida)])
        self.conn.commit()
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)
        # Same hash: replace snapshots only; resolved/pending outcomes survive.
        res2 = db.persist_snapshots(self.conn, snaps)
        self.assertEqual(res2["outcomes_cleared"], 0)
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)
        # Same config_id with a different effective hash must be rejected before
        # any historical snapshots or outcomes are overwritten.
        snaps_new = [self._snapshot(ida, format_utc(T0), sha="b" * 64)]
        with self.assertRaises(db.ConfigIdentityError) as ctx:
            db.persist_snapshots(self.conn, snaps_new)
        self.assertIn("immutable", str(ctx.exception))
        self.assertEqual(len(db.load_snapshots(self.conn, [CID_COMP])), 2)
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)
        self.assertEqual(db.registered_config_hash(self.conn, CID_COMP), "a" * 64)

    def test_persist_snapshots_appends_new_cycles_and_refreshes_changed_prefix(self):
        cycles = make_cycles(3, start=T0, vary=True)
        ids = []
        for cyc in cycles[:2]:
            row_id, inserted = db.insert_raw_cycle(self.conn, cyc, source="test")
            self.assertTrue(inserted)
            ids.append(row_id)
        self.conn.commit()
        snap_a = self._snapshot(ids[0], format_utc(T0), raw=55.0, smoothed=54.0)
        snap_b = self._snapshot(ids[1], format_utc(T0 + timedelta(seconds=30)), raw=56.0, smoothed=55.0)
        first = db.persist_snapshots(self.conn, [snap_a, snap_b])
        self.assertEqual(first, {"snapshots_written": 2, "outcomes_cleared": 0})
        self.assertEqual([s["raw_gsi"] for s in db.load_snapshots(self.conn, [CID_COMP])], [55.0, 56.0])
        db.upsert_outcomes(self.conn, [self._outcome_row(ids[0])])
        self.conn.commit()
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)

        # Unchanged rebuild: no snapshot writes, no generation bump, outcome kept.
        same = db.persist_snapshots(self.conn, [snap_a, snap_b])
        self.assertEqual(same, {"snapshots_written": 0, "outcomes_cleared": 0})
        self.assertEqual(db.load_outcomes(self.conn, [CID_COMP])[0]["cycle_id"], ids[0])

        # New cycle with the same config hash: append only the new snapshot and
        # invalidate the cached snapshot list so readers see it.
        row_id3, inserted3 = db.insert_raw_cycle(self.conn, cycles[2], source="test")
        self.assertTrue(inserted3)
        self.conn.commit()
        snap_c = self._snapshot(row_id3, format_utc(T0 + timedelta(seconds=60)), raw=57.0, smoothed=56.0)
        appended = db.persist_snapshots(self.conn, [snap_a, snap_b, snap_c])
        self.assertEqual(appended, {"snapshots_written": 1, "outcomes_cleared": 0})
        self.assertEqual(
            [s["raw_gsi"] for s in db.load_snapshots(self.conn, [CID_COMP])], [55.0, 56.0, 57.0]
        )
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)

        # A changed payload for an already-stored cycle with the same config
        # hash (e.g. engine fix + rebuild) must replace snapshots, keep
        # outcomes, and invalidate the cached snapshot list.
        snap_b2 = self._snapshot(ids[1], format_utc(T0 + timedelta(seconds=30)), raw=66.0, smoothed=65.0)
        changed = db.persist_snapshots(self.conn, [snap_a, snap_b2, snap_c])
        self.assertEqual(changed, {"snapshots_written": 3, "outcomes_cleared": 0})
        self.assertEqual(
            [s["raw_gsi"] for s in db.load_snapshots(self.conn, [CID_COMP])], [55.0, 66.0, 57.0]
        )
        self.assertEqual(len(db.load_outcomes(self.conn, [CID_COMP])), 1)

    def test_persist_snapshots_invalidates_changed_and_removed_snapshot_outcomes(self):
        cycles = make_cycles(3, start=T0, vary=True)
        ids = []
        for cyc in cycles:
            row_id, inserted = db.insert_raw_cycle(self.conn, cyc, source="test")
            self.assertTrue(inserted)
            ids.append(row_id)
        self.conn.commit()
        snap_a = self._snapshot(ids[0], format_utc(T0), raw=55.0, smoothed=54.0)
        snap_b = self._snapshot(ids[1], format_utc(T0 + timedelta(seconds=30)), raw=56.0, smoothed=55.0)
        snap_c = self._snapshot(ids[2], format_utc(T0 + timedelta(seconds=60)), raw=57.0, smoothed=56.0)
        db.persist_snapshots(self.conn, [snap_a, snap_b, snap_c])
        db.upsert_outcomes(
            self.conn,
            [self._outcome_row(ids[0]), self._outcome_row(ids[1]), self._outcome_row(ids[2])],
        )
        self.conn.commit()
        outcomes_gen = int(db.get_meta(self.conn, "outcomes_generation"))
        snapshots_gen = int(db.get_meta(self.conn, "snapshots_generation"))

        # Same config hash: cycle b's snapshot payload changed and cycle c was
        # removed. Their outcomes are invalidated; cycle a's remains valid.
        snap_b2 = self._snapshot(ids[1], format_utc(T0 + timedelta(seconds=30)), raw=66.0, smoothed=65.0)
        changed = db.persist_snapshots(self.conn, [snap_a, snap_b2])
        self.assertEqual(changed, {"snapshots_written": 2, "outcomes_cleared": 2})
        remaining = db.load_outcomes(self.conn, [CID_COMP])
        self.assertEqual([r["cycle_id"] for r in remaining], [ids[0]])
        self.assertEqual(
            [s["raw_gsi"] for s in db.load_snapshots(self.conn, [CID_COMP])], [55.0, 66.0]
        )
        self.assertGreater(int(db.get_meta(self.conn, "outcomes_generation")), outcomes_gen)
        self.assertGreater(int(db.get_meta(self.conn, "snapshots_generation")), snapshots_gen)

    def test_history_rows_after_rebuild_and_outcome_upsert(self):
        # 200 cycles -> scored snapshots start at index 150. A 15m outcome
        # needs a real future tick 30 cycles after entry, so indices 150..169
        # (20 per model, 40 total) can resolve; longer horizons stay pending.
        cycles = make_cycles(200, start=T0, vary=True)
        for cyc in cycles:
            db.insert_raw_cycle(self.conn, cyc, source="test")
        self.conn.commit()
        configs = load_configs(ROOT / "configs")
        now = parse_utc(cycles[-1]["cycle_completed_at"]) + timedelta(seconds=10)
        summary = pipeline.rebuild_state(self.conn, configs, now=now)
        self.assertEqual(summary["cycles"], 200)
        self.assertEqual(summary["snapshots_written"], 400)
        self.assertEqual(summary["valid_snapshots"], 100)  # 50 per model
        self.assertEqual(summary["outcomes"]["resolved_now"], 40)
        self.assertEqual(summary["outcomes"]["pending"], 260)
        self.assertEqual(summary["outcomes"]["unresolved"], 0)
        rows = db.load_outcomes(self.conn, [CID_COMP, CID_BASE])
        self.assertEqual({r["config_id"] for r in rows}, {CID_COMP, CID_BASE})
        resolved = [r for r in rows if r["resolution_status"] == "RESOLVED"]
        self.assertEqual(len(resolved), 40)
        self.assertEqual({r["horizon_minutes"] for r in resolved}, {15})
        self.assertTrue(all(r["resolution_status"] == "PENDING" for r in rows if r["horizon_minutes"] != 15))
        self.assertTrue(all(r["exit_price"] is not None and r["entry_price"] is not None for r in resolved))
        self.assertTrue(all(r["forward_return"] is not None for r in resolved))
        self.assertTrue(all(r["resolution_reason"] == "target_not_reached" for r in rows if r["resolution_status"] == "PENDING"))

    def test_cache_roundtrip(self):
        self.assertIsNone(db.cache_get(self.conn, "missing"))
        db.cache_set(self.conn, "k", {"a": [1, 2]}, format_utc(T0))
        self.conn.commit()
        got = db.cache_get(self.conn, "k")
        self.assertEqual(got, {"value": {"a": [1, 2]}, "fetched_at": format_utc(T0)})
        db.cache_set(self.conn, "k", {"a": []}, format_utc(T0 + timedelta(hours=1)))
        self.conn.commit()
        self.assertEqual(db.cache_get(self.conn, "k")["value"], {"a": []})
        self.conn.execute("UPDATE context_cache SET value='{bad json' WHERE key='k'")
        self.conn.commit()
        self.assertIsNone(db.cache_get(self.conn, "k"))


class TestSimulateAndExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = load_configs(ROOT / "configs")

    def test_generator_is_deterministic_labelled_and_bounded(self):
        end = datetime(2026, 12, 23, 17, 0, 17, tzinfo=UTC)
        a = simulate_mod.generate_simulated_cycles(end=end, minutes=100, seed=42)
        b = simulate_mod.generate_simulated_cycles(end=end, minutes=100, seed=42)
        c = simulate_mod.generate_simulated_cycles(end=end, minutes=100, seed=43)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(len(a), 200)  # 100 minutes at 30-second cadence
        # The final cycle completes one cadence before the aligned end instant.
        self.assertEqual(a[-1]["cycle_completed_at"], "2026-12-23T16:59:30.000000Z")
        self.assertEqual(a[0]["cycle_completed_at"], "2026-12-23T15:20:00.000000Z")
        stamps = [parse_utc(x["cycle_completed_at"]) for x in a]
        self.assertTrue(all((stamps[i + 1] - stamps[i]) == timedelta(seconds=30) for i in range(len(stamps) - 1)))
        for cyc in a:
            self.assertTrue(cyc["simulated"])
            self.assertEqual(set(cyc["endpoints"]), {"gold_usd", "silver_usd", "eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd"})
            for ep in cyc["endpoints"].values():
                self.assertTrue(ep["ok"])
                self.assertTrue(ep["payload"]["simulated"])
        with self.assertRaises(ValueError):
            simulate_mod.generate_simulated_cycles(end=end, minutes=79)
        with self.assertRaises(ValueError):
            simulate_mod.generate_simulated_cycles(end=end, minutes=100, cadence_seconds=0)

    def test_reset_refuses_non_simulated_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "live.sqlite3"
            live.write_text("precious", encoding="utf-8")
            with self.assertRaises(ValueError):
                simulate_mod.reset_simulated_database(live)
            self.assertTrue(live.exists())
            sim = Path(tmp) / "simulated.sqlite3"
            for suffix in ("", "-wal", "-shm"):
                Path(str(sim) + suffix).write_text("x", encoding="utf-8")
            simulate_mod.reset_simulated_database(sim)
            for suffix in ("", "-wal", "-shm"):
                self.assertFalse(Path(str(sim) + suffix).exists())

    def test_simulated_database_isolated_and_exported_with_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            end = datetime(2026, 12, 23, 17, 0, 0, tzinfo=UTC)
            summary = simulate_mod.create_simulated_database(root, self.configs, end=end, minutes=225, seed=123, now=end + timedelta(hours=2))
            self.assertTrue(summary["simulated"])
            self.assertEqual(summary["cycles"], 450)
            self.assertEqual(summary["end_utc"], "2026-12-23T16:59:30.000000Z")
            # start_utc is the first cycle's receive time (2.4s before its completion).
            self.assertTrue(summary["start_utc"].startswith("2026-12-23T13:14:57"), summary["start_utc"])
            self.assertIn("SIMULATED DATA", summary["warning"])
            self.assertEqual(summary["rebuild"]["valid_snapshots"], 600)
            self.assertFalse((root / "runtime" / "live.sqlite3").exists(), "simulation must never create/touch the live store")
            sim_db = root / "runtime" / "simulated.sqlite3"
            self.assertTrue(sim_db.exists())
            conn = db.connect(sim_db, mode=db.MODE_SIMULATED)
            try:
                self.assertEqual(db.get_meta(conn, "mode"), "SIMULATED")
                self.assertEqual(db.get_meta(conn, "simulated"), "true")
                self.assertEqual(db.get_meta(conn, "simulation_seed"), "123")
                self.assertEqual(len(db.load_cycles(conn)), 450)
                # Every raw cycle in the simulated DB is labelled simulated.
                self.assertTrue(all(c["payload"].get("simulated") for c in db.load_cycles(conn)))
                # Export with offline context fixtures.
                out_dir = root / "exports" / "simulated"
                out = export_mod.export_to_dir(
                    out_dir, conn, self.configs, db.MODE_SIMULATED,
                    now_dt=end + timedelta(hours=2), context_fetchers=FAKE_CONTEXT_FETCHERS,
                )
                self.assertEqual(out["mode"], "SIMULATED")
                self.assertTrue(out["simulated"])
                self.assertEqual(out["rows"], 900)  # 600 evaluated + 300 suppressed x 2 models? no: 450 cycles x 2 models
                expected_files = {
                    "gsi_history.csv", "gsi_history.json", "gsi_latest_dashboard.json",
                    "gsi_latest_snapshots.json", "evidence.json", "evidence_summary.md",
                    "context_snapshot.json", "export_manifest.json",
                }
                self.assertEqual(set(out["files"]), expected_files)
                for name in expected_files:
                    self.assertTrue((out_dir / name).is_file(), name)
                manifest = json.loads((out_dir / "export_manifest.json").read_text(encoding="utf-8"))
                self.assertTrue(manifest["simulated"])
                self.assertEqual(manifest["mode"], "SIMULATED")
                self.assertEqual({f["file"] for f in manifest["files"]}, expected_files - {"export_manifest.json"})
                for f in manifest["files"]:
                    raw = (out_dir / f["file"]).read_bytes()
                    self.assertEqual(f["bytes"], len(raw))
                    self.assertEqual(f["sha256"], hashlib.sha256(raw).hexdigest())
                hist_json = json.loads((out_dir / "gsi_history.json").read_text(encoding="utf-8"))
                self.assertTrue(hist_json["simulated"])
                self.assertIn("SIMULATED DATA", hist_json["warning"])
                self.assertEqual(hist_json["row_count"], out["rows"])
                self.assertTrue(all(r["provenance"] == "SIMULATED" for r in hist_json["rows"]))
                self.assertTrue(all(r["data_mode"] == "SIMULATED" for r in hist_json["rows"]))
                self.assertTrue(any(r["evaluation_status"] == "SCORED" for r in hist_json["rows"]))
                self.assertTrue(any(r["evaluation_status"] == "SUPPRESSED" for r in hist_json["rows"]))
                self.assertTrue(all(r["raw_gsi"] is None and r["smoothed_gsi"] is None for r in hist_json["rows"] if r["evaluation_status"] == "SUPPRESSED"))
                ev = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))
                self.assertTrue(ev["simulated"])
                self.assertEqual(ev["mode"], "SIMULATED")
                self.assertTrue(any("SIMULATED DATA" in w for w in ev["warnings"]))
                for cid in (CID_COMP, CID_BASE):
                    for h in ("15", "30", "60"):
                        s = ev["models"][cid]["horizons"][h]
                        self.assertEqual(s["resolved_n"] + s["pending_n"] + s["unresolved_n"], s["scored_n"])
                        self.assertGreater(s["resolved_n"], 0)
                ev_md = (out_dir / "evidence_summary.md").read_text(encoding="utf-8")
                self.assertIn("SIMULATED", ev_md)
                self.assertIn("no predictive claim", ev_md)
                dash = json.loads((out_dir / "gsi_latest_dashboard.json").read_text(encoding="utf-8"))
                self.assertTrue(dash["simulated"])
                self.assertEqual(dash["mode"], "SIMULATED")
                self.assertEqual(dash["headline_status"]["display_status"], "SIMULATED")
                self.assertIn("context", dash)
                self.assertTrue(dash["context"]["excluded_from_score"])
                snap = json.loads((out_dir / "gsi_latest_snapshots.json").read_text(encoding="utf-8"))
                self.assertTrue(snap["simulated"])
                self.assertEqual(set(snap["snapshots"]), {CID_COMP, CID_BASE})
                ctx = json.loads((out_dir / "context_snapshot.json").read_text(encoding="utf-8"))
                self.assertTrue(ctx["simulated"])
                self.assertTrue(ctx["excluded_from_score"])
                # CSV: valid RFC-4180, 37 columns, all 450*2 rows.
                reader = list(csv.reader(io.StringIO((out_dir / "gsi_history.csv").read_text(encoding="utf-8"))))
                self.assertEqual(len(reader[0]), 37)
                self.assertEqual(len(reader), 1 + out["rows"])
                self.assertEqual(reader[0][0], "as_of_utc")
                self.assertIn("horizon_60m_directional_hit", reader[0])
                # Mode mismatch refusal.
                with self.assertRaises(db.ModeMismatchError):
                    export_mod.export_to_dir(root / "exports" / "live", conn, self.configs, db.MODE_LIVE, now_dt=end)
                self.assertFalse((root / "exports" / "live").exists())
            finally:
                conn.close()

    def test_rows_to_csv_quotes_commas_and_blanks_missing_outcomes(self):
        rows = [
            {
                "as_of": "2026-12-23T15:15:00.000000Z", "cycle_id": 151, "config_id": CID_COMP,
                "model_id": "gsi-free-composite", "model_version": "0.1.0", "provenance": "HISTORICAL",
                "data_mode": "LIVE", "evaluation_status": "SCORED", "raw_gsi": 51.25, "smoothed_gsi": 50.5,
                "session": "overlap", "session_label": "Overlap", "low_liquidity": False, "gold_price": 3601.5,
                "quality_gate_ok": True, "suppression_summary": None,
                "outcomes": {"15": {"resolution_status": "RESOLVED", "target_ts": "2026-12-23T15:30:00.000000Z",
                                     "resolved_ts": "2026-12-23T15:30:00.000000Z", "prediction_direction": "BULLISH",
                                     "forward_return": 0.0012, "outcome_direction": "UP", "directional_hit": 1}},
            },
            {
                "as_of": "2026-12-23T15:14:30.000000Z", "cycle_id": 150, "config_id": CID_COMP,
                "model_id": "gsi-free-composite", "model_version": "0.1.0", "provenance": "HISTORICAL",
                "data_mode": "LIVE", "evaluation_status": "SUPPRESSED", "raw_gsi": None, "smoothed_gsi": None,
                "session": "overlap", "session_label": "Overlap", "low_liquidity": False, "gold_price": 3601.0,
                "quality_gate_ok": False,
                "suppression_summary": 'missing_endpoint — endpoint "x", down; gold_momentum: insufficient_baseline — 3 required',
                "outcomes": {"15": None},
            },
        ]
        text = export_mod.rows_to_csv(rows)
        parsed = list(csv.reader(io.StringIO(text)))
        header = parsed[0]
        self.assertEqual(len(header), 37)
        for h in (15, 30, 60):
            for suffix in ("status", "target_utc", "resolved_utc", "prediction_direction", "forward_return", "outcome_direction", "directional_hit"):
                self.assertIn(f"horizon_{h}m_{suffix}", header)
        r1 = dict(zip(header, parsed[1]))
        r2 = dict(zip(header, parsed[2]))
        self.assertEqual(r1["evaluation_status"], "SCORED")
        self.assertEqual(r1["low_liquidity"], "false")
        self.assertEqual(r1["quality_gate_ok"], "true")
        self.assertEqual(r1["horizon_15m_status"], "RESOLVED")
        self.assertEqual(r1["horizon_15m_forward_return"], repr(0.0012))
        self.assertEqual(r1["horizon_15m_directional_hit"], "1")
        self.assertEqual(r1["horizon_30m_status"], "")
        self.assertEqual(r1["horizon_30m_directional_hit"], "")
        self.assertEqual(r2["evaluation_status"], "SUPPRESSED")
        self.assertEqual(r2["raw_gsi"], "")
        self.assertEqual(r2["smoothed_gsi"], "")
        # Commas/quotes survived the CSV round-trip intact.
        self.assertEqual(r2["suppression_reasons"], rows[1]["suppression_summary"])
        self.assertEqual(parsed[1][header.index("as_of_utc")], "2026-12-23T15:15:00.000000Z")

    def test_rows_to_csv_neutralizes_formula_like_text_fields(self):
        for prefix in ("=", "+", "-", "@", "\t", "\r"):
            with self.subTest(prefix=repr(prefix)):
                self.assertEqual(export_mod._csv_value(prefix + "cmd"), "'" + prefix + "cmd")
        self.assertEqual(export_mod._csv_value(-0.002), "-0.002")
        self.assertEqual(export_mod._csv_value(-1), "-1")
        self.assertEqual(export_mod._csv_value(True), "true")
        self.assertEqual(export_mod._csv_value(None), "")
        rows = [
            {
                "as_of": "2026-12-23T15:15:00.000000Z", "cycle_id": 151, "config_id": CID_COMP,
                "model_id": "gsi-free-composite", "model_version": "0.1.0", "provenance": "HISTORICAL",
                "data_mode": "LIVE", "evaluation_status": "SCORED", "raw_gsi": 51.25, "smoothed_gsi": 50.5,
                "session": "overlap", "session_label": "Overlap", "low_liquidity": False, "gold_price": 3601.5,
                "quality_gate_ok": True,
                "suppression_summary": '=HYPERLINK("http://evil.invalid","click")',
                "outcomes": {
                    "15": {
                        "resolution_status": "RESOLVED",
                        "target_ts": "2026-12-23T15:30:00.000000Z",
                        "resolved_ts": "2026-12-23T15:30:10.000000Z",
                        "prediction_direction": "+BULLISH",
                        "forward_return": -0.002,
                        "outcome_direction": "@DOWN",
                        "directional_hit": 1,
                    }
                },
            },
        ]
        parsed = list(csv.reader(io.StringIO(export_mod.rows_to_csv(rows))))
        row = dict(zip(parsed[0], parsed[1]))
        self.assertEqual(row["suppression_reasons"], '\'=HYPERLINK("http://evil.invalid","click")')
        self.assertEqual(row["horizon_15m_prediction_direction"], "'+BULLISH")
        self.assertEqual(row["horizon_15m_outcome_direction"], "'@DOWN")
        # Numeric and boolean fields stay machine-readable.
        self.assertEqual(row["horizon_15m_forward_return"], "-0.002")
        self.assertEqual(row["raw_gsi"], "51.25")
        self.assertEqual(row["quality_gate_ok"], "true")
        self.assertEqual(row["low_liquidity"], "false")

    def test_history_json_payload_mode_labels(self):
        live = export_mod.history_json_payload([], db.MODE_LIVE, T0, self.configs)
        self.assertEqual(live["mode"], "LIVE")
        self.assertFalse(live["simulated"])
        self.assertNotIn("warning", live)
        self.assertEqual(live["row_count"], 0)
        sim = export_mod.history_json_payload([{"x": 1}], db.MODE_SIMULATED, T0, self.configs)
        self.assertTrue(sim["simulated"])
        self.assertIn("SIMULATED DATA", sim["warning"])
        self.assertEqual([m["config_id"] for m in sim["models"]], [CID_COMP, CID_BASE])


class TestCliIsolation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(ROOT / "configs", self.root / "configs")

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_import_raw_rejects_simulated_and_is_idempotent(self):
        real = make_cycle(T0, 3600.0, 42.0, {"eur_per_usd": 0.93, "gbp_per_usd": 0.78, "jpy_per_usd": 160.0, "cad_per_usd": 1.43, "chf_per_usd": 0.86, "sek_per_usd": 10.5})
        sim_full = make_cycle(T0 + timedelta(seconds=30), 3601.0, 42.0, {"eur_per_usd": 0.93, "gbp_per_usd": 0.78, "jpy_per_usd": 160.0, "cad_per_usd": 1.43, "chf_per_usd": 0.86, "sek_per_usd": 10.5}, simulated=True)
        sim_top_level = make_cycle(T0 + timedelta(seconds=60), 3602.0, 42.0, {"eur_per_usd": 0.93, "gbp_per_usd": 0.78, "jpy_per_usd": 160.0, "cad_per_usd": 1.43, "chf_per_usd": 0.86, "sek_per_usd": 10.5})
        sim_top_level["simulated"] = True
        raw_path = self.root / "raw.jsonl"
        raw_path.write_text(
            "\n".join([
                json.dumps(real), json.dumps(real), json.dumps(sim_full), json.dumps(sim_top_level),
                "{bad", json.dumps({"endpoints": {}, "cycle_completed_at": "2026-12-23T14:00:00Z"}),
            ]) + "\n",
            encoding="utf-8",
        )
        code, out, err = self._run(["import-raw", "--root", str(self.root), "--path", str(raw_path), "--json"])
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        self.assertEqual((summary["inserted"], summary["duplicates"], summary["invalid"], summary["rejected_simulated"]), (1, 1, 2, 2))
        self.assertTrue((self.root / "runtime" / "live.sqlite3").exists())
        self.assertFalse((self.root / "runtime" / "simulated.sqlite3").exists())
        conn = db.connect(self.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
        try:
            cycles = db.load_cycles(conn)
            self.assertEqual(len(cycles), 1)
            self.assertFalse(cycles[0]["payload"].get("simulated"))
            self.assertEqual(db.get_meta(conn, "mode"), "LIVE")
            self.assertIsNotNone(db.get_meta(conn, "last_import_utc"))
        finally:
            conn.close()
        # Second import: nothing new, same rejection accounting.
        code, out, err = self._run(["import-raw", "--root", str(self.root), "--path", str(raw_path), "--json"])
        self.assertEqual(code, 0, err)
        summary2 = json.loads(out)
        self.assertEqual((summary2["inserted"], summary2["duplicates"], summary2["invalid"], summary2["rejected_simulated"]), (0, 2, 2, 2))

    def test_simulate_export_refuses_live_directory_and_never_creates_live_db(self):
        code, out, err = self._run(["simulate", "--root", str(self.root), "--minutes", "160", "--seed", "9", "--end", "2026-12-23T17:00:00Z", "--json"])
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        self.assertTrue(summary["simulated"])
        self.assertEqual(summary["cycles"], 320)
        self.assertFalse((self.root / "runtime" / "live.sqlite3").exists())
        self.assertTrue((self.root / "runtime" / "simulated.sqlite3").exists())
        # Refuses to write simulated exports into exports/live.
        code, out, err = self._run(["export", "--root", str(self.root), "--simulated", "--out-dir", str(self.root / "exports" / "live"), "--no-context"])
        self.assertEqual(code, 2)
        self.assertIn("refusing to write SIMULATED exports into the LIVE export directory", err)
        self.assertFalse((self.root / "exports" / "live").exists())
        # Default simulated export works and is labelled.
        code, out, err = self._run(["export", "--root", str(self.root), "--simulated", "--no-context"])
        self.assertEqual(code, 0, err)
        self.assertIn("SIMULATED DATA", out)
        self.assertTrue((self.root / "exports" / "simulated" / "evidence.json").is_file())
        self.assertFalse((self.root / "exports" / "live").exists())
        # Live export with no live DB fails visibly (never falls back to simulated).
        code, out, err = self._run(["export", "--root", str(self.root), "--no-context"])
        self.assertEqual(code, 2)
        self.assertIn("LIVE database not initialized", err)
        self.assertFalse((self.root / "exports" / "live").exists())

    def test_simulate_cli_export_flag_writes_labelled_simulated_exports(self):
        code, out, err = self._run([
            "simulate", "--root", str(self.root), "--minutes", "100", "--seed", "5",
            "--end", "2026-12-23T17:00:00Z", "--export", "--json",
        ])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["simulated"])
        self.assertEqual(result["cycles"], 200)
        self.assertEqual(result["export"]["mode"], "SIMULATED")
        self.assertTrue(result["export"]["simulated"])
        self.assertEqual(result["export"]["rows"], 400)
        out_dir = self.root / "exports" / "simulated"
        for name in ("gsi_history.csv", "gsi_history.json", "evidence.json", "export_manifest.json",
                     "gsi_latest_dashboard.json", "gsi_latest_snapshots.json", "context_snapshot.json",
                     "evidence_summary.md"):
            self.assertTrue((out_dir / name).is_file(), name)
        manifest = json.loads((out_dir / "export_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["mode"], "SIMULATED")
        self.assertIn("SIMULATED DATA", manifest["warning"])
        self.assertFalse((self.root / "runtime" / "live.sqlite3").exists())
        self.assertFalse((self.root / "exports" / "live").exists())

    def test_simulate_minimum_minutes_validation(self):
        code, out, err = self._run(["simulate", "--root", str(self.root), "--minutes", "79"])
        self.assertEqual(code, 2)
        self.assertIn(">= 80", err)
        self.assertFalse((self.root / "runtime" / "simulated.sqlite3").exists())

    def test_status_json_and_unknown_cli_errors(self):
        code, out, err = self._run(["status", "--root", str(self.root), "--json"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mode"] if "mode" in payload else payload["live"]["mode"], "LIVE")
        self.assertFalse(payload["live"]["initialized"])
        self.assertFalse(payload["simulated_database_present"])
        self.assertEqual([c["config_id"] for c in payload["configs"]], [CID_COMP, CID_BASE])
        for c in payload["configs"]:
            self.assertEqual(len(c["config_sha256"]), 64)
        # Error path for a missing rebuild DB is a clean non-zero exit.
        code, out, err = self._run(["rebuild", "--root", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("LIVE database not initialized", err)


if __name__ == "__main__":
    unittest.main()
