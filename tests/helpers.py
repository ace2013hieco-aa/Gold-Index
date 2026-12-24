"""Shared deterministic fixtures for the GSI Step 0A unittest suite."""
from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gsi.providers import synthetic_usd_index  # noqa: E402
from gsi.timeutil import format_utc  # noqa: E402

UTC = timezone.utc

BASE_FX: dict[str, float] = {
    "eur_per_usd": 0.9344,
    "gbp_per_usd": 0.7818,
    "jpy_per_usd": 161.6409,
    "cad_per_usd": 1.4347,
    "chf_per_usd": 0.8649,
    "sek_per_usd": 10.512,
}

FX_STEPS: dict[str, float] = {
    "eur_per_usd": 0.00014,
    "gbp_per_usd": 0.00012,
    "jpy_per_usd": 0.00010,
    "cad_per_usd": 0.00008,
    "chf_per_usd": 0.00011,
    "sek_per_usd": 0.00015,
}


def iso(dt: datetime) -> str:
    return format_utc(dt)


def make_cycle(
    completed: datetime,
    gold: float,
    silver: float,
    fx: dict[str, float],
    *,
    source_lag_seconds: float = 2.0,
    simulated: bool = False,
) -> dict[str, Any]:
    """Build one Gold-API-shaped raw poll cycle."""
    src_ts = iso(completed - timedelta(seconds=source_lag_seconds))
    endpoints: dict[str, Any] = {}
    for key, value, field in (
        ("gold_usd", gold, "price"),
        ("silver_usd", silver, "price"),
    ):
        payload: dict[str, Any] = {"updatedAt": src_ts, "price": float(value)}
        if simulated:
            payload["simulated"] = True
        endpoints[key] = {"ok": True, "http_status": 200, "latency_ms": 4, "payload": payload}
    for key, rate in fx.items():
        payload = {"updatedAt": src_ts, "exchangeRate": float(rate)}
        if simulated:
            payload["simulated"] = True
        endpoints[key] = {"ok": True, "http_status": 200, "latency_ms": 4, "payload": payload}
    cycle: dict[str, Any] = {
        "cycle_received_at": iso(completed - timedelta(seconds=3.0)),
        "cycle_completed_at": iso(completed),
        "endpoints": endpoints,
    }
    if simulated:
        cycle["simulated"] = True
    return cycle


def make_cycles(
    n: int = 165,
    start: datetime | None = None,
    cadence_seconds: int = 30,
    *,
    vary: bool = True,
    gold_step: float = 0.00030,
    silver_step: float = 0.00040,
    fx_steps: dict[str, float] | None = None,
    gold0: float = 3600.0,
    silver0: float = 42.0,
    fx0: dict[str, float] | None = None,
    skip: set[int] | None = None,
    simulated: bool = False,
) -> list[dict[str, Any]]:
    """Deterministic synthetic raw cycles driven by per-cycle geometric steps.

    With vary=False, returns are constant and every series is an exact geometric
    trend (so robust dispersion falls below the config floors). With vary=True,
    steps oscillate smoothly to produce non-degenerate MADs while staying far
    below the configured sanity limits.
    """
    start = start or datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)
    fx_steps = dict(FX_STEPS if fx_steps is None else fx_steps)
    fx = dict(BASE_FX if fx0 is None else fx0)
    skip = skip or set()
    gold, silver = gold0, silver0
    out: list[dict[str, Any]] = []
    for i in range(n):
        if i > 0:
            g_mult = 1.0 + gold_step * (1.0 + (0.75 * math.sin(i * 0.61) if vary else 0.0))
            s_mult = 1.0 + silver_step * (1.0 + (0.65 * math.sin(i * 0.47 + 0.8) if vary else 0.0))
            gold *= g_mult
            silver *= s_mult
            for j, key in enumerate(fx_steps):
                base = fx_steps[key]
                amp = 1.0 + (0.8 * math.sin(i * (0.23 + 0.03 * j) + j * 1.1) if vary else 0.0)
                fx[key] *= 1.0 + base * amp
        if i in skip:
            continue
        t = start + timedelta(seconds=cadence_seconds * i)
        out.append(make_cycle(t, gold, silver, fx, simulated=simulated))
    return out


def entry_gold(cycle: dict[str, Any]) -> float:
    return float(cycle["endpoints"]["gold_usd"]["payload"]["price"])


def expected_usd_index(fx: dict[str, float]) -> float:
    return synthetic_usd_index(fx)


