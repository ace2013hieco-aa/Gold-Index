"""Data-quality and descriptive market report for the Tick50-derived 5m bars."""
from __future__ import annotations

import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_common import (  # noqa: E402
    OUT, TABLES, UTC, day_str, describe, et_dt, et_iso, load_bars5m, qsorted, session_id,
    session_name, trading_dayno, utc_iso, write_csv,
)


def main():
    t_start = datetime.now(UTC)
    bars = load_bars5m()
    ts = bars["ts"]; o = bars["o"]; h = bars["h"]; l = bars["l"]; c = bars["c"]; nraw = bars["nraw"]
    start = bars["start"]; n_grid = bars["n_grid"]; gfilled = bars["gfilled"]; gclose = bars["gclose"]
    gidx = bars["gidx"]; seg = bars["seg"]; prefix = bars["prefix"]
    n_bars = len(ts)
    meta = json.loads((OUT / "bars_meta.json").read_text(encoding="utf-8"))
    audit = json.loads((OUT / "audit_tick50.json").read_text(encoding="utf-8"))
    summary = {}

    # ---------- 5m grid completeness ----------
    filled_grid = sum(gfilled)
    # segment ranges (split at >30m gaps)
    seg_ranges = []
    cur_start = None; prev = None
    for i in range(n_grid):
        if gfilled[i]:
            if prev is None:
                cur_start = i
            elif i - prev > 6:
                seg_ranges.append((cur_start, prev))
                cur_start = i
            prev = i
    if prev is not None:
        seg_ranges.append((cur_start, prev))
    active_slots = sum(b - a + 1 for a, b in seg_ranges)
    missing_in_segments = active_slots - filled_grid
    summary["grid_5m"] = {
        "grid_start_utc": utc_iso(start), "grid_end_utc": utc_iso(start + (n_grid - 1) * 300),
        "grid_slots": n_grid, "filled_slots": filled_grid, "blank_slots": n_grid - filled_grid,
        "fill_of_all_calendar_slots": round(filled_grid / n_grid, 5),
        "segments_gap_gt_30m": len(seg_ranges),
        "active_segment_slots": active_slots,
        "missing_slots_inside_segments": missing_in_segments,
        "fill_inside_segments": round(filled_grid / active_slots, 6),
        "segment_len_median_slots": statistics.median([b - a + 1 for a, b in seg_ranges]),
        "segment_len_min_slots": min(b - a + 1 for a, b in seg_ranges),
        "segment_len_max_slots": max(b - a + 1 for a, b in seg_ranges),
    }

    # ---------- gaps between consecutive 5m bars ----------
    gap_cats = Counter()
    gap_examples = []
    gaps_5_30 = []
    for i in range(1, n_bars):
        g = ts[i] - ts[i - 1]
        if g <= 300:
            gap_cats["<=5m (contiguous)"] += 1
        elif g <= 900:
            gap_cats["5-15m"] += 1; gaps_5_30.append((g, ts[i - 1], ts[i]))
        elif g <= 1800:
            gap_cats["15-30m"] += 1; gaps_5_30.append((g, ts[i - 1], ts[i]))
        elif g <= 3900:
            gap_cats["30-65m (daily close)"] += 1
        elif g <= 5400:
            gap_cats["65-90m"] += 1
        elif g <= 86400:
            gap_cats["90m-24h (holiday/early close)"] += 1
        else:
            gap_cats[">24h (weekend/holiday)"] += 1
    summary["gaps_5m"] = {
        "categories": dict(gap_cats),
        "gaps_5_to_30m": len(gaps_5_30),
        "gaps_5_to_30m_share_of_transitions": round(len(gaps_5_30) / (n_bars - 1), 5),
        "gaps_5_to_30m_total_missing_slots": sum(int(round(g / 300)) - 1 for g, _, _ in gaps_5_30),
        "top_5_to_30m_gaps": [
            {"minutes": round(g / 60, 1), "from_et": et_iso(a), "to_et": et_iso(b)}
            for g, a, b in sorted(gaps_5_30, key=lambda x: -x[0])[:15]
        ],
    }

    # ---------- by year / session gap rates ----------
    year_stats = defaultdict(lambda: {"bars": 0, "gap_5_30": 0, "gap_daily": 0, "gap_long": 0, "transitions": 0})
    for i in range(n_bars):
        y = datetime.fromtimestamp(ts[i], UTC).year
        year_stats[y]["bars"] += 1
        if i:
            g = ts[i] - ts[i - 1]
            year_stats[y]["transitions"] += 1
            if 300 < g <= 1800:
                year_stats[y]["gap_5_30"] += 1
            elif 1800 < g <= 5400:
                year_stats[y]["gap_daily"] += 1
            elif g > 5400:
                year_stats[y]["gap_long"] += 1
    year_rows = []
    for y in sorted(year_stats):
        s = year_stats[y]
        year_rows.append({"year": y, "bars_5m": s["bars"], "transitions": s["transitions"],
                          "gaps_5_30m": s["gap_5_30"],
                          "gap_5_30m_pct": round(s["gap_5_30"] / s["transitions"] * 100, 2) if s["transitions"] else None,
                          "daily_or_holiday_gaps": s["gap_daily"], "long_gaps": s["gap_long"]})
    write_csv(TABLES / "quality_by_year.csv", year_rows)
    summary["quality_by_year"] = year_rows

    sess_stats = defaultdict(lambda: {"bars": 0, "gap_5_30": 0, "transitions": 0})
    for i in range(n_bars):
        sname = session_name(ts[i])
        sess_stats[sname]["bars"] += 1
        if i and ts[i] - ts[i - 1] <= 1800:
            sess_stats[sname]["transitions"] += 1
            if ts[i] - ts[i - 1] > 300:
                sess_stats[sname]["gap_5_30"] += 1
    sess_rows = []
    for sname in ["asia", "london", "overlap", "new_york", "off_hours", "closed"]:
        s = sess_stats[sname]
        if s["bars"]:
            sess_rows.append({"session": sname, "bars_5m": s["bars"], "intraday_transitions": s["transitions"],
                              "gaps_5_30m": s["gap_5_30"],
                              "gap_5_30m_pct": round(s["gap_5_30"] / s["transitions"] * 100, 2) if s["transitions"] else None})
    write_csv(TABLES / "quality_by_session.csv", sess_rows)
    summary["quality_by_session"] = sess_rows

    # ---------- timeframe completeness ----------
    tf_rows = []
    for label, sec in [(5, 300), (15, 900), (30, 1800), (60, 3600), (120, 7200)]:
        filled_b = set()
        expected = 0
        for a, b in seg_ranges:
            seg_t0 = start + a * 300; seg_t1 = start + b * 300
            expected += int(seg_t1 // sec) - int(seg_t0 // sec) + 1
        for t in ts:
            filled_b.add(int(t // sec) * sec)
        rows = len(filled_b)
        tf_rows.append({"timeframe_min": label, "bars": rows, "expected_slots_in_5m_segments": expected,
                        "missing_slots": expected - rows,
                        "fill_inside_segments_pct": round(rows / expected * 100, 3) if expected else None,
                        "note": "aggregated from 5m bars" if label > 5 else "native 5m grid"})
    # 1m from build metadata
    one_min_expected = 5 * n_bars
    tf_rows.insert(0, {
        "timeframe_min": 1, "bars": meta["one_minute_filled"],
        "expected_slots_in_5m_segments": one_min_expected,
        "missing_slots": one_min_expected - meta["one_minute_filled"],
        "fill_inside_segments_pct": round(meta["one_minute_filled"] / one_min_expected * 100, 3),
        "note": "1m bucket has >=1 raw 50-tick bar start; expected = 5 x active 5m bars",
    })
    write_csv(TABLES / "timeframe_completeness.csv", tf_rows)
    summary["timeframe_completeness"] = tf_rows

    # ---------- 5m bar OHLC integrity ----------
    ohlc_bad = sum(1 for i in range(n_bars) if h[i] < max(o[i], c[i]) - 1e-9 or l[i] > min(o[i], c[i]) + 1e-9 or l[i] > h[i] + 1e-9)
    summary["bars_5m_integrity"] = {
        "bars": n_bars, "ohlc_violations": ohlc_bad,
        "raw_bars_per_5m_min": min(nraw), "raw_bars_per_5m_median": statistics.median(nraw),
        "raw_bars_per_5m_mean": round(statistics.fmean(nraw), 3), "raw_bars_per_5m_max": max(nraw),
        "raw_bars_per_5m_p95": qsorted(sorted(nraw), .95),
        "raw_bars_per_5m_p99": qsorted(sorted(nraw), .99),
    }

    # ---------- daily bars ----------
    day_bars = defaultdict(list)
    for i in range(n_bars):
        day_bars[trading_dayno(ts[i])].append(i)
    day_keys = sorted(day_bars)
    daily = []
    for d in day_keys:
        idxs = day_bars[d]
        first = idxs[0]; last = idxs[-1]
        daily.append({
            "dayno": d, "day": day_str(d), "bars": len(idxs),
            "first_utc": utc_iso(ts[first]), "last_utc": utc_iso(ts[last]),
            "first_et": et_iso(ts[first]), "last_et": et_iso(ts[last]),
            "open": o[first], "high": max(h[i] for i in idxs), "low": min(l[i] for i in idxs),
            "close": c[last], "raw_bars": sum(nraw[i] for i in idxs),
        })
    # mark partial: first and last day, and days with < 200 bars (early close / outage)
    for x in daily:
        x["partial"] = x["day"] == daily[0]["day"] or x["day"] == daily[-1]["day"] or x["bars"] < 200
    write_csv(TABLES / "daily_bars.csv", daily)
    full = [x for x in daily if not x["partial"]]
    # daily returns on consecutive available full days; note missing days
    rets = []
    for a, b in zip(full, full[1:]):
        ret = (b["close"] / a["close"] - 1) * 100
        rets.append({"day": b["day"], "prev_day": a["day"], "ret_pct": ret, "close": b["close"]})
    ret_vals = [x["ret_pct"] for x in rets]
    n = len(ret_vals); mean = statistics.fmean(ret_vals)
    std = math.sqrt(sum((x - mean) ** 2 for x in ret_vals) / n)
    skew = sum(((x - mean) / std) ** 3 for x in ret_vals) / n
    # drawdown
    peak = full[0]["close"]; peak_day = full[0]["day"]; mdd = 0.0; mdd_pair = None
    for x in full:
        if x["close"] > peak:
            peak = x["close"]; peak_day = x["day"]
        dd = x["close"] / peak - 1
        if dd < mdd:
            mdd = dd; mdd_pair = (peak_day, x["day"], peak, x["close"])
    top_days = sorted(rets, key=lambda x: -abs(x["ret_pct"]))[:20]
    summary["daily"] = {
        "trading_day_buckets": len(daily), "partial_days": sum(1 for x in daily if x["partial"]),
        "full_days": len(full), "first_full_day": full[0]["day"], "last_full_day": full[-1]["day"],
        "first_close": full[0]["close"], "last_close": full[-1]["close"],
        "total_return_pct": round((full[-1]["close"] / full[0]["close"] - 1) * 100, 3),
        "daily_returns_n": n, "mean_pct": round(mean, 4), "std_pct": round(std, 4),
        "ann_vol_pct_252": round(std * math.sqrt(252), 3), "skew": round(skew, 4),
        "up_days": sum(1 for x in ret_vals if x > 0), "down_days": sum(1 for x in ret_vals if x < 0),
        "min_pct": round(min(ret_vals), 3), "max_pct": round(max(ret_vals), 3),
        "p01_pct": round(qsorted(sorted(ret_vals), .01), 3), "p99_pct": round(qsorted(sorted(ret_vals), .99), 3),
        "max_drawdown_pct": round(mdd * 100, 3), "max_drawdown_pair": mdd_pair,
        "highest_close": max(x["close"] for x in full), "lowest_close": min(x["close"] for x in full),
        "top_20_days": [{"day": x["day"], "ret_pct": round(x["ret_pct"], 3), "close": x["close"]} for x in top_days],
        "partial_day_list": [{"day": x["day"], "bars": x["bars"], "first_et": x["first_et"], "last_et": x["last_et"]} for x in daily if x["partial"]][:30],
    }
    # monthly and yearly returns
    month_last = {}
    for x in full:
        month_last[x["day"][:7]] = (x["day"], x["close"])
    months = sorted(month_last)
    mrows = []
    for a, b in zip(months, months[1:]):
        mrows.append({"month": b, "close": month_last[b][1],
                      "ret_pct": round((month_last[b][1] / month_last[a][1] - 1) * 100, 3)})
    write_csv(TABLES / "monthly_returns.csv", mrows)
    year_last = {}
    for x in full:
        year_last[x["day"][:4]] = (x["day"], x["close"])
    years = sorted(year_last)
    yrows = []
    for a, b in zip(years, years[1:]):
        yrows.append({"year": b, "close": year_last[b][1],
                      "ret_pct": round((year_last[b][1] / year_last[a][1] - 1) * 100, 3)})
    write_csv(TABLES / "yearly_returns.csv", yrows)
    summary["monthly_returns"] = mrows
    summary["yearly_returns"] = yrows

    # ---------- 5m returns ----------
    r5 = []
    for i in range(1, n_bars):
        if ts[i] - ts[i - 1] == 300:
            r5.append((c[i] / c[i - 1] - 1) * 1e4)
    summary["returns_5m_bps"] = describe(r5)
    # by session and ET hour
    sess_r = defaultdict(list); hour_r = defaultdict(list)
    for i in range(1, n_bars):
        if ts[i] - ts[i - 1] == 300:
            r = (c[i] / c[i - 1] - 1) * 1e4
            sess_r[session_name(ts[i])].append(r)
            hour_r[et_dt(ts[i]).hour].append(r)
    srows = []
    for sname in ["asia", "london", "overlap", "new_york", "off_hours"]:
        vals = sess_r.get(sname, [])
        if vals:
            d = describe(vals)
            srows.append({"session": sname, "n": d["n"], "mean_bps": d["mean"], "std_bps": d["std"],
                          "mean_abs_bps": round(statistics.fmean(abs(v) for v in vals), 3),
                          "skew": d["skew"], "p01_bps": d["p01"], "p99_bps": d["p99"]})
    write_csv(TABLES / "session_5m_returns.csv", srows)
    hrows = []
    for hh in range(24):
        vals = hour_r.get(hh, [])
        if vals:
            d = describe(vals)
            hrows.append({"et_hour": hh, "n": d["n"], "mean_bps": d["mean"], "std_bps": d["std"],
                          "mean_abs_bps": round(statistics.fmean(abs(v) for v in vals), 3)})
    write_csv(TABLES / "hourly_5m_returns.csv", hrows)
    summary["session_5m_returns"] = srows
    summary["hourly_5m_returns"] = hrows

    # top 5m moves
    moves = []
    for i in range(1, n_bars):
        if ts[i] - ts[i - 1] == 300:
            ret = (c[i] / c[i - 1] - 1) * 1e4
            moves.append((abs(ret), ret, ts[i], c[i - 1], c[i]))
    moves.sort(reverse=True)
    summary["top_5m_moves"] = [
        {"bucket_et": et_iso(t), "ret_bps": round(r, 2), "from": p0, "to": p1}
        for _, r, t, p0, p1 in moves[:25]
    ]

    # day bar counts and clock distributions
    bar_counts = [x["bars"] for x in daily]
    summary["daily_bar_counts"] = {
        "min": min(bar_counts), "p05": qsorted(sorted(bar_counts), .05), "median": statistics.median(bar_counts),
        "mean": round(statistics.fmean(bar_counts), 2), "p95": qsorted(sorted(bar_counts), .95), "max": max(bar_counts),
        "counts_lt_200": sum(1 for x in bar_counts if x < 200),
        "counts_ge_270": sum(1 for x in bar_counts if x >= 270),
    }
    first_clock = Counter(x["first_et"][11:16] for x in daily)
    last_clock = Counter(x["last_et"][11:16] for x in daily)
    last_by_wd = defaultdict(Counter)
    for x in daily:
        wd = date.fromisoformat(x["day"]).weekday()
        last_by_wd[wd][x["last_et"][11:16]] += 1
    summary["daily_clocks"] = {
        "first_clock_top": first_clock.most_common(10),
        "last_clock_top": last_clock.most_common(12),
        "last_clock_by_weekday": {str(k): v.most_common(6) for k, v in last_by_wd.items()},
    }
    summary["elapsed_s"] = round((datetime.now(UTC) - t_start).total_seconds(), 1)
    (OUT / "quality_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("monthly_returns", "yearly_returns", "top_5m_moves", "daily")}, indent=2))
    print("top 5m moves:", json.dumps(summary["top_5m_moves"][:12], indent=2))
    print("top 20 days:", json.dumps(summary["daily"]["top_20_days"], indent=2))
    print("done", summary["elapsed_s"])


if __name__ == "__main__":
    main()
