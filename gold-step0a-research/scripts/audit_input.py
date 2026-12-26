"""Full streaming audit of XAUUSD_Tick50_All.csv (stdlib only).

Reads the raw file once and writes a JSON audit summary. Does not modify the input.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAW = Path(r"C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv")
OUT = Path(__file__).resolve().parent.parent / "out"
OUT.mkdir(parents=True, exist_ok=True)
UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


DST = {}
for _y in range(2007, 2027):
    DST[_y] = (
        datetime(_y, 3, nth_weekday(_y, 3, 6, 2).day, 7, 0, tzinfo=UTC).timestamp(),
        datetime(_y, 11, nth_weekday(_y, 11, 6, 1).day, 6, 0, tzinfo=UTC).timestamp(),
    )


def et_offset(ts: float) -> int:
    y = EPOCH.year if False else datetime.fromtimestamp(ts, UTC).year
    s, e = DST[y]
    return -4 * 3600 if s <= ts < e else -5 * 3600


def et_iso(ts: float) -> str:
    off = et_offset(ts)
    dt = datetime.fromtimestamp(ts + off, UTC)
    return dt.strftime("%Y-%m-%d %H:%M:%S") + (" EDT" if off == -4 * 3600 else " EST")


def dayno(ts: float) -> int:
    # 17:00 ET trading-day rollover
    return int((ts + et_offset(ts) + 7 * 3600) // 86400)


def day_str(d: int) -> str:
    return (date(1970, 1, 1) + timedelta(days=d)).isoformat()


def quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    f = pos - lo
    return sorted_vals[lo] * (1 - f) + sorted_vals[hi] * f


def main() -> None:
    t0 = time.perf_counter()
    rows = 0
    bad_len = 0
    bad_parse = 0
    bad_nan = 0
    ohlc_bad = 0
    nonpos = 0
    duplicate_ts = 0
    nonmonotonic = 0
    header = None
    first_ts = last_ts = None
    first_row = last_row = None
    prev_ts = None
    prev_close = None
    min_price = float("inf")
    max_price = float("-inf")
    min_close = float("inf")
    max_close = float("-inf")
    vol_counter: Counter[int] = Counter()
    spread_counter: Counter[float] = Counter()
    interval_edges = [0, 0.25, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 30, 45, 60, 90, 120, 300, 600, 1800, 3600, 7200, 86400, 7 * 86400, 1e12]
    interval_bins = [0] * (len(interval_edges) - 1)
    interval_sum = 0.0
    interval_n = 0
    gap_over_120 = 0
    gap_over_3600 = 0
    gap_over_day = 0
    gap_cats = Counter()
    top_steps: list[tuple[float, float, float, float, float]] = []  # abs pct, ts, prev_c, c, dt
    top_gaps: list[tuple[float, float, float, float, float]] = []  # dt, prev_ts, ts, prev_c, c
    day_counts: Counter[int] = Counter()
    day_first: dict[int, float] = {}
    day_last: dict[int, float] = {}
    month_counts: Counter[str] = Counter()
    year_counts: Counter[int] = Counter()
    weekday_counts: Counter[int] = Counter()
    utc_hour_counts: Counter[int] = Counter()
    max_volume_seen = None

    def cat_gap(dt: float) -> str:
        if dt <= 300:
            return "121-300s"
        if dt <= 1800:
            return "301-1800s"
        if dt <= 7200:
            return "0.5-2h"
        if dt <= 86400:
            return "2-24h"
        return ">24h"

    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        for row in reader:
            rows += 1
            if len(row) != 7:
                bad_len += 1
                continue
            try:
                ts_s, o_s, h_s, l_s, c_s, v_s, sp_s = row
                # fast ISO parser: fromisoformat accepts 7 fractional digits on py3.11+
                ts = datetime.fromisoformat(ts_s).timestamp()
                o = float(o_s); h = float(h_s); l = float(l_s); c = float(c_s)
                v = int(float(v_s)); sp = float(sp_s)
            except Exception:
                bad_parse += 1
                continue
            if not all(math.isfinite(x) for x in (o, h, l, c, sp)):
                bad_nan += 1
                continue
            if min(o, h, l, c) <= 0:
                nonpos += 1
            if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9 or l > h + 1e-9:
                ohlc_bad += 1
            if first_ts is None:
                first_ts = ts
                first_row = row
            last_ts = ts
            last_row = row
            if o < min_price: min_price = o
            if h < min_price: min_price = h
            if l < min_price: min_price = l
            if c < min_price: min_price = c
            if o > max_price: max_price = o
            if h > max_price: max_price = h
            if l > max_price: max_price = h
            if c > max_price: max_price = c
            if c < min_close: min_close = c
            if c > max_close: max_close = c
            vol_counter[v] += 1
            spread_counter[sp] += 1
            d = dayno(ts)
            day_counts[d] += 1
            if d not in day_first:
                day_first[d] = ts
            day_last[d] = ts
            dt_obj = datetime.fromtimestamp(ts, UTC)
            month_counts[dt_obj.strftime("%Y-%m")] += 1
            year_counts[dt_obj.year] += 1
            weekday_counts[dt_obj.weekday()] += 1
            utc_hour_counts[dt_obj.hour] += 1

            if prev_ts is not None:
                dt = ts - prev_ts
                if dt < 0:
                    nonmonotonic += 1
                elif dt == 0:
                    duplicate_ts += 1
                if dt >= 0:
                    interval_sum += dt
                    interval_n += 1
                    for i in range(len(interval_edges) - 1):
                        if interval_edges[i] <= dt < interval_edges[i + 1]:
                            interval_bins[i] += 1
                            break
                    if dt > 120:
                        gap_over_120 += 1
                        gap_cats[cat_gap(dt)] += 1
                        if dt > 3600: gap_over_3600 += 1
                        if dt > 86400: gap_over_day += 1
                        rec = (dt, prev_ts, ts, prev_close, c)
                        if len(top_gaps) < 30 or dt > top_gaps[-1][0]:
                            top_gaps.append(rec)
                            top_gaps.sort(key=lambda x: -x[0])
                            del top_gaps[30:]
                    if prev_close is not None and 0 < dt <= 120:
                        pct = c / prev_close - 1.0
                        rec = (abs(pct), ts, prev_close, c, dt)
                        if len(top_steps) < 30 or rec[0] > top_steps[-1][0]:
                            top_steps.append(rec)
                            top_steps.sort(key=lambda x: -x[0])
                            del top_steps[30:]
            prev_ts = ts
            prev_close = c

    days = sorted(day_counts)
    # trading day calendar: expected weekdays with bars between first/last
    present_days = {date.fromisoformat(day_str(d)) for d in days}
    d0 = date.fromisoformat(day_str(days[0])); d1 = date.fromisoformat(day_str(days[-1]))
    missing_weekdays = []
    d = d0
    while d <= d1:
        if d.weekday() < 5 and d not in present_days:
            missing_weekdays.append(d.isoformat())
        d += timedelta(days=1)

    # day-count distribution and bar timestamps
    dc_vals = sorted(day_counts.values())
    day_last_clock = Counter()
    day_last_wd_clock: dict[int, Counter] = {i: Counter() for i in range(7)}
    for dno in days:
        ts = day_last[dno]
        et = et_iso(ts)
        clock = et[11:19]
        day_last_clock[clock] += 1
        wd = (datetime.fromisoformat(day_str(dno)).weekday())
        day_last_wd_clock[wd][clock] += 1
    day_first_clock = Counter(et_iso(day_first[d])[11:19] for d in days)

    # month gaps
    sorted_iv = []
    # interval histogram already in bins; compute major quantiles approximately from bins if needed
    audit = {
        "raw_path": str(RAW),
        "bytes": RAW.stat().st_size,
        "header": header,
        "rows": rows,
        "bad_len": bad_len,
        "bad_parse": bad_parse,
        "bad_nan": bad_nan,
        "ohlc_violations": ohlc_bad,
        "nonpositive": nonpos,
        "duplicate_timestamps": duplicate_ts,
        "nonmonotonic": nonmonotonic,
        "first_row": first_row,
        "last_row": last_row,
        "first_utc": datetime.fromtimestamp(first_ts, UTC).isoformat() if first_ts else None,
        "last_utc": datetime.fromtimestamp(last_ts, UTC).isoformat() if last_ts else None,
        "first_et": et_iso(first_ts) if first_ts else None,
        "last_et": et_iso(last_ts) if last_ts else None,
        "first_close": float(first_row[4]) if first_row else None,
        "last_close": float(last_row[4]) if last_row else None,
        "close_min": min_close,
        "close_max": max_close,
        "price_min": min_price,
        "price_max": max_price,
        "unique_tick_volume": len(vol_counter),
        "tick_volume_top": vol_counter.most_common(20),
        "tick_volume_min": min(vol_counter) if vol_counter else None,
        "tick_volume_max": max(vol_counter) if vol_counter else None,
        "unique_spread": len(spread_counter),
        "spread_top": spread_counter.most_common(10),
        "mean_interval_s": interval_sum / interval_n if interval_n else None,
        "interval_histogram": [
            {"lo": a, "hi": b, "count": c} for a, b, c in zip(interval_edges, interval_edges[1:], interval_bins) if c
        ],
        "gaps_over_120s": gap_over_120,
        "gaps_over_3600s": gap_over_3600,
        "gaps_over_day": gap_over_day,
        "gap_categories": dict(gap_cats),
        "top_gaps": [
            {"gap_s": g[0], "from_utc": datetime.fromtimestamp(g[1], UTC).isoformat(),
             "to_utc": datetime.fromtimestamp(g[2], UTC).isoformat(),
             "from_et": et_iso(g[1]), "to_et": et_iso(g[2]), "prev_close": g[3], "next_close": g[4]}
            for g in sorted(top_gaps, key=lambda x: -x[0])[:20]
        ],
        "top_120s_steps": [
            {"abs_pct": round(s[0] * 100, 5), "signed_pct": round((s[3] / s[2] - 1) * 100, 5),
             "ts_utc": datetime.fromtimestamp(s[1], UTC).isoformat(), "ts_et": et_iso(s[1]),
             "prev_close": s[2], "next_close": s[3], "dt_s": round(s[4], 3)}
            for s in top_steps[:30]
        ],
        "trading_days": len(days),
        "first_trading_day": day_str(days[0]),
        "last_trading_day": day_str(days[-1]),
        "missing_weekdays": missing_weekdays,
        "day_bar_counts": {"min": dc_vals[0], "median": quantile(dc_vals, .5), "mean": sum(dc_vals) / len(dc_vals), "max": dc_vals[-1]},
        "day_bar_count_most_common": Counter(dc_vals).most_common(15),
        "day_first_clock_top": day_first_clock.most_common(15),
        "day_last_clock_top": day_last_clock.most_common(20),
        "day_last_clock_by_weekday": {str(k): v.most_common(8) for k, v in day_last_wd_clock.items()},
        "years": dict(sorted(year_counts.items())),
        "months": dict(sorted(month_counts.items())),
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }
    (OUT / "audit_tick50.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(json.dumps(audit, indent=2))
    print(f"done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
