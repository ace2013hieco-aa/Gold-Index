"""Evidence, calibration and session-boundary diagnostics for the GSI replay."""
from __future__ import annotations

import csv
import json
import math
import pickle
import statistics
import sys
from array import array
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    DEFAULT_BLOCK_GAP_SECONDS, N_GRID, OUT, REASON, SESSION_KEYS, SESSION_LABELS,
    SESSION_NAMES, TABLES, GRID_START, block_bootstrap_hit_interval, load_grid,
    ny_iso, ny_clock, quantile, resolve_forward_slot, timestamp_segment_lengths,
    utc_iso, write_csv,
)

HORIZONS = [15, 30, 60]
BOOTSTRAP_BLOCK_LENGTHS = (15, 60, 240)  # observation-index blocks (30s slots)
BOOTSTRAP_REPS = 500
BOOTSTRAP_SEED = 20261225
BOOTSTRAP_MAX_GAP_SECONDS = DEFAULT_BLOCK_GAP_SECONDS


def bootstrap_sensitivity_rows(
    mode: str,
    horizon_min: int,
    sample: str,
    hits: list[int],
    timestamps: list[float],
    *,
    excluded_not_evaluated: int,
    excluded_unresolved: int,
    excluded_neutral: int,
    excluded_not_in_sample: int = 0,
    sample_rule: str = "",
    block_lengths: tuple[int, ...] | list[int] | None = None,
    reps: int = BOOTSTRAP_REPS,
    seed: int = BOOTSTRAP_SEED,
    max_gap_seconds: float = BOOTSTRAP_MAX_GAP_SECONDS,
) -> list[dict]:
    """Run block-length sensitivity for one evidence sample.

    The input arrays contain only included directional resolved observations in
    chronological order; neutral, unresolved, non-evaluated and (for the greedy
    non-overlap sample) overlap-skipped cycles are excluded explicitly and their
    counts are carried in every output row.
    """
    base = {
        "mode": mode,
        "horizon_min": horizon_min,
        "sample": sample,
        "sample_rule": sample_rule,
        "excluded_not_evaluated": excluded_not_evaluated,
        "excluded_unresolved": excluded_unresolved,
        "excluded_neutral": excluded_neutral,
        "excluded_not_in_sample": excluded_not_in_sample,
        "included_directional": len(hits),
        "repetitions": reps,
        "seed": seed,
        "max_gap_seconds": float(max_gap_seconds),
        "interval_interpretation": (
            "Exploratory uncertainty interval under the chosen block-dependence model; "
            "not proof of predictive skill or statistical significance."
        ),
    }
    if not hits:
        return [{
            **base,
            "sample_n": 0,
            "total_trials": 0,
            "block_length_observations": None,
            "block_length_seconds_at_30s_grid": None,
            "resampling_unit": None,
            "observed_hit_rate_pct": None,
            "exploratory_interval_low_pct": None,
            "exploratory_interval_high_pct": None,
            "valid_resamples": 0,
            "resampled_total_trials": 0,
            "segment_count": 0,
            "max_segment_observations": 0,
            "status": "unavailable_no_included_directional_resolved_observations",
        }]
    n = len(hits)
    if timestamps is None:
        # No timestamp information supplied: the whole sequence is one segment.
        seg_lengths = [n]
    else:
        # Validate lengths/timestamps up front; explicit block_lengths are
        # checked later by block_bootstrap_hit_interval (invalid ones raise).
        try:
            seg_lengths = timestamp_segment_lengths(
                timestamps, max_gap_seconds, expected_n=n
            )
        except ValueError:
            # Preserve the helper's validation error when block_lengths are
            # explicit; otherwise the same ValueError is surfaced below.
            raise
    max_segment = max(seg_lengths) if seg_lengths else 0
    if block_lengths is None:
        # Choose block lengths that fit at least one contiguous segment. Long
        # missing-data gaps split the sample; never propose a block that would
        # have to bridge a gap.
        lengths = [x for x in BOOTSTRAP_BLOCK_LENGTHS if x <= max_segment]
        if len(lengths) < 2 and max_segment >= 2:
            alt = min(max_segment, max(2, n // 2))
            if alt in lengths:
                alt = 1 if alt != 1 else 2
            if alt <= max_segment:
                lengths.append(alt)
        if not lengths:
            lengths = [1]
        lengths = sorted(set(int(x) for x in lengths if int(x) <= max_segment or x == 1))
    else:
        lengths = sorted({int(x) for x in block_lengths})
        if not lengths:
            raise ValueError("block_lengths must not be empty")
    rows: list[dict] = []
    for block_length in lengths:
        out = block_bootstrap_hit_interval(
            hits, [1] * len(hits), block_length, reps=reps, seed=seed,
            timestamps=timestamps, max_gap_seconds=max_gap_seconds,
        )
        rows.append({
            **base,
            "sample_n": out["n"],
            "total_trials": out["total_trials"],
            "block_length_observations": out["block_length"],
            "block_length_seconds_at_30s_grid": out["block_length"] * 30,
            "resampling_unit": out["resampling_unit"],
            "observed_hit_rate_pct": round(out["observed_rate"] * 100, 3),
            "exploratory_interval_low_pct": round(out["exploratory_interval_low"] * 100, 3),
            "exploratory_interval_high_pct": round(out["exploratory_interval_high"] * 100, 3),
            "valid_resamples": out["valid_resamples"],
            "resampled_total_trials": out["resampled_total_trials"],
            "segment_count": out["segment_count"],
            "max_segment_observations": out["max_segment_observations"],
            "status": "ok",
        })
    return rows


def dist_block(values: list[float]) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0}
    sv = sorted(values)
    mean = math.fsum(sv) / n
    std = math.sqrt(math.fsum((x - mean) ** 2 for x in sv) / n)
    return {
        "n": n, "mean": round(mean, 4), "std": round(std, 4),
        "min": round(sv[0], 4), "p01": round(quantile(sv, 0.01), 4),
        "p05": round(quantile(sv, 0.05), 4), "p25": round(quantile(sv, 0.25), 4),
        "p50": round(quantile(sv, 0.50), 4), "p75": round(quantile(sv, 0.75), 4),
        "p95": round(quantile(sv, 0.95), 4), "p99": round(quantile(sv, 0.99), 4),
        "max": round(sv[-1], 4),
        "share_above_50_pct": round(sum(1 for x in sv if x > 50) / n * 100, 3),
        "share_below_50_pct": round(sum(1 for x in sv if x < 50) / n * 100, 3),
        "share_equal_50_pct": round(sum(1 for x in sv if x == 50) / n * 100, 3),
    }


def bucket_of(score: float) -> str:
    if score < 40:
        return "00-40"
    if score < 45:
        return "40-45"
    if score < 50:
        return "45-50"
    if score == 50:
        return "=50"
    if score < 55:
        return "50-55"
    if score < 60:
        return "55-60"
    return "60-100"


BUCKET_ORDER = ["00-40", "40-45", "45-50", "=50", "50-55", "55-60", "60-100"]


def hit_of(score: float, ret: float) -> int | None:
    if score > 50:
        return 1 if ret > 0 else 0
    if score < 50:
        return 1 if ret < 0 else 0
    return None


def corr_from_sums(n, sx, sy, sxx, syy, sxy):
    if n < 3:
        return None
    num = n * sxy - sx * sy
    den = math.sqrt(max(0.0, (n * sxx - sx * sx) * (n * syy - sy * sy)))
    return num / den if den > 0 else None


def main() -> None:
    payload = pickle.load((OUT / "gsi_replay.pkl").open("rb"))
    close, filled, seg, prefix, filled_idx, seg_ranges = load_grid()
    c = payload["c"]
    idx = payload["idx"]
    ts_arr = payload["ts"]
    if "obs" not in payload:
        raise SystemExit("replay pickle lacks effective observation timestamps; recompute from source data")
    obs_arr = payload["obs"]
    if len(ts_arr) != c or len(obs_arr) != c:
        raise SystemExit("replay timestamp arrays do not match cycle count")
    sess = payload["sess"]
    day_arr = payload["day"]
    modes = payload["modes"]

    def resolve(i0: int, horizon_min: int, obs_i0: float):
        j, _target, _obs_j = resolve_forward_slot(
            i0, horizon_min, obs_i0, filled, N_GRID, GRID_START
        )
        if j is None:
            return None
        if not (math.isfinite(close[i0]) and math.isfinite(close[j]) and close[i0] > 0):
            return None
        return j, close[j] / close[i0] - 1.0

    mode_rows = []
    dist_rows = []
    cov_rows = []
    reason_rows = []
    ev_rows = []
    bucket_rows = []
    sess_ev_rows = []
    trans_rows = []
    reopen_rows = []
    interval_rows = []
    bootstrap_rows: list[dict] = []
    summary = {
        "modes": {},
        "horizons_min": HORIZONS,
        "bootstrap": {
            "method": "block_bootstrap_hit_interval",
            "block_lengths_observations": list(BOOTSTRAP_BLOCK_LENGTHS),
            "repetitions": BOOTSTRAP_REPS,
            "seed": BOOTSTRAP_SEED,
            "max_gap_seconds_without_bridging": BOOTSTRAP_MAX_GAP_SECONDS,
            "interpretation": (
                "Exploratory uncertainty under a chosen block-dependence model; "
                "not proof of predictive skill or statistical significance."
            ),
        },
    }

    for mode in ("same_session", "continuous"):
        md = modes[mode]
        ev = md["evaluated"]
        sm = md["smooth"]
        raw = md["raw"]
        reason = md["reason"]
        n_ev = sum(ev)
        n_sup = c - n_ev
        eval_ci = [ci for ci in range(c) if ev[ci]]
        mode_rows.append({
            "mode": mode, "cycles": c, "evaluated": n_ev, "suppressed": n_sup,
            "evaluated_pct": round(n_ev / c * 100, 3),
            "first_cycle_bucket_start_utc": utc_iso(ts_arr[0]),
            "last_cycle_bucket_start_utc": utc_iso(ts_arr[-1]),
            "first_cycle_effective_obs_utc": utc_iso(obs_arr[0]),
            "last_cycle_effective_obs_utc": utc_iso(obs_arr[-1]),
            "first_evaluated_bucket_start_utc": utc_iso(ts_arr[eval_ci[0]]) if eval_ci else "",
            "last_evaluated_bucket_start_utc": utc_iso(ts_arr[eval_ci[-1]]) if eval_ci else "",
            "first_evaluated_effective_obs_utc": utc_iso(obs_arr[eval_ci[0]]) if eval_ci else "",
            "last_evaluated_effective_obs_utc": utc_iso(obs_arr[eval_ci[-1]]) if eval_ci else "",
        })
        # score distributions
        for kind, arr in (("smoothed", sm), ("raw", raw)):
            vals = [arr[ci] for ci in range(c) if ev[ci]]
            blk = dist_block(vals)
            dist_rows.append({"mode": mode, "score_kind": kind, **blk})
        # primary suppression reason counts (model-level first missing feature)
        rc = Counter(int(reason[ci]) for ci in range(c) if not ev[ci])
        for code in sorted(REASON):
            if code == 0:
                continue
            cnt = rc.get(code, 0)
            reason_rows.append({
                "mode": mode, "code": code, "reason": REASON[code], "cycles": cnt,
                "share_of_all_cycles_pct": round(cnt / c * 100, 3),
                "share_of_suppressed_pct": round(cnt / n_sup * 100, 3) if n_sup else 0.0,
            })

        # next evaluated cycle index at or after each cycle (for delay measures)
        next_eval = array("i", [-1]) * c
        nxt = -1
        for ci in range(c - 1, -1, -1):
            if ev[ci]:
                nxt = ci
            next_eval[ci] = nxt

        # session coverage
        for sid, name in enumerate(SESSION_NAMES):
            cis = [ci for ci in range(c) if sess[ci] == sid]
            if not cis:
                continue
            ev_cis = [ci for ci in cis if ev[ci]]
            first_cycle_ci = cis[0]
            first_eval_ci = ev_cis[0] if ev_cis else None
            cov_rows.append({
                "mode": mode, "session": name, "session_label": SESSION_LABELS[name],
                "cycles": len(cis), "evaluated": len(ev_cis),
                "evaluated_pct": round(len(ev_cis) / len(cis) * 100, 3),
                "first_cycle_bucket_start_utc": utc_iso(ts_arr[first_cycle_ci]),
                "first_cycle_effective_obs_utc": utc_iso(obs_arr[first_cycle_ci]),
                "first_cycle_ny": ny_iso(obs_arr[first_cycle_ci]),
                "first_evaluated_bucket_start_utc": utc_iso(ts_arr[first_eval_ci]) if first_eval_ci is not None else "",
                "first_evaluated_effective_obs_utc": utc_iso(obs_arr[first_eval_ci]) if first_eval_ci is not None else "",
                "first_evaluated_ny": ny_iso(obs_arr[first_eval_ci]) if first_eval_ci is not None else "",
                "first_score_delay_min": round((obs_arr[first_eval_ci] - obs_arr[first_cycle_ci]) / 60.0, 2) if first_eval_ci is not None else None,
            })

        # evidence by horizon
        for h in HORIZONS:
            n_res = n_unres = n_neutral = 0
            bull_n = bear_n = bull_hits = bear_hits = tot_hits = up_n = zero_n = down_n = 0
            bull_sum = bear_sum = sum_ret = 0.0
            sx = sy = sxx = syy = sxy = 0.0
            no_total = no_dir = no_hits = no_bull = no_bear = no_up = no_zero = no_down = 0
            no_neutral = 0
            no_sumret = no_bullsum = no_bearsum = 0.0
            next_allowed = -1
            all_boot_hits: list[int] = []
            all_boot_ts: list[float] = []
            no_boot_hits: list[int] = []
            no_boot_ts: list[float] = []
            day_stats: dict[int, list[int]] = {}
            buckets = {b: [0, 0, 0, 0, 0.0] for b in BUCKET_ORDER}  # n, dir, hits, neutral, sumret
            sess_stats = {name: [0, 0, 0, 0.0] for name in SESSION_KEYS}  # n, dir, hits, sumret
            for ci in range(c):
                if not ev[ci]:
                    continue
                i0 = idx[ci]
                res = resolve(i0, h, obs_arr[ci])
                if res is None:
                    n_unres += 1
                    continue
                j, ret = res
                n_res += 1
                if ret > 0:
                    up_n += 1
                elif ret == 0:
                    zero_n += 1
                else:
                    down_n += 1
                s = sm[ci]
                b = bucket_of(s)
                bk = buckets[b]
                bk[0] += 1; bk[4] += ret
                ss = sess_stats[SESSION_NAMES[sess[ci]]]
                ss[0] += 1; ss[3] += ret
                hres = hit_of(s, ret)
                sum_ret += ret
                sx += s; sy += ret; sxx += s * s; syy += ret * ret; sxy += s * ret
                if hres is None:
                    n_neutral += 1; bk[3] += 1
                else:
                    bk[1] += 1; bk[2] += hres
                    ss[1] += 1; ss[2] += hres
                    tot_hits += hres
                    all_boot_hits.append(hres)
                    all_boot_ts.append(float(obs_arr[ci]))
                    if s > 50:
                        bull_n += 1; bull_hits += hres; bull_sum += ret
                    else:
                        bear_n += 1; bear_hits += hres; bear_sum += ret
                    ds = day_stats.setdefault(day_arr[ci], [0, 0])
                    ds[0] += 1; ds[1] += hres
                # greedy non-overlapping sample
                if i0 >= next_allowed:
                    no_total += 1
                    no_sumret += ret
                    if ret > 0:
                        no_up += 1
                    elif ret == 0:
                        no_zero += 1
                    else:
                        no_down += 1
                    if hres is not None:
                        no_dir += 1; no_hits += hres
                        no_boot_hits.append(hres)
                        no_boot_ts.append(float(obs_arr[ci]))
                        if s > 50:
                            no_bull += 1; no_bullsum += ret
                        else:
                            no_bear += 1; no_bearsum += ret
                    else:
                        no_neutral += 1
                    next_allowed = j
            dirn = bull_n + bear_n
            hr = tot_hits / dirn if dirn else None
            no_hr = no_hits / no_dir if no_dir else None
            bootstrap_rows.extend(bootstrap_sensitivity_rows(
                mode, h, "all_directional", all_boot_hits, all_boot_ts,
                excluded_not_evaluated=n_sup, excluded_unresolved=n_unres,
                excluded_neutral=n_neutral,
                sample_rule="all evaluated directional resolved observations in chronological order",
            ))
            bootstrap_rows.extend(bootstrap_sensitivity_rows(
                mode, h, "nonoverlap_directional", no_boot_hits, no_boot_ts,
                excluded_not_evaluated=n_sup, excluded_unresolved=n_unres,
                excluded_neutral=no_neutral,
                excluded_not_in_sample=n_ev - no_total,
                sample_rule="greedy non-overlapping sample: take a scored cycle, then skip to the first scored cycle at/after its resolved outcome slot",
            ))
            day_rates = [ds[1] / ds[0] * 100 for ds in day_stats.values() if ds[0] >= (10 if h == 15 else 5 if h == 30 else 3)]
            up_share = up_n / n_res if n_res else None
            down_share = down_n / n_res if n_res else None
            # Zero-return outcomes are misses for both call directions.
            noskill_hits = (bull_n * up_share + bear_n * down_share) if (n_res and up_share is not None) else None
            noskill_rate = noskill_hits / dirn if (noskill_hits is not None and dirn) else None
            no_up_share = no_up / no_total if no_total else None
            no_down_share = no_down / no_total if no_total else None
            no_noskill_hits = (no_bull * no_up_share + no_bear * no_down_share) if (no_total and no_up_share is not None) else None
            no_noskill_rate = no_noskill_hits / no_dir if (no_noskill_hits is not None and no_dir) else None
            ev_rows.append({
                "mode": mode, "horizon_min": h,
                "scored_cycles": n_ev, "resolved": n_res, "unresolved": n_unres,
                "neutral": n_neutral, "directional": dirn, "hits": tot_hits,
                "excluded_not_evaluated": n_sup,
                "excluded_unresolved": n_unres,
                "excluded_neutral": n_neutral,
                "hit_rate_pct": round(hr * 100, 3) if hr is not None else None,
                "bootstrap_sensitivity_file": "gsi_hit_bootstrap_sensitivity.csv",
                "forward_up_share_pct": round(up_share * 100, 3) if up_share is not None else None,
                "forward_zero_n": zero_n,
                "noskill_expected_hit_rate_pct": round(noskill_rate * 100, 3) if noskill_rate is not None else None,
                "hit_edge_vs_noskill_pp": round((hr - noskill_rate) * 100, 3) if (hr is not None and noskill_rate is not None) else None,
                "mean_return_all_bps": round(sum_ret / n_res * 1e4, 4) if n_res else None,
                "bull_n": bull_n, "bull_hits": bull_hits,
                "bull_hit_rate_pct": round(bull_hits / bull_n * 100, 3) if bull_n else None,
                "bull_mean_return_bps": round(bull_sum / bull_n * 1e4, 4) if bull_n else None,
                "bear_n": bear_n, "bear_hits": bear_hits,
                "bear_hit_rate_pct": round(bear_hits / bear_n * 100, 3) if bear_n else None,
                "bear_mean_return_bps": round(bear_sum / bear_n * 1e4, 4) if bear_n else None,
                "bull_minus_bear_bps": round((bull_sum / bull_n - bear_sum / bear_n) * 1e4, 4) if bull_n and bear_n else None,
                "corr_smoothed_vs_forward": round(corr_from_sums(n_res, sx, sy, sxx, syy, sxy), 5) if n_res >= 3 else None,
                "nonoverlap_n": no_total, "nonoverlap_directional": no_dir, "nonoverlap_hits": no_hits,
                "nonoverlap_hit_rate_pct": round(no_hr * 100, 3) if no_hr is not None else None,
                "nonoverlap_neutral": no_neutral,
                "nonoverlap_mean_return_bps": round(no_sumret / no_total * 1e4, 4) if no_total else None,
                "nonoverlap_forward_up_share_pct": round(no_up_share * 100, 3) if no_up_share is not None else None,
                "nonoverlap_noskill_expected_hit_rate_pct": round(no_noskill_rate * 100, 3) if no_noskill_rate is not None else None,
                "nonoverlap_hit_edge_vs_noskill_pp": round((no_hr - no_noskill_rate) * 100, 3) if (no_hr is not None and no_noskill_rate is not None) else None,
                "nonoverlap_bull_mean_bps": round(no_bullsum / no_bull * 1e4, 4) if no_bull else None,
                "nonoverlap_bear_mean_bps": round(no_bearsum / no_bear * 1e4, 4) if no_bear else None,
                "day_hit_mean_pct": round(statistics.fmean(day_rates), 3) if day_rates else None,
                "day_hit_median_pct": round(statistics.median(day_rates), 3) if day_rates else None,
                "days_used": len(day_rates),
                "days_above_50_pct": round(sum(1 for x in day_rates if x > 50) / len(day_rates) * 100, 2) if day_rates else None,
            })
            for b in BUCKET_ORDER:
                bn, bd, bh, bneut, bsum = buckets[b]
                if bn == 0:
                    continue
                bucket_rows.append({
                    "mode": mode, "horizon_min": h, "score_bucket": b, "n": bn,
                    "share_pct": round(bn / n_res * 100, 3), "neutral": bneut,
                    "directional": bd, "hits": bh,
                    "hit_rate_pct": round(bh / bd * 100, 3) if bd else None,
                    "mean_return_bps": round(bsum / bn * 1e4, 4),
                })
            if h == 60:
                for name in SESSION_KEYS:
                    sn, sd, sh, ssum = sess_stats[name]
                    if sn == 0:
                        continue
                    sess_ev_rows.append({
                        "mode": mode, "horizon_min": h, "session": name,
                        "session_label": SESSION_LABELS[name], "resolved": sn,
                        "directional": sd, "hits": sh,
                        "hit_rate_pct": round(sh / sd * 100, 3) if sd else None,
                        "mean_return_all_bps": round(ssum / sn * 1e4, 4),
                    })

        # ---- reopen delays (effective-time gaps > 30 min) ----
        reopen_delays = []
        reopen_detail = []
        for ci in range(1, c):
            gap = obs_arr[ci] - obs_arr[ci - 1]
            if gap <= 30 * 60:
                continue
            ne = next_eval[ci]
            delay = (obs_arr[ne] - obs_arr[ci]) / 60.0 if ne >= 0 else None
            rec = {
                "mode": mode,
                "prev_cycle_bucket_start_utc": utc_iso(ts_arr[ci - 1]),
                "prev_cycle_effective_obs_utc": utc_iso(obs_arr[ci - 1]),
                "reopen_bucket_start_utc": utc_iso(ts_arr[ci]),
                "reopen_effective_obs_utc": utc_iso(obs_arr[ci]),
                "reopen_ny": ny_iso(obs_arr[ci]),
                "gap_hours": round(gap / 3600.0, 2),
                "first_score_bucket_start_utc": utc_iso(ts_arr[ne]) if ne >= 0 else "",
                "first_score_effective_obs_utc": utc_iso(obs_arr[ne]) if ne >= 0 else "",
                "delay_min": round(delay, 2) if delay is not None else None,
                "reopen_session": SESSION_NAMES[sess[ci]],
            }
            reopen_detail.append(rec)
            if delay is not None:
                reopen_delays.append(delay)
        if reopen_delays:
            sd = sorted(reopen_delays)
            reopen_rows.append({
                "mode": mode, "reopens": len(reopen_delays),
                "min_delay_min": round(sd[0], 2), "median_delay_min": round(statistics.median(sd), 2),
                "mean_delay_min": round(statistics.fmean(sd), 2),
                "p90_delay_min": round(quantile(sd, 0.90), 2), "max_delay_min": round(sd[-1], 2),
                "share_ge_55min_pct": round(sum(1 for x in sd if x >= 55) / len(sd) * 100, 2),
                "share_le_2min_pct": round(sum(1 for x in sd if x <= 2) / len(sd) * 100, 2),
                "reopen_sessions": dict(Counter(SESSION_NAMES[sess[ci]] for ci in range(1, c) if obs_arr[ci] - obs_arr[ci - 1] > 1800)),
            })
        # ---- intraday session transitions (effective-time consecutive cycles <=5 min apart) ----
        trans: dict[tuple[str, str], list[float]] = defaultdict(list)
        transition_outliers = []
        for ci in range(1, c):
            effective_gap = obs_arr[ci] - obs_arr[ci - 1]
            if effective_gap > 300 or sess[ci] == sess[ci - 1]:
                continue
            ne = next_eval[ci]
            delay_s = (obs_arr[ne] - obs_arr[ci]) if ne >= 0 else float("nan")
            trans[(SESSION_NAMES[sess[ci - 1]], SESSION_NAMES[sess[ci]])].append(delay_s)
            if delay_s > 60:
                transition_outliers.append({
                    "mode": mode,
                    "transition_bucket_start_utc": utc_iso(ts_arr[ci]),
                    "transition_effective_obs_utc": utc_iso(obs_arr[ci]),
                    "transition_ny": ny_iso(obs_arr[ci]),
                    "from_session": SESSION_NAMES[sess[ci - 1]], "to_session": SESSION_NAMES[sess[ci]],
                    "delay_s": round(delay_s, 1),
                    "first_score_effective_obs_utc": utc_iso(obs_arr[ne]) if ne >= 0 else "",
                    "last_cycle_before_s": round(effective_gap, 1),
                })
        write_csv(OUT / f"gsi_transition_delays_gt60s_{mode}.csv", transition_outliers)
        for (a, b), ds in sorted(trans.items()):
            good = [x for x in ds if not math.isnan(x)]
            sd = sorted(good)
            trans_rows.append({
                "mode": mode, "from_session": a, "to_session": b, "transitions": len(ds),
                "immediate_count": sum(1 for x in good if x <= 1),
                "immediate_pct": round(sum(1 for x in good if x <= 1) / len(good) * 100, 2) if good else None,
                "median_delay_s": round(statistics.median(good), 1) if good else None,
                "p90_delay_s": round(quantile(sd, 0.90), 1) if good else None,
                "max_delay_s": round(sd[-1], 1) if good else None,
                "delays_gt_60s": sum(1 for x in good if x > 60),
            })
        # ---- longest no-score intervals between consecutive evaluated cycles ----
        # prefix count of effective-time gaps > 30 min up to ci
        big_pref = [0] * c
        run = 0
        for ci in range(1, c):
            if obs_arr[ci] - obs_arr[ci - 1] > 1800:
                run += 1
            big_pref[ci] = run
        ev_ci = [ci for ci in range(c) if ev[ci]]
        gaps = []
        for a, b in zip(ev_ci, ev_ci[1:]):
            mins = (obs_arr[b] - obs_arr[a]) / 60.0
            if mins <= 5.0:
                continue
            crossed_raw_gap = big_pref[b] - big_pref[a] > 0
            gaps.append((mins, a, b, crossed_raw_gap))
        gaps.sort(reverse=True)
        total_gap_hours = sum(g[0] for g in gaps) / 60.0
        for mins, a, b, crossed in gaps[:12]:
            interval_rows.append({
                "mode": mode, "minutes_without_score": round(mins, 2),
                "prev_score_bucket_start_utc": utc_iso(ts_arr[a]),
                "prev_score_effective_obs_utc": utc_iso(obs_arr[a]),
                "prev_score_ny": ny_iso(obs_arr[a]),
                "next_score_bucket_start_utc": utc_iso(ts_arr[b]),
                "next_score_effective_obs_utc": utc_iso(obs_arr[b]),
                "next_score_ny": ny_iso(obs_arr[b]),
                "crosses_market_closure": "yes" if crossed else "no",
                "prev_session": SESSION_NAMES[sess[a]], "next_session": SESSION_NAMES[sess[b]],
            })
        summary["modes"][mode] = {
            "cycles": c, "evaluated": n_ev, "suppressed": n_sup,
            "evaluated_pct": round(n_ev / c * 100, 3),
            "suppressed_quote_hours": round(n_sup * 30.0 / 3600.0, 1),
            "no_score_gaps_gt_5min": len(gaps),
            "calendar_span_hours_in_gaps_gt_5min_incl_market_closures": round(total_gap_hours, 1),
            "median_noscore_gap_min": round(statistics.median([g[0] for g in gaps]), 2) if gaps else None,
            "max_noscore_gap_min": round(gaps[0][0], 2) if gaps else None,
            "suppression_reasons": dict(rc),
        }
        # save reopen detail separately
        write_csv(OUT / f"gsi_reopen_delays_{mode}.csv", reopen_detail)

    write_csv(TABLES / "gsi_mode_summary.csv", mode_rows)
    write_csv(TABLES / "gsi_score_distribution.csv", dist_rows)
    write_csv(TABLES / "gsi_session_coverage.csv", cov_rows)
    write_csv(TABLES / "gsi_suppression_reasons.csv", reason_rows)
    write_csv(TABLES / "gsi_evidence.csv", ev_rows)
    write_csv(TABLES / "gsi_score_buckets.csv", bucket_rows)
    write_csv(TABLES / "gsi_session_evidence.csv", sess_ev_rows)
    write_csv(TABLES / "gsi_session_transitions.csv", trans_rows)
    write_csv(TABLES / "gsi_reopen_delays_summary.csv", reopen_rows)
    write_csv(TABLES / "gsi_longest_noscore_intervals.csv", interval_rows)
    write_csv(TABLES / "gsi_hit_bootstrap_sensitivity.csv", bootstrap_rows)
    (OUT / "summary_gsi.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    print("\nEVIDENCE (hit_ci95 columns removed; see gsi_hit_bootstrap_sensitivity.csv for exploratory block-bootstrap intervals)")
    for r in ev_rows:
        print(r["mode"], r["horizon_min"], "res", r["resolved"], "dir", r["directional"],
              "hit%", r["hit_rate_pct"],
              "no%", r["nonoverlap_hit_rate_pct"], "noN", r["nonoverlap_directional"],
              "corr", r["corr_smoothed_vs_forward"], "dayHit%", r["day_hit_mean_pct"])
    print("\nBOOTSTRAP SENSITIVITY (exploratory under chosen block model, not significance)")
    for r in bootstrap_rows:
        print(r["mode"], r["horizon_min"], r["sample"], "n", r["sample_n"],
              "block", r["block_length_observations"], "->",
              r["exploratory_interval_low_pct"], r["exploratory_interval_high_pct"], r["status"])
    print("\nREOPEN")
    for r in reopen_rows:
        print(r)
    print("\nTRANSITIONS")
    for r in trans_rows:
        print(r["mode"], r["from_session"], "->", r["to_session"], "n", r["transitions"],
              "imm%", r["immediate_pct"], "median", r["median_delay_s"], "max", r["max_delay_s"], "gt60", r["delays_gt_60s"])
    print("\nSESSION COVERAGE")
    for r in cov_rows:
        print(r["mode"], r["session"], r["cycles"], r["evaluated"], r["evaluated_pct"], "first delay min", r["first_score_delay_min"])
    print("\nTOP NO-SCORE INTERVALS")
    for r in interval_rows[:14]:
        print(r["mode"], r["minutes_without_score"], r["prev_score_ny"], "->", r["next_score_ny"], r["crosses_market_closure"], r["prev_session"], r["next_session"])


if __name__ == "__main__":
    main()
