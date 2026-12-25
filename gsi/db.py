"""SQLite storage for raw poll cycles, model snapshots, outcomes and context."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Iterable

from .timeutil import format_utc, now_utc, parse_utc

# Process-local cache for read-heavy loader calls. Raw-cycle and snapshot
# entries are keyed by cheap logical table signatures, so an outcomes-only
# write does not throw away the expensive parsed snapshot cache. Outcome
# entries use the database/WAL file signature. Keys include the database path,
# so separate processes and stores (live vs simulated) never share entries.
_LOAD_CACHE: "OrderedDict[tuple[Any, ...], Any]" = OrderedDict()
_LOAD_CACHE_LOCK = threading.Lock()
_LOAD_CACHE_MAX = 12


def clear_load_cache() -> None:
    with _LOAD_CACHE_LOCK:
        _LOAD_CACHE.clear()


def _main_db_path(conn: sqlite3.Connection) -> str | None:
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    for row in rows:
        # PRAGMA database_list rows are (seq, name, file).
        if row[1] == "main":
            path = row[2]
            if not path or path.startswith(":memory:"):
                return None
            return os.path.normcase(os.path.abspath(path))
    return None


def _file_signature(main_path: str) -> tuple[Any, ...]:
    # Main database changes (checkpoints/rebuilds) are tracked with mtime and
    # size. For the WAL only the size is used: SQLite bumps the WAL mtime when
    # the last connection closes even when no data changed, which would defeat
    # the cache. Every commit appends WAL frames (size grows) until a
    # checkpoint folds them into the main file (main mtime/size changes).
    stats: list[Any] = []
    try:
        st = os.stat(main_path)
        stats.append((st.st_mtime_ns, st.st_size))
    except OSError:
        stats.append(None)
    try:
        st = os.stat(main_path + "-wal")
        stats.append(st.st_size)
    except OSError:
        stats.append(None)
    return tuple(stats)


def _meta_int(conn: sqlite3.Connection, key: str) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if not row:
        return 0
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        return 0


def _bump_meta_int(conn: sqlite3.Connection, key: str) -> int:
    nxt = _meta_int(conn, key) + 1
    set_meta(conn, key, str(nxt))
    return nxt


def _cache_identity(conn: sqlite3.Connection, kind: str, extra: Any = None) -> tuple[Any, ...] | None:
    # Never serve cached reads while this connection has uncommitted writes.
    if conn.in_transaction:
        return None
    main_path = _main_db_path(conn)
    if main_path is None:
        return None
    try:
        if kind in ("cycles", "normalized"):
            # raw_cycles is append-only, so count + max id + total payload size
            # uniquely identifies its committed state. WAL reuse after a
            # checkpoint can leave file mtime/size unchanged across commits,
            # so file stats are not used for invalidation here.
            row = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS mx, COALESCE(SUM(LENGTH(payload)), 0) AS sz FROM raw_cycles"
            ).fetchone()
            sig: Any = ("cycles", int(row["n"]), int(row["mx"]), int(row["sz"]))
        elif kind == "snapshots":
            # Snapshots are replaced only via persist_snapshots, which bumps a
            # committed generation counter in `meta` inside the same
            # transaction. A pending-outcome commit therefore never evicts the
            # expensive parsed-snapshot cache.
            rows = conn.execute(
                "SELECT config_id, config_sha256, COUNT(*) AS n, COALESCE(MAX(cycle_id), 0) AS mx "
                "FROM snapshots GROUP BY config_id, config_sha256 ORDER BY config_id, config_sha256"
            ).fetchall()
            sig = (
                "snapshots",
                _meta_int(conn, "snapshots_generation"),
                tuple((r["config_id"], r["config_sha256"], int(r["n"]), int(r["mx"])) for r in rows),
            )
        elif kind == "outcomes":
            rows = conn.execute(
                "SELECT config_id, COUNT(*) AS n, COALESCE(MAX(rowid), 0) AS mr "
                "FROM outcomes GROUP BY config_id ORDER BY config_id"
            ).fetchall()
            sig = (
                "outcomes",
                _meta_int(conn, "outcomes_generation"),
                tuple((r["config_id"], int(r["n"]), int(r["mr"])) for r in rows),
            )
        else:
            sig = ("file", _file_signature(main_path))
    except sqlite3.Error:
        return None
    return (main_path, kind, extra, sig)


def _db_cache_key(conn: sqlite3.Connection, kind: str, extra: Any = None) -> tuple[Any, ...] | None:
    """Backward-compatible helper used by diagnostics/tests."""
    return _cache_identity(conn, kind, extra)


def _cached_load(conn: sqlite3.Connection, kind: str, extra: Any, builder: Callable[[], Any]) -> Any:
    key = _cache_identity(conn, kind, extra)
    if key is None:
        return builder()
    with _LOAD_CACHE_LOCK:
        if key in _LOAD_CACHE:
            _LOAD_CACHE.move_to_end(key)
            return _LOAD_CACHE[key]
    value = builder()
    with _LOAD_CACHE_LOCK:
        _LOAD_CACHE[key] = value
        _LOAD_CACHE.move_to_end(key)
        while len(_LOAD_CACHE) > _LOAD_CACHE_MAX:
            _LOAD_CACHE.popitem(last=False)
    return value

MODE_LIVE = "live"
MODE_SIMULATED = "simulated"
DATA_MODE_LIVE = "LIVE"
DATA_MODE_SIMULATED = "SIMULATED"
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS raw_cycles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    source TEXT NOT NULL,
    payload TEXT NOT NULL,
    ingested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_raw_cycles_completed ON raw_cycles(completed_at, id);
CREATE TABLE IF NOT EXISTS snapshots (
    cycle_id INTEGER NOT NULL,
    config_id TEXT NOT NULL,
    as_of TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    raw_gsi REAL,
    smoothed_gsi REAL,
    evaluated INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (cycle_id, config_id),
    FOREIGN KEY (cycle_id) REFERENCES raw_cycles(id)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_config_time ON snapshots(config_id, as_of);
CREATE INDEX IF NOT EXISTS idx_snapshots_config_hash ON snapshots(config_id, config_sha256, cycle_id);
CREATE TABLE IF NOT EXISTS outcomes (
    cycle_id INTEGER NOT NULL,
    config_id TEXT NOT NULL,
    horizon_minutes INTEGER NOT NULL,
    target_ts TEXT NOT NULL,
    resolution_status TEXT NOT NULL,
    resolved_ts TEXT,
    entry_price REAL,
    exit_price REAL,
    forward_return REAL,
    prediction_direction TEXT,
    outcome_direction TEXT,
    directional_hit INTEGER,
    resolution_reason TEXT,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (cycle_id, config_id, horizon_minutes)
);
CREATE INDEX IF NOT EXISTS idx_outcomes_config ON outcomes(config_id, horizon_minutes);
CREATE TABLE IF NOT EXISTS context_cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
"""


