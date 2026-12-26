"""Shared helpers for the XAUUSD historical analysis (stdlib only)."""
from __future__ import annotations

import csv
import json
import math
from array import array
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
TABLES = OUT / "tables"
TABLES.mkdir(parents=True, exist_ok=True)
META = json.loads((OUT / "dataset_meta.json").read_text(encoding="utf-8"))
GRID_START = int(META["grid_start_epoch"])
N_GRID = int(META["grid_slots"])
UTC = timezone.utc
EPOCH_DATE = date(1970, 1, 1)

# A 30-second grid slot labelled by its bucket start covers [start, start+30s)
# and its close is only complete/usable at the end of the slot. Keep the
# bucket-start label for tracing/reporting and expose the effective
# availability timestamp separately.
SLOT_SECONDS = 30
EFFECTIVE_OBS_OFFSET_SECONDS = 30
FORWARD_RESOLUTION_TOLERANCE_SECONDS = 90.0
DEFAULT_BLOCK_GAP_SECONDS = 15.0 * 60.0
BOOTSTRAP_INTERPRETATION = (
    "Exploratory uncertainty interval under the chosen block-dependence model; "
    "not evidence of predictive skill, statistical significance, or validated coverage."
)


def bucket_start_epoch(index: int, grid_start: float | None = None) -> float:
    """Original grid label (bucket start) for a slot index."""
    base = GRID_START if grid_start is None else grid_start
    return base + index * SLOT_SECONDS


def effective_observation_epoch(index: int, grid_start: float | None = None) -> float:
    """Time at which a slot's close is complete/available (bucket start + 30s)."""
    return bucket_start_epoch(index, grid_start) + EFFECTIVE_OBS_OFFSET_SECONDS


def resolve_forward_slot(
    i0: int,
    horizon_min: float,
    obs_i0: float,
    filled: bytearray,
    n_grid: int,
    grid_start: float | None = None,
    tolerance_seconds: float = FORWARD_RESOLUTION_TOLERANCE_SECONDS,
) -> tuple[int | None, float, float | None]:
    """Find the first filled future slot available at/after the target time.

    Returns (slot_index_or_None, target_effective_time, chosen_slot_effective_time).
    The signal itself is assumed available at ``obs_i0``; the forward target is
    ``obs_i0 + horizon_min * 60``. Only slots whose effective observation time
    is in [target, target + tolerance_seconds] are eligible, so an observation
    is never used before its legitimate availability.
    """
    base = GRID_START if grid_start is None else grid_start
    target = float(obs_i0) + float(horizon_min) * 60.0
    # grid effective obs(j) = base + j*30 + 30 >= target
    first_j = int(math.ceil((target - base - SLOT_SECONDS) / float(SLOT_SECONDS)))
    j = max(int(i0) + 1, first_j)
    while j < n_grid:
        obs_j = base + j * SLOT_SECONDS + SLOT_SECONDS
        if obs_j > target + tolerance_seconds:
            break
        if filled[j]:
            return j, target, float(obs_j)
        j += 1
    return None, target, None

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
    """Wilson binomial interval for ONE independent Bernoulli trial set.

    This is a DESCRIPTIVE interval for a single set of independent trials. It is
    NOT a valid inferential confidence interval for overlapping GSI directional
    observations, because adjacent snapshots share price history and are serially
    dependent. See the MAJOR 8 notes in reports/2026-12-25-ma8-statistics.md.
    """
    if n <= 0:
        return (float("nan"), float("nan"))
    p = hits / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / den
    return (centre - half, centre + half)


def wilson_ci_overlapping_invalid_note() -> str:
    return (
        "Wilson intervals are legacy descriptive bands only, NOT inferential "
        "confidence intervals for overlapping directional hits because adjacent "
        "snapshots are serially dependent. Current evidence generation uses "
        "block_bootstrap_hit_interval with explicit block lengths and reports the "
        "result as exploratory uncertainty under a chosen dependence model."
    )


def _validate_timestamps(
    timestamps: list[float] | tuple[float, ...], n: int
) -> list[float]:
    if not isinstance(timestamps, (list, tuple)):
        raise ValueError("timestamps must be a sequence of epoch seconds")
    if len(timestamps) != n:
        raise ValueError(f"timestamps length mismatch: {len(timestamps)} != {n}")
    ts_v: list[float] = []
    for i, value in enumerate(timestamps):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"timestamps[{i}] must be a finite number, got {value!r}")
        fv = float(value)
        if not math.isfinite(fv):
            raise ValueError(f"timestamps[{i}] must be finite, got {value!r}")
        if i > 0 and fv <= ts_v[-1]:
            raise ValueError("timestamps must be strictly increasing (chronological order)")
        ts_v.append(fv)
    return ts_v


