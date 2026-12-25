"""Deterministic causal feature, normalization, scoring and smoothing engine.

Key invariants (see specifications/GSI-browser-prototype-methodology.md):
  * No look-ahead: every anchor is selected from observations at or before the
    observation timestamp, and baseline samples are strictly prior.
  * Robust causal normalization: Z = (X - median(B)) / max(1.4826*MAD(B), floor).
  * No neutral imputation and no live renormalization: any missing subfeature
    makes its factor unavailable; any missing factor makes the model score
    unavailable. The model score is suppressed, never partially redistributed.
  * F_i = direction_i * sum_j(v_ij * clip(Z_ij / 3, -1, 1)), in [-1, 1].
  * Raw GSI = 50 + 50 * sum_i(w_i * F_i) = 50 + sum_i(100*w_i*F_i).
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from .config import ASSET_DEFINITIONS
from .providers import ENDPOINTS, ENDPOINT_LABELS, SYNTHETIC_USD_DISCLOSURE, synthetic_usd_index
from .timeutil import (
    FUTURE_SKEW_TOLERANCE_SECONDS,
    format_utc,
    is_future_beyond_tolerance,
    parse_utc,
    session_info,
)

USD_FX_ENDPOINTS = ("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd")
PRICE_ENDPOINT_FIELDS = {"gold_usd": "price", "silver_usd": "price"}


def _reason(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def _finite_positive(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x <= 0:
        return None
    return x


def _clean_float(value: float | None, digits: int = 10) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        return None
    return round(float(value), digits)


def _dir_from_score(score: float | None) -> str | None:
    if score is None:
        return None
    if score > 50.0:
        return "BULLISH"
    if score < 50.0:
        return "BEARISH"
    return "NEUTRAL"


def _extract_endpoints(cycle_ts: datetime, payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_endpoints = payload.get("endpoints") if isinstance(payload, dict) else None
    if not isinstance(raw_endpoints, dict):
        raw_endpoints = {}
    out: dict[str, dict[str, Any]] = {}
    for key in ENDPOINTS:
        entry = raw_endpoints.get(key)
        info: dict[str, Any] = {
            "key": key,
            "label": ENDPOINT_LABELS[key],
            "ok": False,
            "value": None,
            "source_ts": None,
            "source_ts_iso": None,
            "age_seconds": None,
            "http_status": None,
            "latency_ms": None,
            "error": None,
        }
        if not isinstance(entry, dict):
            info["error"] = "endpoint omitted from poll cycle"
            out[key] = info
            continue
        info["http_status"] = entry.get("http_status")
        info["latency_ms"] = entry.get("latency_ms")
        if not entry.get("ok"):
            info["error"] = str(entry.get("error") or "provider request failed")[:300]
            out[key] = info
            continue
        body = entry.get("payload")
        if not isinstance(body, dict):
            info["error"] = "response payload is not a JSON object"
            out[key] = info
            continue
        field = PRICE_ENDPOINT_FIELDS.get(key, "exchangeRate")
        value = _finite_positive(body.get(field))
        if value is None:
            info["error"] = f"payload field {field!r} is missing or not a positive finite number"
            out[key] = info
            continue
        raw_ts = body.get("updatedAt")
        try:
            source_ts = parse_utc(raw_ts)
        except Exception:  # noqa: BLE001
            info["error"] = f"payload updatedAt is missing or invalid: {raw_ts!r}"
            out[key] = info
            continue
        if is_future_beyond_tolerance(source_ts, cycle_ts):
            lead = (source_ts - cycle_ts).total_seconds()
            info["future_dated"] = True
            info["error"] = (
                f"payload updatedAt {format_utc(source_ts)} is {lead:.1f}s after the cycle observation "
                f"(future skew tolerance {FUTURE_SKEW_TOLERANCE_SECONDS:g}s)"
            )
            out[key] = info
            continue
        info.update(
            {
                "ok": True,
                "value": value,
                "source_ts": source_ts,
                "source_ts_iso": format_utc(source_ts),
                "age_seconds": (cycle_ts - source_ts).total_seconds(),
                "error": None,
            }
        )
        out[key] = info
    return out


def normalize_cycles(cycles: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Turn stored raw poll cycles into timestamped asset observations.

    Each normalized cycle uses cycle_completed_at as its observation time, so
    no source timestamp after the observation instant (beyond small clock skew)
    is ever used. When ``now`` is supplied, cycles whose observation time is in
    the future relative to ``now`` (beyond the same skew tolerance) are dropped
    rather than evaluated as current data. Asset values are:
      gold_usd             -> XAU/USD price from /price/XAU
      silver_usd           -> XAG/USD price from /price/XAG
      synthetic_usd_index  -> ICE-formula USD basket from the six per-USD FX
                              endpoints; labelled synthetic, never official DXY.
    """
    now_dt = parse_utc(now) if now is not None else None
    normalized: list[dict[str, Any]] = []
    ordered = sorted(cycles, key=lambda c: (c["completed_at"], int(c.get("id") or 0)))
    seen_ids: set[int] = set()
    for cyc in ordered:
        cid = int(cyc["id"])
        if cid in seen_ids:
            continue
        ts = parse_utc(cyc["completed_at"])
        if now_dt is not None and is_future_beyond_tolerance(ts, now_dt):
            continue
        seen_ids.add(cid)
        payload = cyc.get("payload") or {}
        endpoints = _extract_endpoints(ts, payload)
        assets: dict[str, dict[str, Any]] = {}

        if endpoints["gold_usd"]["ok"]:
            ep = endpoints["gold_usd"]
            assets["gold_usd"] = {
                "asset": "gold_usd",
                "label": ASSET_DEFINITIONS["gold_usd"]["label"],
                "value": ep["value"],
                "source_ts": ep["source_ts"],
                "source_ts_iso": ep["source_ts_iso"],
                "oldest_source_ts": ep["source_ts"],
                "newest_source_ts": ep["source_ts"],
                "source_age_seconds": ep["age_seconds"],
                "skew_seconds": 0.0,
                "endpoints": ["gold_usd"],
                "missing_endpoints": [],
                "note": None,
            }
        if endpoints["silver_usd"]["ok"]:
            ep = endpoints["silver_usd"]
            assets["silver_usd"] = {
                "asset": "silver_usd",
                "label": ASSET_DEFINITIONS["silver_usd"]["label"],
                "value": ep["value"],
                "source_ts": ep["source_ts"],
                "source_ts_iso": ep["source_ts_iso"],
                "oldest_source_ts": ep["source_ts"],
                "newest_source_ts": ep["source_ts"],
                "source_age_seconds": ep["age_seconds"],
                "skew_seconds": 0.0,
                "endpoints": ["silver_usd"],
                "missing_endpoints": [],
                "note": None,
            }
        fx_eps = [endpoints[k] for k in USD_FX_ENDPOINTS]
        missing_fx = [k for k in USD_FX_ENDPOINTS if not endpoints[k]["ok"]]
        if not missing_fx:
            rates = {k: endpoints[k]["value"] for k in USD_FX_ENDPOINTS}
            source_times = [e["source_ts"] for e in fx_eps]
            oldest = min(source_times)
            newest = max(source_times)
            try:
                usd_value = synthetic_usd_index(rates)
            except ValueError:
                usd_value = None
            if usd_value is not None:
                assets["synthetic_usd_index"] = {
                    "asset": "synthetic_usd_index",
                    "label": ASSET_DEFINITIONS["synthetic_usd_index"]["label"],
                    "value": usd_value,
                    "source_ts": oldest,
                    "source_ts_iso": format_utc(oldest),
                    "oldest_source_ts": oldest,
                    "newest_source_ts": newest,
                    "source_age_seconds": (ts - oldest).total_seconds(),
                    "skew_seconds": (newest - oldest).total_seconds(),
                    "endpoints": list(USD_FX_ENDPOINTS),
                    "missing_endpoints": [],
                    "note": SYNTHETIC_USD_DISCLOSURE,
                    "fx_per_usd": rates,
                }
        else:
            missing_fx = list(missing_fx)

        fx_ok = [endpoints[k] for k in USD_FX_ENDPOINTS if endpoints[k]["ok"]]
        normalized.append(
            {
                "cycle_id": cid,
                "ts": ts,
                "as_of": format_utc(ts),
                "received_at": cyc.get("received_at"),
                "endpoints": endpoints,
                "assets": assets,
                "fx_missing_endpoints": missing_fx if len(missing_fx) > 0 else [],
                "fx_ok_count": len(fx_ok),
                "all_known_endpoints_ok": all(endpoints[k]["ok"] for k in ENDPOINTS),
            }
        )
    return normalized


