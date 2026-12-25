"""MAJOR 7 — synthetic regression for bucket-start versus effective-observation-time.

The defect: a 30-second grid slot labeled at its start covers [start, start+30s)
and is only complete at start+30s. A signal derived from that slot must not become
available at the bucket-start label.

We do not recompute the original historical run here: the original CSV is not in
the workspace, and the historical pipeline still labels rows by bucket start in its
outputs. That limitation is recorded in MAJOR 9 and in the dated report.
"""
from __future__ import annotations

import pickle
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import json
from pathlib import Path
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gold-history-analysis" / "scripts"))
import gsi_replay


def utc_iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main_and_return_payload(root):
    import common
    import json
    common.ROOT = Path(root)
    common.OUT = root / "out"
    common.TABLES = root / "out" / "tables"
    common.TABLES.mkdir(parents=True, exist_ok=True)
    meta = json.loads((root / "out" / "dataset_meta.json").read_text(encoding="utf-8"))
    common.GRID_START = int(meta["grid_start_epoch"])
    common.N_GRID = int(meta["grid_slots"])
    return gsi_replay.main_and_return_payload(root)


def test_bucket_start_is_not_effective_observation_time() -> None:
    # Minimal synthetic grid: 3 filled slots at slots 0, 1, 2 under a grid start.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / "out"
        out.mkdir()
        # Write dataset_meta.json so common.GRID_START/N_GRID are defined.
        meta = {
            "grid_start_epoch": gsi_replay.GRID_START,
            "grid_slots": 3,
            "filled_slots": 3,
            "raw_path": "synthetic",
        }
        (out / "dataset_meta.json").write_text(json.dumps(meta), encoding="utf-8")

        # Provide a small grid30_close.csv with 3 filled slots.
        (out / "grid30_close.csv").write_text(
            "bucket_start_utc,close\n"
            f"{utc_iso(gsi_replay.GRID_START)},3000.0\n"
            f"{utc_iso(gsi_replay.GRID_START + 30)},3000.1\n"
            f"{utc_iso(gsi_replay.GRID_START + 60)},3000.2\n"
        )

        payload = main_and_return_payload(root)
        assert "obs" in payload, "payload must carry effective observation times"
        ts = list(payload["ts"])
        obs = list(payload["obs"])
        assert len(ts) == len(obs) == 3
        # For every slot, effective observation time is bucket start + 30s.
        for t, o in zip(ts, obs):
            assert o == t + 30, f"obs must be bucket_start + 30s; got start={t}, obs={o}"
        # The original defect would treat t as the available time. We explicitly
        # reject that interpretation: no signal from slot[i] is usable at ts[i].
        # We cannot assert replay scoring here without a full engine import path,
        # but we assert the data model now separates the two.
        assert payload["modes"]["same_session"]["evaluated"][0] in (0, 1)


