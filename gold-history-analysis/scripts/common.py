"""Shared helpers for the XAUUSD historical analysis (stdlib only)."""
from __future__ import annotations

import csv
import json
import math
from array import array
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
TABLES = OUT / "tables"
TABLES.mkdir(parents=True, exist_ok=True)
META = json.loads((OUT / "dataset_meta.json").read_text(encoding="utf-8"))
GRID_START = int(META["grid_start_epoch"])
N_GRID = int(META["grid_slots"])
UTC = timezone.utc
EPOCH_DATE = date(1970, 1, 1)

SESSION_NAMES = ["closed", "asia", "london", "overlap", "new_york", "off_hours"]
SESSION_LABELS = {
    "asia": "Asia (19:00-03:00 ET)",
    "london": "London (03:00-08:00 ET)",
    "overlap": "London/NY overlap (08:00-12:00 ET)",
    "new_york": "New York (12:00-17:00 ET)",
    "off_hours": "Off-hours (17:00-19:00 ET)",
    "closed": "Closed (weekend)",
}
SESSION_KEYS = ["asia", "london", "overlap", "new_york", "off_hours", "closed"]
REASON = {
    0: "evaluated",
    1: "anchor_unavailable",
    2: "anchor_too_old",
    3: "gap_exceeded",
    4: "sanity_threshold_exceeded",
    5: "insufficient_baseline",
}
FEATURES = [
    # newest_lag_slots, oldest_lag_slots, sanity max abs return, weight, scale floor
    (0, 10, 0.03, 0.40, 0.0002),
    (10, 30, 0.04, 0.35, 0.0003),
    (30, 120, 0.06, 0.25, 0.0005),
]


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def dst_bounds_epoch(year: int) -> tuple[float, float]:
    start = datetime(year, 3, nth_weekday(year, 3, 6, 2).day, 7, 0, tzinfo=UTC)
    end = datetime(year, 11, nth_weekday(year, 11, 6, 1).day, 6, 0, tzinfo=UTC)
    return start.timestamp(), end.timestamp()


DST_BOUNDS = {y: dst_bounds_epoch(y) for y in (2025, 2026)}
YEAR_2026 = datetime(2026, 1, 1, tzinfo=UTC).timestamp()


def is_dst_epoch(ts: float) -> bool:
    bounds = DST_BOUNDS[2025] if ts < YEAR_2026 else DST_BOUNDS[2026]
    return bounds[0] <= ts < bounds[1]


def local_epoch(ts: float) -> float:
    """U.S. Eastern local clock time expressed as an epoch-like seconds value."""
    return ts + (-4 * 3600 if is_dst_epoch(ts) else -5 * 3600)