class ModeMismatchError(RuntimeError):
    pass


class ConfigIdentityError(RuntimeError):
    """Raised when a config_id is reused with a different effective config hash."""


def config_identity_key(config_id: str) -> str:
    return f"config_identity:{config_id}"


def registered_config_hash(conn: sqlite3.Connection, config_id: str) -> str | None:
    return get_meta(conn, config_identity_key(config_id))


def register_config_identity(conn: sqlite3.Connection, config_id: str, config_sha256: str) -> str:
    """Register the first effective hash for a config_id, or verify it matches.

    Same config_id with a different SHA-256 is rejected so historical snapshots
    and outcomes for that identity cannot be silently replaced.
    """
    if not isinstance(config_id, str) or not config_id:
        raise ConfigIdentityError("config_id is required")
    if not isinstance(config_sha256, str) or len(config_sha256) != 64:
        raise ConfigIdentityError(f"config_sha256 must be a 64-char hex digest for {config_id}")
    key = config_identity_key(config_id)
    existing = get_meta(conn, key)
    if existing is None:
        # Prefer an already-stored snapshot hash if present (databases created
        # before this guard) so the first registered identity matches history.
        snap_hashes = {
            row["config_sha256"]
            for row in conn.execute(
                "SELECT DISTINCT config_sha256 FROM snapshots WHERE config_id = ?",
                (config_id,),
            ).fetchall()
        }
        if len(snap_hashes) > 1:
            raise ConfigIdentityError(
                f"config_id {config_id} already has multiple snapshot hashes "
                f"{sorted(snap_hashes)}; refuse to register a single identity"
            )
        if len(snap_hashes) == 1:
            stored = next(iter(snap_hashes))
            if stored != config_sha256:
                raise ConfigIdentityError(
                    f"config_id {config_id} is bound to hash {stored} by existing "
                    f"snapshots; refusing different hash {config_sha256}. "
                    "Bump model_version / config_id for parameter changes."
                )
            set_meta(conn, key, stored)
            return stored
        set_meta(conn, key, config_sha256)
        return config_sha256
    if existing != config_sha256:
        raise ConfigIdentityError(
            f"config_id {config_id} is immutable: registered hash {existing}, "
            f"got {config_sha256}. Create a new model_version and config_id "
            "whenever any effective parameter changes."
        )
    return existing


