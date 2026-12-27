"""WP-1 standalone database snapshot components and recovery-oriented staging.

These artifacts are database-only components. They are explicitly NOT complete
OD-10 backups and contain no daily archive tree. Namespace durability on Windows
remains UNPROVEN; this module never reports a durable-publication state.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from . import APP_NAME, __version__, db
from .timeutil import format_utc, now_utc

FORMAT_VERSION = "gsi.database-snapshot-component/1.0"
RECEIPT_FORMAT_VERSION = "gsi.database-component-publication-receipt/1.0"
ARTIFACT_TYPE = "database_snapshot_component"
SNAPSHOT_FILE = "snapshot.sqlite3"
COMPONENT_FILE = "component.json"
CHECKSUM_FILE = "checksums.sha256"
AUTHORITATIVE_FILES = (SNAPSHOT_FILE, COMPONENT_FILE, CHECKSUM_FILE)
NAMESPACE_DURABILITY = "UNPROVEN"
NAMESPACE_DURABILITY_STATE = "NAMESPACE_DURABILITY_UNPROVEN"
CONTENT_VALID_STATE = "CONTENT_VALID"
FILE_DATA_FLUSH_STATE = "FILE_DATA_FLUSH_EVIDENCE_RECORDED"
PUBLICATION_FAILED_STATE = "PUBLICATION_OPERATION_REPORTED_FAILED_NO_GENERATION_VISIBLE"
LOCK_TIMEOUT_SECONDS = 5.0
OD10_STATEMENT = (
    "This is a database-only snapshot component. It is NOT a complete OD-10 backup "
    "and does not contain the data/daily archive tree."
)
FLUSH_MECHANISM = "os.fsync (FlushFileBuffers file-handle operation where supported)"
_FORBIDDEN_DURABLE_STATE = "PUBLISHED_" + "DURABLE"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CHECKSUM_RE = re.compile(r"^([0-9a-f]{64})  (\S+)$")

REQUIRED_COLUMNS: dict[str, set[str]] = {
    "meta": {"key", "value"},
    "raw_cycles": {"id", "dedupe_key", "received_at", "completed_at", "source", "payload", "ingested_at"},
    "snapshots": {
        "cycle_id", "config_id", "as_of", "config_sha256", "raw_gsi", "smoothed_gsi",
        "evaluated", "payload",
    },
    "outcomes": {
        "cycle_id", "config_id", "horizon_minutes", "target_ts", "resolution_status",
        "resolved_ts", "entry_price", "exit_price", "forward_return", "prediction_direction",
        "outcome_direction", "directional_hit", "resolution_reason", "computed_at",
    },
    "context_cache": {"key", "value", "fetched_at"},
}


class ComponentError(RuntimeError):
    """Raised when a snapshot component cannot be created or verified."""


class PublicationError(RuntimeError):
    """Raised when the publication operation fails before final visibility."""


def component_paths(root: Path) -> dict[str, Path]:
    base = Path(root) / "components"
    return {
        "base": base,
        "database": base / "database",
        "receipts": base / "receipts",
        "locks": base / ".locks",
    }


def _validate_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise ValueError(f"invalid {label}: {value!r}")
    return value


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def _utc(now: datetime | None) -> str:
    return format_utc(now if now is not None else now_utc())


def _write_flushed(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def flush_file_data(path: Path) -> None:
    """Flush an existing file without changing its bytes."""
    with Path(path).open("r+b") as fh:
        fh.flush()
        os.fsync(fh.fileno())


class _ComponentLock:
    def __init__(self, path: Path, timeout: float | None = None):
        self.path = Path(path)
        self.timeout = LOCK_TIMEOUT_SECONDS if timeout is None else timeout
        self._fh: Any = None

    def __enter__(self) -> "_ComponentLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a+b")
        if self._fh.tell() == 0:
            self._fh.write(b"0")
            self._fh.flush()
        self._fh.seek(0)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    self._fh.close()
                    self._fh = None
                    raise TimeoutError(f"timed out waiting for component lock {self.path}")
                time.sleep(0.02)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._fh is not None:
            try:
                self._fh.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def _sqlite_ro_uri(path: Path) -> str:
    return Path(path).resolve().as_uri() + "?mode=ro"


def _sidecars(path: Path) -> list[Path]:
    return [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]


def _source_is_live_path(root: Path, source_path: Path) -> bool:
    """Reject repository runtime/LIVE locations before opening the source file.

    LIVE backup is outside the current WP-1 authorization. This guard also
    keeps tests and callers from accidentally targeting the operational store.
    """
    resolved = Path(source_path).resolve()
    repo_runtime = Path(__file__).resolve().parents[1] / "runtime"
    forbidden_exact = {
        (Path(root).resolve() / "runtime" / "live.sqlite3").resolve(),
        (repo_runtime / "live.sqlite3").resolve(),
    }
    if resolved in forbidden_exact or resolved.name.lower() == "live.sqlite3":
        return True
    try:
        resolved.relative_to(repo_runtime.resolve())
        return True
    except ValueError:
        return False


def _ensure_source_allowed(root: Path, source_path: Path) -> None:
    if _source_is_live_path(root, source_path):
        raise ComponentError(
            "refusing to snapshot a LIVE database path; WP-1 authorization covers "
            "disposable synthetic databases only"
        )


def verify_snapshot(
    snapshot_path: Path,
    *,
    expected_mode: str | None = None,
    expected_schema: str | None = None,
) -> dict[str, Any]:
    """Independently verify a self-contained snapshot using a read-only connection."""
    snapshot_path = Path(snapshot_path)
    errors: list[str] = []
    result: dict[str, Any] = {
        "ok": False,
        "errors": errors,
        "database_mode": None,
        "schema_version": None,
        "journal_mode": None,
        "self_contained": False,
        "integrity_check": None,
        "foreign_key_check": None,
        "tables": {},
        "table_row_counts": {},
    }
    if not snapshot_path.is_file():
        errors.append("snapshot file missing")
        return result
    present_sidecars = [p.name for p in _sidecars(snapshot_path) if p.exists()]
    if present_sidecars:
        errors.append(f"snapshot requires sidecar files: {present_sidecars}")
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(_sqlite_ro_uri(snapshot_path), uri=True, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA foreign_keys = ON")
        rows = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        result["integrity_check"] = rows
        if rows != ["ok"]:
            errors.append(f"SQLite integrity_check failed: {rows[:5]}")
        fk = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
        result["foreign_key_check"] = "ok" if not fk else fk[:10]
        if fk:
            errors.append(f"SQLite foreign_key_check reported {len(fk)} violation(s)")
        mode_row = conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
        schema_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        mode_value = mode_row["value"] if mode_row else None
        schema_value = schema_row["value"] if schema_row else None
        result["database_mode"] = mode_value
        result["schema_version"] = schema_value
        if mode_value not in (db.DATA_MODE_LIVE, db.DATA_MODE_SIMULATED):
            errors.append(f"invalid stored database mode: {mode_value!r}")
        elif expected_mode is not None and mode_value != expected_mode:
            errors.append(f"stored database mode {mode_value!r} does not match expected {expected_mode!r}")
        wanted_schema = str(expected_schema) if expected_schema is not None else str(db.SCHEMA_VERSION)
        if schema_value != wanted_schema:
            errors.append(f"stored schema_version {schema_value!r} does not match expected {wanted_schema!r}")
        journal_row = conn.execute("PRAGMA journal_mode").fetchone()
        journal_mode = str(journal_row[0]).lower() if journal_row else None
        result["journal_mode"] = journal_mode
        if journal_mode == "wal":
            errors.append("snapshot journal_mode is WAL; standalone snapshot must be self-contained")
        master = conn.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','index')").fetchall()
        result["tables"] = {r["name"]: r["type"] for r in master}
        for table, required in REQUIRED_COLUMNS.items():
            if table not in result["tables"]:
                errors.append(f"required table missing: {table}")
                continue
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            missing = sorted(required - cols)
            if missing:
                errors.append(f"table {table} missing columns: {missing}")
            try:
                count_row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                result["table_row_counts"][table] = int(count_row["n"])
            except sqlite3.Error as exc:
                errors.append(f"cannot count {table}: {exc}")
    except (sqlite3.Error, OSError) as exc:
        errors.append(f"snapshot verification error: {exc}")
    finally:
        if conn is not None:
            conn.close()
    after_sidecars = [p.name for p in _sidecars(snapshot_path) if p.exists()]
    result["self_contained"] = not present_sidecars and not after_sidecars and result["journal_mode"] != "wal"
    if after_sidecars:
        errors.append(f"read-only verification left sidecar files: {after_sidecars}")
    result["ok"] = not errors
    return result


def _create_snapshot(source_path: Path, destination: Path) -> tuple[str, str]:
    source_path = Path(source_path)
    if not source_path.is_file():
        raise ComponentError(f"source database not found: {source_path}")
    started = _utc(None)
    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    try:
        src = sqlite3.connect(_sqlite_ro_uri(source_path), uri=True, timeout=30.0)
        src.execute("PRAGMA query_only = ON")
        src.execute("PRAGMA busy_timeout = 30000")
        try:
            mode_row = src.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
        except sqlite3.Error as exc:
            raise ComponentError(f"source database metadata cannot be read: {exc}") from exc
        if mode_row is not None and mode_row[0] == db.DATA_MODE_LIVE:
            raise ComponentError(
                "refusing to snapshot a database labelled LIVE; WP-1 authorization "
                "covers disposable synthetic databases only"
            )
        dst = sqlite3.connect(str(destination), timeout=30.0)
        dst.execute("PRAGMA journal_mode = DELETE")
        dst.execute("PRAGMA synchronous = FULL")
        dst.execute("PRAGMA foreign_keys = ON")
        src.backup(dst)
        dst.commit()
        # The backup API copies the source header, including a WAL journal mode.
        # Convert the completed image to a self-contained DELETE-journal database.
        converted = dst.execute("PRAGMA journal_mode = DELETE").fetchone()
        if converted is None or str(converted[0]).lower() != "delete":
            raise ComponentError(f"could not make snapshot self-contained (journal_mode={converted!r})")
        dst.commit()
    except sqlite3.Error as exc:
        raise ComponentError(f"SQLite Online Backup API failed: {exc}") from exc
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()
    sidecars = [p.name for p in _sidecars(destination) if p.exists()]
    if sidecars:
        raise ComponentError(f"snapshot creation left sidecar files: {sidecars}")
    flush_file_data(destination)
    return started, _utc(None)


def _parse_checksums(path: Path) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    listed: dict[str, str] = {}
    if not path.is_file():
        return listed, [f"missing {CHECKSUM_FILE}"]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return listed, [f"cannot read {CHECKSUM_FILE}: {exc}"]
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = _CHECKSUM_RE.match(line)
        if not match:
            errors.append(f"{CHECKSUM_FILE} line {lineno} is malformed")
            continue
        digest, name = match.group(1), match.group(2)
        if name not in (SNAPSHOT_FILE, COMPONENT_FILE):
            errors.append(f"{CHECKSUM_FILE} has unexpected or unsafe entry {name!r}")
            continue
        if name in listed:
            errors.append(f"{CHECKSUM_FILE} lists {name} more than once")
        listed[name] = digest
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        if name not in listed:
            errors.append(f"{CHECKSUM_FILE} does not list {name}")
    return listed, errors


def _metadata_checks(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if not path.is_file():
        return None, [f"missing {COMPONENT_FILE}"]
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"cannot parse {COMPONENT_FILE}: {exc}"]
    if not isinstance(meta, dict):
        return None, [f"{COMPONENT_FILE} is not a JSON object"]
    required = (
        "format_version", "snapshot_id", "logical_snapshot_id", "artifact_type", "set_id",
        "od10_complete", "archive_tree_included", "od10_statement", "snapshot",
        "capture", "source_identity", "application", "database", "verification", "created_utc",
    )
    for key in required:
        if key not in meta:
            errors.append(f"{COMPONENT_FILE} missing field {key}")
    if meta.get("format_version") != FORMAT_VERSION:
        errors.append(f"{COMPONENT_FILE} format_version invalid")
    if meta.get("artifact_type") != ARTIFACT_TYPE:
        errors.append(f"{COMPONENT_FILE} artifact_type invalid")
    if meta.get("set_id") is not None:
        errors.append(f"{COMPONENT_FILE} set_id must be null for standalone components")
    if meta.get("od10_complete") is not False:
        errors.append(f"{COMPONENT_FILE} od10_complete must be false")
    if meta.get("archive_tree_included") is not False:
        errors.append(f"{COMPONENT_FILE} archive_tree_included must be false")
    if not isinstance(meta.get("od10_statement"), str) or "NOT a complete OD-10 backup" not in meta["od10_statement"]:
        errors.append(f"{COMPONENT_FILE} lacks explicit non-OD-10 statement")
    for key in ("snapshot_id", "logical_snapshot_id"):
        try:
            _validate_id(str(meta.get(key)), key)
        except ValueError as exc:
            errors.append(str(exc))
    snapshot = meta.get("snapshot")
    if not isinstance(snapshot, dict):
        errors.append(f"{COMPONENT_FILE} snapshot metadata must be an object")
    else:
        if snapshot.get("filename") != SNAPSHOT_FILE:
            errors.append(f"{COMPONENT_FILE} snapshot filename invalid")
        if not isinstance(snapshot.get("bytes"), int) or snapshot.get("bytes", 0) <= 0:
            errors.append(f"{COMPONENT_FILE} snapshot byte size invalid")
        digest = snapshot.get("sha256")
        if not isinstance(digest, str) or not re.match(r"^[0-9a-f]{64}$", digest):
            errors.append(f"{COMPONENT_FILE} snapshot SHA-256 invalid")
    for key in ("capture", "source_identity", "application", "database", "verification"):
        if not isinstance(meta.get(key), dict):
            errors.append(f"{COMPONENT_FILE} {key} must be an object")
    capture = meta.get("capture")
    if isinstance(capture, dict):
        for key in ("started_utc", "completed_utc"):
            if not isinstance(capture.get(key), str) or not capture.get(key):
                errors.append(f"{COMPONENT_FILE} capture.{key} invalid")
    source_identity = meta.get("source_identity")
    if isinstance(source_identity, dict):
        if not isinstance(source_identity.get("basename"), str):
            errors.append(f"{COMPONENT_FILE} source_identity.basename invalid")
        if not isinstance(source_identity.get("resolved_path_sha256"), str) or not re.match(
            r"^[0-9a-f]{64}$", str(source_identity.get("resolved_path_sha256"))
        ):
            errors.append(f"{COMPONENT_FILE} source_identity.resolved_path_sha256 invalid")
    application = meta.get("application")
    if isinstance(application, dict):
        for key in ("name", "version"):
            if not isinstance(application.get(key), str) or not application.get(key):
                errors.append(f"{COMPONENT_FILE} application.{key} invalid")
    database = meta.get("database")
    if isinstance(database, dict):
        if database.get("mode") not in (db.DATA_MODE_LIVE, db.DATA_MODE_SIMULATED):
            errors.append(f"{COMPONENT_FILE} database.mode invalid")
        if str(database.get("schema_version")) != str(db.SCHEMA_VERSION):
            errors.append(f"{COMPONENT_FILE} database.schema_version invalid")
    verification = meta.get("verification")
    if isinstance(verification, dict):
        if verification.get("result") != CONTENT_VALID_STATE:
            errors.append(f"{COMPONENT_FILE} verification.result invalid")
        if verification.get("self_contained") is not True:
            errors.append(f"{COMPONENT_FILE} verification.self_contained must be true")
    if not isinstance(meta.get("created_utc"), str) or not meta.get("created_utc"):
        errors.append(f"{COMPONENT_FILE} created_utc invalid")
    if meta.get("namespace_durability") not in (None, NAMESPACE_DURABILITY):
        errors.append(f"{COMPONENT_FILE} namespace_durability must be UNPROVEN")
    if meta.get("namespace_durability_state") not in (None, NAMESPACE_DURABILITY_STATE):
        errors.append(f"{COMPONENT_FILE} namespace_durability_state invalid")
    if errors:
        return None, errors
    return meta, []


def verify_component(
    component_dir: Path,
    *,
    expected_snapshot_id: str | None = None,
    expected_logical_snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Validate a component directory and all three authoritative files."""
    component_dir = Path(component_dir)
    errors: list[str] = []
    result: dict[str, Any] = {
        "ok": False,
        "errors": errors,
        "snapshot_id": None,
        "logical_snapshot_id": None,
        "component_sha256": None,
        "checksums_sha256": None,
        "snapshot_sha256": None,
        "metadata": None,
        "snapshot_verification": None,
    }
    if not component_dir.is_dir():
        errors.append("component directory missing")
        return result
    try:
        children = list(component_dir.iterdir())
        entries = {p.name for p in children}
    except OSError as exc:
        errors.append(f"cannot list component directory: {exc}")
        return result
    if any(p.is_symlink() for p in children):
        errors.append("component directory contains a symlink entry")
    if any(p.name in AUTHORITATIVE_FILES and not p.is_file() for p in children):
        errors.append("an authoritative component entry is not a regular file")
    if entries != set(AUTHORITATIVE_FILES):
        missing = sorted(set(AUTHORITATIVE_FILES) - entries)
        extra = sorted(entries - set(AUTHORITATIVE_FILES))
        if missing:
            errors.append(f"missing authoritative files: {missing}")
        if extra:
            errors.append(f"unexpected component entries: {extra}")
    listed, checksum_errors = _parse_checksums(component_dir / CHECKSUM_FILE)
    errors.extend(checksum_errors)
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        path = component_dir / name
        if not path.is_file():
            continue
        try:
            actual = _sha256_file(path)
        except OSError as exc:
            errors.append(f"cannot hash {name}: {exc}")
            continue
        if name in listed and listed[name] != actual:
            errors.append(f"checksum mismatch for {name}")
    meta, meta_errors = _metadata_checks(component_dir / COMPONENT_FILE)
    errors.extend(meta_errors)
    if meta is not None:
        result["snapshot_id"] = meta.get("snapshot_id")
        result["logical_snapshot_id"] = meta.get("logical_snapshot_id")
        if expected_snapshot_id is not None and meta.get("snapshot_id") != expected_snapshot_id:
            errors.append(
                f"component snapshot_id {meta.get('snapshot_id')!r} does not match expected {expected_snapshot_id!r}"
            )
        if expected_logical_snapshot_id is not None and meta.get("logical_snapshot_id") != expected_logical_snapshot_id:
            errors.append("component logical_snapshot_id does not match expected")
        snapshot_path = component_dir / SNAPSHOT_FILE
        snapshot_meta = meta.get("snapshot") or {}
        if snapshot_path.is_file():
            try:
                actual_size = snapshot_path.stat().st_size
                actual_hash = _sha256_file(snapshot_path)
                result["snapshot_sha256"] = actual_hash
                if snapshot_meta.get("bytes") != actual_size:
                    errors.append("snapshot byte size does not match component metadata")
                if snapshot_meta.get("sha256") != actual_hash:
                    errors.append("snapshot SHA-256 does not match component metadata")
            except OSError as exc:
                errors.append(f"cannot read snapshot metadata: {exc}")
            database_meta = meta.get("database") if isinstance(meta.get("database"), dict) else {}
            sv = verify_snapshot(
                snapshot_path,
                expected_mode=database_meta.get("mode"),
                expected_schema=database_meta.get("schema_version"),
            )
            result["snapshot_verification"] = sv
            if not sv["ok"]:
                errors.extend(f"snapshot: {e}" for e in sv["errors"])
        for key in (COMPONENT_FILE, CHECKSUM_FILE, SNAPSHOT_FILE):
            p = component_dir / key
            if p.is_file():
                try:
                    digest = _sha256_file(p)
                except OSError:
                    continue
                if key == COMPONENT_FILE:
                    result["component_sha256"] = digest
                elif key == CHECKSUM_FILE:
                    result["checksums_sha256"] = digest
                elif key == SNAPSHOT_FILE:
                    result["snapshot_sha256"] = digest
    result["metadata"] = meta
    result["ok"] = not errors
    return result


