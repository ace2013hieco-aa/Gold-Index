"""Study C (breakouts / failed breakouts) and Study D (acceleration / pullback)."""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_COND, B_IC, Data, SPLIT_NAMES, SEED, assign_q, cond_summary, group_day_stats,
    group_hit_stats, ic_test, save_study, two_group_day_stats, two_group_summary,
    write_table, HORIZONS, pctile,
)


def make_flags(d):
    cache = {}

    def flags(i):
        f = cache.get(i)
        if f is not None:
            return f
        gi = d.gidx[i]
        gc, gh, gl, prefix = d.gc, d.gh, d.gl, d.prefix
        out = {}
        for n in (3, 6, 12, 24):
            if gi - n >= 0 and prefix[gi] - prefix[gi - n] == n:
                hi = max(gh[j] for j in range(gi - n, gi))
                lo = min(gl[j] for j in range(gi - n, gi))
                out[n] = (gc[gi] > hi, gc[gi] < lo)
            else:
                out[n] = (False, False)
        cache[i] = out
        return out
    return flags


def event_table(d, rng, events, horizons, table_name, q_group=True):
    """events: list of (name, predicate, direction note)."""
    rows = []
    for s in range(3):
        rows_s = []
        for hname in horizons:
            k = {"15m": 3, "30m": 6, "60m": 12}[hname]
            idxs = d.select(k, s)
            yarr = d.T[{"15m": "fwd_15m", "30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
            for name, pred, direction in events:
                days = group_day_stats(idxs, yarr, d.dayno, pred)
                cs, _ = cond_summary(days, rng, boot=B_COND)
                if cs["n"] < 5:
                    continue
                hs = group_hit_stats(idxs, yarr, pred)
                rows_s.append({
                    "split": SPLIT_NAMES[s], "horizon": hname, "event": name, "direction": direction,
                    "n": cs["n"], "days": cs["days"], "mean_bps": cs["mean_bps"],
                    "baseline_bps": cs["baseline_bps"], "diff_bps": cs["diff_bps"],
                    "se": cs["se"], "p": cs["p"], "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                    "se_diff": cs["se_diff"], "p_diff": cs["p_diff"],
                    "diff_ci_lo": cs["diff_ci_lo"], "diff_ci_hi": cs["diff_ci_hi"],
                    "hit_pct": hs["hit_pct"], "base_hit_pct": hs["base_hit_pct"],
                    "hit_edge_pp": hs["hit_edge_pp"],
                })
        if q_group:
            assign_q(rows_s, "p")
            assign_q(rows_s, "p_diff", "q_diff")
        rows.extend(rows_s)
    write_table(table_name, rows)
    return rows


def study_c(d, rng):
    t0 = time.perf_counter()
    flags = make_flags(d)
    F = d.F
    events = [
        ("breakout_60m", lambda i: F["breakout_60m"][i] == 1.0, "long"),
        ("failed_breakout_60m", lambda i: F["failed_breakout_60m"][i] == 1.0, "short"),
        ("near_high_60m", lambda i: F["dist_high_60m_bps"][i] == F["dist_high_60m_bps"][i] and F["dist_high_60m_bps"][i] > -10.0, "long"),
        ("near_low_60m", lambda i: F["dist_low_60m_bps"][i] == F["dist_low_60m_bps"][i] and F["dist_low_60m_bps"][i] < 10.0, "short"),
        ("breakout_15m", lambda i: flags(i)[3][0], "long"),
        ("breakdown_15m", lambda i: flags(i)[3][1], "short"),
        ("breakout_30m", lambda i: flags(i)[6][0], "long"),
        ("breakdown_30m", lambda i: flags(i)[6][1], "short"),
        ("breakout_120m", lambda i: flags(i)[24][0], "long"),
        ("breakdown_120m", lambda i: flags(i)[24][1], "short"),
    ]
    rows = event_table(d, rng, events, ["30m", "60m"], "C_breakout.csv")
    print(f"  study C done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Event = breakout_60m / failed_breakout_60m / near 60m high-low features, plus close above prior n-bar high (n=3,6,24) or below prior n-bar low. Forward returns are close-to-close, non-overlapping, per split; CI = day-block bootstrap; q = BH FDR within split across events x horizons.",
        "events": rows,
    }


def study_d(d, rng):
    t0 = time.perf_counter()
    F = d.F
    ic_rows = []
    for s in range(3):
        rows_s = []
        for hname in ("30m", "60m"):
            k = {"30m": 6, "60m": 12}[hname]
            idxs = d.select(k, s)
            yarr = d.T[{"30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
            for feat in ("accel_5_15", "accel_5_30"):
                st = ic_test(idxs, F[feat], yarr, d.dayno, rng, boot=B_IC)
                row = {"split": SPLIT_NAMES[s], "horizon": hname, "feature": feat}
                row.update(st)
                rows_s.append(row)
        assign_q(rows_s, "p")
        ic_rows.extend(rows_s)
    # train thresholds for acceleration quintiles (30m sample)
    train_idx = d.select(6, 0)
    a_vals = sorted(F["accel_5_30"][i] for i in train_idx if F["accel_5_30"][i] == F["accel_5_30"][i])
    q20 = pctile(a_vals, 0.2)
    q80 = pctile(a_vals, 0.8)
    r5, r30 = F["ret_5m"], F["ret_30m"]
    masks = {
        "up30_down5": lambda i: r30[i] == r30[i] and r5[i] == r5[i] and r30[i] > 0 and r5[i] < 0,
        "up30_up5": lambda i: r30[i] == r30[i] and r5[i] == r5[i] and r30[i] > 0 and r5[i] > 0,
        "down30_up5": lambda i: r30[i] == r30[i] and r5[i] == r5[i] and r30[i] < 0 and r5[i] > 0,
        "down30_down5": lambda i: r30[i] == r30[i] and r5[i] == r5[i] and r30[i] < 0 and r5[i] < 0,
        "accel_top_quintile": lambda i: F["accel_5_30"][i] == F["accel_5_30"][i] and F["accel_5_30"][i] > q80,
        "accel_bottom_quintile": lambda i: F["accel_5_30"][i] == F["accel_5_30"][i] and F["accel_5_30"][i] < q20,
    }
    rows = []
    pairs = [("up30_down5", "up30_up5", "pullback_minus_acceleration_up"),
             ("down30_up5", "down30_down5", "pullback_minus_acceleration_down")]
    for s in range(3):
        rows_s = []
        for hname in ("30m", "60m"):
            k = {"30m": 6, "60m": 12}[hname]
            idxs = d.select(k, s)
            yarr = d.T[{"30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
            for name, pred in masks.items():
                days = group_day_stats(idxs, yarr, d.dayno, pred)
                cs, _ = cond_summary(days, rng, boot=B_COND)
                if cs["n"] < 5:
                    continue
                rows_s.append({
                    "split": SPLIT_NAMES[s], "horizon": hname, "event": name,
                    "n": cs["n"], "days": cs["days"], "mean_bps": cs["mean_bps"],
                    "baseline_bps": cs["baseline_bps"], "diff_bps": cs["diff_bps"],
                    "se": cs["se"], "p": cs["p"], "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                })
            for a_name, b_name, label in pairs:
                tg = two_group_day_stats(idxs, yarr, d.dayno, masks[a_name], masks[b_name])
                ts = two_group_summary(tg, rng, boot=B_COND)
                if ts["n_a"] >= 5 and ts["n_b"] >= 5:
                    rows_s.append({
                        "split": SPLIT_NAMES[s], "horizon": hname, "event": label,
                        "n": ts["n_a"] + ts["n_b"], "days": ts["days"], "mean_bps": ts["diff"],
                        "baseline_bps": None, "diff_bps": None, "se": ts["se_diff"],
                        "p": ts["p_diff"], "ci_lo": ts["diff_ci_lo"], "ci_hi": ts["diff_ci_hi"],
                    })
        assign_q(rows_s, "p")
        rows.extend(rows_s)
    write_table("D_acceleration_ic.csv", ic_rows)
    write_table("D_acceleration_events.csv", rows)
    print(f"  study D done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Acceleration = 5m return minus 30m (or 15m) return per minute. Pullback vs acceleration conditions use the sign of the trailing 5m and 30m returns. Quintile thresholds from train split only.",
        "train_thresholds": {"accel_5_30_q20": q20, "accel_5_30_q80": q80},
        "ic": ic_rows, "events": rows,
    }


def main():
    d = Data()
    rng = random.Random(SEED)
    out = {"C_breakout": study_c(d, rng), "D_acceleration": study_d(d, rng)}
    save_study("cd", out)


if __name__ == "__main__":
    main()