def assert_configs_identity(conn: sqlite3.Connection, configs: Iterable[dict[str, Any]]) -> None:
    for cfg in configs:
        register_config_identity(conn, cfg["config_id"], cfg["_sha256"])


def paths_for_mode(root: Path, mode: str) -> dict[str, Path]:
    if mode not in (MODE_LIVE, MODE_SIMULATED):
        raise ValueError(f"unknown mode: {mode!r}")
    root = Path(root)
    runtime = root / "runtime"
    db_name = "live.sqlite3" if mode == MODE_LIVE else "simulated.sqlite3"
    export_dir = root / "exports" / ("live" if mode == MODE_LIVE else "simulated")
    return {"root": root, "runtime": runtime, "db": runtime / db_name, "exports": export_dir}


def data_mode_for(mode: str) -> str:
    return DATA_MODE_LIVE if mode == MODE_LIVE else DATA_MODE_SIMULATED


def connect(path: Path, mode: str | None = None) -> sqlite3.Connection:
    """Open (and if necessary initialize) a database connection.

    When mode is given, the database's meta.mode must match. This is a hard
    guard against silently opening the live database in simulated mode or the
    reverse.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.DatabaseError:
        pass
    conn.executescript(SCHEMA)
    if mode is not None:
        expected = data_mode_for(mode)
        row = conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
        if row is None:
            conn.execute("INSERT INTO meta(key, value) VALUES('mode', ?)", (expected,))
            conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
            conn.commit()
        elif row["value"] != expected:
            conn.close()
            raise ModeMismatchError(
                f"database {path} is labelled {row['value']!r}, refusing to open it as {expected!r}"
            )
    return conn


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _canonical_cycle_payload(cycle: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(cycle, dict):
        raise ValueError("cycle must be a JSON object")
    if not isinstance(cycle.get("endpoints"), dict) or not cycle["endpoints"]:
        raise ValueError("cycle.endpoints must be a non-empty object")
    out = dict(cycle)
    try:
        received = parse_utc(cycle.get("cycle_received_at") or cycle["cycle_completed_at"])
        completed = parse_utc(cycle["cycle_completed_at"])
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"cycle timestamps invalid: {exc}") from exc
    if completed < received:
        raise ValueError("cycle_completed_at precedes cycle_received_at")
    out["cycle_received_at"] = format_utc(received)
    out["cycle_completed_at"] = format_utc(completed)
    return out


def insert_raw_cycle(
    conn: sqlite3.Connection,
    cycle: dict[str, Any],
    source: str = "gold-api",
    ingested_at: str | None = None,
) -> tuple[int, bool]:
    """Insert one raw cycle idempotently. Returns (row_id, inserted)."""
    canonical = _canonical_cycle_payload(cycle)
    payload_text = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    dedupe_key = hashlib.sha256(payload_text.encode("utf-8")).hexdigest()
    received = canonical["cycle_received_at"]
    completed = canonical["cycle_completed_at"]
    ing = ingested_at or format_utc(now_utc())
    cur = conn.execute(
        "INSERT OR IGNORE INTO raw_cycles(dedupe_key, received_at, completed_at, source, payload, ingested_at) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        (dedupe_key, received, completed, source, payload_text, ing),
    )
    inserted = cur.rowcount > 0
    if inserted:
        row_id = int(cur.lastrowid)
    else:
        row = conn.execute("SELECT id FROM raw_cycles WHERE dedupe_key = ?", (dedupe_key,)).fetchone()
        row_id = int(row["id"]) if row else -1
    return row_id, inserted


def import_jsonl(conn: sqlite3.Connection, path: Path) -> dict[str, Any]:
    """Import raw poll cycles from a JSONL file. Idempotent by payload hash."""
    path = Path(path)
    inserted = duplicates = invalid = 0
    errors: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as fh:
        for lineno, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue
            try:
                cycle = json.loads(text)
            except json.JSONDecodeError as exc:
                invalid += 1
                errors.append({"line": lineno, "error": f"invalid JSON: {exc}"})
                continue
            try:
                _, was_inserted = insert_raw_cycle(conn, cycle, source="gold-api-raw-jsonl")
            except ValueError as exc:
                invalid += 1
                errors.append({"line": lineno, "error": str(exc)})
                continue
            if was_inserted:
                inserted += 1
            else:
                duplicates += 1
    conn.commit()
    return {
        "path": str(path),
        "inserted": inserted,
        "duplicates": duplicates,
        "invalid": invalid,
        "errors": errors[:50],
    }


def load_cycles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    def _load() -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT id, received_at, completed_at, source, payload FROM raw_cycles ORDER BY completed_at ASC, id ASC"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["payload"])
            out.append(
                {
                    "id": int(row["id"]),
                    "received_at": row["received_at"],
                    "completed_at": row["completed_at"],
                    "source": row["source"],
                    "payload": payload,
                }
            )
        return out

    return _cached_load(conn, "cycles", None, _load)


def _snapshot_rows_digest(rows: list[tuple[Any, ...]]) -> str:
    """Digest of snapshot identity + stored payload for incremental checks."""
    h = hashlib.sha256()
    for row in rows:
        h.update(str(row[0]).encode("ascii"))
        h.update(b"\x00")
        h.update(row[7].encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def persist_snapshots(conn: sqlite3.Connection, snapshots: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Persist evaluated snapshots for the config IDs present in snapshots.

    Each config_id has an immutable effective hash. A different hash for the
    same config_id is rejected before any historical snapshots or outcomes are
    modified. With an unchanged identity, recomputation is deterministic and
    already-resolved forward outcomes remain valid. Only newly arrived
    snapshots are appended when the stored prefix is byte-identical to the new
    evaluation; changed/rewritten/backfilled history triggers a full
    replacement for that config (same hash only).
    """
    snaps = list(snapshots)
    by_config: dict[str, list[dict[str, Any]]] = {}
    for snap in snaps:
        by_config.setdefault(snap["config_id"], []).append(snap)
    # Reject identity conflicts before deleting anything.
    for config_id, items in by_config.items():
        hashes = {item["config_sha256"] for item in items}
        if len(hashes) != 1:
            raise ConfigIdentityError(
                f"persist_snapshots received multiple hashes for {config_id}: {sorted(hashes)}"
            )
        register_config_identity(conn, config_id, items[0]["config_sha256"])
    inserted = 0
    cleared_outcomes = 0
    snapshots_changed = False
    outcomes_changed = False
    for config_id, items in by_config.items():
        new_hash = items[0]["config_sha256"]
        old_hashes = {
            row["config_sha256"]
            for row in conn.execute(
                "SELECT DISTINCT config_sha256 FROM snapshots WHERE config_id = ?", (config_id,)
            ).fetchall()
        }
        rows = []
        for snap in items:
            evaluated = 1 if (snap.get("smoothed_gsi") is not None and not snap.get("suppressed")) else 0
            rows.append(
                (
                    int(snap["cycle_id"]),
                    snap["config_id"],
                    snap["as_of"],
                    new_hash,
                    snap.get("raw_gsi"),
                    snap.get("smoothed_gsi"),
                    evaluated,
                    json.dumps(snap, separators=(",", ":"), ensure_ascii=False, allow_nan=False),
                )
            )
        digest_key = f"snapshots_digest:{config_id}"
        replace = True
        to_write: list[tuple[Any, ...]] = rows
        if old_hashes == {new_hash}:
            stored = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(MAX(cycle_id), 0) AS mx, MAX(as_of) AS ma "
                "FROM snapshots WHERE config_id = ?",
                (config_id,),
            ).fetchone()
            stored_count = int(stored["n"])
            max_cycle = int(stored["mx"])
            max_as_of = parse_utc(stored["ma"]) if stored["ma"] else None
            prefix = [r for r in rows if r[0] <= max_cycle]
            tail = [r for r in rows if r[0] > max_cycle]
            append_only = (
                len(prefix) == stored_count
                and get_meta(conn, digest_key) == _snapshot_rows_digest(prefix)
                and all(max_as_of is None or parse_utc(r[2]) > max_as_of for r in tail)
            )
            if append_only:
                replace = False
                to_write = tail
            else:
                # Historical snapshots changed while the config hash stayed the
                # same: replace them and invalidate outcomes only for cycles
                # whose snapshot changed or disappeared. Outcomes for unchanged
                # snapshots remain valid because the config hash is unchanged.
                snapshots_changed = True
                old_rows = conn.execute(
                    "SELECT cycle_id, payload FROM snapshots WHERE config_id = ?", (config_id,)
                ).fetchall()
                old_payloads = {int(r["cycle_id"]): r["payload"] for r in old_rows}
                new_payloads = {int(r[0]): r[7] for r in rows}
                invalid_cycles = [
                    cid for cid, old_payload in old_payloads.items()
                    if new_payloads.get(cid) != old_payload
                ]
                if invalid_cycles:
                    marks = ",".join("?" for _ in invalid_cycles)
                    cur = conn.execute(
                        f"DELETE FROM outcomes WHERE config_id = ? AND cycle_id IN ({marks})",
                        [config_id, *invalid_cycles],
                    )
                    if cur.rowcount:
                        cleared_outcomes += cur.rowcount
                        outcomes_changed = True
        else:
            # Identity guard above rejects hash changes; reaching here with
            # non-empty old_hashes that differ from new_hash is a programming error.
            if old_hashes and old_hashes != {new_hash}:
                raise ConfigIdentityError(
                    f"internal error: config_id {config_id} hash mismatch slipped past identity guard"
                )
            snapshots_changed = snapshots_changed or bool(old_hashes or rows)
        if replace:
            conn.execute("DELETE FROM snapshots WHERE config_id = ?", (config_id,))
        if to_write:
            conn.executemany(
                "INSERT INTO snapshots(cycle_id, config_id, as_of, config_sha256, raw_gsi, smoothed_gsi, evaluated, payload) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                to_write,
            )
            inserted += len(to_write)
            snapshots_changed = True
            if rows:
                set_meta(conn, digest_key, _snapshot_rows_digest(rows))
    if snapshots_changed:
        _bump_meta_int(conn, "snapshots_generation")
    if outcomes_changed:
        _bump_meta_int(conn, "outcomes_generation")
    conn.commit()
    return {"snapshots_written": inserted, "outcomes_cleared": cleared_outcomes}


