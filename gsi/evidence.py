"""Exploratory forward-outcome statistics and offline factor ablation.

Nothing in this module feeds back into live scores. Statistics are descriptive
only: samples overlap in time, N is tiny in a Step 0A session, and no
significance or predictive claim is made.
"""
from __future__ import annotations

import math
from typing import Any

from . import db
from .outcomes import resolve_outcomes
from .timeutil import format_utc, is_future_beyond_tolerance, now_utc, parse_utc

BUCKET_DEFINITIONS: list[tuple[str, float | None, float | None]] = [
    ("<45", None, 45.0),
    ("45–<50", 45.0, 50.0),
    ("50–<55", 50.0, 55.0),
    ("≥55", 55.0, None),
]

EXPLORATORY_WARNINGS = [
    "Exploratory only: 30-second observations overlap across horizons and are serially dependent, not independent trials.",
    "Forward outcomes are simple gold returns resolved only from stored future ticks at or after the target time, within a 90-second tolerance; gaps remain unresolved.",
    "This is a short, single-session Step 0A sample. N is small, no significance tests are claimed, and nothing here validates predictive skill.",
    "Daily Treasury and Frankfurter context are excluded from the live composite and from these outcome statistics.",
]


def average_ranks(values: list[float]) -> list[float]:
    """Return 1-based average ranks (ties receive the mean rank)."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n != len(ys) or n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    vx = sum(v * v for v in dx)
    vy = sum(v * v for v in dy)
    if vx <= 0 or vy <= 0:
        return None
    cov = sum(a * b for a, b in zip(dx, dy))
    r = cov / math.sqrt(vx * vy)
    if not math.isfinite(r):
        return None
    return max(-1.0, min(1.0, r))


def spearman(xs: list[float], ys: list[float]) -> tuple[float | None, str | None]:
    """Spearman rank correlation with average ranks for ties."""
    if len(xs) != len(ys):
        return None, "length_mismatch"
    if len(xs) < 3:
        return None, "fewer_than_3_resolved_observations"
    rx = average_ranks(xs)
    ry = average_ranks(ys)
    if max(rx) == min(rx):
        return None, "constant_score_series"
    if max(ry) == min(ry):
        return None, "constant_return_series"
    r = pearson(rx, ry)
    if r is None:
        return None, "zero_variance_rank_series"
    return r, None


def _clean(value: float | None, digits: int = 10) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


def _bucket_stats(rows: list[dict[str, Any]], score_key: str, return_key: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for label, lo, hi in BUCKET_DEFINITIONS:
        group = []
        for row in rows:
            s = row.get(score_key)
            if s is None:
                continue
            if lo is not None and s < lo:
                continue
            if hi is not None and s >= hi:
                continue
            group.append(row)
        rets = [float(r[return_key]) for r in group if r.get(return_key) is not None]
        pos = sum(1 for r in rets if r > 0)
        out.append(
            {
                "label": label,
                "min_inclusive": lo,
                "max_exclusive": hi,
                "n": len(rets),
                "mean_forward_return": _clean(sum(rets) / len(rets), 10) if rets else None,
                "positive_rate": _clean(pos / len(rets), 8) if rets else None,
            }
        )
    return out


def _stats_for_rows(
    resolved_rows: list[dict[str, Any]],
    score_key: str,
    return_key: str,
    hit_key: str = "hit",
) -> dict[str, Any]:
    """Descriptive statistics over rows whose outcome is RESOLVED."""
    n_resolved = len(resolved_rows)
    hits = 0
    directional_n = 0
    neutral_n = 0
    flat_n = 0
    for row in resolved_rows:
        if row.get("prediction_direction") == "NEUTRAL":
            neutral_n += 1
        if row.get("outcome_direction") == "FLAT":
            flat_n += 1
        hit = row.get(hit_key)
        if hit is not None:
            directional_n += 1
            hits += int(hit)
    rets = [float(r[return_key]) for r in resolved_rows if r.get(return_key) is not None]
    scores = [float(r[score_key]) for r in resolved_rows if r.get(score_key) is not None and r.get(return_key) is not None]
    pairs_y = [float(r[return_key]) for r in resolved_rows if r.get(score_key) is not None and r.get(return_key) is not None]
    rho, rho_reason = spearman(scores, pairs_y)
    return {
        "resolved_n": n_resolved,
        "directional_n": directional_n,
        "directional_hits": hits,
        "directional_misses": directional_n - hits,
        "directional_agreement": _clean(hits / directional_n, 8) if directional_n > 0 else None,
        "neutral_predictions_n": neutral_n,
        "flat_outcomes_n": flat_n,
        "mean_forward_return": _clean(sum(rets) / len(rets), 10) if rets else None,
        "spearman": _clean(rho, 8) if rho is not None else None,
        "spearman_n": len(scores),
        "spearman_reason": rho_reason,
        "buckets": _bucket_stats(resolved_rows, score_key, return_key),
    }


def compute_evidence(conn, configs: list[dict[str, Any]], now: Any = None, resolve: bool = True) -> dict[str, Any]:
    now_dt = parse_utc(now) if now is not None else now_utc()
    if resolve:
        resolve_outcomes(conn, configs, now_dt)
    config_ids = [cfg["config_id"] for cfg in configs]
    snapshots = db.load_snapshots(conn, config_ids)
    outcomes = db.outcomes_by_key(conn, config_ids)
    db_mode = db.get_meta(conn, "mode") or db.DATA_MODE_LIVE
    is_simulated = db_mode == db.DATA_MODE_SIMULATED

    snaps_by_config: dict[str, list[dict[str, Any]]] = {cid: [] for cid in config_ids}
    for snap in snapshots:
        # A snapshot timestamped in the future relative to the evaluation
        # clock is not observable yet and must not enter evidence or ablation.
        if is_future_beyond_tolerance(snap["as_of"], now_dt):
            continue
        snaps_by_config[snap["config_id"]].append(snap)

    models_out: dict[str, Any] = {}
    first_cfg = configs[0]
    policy = {
        "horizons_minutes": [int(h) for h in first_cfg["evidence"]["horizons_minutes"]],
        "resolution_tolerance_seconds": float(first_cfg["evidence"]["resolution_tolerance_seconds"]),
        "forward_price_asset": first_cfg["evidence"]["forward_price_asset"],
        "forward_return": first_cfg["evidence"]["forward_return"],
        "score_used": "smoothed_gsi",
        "prediction_rule": first_cfg["evidence"]["prediction_rule"],
        "resolution_policy": first_cfg["evidence"]["resolution_policy"],
    }

    for cfg in configs:
        cid = cfg["config_id"]
        horizons_out: dict[str, Any] = {}
        snaps = snaps_by_config.get(cid, [])
        for horizon in policy["horizons_minutes"]:
            scored = 0
            resolved_rows: list[dict[str, Any]] = []
            pending = 0
            unresolved = 0
            for snap in snaps:
                if not snap.get("_evaluated") or snap.get("smoothed_gsi") is None or snap.get("raw_gsi") is None:
                    continue
                scored += 1
                oc = outcomes.get((cid, int(snap["_cycle_id"]), horizon))
                if not oc:
                    pending += 1
                    continue
                status = oc["resolution_status"]
                if status == "RESOLVED":
                    resolved_rows.append(
                        {
                            "score": float(snap["smoothed_gsi"]),
                            "forward_return": float(oc["forward_return"]),
                            "hit": oc["directional_hit"],
                            "prediction_direction": oc["prediction_direction"],
                            "outcome_direction": oc["outcome_direction"],
                        }
                    )
                elif status == "UNRESOLVED":
                    unresolved += 1
                else:
                    pending += 1
            stats = _stats_for_rows(resolved_rows, "score", "forward_return", "hit")
            horizons_out[str(horizon)] = {
                "scored_n": scored,
                "pending_n": pending,
                "unresolved_n": unresolved,
                **stats,
            }
        models_out[cid] = {
            "config_id": cid,
            "model_id": cfg["model_id"],
            "display_name": cfg["display_name"],
            "short_name": cfg["short_name"],
            "horizons": horizons_out,
        }

    # Offline leave-one-factor-out ablation. Research only; live weights never
    # change. Only snapshots where every factor evaluated can be ablated.
    ablation_models: dict[str, Any] = {}
    for cfg in configs:
        factors = cfg.get("factors", [])
        if len(factors) < 2:
            continue
        cid = cfg["config_id"]
        snaps = snaps_by_config.get(cid, [])
        per_factor: dict[str, dict[str, Any]] = {}
        horizons = policy["horizons_minutes"]
        for omit_factor in factors:
            omit_id = omit_factor["id"]
            remaining = [f for f in factors if f["id"] != omit_id]
            remaining_weight = sum(float(f["weight"]) for f in remaining)
            factor_weights = {f["id"]: float(f["weight"]) for f in remaining}
            per_horizon: dict[str, Any] = {}
            for horizon in horizons:
                resolved_rows = []
                for snap in snaps:
                    if not snap.get("_evaluated") or snap.get("smoothed_gsi") is None:
                        continue
                    oc = outcomes.get((cid, int(snap["_cycle_id"]), horizon))
                    if not oc or oc["resolution_status"] != "RESOLVED":
                        continue
                    f_by_id = {f["id"]: f for f in snap.get("factors", [])}
                    if any(fid not in f_by_id or f_by_id[fid].get("F") is None for fid in factor_weights):
                        continue
                    if remaining_weight <= 0:
                        continue
                    alt_score = 50.0 + 50.0 * sum(
                        (factor_weights[fid] / remaining_weight) * float(f_by_id[fid]["F"]) for fid in factor_weights
                    )
                    alt_score = max(0.0, min(100.0, alt_score))
                    pred = "BULLISH" if alt_score > 50.0 else ("BEARISH" if alt_score < 50.0 else "NEUTRAL")
                    out_dir = oc.get("outcome_direction")
                    ret = float(oc["forward_return"])
                    if pred == "NEUTRAL" or out_dir == "FLAT":
                        hit = None
                    elif pred == "BULLISH":
                        hit = 1 if out_dir == "UP" else 0
                    else:
                        hit = 1 if out_dir == "DOWN" else 0
                    resolved_rows.append(
                        {
                            "score": alt_score,
                            "forward_return": ret,
                            "hit": hit,
                            "prediction_direction": pred,
                            "outcome_direction": out_dir,
                        }
                    )
                stats = _stats_for_rows(resolved_rows, "score", "forward_return", "hit")
                per_horizon[str(horizon)] = {
                    "omitted_factor": omit_id,
                    "remaining_weight_sum": _clean(remaining_weight, 8),
                    **stats,
                }
            per_factor[omit_id] = per_horizon
        ablation_models[cid] = per_factor
    ablation_out: dict[str, Any] = {
        "offline_research_only": True,
        "live_weights_renormalized": False,
        "description": (
            "Offline leave-one-factor-out renormalization of the remaining fixed weights, computed from stored "
            "factor signals for research comparison only. The live model never renormalizes weights when data are missing."
        ),
        "models": ablation_models,
    }

    warnings = list(EXPLORATORY_WARNINGS)
    if is_simulated:
        warnings.insert(
            0,
            "SIMULATED DATA — synthetic cycles generated for software demonstration. These statistics are not "
            "evidence about real gold markets.",
        )
    return {
        "schema_version": "gsi.evidence/0.1",
        "generated_at": format_utc(now_dt),
        "mode": db_mode,
        "simulated": is_simulated,
        "exploratory_only": True,
        "policy": policy,
        "warnings": warnings,
        "models": models_out,
        "ablation": ablation_out,
    }


def _fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.{digits}f}%"


def _fmt_num(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def render_evidence_markdown(evidence: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# GSI Step 0A — Exploratory Evidence Summary")
    lines.append("")
    lines.append(f"- Generated (UTC): `{evidence['generated_at']}`")
    lines.append(f"- Data mode: **{evidence['mode']}**" + (" — SIMULATED / not real market evidence" if evidence.get("simulated") else ""))
    lines.append("- Status: **Exploratory only; no predictive claim; not GSI v1.0**")
    lines.append(f"- Score: `{evidence['policy']['score_used']}`; forward return: simple gold return; horizons: "
                 + ", ".join(f"{h}m" for h in evidence["policy"]["horizons_minutes"]))
    lines.append(f"- Outcome tolerance: {evidence['policy']['resolution_tolerance_seconds']:.0f}s after target; gaps stay unresolved")
    lines.append("")
    lines.append("## Warnings")
    lines.append("")
    for w in evidence["warnings"]:
        lines.append(f"- {w}")
    lines.append("")
    for cid, model in evidence["models"].items():
        lines.append(f"## {model['display_name']} (`{cid}`)")
        lines.append("")
        lines.append("| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Spearman N | Mean fwd return |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for h in evidence["policy"]["horizons_minutes"]:
            s = model["horizons"][str(h)]
            agree = "—" if s["directional_agreement"] is None else f"{_fmt_pct(s['directional_agreement'])} ({s['directional_hits']}/{s['directional_n']})"
            rho = _fmt_num(s["spearman"], 3) if s["spearman"] is not None else f"— ({s['spearman_reason'] or 'n/a'})"
            lines.append(
                f"| {h}m | {s['scored_n']} | {s['resolved_n']} | {s['pending_n']} | {s['unresolved_n']} | "
                f"{s['directional_n']} | {agree} | {rho} | {s['spearman_n']} | {_fmt_pct(s['mean_forward_return'], 3)} |"
            )
        lines.append("")
        for h in evidence["policy"]["horizons_minutes"]:
            s = model["horizons"][str(h)]
            bucket_bits = []
            for b in s["buckets"]:
                mean_txt = "—" if b["mean_forward_return"] is None else _fmt_pct(b["mean_forward_return"], 3)
                bucket_bits.append(f"{b['label']}: n={b['n']}, mean={mean_txt}")
            lines.append(f"- {h}m buckets — " + "; ".join(bucket_bits))
        lines.append("")
    ablation = evidence.get("ablation", {})
    if ablation.get("models"):
        lines.append("## Offline leave-one-factor-out ablation (research only)")
        lines.append("")
        lines.append(ablation.get("description", ""))
        lines.append("")
        lines.append("| Model | Omitted factor | Horizon | Remaining weight | Resolved N | Directional N | Agreement | Spearman ρ |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
        for cid, per_factor in ablation["models"].items():
            for omit_id, per_h in per_factor.items():
                for h, s in per_h.items():
                    agree = "—" if s["directional_agreement"] is None else f"{_fmt_pct(s['directional_agreement'])} ({s['directional_hits']}/{s['directional_n']})"
                    rho = _fmt_num(s["spearman"], 3) if s["spearman"] is not None else "—"
                    lines.append(
                        f"| {cid} | {omit_id} | {h}m | {s['remaining_weight_sum']:.2f} | {s['resolved_n']} | "
                        f"{s['directional_n']} | {agree} | {rho} |"
                    )
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("These figures are descriptive diagnostics over overlapping 30-second observations from a single short "
                 "session. They are not statistically independent samples, not out-of-sample validation, and not "
                 "a basis for trading or claims about future gold prices.")
    lines.append("")
    return "\n".join(lines)
