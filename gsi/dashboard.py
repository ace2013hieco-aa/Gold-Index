"""Assemble dashboard, history and snapshot API payloads from the database."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from . import context as context_mod
from . import db
from .config import ASSET_DEFINITIONS, public_config
from .engine import warmup_diagnostics
from .providers import ENDPOINTS, ENDPOINT_LABELS, SYNTHETIC_USD_DISCLOSURE, fx_pairs_from_per_usd, synthetic_usd_index
from .timeutil import format_utc, is_future_beyond_tolerance, now_utc, parse_utc, session_info

STALE_REASON_CODES = {
    "stale_source", "source_skew", "required_set_skew_exceeded",
    "required_set_stale_source", "future_source_timestamp",
    "anchor_stale_source", "anchor_source_skew",
    "anchor_future_source_timestamp",
}

LIMITATIONS = [
    "Research prototype for feasibility testing only — not GSI v1.0, not a probability, and not investment advice.",
    "Live data come from Gold-API.com, a free aggregator of unnamed upstream providers with ~30-second updates; it is not exchange-level or consolidated-tape data.",
    "The USD factor uses the official ICE USDX formula applied to six live Gold-API FX rates. It is a synthetic USD basket — not the official ICE DXY.",
    "Only three live factors are active: gold momentum (60%), synthetic USD basket with inverse sign (25%) and silver confirmation (15%). Order flow, live Treasury yields and safe-haven/equity-volatility factors are excluded for lack of a verified permitted free source.",
    "Daily Treasury yields and Frankfurter/ECB reference rates are context only and never enter the live score. BLS CPI/NFP dates are UNAVAILABLE because BLS returned HTTP 403 and access controls were not bypassed.",
    "Baseline dispersion uses overlapping 30-second observations; samples are serially dependent. 30 prior baseline samples pooled across sessions is a descriptive normalization window, not statistical confidence.",
    "Scores are suppressed whenever a required factor or quality check fails. There is no neutral imputation, forward-fill, stale-score carry-forward as live, or automatic live weight redistribution.",
    "Forward outcomes are resolved only from stored future ticks at or after target (90-second tolerance) and remain unresolved across gaps. Evidence is exploratory, tiny-N, single-session and non-independent.",
    "Session buckets are coarse U.S.-Eastern time-of-day labels without an exchange holiday calendar. There is no holiday handling, no COMEX maintenance-break handling beyond weekend close, and no order-book context.",
    "Live history is accumulated only from the start of this Step 0A run because minute-level provider history requires a key/premium tier. No pre-run intraday history was seeded.",
]


def _series_or_empty() -> dict[str, Any]:
    return {"gold": [], "models": {}}


def market_payload(normalized_cycle: dict[str, Any] | None, now_dt: datetime) -> dict[str, Any] | None:
    if normalized_cycle is None:
        return None
    cycle = normalized_cycle
    ts = cycle["ts"]
    assets = cycle["assets"]
    endpoints = cycle["endpoints"]

    def asset_brief(asset: str) -> dict[str, Any] | None:
        obs = assets.get(asset)
        if not obs:
            return None
        out = {
            "asset": asset,
            "label": obs["label"],
            "value": obs["value"],
            "source_ts": obs["source_ts_iso"],
            "source_age_seconds": obs["source_age_seconds"],
            "skew_seconds": obs["skew_seconds"],
            "endpoints": obs["endpoints"],
            "note": obs.get("note"),
        }
        if asset == "synthetic_usd_index":
            out["fx_per_usd"] = obs.get("fx_per_usd")
            out["fx_pairs"] = fx_pairs_from_per_usd(obs["fx_per_usd"]) if obs.get("fx_per_usd") else None
        return out

    fx: dict[str, Any] = {}
    pair_labels = {
        "eur_per_usd": ("EURUSD", True), "gbp_per_usd": ("GBPUSD", True),
        "jpy_per_usd": ("USDJPY", False), "cad_per_usd": ("USDCAD", False),
        "chf_per_usd": ("USDCHF", False), "sek_per_usd": ("USDSEK", False),
    }
    for key, (pair, invert) in pair_labels.items():
        ep = endpoints[key]
        val = ep.get("value")
        fx[key] = {
            "key": key,
            "label": ENDPOINT_LABELS[key],
            "pair": pair,
            "ok": bool(ep.get("ok")),
            "value_per_usd": val,
            "pair_value": (1.0 / val) if (ep.get("ok") and invert and val) else val,
            "source_ts": ep.get("source_ts_iso"),
            "age_seconds": ep.get("age_seconds"),
            "error": ep.get("error"),
        }
    endpoint_list = []
    for key in ENDPOINTS:
        ep = endpoints[key]
        endpoint_list.append(
            {
                "key": key,
                "label": ENDPOINT_LABELS[key],
                "ok": bool(ep.get("ok")),
                "source_ts": ep.get("source_ts_iso"),
                "age_seconds": ep.get("age_seconds"),
                "error": ep.get("error"),
            }
        )
    return {
        "as_of": cycle["as_of"],
        "snapshot_age_seconds": max(0.0, (now_dt - ts).total_seconds()),
        "session": session_info(ts),
        "gold": asset_brief("gold_usd"),
        "silver": asset_brief("silver_usd"),
        "synthetic_usd_index": asset_brief("synthetic_usd_index"),
        "synthetic_usd_disclosure": SYNTHETIC_USD_DISCLOSURE,
        "fx": fx,
        "endpoints": endpoint_list,
        "all_known_endpoints_ok": cycle["all_known_endpoints_ok"],
    }


def display_status_for_snapshot(
    snapshot: dict[str, Any] | None,
    config: dict[str, Any],
    mode: str,
    now_dt: datetime,
) -> dict[str, Any]:
    """Read-time status annotation. Never presents stale or simulated data as live."""
    if mode == db.MODE_SIMULATED:
        if snapshot is None:
            return {"display_status": "SIMULATED", "data_provenance": "SIMULATED", "current": False,
                    "explanation": "Simulated mode: no synthetic observations have been generated."}
        return {
            "display_status": "SIMULATED",
            "data_provenance": "SIMULATED",
            "current": True,
            "explanation": "Simulated mode: synthetic fixture for software demonstration only; not real market data.",
        }
    if snapshot is None:
        return {
            "display_status": "UNAVAILABLE",
            "data_provenance": "LIVE",
            "current": False,
            "explanation": "No evaluated observation is available yet.",
        }
    as_of = parse_utc(snapshot["as_of"])
    if is_future_beyond_tolerance(as_of, now_dt):
        return {
            "display_status": "UNAVAILABLE",
            "data_provenance": "LIVE",
            "current": False,
            "explanation": (
                f"Snapshot timestamp {snapshot['as_of']} is in the future relative to server time "
                f"{format_utc(now_dt)}; future-dated observations are rejected rather than shown as live."
            ),
        }
    age_now = (now_dt - as_of).total_seconds()
    max_age = float(config["quality"]["max_source_age_seconds"])
    if snapshot.get("evaluated") and snapshot.get("smoothed_gsi") is not None:
        if age_now > max_age:
            return {
                "display_status": "STALE",
                "data_provenance": "LIVE",
                "current": False,
                "explanation": f"Latest stored evaluation is {age_now:.0f}s old (freshness limit {max_age:g}s). The recorded score is shown as stale history, not a live reading.",
            }
        return {
            "display_status": "LIVE",
            "data_provenance": "LIVE",
            "current": True,
            "explanation": f"Latest observation is {max(0.0, age_now):.0f}s old and all required inputs passed quality checks.",
        }
    codes = {r.get("code") for r in snapshot.get("suppression_reasons", [])}
    if codes & STALE_REASON_CODES:
        return {
            "display_status": "STALE",
            "data_provenance": "LIVE",
            "current": False,
            "explanation": "Score suppressed because source freshness, endpoint skew or quote quality checks failed.",
        }
    return {
        "display_status": "UNAVAILABLE",
        "data_provenance": "LIVE",
        "current": False,
        "explanation": "Score is UNAVAILABLE while causal history/baseline warms up or required inputs are missing.",
    }


def _gold_by_cycle(normalized: list[dict[str, Any]]) -> dict[int, float | None]:
    out: dict[int, float | None] = {}
    for cyc in normalized:
        g = cyc["assets"].get("gold_usd")
        out[cyc["cycle_id"]] = float(g["value"]) if g else None
    return out


def _suppression_codes(snap: dict[str, Any]) -> list[str]:
    codes: set[str] = set()
    for item in snap.get("suppression_reasons") or []:
        if isinstance(item, dict):
            code = item.get("code")
        else:
            code = None
        if code:
            codes.add(str(code))
    return sorted(codes)


def build_series(normalized: list[dict[str, Any]], snapshots: list[dict[str, Any]], configs: list[dict[str, Any]]) -> dict[str, Any]:
    gold_points = []
    for cyc in normalized:
        g = cyc["assets"].get("gold_usd")
        if g is not None:
            gold_points.append({"t": cyc["as_of"], "v": g["value"]})
    by_config: dict[str, list[dict[str, Any]]] = {cfg["config_id"]: [] for cfg in configs}
    for snap in sorted(snapshots, key=lambda s: (s["as_of"], int(s.get("_cycle_id") or 0))):
        if snap["config_id"] not in by_config:
            continue
        # Include suppressed points as null breaks so charts never imply that a
        # score existed while the model was suppressed. reason_codes lets the
        # chart tooltip explain why a point is missing without exposing full details.
        evaluated = bool(snap.get("evaluated"))
        by_config[snap["config_id"]].append(
            {
                "t": snap["as_of"],
                "raw": snap.get("raw_gsi"),
                "smoothed": snap.get("smoothed_gsi"),
                "evaluated": evaluated,
                "suppressed": bool(snap.get("suppressed")),
                "session": snap["session"]["name"],
                "reason_codes": [] if evaluated else _suppression_codes(snap),
            }
        )
    return {"gold": gold_points, "models": by_config}


def build_history_rows(conn, configs: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Flatten snapshots + outcomes into browser/export rows (newest first)."""
    now_dt = parse_utc(now) if now is not None else now_utc()
    cfg_by_id = {c["config_id"]: c for c in configs}
    config_ids = list(cfg_by_id.keys())
    db_mode = db.get_meta(conn, "mode") or db.DATA_MODE_LIVE
    is_sim = db_mode == db.DATA_MODE_SIMULATED
    normalized = db.load_normalized_cycles(conn)
    gold_map = _gold_by_cycle(normalized)
    snapshots = db.load_snapshots(conn, config_ids)
    outcomes = db.outcomes_by_key(conn, config_ids)
    horizons = sorted({int(h) for c in configs for h in c["evidence"]["horizons_minutes"]})
    rows: list[dict[str, Any]] = []
    # config order as supplied, newest first within config, then merge by time
    for snap in snapshots:
        if is_future_beyond_tolerance(snap["as_of"], now_dt):
            continue
        cfg = cfg_by_id.get(snap["config_id"])
        if not cfg:
            continue
        oc_out: dict[str, Any] = {}
        for h in horizons:
            oc = outcomes.get((snap["config_id"], int(snap["_cycle_id"]), h))
            if oc:
                oc_out[str(h)] = {
                    "resolution_status": oc["resolution_status"],
                    "target_ts": oc["target_ts"],
                    "resolved_ts": oc["resolved_ts"],
                    "forward_return": oc["forward_return"],
                    "outcome_direction": oc["outcome_direction"],
                    "prediction_direction": oc["prediction_direction"],
                    "directional_hit": oc["directional_hit"],
                    "resolution_reason": oc["resolution_reason"],
                    "entry_price": oc["entry_price"],
                    "exit_price": oc["exit_price"],
                }
            else:
                oc_out[str(h)] = None
        reasons = snap.get("suppression_reasons") or []
        summary_parts = []
        for r in reasons:
            prefix = f"{r.get('factor_id')}: " if r.get("factor_id") else ""
            summary_parts.append(f"{prefix}{r.get('code')} — {r.get('detail')}")
        reasons_text = "; ".join(summary_parts)
        rows.append(
            {
                "cycle_id": int(snap["_cycle_id"]),
                "as_of": snap["as_of"],
                "config_id": snap["config_id"],
                "model_id": snap["model_id"],
                "model_version": snap["model_version"],
                "display_name": snap["display_name"],
                "config_sha256": snap["config_sha256"],
                "provenance": "SIMULATED" if is_sim else "HISTORICAL",
                "data_mode": db_mode,
                "evaluation_status": "SCORED" if snap.get("_evaluated") else "SUPPRESSED",
                "raw_gsi": snap.get("raw_gsi"),
                "smoothed_gsi": snap.get("smoothed_gsi"),
                "session": snap["session"]["name"],
                "session_label": snap["session"]["label"],
                "low_liquidity": snap["session"]["low_liquidity"],
                "gold_price": gold_map.get(int(snap["_cycle_id"])),
                "quality_gate_ok": snap.get("quality", {}).get("quality_gate_ok"),
                "suppression_reasons": reasons,
                "suppression_summary": reasons_text,
                "outcomes": oc_out,
            }
        )
    config_order = {c["config_id"]: i for i, c in enumerate(configs)}
    rows.sort(key=lambda r: (r["as_of"], -config_order.get(r["config_id"], 0)), reverse=True)
    return rows


