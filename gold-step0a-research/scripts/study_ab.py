"""Study A (5m momentum persistence) and Study B (momentum/reversal by horizon)."""
from __future__ import annotations

import math
import random
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_COND, B_IC, Data, HORIZONS, MOMENTUM_FEATURES, SPLIT_NAMES, SEED, assign_q, bh_fdr,
    clean, cond_summary, group_day_stats, group_hit_stats, ic_test, save_study, two_group_day_stats,
    two_group_summary, two_sided_p, write_table,
)


def study_a(d, rng):
    t0 = time.perf_counter()
    n_grid = d.n_grid
    gc, filled, bar_at, split = d.gc, d.gfilled, d.bar_at, d.split
    r1 = [math.nan] * n_grid
    zeros = 0
    valid = 0
    for gi in range(1, n_grid):
        if filled[gi] and filled[gi - 1]:
            v = gc[gi] / gc[gi - 1] - 1.0
            r1[gi] = v
            valid += 1
            if v == 0.0:
                zeros += 1
    # ---- autocorrelation at lags ----
    lags = [1, 2, 3, 4, 5, 6, 9, 12, 18, 24, 36, 48, 72, 144]
    acc = {s: {lag: [0, 0.0, 0.0, 0.0, 0.0, 0.0] for lag in lags} for s in range(3)}
    for lag in lags:
        a = acc
        for gi in range(lag + 1, n_grid):
            x = r1[gi]
            if x != x:
                continue
            y = r1[gi - lag]
            if y != y:
                continue
            bi = bar_at[gi]
            if bi < 0:
                continue
            s = split[bi]
            st = a[s][lag]
            st[0] += 1
            st[1] += x
            st[2] += y
            st[3] += x * x
            st[4] += y * y
            st[5] += x * y
    auto_rows = []
    zero_by_split = {}
    for s in range(3):
        rows_s = []
        for lag in lags:
            n, sx, sy, sxx, syy, sxy = acc[s][lag]
            if n < 100:
                continue
            cov = sxy / n - (sx / n) * (sy / n)
            vx = sxx / n - (sx / n) ** 2
            vy = syy / n - (sy / n) ** 2
            r = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
            se = 1.0 / math.sqrt(n)
            z = r / se if r is not None else None
            rows_s.append({
                "split": SPLIT_NAMES[s], "lag_bars": lag, "lag_minutes": lag * 5, "n_pairs": n,
                "autocorr": clean(r, 5), "se_naive": clean(se, 5),
                "p": clean(two_sided_p(z) if z is not None else None, 6),
            })
        assign_q(rows_s, "p")
        auto_rows.extend(rows_s)
        # zero-return share in this split
        n_s = z_s = 0
        for gi in range(1, n_grid):
            if r1[gi] == r1[gi]:
                bi = bar_at[gi]
                if bi >= 0 and split[bi] == s:
                    n_s += 1
                    if r1[gi] == 0.0:
                        z_s += 1
        zero_by_split[SPLIT_NAMES[s]] = {"n_returns": n_s, "zero_returns": z_s,
                                         "zero_pct": clean(100.0 * z_s / n_s, 2) if n_s else None}
    # ---- variance ratios on non-overlapping k-return blocks ----
    runs = []
    gi = 0
    while gi < n_grid:
        if not filled[gi]:
            gi += 1
            continue
        a = gi
        while gi + 1 < n_grid and filled[gi + 1]:
            gi += 1
        runs.append((a, gi))
        gi += 1
    vr_rows = []
    for s in range(3):
        # 1-bar variance for this split
        n1 = s1 = s2 = 0.0
        for gi in range(1, n_grid):
            v = r1[gi]
            if v != v:
                continue
            bi = bar_at[gi]
            if bi >= 0 and split[bi] == s:
                n1 += 1
                s1 += v
                s2 += v * v
        var1 = s2 / n1 - (s1 / n1) ** 2 if n1 > 1 else None
        rows_s = []
        for k in (2, 3, 6, 12, 24):
            n = 0
            sb = sb2 = 0.0
            for a, b in runs:
                m = a
                while m + k <= b:
                    end_bi = bar_at[m + k]
                    if end_bi >= 0 and split[end_bi] == s:
                        v = gc[m + k] / gc[m] - 1.0
                        n += 1
                        sb += v
                        sb2 += v * v
                    m += k
            if n < 50 or var1 is None or var1 <= 0:
                continue
            varb = sb2 / n - (sb / n) ** 2
            vr = varb / (k * var1)
            z = (vr - 1.0) / math.sqrt(2.0 * (2 * k - 1) * (k - 1) / (3.0 * k * n))
            rows_s.append({"split": SPLIT_NAMES[s], "k_bars": k, "k_minutes": k * 5, "n_blocks": n,
                           "variance_ratio": clean(vr, 5), "z": clean(z, 4),
                           "p": clean(two_sided_p(z), 6)})
        assign_q(rows_s, "p")
        vr_rows.extend(rows_s)
    # ---- sign transitions and run continuation ----
    trans_rows = []
    run_rows = []
    for s in range(3):
        cnt = defaultdict(int)
        run_stats = {name: {"n": 0, "sum": 0.0, "sum2": 0.0, "cont": 0} for name in ("after_3_up", "after_3_down", "all")}
        for a, b in runs:
            seq = [(gi, r1[gi]) for gi in range(a + 1, b + 1) if bar_at[gi] >= 0 and split[bar_at[gi]] == s]
            for j in range(len(seq) - 1):
                v0 = seq[j][1]
                v1 = seq[j + 1][1]
                c0 = "up" if v0 > 0 else ("down" if v0 < 0 else "zero")
                c1 = "up" if v1 > 0 else ("down" if v1 < 0 else "zero")
                cnt[(c0, c1)] += 1
                st = run_stats["all"]
                st["n"] += 1
                st["sum"] += v1 * 1e4
                st["sum2"] += (v1 * 1e4) ** 2
                if v1 > 0:
                    st["cont"] += 1
            # runs of >=3 identical signs: continuation into the next return
            sign_run = 0
            prev_sign = 0
            for j in range(len(seq)):
                v = seq[j][1]
                sg = 1 if v > 0 else (-1 if v < 0 else 0)
                if sg == 0:
                    sign_run = 0
                    prev_sign = 0
                    continue
                if sg == prev_sign:
                    sign_run += 1
                else:
                    sign_run = 1
                    prev_sign = sg
                if sign_run >= 3 and j + 1 < len(seq):
                    nxt = seq[j + 1][1]
                    nm = "after_3_up" if sg > 0 else "after_3_down"
                    st = run_stats[nm]
                    st["n"] += 1
                    st["sum"] += nxt * 1e4
                    st["sum2"] += (nxt * 1e4) ** 2
                    if (sg > 0 and nxt > 0) or (sg < 0 and nxt < 0):
                        st["cont"] += 1
        up = cnt[("up", "up")] + cnt[("up", "down")]
        dn = cnt[("down", "up")] + cnt[("down", "down")]
        nz = up + dn
        for name, hits, n in [
            ("P(next up | up)", cnt[("up", "up")], up),
            ("P(next down | up)", cnt[("up", "down")], up),
            ("P(next up | down)", cnt[("down", "up")], dn),
            ("P(next down | down)", cnt[("down", "down")], dn),
            ("P(next up | nonzero prior)", cnt[("up", "up")] + cnt[("down", "up")], nz),
        ]:
            if n:
                from research_lib import wilson_ci
                lo, hi = wilson_ci(hits, n)
                trans_rows.append({"split": SPLIT_NAMES[s], "transition": name, "n": n,
                                   "pct": clean(100.0 * hits / n, 2), "ci_lo": clean(100 * lo, 2),
                                   "ci_hi": clean(100 * hi, 2), "zero_after": cnt[("up", "zero")] + cnt[("down", "zero")]})
        for name in ("after_3_up", "after_3_down", "all"):
            st = run_stats[name]
            n = st["n"]
            if n < 10:
                continue
            mean = st["sum"] / n
            var = max(0.0, st["sum2"] / n - mean * mean)
            se = math.sqrt(var / n)
            run_rows.append({"split": SPLIT_NAMES[s], "condition": name, "n": n,
                             "mean_next_bps": clean(mean, 4), "se_naive": clean(se, 4),
                             "p": clean(two_sided_p(mean / se) if se > 0 else None, 6),
                             "continuation_pct": clean(100.0 * st["cont"] / n, 2) if name != "all" else None})
    write_table("A_autocorr.csv", auto_rows)
    write_table("A_variance_ratio.csv", vr_rows)
    write_table("A_sign_transitions.csv", trans_rows)
    write_table("A_run_continuation.csv", run_rows)
    print(f"  study A done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "5m close-to-close returns within contiguous filled grid slots; autocorrelation pairs overlap for lag>1 (naive SE shown); variance ratios use non-overlapping k-bar blocks; sign tests exclude zero returns.",
        "zero_return_pct": zero_by_split,
        "autocorr": auto_rows, "variance_ratio": vr_rows,
        "sign_transitions": trans_rows, "run_continuation": run_rows,
    }


