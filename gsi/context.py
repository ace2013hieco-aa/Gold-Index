"""Context-only official/free sources.

None of these daily or scheduled sources is allowed into the live GSI score.
They are fetched with plain HTTP, parsed, cached in SQLite with a TTL and shown
with explicit provenance labels. Failures are reported as UNAVAILABLE/STALE,
never replaced with invented values.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from . import db, providers
from .providers import SYNTHETIC_USD_DISCLOSURE, synthetic_usd_index
from .timeutil import format_utc, is_future_beyond_tolerance, now_utc, parse_utc, to_new_york

TREASURY_CSV_TEMPLATE = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)
FRANKFURTER_URL = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=EUR,GBP,JPY,CAD,CHF,SEK"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
BEA_JSON_URL = "https://apps.bea.gov/API/signup/release_dates.json"
BEA_SCHEDULE_PAGE = "https://www.bea.gov/news/schedule"
ICE_FAQ_URL = providers.ICE_FAQ_URL

TTL_SECONDS = {
    "treasury": 6 * 3600,
    "frankfurter": 6 * 3600,
    "fomc": 12 * 3600,
    "bea": 12 * 3600,
}

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _float_or_none(value: Any) -> float | None:
    try:
        x = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def parse_treasury_csv(text: str) -> dict[str, Any]:
    """Parse the official Treasury daily par yield curve CSV."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValueError("Treasury CSV has no header")
    reader.fieldnames = [name.strip() for name in reader.fieldnames]
    if "Date" not in reader.fieldnames or "2 Yr" not in reader.fieldnames or "10 Yr" not in reader.fieldnames:
        raise ValueError("Treasury CSV missing expected columns (Date, 2 Yr, 10 Yr)")
    rows: list[dict[str, Any]] = []
    for raw in reader:
        date_text = (raw.get("Date") or "").strip()
        if not date_text:
            continue
        try:
            dt = datetime.strptime(date_text, "%m/%d/%Y").date()
        except ValueError:
            continue
        two = _float_or_none(raw.get("2 Yr"))
        ten = _float_or_none(raw.get("10 Yr"))
        if two is None or ten is None:
            continue
        rows.append(
            {
                "date": dt.isoformat(),
                "two_year_pct": two,
                "ten_year_pct": ten,
                "spread_10y_2y_bp": round((ten - two) * 100.0, 2),
            }
        )
    if not rows:
        raise ValueError("Treasury CSV had no usable 2Y/10Y rows")
    rows.sort(key=lambda r: r["date"], reverse=True)
    latest = rows[0]
    previous = rows[1] if len(rows) > 1 else None
    return {
        "latest": latest,
        "previous": previous,
        "spread_change_bp": (
            round(latest["spread_10y_2y_bp"] - previous["spread_10y_2y_bp"], 2) if previous else None
        ),
        "recent": list(reversed(rows[:5])),
    }


def fetch_treasury(now: datetime | None = None) -> dict[str, Any]:
    now_dt = parse_utc(now) if now is not None else now_utc()
    years = [now_dt.year, now_dt.year - 1]
    errors: list[str] = []
    for year in years:
        url = TREASURY_CSV_TEMPLATE.format(year=year)
        text = providers.fetch_text(url, timeout=20.0, accept="text/csv,*/*")
        try:
            data = parse_treasury_csv(text)
        except ValueError as exc:
            errors.append(f"{year}: {exc}")
            continue
        data["year_requested"] = year
        data["source_url"] = url
        data["note"] = "Official U.S. Treasury daily par yield curve. Daily/prior-business-day context only; excluded from the live GSI score."
        return data
    raise ValueError("Treasury CSV unavailable: " + "; ".join(errors))