def _existing_logical_bindings(root: Path) -> list[tuple[str, str, str]]:
    """Return existing (logical_snapshot_id, snapshot_sha256, source) bindings."""
    paths = component_paths(root)
    bindings: list[tuple[str, str, str]] = []
    database_dir = paths["database"]
    if database_dir.is_dir():
        for child in database_dir.iterdir():
            if child.name.startswith(".") or not child.is_dir():
                continue
            try:
                meta = json.loads((child / COMPONENT_FILE).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(meta, dict):
                continue
            logical_id = meta.get("logical_snapshot_id")
            snapshot_meta = meta.get("snapshot")
            digest = snapshot_meta.get("sha256") if isinstance(snapshot_meta, dict) else None
            if isinstance(logical_id, str) and isinstance(digest, str):
                bindings.append((logical_id, digest, f"component:{child.name}"))
    receipts_dir = paths["receipts"]
    if receipts_dir.is_dir():
        for child in receipts_dir.iterdir():
            if child.name.startswith(".") or not child.name.endswith(".json"):
                continue
            try:
                receipt = json.loads(child.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(receipt, dict):
                continue
            logical_id = receipt.get("logical_snapshot_id")
            digest = receipt.get("snapshot_sha256")
            if isinstance(logical_id, str) and isinstance(digest, str):
                bindings.append((logical_id, digest, f"receipt:{child.name}"))
    return bindings


def validate_logical_snapshot_identity(entries: list[dict[str, Any]]) -> list[str]:
    """Return conflicts when one logical_snapshot_id is bound to different hashes."""
    seen: dict[str, set[str]] = {}
    for entry in entries:
        logical_id = entry.get("logical_snapshot_id")
        digest = entry.get("snapshot_sha256")
        if isinstance(logical_id, str) and isinstance(digest, str):
            seen.setdefault(logical_id, set()).add(digest)
    return [
        f"logical_snapshot_id {lid!r} is bound to multiple snapshot hashes: {sorted(hashes)}"
        for lid, hashes in sorted(seen.items()) if len(hashes) > 1
    ]


def _component_metadata(
    *,
    snapshot_id: str,
    logical_snapshot_id: str,
    source_path: Path,
    snapshot_size: int,
    snapshot_sha256: str,
    started_utc: str,
    completed_utc: str,
    verified_utc: str,
    verification: dict[str, Any],
) -> dict[str, Any]:
    resolved = str(Path(source_path).resolve())
    return {
        "format_version": FORMAT_VERSION,
        "snapshot_id": snapshot_id,
        "logical_snapshot_id": logical_snapshot_id,
        "artifact_type": ARTIFACT_TYPE,
        "set_id": None,
        "od10_complete": False,
        "archive_tree_included": False,
        "od10_statement": OD10_STATEMENT,
        "snapshot": {"filename": SNAPSHOT_FILE, "bytes": snapshot_size, "sha256": snapshot_sha256},
        "capture": {"started_utc": started_utc, "completed_utc": completed_utc},
        "source_identity": {
            "kind": "sqlite_database_file",
            "basename": Path(source_path).name,
            "resolved_path_sha256": _sha256_bytes(resolved.encode("utf-8")),
        },
        "application": {"name": APP_NAME, "version": __version__},
        "database": {
            "mode": verification["database_mode"],
            "schema_version": verification["schema_version"],
            "journal_mode": verification["journal_mode"],
            "tables": verification["tables"],
            "table_row_counts": verification["table_row_counts"],
        },
        "verification": {
            "verified_utc": verified_utc,
            "result": "CONTENT_VALID",
            "integrity_check": verification["integrity_check"],
            "foreign_key_check": verification["foreign_key_check"],
            "self_contained": verification["self_contained"],
            "errors": [],
        },
        "created_utc": completed_utc,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
    }


def _checksum_bytes(component_dir: Path) -> bytes:
    lines = []
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        lines.append(f"{_sha256_file(component_dir / name)}  {name}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _receipt_required_fields() -> tuple[str, ...]:
    return (
        "format_version", "receipt_id", "snapshot_id", "logical_snapshot_id", "artifact_type",
        "component_location", "component_json_sha256", "checksums_sha256", "snapshot_sha256",
        "publication_attempt_id", "publication_operation_result", "publication_evidence_state",
        "publication_operation", "timestamps", "publisher", "verification_result",
        "file_data_flush_evidence", "content_valid", "namespace_durability",
    )


def _parse_receipt(path: Path) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """Return (receipt, status, errors); status is absent|malformed|parsed."""
    if not path.exists():
        return None, "absent", []
    if not path.is_file():
        return None, "malformed", ["receipt path is not a regular file"]
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, "malformed", [f"cannot parse receipt: {exc}"]
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return None, "malformed", ["receipt is not a JSON object"]
    for field in _receipt_required_fields():
        if field not in receipt:
            errors.append(f"receipt missing field {field}")
    if receipt.get("format_version") != RECEIPT_FORMAT_VERSION:
        errors.append("receipt format_version invalid")
    if receipt.get("artifact_type") != ARTIFACT_TYPE:
        errors.append("receipt artifact_type invalid")
    if receipt.get("namespace_durability") != NAMESPACE_DURABILITY:
        errors.append("receipt namespace_durability must be UNPROVEN")
    if receipt.get("namespace_durability_state") not in (None, NAMESPACE_DURABILITY_STATE):
        errors.append("receipt namespace_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    if _FORBIDDEN_DURABLE_STATE in json.dumps(receipt, sort_keys=True):
        errors.append("receipt must not declare a durable-publication state")
    if receipt.get("publication_operation_result") not in ("SUCCEEDED", "FAILED", "UNKNOWN"):
        errors.append("receipt publication_operation_result invalid")
    if receipt.get("publication_evidence_state") not in (
        "NO_ATTEMPT_RECORD_SURVIVES", "ATTEMPT_RECORDED_OUTCOME_UNKNOWN", "PUBLICATION_OUTCOME_RECORDED",
    ):
        errors.append("receipt publication_evidence_state invalid")
    if errors:
        return None, "malformed", errors
    return receipt, "parsed", []


def _receipt_semantic_errors(receipt: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    result = receipt.get("publication_operation_result")
    state = receipt.get("publication_evidence_state")
    if result in ("SUCCEEDED", "FAILED") and state != "PUBLICATION_OUTCOME_RECORDED":
        errors.append("reported publication result requires PUBLICATION_OUTCOME_RECORDED evidence state")
    if result == "UNKNOWN" and state not in (
        "NO_ATTEMPT_RECORD_SURVIVES", "ATTEMPT_RECORDED_OUTCOME_UNKNOWN",
    ):
        errors.append("unknown publication result contradicts publication evidence state")
    operation = receipt.get("publication_operation")
    if not isinstance(operation, dict):
        errors.append("receipt publication_operation must be an object")
    elif operation.get("result") != result:
        errors.append("receipt publication_operation.result does not match publication_operation_result")
    return errors


def _receipt_binding_errors(receipt: dict[str, Any], snapshot_id: str, component: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if receipt.get("snapshot_id") != snapshot_id:
        errors.append("receipt snapshot_id does not match component")
    if receipt.get("logical_snapshot_id") != component.get("logical_snapshot_id"):
        errors.append("receipt logical_snapshot_id does not match component")
    if receipt.get("component_location") != f"components/database/{snapshot_id}":
        errors.append("receipt component_location does not match expected path")
    if receipt.get("snapshot_sha256") != component.get("snapshot_sha256"):
        errors.append("receipt snapshot hash does not match component")
    if receipt.get("component_json_sha256") != component.get("component_sha256"):
        errors.append("receipt component.json hash does not match component")
    if receipt.get("checksums_sha256") != component.get("checksums_sha256"):
        errors.append("receipt checksums hash does not match component")
    if receipt.get("content_valid") is not True:
        errors.append("receipt content_valid is not true")
    evidence = receipt.get("file_data_flush_evidence")
    expected_keys = set(AUTHORITATIVE_FILES)
    if not isinstance(evidence, dict) or not expected_keys.issubset(set(evidence)):
        errors.append("receipt file_data_flush_evidence does not cover all three authoritative files")
    else:
        extra = set(evidence) - expected_keys
        if extra:
            errors.append(f"receipt file_data_flush_evidence has unexpected entries: {sorted(extra)}")
        expected_hashes = {
            SNAPSHOT_FILE: component.get("snapshot_sha256"),
            COMPONENT_FILE: component.get("component_sha256"),
            CHECKSUM_FILE: component.get("checksums_sha256"),
        }
        for name in AUTHORITATIVE_FILES:
            item = evidence.get(name)
            if not isinstance(item, dict) or item.get("flushed") is not True:
                errors.append(f"receipt file_data_flush_evidence invalid for {name}")
                continue
            if item.get("sha256") != expected_hashes.get(name):
                errors.append(f"receipt file_data_flush_evidence hash mismatch for {name}")
    if receipt.get("namespace_durability_state") not in (None, NAMESPACE_DURABILITY_STATE):
        errors.append("receipt namespace_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    return errors


def _receipt_status(
    root: Path,
    snapshot_id: str,
    component_verification: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = component_paths(root)["receipts"] / f"{snapshot_id}.json"
    receipt, status, errors = _parse_receipt(path)
    if status != "parsed":
        return {"status": status, "receipt_path": str(path), "receipt": None, "errors": errors}
    semantic = _receipt_semantic_errors(receipt)
    if component_verification is not None:
        binding = _receipt_binding_errors(receipt, snapshot_id, component_verification)
        if receipt.get("publication_operation_result") == "FAILED":
            binding.append("receipt reports publication failure but component is visible")
        if binding or semantic:
            return {
                "status": "conflict", "receipt_path": str(path), "receipt": receipt,
                "errors": binding + semantic,
            }
    else:
        if receipt.get("snapshot_id") != snapshot_id:
            semantic = semantic + ["receipt snapshot_id does not match canonical receipt filename"]
        if semantic:
            return {
                "status": "conflict", "receipt_path": str(path), "receipt": receipt,
                "errors": semantic,
            }
    return {"status": "valid", "receipt_path": str(path), "receipt": receipt, "errors": []}


def _publication_operation_state(operation_result: str) -> str:
    if operation_result == "SUCCEEDED":
        return "PUBLICATION_OPERATION_SUCCEEDED"
    if operation_result == "FAILED":
        return "PUBLICATION_OPERATION_REPORTED_FAILED"
    return "PUBLICATION_OPERATION_OUTCOME_UNKNOWN"


def _build_receipt(
    *,
    receipt_id: str,
    attempt_id: str | None,
    snapshot_id: str,
    logical_snapshot_id: str,
    component_verification: dict[str, Any],
    operation_result: str,
    evidence_state: str,
    now_utc_value: str,
    origin: str,
    publisher_now: str | None = None,
    operation_type: str = "same_volume_directory_rename",
) -> dict[str, Any]:
    return {
        "format_version": RECEIPT_FORMAT_VERSION,
        "receipt_id": receipt_id,
        "receipt_origin": origin,
        "snapshot_id": snapshot_id,
        "logical_snapshot_id": logical_snapshot_id,
        "artifact_type": ARTIFACT_TYPE,
        "component_location": f"components/database/{snapshot_id}",
        "component_json_sha256": component_verification["component_sha256"],
        "checksums_sha256": component_verification["checksums_sha256"],
        "snapshot_sha256": component_verification["snapshot_sha256"],
        "publication_attempt_id": attempt_id,
        "publication_operation_result": operation_result,
        "publication_operation_state": _publication_operation_state(operation_result),
        "publication_evidence_state": evidence_state,
        "publication_operation": {
            "type": operation_type,
            "result": operation_result,
            "completed_utc": publisher_now,
            "write_through_requested": False,
        },
        "timestamps": {
            "recorded_utc": now_utc_value,
            "published_utc": publisher_now,
        },
        "publisher": {"name": APP_NAME, "version": __version__},
        "verification_result": {
            "result": CONTENT_VALID_STATE,
            "content_valid": True,
            "sqlite_integrity_check": component_verification["snapshot_verification"]["integrity_check"],
            "sqlite_foreign_key_check": component_verification["snapshot_verification"]["foreign_key_check"],
            "snapshot_self_contained": component_verification["snapshot_verification"]["self_contained"],
        },
        "file_data_flush_state": FILE_DATA_FLUSH_STATE,
        "file_data_flush_evidence": {
            SNAPSHOT_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["snapshot_sha256"], "mechanism": FLUSH_MECHANISM,
            },
            COMPONENT_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["component_sha256"], "mechanism": FLUSH_MECHANISM,
            },
            CHECKSUM_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["checksums_sha256"], "mechanism": FLUSH_MECHANISM,
            },
        },
        "content_valid": True,
        "content_state": CONTENT_VALID_STATE,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
        "namespace_durability_statement": (
            "Windows application-level directory-entry durability is not established by the "
            "currently documented mechanisms. File-data flush success and a successful rename "
            "are not proof of namespace persistence after power loss."
        ),
        "receipt_directory_durability": NAMESPACE_DURABILITY,
        "receipt_directory_durability_state": NAMESPACE_DURABILITY_STATE,
    }


def _write_receipt_no_overwrite(root: Path, receipt: dict[str, Any]) -> Path:
    paths = component_paths(root)
    receipts_dir = paths["receipts"]
    receipts_dir.mkdir(parents=True, exist_ok=True)
    snapshot_id = _validate_id(receipt["snapshot_id"], "snapshot_id")
    canonical = receipts_dir / f"{snapshot_id}.json"
    if canonical.exists():
        raise ComponentError(f"receipt already exists: {canonical}")
    tmp = receipts_dir / f".tmp-{snapshot_id}-{uuid.uuid4().hex[:12]}.json"
    try:
        _write_flushed(tmp, _json_bytes(receipt))
        if _sha256_file(tmp) != _sha256_bytes(_json_bytes(receipt)):
            raise ComponentError("receipt temporary file failed hash verification")
        if canonical.exists():
            raise ComponentError(f"receipt already exists: {canonical}")
        os.rename(tmp, canonical)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return canonical


def publish_database_component(
    root: Path,
    source_db: Path,
    *,
    snapshot_id: str | None = None,
    logical_snapshot_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create and publish one standalone database-only component."""
    root = Path(root)
    source_db = Path(source_db)
    snapshot_id = _validate_id(snapshot_id or _new_id("snap"), "snapshot_id")
    logical_snapshot_id = _validate_id(logical_snapshot_id or _new_id("logical"), "logical_snapshot_id")
    _ensure_source_allowed(root, source_db)
    paths = component_paths(root)
    database_dir = paths["database"]
    final_dir = database_dir / snapshot_id
    lock_path = paths["locks"] / f"{snapshot_id}.lock"
    logical_lock_path = paths["locks"] / f"logical-{logical_snapshot_id}.lock"
    with _ComponentLock(lock_path), _ComponentLock(logical_lock_path):
        if final_dir.exists():
            raise ComponentError(f"component target already exists: {final_dir}")
        database_dir.mkdir(parents=True, exist_ok=True)
        staging = database_dir / f".staging-{snapshot_id}-{uuid.uuid4().hex[:12]}"
        try:
            staging.mkdir(parents=False, exist_ok=False)
        except OSError as exc:
            raise ComponentError(f"cannot create private staging: {exc}") from exc
        staging_owned = True
        try:
            snapshot_path = staging / SNAPSHOT_FILE
            started_utc, completed_utc = _create_snapshot(source_db, snapshot_path)
            verification = verify_snapshot(snapshot_path)
            if not verification["ok"]:
                raise ComponentError("snapshot verification failed: " + "; ".join(verification["errors"]))
            snapshot_hash = _sha256_file(snapshot_path)
            snapshot_size = snapshot_path.stat().st_size
            for existing_logical, existing_hash, source in _existing_logical_bindings(root):
                if existing_logical == logical_snapshot_id and existing_hash != snapshot_hash:
                    raise ComponentError(
                        f"logical_snapshot_id {logical_snapshot_id!r} is already bound to a "
                        f"different snapshot hash by {source}"
                    )
            metadata = _component_metadata(
                snapshot_id=snapshot_id,
                logical_snapshot_id=logical_snapshot_id,
                source_path=source_db,
                snapshot_size=snapshot_size,
                snapshot_sha256=snapshot_hash,
                started_utc=started_utc,
                completed_utc=completed_utc,
                verified_utc=_utc(now),
                verification=verification,
            )
            _write_flushed(staging / COMPONENT_FILE, _json_bytes(metadata))
            _write_flushed(staging / CHECKSUM_FILE, _checksum_bytes(staging))
            staged_check = verify_component(
                staging, expected_snapshot_id=snapshot_id, expected_logical_snapshot_id=logical_snapshot_id,
            )
            if not staged_check["ok"]:
                raise ComponentError("staged component verification failed: " + "; ".join(staged_check["errors"]))
            attempt_id = _new_id("attempt")
            publication_utc = _utc(now)
            try:
                # Same-volume rename because staging and final are siblings under components/database.
                os.rename(staging, final_dir)
            except OSError as exc:
                failure_receipt_path: str | None = None
                try:
                    failure_receipt = _build_receipt(
                        receipt_id=_new_id("receipt"),
                        attempt_id=attempt_id,
                        snapshot_id=snapshot_id,
                        logical_snapshot_id=logical_snapshot_id,
                        component_verification=staged_check,
                        operation_result="FAILED",
                        evidence_state="PUBLICATION_OUTCOME_RECORDED",
                        now_utc_value=_utc(now),
                        origin="PUBLICATION",
                        publisher_now=publication_utc,
                    )
                    failure_receipt_path = str(_write_receipt_no_overwrite(root, failure_receipt))
                except Exception:
                    failure_receipt_path = None
                publication_error = PublicationError(f"publication rename failed: {exc}")
                publication_error.receipt_path = failure_receipt_path
                raise publication_error from exc
            staging_owned = False
            final_check = verify_component(final_dir, expected_snapshot_id=snapshot_id)
            if not final_check["ok"]:
                # Do not delete or modify the now-visible generation.
                return {
                    "snapshot_id": snapshot_id,
                    "logical_snapshot_id": logical_snapshot_id,
                    "component_path": str(final_dir),
                    "receipt_path": None,
                    "content_valid": False,
                    "content_state": "CONTENT_INVALID",
                    "errors": final_check["errors"],
                    "file_data_flush_evidence_recorded": True,
                    "file_data_flush_state": FILE_DATA_FLUSH_STATE,
                    "publication_operation_result": "SUCCEEDED",
                    "publication_operation_state": "PUBLICATION_OPERATION_SUCCEEDED",
                    "namespace_durability": NAMESPACE_DURABILITY,
                    "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                    "publication_evidence_state": "ATTEMPT_RECORDED_OUTCOME_UNKNOWN",
                    "generation_visibility": "GENERATION_VISIBLE",
                    "receipt_status": "NOT_CREATED_CONTENT_INVALID",
                }
            receipt = _build_receipt(
                receipt_id=_new_id("receipt"),
                attempt_id=attempt_id,
                snapshot_id=snapshot_id,
                logical_snapshot_id=logical_snapshot_id,
                component_verification=final_check,
                operation_result="SUCCEEDED",
                evidence_state="PUBLICATION_OUTCOME_RECORDED",
                now_utc_value=_utc(now),
                origin="PUBLICATION",
                publisher_now=publication_utc,
            )
            try:
                receipt_path = _write_receipt_no_overwrite(root, receipt)
                receipt_status = "PUBLICATION_OUTCOME_RECORDED"
                evidence_state = "PUBLICATION_OUTCOME_RECORDED"
                result_receipt_path: str | None = str(receipt_path)
            except Exception as exc:  # visible component is retained
                receipt_status = f"RECEIPT_WRITE_FAILED: {type(exc).__name__}: {exc}"
                evidence_state = "ATTEMPT_RECORDED_OUTCOME_UNKNOWN"
                result_receipt_path = None
            return {
                "snapshot_id": snapshot_id,
                "logical_snapshot_id": logical_snapshot_id,
                "component_path": str(final_dir),
                "receipt_path": result_receipt_path,
                "content_valid": True,
                "content_state": CONTENT_VALID_STATE,
                "file_data_flush_evidence_recorded": True,
                "file_data_flush_state": FILE_DATA_FLUSH_STATE,
                "publication_operation_result": "SUCCEEDED",
                "publication_operation_state": "PUBLICATION_OPERATION_SUCCEEDED",
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "publication_evidence_state": evidence_state,
                "generation_visibility": "GENERATION_VISIBLE",
                "generation_visibility_state": "GENERATION_VISIBLE",
                "receipt_status": receipt_status,
                "receipt_error": None if result_receipt_path else receipt_status,
            }
        except Exception:
            if staging_owned and staging.exists():
                # Only this job's private, unpublished staging is disposable.
                import shutil
                shutil.rmtree(staging, ignore_errors=True)
            raise


def recover_component(root: Path, snapshot_id: str) -> dict[str, Any]:
    """Conservative receipt recovery without changing the immutable component."""
    root = Path(root)
    snapshot_id = _validate_id(snapshot_id, "snapshot_id")
    paths = component_paths(root)
    component_dir = paths["database"] / snapshot_id
    lock_path = paths["locks"] / f"{snapshot_id}.lock"
    with _ComponentLock(lock_path):
        verification = verify_component(component_dir, expected_snapshot_id=snapshot_id)
        if not verification["ok"]:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": False,
                "errors": verification["errors"],
                "receipt_status": "COMPONENT_INVALID",
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        receipt_info = _receipt_status(root, snapshot_id, verification)
        status = receipt_info["status"]
        if status in ("malformed", "conflict"):
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "RECEIPT_MALFORMED" if status == "malformed" else "RECEIPT_CONFLICT",
                "errors": receipt_info["errors"],
                "receipt_preserved": True,
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        if status == "valid":
            receipt_path = Path(receipt_info["receipt_path"])
            before_hash = _sha256_file(receipt_path)
            try:
                flush_file_data(receipt_path)
            except OSError as exc:
                return {
                    "snapshot_id": snapshot_id,
                    "content_valid": True,
                    "receipt_status": "RECEIPT_FILE_FLUSH_FAILED",
                    "errors": [str(exc)],
                    "namespace_durability": NAMESPACE_DURABILITY,
                }
            if _sha256_file(receipt_path) != before_hash:
                return {
                    "snapshot_id": snapshot_id,
                    "content_valid": True,
                    "receipt_status": "RECEIPT_CHANGED_DURING_FLUSH",
                    "namespace_durability": NAMESPACE_DURABILITY,
                }
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "VALID_EXISTING_RECEIPT",
                "receipt_file_flushed": True,
                "receipt_directory_durability": NAMESPACE_DURABILITY,
                "namespace_durability": NAMESPACE_DURABILITY,
                "publication_evidence_state": receipt_info["receipt"].get("publication_evidence_state"),
            }
        # Absent receipt: fully validate, reflush all three files, verify unchanged, then create.
        before = {
            SNAPSHOT_FILE: _sha256_file(component_dir / SNAPSHOT_FILE),
            COMPONENT_FILE: _sha256_file(component_dir / COMPONENT_FILE),
            CHECKSUM_FILE: _sha256_file(component_dir / CHECKSUM_FILE),
        }
        try:
            for name in AUTHORITATIVE_FILES:
                flush_file_data(component_dir / name)
        except OSError as exc:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "FILE_DATA_FLUSH_FAILED",
                "errors": [str(exc)],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        after = {name: _sha256_file(component_dir / name) for name in AUTHORITATIVE_FILES}
        if after != before:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "COMPONENT_CHANGED_DURING_FLUSH",
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        recheck = verify_component(component_dir, expected_snapshot_id=snapshot_id)
        if not recheck["ok"]:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": False,
                "receipt_status": "COMPONENT_INVALID_AFTER_FLUSH",
                "errors": recheck["errors"],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        receipt = _build_receipt(
            receipt_id=_new_id("receipt"),
            attempt_id=None,
            snapshot_id=snapshot_id,
            logical_snapshot_id=recheck["logical_snapshot_id"],
            component_verification=recheck,
            operation_result="UNKNOWN",
            evidence_state="NO_ATTEMPT_RECORD_SURVIVES",
            now_utc_value=_utc(None),
            origin="RECOVERY_RECREATION",
            operation_type="no_publication_operation_observed_receipt_recovery",
        )
        try:
            receipt_path = _write_receipt_no_overwrite(root, receipt)
        except Exception as exc:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": f"RECEIPT_CREATION_FAILED: {type(exc).__name__}: {exc}",
                "errors": [str(exc)],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        return {
            "snapshot_id": snapshot_id,
            "content_valid": True,
            "receipt_status": "RECEIPT_RECREATED",
            "receipt_path": str(receipt_path),
            "receipt_origin": "RECOVERY_RECREATION",
            "file_data_flush_evidence_recorded": True,
            "publication_evidence_state": "NO_ATTEMPT_RECORD_SURVIVES",
            "namespace_durability": NAMESPACE_DURABILITY,
        }


def startup_scan(root: Path) -> dict[str, Any]:
    """Read-only scan of visible components, receipts and abandoned staging."""
    root = Path(root)
    paths = component_paths(root)
    database_dir = paths["database"]
    receipts_dir = paths["receipts"]
    components: list[dict[str, Any]] = []
    staging: list[dict[str, Any]] = []
    absent: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    seen_component_ids: set[str] = set()
    if database_dir.is_dir():
        for child in sorted(database_dir.iterdir(), key=lambda p: p.name):
            if child.name.startswith(".staging-"):
                staging.append({
                    "name": child.name, "path": str(child),
                    "classification": "INCOMPLETE_STAGING", "accepted_as_backup": False,
                })
                continue
            if child.name.startswith(".") or not child.is_dir():
                continue
            snapshot_id = child.name
            seen_component_ids.add(snapshot_id)
            verification = verify_component(child, expected_snapshot_id=snapshot_id)
            receipt_info = _receipt_status(root, snapshot_id)
            entry: dict[str, Any] = {
                "snapshot_id": snapshot_id,
                "logical_snapshot_id": verification.get("logical_snapshot_id"),
                "snapshot_sha256": verification.get("snapshot_sha256"),
                "component_path": str(child),
                "generation_visibility": "GENERATION_VISIBLE",
                "generation_visibility_state": "GENERATION_VISIBLE",
                "content_valid": verification["ok"],
                "content_state": CONTENT_VALID_STATE if verification["ok"] else "CONTENT_INVALID",
                "errors": list(verification["errors"]),
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "receipt_status": receipt_info["status"],
                "restore_verified": False,
            }
            if not verification["ok"]:
                entry["state"] = "COMPONENT_INVALID"
                entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            else:
                entry["state"] = "RESTART_VISIBLE_CONTENT_VALIDATED"
                entry["file_data_flush_evidence_recorded"] = True
                entry["file_data_flush_state"] = FILE_DATA_FLUSH_STATE
                if receipt_info["status"] == "valid":
                    expected_binding = _receipt_binding_errors(
                        receipt_info["receipt"], snapshot_id, verification,
                    )
                    semantic_errors = _receipt_semantic_errors(receipt_info["receipt"])
                    if expected_binding or semantic_errors:
                        entry["receipt_status"] = "RECEIPT_CONFLICT"
                        entry["receipt_errors"] = expected_binding + semantic_errors
                        entry["state"] = "RECEIPT_CONFLICT"
                        entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                    else:
                        receipt = receipt_info["receipt"]
                        result = receipt.get("publication_operation_result")
                        evidence = receipt.get("publication_evidence_state")
                        entry["publication_evidence_state"] = evidence
                        entry["publication_operation_result"] = result
                        entry["publication_operation_state"] = _publication_operation_state(str(result))
                        if result == "FAILED":
                            entry["state"] = "PUBLICATION_EVIDENCE_CONFLICT"
                            entry["publication_evidence_conflict"] = True
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        elif result == "SUCCEEDED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        elif evidence == "ATTEMPT_RECORDED_OUTCOME_UNKNOWN":
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        else:
                            entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                elif receipt_info["status"] == "malformed":
                    entry["receipt_status"] = "RECEIPT_MALFORMED"
                    entry["state"] = "RECEIPT_MALFORMED"
                    entry["receipt_errors"] = receipt_info["errors"]
                    entry["publication_evidence_state"] = "NO_ATTEMPT_RECORD_SURVIVES"
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                elif receipt_info["status"] == "conflict":
                    entry["receipt_status"] = "RECEIPT_CONFLICT"
                    entry["state"] = "RECEIPT_CONFLICT"
                    entry["receipt_errors"] = receipt_info["errors"]
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                else:
                    entry["receipt_status"] = "absent"
                    entry["publication_evidence_state"] = "NO_ATTEMPT_RECORD_SURVIVES"
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            components.append(entry)
    if receipts_dir.is_dir():
        for child in sorted(receipts_dir.iterdir(), key=lambda p: p.name):
            if child.name.startswith(".tmp-"):
                staging.append({
                    "name": child.name, "path": str(child),
                    "classification": "INCOMPLETE_RECEIPT_TMP", "accepted_as_backup": False,
                })
                continue
            if not child.name.endswith(".json"):
                continue
            snapshot_id = child.name[:-5]
            if snapshot_id in seen_component_ids:
                continue
            receipt, status, errors = _parse_receipt(child)
            item: dict[str, Any] = {
                "snapshot_id": snapshot_id,
                "receipt_path": str(child),
                "receipt_parse_status": status,
                "errors": list(errors),
                "generation_visibility": "NO_VISIBLE_GENERATION",
                "generation_visibility_state": "NO_VISIBLE_GENERATION",
                "content_valid": False,
                "content_state": "NO_VISIBLE_GENERATION",
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "restore_verified": False,
            }
            if status != "parsed":
                item["receipt_status"] = "RECEIPT_MALFORMED"
                item["state"] = "RECEIPT_MALFORMED"
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                absent.append(item)
                continue
            semantic = _receipt_semantic_errors(receipt)
            if receipt.get("snapshot_id") != snapshot_id:
                semantic.append("receipt snapshot_id does not match canonical receipt filename")
            if semantic:
                item["receipt_parse_status"] = "conflict"
                item["receipt_status"] = "RECEIPT_CONFLICT"
                item["state"] = "RECEIPT_CONFLICT"
                item["errors"] = item["errors"] + semantic
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                absent.append(item)
                continue
            item["receipt_status"] = "valid"
            item["logical_snapshot_id"] = receipt.get("logical_snapshot_id")
            item["snapshot_sha256"] = receipt.get("snapshot_sha256")
            evidence = receipt.get("publication_evidence_state")
            result = receipt.get("publication_operation_result")
            item["publication_evidence_state"] = evidence
            item["publication_operation_result"] = result
            item["publication_operation_state"] = _publication_operation_state(str(result))
            if result == "SUCCEEDED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                item["generation_visibility"] = "MISSING_EXPECTED_GENERATION"
                item["generation_visibility_state"] = "MISSING_EXPECTED_GENERATION"
                item["state"] = "MISSING_EXPECTED_GENERATION"
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                missing.append(item)
            elif result == "FAILED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                item["state"] = PUBLICATION_FAILED_STATE
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
            elif evidence == "ATTEMPT_RECORDED_OUTCOME_UNKNOWN":
                item["state"] = "ATTEMPT_RECORDED_OUTCOME_UNKNOWN"
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
            else:
                item["state"] = "NO_VISIBLE_GENERATION_PUBLICATION_HISTORY_UNKNOWN"
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            absent.append(item)
    identity_inputs = [
        {"logical_snapshot_id": c.get("logical_snapshot_id"), "snapshot_sha256": c.get("snapshot_sha256")}
        for c in components if c.get("content_valid")
    ] + [
        {"logical_snapshot_id": m.get("logical_snapshot_id"), "snapshot_sha256": m.get("snapshot_sha256")}
        for m in absent if m.get("logical_snapshot_id") and m.get("snapshot_sha256")
    ]
    conflicts = validate_logical_snapshot_identity(identity_inputs)
    conflict_logical_ids: set[str] = set()
    grouped: dict[str, set[str]] = {}
    for entry in identity_inputs:
        logical_id = entry.get("logical_snapshot_id")
        digest = entry.get("snapshot_sha256")
        if isinstance(logical_id, str) and isinstance(digest, str):
            grouped.setdefault(logical_id, set()).add(digest)
    for logical_id, hashes in grouped.items():
        if len(hashes) > 1:
            conflict_logical_ids.add(logical_id)
    for collection in (components, absent):
        for entry in collection:
            if entry.get("logical_snapshot_id") in conflict_logical_ids:
                entry["logical_identity_conflict"] = True
                if entry.get("state") == "RESTART_VISIBLE_CONTENT_VALIDATED":
                    entry["state"] = "LOGICAL_IDENTITY_CONFLICT"
    return {
        "components": components,
        "absent_generations": absent,
        "missing_expected_generations": missing,
        "abandoned_staging": staging,
        "logical_identity_conflicts": conflicts,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
        "restore_verified": False,
    }
