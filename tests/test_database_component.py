"""WP-1 standalone database component tests (disposable synthetic data only)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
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

    def make_symlink(self, target: Path, link: Path, *, target_is_directory: bool = False) -> None:
        link.parent.mkdir(parents=True, exist_ok=True)
        resolved = str(Path(target).resolve())
        try:
            os.symlink(resolved, str(link), target_is_directory=target_is_directory)
            return
        except (OSError, NotImplementedError) as exc:
            symlink_error = exc
        if target_is_directory and os.name == "nt":
            try:
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), resolved],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return
            except (OSError, subprocess.CalledProcessError):
                pass
        self.skipTest(f"symlink creation unavailable on this platform/environment: {symlink_error}")


def rewrite_component_logical_id(root: Path, snapshot_id: str, new_logical_id: str) -> None:
    """Test helper: create a self-consistent but forged component/receipt identity."""
    component = root / "components" / "database" / snapshot_id
    meta = json.loads((component / "component.json").read_text(encoding="utf-8"))
    meta["logical_snapshot_id"] = new_logical_id
    (component / "component.json").write_bytes(dc._json_bytes(meta))
    (component / "checksums.sha256").write_bytes(dc._checksum_bytes(component))
    check = dc.verify_component(component, expected_snapshot_id=snapshot_id)
    assert check["ok"], check["errors"]
    receipt_path = root / "components" / "receipts" / f"{snapshot_id}.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["logical_snapshot_id"] = new_logical_id
    receipt["component_json_sha256"] = check["component_sha256"]
    receipt["checksums_sha256"] = check["checksums_sha256"]
    receipt["file_data_flush_evidence"][dc.COMPONENT_FILE]["sha256"] = check["component_sha256"]
    receipt["file_data_flush_evidence"][dc.CHECKSUM_FILE]["sha256"] = check["checksums_sha256"]
    receipt_path.write_bytes(dc._json_bytes(receipt))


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
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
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
        result2 = self.publish(snapshot_id="snap-extra")
        component = Path(result["component_path"])
        (component / "component.json").write_text("{not json", encoding="utf-8")
        check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("cannot parse component.json" in e for e in check["errors"]))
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

    def test_two_separate_captures_with_identical_source_get_distinct_logical_ids(self) -> None:
        first = self.publish(snapshot_id="snap-copy-1")
        second = self.publish(snapshot_id="snap-copy-2")
        v1 = dc.verify_component(Path(first["component_path"]))
        v2 = dc.verify_component(Path(second["component_path"]))
        self.assertTrue(v1["ok"] and v2["ok"])
        self.assertNotEqual(v1["logical_snapshot_id"], v2["logical_snapshot_id"])
        self.assertEqual(v1["logical_snapshot_id"], first["logical_snapshot_id"])
        self.assertEqual(v2["logical_snapshot_id"], second["logical_snapshot_id"])
        self.assertNotEqual(first["logical_snapshot_id"], second["logical_snapshot_id"])
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["logical_identity_conflicts"], [])
        self.assertEqual(len(scan["components"]), 2)
        self.assertFalse(any(c.get("logical_identity_conflict") for c in scan["components"]))

    def test_filesystem_copy_of_immutable_component_preserves_identity(self) -> None:
        first = self.publish(snapshot_id="snap-original")
        original_component = Path(first["component_path"])
        original_receipt = Path(first["receipt_path"])
        original_snapshot_hash = sha256_file(original_component / dc.SNAPSHOT_FILE)
        original_meta_hash = sha256_file(original_component / dc.COMPONENT_FILE)
        original_receipt_bytes = original_receipt.read_bytes()
        original_meta = json.loads((original_component / dc.COMPONENT_FILE).read_text(encoding="utf-8"))

        copy_root = self.root / "copied-root"
        shutil.copytree(self.root / "components", copy_root / "components")
        copied_component = copy_root / "components" / "database" / "snap-original"
        copied_receipt = copy_root / "components" / "receipts" / "snap-original.json"

        original_check = dc.verify_component(original_component, expected_snapshot_id="snap-original")
        copied_check = dc.verify_component(copied_component, expected_snapshot_id="snap-original")
        self.assertTrue(original_check["ok"] and copied_check["ok"])
        self.assertEqual(copied_check["logical_snapshot_id"], original_check["logical_snapshot_id"])
        self.assertEqual(copied_check["snapshot_sha256"], original_check["snapshot_sha256"])
        self.assertEqual(copied_check["snapshot_sha256"], original_snapshot_hash)
        self.assertEqual(copied_check["metadata"]["source_identity"], original_meta["source_identity"])
        self.assertEqual(sha256_file(copied_component / dc.COMPONENT_FILE), original_meta_hash)
        self.assertEqual(copied_receipt.read_bytes(), original_receipt_bytes)
        copied_scan = dc.startup_scan(copy_root)
        self.assertTrue(copied_scan["identity_inventory_complete"])
        self.assertEqual(copied_scan["components"][0]["logical_snapshot_id"], original_check["logical_snapshot_id"])
        self.assertEqual(copied_scan["components"][0]["snapshot_sha256"], original_snapshot_hash)

    def test_reusing_existing_logical_id_for_new_capture_is_rejected(self) -> None:
        first = self.publish(snapshot_id="snap-id-reuse")
        with mock.patch.object(dc, "_create_snapshot") as create_snapshot, mock.patch.object(
            dc, "_atomic_move_no_replace"
        ) as move:
            with self.assertRaises(dc.ComponentError):
                self.publish(
                    snapshot_id="snap-id-reuse-new",
                    logical_snapshot_id=first["logical_snapshot_id"],
                )
        create_snapshot.assert_not_called()
        move.assert_not_called()
        self.assertFalse((self.root / "components" / "database" / "snap-id-reuse-new").exists())
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])

    def test_same_logical_id_with_different_hash_is_identity_conflict(self) -> None:
        first = self.publish(snapshot_id="snap-id-1", logical_snapshot_id="logical-conflict")
        conn = db.connect(self.source, mode=db.MODE_SIMULATED)
        add_cycle(conn, "extra-row-changes-image")
        conn.commit()
        conn.close()
        self.publish(snapshot_id="snap-id-2")
        rewrite_component_logical_id(self.root, "snap-id-2", "logical-conflict")
        v1 = dc.verify_component(Path(first["component_path"]))
        v2 = dc.verify_component(self.root / "components" / "database" / "snap-id-2")
        self.assertTrue(v1["ok"] and v2["ok"])
        self.assertNotEqual(v1["snapshot_sha256"], v2["snapshot_sha256"])
        scan = dc.startup_scan(self.root)
        self.assertTrue(scan["logical_identity_conflicts"])
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(all(c.get("logical_identity_conflict") for c in scan["components"]))
        self.assertTrue(
            dc.validate_logical_snapshot_identity([
                {"logical_snapshot_id": "logical-x", "snapshot_sha256": "a" * 64},
                {"logical_snapshot_id": "logical-x", "snapshot_sha256": "b" * 64},
            ])
        )


class StagingAndPublicationTests(BaseComponentTest):
    def test_staging_and_final_are_same_volume_siblings(self) -> None:
        real_move = dc._atomic_move_no_replace
        observed: list[tuple[Path, Path, str]] = []

        def recording_move(src, dst, kind):
            observed.append((Path(src), Path(dst), kind))
            return real_move(src, dst, kind)

        with mock.patch.object(dc, "_atomic_move_no_replace", side_effect=recording_move):
            result = self.publish(snapshot_id="snap-rename")
        self.assertTrue(result["content_valid"])
        component_moves = [(s, d, k) for s, d, k in observed if d.name == "snap-rename"]
        self.assertEqual(len(component_moves), 1)
        src, dst, kind = component_moves[0]
        self.assertEqual(kind, "directory")
        self.assertEqual(src.parent, dst.parent)
        self.assertEqual(src.name.startswith(".staging-"), True)
        receipt_moves = [(s, d, k) for s, d, k in observed if k == "file"]
        self.assertEqual(len(receipt_moves), 1)
        self.assertEqual(receipt_moves[0][0].parent, receipt_moves[0][1].parent)

    def test_concurrent_job_lock_collision(self) -> None:
        lock_path = dc.component_paths(self.root)["locks"] / "snap-lock.lock"
        with dc._ComponentLock(lock_path, timeout=0.2):
            with mock.patch.object(dc, "LOCK_TIMEOUT_SECONDS", 0.2):
                with self.assertRaises(TimeoutError):
                    self.publish(snapshot_id="snap-lock")
        self.assertFalse((self.root / "components" / "database" / "snap-lock").exists())

    def test_publication_failure_before_visibility_is_recorded(self) -> None:
        real_move = dc._atomic_move_no_replace
        final = self.root / "components" / "database" / "snap-fail"

        def fail_component_move(src, dst, kind):
            if Path(dst) == final:
                raise OSError("injected publication failure")
            return real_move(src, dst, kind)

        with mock.patch.object(dc, "_atomic_move_no_replace", side_effect=fail_component_move):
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
        real_move = dc._atomic_move_no_replace
        final = self.root / "components" / "database" / "snap-failed-absent"

        def fail_component_move(src, dst, kind):
            if Path(dst) == final:
                raise OSError("injected failure")
            return real_move(src, dst, kind)

        with mock.patch.object(dc, "_atomic_move_no_replace", side_effect=fail_component_move):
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


class SymlinkSafetyTests(BaseComponentTest):
    def test_component_directory_symlink_is_rejected_without_traversal(self) -> None:
        outside = self.root / "outside-generation"
        outside.mkdir(parents=True)
        sentinel = outside / "sentinel.txt"
        sentinel.write_text("do-not-read", encoding="utf-8")
        link = self.root / "components" / "database" / "snap-symlink-dir"
        self.make_symlink(outside, link, target_is_directory=True)
        with mock.patch.object(dc, "_metadata_checks", side_effect=AssertionError("metadata read")), \
                mock.patch.object(dc, "_parse_checksums", side_effect=AssertionError("checksum read")), \
                mock.patch.object(dc, "_sha256_file", side_effect=AssertionError("file hashed")):
            check = dc.verify_component(link)
        self.assertFalse(check["ok"])
        self.assertTrue(any("symlink" in e for e in check["errors"]))
        self.assertIsNone(check["metadata"])
        self.assertIsNone(check["snapshot_sha256"])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "do-not-read")
        self.assertTrue(dc._is_link(link))

        with mock.patch.object(dc, "verify_component", side_effect=AssertionError("traversed symlink")):
            scan = dc.startup_scan(self.root)
        self.assertEqual(len(scan["components"]), 1)
        entry = scan["components"][0]
        self.assertEqual(entry["state"], "COMPONENT_SYMLINK_REJECTED")
        self.assertFalse(entry["content_valid"])
        self.assertTrue(any("symlink" in e for e in entry["errors"]))
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "do-not-read")
        self.assertTrue(dc._is_link(link))

    def test_snapshot_symlink_is_rejected_without_hashing_or_opening_target(self) -> None:
        result = self.publish(snapshot_id="snap-symlink-snapshot")
        component = Path(result["component_path"])
        external = self.root / "outside-snapshot.sqlite3"
        shutil.copy2(component / dc.SNAPSHOT_FILE, external)
        target_bytes = external.read_bytes()
        snapshot_path = component / dc.SNAPSHOT_FILE
        snapshot_path.unlink()
        self.make_symlink(external, snapshot_path)
        with mock.patch.object(dc, "_sha256_file", side_effect=AssertionError("hashed symlink target")), \
                mock.patch.object(dc, "verify_snapshot", side_effect=AssertionError("opened symlink target")):
            check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("symlink" in e for e in check["errors"]))
        self.assertIsNone(check["snapshot_sha256"])
        self.assertIsNone(check["snapshot_verification"])
        with mock.patch.object(dc.sqlite3, "connect", side_effect=AssertionError("SQLite opened symlink")):
            direct = dc.verify_snapshot(snapshot_path)
        self.assertFalse(direct["ok"])
        self.assertTrue(any("symlink" in e for e in direct["errors"]))
        self.assertEqual(external.read_bytes(), target_bytes)
        self.assertTrue(snapshot_path.is_symlink())

    def test_component_json_symlink_is_rejected_without_reading_target(self) -> None:
        result = self.publish(snapshot_id="snap-symlink-meta")
        component = Path(result["component_path"])
        external = self.root / "outside-component.json"
        shutil.copy2(component / dc.COMPONENT_FILE, external)
        target_bytes = external.read_bytes()
        meta_path = component / dc.COMPONENT_FILE
        meta_path.unlink()
        self.make_symlink(external, meta_path)
        with mock.patch.object(dc, "_metadata_checks", side_effect=AssertionError("parsed symlink target")), \
                mock.patch.object(dc, "_sha256_file", side_effect=AssertionError("hashed symlink target")):
            check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("symlink" in e for e in check["errors"]))
        self.assertIsNone(check["metadata"])
        self.assertEqual(external.read_bytes(), target_bytes)
        self.assertTrue(meta_path.is_symlink())

    def test_checksums_symlink_is_rejected_without_reading_target(self) -> None:
        result = self.publish(snapshot_id="snap-symlink-checksums")
        component = Path(result["component_path"])
        external = self.root / "outside-checksums.sha256"
        shutil.copy2(component / dc.CHECKSUM_FILE, external)
        target_bytes = external.read_bytes()
        checksum_path = component / dc.CHECKSUM_FILE
        checksum_path.unlink()
        self.make_symlink(external, checksum_path)
        with mock.patch.object(dc, "_parse_checksums", side_effect=AssertionError("parsed symlink target")), \
                mock.patch.object(dc, "_sha256_file", side_effect=AssertionError("hashed symlink target")):
            check = dc.verify_component(component)
        self.assertFalse(check["ok"])
        self.assertTrue(any("symlink" in e for e in check["errors"]))
        self.assertEqual(external.read_bytes(), target_bytes)
        self.assertTrue(checksum_path.is_symlink())

    def test_receipt_symlink_is_rejected_without_parsing_target(self) -> None:
        result = self.publish(snapshot_id="snap-symlink-receipt")
        receipt_path = Path(result["receipt_path"])
        external = self.root / "outside-receipt.json"
        shutil.copy2(receipt_path, external)
        target_bytes = external.read_bytes()
        receipt_path.unlink()
        self.make_symlink(external, receipt_path)
        with mock.patch.object(dc.json, "loads", side_effect=AssertionError("parsed symlink target")):
            receipt, status, errors = dc._parse_receipt(receipt_path)
        self.assertIsNone(receipt)
        self.assertEqual(status, "malformed")
        self.assertTrue(any("symlink" in e for e in errors))
        recovery = dc.recover_component(self.root, "snap-symlink-receipt")
        self.assertEqual(recovery["receipt_status"], "RECEIPT_MALFORMED")
        self.assertTrue(recovery["receipt_preserved"])
        scan = dc.startup_scan(self.root)
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_MALFORMED")
        self.assertTrue(receipt_path.is_symlink())
        self.assertEqual(external.read_bytes(), target_bytes)

    def test_symlinked_namespace_directory_is_reported_without_traversal(self) -> None:
        outside = self.root / "outside-database"
        outside.mkdir(parents=True)
        sentinel = outside / "sentinel.txt"
        sentinel.write_text("outside-untouched", encoding="utf-8")
        (self.root / "components").mkdir(parents=True, exist_ok=True)
        link = self.root / "components" / "database"
        self.make_symlink(outside, link, target_is_directory=True)
        with mock.patch.object(dc, "verify_component", side_effect=AssertionError("traversed namespace")):
            scan = dc.startup_scan(self.root)
        self.assertEqual(scan["components"], [])
        self.assertTrue(any("components/database" in e and "symlink" in e for e in scan["namespace_errors"]))
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(any("components/database" in e and "symlink" in e for e in scan["identity_inventory_errors"]))
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "outside-untouched")
        self.assertTrue(dc._is_link(link))

    def test_publish_rejects_symlinked_namespace_directory(self) -> None:
        outside = self.root / "outside-receipts"
        outside.mkdir(parents=True)
        (self.root / "components").mkdir(parents=True, exist_ok=True)
        link = self.root / "components" / "receipts"
        self.make_symlink(outside, link, target_is_directory=True)
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("snapshot created")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-namespace-link")
        self.assertEqual(list(outside.iterdir()), [])
        self.assertTrue(dc._is_link(link))


class NoOverwriteAndReceiptCollisionTests(BaseComponentTest):
    def fail_publication(self, snapshot_id: str) -> Path:
        real_move = dc._atomic_move_no_replace
        final = self.root / "components" / "database" / snapshot_id

        def fail_component_move(src, dst, kind):
            if kind == "directory" and Path(dst) == final:
                raise OSError("injected publication failure")
            return real_move(src, dst, kind)

        with mock.patch.object(dc, "_atomic_move_no_replace", side_effect=fail_component_move):
            with self.assertRaises(dc.PublicationError):
                self.publish(snapshot_id=snapshot_id)
        return self.root / "components" / "receipts" / f"{snapshot_id}.json"

    def test_failed_publication_receipt_persists_and_same_id_retry_is_rejected(self) -> None:
        receipt_path = self.fail_publication("snap-retry-same")
        receipt_bytes = receipt_path.read_bytes()
        with mock.patch.object(dc, "_create_snapshot") as create_snapshot, \
                mock.patch.object(dc, "_atomic_move_no_replace") as move:
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-retry-same")
        create_snapshot.assert_not_called()
        move.assert_not_called()
        self.assertEqual(receipt_path.read_bytes(), receipt_bytes)
        self.assertFalse((self.root / "components" / "database" / "snap-retry-same").exists())
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])

    def test_retry_with_new_snapshot_id_preserves_old_failure_record(self) -> None:
        old_receipt = self.fail_publication("snap-failed-old")
        old_bytes = old_receipt.read_bytes()
        result = self.publish(snapshot_id="snap-failed-old-retry")
        self.assertTrue(result["content_valid"])
        self.assertEqual(old_receipt.read_bytes(), old_bytes)
        self.assertNotEqual(Path(result["receipt_path"]).read_bytes(), old_bytes)
        old_data = json.loads(old_bytes)
        self.assertEqual(old_data["publication_operation_result"], "FAILED")
        self.assertEqual(old_data["snapshot_id"], "snap-failed-old")
        new_data = json.loads(Path(result["receipt_path"]).read_text(encoding="utf-8"))
        self.assertEqual(new_data["publication_operation_result"], "SUCCEEDED")
        self.assertNotEqual(new_data["logical_snapshot_id"], old_data["logical_snapshot_id"])

    def test_concurrent_component_destination_creation_is_not_overwritten(self) -> None:
        final = self.root / "components" / "database" / "snap-race-component"
        real_metadata = dc._component_metadata

        def create_competing_destination(*args, **kwargs):
            metadata = real_metadata(*args, **kwargs)
            final.mkdir(parents=True, exist_ok=True)
            (final / "competitor.txt").write_text("competing-directory", encoding="utf-8")
            return metadata

        with mock.patch.object(dc, "_component_metadata", side_effect=create_competing_destination):
            with self.assertRaises(dc.PublicationError):
                self.publish(snapshot_id="snap-race-component")
        self.assertEqual((final / "competitor.txt").read_text(encoding="utf-8"), "competing-directory")
        self.assertEqual(sorted(p.name for p in final.iterdir()), ["competitor.txt"])
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])

    def test_concurrent_empty_component_destination_is_not_overwritten(self) -> None:
        final = self.root / "components" / "database" / "snap-race-empty-component"
        real_metadata = dc._component_metadata

        def create_competing_empty_destination(*args, **kwargs):
            metadata = real_metadata(*args, **kwargs)
            final.mkdir(parents=True, exist_ok=False)
            return metadata

        with mock.patch.object(dc, "_component_metadata", side_effect=create_competing_empty_destination):
            with self.assertRaises(dc.PublicationError):
                self.publish(snapshot_id="snap-race-empty-component")
        self.assertTrue(final.is_dir())
        self.assertEqual(list(final.iterdir()), [])
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])

    def test_receipt_no_replace_direct_existing_and_race_cases(self) -> None:
        paths = dc.component_paths(self.root)
        receipts_dir = paths["receipts"]
        receipts_dir.mkdir(parents=True, exist_ok=True)
        existing = receipts_dir / "snap-receipt-existing.json"
        existing.write_bytes(b"existing-receipt-bytes")
        with self.assertRaises(dc.ComponentError):
            dc._write_receipt_no_overwrite(self.root, {"snapshot_id": "snap-receipt-existing"})
        self.assertEqual(existing.read_bytes(), b"existing-receipt-bytes")
        self.assertEqual(list(receipts_dir.glob(".tmp-*")), [])

        race_target = receipts_dir / "snap-receipt-race.json"
        real_move = dc._atomic_move_no_replace

        def race_file_move(src, dst, kind):
            if kind == "file" and Path(dst) == race_target:
                race_target.write_bytes(b"competing-receipt-bytes")
            return real_move(src, dst, kind)

        with mock.patch.object(dc, "_atomic_move_no_replace", side_effect=race_file_move):
            with self.assertRaises((dc.ComponentError, FileExistsError, OSError)):
                dc._write_receipt_no_overwrite(self.root, {"snapshot_id": "snap-receipt-race"})
        self.assertEqual(race_target.read_bytes(), b"competing-receipt-bytes")
        self.assertEqual(list(receipts_dir.glob(".tmp-*")), [])

    def test_publish_receipt_race_after_component_move_preserves_competitor(self) -> None:
        canonical = self.root / "components" / "receipts" / "snap-receipt-race-publish.json"
        real_build = dc._build_receipt

        def competing_receipt_build(*args, **kwargs):
            receipt = real_build(*args, **kwargs)
            if kwargs.get("operation_result") == "SUCCEEDED":
                canonical.parent.mkdir(parents=True, exist_ok=True)
                canonical.write_bytes(b"competing-publish-receipt")
            return receipt

        with mock.patch.object(dc, "_build_receipt", side_effect=competing_receipt_build):
            result = self.publish(snapshot_id="snap-receipt-race-publish")
        self.assertTrue(result["content_valid"])
        self.assertEqual(result["generation_visibility"], "GENERATION_VISIBLE")
        self.assertIsNone(result["receipt_path"])
        self.assertEqual(result["publication_evidence_state"], "ATTEMPT_RECORDED_OUTCOME_UNKNOWN")
        self.assertEqual(canonical.read_bytes(), b"competing-publish-receipt")
        self.assertTrue(dc.verify_component(Path(result["component_path"]))["ok"])
        self.assertEqual(list(canonical.parent.glob(".tmp-*")), [])

    def test_unsupported_atomic_no_replace_fails_closed_before_capture(self) -> None:
        with mock.patch.object(dc, "_atomic_no_replace_supported", return_value=False), \
                mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-unsupported-atomic")
        self.assertFalse((self.root / "components" / "database" / "snap-unsupported-atomic").exists())


class IdentityInventoryTests(BaseComponentTest):
    def test_malformed_component_json_blocks_new_publication(self) -> None:
        first = self.publish(snapshot_id="snap-malformed-inventory", logical_snapshot_id="logical-malformed")
        component = Path(first["component_path"])
        (component / dc.COMPONENT_FILE).write_bytes(b"{malformed")
        malformed_bytes = (component / dc.COMPONENT_FILE).read_bytes()
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-malformed", logical_snapshot_id="logical-malformed")
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-malformed-fresh")
        self.assertEqual((component / dc.COMPONENT_FILE).read_bytes(), malformed_bytes)
        scan = dc.startup_scan(self.root)
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(scan["identity_inventory_errors"])
        self.assertTrue(any("malformed-inventory" in e for e in scan["identity_inventory_errors"]))
        self.assertTrue(scan["components"][0]["identity_inventory_incomplete"])

    def test_unreadable_receipt_marks_identity_inventory_incomplete(self) -> None:
        first = self.publish(snapshot_id="snap-unreadable-receipt")
        receipt_path = Path(first["receipt_path"])
        receipt_path.unlink()
        receipt_path.mkdir()
        marker = receipt_path / "marker.txt"
        marker.write_text("preserve", encoding="utf-8")
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-unreadable-receipt")
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")
        self.assertTrue(receipt_path.is_dir())
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])
        scan = dc.startup_scan(self.root)
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(any("unreadable" in e or "malformed" in e for e in scan["identity_inventory_errors"]))
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_MALFORMED")
        self.assertTrue(scan["components"][0]["identity_inventory_incomplete"])

    @unittest.skipIf(os.name == "nt", "POSIX permission-based unreadability check")
    def test_permission_unreadable_receipt_marks_inventory_incomplete_posix(self) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can read chmod-000 files")
        first = self.publish(snapshot_id="snap-unreadable-perm")
        receipt_path = Path(first["receipt_path"])
        receipt_path.chmod(0)
        try:
            scan = dc.startup_scan(self.root)
            self.assertFalse(scan["identity_inventory_complete"])
            self.assertTrue(scan["identity_inventory_errors"])
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-unreadable-perm")
        finally:
            receipt_path.chmod(0o600)

    def test_contradictory_component_receipt_bindings_block_publication(self) -> None:
        first = self.publish(snapshot_id="snap-contradiction")
        receipt_path = Path(first["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["logical_snapshot_id"] = "logical-contradicts-component"
        receipt_path.write_bytes(dc._json_bytes(receipt))
        before = receipt_path.read_bytes()
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-contradiction")
        self.assertEqual(receipt_path.read_bytes(), before)
        self.assertTrue(dc.verify_component(Path(first["component_path"]))["ok"])
        scan = dc.startup_scan(self.root)
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(scan["identity_inventory"]["conflicts"])
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_CONFLICT")
        self.assertTrue(scan["components"][0]["identity_inventory_incomplete"])

    def test_receipt_reporting_success_without_component_blocks_publication(self) -> None:
        first = self.publish(snapshot_id="snap-receipt-success-missing")
        receipt_path = Path(first["receipt_path"])
        receipt_bytes = receipt_path.read_bytes()
        shutil.rmtree(Path(first["component_path"]))
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-success-missing")
        self.assertEqual(receipt_path.read_bytes(), receipt_bytes)
        scan = dc.startup_scan(self.root)
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(scan["identity_inventory"]["conflicts"])
        self.assertTrue(any("missing" in e for e in scan["identity_inventory_errors"]))
        self.assertEqual(len(scan["missing_expected_generations"]), 1)

    def test_malformed_logical_binding_in_receipt_marks_inventory_incomplete(self) -> None:
        first = self.publish(snapshot_id="snap-broken-receipt-binding")
        receipt_path = Path(first["receipt_path"])
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["logical_snapshot_id"] = "../not-a-valid-logical-id"
        receipt_path.write_bytes(dc._json_bytes(receipt))
        before = receipt_path.read_bytes()
        with mock.patch.object(dc, "_create_snapshot", side_effect=AssertionError("capture invoked")):
            with self.assertRaises(dc.ComponentError):
                self.publish(snapshot_id="snap-after-broken-receipt-binding")
        self.assertEqual(receipt_path.read_bytes(), before)
        scan = dc.startup_scan(self.root)
        self.assertFalse(scan["identity_inventory_complete"])
        self.assertTrue(scan["identity_inventory"]["conflicts"])
        self.assertEqual(scan["components"][0]["state"], "RECEIPT_CONFLICT")
        self.assertTrue(scan["components"][0]["identity_inventory_incomplete"])

    def test_valid_unrelated_component_permits_fresh_id_publication(self) -> None:
        first = self.publish(snapshot_id="snap-valid-a", logical_snapshot_id="logical-valid-a")
        second = self.publish(snapshot_id="snap-valid-b")
        self.assertTrue(first["content_valid"] and second["content_valid"])
        self.assertNotEqual(first["logical_snapshot_id"], second["logical_snapshot_id"])
        self.assertNotEqual(second["logical_snapshot_id"], "logical-valid-a")
        scan = dc.startup_scan(self.root)
        self.assertTrue(scan["identity_inventory_complete"])
        self.assertEqual(scan["identity_inventory_errors"], [])
        self.assertEqual(len(scan["components"]), 2)


class SourceEligibilityTests(BaseComponentTest):
    def assert_rejected_before_backup(self, source: Path, snapshot_id: str, expected_message: str) -> None:
        final = self.root / "components" / "database" / snapshot_id
        with mock.patch.object(dc, "_run_online_backup", side_effect=AssertionError("backup invoked")) as backup:
            with self.assertRaises(dc.ComponentError) as ctx:
                dc.publish_database_component(self.root, source, snapshot_id=snapshot_id)
        self.assertIn(expected_message, str(ctx.exception))
        backup.assert_not_called()
        self.assertFalse(final.exists())
        self.assertEqual(list((self.root / "components" / "database").glob(".staging-*")), [])
        self.assertFalse(list(self.root.rglob("snapshot.sqlite3")))

    def test_synthetic_live_labelled_alternate_filename_rejected_before_backup(self) -> None:
        source = self.root / "work" / "alternate-live-labelled.sqlite3"
        conn = db.connect(source, mode=db.MODE_LIVE)
        add_cycle(conn, "synthetic-live-label-rejection-only")
        conn.commit()
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.commit()
        conn.close()
        self.assert_rejected_before_backup(source, "snap-live-labelled", "labelled LIVE")
        verification = dc.verify_snapshot(source)
        self.assertFalse(verification["ok"])
        self.assertTrue(any("not SIMULATED" in e for e in verification["errors"]))

    def test_missing_mode_rejected_before_backup(self) -> None:
        source = make_source(self.root / "work", name="missing-mode.sqlite3")
        conn = sqlite3.connect(source)
        conn.execute("DELETE FROM meta WHERE key = 'mode'")
        conn.commit()
        conn.close()
        self.assert_rejected_before_backup(source, "snap-missing-mode", "missing meta.mode")

    def test_invalid_modes_rejected_before_backup(self) -> None:
        for index, invalid in enumerate(("UNKNOWN", "SIMULATED ", "simulated", "")):
            with self.subTest(mode=invalid):
                source = make_source(self.root / "work", name=f"invalid-mode-{index}.sqlite3")
                conn = sqlite3.connect(source)
                conn.execute("UPDATE meta SET value = ? WHERE key = 'mode'", (invalid,))
                conn.commit()
                conn.close()
                self.assert_rejected_before_backup(
                    source,
                    f"snap-invalid-mode-{index}",
                    "refusing source database",
                )

    def test_malformed_source_metadata_rejected_before_backup(self) -> None:
        source = make_source(self.root / "work", name="no-meta-table.sqlite3")
        conn = sqlite3.connect(source)
        conn.execute("DROP TABLE meta")
        conn.commit()
        conn.close()
        self.assert_rejected_before_backup(source, "snap-no-meta", "metadata cannot be read")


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