def _build_model_entry(
    cfg: dict[str, Any],
    snapshots_for_model: list[dict[str, Any]],
    mode: str,
    now_dt: datetime,
) -> dict[str, Any]:
    latest = snapshots_for_model[-1] if snapshots_for_model else None
    latest_full = None
    if latest is not None:
        latest_full = dict(latest)
        # Internal storage keys (leading underscore) stay out of public payloads.
        latest_full.pop("_cycle_id", None)
        latest_full.pop("_evaluated", None)
        latest_full["display"] = display_status_for_snapshot(latest, cfg, mode, now_dt)
        latest_full["warmup"] = warmup_diagnostics(latest)
    valid_count = sum(1 for s in snapshots_for_model if s.get("evaluated"))
    suppressed_count = len(snapshots_for_model) - valid_count
    return {
        "config": public_config(cfg),
        "config_id": cfg["config_id"],
        "model_id": cfg["model_id"],
        "model_version": cfg["model_version"],
        "display_name": cfg["display_name"],
        "short_name": cfg["short_name"],
        "role": cfg["role"],
        "description": cfg["description"],
        "latest": latest_full,
        "observation_count": len(snapshots_for_model),
        "scored_count": valid_count,
        "suppressed_count": suppressed_count,
        "latest_status": display_status_for_snapshot(latest, cfg, mode, now_dt) if latest else display_status_for_snapshot(None, cfg, mode, now_dt),
    }


