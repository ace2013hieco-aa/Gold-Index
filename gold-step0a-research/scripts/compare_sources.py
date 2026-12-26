"""Compare Tick50-derived 5m bars with the supplied M5 file and Tick25 raw file."""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_common import (  # noqa: E402
    OUT, ROOT, UTC, day_str, describe, et_iso, load_bars5m, pearson, trading_dayno, utc_iso, write_csv,
)

WORKSPACE = ROOT.parent
M5_PATH = WORKSPACE / "XAUUSD_Minute5_All.csv"
T25_PATH = Path(r"C:\XAUUSD_Tick25_All.csv")


def load_m5():
    rows = {}
    with M5_PATH.open(encoding="utf-8-sig", newline="") as fh:
        for x in csv.DictReader(fh):
            ts = datetime.fromisoformat(x["OpenTimeUtc"].replace("Z", "+00:00")).timestamp()
            rows[int(ts)] = (float(x["Open"]), float(x["High"]), float(x["Low"]), float(x["Close"]), float(x["TickVolume"]))
    return rows


def load_t25_5m():
    rows = {}
    with T25_PATH.open(encoding="utf-8-sig", newline="") as fh:
        for x in csv.DictReader(fh):
            ts = datetime.fromisoformat(x["OpenTimeUtc"].replace("Z", "+00:00")).timestamp()
            b = int(ts // 300) * 300
            o, h, l, c = float(x["Open"]), float(x["High"]), float(x["Low"]), float(x["Close"])
            a = rows.get(b)
            if a is None:
                rows[b] = [o, h, l, c, 1]
            else:
                if h > a[1]: a[1] = h
                if l < a[2]: a[2] = l
                a[3] = c; a[4] += 1
    return rows


def pct_stats(vals):
    return describe(vals)  # values are already in basis points


def main():
    bars = load_bars5m()
    ts = bars["ts"]; o = bars["o"]; h = bars["h"]; l = bars["l"]; c = bars["c"]; nraw = bars["nraw"]
    t50 = {int(ts[i]): (o[i], h[i], l[i], c[i], 50 * nraw[i], nraw[i]) for i in range(len(ts))}
    m5 = load_m5()
    t25 = load_t25_5m()
    summary = {}

    # ---------------- Tick50 vs M5 ----------------
    s50, e50 = int(ts[0]), int(ts[-1])
    s5, e5 = min(m5), max(m5)
    common = sorted(set(t50) & set(m5))
    m5_only_inside = sorted(b for b in m5 if s50 <= b <= e50 and b not in t50)
    t50_only_inside = sorted(b for b in t50 if s5 <= b <= e5 and b not in m5)
    # exclude final 30 minutes of each trading day? Use all common, then interior (not last 2 buckets of day)
    by_day = defaultdict(list)
    for b in common:
        by_day[trading_dayno(b)].append(b)
    interior = []
    for d, bs in by_day.items():
        bs.sort()
        interior.extend(bs[:-2] if len(bs) > 4 else bs)
    fields = {"open": (0, 0), "high": (1, 1), "low": (2, 2), "close": (3, 3)}
    comp = {}
    for name, (mi, ti) in fields.items():
        diffs = [abs(m5[b][mi] - t50[b][ti]) / t50[b][ti] * 1e4 for b in common]
        exact = sum(1 for b in common if abs(m5[b][mi] - t50[b][ti]) < 0.005)
        comp[name] = {"exact_pct": round(exact / len(common) * 100, 2), "abs_diff_bps": pct_stats(diffs)}
    # interior close diff
    diffs_int = [abs(m5[b][3] - t50[b][3]) / t50[b][3] * 1e4 for b in interior]
    # returns consecutive common buckets
    mr = []; tr = []; vol_pairs = []
    for a, b in zip(common, common[1:]):
        if b - a == 300:
            mr.append((m5[b][3] / m5[a][3] - 1) * 1e4)
            tr.append((t50[b][3] / t50[a][3] - 1) * 1e4)
            vol_pairs.append((m5[b][4], t50[b][4], t50[b][5]))
    # shift test
    shifts = {}
    for shift in (-300, 0, 300):
        ds = [abs(m5[b + shift][3] - t50[b][3]) / t50[b][3] * 1e4 for b in common if b + shift in m5]
        shifts[str(shift)] = {"n": len(ds), "median_bps": round(statistics.median(ds), 4), "mean_bps": round(statistics.fmean(ds), 4)}
    # largest close mismatches
    mism = sorted(((abs(m5[b][3] - t50[b][3]) / t50[b][3] * 1e4, b) for b in common), reverse=True)[:20]
    mism_rows = []
    for d, b in mism:
        mism_rows.append({
            "bucket_utc": utc_iso(b), "bucket_et": et_iso(b), "abs_close_diff_bps": round(d, 2),
            "m5_close": m5[b][3], "t50_close": t50[b][3], "m5_vol": int(m5[b][4]), "t50_raw_bars": t50[b][5],
        })
    # volume correlations
    v_m5 = [x[0] for x in vol_pairs]; v_t50 = [x[1] for x in vol_pairs]; n_t50 = [x[2] for x in vol_pairs]
    ratios = [a / b for a, b in zip(v_m5, v_t50) if b]
    ratios_n = [a / b for a, b in zip(v_m5, n_t50) if b]
    summary["tick50_vs_m5"] = {
        "tick50_span_utc": [utc_iso(s50), utc_iso(e50)],
        "m5_span_utc": [utc_iso(s5), utc_iso(e5)],
        "common_5m_buckets": len(common),
        "m5_only_inside_tick50_span": len(m5_only_inside),
        "tick50_only_inside_m5_span": len(t50_only_inside),
        "m5_only_examples": [utc_iso(b) for b in m5_only_inside[:10]],
        "tick50_only_examples": [utc_iso(b) for b in t50_only_inside[:10]],
        "field_agreement_all_common": comp,
        "interior_close_abs_diff_bps": pct_stats(diffs_int),
        "shift_close_abs_diff": shifts,
        "consecutive_5m_returns_n": len(mr),
        "return_pearson": round(pearson(mr, tr), 6),
        "m5_abs_ret_bps": describe([abs(x) for x in mr]),
        "t50_abs_ret_bps": describe([abs(x) for x in tr]),
        "volume_m5_vs_t50_sum_corr": round(pearson(v_m5, v_t50), 6),
        "volume_m5_vs_t50_rawbars_corr": round(pearson(v_m5, n_t50), 6),
        "m5_vol_over_t50_sum_median": round(statistics.median(ratios), 4),
        "m5_vol_over_t50_sum_p05": round(sorted(ratios)[int(.05 * len(ratios))], 4),
        "m5_vol_over_t50_sum_p95": round(sorted(ratios)[int(.95 * len(ratios))], 4),
        "m5_vol_over_t50_rawbars_median": round(statistics.median(ratios_n), 4),
        "m5_vol_over_t50_rawbars_p05": round(sorted(ratios_n)[int(.05 * len(ratios_n))], 4),
        "m5_vol_over_t50_rawbars_p95": round(sorted(ratios_n)[int(.95 * len(ratios_n))], 4),
        "top_close_mismatches": mism_rows,
    }
    write_csv(OUT / "tick50_vs_m5_close_mismatches.csv", mism_rows)

    # ---------------- Tick50 vs Tick25 ----------------
    common25 = sorted(set(t50) & set(t25))
    t25_min, t25_max = min(t25), max(t25)
    t25_only = sorted(b for b in t25 if s50 <= b <= e50 and b not in t50)
    t50_only25 = sorted(b for b in t50 if t25_min <= b <= t25_max and b not in t25)
    diffs25 = [abs(t25[b][3] - t50[b][3]) / t50[b][3] * 1e4 for b in common25]
    r25 = []; r50 = []; vp25 = []
    for a, b in zip(common25, common25[1:]):
        if b - a == 300:
            r25.append((t25[b][3] / t25[a][3] - 1) * 1e4)
            r50.append((t50[b][3] / t50[a][3] - 1) * 1e4)
            vp25.append((t25[b][4], t50[b][5]))
    summary["tick50_vs_tick25"] = {
        "tick25_span_utc": [utc_iso(min(t25)), utc_iso(max(t25))],
        "common_5m_buckets": len(common25),
        "tick25_only_inside_tick50_span": len(t25_only),
        "tick50_only_inside_tick25_span": len(t50_only25),
        "close_abs_diff_bps": pct_stats(diffs25),
        "consecutive_5m_returns_n": len(r25),
        "return_pearson": round(pearson(r25, r50), 6),
        "tick25_abs_ret_bps": describe([abs(x) for x in r25]),
        "tick50_abs_ret_bps": describe([abs(x) for x in r50]),
        "tick25_rawbars_vs_tick50_rawbars_corr": round(pearson([x[0] for x in vp25], [x[1] for x in vp25]), 6),
        "tick25_rawbars_over_tick50_rawbars_median": round(statistics.median([x[0] / x[1] for x in vp25 if x[1]]), 4),
    }

    # ---------------- daily closes ----------------
    def daily_last(rows, close_index):
        d = {}
        for b in sorted(rows):
            day = trading_dayno(b)
            d[day] = (b, rows[b][close_index])
        return d

    d50 = daily_last(t50, 3)
    d5 = daily_last(m5, 3)
    d25 = daily_last(t25, 3)
    days = sorted(set(d50) & set(d5) & set(d25))
    # exclude first and last day of overlap (partial)
    days_full = [d for d in days if d not in (days[0], days[-1])]
    dd = []
    for d in days_full:
        b50, c50 = d50[d]; b5, c5 = d5[d]; b25, c25 = d25[d]
        dd.append({
            "day": day_str(d),
            "t50_last_et": et_iso(b50), "m5_last_et": et_iso(b5), "t25_last_et": et_iso(b25),
            "t50_close": c50, "m5_close": c5, "t25_close": c25,
            "m5_minus_t50_bps": round((c5 / c50 - 1) * 1e4, 3),
            "t25_minus_t50_bps": round((c25 / c50 - 1) * 1e4, 3),
            "m5_minus_t25_bps": round((c5 / c25 - 1) * 1e4, 3),
        })
    write_csv(OUT / "daily_close_comparison.csv", dd)
    summary["daily_close_comparison"] = {
        "common_full_days": len(days_full),
        "m5_minus_t50_abs_bps": pct_stats([abs(x["m5_minus_t50_bps"]) for x in dd]),
        "t25_minus_t50_abs_bps": pct_stats([abs(x["t25_minus_t50_bps"]) for x in dd]),
        "m5_minus_t25_abs_bps": pct_stats([abs(x["m5_minus_t25_bps"]) for x in dd]),
        "t50_last_et_clock_top": sorted(((x["t50_last_et"][11:16], 1) for x in dd), key=lambda z: z[0])[:1],
        "top_m5_minus_t50": sorted(dd, key=lambda x: -abs(x["m5_minus_t50_bps"]))[:10],
        "top_t25_minus_t50": sorted(dd, key=lambda x: -abs(x["t25_minus_t50_bps"]))[:10],
    }
    # last-bar clock distributions
    from collections import Counter
    summary["daily_close_comparison"]["t50_last_clock_top"] = Counter(x["t50_last_et"][11:16] for x in dd).most_common(8)
    summary["daily_close_comparison"]["m5_last_clock_top"] = Counter(x["m5_last_et"][11:16] for x in dd).most_common(8)
    summary["daily_close_comparison"]["t25_last_clock_top"] = Counter(x["t25_last_et"][11:16] for x in dd).most_common(8)

    (OUT / "source_comparison.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
