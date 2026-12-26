"""MAJOR 9 — validation tests for historical input provenance manifest and timestamp policy.

These tests enforce the manifest field rules and the timestamp policy:
- Reject naive timestamps by default.
- Do not silently assume local time or UTC.
- Use explicit unknown/unverified markers for missing metadata.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gsi.config as config


def _load_build_dataset_module():
    path = Path("gold-history-analysis/scripts/build_dataset.py").resolve()
    spec = importlib.util.spec_from_file_location("gold_history_build_dataset", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _manifest() -> dict:
    path = Path("data-sources/historical-input-manifest.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_exists_and_is_valid_json() -> None:
    m = _manifest()
    assert isinstance(m, dict)
    assert m.get("record_kind") == "historical_research_input"


def test_original_csv_is_recorded_as_unavailable() -> None:
    m = _manifest()
    orig = m["original"]
    assert orig.get("present_in_workspace") is False
    assert orig.get("present_in_current_environment") is False
    assert orig.get("availability") == "not_supplied"
    assert orig.get("sha256") is None
    assert orig.get("file_size_bytes") is None


def test_no_invented_hash_or_filesize() -> None:
    m = _manifest()
    sha = m["original"].get("sha256")
    size = m["original"].get("file_size_bytes")
    assert sha is None
    assert size is None


def test_timestamp_policy_rejects_naive_assumption() -> None:
    m = _manifest()
    ts_policy = m.get("timestamp", {})
    assert ts_policy.get("naive_local_assumption_approved") is False
    assert "Reject" in (ts_policy.get("policy") or "").replace("\n", " ")
    assert "UTC" in (ts_policy.get("policy") or "").replace("\n", " ")


def test_multiple_unverified_fields_are_explicit() -> None:
    m = _manifest()
    unverified = m.get("unverified_fields", [])
    assert isinstance(unverified, list)
    assert any("sha256" in f.lower() for f in unverified)
    assert any("timezone" in f.lower() for f in unverified)
    assert any("file_size_bytes" in f.lower() for f in unverified)


def test_recomputation_status_is_explicit() -> None:
    m = _manifest()
    rs = m.get("recomputation_status", {})
    assert rs.get("original_historical_replay_validated_under_corrected_timestamp_semantics") is False
    assert rs.get("reason")
    outputs = rs.get("existing_outputs_requiring_recomputation_or_reinterpretation", [])
    assert any("REPORT.md" in o for o in outputs)


def test_config_identity_hash_not_recomputed_here() -> None:
    # Confirm that the repo's config identity system is intact: a loaded config
    # has a deterministic SHA-256 from its canonical bytes.
    cfg = config.load_config(Path("configs/gsi-free-composite@0.1.0.json"))
    assert cfg.get("_sha256")
    assert len(cfg["_sha256"]) == 64


def test_timestamp_policy_rejects_naive_timestamps_and_converts_aware() -> None:
    parse_ts = _load_build_dataset_module().parse_ts
    # Z suffix and explicit offsets are accepted and normalized to UTC epoch.
    assert parse_ts("2026-12-23T12:00:00Z") == datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc).timestamp()
    assert parse_ts("2026-12-23T14:00:00+02:00") == datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc).timestamp()
    assert parse_ts("2026-12-23T07:00:00-05:00") == datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc).timestamp()
    # Naive timestamps are rejected; the old .astimezone() path silently
    # interpreted them as host-local time.
    for naive in ("2026-12-23T12:00:00", "2026-12-23T12:00:00.123456", "2026-12-23"):
        try:
            parse_ts(naive)
        except ValueError as exc:
            assert "naive" in str(exc).lower() or "timezone" in str(exc).lower()
        else:
            raise AssertionError(f"naive timestamp must be rejected: {naive!r}")
    # Invalid ISO-8601 timestamps and non-string/empty inputs are rejected clearly.
    for invalid in ("not-a-timestamp", "2026-13-40T25:61:00Z", "", "2026-12-23T12:00:00+99:99"):
        try:
            parse_ts(invalid)
        except ValueError as exc:
            assert str(exc)
        else:
            raise AssertionError(f"invalid timestamp must be rejected: {invalid!r}")


def test_manifest_lists_research_outputs_requiring_reinterpretation() -> None:
    m = _manifest()
    rs = m.get("recomputation_status", {})
    outputs = rs.get("existing_outputs_requiring_recomputation_or_reinterpretation", [])
    assert isinstance(outputs, list)
    assert len(outputs) >= 2