def _asset_quality_reasons(asset: str, obs: dict[str, Any] | None, quality: dict[str, Any], missing_detail: str | None = None) -> list[dict[str, str]]:
    if obs is None:
        return [
            _reason(
                "missing_observation",
                missing_detail or f"{ASSET_DEFINITIONS[asset]['label']} observation is unavailable for this cycle",
            )
        ]
    issues: list[dict[str, str]] = []
    max_age = float(quality["max_source_age_seconds"])
    max_skew = float(quality["max_cross_endpoint_skew_seconds"])
    age = obs["source_age_seconds"]
    skew = obs["skew_seconds"]
    if age < -FUTURE_SKEW_TOLERANCE_SECONDS:
        issues.append(
            _reason(
                "future_source_timestamp",
                f"source timestamp is {-age:.1f}s after the observation (future skew tolerance {FUTURE_SKEW_TOLERANCE_SECONDS:g}s)",
            )
        )
    elif age > max_age:
        issues.append(_reason("stale_source", f"source age {age:.1f}s exceeds {max_age:g}s limit"))
    if skew > max_skew:
        issues.append(_reason("source_skew", f"endpoint source-time skew {skew:.1f}s exceeds {max_skew:g}s limit"))
    return issues


def _prepare_feature_specs(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for factor in cfg["factors"]:
        for sub in factor["subfeatures"]:
            start, end = float(sub["interval_minutes_ago"][0]), float(sub["interval_minutes_ago"][1])
            specs.append(
                {
                    "id": sub["id"],
                    "factor_id": factor["id"],
                    "asset": factor["asset"],
                    "label": sub["label"],
                    "short_label": sub["short_label"],
                    "interval_label": sub["short_label"],
                    "start_minutes": start,
                    "end_minutes": end,
                    "internal_weight": float(sub["internal_weight"]),
                    "scale_floor": float(sub["scale_floor"]),
                    "sanity_max_abs_return": float(sub["sanity_max_abs_return"]),
                }
            )
    return specs


def _compute_raw_feature(
    normalized_cycle: dict[str, Any],
    spec: dict[str, Any],
    prefix: dict[str, dict[str, list[Any]]],
    quality: dict[str, Any],
) -> dict[str, Any]:
    """Compute one anchored return with strict as-of cutoffs and quality checks."""
    asset = spec["asset"]
    ts = normalized_cycle["ts"]
    max_lag = float(quality["anchor_max_lag_seconds"])
    max_gap = float(quality["max_gap_seconds"])
    max_age = float(quality["max_source_age_seconds"])
    max_skew = float(quality["max_cross_endpoint_skew_seconds"])
    times: list[datetime] = prefix[asset]["times"]
    obs_list: list[dict[str, Any]] = prefix[asset]["obs"]

    cutoff_new = ts - timedelta(minutes=spec["start_minutes"])
    cutoff_old = ts - timedelta(minutes=spec["end_minutes"])

    anchors: list[dict[str, Any]] = []
    indices: list[int] = []
    for label, cutoff in (("start", cutoff_new), ("end", cutoff_old)):
        idx = bisect.bisect_right(times, cutoff) - 1
        if idx < 0:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "anchor_unavailable",
                    f"no {ASSET_DEFINITIONS[asset]['label']} observation at or before {format_utc(cutoff)} "
                    f"for the {spec['interval_label']} anchor",
                ),
                "anchors": anchors,
            }
        anchor = obs_list[idx]
        lag = (cutoff - anchor["ts"]).total_seconds()
        if lag > max_lag:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "anchor_too_old",
                    f"{label} anchor at {anchor['as_of']} is {lag:.1f}s before cutoff {format_utc(cutoff)} "
                    f"(max lag {max_lag:g}s)",
                ),
                "anchors": anchors,
            }
        # Anchor quote quality is evaluated as of the cycle that observed it.
        if anchor["source_age_seconds"] < -FUTURE_SKEW_TOLERANCE_SECONDS:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "anchor_future_source_timestamp",
                    f"{label} anchor at {anchor['as_of']} had a future source timestamp "
                    f"({-anchor['source_age_seconds']:.1f}s ahead; tolerance {FUTURE_SKEW_TOLERANCE_SECONDS:g}s)",
                ),
                "anchors": anchors,
            }
        if anchor["source_age_seconds"] > max_age:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "anchor_stale_source",
                    f"{label} anchor at {anchor['as_of']} had source age {anchor['source_age_seconds']:.1f}s "
                    f"(max {max_age:g}s)",
                ),
                "anchors": anchors,
            }
        if anchor["skew_seconds"] > max_skew:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "anchor_source_skew",
                    f"{label} anchor at {anchor['as_of']} had endpoint skew {anchor['skew_seconds']:.1f}s "
                    f"(max {max_skew:g}s)",
                ),
                "anchors": anchors,
            }
        indices.append(idx)
        anchors.append(
            {
                "role": label,
                "cutoff_utc": format_utc(cutoff),
                "anchor_utc": anchor["as_of"],
                "lag_seconds": lag,
                "value": anchor["value"],
                "source_ts_utc": anchor["source_ts_iso"],
                "source_age_seconds": anchor["source_age_seconds"],
                "skew_seconds": anchor["skew_seconds"],
            }
        )

    # The newest anchor is P(t-start); the oldest anchor is P(t-end).
    i_new, i_old = indices
    newest = obs_list[i_new]
    oldest = obs_list[i_old]
    if i_new < i_old:
        return {
            "status": "MISSING",
            "return": None,
            "reason": _reason("anchor_order_invalid", "start anchor precedes end anchor"),
            "anchors": anchors,
        }

    # Gap check over the return window: observations from the oldest anchor's
    # timestamp through the newest anchor's timestamp.
    lo = bisect.bisect_left(times, oldest["ts"])
    hi = bisect.bisect_right(times, newest["ts"])
    window_times = times[lo:hi]
    for a, b in zip(window_times, window_times[1:]):
        gap = (b - a).total_seconds()
        if gap > max_gap:
            return {
                "status": "MISSING",
                "return": None,
                "reason": _reason(
                    "gap_exceeded",
                    f"observation gap {gap:.1f}s from {format_utc(a)} to {format_utc(b)} exceeds {max_gap:g}s "
                    f"inside the {spec['interval_label']} window",
                ),
                "anchors": anchors,
            }

    raw_return = newest["value"] / oldest["value"] - 1.0
    if not math.isfinite(raw_return):
        return {
            "status": "MISSING",
            "return": None,
            "reason": _reason("non_finite_return", "computed return is not finite"),
            "anchors": anchors,
        }
    if abs(raw_return) > float(spec["sanity_max_abs_return"]):
        return {
            "status": "MISSING",
            "return": None,
            "reason": _reason(
                "sanity_threshold_exceeded",
                f"raw return {raw_return * 100:.3f}% exceeds sanity threshold "
                f"±{float(spec['sanity_max_abs_return']) * 100:.2f}%",
            ),
            "anchors": anchors,
        }
    return {"status": "OK", "return": raw_return, "reason": None, "anchors": anchors}