def _timestamp_segment_ranges(ts_v: list[float], max_gap_seconds: float) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    if not ts_v:
        return segments
    seg_start = 0
    for i in range(1, len(ts_v)):
        if ts_v[i] - ts_v[i - 1] > float(max_gap_seconds):
            segments.append((seg_start, i - 1))
            seg_start = i
    segments.append((seg_start, len(ts_v) - 1))
    return segments


def timestamp_segment_lengths(
    timestamps: list[float] | tuple[float, ...],
    max_gap_seconds: float = DEFAULT_BLOCK_GAP_SECONDS,
    *,
    expected_n: int | None = None,
) -> list[int]:
    """Return contiguous segment lengths split at gaps > max_gap_seconds."""
    if not isinstance(max_gap_seconds, (int, float)) or isinstance(max_gap_seconds, bool):
        raise ValueError(f"max_gap_seconds must be a positive finite number, got {max_gap_seconds!r}")
    if not math.isfinite(float(max_gap_seconds)) or float(max_gap_seconds) <= 0:
        raise ValueError(f"max_gap_seconds must be a positive finite number, got {max_gap_seconds!r}")
    if not isinstance(timestamps, (list, tuple)):
        raise ValueError("timestamps must be a sequence of epoch seconds")
    n = len(timestamps) if expected_n is None else expected_n
    ts_v = _validate_timestamps(timestamps, n)
    return [b - a + 1 for a, b in _timestamp_segment_ranges(ts_v, max_gap_seconds)]


def _validate_binary_indicator(name: str, values: list[int] | tuple[int, ...]) -> list[int]:
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{name} must be a list/tuple of 0/1 indicators")
    out: list[int] = []
    for i, value in enumerate(values):
        if isinstance(value, bool):
            out.append(int(value))
            continue
        if not isinstance(value, int) or value not in (0, 1):
            raise ValueError(f"{name}[{i}] must be a 0/1 indicator, got {value!r}")
        out.append(value)
    return out


