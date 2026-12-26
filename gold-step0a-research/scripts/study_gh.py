"""Study G (volatility-normalized momentum, RSI, GSI baseline proxy) and Study H (gaps)."""
from __future__ import annotations

import math
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_COND, B_IC, Data, SPLIT_NAMES, SEED, assign_q, boot_ci, clean, cond_summary,
    group_day_stats, group_hit_stats, ic_test, pctile, save_study, two_group_day_stats,
    two_group_summary, two_sided_p, write_table,
)
from research_common import wilson_ci  # noqa: E402


def signed_day_stats(idxs, xarr, yarr, dayno):
    """Per-day [n, sum(sign(x)*y), hits, nz, n_bull]."""
    days = {}
    for i in idxs:
        x = xarr[i]
        y = yarr[i]
        if x != x or y != y:
            continue
        d = dayno[i]
        st = days.get(d)
        if st is None:
            st = days[d] = [0, 0.0, 0, 0, 0]
        st[0] += 1
        if x > 0:
            st[4] += 1
            st[1] += y
        elif x < 0:
            st[1] -= y
        if x != 0 and y != 0:
            st[3] += 1
            if (x > 0) == (y > 0):
                st[2] += 1
    return days


def signed_summary(days, rng, boot=B_IC):
    dl = [st for st in days.values() if st[0] > 0]
    D = len(dl)
    n = sum(st[0] for st in dl)
    s = sum(st[1] for st in dl)
    nz = sum(st[3] for st in dl)
    hits = sum(st[2] for st in dl)
    nbull = sum(st[4] for st in dl)
    out = {"n": n, "days": D, "mean_signed_bps": None, "se": None, "p": None, "ci_lo": None,
           "ci_hi": None, "hit_pct": None, "hit_ci_lo": None, "hit_ci_hi": None, "hit_n": nz,
           "base_hit_pct": None, "bullish_pct": None}
    if n < 10 or D < 2:
        return out
    mean = s / n
    infl = [(st[1] - st[0] * mean) / n for st in dl]
    se = math.sqrt(D / (D - 1.0) * sum(v * v for v in infl))
    boots = []
    for _ in range(boot):
        nn = ss = 0.0
        for st in rng.choices(dl, k=D):
            nn += st[0]
            ss += st[1]
        if nn > 0:
            boots.append(ss / nn)
    lo, hi = boot_ci(boots)
    if nz:
        hlo, hhi = wilson_ci(hits, nz)
        out.update({"hit_pct": clean(100.0 * hits / nz, 2), "hit_ci_lo": clean(100 * hlo, 2),
                    "hit_ci_hi": clean(100 * hhi, 2)})
    out.update({"mean_signed_bps": clean(mean, 4), "se": clean(se, 4),
                "p": clean(two_sided_p(mean / se) if se > 0 else None, 6),
                "ci_lo": clean(lo, 4), "ci_hi": clean(hi, 4),
                "bullish_pct": clean(100.0 * nbull / n, 2)})
    return out


