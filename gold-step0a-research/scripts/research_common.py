"""Shared helpers for the Tick50 Step 0A research (Python standard library only)."""
from __future__ import annotations

import csv
import math
from array import array
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
TABLES = OUT / "tables"
CHARTS = OUT / "charts"
for _p in (OUT, TABLES, CHARTS):
    _p.mkdir(parents=True, exist_ok=True)

UTC = timezone.utc
EPOCH_DATE = date(1970, 1, 1)

SESSION_NAMES = ["closed", "asia", "london", "overlap", "new_york", "off_hours"]
SESSION_LABELS = {
    "asia": "Asia (19:00-03:00 ET)",
    "london": "London (03:00-08:00 ET)",
    "overlap": "London/NY overlap (08:00-12:00 ET)",
    "new_york": "New York (12:00-17:00 ET)",
    "off_hours": "Off-hours (17:00-19:00 ET)",
    "closed": "Closed (weekend/holiday)",
}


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


def et_offset(ts: float) -> int:
    s, e = DST[datetime.fromtimestamp(ts, UTC).year]
    return -4 * 3600 if s <= ts < e else -5 * 3600


def et_epoch(ts: float) -> float:
    return ts + et_offset(ts)


def et_dt(ts: float) -> datetime:
    return datetime(1970, 1, 1) + timedelta(seconds=ts + et_offset(ts))


def et_iso(ts: float, ms: bool = False) -> str:
    dt = et_dt(ts)
    text = dt.strftime("%Y-%m-%d %H:%M:%S")
    if ms:
        text += f".{dt.microsecond:06d}"[:4]
    return text + (" EDT" if et_offset(ts) == -4 * 3600 else " EST")


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def ny_parts(ts: float) -> tuple[float, int, float]:
    le = et_epoch(ts)
    wd = (int(le // 86400) + 3) % 7  # Monday=0
    return le, wd, le % 86400


def session_id(ts: float) -> int:
    """Coarse GSI session bucket copied from gsi-step0a/gsi/timeutil.py."""
    _, wd, sec = ny_parts(ts)
    minutes = sec / 60.0
    if wd == 5:
        return 0
    if wd == 6:
        if minutes < 17 * 60:
            return 0
        if minutes < 19 * 60:
            return 5
        return 1
    if wd == 4:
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


def trading_dayno(ts: float) -> int:
    """Trading-day number under the 17:00 ET gold close (rolls at 17:00 ET)."""
    return int((et_epoch(ts) + 7 * 3600) // 86400)


def day_str(dayno: int) -> str:
    return (EPOCH_DATE + timedelta(days=int(dayno))).isoformat()


def qsorted(vals: list[float], q: float) -> float | None:
    n = len(vals)
    if n == 0:
        return None
    pos = (n - 1) * q
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    return vals[lo] * (1 - (pos - lo)) + vals[hi] * (pos - lo)


def quantile(vals: list[float], q: float) -> float | None:
    return qsorted(sorted(vals), q)


def describe(values: list[float], scale: float = 1.0) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0}
    vals = sorted(v * scale for v in values)
    mean = math.fsum(vals) / n
    var = math.fsum((x - mean) ** 2 for x in vals) / n
    std = math.sqrt(var)
    skew = math.fsum(((x - mean) / std) ** 3 for x in vals) / n if std > 0 and n > 2 else 0.0
    kurt = math.fsum(((x - mean) / std) ** 4 for x in vals) / n - 3.0 if std > 0 and n > 3 else 0.0
    return {
        "n": n,
        "mean": round(mean, 5),
        "std": round(std, 5),
        "skew": round(skew, 4),
        "excess_kurt": round(kurt, 4),
        "min": round(vals[0], 4),
        "p01": round(qsorted(vals, .01), 4),
        "p05": round(qsorted(vals, .05), 4),
        "p25": round(qsorted(vals, .25), 4),
        "p50": round(qsorted(vals, .50), 4),
        "p75": round(qsorted(vals, .75), 4),
        "p95": round(qsorted(vals, .95), 4),
        "p99": round(qsorted(vals, .99), 4),
        "max": round(vals[-1], 4),
    }


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    syy = math.fsum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def _ranks(vals: list[float]) -> list[float]:
    order = sorted(range(len(vals)), key=vals.__getitem__)
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and vals[order[j]] == vals[order[i]]:
            j += 1
        avg = (i + j - 1) / 2.0 + 1.0
        for k in range(i, j):
            ranks[order[k]] = avg
        i = j
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    return pearson(_ranks(xs), _ranks(ys))


def wilson_ci(hits: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = hits / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / den
    return centre - half, centre + half


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_bars5m():
    """Load out/bars5m.csv into arrays and a 5-minute grid.

    Returns dict with:
      ts, o, h, l, c, nraw (arrays over bars), start (grid epoch), n_grid,
      gclose (array d, nan if blank), gfilled (bytearray), gidx (array i per bar),
      seg (array i over grid; segment id split at >30m gaps), prefix (array i).
    """
    path = OUT / "bars5m.csv"
    ts = array("d"); o = array("d"); h = array("d"); l = array("d"); c = array("d"); nraw = array("i")
    with path.open("r", encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        for x in r:
            ts.append(datetime.fromisoformat(x["bucket_start_utc"].replace("Z", "+00:00")).timestamp())
            o.append(float(x["open"])); h.append(float(x["high"])); l.append(float(x["low"]))
            c.append(float(x["close"])); nraw.append(int(x["raw_bar_count"]))
    if not ts:
        raise SystemExit("bars5m.csv is empty")
    start = int(ts[0]); end = int(ts[-1])
    n_grid = int((end - start) // 300) + 1
    gclose = array("d", [math.nan]) * n_grid
    gfilled = bytearray(n_grid)
    gidx = array("i")
    for k, t in enumerate(ts):
        gi = int((t - start) // 300)
        gidx.append(gi)
        gclose[gi] = c[k]
        gfilled[gi] = 1
    prefix = array("i", [0]) * (n_grid + 1)
    run = 0
    for i in range(n_grid):
        run += gfilled[i]
        prefix[i + 1] = run
    # segments split when the gap between consecutive filled bars is > 30 minutes
    seg = array("i", [-1]) * n_grid
    seg_id = -1
    prev_filled = None
    seg_count = 0
    for i in range(n_grid):
        if gfilled[i]:
            if prev_filled is None:
                seg_id += 1
            elif i - prev_filled > 6:  # start-time gap > 30 minutes
                seg_id += 1
            seg[i] = seg_id
            prev_filled = i
    return {
        "ts": ts, "o": o, "h": h, "l": l, "c": c, "nraw": nraw,
        "start": start, "n_grid": n_grid, "gclose": gclose, "gfilled": gfilled,
        "gidx": gidx, "seg": seg, "prefix": prefix, "segments": seg_id + 1,
    }


def contiguous(prefix: array, a: int, b: int) -> bool:
    if a < 0 or b >= len(prefix) - 1 or a > b:
        return False
    return prefix[b + 1] - prefix[a] == b - a + 1
