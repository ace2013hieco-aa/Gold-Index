"""Read-only market-data layer for the future charting workspace (Phase 1).

Only the normalized provider interface, the Gold-API snapshot adapter and the
sample-derived candle builder are implemented. No network calls, no writes,
no chart UI, no indicators, no drawings, no persistence and no exhaustion
classification are part of this package.
"""
from __future__ import annotations

from .base import (
    CANDLES_SCHEMA_VERSION,
    STATUS_SCHEMA_VERSION,
    DatabaseUnavailableError,
    MarketDataError,
    MarketDataProvider,
    ModeIsolationError,
    StorageError,
)
from .candles import (
    BAR_BASIS,
    CADENCE_SECONDS,
    DEFAULT_GAP_THRESHOLD_SECONDS,
    DEFAULT_LIMIT,
    DEFAULT_MAX_SOURCE_AGE_SECONDS,
    GOLD_ENDPOINT_KEY,
    GOLD_ENDPOINT_URL,
    MAX_LIMIT,
    REJECTION_REASONS,
    SAMPLE_DERIVED_DISCLOSURE,
    SOURCE_CLASS,
    SOURCE_ID,
    SYMBOL,
    TIMEFRAMES,
    admit_observations,
    aggregate_candles,
    evaluate_cycle,
    parse_aware_timestamp,
    validate_price,
    validate_timeframe,
)
from .gold_api import GoldApiSnapshotProvider

__all__ = [
    "BAR_BASIS",
    "CADENCE_SECONDS",
    "CANDLES_SCHEMA_VERSION",
    "DEFAULT_GAP_THRESHOLD_SECONDS",
    "DEFAULT_LIMIT",
    "DEFAULT_MAX_SOURCE_AGE_SECONDS",
    "DatabaseUnavailableError",
    "GOLD_ENDPOINT_KEY",
    "GOLD_ENDPOINT_URL",
    "GoldApiSnapshotProvider",
    "MAX_LIMIT",
    "MarketDataError",
    "MarketDataProvider",
    "ModeIsolationError",
    "REJECTION_REASONS",
    "SAMPLE_DERIVED_DISCLOSURE",
    "SOURCE_CLASS",
    "SOURCE_ID",
    "STATUS_SCHEMA_VERSION",
    "SYMBOL",
    "StorageError",
    "TIMEFRAMES",
    "admit_observations",
    "aggregate_candles",
    "evaluate_cycle",
    "parse_aware_timestamp",
    "validate_price",
    "validate_timeframe",
]
