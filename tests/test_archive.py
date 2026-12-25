import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import FAKE_CONTEXT_FETCHERS, ROOT, entry_gold, make_cycle, make_cycles

from gsi import archive, collector, db, pipeline, server as server_mod, simulate as simulate_mod
from gsi.config import load_configs, validate_config
from gsi.timeutil import format_utc, parse_utc

UTC = timezone.utc
CID_COMP = "gsi-free-composite@0.1.0"
CID_BASE = "gsi-momentum-baseline@0.1.0"


def make_root(tmp: str) -> Path:
    root = Path(tmp)
    shutil.copytree(ROOT / "configs", root / "configs")
    return root


def configs_for(root: Path):
    return load_configs(root / "configs")


def seed_cycles(conn, cycles):
    ids = []
    for cyc in cycles:
        row_id, _ = db.insert_raw_cycle(conn, cyc, source="unit-test")
        ids.append(row_id)
    conn.commit()
    return ids


def sync(root, conn, configs, mode, date, now, resolve=False, check_finalized=True):
    if resolve:
        res = archive.sync_archives(
            root, conn, configs, mode, now=now, dates=[date], resolve=True,
            check_finalized=check_finalized,
        )
        return res["results"][0]
    return archive.sync_day(
        root, conn, configs, mode, date, now=now, check_finalized=check_finalized
    )


