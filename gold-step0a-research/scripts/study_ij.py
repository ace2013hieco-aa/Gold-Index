"""Study I (higher-timeframe momentum, incl. daily) and Study J (activity proxy)."""
from __future__ import annotations

import math
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_COND, B_DAILY, B_IC, Data, SPLIT_NAMES, SEED, assign_q, boot_ci, clean, cond_summary,
    group_day_stats, group_hit_stats, ic_test, pctile, save_study, two_group_day_stats,
    two_group_summary, two_sided_p, write_table,
)
from research_common import day_str, pearson, spearman, wilson_ci  # noqa: E402


def block_boot_ic(xs, ys, block, rng, B=B_DAILY):
    n = len(xs)
    if n < 40:
        return None, None
    nblocks = (n + block - 1) // block
    vals = []
    for _ in range(B):
        bx = []
        by = []
        for _ in range(nblocks):
            start = rng.randrange(n)
            for j in range(block):
                k = (start + j) % n
                bx.append(xs[k])
                by.append(ys[k])
        r = pearson(bx, by)
        if r is not None:
            vals.append(r)
    return boot_ci(vals)


def block_boot_diff(pa, pb, block, rng, B=B_DAILY):
    na, nb = len(pa), len(pb)
    if na < 20 or nb < 20:
        return None, None
    vals = []
    for _ in range(B):
        sa = 0.0
        cnta = 0
        for _ in range((na + block - 1) // block):
            start = rng.randrange(na)
            for j in range(block):
                sa += pa[(start + j) % na]
                cnta += 1
        sb = 0.0
        cntb = 0
        for _ in range((nb + block - 1) // block):
            start = rng.randrange(nb)
            for j in range(block):
                sb += pb[(start + j) % nb]
                cntb += 1
        vals.append(sa / cnta - sb / cntb)
    return boot_ci(vals)


def study_i(d, rng):
    t0 = time.perf_counter()
    F = d.F
    der = d.load_derived()
    arrs = {"ret_60m": F["ret_60m"], "ret_120m": F["ret_120m"], "ret_240m": der["ret_240m"]}
    intra_rows = []
    for s in range(3):
        idxs = d.select(12, s)
        yarr = d.T["fwd_60m"]
        rows_s = []
        for fname, arr in arrs.items():
            st = ic_test(idxs, arr, yarr, d.dayno, rng, boot=B_IC)
            row = {"split": SPLIT_NAMES[s], "horizon": "60m", "feature": fname}
            row.update(st)
            rows_s.append(row)
        assign_q(rows_s, "p")
        intra_rows.extend(rows_s)
    # ---- daily bars from 5m bars (trading-day rollover 17:00 ET) ----
    day_first = {}
    day_last = {}
    day_count = defaultdict(int)
    dayno = d.dayno
    for bi in range(d.n_bars):
        dn = dayno[bi]
        if dn not in day_first:
            day_first[dn] = bi
        day_last[dn] = bi
        day_count[dn] += 1
    keys = sorted(day_first)
    full = []
    for dn in keys:
        if day_count[dn] < 200:
            continue
        full.append((dn, d.c[day_last[dn]]))
    # exclude partial first/last trading days even if they pass the 200-bar test
    full = [x for x in full if x[0] not in (keys[0], keys[-1])]
    closes = [x[1] for x in full]
    days = [x[0] for x in full]
    dates = [day_str(x) for x in days]
    lags = [1, 5, 20, 60]
    pairs_by = {lag: {s: ([], []) for s in range(3)} for lag in lags}
    for lag in lags:
        for j in range(lag, len(full) - 1):
            x = (closes[j] / closes[j - lag] - 1.0) * 1e4
            y = (closes[j + 1] / closes[j] - 1.0) * 1e4
            ds = dates[j]
            s = 0 if ds < "2019-01-01" else (1 if ds < "2023-01-01" else 2)
            pairs_by[lag][s][0].append(x)
            pairs_by[lag][s][1].append(y)
    daily_rows = []
    for s in range(3):
        rows_s = []
        for lag in lags:
            xs, ys = pairs_by[lag][s]
            n = len(xs)
            if n < 40:
                continue
            r = pearson(xs, ys)
            sp = spearman(xs, ys)
            lo, hi = block_boot_ic(xs, ys, 21, rng, B=B_DAILY)
            hits = nz = 0
            for x, y in zip(xs, ys):
                if x == 0 or y == 0:
                    continue
                nz += 1
                if (x > 0) == (y > 0):
                    hits += 1
            z = math.atanh(r) * math.sqrt(n - 3) if r is not None and abs(r) < 1 else None
            rows_s.append({"split": SPLIT_NAMES[s], "lag_days": lag, "n": n,
                           "pearson": clean(r, 5), "ci_lo": clean(lo, 5), "ci_hi": clean(hi, 5),
                           "spearman": clean(sp, 5), "p_naive": clean(two_sided_p(z), 6),
                           "hit_pct": clean(100.0 * hits / nz, 2) if nz else None})
        assign_q(rows_s, "p_naive", "q")
        daily_rows.extend(rows_s)
    # daily quintile spreads for 5d and 20d momentum, train thresholds
    spread_rows = []
    for lag in (5, 20):
        xs_tr, ys_tr = pairs_by[lag][0]
        sx = sorted(xs_tr)
        lo_thr, hi_thr = pctile(sx, 0.2), pctile(sx, 0.8)
        for s in range(3):
            xs, ys = pairs_by[lag][s]
            top = [y for x, y in zip(xs, ys) if x > hi_thr]
            bot = [y for x, y in zip(xs, ys) if x < lo_thr]
            if len(top) < 15 or len(bot) < 15:
                continue
            ma = sum(top) / len(top)
            mb = sum(bot) / len(bot)
            se = math.sqrt(sum((v - ma) ** 2 for v in top) / (len(top) * (len(top) - 1))
                           + sum((v - mb) ** 2 for v in bot) / (len(bot) * (len(bot) - 1)))
            lo, hi = block_boot_diff(top, bot, 21, rng, B=B_DAILY)
            spread_rows.append({"split": SPLIT_NAMES[s], "lag_days": lag, "n_top": len(top), "n_bottom": len(bot),
                                "lo_threshold_bps": clean(lo_thr, 2), "hi_threshold_bps": clean(hi_thr, 2),
                                "mean_top_bps": clean(ma, 4), "mean_bottom_bps": clean(mb, 4),
                                "spread_bps": clean(ma - mb, 4), "se": clean(se, 4),
                                "p": clean(two_sided_p((ma - mb) / se) if se > 0 else None, 6),
                                "ci_lo": clean(lo, 4), "ci_hi": clean(hi, 4)})
    # BH q within split across lags x ??? (4 rows per split)
    for s in range(3):
        rows_s = [r for r in spread_rows if r["split"] == SPLIT_NAMES[s]]
        assign_q(rows_s, "p")
    write_table("I_intraday_240m.csv", intra_rows)
    write_table("I_daily_momentum.csv", daily_rows)
    write_table("I_daily_spreads.csv", spread_rows)
    print(f"  study I done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Intraday 4h momentum (ret_240m) vs next 60m on non-overlapping 60m samples. Daily momentum uses full trading days (>=200 five-minute bars, excluding first/last partial days), close-to-close trading-day returns, next-day forward return; split by signal-day date; CI = circular 21-day block bootstrap; p_naive = Fisher z assuming iid days.",
        "daily_days": len(full), "daily_first": dates[0] if dates else None, "daily_last": dates[-1] if dates else None,
        "intraday_240m": intra_rows, "daily_momentum": daily_rows, "daily_spreads": spread_rows,
    }


def study_j(d, rng):
    t0 = time.perf_counter()
    F = d.F
    act = F["activity_ratio_60m"]
    nraw = d.nraw
    ic_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for fname, arr in (("activity_ratio_60m", act), ("raw_50tick_bars", nraw)):
                st = ic_test(idxs, arr, yarr, d.dayno, rng, boot=B_IC)
                row = {"split": SPLIT_NAMES[s], "horizon": hname, "feature": fname}
                row.update(st)
                rows_s.append(row)
        assign_q(rows_s, "p")
        ic_rows.extend(rows_s)
    train_idx = d.select(6, 0)
    av = sorted(act[i] for i in train_idx if act[i] == act[i])
    nv = sorted(nraw[i] for i in train_idx if nraw[i] == nraw[i])
    a20, a80 = pctile(av, 0.2), pctile(av, 0.8)
    n20, n80 = pctile(nv, 0.2), pctile(nv, 0.8)
    r30 = F["ret_30m"]
    masks30 = {
        "high_activity_ratio": lambda i: act[i] == act[i] and act[i] > a80,
        "low_activity_ratio": lambda i: act[i] == act[i] and act[i] < a20,
        "high_raw_bar_count": lambda i: nraw[i] > n80,
        "low_raw_bar_count": lambda i: nraw[i] < n20,
        "up30_high_activity": lambda i: r30[i] == r30[i] and r30[i] > 0 and act[i] == act[i] and act[i] > a80,
        "up30_low_activity": lambda i: r30[i] == r30[i] and r30[i] > 0 and act[i] == act[i] and act[i] < a20,
        "down30_high_activity": lambda i: r30[i] == r30[i] and r30[i] < 0 and act[i] == act[i] and act[i] > a80,
        "down30_low_activity": lambda i: r30[i] == r30[i] and r30[i] < 0 and act[i] == act[i] and act[i] < a20,
    }
    rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for name, pred in masks30.items():
                if hname == "60m" and name not in ("high_activity_ratio", "low_activity_ratio",
                                                   "high_raw_bar_count", "low_raw_bar_count"):
                    continue
                cs, _ = cond_summary(group_day_stats(idxs, yarr, d.dayno, pred), rng, boot=B_COND)
                if cs["n"] < 5:
                    continue
                rows_s.append({"split": SPLIT_NAMES[s], "horizon": hname, "event": name,
                               "n": cs["n"], "days": cs["days"], "mean_bps": cs["mean_bps"],
                               "baseline_bps": cs["baseline_bps"], "diff_bps": cs["diff_bps"],
                               "se": cs["se"], "p": cs["p"], "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"]})
        assign_q(rows_s, "p")
        rows.extend(rows_s)
    write_table("J_activity_ic.csv", ic_rows)
    write_table("J_activity_events.csv", rows)
    print(f"  study J done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Activity proxy = number of raw 50-tick bars aggregated into each 5m bar (TickVolume is the constant placeholder 50 and is not used); activity_ratio_60m = current raw bar count / mean of prior 12 bars. High/low thresholds are train-split 20th/80th percentiles.",
        "train_thresholds": {"activity_ratio_q20": clean(a20, 4), "activity_ratio_q80": clean(a80, 4),
                             "raw_bars_q20": clean(n20, 4), "raw_bars_q80": clean(n80, 4)},
        "ic": ic_rows, "events": rows,
    }


def main():
    d = Data()
    rng = random.Random(SEED)
    out = {"I_higher_timeframe": study_i(d, rng), "J_activity": study_j(d, rng)}
    save_study("ij", out)


if __name__ == "__main__":
    main()
