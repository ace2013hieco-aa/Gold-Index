"""Stream the raw XAUUSD CSV once and build a 30-second close grid plus gap metadata.

Output:
  out/grid30_close.csv   full 30-second UTC grid; blank close = no bar in that slot
  out/gaps_over_120s.csv gaps between consecutive raw bars larger than 120 s
  out/dataset_meta.json  coverage / basic audit facts
"""
from __future__ import annotations

import csv
import json
import math
import time
from array import array
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

RAW = Path(r"C:\XAUUSD_Tick25_All.csv")
OUT = Path(__file__).resolve().parent.parent / "out"
OUT.mkdir(parents=True, exist_ok=True)


def parse_ts(s: str) -> float:
    """Parse an explicit-offset ISO-8601 timestamp and convert it to UTC epoch.

    Naive timestamps (no timezone offset) are rejected rather than silently
    interpreted as local time or UTC. The original string is not rewritten;
    callers retain the source value for provenance.
    """
    if not isinstance(s, str):
        raise ValueError(f"timestamp must be an ISO-8601 string, got {type(s).__name__}")
    text = s.strip()
    if not text:
        raise ValueError("invalid timestamp: empty string")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 timestamp {s!r}: {exc}") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(
            f"naive timestamp without explicit timezone offset rejected: {s!r}; "
            "record and apply an explicit timezone interpretation instead of assuming local time or UTC"
        )
    return dt.astimezone(timezone.utc).timestamp()


def last_line_timestamp(path: Path) -> tuple[str, float]:
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 4096))
        tail = fh.read().decode("utf-8", errors="replace").strip().splitlines()
    row = next(csv.reader([tail[-1]]))
    return row[0], parse_ts(row[0])


def main() -> None:
    t0 = time.perf_counter()
    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        first_row = next(reader)
    first_ts = parse_ts(first_row[0])
    _, last_ts = last_line_timestamp(RAW)
    start_bucket = int(math.floor(first_ts / 30.0) * 30)
    end_bucket = int(math.floor(last_ts / 30.0) * 30)
    n_grid = (end_bucket - start_bucket) // 30 + 1
    grid = array("d", [math.nan]) * n_grid
    last_bar_close = [math.nan] * 0  # placeholder (unused)

    rows = 0
    parsed = 0
    bad = 0
    ohlc_bad = 0
    prev_ts = None
    prev_close = None
    gaps: list[tuple[float, float, float, float, float]] = []  # a,b,gap,prev_close,next_close
    gap_counts = Counter()
    volume_values = Counter()
    spread_values = Counter()
    buckets_touched = bytearray(n_grid)
    bar_count_in_bucket = 0
    first_close = None
    final_close = None
    price_min = float("inf")
    price_max = float("-inf")
    min_ts = None
    max_ts = None
    nonmono = dup = nonpos = 0
    max_abs_step = (0.0, None)

    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        next(reader)
        for row in reader:
            if len(row) != 7:
                bad += 1
                continue
            try:
                ts = parse_ts(row[0])
                o = float(row[1]); h = float(row[2]); l = float(row[3]); c = float(row[4])
                v = int(float(row[5])); sp = float(row[6])
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            rows += 1
            parsed += 1
            volume_values[v] += 1
            spread_values[sp] += 1
            if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9 or l > h + 1e-9:
                ohlc_bad += 1
            if min(o, h, l, c) <= 0:
                nonpos += 1
            if o < price_min: price_min = o
            if h < price_min: price_min = h
            if l < price_min: price_min = l
            if c < price_min: price_min = c
            if o > price_max: price_max = o
            if h > price_max: price_max = h
            if l > price_max: price_max = l
            if c > price_max: price_max = c
            if first_close is None: first_close = c
            final_close = c
            if min_ts is None: min_ts = ts
            max_ts = ts
            idx = int((int(ts // 30.0) * 30 - start_bucket) // 30)
            grid[idx] = c
            buckets_touched[idx] = 1
            if prev_ts is not None:
                dt = ts - prev_ts
                if dt < 0: nonmono += 1
                elif dt == 0: dup += 1
                if dt > 120:
                    gaps.append((prev_ts, ts, dt, prev_close, c))
                if dt > 0 and prev_close is not None:
                    gap_counts[dt] += 1
                if prev_close is not None and dt <= 120:
                    pct = c / prev_close - 1.0
                    if abs(pct) > abs(max_abs_step[0]):
                        max_abs_step = (pct, (ts, prev_close, c, dt))
            prev_ts = ts
            prev_close = c

    # quick gap categories (all raw consecutive gaps > 120s)
    def cat(dt: float) -> str:
        if dt <= 120: return "<=120s"
        if dt <= 300: return "121-300s"
        if dt <= 1800: return "301-1800s"
        if dt <= 7200: return "0.5-2h"
        if dt <= 86400: return "2-24h"
        return ">24h"

    gap_cats = Counter(cat(g[2]) for g in gaps)
    with (OUT / "gaps_over_120s.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["start_utc", "end_utc", "gap_seconds", "prev_close", "next_close", "next_open_gap_pct"])
        for a, b, dt, pc, nc in sorted(gaps):
            w.writerow([
                datetime.fromtimestamp(a, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                datetime.fromtimestamp(b, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                f"{dt:.3f}", pc, nc, f"{(nc / pc - 1.0) * 100.0:.5f}",
            ])

    # write full 30s grid (timestamp, close or blank)
    with (OUT / "grid30_close.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["bucket_start_utc", "close"])
        for i in range(n_grid):
            ts = start_bucket + i * 30
            iso = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            c = grid[i]
            w.writerow([iso, "" if math.isnan(c) else f"{c:.6f}"])

    meta = {
        "raw_path": str(RAW),
        "columns": header,
        "rows": rows,
        "bad_rows": bad,
        "ohlc_violations": ohlc_bad,
        "nonpositive": nonpos,
        "nonmonotonic": nonmono,
        "duplicate_timestamps": dup,
        "unique_volume_values": {str(k): v for k, v in volume_values.items()},
        "unique_spread_values": {str(k): v for k, v in spread_values.items()},
        "first_utc": datetime.fromtimestamp(first_ts, timezone.utc).isoformat(),
        "last_utc": datetime.fromtimestamp(last_ts, timezone.utc).isoformat(),
        "first_close": first_close,
        "last_close": final_close,
        "price_min": price_min,
        "price_max": price_max,
        "grid_start_epoch": start_bucket,
        "grid_end_epoch": end_bucket,
        "grid_slots": n_grid,
        "filled_slots": int(sum(buckets_touched)),
        "raw_gaps_over_120s": len(gaps),
        "gap_categories": dict(gap_cats),
        "max_abs_step_dt_le_120s": {
            "pct": round(max_abs_step[0] * 100.0, 5),
            "ts_utc": datetime.fromtimestamp(max_abs_step[1][0], timezone.utc).isoformat() if max_abs_step[1] else None,
            "prev_close": max_abs_step[1][1] if max_abs_step[1] else None,
            "next_close": max_abs_step[1][2] if max_abs_step[1] else None,
            "dt": max_abs_step[1][3] if max_abs_step[1] else None,
        },
    }
    (OUT / "dataset_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))
    print(f"elapsed {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