def digest_tree(base: Path) -> dict:
    out = {}
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(base)).replace("\\", "/")] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class TestArchiveCore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.configs = configs_for(self.root)
        self.conn = db.connect(self.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _build_day(
        self,
        start=datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC),
        n=165,
        now=None,
        date="2026-12-23",
        sync_now=None,
        mode=db.MODE_LIVE,
        resolve=False,
        check_finalized=True,
    ):
        cycles = make_cycles(n, start=start, vary=True)
        ids = seed_cycles(self.conn, cycles)
        rebuild_now = now or (parse_utc(cycles[-1]["cycle_completed_at"]) + timedelta(seconds=10))
        pipeline.rebuild_state(self.conn, self.configs, now=rebuild_now)
        if sync_now is not None:
            res = sync(self.root, self.conn, self.configs, mode, date, sync_now, resolve=resolve, check_finalized=check_finalized)
        else:
            res = None
        return cycles, ids, rebuild_now, res

    # 1. Automatic creation of new daily folders
    def test_automatic_creation_of_new_daily_folder(self):
        cycle = make_cycle(
            datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC), 3600.0, 42.0,
            {"eur_per_usd": 0.93, "gbp_per_usd": 0.78, "jpy_per_usd": 160.0,
             "cad_per_usd": 1.43, "chf_per_usd": 0.86, "sek_per_usd": 10.5},
        )
        summary = collector.collect_once(self.root, self.configs, cycle=cycle)
        self.assertIsNone(summary["archive_error"])
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        self.assertTrue(day_dir.is_dir(), "collector must create the daily archive folder")
        for name in archive.REQUIRED_FILES:
            self.assertTrue((day_dir / name).is_file(), name)
        ver = archive.verify_archive(day_dir, expected_date="2026-12-23")
        self.assertTrue(ver["ok"], ver["errors"])
        self.assertEqual(ver["manifest"]["mode"], "LIVE")
        self.assertFalse(ver["manifest"]["simulated"])

    # 2 + 11 + 12. UTC rollover, cross-midnight outcomes, PROVISIONAL -> FINALIZED
    def test_utc_rollover_cross_midnight_outcomes_and_finalization(self):
        start = datetime(2026, 12, 23, 22, 0, 0, tzinfo=UTC)
        cycles = make_cycles(300, start=start, vary=True)  # ends 2026-12-24T00:29:30Z
        seed_cycles(self.conn, cycles)
        rebuild_now = datetime(2026, 12, 24, 0, 30, 0, tzinfo=UTC)
        pipeline.rebuild_state(self.conn, self.configs, now=rebuild_now)

        day1 = archive.sync_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23", now=rebuild_now
        )
        day2 = archive.sync_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-24", now=rebuild_now
        )
        d1 = self.root / "data" / "daily" / "2026-12-23"
        d2 = self.root / "data" / "daily" / "2026-12-24"
        self.assertTrue(d1.is_dir())
        self.assertTrue(d2.is_dir())
        self.assertEqual(day1["status"], "PROVISIONAL", "day ended with pending mature outcomes")
        self.assertEqual(day2["status"], "OPEN")

        day1_payload = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23", include_factors=True)
        self.assertTrue(day1_payload["usable"])
        outcomes = day1_payload["outcomes"]
        crossing = [o for o in outcomes if o["crosses_midnight"]]
        self.assertTrue(crossing, "day 1 must contain outcomes that target day 2")
        self.assertTrue(all(o["archive_date"] == "2026-12-23" for o in outcomes))
        resolved_cross = [o for o in crossing if o["resolution_status"] == "RESOLVED"]
        self.assertTrue(resolved_cross, "a cross-midnight 60m outcome should resolve from day 2 ticks")
        for o in resolved_cross:
            self.assertEqual(parse_utc(o["target_ts"]).date().isoformat(), "2026-12-24")
            self.assertGreaterEqual(parse_utc(o["resolved_ts"]), parse_utc(o["target_ts"]))
            self.assertIsNotNone(o["forward_return"])
        # Day 2 raw data contains the post-midnight ticks; day 1 raw does not.
        d2_raw = archive.read_day(self.root, db.MODE_LIVE, "2026-12-24", include_raw=True)["raw_market_data"]
        self.assertTrue(d2_raw)
        self.assertTrue(all(r["archive_date"] == "2026-12-24" for r in d2_raw))
        self.assertTrue(all(parse_utc(r["observed_at"]).date().isoformat() == "2026-12-24" for r in d2_raw))
        # Finalization waits for the outcome grace window.
        after_ready = datetime(2026, 12, 24, 1, 5, 0, tzinfo=UTC)
        finalized = sync(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23", after_ready,
            resolve=True,
        )
        self.assertEqual(finalized["status"], "FINALIZED")
        ver = archive.verify_archive(d1, expected_date="2026-12-23")
        self.assertTrue(ver["ok"], ver["errors"])
        self.assertEqual(ver["lifecycle_status"], "FINALIZED")
        self.assertIsNotNone(ver["manifest"]["finalized_utc"])
        # No outcome in a finalized archive is PENDING.
        final_outcomes = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")["outcomes"]
        self.assertTrue(all(o["resolution_status"] in ("RESOLVED", "UNRESOLVED") for o in final_outcomes))

    # 3. Continuous archive writing while OPEN
    def test_continuous_archive_writing_while_open(self):
        cycles = make_cycles(160, start=datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, cycles)
        t1 = datetime(2026, 12, 23, 15, 5, 0, tzinfo=UTC)
        pipeline.rebuild_state(self.conn, self.configs, now=t1)
        r1 = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23", t1)
        self.assertEqual(r1["status"], "OPEN")
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        first = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")
        first_manifest = first["manifest"]
        first_snap_ids = {s["record_id"] for s in first["snapshots"]}

        more = make_cycles(5, start=datetime(2026, 12, 23, 15, 20, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, more)
        t2 = datetime(2026, 12, 23, 15, 25, 0, tzinfo=UTC)
        pipeline.rebuild_state(self.conn, self.configs, now=t2)
        r2 = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23", t2)
        self.assertEqual(r2["status"], "OPEN")
        self.assertTrue(r2["wrote"])
        second = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")
        self.assertGreater(len(second["snapshots"]), len(first_snap_ids))
        self.assertTrue(first_snap_ids.issubset({s["record_id"] for s in second["snapshots"]}))
        self.assertEqual(second["manifest"]["created_utc"], first_manifest["created_utc"])
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-23")["ok"])
        # Archive updated before the UTC day ended (not held until day end).
        self.assertLess(parse_utc(second["manifest"]["updated_utc"]), datetime(2026, 12, 24, tzinfo=UTC))

    # 4. Recovery after process interruption
    def test_recovery_after_interruption_restores_archive(self):
        _, _, _, res = self._build_day(sync_now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC))
        self.assertEqual(res["status"], "OPEN")
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        good = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")
        good_snapshot_ids = [s["record_id"] for s in good["snapshots"]]
        # Simulate a crash mid-write: truncated file, missing checksums.
        (day_dir / "gsi_snapshots.jsonl").write_bytes(b'{"record_id": "partial"')
        (day_dir / "checksums.sha256").unlink()
        self.assertFalse(archive.verify_archive(day_dir, "2026-12-23")["ok"])
        repaired = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                        datetime(2026, 12, 23, 15, 31, 0, tzinfo=UTC))
        self.assertTrue(repaired["repaired"])
        self.assertTrue(repaired["wrote"])
        ver = archive.verify_archive(day_dir, "2026-12-23")
        self.assertTrue(ver["ok"], ver["errors"])
        self.assertEqual(ver["lifecycle_status"], "OPEN")
        after = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")
        self.assertEqual([s["record_id"] for s in after["snapshots"]], good_snapshot_ids)
        audit = (day_dir.parent / "_audit" / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("recovered_after_interruption", audit)

    # 5 + 6. Idempotent export and no duplicate records
    def test_idempotent_export_and_no_duplicate_records(self):
        _, _, _, _ = self._build_day(sync_now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC))
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        checks_before = (day_dir / "checksums.sha256").read_text(encoding="utf-8")
        snap_before = (day_dir / "gsi_snapshots.jsonl").read_bytes()
        again = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                     datetime(2026, 12, 23, 15, 31, 0, tzinfo=UTC))
        self.assertFalse(again["wrote"])
        self.assertFalse(again["changed"])
        self.assertEqual((day_dir / "checksums.sha256").read_text(encoding="utf-8"), checks_before)
        self.assertEqual((day_dir / "gsi_snapshots.jsonl").read_bytes(), snap_before)
        # No duplicate record IDs in any JSONL file.
        for name in archive.JSONL_FILES:
            rows = archive._load_jsonl_file(day_dir / name)
            ids = [r["record_id"] for r in rows]
            self.assertEqual(len(ids), len(set(ids)), f"duplicate record IDs in {name}")
        manifest = json.loads((day_dir / "manifest.json").read_text(encoding="utf-8"))
        for name in archive.JSONL_FILES:
            self.assertEqual(manifest["record_counts"][name], len(archive._load_jsonl_file(day_dir / name)))
        # Re-running from SQLite after a second identical sync still matches the DB counts.
        expected_snaps = len(db.load_snapshots(self.conn))
        self.assertEqual(manifest["record_counts"]["gsi_snapshots.jsonl"], expected_snaps)

    # 7. Manifest consistency and content fields
    def test_manifest_consistency_and_required_fields(self):
        _, _, _, _ = self._build_day(sync_now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC))
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        manifest = json.loads((day_dir / "manifest.json").read_text(encoding="utf-8"))
        for key in (
            "schema_version", "archive_date", "mode", "simulated", "created_utc", "updated_utc",
            "finalized_utc", "lifecycle_status", "application_version", "database_schema_version",
            "model_config_hashes", "record_counts", "record_count_total", "files",
            "source_health_summary", "checkpoint",
        ):
            self.assertIn(key, manifest, key)
        self.assertEqual(manifest["archive_date"], "2026-12-23")
        self.assertEqual(manifest["mode"], "LIVE")
        self.assertEqual(manifest["database_schema_version"], db.SCHEMA_VERSION)
        self.assertEqual({f["file"] for f in manifest["files"]}, set(archive.CONTENT_FILES))
        for f in manifest["files"]:
            raw = (day_dir / f["file"]).read_bytes()
            self.assertEqual(f["bytes"], len(raw))
            self.assertEqual(f["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertIn(CID_COMP, manifest["model_config_hashes"])
        self.assertIn(CID_BASE, manifest["model_config_hashes"])
        sha = hashlib.sha256((day_dir / "manifest.json").read_bytes()).hexdigest()
        self.assertIn(f"{sha}  manifest.json", (day_dir / "checksums.sha256").read_text(encoding="utf-8"))
        self.assertEqual(manifest["checkpoint"]["last_cycle_id"], 165)

        raw_rows = archive._load_jsonl_file(day_dir / archive.RAW_FILE)
        self.assertEqual(len(raw_rows), 165 * 8)
        raw_rec = raw_rows[0]
        for key in ("record_id", "instrument", "symbol", "source_ts", "received_at", "observed_at",
                    "source", "source_name", "quality_status", "value", "payload"):
            self.assertIn(key, raw_rec, key)
        self.assertEqual(raw_rec["quality_status"], "OK")
        self.assertIsNotNone(raw_rec["source_ts"])
        self.assertNotEqual(raw_rec["source_ts"], raw_rec["received_at"])

        factor_rows = archive._load_jsonl_file(day_dir / archive.FACTOR_FILE)
        self.assertEqual(len(factor_rows), 165 * 4)  # composite 3 factors + baseline 1 per cycle
        sub = factor_rows[0]["subfeatures"][0]
        for key in ("raw_return", "median", "mad", "scale_floor", "baseline_n", "baseline_required",
                    "internal_weight", "z", "f", "status", "reason", "anchors", "scale_denominator"):
            self.assertIn(key, sub, key)
        for key in ("weight", "direction", "F", "weighted_contribution_points", "weighted_contribution_points"):
            self.assertIn(key, factor_rows[0], key)

        snaps = archive._load_jsonl_file(day_dir / archive.SNAPSHOT_FILE)
        self.assertEqual(len(snaps), 165 * 2)
        comp = next(s for s in snaps if s["config_id"] == CID_COMP and s["evaluated"])
        for key in ("raw_gsi", "smoothed_gsi", "momentum_baseline_raw_gsi",
                    "momentum_baseline_smoothed_gsi", "composite_minus_baseline_smoothed",
                    "config_id", "config_sha256", "model_version", "suppression_reason_codes",
                    "calculation_provenance"):
            self.assertIn(key, comp, key)
        self.assertEqual(comp["calculation_provenance"], "ORIGINAL_STORED")
        self.assertEqual(comp["suppression_reason_codes"], [])
        self.assertEqual(len(comp["config_sha256"]), 64)
        suppressed = next(s for s in snaps if s["suppressed"])
        self.assertIsNone(suppressed["smoothed_gsi"])
        self.assertTrue(suppressed["suppression_reason_codes"])

        outcomes = archive._load_jsonl_file(day_dir / archive.OUTCOME_FILE)
        self.assertTrue(outcomes)
        self.assertEqual({o["horizon_minutes"] for o in outcomes}, {15, 30, 60})
        oc = outcomes[0]
        for key in ("entry_ts", "entry_price", "horizon_minutes", "forward_return", "resolved_ts",
                    "resolution_status", "target_ts", "prediction_direction", "resolution_reason"):
            self.assertIn(key, oc, key)
        self.assertIn(oc["resolution_status"], ("PENDING", "RESOLVED", "UNRESOLVED"))

        health = archive._load_jsonl_file(day_dir / archive.HEALTH_FILE)
        self.assertEqual(len(health), 165 * 8)
        for key in ("endpoint", "available", "quality_status", "source_age_seconds",
                    "collection_failure", "last_success_utc", "http_status", "observed_at"):
            self.assertIn(key, health[0], key)
        self.assertEqual(set(manifest["source_health_summary"]), {
            "gold_usd", "silver_usd", "eur_per_usd", "gbp_per_usd",
            "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd",
        })

        config_doc = json.loads((day_dir / archive.CONFIG_FILE).read_text(encoding="utf-8"))
        models = {m["config_id"]: m for m in config_doc["models"]}
        self.assertIn(CID_COMP, models)
        self.assertEqual(models[CID_COMP]["config"]["factors"][0]["weight"], 0.6)
        self.assertTrue(models[CID_COMP]["used_in_archive_day"])

    # 8. SHA-256 verification + corruption detection + 9/10 regeneration from SQLite
    def test_sha256_corruption_detection_and_regeneration(self):
        _, _, _, _ = self._build_day(sync_now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC))
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-23")["ok"])
        # Corrupt the factor file.
        path = day_dir / archive.FACTOR_FILE
        original = path.read_bytes()
        path.write_bytes(original + b"\n{\"tampered\":true}\n")
        ver = archive.verify_archive(day_dir, "2026-12-23")
        self.assertFalse(ver["ok"])
        self.assertEqual(ver["lifecycle_status"], "INTEGRITY_ERROR")
        self.assertTrue(any("checksum mismatch" in e for e in ver["errors"]))
        # Corrupted content is not used by the reader.
        day = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23", include_factors=True)
        self.assertFalse(day["usable"])
        self.assertFalse(day["integrity"]["ok"])
        self.assertEqual(day["integrity"]["lifecycle_status"], "INTEGRITY_ERROR")
        self.assertEqual(day["snapshots"], [])
        self.assertEqual(day["factor_observations"], [])
        self.assertIn("integrity verification failed", day["warning"])
        # Listed archive dates also report the integrity error.
        listing = archive.list_archives(self.root, db.MODE_LIVE)
        self.assertEqual(listing["dates"][0]["lifecycle_status"], "INTEGRITY_ERROR")
        # Deterministic regeneration from SQLite restores valid content and is audited.
        regen = archive.regenerate_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
            now=datetime(2026, 12, 23, 15, 31, 0, tzinfo=UTC),
            reason="unit-test recovery of open-day corruption",
        )
        self.assertTrue(regen["regenerated"])
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-23", expected_mode=db.MODE_LIVE)["ok"])
        self.assertEqual(path.read_bytes(), original)
        audit = (day_dir.parent / "_audit" / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("regenerated", audit)

    # 11b. FINALIZED archive is immutable and records revisions instead of overwriting
    def test_finalized_archive_revision_and_no_silent_overwrite(self):
        cycles, _, _, _ = self._build_day(
            now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC),
            sync_now=datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC),
            resolve=True,
        )
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        ver = archive.verify_archive(day_dir, "2026-12-23")
        self.assertTrue(ver["ok"])
        self.assertEqual(ver["lifecycle_status"], "FINALIZED")
        original = digest_tree(day_dir)
        original_ids = [s["record_id"] for s in archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")["snapshots"]]
        # Late-arriving raw observation for the finalized day.
        late = make_cycles(1, start=datetime(2026, 12, 23, 15, 25, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, late)
        res = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                   datetime(2026, 12, 25, 12, 5, 0, tzinfo=UTC), check_finalized=True)
        self.assertEqual(res["status"], "FINALIZED")
        self.assertTrue(res["revision_recorded"])
        self.assertFalse(res["wrote"])
        # Original finalized files are byte-identical.
        self.assertEqual(digest_tree(day_dir), original)
        rev_dir = Path(res["revision"]["revision_dir"])
        self.assertTrue(rev_dir.is_dir())
        rev_ver = archive.verify_archive(rev_dir)
        self.assertTrue(rev_ver["ok"], rev_ver["errors"])
        self.assertEqual(rev_ver["lifecycle_status"], "REVISION")
        self.assertEqual(rev_ver["manifest"]["revision_of_archive_date"], "2026-12-23")
        self.assertEqual(rev_ver["manifest"]["calculation_provenance"], "RECALCULATED_REVISION")
        rev_snaps = archive._load_jsonl_file(rev_dir / archive.SNAPSHOT_FILE)
        self.assertEqual([s["record_id"] for s in rev_snaps], original_ids)
        rev_raw = archive._load_jsonl_file(rev_dir / archive.RAW_FILE)
        self.assertEqual(len(rev_raw), 165 * 8 + 8)
        audit_path = day_dir.parent / "_audit" / "audit.jsonl"
        self.assertIn("revision_recorded", audit_path.read_text(encoding="utf-8"))
        # Routine collector sync without explicit check does not rewrite a finalized archive.
        late2 = make_cycles(1, start=datetime(2026, 12, 23, 15, 26, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, late2)
        res2 = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                    datetime(2026, 12, 25, 12, 6, 0, tzinfo=UTC), check_finalized=False)
        self.assertFalse(res2["revision_recorded"])
        self.assertFalse(res2["wrote"])
        self.assertEqual(digest_tree(day_dir), original)

    def test_finalized_corruption_not_overwritten_until_regenerated(self):
        self._build_day(
            now=datetime(2026, 12, 23, 15, 30, 0, tzinfo=UTC),
            sync_now=datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC),
            resolve=True,
        )
        day_dir = self.root / "data" / "daily" / "2026-12-23"
        path = day_dir / archive.SNAPSHOT_FILE
        corrupted = path.read_bytes().replace(b"GSI_SNAPSHOT", b"GSI_SNAPSHOT!", 1)
        path.write_bytes(corrupted)
        res = sync(self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                   datetime(2026, 12, 25, 12, 5, 0, tzinfo=UTC))
        self.assertEqual(res["status"], "INTEGRITY_ERROR")
        self.assertFalse(res["wrote"])
        self.assertEqual(path.read_bytes(), corrupted, "finalized corrupted archive must not be overwritten")
        # Explicit regeneration preserves the corrupted original, then publishes a replacement.
        regen = archive.regenerate_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
            now=datetime(2026, 12, 25, 12, 6, 0, tzinfo=UTC),
            reason="unit-test recovery of finalized corruption",
        )
        self.assertEqual(regen["status"], "FINALIZED")
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-23", expected_mode=db.MODE_LIVE)["ok"])
        self.assertIsNotNone(regen.get("preserved_original_dir"))
        preserved = Path(regen["preserved_original_dir"])
        self.assertTrue(preserved.is_dir())
        self.assertEqual((preserved / archive.SNAPSHOT_FILE).read_bytes(), corrupted)