def build_dashboard(
    conn,
    configs: list[dict[str, Any]],
    mode: str,
    now: datetime | None = None,
    context_fetchers: dict[str, Any] | None = None,
    include_context: bool = True,
    allow_context_fetch: bool = True,
) -> dict[str, Any]:
    now_dt = parse_utc(now) if now is not None else now_utc()
    cycles = db.load_cycles(conn)
    visible_cycles = [c for c in cycles if not is_future_beyond_tolerance(c["completed_at"], now_dt)]
    normalized = (
        [cyc for cyc in db.load_normalized_cycles(conn) if not is_future_beyond_tolerance(cyc["ts"], now_dt)]
        if visible_cycles
        else []
    )
    config_ids = [c["config_id"] for c in configs]
    snapshots = [
        s for s in db.load_snapshots(conn, config_ids)
        if not is_future_beyond_tolerance(s["as_of"], now_dt)
    ]
    # Ensure the DB was opened in the mode we think we are serving.
    db_mode = db.get_meta(conn, "mode") or db.data_mode_for(mode)
    expected_mode = db.data_mode_for(mode)
    if db_mode != expected_mode:
        raise db.ModeMismatchError(f"dashboard mode {expected_mode} does not match database mode {db_mode}")

    by_config: dict[str, list[dict[str, Any]]] = {cid: [] for cid in config_ids}
    for snap in snapshots:
        by_config.setdefault(snap["config_id"], []).append(snap)

    market = market_payload(normalized[-1] if normalized else None, now_dt)
    series = build_series(normalized, snapshots, configs)
    models = [_build_model_entry(cfg, by_config.get(cfg["config_id"], []), mode, now_dt) for cfg in configs]

    headline_model = next((m for m in models if m["model_id"] == "gsi-free-composite"), models[0] if models else None)
    headline_display = headline_model["latest_status"] if headline_model else None
    if headline_display is None:
        headline_display = {"display_status": "UNAVAILABLE", "explanation": "No models configured."}

    cycles_meta = {
        "count": len(visible_cycles),
        "first_cycle_utc": visible_cycles[0]["completed_at"] if visible_cycles else None,
        "last_cycle_utc": visible_cycles[-1]["completed_at"] if visible_cycles else None,
        "latest_cycle_age_seconds": (
            max(0.0, (now_dt - parse_utc(visible_cycles[-1]["completed_at"])).total_seconds())
            if visible_cycles
            else None
        ),
        "endpoint_count": len(ENDPOINTS),
    }

    # Latest-cycle endpoint diagnostics for quality strip.
    latest_endpoints = normalized[-1]["endpoints"] if normalized else {}
    quality_overview = {
        "snapshot_age_seconds": (
            max(0.0, (now_dt - normalized[-1]["ts"]).total_seconds()) if normalized else None
        ),
        "all_known_endpoints_ok": normalized[-1]["all_known_endpoints_ok"] if normalized else False,
        "required_endpoints": [
            {"key": k, "label": ENDPOINT_LABELS[k], "ok": bool(latest_endpoints.get(k, {}).get("ok")),
             "source_ts": latest_endpoints.get(k, {}).get("source_ts_iso"),
             "age_seconds": latest_endpoints.get(k, {}).get("age_seconds"),
             "error": latest_endpoints.get(k, {}).get("error")}
            for k in ENDPOINTS
        ] if normalized else [],
    }

    context_payload = None
    if include_context:
        context_payload = context_mod.get_context(
            conn, now=now_dt, fetchers=context_fetchers, allow_fetch=allow_context_fetch
        )
        # Add a like-for-like comparison between the live synthetic basket and
        # the daily ECB-reference synthetic basket. Context only.
        usd_live = None
        if market and market.get("synthetic_usd_index"):
            usd_live = market["synthetic_usd_index"]["value"]
        frank_data = (context_payload.get("frankfurter") or {}).get("data") if context_payload else None
        if frank_data:
            ref = frank_data.get("synthetic_usd_basket_reference")
            context_payload["comparison"] = {
                "live_synthetic_usd_index": usd_live,
                "daily_reference_synthetic_usd_index": ref,
                "difference_points": (usd_live - ref) if (usd_live is not None and ref is not None) else None,
                "note": "Intraday synthetic basket vs daily ECB-reference synthetic basket, using the same ICE formula. Levels differ by construction because the daily reference is a once-a-day fixing. Not used in the score.",
            }
        else:
            context_payload["comparison"] = None

    excluded = None
    for cfg in configs:
        if cfg.get("excluded_factors"):
            excluded = cfg["excluded_factors"]
            break

    # Human-readable alert banners; the frontend also computes cards.
    alerts: list[dict[str, str]] = []
    if mode == db.MODE_SIMULATED:
        alerts.append({
            "level": "simulated",
            "title": "SIMULATED DATA — not real market observations",
            "detail": "This database contains deterministic synthetic cycles for software demonstration. Nothing here is evidence about actual gold prices or predictive performance.",
        })
    if not visible_cycles:
        alerts.append({
            "level": "warning",
            "title": "No live observations collected yet",
            "detail": "Start the live collector with `python run.py run` or import a raw poll JSONL file, then refresh. No simulated fallback is ever used in LIVE mode.",
        })
    if headline_display["display_status"] == "UNAVAILABLE" and visible_cycles:
        alerts.append({
            "level": "info",
            "title": "Headline composite score is warming up / unavailable",
            "detail": "A full composite score requires valid 0–5m, 5–15m and 15–60m returns plus 30 prior baseline samples for every active factor. Baselines roll continuously across sessions, so session changes do not reset warm-up. Scores are suppressed, never partially redistributed. See the readiness checklist and factor rows below.",
        })
    elif headline_display["display_status"] == "STALE" and visible_cycles:
        alerts.append({
            "level": "warning",
            "title": "Headline composite is STALE or currently suppressed by a quality check",
            "detail": headline_display["explanation"],
        })
    if include_context and context_payload:
        caveats = []
        if context_payload["treasury"]["status"] != "OK":
            caveats.append(f"Treasury context {context_payload['treasury']['status']}")
        if context_payload["frankfurter"]["status"] != "OK":
            caveats.append(f"Frankfurter context {context_payload['frankfurter']['status']}")
        if context_payload["events"]["status"] != "OK":
            caveats.append(f"calendar context {context_payload['events']['status']}")
        if caveats:
            alerts.append({
                "level": "warning",
                "title": "Some context-only sources are unavailable or stale",
                "detail": "; ".join(caveats) + ". Context never enters the live score; errors are shown rather than fabricated.",
            })

    return {
        "schema_version": "gsi.dashboard/0.1",
        "generated_at": format_utc(now_dt),
        "mode": expected_mode,
        "simulated": expected_mode == "SIMULATED",
        "data_provenance": "SIMULATED" if expected_mode == "SIMULATED" else "LIVE",
        "headline_model_id": "gsi-free-composite" if any(m["model_id"] == "gsi-free-composite" for m in models) else (models[0]["model_id"] if models else None),
        "headline_status": headline_display,
        "models": models,
        "market": market,
        "quality_overview": quality_overview,
        "series": series,
        "cycles": cycles_meta,
        "context": context_payload,
        "excluded_factors": excluded,
        "sources": context_mod.SOURCE_REGISTER,
        "synthetic_usd_disclosure": SYNTHETIC_USD_DISCLOSURE,
        "alerts": alerts,
        "limitations": LIMITATIONS,
        "disclaimers": {
            "research_only": "Step 0A research prototype. Not GSI v1.0, not a probability, not investment advice, and not connected to any broker or order system.",
            "forward_outcomes": "Forward outcomes use simple gold returns only after target time with stored future ticks; gaps remain unresolved. Evidence is exploratory only.",
            "provenance": "LIVE/DELAYED/HISTORICAL/STALE/UNAVAILABLE/SIMULATED labels describe data provenance and quality; they are not trade signals.",
        },
        "evidence_policy": {
            "horizons_minutes": [15, 30, 60],
            "resolution_tolerance_seconds": 90.0,
            "score_used": "smoothed_gsi",
        },
    }


def get_snapshot_detail(conn, configs: list[dict[str, Any]], cycle_id: int, config_id: str, mode: str, now: datetime | None = None) -> dict[str, Any] | None:
    now_dt = parse_utc(now) if now is not None else now_utc()
    cfg = next((c for c in configs if c["config_id"] == config_id), None)
    if cfg is None:
        return None
    snaps = db.load_snapshots(conn, [config_id])
    snap = next((s for s in snaps if int(s["_cycle_id"]) == int(cycle_id)), None)
    if snap is None:
        return None
    if is_future_beyond_tolerance(snap["as_of"], now_dt):
        return None
    oc = [o for o in db.load_outcomes(conn, [config_id]) if int(o["cycle_id"]) == int(cycle_id)]
    out = dict(snap)
    # Internal storage keys (leading underscore) stay out of public payloads.
    out.pop("_cycle_id", None)
    out.pop("_evaluated", None)
    out["display"] = display_status_for_snapshot(snap, cfg, mode, now_dt)
    out["outcomes"] = {str(o["horizon_minutes"]): o for o in oc}
    return out