def study_g(d, rng):
    t0 = time.perf_counter()
    F = d.F
    der = d.load_derived()
    gsi_raw, gsi_smooth = der["gsi_raw"], der["gsi_smooth"]
    # ---- feature IC table ----
    feats = {"gsi_mom_raw": gsi_raw, "gsi_mom_smooth": gsi_smooth,
             "ret_30m_over_rv60": F["ret_30m_over_rv60"], "ret_60m_over_rv60": F["ret_60m_over_rv60"],
             "rsi_14": F["rsi_14"]}
    ic_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("15m", 3, "fwd_15m"), ("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for fname, arr in feats.items():
                st = ic_test(idxs, arr, yarr, d.dayno, rng, boot=B_IC)
                row = {"split": SPLIT_NAMES[s], "horizon": hname, "feature": fname}
                row.update(st)
                rows_s.append(row)
        assign_q(rows_s, "p")
        ic_rows.extend(rows_s)
    # ---- RSI extremes ----
    rsi = F["rsi_14"]
    rsi_events = [("rsi_ge_70", lambda i: rsi[i] == rsi[i] and rsi[i] >= 70.0, "short"),
                  ("rsi_le_30", lambda i: rsi[i] == rsi[i] and rsi[i] <= 30.0, "long"),
                  ("rsi_ge_75", lambda i: rsi[i] == rsi[i] and rsi[i] >= 75.0, "short"),
                  ("rsi_le_25", lambda i: rsi[i] == rsi[i] and rsi[i] <= 25.0, "long"),
                  ("rsi_ge_60", lambda i: rsi[i] == rsi[i] and rsi[i] >= 60.0, "short"),
                  ("rsi_le_40", lambda i: rsi[i] == rsi[i] and rsi[i] <= 40.0, "long")]
    rsi_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for ename, pred, direction in rsi_events:
                cs, _ = cond_summary(group_day_stats(idxs, yarr, d.dayno, pred), rng, boot=B_COND)
                if cs["n"] < 5:
                    continue
                hs = group_hit_stats(idxs, yarr, pred)
                rows_s.append({"split": SPLIT_NAMES[s], "horizon": hname, "event": ename,
                               "direction": direction, "n": cs["n"], "days": cs["days"],
                               "mean_bps": cs["mean_bps"], "baseline_bps": cs["baseline_bps"],
                               "diff_bps": cs["diff_bps"], "se": cs["se"], "p": cs["p"],
                               "ci_lo": cs["ci_lo"], "ci_hi": cs["ci_hi"],
                               "hit_pct": hs["hit_pct"], "base_hit_pct": hs["base_hit_pct"]})
        assign_q(rows_s, "p")
        rsi_rows.extend(rows_s)
    # ---- quintile long-short spreads (thresholds from train) ----
    spreads = []
    train30 = d.select(6, 0)
    thresholds = {}
    for fname, arr in feats.items():
        vals = sorted(arr[i] for i in train30 if arr[i] == arr[i])
        thresholds[fname] = (pctile(vals, 0.2), pctile(vals, 0.8))
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            for fname, arr in feats.items():
                lo, hi = thresholds[fname]
                top = lambda i, arr=arr, hi=hi: arr[i] == arr[i] and arr[i] > hi
                bot = lambda i, arr=arr, lo=lo: arr[i] == arr[i] and arr[i] < lo
                ts = two_group_summary(two_group_day_stats(idxs, yarr, d.dayno, top, bot), rng, boot=B_COND)
                if ts["n_a"] < 5 or ts["n_b"] < 5:
                    continue
                rows_s.append({"split": SPLIT_NAMES[s], "horizon": hname, "feature": fname,
                               "n_top": ts["n_a"], "n_bottom": ts["n_b"], "days": ts["days"],
                               "mean_top_bps": ts["mean_a"], "mean_bottom_bps": ts["mean_b"],
                               "spread_bps": ts["diff"], "se": ts["se_diff"], "p": ts["p_diff"],
                               "ci_lo": ts["diff_ci_lo"], "ci_hi": ts["diff_ci_hi"]})
        assign_q(rows_s, "p")
        spreads.extend(rows_s)
    # ---- GSI proxy directional (bullish > 0, bearish < 0) ----
    dir_rows = []
    for s in range(3):
        rows_s = []
        for hname, k, yname in (("15m", 3, "fwd_15m"), ("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")):
            idxs = d.select(k, s)
            yarr = d.T[yname]
            st = signed_summary(signed_day_stats(idxs, gsi_smooth, yarr, d.dayno), rng, boot=B_IC)
            # baseline up-share among nonzero
            nz = up = 0
            for i in idxs:
                y = yarr[i]
                if y != y or y == 0:
                    continue
                nz += 1
                if y > 0:
                    up += 1
            st.update({"split": SPLIT_NAMES[s], "horizon": hname,
                       "base_hit_pct": clean(100.0 * up / nz, 2) if nz else None})
            rows_s.append(st)
        assign_q(rows_s, "p")
        dir_rows.extend(rows_s)
    write_table("G_feature_ic.csv", ic_rows)
    write_table("G_rsi_extremes.csv", rsi_rows)
    write_table("G_quintile_spreads.csv", spreads)
    write_table("G_gsi_proxy.csv", dir_rows)
    print(f"  study G done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "GSI proxy: prototype 0.1.0 gold-momentum baseline on 5m bars (prior 30 same-session-class observations, robust median/MAD z with floors 2/3/5 bps, clip +-3, weights 0.4/0.35/0.25, 5m half-life EMA reset after >15m gaps). Directional test: long if smoothed score >0, short if <0; signed forward return = sign(score)*fwd. Quintile thresholds are train-split 20th/80th percentiles, applied unchanged out of sample.",
        "train_quintile_thresholds": {k: [clean(v[0], 4), clean(v[1], 4)] for k, v in thresholds.items()},
        "feature_ic": ic_rows, "rsi_extremes": rsi_rows, "quintile_spreads": spreads,
        "gsi_proxy_directional": dir_rows,
    }


def study_h(d, rng):
    t0 = time.perf_counter()
    ts, dayno, split, gidx = d.ts, d.dayno, d.split, d.gidx
    gc, go, prefix, c, o = d.gc, d.go, d.prefix, d.c, d.o
    # ---- intraday gaps: same trading day, previous bar 5-60 minutes earlier ----
    events = []
    next_gi = -10 ** 9
    for bi in range(1, d.n_bars):
        if dayno[bi] != dayno[bi - 1]:
            continue
        gap_s = ts[bi] - ts[bi - 1]
        if gap_s <= 300 or gap_s > 3600:
            continue
        gi = gidx[bi]
        if gi < next_gi:
            continue
        if gi + 12 >= d.n_grid:
            continue
        if not (prefix[gi + 7] - prefix[gi] == 7 and prefix[gi + 13] - prefix[gi] == 13):
            continue
        gap_bps = (o[bi] / c[bi - 1] - 1.0) * 1e4
        fwd30 = (gc[gi + 6] / go[gi] - 1.0) * 1e4
        fwd60 = (gc[gi + 12] / go[gi] - 1.0) * 1e4
        events.append((split[bi], dayno[bi], gap_bps, fwd30, fwd60, bi))
        next_gi = gi + 12
    train_abs = sorted(abs(e[2]) for e in events if e[0] == 0)
    gap_thr = pctile(train_abs, 0.5) if train_abs else 0.0
    intra_rows = []
    for s in range(3):
        ev = [e for e in events if e[0] == s]
        n = len(ev)
        days = len(set(e[1] for e in ev))
        row = {"split": SPLIT_NAMES[s], "n": n, "days": days,
               "mean_abs_gap_bps": clean(sum(abs(e[2]) for e in ev) / n, 3) if n else None,
               "corr_gap_fwd30": None, "p_corr30": None,
               "continuation30_bps": None, "se30": None, "p30": None, "ci30_lo": None, "ci30_hi": None,
               "continuation60_bps": None, "se60": None, "p60": None, "ci60_lo": None, "ci60_hi": None,
               "large_n": 0, "large_continuation30_bps": None, "large_se30": None, "large_p30": None}
        if n >= 10:
            gs = [e[2] for e in ev]
            f30 = [e[3] for e in ev]
            f60 = [e[4] for e in ev]
            from research_lib import pearson, fisher_p
            r = pearson(gs, f30)
            row["corr_gap_fwd30"] = clean(r, 5)
            row["p_corr30"] = clean(fisher_p(r, n), 6)
            for tag, fwd in (("30", f30), ("60", f60)):
                days_d = {}
                for e, y in zip(ev, fwd):
                    sg = 1.0 if e[2] > 0 else (-1.0 if e[2] < 0 else 0.0)
                    if sg == 0:
                        continue
                    st = days_d.setdefault(e[1], [0, 0.0])
                    st[0] += 1
                    st[1] += sg * y
                dl = [st for st in days_d.values() if st[0] > 0]
                N = sum(st[0] for st in dl)
                S = sum(st[1] for st in dl)
                D = len(dl)
                if N >= 5 and D >= 2:
                    mean = S / N
                    se = math.sqrt(D / (D - 1.0) * sum(((st[1] - st[0] * mean) / N) ** 2 for st in dl))
                    boots = []
                    for _ in range(B_COND):
                        nn = ss = 0.0
                        for st in rng.choices(dl, k=D):
                            nn += st[0]
                            ss += st[1]
                        if nn > 0:
                            boots.append(ss / nn)
                    lo, hi = boot_ci(boots)
                    row.update({f"continuation{tag}_bps": clean(mean, 4), f"se{tag}": clean(se, 4),
                                f"p{tag}": clean(two_sided_p(mean / se) if se > 0 else None, 6),
                                f"ci{tag}_lo": clean(lo, 4), f"ci{tag}_hi": clean(hi, 4)})
            large = [e for e in ev if abs(e[2]) > gap_thr]
            row["large_n"] = len(large)
            dl = {}
            for e in large:
                st = dl.setdefault(e[1], [0, 0.0])
                st[0] += 1
                st[1] += (1.0 if e[2] > 0 else -1.0) * e[3]
            N = sum(st[0] for st in dl.values())
            D = len(dl)
            if N >= 5 and D >= 2:
                S = sum(st[1] for st in dl.values())
                mean = S / N
                se = math.sqrt(D / (D - 1.0) * sum(((st[1] - st[0] * mean) / N) ** 2 for st in dl.values()))
                row.update({"large_continuation30_bps": clean(mean, 4), "large_se30": clean(se, 4),
                            "large_p30": clean(two_sided_p(mean / se) if se > 0 else None, 6)})
        intra_rows.append(row)
    # ---- daily reopen gap (first bar of each trading day vs prior day's last close) ----
    day_first = {}
    day_last = {}
    for bi in range(d.n_bars):
        dn = dayno[bi]
        if dn not in day_first:
            day_first[dn] = bi
        day_last[dn] = bi
    day_keys = sorted(day_first)
    reopen = []
    for a, b in zip(day_keys, day_keys[1:]):
        bi = day_first[b]
        prev_last = day_last[a]
        gi = gidx[bi]
        if gi + 12 >= d.n_grid or prefix[gi + 13] - prefix[gi] != 13:
            continue
        # exclude the final partial trading day (data ends mid-session)
        if bi == day_first[day_keys[-1]] and d.c[day_last[b]] != d.c[day_last[b]]:
            continue
        gap_bps = (o[bi] / c[prev_last] - 1.0) * 1e4
        fwd_h = (gc[gi + 12] / go[gi] - 1.0) * 1e4
        fwd_day = (c[day_last[b]] / go[gi] - 1.0) * 1e4
        reopen.append((split[bi], b, gap_bps, fwd_h, fwd_day, bi))
    train_abs = sorted(abs(e[2]) for e in reopen if e[0] == 0)
    reopen_thr = pctile(train_abs, 0.5) if train_abs else 0.0
    reopen_rows = []
    for s in range(3):
        ev = [e for e in reopen if e[0] == s]
        n = len(ev)
        row = {"split": SPLIT_NAMES[s], "n": n, "days": len(set(e[1] for e in ev)),
               "mean_abs_gap_bps": clean(sum(abs(e[2]) for e in ev) / n, 3) if n else None,
               "corr_gap_first_hour": None, "p_corr_hour": None,
               "continuation_hour_bps": None, "se_hour": None, "p_hour": None, "ci_hour_lo": None, "ci_hour_hi": None,
               "corr_gap_day": None, "p_corr_day": None,
               "continuation_day_bps": None, "se_day": None, "p_day": None, "ci_day_lo": None, "ci_day_hi": None,
               "large_n": 0, "large_continuation_hour_bps": None, "large_se_hour": None, "large_p_hour": None}
        if n >= 10:
            from research_lib import pearson, fisher_p
            gs = [e[2] for e in ev]
            fh = [e[3] for e in ev]
            fd = [e[4] for e in ev]
            r = pearson(gs, fh)
            row["corr_gap_first_hour"] = clean(r, 5)
            row["p_corr_hour"] = clean(fisher_p(r, n), 6)
            r2 = pearson(gs, fd)
            row["corr_gap_day"] = clean(r2, 5)
            row["p_corr_day"] = clean(fisher_p(r2, n), 6)
            for tag, fwd in (("hour", fh), ("day", fd)):
                days_d = {}
                for e, y in zip(ev, fwd):
                    sg = 1.0 if e[2] > 0 else (-1.0 if e[2] < 0 else 0.0)
                    if sg == 0:
                        continue
                    st = days_d.setdefault(e[1], [0, 0.0])
                    st[0] += 1
                    st[1] += sg * y
                dl = [st for st in days_d.values() if st[0] > 0]
                N = sum(st[0] for st in dl)
                D = len(dl)
                if N >= 5 and D >= 2:
                    S = sum(st[1] for st in dl)
                    mean = S / N
                    se = math.sqrt(D / (D - 1.0) * sum(((st[1] - st[0] * mean) / N) ** 2 for st in dl))
                    boots = []
                    for _ in range(B_COND):
                        nn = ss = 0.0
                        for st in rng.choices(dl, k=D):
                            nn += st[0]
                            ss += st[1]
                        if nn > 0:
                            boots.append(ss / nn)
                    lo, hi = boot_ci(boots)
                    row.update({f"continuation_{tag}_bps": clean(mean, 4), f"se_{tag}": clean(se, 4),
                                f"p_{tag}": clean(two_sided_p(mean / se) if se > 0 else None, 6),
                                f"ci_{tag}_lo": clean(lo, 4), f"ci_{tag}_hi": clean(hi, 4)})
            large = [e for e in ev if abs(e[2]) > reopen_thr]
            row["large_n"] = len(large)
            dl = {}
            for e in large:
                sg = 1.0 if e[2] > 0 else -1.0
                st = dl.setdefault(e[1], [0, 0.0])
                st[0] += 1
                st[1] += sg * e[3]
            N = sum(st[0] for st in dl.values())
            D = len(dl)
            if N >= 5 and D >= 2:
                S = sum(st[1] for st in dl.values())
                mean = S / N
                se = math.sqrt(D / (D - 1.0) * sum(((st[1] - st[0] * mean) / N) ** 2 for st in dl.values()))
                row.update({"large_continuation_hour_bps": clean(mean, 4), "large_se_hour": clean(se, 4),
                            "large_p_hour": clean(two_sided_p(mean / se) if se > 0 else None, 6)})
        reopen_rows.append(row)
    write_table("H_intraday_gaps.csv", intra_rows)
    write_table("H_daily_reopen.csv", reopen_rows)
    print(f"  study H done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "Intraday gap = first bar after a 5-60 minute same-trading-day hole inside a contiguous forward window; gap return = open/first close - 1; forward returns are measured from the gap bar open. Daily reopen = first bar of each trading day vs prior day's last close; forward hour = 12 slots from open, forward day = last bar close of the day. Continuation = mean(sign(gap) * forward return). Events are spaced >=60m apart (intraday) or one per day (reopen); day-block bootstrap CI.",
        "train_large_gap_threshold_bps": {"intraday": gap_thr, "daily_reopen": reopen_thr},
        "intraday_gaps": intra_rows, "daily_reopen": reopen_rows,
    }


def main():
    d = Data()
    rng = random.Random(SEED)
    out = {"G_normalized_momentum_gsi": study_g(d, rng), "H_gaps": study_h(d, rng)}
    save_study("gh", out)


if __name__ == "__main__":
    main()
