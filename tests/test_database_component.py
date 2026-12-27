"""WP-1 standalone database component tests (disposable synthetic data only)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gsi import db
from gsi import database_component as dc

TS = "2026-12-27T00:00:00.000000Z"
CONFIG_HASH = "a" * 64


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def add_cycle(conn: sqlite3.Connection, key: str, *, with_snapshot: bool = True) -> None:
    cur = conn.execute(
        "INSERT INTO raw_cycles(dedupe_key, received_at, completed_at, source, payload, ingested_at) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        (key, TS, TS, "synthetic-test", json.dumps({"key": key}), TS),
    )
    if with_snapshot:
        conn.execute(
            "INSERT INTO snapshots(cycle_id, config_id, as_of, config_sha256, raw_gsi, smoothed_gsi, "
            "evaluated, payload) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (cur.lastrowid, "test@0.1.0", TS, CONFIG_HASH, 50.0, 50.0, 1, "{}"),
        )


def make_source(root: Path, name: str = "synthetic-source.sqlite3", rows: int = 1) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    conn = db.connect(path, mode=db.MODE_SIMULATED)
    for i in range(rows):
        add_cycle(conn, f"key-{i}")
    conn.commit()
    conn.close()
    return path


class BaseComponentTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.source = make_source(self.root / "work")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def publish(self, **kwargs):
        return dc.publish_database_component(self.root, self.source, **kwargs)


class SnapshotCreationTests(BaseComponentTest):
    def test_publish_creates_exact_component_and_receipt(self) -> None:
        result = self.publish(snapshot_id="snap-ok", logical_snapshot_id="logical-ok")
        self.assertTrue(result["content_valid"])
        self.assertEqual(result["content_state"], "CONTENT_VALID")
        self.assertEqual(result["namespace_durability"], "UNPROVEN")
        self.assertEqual(result["namespace_durability_state"], "NAMESPACE_DURABILITY_UNPROVEN")
        self.assertEqual(result["publication_evidence_state"], "PUBLICATION_OUTCOME_RECORDED")
        self.assertEqual(result["generation_visibility"], "GENERATION_VISIBLE")
        component = self.root / "components" / "database" / "snap-ok"
        self.assertEqual(
            {p.name for p in component.iterdir()},
            {"snapshot.sqlite3", "component.json", "checksums.sha256"},
        )
        self.assertTrue((self.root / "components" / "receipts" / "snap-ok.json").is_file())
        check = dc.verify_component(component, expected_snapshot_id="snap-ok")
        self.assertTrue(check["ok"], check["errors"])
        self.assertEqual(check["snapshot_verification"]["journal_mode"], "delete")
        self.assertTrue(check["snapshot_verification"]["self_contained"])

    def test_wal_source_with_uncheckpointed_rows_is_captured(self) -> None:
        source = make_source(self.root / "wal-source")
        writer = db.connect(source, mode=db.MODE_SIMULATED)
        add_cycle(writer, "wal-uncheckpointed")
        writer.commit()
        self.assertEqual(writer.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        try:
            result = dc.publish_database_component(self.root, source, snapshot_id="snap-wal")
        finally:
            writer.close()
        self.assertTrue(result["content_valid"])
        component = self.root / "components" / "database" / "snap-wal"
        check = dc.verify_component(component)
        self.assertTrue(check["ok"], check["errors"])
        self.assertEqual(check["metadata"]["database"]["table_row_counts"]["raw_cycles"], 2)

    def test_snapshot_while_synthetic_writer_commits(self) -> None:
        source = make_source(self.root / "concurrent-source")
        started = threading.Event()
        errors: list[BaseException] = []

        def writer() -> None:
            conn = db.connect(source, mode=db.MODE_SIMULATED)
            try:
                started.set()
                for i in range(35):
                    add_cycle(conn, f"concurrent-{i}")
                    conn.commit()
                    time.sleep(0.003)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                conn.close()

        thread = threading.Thread(target=writer)
        thread.start()
        started.wait(5)
        result = dc.publish_database_component(self.root, source, snapshot_id="snap-concurrent")
        thread.join(30)
        self.assertEqual(errors, [])
        self.assertTrue(result["content_valid"])
        component = self.root / "components" / "database" / "snap-concurrent"
        check = dc.verify_component(component)
        self.assertTrue(check["ok"], check["errors"])
        counts = check["metadata"]["database"]["table_row_counts"]
        self.assertEqual(counts["raw_cycles"], counts["snapshots"])
        self.assertGreaterEqual(counts["raw_cycles"], 1)

    def test_truncated_snapshot_is_rejected(self) -> None:
        self.publish(snapshot_id="snap-trunc")
        original = self.root / "components" / "database" / "snap-trunc" / "snapshot.sqlite3"
        broken = self.root / "truncated.sqlite3"
        broken.write_bytes(original.read_bytes()[:200])
        result = dc.verify_snapshot(broken)
        self.assertFalse(result["ok"])

    def test_schema_and_structure_mismatch_is_rejected(self) -> None:
        bad_schema = self.root / "bad-schema.sqlite3"
        conn = db.connect(bad_schema, mode=db.MODE_SIMULATED)
        db.set_meta(conn, "schema_version", "999")
        conn.commit()
        conn.close()
        result = dc.verify_snapshot(bad_schema)
        self.assertFalse(result["ok"])
        self.assertTrue(any("schema_version" in e for e in result["errors"]))

        missing_table = self.root / "missing-table.sqlite3"
        conn = db.connect(missing_table, mode=db.MODE_SIMULATED)
        conn.execute("DROP TABLE outcomes")
        conn.commit()
        conn.close()
        result = dc.verify_snapshot(missing_table)
        self.assertFalse(result["ok"])
        self.assertTrue(any("required table missing" in e for e in result["errors"]))

    def test_source_unavailable_cleans_only_own_staging(self) -> None:
        orphan = self.root / "components" / "database" / ".staging-pre-existing"
        orphan.mkdir(parents=True)
        sentinel = orphan / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        with self.assertRaises(dc.ComponentError):
            dc.publish_database_component(self.root, self.root / "does-not-exist.sqlite3")
        staging_entries = list((self.root / "components" / "database").glob(".staging-*"))
        self.assertEqual(staging_entries, [orphan])
        self.assertTrue(sentinel.is_file())

    def test_interrupted_snapshot_creation_cleans_staging(self) -> None:
        with mock.patch.object(dc, "_create_snapshot", side_effect=dc.ComponentError("injected")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-interrupted")
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        self.assertFalse((self.root / "components" / "database" / "snap-interrupted").exists())

    def test_live_named_path_is_rejected_without_publishing(self) -> None:
        live_named = make_source(self.root / "work", name="live.sqlite3")
        with self.assertRaises(dc.ComponentError):
            dc.publish_database_component(self.root, live_named, snapshot_id="snap-live")
        self.assertFalse((self.root / "components" / "database" / "snap-live").exists())


class MetadataAndHashTests(BaseComponentTest):
    def test_component_metadata_fields_and_no_self_hash(self) -> None:
        result = self.publish(
            snapshot_id="snap-meta",
            logical_snapshot_id="logical-meta",
        )
        component = Path(result["component_path"])
        meta_bytes = (component / "component.json").read_bytes()
        meta = json.loads(meta_bytes)
        for key in (
            "format_version", "snapshot_id", "logical_snapshot_id", "artifact_type", "set_id",
            "od10_complete", "archive_tree_included", "od10_statement", "snapshot", "capture",
            "source_identity", "application", "database", "verification", "created_utc",
        ):
            self.assertIn(key, meta)
        self.assertIsNone(meta["set_id"])
        self.assertIs(meta["od10_complete"], False)
        self.assertIs(meta["archive_tree_included"], False)
        self.assertIn("NOT a complete OD-10 backup", meta["od10_statement"])
        self.assertEqual(meta["snapshot"]["filename"], "snapshot.sqlite3")
        self.assertEqual(meta["namespace_durability"], "UNPROVEN")
        self.assertNotIn(hashlib.sha256(meta_bytes).hexdigest(), json.dumps(meta))
        self.assertNotIn("component_sha256", meta)

    def test_checksum_mismatch_and_missing_file_are_detected(self) -> None:
        result = self.publish(snapshot_id="snap-check")
        component = Path(result["component_path"])
        snapshot = component / "snapshot.sqlite3"
        original = snapshot.read_bytes()
        snapshot.write_bytes(original + b"x")
        check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("checksum mismatch" in e for e in check["errors"]))
        snapshot.write_bytes(original)
        (component / "component.json").unlink()
        check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("missing authoritative files" in e for e in check["errors"]))

    def test_malformed_component_json_and_extra_file_are_rejected(self) -> None:
        result = self.publish(snapshot_id="snap-malformed-meta")
        component = Path(result["component_path"])
        (component / "component.json").write_text("{not json", encoding="utf-8")
        check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("cannot parse component.json" in e for e in check["errors"]))
        result2 = self.publish(snapshot_id="snap-extra")
        component2 = Path(result2["component_path"])
        (component2 / "unexpected.txt").write_text("x", encoding="utf-8")
        check2 = dc.verify_component(component2)
        self.assertFalse(check2["ok"])
        self.assertTrue(any("unexpected component entries" in e for e in check2["errors"]))

    def test_checksum_duplicate_and_path_traversal_entries_are_rejected(self) -> None:
        result = self.publish(snapshot_id="snap-traversal")
        component = Path(result["component_path"])
        snapshot_hash = sha256_file(component / "snapshot.sqlite3")
        component_hash = sha256_file(component / "component.json")
        checksums = component / "checksums.sha256"
        checksums.write_text(
            f"{snapshot_hash}  snapshot.sqlite3\n"
            f"{snapshot_hash}  snapshot.sqlite3\n"
            f"{'b' * 64}  ../snapshot.sqlite3\n"
            f"{component_hash}  component.json\n",
            encoding="utf-8",
        )
        check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("more than once" in e for e in check["errors"]))
        self.assertTrue(any("unsafe entry" in e for e in check["errors"]))

    def test_duplicate_snapshot_id_is_rejected_and_original_retained(self) -> None:
        first = self.publish(snapshot_id="snap-dup")
        with self.assertRaises(dc.ComponentError):
            self.publish(snapshot_id="snap-dup")
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])

    def test_same_logical_snapshot_copy_preserves_identity(self) -> None:
        first = self.publish(snapshot_id="snap-copy-1", logical_snapshot_id="logical-copy")
        second = self.publish(snapshot_id="snap-copy-2", logical_snapshot_id="logical-copy")
        v1 = dc.verify_component(Path(first["component_path"]))
        v2 = dc.verify_component(Path(second["component_path"]))
        self.assertTrue(v1["ok"] and v2["ok"])
        self.assertEqual(v1["logical_snapshot_id"], v2["logical_snapshot_id"])
        self.assertEqual(v1["snapshot_sha256"], v2["snapshot_sha256"])
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["logical_identity_conflicts"], [])
        self.assertEqual(len(scan["components"]), 2)
        self.assertFalse(any(c.get("logical_identity_conflict") for c in scan["components"]))

    def test_same_logical_id_with_different_hash_is_rejected(self) -> None:
        first = self.publish(snapshot_id="snap-id-1", logical_snapshot_id="logical-conflict")
        conn = db.connect(self.source, mode=db.MODE_SIMULATED)
        add_cycle(conn, "extra-row-changes-image")
        conn.commit()
        conn.close()
        with self.assertRaises(dc.ComponentError):
            self.publish(snapshot_id="snap-id-2", logical_snapshot_id="logical-conflict")
        self.assertFalse((self.root / "components" / "database" / "snap-id-2").exists())
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        self.assertTrue(
            dc.validate_logical_snapshot_identity([
                {"logical_snapshot_id": "logical-x", "snapshot_sha256": "a" * 64},
                {"logical_snapshot_id": "logical-x", "snapshot_sha256": "b" * 64},
            ])
        )


class StagingAndPublicationTests(BaseComponentTest):
    def test_staging_and_final_are_same_volume_siblings(self) -> None:
        real_rename = os.rename
        observed: list[tuple[Path, Path]] = []

        def recording_rename(src, dst):
            observed.append((Path(src), Path(dst)))
            return real_rename(src, dst)

        with mock.patch.object(dc.os, "rename", side_effect=recording_rename):
            result = self.publish(snapshot_id="snap-rename")
        self.assertTrue(result["content_valid"])
        component_renames = [(s, d) for s, d in observed if d.name == "snap-rename"]
        self.assertEqual(len(component_renames), 1)
        src, dst = component_renames[0]
        self.assertEqual(src.parent, dst.parent)
        self.assertEqual(src.name.startswith(".staging-"), True)

    def test_concurrent_job_lock_collision(self) -> None:
        lock_path = dc.component_paths(self.root)["locks"] / "snap-lock.lock"
        with dc._ComponentLock(lock_path, timeout=0.2):
            with mock.patch.object(dc, "LOCK_TIMEOUT_SECONDS", 0.2):
                with self.assertRaises(TimeoutError):
                    self.publish(snapshot_id="snap-lock")
        self.assertFalse((self.root / "components" / "database" / "snap-lock").exists())

    def test_publication_failure_before_visibility_is_recorded(self) -> None:
        real_rename = os.rename
        final = self.root / "components" / "database" / "snap-fail"

        def fail_component_rename(src, dst):
            if Path(dst) == final:
                raise OSError("injected publication failure")
            return real_rename(src, dst)

        with mock.patch.object(dc.os, "rename", side_effect=fail_component_rename):
            with self.assertRaises(dc.PublicationError) as ctx:
                self.publish(snapshot_id="snap-fail")
        self.assertFalse(final.exists())
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        receipt_path = self.root / "components" / "receipts" / "snap-fail.json"
        self.assertTrue(receipt_path.is_file())
        self.assertEqual(str(receipt_path), ctx.exception.receipt_path)
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(receipt["publication_operation_result"], "FAILED")
        self.assertEqual(receipt["publication_evidence_state"], "PUBLICATION_OUTCOME_RECORDED")
        self.assertEqual(receipt["namespace_durability"], "UNPROVEN")
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["missing_expected_generations"], [])
        failed = [x for x in scan["absent_generations"] if x["snapshot_id"] == "snap-fail"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(
            failed[0]["state"],
            "PUBLICATION_OPERATION_REPORTED_FAILED_NO_GENERATION_VISIBLE",
        )
        self.assertEqual(failed[0]["generation_visibility"], "NO_VISIBLE_GENERATION")

    def test_interruption_after_rename_before_receipt_preserves_visible_component(self) -> None:
        with mock.patch.object(dc, "_write_receipt_no_overwrite", side_effect=OSError("receipt io")):
            result = self.publish(snapshot_id="snap-after-rename")
        self.assertTrue(result["content_valid"])
        self.assertEqual(result["generation_visibility"], "GENERATION_VISIBLE")
        self.assertEqual(result["publication_evidence_state"], "ATTEMPT_RECORDED_OUTCOME_UNKNOWN")
        self.assertIsNone(result["receipt_path"])
        self.assertTrue((Path(result["component_path"])).is_dir())
        self.assertFalse((self.root / "components" / "receipts" / "snap-after-rename.json").exists())
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "RESTART_VISIBLE_CONTENT_VALIDATED")
        self.assertEqual(entry["publication_evidence_state"], "NO_ATTEMPT_RECORD_SURVIVES")
        self.assertEqual(entry["publication_history"], "UNKNOWN_PUBLICATION_HISTORY")

    def test_previous_generation_retained_when_new_publication_fails(self) -> None:
        first = self.publish(snapshot_id="snap-prev")
        bad = self.root / "work" / "broken-source.sqlite3"
        bad.write_bytes(b"not a sqlite database")
        with self.assertRaises(dc.ComponentError):
            dc.publish_database_component(self.root, bad, snapshot_id="snap-new-fail")
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])
        self.assertFalse((self.root / "components" / "database" / "snap-new-fail").exists())

    def test_incomplete_staging_and_receipt_tmp_reported_not_deleted(self) -> None:
        orphan = self.root / "components" / "database" / ".staging-orphan-1"
        orphan.mkdir(parents=True)
        sentinel = orphan / "partial.tmp"
        sentinel.write_text("partial", encoding="utf-8")
        tmp_receipt = self.root / "components" / "receipts" / ".tmp-orphan.json"
        tmp_receipt.parent.mkdir(parents=True, exist_ok=True)
        tmp_receipt.write_text("{}", encoding="utf-8")
        scan = dc.startup_scan(self.root)
        classes = {item["classification"] for item in scan["abandoned_staging"]}
        self.assertIn("INCOMPLETE_STAGING", classes)
        self.assertIn("INCOMPLETE_RECEIPT_TMP", classes)
        self.assertTrue(sentinel.is_file())
        self.assertTrue(tmp_receipt.is_file())


class ReceiptTests(BaseComponentTest):
    def test_valid_receipt_recovery_flushes_without_changing_it(self) -> None:
        result = self.publish(snapshot_id="snap-valid-receipt")
        receipt_path = Path(result["receipt_path"])
        before = receipt_path.read_bytes()
        recovery = dc.recover_component(self.root, "snap-valid-receipt")
        self.assertEqual(recovery["receipt_status"], "VALID_EXISTING_RECEIPT")
        self.assertTrue(recovery["receipt_file_flushed"])
        self.assertEqual(recovery["receipt_directory_durability"], "UNPROVEN")
        self.assertEqual(recovery["namespace_durability"], "UNPROVEN")
        self.assertEqual(receipt_path.read_bytes(), before)

    def test_absent_receipt_recovery_recreates_conservatively(self) -> None:
        result = self.publish(snapshot_id="snap-missing-receipt")
        receipt_path = Path(result["receipt_path"])
        receipt_path.unlink()
        recovery = dc.recover_component(self.root, "snap-missing-receipt")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_RECREATED")
        self.assertTrue(recovery["receipt_path"])
        receipt = json.loads(Path(recovery["receipt_path"]).read_text(encoding="utf-8"))
        self.assertEqual(receipt["receipt_origin"], "RECOVERY_RECREATION")
        self.assertEqual(receipt["publication_evidence_state"], "NO_ATTEMPT_RECORD_SURVIVES")
        self.assertEqual(receipt["publication_operation_result"], "UNKNOWN")
        self.assertIsNone(receipt["publication_attempt_id"])
        self.assertEqual(receipt["namespace_durability"], "UNPROVEN")
        self.assertNotIn(dc._FORBIDDEN_DURABLE_STATE, json.dumps(receipt))
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "RESTART_VISIBLE_CONTENT_VALIDATED")
        self.assertEqual(entry["publication_evidence_state"], "NO_ATTEMPT_RECORD_SURVIVES")
        self.assertEqual(entry["publication_history"], "UNKNOWN_PUBLICATION_HISTORY")

    def test_malformed_receipt_is_preserved(self) -> None:
        result = self.publish(snapshot_id="snap-bad-receipt")
        receipt_path = Path(result["receipt_path"])
        broken = b"{broken json"
        receipt_path.write_bytes(broken)
        recovery = dc.recover_component(self.root, "snap-bad-receipt")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_MALFORMED")
        self.assertTrue(recovery["receipt_preserved"])
        self.assertEqual(receipt_path.read_bytes(), broken)
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_MALFORMED")
        self.assertEqual(receipt_path.read_bytes(), broken)

    def test_conflicting_receipt_is_preserved(self) -> None:
        result = self.publish(snapshot_id="snap-conflict-receipt")
        receipt_path = Path(result["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["snapshot_sha256"] = "0" * 64
        receipt_path.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        before = receipt_path.read_bytes()
        recovery = dc.recover_component(self.root, "snap-conflict-receipt")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_CONFLICT")
        self.assertTrue(recovery["receipt_preserved"])
        self.assertEqual(receipt_path.read_bytes(), before)
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_CONFLICT")
        self.assertEqual(receipt_path.read_bytes(), before)

    def test_receipt_flush_failure_is_reported_and_receipt_unchanged(self) -> None:
        result = self.publish(snapshot_id="snap-flush-fail")
        receipt_path = Path(result["receipt_path"])
        before = receipt_path.read_bytes()
        with mock.patch.object(dc, "flush_file_data", side_effect=OSError("injected flush failure")):
            recovery = dc.recover_component(self.root, "snap-flush-fail")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_FILE_FLUSH_FAILED")
        self.assertEqual(receipt_path.read_bytes(), before)

    def test_success_receipt_without_component_reports_missing_expected_generation(self) -> None:
        result = self.publish(snapshot_id="snap-vanished")
        shutil.rmtree(Path(result["component_path"]))
        scan = dc.startup_scan(self.root)
        self.assertEqual(len(scan["missing_expected_generations"]), 1)
        entry = scan["missing_expected_generations"][0]
        self.assertEqual(entry["generation_visibility"], "MISSING_EXPECTED_GENERATION")
        self.assertEqual(entry["publication_evidence_state"], "PUBLICATION_OUTCOME_RECORDED")
        self.assertFalse(entry["restore_verified"])

    def test_failure_receipt_without_component_is_not_missing_published_generation(self) -> None:
        real_rename = os.rename
        final = self.root / "components" / "database" / "snap-failed-absent"

        def fail_component_rename(src, dst):
            if Path(dst) == final:
                raise OSError("injected failure")
            return real_rename(src, dst)

        with mock.patch.object(dc.os, "rename", side_effect=fail_component_rename):
            with self.assertRaises(dc.PublicationError):
                self.publish(snapshot_id="snap-failed-absent")
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["missing_expected_generations"], [])
        entry = scan["absent_generations"][0]
        self.assertEqual(
            entry["state"],
            "PUBLICATION_OPERATION_REPORTED_FAILED_NO_GENERATION_VISIBLE",
        )
        self.assertEqual(entry["publication_operation_result"], "FAILED")
        self.assertEqual(entry["generation_visibility"], "NO_VISIBLE_GENERATION")

    def test_recovery_receipt_without_component_is_not_missing_published_generation(self) -> None:
        result = self.publish(snapshot_id="snap-recovery-gone")
        Path(result["receipt_path"]).unlink()
        self.assertEqual(
            dc.recover_component(self.root, "snap-recovery-gone")["receipt_status"],
            "RECEIPT_RECREATED",
        )
        shutil.rmtree(Path(result["component_path"]))
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["missing_expected_generations"], [])
        entry = scan["absent_generations"][0]
        self.assertEqual(entry["generation_visibility"], "NO_VISIBLE_GENERATION")
        self.assertEqual(entry["state"], "NO_VISIBLE_GENERATION_PUBLICATION_HISTORY_UNKNOWN")
        self.assertEqual(entry["publication_history"], "UNKNOWN_PUBLICATION_HISTORY")

    def test_receipt_declaring_published_durable_is_rejected(self) -> None:
        result = self.publish(snapshot_id="snap-bad-durability")
        receipt_path = Path(result["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["namespace_durability"] = dc._FORBIDDEN_DURABLE_STATE
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        before = receipt_path.read_bytes()
        recovery = dc.recover_component(self.root, "snap-bad-durability")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_MALFORMED")
        self.assertEqual(receipt_path.read_bytes(), before)

    def test_receipt_contains_explicit_unproven_durability_evidence(self) -> None:
        result = self.publish(snapshot_id="snap-durability-text")
        receipt = json.loads(Path(result["receipt_path"]).read_text(encoding="utf-8"))
        self.assertEqual(receipt["namespace_durability"], "UNPROVEN")
        self.assertEqual(receipt["namespace_durability_state"], "NAMESPACE_DURABILITY_UNPROVEN")
        self.assertEqual(receipt["receipt_directory_durability"], "UNPROVEN")
        self.assertEqual(set(receipt["file_data_flush_evidence"]), set(dc.AUTHORITATIVE_FILES))
        self.assertEqual(receipt["file_data_flush_state"], "FILE_DATA_FLUSH_EVIDENCE_RECORDED")
        self.assertIn("file-data", receipt["namespace_durability_statement"].lower())
        self.assertNotIn(dc._FORBIDDEN_DURABLE_STATE, json.dumps(result))


class RecoveryTests(BaseComponentTest):
    def test_startup_scan_valid_component_is_restart_visible_not_restore_verified(self) -> None:
        self.publish(snapshot_id="snap-scan")
        scan = dc.startup_scan(self.root)
        self.assertEqual(len(scan["components"]), 1)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "RESTART_VISIBLE_CONTENT_VALIDATED")
        self.assertTrue(entry["content_valid"])
        self.assertEqual(entry["namespace_durability"], "UNPROVEN")
        self.assertFalse(entry["restore_verified"])
        self.assertFalse(scan["restore_verified"])
        self.assertNotIn("RESTORE_VERIFIED", json.dumps(scan))

    def test_startup_scan_invalid_component(self) -> None:
        result = self.publish(snapshot_id="snap-invalid-scan")
        snapshot = Path(result["component_path"]) / "snapshot.sqlite3"
        snapshot.write_bytes(snapshot.read_bytes()[:100])
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "COMPONENT_INVALID")
        self.assertFalse(entry["content_valid"])
        self.assertEqual(entry["receipt_status"], "valid")

    def test_startup_scan_visible_without_receipt_reports_unknown_history(self) -> None:
        result = self.publish(snapshot_id="snap-no-receipt")
        Path(result["receipt_path"]).unlink()
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "RESTART_VISIBLE_CONTENT_VALIDATED")
        self.assertEqual(entry["generation_visibility"], "GENERATION_VISIBLE")
        self.assertEqual(entry["receipt_status"], "absent")
        self.assertEqual(entry["publication_evidence_state"], "NO_ATTEMPT_RECORD_SURVIVES")
        self.assertEqual(entry["publication_history"], "UNKNOWN_PUBLICATION_HISTORY")

    def test_startup_scan_visible_with_attempt_unknown_outcome_is_not_conflict(self) -> None:
        result = self.publish(snapshot_id="snap-attempt-unknown")
        receipt_path = Path(result["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["publication_operation_result"] = "UNKNOWN"
        receipt["publication_operation_state"] = "PUBLICATION_OPERATION_OUTCOME_UNKNOWN"
        receipt["publication_evidence_state"] = "ATTEMPT_RECORDED_OUTCOME_UNKNOWN"
        receipt["publication_operation"]["result"] = "UNKNOWN"
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "RESTART_VISIBLE_CONTENT_VALIDATED")
        self.assertEqual(entry["publication_evidence_state"], "ATTEMPT_RECORDED_OUTCOME_UNKNOWN")
        self.assertEqual(entry["publication_history"], "PUBLICATION_HISTORY_ESTABLISHED")

    def test_startup_scan_failed_receipt_with_visible_component_is_conflict(self) -> None:
        result = self.publish(snapshot_id="snap-failed-but-visible")
        receipt_path = Path(result["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["publication_operation_result"] = "FAILED"
        receipt["publication_operation_state"] = "PUBLICATION_OPERATION_REPORTED_FAILED"
        receipt["publication_operation"]["result"] = "FAILED"
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        before = receipt_path.read_bytes()
        scan = dc.startup_scan(self.root)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "PUBLICATION_EVIDENCE_CONFLICT")
        self.assertTrue(entry["publication_evidence_conflict"])
        self.assertEqual(receipt_path.read_bytes(), before)

    def test_scan_does_not_delete_anything(self) -> None:
        self.publish(snapshot_id="snap-nodelete")
        orphan = self.root / "components" / "database" / ".staging-keep"
        orphan.mkdir()
        marker = orphan / "keep"
        marker.write_text("keep", encoding="utf-8")
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        dc.startup_scan(self.root)
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(before, after)
        self.assertTrue(marker.is_file())


class WindowsDurabilityClaimTests(BaseComponentTest):
    def test_code_never_claims_directory_namespace_durability(self) -> None:
        source = Path(dc.__file__).read_text(encoding="utf-8")
        self.assertNotIn(dc._FORBIDDEN_DURABLE_STATE, source)
        self.assertNotIn("MOVEFILE_WRITE_THROUGH", source)
        self.assertNotIn("directory flush", source.lower())
        result = self.publish(snapshot_id="snap-durability-code")
        component = Path(result["component_path"])
        payload = {
            "result": result,
            "component": json.loads((component / "component.json").read_text(encoding="utf-8")),
            "receipt": json.loads(Path(result["receipt_path"]).read_text(encoding="utf-8")),
        }
        self.assertNotIn(dc._FORBIDDEN_DURABLE_STATE, json.dumps(payload))

    def test_successful_rename_is_not_reported_as_durable(self) -> None:
        result = self.publish(snapshot_id="snap-rename-not-durable")
        self.assertEqual(result["publication_operation_result"], "SUCCEEDED")
        self.assertEqual(result["namespace_durability"], "UNPROVEN")
        self.assertEqual(result["namespace_durability_state"], "NAMESPACE_DURABILITY_UNPROVEN")
        self.assertEqual(result["file_data_flush_state"], "FILE_DATA_FLUSH_EVIDENCE_RECORDED")
        self.assertNotEqual(result["namespace_durability"], dc._FORBIDDEN_DURABLE_STATE)


if __name__ == "__main__":
    unittest.main()
