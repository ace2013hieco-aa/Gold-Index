"""Descriptive statistics for the supplied XAUUSD dataset."""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    GRID_START, N_GRID, OUT, TABLES, SESSION_KEYS, SESSION_LABELS, SESSION_NAMES,
    contiguous, day_number, day_str, describe, load_grid, ny_iso, ny_parts,
    quantile, session_id, utc_iso, write_csv,
)

HORIZONS = [(1, 2), (5, 10), (15, 30), (30, 60), (60, 120)]


def segment_stats(filled_idx: list[int], seg_ranges: list[tuple[int, int]]) -> dict:
    active_slots = sum(e - s + 1 for s, e in seg_ranges)
    lengths = [e - s + 1 for s, e in seg_ranges]
    return {
        "segments": len(seg_ranges),
        "filled_slots": len(filled_idx),
        "active_segment_slots": active_slots,
        "active_fill_ratio": round(len(filled_idx) / active_slots, 6) if active_slots else None,
        "segment_length_median_slots": statistics.median(lengths) if lengths else None,
        "segment_length_min_slots": min(lengths) if lengths else None,
        "segment_length_max_slots": max(lengths) if lengths else None,
    }


def gap_stats() -> tuple[dict, list[dict]]:
    rows = list(csv.DictReader((OUT / "gaps_over_120s.csv").open("r", encoding="utf-8")))
    enriched = []
    cats = Counter()
    for r in rows:
        g = float(r["gap_seconds"])
        if g <= 300:
            cat = "121-300s"
        elif g <= 1800:
            cat = "301-1800s"
        elif g <= 7200:
            cat = "0.5-2h"
        elif g <= 86400:
            cat = "2-24h"
        else:
            cat = ">24h"
        cats[cat] += 1
        st = datetime.fromisoformat(r["start_utc"].replace("Z", "+00:00")).timestamp()
        en = datetime.fromisoformat(r["end_utc"].replace("Z", "+00:00")).timestamp()
        enriched.append({
            **r,
            "gap_category": cat,
            "start_ny": ny_iso(st),
            "end_ny": ny_iso(en),
            "start_utc": r["start_utc"],
            "end_utc": r["end_utc"],
        })
    write_csv(OUT / "all_gaps.csv", enriched)
    # structural gaps: daily maintenance (0.5-2h), weekend (>24h), other
    daily = [x for x in enriched if x["gap_category"] == "0.5-2h"]
    daily_start_clocks = Counter(x["start_ny"][11:16] for x in daily)
    daily_end_clocks = Counter(x["end_ny"][11:16] for x in daily)
    weekend = [x for x in enriched if x["gap_category"] == ">24h"]
    weekend_starts = Counter(x["start_ny"][11:16] for x in weekend)
    summary = {
        "raw_gaps_over_120s": len(rows),
        "categories": dict(cats),
        "daily_like_0.5_2h": {
            "count": len(daily),
            "typical_start_ny": daily_start_clocks.most_common(3),
            "typical_end_ny": daily_end_clocks.most_common(3),
            "median_gap_seconds": round(statistics.median([float(x["gap_seconds"]) for x in daily]), 1),
            "max_abs_open_gap_pct": round(max(abs(float(x["next_open_gap_pct"])) for x in daily), 5),
        },
        "long_2_24h": [
            {"start_utc": x["start_utc"], "end_utc": x["end_utc"], "start_ny": x["start_ny"],
             "end_ny": x["end_ny"], "hours": round(float(x["gap_seconds"]) / 3600, 2),
             "next_open_gap_pct": float(x["next_open_gap_pct"])}
            for x in enriched if x["gap_category"] == "2-24h"
        ],
        "intraday_121_1800s": [
            {"start_ny": x["start_ny"], "end_ny": x["end_ny"],
             "seconds": round(float(x["gap_seconds"]), 1),
             "next_open_gap_pct": float(x["next_open_gap_pct"])}
            for x in enriched if x["gap_category"] in ("121-300s", "301-1800s")
        ],
        "weekend_over_24h": {
            "count": len(weekend),
            "typical_start_ny_clock": weekend_starts.most_common(3),
            "median_hours": round(statistics.median([float(x["gap_seconds"]) / 3600 for x in weekend]), 2),
            "max_abs_open_gap_pct": round(max(abs(float(x["next_open_gap_pct"])) for x in weekend), 5),
        },
    }
    return summary, enriched


