"""Scan raw XAUUSD rows for extreme short-horizon moves and inspect context."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

RAW = Path(r"C:\XAUUSD_Tick25_All.csv")
OUT = Path(__file__).resolve().parent.parent / "out"


def parse_ts(s: str) -> float:
    return datetime.fromisoformat(s.strip()).astimezone(timezone.utc).timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


def main() -> None:
    # First pass: top absolute close-to-close moves for dt <= 120 s, plus all
    # rows near the known extreme so we can inspect context.
    top: list[tuple[float, dict]] = []
    context: list[dict] = []
    event_start = parse_ts("2026-01-30T21:50:00Z")
    event_end = parse_ts("2026-01-30T22:05:00Z")
    prev = None
    day_hi = {}
    day_lo = {}
    outlier_count = 0
    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        for row in reader:
            ts = parse_ts(row[0])
            o, h, l, c = map(float, row[1:5])
            rec = {"ts": ts, "iso": iso(ts), "o": o, "h": h, "l": l, "c": c, "v": row[5], "sp": row[6]}
            if event_start <= ts <= event_end:
                context.append(rec)
            if prev is not None:
                dt = ts - prev["ts"]
                if 0 < dt <= 120.0:
                    pct = c / prev["c"] - 1.0
                    if len(top) < 20 or abs(pct) > abs(top[-1][0]):
                        top.append((pct, {"ts": rec["iso"], "prev_iso": prev["iso"], "dt": dt,
                                          "prev_close": prev["c"], "close": c, "pct": pct * 100.0}))
                        top.sort(key=lambda x: abs(x[0]), reverse=True)
                        top[:] = top[:20]
            prev = rec

    # Context after the worst 7.5 s move: closes at +1m, +5m, +15m, +1h.
    worst = top[0][1]
    w_ts = parse_ts(worst["ts"])
    follow_targets = [60, 300, 900, 3600, 14400]
    follow = {}

    # Second scan for post-event closes and single-bar suspicious spike/rebound.
    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        next(reader)
        last = None
        for row in reader:
            ts = parse_ts(row[0])
            c = float(row[4])
            for tgt in follow_targets:
                if tgt not in follow and ts >= w_ts + tgt:
                    follow[tgt] = {"iso": iso(ts), "close": c, "pct_vs_worst": (c / worst["close"] - 1.0) * 100.0}
            last = row

    out = {
        "top20_abs_steps_le_120s": [x[1] for x in top],
        "worst_event_context": context,
        "post_event": follow,
        "last_row": last,
        "columns": header,
    }
    (OUT / "anomaly_check.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("TOP 20 STEPS (dt <= 120s)")
    for _, r in top:
        print(f"  {r['ts']} prev={r['prev_close']:.2f} close={r['close']:.2f} {r['pct']:+.3f}% dt={r['dt']:.2f}s")
    print("\nCONTEXT around worst event:")
    for r in context:
        if abs(r["ts"] - w_ts) <= 300:
            print(f"  {r['iso']} O={r['o']:.2f} H={r['h']:.2f} L={r['l']:.2f} C={r['c']:.2f}")
    print("\nPOST EVENT:", json.dumps(follow, indent=2))


if __name__ == "__main__":
    main()
