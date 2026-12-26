"""Study L: robustness, holdout gates, tail sensitivity and multiple-testing ledger.

Reads the tidy tables produced by studies A-K, builds a global Benjamini-Hochberg
FDR ledger per split, screens for effects that replicate with the same sign in
train, validation and holdout, evaluates pre-registered candidate gates, and
tests year-by-year stability and tail dependence of the key signals.
"""
from __future__ import annotations

import csv
import math
import random
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_STRAT, Data, SPLIT_NAMES, SEED, assign_q, bh_fdr, boot_ci, clean, pctile,
    save_study, two_sided_p, write_table,
)
from research_common import TABLES, UTC, day_str, et_dt, pearson, spearman, wilson_ci  # noqa: E402

NAN = math.nan
SPLITS = ["train", "validation", "holdout"]


def read_table(name):
    p = TABLES / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def num(v):
    if v is None or v == "" or v == "None":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


# --------------------------------------------------------------------------
# 1. global multiple-testing ledger
# --------------------------------------------------------------------------
def collect_ledger():
    """One row per (study, effect, split, metric) with p-value and estimate."""
    rows = []

    def add(study, effect, split, metric, p, est, note=""):
        p = num(p)
        if p is None or split not in SPLITS:
            return
        rows.append({"study": study, "effect": effect, "split": split, "metric": metric,
                     "p": p, "estimate": num(est), "note": note})

    # A
    for r in read_table("A_autocorr.csv"):
        add("A", f"autocorr_lag{r['lag_bars']}", r["split"], "autocorr", r["p"], r["autocorr"])
    for r in read_table("A_variance_ratio.csv"):
        add("A", f"variance_ratio_k{r['k_bars']}", r["split"], "vr_minus_1", r["p"],
            (num(r["variance_ratio"]) - 1.0) if num(r["variance_ratio"]) is not None else None)
    for r in read_table("A_run_continuation.csv"):
        if r["condition"] != "all":
            add("A", f"run_continuation_{r['condition']}", r["split"], "mean_next_bps", r["p"], r["mean_next_bps"])
    # B
    for r in read_table("B_horizon_ic.csv"):
        add("B", f"ic_{r['feature']}_fwd{r['horizon']}", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("B_sign_conditional.csv"):
        add("B", f"signcond_{r['group']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
    # C
    for r in read_table("C_breakout.csv"):
        add("C", f"event_{r['event']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
        add("C", f"event_{r['event']}_fwd{r['horizon']}", r["split"], "diff_vs_all", r["p_diff"], r["diff_bps"])
    # D
    for r in read_table("D_acceleration_ic.csv"):
        add("D", f"ic_{r['feature']}_fwd{r['horizon']}", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("D_acceleration_events.csv"):
        add("D", f"event_{r['event']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
    # E
    for r in read_table("E_vol_regime.csv"):
        add("E", f"regime_{r['regime']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
    for r in read_table("E_vol_regime_ic.csv"):
        add("E", f"ic_ret30_in_{r['regime']}", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("E_vol_features_ic.csv"):
        add("E", f"ic_{r['feature']}_fwd{r['horizon']}", r["split"], "pearson", r["p"], r["pearson"])
    # F
    for r in read_table("F_session.csv"):
        if r["session"] == "all":
            continue
        add("F", f"session_{r['session']}_mean_fwd30", r["split"], "mean_bps", r["p_mean"], r["mean_bps"])
        add("F", f"session_{r['session']}_ic_ret30_fwd30", r["split"], "pearson", r["ic_p"], r["ic_pearson"])
    # G
    for r in read_table("G_feature_ic.csv"):
        add("G", f"ic_{r['feature']}_fwd{r['horizon']}", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("G_rsi_extremes.csv"):
        add("G", f"rsi_{r['event']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
    for r in read_table("G_quintile_spreads.csv"):
        add("G", f"quintile_{r['feature']}_fwd{r['horizon']}", r["split"], "spread_bps", r["p"], r["spread_bps"])
    for r in read_table("G_gsi_proxy.csv"):
        add("G", f"gsi_directional_fwd{r['horizon']}", r["split"], "mean_signed_bps", r["p"], r["mean_signed_bps"])
    # H
    for r in read_table("H_intraday_gaps.csv"):
        add("H", "intraday_gap_continuation_fwd30", r["split"], "mean_bps", r["p30"], r["continuation30_bps"])
        add("H", "intraday_gap_continuation_fwd60", r["split"], "mean_bps", r["p60"], r["continuation60_bps"])
        add("H", "intraday_gap_corr_fwd30", r["split"], "pearson", r["p_corr30"], r["corr_gap_fwd30"])
        add("H", "intraday_large_gap_continuation_fwd30", r["split"], "mean_bps", r["large_p30"], r["large_continuation30_bps"])
    for r in read_table("H_daily_reopen.csv"):
        add("H", "reopen_gap_continuation_hour", r["split"], "mean_bps", r["p_hour"], r["continuation_hour_bps"])
        add("H", "reopen_gap_continuation_day", r["split"], "mean_bps", r["p_day"], r["continuation_day_bps"])
        add("H", "reopen_gap_corr_hour", r["split"], "pearson", r["p_corr_hour"], r["corr_gap_first_hour"])
        add("H", "reopen_gap_corr_day", r["split"], "pearson", r["p_corr_day"], r["corr_gap_day"])
        add("H", "reopen_large_gap_continuation_hour", r["split"], "mean_bps", r["large_p_hour"], r["large_continuation_hour_bps"])
    # I
    for r in read_table("I_intraday_240m.csv"):
        add("I", f"ic_{r['feature']}_fwd60", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("I_daily_momentum.csv"):
        add("I", f"daily_ic_lag{r['lag_days']}", r["split"], "pearson", r["p_naive"], r["pearson"])
    for r in read_table("I_daily_spreads.csv"):
        add("I", f"daily_spread_lag{r['lag_days']}", r["split"], "spread_bps", r["p"], r["spread_bps"])
    # J
    for r in read_table("J_activity_ic.csv"):
        add("J", f"ic_{r['feature']}_fwd{r['horizon']}", r["split"], "pearson", r["p"], r["pearson"])
    for r in read_table("J_activity_events.csv"):
        add("J", f"event_{r['event']}_fwd{r['horizon']}", r["split"], "mean_bps", r["p"], r["mean_bps"])
    # K
    for r in read_table("K_cost_sensitivity.csv"):
        add("K", f"strategy_{r['strategy']}_{r['horizon']}", r["split"], "gross_exec_bps", r["p"], r["gross_executable_bps"])
    return rows


def ledger_summary(rows):
    by_split = {}
    for s in SPLITS:
        sub = [r for r in rows if r["split"] == s]
        ps = [r["p"] for r in sub]
        qs = bh_fdr(ps)
        for r, q in zip(sub, qs):
            r["q_global"] = q
        sig_p = sum(1 for r in sub if r["p"] < 0.05)
        sig_q = sum(1 for r in sub if r["q_global"] is not None and r["q_global"] < 0.05)
        by_split[s] = {"tests": len(sub), "p_lt_0_05": sig_p, "q_lt_0_05": sig_q,
                       "p_lt_0_05_pct": clean(100.0 * sig_p / len(sub), 2) if sub else None,
                       "expected_false_positives_at_0_05": clean(0.05 * len(sub), 1)}
    # global across all splits
    all_p = [r["p"] for r in rows]
    all_q = bh_fdr(all_p)
    for r, q in zip(rows, all_q):
        r["q_all_splits"] = q
    survivors = sorted([r for r in rows if r["q_global"] is not None and r["q_global"] < 0.05],
                       key=lambda r: (r["split"], r["q_global"]))
    return by_split, survivors


# --------------------------------------------------------------------------
# 2. replication screen
# --------------------------------------------------------------------------
def replication_screen(rows):
    """Effect keys present in all three splits; check sign and significance."""
    by_effect = defaultdict(dict)
    for r in rows:
        key = (r["study"], r["effect"], r["metric"])
        by_effect[key][r["split"]] = r
    out = []
    for (study, effect, metric), d in sorted(by_effect.items()):
        if not all(s in d for s in SPLITS):
            continue
        est = [d[s]["estimate"] for s in SPLITS]
        if any(v is None for v in est):
            continue
        signs = [1 if v > 0 else (-1 if v < 0 else 0) for v in est]
        sign_consistent = signs[0] != 0 and signs[0] == signs[1] == signs[2]
        q = [d[s]["q_global"] for s in SPLITS]
        p = [d[s]["p"] for s in SPLITS]
        out.append({
            "study": study, "effect": effect, "metric": metric,
            "train_est": clean(est[0], 4), "validation_est": clean(est[1], 4), "holdout_est": clean(est[2], 4),
            "train_p": clean(p[0], 6), "validation_p": clean(p[1], 6), "holdout_p": clean(p[2], 6),
            "train_q_global": clean(q[0], 5), "validation_q_global": clean(q[1], 5), "holdout_q_global": clean(q[2], 5),
            "sign_consistent": sign_consistent,
            "sig_train": p[0] < 0.05, "sig_validation": p[1] < 0.05, "sig_holdout": p[2] < 0.05,
            "sig_all_three_p": p[0] < 0.05 and p[1] < 0.05 and p[2] < 0.05 and sign_consistent,
            "sig_all_three_q_global": all(v is not None and v < 0.05 for v in q) and sign_consistent,
            "sig_validation_and_holdout_q_global": (q[1] is not None and q[1] < 0.05 and q[2] is not None and q[2] < 0.05 and sign_consistent),
        })
    return out


# --------------------------------------------------------------------------
# 3. year-by-year stability and era robustness
# --------------------------------------------------------------------------
def year_of(ts):
    return datetime.fromtimestamp(ts, tz=UTC).year


def year_stability(d, der):
    F = d.F
    gsi = der["gsi_smooth"]
    gc, go = d.gc, d.go
    rows = []
    # signals: (name, feature array, horizon, k, mode)
    signals = [
        ("ret_5m_ic_fwd15", F["ret_5m"], "15m", 3, "ic"),
        ("ret_30m_ic_fwd30", F["ret_30m"], "30m", 6, "ic"),
        ("ret_60m_ic_fwd60", F["ret_60m"], "60m", 12, "ic"),
        ("rsi_14_ic_fwd30", F["rsi_14"], "30m", 6, "ic"),
        ("gsi_smooth_ic_fwd30", gsi, "30m", 6, "ic"),
        ("gsi_smooth_dir_exec_fwd30", gsi, "30m", 6, "dir_exec"),
        ("mom30_sign_exec_fwd30", F["ret_30m"], "30m", 6, "dir_exec"),
    ]
    # precompute per-year buckets using non-overlapping samples across full span
    for name, arr, hname, k, mode in signals:
        yname = {"15m": "fwd_15m", "30m": "fwd_30m", "60m": "fwd_60m"}[hname]
        yarr = d.T[yname]
        # build non-overlapping samples per split then group by year
        buckets = defaultdict(lambda: {"xs": [], "ys": [], "signed": [], "exec": [], "hits": 0, "nz": 0})
        for s in range(3):
            for i in d.select(k, s):
                y = yarr[i]
                x = arr[i]
                if y != y or x != x:
                    continue
                yr = year_of(d.ts[i])
                b = buckets[yr]
                b["xs"].append(x)
                b["ys"].append(y)
                if mode == "dir_exec":
                    sg = 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)
                    if sg == 0:
                        continue
                    gi = d.gidx[i]
                    ex = sg * (gc[gi + k] / go[gi + 1] - 1.0) * 1e4
                    b["signed"].append(ex)
                    if y != 0:
                        b["nz"] += 1
                        if (x > 0) == (y > 0):
                            b["hits"] += 1
        for yr in sorted(buckets):
            b = buckets[yr]
            n = len(b["xs"])
            if n < 30:
                continue
            r = pearson(b["xs"], b["ys"])
            sp = spearman(b["xs"], b["ys"])
            row = {"signal": name, "horizon": hname, "year": yr, "n": n,
                   "pearson": clean(r, 5), "spearman": clean(sp, 5),
                   "mean_signed_exec_bps": None, "hit_pct": None, "hit_n": 0}
            if mode == "dir_exec":
                sv = b["signed"]
                if sv:
                    mu = sum(sv) / len(sv)
                    sd = math.sqrt(sum((v - mu) ** 2 for v in sv) / max(1, len(sv) - 1))
                    row["mean_signed_exec_bps"] = clean(mu, 4)
                    row["se"] = clean(sd / math.sqrt(len(sv)), 4)
                if b["nz"]:
                    row["hit_pct"] = clean(100.0 * b["hits"] / b["nz"], 2)
                    row["hit_n"] = b["nz"]
            rows.append(row)
    # era comparison: early gappy era 2013-07-24..2015-12-31 vs 2016-01-01..2026-09-07
    era_rows = []
    for name, arr, hname, k, mode in signals:
        yname = {"15m": "fwd_15m", "30m": "fwd_30m", "60m": "fwd_60m"}[hname]
        yarr = d.T[yname]
        for era, lo, hi in (("early_2013_2015", 2013, 2015), ("modern_2016_2026", 2016, 2026)):
            xs, ys, signed = [], [], []
            for s in range(3):
                for i in d.select(k, s):
                    yr = year_of(d.ts[i])
                    if not (lo <= yr <= hi):
                        continue
                    x, y = arr[i], yarr[i]
                    if x != x or y != y:
                        continue
                    xs.append(x)
                    ys.append(y)
                    if mode == "dir_exec":
                        sg = 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)
                        if sg != 0:
                            gi = d.gidx[i]
                            signed.append(sg * (gc[gi + k] / go[gi + 1] - 1.0) * 1e4)
            if len(xs) < 30:
                continue
            r = pearson(xs, ys)
            row = {"signal": name, "horizon": hname, "era": era, "n": len(xs),
                   "pearson": clean(r, 5), "spearman": clean(spearman(xs, ys), 5),
                   "mean_signed_exec_bps": None}
            if signed:
                row["mean_signed_exec_bps"] = clean(sum(signed) / len(signed), 4)
            era_rows.append(row)
    return rows, era_rows


# --------------------------------------------------------------------------
# 4. tail sensitivity of key strategies
# --------------------------------------------------------------------------
def tail_sensitivity(d, der):
    F = d.F
    gsi = der["gsi_smooth"]
    gc, go, gh, gl, prefix = d.gc, d.go, d.gh, d.gl, d.prefix
    r30, r60 = F["ret_30m"], F["ret_60m"]
    # train thresholds
    def q_thr(arr, k, q):
        vals = sorted(arr[i] for i in d.select(k, 0) if arr[i] == arr[i])
        return pctile(vals, q)
    q20_30, q80_30 = q_thr(r30, 6, 0.2), q_thr(r30, 6, 0.8)
    q20_g, q80_g = q_thr(gsi, 6, 0.2), q_thr(gsi, 6, 0.8)

    def dir_gsi(i):
        x = gsi[i]
        return 0 if x != x or x == 0 else (1 if x > 0 else -1)

    def dir_gsi_q(i):
        x = gsi[i]
        if x != x:
            return 0
        return 1 if x > q80_g else (-1 if x < q20_g else 0)

    def dir_mom30(i):
        x = r30[i]
        return 0 if x != x or x == 0 else (1 if x > 0 else -1)

    def dir_mom60(i):
        x = r60[i]
        return 0 if x != x or x == 0 else (1 if x > 0 else -1)

    def dir_failed60(i):
        return -1 if F["failed_breakout_60m"][i] == 1.0 else 0

    def dir_break60(i):
        gi = d.gidx[i]
        if gi - 12 < 0 or prefix[gi] - prefix[gi - 12] != 12:
            return 0
        hi = max(gh[j] for j in range(gi - 12, gi))
        lo = min(gl[j] for j in range(gi - 12, gi))
        c = gc[gi]
        return 1 if c > hi else (-1 if c < lo else 0)

    strategies = [
        ("gsi_mom_smooth", "30m", 6, dir_gsi),
        ("gsi_mom_smooth_quintile", "30m", 6, dir_gsi_q),
        ("mom30_sign", "30m", 6, dir_mom30),
        ("mom60_sign", "60m", 12, dir_mom60),
        ("breakout60_longshort", "30m", 6, dir_break60),
        ("failed_breakout60_short", "30m", 6, dir_failed60),
    ]
    rows = []
    for s in range(3):
        for sname, hname, k, fn in strategies:
            yarr = d.T[{"30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
            recs = []
            for i in d.select(k, s):
                dr = fn(i)
                if dr == 0:
                    continue
                y = yarr[i]
                if y != y:
                    continue
                gi = d.gidx[i]
                ex = dr * (gc[gi + k] / go[gi + 1] - 1.0) * 1e4
                recs.append((d.ts[i], d.dayno[i], ex))
            if len(recs) < 20:
                continue
            vals = sorted(r[2] for r in recs)
            n = len(vals)
            mean = sum(vals) / n
            lo_w, hi_w = pctile(vals, 0.01), pctile(vals, 0.99)
            wins = [min(max(v, lo_w), hi_w) for v in vals]
            trim = vals[int(0.01 * n): n - int(0.01 * n)]
            med = pctile(vals, 0.5)
            # exclude 2026-01-30 (UTC day string 2026-01-30)
            no_tail_day = [r[2] for r in recs if day_str(r[1]) != "2026-01-30"]
            top1 = vals[n - max(1, n // 100):]
            total = sum(vals)
            row = {
                "strategy": sname, "horizon": hname, "split": SPLIT_NAMES[s], "trades": n,
                "mean_exec_bps": clean(mean, 4), "median_exec_bps": clean(med, 4),
                "winsor_1_99_mean_bps": clean(sum(wins) / n, 4),
                "trimmed_1_99_mean_bps": clean(sum(trim) / len(trim), 4) if trim else None,
                "mean_ex_2026_01_30_bps": clean(sum(no_tail_day) / len(no_tail_day), 4) if no_tail_day else None,
                "n_2026_01_30": n - len(no_tail_day),
                "total_exec_bps": clean(total, 1),
                "top1pct_sum_bps": clean(sum(top1), 1),
                "top1pct_share_of_total_pnl": clean(100.0 * sum(top1) / total, 2) if total > 0 else None,
                "min_bps": clean(vals[0], 3), "max_bps": clean(vals[-1], 3),
            }
            rows.append(row)
    return rows


# --------------------------------------------------------------------------
# 5. pre-registered candidate gates
# --------------------------------------------------------------------------
GATE_DEFS = [
    ("G1_gross_exec_positive_val_and_holdout", "Mean gross executable return > 0 in validation AND holdout"),
    ("G2_bootstrap_ci_above_zero_val_and_holdout", "Day-block bootstrap 95% CI lower bound > 0 in validation AND holdout"),
    ("G3_net_1bp_positive_val_and_holdout", "Net of 1.0 bp round-trip cost > 0 in validation AND holdout"),
    ("G4_global_fdr_q_below_0_05_val_and_holdout", "Global BH q < 0.05 in validation AND holdout with same sign as train"),
    ("G5_sample_and_year_breadth", ">= 200 trades per split and positive in >= 2 of the 4 holdout calendar years (2023, 2024, 2025, 2026 partial)"),
    ("G6_sign_consistency", "Same sign of gross executable mean in train, validation and holdout"),
]


def evaluate_gates():
    krows = read_table("K_cost_sensitivity.csv")
    curves = read_table("K_equity_curves.csv")
    by_key = defaultdict(dict)
    for r in krows:
        by_key[(r["strategy"], r["horizon"])][r["split"]] = r
    # holdout yearly means from equity curves (one row per strategy x horizon x day)
    yearly = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    for r in curves:
        if r["split"] != "holdout":
            continue
        yr = r["day"][:4]
        st = yearly[(r["strategy"], r["horizon"])][yr]
        st[0] += int(r["n_trades"])
        st[1] += float(r["daily_exec_bps"])
    # global q from ledger (recompute to attach)
    ledger = collect_ledger()
    ledger_summary(ledger)
    qmap = {(r["study"], r["effect"], r["split"], r["metric"]): r["q_global"] for r in ledger}
    out = []
    for (sname, hname), d in sorted(by_key.items()):
        if not all(s in d for s in SPLITS):
            continue
        tr, va, ho = d["train"], d["validation"], d["holdout"]
        g = lambda r, f: num(r.get(f))
        ex = [g(tr, "gross_executable_bps"), g(va, "gross_executable_bps"), g(ho, "gross_executable_bps")]
        ci_lo = [g(tr, "ci_lo"), g(va, "ci_lo"), g(ho, "ci_lo")]
        net1 = [g(tr, "net_1_0_bps"), g(va, "net_1_0_bps"), g(ho, "net_1_0_bps")]
        qs = [qmap.get(("K", f"strategy_{sname}_{hname}", s, "gross_exec_bps")) for s in SPLITS]
        trades = [int(float(tr["trades"])), int(float(va["trades"])), int(float(ho["trades"]))]
        signs = [1 if v > 0 else (-1 if v < 0 else 0) for v in ex]
        yr = yearly.get((sname, hname), {})
        yr_means = {y: (v[1] / v[0] if v[0] else None) for y, v in sorted(yr.items())}
        pos_years = sum(1 for v in yr_means.values() if v is not None and v > 0)
        gates = {
            "G1_gross_exec_positive_val_and_holdout": ex[1] > 0 and ex[2] > 0,
            "G2_bootstrap_ci_above_zero_val_and_holdout": ci_lo[1] > 0 and ci_lo[2] > 0,
            "G3_net_1bp_positive_val_and_holdout": net1[1] > 0 and net1[2] > 0,
            "G4_global_fdr_q_below_0_05_val_and_holdout": (qs[1] is not None and qs[1] < 0.05 and qs[2] is not None and qs[2] < 0.05 and signs[0] == signs[1] == signs[2] and signs[0] != 0),
            "G5_sample_and_year_breadth": min(trades) >= 200 and pos_years >= 2,
            "G6_sign_consistency": signs[0] != 0 and signs[0] == signs[1] == signs[2],
        }
        passed = sum(1 for v in gates.values() if v)
        out.append({
            "strategy": sname, "horizon": hname,
            "train_gross_exec_bps": clean(ex[0], 4), "validation_gross_exec_bps": clean(ex[1], 4),
            "holdout_gross_exec_bps": clean(ex[2], 4),
            "train_ci_lo": clean(ci_lo[0], 4), "validation_ci_lo": clean(ci_lo[1], 4), "holdout_ci_lo": clean(ci_lo[2], 4),
            "train_net_1bp": clean(net1[0], 4), "validation_net_1bp": clean(net1[1], 4), "holdout_net_1bp": clean(net1[2], 4),
            "train_q_global": clean(qs[0], 5), "validation_q_global": clean(qs[1], 5), "holdout_q_global": clean(qs[2], 5),
            "trades_train": trades[0], "trades_validation": trades[1], "trades_holdout": trades[2],
            "holdout_yearly_mean_bps": {y: clean(v, 4) for y, v in yr_means.items()},
            "holdout_positive_years": pos_years,
            "gates": gates, "gates_passed": passed, "gates_total": len(gates),
            "status": "GO" if passed == len(gates) else "NO-GO",
        })
    return out


def best_in_sample_check():
    krows = read_table("K_cost_sensitivity.csv")
    by_key = defaultdict(dict)
    for r in krows:
        by_key[(r["strategy"], r["horizon"])][r["split"]] = r
    cands = []
    for (sname, hname), d in by_key.items():
        if all(s in d for s in SPLITS):
            cands.append((num(d["train"]["gross_executable_bps"]), sname, hname, d))
    cands.sort(reverse=True, key=lambda x: x[0])
    out = []
    for rank, (tr_ex, sname, hname, d) in enumerate(cands[:5], 1):
        out.append({
            "rank_by_train_gross_exec": rank, "strategy": sname, "horizon": hname,
            "train_gross_exec_bps": clean(tr_ex, 4),
            "validation_gross_exec_bps": clean(num(d["validation"]["gross_executable_bps"]), 4),
            "holdout_gross_exec_bps": clean(num(d["holdout"]["gross_executable_bps"]), 4),
            "validation_net_1bp": clean(num(d["validation"]["net_1_0_bps"]), 4),
            "holdout_net_1bp": clean(num(d["holdout"]["net_1_0_bps"]), 4),
        })
    return out


def main():
    t0 = time.perf_counter()
    d = Data()
    der = d.load_derived()
    rng = random.Random(SEED)
    ledger = collect_ledger()
    by_split, survivors = ledger_summary(ledger)
    rep = replication_screen(ledger)
    year_rows, era_rows = year_stability(d, der)
    tail_rows = tail_sensitivity(d, der)
    gates = evaluate_gates()
    best_is = best_in_sample_check()
    write_table("L_multiple_testing_ledger.csv", ledger,
                ["study", "effect", "split", "metric", "p", "estimate", "q_global", "q_all_splits", "note"])
    write_table("L_global_fdr_survivors.csv", survivors,
                ["study", "effect", "split", "metric", "p", "estimate", "q_global", "note"])
    write_table("L_replication_screen.csv", rep)
    write_table("L_year_stability.csv", year_rows)
    write_table("L_era_robustness.csv", era_rows)
    write_table("L_tail_sensitivity.csv", tail_rows)
    write_table("L_candidate_gates.csv", [
        {k: v for k, v in g.items() if k not in ("gates", "holdout_yearly_mean_bps")} |
        {"gates_passed_list": ";".join(k for k, v in g["gates"].items() if v),
         "gates_failed_list": ";".join(k for k, v in g["gates"].items() if not v),
         "holdout_yearly_mean_bps": ";".join(f"{y}:{v}" for y, v in g["holdout_yearly_mean_bps"].items())}
        for g in gates
    ])
    write_table("L_best_in_sample.csv", best_is)
    rep_summary = {
        "effects_tested_in_all_three_splits": len(rep),
        "sign_consistent": sum(1 for r in rep if r["sign_consistent"]),
        "sig_p_lt_0_05_all_three_same_sign": sum(1 for r in rep if r["sig_all_three_p"]),
        "sig_global_q_lt_0_05_all_three_same_sign": sum(1 for r in rep if r["sig_all_three_q_global"]),
        "sig_global_q_lt_0_05_val_and_holdout_same_sign": sum(1 for r in rep if r["sig_validation_and_holdout_q_global"]),
        "passing_effects": [f"{r['study']}:{r['effect']}:{r['metric']}" for r in rep if r["sig_all_three_q_global"]],
        "val_holdout_q_survivors": [f"{r['study']}:{r['effect']}:{r['metric']}" for r in rep if r["sig_validation_and_holdout_q_global"]],
    }
    print(f"  study L done in {time.perf_counter() - t0:.1f}s", flush=True)
    print("  ledger:", by_split, flush=True)
    print("  replication:", rep_summary, flush=True)
    out = {
        "L_robustness_multiple_testing": {
            "method": "Global BH FDR ledger pools every p-value reported by studies A-K within each split (correlated tests; naive p-values for overlapping autocorrelation and iid daily ICs are included as reported). Replication screen requires the same effect key in all three splits with consistent sign. Year stability uses non-overlapping samples per split. Tail sensitivity recomputes per-trade executable returns. Gates are pre-registered in specifications/GSI-gold-momentum-candidate.md and require all six to pass for GO.",
            "ledger_by_split": by_split,
            "ledger_total_tests": len(ledger),
            "global_fdr_survivors_count": len(survivors),
            "global_fdr_survivors": survivors,
            "replication_summary": rep_summary,
            "replication_screen": rep,
            "year_stability": year_rows,
            "era_robustness": era_rows,
            "tail_sensitivity": tail_rows,
            "candidate_gates": gates,
            "best_in_sample_check": best_is,
        }
    }
    save_study("l", out)


if __name__ == "__main__":
    main()
