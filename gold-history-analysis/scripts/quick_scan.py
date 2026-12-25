"""Quick audit of the supplied XAUUSD CSV (streaming, stdlib only)."""
from __future__ import annotations

import csv
import sys
import time
from array import array
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

CSV_PATH = Path(r"C:\XAUUSD_Tick25_All.csv")
OUT = Path(__file__).resolve().parent.parent / "out"
OUT.mkdir(parents=True, exist_ok=True)


def parse_ts(s: str) -> datetime:
    # 2025-06-15T23:59:43.5760000Z -> 7 fractional digits accepted by fromisoformat
    return datetime.fromisoformat(s.strip()).astimezone(timezone.utc)


def main() -> None:
    t_start = time.perf_counter()
    n = 0
    bad = 0
    header = None
    first = last = None
    prev = None
    min_ts = None
    max_ts = None
    vol_counter: Counter[int] = Counter()
    spread_counter: Counter[float] = Counter()
    ohlc_violations = 0
    nonpositive = 0
    nonnumeric = 0
    dup_ts = 0
    nonmonotonic = 0
    intervals = array("d")
    # interval histogram in seconds
    bin_edges = [0, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600, 1800, 3600, 7200, 86400, 7 * 86400, 1e12]
    bins = [0] * (len(bin_edges) - 1)
    month_counts = Counter()
    day_counts = Counter()
    hour_counts = [0] * 24
    weekday_counts = [0] * 7
    price_min = float("inf")
    price_max = float("-inf")
    bad_rows = []
    gap_examples = []
    abs_ret_extremes = []  # (abs_move_pct, ts, prev_close)
    prev_ts = None
    prev_close = None

    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        for row in reader:
            n += 1
            if len(row) != 7:
                bad += 1
                if len(bad_rows) < 5:
                    bad_rows.append((n, "len!=7", row))
                continue
            ts_s, o_s, h_s, l_s, c_s, v_s, sp_s = row
            try:
                ts = parse_ts(ts_s)
                o = float(o_s); h = float(h_s); l = float(l_s); c = float(c_s)
                v = int(float(v_s)); sp = float(sp_s)
            except Exception as exc:  # noqa: BLE001
                bad += 1
                if len(bad_rows) < 5:
                    bad_rows.append((n, f"parse: {exc}", row))
                continue
            if not all(x == x and abs(x) != float("inf") for x in (o, h, l, c, sp)):
                nonnumeric += 1
                continue
            if min(o, h, l, c) <= 0:
                nonpositive += 1
            if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9 or l > h + 1e-9:
                ohlc_violations += 1
                if len(bad_rows) < 5:
                    bad_rows.append((n, "ohlc", row))
            vol_counter[v] += 1
            spread_counter[sp] += 1
            if o < price_min: price_min = o
            if c > price_max: price_max = c
            if min(l, o, c) < price_min: price_min = min(l, o, c)
            if max(h, o, c) > price_max: price_max = max(h, o, c)
            ts_epoch = ts.timestamp()
            if prev is not None:
                dt = ts_epoch - prev
                if dt < 0:
                    nonmonotonic += 1
                elif dt == 0:
                    dup_ts += 1
                intervals.append(dt)
                for i in range(len(bin_edges) - 1):
                    if bin_edges[i] <= dt < bin_edges[i + 1]:
                        bins[i] += 1
                        break
                if dt > 300 and len(gap_examples) < 30:
                    gap_examples.append((prev, ts_epoch, dt))
                if prev_close is not None and dt <= 120:
                    mv = (c / prev_close - 1.0) * 100.0
                    if abs(mv) > 0.0:
                        # keep top 10 in small insertion list
                        if len(abs_ret_extremes) < 10 or abs(mv) > abs_ret_extremes[-1][0]:
                            abs_ret_extremes.append((mv, ts, prev_close, c, dt))
                            abs_ret_extremes.sort(key=lambda x: abs(x[0]), reverse=True)
                            abs_ret_extremes[:] = abs_ret_extremes[:10]
            if first is None: first = ts
            last = ts
            if min_ts is None or ts < min_ts: min_ts = ts
            if max_ts is None or ts > max_ts: max_ts = ts
            prev = ts_epoch
            prev_ts = ts
            prev_close = c
            month_counts[f"{ts.year:04d}-{ts.month:02d}"] += 1
            day_counts[ts.date().isoformat()] += 1
            hour_counts[ts.hour] += 1
            weekday_counts[ts.weekday()] += 1

    elapsed = time.perf_counter() - t_start
    print(f"rows={n} bad={bad} ohlc_violations={ohlc_violations} nonpositive={nonpositive} dup_ts={dup_ts} nonmonotonic={nonmonotonic} elapsed={elapsed:.1f}s")
    print("header", header)
    print("range", first, "->", last)
    print("price min/max", price_min, price_max, "first/last close", "n/a (not stored)")
    print("unique volumes", len(vol_counter), vol_counter.most_common(10))
    print("unique spreads", len(spread_counter), spread_counter.most_common(10))
    print("bad rows", bad_rows)
    iv = sorted(intervals)
    def q(p):
        if not iv: return None
        return iv[min(len(iv) - 1, int(p * (len(iv) - 1)))]
    print("interval count", len(iv), "min", iv[0] if iv else None, "p50", q(0.5), "p90", q(0.9), "p95", q(0.95), "p99", q(0.99), "p99.9", q(0.999), "max", iv[-1] if iv else None)
    print("interval histogram:")
    for a, b, cnt in zip(bin_edges, bin_edges[1:], bins):
        if cnt:
            print(f"  [{a:g}, {b:g}): {cnt}")
    print("months", dict(sorted(month_counts.items())))
    print("weekday counts Mon..Sun", weekday_counts)
    print("hour UTC counts", hour_counts)
    print("first 20 gaps >300s:")
    for a, b, dt in gap_examples[:20]:
        print(" ", datetime.fromtimestamp(a, timezone.utc).isoformat(), "->", datetime.fromtimestamp(b, timezone.utc).isoformat(), f"{dt:.1f}s")
    print("top 10 consecutive abs move pct (dt<=120s):")
    for mv, ts, p0, p1, dt in abs_ret_extremes:
        print(f"  {mv:+.4f}% at {ts.isoformat()} {p0}->{p1} dt={dt:.2f}s")
    # Save interval histogram summary
    summary = OUT / "quick_scan_summary.txt"
    print("done", summary.parent)


if __name__ == "__main__":
    main()
