"""Gold-API stored-snapshot provider (read-only, no network calls).

Reads existing ``raw_cycles`` from the local SQLite store in SQLite read-only
URI mode (``mode=ro``) with ``PRAGMA query_only = ON``. It never initializes,
migrates, repairs or modifies a database, and it never fetches market data.
The database's own stored ``meta.mode`` must exactly match the expected mode
(``LIVE`` for live data, ``SIMULATED`` for the isolated simulated fixture);
the filename/path is never trusted. Simulated observations can therefore
never appear as live market data.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ..timeutil import FUTURE_SKEW_TOLERANCE_SECONDS, format_utc
from .base import (
    CANDLES_SCHEMA_VERSION,
    STATUS_SCHEMA_VERSION,
    DatabaseUnavailableError,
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
    require_aware_utc,
    validate_timeframe,
)
from .candles import _r  # local rounding helper

EXPECTED_STORED_MODES = ("LIVE", "SIMULATED")


def _zero_quality_summary() -> dict[str, Any]:
    return {
        "observed_buckets": 0,
        "missing_buckets": 0,
        "unique_valid_samples": 0,
        "rejected_samples_by_reason": {code: 0 for code in REJECTION_REASONS},
        "nominal_slots": 0,
        "occupied_slots": 0,
        "coverage_ratio": None,
        "gap_count": 0,
        "largest_gap_seconds": 0.0,
        "max_internal_gap_seconds": 0.0,
    }


class GoldApiSnapshotProvider(MarketDataProvider):
    """Normalized provider over stored Gold-API ``gold_usd`` snapshots."""

    provider_id = "gold-api-snapshot-store"

    def __init__(
        self,
        db_path: str | Path,
        *,
        expected_stored_mode: str = "LIVE",
        max_source_age_seconds: float = DEFAULT_MAX_SOURCE_AGE_SECONDS,
        future_tolerance_seconds: float = FUTURE_SKEW_TOLERANCE_SECONDS,
        gap_threshold_seconds: float = DEFAULT_GAP_THRESHOLD_SECONDS,
        cadence_seconds: int = CADENCE_SECONDS,
    ) -> None:
        if expected_stored_mode not in EXPECTED_STORED_MODES:
            raise ValueError("expected_stored_mode must be 'LIVE' or 'SIMULATED'")
        if max_source_age_seconds < 0:
            raise ValueError("max_source_age_seconds must be non-negative")
        if future_tolerance_seconds < 0:
            raise ValueError("future_tolerance_seconds must be non-negative")
        if gap_threshold_seconds < 0:
            raise ValueError("gap_threshold_seconds must be non-negative")
        if cadence_seconds <= 0:
            raise ValueError("cadence_seconds must be positive")
        self.db_path = Path(db_path)
        self.expected_stored_mode = expected_stored_mode
        self.max_source_age_seconds = float(max_source_age_seconds)
        self.future_tolerance_seconds = float(future_tolerance_seconds)
        self.gap_threshold_seconds = float(gap_threshold_seconds)
        self.cadence_seconds = int(cadence_seconds)
        self.simulated = expected_stored_mode == "SIMULATED"

    # ---- metadata --------------------------------------------------------
    def capabilities(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "symbol": SYMBOL,
            "supports_live_observations": True,
            "supports_historical_ohlc": False,
            "supports_volume": False,
            "supports_tick": False,
            "supports_bid_ask": False,
            "observation_cadence_seconds": self.cadence_seconds,
            "update_mechanism": "polled_snapshots",
            "bar_basis": BAR_BASIS,
            "source_class": SOURCE_CLASS,
            "timeframes_supported": list(TIMEFRAMES),
            "provenance": "DERIVED_FROM_STORED_POLL_SNAPSHOTS",
            "notes": (
                "Aggregator of unnamed upstream providers; not exchange-level data. "
                "Reads stored gold_usd last-price snapshots only; makes no network calls."
            ),
        }

    def _source_block(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "source_id": SOURCE_ID,
            "provider": "Gold-API.com",
            "endpoint_key": GOLD_ENDPOINT_KEY,
            "endpoint_url": GOLD_ENDPOINT_URL,
            "expected_symbol": "XAU",
            "expected_currency": "USD",
            "instrument": SYMBOL,
            "update_mechanism": "polled_snapshots",
            "observation_cadence_seconds": self.cadence_seconds,
            "bar_basis": BAR_BASIS,
            "source_class": SOURCE_CLASS,
            "is_exchange_ohlc": False,
        }

    def _storage_block(self, stored_mode: str | None) -> dict[str, Any]:
        return {
            "read_only": True,
            "sqlite_uri_mode": "ro",
            "query_only": True,
            "required_stored_mode": self.expected_stored_mode,
            "stored_mode": stored_mode,
            "mode_source": "meta.mode",
        }

    def _data_mode(self) -> str:
        return "SIMULATED" if self.simulated else "LIVE"

    # ---- read-only storage ------------------------------------------------
    def _validate_stored_mode(self, value: Any) -> str:
        if isinstance(value, str) and value == self.expected_stored_mode:
            return value
        if value is None:
            detail = "missing/empty"
        else:
            detail = repr(value)
        raise ModeIsolationError(
            f"refusing market data: database stored meta.mode is {detail}; expected exactly "
            f"{self.expected_stored_mode!r} (filename/path is not trusted)"
        )

    def load_cycles_readonly(self) -> list[dict[str, Any]]:
        """Read ``raw_cycles`` from a store whose own stored mode matches."""
        path = self.db_path
        if not path.is_file():
            raise DatabaseUnavailableError("no stored market-data database is available")
        uri = path.resolve().as_uri() + "?mode=ro"
        try:
            conn = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as exc:
            raise StorageError(f"cannot open market-data database read-only: {exc}") from exc
        try:
            conn.execute("PRAGMA query_only = ON")
            try:
                meta_table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
                ).fetchone()
            except sqlite3.Error as exc:
                raise StorageError(f"cannot inspect market-data database read-only: {exc}") from exc
            if meta_table is None:
                raise ModeIsolationError(
                    "refusing market data: database has no meta table; stored meta.mode "
                    f"{self.expected_stored_mode!r} is required (filename/path is not trusted)"
                )
            try:
                mode_rows = conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchall()
            except sqlite3.Error as exc:
                raise StorageError(f"cannot read meta.mode from market-data database: {exc}") from exc
            if not mode_rows:
                self._validate_stored_mode(None)
            if len(mode_rows) != 1:
                raise ModeIsolationError(
                    "refusing market data: database meta.mode is malformed "
                    f"({len(mode_rows)} rows); expected exactly {self.expected_stored_mode!r}"
                )
            self._validate_stored_mode(mode_rows[0][0])
            try:
                cycles_table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'raw_cycles'"
                ).fetchone()
            except sqlite3.Error as exc:
                raise StorageError(f"cannot inspect raw_cycles in market-data database: {exc}") from exc
            if cycles_table is None:
                raise StorageError("market-data database has no raw_cycles table")
            try:
                rows = conn.execute(
                    "SELECT id, completed_at, payload FROM raw_cycles "
                    "ORDER BY completed_at ASC, id ASC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise StorageError(f"cannot read raw_cycles from market-data database: {exc}") from exc
        finally:
            conn.close()
        cycles: list[dict[str, Any]] = []
        for row_id, completed_at, payload_text in rows:
            try:
                payload: Any = json.loads(payload_text)
            except (TypeError, ValueError):
                payload = None
            cycles.append({"id": row_id, "completed_at": completed_at, "payload": payload})
        return cycles

    def _admit(self, now: datetime) -> dict[str, Any] | None:
        try:
            cycles = self.load_cycles_readonly()
        except DatabaseUnavailableError:
            return None
        return admit_observations(
            cycles,
            cutoff=now,
            max_source_age_seconds=self.max_source_age_seconds,
            future_tolerance_seconds=self.future_tolerance_seconds,
            provenance="SIMULATED" if self.simulated else "LIVE_SNAPSHOT",
        )

    # ---- freshness/status -------------------------------------------------
    def _freshness(self, now: datetime, admission: dict[str, Any] | None) -> dict[str, Any]:
        block: dict[str, Any] = {
            "observed_at_utc": format_utc(now),
            "latest_accepted_observation_utc": None,
            "latest_accepted_source_time_utc": None,
            "age_seconds": None,
            "limit_seconds": _r(self.max_source_age_seconds),
            "state": "UNAVAILABLE",
        }
        if not admission or not admission["observations"]:
            return block
        obs = admission["observations"][-1]
        # Freshness is measured from the provider's own `updatedAt` timestamp
        # (the source time of the latest accepted observation), not from when
        # the poll cycle completed. This keeps the same 90-second limit on the
        # actual age of the data instead of allowing up to 90 s admission lag
        # plus 90 s freshness lag.
        age = max(0.0, (now - obs["source_time"]).total_seconds())
        block["latest_accepted_observation_utc"] = format_utc(obs["observation_time"])
        block["latest_accepted_source_time_utc"] = format_utc(obs["source_time"])
        block["age_seconds"] = _r(age)
        block["state"] = "LIVE" if age <= self.max_source_age_seconds else "STALE"
        return block

    @staticmethod
    def _zero_observations_block() -> dict[str, Any]:
        return {
            "cycles_considered": 0,
            "cycles_excluded_after_cutoff": 0,
            "accepted_unique": 0,
            "rejected_total": 0,
            "rejection_reasons": {code: 0 for code in REJECTION_REASONS},
            "trailing_rejected_cycles": 0,
            "last_rejection_reason": None,
        }

    def _observations_block(self, summary: dict[str, Any]) -> dict[str, Any]:
        return {
            "cycles_considered": summary["cycles_considered"],
            "cycles_excluded_after_cutoff": summary["cycles_excluded_after_cutoff"],
            "accepted_unique": summary["accepted_unique"],
            "rejected_total": summary["rejected_total"],
            "rejection_reasons": dict(summary["rejection_reasons"]),
            "trailing_rejected_cycles": summary["trailing_rejected_cycles"],
            "last_rejection_reason": summary["last_rejection_reason"],
            "observation_time_field": "cycle_completed_at",
            "source_timestamp_field": "updatedAt",
            "dedupe_rule": "exact updatedAt; keep earliest (cycle_completed_at, id)",
            "max_source_age_seconds": _r(self.max_source_age_seconds),
            "future_tolerance_seconds": _r(self.future_tolerance_seconds),
        }

    def status(self, now: datetime) -> dict[str, Any]:
        now_dt = require_aware_utc(now, field="now")
        admission = self._admit(now_dt)
        payload: dict[str, Any] = {
            "schema_version": STATUS_SCHEMA_VERSION,
            "ok": True,
            "generated_at_utc": format_utc(now_dt),
            "cutoff_utc": format_utc(now_dt),
            "symbol": SYMBOL,
            "provider_id": self.provider_id,
            "source": self._source_block(),
            "capabilities": self.capabilities(),
            "bar_basis": BAR_BASIS,
            "source_class": SOURCE_CLASS,
            "is_exchange_ohlc": False,
            "volume_supported": False,
            "disclosure": SAMPLE_DERIVED_DISCLOSURE,
            "timeframes_supported": list(TIMEFRAMES),
            "data_mode": self._data_mode(),
            "simulated": self.simulated,
            "price_included": False,
        }
        warnings: list[str] = [SAMPLE_DERIVED_DISCLOSURE]
        if self.simulated:
            warnings.append(
                "SIMULATED mode: synthetic fixture observations in an isolated store; never real market data."
            )
        if admission is None:
            freshness = self._freshness(now_dt, None)
            payload.update(
                {
                    "data_state": "UNAVAILABLE",
                    "storage": self._storage_block(None),
                    "freshness": freshness,
                    "connection": {
                        "provider_id": self.provider_id,
                        "state": "UNAVAILABLE",
                        "state_values": ["CONNECTED", "STALE", "UNAVAILABLE"],
                        "last_attempt_utc": None,
                        "last_success_utc": None,
                        "consecutive_failures": 0,
                        "last_error": "no_stored_market_data",
                        "freshness_seconds": None,
                        "freshness_limit_seconds": _r(self.max_source_age_seconds),
                        "data_mode": self._data_mode(),
                    },
                    "observations": self._zero_observations_block(),
                    "latest_observation": None,
                    "warnings": warnings
                    + ["No stored market data is available; no observations were read and nothing was fabricated."],
                }
            )
            return payload
        summary = admission["summary"]
        freshness = self._freshness(now_dt, admission)
        if freshness["latest_accepted_observation_utc"] is None:
            connection_state = "UNAVAILABLE"
            data_state = "NO_VALID_OBSERVATIONS" if summary["rejected_total"] > 0 else "UNAVAILABLE"
        elif freshness["state"] == "LIVE":
            connection_state = "CONNECTED"
            data_state = "AVAILABLE"
        else:
            connection_state = "STALE"
            data_state = "AVAILABLE"
        last_error = (
            summary["last_rejection_reason"] if summary["trailing_rejected_cycles"] > 0 else None
        )
        latest_observation = None
        if admission["observations"]:
            obs = admission["observations"][-1]
            latest_observation = {
                "observation_time_utc": format_utc(obs["observation_time"]),
                "source_time_utc": format_utc(obs["source_time"]),
                "source_age_seconds": _r(obs["source_age_seconds"]),
                "source_endpoint_key": GOLD_ENDPOINT_KEY,
                "provenance": obs["provenance"],
            }
        if freshness["state"] == "STALE":
            warnings.append(
                f"Latest accepted observation's source timestamp is older than the "
                f"{self.max_source_age_seconds:g}-second freshness limit; data is STALE."
            )
        if summary["accepted_unique"] == 0:
            if summary["cycles_considered"] == 0 and summary["rejected_total"] == 0:
                warnings.append(
                    "No stored market data is available at or before the cutoff; "
                    "no observations were read and nothing was fabricated."
                )
            else:
                warnings.append(
                    "No valid gold_usd observations exist at or before the cutoff; see rejection diagnostics."
                )
        if summary["trailing_rejected_cycles"] > 0:
            warnings.append(
                f"Latest {summary['trailing_rejected_cycles']} stored cycle(s) were rejected; "
                f"last reason: {summary['last_rejection_reason']}."
            )
        payload.update(
            {
                "data_state": data_state,
                "storage": self._storage_block(self.expected_stored_mode),
                "freshness": freshness,
                "connection": {
                    "provider_id": self.provider_id,
                    "state": connection_state,
                    "state_values": ["CONNECTED", "STALE", "UNAVAILABLE"],
                    "last_attempt_utc": summary["last_cycle_completed_at_utc"],
                    "last_success_utc": summary["last_accepted_observation_utc"],
                    "consecutive_failures": summary["trailing_rejected_cycles"],
                    "last_error": last_error,
                    "freshness_seconds": freshness["age_seconds"],
                    "freshness_limit_seconds": freshness["limit_seconds"],
                    "data_mode": self._data_mode(),
                },
                "observations": self._observations_block(summary),
                "latest_observation": latest_observation,
                "warnings": warnings,
            }
        )
        return payload

    def _unavailable_series(
        self,
        base: dict[str, Any],
        now_dt: datetime,
        *,
        stored_mode: str | None,
        summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        warnings = [SAMPLE_DERIVED_DISCLOSURE]
        if self.simulated:
            warnings.append(
                "SIMULATED mode: synthetic fixture observations in an isolated store; never real market data."
            )
        warnings.append(
            "No stored market data is available at or before the cutoff; "
            "no observations were read and no candles were built."
        )
        base.update(
            {
                "storage": self._storage_block(stored_mode),
                "state": "UNAVAILABLE",
                "range": None,
                "candles": [],
                "forming_candle": None,
                "gaps": [],
                "truncated": False,
                "total_observed_buckets_in_range": 0,
                "quality_summary": _zero_quality_summary(),
                "observations": (
                    self._observations_block(summary) if summary is not None else self._zero_observations_block()
                ),
                "freshness": self._freshness(now_dt, None),
                "warnings": warnings,
            }
        )
        return base

    # ---- candles ----------------------------------------------------------
    def _series_base(self, now: datetime, timeframe: str, from_utc: datetime | None, to_utc: datetime | None, limit: int) -> dict[str, Any]:
        return {
            "schema_version": CANDLES_SCHEMA_VERSION,
            "ok": True,
            "generated_at_utc": format_utc(now),
            "cutoff_utc": format_utc(now),
            "symbol": SYMBOL,
            "timeframe": timeframe,
            "interval_seconds": TIMEFRAMES[timeframe],
            "provider_id": self.provider_id,
            "source_id": SOURCE_ID,
            "source": self._source_block(),
            "bar_basis": BAR_BASIS,
            "source_class": SOURCE_CLASS,
            "is_exchange_ohlc": False,
            "volume_supported": False,
            "disclosure": SAMPLE_DERIVED_DISCLOSURE,
            "data_mode": self._data_mode(),
            "simulated": self.simulated,
            "request": {
                "timeframe": timeframe,
                "from_utc": format_utc(from_utc) if from_utc is not None else None,
                "to_utc": format_utc(to_utc) if to_utc is not None else None,
                "limit": limit,
            },
        }

    def candles(
        self,
        timeframe: str,
        *,
        now: datetime,
        from_utc: datetime | None = None,
        to_utc: datetime | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        tf = validate_timeframe(timeframe)
        now_dt = require_aware_utc(now, field="now")
        from_dt = require_aware_utc(from_utc, field="from") if from_utc is not None else None
        to_dt = require_aware_utc(to_utc, field="to") if to_utc is not None else None
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            raise ValueError("'from' must not be after 'to'")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_LIMIT:
            raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")

        base = self._series_base(now_dt, tf, from_dt, to_dt, limit)
        admission = self._admit(now_dt)
        if admission is None:
            return self._unavailable_series(base, now_dt, stored_mode=None)

        summary = admission["summary"]
        if summary["cycles_considered"] == 0 and summary["rejected_total"] == 0:
            return self._unavailable_series(
                base, now_dt, stored_mode=self.expected_stored_mode, summary=summary
            )
        series = aggregate_candles(
            admission["observations"],
            admission["rejections"],
            summary,
            timeframe=tf,
            cutoff=now_dt,
            limit=limit,
            from_utc=from_dt,
            to_utc=to_dt,
            gap_threshold_seconds=self.gap_threshold_seconds,
            cadence_seconds=self.cadence_seconds,
            provenance="SIMULATED" if self.simulated else "DERIVED_FROM_STORED_POLL_SNAPSHOTS",
            simulated=self.simulated,
        )
        base.update(
            {
                "storage": self._storage_block(self.expected_stored_mode),
                "state": series["state"],
                "range": series["range"],
                "candles": series["candles"],
                "forming_candle": series["forming_candle"],
                "gaps": series["gaps"],
                "truncated": series["truncated"],
                "total_observed_buckets_in_range": series["total_observed_buckets_in_range"],
                "quality_summary": series["quality_summary"],
                "observations": self._observations_block(summary),
                "freshness": self._freshness(now_dt, admission),
                "warnings": series["warnings"],
            }
        )
        return base
