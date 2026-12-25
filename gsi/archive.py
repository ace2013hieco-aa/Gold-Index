"""Permanent daily research archive for the GSI Step 0A prototype.

SQLite remains the authoritative operational store. This module exports
committed records for each UTC calendar day into a self-contained folder:

    data/daily/YYYY-MM-DD/                 (LIVE mode)
    data/simulated/daily/YYYY-MM-DD/       (SIMULATED mode, isolated)

Daily archives are independent of ``exports/`` and of backup retention. Every
archive contains deterministic JSONL files, the model configurations used for
that day, a manifest with lifecycle status, and SHA-256 checksums. Export is
idempotent: records have stable IDs and are rebuilt from SQLite, so retries and
interrupted writes never duplicate records.

Lifecycle: OPEN -> PROVISIONAL -> FINALIZED, or INTEGRITY_ERROR when
verification fails. A FINALIZED day is never overwritten in place; a changed
canonical state is recorded as an explicit revision folder plus an audit log
entry. Regeneration from SQLite is explicit and also audited.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from datetime import date as date_cls, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import __version__, db
from .config import public_config
from .providers import ENDPOINT_LABELS, ENDPOINTS
from .timeutil import (
    FUTURE_SKEW_TOLERANCE_SECONDS,
    SESSION_ORDER,
    format_utc,
    is_future_beyond_tolerance,
    now_utc,
    parse_utc,
)

UTC = timezone.utc

ARCHIVE_MANIFEST_SCHEMA = "gsi.daily-archive-manifest/0.1"
ARCHIVE_DAY_SCHEMA = "gsi.archive-day/0.1"
ARCHIVE_COMPARE_SCHEMA = "gsi.archive-compare/0.1"

RAW_FILE = "raw_market_data.jsonl"
FACTOR_FILE = "factor_observations.jsonl"
SNAPSHOT_FILE = "gsi_snapshots.jsonl"
OUTCOME_FILE = "forward_outcomes.jsonl"
HEALTH_FILE = "source_health.jsonl"
CONFIG_FILE = "configuration.json"
MANIFEST_FILE = "manifest.json"
CHECKSUM_FILE = "checksums.sha256"

JSONL_FILES = (RAW_FILE, FACTOR_FILE, SNAPSHOT_FILE, OUTCOME_FILE, HEALTH_FILE)
CONTENT_FILES = JSONL_FILES + (CONFIG_FILE,)
REQUIRED_FILES = CONTENT_FILES + (MANIFEST_FILE, CHECKSUM_FILE)

LIFECYCLE_OPEN = "OPEN"
LIFECYCLE_PROVISIONAL = "PROVISIONAL"
LIFECYCLE_FINALIZED = "FINALIZED"
LIFECYCLE_INTEGRITY_ERROR = "INTEGRITY_ERROR"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CHECKSUM_RE = re.compile(r"^([0-9a-f]{64})  (\S+)$")

ENDPOINT_SYMBOLS: dict[str, tuple[str, str]] = {
    "gold_usd": ("XAU/USD", "USD per troy ounce"),
    "silver_usd": ("XAG/USD", "USD per troy ounce"),
    "eur_per_usd": ("EURUSD", "USD per EUR (per-USD quote)"),
    "gbp_per_usd": ("GBPUSD", "USD per GBP (per-USD quote)"),
    "jpy_per_usd": ("USDJPY", "JPY per USD"),
    "cad_per_usd": ("USDCAD", "CAD per USD"),
    "chf_per_usd": ("USDCHF", "CHF per USD"),
    "sek_per_usd": ("USDSEK", "SEK per USD"),
}


class ArchiveIntegrityError(RuntimeError):
    """Raised when an archive fails verification and must not be used."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


def validate_date(value: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(f"invalid archive date (expected YYYY-MM-DD): {value!r}")
    try:
        date_cls.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid archive date: {value!r}") from exc
    return value


def archive_paths(root: Path, mode: str) -> dict[str, Path]:
    if mode not in (db.MODE_LIVE, db.MODE_SIMULATED):
        raise ValueError(f"unknown mode: {mode!r}")
    root = Path(root)
    if mode == db.MODE_LIVE:
        base = root / "data" / "daily"
    else:
        base = root / "data" / "simulated" / "daily"
    return {
        "root": root,
        "base": base,
        "audit_dir": base / "_audit",
        "audit_log": base / "_audit" / "audit.jsonl",
        "revisions": base / "_revisions",
        "preserved": base / "_preserved",
        "locks": base / "_locks",
    }


class _ArchiveDayLock:
    """Cross-process exclusive lock for one mode/date archive writer."""

    def __init__(self, lock_path: Path):
        self.lock_path = Path(lock_path)
        self._fh: Any = None

    def __enter__(self) -> "_ArchiveDayLock":
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.lock_path, "a+b")
        if self._fh.tell() == 0:
            self._fh.write(b"0")
            self._fh.flush()
        self._fh.seek(0)
        deadline = time.monotonic() + 120.0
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
                    raise TimeoutError(f"timed out waiting for archive lock {self.lock_path}")
                time.sleep(0.05)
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


def _day_lock(paths: dict[str, Path], archive_date: str) -> _ArchiveDayLock:
    return _ArchiveDayLock(paths["locks"] / f"{validate_date(archive_date)}.lock")