# ---------------------------------------------------------------------------
# Fake context fetchers: deterministic offline fixtures (no network in tests)
# ---------------------------------------------------------------------------

TREASURY_CSV_FIXTURE = (
    "\ufeffDate,1 Mo,2 Mo,3 Mo,4 Mo,6 Mo,1 Yr,2 Yr,3 Yr,5 Yr,7 Yr,10 Yr,20 Yr,30 Yr\n"
    "12/19/2026,3.70,3.72,3.75,3.78,3.70,3.60,3.48,3.55,3.75,3.95,4.05,4.50,4.68\n"
    "12/22/2026,3.72,3.74,3.77,3.80,3.72,3.62,3.50,3.58,3.80,4.00,4.10,4.55,4.72\n"
    "bad-date,1,1,1,1,1,1,1,1,1,1,1,1,1\n"
    "\n"
)

FRANKFURTER_FIXTURE = {
    "amount": 1.0,
    "base": "USD",
    "date": "2026-12-22",
    "rates": {"EUR": 0.92, "GBP": 0.78, "JPY": 150.0, "CAD": 1.40, "CHF": 0.88, "SEK": 10.20},
}


def fake_treasury_fetcher(now=None):
    from gsi.context import parse_treasury_csv

    data = parse_treasury_csv(TREASURY_CSV_FIXTURE)
    data["year_requested"] = 2026
    data["source_url"] = "https://example.invalid/treasury.csv"
    data["note"] = "fixture"
    return data


def fake_frankfurter_fetcher(now=None):
    from gsi.context import parse_frankfurter

    data = parse_frankfurter(FRANKFURTER_FIXTURE)
    data["source_url"] = "https://example.invalid/frankfurter.json"
    return data


def fake_fomc_events():
    return [
        {
            "id": "fomc-2026-12-09", "type": "FOMC", "title": "FOMC meeting — December 8–9, 2026",
            "start_date": "2026-12-08", "end_date": "2026-12-09", "date": "2026-12-09",
            "decision_time_note": "fixture", "seps": False,
            "source": "Federal Reserve fixture", "source_url": "https://example.invalid/fomc",
        },
        {
            "id": "fomc-2027-01-27", "type": "FOMC", "title": "FOMC meeting — January 26–27, 2027",
            "start_date": "2027-01-26", "end_date": "2027-01-27", "date": "2027-01-27",
            "decision_time_note": "fixture", "seps": False,
            "source": "Federal Reserve fixture", "source_url": "https://example.invalid/fomc",
        },
        {
            "id": "fomc-2027-06-16", "type": "FOMC", "title": "FOMC meeting — June 15–16, 2027",
            "start_date": "2027-06-15", "end_date": "2027-06-16", "date": "2027-06-16",
            "decision_time_note": "fixture", "seps": False,
            "source": "Federal Reserve fixture", "source_url": "https://example.invalid/fomc",
        },
    ]


def fake_fomc_fetcher(now=None):
    return {"events": fake_fomc_events(), "years_requested": [2026, 2027], "source_url": "https://example.invalid/fomc"}


def fake_bea_events():
    return [
        {"id": "bea-20261210T1330-0", "type": "BEA", "title": "Personal Income and Outlays, November 2026",
         "date": "2026-12-10", "datetime_utc": "2026-12-10T13:30:00.000000Z",
         "source": "BEA fixture", "source_url": "https://example.invalid/bea"},
        {"id": "bea-20261224T1330-1", "type": "BEA", "title": "Gross Domestic Product, Third Quarter 2026 (Third Estimate)",
         "date": "2026-12-24", "datetime_utc": "2026-12-24T13:30:00.000000Z",
         "source": "BEA fixture", "source_url": "https://example.invalid/bea"},
        {"id": "bea-20270901T1230-2", "type": "BEA", "title": "Out of window fixture",
         "date": "2027-09-01", "datetime_utc": "2027-09-01T12:30:00.000000Z",
         "source": "BEA fixture", "source_url": "https://example.invalid/bea"},
    ]


def fake_bea_fetcher(now=None):
    return {"events": fake_bea_events(), "window": {"start_utc": "2026-11-18T00:00:00.000000Z", "end_utc": "2027-03-03T00:00:00.000000Z"}}


FAKE_CONTEXT_FETCHERS = {
    "treasury": fake_treasury_fetcher,
    "frankfurter": fake_frankfurter_fetcher,
    "fomc": fake_fomc_fetcher,
    "bea": fake_bea_fetcher,
}