def load_snapshots(conn: sqlite3.Connection, config_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    ids = list(config_ids) if config_ids is not None else None

    def _load() -> list[dict[str, Any]]:
        if ids is None:
            rows = conn.execute(
                "SELECT cycle_id, config_id, as_of, config_sha256, evaluated, payload FROM snapshots "
                "ORDER BY as_of ASC, cycle_id ASC, config_id ASC"
            ).fetchall()
        else:
            if not ids:
                return []
            marks = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT cycle_id, config_id, as_of, config_sha256, evaluated, payload FROM snapshots "
                f"WHERE config_id IN ({marks}) ORDER BY as_of ASC, cycle_id ASC, config_id ASC",
                ids,
            ).fetchall()
        out = []
        for row in rows:
            payload = json.loads(row["payload"])
            payload["_cycle_id"] = int(row["cycle_id"])
            payload["_evaluated"] = bool(row["evaluated"])
            out.append(payload)
        return out

    return _cached_load(conn, "snapshots", tuple(ids) if ids is not None else None, _load)


def load_snapshots_meta(conn: sqlite3.Connection, config_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Lightweight snapshot rows without parsing the full payload."""
    if config_ids is None:
        rows = conn.execute(
            "SELECT cycle_id, config_id, as_of, config_sha256, raw_gsi, smoothed_gsi, evaluated "
            "FROM snapshots ORDER BY as_of ASC, cycle_id ASC, config_id ASC"
        ).fetchall()
    else:
        ids = list(config_ids)
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT cycle_id, config_id, as_of, config_sha256, raw_gsi, smoothed_gsi, evaluated "
            f"FROM snapshots WHERE config_id IN ({marks}) ORDER BY as_of ASC, cycle_id ASC, config_id ASC",
            ids,
        ).fetchall()
    return [dict(row) for row in rows]


def upsert_outcomes(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> int:
    items = list(rows)
    if not items:
        return 0
    conn.executemany(
        """
        INSERT INTO outcomes(
            cycle_id, config_id, horizon_minutes, target_ts, resolution_status, resolved_ts,
            entry_price, exit_price, forward_return, prediction_direction, outcome_direction,
            directional_hit, resolution_reason, computed_at
        ) VALUES(
            :cycle_id, :config_id, :horizon_minutes, :target_ts, :resolution_status, :resolved_ts,
            :entry_price, :exit_price, :forward_return, :prediction_direction, :outcome_direction,
            :directional_hit, :resolution_reason, :computed_at
        )
        ON CONFLICT(cycle_id, config_id, horizon_minutes) DO UPDATE SET
            target_ts = excluded.target_ts,
            resolution_status = excluded.resolution_status,
            resolved_ts = excluded.resolved_ts,
            entry_price = excluded.entry_price,
            exit_price = excluded.exit_price,
            forward_return = excluded.forward_return,
            prediction_direction = excluded.prediction_direction,
            outcome_direction = excluded.outcome_direction,
            directional_hit = excluded.directional_hit,
            resolution_reason = excluded.resolution_reason,
            computed_at = excluded.computed_at
        """,
        items,
    )
    # Invalidate cached outcome reads inside this transaction; the caller's
    # commit publishes both the rows and the new generation atomically.
    _bump_meta_int(conn, "outcomes_generation")
    return len(items)


def load_outcomes(conn: sqlite3.Connection, config_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    ids = list(config_ids) if config_ids is not None else None

    def _load() -> list[dict[str, Any]]:
        if ids is None:
            rows = conn.execute("SELECT * FROM outcomes ORDER BY config_id, cycle_id, horizon_minutes").fetchall()
        else:
            if not ids:
                return []
            marks = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT * FROM outcomes WHERE config_id IN ({marks}) ORDER BY config_id, cycle_id, horizon_minutes",
                ids,
            ).fetchall()
        return [dict(row) for row in rows]

    return _cached_load(conn, "outcomes", tuple(ids) if ids is not None else None, _load)


def outcomes_by_key(conn: sqlite3.Connection, config_ids: Iterable[str] | None = None) -> dict[tuple[str, int, int], dict[str, Any]]:
    rows = load_outcomes(conn, config_ids)
    return {(r["config_id"], int(r["cycle_id"]), int(r["horizon_minutes"])): r for r in rows}


def load_normalized_cycles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Cached output of engine.normalize_cycles(db.load_cycles(conn))."""

    def _load() -> list[dict[str, Any]]:
        from .engine import normalize_cycles

        return normalize_cycles(load_cycles(conn))

    return _cached_load(conn, "normalized", None, _load)


def warm_read_cache(conn: sqlite3.Connection, config_ids: Iterable[str] | None = None) -> None:
    """Preload the process-local read cache (server startup) so the first
    dashboard request does not pay the full SQLite + JSON decode cost."""
    load_cycles(conn)
    load_snapshots(conn, config_ids)
    load_outcomes(conn, config_ids)
    load_normalized_cycles(conn)


def cache_get(conn: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT value, fetched_at FROM context_cache WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row["value"])
    except json.JSONDecodeError:
        return None
    return {"value": value, "fetched_at": row["fetched_at"]}


def cache_set(conn: sqlite3.Connection, key: str, value: Any, fetched_at: str) -> None:
    conn.execute(
        "INSERT INTO context_cache(key, value, fetched_at) VALUES(?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, fetched_at = excluded.fetched_at",
        (key, json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False), fetched_at),
    )


def database_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    cycles = conn.execute("SELECT COUNT(*) AS n, MIN(completed_at) AS first, MAX(completed_at) AS last FROM raw_cycles").fetchone()
    snaps = conn.execute("SELECT COUNT(*) AS n, SUM(evaluated) AS evaluated FROM snapshots").fetchone()
    return {
        "mode": get_meta(conn, "mode"),
        "cycles": int(cycles["n"] or 0),
        "first_cycle_utc": cycles["first"],
        "last_cycle_utc": cycles["last"],
        "snapshots": int(snaps["n"] or 0),
        "evaluated_snapshots": int(snaps["evaluated"] or 0),
    }
