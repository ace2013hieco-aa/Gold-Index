"""Normalized market-data provider interface for the charting data layer.

Phase 1 scope only: read-only observations and sample-derived candles from
stored Gold-API snapshots. No network calls, no writes, no indicators,
drawings, persistence or exhaustion classification.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

STATUS_SCHEMA_VERSION = "gsi.market-status/0.1"
CANDLES_SCHEMA_VERSION = "gsi.chart-candles/0.1"


class MarketDataError(RuntimeError):
    """Base error for the market-data layer."""


class DatabaseUnavailableError(MarketDataError):
    """The stored market-data database is absent (not an internal error)."""


class StorageError(MarketDataError):
    """The stored market-data database cannot be read safely."""


class ModeIsolationError(StorageError):
    """The stored database mode does not match the required LIVE/SIMULATED mode."""


class MarketDataProvider(ABC):
    """Normalized market-data provider interface (read-only)."""

    provider_id: str = ""

    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        """Return provider capability metadata."""

    @abstractmethod
    def status(self, now: datetime) -> dict[str, Any]:
        """Return market-data status/freshness metadata (never raw prices)."""

    @abstractmethod
    def candles(
        self,
        timeframe: str,
        *,
        now: datetime,
        from_utc: datetime | None = None,
        to_utc: datetime | None = None,
        limit: int = 2000,
    ) -> dict[str, Any]:
        """Return sample-derived UTC candles for one supported timeframe."""
