"""Deterministic synthetic data generator for explicitly labelled SIMULATED mode.

Simulated data lives in runtime/simulated.sqlite3 and exports/simulated only.
It is never generated automatically in live mode and never substituted for
real observations. Cycles carry simulated=true and are shown under persistent
SIMULATED banners in the UI and exports.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import archive, db
from .providers import ENDPOINTS
from .timeutil import format_utc, now_utc, parse_utc

SIM_DEFAULT_SEED = 20261223
SIM_DEFAULT_MINUTES = 360
SIM_DEFAULT_CADENCE_SECONDS = 30

FIELDS = {
    "gold_usd": ("USD", "$", "Gold", "XAU"),
    "silver_usd": ("USD", "$", "Silver", "XAG"),
    "eur_per_usd": ("EUR", "€", "Gold", "XAU"),
    "gbp_per_usd": ("GBP", "£", "Gold", "XAU"),
    "jpy_per_usd": ("JPY", "¥", "Gold", "XAU"),
    "cad_per_usd": ("CAD", "CA$", "Gold", "XAU"),
    "chf_per_usd": ("CHF", "Fr", "Gold", "XAU"),
    "sek_per_usd": ("SEK", "kr", "Gold", "XAU"),
}
BASE_FX = {
    "eur_per_usd": 0.9344,
    "gbp_per_usd": 0.7818,
    "jpy_per_usd": 161.6409,
    "cad_per_usd": 1.4347,
    "chf_per_usd": 0.8649,
    "sek_per_usd": 10.512,
}
FX_BETA = {
    "eur_per_usd": 0.85, "gbp_per_usd": 0.75, "jpy_per_usd": 0.80,
    "cad_per_usd": 0.65, "chf_per_usd": 0.70, "sek_per_usd": 0.80,
}


def _align_end(end: datetime) -> datetime:
    """Align the final synthetic cycle to a 30-second grid."""
    end = parse_utc(end)
    seconds = int(end.timestamp())
    return datetime.fromtimestamp(seconds - (seconds % 30), tz=end.tzinfo)


def generate_simulated_cycles(
    end: datetime | None = None,
    minutes: int = SIM_DEFAULT_MINUTES,
    seed: int = SIM_DEFAULT_SEED,
    cadence_seconds: int = SIM_DEFAULT_CADENCE_SECONDS,
    start_gold: float = 3600.0,
    start_silver: float = 42.0,
) -> list[dict[str, Any]]:
    """Return deterministic synthetic poll cycles in Gold-API raw format."""
    if minutes < 80:
        raise ValueError("simulation needs at least 80 minutes to clear the 60m+baseline warm-up")
    if cadence_seconds <= 0:
        raise ValueError("cadence must be positive")
    end_dt = _align_end(end if end is not None else now_utc())
    n_steps = int(minutes * 60 // cadence_seconds)
    start_dt = end_dt - timedelta(seconds=cadence_seconds * n_steps)
    rng = random.Random(seed)

    gold = float(start_gold)
    silver = float(start_silver)
    usd_latent = 0.0
    fx_idio = {k: 0.0 for k in BASE_FX}
    cycles: list[dict[str, Any]] = []

    for i in range(n_steps):
        t = end_dt - timedelta(seconds=cadence_seconds * (n_steps - i))
        # Slow alternating regimes plus correlated noise: purely illustrative.
        phase = (i // 48) % 4
        drift = [0.000055, -0.000045, 0.000030, -0.000065][phase]
        gold_shock = rng.gauss(0.0, 1.0)
        usd_innov = rng.gauss(0.0, 1.0)
        usd_latent = 0.972 * usd_latent + 0.00050 * usd_innov
        gold_ret = drift + 0.00017 * gold_shock - 0.00022 * usd_innov
        if i > 0:
            gold *= math.exp(gold_ret)
        silver_shock = rng.gauss(0.0, 1.0)
        silver_ret = 0.000065 * (1 if phase in (0, 2) else -1) + 0.00024 * (0.85 * gold_shock + 0.5 * silver_shock)
        if i > 0:
            silver *= math.exp(silver_ret)
        fx_rates: dict[str, float] = {}
        for key, base in BASE_FX.items():
            fx_idio[key] = 0.94 * fx_idio[key] + rng.gauss(0.0, 0.00022 if key != "jpy_per_usd" else 0.00035)
            val = base * math.exp(FX_BETA[key] * usd_latent + fx_idio[key])
            # Keep four-decimal provider-like FX values, except JPY which the
            # provider also quotes to four decimals.
            fx_rates[key] = round(val, 4)

        completed = t
        received = completed - timedelta(seconds=2.4)
        endpoints: dict[str, Any] = {}
        for key in ENDPOINTS:
            lag = 3.0 + rng.random() * 3.0
            source_ts = completed - timedelta(seconds=lag)
            if key == "gold_usd":
                payload = {
                    "currency": "USD", "currencySymbol": "$", "exchangeRate": 1.0,
                    "name": "Gold", "price": round(gold, 6), "symbol": "XAU",
                    "updatedAt": format_utc(source_ts), "updatedAtReadable": "simulated",
                }
            elif key == "silver_usd":
                payload = {
                    "currency": "USD", "currencySymbol": "$", "exchangeRate": 1.0,
                    "name": "Silver", "price": round(silver, 6), "symbol": "XAG",
                    "updatedAt": format_utc(source_ts), "updatedAtReadable": "simulated",
                }
            else:
                currency, symbol, name, metal = FIELDS[key]
                rate = fx_rates[key]
                payload = {
                    "currency": currency, "currencySymbol": symbol, "exchangeRate": rate,
                    "name": name, "price": round(gold * rate, 6), "symbol": metal,
                    "updatedAt": format_utc(source_ts), "updatedAtReadable": "simulated",
                }
            payload["simulated"] = True
            endpoints[key] = {
                "ok": True, "http_status": 200, "latency_ms": 5,
                "payload": payload, "simulated": True,
            }
        cycles.append(
            {
                "cycle_received_at": format_utc(received),
                "cycle_completed_at": format_utc(completed),
                "endpoints": endpoints,
                "simulated": True,
                "simulation_seed": seed,
            }
        )
    return cycles


def reset_simulated_database(path: Path) -> None:
    """Delete only the dedicated simulated DB files before regeneration."""
    path = Path(path)
    if path.name != "simulated.sqlite3":
        raise ValueError("refusing to reset a database that is not the dedicated simulated database")
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()


def create_simulated_database(
    root: Path,
    configs: list[dict[str, Any]],
    end: datetime | None = None,
    minutes: int = SIM_DEFAULT_MINUTES,
    seed: int = SIM_DEFAULT_SEED,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Reset the isolated simulated DB, load synthetic cycles and rebuild state."""
    from .pipeline import rebuild_state  # local import avoids cycle at import time

    root = Path(root)
    paths = db.paths_for_mode(root, db.MODE_SIMULATED)
    reset_simulated_database(paths["db"])
    cycles = generate_simulated_cycles(end=end, minutes=minutes, seed=seed)
    if cycles:
        end_dt = parse_utc(cycles[-1]["cycle_completed_at"])
    else:
        end_dt = _align_end(end or now_utc())
    conn = db.connect(paths["db"], mode=db.MODE_SIMULATED)
    try:
        for cyc in cycles:
            db.insert_raw_cycle(conn, cyc, source="simulated-generator")
        conn.commit()
        db.set_meta(conn, "simulated", "true")
        db.set_meta(conn, "simulation_seed", str(seed))
        db.set_meta(conn, "simulation_end_utc", format_utc(end_dt))
        db.set_meta(conn, "simulation_minutes", str(minutes))
        db.set_meta(conn, "generation_note", "Deterministic synthetic fixture for software demonstration only; not real market data.")
        conn.commit()
        actual_now = parse_utc(now) if now is not None else now_utc()
        summary = rebuild_state(conn, configs, now=max(actual_now, end_dt))
        fingerprint = hashlib.sha256(
            json.dumps([c["cycle_completed_at"] for c in cycles], separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        db.set_meta(conn, "simulation_timestamps_sha256", fingerprint)
        conn.commit()
        archive_summary = archive.sync_archives(
            root,
            conn,
            configs,
            db.MODE_SIMULATED,
            now=max(actual_now, end_dt),
            resolve=False,
            check_finalized=True,
        )
    finally:
        conn.close()
    return {
        "mode": db.MODE_SIMULATED,
        "simulated": True,
        "db": str(paths["db"]),
        "seed": seed,
        "minutes": minutes,
        "cycles": len(cycles),
        "end_utc": format_utc(end_dt),
        "start_utc": cycles[0]["cycle_received_at"] if cycles else None,
        "rebuild": summary,
        "archive": archive_summary,
        "warning": "SIMULATED DATA — synthetic fixture for software demonstration only; not real market observations.",
    }
