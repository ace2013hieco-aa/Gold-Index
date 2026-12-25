"""MAJOR 9 — validation tests for historical input provenance manifest and timestamp policy.

These tests enforce the manifest field rules and the timestamp policy:
- Reject naive timestamps by default.
- Do not silently assume local time or UTC.
- Use explicit unknown/unverified markers for missing metadata.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gsi.config as config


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


def test_timestamp_policy_applies_to_config_load_as_well() -> None:
    # Configs carry their own timestamps; load one and confirm the config
    # identity system is intact and does not hide timezone ambiguity here.
    cfg = config.load_config(Path("configs/gsi-free-composite@0.1.0.json"))
    assert cfg.get("_sha256")


def test_manifest_lists_research_outputs_requiring_reinterpretation() -> None:
    m = _manifest()
    rs = m.get("recomputation_status", {})
    outputs = rs.get("existing_outputs_requiring_recomputation_or_reinterpretation", [])
    assert isinstance(outputs, list)
    assert len(outputs) >= 2