def study_b(d, rng):
    t0 = time.perf_counter()
    ic_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in HORIZONS:
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for feat in MOMENTUM_FEATURES:
                st = ic_test(idxs, d.F[feat], yarr, d.dayno, rng, boot=B_IC)
                row = {"split": SPLIT_NAMES[s], "horizon": hname, "feature": feat}
                row.update(st)
                rows_s.append(row)
        assign_q(rows_s, "p")
        ic_rows.extend(rows_s)
    # sign-conditional forward returns after 30m up/down moves
    cond_rows = []
    for s in range(3):
        rows_s = []
        for hname in ("30m", "60m"):
            k = {"30m": 6, "60m": 12}[hname]
            idxs = d.select(k, s)
            yarr = d.T[{"30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
            r30 = d.F["ret_30m"]
            up = lambda i: r30[i] == r30[i] and r30[i] > 0
            dn = lambda i: r30[i] == r30[i] and r30[i] < 0
            tg = two_group_day_stats(idxs, yarr, d.dayno, up, dn)
            ts = two_group_summary(tg, rng, boot=B_COND)
            hu = group_hit_stats(idxs, yarr, up)
            hd = group_hit_stats(idxs, yarr, dn)
            rows_s.append({"split": SPLIT_NAMES[s], "horizon": hname, "group": "up30_minus_down30",
                           "n": ts["n_a"] + ts["n_b"], "days": ts["days"],
                           "mean_bps": ts["diff"], "baseline_bps": None, "diff_vs_all_bps": None,
                           "se": ts["se_diff"], "ci_lo": ts["diff_ci_lo"], "ci_hi": ts["diff_ci_hi"],
                           "p": ts["p_diff"], "pct_positive": None})
            for gname, mask, hit in (("up30", up, hu), ("down30", dn, hd)):
                cs, _ = cond_summary(group_day_stats(idxs, yarr, d.dayno, mask), rng, boot=B_COND)
                rows_s.append({"split": SPLIT_NAMES[s], "horizon": hname, "group": gname,
                               "n": cs["n"], "days": cs["days"], "mean_bps": cs["mean_bps"],
                               "baseline_bps": cs["baseline_bps"], "diff_vs_all_bps": cs["diff_bps"],
                               "se": cs["se"], "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                               "p": cs["p"], "pct_positive": hit["hit_pct"]})
        assign_q(rows_s, "p")
        cond_rows.extend(rows_s)
    write_table("B_horizon_ic.csv", ic_rows)
    write_table("B_sign_conditional.csv", cond_rows)
    print(f"  study B done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Non-overlapping forward windows (15m spaced 3 slots, 30m spaced 6, 60m spaced 12); same-split targets; 60-minute embargo at split boundaries. IC = Pearson; CI = day-block bootstrap (B=%d); q = BH FDR across 15 feature x horizon tests per split." % B_IC,
        "horizon_ic": ic_rows, "sign_conditional": cond_rows,
    }


def main():
    d = Data()
    rng = random.Random(SEED)
    out = {"A_momentum_persistence": study_a(d, rng), "B_horizon_momentum_reversal": study_b(d, rng)}
    save_study("ab", out)


if __name__ == "__main__":
    main()
