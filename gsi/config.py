"""Versioned model configuration loader and validator."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ASSET_DEFINITIONS: dict[str, dict[str, Any]] = {
    "gold_usd": {
        "label": "Gold (XAU/USD)",
        "unit": "USD per troy ounce",
        "endpoints": ["gold_usd"],
    },
    "silver_usd": {
        "label": "Silver (XAG/USD)",
        "unit": "USD per troy ounce",
        "endpoints": ["silver_usd"],
    },
    "synthetic_usd_index": {
        "label": "Synthetic USD basket",
        "unit": "index level",
        "endpoints": [
            "eur_per_usd",
            "gbp_per_usd",
            "jpy_per_usd",
            "cad_per_usd",
            "chf_per_usd",
            "sek_per_usd",
        ],
        "note": "Synthetic USD basket — not official ICE DXY.",
    },
}


class ConfigError(ValueError):
    """Raised when a model configuration fails validation."""


def _close(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(float(a) - float(b)) <= tol


def validate_config(raw: dict[str, Any], source: str = "<memory>") -> dict[str, Any]:
    errors: list[str] = []

    def need(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)

    need(isinstance(raw, dict), "config must be a JSON object")
    if not isinstance(raw, dict):
        raise ConfigError(f"{source}: " + "; ".join(errors))

    need(raw.get("schema_version") == "gsi.model-config/0.1", "schema_version must be 'gsi.model-config/0.1'")
    model_id = raw.get("model_id")
    version = raw.get("model_version")
    config_id = raw.get("config_id")
    need(isinstance(model_id, str) and bool(model_id), "model_id is required")
    need(isinstance(version, str) and bool(version), "model_version is required")
    need(config_id == f"{model_id}@{version}", "config_id must equal model_id@model_version")
    for key in ("display_name", "short_name", "role", "status", "description"):
        need(isinstance(raw.get(key), str) and bool(raw.get(key)), f"{key} is required")

    score = raw.get("score") or {}
    need(score.get("aggregation") == "fixed_weight_sum", "score.aggregation must be fixed_weight_sum")
    need(score.get("missing_factor_policy") == "suppress_entire_model_no_renormalization",
         "score.missing_factor_policy must suppress_entire_model_no_renormalization")
    need(score.get("missing_subfeature_policy") == "factor_missing_no_imputation",
         "score.missing_subfeature_policy must be factor_missing_no_imputation")
    need(float(score.get("neutral", 0)) == 50.0, "score.neutral must be 50")
    need(float(score.get("span", 0)) == 50.0, "score.span must be 50")
    need(float(score.get("clip_z", 0)) > 0, "score.clip_z must be positive")
    clip_z = float(score.get("clip_z", 3.0))

    norm = raw.get("normalization") or {}
    need(norm.get("method") == "causal_rolling_robust_median_mad", "normalization.method must be causal_rolling_robust_median_mad")
    need(norm.get("zero_mad_fallback") == "feature_scale_floor", "normalization.zero_mad_fallback must be feature_scale_floor")
    need(_close(norm.get("mad_consistency_constant", 0), 1.4826), "mad_consistency_constant must be 1.4826")
    need(float(norm.get("lookback_days", 0)) > 0, "normalization.lookback_days must be positive")
    need(isinstance(norm.get("same_session_class"), bool), "same_session_class must be a boolean")
    need(norm.get("strictly_prior") is True, "strictly_prior must be true")
    min_n = int(norm.get("min_baseline_samples", 0) or 0)
    max_n = int(norm.get("max_baseline_samples", 0) or 0)
    policy_n = int(norm.get("baseline_samples", 0) or 0)
    need(min_n >= 1, "min_baseline_samples must be >= 1")
    need(max_n >= min_n, "max_baseline_samples must be >= min_baseline_samples")
    need(policy_n == max_n, "baseline_samples must equal max_baseline_samples for this prototype")
    need(min_n <= max_n, "min_baseline_samples must be <= max_baseline_samples")

    smoothing = raw.get("smoothing") or {}
    need(float(smoothing.get("half_life_minutes", 0)) > 0, "smoothing.half_life_minutes must be positive")
    need(float(smoothing.get("reset_gap_minutes", 0)) > 0, "smoothing.reset_gap_minutes must be positive")

    quality = raw.get("quality") or {}
    for key in ("max_source_age_seconds", "max_cross_endpoint_skew_seconds",
                "anchor_max_lag_seconds", "max_gap_seconds"):
        need(float(quality.get(key, 0)) > 0, f"quality.{key} must be positive")

    evidence = raw.get("evidence") or {}
    horizons = evidence.get("horizons_minutes")
    need(isinstance(horizons, list) and bool(horizons) and all(int(h) > 0 for h in horizons),
         "evidence.horizons_minutes must be a non-empty list of positive integers")
    need(float(evidence.get("resolution_tolerance_seconds", 0)) > 0,
         "evidence.resolution_tolerance_seconds must be positive")
    need(evidence.get("forward_return") == "simple", "evidence.forward_return must be simple")
    need(evidence.get("forward_price_asset") in ASSET_DEFINITIONS, "evidence.forward_price_asset must be a known asset")

    factors = raw.get("factors")
    need(isinstance(factors, list) and bool(factors), "factors must be a non-empty list")
    if isinstance(factors, list):
        factor_ids: set[str] = set()
        subfeature_ids: set[str] = set()
        weight_sum = 0.0
        for factor in factors:
            if not isinstance(factor, dict):
                errors.append("each factor must be an object")
                continue
            fid = factor.get("id")
            need(isinstance(fid, str) and bool(fid), "factor.id is required")
            need(fid not in factor_ids, f"duplicate factor id: {fid}")
            factor_ids.add(fid)
            weight = float(factor.get("weight", 0) or 0)
            need(weight > 0, f"factor {fid}: weight must be positive")
            weight_sum += weight
            need(factor.get("direction") in (-1, 1), f"factor {fid}: direction must be -1 or 1")
            asset = factor.get("asset")
            need(asset in ASSET_DEFINITIONS, f"factor {fid}: unknown asset {asset}")
            if asset in ASSET_DEFINITIONS:
                need(factor.get("required_endpoints") == ASSET_DEFINITIONS[asset]["endpoints"],
                     f"factor {fid}: required_endpoints must match asset definition for {asset}")
            subs = factor.get("subfeatures")
            need(isinstance(subs, list) and bool(subs), f"factor {fid}: subfeatures must be a non-empty list")
            if not isinstance(subs, list):
                continue
            internal_sum = 0.0
            prev_end = None
            for j, sub in enumerate(subs):
                if not isinstance(sub, dict):
                    errors.append(f"factor {fid}: each subfeature must be an object")
                    continue
                sid = sub.get("id")
                need(isinstance(sid, str) and bool(sid), f"factor {fid}: subfeature id is required")
                need(sid not in subfeature_ids, f"duplicate subfeature id: {sid}")
                subfeature_ids.add(sid)
                iw = float(sub.get("internal_weight", 0) or 0)
                need(iw > 0, f"subfeature {sid}: internal_weight must be positive")
                internal_sum += iw
                need(float(sub.get("scale_floor", 0) or 0) > 0, f"subfeature {sid}: scale_floor must be positive")
                need(float(sub.get("sanity_max_abs_return", 0) or 0) > 0,
                     f"subfeature {sid}: sanity_max_abs_return must be positive")
                interval = sub.get("interval_minutes_ago")
                valid_interval = (
                    isinstance(interval, list)
                    and len(interval) == 2
                    and all(isinstance(x, (int, float)) for x in interval)
                    and float(interval[0]) >= 0
                    and float(interval[0]) < float(interval[1])
                )
                need(valid_interval, f"subfeature {sid}: interval_minutes_ago must be [start, end] with start < end")
                if valid_interval:
                    start, end = float(interval[0]), float(interval[1])
                    if j == 0:
                        need(start == 0.0, f"factor {fid}: first subfeature interval must start at 0")
                    if prev_end is not None:
                        need(start == prev_end, f"factor {fid}: subfeature intervals must be contiguous and non-overlapping")
                    prev_end = end
            need(_close(internal_sum, 1.0), f"factor {fid}: internal weights sum to {internal_sum}, expected 1.0")
        need(_close(weight_sum, 1.0), f"factor weights sum to {weight_sum}, expected 1.0")

    excluded = raw.get("excluded_factors", [])
    need(isinstance(excluded, list), "excluded_factors must be a list")
    if isinstance(excluded, list):
        for item in excluded:
            need(isinstance(item, dict) and bool(item.get("id")) and bool(item.get("label")) and bool(item.get("reason")),
                 "each excluded factor needs id, label and reason")

    if errors:
        raise ConfigError(f"{source}: " + "; ".join(errors))
    return raw


def _canonical_bytes(raw: dict[str, Any]) -> bytes:
    return json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def load_config(path: Path) -> dict[str, Any]:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ConfigError(f"{path.name}: cannot read JSON: {exc}") from exc
    validated = validate_config(raw, source=path.name)
    cfg = dict(validated)
    cfg["_sha256"] = hashlib.sha256(_canonical_bytes(validated)).hexdigest()
    cfg["_source_file"] = path.name
    return cfg


def load_configs(config_dir: Path) -> list[dict[str, Any]]:
    config_dir = Path(config_dir)
    paths = sorted(p for p in config_dir.glob("*.json"))
    if not paths:
        raise ConfigError(f"no model configs found in {config_dir}")
    configs = [load_config(p) for p in paths]
    ids = [c["config_id"] for c in configs]
    if len(set(ids)) != len(ids):
        raise ConfigError("duplicate config_id values across config files")
    model_ids = [c["model_id"] for c in configs]
    if len(set(model_ids)) != len(model_ids):
        raise ConfigError("duplicate model_id values across config files")
    # Effective identity is (config_id, config_sha256). Callers that write
    # historical snapshots must also enforce DB-registered hash immutability
    # (see db.register_config_identity). Changing any effective parameter
    # requires a new model_version and therefore a new config_id.
    return configs


def assert_config_hash_unchanged(cfg: dict[str, Any], expected_sha256: str) -> None:
    """Raise ConfigError when an effective config no longer matches a pinned hash."""
    actual = cfg.get("_sha256")
    if actual != expected_sha256:
        raise ConfigError(
            f"config_id {cfg.get('config_id')} hash changed: expected {expected_sha256}, "
            f"got {actual}. Bump model_version / config_id instead of editing in place."
        )


def get_config(configs: list[dict[str, Any]], config_id: str) -> dict[str, Any]:
    for cfg in configs:
        if cfg["config_id"] == config_id:
            return cfg
    raise KeyError(config_id)


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return JSON-safe config metadata (hash included, internal path omitted)."""
    out = {k: v for k, v in cfg.items() if not k.startswith("_")}
    out["config_sha256"] = cfg["_sha256"]
    out["source_file"] = cfg["_source_file"]
    return out


def is_composite(cfg: dict[str, Any]) -> bool:
    return len(cfg["factors"]) > 1 or cfg["model_id"] != "gsi-momentum-baseline"


def model_config_by_filename(configs: list[dict[str, Any]], filename: str) -> dict[str, Any] | None:
    for cfg in configs:
        if cfg["_source_file"] == filename:
            return cfg
    return None
