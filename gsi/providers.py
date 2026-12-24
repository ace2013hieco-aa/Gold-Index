"""Free, no-key data providers used by the GSI Step 0A prototype.

Gold-API.com endpoints:
  https://api.gold-api.com/price/<SYMBOL>
Sources outside this module are limited to official daily/context pages and a
daily ECB-reference-rate mirror. See data-sources/source-register.md.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from . import __version__

GOLD_API_BASE = "https://api.gold-api.com"
USER_AGENT = f"GSI-Step0A-Research-Prototype/{__version__} (local; non-trading)"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

ENDPOINTS: dict[str, str] = {
    "gold_usd": f"{GOLD_API_BASE}/price/XAU",
    "silver_usd": f"{GOLD_API_BASE}/price/XAG",
    "eur_per_usd": f"{GOLD_API_BASE}/price/XAU/EUR",
    "gbp_per_usd": f"{GOLD_API_BASE}/price/XAU/GBP",
    "jpy_per_usd": f"{GOLD_API_BASE}/price/XAU/JPY",
    "cad_per_usd": f"{GOLD_API_BASE}/price/XAU/CAD",
    "chf_per_usd": f"{GOLD_API_BASE}/price/XAU/CHF",
    "sek_per_usd": f"{GOLD_API_BASE}/price/XAU/SEK",
}

ENDPOINT_LABELS: dict[str, str] = {
    "gold_usd": "Gold (XAU/USD)",
    "silver_usd": "Silver (XAG/USD)",
    "eur_per_usd": "EUR per USD",
    "gbp_per_usd": "GBP per USD",
    "jpy_per_usd": "JPY per USD",
    "cad_per_usd": "CAD per USD",
    "chf_per_usd": "CHF per USD",
    "sek_per_usd": "SEK per USD",
}

# Official ICE U.S. Dollar Index formula, verified against the ICE FAQ:
# USDX = 50.14348112 * EURUSD^-0.576 * USDJPY^0.136 * GBPUSD^-0.119
#        * USDCAD^0.091 * USDSEK^0.042 * USDCHF^0.036
# Gold-API gives currency units per USD, so EURUSD = 1 / eur_per_usd and
# GBPUSD = 1 / gbp_per_usd. The result is a SYNTHETIC USD basket, not the
# official ICE DXY quote (which is not fetched by this prototype).
ICE_USDX_PREFACTOR = 50.14348112
ICE_USDX_WEIGHTS = {
    "eurusd": -0.576,
    "usdjpy": 0.136,
    "gbpusd": -0.119,
    "usdcad": 0.091,
    "usdsek": 0.042,
    "usdchf": 0.036,
}
SYNTHETIC_USD_DISCLOSURE = "Synthetic USD basket — not official ICE DXY."
ICE_FAQ_URL = "https://www.ice.com/publicdocs/USDX_FAQ.pdf"


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _safe_float(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def synthetic_usd_index(fx_per_usd: dict[str, float]) -> float:
    """Compute the synthetic USD basket from per-USD exchange rates.

    Required keys are eur_per_usd, gbp_per_usd, jpy_per_usd, cad_per_usd,
    chf_per_usd and sek_per_usd. All must be finite and strictly positive.
    """
    required = ("eur_per_usd", "gbp_per_usd", "jpy_per_usd", "cad_per_usd", "chf_per_usd", "sek_per_usd")
    values: dict[str, float] = {}
    for key in required:
        raw = fx_per_usd.get(key)
        x = _safe_float(raw)
        if x is None or x <= 0:
            raise ValueError(f"invalid or missing FX rate for {key}: {raw!r}")
        values[key] = x
    eurusd = 1.0 / values["eur_per_usd"]
    gbpusd = 1.0 / values["gbp_per_usd"]
    usdjpy = values["jpy_per_usd"]
    usdcad = values["cad_per_usd"]
    usdsek = values["sek_per_usd"]
    usdchf = values["chf_per_usd"]
    value = (
        ICE_USDX_PREFACTOR
        * (eurusd ** ICE_USDX_WEIGHTS["eurusd"])
        * (usdjpy ** ICE_USDX_WEIGHTS["usdjpy"])
        * (gbpusd ** ICE_USDX_WEIGHTS["gbpusd"])
        * (usdcad ** ICE_USDX_WEIGHTS["usdcad"])
        * (usdsek ** ICE_USDX_WEIGHTS["usdsek"])
        * (usdchf ** ICE_USDX_WEIGHTS["usdchf"])
    )
    if not math.isfinite(value) or value <= 0:
        raise ValueError("synthetic USD index calculation produced a non-finite value")
    return value


def fx_pairs_from_per_usd(fx_per_usd: dict[str, float]) -> dict[str, float]:
    """Convert per-USD provider rates into conventional USD pair quotes."""
    return {
        "EURUSD": 1.0 / fx_per_usd["eur_per_usd"],
        "GBPUSD": 1.0 / fx_per_usd["gbp_per_usd"],
        "USDJPY": fx_per_usd["jpy_per_usd"],
        "USDCAD": fx_per_usd["cad_per_usd"],
        "USDCHF": fx_per_usd["chf_per_usd"],
        "USDSEK": fx_per_usd["sek_per_usd"],
    }


def fetch_endpoint(key: str, url: str, timeout: float = 12.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=HEADERS)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            text = raw.decode("utf-8", errors="replace")
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                return {
                    "ok": False,
                    "http_status": getattr(resp, "status", None),
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "error": f"invalid JSON payload: {exc}",
                }
            return {
                "ok": True,
                "http_status": resp.status,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "payload": payload,
            }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "http_status": exc.code,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": f"HTTPError {exc.code}: {exc.reason}",
        }
    except Exception as exc:  # noqa: BLE001 - logged, never fabricated
        return {
            "ok": False,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": f"{type(exc).__name__}: {exc}",
        }


def fetch_cycle(endpoint_spacing_seconds: float = 0.25, timeout: float = 12.0) -> dict[str, Any]:
    """Poll all eight Gold-API endpoints sequentially and return one raw cycle.

    Failed endpoints are recorded as ok=false; no values are fabricated or
    carried over. Spacing keeps request rate well below the provider's stated
    6 requests/second ceiling.
    """
    cycle: dict[str, Any] = {"cycle_received_at": _utc_stamp(), "endpoints": {}}
    keys = list(ENDPOINTS.keys())
    for i, key in enumerate(keys):
        cycle["endpoints"][key] = fetch_endpoint(key, ENDPOINTS[key], timeout=timeout)
        if i < len(keys) - 1 and endpoint_spacing_seconds > 0:
            time.sleep(endpoint_spacing_seconds)
    cycle["cycle_completed_at"] = _utc_stamp()
    return cycle


def fetch_text(url: str, timeout: float = 15.0, accept: str = "*/*") -> str:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")