def _round_feature_eval(ev: dict[str, Any]) -> dict[str, Any]:
    """Round JSON-facing floats without altering core status logic."""
    out = dict(ev)
    for key in (
        "raw_return", "median", "mad", "robust_scale_1_4826", "scale_denominator",
        "z", "z_over_clip", "f",
    ):
        if key in out:
            out[key] = _clean_float(out.get(key), 10)
    return out


def _evaluate_config(normalized: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    quality = cfg["quality"]
    norm_cfg = cfg["normalization"]
    score_cfg = cfg["score"]
    smoothing_cfg = cfg["smoothing"]
    specs = _prepare_feature_specs(cfg)
    spec_by_id = {s["id"]: s for s in specs}
    feature_ids = [s["id"] for s in specs]
    n_cycles = len(normalized)

    # --- Pass 1: raw anchored feature returns and baseline accumulation. ----
    # prefix[asset] holds only observations at or before the current cycle.
    prefix: dict[str, dict[str, list[Any]]] = {
        asset: {"times": [], "obs": []} for asset in ASSET_DEFINITIONS
    }
    raw_features: list[dict[str, dict[str, Any]]] = []
    feature_evals: list[dict[str, dict[str, Any]]] = [dict() for _ in range(n_cycles)]

    max_n = int(norm_cfg["max_baseline_samples"])
    min_n = int(norm_cfg["min_baseline_samples"])
    lookback = timedelta(days=float(norm_cfg["lookback_days"]))
    mad_const = float(norm_cfg["mad_consistency_constant"])
    clip_z = float(score_cfg["clip_z"])

    # Baseline queues are keyed by feature id and, when session-scoped
    # normalization is configured, session class. With continuous baselines
    # (same_session_class=false) all sessions share one pool so the score does
    # not reset at session boundaries. Queues contain prior valid raw feature
    # values only (strictly before the current cycle).
    same_session = bool(norm_cfg.get("same_session_class", True))
    baseline_scope = "same_session" if same_session else "all_sessions"
    baseline_q: dict[str, dict[str, deque[tuple[datetime, float]]]] = {
        fid: defaultdict(lambda: deque(maxlen=max_n)) for fid in feature_ids
    }
    baseline_evals: list[dict[str, dict[str, Any]]] = [dict() for _ in range(n_cycles)]

    current_raw_evals: list[dict[str, dict[str, Any]]] = []
    for i, cycle in enumerate(normalized):
        ts = cycle["ts"]
        # Append current asset observations to the causal prefix series.
        for asset in ASSET_DEFINITIONS:
            obs = cycle["assets"].get(asset)
            if obs is not None:
                rec = dict(obs)
                rec["ts"] = ts
                rec["as_of"] = cycle["as_of"]
                prefix[asset]["times"].append(ts)
                prefix[asset]["obs"].append(rec)

        raw_row: dict[str, dict[str, Any]] = {}
        for spec in specs:
            raw = _compute_raw_feature(cycle, spec, prefix, quality)
            raw_row[spec["id"]] = raw
        raw_features.append(raw_row)

        sess = session_info(ts)["name"]
        for spec in specs:
            fid = spec["id"]
            raw = raw_row[fid]
            q = baseline_q[fid][sess if same_session else "_all_sessions"]
            # Prune lookback and take only strictly prior samples. (q already
            # contains only prior cycles because the current sample is added
            # below, after this calculation.)
            cutoff = ts - lookback
            prior = [(t, v) for (t, v) in q if cutoff <= t < ts]
            if len(prior) > max_n:
                prior = prior[-max_n:]
            n_prior = len(prior)
            base_meta = {
                "baseline_n": n_prior,
                "baseline_required": min_n,
                "baseline_session": sess,
                "baseline_scope": baseline_scope,
                "baseline_lookback_days": float(norm_cfg["lookback_days"]),
            }
            if raw["status"] != "OK":
                ev = {
                    "status": "MISSING",
                    "raw_return": None,
                    "reason": raw["reason"],
                    "anchors": raw["anchors"],
                    "median": None,
                    "mad": None,
                    "robust_scale_1_4826": None,
                    "scale_denominator": None,
                    "scale_floor": spec["scale_floor"],
                    "zero_mad_fallback_used": None,
                    "z": None,
                    "z_over_clip": None,
                    "f": None,
                    **base_meta,
                }
            elif n_prior < min_n:
                ev = {
                    "status": "MISSING",
                    "raw_return": raw["return"],
                    "reason": _reason(
                        "insufficient_baseline",
                        (
                            f"{n_prior} valid prior same-session sample(s); {min_n} required"
                            if same_session
                            else f"{n_prior} valid prior sample(s) across all sessions; {min_n} required"
                        ),
                    ),
                    "anchors": raw["anchors"],
                    "median": None,
                    "mad": None,
                    "robust_scale_1_4826": None,
                    "scale_denominator": None,
                    "scale_floor": spec["scale_floor"],
                    "zero_mad_fallback_used": None,
                    "z": None,
                    "z_over_clip": None,
                    "f": None,
                    **base_meta,
                }
            else:
                values = [v for _, v in prior]
                med = statistics.median(values)
                mad = statistics.median([abs(v - med) for v in values])
                robust_scale = mad_const * mad
                denominator = max(robust_scale, spec["scale_floor"])
                z = (raw["return"] - med) / denominator
                z_over = z / clip_z
                f_sub = max(-1.0, min(1.0, z_over))
                ev = {
                    "status": "OK",
                    "raw_return": raw["return"],
                    "reason": None,
                    "anchors": raw["anchors"],
                    "median": med,
                    "mad": mad,
                    "robust_scale_1_4826": robust_scale,
                    "scale_denominator": denominator,
                    "scale_floor": spec["scale_floor"],
                    "zero_mad_fallback_used": bool(robust_scale <= spec["scale_floor"]),
                    "z": z,
                    "z_over_clip": z_over,
                    "f": f_sub,
                    **base_meta,
                }
            # Enrich with display metadata from the spec.
            ev.update(
                {
                    "id": fid,
                    "label": spec["label"],
                    "short_label": spec["short_label"],
                    "interval_label": spec["interval_label"],
                    "interval_minutes_ago": [spec["start_minutes"], spec["end_minutes"]],
                    "internal_weight": spec["internal_weight"],
                    "sanity_max_abs_return": spec["sanity_max_abs_return"],
                    "asset": spec["asset"],
                }
            )
            baseline_evals[i][fid] = _round_feature_eval(ev)
            # Only valid raw feature observations enter the causal baseline.
            if raw["status"] == "OK":
                q.append((ts, raw["return"]))

    # --- Pass 2: assemble factors and model score at each cycle. ------------
    snapshots: list[dict[str, Any]] = []
    last_smoothed: dict[str, Any] | None = None
    neutral = float(score_cfg["neutral"])
    span = float(score_cfg["span"])
    reset_gap_seconds = float(smoothing_cfg["reset_gap_minutes"]) * 60.0
    half_life = float(smoothing_cfg["half_life_minutes"])
    total_weight = sum(float(f["weight"]) for f in cfg["factors"])

    for i, cycle in enumerate(normalized):
        ts = cycle["ts"]
        sess_info = session_info(ts)
        evals = baseline_evals[i]

        # Model-level required endpoint checks (all endpoints across factors).
        required_endpoints: list[str] = []
        for factor in cfg["factors"]:
            for ep in factor["required_endpoints"]:
                if ep not in required_endpoints:
                    required_endpoints.append(ep)
        model_endpoint_issues: list[dict[str, Any]] = []
        ok_eps: list[dict[str, Any]] = []
        for ep_key in required_endpoints:
            ep = cycle["endpoints"].get(ep_key)
            if not ep or not ep.get("ok"):
                err = (ep or {}).get("error") or "endpoint missing"
                if ep and ep.get("future_dated"):
                    model_endpoint_issues.append(
                        _reason("future_source_timestamp", f"{ep_key}: {err}")
                    )
                model_endpoint_issues.append(
                    _reason("missing_endpoint", f"{ep_key}: {err}")
                )
            else:
                ok_eps.append(ep)
        required_set_skew = None
        required_set_max_age = None
        if ok_eps and len(ok_eps) == len(required_endpoints):
            required_set_skew = (max(e["source_ts"] for e in ok_eps) - min(e["source_ts"] for e in ok_eps)).total_seconds()
            required_set_max_age = max(e["age_seconds"] for e in ok_eps)
            skew_limit = float(quality["max_cross_endpoint_skew_seconds"])
            if required_set_skew > skew_limit:
                model_endpoint_issues.append(
                    _reason(
                        "required_set_skew_exceeded",
                        f"required endpoint source timestamps span {required_set_skew:.1f}s; limit {skew_limit:g}s",
                    )
                )
            max_age_limit = float(quality["max_source_age_seconds"])
            if required_set_max_age > max_age_limit:
                model_endpoint_issues.append(
                    _reason(
                        "required_set_stale_source",
                        f"required endpoint source age {required_set_max_age:.1f}s exceeds {max_age_limit:g}s limit",
                    )
                )

        factors_out: list[dict[str, Any]] = []
        model_suppression: list[dict[str, Any]] = []
        quality_gate_ok = len(model_endpoint_issues) == 0
        for ep_issue in model_endpoint_issues:
            model_suppression.append(dict(ep_issue))

        for factor in cfg["factors"]:
            asset = factor["asset"]
            obs = cycle["assets"].get(asset)
            missing_asset_detail = None
            if asset == "synthetic_usd_index" and obs is None:
                miss = cycle.get("fx_missing_endpoints") or []
                if miss:
                    missing_asset_detail = "synthetic USD basket unavailable; missing/invalid FX endpoints: " + ", ".join(miss)
                else:
                    missing_asset_detail = "synthetic USD basket unavailable for this cycle"
            asset_issues = _asset_quality_reasons(asset, obs, quality, missing_asset_detail)
            if asset_issues:
                quality_gate_ok = False

            sub_evals: list[dict[str, Any]] = []
            factor_missing: list[dict[str, str]] = []
            for sub in factor["subfeatures"]:
                ev = dict(evals[sub["id"]])
                sub_evals.append(ev)
                if ev["status"] != "OK":
                    why = ev.get("reason") or _reason("subfeature_missing", "subfeature unavailable")
                    factor_missing.append(dict(why))
            for issue in asset_issues:
                factor_missing.append(dict(issue))

            # Deduplicate identical reasons while preserving order.
            seen_reason: set[tuple[str, str]] = set()
            unique_missing: list[dict[str, str]] = []
            for r in factor_missing:
                key = (r["code"], r["detail"])
                if key not in seen_reason:
                    seen_reason.add(key)
                    unique_missing.append(r)

            status = "OK" if not unique_missing else "MISSING"
            direction = int(factor["direction"])
            weight = float(factor["weight"])
            if status == "OK":
                unsigned_signal = sum(
                    float(sub["internal_weight"]) * float(ev["f"]) for sub in factor["subfeatures"] for ev in [next(x for x in sub_evals if x["id"] == sub["id"])]
                )
                signed_signal = max(-1.0, min(1.0, direction * unsigned_signal))
                factor_reading = neutral + span * signed_signal
                # Points contributed to the 0-100 score: span (50) * w_i * F_i.
                contribution = span * weight * signed_signal
                factor_val = signed_signal
            else:
                unsigned_signal = None
                factor_val = None
                factor_reading = None
                contribution = None

            factor_out = {
                "id": factor["id"],
                "label": factor["label"],
                "weight": weight,
                "weight_percent": weight * 100.0,
                "direction": direction,
                "direction_note": factor.get("direction_note"),
                "weight_share_of_active": weight / total_weight if total_weight > 0 else None,
                "asset": asset,
                "asset_label": ASSET_DEFINITIONS[asset]["label"],
                "asset_note": ASSET_DEFINITIONS[asset].get("note"),
                "status": status,
                "unsigned_weighted_signal": _clean_float(unsigned_signal, 10),
                "F": _clean_float(factor_val, 10),
                "factor_reading": _clean_float(factor_reading, 8),
                "weighted_contribution_points": _clean_float(contribution, 8),
                "missing_reasons": unique_missing,
                "subfeatures": sub_evals,
            }
            factors_out.append(factor_out)
            if status != "OK":
                for r in unique_missing:
                    model_suppression.append(
                        {
                            "code": r["code"],
                            "detail": r["detail"],
                            "factor_id": factor["id"],
                            "factor_label": factor["label"],
                        }
                    )

        all_factors_ok = all(f["status"] == "OK" for f in factors_out)
        raw_gsi: float | None = None
        if all_factors_ok and quality_gate_ok:
            # GSI = neutral + span * sum(w_i * F_i) = 50 + 50 * sum(w_i * F_i),
            # with sum(w_i) = 1 and F_i in [-1, 1], so the result lies in [0, 100].
            contributions = [float(f["weighted_contribution_points"]) for f in factors_out]
            raw_gsi = neutral + sum(contributions)
            if not math.isfinite(raw_gsi):
                raw_gsi = None
            else:
                raw_gsi = max(0.0, min(100.0, raw_gsi))

        if raw_gsi is not None:
            # Deduplicate model suppression list (none by construction here).
            model_suppression = []
        else:
            # If factors all evaluated but a model-level endpoint issue blocked
            # the score, factors remain visible as diagnostic values and the
            # model-level reasons explain the suppression.
            seen: set[tuple[str, str, str]] = set()
            deduped: list[dict[str, Any]] = []
            for r in model_suppression:
                key = (r.get("code", ""), r.get("detail", ""), r.get("factor_id", ""))
                if key not in seen:
                    seen.add(key)
                    deduped.append(r)
            model_suppression = deduped

        # Smoothing uses actual elapsed minutes since the last valid smoothed
        # score. Suppressed snapshots never update the smoothing state.
        if raw_gsi is None:
            smoothed_gsi = None
            smoothing_out: dict[str, Any] = {
                "type": "irregular_interval_ema",
                "half_life_minutes": half_life,
                "reset_gap_minutes": float(smoothing_cfg["reset_gap_minutes"]),
                "formula": smoothing_cfg["formula"],
                "applied": False,
                "reset": False,
                "alpha": None,
                "delta_seconds": None,
                "previous_as_of": None,
                "previous_smoothed_gsi": None,
                "reason": "score_suppressed",
            }
        else:
            if last_smoothed is None:
                smoothed_gsi = raw_gsi
                smoothing_out = {
                    "type": "irregular_interval_ema",
                    "half_life_minutes": half_life,
                    "reset_gap_minutes": float(smoothing_cfg["reset_gap_minutes"]),
                    "formula": smoothing_cfg["formula"],
                    "applied": False,
                    "reset": False,
                    "alpha": None,
                    "delta_seconds": None,
                    "previous_as_of": None,
                    "previous_smoothed_gsi": None,
                    "reason": "first_valid_score",
                }
            else:
                delta_seconds = (ts - last_smoothed["ts"]).total_seconds()
                prev_iso = format_utc(last_smoothed["ts"])
                prev_value = last_smoothed["value"]
                if delta_seconds <= 0:
                    smoothed_gsi = raw_gsi
                    smoothing_out = {
                        "type": "irregular_interval_ema",
                        "half_life_minutes": half_life,
                        "reset_gap_minutes": float(smoothing_cfg["reset_gap_minutes"]),
                        "formula": smoothing_cfg["formula"],
                        "applied": False,
                        "reset": True,
                        "alpha": None,
                        "delta_seconds": delta_seconds,
                        "previous_as_of": prev_iso,
                        "previous_smoothed_gsi": _clean_float(prev_value, 8),
                        "reason": "non_positive_interval_reset",
                    }
                elif delta_seconds > reset_gap_seconds:
                    smoothed_gsi = raw_gsi
                    smoothing_out = {
                        "type": "irregular_interval_ema",
                        "half_life_minutes": half_life,
                        "reset_gap_minutes": float(smoothing_cfg["reset_gap_minutes"]),
                        "formula": smoothing_cfg["formula"],
                        "applied": False,
                        "reset": True,
                        "alpha": None,
                        "delta_seconds": delta_seconds,
                        "previous_as_of": prev_iso,
                        "previous_smoothed_gsi": _clean_float(prev_value, 8),
                        "reason": "gap_exceeded_reset",
                    }
                else:
                    alpha = 1.0 - 2.0 ** (-(delta_seconds / 60.0) / half_life)
                    smoothed_gsi = (1.0 - alpha) * prev_value + alpha * raw_gsi
                    smoothing_out = {
                        "type": "irregular_interval_ema",
                        "half_life_minutes": half_life,
                        "reset_gap_minutes": float(smoothing_cfg["reset_gap_minutes"]),
                        "formula": smoothing_cfg["formula"],
                        "applied": True,
                        "reset": False,
                        "alpha": _clean_float(alpha, 10),
                        "delta_seconds": delta_seconds,
                        "previous_as_of": prev_iso,
                        "previous_smoothed_gsi": _clean_float(prev_value, 8),
                        "reason": None,
                    }
            last_smoothed = {"ts": ts, "value": smoothed_gsi}

        endpoint_brief = {}
        for key in ENDPOINTS:
            ep = cycle["endpoints"][key]
            endpoint_brief[key] = {
                "ok": ep["ok"],
                "label": ep["label"],
                "source_ts": ep["source_ts_iso"],
                "age_seconds": _clean_float(ep["age_seconds"], 3),
                "error": ep["error"],
            }

        snap = {
            "schema_version": "gsi.snapshot/0.1",
            "cycle_id": cycle["cycle_id"],
            "as_of": cycle["as_of"],
            "config_id": cfg["config_id"],
            "model_id": cfg["model_id"],
            "model_version": cfg["model_version"],
            "display_name": cfg["display_name"],
            "config_sha256": cfg["_sha256"],
            "model_status": cfg["status"],
            "provisional": True,
            "suppressed": raw_gsi is None,
            "evaluated": raw_gsi is not None,
            "raw_gsi": _clean_float(raw_gsi, 8),
            "smoothed_gsi": _clean_float(smoothed_gsi, 8),
            "raw_direction": _dir_from_score(raw_gsi),
            "smoothed_direction": _dir_from_score(smoothed_gsi),
            "session": sess_info,
            "factors": factors_out,
            "excluded_factors": cfg.get("excluded_factors", []),
            "quality": {
                "required_endpoints": required_endpoints,
                "endpoints": endpoint_brief,
                "endpoint_issues": model_endpoint_issues,
                "required_set_skew_seconds": _clean_float(required_set_skew, 3),
                "required_set_max_source_age_seconds": _clean_float(required_set_max_age, 3),
                "limits": {
                    "max_source_age_seconds": float(quality["max_source_age_seconds"]),
                    "max_cross_endpoint_skew_seconds": float(quality["max_cross_endpoint_skew_seconds"]),
                    "anchor_max_lag_seconds": float(quality["anchor_max_lag_seconds"]),
                    "max_gap_seconds": float(quality["max_gap_seconds"]),
                },
                "quality_gate_ok": bool(quality_gate_ok),
            },
            "suppression_reasons": model_suppression if raw_gsi is None else [],
            "smoothing": smoothing_out,
            "normalization_policy": {
                "baseline_samples": int(norm_cfg["baseline_samples"]),
                "min_baseline_samples": min_n,
                "max_baseline_samples": max_n,
                "lookback_days": float(norm_cfg["lookback_days"]),
                "same_session_class": same_session,
                "strictly_prior": True,
                "mad_consistency_constant": mad_const,
                "overlap_disclosure": norm_cfg.get("overlap_disclosure"),
            },
        }
        snapshots.append(snap)
    return snapshots


def evaluate_all(
    cycles: list[dict[str, Any]],
    configs: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Evaluate every supplied config over the full cycle history.

    Returns {config_id: [snapshot, ...]} in chronological order. Re-evaluating
    from raw cycles keeps causal baselines exact and avoids incremental state
    drift; for a Step 0A session of a few hours this is fast (sub-second).
    When ``now`` is supplied, cycles whose observation timestamp is beyond the
    future-skew tolerance relative to ``now`` are excluded.
    """
    normalized = normalize_cycles(cycles, now=now)
    return {cfg["config_id"]: _evaluate_config(normalized, cfg) for cfg in configs}


def warmup_diagnostics(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Summarize feature readiness from the latest snapshot for UI displays."""
    if not snapshot:
        return {"ready": False, "features": []}
    features: list[dict[str, Any]] = []
    for factor in snapshot.get("factors", []):
        for sub in factor.get("subfeatures", []):
            features.append(
                {
                    "id": sub.get("id"),
                    "label": sub.get("label"),
                    "factor_id": factor.get("id"),
                    "factor_label": factor.get("label"),
                    "status": sub.get("status"),
                    "baseline_n": sub.get("baseline_n", 0),
                    "baseline_required": sub.get("baseline_required"),
                    "reason_code": (sub.get("reason") or {}).get("code") if sub.get("reason") else None,
                    "reason_detail": (sub.get("reason") or {}).get("detail") if sub.get("reason") else None,
                }
            )
    factor_ready = sum(1 for f in snapshot.get("factors", []) if f.get("status") == "OK")
    return {
        "ready": bool(snapshot.get("evaluated")),
        "factor_total": len(snapshot.get("factors", [])),
        "factor_ready": factor_ready,
        "features": features,
    }


def validate_snapshot_invariants(snaps: list[dict[str, Any]]) -> list[str]:
    """Return a list of invariant violations (used by tests and CLI)."""
    problems: list[str] = []
    for snap in snaps:
        if snap.get("suppressed"):
            if snap.get("raw_gsi") is not None or snap.get("smoothed_gsi") is not None:
                problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: suppressed snapshot has a score")
            continue
        if snap.get("raw_gsi") is None:
            problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: non-suppressed snapshot lacks raw score")
            continue
        contribs = [f.get("weighted_contribution_points") for f in snap["factors"]]
        if any(c is None for c in contribs):
            problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: missing contribution on scored snapshot")
            continue
        if abs(sum(contribs) - (snap["raw_gsi"] - 50.0)) > 1e-5:
            problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: contributions do not sum to raw-50")
        weights = [f["weight"] for f in snap["factors"]]
        if abs(sum(weights) - 1.0) > 1e-9:
            problems.append(f"{snap.get('config_id')}: active weights do not sum to 1")
        for f in snap["factors"]:
            if f["F"] is not None and not (-1.0 - 1e-9 <= f["F"] <= 1.0 + 1e-9):
                problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: factor F out of range")
            iw_sum = sum(float(s["internal_weight"]) for s in f["subfeatures"])
            if abs(iw_sum - 1.0) > 1e-9:
                problems.append(f"{snap.get('config_id')}: internal weights do not sum to 1")
        if not (0.0 <= snap["raw_gsi"] <= 100.0) or not (0.0 <= snap["smoothed_gsi"] <= 100.0):
            problems.append(f"{snap.get('config_id')} @ {snap.get('as_of')}: score outside [0, 100]")
    return problems