def describe_moments(values_bps: list[float]) -> dict:
    n = len(values_bps)
    if n == 0:
        return {"n": 0}
    mean = math.fsum(values_bps) / n
    var = math.fsum((x - mean) ** 2 for x in values_bps) / n
    std = math.sqrt(var)
    skew = math.fsum(((x - mean) / std) ** 3 for x in values_bps) / n if std > 0 and n > 2 else 0.0
    return {"n": n, "mean": round(mean, 4), "std": round(std, 4), "skew": round(skew, 4)}


def main() -> None:
    t0 = time.perf_counter()
    close, filled, seg, prefix, filled_idx, seg_ranges = load_grid()
    print(f"grid loaded {N_GRID} slots, {len(filled_idx)} filled, {len(seg_ranges)} segments in {time.perf_counter()-t0:.1f}s")

    summary: dict = {}
    summary["segment_stats"] = segment_stats(filled_idx, seg_ranges)
    summary["gaps"], gap_rows = gap_stats()

    # ------------------------------------------------------------------ 30s returns
    n30 = sum_30 = sumsq_30 = sumabs_30 = 0
    pos_30 = neg_30 = 0
    session_30 = {k: [0, 0.0, 0.0, 0.0] for k in SESSION_NAMES}  # n,sum,sumsq,sumabs
    hour_30 = {h: [0, 0.0, 0.0, 0.0] for h in range(24)}
    weekday_30 = {d: [0, 0.0, 0.0, 0.0] for d in range(7)}
    hour_rv: dict[tuple[int, int], list[float]] = defaultdict(lambda: [0.0, 0])
    r30_pairs: dict[int, float] = {}
    for i in filled_idx:
        j = i + 1
        if j >= N_GRID or not filled[j]:
            continue
        r = close[j] / close[i] - 1.0
        ts = GRID_START + i * 30
        n30 += 1
        sum_30 += r
        sumsq_30 += r * r
        sumabs_30 += abs(r)
        if r > 0:
            pos_30 += 1
        elif r < 0:
            neg_30 += 1
        sid = session_id(ts)
        s = session_30[SESSION_NAMES[sid]]
        s[0] += 1; s[1] += r; s[2] += r * r; s[3] += abs(r)
        # Local New York hour-of-day keeps the DST shift out of the profile.
        _, wd, local_sec = ny_parts(ts)
        h = int(local_sec // 3600)
        hh = hour_30[h]
        hh[0] += 1; hh[1] += r; hh[2] += r * r; hh[3] += abs(r)
        ww = weekday_30[wd]
        ww[0] += 1; ww[1] += r; ww[2] += r * r; ww[3] += abs(r)
        dn = day_number(ts)
        hrv = hour_rv[(dn, h)]
        hrv[0] += r * r; hrv[1] += 1
        r30_pairs[i] = r

    mean30 = sum_30 / n30
    var30 = max(0.0, sumsq_30 / n30 - mean30 * mean30)
    # lag-1 autocorrelation of contiguous 30s returns
    ax = ay = 0.0
    axx = ayy = axy = 0.0
    an = 0
    for i, r1 in r30_pairs.items():
        r2 = r30_pairs.get(i + 1)
        if r2 is None:
            continue
        ax += r1; ay += r2; axx += r1 * r1; ayy += r2 * r2; axy += r1 * r2; an += 1
    ac_num = axy - ax * ay / an
    ac_den = math.sqrt((axx - ax * ax / an) * (ayy - ay * ay / an))
    ac1 = ac_num / ac_den if ac_den > 0 else None
    summary["returns_30s"] = {
        "n": n30, "std_bps": round(math.sqrt(var30) * 1e4, 4),
        "mean_bps": round(mean30 * 1e4, 5),
        "mean_abs_bps": round(sumabs_30 / n30 * 1e4, 4),
        "up_share": round(pos_30 / (pos_30 + neg_30), 5),
        "lag1_autocorr": round(ac1, 5) if ac1 is not None else None,
        "lag1_n": an,
    }

    # ------------------------------------------------------------------ horizon returns
    horizon_rows = []
    horizon_for_momentum = {}
    for label, step in HORIZONS:
        vals: list[float] = []
        for i in filled_idx:
            j = i + step
            if j < N_GRID and contiguous(prefix, i, j):
                vals.append(close[j] / close[i] - 1.0)
        stats = describe(vals)
        stats["horizon_minutes"] = label
        horizon_rows.append(stats)
        if label in (15, 30, 60):
            horizon_for_momentum[label] = step
        print(f"horizon {label}m n={stats['n']} std_bps={stats['std']} mean_bps={stats['mean']}")
    write_csv(TABLES / "returns_by_horizon.csv", horizon_rows,
              ["horizon_minutes", "n", "mean", "std", "skew", "min", "p01", "p05", "p25",
               "p50", "p75", "p95", "p99", "max"])
    summary["returns_by_horizon"] = horizon_rows

    # ------------------------------------------------------------------ session and hour profiles
    hour_groups = defaultdict(list)
    for (dn, h), (ssq, cnt) in hour_rv.items():
        if cnt >= 60:
            hour_groups[h].append(math.sqrt(ssq) * 1e4)
    hour_rows = []
    for h in range(24):
        n, sr, ssq, sab = hour_30[h]
        var = max(0.0, ssq / n - (sr / n) ** 2) if n else 0.0
        rvs = sorted(hour_groups.get(h, []))
        hour_rows.append({
            "et_hour": f"{h:02d}:00-{h:02d}:59 ET",
            "n_30s_returns": n,
            "share": round(n / n30, 5),
            "std_30s_bps": round(math.sqrt(var) * 1e4, 4),
            "mean_abs_30s_bps": round(sab / n * 1e4, 4) if n else None,
            "ny_hours_observed": len(rvs),
            "mean_hourly_realized_vol_bps": round(statistics.fmean(rvs), 3) if rvs else None,
            "median_hourly_realized_vol_bps": round(statistics.median(rvs), 3) if rvs else None,
        })
    write_csv(TABLES / "hourly_stats.csv", hour_rows)
    summary["hourly_profile"] = hour_rows

    # 60m returns grouped by session and all 30m returns by session
    sess_60 = {k: [0, 0.0, 0.0, 0.0] for k in SESSION_NAMES}  # n,sum,sumsq,sumabs
    sess_30m = {k: [0, 0.0, 0.0, 0.0] for k in SESSION_NAMES}
    for label, store in ((30, sess_30m), (60, sess_60)):
        step = label * 2
        for i in filled_idx:
            j = i + step
            if j < N_GRID and contiguous(prefix, i, j):
                r = close[j] / close[i] - 1.0
                sid = session_id(GRID_START + i * 30)
                s = store[SESSION_NAMES[sid]]
                s[0] += 1; s[1] += r; s[2] += r * r; s[3] += abs(r)
    session_rows = []
    for name in SESSION_KEYS:
        n, sr, ssq, sab = session_30[name]
        if n == 0:
            continue
        var = max(0.0, ssq / n - (sr / n) ** 2)
        n30m, s30, ss30, _ = sess_30m[name]
        n60, s60, ss60, _ = sess_60[name]
        session_rows.append({
            "session": name,
            "label": SESSION_LABELS[name],
            "n_30s_returns": n,
            "share_of_30s": round(n / n30, 5),
            "std_30s_bps": round(math.sqrt(var) * 1e4, 4),
            "mean_abs_30s_bps": round(sab / n * 1e4, 4),
            "n_30m_returns": n30m,
            "std_30m_bps": round(math.sqrt(max(0.0, ss30 / n30m - (s30 / n30m) ** 2)) * 1e4, 4) if n30m else None,
            "n_60m_returns": n60,
            "std_60m_bps": round(math.sqrt(max(0.0, ss60 / n60 - (s60 / n60) ** 2)) * 1e4, 4) if n60 else None,
            "mean_60m_bps": round(s60 / n60 * 1e4, 4) if n60 else None,
        })
    write_csv(TABLES / "session_stats.csv", session_rows)
    summary["session_profile"] = session_rows

    # weekday profile (NY local weekday; Sunday data starts 18:00 ET)
    weekday_rows = []
    wd_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for d in range(7):
        n, sr, ssq, sab = weekday_30[d]
        if n == 0:
            continue
        var = max(0.0, ssq / n - (sr / n) ** 2)
        weekday_rows.append({
            "ny_weekday": wd_names[d],
            "n_30s_returns": n,
            "std_30s_bps": round(math.sqrt(var) * 1e4, 4),
            "mean_abs_30s_bps": round(sab / n * 1e4, 4),
        })
    write_csv(TABLES / "weekday_stats.csv", weekday_rows)
    summary["weekday_profile"] = weekday_rows

    # ------------------------------------------------------------------ momentum interactions
    mom_rows = []
    for trail_label, fwd_label in ((15, 15), (15, 30), (15, 60), (60, 15), (60, 30), (60, 60)):
        tstep = trail_label * 2
        fstep = fwd_label * 2
        for non_overlap in (False, True):
            xs: list[float] = []
            ys: list[float] = []
            next_allowed = -1
            for i in filled_idx:
                if non_overlap and i < next_allowed:
                    continue
                if i < tstep:
                    continue
                j = i + fstep
                if j >= N_GRID:
                    continue
                if not (contiguous(prefix, i - tstep, i) and contiguous(prefix, i, j)):
                    continue
                x = close[i] / close[i - tstep] - 1.0
                y = close[j] / close[i] - 1.0
                xs.append(x); ys.append(y)
                if non_overlap:
                    next_allowed = i + fstep
            if len(xs) < 10:
                continue
            pos = [y for x, y in zip(xs, ys) if x > 0]
            neg = [y for x, y in zip(xs, ys) if x < 0]
            same = sum(1 for x, y in zip(xs, ys) if (x > 0 and y > 0) or (x < 0 and y < 0))
            dirn = sum(1 for x, y in zip(xs, ys) if x != 0 and y != 0)
            corr = pearson_simple(xs, ys)
            mom_rows.append({
                "trailing_minutes": trail_label,
                "forward_minutes": fwd_label,
                "sample": "greedy_non_overlapping" if non_overlap else "all_overlapping",
                "n": len(xs),
                "corr_trailing_forward": round(corr, 5) if corr is not None else None,
                "same_sign_hit_rate": round(same / dirn, 5) if dirn else None,
                "same_sign_n": dirn,
                "mean_fwd_after_up_bps": round(statistics.fmean(pos) * 1e4, 4) if pos else None,
                "n_up": len(pos),
                "mean_fwd_after_down_bps": round(statistics.fmean(neg) * 1e4, 4) if neg else None,
                "n_down": len(neg),
            })
    write_csv(TABLES / "momentum_interactions.csv", mom_rows)
    summary["momentum_interactions"] = mom_rows

    # ------------------------------------------------------------------ daily aggregation
    days: dict[int, list] = {}
    for i in filled_idx:
        ts = GRID_START + i * 30
        dn = day_number(ts)
        rec = days.get(dn)
        c = close[i]
        if rec is None:
            days[dn] = [1, i, ts, i, ts, c, c, c, c]  # count, first_i, first_ts, last_i, last_ts, open, last, high, low
        else:
            rec[0] += 1; rec[3] = i; rec[4] = ts; rec[6] = c
            if c > rec[7]: rec[7] = c
            if c < rec[8]: rec[8] = c
    counts = [rec[0] for rec in days.values()]
    median_count = statistics.median(counts)
    partial_threshold = int(median_count * 0.6)
    daily_rows = []
    for dn in sorted(days):
        cnt, fi, fts, li, lts, o, c, hi, lo = days[dn]
        daily_rows.append({
            "day_number": dn,
            "trading_date": day_str(dn),
            "first_utc": utc_iso(fts), "last_utc": utc_iso(lts),
            "first_ny": ny_iso(fts), "last_ny": ny_iso(lts),
            "open": round(o, 4), "high": round(hi, 4), "low": round(lo, 4), "close": round(c, 4),
            "bars_30s": cnt, "partial": cnt < partial_threshold,
        })
    # returns, gaps, ranges on non-partial consecutive rows
    prev = None
    daily_returns: list[float] = []
    daily_gap_returns: list[float] = []
    gap_weekday: list[float] = []
    gap_weekend: list[float] = []
    for row in daily_rows:
        row["return_pct"] = ""
        row["gap_pct"] = ""
        row["range_pct"] = round((row["high"] - row["low"]) / row["close"] * 100.0, 4) if row["close"] else None
        if row["partial"]:
            prev = row
            continue
        if prev is not None and not prev["partial"]:
            r = row["close"] / prev["close"] - 1.0
            g = row["open"] / prev["close"] - 1.0
            row["return_pct"] = round(r * 100.0, 5)
            row["gap_pct"] = round(g * 100.0, 5)
            daily_returns.append(r)
            daily_gap_returns.append(g)
            d0 = date.fromisoformat(prev["trading_date"]); d1 = date.fromisoformat(row["trading_date"])
            cal_days = (d1 - d0).days
            if cal_days >= 2:
                gap_weekend.append(g)
            else:
                gap_weekday.append(g)
        prev = row
    write_csv(TABLES / "daily_prices.csv", daily_rows,
              ["trading_date", "first_utc", "last_utc", "first_ny", "last_ny", "open", "high",
               "low", "close", "bars_30s", "partial", "return_pct", "gap_pct", "range_pct"])
    summary["daily_aggregation"] = {
        "calendar_days_covered": len(daily_rows),
        "trading_days": len(daily_rows),
        "median_bars_per_day": median_count,
        "partial_threshold_bars": partial_threshold,
        "partial_days": [r["trading_date"] for r in daily_rows if r["partial"]],
        "first_day": daily_rows[0]["trading_date"],
        "last_day": daily_rows[-1]["trading_date"],
    }

    # daily return distribution and extremes
    dr_desc = describe(daily_returns, bps=False)  # already simple returns -> we want pct; describe with bps=True multiplies 1e4. Use custom pct list.
    dr_pct = sorted(r * 100.0 for r in daily_returns)
    n_dr = len(dr_pct)
    mean_d = math.fsum(dr_pct) / n_dr
    std_d = math.sqrt(math.fsum((x - mean_d) ** 2 for x in dr_pct) / n_dr)
    skew_d = math.fsum(((x - mean_d) / std_d) ** 3 for x in dr_pct) / n_dr if std_d > 0 else 0.0
    daily_desc = {
        "n_daily_returns": n_dr,
        "mean_pct": round(mean_d, 4),
        "std_pct": round(std_d, 4),
        "annualized_vol_pct_252d": round(std_d * math.sqrt(252), 3),
        "skew": round(skew_d, 4),
        "min_pct": round(dr_pct[0], 3),
        "p01_pct": round(quantile(dr_pct, 0.01), 3),
        "p05_pct": round(quantile(dr_pct, 0.05), 3),
        "p25_pct": round(quantile(dr_pct, 0.25), 3),
        "p50_pct": round(quantile(dr_pct, 0.50), 3),
        "p75_pct": round(quantile(dr_pct, 0.75), 3),
        "p95_pct": round(quantile(dr_pct, 0.95), 3),
        "p99_pct": round(quantile(dr_pct, 0.99), 3),
        "max_pct": round(dr_pct[-1], 3),
        "up_days": sum(1 for r in daily_returns if r > 0),
        "down_days": sum(1 for r in daily_returns if r < 0),
    }
    ret_rows = [(r["trading_date"], float(r["return_pct"])) for r in daily_rows if r["return_pct"] != ""]
    summary["daily_returns"] = daily_desc
    summary["top_daily_gains"] = sorted(ret_rows, key=lambda x: x[1], reverse=True)[:10]
    summary["top_daily_losses"] = sorted(ret_rows, key=lambda x: x[1])[:10]

    # gap stats
    def gap_desc(vals: list[float]) -> dict:
        if not vals:
            return {"n": 0}
        bps = [v * 10000 for v in vals]
        return {"n": len(vals), "mean_abs_bps": round(statistics.fmean([abs(x) for x in bps]), 3),
                "median_abs_bps": round(statistics.median([abs(x) for x in bps]), 3),
                "std_bps": round(statistics.pstdev(bps), 3),
                "max_abs_bps": round(max(abs(x) for x in bps), 3),
                "share_positive": round(sum(1 for x in vals if x > 0) / len(vals), 5)}
    summary["daily_open_gaps"] = {
        "all": gap_desc(daily_gap_returns),
        "weekday_sessions": gap_desc(gap_weekday),
        "after_calendar_gap_ge2d": gap_desc(gap_weekend),
    }
    gap_rows = [(r["trading_date"], float(r["gap_pct"])) for r in daily_rows if r["gap_pct"] != ""]
    summary["top_open_gaps"] = sorted(gap_rows, key=lambda x: abs(x[1]), reverse=True)[:10]

    # max drawdown on non-partial daily closes
    valid_days = [r for r in daily_rows if not r["partial"]]
    peak = -1.0; peak_date = None; max_dd = 0.0; dd_peak = dd_trough = None
    for r in valid_days:
        c = r["close"]
        if c > peak:
            peak = c; peak_date = r["trading_date"]
        dd = c / peak - 1.0
        if dd < max_dd:
            max_dd = dd; dd_peak = peak_date; dd_trough = r["trading_date"]
    first = valid_days[0]; last = valid_days[-1]
    summary["drawdown"] = {
        "first_close": first["close"], "first_date": first["trading_date"],
        "last_close": last["close"], "last_date": last["trading_date"],
        "total_return_pct": round((last["close"] / first["close"] - 1) * 100, 3),
        "max_drawdown_pct": round(max_dd * 100, 3),
        "max_dd_peak_date": dd_peak, "max_dd_trough_date": dd_trough,
        "lowest_daily_close": min((r["close"], r["trading_date"]) for r in valid_days),
        "highest_daily_close": max((r["close"], r["trading_date"]) for r in valid_days),
    }

    # monthly aggregation
    months: dict[str, list] = {}
    for r in valid_days:
        m = r["trading_date"][:7]
        rec = months.get(m)
        if rec is None:
            months[m] = [r["trading_date"], r["trading_date"], r["open"], r["high"], r["low"], r["close"], r["bars_30s"], 1]
        else:
            rec[1] = r["trading_date"]
            rec[3] = max(rec[3], r["high"]); rec[4] = min(rec[4], r["low"]); rec[5] = r["close"]
            rec[6] += r["bars_30s"]; rec[7] += 1
    month_rows = []
    prev_close = None
    for m in sorted(months):
        fd, ld, o, hi, lo, c, bars, days_n = months[m]
        month_rows.append({
            "month": m, "first_date": fd, "last_date": ld, "open": round(o, 3),
            "high": round(hi, 3), "low": round(lo, 3), "close": round(c, 3),
            "trading_days": days_n, "return_pct": round((c / prev_close - 1) * 100, 3) if prev_close else "",
            "intramonth_range_pct": round((hi - lo) / lo * 100, 3),
            "partial_month": m in (daily_rows[0]["trading_date"][:7], daily_rows[-1]["trading_date"][:7]),
        })
        prev_close = c
    write_csv(TABLES / "monthly_returns.csv", month_rows)
    summary["monthly_returns"] = month_rows

    # anomalies
    summary["anomaly_check"] = json.loads((OUT / "anomaly_check.json").read_text(encoding="utf-8"))[
        "top20_abs_steps_le_120s"][:10]

    (OUT / "summary_market.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("daily returns:", json.dumps(daily_desc, indent=2))
    print("drawdown:", json.dumps(summary["drawdown"], indent=2))
    print("gaps:", json.dumps({k: v for k, v in summary["gaps"].items() if k not in ("intraday_121_1800s",)}, indent=2))
    print(f"done in {time.perf_counter()-t0:.1f}s")


def pearson_simple(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = math.fsum(xs) / n; my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    syy = math.fsum((y - my) ** 2 for y in ys)
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


if __name__ == "__main__":
    main()