def archive_day_dir(root: Path, mode: str, archive_date: str) -> Path:
    return archive_paths(root, mode)["base"] / validate_date(archive_date)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(obj: Any, indent: int | None = None) -> bytes:
    if indent is None:
        text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    else:
        text = json.dumps(obj, sort_keys=True, indent=indent, ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _jsonl_bytes(records: list[dict[str, Any]]) -> bytes:
    return b"".join(_json_bytes(r) for r in records)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _append_audit(base_paths: dict[str, Path], entry: dict[str, Any]) -> None:
    log_path = base_paths["audit_log"]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n")


def _date_of(ts: str) -> str:
    return parse_utc(ts).date().isoformat()


def _clean_num(value: Any, digits: int = 10) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        x = float(value)
        if not math.isfinite(x):
            return None
        return round(x, digits)
    return value


def _parse_endpoint_value(endpoint: str, body: Any) -> float | None:
    if not isinstance(body, dict):
        return None
    field = "price" if endpoint in ("gold_usd", "silver_usd") else "exchangeRate"
    try:
        value = float(body.get(field))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _suppression_codes(snap: dict[str, Any]) -> list[str]:
    codes: set[str] = set()
    for item in snap.get("suppression_reasons") or []:
        if isinstance(item, dict) and item.get("code"):
            codes.add(str(item["code"]))
    return sorted(codes)


def _max_finalize_window(configs: list[dict[str, Any]]) -> tuple[int, float]:
    max_h = 60
    max_tol = 90.0
    for cfg in configs:
        ev = cfg.get("evidence") or {}
        for h in ev.get("horizons_minutes") or []:
            max_h = max(max_h, int(h))
        try:
            max_tol = max(max_tol, float(ev.get("resolution_tolerance_seconds", 0.0)))
        except (TypeError, ValueError):
            pass
    return max_h, max_tol


def _day_end(archive_date: str) -> datetime:
    d = date_cls.fromisoformat(validate_date(archive_date))
    return datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(days=1)


def finalize_ready_at(archive_date: str, configs: list[dict[str, Any]]) -> datetime:
    max_h, max_tol = _max_finalize_window(configs)
    return _day_end(archive_date) + timedelta(minutes=max_h, seconds=max_tol + 1.0)


def _load_jsonl_file(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if text:
                rows.append(json.loads(text))
    return rows


def verify_archive(
    day_dir: Path,
    expected_date: str | None = None,
    expected_mode: str | None = None,
) -> dict[str, Any]:
    """Verify one archive folder against its checksums, manifest and counts.

    When ``expected_mode`` is ``live`` or ``simulated``, the manifest mode flags
    and record-level ``data_mode`` / ``simulated`` fields must match. Read-only.
    Never repairs or rewrites anything.
    """
    day_dir = Path(day_dir)
    errors: list[str] = []
    manifest: dict[str, Any] | None = None
    expected_data_mode: str | None = None
    expected_simulated: bool | None = None
    if expected_mode is not None:
        if expected_mode not in (db.MODE_LIVE, db.MODE_SIMULATED):
            raise ValueError(f"unknown mode: {expected_mode!r}")
        expected_data_mode = db.data_mode_for(expected_mode)
        expected_simulated = expected_mode == db.MODE_SIMULATED
    result: dict[str, Any] = {
        "ok": False,
        "errors": errors,
        "lifecycle_status": LIFECYCLE_INTEGRITY_ERROR,
        "archive_date": expected_date or day_dir.name,
        "expected_mode": expected_data_mode,
        "manifest": None,
        "checked_files": [],
    }
    if not day_dir.is_dir():
        errors.append(f"archive directory missing: {day_dir}")
        return result
    checksum_path = day_dir / CHECKSUM_FILE
    if not checksum_path.is_file():
        errors.append(f"missing {CHECKSUM_FILE}")
    listed: dict[str, str] = {}
    if checksum_path.is_file():
        try:
            for lineno, line in enumerate(checksum_path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                m = _CHECKSUM_RE.match(line)
                if not m:
                    errors.append(f"{CHECKSUM_FILE} line {lineno} is malformed")
                    continue
                digest, name = m.group(1), m.group(2)
                if name in listed:
                    errors.append(f"{CHECKSUM_FILE} lists {name} more than once")
                if "/" in name or "\\" in name or name in (".", ".."):
                    errors.append(f"{CHECKSUM_FILE} has unsafe path {name!r}")
                    continue
                listed[name] = digest
        except OSError as exc:
            errors.append(f"cannot read {CHECKSUM_FILE}: {exc}")
    expected = set(REQUIRED_FILES) - {CHECKSUM_FILE}
    for missing in sorted(expected - set(listed)):
        errors.append(f"{CHECKSUM_FILE} does not list {missing}")
    for extra in sorted(set(listed) - expected):
        errors.append(f"{CHECKSUM_FILE} lists unexpected file {extra}")
    for name, digest in sorted(listed.items()):
        path = day_dir / name
        if not path.is_file():
            errors.append(f"missing archive file {name}")
            continue
        try:
            actual = _sha256_bytes(path.read_bytes())
        except OSError as exc:
            errors.append(f"cannot read {name}: {exc}")
            continue
        result["checked_files"].append(name)
        if actual != digest:
            errors.append(f"checksum mismatch for {name}")
    manifest_path = day_dir / MANIFEST_FILE
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                errors.append(f"{MANIFEST_FILE} is not a JSON object")
                manifest = None
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"cannot parse {MANIFEST_FILE}: {exc}")
    if not manifest_path.is_file():
        errors.append(f"missing {MANIFEST_FILE}")
    if manifest is not None:
        result["manifest"] = manifest
        archive_date = manifest.get("archive_date")
        if expected_date is not None and archive_date != expected_date:
            errors.append(f"manifest archive_date {archive_date!r} does not match {expected_date!r}")
        for key in (
            "archive_date", "created_utc", "updated_utc", "lifecycle_status",
            "record_counts", "database_schema_version", "model_config_hashes",
            "application_version", "files",
        ):
            if key not in manifest:
                errors.append(f"manifest missing field {key}")
        if manifest.get("lifecycle_status") not in (
            LIFECYCLE_OPEN, LIFECYCLE_PROVISIONAL, LIFECYCLE_FINALIZED, LIFECYCLE_INTEGRITY_ERROR, "REVISION",
        ):
            errors.append(f"manifest lifecycle_status invalid: {manifest.get('lifecycle_status')!r}")
        if manifest.get("lifecycle_status") == LIFECYCLE_FINALIZED and not manifest.get("finalized_utc"):
            errors.append("FINALIZED manifest lacks finalized_utc")
        if expected_data_mode is not None:
            if manifest.get("mode") != expected_data_mode:
                errors.append(
                    f"manifest mode {manifest.get('mode')!r} does not match expected {expected_data_mode!r}"
                )
            if bool(manifest.get("simulated")) != bool(expected_simulated):
                errors.append(
                    f"manifest simulated={manifest.get('simulated')!r} does not match expected "
                    f"{expected_simulated!r}"
                )
        files = manifest.get("files")
        if isinstance(files, list):
            by_name = {f.get("file"): f for f in files if isinstance(f, dict)}
            for name in CONTENT_FILES:
                path = day_dir / name
                if name not in by_name:
                    errors.append(f"manifest does not list {name}")
                    continue
                if not path.is_file():
                    continue
                try:
                    raw = path.read_bytes()
                except OSError as exc:
                    errors.append(f"cannot read {name}: {exc}")
                    continue
                if by_name[name].get("bytes") != len(raw):
                    errors.append(f"manifest byte size mismatch for {name}")
                if by_name[name].get("sha256") != _sha256_bytes(raw):
                    errors.append(f"manifest SHA-256 mismatch for {name}")
            for name in sorted(set(by_name) - set(CONTENT_FILES)):
                errors.append(f"manifest lists unexpected content file {name}")
            if len(by_name) != len(files):
                errors.append("manifest files contain duplicate entries")
        else:
            errors.append("manifest files must be a list")
        counts = manifest.get("record_counts")
        if isinstance(counts, dict):
            for name in JSONL_FILES:
                path = day_dir / name
                if not path.is_file():
                    continue
                try:
                    n = len(_load_jsonl_file(path))
                except (OSError, json.JSONDecodeError) as exc:
                    errors.append(f"cannot parse {name}: {exc}")
                    continue
                if counts.get(name) != n:
                    errors.append(f"manifest record count mismatch for {name}: {counts.get(name)!r} vs {n}")
            total = sum(int(counts.get(n, 0) or 0) for n in JSONL_FILES)
            if manifest.get("record_count_total") != total:
                errors.append("manifest record_count_total does not match record_counts")
        else:
            errors.append("manifest record_counts must be an object")
        if (day_dir / CONFIG_FILE).is_file():
            try:
                cfg_doc = json.loads((day_dir / CONFIG_FILE).read_text(encoding="utf-8"))
                if not isinstance(cfg_doc, dict) or not isinstance(cfg_doc.get("models"), list):
                    errors.append(f"{CONFIG_FILE} lacks a models list")
                elif expected_data_mode is not None:
                    if cfg_doc.get("mode") != expected_data_mode:
                        errors.append(
                            f"{CONFIG_FILE} mode {cfg_doc.get('mode')!r} does not match "
                            f"expected {expected_data_mode!r}"
                        )
                    if bool(cfg_doc.get("simulated")) != bool(expected_simulated):
                        errors.append(
                            f"{CONFIG_FILE} simulated={cfg_doc.get('simulated')!r} does not match "
                            f"expected {expected_simulated!r}"
                        )
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"cannot parse {CONFIG_FILE}: {exc}")
        if expected_data_mode is not None and not errors:
            for name in JSONL_FILES:
                path = day_dir / name
                if not path.is_file():
                    continue
                try:
                    rows = _load_jsonl_file(path)
                except (OSError, json.JSONDecodeError) as exc:
                    errors.append(f"cannot parse {name} for mode check: {exc}")
                    continue
                for idx, row in enumerate(rows):
                    if not isinstance(row, dict):
                        errors.append(f"{name} record {idx} is not an object")
                        continue
                    if row.get("data_mode") != expected_data_mode:
                        errors.append(
                            f"{name} record {idx} data_mode {row.get('data_mode')!r} "
                            f"does not match expected {expected_data_mode!r}"
                        )
                        break
                    if bool(row.get("simulated")) != bool(expected_simulated):
                        errors.append(
                            f"{name} record {idx} simulated={row.get('simulated')!r} "
                            f"does not match expected {expected_simulated!r}"
                        )
                        break
    if not errors and manifest is not None:
        result["ok"] = True
        result["lifecycle_status"] = str(manifest.get("lifecycle_status") or LIFECYCLE_PROVISIONAL)
        return result
    result["lifecycle_status"] = LIFECYCLE_INTEGRITY_ERROR
    return result


# ---------------------------------------------------------------------------
# Canonical record builders (SQLite -> deterministic archive content)
# ---------------------------------------------------------------------------

def _raw_records(
    cycles: list[dict[str, Any]],
    archive_date: str,
    mode: str,
    max_source_age: float,
) -> list[dict[str, Any]]:
    data_mode = db.data_mode_for(mode)
    sim = mode == db.MODE_SIMULATED
    out: list[dict[str, Any]] = []
    for cyc in sorted(cycles, key=lambda c: (c["completed_at"], int(c["id"]))):
        cid = int(cyc["id"])
        payload = cyc.get("payload") or {}
        observed = cyc["completed_at"]
        observed_dt = parse_utc(observed)
        endpoints = payload.get("endpoints") if isinstance(payload.get("endpoints"), dict) else {}
        for key in sorted(endpoints):
            entry = endpoints.get(key)
            if not isinstance(entry, dict):
                entry = {}
            body = entry.get("payload")
            value = _parse_endpoint_value(key, body) if entry.get("ok") else None
            source_ts_raw = body.get("updatedAt") if isinstance(body, dict) else None
            source_ts = None
            age_seconds = None
            if source_ts_raw:
                try:
                    source_dt = parse_utc(source_ts_raw)
                    source_ts = format_utc(source_dt)
                    age_seconds = round((observed_dt - source_dt).total_seconds(), 3)
                except Exception:  # noqa: BLE001 - invalid source timestamp is disclosed
                    source_ts = None
            quality = "OK"
            if not entry.get("ok"):
                quality = "FAILED"
            elif value is None:
                quality = "INVALID"
            elif source_ts is None:
                quality = "INVALID_TIMESTAMP"
            elif age_seconds is not None and age_seconds < -FUTURE_SKEW_TOLERANCE_SECONDS:
                quality = "FUTURE_DATED"
            elif age_seconds is not None and age_seconds > max_source_age:
                quality = "STALE"
            symbol, unit = ENDPOINT_SYMBOLS.get(key, (key, ""))
            out.append(
                {
                    "record_id": f"raw:{cid}:{key}",
                    "archive_date": archive_date,
                    "data_mode": data_mode,
                    "simulated": sim,
                    "kind": "RAW_MARKET_OBSERVATION",
                    "cycle_id": cid,
                    "endpoint": key,
                    "endpoint_url": ENDPOINTS.get(key),
                    "instrument": ENDPOINT_LABELS.get(key, key),
                    "symbol": symbol,
                    "value": _clean_num(value, 10),
                    "unit": unit,
                    "source": cyc.get("source"),
                    "source_name": "Gold-API.com",
                    "source_ts": source_ts,
                    "received_at": cyc.get("received_at"),
                    "observed_at": observed,
                    "ingested_at": cyc.get("ingested_at"),
                    "quality_status": quality,
                    "source_age_seconds": age_seconds,
                    "http_status": entry.get("http_status"),
                    "latency_ms": entry.get("latency_ms"),
                    "error": entry.get("error"),
                    "payload": body if isinstance(body, dict) else None,
                }
            )
    return out


def _health_records(raw_records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for raw in sorted(raw_records, key=lambda r: (r["observed_at"], r["cycle_id"], r["endpoint"])):
        ep = raw["endpoint"]
        quality = raw["quality_status"]
        good = quality == "OK"
        s = summary.setdefault(
            ep,
            {
                "endpoint": ep,
                "instrument": raw["instrument"],
                "observations": 0,
                "ok": 0,
                "failed": 0,
                "stale": 0,
                "invalid": 0,
                "last_success_utc": None,
            },
        )
        s["observations"] += 1
        if good:
            s["ok"] += 1
            s["last_success_utc"] = raw["observed_at"]
        elif quality == "FAILED":
            s["failed"] += 1
        elif quality == "STALE":
            s["stale"] += 1
        else:
            s["invalid"] += 1
        rows.append(
            {
                "record_id": f"health:{raw['cycle_id']}:{ep}",
                "archive_date": raw["archive_date"],
                "data_mode": raw["data_mode"],
                "simulated": raw["simulated"],
                "kind": "SOURCE_HEALTH",
                "cycle_id": raw["cycle_id"],
                "observed_at": raw["observed_at"],
                "endpoint": ep,
                "endpoint_url": raw["endpoint_url"],
                "source_name": raw["source_name"],
                "available": raw["quality_status"] != "FAILED",
                "ok": good,
                "quality_status": raw["quality_status"],
                "http_status": raw["http_status"],
                "latency_ms": raw["latency_ms"],
                "error": raw["error"],
                "source_ts": raw["source_ts"],
                "source_age_seconds": raw["source_age_seconds"],
                "collection_failure": raw["quality_status"] == "FAILED",
                "last_success_utc": s["last_success_utc"],
            }
        )
    return rows, summary


def build_day_content(
    conn,
    root: Path,
    configs: list[dict[str, Any]],
    mode: str,
    archive_date: str,
    now: datetime | None = None,
    existing_configuration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build deterministic content records for one UTC day from SQLite."""
    validate_date(archive_date)
    db_mode = db.get_meta(conn, "mode") or db.data_mode_for(mode)
    if db_mode != db.data_mode_for(mode):
        raise db.ModeMismatchError(
            f"archive mode {mode} does not match database mode {db_mode}"
        )
    now_dt = parse_utc(now) if now is not None else now_utc()
    data_mode = db.data_mode_for(mode)
    sim = mode == db.MODE_SIMULATED
    cfg_by_id = {c["config_id"]: c for c in configs}
    max_source_age = 90.0
    for c in configs:
        try:
            max_source_age = max(max_source_age, float(c["quality"]["max_source_age_seconds"]))
        except Exception:  # noqa: BLE001
            pass

    all_cycles = db.load_cycles(conn)
    day_cycles = [c for c in all_cycles if _date_of(c["completed_at"]) == archive_date]
    gold_by_cycle: dict[int, float] = {}
    for c in day_cycles:
        ep = ((c.get("payload") or {}).get("endpoints") or {}).get("gold_usd") or {}
        if ep.get("ok"):
            val = _parse_endpoint_value("gold_usd", ep.get("payload"))
            if val is not None:
                gold_by_cycle[int(c["id"])] = val

    raw_records = _raw_records(day_cycles, archive_date, mode, max_source_age)
    health_records, health_summary = _health_records(raw_records)

    all_snapshots = db.load_snapshots(conn)
    day_snapshots = [s for s in all_snapshots if _date_of(s["as_of"]) == archive_date]
    day_snapshots.sort(key=lambda s: (s["as_of"], int(s.get("_cycle_id") or 0), s["config_id"]))

    all_outcomes = db.load_outcomes(conn)
    outcomes_by_key = {
        (r["config_id"], int(r["cycle_id"]), int(r["horizon_minutes"])): r for r in all_outcomes
    }

    horizon_set: set[int] = {15, 30, 60}
    for c in configs:
        for h in (c.get("evidence") or {}).get("horizons_minutes") or []:
            horizon_set.add(int(h))
    for r in all_outcomes:
        horizon_set.add(int(r["horizon_minutes"]))
    horizons = sorted(horizon_set)

    baseline_by_cycle: dict[int, dict[str, Any]] = {}
    for s in day_snapshots:
        if s.get("model_id") == "gsi-momentum-baseline":
            baseline_by_cycle[int(s["_cycle_id"])] = s

    snapshot_records: list[dict[str, Any]] = []
    factor_records: list[dict[str, Any]] = []
    outcome_records: list[dict[str, Any]] = []

    for s in day_snapshots:
        cid = int(s["_cycle_id"])
        config_id = s["config_id"]
        cfg = cfg_by_id.get(config_id)
        base_row = baseline_by_cycle.get(cid)
        base_raw = base_row.get("raw_gsi") if base_row else None
        base_smoothed = base_row.get("smoothed_gsi") if base_row else None
        raw_val = s.get("raw_gsi")
        smoothed_val = s.get("smoothed_gsi")
        evaluated = bool(s.get("evaluated"))
        suppressed = bool(s.get("suppressed", not evaluated))
        common = {
            "archive_date": archive_date,
            "data_mode": data_mode,
            "simulated": sim,
            "cycle_id": cid,
            "as_of": s["as_of"],
            "config_id": config_id,
            "model_id": s.get("model_id"),
            "model_version": s.get("model_version"),
            "config_sha256": s.get("config_sha256"),
        }
        spread = None
        if s.get("model_id") != "gsi-momentum-baseline" and smoothed_val is not None and base_smoothed is not None:
            spread = round(float(smoothed_val) - float(base_smoothed), 10)
        snapshot_records.append(
            {
                "record_id": f"snapshot:{config_id}:{cid}",
                "kind": "GSI_SNAPSHOT",
                **common,
                "display_name": s.get("display_name"),
                "model_role": (cfg or {}).get("role"),
                "evaluated": evaluated,
                "suppressed": suppressed,
                "raw_gsi": raw_val,
                "smoothed_gsi": smoothed_val,
                "raw_direction": s.get("raw_direction"),
                "smoothed_direction": s.get("smoothed_direction"),
                "momentum_baseline_raw_gsi": base_raw,
                "momentum_baseline_smoothed_gsi": base_smoothed,
                "composite_minus_baseline_smoothed": spread,
                "suppression_reason_codes": _suppression_codes(s),
                "suppression_reasons": s.get("suppression_reasons") or [],
                "session": (s.get("session") or {}).get("name"),
                "session_label": (s.get("session") or {}).get("label"),
                "low_liquidity": (s.get("session") or {}).get("low_liquidity"),
                "quality_gate_ok": (s.get("quality") or {}).get("quality_gate_ok"),
                "normalization_policy": s.get("normalization_policy"),
                "calculation_provenance": "ORIGINAL_STORED",
            }
        )
        for factor in s.get("factors") or []:
            fid = factor.get("id")
            factor_records.append(
                {
                    "record_id": f"factor:{config_id}:{cid}:{fid}",
                    "kind": "FACTOR_OBSERVATION",
                    **common,
                    "factor_id": fid,
                    "label": factor.get("label"),
                    "asset": factor.get("asset"),
                    "status": factor.get("status"),
                    "weight": factor.get("weight"),
                    "direction": factor.get("direction"),
                    "F": factor.get("F"),
                    "factor_reading": factor.get("factor_reading"),
                    "weighted_contribution_points": factor.get("weighted_contribution_points"),
                    "missing_reasons": factor.get("missing_reasons") or [],
                    "subfeatures": factor.get("subfeatures") or [],
                }
            )
        if not evaluated:
            continue
        for horizon in horizons:
            oc = outcomes_by_key.get((config_id, cid, horizon))
            if oc is not None:
                entry_price = oc.get("entry_price")
                if entry_price is None:
                    entry_price = gold_by_cycle.get(cid)
                target_ts = oc.get("target_ts")
                outcome_rec: dict[str, Any] = {
                    "record_id": f"outcome:{config_id}:{cid}:{horizon}",
                    "kind": "FORWARD_OUTCOME",
                    **common,
                    "entry_ts": s["as_of"],
                    "entry_price": entry_price,
                    "horizon_minutes": horizon,
                    "target_ts": target_ts,
                    "resolution_status": oc.get("resolution_status"),
                    "resolved_ts": oc.get("resolved_ts"),
                    "exit_price": oc.get("exit_price"),
                    "forward_return": oc.get("forward_return"),
                    "prediction_direction": oc.get("prediction_direction"),
                    "outcome_direction": oc.get("outcome_direction"),
                    "directional_hit": oc.get("directional_hit"),
                    "resolution_reason": oc.get("resolution_reason"),
                    "computed_at": oc.get("computed_at"),
                    "outcome_recorded": True,
                    "crosses_midnight": bool(target_ts and _date_of(target_ts) != archive_date),
                }
            else:
                target_dt = parse_utc(s["as_of"]) + timedelta(minutes=horizon)
                target_ts = format_utc(target_dt)
                smoothed = s.get("smoothed_gsi")
                prediction = None
                if smoothed is not None:
                    prediction = "BULLISH" if float(smoothed) > 50.0 else ("BEARISH" if float(smoothed) < 50.0 else "NEUTRAL")
                outcome_rec = {
                    "record_id": f"outcome:{config_id}:{cid}:{horizon}",
                    "kind": "FORWARD_OUTCOME",
                    **common,
                    "entry_ts": s["as_of"],
                    "entry_price": gold_by_cycle.get(cid),
                    "horizon_minutes": horizon,
                    "target_ts": target_ts,
                    "resolution_status": "PENDING",
                    "resolved_ts": None,
                    "exit_price": None,
                    "forward_return": None,
                    "prediction_direction": prediction,
                    "outcome_direction": None,
                    "directional_hit": None,
                    "resolution_reason": "outcome_not_yet_recorded",
                    "computed_at": None,
                    "outcome_recorded": False,
                    "crosses_midnight": target_dt.date().isoformat() != archive_date,
                }
            outcome_records.append(outcome_rec)

    # configuration.json: preserve old configuration versions from the existing
    # archive if their files are no longer in configs/, and mark which models
    # were used in this day's snapshots.
    used_ids = {s["config_id"] for s in day_snapshots}
    used_hashes: dict[str, set[str]] = {}
    for s in day_snapshots:
        used_hashes.setdefault(s["config_id"], set()).add(str(s.get("config_sha256") or ""))
    model_hashes = {k: sorted(h for h in v if h) for k, v in sorted(used_hashes.items())}
    config_entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for cfg in configs:
        pub = public_config(cfg)
        entry = {
            "config_id": cfg["config_id"],
            "model_id": cfg["model_id"],
            "model_version": cfg["model_version"],
            "display_name": cfg["display_name"],
            "config_sha256": cfg["_sha256"],
            "source_file": cfg["_source_file"],
            "config_available": True,
            "used_in_archive_day": cfg["config_id"] in used_ids,
            "config": pub,
        }
        config_entries.append(entry)
        seen_ids.add(cfg["config_id"])
    preserved: dict[str, Any] = {}
    if existing_configuration:
        for entry in existing_configuration.get("models") or []:
            if isinstance(entry, dict) and entry.get("config_id"):
                preserved[entry["config_id"]] = entry
    for cid in sorted(used_ids - seen_ids):
        if cid in preserved:
            entry = dict(preserved[cid])
            entry["used_in_archive_day"] = True
            entry["preserved_from_existing_archive"] = True
            config_entries.append(entry)
        else:
            config_entries.append(
                {
                    "config_id": cid,
                    "model_id": cid.split("@")[0],
                    "model_version": cid.split("@")[1] if "@" in cid else None,
                    "display_name": cid,
                    "config_sha256": (model_hashes.get(cid) or [None])[0],
                    "config_available": False,
                    "used_in_archive_day": True,
                    "config": None,
                }
            )
    configuration = {
        "schema_version": "gsi.archive-configuration/0.1",
        "archive_date": archive_date,
        "mode": data_mode,
        "simulated": sim,
        "application_version": __version__,
        "database_schema_version": db.SCHEMA_VERSION,
        "models": config_entries,
        "model_config_hashes": model_hashes,
    }
    if sim:
        configuration["warning"] = "SIMULATED DATA — synthetic demonstration only; not real market observations."

    pending_outcomes = sum(1 for o in outcome_records if o["resolution_status"] == "PENDING")
    lifecycle = _compute_lifecycle(archive_date, configs, now_dt, pending_outcomes)

    content_bytes: dict[str, bytes] = {
        RAW_FILE: _jsonl_bytes(raw_records),
        FACTOR_FILE: _jsonl_bytes(factor_records),
        SNAPSHOT_FILE: _jsonl_bytes(snapshot_records),
        OUTCOME_FILE: _jsonl_bytes(outcome_records),
        HEALTH_FILE: _jsonl_bytes(health_records),
        CONFIG_FILE: _json_bytes(configuration, indent=2),
    }
    records_by_file = {
        RAW_FILE: raw_records,
        FACTOR_FILE: factor_records,
        SNAPSHOT_FILE: snapshot_records,
        OUTCOME_FILE: outcome_records,
        HEALTH_FILE: health_records,
    }
    record_ids = []
    for name in JSONL_FILES:
        record_ids.extend(str(r.get("record_id")) for r in records_by_file[name])
    return {
        "archive_date": archive_date,
        "mode": data_mode,
        "simulated": sim,
        "content": content_bytes,
        "records": records_by_file,
        "configuration": configuration,
        "record_counts": {name: len(records_by_file[name]) for name in JSONL_FILES},
        "model_config_hashes": model_hashes,
        "source_health_summary": health_summary,
        "lifecycle_status": lifecycle,
        "pending_outcomes": pending_outcomes,
        "last_cycle_id": max((int(c["id"]) for c in day_cycles), default=None),
        "record_ids_sha256": _sha256_bytes("\n".join(sorted(record_ids)).encode("utf-8")),
        "content_sha256": _sha256_bytes(b"".join(content_bytes[n] for n in CONTENT_FILES)),
    }


def _compute_lifecycle(
    archive_date: str,
    configs: list[dict[str, Any]],
    now_dt: datetime,
    pending_outcomes: int,
) -> str:
    if now_dt < _day_end(archive_date):
        return LIFECYCLE_OPEN
    ready = finalize_ready_at(archive_date, configs)
    if now_dt < ready or pending_outcomes > 0:
        return LIFECYCLE_PROVISIONAL
    return LIFECYCLE_FINALIZED


def _manifest_for(
    built: dict[str, Any],
    created_utc: str,
    updated_utc: str,
    finalized_utc: str | None,
    lifecycle: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    content = built["content"]
    files = [
        {"file": name, "bytes": len(content[name]), "sha256": _sha256_bytes(content[name])}
        for name in CONTENT_FILES
    ]
    manifest: dict[str, Any] = {
        "schema_version": ARCHIVE_MANIFEST_SCHEMA,
        "archive_date": built["archive_date"],
        "mode": built["mode"],
        "simulated": built["simulated"],
        "created_utc": created_utc,
        "updated_utc": updated_utc,
        "finalized_utc": finalized_utc,
        "lifecycle_status": lifecycle,
        "application_version": __version__,
        "database_schema_version": db.SCHEMA_VERSION,
        "model_config_hashes": built["model_config_hashes"],
        "record_counts": built["record_counts"],
        "record_count_total": sum(built["record_counts"].values()),
        "files": files,
        "source_health_summary": built["source_health_summary"],
        "checkpoint": {
            "last_cycle_id": built["last_cycle_id"],
            "record_ids_sha256": built["record_ids_sha256"],
            "content_sha256": built["content_sha256"],
            "pending_outcomes": built["pending_outcomes"],
        },
    }
    if built["simulated"]:
        manifest["warning"] = "SIMULATED DATA — synthetic demonstration only; not real market observations."
    if extra:
        manifest.update(extra)
    return manifest


def _write_archive_folder(target_dir: Path, built: dict[str, Any], manifest: dict[str, Any]) -> None:
    """Write content, manifest and checksums into an empty or staging folder."""
    target_dir.mkdir(parents=True, exist_ok=True)
    for name in CONTENT_FILES:
        _atomic_write(target_dir / name, built["content"][name])
    m_bytes = _json_bytes(manifest, indent=2)
    _atomic_write(target_dir / MANIFEST_FILE, m_bytes)
    checksum_lines = []
    for name in CONTENT_FILES:
        checksum_lines.append(f"{_sha256_bytes(built['content'][name])}  {name}")
    checksum_lines.append(f"{_sha256_bytes(m_bytes)}  {MANIFEST_FILE}")
    _atomic_write(target_dir / CHECKSUM_FILE, ("\n".join(checksum_lines) + "\n").encode("utf-8"))


def _cleanup_orphan_publish_dirs(parent: Path, day_name: str) -> None:
    """Remove leftover staging/backup dirs from interrupted publications."""
    prefixes = (f".staging-{day_name}-", f".backup-{day_name}-")
    if not parent.is_dir():
        return
    for child in parent.iterdir():
        if child.is_dir() and child.name.startswith(prefixes):
            try:
                shutil.rmtree(child)
            except OSError:
                pass


def _publish_archive_folder(target_dir: Path, built: dict[str, Any], manifest: dict[str, Any]) -> None:
    """Stage a complete archive directory, then publish it via directory rename.

    Individual files are never published into the canonical day folder one by
    one. A crash during publication leaves either the previous complete folder
    or a non-canonical staging/backup name — never a mixed-generation day.
    """
    target_dir = Path(target_dir)
    parent = target_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    _cleanup_orphan_publish_dirs(parent, target_dir.name)
    stamp = uuid.uuid4().hex[:12]
    staging = parent / f".staging-{target_dir.name}-{stamp}"
    backup = parent / f".backup-{target_dir.name}-{stamp}"
    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)
    try:
        _write_archive_folder(staging, built, manifest)
        ver = verify_archive(
            staging,
            expected_date=str(manifest.get("archive_date") or target_dir.name),
            expected_mode=db.MODE_SIMULATED if built.get("simulated") else db.MODE_LIVE,
        )
        if not ver["ok"]:
            raise ArchiveIntegrityError(
                f"staged archive failed verification before publish: {target_dir.name}",
                {"errors": ver["errors"], "staging": str(staging)},
            )
        if target_dir.exists():
            os.rename(str(target_dir), str(backup))
        os.rename(str(staging), str(target_dir))
        if backup.exists():
            shutil.rmtree(backup)
    except Exception:
        if not target_dir.exists() and backup.exists():
            try:
                os.rename(str(backup), str(target_dir))
            except OSError:
                pass
        if staging.exists():
            try:
                shutil.rmtree(staging)
            except OSError:
                pass
        raise


def _preserve_archive_evidence(
    paths: dict[str, Path],
    archive_date: str,
    day_dir: Path,
    now_dt: datetime,
    reason: str,
) -> Path:
    """Copy an existing day folder into ``_preserved`` for forensic review."""
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    dest = paths["preserved"] / archive_date / f"{stamp}-pre-regeneration"
    n = 1
    while dest.exists():
        n += 1
        dest = paths["preserved"] / archive_date / f"{stamp}-pre-regeneration-{n}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(day_dir, dest)
    note = {
        "preserved_utc": format_utc(now_dt),
        "archive_date": archive_date,
        "reason": reason,
        "source_dir": str(day_dir),
        "preserved_dir": str(dest),
        "files": {
            p.name: {
                "bytes": p.stat().st_size,
                "sha256": _sha256_bytes(p.read_bytes()),
            }
            for p in sorted(dest.iterdir())
            if p.is_file()
        },
    }
    _atomic_write(dest / "preservation_note.json", _json_bytes(note, indent=2))
    return dest


def _manifest_content_hashes(manifest: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in manifest.get("files") or []:
        if isinstance(item, dict) and item.get("file"):
            out[str(item["file"])] = str(item.get("sha256"))
    return out


def _built_content_hashes(built: dict[str, Any]) -> dict[str, str]:
    return {name: _sha256_bytes(built["content"][name]) for name in CONTENT_FILES}


def _update_checkpoint(conn, archive_date: str, built: dict[str, Any], now_dt: datetime, status: str) -> None:
    checkpoint = {
        "archive_date": archive_date,
        "mode": built["mode"],
        "lifecycle_status": status,
        "last_cycle_id": built["last_cycle_id"],
        "record_counts": built["record_counts"],
        "record_ids_sha256": built["record_ids_sha256"],
        "content_sha256": built["content_sha256"],
        "pending_outcomes": built["pending_outcomes"],
        "last_exported_utc": format_utc(now_dt),
    }
    db.set_meta(conn, f"archive_checkpoint:{archive_date}", json.dumps(checkpoint, sort_keys=True))
    db.set_meta(conn, "archive_last_sync_utc", format_utc(now_dt))
    conn.commit()


def _read_existing_configuration(day_dir: Path) -> dict[str, Any] | None:
    path = day_dir / CONFIG_FILE
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_revision(
    root: Path,
    mode: str,
    archive_date: str,
    built: dict[str, Any],
    existing_manifest: dict[str, Any],
    existing_checksum: str,
    now_dt: datetime,
    reason: str,
) -> dict[str, Any]:
    paths = archive_paths(root, mode)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    rev_id = f"{stamp}-{built['content_sha256'][:8]}"
    rev_dir = paths["revisions"] / archive_date / rev_id
    n = 1
    while rev_dir.exists():
        n += 1
        rev_dir = paths["revisions"] / archive_date / f"{rev_id}-{n}"
    rev_id = rev_dir.name
    now_iso = format_utc(now_dt)
    manifest = _manifest_for(
        built,
        created_utc=now_iso,
        updated_utc=now_iso,
        finalized_utc=None,
        lifecycle="REVISION",
        extra={
            "revision_of_archive_date": archive_date,
            "revision_id": rev_id,
            "revision_reason": reason,
            "original_finalized_utc": existing_manifest.get("finalized_utc"),
            "original_checksums_sha256": existing_checksum,
            "calculation_provenance": "RECALCULATED_REVISION",
        },
    )
    _write_archive_folder(rev_dir, built, manifest)  # new unique path; not a replace
    entry = {
        "ts": now_iso,
        "mode": built["mode"],
        "event": "revision_recorded",
        "archive_date": archive_date,
        "revision_id": rev_id,
        "revision_dir": str(rev_dir),
        "reason": reason,
        "changed_files": sorted(
            name for name, digest in _built_content_hashes(built).items()
            if _manifest_content_hashes(existing_manifest).get(name) != digest
        ),
    }
    _append_audit(paths, entry)
    return {"revision_id": rev_id, "revision_dir": str(rev_dir), "audit": entry}


def _day_sqlite_fingerprint(conn, archive_date: str) -> dict[str, Any]:
    """Cheap DB fingerprint for skipping unchanged day rebuilds."""
    start = f"{validate_date(archive_date)}T00:00:00.000000Z"
    end = f"{_date_shift(archive_date, 1)}T00:00:00.000000Z"
    cycle_row = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS mx FROM raw_cycles "
        "WHERE completed_at >= ? AND completed_at < ?",
        (start, end),
    ).fetchone()
    snap_row = conn.execute(
        "SELECT COUNT(*) AS n FROM snapshots WHERE as_of >= ? AND as_of < ?",
        (start, end),
    ).fetchone()
    pending_row = conn.execute(
        "SELECT COUNT(*) AS n FROM outcomes o "
        "JOIN snapshots s ON s.cycle_id = o.cycle_id AND s.config_id = o.config_id "
        "WHERE s.as_of >= ? AND s.as_of < ? AND o.resolution_status = 'PENDING'",
        (start, end),
    ).fetchone()
    return {
        "cycle_count": int(cycle_row["n"]),
        "last_cycle_id": int(cycle_row["mx"]),
        "snapshot_count": int(snap_row["n"]),
        "pending_outcomes": int(pending_row["n"]),
    }


def sync_day(
    root: Path,
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    archive_date: str,
    now: datetime | None = None,
    check_finalized: bool = True,
) -> dict[str, Any]:
    """Idempotently write or update one daily archive from SQLite."""
    validate_date(archive_date)
    root = Path(root)
    now_dt = parse_utc(now) if now is not None else now_utc()
    paths = archive_paths(root, mode)
    day_dir = paths["base"] / archive_date
    with _day_lock(paths, archive_date):
        return _sync_day_locked(
            root, conn, configs, mode, archive_date, now_dt, check_finalized, paths, day_dir
        )


def _sync_day_locked(
    root: Path,
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    archive_date: str,
    now_dt: datetime,
    check_finalized: bool,
    paths: dict[str, Path],
    day_dir: Path,
) -> dict[str, Any]:
    existing_verify = (
        verify_archive(day_dir, expected_date=archive_date, expected_mode=mode)
        if day_dir.exists()
        else None
    )
    existing_manifest = existing_verify.get("manifest") if existing_verify else None

    # Skip expensive rebuild when the committed SQLite fingerprint and the
    # on-disk archive already match (OPEN/PROVISIONAL days especially).
    if existing_verify and existing_verify["ok"] and existing_manifest:
        existing_status = str(existing_manifest.get("lifecycle_status"))
        if existing_status != LIFECYCLE_FINALIZED:
            fp = _day_sqlite_fingerprint(conn, archive_date)
            ck_raw = db.get_meta(conn, f"archive_checkpoint:{archive_date}")
            ck: dict[str, Any] = {}
            if ck_raw:
                try:
                    parsed = json.loads(ck_raw)
                    if isinstance(parsed, dict):
                        ck = parsed
                except json.JSONDecodeError:
                    ck = {}
            desired_guess = _compute_lifecycle(
                archive_date, configs, now_dt, int(fp["pending_outcomes"])
            )
            if (
                ck.get("last_cycle_id") == fp["last_cycle_id"]
                and ck.get("pending_outcomes") == fp["pending_outcomes"]
                and ck.get("record_counts", {}).get(SNAPSHOT_FILE) == fp["snapshot_count"]
                and existing_status == desired_guess
                and ck.get("content_sha256")
                and (existing_manifest.get("checkpoint") or {}).get("content_sha256")
                == ck.get("content_sha256")
            ):
                return {
                    "archive_date": archive_date,
                    "archive_dir": str(day_dir),
                    "status": existing_status,
                    "changed": False,
                    "repaired": False,
                    "wrote": False,
                    "skipped": "unchanged_fingerprint",
                    "record_counts": existing_manifest.get("record_counts"),
                    "finalized_utc": existing_manifest.get("finalized_utc"),
                    "revision_recorded": False,
                }

    existing_cfg = _read_existing_configuration(day_dir)
    built = build_day_content(
        conn, root, configs, mode, archive_date, now=now_dt, existing_configuration=existing_cfg
    )
    desired_status = built["lifecycle_status"]

    # Existing archive present but failed verification.
    if existing_verify is not None and not existing_verify["ok"]:
        existing_status = (existing_manifest or {}).get("lifecycle_status")
        # An unreadable manifest next to a checksum file cannot be proven to be
        # an in-progress OPEN write; treat it as protected and require an
        # explicit, audited regeneration instead of overwriting it.
        protected = existing_status == LIFECYCLE_FINALIZED or (
            existing_manifest is None and (day_dir / CHECKSUM_FILE).exists()
        )
        if protected:
            entry = {
                "ts": format_utc(now_dt),
                "mode": built["mode"],
                "event": "integrity_error_detected",
                "archive_date": archive_date,
                "errors": existing_verify["errors"][:20],
            }
            _append_audit(paths, entry)
            return {
                "archive_date": archive_date,
                "archive_dir": str(day_dir),
                "status": LIFECYCLE_INTEGRITY_ERROR,
                "changed": False,
                "repaired": False,
                "wrote": False,
                "errors": existing_verify["errors"],
                "reason": "finalized archive failed verification; refusing to overwrite",
            }
        # OPEN/PROVISIONAL archive damaged (for example by an interrupted
        # write): repair deterministically from SQLite and audit the recovery.
        now_iso = format_utc(now_dt)
        manifest = _manifest_for(
            built,
            created_utc=now_iso,
            updated_utc=now_iso,
            finalized_utc=now_iso if desired_status == LIFECYCLE_FINALIZED else None,
            lifecycle=desired_status,
        )
        _publish_archive_folder(day_dir, built, manifest)
        entry = {
            "ts": now_iso,
            "mode": built["mode"],
            "event": "recovered_after_interruption",
            "archive_date": archive_date,
            "lifecycle_status": desired_status,
            "errors": existing_verify["errors"][:20],
        }
        _append_audit(paths, entry)
        if desired_status == LIFECYCLE_FINALIZED:
            _append_audit(paths, {"ts": now_iso, "mode": built["mode"], "event": "finalized", "archive_date": archive_date})
        _update_checkpoint(conn, archive_date, built, now_dt, desired_status)
        return {
            "archive_date": archive_date,
            "archive_dir": str(day_dir),
            "status": desired_status,
            "changed": True,
            "repaired": True,
            "wrote": True,
            "record_counts": built["record_counts"],
            "finalized_utc": manifest.get("finalized_utc"),
            "audit": entry,
        }

    existing_ok = bool(existing_verify and existing_verify["ok"] and existing_manifest)
    if existing_ok:
        existing_hashes = _manifest_content_hashes(existing_manifest)
        desired_hashes = _built_content_hashes(built)
        content_same = existing_hashes == desired_hashes
        existing_status = str(existing_manifest.get("lifecycle_status"))
        if existing_status == LIFECYCLE_FINALIZED:
            if content_same:
                return {
                    "archive_date": archive_date,
                    "archive_dir": str(day_dir),
                    "status": LIFECYCLE_FINALIZED,
                    "changed": False,
                    "repaired": False,
                    "wrote": False,
                    "record_counts": built["record_counts"],
                    "finalized_utc": existing_manifest.get("finalized_utc"),
                    "revision_recorded": False,
                }
            if not check_finalized:
                return {
                    "archive_date": archive_date,
                    "archive_dir": str(day_dir),
                    "status": LIFECYCLE_FINALIZED,
                    "changed": False,
                    "repaired": False,
                    "wrote": False,
                    "record_counts": existing_manifest.get("record_counts"),
                    "finalized_utc": existing_manifest.get("finalized_utc"),
                    "revision_recorded": False,
                    "note": "canonical content differs; finalized archive left unchanged",
                }
            checksum_path = day_dir / CHECKSUM_FILE
            existing_checksum = _sha256_bytes(checksum_path.read_bytes()) if checksum_path.is_file() else ""
            rev = _write_revision(
                root, mode, archive_date, built, existing_manifest, existing_checksum, now_dt,
                reason="canonical_store_changed_after_finalization",
            )
            return {
                "archive_date": archive_date,
                "archive_dir": str(day_dir),
                "status": LIFECYCLE_FINALIZED,
                "changed": False,
                "repaired": False,
                "wrote": False,
                "revision_recorded": True,
                "revision": rev,
                "record_counts": existing_manifest.get("record_counts"),
                "finalized_utc": existing_manifest.get("finalized_utc"),
            }
        if content_same and existing_status == desired_status:
            _update_checkpoint(conn, archive_date, built, now_dt, desired_status)
            return {
                "archive_date": archive_date,
                "archive_dir": str(day_dir),
                "status": desired_status,
                "changed": False,
                "repaired": False,
                "wrote": False,
                "record_counts": built["record_counts"],
                "finalized_utc": existing_manifest.get("finalized_utc"),
                "revision_recorded": False,
            }
        created_utc = existing_manifest.get("created_utc") or format_utc(now_dt)
        finalized_utc = existing_manifest.get("finalized_utc")
        if desired_status == LIFECYCLE_FINALIZED:
            finalized_utc = finalized_utc or format_utc(now_dt)
        manifest = _manifest_for(
            built,
            created_utc=created_utc,
            updated_utc=format_utc(now_dt),
            finalized_utc=finalized_utc,
            lifecycle=desired_status,
        )
        _publish_archive_folder(day_dir, built, manifest)
        if desired_status == LIFECYCLE_FINALIZED and existing_status != LIFECYCLE_FINALIZED:
            _append_audit(paths, {
                "ts": format_utc(now_dt), "mode": built["mode"], "event": "finalized",
                "archive_date": archive_date, "finalized_utc": finalized_utc,
            })
        _update_checkpoint(conn, archive_date, built, now_dt, desired_status)
        return {
            "archive_date": archive_date,
            "archive_dir": str(day_dir),
            "status": desired_status,
            "changed": True,
            "repaired": False,
            "wrote": True,
            "record_counts": built["record_counts"],
            "finalized_utc": finalized_utc,
            "revision_recorded": False,
        }

    # New archive (or a directory with no valid manifest/checksums yet).
    now_iso = format_utc(now_dt)
    manifest = _manifest_for(
        built,
        created_utc=now_iso,
        updated_utc=now_iso,
        finalized_utc=now_iso if desired_status == LIFECYCLE_FINALIZED else None,
        lifecycle=desired_status,
    )
    _publish_archive_folder(day_dir, built, manifest)
    if desired_status == LIFECYCLE_FINALIZED:
        _append_audit(paths, {
            "ts": now_iso, "mode": built["mode"], "event": "finalized",
            "archive_date": archive_date, "finalized_utc": now_iso,
        })
    _update_checkpoint(conn, archive_date, built, now_dt, desired_status)
    return {
        "archive_date": archive_date,
        "archive_dir": str(day_dir),
        "status": desired_status,
        "changed": True,
        "repaired": False,
        "wrote": True,
        "record_counts": built["record_counts"],
        "finalized_utc": manifest.get("finalized_utc"),
        "created": True,
        "revision_recorded": False,
    }


def archive_dates_in_db(conn) -> list[str]:
    dates: set[str] = set()
    for row in conn.execute("SELECT completed_at FROM raw_cycles").fetchall():
        dates.add(_date_of(row["completed_at"]))
    for row in conn.execute("SELECT DISTINCT as_of FROM snapshots").fetchall():
        dates.add(_date_of(row["as_of"]))
    return sorted(dates)


def sync_archives(
    root: Path,
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    now: datetime | None = None,
    dates: list[str] | None = None,
    resolve: bool = True,
    check_finalized: bool = False,
) -> dict[str, Any]:
    """Sync all (or selected) daily archives for a mode from SQLite."""
    from .outcomes import resolve_outcomes

    now_dt = parse_utc(now) if now is not None else now_utc()
    if resolve:
        try:
            resolve_outcomes(conn, configs, now=now_dt)
        except Exception:  # noqa: BLE001 - resolution problems surface in outcomes/status
            pass
    target_dates = sorted(set(dates)) if dates else archive_dates_in_db(conn)
    results: list[dict[str, Any]] = []
    today = now_dt.date().isoformat()
    for d in target_dates:
        validate_date(d)
        if not check_finalized and d < today:
            day_dir = archive_day_dir(root, mode, d)
            ver = verify_archive(day_dir, expected_date=d, expected_mode=mode)
            if ver["ok"] and ver["lifecycle_status"] == LIFECYCLE_FINALIZED:
                results.append({
                    "archive_date": d, "archive_dir": str(day_dir), "status": LIFECYCLE_FINALIZED,
                    "changed": False, "wrote": False, "repaired": False, "skipped": "finalized",
                })
                continue
        results.append(
            sync_day(root, conn, configs, mode, d, now=now_dt, check_finalized=check_finalized)
        )
    return {
        "mode": db.data_mode_for(mode),
        "simulated": mode == db.MODE_SIMULATED,
        "synced_at": format_utc(now_dt),
        "dates": target_dates,
        "results": results,
        "written": sum(1 for r in results if r.get("wrote")),
        "unchanged": sum(1 for r in results if not r.get("wrote") and not r.get("revision_recorded")),
        "revisions": sum(1 for r in results if r.get("revision_recorded")),
        "integrity_errors": sum(1 for r in results if r.get("status") == LIFECYCLE_INTEGRITY_ERROR),
    }


def regenerate_day(
    root: Path,
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    archive_date: str,
    now: datetime | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Rebuild one archive day from SQLite with audited provenance.

    Never overwrites a FINALIZED (or otherwise protected) original in place
    without first copying its bytes into ``_preserved/``. Publication uses
    whole-directory staging so a crash cannot leave a mixed-generation day.
    """
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("regeneration requires an explicit non-empty reason")
    reason = reason.strip()
    validate_date(archive_date)
    root = Path(root)
    now_dt = parse_utc(now) if now is not None else now_utc()
    paths = archive_paths(root, mode)
    day_dir = paths["base"] / archive_date
    with _day_lock(paths, archive_date):
        before = (
            verify_archive(day_dir, expected_date=archive_date, expected_mode=mode)
            if day_dir.exists()
            else None
        )
        existing_manifest = before.get("manifest") if before else None
        previous_lifecycle = (existing_manifest or {}).get("lifecycle_status")
        previous_checksums_sha256 = (
            _sha256_bytes((day_dir / CHECKSUM_FILE).read_bytes())
            if day_dir.is_dir() and (day_dir / CHECKSUM_FILE).is_file()
            else None
        )
        preserved_dir: Path | None = None
        must_preserve = day_dir.is_dir() and (
            previous_lifecycle == LIFECYCLE_FINALIZED
            or (before is not None and not before.get("ok"))
            or (existing_manifest is None and (day_dir / CHECKSUM_FILE).exists())
        )
        if must_preserve:
            preserved_dir = _preserve_archive_evidence(
                paths, archive_date, day_dir, now_dt, reason
            )
        existing_cfg = _read_existing_configuration(day_dir)
        built = build_day_content(
            conn, root, configs, mode, archive_date, now=now_dt, existing_configuration=existing_cfg
        )
        desired_status = built["lifecycle_status"]
        now_iso = format_utc(now_dt)
        created = now_iso
        if previous_lifecycle != LIFECYCLE_FINALIZED and existing_manifest:
            created = existing_manifest.get("created_utc") or now_iso
        finalized = now_iso if desired_status == LIFECYCLE_FINALIZED else None
        manifest = _manifest_for(
            built,
            created_utc=created,
            updated_utc=now_iso,
            finalized_utc=finalized,
            lifecycle=desired_status,
            extra={
                "regenerated_utc": now_iso,
                "regeneration_reason": reason,
                "calculation_provenance": "REGENERATED_FROM_SQLITE",
                "preserved_original_dir": str(preserved_dir) if preserved_dir else None,
                "previous_checksums_sha256": previous_checksums_sha256,
                "previous_lifecycle_status": previous_lifecycle,
            },
        )
        _publish_archive_folder(day_dir, built, manifest)
        entry = {
            "ts": now_iso,
            "mode": built["mode"],
            "event": "regenerated",
            "archive_date": archive_date,
            "reason": reason,
            "previous_checksums_sha256": previous_checksums_sha256,
            "previous_lifecycle_status": previous_lifecycle,
            "previous_errors": (before or {}).get("errors", [])[:20],
            "preserved_original_dir": str(preserved_dir) if preserved_dir else None,
            "new_content_sha256": built["content_sha256"],
            "lifecycle_status": desired_status,
        }
        _append_audit(paths, entry)
        if desired_status == LIFECYCLE_FINALIZED and previous_lifecycle != LIFECYCLE_FINALIZED:
            _append_audit(paths, {
                "ts": now_iso, "mode": built["mode"], "event": "finalized",
                "archive_date": archive_date, "finalized_utc": finalized,
            })
        _update_checkpoint(conn, archive_date, built, now_dt, desired_status)
        return {
            "archive_date": archive_date,
            "archive_dir": str(day_dir),
            "status": desired_status,
            "regenerated": True,
            "finalized_utc": finalized,
            "record_counts": built["record_counts"],
            "preserved_original_dir": str(preserved_dir) if preserved_dir else None,
            "audit": entry,
        }


# ---------------------------------------------------------------------------
# Read-only archive access + comparisons
# ---------------------------------------------------------------------------

def _date_shift(archive_date: str, days: int) -> str:
    d = date_cls.fromisoformat(archive_date)
    return (d + timedelta(days=days)).isoformat()


def list_archives(root: Path, mode: str) -> dict[str, Any]:
    paths = archive_paths(root, mode)
    base = paths["base"]
    entries: list[dict[str, Any]] = []
    if base.is_dir():
        for child in sorted(base.iterdir(), reverse=True):
            if not child.is_dir() or child.name.startswith("_") or not _DATE_RE.match(child.name):
                continue
            ver = verify_archive(child, expected_date=child.name, expected_mode=mode)
            manifest = ver.get("manifest") or {}
            entries.append(
                {
                    "archive_date": child.name,
                    "path": str(child),
                    "available": True,
                    "lifecycle_status": ver["lifecycle_status"],
                    "integrity_ok": ver["ok"],
                    "integrity_errors": ver["errors"][:10],
                    "created_utc": manifest.get("created_utc"),
                    "updated_utc": manifest.get("updated_utc"),
                    "finalized_utc": manifest.get("finalized_utc"),
                    # Always report the requested read mode; never relabel a
                    # rejected wrong-mode archive as the caller's mode.
                    "mode": db.data_mode_for(mode),
                    "simulated": mode == db.MODE_SIMULATED,
                    "manifest_mode": manifest.get("mode"),
                    "manifest_simulated": manifest.get("simulated"),
                    "record_counts": manifest.get("record_counts", {}),
                    "record_count_total": manifest.get("record_count_total"),
                    "model_config_hashes": manifest.get("model_config_hashes", {}),
                }
            )
    now_dt = now_utc()
    current = now_dt.date().isoformat()
    return {
        "schema_version": "gsi.archive-dates/0.1",
        "generated_at": format_utc(now_dt),
        "mode": db.data_mode_for(mode),
        "simulated": mode == db.MODE_SIMULATED,
        "today_utc": current,
        "yesterday_utc": _date_shift(current, -1),
        "read_only": True,
        "dates": entries,
        "count": len(entries),
    }


def _set_integrity_error(payload: dict[str, Any], warning: str, errors: list[str]) -> None:
    payload["usable"] = False
    payload["lifecycle_status"] = LIFECYCLE_INTEGRITY_ERROR
    payload["warning"] = warning
    payload["integrity"] = {
        "ok": False,
        "errors": errors,
        "lifecycle_status": LIFECYCLE_INTEGRITY_ERROR,
    }


def _base_day_payload(root: Path, mode: str, archive_date: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Internal reader returning (payload, verified day_dir content context)."""
    validate_date(archive_date)
    day_dir = archive_day_dir(root, mode, archive_date)
    payload: dict[str, Any] = {
        "schema_version": ARCHIVE_DAY_SCHEMA,
        "generated_at": format_utc(now_utc()),
        "archive_date": archive_date,
        "mode": db.data_mode_for(mode),
        "simulated": mode == db.MODE_SIMULATED,
        "read_only": True,
        "available": day_dir.is_dir(),
        "usable": False,
        "integrity": {"ok": False, "errors": ["archive not found"], "lifecycle_status": "MISSING"},
        "manifest": None,
        "configuration": None,
        "snapshots": [],
        "factor_observations": [],
        "outcomes": [],
        "raw_market_data": [],
        "source_health": [],
        "series": {"gold": [], "models": {}},
        "models": [],
        "suppressed": [],
        "gaps": [],
        "counts": {},
        "warning": None,
    }
    if not day_dir.is_dir():
        payload["warning"] = f"No archive exists for UTC date {archive_date}."
        return payload, None
    ver = verify_archive(day_dir, expected_date=archive_date, expected_mode=mode)
    payload["integrity"] = {
        "ok": ver["ok"],
        "errors": ver["errors"],
        "lifecycle_status": ver["lifecycle_status"],
    }
    payload["manifest"] = ver.get("manifest") if ver["ok"] else None
    if not ver["ok"]:
        mode_mismatch = any("does not match expected" in e for e in ver["errors"])
        warning = (
            "Archive mode does not match the requested LIVE/SIMULATED view. "
            "Wrong-mode archives are rejected and never relabelled."
            if mode_mismatch
            else (
                "Archive integrity verification failed. Corrupted data is not used. "
                "Regenerate this day from the SQLite store (python run.py archive --regenerate --date "
                + archive_date
                + " --reason '...')."
            )
        )
        _set_integrity_error(payload, warning, ver["errors"])
        return payload, None
    try:
        snapshots = _load_jsonl_file(day_dir / SNAPSHOT_FILE)
        outcomes = _load_jsonl_file(day_dir / OUTCOME_FILE)
        raw = _load_jsonl_file(day_dir / RAW_FILE)
        configuration = json.loads((day_dir / CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _set_integrity_error(
            payload,
            "Archive content could not be parsed; corrupted data is not used.",
            [f"cannot parse archive content: {exc}"],
        )
        return payload, None
    manifest = ver.get("manifest") or {}
    record_counts = manifest.get("record_counts") or {}
    payload["usable"] = True
    payload["lifecycle_status"] = ver["lifecycle_status"]
    payload["configuration"] = configuration
    payload["snapshots"] = snapshots
    payload["outcomes"] = outcomes
    payload["counts"] = {
        "snapshots": len(snapshots),
        "factor_observations": int(record_counts.get(FACTOR_FILE, 0) or 0),
        "outcomes": len(outcomes),
        "raw_market_data": len(raw),
        "source_health": int(record_counts.get(HEALTH_FILE, 0) or 0),
    }
    return payload, {
        "day_dir": day_dir,
        "snapshots": snapshots,
        "outcomes": outcomes,
        "raw": raw,
        "configuration": configuration,
        "verification": ver,
    }


def _derive_day_series(snapshots: list[dict[str, Any]], raw: list[dict[str, Any]]) -> dict[str, Any]:
    gold: list[dict[str, Any]] = []
    seen_gold: set[str] = set()
    for r in sorted(raw, key=lambda x: (x.get("observed_at") or "", x.get("cycle_id") or 0)):
        if r.get("endpoint") == "gold_usd" and r.get("value") is not None and r.get("quality_status") == "OK":
            t = r.get("observed_at")
            if t and t not in seen_gold:
                seen_gold.add(t)
                gold.append({"t": t, "v": r["value"], "cycle_id": r.get("cycle_id")})
    models: dict[str, list[dict[str, Any]]] = {}
    for s in sorted(snapshots, key=lambda x: (x.get("as_of") or "", x.get("cycle_id") or 0, x.get("config_id") or "")):
        models.setdefault(s["config_id"], []).append(
            {
                "t": s["as_of"],
                "raw": s.get("raw_gsi"),
                "smoothed": s.get("smoothed_gsi"),
                "baseline_raw": s.get("momentum_baseline_raw_gsi"),
                "baseline_smoothed": s.get("momentum_baseline_smoothed_gsi"),
                "spread": s.get("composite_minus_baseline_smoothed"),
                "evaluated": bool(s.get("evaluated")),
                "suppressed": bool(s.get("suppressed")),
                "reason_codes": s.get("suppression_reason_codes") or [],
                "session": s.get("session"),
                "config_sha256": s.get("config_sha256"),
                "model_version": s.get("model_version"),
            }
        )
    return {"gold": gold, "models": models}


def _model_summaries(snapshots: list[dict[str, Any]], configuration: dict[str, Any] | None) -> list[dict[str, Any]]:
    role_by_id: dict[str, Any] = {}
    for entry in (configuration or {}).get("models") or []:
        if isinstance(entry, dict):
            role_by_id[entry.get("config_id")] = entry
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for s in snapshots:
        key = (str(s.get("config_id")), str(s.get("model_version")), str(s.get("config_sha256")))
        groups.setdefault(key, []).append(s)
    out: list[dict[str, Any]] = []
    for (config_id, version, sha), items in sorted(groups.items()):
        scored = sum(1 for x in items if x.get("evaluated"))
        out.append(
            {
                "config_id": config_id,
                "model_id": items[0].get("model_id"),
                "model_version": version,
                "config_sha256": sha,
                "display_name": items[0].get("display_name"),
                "role": items[0].get("model_role") or (role_by_id.get(config_id) or {}).get("role"),
                "observation_count": len(items),
                "scored_count": scored,
                "suppressed_count": len(items) - scored,
                "first_as_of": min(x["as_of"] for x in items),
                "last_as_of": max(x["as_of"] for x in items),
                "configuration_preserved": bool(role_by_id.get(config_id)),
            }
        )
    return out


def _derive_gaps(snapshots: list[dict[str, Any]], threshold_seconds: float = 120.0) -> list[dict[str, Any]]:
    times = sorted({parse_utc(s["as_of"]) for s in snapshots})
    gaps: list[dict[str, Any]] = []
    for a, b in zip(times, times[1:]):
        sec = (b - a).total_seconds()
        if sec > threshold_seconds:
            gaps.append({"from": format_utc(a), "to": format_utc(b), "seconds": round(sec, 3)})
    return gaps


def read_day(
    root: Path,
    mode: str,
    archive_date: str,
    *,
    include_raw: bool = False,
    include_factors: bool = False,
    config_id: str | None = None,
    cycle_id: int | None = None,
) -> dict[str, Any]:
    """Read one verified archive day. Pure file reads; no SQLite access."""
    payload, ctx = _base_day_payload(root, mode, archive_date)
    if ctx is None:
        return payload
    snapshots = ctx["snapshots"]
    outcomes = ctx["outcomes"]
    raw = ctx["raw"]
    manifest = ctx["verification"].get("manifest") or {}
    record_counts = manifest.get("record_counts") or {}
    payload["models"] = _model_summaries(snapshots, ctx["configuration"])
    payload["series"] = _derive_day_series(snapshots, raw)
    payload["suppressed"] = [
        {
            "as_of": s["as_of"],
            "cycle_id": s.get("cycle_id"),
            "config_id": s.get("config_id"),
            "model_version": s.get("model_version"),
            "config_sha256": s.get("config_sha256"),
            "reason_codes": s.get("suppression_reason_codes") or [],
            "suppression_reasons": s.get("suppression_reasons") or [],
        }
        for s in snapshots if s.get("suppressed")
    ]
    payload["gaps"] = _derive_gaps(snapshots)
    payload["factor_observation_count"] = int(record_counts.get(FACTOR_FILE, 0) or 0)
    payload["raw_market_data_count"] = len(raw)
    payload["source_health_count"] = int(record_counts.get(HEALTH_FILE, 0) or 0)
    payload["source_health_summary"] = manifest.get("source_health_summary")
    try:
        if include_raw:
            health = _load_jsonl_file(ctx["day_dir"] / HEALTH_FILE)
            payload["raw_market_data"] = raw
            payload["source_health"] = health
            payload["source_health_count"] = len(health)
        if include_factors:
            factors = _load_jsonl_file(ctx["day_dir"] / FACTOR_FILE)
            if config_id:
                factors = [f for f in factors if f.get("config_id") == config_id]
            if cycle_id is not None:
                factors = [f for f in factors if int(f.get("cycle_id") or -1) == int(cycle_id)]
            payload["factor_observations"] = factors
            payload["factor_observation_count"] = int(record_counts.get(FACTOR_FILE, 0) or 0)
    except (OSError, json.JSONDecodeError) as exc:
        _set_integrity_error(
            payload,
            "Archive content could not be parsed; corrupted data is not used.",
            [f"cannot parse archive content: {exc}"],
        )
        return payload
    return payload


def _outcomes_index(outcomes: list[dict[str, Any]]) -> dict[tuple[str, int, int], dict[str, Any]]:
    out = {}
    for o in outcomes:
        try:
            key = (str(o.get("config_id")), int(o.get("cycle_id")), int(o.get("horizon_minutes")))
        except (TypeError, ValueError):
            continue
        out[key] = o
    return out


def _resolve_model_selector(
    snapshots: list[dict[str, Any]],
    model: str | None,
    config_sha: str | None,
    version: str | None,
    default_model_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    wanted = (model or "").strip()
    alias = {"composite": "gsi-free-composite", "baseline": "gsi-momentum-baseline", "momentum": "gsi-momentum-baseline"}
    wanted = alias.get(wanted.lower(), wanted) if wanted else default_model_id
    candidates = snapshots
    if wanted:
        filtered = [
            s for s in candidates
            if s.get("config_id") == wanted or s.get("model_id") == wanted
        ]
        if filtered:
            candidates = filtered
        else:
            raise ValueError(f"no archived model matches {model!r} for this day")
    if version:
        candidates = [s for s in candidates if str(s.get("model_version")) == version]
        if not candidates:
            raise ValueError(f"no archived model matches version {version!r}")
    if config_sha:
        candidates = [s for s in candidates if str(s.get("config_sha256")) == config_sha]
        if not candidates:
            raise ValueError(f"no archived model matches config SHA-256 {config_sha[:16]}…")
    # If multiple config hashes remain, choose the one with most observations and
    # disclose the available versions in the response.
    by_hash: dict[str, list[dict[str, Any]]] = {}
    for s in candidates:
        by_hash.setdefault(str(s.get("config_sha256")), []).append(s)
    available = [
        {
            "config_id": items[0].get("config_id"),
            "model_id": items[0].get("model_id"),
            "model_version": items[0].get("model_version"),
            "config_sha256": sha,
            "observation_count": len(items),
        }
        for sha, items in sorted(by_hash.items())
    ]
    chosen_sha = max(by_hash, key=lambda k: (len(by_hash[k]), k))
    chosen = sorted(by_hash[chosen_sha], key=lambda s: (s["as_of"], int(s.get("cycle_id") or 0)))
    meta = {
        "config_id": chosen[0].get("config_id") if chosen else None,
        "model_id": chosen[0].get("model_id") if chosen else None,
        "model_version": chosen[0].get("model_version") if chosen else None,
        "config_sha256": chosen_sha,
        "available_versions": available,
        "selection_requested": {"model": model, "config_sha256": config_sha, "model_version": version},
    }
    return chosen, meta


def _parse_sessions(value: str | None) -> set[str]:
    if not value or value.strip().lower() in ("", "all"):
        return set()
    names = {v.strip().lower() for v in value.split(",") if v.strip()}
    for name in names:
        if name not in SESSION_ORDER:
            raise ValueError(f"unknown session filter: {name}")
    return names


def _side_metrics(
    snaps: list[dict[str, Any]],
    outcomes_by_key: dict[tuple[str, int, int], dict[str, Any]],
    horizons: list[int],
) -> dict[str, Any]:
    scored = [s for s in snaps if s.get("evaluated")]
    raw_vals = [float(s["raw_gsi"]) for s in scored if s.get("raw_gsi") is not None]
    smooth_vals = [float(s["smoothed_gsi"]) for s in scored if s.get("smoothed_gsi") is not None]
    per_h: dict[str, Any] = {}
    for h in horizons:
        resolved = 0
        pending = 0
        unresolved = 0
        hits = 0
        misses = 0
        returns: list[float] = []
        for s in scored:
            oc = outcomes_by_key.get((str(s.get("config_id")), int(s.get("cycle_id") or -1), h))
            if not oc:
                pending += 1
                continue
            status = oc.get("resolution_status")
            if status == "RESOLVED":
                resolved += 1
                if oc.get("forward_return") is not None:
                    returns.append(float(oc["forward_return"]))
                if oc.get("directional_hit") == 1:
                    hits += 1
                elif oc.get("directional_hit") == 0:
                    misses += 1
            elif status == "UNRESOLVED":
                unresolved += 1
            else:
                pending += 1
        dir_n = hits + misses
        per_h[str(h)] = {
            "scored_n": len(scored),
            "resolved_n": resolved,
            "pending_n": pending,
            "unresolved_n": unresolved,
            "directional_n": dir_n,
            "directional_hits": hits,
            "directional_misses": misses,
            "directional_agreement": (hits / dir_n) if dir_n else None,
            "mean_forward_return": (sum(returns) / len(returns)) if returns else None,
        }
    return {
        "observation_count": len(snaps),
        "scored_n": len(scored),
        "suppressed_n": len(snaps) - len(scored),
        "mean_raw_gsi": (sum(raw_vals) / len(raw_vals)) if raw_vals else None,
        "mean_smoothed_gsi": (sum(smooth_vals) / len(smooth_vals)) if smooth_vals else None,
        "horizons": per_h,
    }


def _tod_key(as_of: str) -> str:
    return parse_utc(as_of).strftime("%H:%M:%S")


def compare_archives(
    root: Path,
    mode: str,
    date_a: str,
    date_b: str | None = None,
    *,
    session_a: str | None = None,
    session_b: str | None = None,
    model_a: str | None = None,
    model_b: str | None = None,
    config_sha_a: str | None = None,
    config_sha_b: str | None = None,
    version_a: str | None = None,
    version_b: str | None = None,
) -> dict[str, Any]:
    """Compare archived selections using exact matched observations only.

    Same calendar day: observations match by exact UTC timestamp. Across two
    calendar days: observations match by exact UTC time-of-day. No
    interpolation or nearest-neighbour matching is ever used.
    """
    validate_date(date_a)
    date_b = validate_date(date_b) if date_b else date_a
    day_a = read_day(root, mode, date_a)
    day_b = read_day(root, mode, date_b) if date_b != date_a else day_a
    for label, day in (("a", day_a), ("b", day_b)):
        if not day.get("available"):
            raise FileNotFoundError(f"archive not found for {day.get('archive_date')}")
        if not day.get("usable"):
            raise ArchiveIntegrityError(
                f"archive integrity verification failed for {day.get('archive_date')}",
                {"side": label, "date": day.get("archive_date"), "integrity": day.get("integrity")},
            )
    sessions_a = _parse_sessions(session_a)
    sessions_b = _parse_sessions(session_b)
    snaps_a_all = day_a.get("snapshots") or []
    snaps_b_all = day_b.get("snapshots") or []
    snaps_a, meta_a = _resolve_model_selector(snaps_a_all, model_a, config_sha_a, version_a, "gsi-free-composite")
    snaps_b, meta_b = _resolve_model_selector(snaps_b_all, model_b, config_sha_b, version_b, "gsi-momentum-baseline")
    if sessions_a:
        snaps_a = [s for s in snaps_a if s.get("session") in sessions_a]
    if sessions_b:
        snaps_b = [s for s in snaps_b if s.get("session") in sessions_b]
    outcomes_by_a = _outcomes_index(day_a.get("outcomes") or [])
    outcomes_by_b = _outcomes_index(day_b.get("outcomes") or [])
    horizons = sorted({15, 30, 60} | {int(o.get("horizon_minutes")) for o in (day_a.get("outcomes") or []) + (day_b.get("outcomes") or []) if str(o.get("horizon_minutes") or "").isdigit()})
    metrics_a = _side_metrics(snaps_a, outcomes_by_a, horizons)
    metrics_b = _side_metrics(snaps_b, outcomes_by_b, horizons)
    same_day = date_a == date_b
    match_key = "as_of" if same_day else "time_of_day_utc"
    key_fn = (lambda s: s["as_of"]) if same_day else (lambda s: _tod_key(s["as_of"]))
    map_a = {key_fn(s): s for s in snaps_a}
    map_b = {key_fn(s): s for s in snaps_b}
    matched_keys = sorted(set(map_a) & set(map_b))
    matched_scored = [k for k in matched_keys if map_a[k].get("evaluated") and map_b[k].get("evaluated")]
    # Matched metrics per horizon (resolved on both sides), plus means.
    matched_horizons: dict[str, Any] = {}
    for h in horizons:
        n_pred_both = 0
        n_resolved_both = 0
        n_hits_a = n_hits_b = n_dir_a = n_dir_b = 0
        ret_a: list[float] = []
        ret_b: list[float] = []
        for k in matched_scored:
            sa, sb = map_a[k], map_b[k]
            oa = outcomes_by_a.get((str(sa.get("config_id")), int(sa.get("cycle_id") or -1), h))
            ob = outcomes_by_b.get((str(sb.get("config_id")), int(sb.get("cycle_id") or -1), h))
            if not oa or not ob:
                continue
            ra = oa.get("resolution_status")
            rb = ob.get("resolution_status")
            if ra in ("PENDING", None) or rb in ("PENDING", None):
                continue
            n_pred_both += 1
            if ra == "RESOLVED" and rb == "RESOLVED":
                n_resolved_both += 1
                if oa.get("forward_return") is not None:
                    ret_a.append(float(oa["forward_return"]))
                if ob.get("forward_return") is not None:
                    ret_b.append(float(ob["forward_return"]))
                if oa.get("directional_hit") in (0, 1):
                    n_dir_a += 1
                    n_hits_a += int(oa["directional_hit"])
                if ob.get("directional_hit") in (0, 1):
                    n_dir_b += 1
                    n_hits_b += int(ob["directional_hit"])
        matched_horizons[str(h)] = {
            "matched_scored_n": len(matched_scored),
            "both_classified_n": n_pred_both,
            "both_resolved_n": n_resolved_both,
            "directional_n_a": n_dir_a,
            "directional_n_b": n_dir_b,
            "directional_agreement_a": (n_hits_a / n_dir_a) if n_dir_a else None,
            "directional_agreement_b": (n_hits_b / n_dir_b) if n_dir_b else None,
            "mean_forward_return_a": (sum(ret_a) / len(ret_a)) if ret_a else None,
            "mean_forward_return_b": (sum(ret_b) / len(ret_b)) if ret_b else None,
        }
    sa_vals = [float(map_a[k]["smoothed_gsi"]) for k in matched_scored if map_a[k].get("smoothed_gsi") is not None]
    sb_vals = [float(map_b[k]["smoothed_gsi"]) for k in matched_scored if map_b[k].get("smoothed_gsi") is not None]
    paired_spreads = [
        float(map_b[k]["smoothed_gsi"]) - float(map_a[k]["smoothed_gsi"])
        for k in matched_scored
        if map_a[k].get("smoothed_gsi") is not None and map_b[k].get("smoothed_gsi") is not None
    ]
    same_dir = 0
    dir_pairs = 0
    for k in matched_scored:
        a = map_a[k].get("smoothed_gsi")
        b = map_b[k].get("smoothed_gsi")
        if a is None or b is None:
            continue
        da = "BULLISH" if float(a) > 50 else ("BEARISH" if float(a) < 50 else "NEUTRAL")
        db_ = "BULLISH" if float(b) > 50 else ("BEARISH" if float(b) < 50 else "NEUTRAL")
        if da != "NEUTRAL" and db_ != "NEUTRAL":
            dir_pairs += 1
            if da == db_:
                same_dir += 1
    matched_summary = {
        "matched_observations": len(matched_keys),
        "matched_scored_observations": len(matched_scored),
        "only_a": len(set(map_a) - set(map_b)),
        "only_b": len(set(map_b) - set(map_a)),
        "mean_smoothed_gsi_a": (sum(sa_vals) / len(sa_vals)) if sa_vals else None,
        "mean_smoothed_gsi_b": (sum(sb_vals) / len(sb_vals)) if sb_vals else None,
        "mean_spread_b_minus_a": (sum(paired_spreads) / len(paired_spreads)) if paired_spreads else None,
        "directional_overlap_n": dir_pairs,
        "directional_overlap_rate": (same_dir / dir_pairs) if dir_pairs else None,
        "horizons": matched_horizons,
    }
    side_a = {
        "date": date_a,
        "session": sorted(sessions_a) if sessions_a else "all",
        **meta_a,
        "metrics": metrics_a,
    }
    side_b = {
        "date": date_b,
        "session": sorted(sessions_b) if sessions_b else "all",
        **meta_b,
        "metrics": metrics_b,
    }
    notes = [
        "Only exact matched observations are used for matched metrics; nothing is interpolated or filled.",
        "Same-day comparisons match by exact UTC timestamp; day-to-day comparisons match by exact UTC time-of-day.",
        "Forward-outcome metrics use only stored RESOLVED outcomes on both sides; PENDING and UNRESOLVED are never imputed.",
        "Exploratory research only — not validation, not a probability, not investment advice.",
    ]
    if day_a.get("simulated") or day_b.get("simulated"):
        notes.insert(0, "SIMULATED DATA — synthetic demonstration only; not real market observations.")
    payload = {
        "schema_version": ARCHIVE_COMPARE_SCHEMA,
        "generated_at": format_utc(now_utc()),
        "mode": db.data_mode_for(mode),
        "simulated": mode == db.MODE_SIMULATED,
        "read_only": True,
        "same_day": same_day,
        "matching_key": match_key,
        "side_a": side_a,
        "side_b": side_b,
        "matched": matched_summary,
        "notes": notes,
        "integrity": {"a": day_a["integrity"], "b": day_b["integrity"]},
    }
    if day_a.get("simulated") or day_b.get("simulated"):
        payload["warning"] = "SIMULATED DATA — synthetic demonstration only; not real market observations."
    return payload


# ---------------------------------------------------------------------------
# Export of the selected day's dataset (read-only, from archive files only)
# ---------------------------------------------------------------------------

def export_day(root: Path, mode: str, archive_date: str, fmt: str) -> tuple[bytes, str, str]:
    """Return (body, filename, content_type) for one archived day."""
    validate_date(archive_date)
    fmt = (fmt or "json").lower()
    day_dir = archive_day_dir(root, mode, archive_date)
    if fmt == "zip":
        if not day_dir.is_dir():
            raise FileNotFoundError(f"archive not found for {archive_date}")
        ver = verify_archive(day_dir, expected_date=archive_date, expected_mode=mode)
        if not ver["ok"]:
            raise ArchiveIntegrityError(
                f"archive integrity verification failed for {archive_date}",
                {"date": archive_date, "integrity": ver},
            )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in REQUIRED_FILES:
                zf.write(day_dir / name, arcname=f"{archive_date}/{name}")
        filename = f"gsi-archive-{mode}-{archive_date}.zip"
        return buf.getvalue(), filename, "application/zip"
    day = read_day(root, mode, archive_date, include_raw=True, include_factors=True)
    if not day.get("available"):
        raise FileNotFoundError(f"archive not found for {archive_date}")
    if not day.get("usable"):
        raise ArchiveIntegrityError(
            f"archive integrity verification failed for {archive_date}",
            {"date": archive_date, "integrity": day.get("integrity")},
        )
    if fmt == "json":
        payload = dict(day)
        payload["export_format"] = "json"
        payload["exported_at"] = format_utc(now_utc())
        body = _json_bytes(payload, indent=2)
        return body, f"gsi-archive-{mode}-{archive_date}.json", "application/json; charset=utf-8"
    if fmt == "csv":
        from .export import rows_to_csv

        gold_by_cycle = {
            int(r["cycle_id"]): r["value"]
            for r in day.get("raw_market_data") or []
            if r.get("endpoint") == "gold_usd" and r.get("value") is not None and r.get("cycle_id") is not None
        }
        outcomes_map = _outcomes_index(day.get("outcomes") or [])
        horizons = sorted({int(o.get("horizon_minutes")) for o in day.get("outcomes") or [] if o.get("horizon_minutes") is not None}) or [15, 30, 60]
        rows: list[dict[str, Any]] = []
        for s in sorted(day.get("snapshots") or [], key=lambda x: (x["as_of"], int(x.get("cycle_id") or 0), x["config_id"]), reverse=True):
            oc_out: dict[str, Any] = {}
            for h in horizons:
                oc = outcomes_map.get((str(s["config_id"]), int(s.get("cycle_id") or -1), h))
                if oc:
                    oc_out[str(h)] = oc
            reasons = s.get("suppression_reasons") or []
            reasons_text = "; ".join(
                f"{(r.get('factor_id') + ': ') if r.get('factor_id') else ''}{r.get('code')} — {r.get('detail')}"
                for r in reasons
            )
            cid = int(s.get("cycle_id") or -1)
            rows.append(
                {
                    "as_of": s["as_of"],
                    "cycle_id": cid,
                    "config_id": s["config_id"],
                    "model_id": s.get("model_id"),
                    "model_version": s.get("model_version"),
                    "provenance": "SIMULATED" if s.get("simulated") else "HISTORICAL",
                    "data_mode": s.get("data_mode"),
                    "evaluation_status": "SCORED" if s.get("evaluated") else "SUPPRESSED",
                    "raw_gsi": s.get("raw_gsi"),
                    "smoothed_gsi": s.get("smoothed_gsi"),
                    "session": s.get("session"),
                    "session_label": s.get("session_label"),
                    "low_liquidity": s.get("low_liquidity"),
                    "gold_price": gold_by_cycle.get(cid),
                    "quality_gate_ok": s.get("quality_gate_ok"),
                    "suppression_summary": reasons_text or None,
                    "outcomes": oc_out,
                }
            )
        body = rows_to_csv(rows, horizons=horizons).encode("utf-8")
        return body, f"gsi-archive-{mode}-{archive_date}.csv", "text/csv; charset=utf-8"
    raise ValueError("format must be json, csv or zip")
