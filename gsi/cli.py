"""Command-line interface for the GSI Step 0A prototype.

Subcommands:
  run          serve the dashboard (live collector by default; --simulated for demo)
  collect      poll Gold-API once (or N times) and rebuild the live store
  import-raw   import seed/raw poll JSONL cycles into the live store, idempotently
  rebuild      recompute snapshots and forward outcomes from stored raw cycles
  evidence     print/refresh exploratory forward-outcome evidence
  export       write CSV/JSON exports under exports/live or exports/simulated
  simulate     generate the isolated, clearly labelled synthetic demo database
  status       show store, config and latest-score status

All data paths are resolved relative to --root (the project directory).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import APP_NAME, __version__, archive, collector, context as context_mod, db, export as export_mod, pipeline, providers, simulate as simulate_mod
from .config import ConfigError, load_configs
from .dashboard import build_dashboard
from .evidence import compute_evidence, render_evidence_markdown
from .timeutil import format_utc, next_poll_slot, now_utc, parse_utc

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False))


def _resolve_root(value: str | None) -> Path:
    root = Path(value).expanduser() if value else DEFAULT_ROOT
    root = root.resolve()
    if not (root / "configs").is_dir():
        raise ConfigError(f"project root {root} has no configs/ directory; pass --root or run from the project")
    return root


def _resolve_path(root: Path, value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else (root / p)


def _mode_label(mode: str) -> str:
    return db.data_mode_for(mode)


def _open_mode_db(root: Path, mode: str, must_exist: bool = True):
    paths = db.paths_for_mode(root, mode)
    if must_exist and not paths["db"].exists():
        hint = (
            "python run.py import-raw  (or python run.py collect)"
            if mode == db.MODE_LIVE
            else "python run.py simulate"
        )
        raise FileNotFoundError(
            f"{_mode_label(mode)} database not initialized at {paths['db']}; run `{hint}` first"
        )
    return db.connect(paths["db"], mode=mode), paths


def _config_brief(configs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "config_id": c["config_id"],
            "model_id": c["model_id"],
            "model_version": c["model_version"],
            "display_name": c["display_name"],
            "config_sha256": c["_sha256"],
        }
        for c in configs
    ]


def _mode_summary(root: Path, configs: list[dict[str, Any]], mode: str, now_dt) -> dict[str, Any]:
    paths = db.paths_for_mode(root, mode)
    out: dict[str, Any] = {
        "mode": db.data_mode_for(mode),
        "db_path": str(paths["db"]),
        "initialized": bool(paths["db"].exists()),
    }
    if not paths["db"].exists():
        return out
    conn = db.connect(paths["db"], mode=mode)
    try:
        out["database"] = db.database_summary(conn)
        out["meta"] = {
            k: db.get_meta(conn, k)
            for k in (
                "last_collect_utc", "last_rebuild_utc", "collector_source", "simulation_seed",
                "simulation_end_utc", "simulation_minutes", "generation_note",
            )
            if db.get_meta(conn, k) is not None
        }
        dashboard = build_dashboard(conn, configs, mode, now=now_dt, include_context=False)
        out["headline_status"] = dashboard.get("headline_status")
        out["headline_model_id"] = dashboard.get("headline_model_id")
        out["cycles"] = dashboard.get("cycles")
        out["models"] = [
            {
                "config_id": m["config_id"],
                "model_id": m["model_id"],
                "display_name": m["display_name"],
                "latest_as_of": (m.get("latest") or {}).get("as_of"),
                "raw_gsi": (m.get("latest") or {}).get("raw_gsi"),
                "smoothed_gsi": (m.get("latest") or {}).get("smoothed_gsi"),
                "raw_direction": (m.get("latest") or {}).get("raw_direction"),
                "smoothed_direction": (m.get("latest") or {}).get("smoothed_direction"),
                "display_status": (m.get("latest_status") or {}).get("display_status"),
                "display_explanation": (m.get("latest_status") or {}).get("explanation"),
                "subscription": None,
                "observation_count": m.get("observation_count"),
                "scored_count": m.get("scored_count"),
                "suppressed_count": m.get("suppressed_count"),
                "suppression_reasons": [
                    {"code": r.get("code"), "factor_id": r.get("factor_id"), "detail": r.get("detail")}
                    for r in ((m.get("latest") or {}).get("suppression_reasons") or [])
                ][:8],
            }
            for m in dashboard.get("models", [])
        ]
    finally:
        conn.close()
    return out


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def cmd_status(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    now_dt = now_utc()
    live = _mode_summary(root, configs, db.MODE_LIVE, now_dt)
    simulated_path = db.paths_for_mode(root, db.MODE_SIMULATED)["db"]
    simulated_summary = None
    if simulated_path.exists():
        simulated_summary = _mode_summary(root, configs, db.MODE_SIMULATED, now_dt)
    payload = {
        "app": APP_NAME,
        "version": __version__,
        "generated_at": format_utc(now_dt),
        "configs": _config_brief(configs),
        "live": live,
        "export_dirs": {
            "live": str(db.paths_for_mode(root, db.MODE_LIVE)["exports"]),
            "simulated": str(db.paths_for_mode(root, db.MODE_SIMULATED)["exports"]),
        },
        "simulated_database_present": simulated_path.exists(),
    }
    if simulated_summary is not None:
        payload["simulated"] = simulated_summary

    if args.json:
        _print_json(payload)
        return 0

    print(f"{APP_NAME} v{__version__}  |  {format_utc(now_dt)}")
    print(f"Project root: {root}")
    print("")
    print("Configs:")
    for c in configs:
        print(f"  - {c['config_id']}  sha256={c['_sha256'][:16]}…  ({c['display_name']})")
    print("")

    def show_mode(label: str, summary: dict[str, Any]) -> None:
        print(f"[{label}]")
        if not summary.get("initialized"):
            print(f"  not initialized: {summary['db_path']}")
            return
        database = summary["database"]
        print(f"  db: {summary['db_path']}")
        print(
            f"  cycles: {database['cycles']}  first={database.get('first_cycle_utc')}  "
            f"last={database.get('last_cycle_utc')}"
        )
        print(
            f"  snapshots: {database['snapshots']}  evaluated: {database['evaluated_snapshots']}  "
            f"mode_label: {database.get('mode')}"
        )
        meta = summary.get("meta") or {}
        if meta.get("last_collect_utc"):
            print(f"  last collect attempt (UTC): {meta['last_collect_utc']}")
        if meta.get("simulation_seed"):
            print(
                f"  synthetic: seed={meta.get('simulation_seed')} minutes={meta.get('simulation_minutes')} "
                f"end={meta.get('simulation_end_utc')}  (SIMULATED — not real market observations)"
            )
        headline = summary.get("headline_status") or {}
        print(f"  headline: {headline.get('display_status')} — {headline.get('explanation')}")
        for m in summary.get("models", []):
            raw = m.get("raw_gsi")
            smooth = m.get("smoothed_gsi")
            raw_txt = f"{raw:.2f}" if raw is not None else "—"
            smooth_txt = f"{smooth:.2f}" if smooth is not None else "—"
            print(
                f"    {m['display_name']}: smoothed={smooth_txt} raw={raw_txt} "
                f"status={m['display_status']} as_of={m.get('latest_as_of')} "
                f"scored={m.get('scored_count')}/{m.get('observation_count')}"
            )
            if m["display_status"] in ("UNAVAILABLE", "STALE") and m.get("suppression_reasons"):
                r = m["suppression_reasons"][0]
                prefix = f"{r.get('factor_id')}: " if r.get("factor_id") else ""
                print(f"      first blocker: {prefix}{r.get('code')} — {r.get('detail')}")
        print("")

    show_mode("LIVE (real observations)", live)
    if simulated_summary is not None:
        show_mode("SIMULATED (synthetic demonstration — never mixed with live)", simulated_summary)
    else:
        print("[SIMULATED]")
        print("  no simulated database generated (run `python run.py simulate` to create the isolated demo)")
        print("")
    return 0


def cmd_import_raw(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    path = _resolve_path(root, args.path, root / "runtime" / "raw_polls.jsonl")
    if not path.is_file():
        raise FileNotFoundError(f"raw poll file not found: {path}")
    conn, paths = _open_mode_db(root, db.MODE_LIVE, must_exist=False)
    try:
        inserted = duplicates = invalid = rejected_simulated = 0
        errors: list[dict[str, Any]] = []
        now_text = format_utc(now_utc())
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
                if not isinstance(cycle, dict):
                    invalid += 1
                    errors.append({"line": lineno, "error": "cycle is not a JSON object"})
                    continue
                if cycle.get("simulated") or any(
                    isinstance(v, dict) and (v.get("simulated") or (isinstance(v.get("payload"), dict) and v["payload"].get("simulated")))
                    for v in (cycle.get("endpoints") or {}).values()
                ):
                    rejected_simulated += 1
                    errors.append({"line": lineno, "error": "rejected simulated cycle: cannot import into live store"})
                    continue
                try:
                    _, was_inserted = db.insert_raw_cycle(conn, cycle, source="raw-jsonl-import", ingested_at=now_text)
                except ValueError as exc:
                    invalid += 1
                    errors.append({"line": lineno, "error": str(exc)})
                    continue
                if was_inserted:
                    inserted += 1
                else:
                    duplicates += 1
        conn.commit()
        db.set_meta(conn, "last_import_utc", now_text)
        db.set_meta(conn, "last_import_path", str(path))
        conn.commit()
        rebuild_summary = None
        now_dt = now_utc()
        if not args.no_rebuild:
            rebuild_summary = pipeline.rebuild_state(conn, configs, now=now_dt)
            db.set_meta(conn, "last_rebuild_utc", format_utc(now_dt))
            conn.commit()
        archive_summary = archive.sync_archives(
            root, conn, configs, db.MODE_LIVE, now=now_dt, resolve=bool(args.no_rebuild), check_finalized=True
        )
        summary = {
            "path": str(path),
            "inserted": inserted,
            "duplicates": duplicates,
            "invalid": invalid,
            "rejected_simulated": rejected_simulated,
            "errors": errors[:25],
            "database": str(paths["db"]),
            "rebuild": rebuild_summary,
            "archive": archive_summary,
        }
    finally:
        conn.close()
    if args.json:
        _print_json(summary)
    else:
        print(f"Imported raw poll cycles from {path}")
        print(
            f"  inserted={inserted} duplicates={duplicates} invalid={invalid} "
            f"rejected_simulated={rejected_simulated}"
        )
        if errors:
            print("  first errors:")
            for e in errors[:5]:
                print(f"    line {e.get('line')}: {e.get('error')}")
        if rebuild_summary:
            r = rebuild_summary
            print(
                f"  rebuilt: cycles={r['cycles']} snapshots={r['snapshots_written']} "
                f"evaluated={r['valid_snapshots']} outcomes={r['outcomes']}"
            )
            if r.get("snapshots_written", 0) == 0:
                print("  note: no cycles stored yet; snapshots rebuild once cycles exist")
        a = summary.get("archive") or {}
        print(
            f"  archive: dates={len(a.get('dates', []))} written={a.get('written', 0)} "
            f"unchanged={a.get('unchanged', 0)} revisions={a.get('revisions', 0)}"
        )
    return 0


def cmd_collect(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    results: list[dict[str, Any]] = []
    for i in range(args.cycles):
        if i > 0 or args.wait_slot:
            now_dt = now_utc()
            slot = next_poll_slot(now_dt, lead_seconds=4.0)
            wait = max(0.0, (slot - now_dt).total_seconds())
            if wait > 0:
                print(f"waiting {wait:.1f}s for UTC poll slot {format_utc(slot)}", flush=True)
                time.sleep(wait)
        if args.dry_run:
            cycle = providers.fetch_cycle()
            ok = sum(1 for v in cycle["endpoints"].values() if v.get("ok"))
            summary = {"dry_run": True, "completed_at": cycle["cycle_completed_at"], "endpoints_ok": ok}
        else:
            summary = collector.collect_once(root, configs)
            if args.json:
                results.append(summary)
                continue
            print(
                f"poll {summary['completed_at']} | endpoints {summary['endpoints_ok']}/{summary['endpoints_total']} | "
                f"{'inserted' if summary['inserted'] else 'duplicate'} | row {summary['row_id']} | "
                f"valid snapshots {summary['rebuild']['valid_snapshots']} | outcomes {summary['rebuild']['outcomes']}"
            )
            continue
        results.append(summary)
        if not args.json:
            print(f"dry-run poll {summary['completed_at']} | endpoints {summary['endpoints_ok']}/{summary['endpoints_total']} (nothing stored)")
    if args.json:
        _print_json(results if len(results) != 1 else results[0])
    return 0


def cmd_rebuild(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    mode = db.MODE_SIMULATED if args.simulated else db.MODE_LIVE
    conn, paths = _open_mode_db(root, mode, must_exist=True)
    try:
        now_dt = now_utc()
        summary = pipeline.rebuild_state(conn, configs, now=now_dt)
        db.set_meta(conn, "last_rebuild_utc", format_utc(now_dt))
        conn.commit()
        archive_summary = archive.sync_archives(
            root, conn, configs, mode, now=now_dt, resolve=False, check_finalized=True
        )
        payload = {
            "mode": _mode_label(mode),
            "db": str(paths["db"]),
            "rebuilt_at": format_utc(now_dt),
            **summary,
            "archive": archive_summary,
        }
    finally:
        conn.close()
    if args.json:
        _print_json(payload)
    else:
        print(f"Rebuilt {payload['mode']} store from raw cycles: {payload['db']}")
        print(
            f"  cycles={payload['cycles']} snapshots={payload['snapshots_written']} "
            f"evaluated={payload['valid_snapshots']} outcomes={payload['outcomes']}"
        )
        a = payload.get("archive") or {}
        print(
            f"  archive: dates={len(a.get('dates', []))} written={a.get('written', 0)} "
            f"unchanged={a.get('unchanged', 0)} revisions={a.get('revisions', 0)}"
        )
    return 0


def cmd_evidence(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    mode = db.MODE_SIMULATED if args.simulated else db.MODE_LIVE
    conn, paths = _open_mode_db(root, mode, must_exist=True)
    try:
        now_dt = parse_utc(args.now) if args.now else now_utc()
        evidence = compute_evidence(conn, configs, now=now_dt, resolve=True)
    finally:
        conn.close()
    if args.markdown:
        md_path = _resolve_path(root, args.markdown, root / "reports" / "evidence_latest.md")
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_evidence_markdown(evidence), encoding="utf-8", newline="\n")
        evidence["_markdown_path"] = str(md_path)
    if args.json:
        payload = dict(evidence)
        payload.pop("_markdown_path", None)
        _print_json(payload)
        return 0
    if evidence.get("simulated"):
        print("SIMULATED DATA — synthetic demonstration only; not evidence about real markets.")
    print(f"Exploratory evidence generated {evidence['generated_at']} | mode={evidence['mode']}")
    for w in evidence["warnings"]:
        print(f"  ! {w}")
    for cid, model in evidence["models"].items():
        print("")
        print(f"{model['display_name']} ({cid})")
        print("  horizon  scored  resolved  pending  unresolved  dirN  agree   spearman  mean_fwd")
        for h in evidence["policy"]["horizons_minutes"]:
            s = model["horizons"][str(h)]
            agree = f"{s['directional_agreement'] * 100:.1f}%" if s["directional_agreement"] is not None else "—"
            rho = f"{s['spearman']:.3f}" if s["spearman"] is not None else "—"
            mean = f"{s['mean_forward_return'] * 100:.3f}%" if s["mean_forward_return"] is not None else "—"
            print(
                f"  {h:>4}m  {s['scored_n']:>7} {s['resolved_n']:>9} {s['pending_n']:>8} {s['unresolved_n']:>11} "
                f"{s['directional_n']:>5} {agree:>7} {rho:>10} {mean:>9}"
            )
    if args.markdown:
        print("")
        print(f"Markdown evidence written to {evidence['_markdown_path']}")
    return 0


def cmd_export(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    mode = db.MODE_SIMULATED if args.simulated else db.MODE_LIVE
    conn, paths = _open_mode_db(root, mode, must_exist=True)
    try:
        default_out = root / "exports" / ("simulated" if mode == db.MODE_SIMULATED else "live")
        out_dir = _resolve_path(root, args.out_dir, default_out)
        other_mode = db.MODE_LIVE if mode == db.MODE_SIMULATED else db.MODE_SIMULATED
        other_dir = (root / "exports" / ("live" if other_mode == db.MODE_LIVE else "simulated")).resolve()
        if out_dir.resolve() == other_dir:
            raise ValueError(
                f"refusing to write {_mode_label(mode)} exports into the {_mode_label(other_mode)} export directory {other_dir}"
            )
        now_dt = now_utc()
        summary = export_mod.export_to_dir(
            out_dir,
            conn,
            configs,
            mode,
            now_dt=now_dt,
            include_context=not args.no_context,
        )
        archive_sync = archive.sync_archives(
            root, conn, configs, mode, now=now_dt, resolve=False, check_finalized=True
        )
    finally:
        conn.close()
    if args.json:
        payload = {k: v for k, v in summary.items() if k != "evidence"}
        payload["archive"] = archive_sync
        _print_json(payload)
    else:
        if mode == db.MODE_SIMULATED:
            print("SIMULATED DATA — synthetic demonstration only; exports written to the simulated directory.")
        print(f"Exported {summary['rows']} history rows from {summary['mode']} store to {summary['out_dir']}")
        for name in summary["files"]:
            print(f"  - {name}")
        print(
            f"  archive: dates={len(archive_sync.get('dates', []))} written={archive_sync.get('written', 0)} "
            f"unchanged={archive_sync.get('unchanged', 0)} revisions={archive_sync.get('revisions', 0)}"
        )
    return 0


def cmd_simulate(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    end_dt = parse_utc(args.end) if args.end else now_utc()
    result = simulate_mod.create_simulated_database(
        root, configs, end=end_dt, minutes=args.minutes, seed=args.seed, now=now_utc()
    )
    if args.export:
        paths = db.paths_for_mode(root, db.MODE_SIMULATED)
        out_dir = paths["exports"]
        conn, _ = _open_mode_db(root, db.MODE_SIMULATED, must_exist=True)
        try:
            export_summary = export_mod.export_to_dir(
                out_dir, conn, configs, db.MODE_SIMULATED, now_dt=now_utc(), include_context=False
            )
        finally:
            conn.close()
        result["export"] = {k: v for k, v in export_summary.items() if k != "evidence"}
    if args.json:
        _print_json(result)
    else:
        print(result["warning"])
        print(f"Generated isolated simulated store: {result['db']}")
        print(
            f"  seed={result['seed']} minutes={result['minutes']} cycles={result['cycles']} "
            f"start={result['start_utc']} end={result['end_utc']}"
        )
        rebuild = result.get("rebuild") or {}
        print(
            f"  snapshots={rebuild.get('snapshots_written')} evaluated={rebuild.get('valid_snapshots')} "
            f"outcomes={rebuild.get('outcomes')}"
        )
        if result.get("export"):
            print(f"  exports written to {result['export']['out_dir']}")
        print("  The live database at runtime/live.sqlite3 was not touched.")
    return 0


def cmd_archive(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    mode = db.MODE_SIMULATED if args.simulated else db.MODE_LIVE
    now_dt = parse_utc(args.now) if args.now else now_utc()
    if args.verify:
        base = archive.archive_paths(root, mode)["base"]
        dates = [archive.validate_date(args.date)] if args.date else [
            p.name for p in sorted(base.iterdir(), reverse=True)
            if p.is_dir() and not p.name.startswith("_") and len(p.name) == 10 and p.name[4] == "-" and p.name[7] == "-"
        ] if base.is_dir() else []
        results = []
        for d in dates:
            ver = archive.verify_archive(archive.archive_day_dir(root, mode, d), expected_date=d)
            results.append({
                "archive_date": d,
                "ok": ver["ok"],
                "lifecycle_status": ver["lifecycle_status"],
                "errors": ver["errors"],
            })
        payload = {
            "mode": _mode_label(mode),
            "simulated": mode == db.MODE_SIMULATED,
            "verified_at": format_utc(now_dt),
            "all_ok": all(r["ok"] for r in results),
            "results": results,
        }
        if args.json:
            _print_json(payload)
        else:
            for r in results:
                mark = "OK" if r["ok"] else "INTEGRITY_ERROR"
                print(f"{r['archive_date']}: {mark} ({r['lifecycle_status']})")
                for e in r["errors"][:5]:
                    print(f"  - {e}")
            if not results:
                print("No daily archives found.")
        return 0 if payload["all_ok"] else 1
    conn, paths = _open_mode_db(root, mode, must_exist=True)
    try:
        if args.regenerate:
            if not args.date:
                raise ValueError("--regenerate requires --date YYYY-MM-DD")
            if not getattr(args, "reason", None):
                raise ValueError("--regenerate requires --reason '...' (explicit provenance)")
            payload = archive.regenerate_day(
                root,
                conn,
                configs,
                mode,
                archive.validate_date(args.date),
                now=now_dt,
                reason=args.reason,
            )
            payload["mode"] = _mode_label(mode)
            if args.json:
                _print_json(payload)
            else:
                print(f"Regenerated {payload['mode']} archive for {payload['archive_date']} ({payload['status']})")
                print(f"  dir={payload['archive_dir']}")
                print(f"  records={sum(payload['record_counts'].values())}")
        else:
            dates = [archive.validate_date(args.date)] if args.date else None
            payload = archive.sync_archives(
                root, conn, configs, mode, now=now_dt, dates=dates, resolve=True, check_finalized=True
            )
            if args.json:
                _print_json(payload)
            else:
                if mode == db.MODE_SIMULATED:
                    print("SIMULATED DATA — simulated daily archives live under data/simulated/daily only.")
                print(f"Daily archives ({payload['mode']}): {len(payload['dates'])} date(s) at {payload['synced_at']}")
                for r in payload["results"]:
                    extra = ""
                    if r.get("revision_recorded"):
                        extra = f" revision={r['revision']['revision_id']}"
                    elif r.get("wrote"):
                        extra = " written"
                    else:
                        extra = " unchanged" if not r.get("skipped") else f" skipped ({r['skipped']})"
                    print(f"  {r['archive_date']}: {r['status']}{extra}")
                print(
                    f"  written={payload['written']} unchanged={payload['unchanged']} "
                    f"revisions={payload['revisions']} integrity_errors={payload['integrity_errors']}"
                )
    finally:
        conn.close()
    return 0 if payload.get("integrity_errors", 0) == 0 else 1


def cmd_run(args: argparse.Namespace, root: Path, configs: list[dict[str, Any]]) -> int:
    import threading

    from .server import create_server

    mode = db.MODE_SIMULATED if args.simulated else db.MODE_LIVE
    paths = db.paths_for_mode(root, mode)
    generated_sim_now = False
    if mode == db.MODE_SIMULATED:
        if args.regenerate_simulated or not paths["db"].exists():
            print("SIMULATED DATA — generating the isolated synthetic demonstration store (explicit --simulated mode).", flush=True)
            simulate_mod.create_simulated_database(root, configs, end=now_utc(), minutes=args.simulate_minutes, seed=args.simulate_seed)
            generated_sim_now = True
    else:
        # Validate / initialize live DB and keep the mode label intact.
        conn = db.connect(paths["db"], mode=db.MODE_LIVE)
        conn.close()

    # Catch up daily archives on startup (writes/finalizes old UTC days) using
    # the explicit write path before the read-only server starts.
    try:
        sync_conn = db.connect(paths["db"], mode=mode)
        try:
            archive.sync_archives(root, sync_conn, configs, mode, now=now_utc(), resolve=True, check_finalized=True)
        finally:
            sync_conn.close()
    except Exception as exc:  # noqa: BLE001 - keep serving even if archive catch-up fails
        print(f"Archive startup sync skipped: {type(exc).__name__}: {exc}", flush=True)

    # Preload the read cache so the first browser request is fast; any later
    # write (collector poll or CLI rebuild) invalidates it via the WAL signature.
    try:
        warm_conn = db.connect(paths["db"], mode=mode)
        try:
            db.warm_read_cache(warm_conn, [c["config_id"] for c in configs])
        finally:
            warm_conn.close()
    except Exception as exc:  # noqa: BLE001 - warm-up is only a performance aid
        print(f"Cache warm-up skipped: {type(exc).__name__}: {exc}", flush=True)

    server = create_server(root, mode, host=args.host, port=args.port)
    bound_host, bound_port = server.server_address[0], server.server_address[1]
    url = f"http://{bound_host}:{bound_port}/"

    stop_event = threading.Event()
    thread: threading.Thread | None = None

    print(f"{APP_NAME} v{__version__}", flush=True)
    if mode == db.MODE_SIMULATED:
        print("SIMULATED DATA — synthetic demonstration fixture only; not real market observations.", flush=True)
        print("Dashboard banner is persistent; exports go to exports/simulated only.", flush=True)
    else:
        print("LIVE mode — real observations from Gold-API.com; simulated fallback is never used.", flush=True)
        if args.no_collector:
            print("Collector disabled (--no-collector); serving stored observations only.", flush=True)
        else:
            thread = threading.Thread(
                target=collector.collector_loop,
                args=(root, configs, stop_event),
                name="gsi-collector",
                daemon=True,
            )
            thread.start()
            print(f"Collector started: polls 8 Gold-API endpoints at :15 and :45 UTC, state in {paths['db']}", flush=True)
    print(f"Serving dashboard at {url}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nShutting down…", flush=True)
    finally:
        stop_event.set()
        if thread is not None:
            thread.join(timeout=8.0)
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description=f"{APP_NAME} — browser-based intraday GSI feasibility prototype (real free data; research only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_root(p: argparse.ArgumentParser) -> None:
        p.add_argument("--root", default=None, help="project root (default: directory containing run.py)")

    def add_sim_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument("--simulated", action="store_true", help="operate on the isolated SIMULATED database (never the live store)")

    # status
    p_status = sub.add_parser("status", help="show store/config/latest-score status")
    add_root(p_status)
    p_status.add_argument("--json", action="store_true", help="print machine-readable JSON")
    p_status.set_defaults(func=cmd_status)

    # import-raw
    p_import = sub.add_parser("import-raw", help="import raw poll JSONL cycles into the live store")
    add_root(p_import)
    p_import.add_argument("--path", default=None, help="raw JSONL path (default: runtime/raw_polls.jsonl)")
    p_import.add_argument("--no-rebuild", action="store_true", help="only import; do not recompute snapshots")
    p_import.add_argument("--json", action="store_true")
    p_import.set_defaults(func=cmd_import_raw)

    # collect
    p_collect = sub.add_parser("collect", help="poll Gold-API and rebuild the live store")
    add_root(p_collect)
    p_collect.add_argument("--cycles", type=int, default=1, help="number of poll cycles (default 1)")
    p_collect.add_argument("--wait-slot", action="store_true", help="wait for the next :15/:45 UTC slot before polling")
    p_collect.add_argument("--dry-run", action="store_true", help="fetch once and report without storing")
    p_collect.add_argument("--json", action="store_true")
    p_collect.set_defaults(func=cmd_collect)

    # rebuild
    p_rebuild = sub.add_parser("rebuild", help="recompute snapshots and outcomes from stored raw cycles")
    add_root(p_rebuild)
    add_sim_flag(p_rebuild)
    p_rebuild.add_argument("--json", action="store_true")
    p_rebuild.set_defaults(func=cmd_rebuild)

    # evidence
    p_evidence = sub.add_parser("evidence", help="compute exploratory forward-outcome evidence")
    add_root(p_evidence)
    add_sim_flag(p_evidence)
    p_evidence.add_argument("--now", default=None, help="evaluation cutoff UTC ISO time (default: now)")
    p_evidence.add_argument("--markdown", default=None, help="also write markdown summary to this path")
    p_evidence.add_argument("--json", action="store_true")
    p_evidence.set_defaults(func=cmd_evidence)

    # export
    p_export = sub.add_parser("export", help="write CSV/JSON exports")
    add_root(p_export)
    add_sim_flag(p_export)
    p_export.add_argument("--out-dir", default=None, help="export directory (default: exports/live or exports/simulated)")
    p_export.add_argument("--no-context", action="store_true", help="skip live context fetches in dashboard export")
    p_export.add_argument("--json", action="store_true")
    p_export.set_defaults(func=cmd_export)

    # archive
    p_archive = sub.add_parser("archive", help="write, verify or regenerate permanent daily archives")
    add_root(p_archive)
    add_sim_flag(p_archive)
    p_archive.add_argument("--date", default=None, help="UTC archive date YYYY-MM-DD (default: all dates in the store)")
    p_archive.add_argument("--verify", action="store_true", help="verify checksums and manifest without writing")
    p_archive.add_argument("--regenerate", action="store_true", help="rebuild one archive day from SQLite (requires --date and --reason; audited)")
    p_archive.add_argument("--reason", default=None, help="explicit provenance reason required with --regenerate")
    p_archive.add_argument("--now", default=None, help="evaluation cutoff UTC ISO time (default: now)")
    p_archive.add_argument("--json", action="store_true")
    p_archive.set_defaults(func=cmd_archive)

    # simulate
    p_sim = sub.add_parser("simulate", help="generate the isolated, labelled synthetic demo database")
    add_root(p_sim)
    p_sim.add_argument("--minutes", type=int, default=simulate_mod.SIM_DEFAULT_MINUTES)
    p_sim.add_argument("--seed", type=int, default=simulate_mod.SIM_DEFAULT_SEED)
    p_sim.add_argument("--end", default=None, help="synthetic end time UTC ISO (default: now, aligned to 30s)")
    p_sim.add_argument("--export", action="store_true", help="also write simulated exports")
    p_sim.add_argument("--json", action="store_true")
    p_sim.set_defaults(func=cmd_simulate)

    # run
    p_run = sub.add_parser("run", help="serve dashboard (live by default; --simulated for demo)")
    add_root(p_run)
    add_sim_flag(p_run)
    p_run.add_argument("--host", default=DEFAULT_HOST)
    p_run.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_run.add_argument("--no-collector", action="store_true", help="live mode: do not start the background collector")
    p_run.add_argument("--regenerate-simulated", action="store_true", help="simulated mode: regenerate synthetic data before serving")
    p_run.add_argument("--simulate-minutes", type=int, default=simulate_mod.SIM_DEFAULT_MINUTES)
    p_run.add_argument("--simulate-seed", type=int, default=simulate_mod.SIM_DEFAULT_SEED)
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        root = _resolve_root(args.root)
        configs = load_configs(root / "configs")
        if args.command == "collect" and args.cycles < 1:
            raise ValueError("--cycles must be >= 1")
        if args.command == "simulate" and args.minutes < 80:
            raise ValueError("--minutes must be >= 80 to clear the 60m+baseline warm-up")
        return int(args.func(args, root, configs))
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except (ConfigError, db.ModeMismatchError, archive.ArchiveIntegrityError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
