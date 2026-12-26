"""Build UTC 5-minute bars from the raw 50-tick XAUUSD CSV (stdlib only).

Raw row convention (inferred and evidenced in the audit report):
  OpenTimeUtc = timestamp of the first tick in the 50-tick bar; OHLC spans the
  ticks in that bar. Each raw row has TickVolume=50 (last row 15), so the file
  is a 50-tick bar series, not true ticks. We aggregate rows whose start
  timestamps fall in the same UTC 5-minute bucket. This yields bars spanning
  about 16:55-16:59 ET at the daily close (better close coverage than the
  supplied M5 file, which stops at 16:50/16:55 ET).

Outputs:
  out/bars5m.csv        UTC 5-minute OHLCV + raw-bar count
  out/bars_meta.json    coverage and 1m/5m bucket counts
"""
from __future__ import annotations

import csv
import json
import math
import time
from array import array
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAW = Path(r"C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv")
OUT = Path(__file__).resolve().parent.parent / "out"
OUT.mkdir(parents=True, exist_ok=True)
UTC = timezone.utc


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


DST = {
    y: (
        datetime(y, 3, nth_weekday(y, 3, 6, 2).day, 7, 0, tzinfo=UTC).timestamp(),
        datetime(y, 11, nth_weekday(y, 11, 6, 1).day, 6, 0, tzinfo=UTC).timestamp(),
    )
    for y in range(2007, 2027)
}


def et_off(ts: float) -> int:
    s, e = DST[datetime.fromtimestamp(ts, UTC).year]
    return -4 * 3600 if s <= ts < e else -5 * 3600


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    t0 = time.perf_counter()
    # determine bounds cheaply from audit JSON / first+last lines
    meta_path = OUT / "audit_tick50.json"
    if meta_path.exists():
        aud = json.loads(meta_path.read_text(encoding="utf-8"))
        first_ts = datetime.fromisoformat(aud["first_utc"]).timestamp()
        last_ts = datetime.fromisoformat(aud["last_utc"]).timestamp()
    else:
        with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
            r = csv.reader(fh); next(r); first_row = next(r)
        with RAW.open("rb") as fh:
            fh.seek(-4096, 2); tail = fh.read().decode("utf-8", errors="replace").strip().splitlines()[-1]
        last_row = next(csv.reader([tail]))
        first_ts = datetime.fromisoformat(first_row[0]).timestamp()
        last_ts = datetime.fromisoformat(last_row[0]).timestamp()

    b1_start = int(first_ts // 60) * 60
    b1_end = int(last_ts // 60) * 60
    n1 = int((b1_end - b1_start) // 60) + 1
    c1 = array("I", [0]) * n1

    out_path = OUT / "bars5m.csv"
    rows = 0
    cur_b = None
    o = h = l = c = None
    nraw = 0
    first_in = last_in = None
    bars_written = 0
    row_volumes = Counter()
    last_raw = None

    with RAW.open("r", encoding="utf-8-sig", newline="") as fh, out_path.open("w", newline="", encoding="utf-8") as out:
        reader = csv.reader(fh)
        header = next(reader)
        w = csv.writer(out)
        w.writerow(["bucket_start_utc", "open", "high", "low", "close", "tick_volume_placeholder", "raw_bar_count", "first_raw_utc", "last_raw_utc"])
        for row in reader:
            ts_s, o_s, h_s, l_s, c_s, v_s, sp_s = row
            ts = datetime.fromisoformat(ts_s).timestamp()
            oo = float(o_s); hh = float(h_s); ll = float(l_s); cc = float(c_s)
            vv = int(float(v_s))
            rows += 1
            row_volumes[vv] += 1
            last_raw = (ts, oo, hh, ll, cc, vv)
            i1 = int((int(ts // 60) * 60 - b1_start) // 60)
            c1[i1] += 1
            b5 = int(ts // 300) * 300
            if cur_b is None:
                cur_b = b5; o = oo; h = hh; l = ll; c = cc; nraw = 1; first_in = last_in = ts
            elif b5 == cur_b:
                if hh > h: h = hh
                if ll < l: l = ll
                c = cc
                nraw += 1
                last_in = ts
            else:
                w.writerow([iso_utc(cur_b), f"{o:.6f}", f"{h:.6f}", f"{l:.6f}", f"{c:.6f}", 50 * nraw, nraw, iso_utc(first_in), iso_utc(last_in)])
                bars_written += 1
                cur_b = b5; o = oo; h = hh; l = ll; c = cc; nraw = 1; first_in = last_in = ts
        if cur_b is not None:
            w.writerow([iso_utc(cur_b), f"{o:.6f}", f"{h:.6f}", f"{l:.6f}", f"{c:.6f}", 50 * nraw, nraw, iso_utc(first_in), iso_utc(last_in)])
            bars_written += 1

    filled1 = sum(1 for x in c1 if x)
    # active 1-minute segments split at unfilled runs > 2 minutes (gap > 120s)
    seg_n = 0; seg_filled = 0; seg_slots = 0; seg_start = None; prev_filled = None
    last_filled = None
    for i in range(n1):
        if c1[i]:
            if prev_filled is None:
                seg_start = i
            elif i - prev_filled > 2:
                seg_n += 1
                seg_slots += prev_filled - seg_start + 1
                seg_start = i
            prev_filled = i
    if prev_filled is not None:
        seg_n += 1
        seg_slots += prev_filled - seg_start + 1

    # counts >1 raw bar per minute
    multi = sum(1 for x in c1 if x > 1)
    meta = {
        "raw": str(RAW),
        "rows": rows,
        "header": header,
        "first_utc": datetime.fromtimestamp(first_ts, UTC).isoformat(),
        "last_utc": datetime.fromtimestamp(last_ts, UTC).isoformat(),
        "raw_volume_values": dict(row_volumes),
        "bars5m": bars_written,
        "bucket_1m_start_utc": iso_utc(b1_start),
        "bucket_1m_end_utc": iso_utc(b1_end),
        "one_minute_slots": n1,
        "one_minute_filled": filled1,
        "one_minute_fill_of_all_slots": round(filled1 / n1, 5),
        "one_minute_active_segments": seg_n,
        "one_minute_active_slots": seg_slots,
        "one_minute_fill_in_active_segments": round(filled1 / seg_slots, 6),
        "one_minute_slots_with_gt1_rawbar": multi,
        "elapsed_s": round(time.perf_counter() - t0, 1),
    }
    (OUT / "bars_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))
    print(f"done {time.perf_counter()-t0:.1f}s")


if __name__ == "__main__":
    main()