def block_bootstrap_hit_interval(
    hits: list[int],
    trials: list[int],
    block_length: int,
    reps: int = 2000,
    seed: int = 20261225,
    *,
    timestamps: list[float] | None = None,
    max_gap_seconds: float = DEFAULT_BLOCK_GAP_SECONDS,
) -> dict[str, Any]:
    """Block-bootstrap exploratory interval for a hit RATE under dependence.

    Resampling unit: contiguous chronological blocks of ``block_length``
    observations, sampled with replacement until at least ``n`` observations
    are collected (then truncated to ``n``). When ``timestamps`` are supplied,
    blocks are never allowed to cross a gap longer than ``max_gap_seconds``:
    the sequence is split into contiguous segments first and only starts fully
    inside one segment are eligible.

    ``hits`` and ``trials`` are aligned 0/1 indicators per ordered observation.
    A neutral/unresolved/excluded observation should either be omitted (with
    counts reported by the caller) or represented with trials=0 and hits=0.
    Invalid lengths, non-binary indicators, non-chronological timestamps and
    invalid bootstrap parameters raise ValueError.

    The returned interval is exploratory uncertainty under the chosen block
    dependence model only. It does not establish predictive skill,
    statistical significance, or coverage, and block length is a sensitivity
    parameter that should be reported explicitly.
    """
    import random

    if not isinstance(hits, (list, tuple)) or not isinstance(trials, (list, tuple)):
        raise ValueError("hits and trials must be sequences of 0/1 indicators")
    if len(hits) != len(trials):
        raise ValueError(f"hits and trials length mismatch: {len(hits)} != {len(trials)}")
    hits_v = _validate_binary_indicator("hits", hits)
    trials_v = _validate_binary_indicator("trials", trials)
    n = len(hits_v)
    if n == 0:
        raise ValueError("hits and trials must be non-empty")
    for i, (h, t) in enumerate(zip(hits_v, trials_v)):
        if h > t:
            raise ValueError(f"hits[{i}]={h} exceeds trials[{i}]={t}")
    if not isinstance(block_length, int) or isinstance(block_length, bool) or block_length < 1:
        raise ValueError(f"block_length must be an integer >= 1, got {block_length!r}")
    if block_length > n:
        raise ValueError(f"block_length {block_length} exceeds sample size {n}")
    if not isinstance(reps, int) or isinstance(reps, bool) or reps < 1:
        raise ValueError(f"reps must be an integer >= 1, got {reps!r}")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    if not isinstance(max_gap_seconds, (int, float)) or isinstance(max_gap_seconds, bool):
        raise ValueError(f"max_gap_seconds must be a positive finite number, got {max_gap_seconds!r}")
    if not math.isfinite(float(max_gap_seconds)) or float(max_gap_seconds) <= 0:
        raise ValueError(f"max_gap_seconds must be a positive finite number, got {max_gap_seconds!r}")
    total_trials = sum(trials_v)
    if total_trials == 0:
        raise ValueError("trials must contain at least one included observation (trial=1)")

    if timestamps is not None:
        ts_v = _validate_timestamps(timestamps, n)
        segments = _timestamp_segment_ranges(ts_v, float(max_gap_seconds))
    else:
        segments = [(0, n - 1)]

    valid_starts: list[int] = []
    for seg_a, seg_b in segments:
        last_start = seg_b - block_length + 1
        if last_start >= seg_a:
            valid_starts.extend(range(seg_a, last_start + 1))
    if not valid_starts:
        raise ValueError(
            f"block_length {block_length} exceeds every contiguous observation segment "
            f"(segments={[(b - a + 1) for a, b in segments]})"
        )

    prefix_hits = [0] * (n + 1)
    prefix_trials = [0] * (n + 1)
    for i in range(n):
        prefix_hits[i + 1] = prefix_hits[i] + hits_v[i]
        prefix_trials[i + 1] = prefix_trials[i] + trials_v[i]
    start_hits = [prefix_hits[s + block_length] - prefix_hits[s] for s in valid_starts]
    start_trials = [prefix_trials[s + block_length] - prefix_trials[s] for s in valid_starts]
    n_starts = len(valid_starts)

    rng = random.Random(seed)
    observed_rate = sum(hits_v) / total_trials
    reps_rates: list[float] = []
    resampled_total_trials = 0
    for _ in range(reps):
        resampled_hits = 0
        resampled_trials = 0
        remaining = n
        while remaining > 0:
            k = rng.randrange(n_starts)
            start = valid_starts[k]
            take = block_length if block_length <= remaining else remaining
            if take == block_length:
                resampled_hits += start_hits[k]
                resampled_trials += start_trials[k]
            else:
                resampled_hits += prefix_hits[start + take] - prefix_hits[start]
                resampled_trials += prefix_trials[start + take] - prefix_trials[start]
            remaining -= take
        if resampled_trials > 0:
            rate = resampled_hits / resampled_trials
            if math.isfinite(rate):
                reps_rates.append(rate)
                resampled_total_trials += resampled_trials

    reps_rates.sort()
    valid_resamples = len(reps_rates)
    if valid_resamples == 0:
        mean_rate = lo = hi = float("nan")
    else:
        mean_rate = sum(reps_rates) / valid_resamples
        lo = reps_rates[int(0.025 * (valid_resamples - 1))]
        hi = reps_rates[int(0.975 * (valid_resamples - 1))]
    return {
        "block_length": block_length,
        "reps": reps,
        "seed": seed,
        "resampling_unit": (
            f"contiguous chronological blocks of {block_length} observations sampled "
            "with replacement within contiguous segments, truncated to n observations"
        ),
        "segment_count": len(segments),
        "max_segment_observations": max(b - a + 1 for a, b in segments),
        "max_gap_seconds": float(max_gap_seconds),
        "mean_rate": round(mean_rate, 6) if math.isfinite(mean_rate) else float("nan"),
        "exploratory_interval_low": round(lo, 6) if math.isfinite(lo) else float("nan"),
        "exploratory_interval_high": round(hi, 6) if math.isfinite(hi) else float("nan"),
        "observed_rate": round(observed_rate, 6),
        "n": n,
        "total_trials": total_trials,
        "valid_resamples": valid_resamples,
        "resampled_total_trials": resampled_total_trials,
        "interpretation": BOOTSTRAP_INTERPRETATION,
    }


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