class TestArchiveIsolationAndServers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_root(cls._tmp.name)
        cls.configs = configs_for(cls.root)
        cls.now0 = datetime(2026, 12, 25, 18, 0, 0, tzinfo=UTC)
        # Simulated store spans two UTC days (22:00 day 1 -> 01:30 day 2).
        sim_end = datetime(2026, 12, 24, 1, 30, 0, tzinfo=UTC)
        cls.sim_summary = simulate_mod.create_simulated_database(
            cls.root, cls.configs, end=sim_end, minutes=210, seed=11, now=cls.now0
        )
        # Live store: two days at matching UTC times with enough future ticks
        # for resolved 15m outcomes, using a different config version on day 2.
        cls.live_day1 = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)
        cls.live_day2 = datetime(2026, 12, 24, 14, 0, 0, tzinfo=UTC)
        cycles1 = make_cycles(190, start=cls.live_day1, vary=True)
        cls.live_conn = db.connect(cls.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
        seed_cycles(cls.live_conn, cycles1)
        rebuild_now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
        pipeline.rebuild_state(cls.live_conn, cls.configs, now=rebuild_now)
        archive.sync_day(cls.root, cls.live_conn, cls.configs, db.MODE_LIVE, "2026-12-23",
                         now=datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC))
        # Commit the day-1 archive. Keep the original archived bytes for the
        # historical configuration preservation test.
        cls.day1_dir = cls.root / "data" / "daily" / "2026-12-23"
        cls.day1_original_manifest = json.loads((cls.day1_dir / "manifest.json").read_text(encoding="utf-8"))
        cls.day1_original_snaps = archive._load_jsonl_file(cls.day1_dir / archive.SNAPSHOT_FILE)

        # Modified configuration version for day 2 comparison.
        raw = json.loads((cls.root / "configs" / "gsi-free-composite@0.1.0.json").read_text(encoding="utf-8"))
        raw["model_version"] = "0.1.1"
        raw["config_id"] = "gsi-free-composite@0.1.1"
        raw["display_name"] = "Free-Data Composite GSI (v0.1.1 test variant)"
        raw["factors"][0]["weight"] = 0.55
        raw["factors"][1]["weight"] = 0.30
        raw["factors"][2]["weight"] = 0.15
        validated = validate_config(raw, source="test-variant")
        variant = dict(validated)
        variant["_sha256"] = hashlib.sha256(
            json.dumps(validated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        variant["_source_file"] = "test-variant.json"
        cls.variant_cfg = variant
        baseline = next(c for c in cls.configs if c["config_id"] == CID_BASE)
        cycles2 = make_cycles(190, start=cls.live_day2, vary=True)
        seed_cycles(cls.live_conn, cycles2)
        pipeline.rebuild_state(cls.live_conn, [variant, baseline], now=rebuild_now)
        archive.sync_day(cls.root, cls.live_conn, [variant, baseline], db.MODE_LIVE, "2026-12-24",
                         now=datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC))
        cls.live_conn.close()
        # Modify the current config file after archiving: historical views must
        # still show the archived original configuration and scores.
        raw_original = json.loads((cls.root / "configs" / "gsi-free-composite@0.1.0.json").read_text(encoding="utf-8"))
        raw_original["factors"][0]["weight"] = 0.50
        raw_original["factors"][1]["weight"] = 0.35
        (cls.root / "configs" / "gsi-free-composite@0.1.0.json").write_text(
            json.dumps(raw_original, indent=2), encoding="utf-8"
        )
        cls.server_configs = configs_for(cls.root)

        # Start simulated server (read-only archive API reads data/simulated/daily).
        cls.sim_server = cls._start_server(db.MODE_SIMULATED)
        cls.live_server = cls._start_server(db.MODE_LIVE)

    @classmethod
    def _start_server(cls, mode):
        srv = server_mod.create_server(
            cls.root, mode, host="127.0.0.1", port=0,
            context_fetchers=FAKE_CONTEXT_FETCHERS, now_fn=lambda: cls.now0,
        )
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        return srv, f"http://127.0.0.1:{port}", thread

    @classmethod
    def tearDownClass(cls):
        for srv, _, thread in (getattr(cls, "sim_server", None), getattr(cls, "live_server", None)):
            if srv is not None:
                srv.shutdown()
                srv.server_close()
                thread.join(timeout=5)
        for attempt in range(20):
            try:
                cls._tmp.cleanup()
                break
            except PermissionError:
                import time
                if attempt == 19:
                    raise
                time.sleep(0.25)

    def _get(self, server, path):
        srv, base, _ = server
        req = urllib.request.Request(base + path, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, dict(exc.headers.items()), exc.read()
            finally:
                exc.close()

    def _json(self, server, path):
        status, headers, body = self._get(server, path)
        self.assertEqual(status, 200, f"GET {path} -> {status}: {body[:300]!r}")
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertTrue(headers.get("Content-Type", "").startswith("application/json"))
        return json.loads(body.decode("utf-8"))

    # 16. Live/simulated archive isolation + automatic simulated archive creation
    def test_live_and_simulated_archives_are_isolated(self):
        live_base = archive.archive_paths(self.root, db.MODE_LIVE)["base"]
        sim_base = archive.archive_paths(self.root, db.MODE_SIMULATED)["base"]
        self.assertEqual(live_base, self.root / "data" / "daily")
        self.assertEqual(sim_base, self.root / "data" / "simulated" / "daily")
        self.assertEqual({p.name for p in live_base.iterdir() if p.is_dir() and not p.name.startswith("_")},
                         {"2026-12-23", "2026-12-24"})
        sim_dates = sorted(p.name for p in sim_base.iterdir() if p.is_dir() and not p.name.startswith("_"))
        self.assertEqual(sim_dates, ["2026-12-23", "2026-12-24"])
        for d in sim_dates:
            manifest = json.loads((sim_base / d / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["mode"], "SIMULATED")
            self.assertTrue(manifest["simulated"])
            self.assertIn("SIMULATED DATA", manifest["warning"])
            self.assertTrue(archive.verify_archive(sim_base / d, d)["ok"])
            newline = (sim_base / d / archive.SNAPSHOT_FILE).read_text(encoding="utf-8").splitlines()[0]
            snap = json.loads(newline)
            self.assertEqual(snap["data_mode"], "SIMULATED")
            self.assertTrue(snap["simulated"])
            live_dir = live_base / d
            self.assertTrue(archive.verify_archive(live_dir, d)["ok"])
            live_first = json.loads((live_dir / archive.SNAPSHOT_FILE).read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(live_first["data_mode"], "LIVE")
            self.assertFalse(live_first["simulated"])
        sim_list = self._json(self.sim_server, "/api/archive/dates")
        self.assertTrue(sim_list["simulated"])
        self.assertEqual(sim_list["mode"], "SIMULATED")
        self.assertEqual([d["archive_date"] for d in sim_list["dates"]], ["2026-12-24", "2026-12-23"])
        self.assertTrue(all(d["simulated"] for d in sim_list["dates"]))
        live_list = self._json(self.live_server, "/api/archive/dates")
        self.assertEqual(live_list["mode"], "LIVE")
        self.assertFalse(live_list["simulated"])
        self.assertEqual([d["archive_date"] for d in live_list["dates"]], ["2026-12-24", "2026-12-23"])
        self.assertTrue(all(not d["simulated"] for d in live_list["dates"]))
        # A date only in simulated archives is never served by the live server.
        status, _, _ = self._get(self.live_server, "/api/archive/day?date=2026-12-22")
        self.assertEqual(status, 404)

    # 13 + 15. Historical dashboard selection, archived configuration preservation
    def test_historical_selection_and_configuration_preservation(self):
        dates = self._json(self.live_server, "/api/archive/dates")
        self.assertIn("today_utc", dates)
        self.assertIn("yesterday_utc", dates)
        self.assertTrue(dates["read_only"])
        self.assertEqual([d["archive_date"] for d in dates["dates"]], ["2026-12-24", "2026-12-23"])
        self.assertTrue(all(d["lifecycle_status"] == "FINALIZED" for d in dates["dates"]))

        day = self._json(self.live_server, "/api/archive/day?date=2026-12-23")
        self.assertTrue(day["usable"])
        self.assertTrue(day["read_only"])
        self.assertEqual(day["archive_date"], "2026-12-23")
        self.assertEqual(day["mode"], "LIVE")
        self.assertEqual(day["manifest"]["lifecycle_status"], "FINALIZED")
        self.assertEqual(len(day["snapshots"]), 190 * 2)
        self.assertTrue(day["series"]["gold"])
        self.assertIn(CID_COMP, day["series"]["models"])
        self.assertIn(CID_BASE, day["series"]["models"])
        self.assertTrue(day["suppressed"])
        self.assertIn("factor_observation_count", day)
        # Archived scores and configuration are the original archived ones, not
        # recalculated with the modified current config file.
        comp_cfg = next(m for m in day["configuration"]["models"] if m["config_id"] == CID_COMP)
        self.assertEqual(comp_cfg["config_sha256"], self.day1_original_manifest["model_config_hashes"][CID_COMP][0])
        self.assertAlmostEqual(comp_cfg["config"]["factors"][0]["weight"], 0.6)
        self.assertAlmostEqual(comp_cfg["config"]["factors"][1]["weight"], 0.25)
        archived_comp = [s for s in self.day1_original_snaps if s["config_id"] == CID_COMP]
        served_comp = [s for s in day["snapshots"] if s["config_id"] == CID_COMP]
        self.assertEqual([s["raw_gsi"] for s in served_comp], [s["raw_gsi"] for s in archived_comp])
        self.assertEqual({s["config_sha256"] for s in served_comp},
                         {self.day1_original_manifest["model_config_hashes"][CID_COMP][0]})
        # Composite vs momentum baseline comparison fields are present in GSI snapshots.
        scored_comp = next(s for s in served_comp if s["evaluated"])
        self.assertIsNotNone(scored_comp["momentum_baseline_smoothed_gsi"])
        self.assertIsNotNone(scored_comp["composite_minus_baseline_smoothed"])
        # Outcomes with 15/30/60m statuses.
        horizons = {o["horizon_minutes"] for o in day["outcomes"]}
        self.assertEqual(horizons, {15, 30, 60})
        self.assertTrue(any(o["resolution_status"] == "RESOLVED" for o in day["outcomes"]))
        # Selected snapshot factor contributions from the archive.
        factors = self._json(
            self.live_server,
            f"/api/archive/day?date=2026-12-23&include_factors=1&config_id={CID_COMP}&cycle_id={scored_comp['cycle_id']}",
        )
        obs = factors["factor_observations"]
        self.assertEqual(len(obs), 3)
        self.assertEqual({f["factor_id"] for f in obs}, {"gold_momentum", "synthetic_usd", "silver_confirmation"})
        for f in obs:
            for key in ("weight", "direction", "F", "weighted_contribution_points", "subfeatures"):
                self.assertIn(key, f)
            for sub in f["subfeatures"]:
                self.assertIn("raw_return", sub)
                self.assertIn("median", sub)
                self.assertIn("mad", sub)
                self.assertIn("scale_floor", sub)
                self.assertIn("baseline_n", sub)
                self.assertIn("internal_weight", sub)
        # Raw data and source health are available on request.
        raw_day = self._json(self.live_server, "/api/archive/day?date=2026-12-23&include_raw=1")
        self.assertEqual(raw_day["raw_market_data_count"], 190 * 8)
        self.assertTrue(raw_day["source_health_summary"]["gold_usd"]["ok"] > 0)
        # Missing date and bad params.
        status, _, body = self._get(self.live_server, "/api/archive/day?date=2026-12-22")
        self.assertEqual(status, 404)
        self.assertIn("archive not found", json.loads(body)["error"])
        status, _, _ = self._get(self.live_server, "/api/archive/day?date=2026-13-99")
        self.assertEqual(status, 400)

    # 14. Read-only historical browsing (GETs never change DB or archive files)
    def test_historical_browsing_is_read_only(self):
        db_before = digest_tree(self.root / "data")
        live_db = self.root / "runtime" / "live.sqlite3"
        db_file_before = (hashlib.sha256(live_db.read_bytes()).hexdigest(), live_db.stat().st_size)
        paths = [
            "/api/archive/dates",
            "/api/archive/day?date=2026-12-23",
            "/api/archive/day?date=2026-12-23&include_raw=1&include_factors=1",
            "/api/archive/day?date=2026-12-24",
            "/api/archive/compare?a=2026-12-23&b=2026-12-24",
            "/api/archive/export?date=2026-12-23&format=csv",
            "/api/archive/export?date=2026-12-23&format=json",
            "/api/archive/export?date=2026-12-23&format=zip",
        ]
        for path in paths:
            status, headers, body = self._get(self.live_server, path)
            self.assertEqual(status, 200, f"{path}: {body[:200]!r}")
            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(digest_tree(self.root / "data"), db_before)
        self.assertEqual(
            (hashlib.sha256(live_db.read_bytes()).hexdigest(), live_db.stat().st_size),
            db_file_before,
        )
        # Non-GET methods stay refused for archive routes.
        status, headers, _ = self._get(self.live_server, "/api/archive/day?date=2026-12-23")
        self.assertEqual(status, 200)
        req = urllib.request.Request(self.live_server[1] + "/api/archive/day?date=2026-12-23", method="POST")
        try:
            urllib.request.urlopen(req, timeout=10)
            self.fail("POST should be refused")
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 405)
            exc.close()

    # 17. Historical comparisons: days, sessions, models, config versions
    def test_historical_comparisons(self):
        # Composite vs momentum baseline on the same day and session.
        cmp_models = self._json(
            self.live_server,
            f"/api/archive/compare?a=2026-12-23&model_a={CID_COMP}&model_b={CID_BASE}",
        )
        self.assertTrue(cmp_models["same_day"])
        self.assertEqual(cmp_models["matching_key"], "as_of")
        self.assertEqual(cmp_models["side_a"]["model_version"], "0.1.0")
        self.assertEqual(cmp_models["side_b"]["model_version"], "0.1.0")
        self.assertEqual(cmp_models["side_a"]["config_id"], CID_COMP)
        self.assertEqual(cmp_models["side_b"]["config_id"], CID_BASE)
        self.assertGreater(cmp_models["matched"]["matched_observations"], 0)
        self.assertEqual(cmp_models["matched"]["matched_scored_observations"], 40)
        self.assertGreater(cmp_models["side_a"]["metrics"]["scored_n"], 0)
        self.assertIn("15", cmp_models["matched"]["horizons"])
        self.assertGreater(cmp_models["matched"]["horizons"]["15"]["both_resolved_n"], 0)
        self.assertIsNotNone(cmp_models["matched"]["horizons"]["15"]["mean_forward_return_a"])

        # Two days, same model, matched by exact UTC time-of-day.
        cmp_days = self._json(
            self.live_server,
            f"/api/archive/compare?a=2026-12-23&b=2026-12-24&model_a={CID_BASE}&model_b={CID_BASE}",
        )
        self.assertFalse(cmp_days["same_day"])
        self.assertEqual(cmp_days["matching_key"], "time_of_day_utc")
        self.assertEqual(cmp_days["matched"]["matched_scored_observations"], 40)
        self.assertEqual(cmp_days["matched"]["only_a"], 0)
        self.assertEqual(cmp_days["matched"]["only_b"], 0)
        self.assertGreater(cmp_days["matched"]["horizons"]["15"]["both_resolved_n"], 0)

        # Different model configuration versions across days.
        cmp_versions = self._json(
            self.live_server,
            "/api/archive/compare?a=2026-12-23&b=2026-12-24"
            f"&model_a={CID_COMP}&model_b=gsi-free-composite@0.1.1",
        )
        self.assertEqual(cmp_versions["side_a"]["model_version"], "0.1.0")
        self.assertEqual(cmp_versions["side_b"]["model_version"], "0.1.1")
        self.assertNotEqual(cmp_versions["side_a"]["config_sha256"], cmp_versions["side_b"]["config_sha256"])
        self.assertEqual(cmp_versions["matched"]["matched_scored_observations"], 40)
        self.assertIn("config_sha256", cmp_versions["side_a"])
        self.assertIn("config_sha256", cmp_versions["side_b"])

        # Different intraday sessions on the same day: no interpolation, so
        # disjoint sessions have zero matched observations and are reported.
        overlap_sessions = self._json(
            self.live_server,
            f"/api/archive/compare?a=2026-12-23&session_a=overlap&model_a={CID_COMP}&model_b={CID_BASE}",
        )
        self.assertEqual(overlap_sessions["side_a"]["session"], ["overlap"])
        self.assertGreater(overlap_sessions["side_a"]["metrics"]["scored_n"], 0)
        # Explicit disjoint session filters yield no matched observations.
        import urllib.parse
        q = urllib.parse.urlencode({
            "a": "2026-12-23", "session_a": "overlap", "session_b": "asia",
            "model_a": CID_COMP, "model_b": CID_COMP,
        })
        disjoint = self._json(self.live_server, "/api/archive/compare?" + q)
        self.assertEqual(disjoint["matched"]["matched_observations"], 0)
        self.assertIsNone(disjoint["matched"]["mean_spread_b_minus_a"])
        for note in disjoint["notes"]:
            self.assertIsInstance(note, str)
        # Bad comparison inputs.
        status, _, body = self._get(self.live_server, "/api/archive/compare?a=2026-12-23&model_a=does-not-exist")
        self.assertEqual(status, 400)
        self.assertIn("no archived model matches", json.loads(body)["error"])
        status, _, _ = self._get(self.live_server, "/api/archive/compare?a=2026-12-23&session_a=bogus")
        self.assertEqual(status, 400)
        status, _, _ = self._get(self.live_server, "/api/archive/compare?a=2026-12-20")
        self.assertEqual(status, 404)

    # 18. Export selected day's dataset (CSV / JSON / ZIP)
    def test_export_selected_day_dataset(self):
        status, headers, body = self._get(self.live_server, "/api/archive/export?date=2026-12-23&format=csv")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/csv"))
        self.assertIn('filename="gsi-archive-live-2026-12-23.csv"', headers["Content-Disposition"])
        text = body.decode("utf-8")
        self.assertIn("as_of_utc", text.splitlines()[0])
        self.assertEqual(len(text.strip().splitlines()), 1 + 190 * 2)

        status, headers, body = self._get(self.live_server, "/api/archive/export?date=2026-12-23&format=json")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["archive_date"], "2026-12-23")
        self.assertEqual(payload["export_format"], "json")
        self.assertEqual(len(payload["snapshots"]), 380)
        self.assertEqual(len(payload["factor_observations"]), 190 * 4)
        self.assertEqual(len(payload["raw_market_data"]), 190 * 8)
        self.assertEqual(payload["configuration"]["schema_version"], "gsi.archive-configuration/0.1")

        status, headers, body = self._get(self.live_server, "/api/archive/export?date=2026-12-23&format=zip")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("application/zip"))
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            names = set(zf.namelist())
            self.assertEqual(names, {f"2026-12-23/{n}" for n in archive.REQUIRED_FILES})
        status, _, body = self._get(self.live_server, "/api/archive/export?date=2026-12-23&format=xml")
        self.assertEqual(status, 400)
        self.assertIn("format must be json, csv or zip", json.loads(body)["error"])
        status, _, _ = self._get(self.live_server, "/api/archive/export?date=2026-12-20&format=json")
        self.assertEqual(status, 404)

    # Corrupted archive served by API: integrity warning, no data used
    def test_corrupted_archive_api_warning_and_conflict(self):
        # Use the simulated 2026-12-24 archive for this destructive check, then
        # regenerate it from the simulated SQLite store.
        sim_base = archive.archive_paths(self.root, db.MODE_SIMULATED)["base"]
        day_dir = sim_base / "2026-12-24"
        path = day_dir / archive.SNAPSHOT_FILE
        original = path.read_bytes()
        path.write_bytes(original + b"\n{\"bad\":true}\n")
        status, _, body = self._get(self.sim_server, "/api/archive/day?date=2026-12-24")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertFalse(payload["usable"])
        self.assertFalse(payload["integrity"]["ok"])
        self.assertEqual(payload["integrity"]["lifecycle_status"], "INTEGRITY_ERROR")
        self.assertEqual(payload["snapshots"], [])
        self.assertIn("integrity verification failed", payload["warning"])
        status, _, body = self._get(self.sim_server, "/api/archive/export?date=2026-12-24&format=json")
        self.assertEqual(status, 409)
        self.assertIn("integrity verification failed", json.loads(body)["error"])
        status, _, body = self._get(self.sim_server, "/api/archive/compare?a=2026-12-24&b=2026-12-23")
        self.assertEqual(status, 409)
        # Regenerate from the isolated simulated SQLite store and confirm recovery.
        sim_conn = db.connect(self.root / "runtime" / "simulated.sqlite3", mode=db.MODE_SIMULATED)
        try:
            regen = archive.regenerate_day(
                self.root, sim_conn, self.server_configs, db.MODE_SIMULATED, "2026-12-24",
                now=self.now0, reason="unit-test API recovery after simulated corruption",
            )
            self.assertTrue(regen["regenerated"])
        finally:
            sim_conn.close()
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-24", expected_mode=db.MODE_SIMULATED)["ok"])
        status, _, body = self._get(self.sim_server, "/api/archive/day?date=2026-12-24")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["usable"])


