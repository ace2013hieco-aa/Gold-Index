"""Study E (volatility regimes) and Study F (session / time-of-day effects)."""
from __future__ import annotations

import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_COND, B_IC, Data, SPLIT_NAMES, SEED, assign_q, cond_summary, group_day_stats,
    ic_test, pctile, save_study, write_table,
)
from research_common import SESSION_NAMES, et_dt, wilson_ci  # noqa: E402


def sign_hit(idxs, xarr, yarr):
    n = h = 0
    for i in idxs:
        x = xarr[i]
        y = yarr[i]
        if x != x or y != y or x == 0 or y == 0:
            continue
        n += 1
        if (x > 0) == (y > 0):
            h += 1
    if n == 0:
        return None
    lo, hi = wilson_ci(h, n)
    return {"n": n, "hit_pct": 100.0 * h / n, "ci_lo": 100.0 * lo, "ci_hi": 100.0 * hi}


def study_e(d, rng):
    t0 = time.perf_counter()
    F = d.F
    train_idx = d.select(6, 0)
    vals = sorted(F["rv_60m"][i] for i in train_idx if F["rv_60m"][i] == F["rv_60m"][i])
    q33, q66 = pctile(vals, 1.0 / 3.0), pctile(vals, 2.0 / 3.0)
    regimes = [("low_vol", lambda i: F["rv_60m"][i] == F["rv_60m"][i] and F["rv_60m"][i] < q33),
               ("mid_vol", lambda i: F["rv_60m"][i] == F["rv_60m"][i] and q33 <= F["rv_60m"][i] <= q66),
               ("high_vol", lambda i: F["rv_60m"][i] == F["rv_60m"][i] and F["rv_60m"][i] > q66)]
    mean_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for rname, mask in regimes:
                cs, _ = cond_summary(group_day_stats(idxs, yarr, d.dayno, mask), rng, boot=B_COND)
                if cs["n"] < 5:
                    continue
                rows_s.append({
                    "split": SPLIT_NAMES[s], "horizon": hname, "regime": rname,
                    "n": cs["n"], "days": cs["days"], "mean_bps": cs["mean_bps"],
                    "baseline_bps": cs["baseline_bps"], "diff_bps": cs["diff_bps"],
                    "se": cs["se"], "p": cs["p"], "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                })
        assign_q(rows_s, "p")
        mean_rows.extend(rows_s)
    # momentum IC within volatility regimes (30m horizon) + vol features IC
    ic_within = []
    for s in range(3):
        idxs = d.select(6, s)
        yarr = d.T["fwd_30m"]
        rows_s = []
        for rname, mask in regimes:
            sub = [i for i in idxs if mask(i)]
            st = ic_test(sub, F["ret_30m"], yarr, d.dayno, rng, boot=150)
            row = {"split": SPLIT_NAMES[s], "regime": rname, "horizon": "30m", "feature": "ret_30m"}
            row.update(st)
            rows_s.append(row)
        assign_q(rows_s, "p")
        ic_within.extend(rows_s)
    vol_feats = ["rv_60m", "rv_5h", "rv_6h", "rv_12h", "rv_ratio_1h_12h", "atr_14_bps", "bb_width_20_bps"]
    feat_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for feat in vol_feats:
                st = ic_test(idxs, F[feat], yarr, d.dayno, rng, boot=B_IC)
                row = {"split": SPLIT_NAMES[s], "horizon": hname, "feature": feat}
                row.update(st)
                rows_s.append(row)
        assign_q(rows_s, "p")
        feat_rows.extend(rows_s)
    write_table("E_vol_regime.csv", mean_rows)
    write_table("E_vol_regime_ic.csv", ic_within)
    write_table("E_vol_features_ic.csv", feat_rows)
    print(f"  study E done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "rv_60m = std of trailing 12 five-minute returns (bps). Regime thresholds are train-split terciles (q33/q66) applied unchanged to validation and holdout. Tercile definition uses contiguous 5m slots, so first 60m of each session is excluded.",
        "train_thresholds": {"rv_60m_q33_bps": q33, "rv_60m_q66_bps": q66},
        "regime_means": mean_rows, "regime_momentum_ic": ic_within, "vol_feature_ic": feat_rows,
    }


def study_f(d, rng):
    t0 = time.perf_counter()
    F = d.F
    rows = []
    for s in range(3):
        idxs = d.select(6, s)
        yarr = d.T["fwd_30m"]
        rows_s = []
        # baseline row (all sessions)
        base_hit = sign_hit(idxs, F["ret_30m"], yarr)
        st_all = ic_test(idxs, F["ret_30m"], yarr, d.dayno, rng, boot=B_IC)
        rows_s.append({
            "split": SPLIT_NAMES[s], "session": "all", "n": st_all["n"], "mean_bps": None,
            "baseline_bps": None, "diff_bps": None, "se": None, "p_mean": None, "ci_lo": None, "ci_hi": None,
            "ic_pearson": st_all["pearson"], "ic_spearman": st_all["spearman"], "ic_n": st_all["n"],
            "ic_p": st_all["p"], "hit_pct": base_hit["hit_pct"] if base_hit else None,
            "hit_n": base_hit["n"] if base_hit else 0,
            "hit_ci_lo": base_hit["ci_lo"] if base_hit else None,
            "hit_ci_hi": base_hit["ci_hi"] if base_hit else None,
            "base_hit_pct": None,
        })
        for sid in range(1, 6):
            name = SESSION_NAMES[sid]
            mask = (lambda sid_: (lambda i: d.sess[i] == sid_))(sid)
            cs, _ = cond_summary(group_day_stats(idxs, yarr, d.dayno, mask), rng, boot=B_COND)
            sub = [i for i in idxs if d.sess[i] == sid]
            st = ic_test(sub, F["ret_30m"], yarr, d.dayno, rng, boot=150)
            hit = sign_hit(sub, F["ret_30m"], yarr)
            if cs["n"] < 5:
                continue
            rows_s.append({
                "split": SPLIT_NAMES[s], "session": name, "n": cs["n"],
                "mean_bps": cs["mean_bps"], "baseline_bps": cs["baseline_bps"],
                "diff_bps": cs["diff_bps"], "se": cs["se"], "p_mean": cs["p"],
                "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                "ic_pearson": st["pearson"], "ic_spearman": st["spearman"], "ic_n": st["n"],
                "ic_p": st["p"], "hit_pct": hit["hit_pct"] if hit else None,
                "hit_n": hit["n"] if hit else 0,
                "hit_ci_lo": hit["ci_lo"] if hit else None,
                "hit_ci_hi": hit["ci_hi"] if hit else None,
                "base_hit_pct": base_hit["hit_pct"] if base_hit else None,
            })
        assign_q(rows_s, "p_mean", "q_mean")
        assign_q(rows_s, "ic_p", "q_ic")
        rows.extend(rows_s)
    # hourly profile (selected 30m samples; ET hour of signal bar)
    hour_rows = []
    hour_acc = defaultdict(lambda: defaultdict(lambda: [0, 0.0, 0, 0, 0, 0.0]))
    for s in range(3):
        for i in d.select(6, s):
            y = d.T["fwd_30m"][i]
            x = F["ret_30m"][i]
            hh = et_dt(d.ts[i]).hour
            st = hour_acc[s][hh]
            st[0] += 1
            st[1] += y
            if x == x and x != 0 and y != 0:
                st[2] += 1
                if (x > 0) == (y > 0):
                    st[3] += 1
            r5 = F["ret_5m"][i]
            if r5 == r5:
                st[4] += 1
                st[5] += abs(r5)
    for s in range(3):
        for hh in range(24):
            st = hour_acc[s].get(hh)
            if not st or st[0] < 10:
                continue
            hour_rows.append({
                "split": SPLIT_NAMES[s], "et_hour": hh, "n": st[0], "mean_fwd30_bps": st[1] / st[0],
                "mom_hit_pct": 100.0 * st[3] / st[2] if st[2] else None, "hit_n": st[2],
                "mean_abs_ret5m_bps": st[5] / st[4] if st[4] else None,
            })
    write_table("F_session.csv", rows)
    write_table("F_hourly.csv", hour_rows)
    print(f"  study F done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "GSI session classes (ET, DST-aware): asia 19:00-03:00, london 03:00-08:00, overlap 08:00-12:00, new_york 12:00-17:00, off_hours 17:00-19:00. Mean 30m forward return by session, momentum IC (ret_30m vs fwd_30m) within session, directional hit rate (sign of fwd_30m matches sign of ret_30m) with Wilson CI.",
        "session_stats": rows, "hourly_profile": hour_rows,
    }


def main():
    d = Data()
    rng = random.Random(SEED)
    out = {"E_volatility_regime": study_e(d, rng), "F_session_time": study_f(d, rng)}
    save_study("ef", out)


if __name__ == "__main__":
    main()
