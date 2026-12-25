"""UTC and coarse session-clock helpers.

The embedded Python runtime used for the portable build has no IANA timezone
database, so U.S. Eastern DST is implemented explicitly (2007+ rules). These
session buckets are deliberately coarse research labels, not exchange
calendars and not holiday-aware.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# Explicit allowance for small clock skew between independent public sources
# and this host. Anything later than this tolerance is treated as future-dated
# data and rejected rather than admitted with a negative age.
FUTURE_SKEW_TOLERANCE_SECONDS = 5.0


def now_utc() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_utc(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return ensure_utc(value)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid UTC timestamp: {value!r}")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return ensure_utc(dt)


def format_utc(dt: datetime) -> str:
    dt = ensure_utc(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def to_millis(dt: datetime) -> int:
    return int(round((ensure_utc(dt) - _EPOCH).total_seconds() * 1000))


def seconds_between(a: datetime, b: datetime) -> float:
    """Return a - b in seconds."""
    return (ensure_utc(a) - ensure_utc(b)).total_seconds()


def is_future_beyond_tolerance(
    ts: datetime | str,
    reference: datetime | str,
    tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
) -> bool:
    """True when ``ts`` is later than ``reference`` beyond the skew tolerance."""
    return (ensure_utc(parse_utc(ts)) - ensure_utc(parse_utc(reference))).total_seconds() > float(tolerance_seconds)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> datetime:
    """Day-of-month for the nth weekday (Monday=0) in a month."""
    first = datetime(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def us_eastern_dst_bounds_utc(year: int) -> tuple[datetime, datetime]:
    """Return (DST start, DST end) in UTC for years >= 2007.

    DST starts second Sunday in March at 02:00 EST (07:00 UTC) and ends first
    Sunday in November at 02:00 EDT (06:00 UTC).
    """
    if year < 2007:
        # The prototype never needs pre-2007 dates; use the modern rule as a
        # conservative fallback rather than silently using the wrong offset.
        year = 2007
    start_day = _nth_weekday(year, 3, 6, 2)  # Sunday
    end_day = _nth_weekday(year, 11, 6, 1)   # Sunday
    start_utc = datetime(year, 3, start_day.day, 7, 0, tzinfo=UTC)
    end_utc = datetime(year, 11, end_day.day, 6, 0, tzinfo=UTC)
    return start_utc, end_utc


def is_us_eastern_dst(dt: datetime) -> bool:
    dt = ensure_utc(dt)
    start, end = us_eastern_dst_bounds_utc(dt.year)
    return start <= dt < end


def to_new_york(dt: datetime) -> datetime:
    """Convert a UTC datetime to naive U.S. Eastern local time (EST/EDT)."""
    dt = ensure_utc(dt)
    offset = -4 if is_us_eastern_dst(dt) else -5
    return (dt + timedelta(hours=offset)).replace(tzinfo=None)


# Coarse session buckets. Labels are time-of-day research buckets, not exchange
# calendars. Weekend/holiday exceptions and CME maintenance breaks are not
# modeled beyond the Friday-close / Sunday-reopen convention below.
SESSION_LABELS = {
    "overlap": "London/NY overlap",
    "london": "London",
    "new_york": "New York",
    "asia": "Asia",
    "off_hours": "Off-hours",
    "closed": "Closed (weekend)",
}
LOW_LIQUIDITY_SESSIONS = {"asia", "off_hours", "closed"}
SESSION_ORDER = ["overlap", "london", "new_york", "asia", "off_hours", "closed"]


def ny_session_name(dt: datetime) -> str:
    """Return the coarse U.S.-Eastern-clock session bucket for a UTC instant."""
    local = to_new_york(dt)
    wd = local.weekday()  # Monday=0 .. Sunday=6
    minutes = local.hour * 60 + local.minute + local.second / 60.0

    def between(start_h: float, end_h: float) -> bool:
        return start_h * 60 <= minutes < end_h * 60

    if wd == 5:  # Saturday
        return "closed"
    if wd == 6:  # Sunday
        if minutes < 17 * 60:
            return "closed"
        if minutes < 19 * 60:
            return "off_hours"
        return "asia"
    if wd == 4:  # Friday
        if minutes < 3 * 60:
            return "asia"
        if minutes < 8 * 60:
            return "london"
        if minutes < 12 * 60:
            return "overlap"
        if minutes < 17 * 60:
            return "new_york"
        return "closed"
    # Monday-Thursday
    if minutes < 3 * 60:
        return "asia"
    if minutes < 8 * 60:
        return "london"
    if minutes < 12 * 60:
        return "overlap"
    if minutes < 17 * 60:
        return "new_york"
    if minutes < 19 * 60:
        return "off_hours"
    return "asia"


def session_info(dt: datetime) -> dict[str, object]:
    name = ny_session_name(dt)
    local = to_new_york(dt)
    return {
        "name": name,
        "label": SESSION_LABELS[name],
        "low_liquidity": name in LOW_LIQUIDITY_SESSIONS,
        "new_york_local": local.strftime("%Y-%m-%d %H:%M:%S"),
        "utc_offset_label": "UTC-4 (EDT)" if is_us_eastern_dst(dt) else "UTC-5 (EST)",
        "dst": is_us_eastern_dst(dt),
        "note": "Coarse time-of-day bucket; not an exchange calendar and not holiday-aware.",
    }


def next_poll_slot(now: datetime, lead_seconds: float = 4.0) -> datetime:
    """Next UTC clock slot at :15 or :45 seconds, at least lead_seconds ahead.

    Polling at these offsets leaves room for the provider's documented 30-second
    cache to refresh while keeping a two-observation-per-minute cadence.
    """
    now = ensure_utc(now)
    base = now.replace(second=0, microsecond=0)
    candidates = []
    for minute_add in (0, 1):
        m = base + timedelta(minutes=minute_add)
        for sec in (15, 45):
            cand = m.replace(second=sec)
            if (cand - now).total_seconds() >= lead_seconds:
                candidates.append(cand)
    return min(candidates)