class TestArchiveAdversarialCorrections(unittest.TestCase):
    """Regression coverage for Step 0A adversarial audit corrections."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.configs = configs_for(self.root)
        self.conn = db.connect(self.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _finalized_day(self, date="2026-12-23"):
        cycles = make_cycles(165, start=datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, cycles)
        # Resolve outcomes past the finalize window so the day can leave PROVISIONAL.
        finalize_now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
        pipeline.rebuild_state(self.conn, self.configs, now=finalize_now)
        res = archive.sync_archives(
            self.root, self.conn, self.configs, db.MODE_LIVE,
            now=finalize_now, dates=[date], resolve=True, check_finalized=True,
        )["results"][0]
        self.assertEqual(res["status"], "FINALIZED", res)
        return self.root / "data" / "daily" / date

    def test_regenerate_requires_reason_and_preserves_valid_finalized(self):
        day_dir = self._finalized_day()
        original = digest_tree(day_dir)
        with self.assertRaises(ValueError):
            archive.regenerate_day(
                self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
                now=datetime(2026, 12, 25, 12, 10, 0, tzinfo=UTC), reason="",
            )
        regen = archive.regenerate_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
            now=datetime(2026, 12, 25, 12, 10, 0, tzinfo=UTC),
            reason="adversarial: replace finalized with audited regeneration",
        )
        self.assertTrue(regen["regenerated"])
        self.assertIsNotNone(regen["preserved_original_dir"])
        preserved = Path(regen["preserved_original_dir"])
        self.assertTrue((preserved / "preservation_note.json").is_file())
        for name, digest in original.items():
            self.assertEqual(
                hashlib.sha256((preserved / name).read_bytes()).hexdigest(), digest, name
            )
        self.assertTrue(archive.verify_archive(day_dir, "2026-12-23", expected_mode=db.MODE_LIVE)["ok"])
        # Repeated regeneration preserves the previous canonical bytes again.
        before_second = digest_tree(day_dir)
        regen2 = archive.regenerate_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, "2026-12-23",
            now=datetime(2026, 12, 25, 12, 11, 0, tzinfo=UTC),
            reason="adversarial: repeated regeneration",
        )
        preserved2 = Path(regen2["preserved_original_dir"])
        for name, digest in before_second.items():
            self.assertEqual(
                hashlib.sha256((preserved2 / name).read_bytes()).hexdigest(), digest, name
            )

    def test_same_config_id_weight_change_rejected_before_historical_rebuild(self):
        cycles = make_cycles(40, start=datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, cycles)
        pipeline.rebuild_state(self.conn, self.configs, now=datetime(2026, 12, 23, 14, 30, 0, tzinfo=UTC))
        snaps_before = db.load_snapshots(self.conn)
        outcomes_before = len(db.load_outcomes(self.conn))
        raw = json.loads((self.root / "configs" / "gsi-free-composite@0.1.0.json").read_text(encoding="utf-8"))
        raw["factors"][0]["weight"] = 0.50
        raw["factors"][1]["weight"] = 0.35
        (self.root / "configs" / "gsi-free-composite@0.1.0.json").write_text(
            json.dumps(raw, indent=2), encoding="utf-8"
        )
        mutated = configs_for(self.root)
        with self.assertRaises(db.ConfigIdentityError):
            pipeline.rebuild_state(self.conn, mutated, now=datetime(2026, 12, 23, 14, 31, 0, tzinfo=UTC))
        self.assertEqual(len(db.load_snapshots(self.conn)), len(snaps_before))
        self.assertEqual(len(db.load_outcomes(self.conn)), outcomes_before)
        # New version/config_id is accepted and does not delete the old identity.
        raw["model_version"] = "0.1.2"
        raw["config_id"] = "gsi-free-composite@0.1.2"
        validated = validate_config(raw, source="variant")
        variant = dict(validated)
        variant["_sha256"] = hashlib.sha256(
            json.dumps(validated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        variant["_source_file"] = "variant.json"
        baseline = next(c for c in self.configs if c["config_id"] == CID_BASE)
        pipeline.rebuild_state(
            self.conn, [variant, baseline], now=datetime(2026, 12, 23, 14, 32, 0, tzinfo=UTC)
        )
        ids = {s["config_id"] for s in db.load_snapshots(self.conn)}
        self.assertIn(CID_COMP, ids)
        self.assertIn("gsi-free-composite@0.1.2", ids)

    def test_wrong_mode_archive_rejected_on_live_and_simulated_reads(self):
        live_day = self._finalized_day("2026-12-23")
        simulate_mod.create_simulated_database(
            self.root, self.configs,
            end=datetime(2026, 12, 23, 16, 0, 0, tzinfo=UTC),
            minutes=90, seed=7, now=datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC),
        )
        sim_day = self.root / "data" / "simulated" / "daily" / "2026-12-23"
        self.assertTrue(sim_day.is_dir())

        # Plant a valid simulated archive into the live directory tree.
        live_probe = self.root / "data" / "daily" / "2026-12-22"
        shutil.copytree(sim_day, live_probe)
        # Simulated fixture uses archive_date 2026-12-23; rewrite folder date check
        # by copying into a same-date live path after moving the real live day aside.
        live_aside = self.root / "data" / "daily" / "_aside_live"
        shutil.move(str(live_day), str(live_aside))
        shutil.copytree(sim_day, live_day)
        ver_live = archive.verify_archive(live_day, "2026-12-23", expected_mode=db.MODE_LIVE)
        self.assertFalse(ver_live["ok"])
        self.assertTrue(any("does not match expected" in e for e in ver_live["errors"]))
        day = archive.read_day(self.root, db.MODE_LIVE, "2026-12-23")
        self.assertFalse(day["usable"])
        self.assertEqual(day["mode"], "LIVE")
        self.assertFalse(day["simulated"])
        self.assertIn("mode does not match", day["warning"])
        with self.assertRaises(archive.ArchiveIntegrityError):
            archive.export_day(self.root, db.MODE_LIVE, "2026-12-23", "json")

        # Reverse: plant the preserved live archive into the simulated tree.
        shutil.rmtree(sim_day)
        shutil.copytree(live_aside, sim_day)
        ver_sim = archive.verify_archive(sim_day, "2026-12-23", expected_mode=db.MODE_SIMULATED)
        self.assertFalse(ver_sim["ok"])
        self.assertTrue(any("does not match expected" in e for e in ver_sim["errors"]))
        sim_read = archive.read_day(self.root, db.MODE_SIMULATED, "2026-12-23")
        self.assertFalse(sim_read["usable"])
        self.assertEqual(sim_read["mode"], "SIMULATED")
        self.assertTrue(sim_read["simulated"])
        with self.assertRaises(archive.ArchiveIntegrityError):
            archive.export_day(self.root, db.MODE_SIMULATED, "2026-12-23", "zip")

    def test_concurrent_sync_and_interrupted_publish_recovery(self):
        cycles = make_cycles(80, start=datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC), vary=True)
        seed_cycles(self.conn, cycles)
        pipeline.rebuild_state(self.conn, self.configs, now=datetime(2026, 12, 23, 14, 50, 0, tzinfo=UTC))
        date = "2026-12-23"
        errors: list[BaseException] = []
        results: list[dict] = []

        def worker():
            try:
                conn = db.connect(self.root / "runtime" / "live.sqlite3", mode=db.MODE_LIVE)
                try:
                    results.append(
                        archive.sync_day(
                            self.root, conn, self.configs, db.MODE_LIVE, date,
                            now=datetime(2026, 12, 23, 14, 55, 0, tzinfo=UTC),
                        )
                    )
                finally:
                    conn.close()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertFalse(errors, errors)
        self.assertEqual(len(results), 4)
        day_dir = self.root / "data" / "daily" / date
        ver = archive.verify_archive(day_dir, date, expected_mode=db.MODE_LIVE)
        self.assertTrue(ver["ok"], ver["errors"])
        # Interrupted publication: leave a corrupt staging folder; the next
        # publish must clean orphans and leave a complete verified archive.
        staging = day_dir.parent / f".staging-{date}-deadbeef"
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(day_dir, staging)
        (staging / archive.MANIFEST_FILE).write_text("{not-json", encoding="utf-8")
        # Force a rewrite by bumping the evaluation clock past day-end.
        res = archive.sync_day(
            self.root, self.conn, self.configs, db.MODE_LIVE, date,
            now=datetime(2026, 12, 24, 0, 5, 0, tzinfo=UTC),
        )
        self.assertTrue(archive.verify_archive(day_dir, date, expected_mode=db.MODE_LIVE)["ok"])
        self.assertFalse(staging.exists(), "orphan staging dirs must be cleaned on publish")
        self.assertIn(res["status"], ("OPEN", "PROVISIONAL", "FINALIZED"))


if __name__ == "__main__":
    unittest.main()
