"""CSV/JSON exports for the GSI Step 0A prototype (live and simulated separated)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

from . import db
from .dashboard import build_dashboard, build_history_rows
from .evidence import compute_evidence, render_evidence_markdown
from .outcomes import resolve_outcomes
from .timeutil import format_utc, now_utc, parse_utc

CSV_HORIZONS = (15, 30, 60)
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    if isinstance(value, str):
        if value.startswith(CSV_FORMULA_PREFIXES):
            return "'" + value
        return value
    return str(value)


def rows_to_csv(rows: list[dict[str, Any]], horizons: tuple[int, ...] | list[int] = CSV_HORIZONS) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    header = [
        "as_of_utc", "cycle_id", "config_id", "model_id", "model_version", "provenance", "data_mode",
        "evaluation_status", "raw_gsi", "smoothed_gsi", "session", "session_label", "low_liquidity",
        "gold_price", "quality_gate_ok", "suppression_reasons",
    ]
    for h in horizons:
        header.extend(
            [
                f"horizon_{h}m_status", f"horizon_{h}m_target_utc", f"horizon_{h}m_resolved_utc",
                f"horizon_{h}m_prediction_direction", f"horizon_{h}m_forward_return",
                f"horizon_{h}m_outcome_direction", f"horizon_{h}m_directional_hit",
            ]
        )
    writer.writerow(header)
    for row in rows:
        line = [
            row.get("as_of"), row.get("cycle_id"), row.get("config_id"), row.get("model_id"),
            row.get("model_version"), row.get("provenance"), row.get("data_mode"),
            row.get("evaluation_status"), row.get("raw_gsi"), row.get("smoothed_gsi"),
            row.get("session"), row.get("session_label"), row.get("low_liquidity"),
            row.get("gold_price"), row.get("quality_gate_ok"), row.get("suppression_summary") or None,
        ]
        for h in horizons:
            oc = (row.get("outcomes") or {}).get(str(h))
            if not oc:
                line.extend([None] * 7)
                continue
            line.extend(
                [
                    oc.get("resolution_status"), oc.get("target_ts"), oc.get("resolved_ts"),
                    oc.get("prediction_direction"), oc.get("forward_return"), oc.get("outcome_direction"),
                    oc.get("directional_hit"),
                ]
            )
        writer.writerow([_csv_value(v) for v in line])
    return buf.getvalue()


def history_json_payload(
    rows: list[dict[str, Any]],
    mode: str,
    now_dt,
    configs: list[dict[str, Any]],
) -> dict[str, Any]:
    data_mode = db.data_mode_for(mode)
    sim = mode == db.MODE_SIMULATED
    payload: dict[str, Any] = {
        "schema_version": "gsi.history-export/0.1",
        "generated_at": format_utc(now_dt),
        "mode": data_mode,
        "simulated": sim,
        "row_count": len(rows),
        "models": [
            {
                "config_id": cfg["config_id"], "model_id": cfg["model_id"],
                "model_version": cfg["model_version"], "display_name": cfg["display_name"],
                "config_sha256": cfg["_sha256"],
            }
            for cfg in configs
        ],
        "rows": rows,
        "notes": [
            "Rows marked SCORED contain model values; SUPPRESSED rows have null scores and disclose why.",
            "provenance=SIMULATED marks synthetic demonstration rows and is never mixed with live data.",
            "Forward outcomes use simple gold returns only from stored future ticks at or after target; PENDING/UNRESOLVED are left unfilled.",
            "Exploratory research prototype — not GSI v1.0, not a probability, not investment advice.",
        ],
    }
    if sim:
        payload["warning"] = "SIMULATED DATA — synthetic demonstration only. Not real market observations and not evidence about predictive performance."
    return payload


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def export_to_dir(
    out_dir: Path,
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    now_dt=None,
    context_fetchers: dict[str, Any] | None = None,
    include_context: bool = True,
) -> dict[str, Any]:
    now_dt = parse_utc(now_dt) if now_dt is not None else now_utc()
    out_dir = Path(out_dir)
    db_mode = db.get_meta(conn, "mode") or db.DATA_MODE_LIVE
    if db_mode != db.data_mode_for(mode):
        raise db.ModeMismatchError(f"export mode {mode} does not match database mode {db_mode}")
    if mode == db.MODE_SIMULATED and out_dir.resolve() == (Path.cwd() / "exports" / "live").resolve():
        raise ValueError("refusing to write simulated export into live export directory")
    # Only create the destination after the mode and separation guards pass,
    # so a refused export never leaves an empty directory behind.
    out_dir.mkdir(parents=True, exist_ok=True)
    resolve_outcomes(conn, configs, now=now_dt)
    evidence = compute_evidence(conn, configs, now=now_dt, resolve=False)
    dashboard = build_dashboard(conn, configs, mode, now=now_dt, context_fetchers=context_fetchers, include_context=include_context)
    rows = build_history_rows(conn, configs, now=now_dt)
    history_json = history_json_payload(rows, mode, now_dt, configs)
    csv_text = rows_to_csv(rows)

    files: dict[str, Path] = {}
    _write(out_dir / "gsi_history.csv", csv_text)
    files["gsi_history.csv"] = out_dir / "gsi_history.csv"
    _write(out_dir / "gsi_history.json", json.dumps(history_json, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["gsi_history.json"] = out_dir / "gsi_history.json"
    _write(out_dir / "gsi_latest_dashboard.json", json.dumps(dashboard, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["gsi_latest_dashboard.json"] = out_dir / "gsi_latest_dashboard.json"
    latest_snaps = {
        "schema_version": "gsi.latest-snapshots/0.1",
        "generated_at": format_utc(now_dt),
        "mode": db_mode,
        "simulated": mode == db.MODE_SIMULATED,
        "headline_status": dashboard.get("headline_status"),
        "snapshots": {m["config_id"]: m["latest"] for m in dashboard["models"]},
    }
    if mode == db.MODE_SIMULATED:
        latest_snaps["warning"] = "SIMULATED DATA — synthetic demonstration only."
    _write(out_dir / "gsi_latest_snapshots.json", json.dumps(latest_snaps, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["gsi_latest_snapshots.json"] = out_dir / "gsi_latest_snapshots.json"
    _write(out_dir / "evidence.json", json.dumps(evidence, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["evidence.json"] = out_dir / "evidence.json"
    _write(out_dir / "evidence_summary.md", render_evidence_markdown(evidence))
    files["evidence_summary.md"] = out_dir / "evidence_summary.md"
    context_payload = {
        "schema_version": "gsi.context-snapshot/0.1",
        "generated_at": format_utc(now_dt),
        "mode": db_mode,
        "simulated": mode == db.MODE_SIMULATED,
        "excluded_from_score": True,
        "context": dashboard.get("context"),
    }
    _write(out_dir / "context_snapshot.json", json.dumps(context_payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["context_snapshot.json"] = out_dir / "context_snapshot.json"

    manifest_entries = []
    for name, path in files.items():
        raw = path.read_bytes()
        manifest_entries.append({"file": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    manifest = {
        "schema_version": "gsi.export-manifest/0.1",
        "generated_at": format_utc(now_dt),
        "mode": db_mode,
        "simulated": mode == db.MODE_SIMULATED,
        "out_dir": str(out_dir),
        "row_count": len(rows),
        "files": manifest_entries,
    }
    if mode == db.MODE_SIMULATED:
        manifest["warning"] = "SIMULATED DATA — synthetic demonstration only."
    _write(out_dir / "export_manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    files["export_manifest.json"] = out_dir / "export_manifest.json"
    return {
        "out_dir": str(out_dir),
        "files": [p.name for p in files.values()],
        "rows": len(rows),
        "mode": db_mode,
        "simulated": mode == db.MODE_SIMULATED,
        "evidence": evidence,
    }