def parse_frankfurter(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        payload = json.loads(payload.lstrip("\ufeff"))
    if not isinstance(payload, dict):
        raise ValueError("Frankfurter payload is not an object")
    if str(payload.get("base", "")).upper() != "USD":
        raise ValueError("Frankfurter payload base is not USD")
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        raise ValueError("Frankfurter payload has no rates object")
    needed = {"EUR": "eur_per_usd", "GBP": "gbp_per_usd", "JPY": "jpy_per_usd",
              "CAD": "cad_per_usd", "CHF": "chf_per_usd", "SEK": "sek_per_usd"}
    per_usd: dict[str, float] = {}
    for src, dst in needed.items():
        val = _float_or_none(rates.get(src))
        if val is None or val <= 0:
            raise ValueError(f"Frankfurter rate for {src} missing or invalid")
        per_usd[dst] = val
    synthetic = synthetic_usd_index(per_usd)
    date_text = str(payload.get("date") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_text):
        raise ValueError("Frankfurter payload has no valid date")
    return {
        "date": date_text,
        "base": "USD",
        "rates_per_usd": per_usd,
        "fx_pairs": {
            "EURUSD": 1.0 / per_usd["eur_per_usd"],
            "GBPUSD": 1.0 / per_usd["gbp_per_usd"],
            "USDJPY": per_usd["jpy_per_usd"],
            "USDCAD": per_usd["cad_per_usd"],
            "USDCHF": per_usd["chf_per_usd"],
            "USDSEK": per_usd["sek_per_usd"],
        },
        "synthetic_usd_basket_reference": round(synthetic, 6),
        "synthetic_disclosure": SYNTHETIC_USD_DISCLOSURE,
        "note": "Daily ECB euro foreign exchange reference rates via the free Frankfurter API. Not an intraday quote; DELAYED daily context only, excluded from the live GSI score.",
    }


def fetch_frankfurter(now: datetime | None = None) -> dict[str, Any]:
    text = providers.fetch_text(FRANKFURTER_URL, timeout=20.0, accept="application/json")
    data = parse_frankfurter(text)
    data["source_url"] = FRANKFURTER_URL
    return data


def _fomc_year_section(html: str, year: int) -> str | None:
    pattern = re.compile(rf"<a[^>]*>\s*{year}\s+FOMC Meetings\s*</a>", re.IGNORECASE)
    m = pattern.search(html)
    if not m:
        # Some versions have the year as plain text inside a heading.
        pattern = re.compile(rf"{year}\s+FOMC Meetings", re.IGNORECASE)
        m = pattern.search(html)
        if not m:
            return None
    start = m.end()
    nxt = re.search(r"<a[^>]*>\s*\d{4}\s+FOMC Meetings\s*</a>", html[start:], re.IGNORECASE)
    end = start + nxt.start() if nxt else len(html)
    return html[start:end]


def _parse_fomc_row_month(raw: str) -> list[int]:
    parts = [p.strip().lower().strip(".") for p in raw.split("/") if p.strip()]
    out = []
    for p in parts:
        if p not in MONTHS:
            raise ValueError(f"unknown FOMC month: {raw!r}")
        out.append(MONTHS[p])
    if not out:
        raise ValueError("empty FOMC month")
    if len(out) == 1:
        out.append(out[0])
    return out[:2]


def parse_fomc_html(html: str, years: list[int] | None = None) -> list[dict[str, Any]]:
    """Parse Federal Reserve FOMC meeting rows into date-level events."""
    events: list[dict[str, Any]] = []
    row_split = re.compile(r'<div class="[^"]*\brow fomc-meeting\b[^"]*"[^>]*>', re.IGNORECASE)
    if years is None:
        years = sorted({int(y) for y in re.findall(r"(\d{4})\s+FOMC Meetings", html)})
    for year in years:
        section = _fomc_year_section(html, year)
        if not section:
            continue
        chunks = row_split.split(section)[1:]
        for chunk in chunks:
            # Each meeting chunk ends before the next row split; the split
            # above may include trailing page markup in the final chunk.
            month_m = re.search(
                r'<div class="[^"]*fomc-meeting__month[^"]*"[^>]*>\s*<strong>\s*([^<]+?)\s*</strong>',
                chunk,
                re.IGNORECASE | re.DOTALL,
            )
            date_m = re.search(
                r'<div class="[^"]*fomc-meeting__date[^"]*"[^>]*>\s*([^<]+?)\s*</div>',
                chunk,
                re.IGNORECASE | re.DOTALL,
            )
            if not month_m or not date_m:
                continue
            month_raw = re.sub(r"\s+", " ", month_m.group(1)).strip()
            date_raw = re.sub(r"\s+", " ", date_m.group(1)).strip()
            seps = "*" in date_raw
            dates_clean = date_raw.replace("*", "").strip()
            # Remove an optional embedded month prefix such as "Apr/May 30-1".
            prefix_month = None
            mm = re.match(r"([A-Za-z]+(?:/[A-Za-z]+)?)\s+(.+)$", dates_clean)
            if mm:
                prefix_month = mm.group(1)
                dates_clean = mm.group(2).strip()
            try:
                months = _parse_fomc_row_month(prefix_month or month_raw)
                day_match = re.match(r"(\d{1,2})\s*[-–]\s*(\d{1,2})$", dates_clean)
                if day_match:
                    d1, d2 = int(day_match.group(1)), int(day_match.group(2))
                else:
                    single = re.match(r"(\d{1,2})$", dates_clean)
                    if not single:
                        raise ValueError(f"unrecognized FOMC date: {date_raw!r}")
                    d1 = d2 = int(single.group(1))
                m1, m2 = months
                y1 = year
                y2 = year
                start_dt = date(y1, m1, d1)
                # Handle a December->January or month rollover if it ever occurs.
                end_dt = date(y2, m2, d2)
                if end_dt < start_dt:
                    end_dt = date(y2 + 1, m2, d2)
            except ValueError:
                continue
            month_name = start_dt.strftime("%B")
            if start_dt == end_dt:
                title = f"FOMC meeting — {month_name} {start_dt.day}, {start_dt.year}"
            elif start_dt.month == end_dt.month:
                title = f"FOMC meeting — {month_name} {start_dt.day}–{end_dt.day}, {start_dt.year}"
            else:
                title = (
                    f"FOMC meeting — {start_dt.strftime('%b')} {start_dt.day}–"
                    f"{end_dt.strftime('%b')} {end_dt.day}, {end_dt.year}"
                )
            events.append(
                {
                    "id": f"fomc-{end_dt.isoformat()}",
                    "type": "FOMC",
                    "title": title,
                    "start_date": start_dt.isoformat(),
                    "end_date": end_dt.isoformat(),
                    "date": end_dt.isoformat(),
                    "decision_time_note": "Policy statement typically released at 14:00 U.S. Eastern on the final day.",
                    "seps": seps,
                    "source": "Board of Governors of the Federal Reserve System — FOMC meeting calendar",
                    "source_url": FOMC_URL,
                }
            )
    # De-duplicate by id, keeping first.
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for ev in sorted(events, key=lambda e: (e["start_date"], e["id"])):
        if ev["id"] in seen:
            continue
        seen.add(ev["id"])
        unique.append(ev)
    return unique


def fetch_fomc(now: datetime | None = None) -> dict[str, Any]:
    now_dt = parse_utc(now) if now is not None else now_utc()
    html = providers.fetch_text(FOMC_URL, timeout=20.0, accept="text/html,*/*")
    years = [now_dt.year, now_dt.year + 1]
    events = parse_fomc_html(html, years=years)
    if not events:
        # The page may be inaccessible or its layout changed: fail visibly.
        raise ValueError(f"FOMC calendar parsed zero meetings for years {years}")
    return {"events": events, "years_requested": years, "source_url": FOMC_URL}


def parse_bea_json(payload: Any, now: datetime | None = None, lookback_days: int = 35, lookahead_days: int = 70) -> dict[str, Any]:
    """Parse BEA's machine-readable release_dates.json, filtered around `now`."""
    if isinstance(payload, str):
        payload = json.loads(payload.lstrip("\ufeff"))
    if not isinstance(payload, dict):
        raise ValueError("BEA release dates JSON is not an object")
    now_dt = parse_utc(now) if now is not None else now_utc()
    start = now_dt - timedelta(days=lookback_days)
    end = now_dt + timedelta(days=lookahead_days)
    events: list[dict[str, Any]] = []
    for name, entry in payload.items():
        if not isinstance(entry, dict):
            continue
        dates = entry.get("release_dates")
        if not isinstance(dates, list):
            continue
        for raw in dates:
            if not isinstance(raw, str):
                continue
            try:
                ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                ts = ts.astimezone(timezone.utc)
            except ValueError:
                continue
            if not (start <= ts <= end):
                continue
            events.append(
                {
                    "id": f"bea-{ts.strftime('%Y%m%dT%H%M')}-{len(events)}",
                    "type": "BEA",
                    "title": str(name).strip(),
                    "date": ts.date().isoformat(),
                    "datetime_utc": format_utc(ts),
                    "source": "U.S. Bureau of Economic Analysis — Release Schedule (machine-readable JSON)",
                    "source_url": BEA_SCHEDULE_PAGE,
                }
            )
    events.sort(key=lambda e: e["datetime_utc"])
    return {"events": events, "window": {"start_utc": format_utc(start), "end_utc": format_utc(end)}}


def fetch_bea(now: datetime | None = None) -> dict[str, Any]:
    now_dt = parse_utc(now) if now is not None else now_utc()
    text = providers.fetch_text(BEA_JSON_URL, timeout=20.0, accept="application/json")
    data = parse_bea_json(text, now_dt)
    data["source_url"] = BEA_JSON_URL
    data["machine_readable_url"] = BEA_JSON_URL
    data["note"] = "BEA releases only. CPI/NFP are not BEA releases and are not inferred here."
    return data


# ---------------------------------------------------------------------------
# Cached context assembly
# ---------------------------------------------------------------------------

DEFAULT_FETCHERS: dict[str, Callable[..., dict[str, Any]]] = {
    "treasury": fetch_treasury,
    "frankfurter": fetch_frankfurter,
    "fomc": fetch_fomc,
    "bea": fetch_bea,
}

PROVENANCE_LABELS = {
    "treasury": "HISTORICAL",
    "frankfurter": "DELAYED",
    "fomc": "SCHEDULED",
    "bea": "SCHEDULED",
}


def _cached_source(
    conn,
    key: str,
    now_dt: datetime,
    fetcher: Callable[..., dict[str, Any]],
    ttl_seconds: float,
    refresh: bool,
    allow_fetch: bool = True,
) -> dict[str, Any]:
    cached = db.cache_get(conn, key)
    entry: dict[str, Any] = {
        "key": key,
        "provenance_label": PROVENANCE_LABELS.get(key, "HISTORICAL"),
        "status": "UNAVAILABLE",
        "fetched_at": None,
        "cache_age_seconds": None,
        "stale": False,
        "error": None,
        "data": None,
    }
    fresh = False
    if cached:
        try:
            fetched_dt = parse_utc(cached["fetched_at"])
            age = (now_dt - fetched_dt).total_seconds()
            entry["fetched_at"] = format_utc(fetched_dt)
            entry["cache_age_seconds"] = age
            if not is_future_beyond_tolerance(fetched_dt, now_dt) and age <= ttl_seconds:
                fresh = True
        except Exception:  # noqa: BLE001
            fresh = False

    if not allow_fetch:
        # Cache-only read path for GET/read-only callers. It must never call
        # the network fetcher, write context_cache, or commit.
        if cached:
            usable = fresh and not refresh
            if usable:
                entry.update({"status": "OK", "data": cached["value"]})
            else:
                reason = (
                    "read-only request cannot refresh cached context; cached value shown as STALE"
                    if refresh
                    else "cached context is older than its TTL; read-only request does not fetch"
                )
                entry.update(
                    {
                        "status": "STALE",
                        "data": cached["value"],
                        "stale": True,
                        "error": reason,
                    }
                )
        else:
            entry.update(
                {
                    "status": "UNAVAILABLE",
                    "data": None,
                    "stale": False,
                    "error": "no cached context available; read-only request never fetches or writes context",
                }
            )
        return entry

    if cached and fresh and not refresh:
        entry.update({"status": "OK", "data": cached["value"]})
        return entry

    try:
        data = fetcher(now_dt)
        fetched_at = format_utc(now_dt)
        db.cache_set(conn, key, data, fetched_at)
        entry.update(
            {
                "status": "OK",
                "data": data,
                "fetched_at": fetched_at,
                "cache_age_seconds": 0.0,
                "stale": False,
                "error": None,
            }
        )
    except Exception as exc:  # noqa: BLE001
        if cached:
            entry.update(
                {
                    "status": "STALE",
                    "data": cached["value"],
                    "stale": True,
                    "error": f"refresh failed: {type(exc).__name__}: {exc}"[:300],
                }
            )
        else:
            entry.update(
                {
                    "status": "UNAVAILABLE",
                    "data": None,
                    "stale": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                }
            )
    return entry


def _event_relation(event: dict[str, Any], now_dt: datetime) -> str:
    today_ny = to_new_york(now_dt).date()
    if event.get("datetime_utc"):
        ev_dt = parse_utc(event["datetime_utc"])
        return "UPCOMING" if ev_dt >= now_dt else "RECENT"
    start_s = event.get("start_date") or event.get("date")
    end_s = event.get("end_date") or event.get("date")
    try:
        start_d = date.fromisoformat(start_s)
        end_d = date.fromisoformat(end_s)
    except Exception:  # noqa: BLE001
        return "UNKNOWN"
    if start_d <= today_ny <= end_d:
        return "ONGOING"
    if start_d > today_ny:
        return "UPCOMING"
    return "RECENT"


def get_context(
    conn,
    now: datetime | None = None,
    refresh: bool = False,
    fetchers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    ttl_overrides: dict[str, float] | None = None,
    allow_fetch: bool = True,
) -> dict[str, Any]:
    """Return cached daily/calendar context, labelled and excluded from scores.

    With ``allow_fetch=False`` this is a cache-only read: it never calls a
    network fetcher, never writes ``context_cache`` and never commits. Expired
    or missing entries are disclosed as STALE/UNAVAILABLE. Write paths (CLI,
    rebuild/export) keep the default fetch-and-cache behavior.
    """
    now_dt = parse_utc(now) if now is not None else now_utc()
    fetchers_all = dict(DEFAULT_FETCHERS)
    if fetchers:
        fetchers_all.update(fetchers)
    ttls = dict(TTL_SECONDS)
    if ttl_overrides:
        ttls.update(ttl_overrides)

    changed = False
    entries: dict[str, dict[str, Any]] = {}
    for key in ("treasury", "frankfurter", "fomc", "bea"):
        before = db.cache_get(conn, key)
        entries[key] = _cached_source(
            conn, key, now_dt, fetchers_all[key], ttls[key], refresh, allow_fetch=allow_fetch
        )
        after = db.cache_get(conn, key)
        if before != after:
            changed = True
    if changed and allow_fetch:
        conn.commit()

    # Decorate context entries with human-readable context metadata.
    treasury = entries["treasury"]
    if treasury.get("data"):
        treasury["exclusion_note"] = "Daily/prior-business-day context only; excluded from live GSI."
        treasury["significance_note"] = "Yield levels are percentages; spread is 10Y minus 2Y in basis points."
    frankfurter = entries["frankfurter"]
    if frankfurter.get("data"):
        frankfurter["exclusion_note"] = "Daily ECB reference rates; DELAYED context only, excluded from live GSI."
        frankfurter["synthetic_disclosure"] = SYNTHETIC_USD_DISCLOSURE

    # Event feeds are merged into one calendar object with source-level status.
    fomc_entry = entries["fomc"]
    bea_entry = entries["bea"]
    fomc_events = list((fomc_entry.get("data") or {}).get("events") or [])
    bea_events = list((bea_entry.get("data") or {}).get("events") or [])
    fomc_window_start = (now_dt - timedelta(days=45)).date()
    fomc_window_end = (now_dt + timedelta(days=75)).date()
    fomc_filtered: list[dict[str, Any]] = []
    for ev in fomc_events:
        try:
            start_d = date.fromisoformat(ev["start_date"])
            end_d = date.fromisoformat(ev["end_date"])
        except Exception:  # noqa: BLE001
            continue
        if end_d < fomc_window_start or start_d > fomc_window_end:
            continue
        ev2 = dict(ev)
        ev2["relation"] = _event_relation(ev2, now_dt)
        fomc_filtered.append(ev2)
    bea_filtered: list[dict[str, Any]] = []
    for ev in bea_events:
        try:
            ev_dt = parse_utc(ev["datetime_utc"])
        except Exception:  # noqa: BLE001
            continue
        if ev_dt < now_dt - timedelta(days=30) or ev_dt > now_dt + timedelta(days=45):
            continue
        ev2 = dict(ev)
        ev2["relation"] = _event_relation(ev2, now_dt)
        bea_filtered.append(ev2)

    events_status = "OK"
    if fomc_entry["status"] == "UNAVAILABLE" and bea_entry["status"] == "UNAVAILABLE":
        events_status = "UNAVAILABLE"
    elif "STALE" in (fomc_entry["status"], bea_entry["status"]) or "UNAVAILABLE" in (
        fomc_entry["status"], bea_entry["status"]
    ):
        events_status = "PARTIAL" if (fomc_filtered or bea_filtered) else "UNAVAILABLE"

    events = {
        "status": events_status,
        "fomc": {
            "status": fomc_entry["status"],
            "error": fomc_entry["error"],
            "fetched_at": fomc_entry["fetched_at"],
            "provenance_label": "SCHEDULED",
            "events": fomc_filtered,
            "source_url": FOMC_URL,
        },
        "bea": {
            "status": bea_entry["status"],
            "error": bea_entry["error"],
            "fetched_at": bea_entry["fetched_at"],
            "provenance_label": "SCHEDULED",
            "events": bea_filtered,
            "source_url": BEA_JSON_URL,
            "note": "BEA releases only; CPI/NFP are not inferred from BEA data.",
        },
        "unavailable": [
            {
                "id": "cpi_nfp_calendar",
                "label": "CPI / NFP release dates",
                "status": "UNAVAILABLE",
                "detail": "BLS pages returned HTTP 403 during Step 0A discovery. Access controls were not bypassed, so official CPI/NFP dates are not shown or guessed.",
            },
            {
                "id": "retail_sales_other_calendars",
                "label": "Other macro calendar events",
                "status": "UNAVAILABLE",
                "detail": "Only FOMC and BEA schedules are fetched. No third-party calendar is substituted.",
            },
        ],
        "note": "Calendar context only. Events are not used in the GSI score.",
    }

    return {
        "generated_at": format_utc(now_dt),
        "excluded_from_score": True,
        "treasury": treasury,
        "frankfurter": frankfurter,
        "events": events,
        "synthetic_disclosure": SYNTHETIC_USD_DISCLOSURE,
        "sources": {
            "treasury": {
                "name": "U.S. Department of the Treasury — Daily Treasury Par Yield Curve Rates",
                "url": TREASURY_CSV_TEMPLATE.format(year=now_dt.year),
                "provenance_label": "HISTORICAL",
            },
            "frankfurter": {
                "name": "Frankfurter — ECB daily euro foreign exchange reference rates",
                "url": FRANKFURTER_URL,
                "provenance_label": "DELAYED",
            },
            "fomc": {"name": "Federal Reserve Board — FOMC meeting calendar", "url": FOMC_URL, "provenance_label": "SCHEDULED"},
            "bea": {"name": "U.S. BEA — Release Schedule JSON", "url": BEA_JSON_URL, "provenance_label": "SCHEDULED"},
        },
    }


# Static source register shown in the dashboard and mirrored in docs.
SOURCE_REGISTER: list[dict[str, Any]] = [
    {
        "id": "gold-api",
        "name": "Gold-API.com live metals & FX endpoints",
        "role": "Primary live inputs: gold, silver and six per-USD FX rates",
        "status": "LIVE",
        "used_in_score": True,
        "detail": "8 no-key public endpoints (XAU, XAG, XAU/EUR, XAU/GBP, XAU/JPY, XAU/CAD, XAU/CHF, XAU/SEK). Polled at 30-second cadence (:15/:45 UTC). Described by provider as updated every ~30s; aggregator of unnamed upstream providers, not exchange-level data.",
        "url": "https://api.gold-api.com/",
    },
    {
        "id": "ice-usdx-formula",
        "name": "ICE U.S. Dollar Index FAQ formula",
        "role": "Methodology attribution for synthetic USD basket calculation",
        "status": "HISTORICAL",
        "used_in_score": True,
        "detail": "Official ICE USDX formula used only to compute a synthetic basket from six live FX rates. The result is labelled 'Synthetic USD basket — not official ICE DXY.' No ICE quote is fetched.",
        "url": ICE_FAQ_URL,
    },
    {
        "id": "treasury-yield-curve",
        "name": "U.S. Treasury Daily Par Yield Curve",
        "role": "Daily yield context (2Y, 10Y, 10Y-2Y spread)",
        "status": "HISTORICAL",
        "used_in_score": False,
        "detail": "Official daily CSV. Latest row is the prior business day; shown as context only and excluded from the live composite.",
        "url": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
    },
    {
        "id": "frankfurter",
        "name": "Frankfurter API — ECB daily reference rates",
        "role": "Daily FX cross-check against the live synthetic USD basket",
        "status": "DELAYED",
        "used_in_score": False,
        "detail": "Free, no-key daily reference rates from the ECB (published once per TARGET business day around 16:00 CET). Not intraday; context only.",
        "url": FRANKFURTER_URL,
    },
    {
        "id": "fed-fomc-calendar",
        "name": "Federal Reserve Board — FOMC meeting calendar",
        "role": "Official scheduled FOMC meeting dates",
        "status": "SCHEDULED",
        "used_in_score": False,
        "detail": "Official public HTML calendar parsed into date-level events. Context only; no surprise/expectation data.",
        "url": FOMC_URL,
    },
    {
        "id": "bea-release-schedule",
        "name": "U.S. BEA — Release Schedule JSON",
        "role": "Official BEA statistical release dates",
        "status": "SCHEDULED",
        "used_in_score": False,
        "detail": "Public machine-readable release_dates.json referenced from the BEA release schedule page. BEA releases only; context only.",
        "url": BEA_SCHEDULE_PAGE,
    },
    {
        "id": "bls-calendar",
        "name": "BLS CPI / NFP release calendar",
        "role": "Planned event context — unavailable",
        "status": "UNAVAILABLE",
        "used_in_score": False,
        "detail": "BLS returned HTTP 403 during discovery. Access controls were not bypassed; no CPI/NFP dates are invented or supplied by a third party.",
        "url": "https://www.bls.gov/schedule/",
    },
    {
        "id": "order-flow",
        "name": "COMEX order flow / depth / volume",
        "role": "Excluded factor",
        "status": "UNAVAILABLE",
        "used_in_score": False,
        "detail": "No verified free source with acceptable terms. Not proxied or fabricated.",
        "url": None,
    },
    {
        "id": "live-treasury-yields",
        "name": "Intraday Treasury yields",
        "role": "Excluded factor",
        "status": "UNAVAILABLE",
        "used_in_score": False,
        "detail": "No permitted keyless intraday yield feed; daily official curve is context only.",
        "url": None,
    },
    {
        "id": "safe-haven-live",
        "name": "Live ES futures / VIX",
        "role": "Excluded factor",
        "status": "UNAVAILABLE",
        "used_in_score": False,
        "detail": "No verified free, redistribution-permitted live feed; no ETF or proxy substituted.",
        "url": None,
    },
]