def ny_parts(ts: float) -> tuple[float, int, float]:
    """Return (local_epoch, weekday Mon=0..Sun=6, seconds since local midnight)."""
    le = local_epoch(ts)
    wd = (int(le // 86400) + 3) % 7
    return le, wd, le % 86400


def session_id(ts: float) -> int:
    """Coarse GSI session bucket id, copied from gsi-step0a/gsi/timeutil.py."""
    _, wd, sec = ny_parts(ts)
    minutes = sec / 60.0
    if wd == 5:
        return 0
    if wd == 6:  # Sunday
        if minutes < 17 * 60:
            return 0
        if minutes < 19 * 60:
            return 5
        return 1
    if wd == 4:  # Friday
        if minutes < 3 * 60:
            return 1
        if minutes < 8 * 60:
            return 2
        if minutes < 12 * 60:
            return 3
        if minutes < 17 * 60:
            return 4
        return 0
    if minutes < 3 * 60:
        return 1
    if minutes < 8 * 60:
        return 2
    if minutes < 12 * 60:
        return 3
    if minutes < 17 * 60:
        return 4
    if minutes < 19 * 60:
        return 5
    return 1


def session_name(ts: float) -> str:
    return SESSION_NAMES[session_id(ts)]


def day_number(ts: float) -> int:
    """Trading-day number under a 17:00 ET gold close (rolls at 17:00 ET)."""
    return int((local_epoch(ts) + 7 * 3600) // 86400)


def day_str(dayno: int) -> str:
    return (EPOCH_DATE + timedelta(days=int(dayno))).isoformat()


def ny_clock(ts: float) -> str:
    le, _, sec = ny_parts(ts)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def ny_iso(ts: float, ms: bool = False) -> str:
    le, _, _ = ny_parts(ts)
    dt = datetime(1970, 1, 1) + timedelta(seconds=le)
    suffix = "EDT" if is_dst_epoch(ts) else "EST"
    text = dt.strftime("%Y-%m-%d %H:%M:%S")
    if ms:
        text += f".{int((le % 1) * 1000):03d}"
    return f"{text} {suffix}"


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")


def load_grid() -> tuple[array, bytearray, array, array, list[int], list[tuple[int, int]]]:
    """Load the 30-second close grid; return close, filled, seg, prefix, filled indices, segments."""
    close = array("d", [float("nan")]) * N_GRID
    with (OUT / "grid30_close.csv").open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        next(reader)
        i = 0
        for _, c in reader:
            if c:
                close[i] = float(c)
            i += 1
    if i != N_GRID:
        raise SystemExit(f"grid row mismatch: {i} != {N_GRID}")
    filled = bytearray(N_GRID)
    seg = array("i", [-1]) * N_GRID
    filled_idx: list[int] = []
    seg_ranges: list[tuple[int, int]] = []
    seg_id = -1
    prev_filled = -999
    seg_start = 0
    for i in range(N_GRID):
        if close[i] == close[i]:  # not NaN
            filled[i] = 1
            filled_idx.append(i)
            if i - prev_filled > 4:  # gap > 120 s
                if seg_id >= 0:
                    seg_ranges.append((seg_start, prev_filled))
                seg_id += 1
                seg_start = i
            seg[i] = seg_id
            prev_filled = i
    if seg_id >= 0:
        seg_ranges.append((seg_start, prev_filled))
    prefix = array("i", [0]) * (N_GRID + 1)
    running = 0
    for i in range(N_GRID):
        running += filled[i]
        prefix[i + 1] = running
    return close, filled, seg, prefix, filled_idx, seg_ranges


def contiguous(prefix: array, i: int, j: int) -> bool:
    """True when every 30-second slot from i through j is filled."""
    if i < 0 or j >= N_GRID or i > j:
        return False
    return prefix[j + 1] - prefix[i] == j - i + 1


def quantile(sorted_vals: list[float], q: float) -> float | None:
    n = len(sorted_vals)
    if n == 0:
        return None
    pos = (n - 1) * q
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def describe(values: list[float], bps: bool = True) -> dict:
    """Distribution summary; values are converted to basis points when bps=True."""
    n = len(values)
    if n == 0:
        return {"n": 0}
    scale = 10000.0 if bps else 1.0
    vals = sorted(v * scale for v in values)
    mean = math.fsum(vals) / n
    var = math.fsum((x - mean) ** 2 for x in vals) / n
    std = math.sqrt(var)
    if std > 0 and n > 2:
        skew = (math.fsum(((x - mean) / std) ** 3 for x in vals)) / n
    else:
        skew = 0.0
    return {
        "n": n,
        "mean": round(mean, 4),
        "std": round(std, 4),
        "skew": round(skew, 4),
        "min": round(vals[0], 4),
        "p01": round(quantile(vals, 0.01), 4),
        "p05": round(quantile(vals, 0.05), 4),
        "p25": round(quantile(vals, 0.25), 4),
        "p50": round(quantile(vals, 0.50), 4),
        "p75": round(quantile(vals, 0.75), 4),
        "p95": round(quantile(vals, 0.95), 4),
        "p99": round(quantile(vals, 0.99), 4),
        "max": round(vals[-1], 4),
    }


def wilson_ci(hits: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = hits / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / den
    return (centre - half, centre + half)


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    syy = math.fsum((y - my) ** 2 for y in ys)
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def write_csv(path: Path, rows: list[dict], fieldnames: list[str] | None = None) -> None:
    if not rows:
        return
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
