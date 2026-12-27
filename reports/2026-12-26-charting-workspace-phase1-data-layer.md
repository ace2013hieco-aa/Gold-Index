# GSI Step 0A — Charting Workspace Phase 1 (Data Layer) Implementation Report

**Date:** 2026-12-26
**Status:** Phase 1 — Data Layer implemented and verified under explicit owner authorization for **Phase 1 ONLY**. **Phases 2–6 are NOT approved and NOT started.** **Step 0A remains pending owner review and is NOT approved.** No chart UI, chart library, indicators, drawings, workspace persistence, exhaustion ring/classifier, GSI scoring/model/weight change, new data source, collector cadence change, cTrader/broker connection, credentials/OAuth, paid/keyed endpoint or trading code was implemented.

**Authorization:** The owner approved the corrected charting-workspace design and authorized **Phase 1 — Data Layer ONLY**.
**Baseline:** verified local and remote `main` at `41e76d66f85e17b106b1c17ac06ac9680caddbd1` (`origin` = `https://github.com/ace2013hieco-aa/Gold-Index.git`). The local checkout matched `origin/main` at start (`git fetch origin`; clean tree).
**Implementation commit:** `d739e9f3c8b8d3b69820049864286eb06f383358` — `feat(charting): add Phase 1 read-only market-data layer and candle API`, pushed to `origin/main` (`41e76d6..d739e9f main -> main`).
**Documentation/report commit:** the follow-up commit on `main` that adds this report and updates the specification, ROADMAP, README and REVIEWER_GUIDE (pushed immediately after the implementation commit; see §9).
**Audit correction (2026-12-27):** commit `96a7958e7770c7d62fa773e3664ca1866452a53f` corrects three audit defects (gap reporting, range-scoped rejection summary, source-timestamp freshness), pushed to `origin/main` (`76e8a84..96a7958 main -> main`), and commit `ca2b94fbf676055429dc8a83dfd69d14110fe6a0` corrects the remaining `range` defect (gap extent reported as `range` when no observed candles are returned), pushed to `origin/main` (`69438a7..ca2b94f main -> main`); see `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`. This report's affected statements and counts below reflect those corrections.

---

## 1. What changed

### 1.1 Code and tests (implementation commit `d739e9f`)

| File | Status | Purpose |
|---|---|---|
| `gsi/marketdata/base.py` | Added | `MarketDataProvider` interface (abstract methods `capabilities`, `status`, `candles`), error types (`MarketDataError`, `DatabaseUnavailableError`, `StorageError`, `ModeIsolationError`), schema version constants (`gsi.market-status/0.1`, `gsi.chart-candles/0.1`) |
| `gsi/marketdata/candles.py` | Added | Pure admission/evaluation (`gold_usd` only), rejection reason codes, exact-`updatedAt` dedupe, observation admission, UTC candle aggregation, quality/gap metadata; no I/O |
| `gsi/marketdata/gold_api.py` | Added | `GoldApiSnapshotProvider`: read-only SQLite `raw_cycles` loader, stored `meta.mode` enforcement, status and candle payload builders; no network calls |
| `gsi/marketdata/__init__.py` | Added | Package exports |
| `gsi/chart_api.py` | Added | Strict query validation (`timeframe`, `from`, `to`, `limit`; unknown/repeated parameters rejected) and payload builders for the two read-only endpoints |
| `gsi/server.py` | Extended | Adds `GET`/`HEAD /api/market/status` and `GET`/`HEAD /api/market/candles`; `AppContext.market_provider()`; config-derived freshness limit. Existing routes, static whitelist, CSP, security headers and read-only method policy unchanged |
| `tests/test_marketdata.py` | Added | Input admission/rejection, aggregation, storage/mode-isolation and provider tests (pytest) |
| `tests/test_chart_api.py` | Added | HTTP tests for status, candles, errors, HEAD, write-method rejection, stale/unavailable/simulated states and mode rejection (unittest) |

Implementation diff: **8 files changed, 3,131 insertions(+), 1 deletion(−)** (`gsi/server.py` had 60 insertions and 1 deletion).

### 1.2 Documentation (follow-up documentation commit)

| File | Change |
|---|---|
| `specifications/charting-workspace.md` | Status/revision updated (design approved; Phase 1 implemented; Phases 2–6 not approved/not started); §3.1 implemented-vs-deferred note; §5.2 Phase 1 status; §15 Phase 1 row; §16 status note; new §20 Phase 1 implementation record |
| `ROADMAP.md` | Header status updated; charting-workspace section status updated; new Phase 1 implementation record table; decision-log rows added; explicit statements that Phase 1 does not authorize later phases and Step 0A remains pending/unapproved |
| `README.md` | Docs/verification counts and Phase 1 mention; new "Read-only market-data API (Phase 1 data layer)" section; test-coverage paragraph; directory tree; HTTP API route list |
| `REVIEWER_GUIDE.md` | Component rows, architecture note, test command, known-limit item 12; counts updated |
| `reports/2026-12-26-charting-workspace-phase1-data-layer.md` | This dated report |

### 1.3 Explicitly unchanged

`web/` (no UI change), `configs/`, `gsi/engine.py`, `gsi/collector.py`, `gsi/providers.py`, `gsi/db.py` (no schema change), `gsi/outcomes.py`, `gsi/evidence.py`, `gsi/archive.py`, `gsi/simulate.py`, historical research package `gold-step0a-research/`, existing exports/screenshots/sample data, runtime databases (gitignored; read-only smoke only).

---

## 2. Why it changed

The owner requested a future integrated XAUUSD candlestick workspace, then approved the corrected technical design and authorized **Phase 1 — Data Layer ONLY**. Phase 1 delivers the read-only data foundation that later phases (chart UI, indicators, drawings/persistence, GSI integration) would consume: a normalized provider interface, a Gold-API snapshot adapter over already stored data, sample-derived UTC candles with honest quality metadata, and read-only status/candles endpoints with tests.

The design restrictions were kept intact: candles are built only from stored `gold_usd` last-price snapshots (~30 s polled), never claimed as exchange/broker OHLC, never given volume, never interpolated or forward-filled, and the existing SQLite store is accessed read-only with LIVE/SIMULATED mode isolation enforced on the database's own stored `meta.mode`. No new market data is fetched.

---

## 3. Architecture and data flow

```text
Existing collector (UNCHANGED, 8 Gold-API endpoints, ~30 s polling)
        |
        v
SQLite store (runtime/live.sqlite3 or runtime/simulated.sqlite3)   <-- never modified by Phase 1
  meta.mode = LIVE | SIMULATED ; raw_cycles(id, completed_at, payload)
        |  read-only URI mode=ro + PRAGMA query_only=ON
        v
gsi/marketdata/gold_api.py :: GoldApiSnapshotProvider
  - verify database's own stored meta.mode == expected mode (filename never trusted)
  - load raw_cycles read-only (ORDER BY completed_at, id)
        |
        v
gsi/marketdata/candles.py  (pure, no I/O)
  evaluate_cycle -> admit_observations -> aggregate_candles
  (gold_usd only; XAU/USD; finite positive price; tz-aware updatedAt;
   future <= 5 s; stale <= 90 s; dedupe exact updatedAt; cycle_completed_at
   availability time; UTC buckets 5m/15m/1h/4h/1D; OHLC; null volume;
   forming vs closed/complete; gaps; coverage; rejection diagnostics)
        |
        v
gsi/chart_api.py  (strict query validation + payload builders)
        |
        v
gsi/server.py  (GET/HEAD only):
  /api/market/status
  /api/market/candles?timeframe=5m|15m|1h|4h|1D[&from=...&to=...&limit=...]
```

Layer rules implemented:

- **Provider abstraction:** `MarketDataProvider` defines `capabilities()`, `status(now)` and `candles(timeframe, *, now, from_utc, to_utc, limit)`. `GoldApiSnapshotProvider` is the only implementation. No cTrader adapter file exists or is connected.
- **Read-only storage:** each request opens a fresh SQLite connection via URI `...?mode=ro` with `PRAGMA query_only = ON` and closes it; the store is never created, initialized, migrated, repaired or modified. Missing database file → explicit `UNAVAILABLE` payload (no file created). Malformed database, missing `raw_cycles` or missing/malformed/mismatched `meta.mode` → explicit rejection (HTTP 503 at the API).
- **Mode isolation:** `LIVE` server mode requires stored `meta.mode == "LIVE"`; simulated mode requires `meta.mode == "SIMULATED"`. The database filename/path is never trusted. Simulated payloads carry `data_mode: "SIMULATED"`, `simulated: true`, `provenance: "SIMULATED"` and explicit warnings; a live provider rejects a simulated store and vice versa.
- **Causal cutoff:** requests use the server clock (`now`); stored cycles with `cycle_completed_at` after the cutoff are excluded (`cycles_excluded_after_cutoff`). Bucketing and gaps use `cycle_completed_at`; `updatedAt` is preserved as source metadata.

---

## 4. API contracts and examples

Both routes accept `GET` and `HEAD` only (existing global handler returns JSON 405 with `Allow: GET, HEAD` for other methods). Responses are JSON with `Cache-Control: no-store` and the existing security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`). No write, update, delete or trading route exists.

### 4.1 `GET`/`HEAD /api/market/status`

Takes **no query parameters**; any parameter returns JSON 400.

Example (abbreviated; `...` marks omitted fields; synthetic fixture values):

```json
{
  "schema_version": "gsi.market-status/0.1",
  "ok": true,
  "generated_at_utc": "2026-12-23T00:02:00.000000Z",
  "cutoff_utc": "2026-12-23T00:02:00.000000Z",
  "symbol": "XAUUSD",
  "provider_id": "gold-api-snapshot-store",
  "source": {
    "source_id": "gold-api.com:price/XAU",
    "provider": "Gold-API.com",
    "endpoint_key": "gold_usd",
    "endpoint_url": "https://api.gold-api.com/price/XAU",
    "expected_symbol": "XAU",
    "expected_currency": "USD",
    "update_mechanism": "polled_snapshots",
    "observation_cadence_seconds": 30,
    "bar_basis": "periodic_last_price_snapshots",
    "source_class": "sample-derived",
    "is_exchange_ohlc": false
  },
  "capabilities": { "supports_tick": false, "supports_volume": false, "supports_historical_ohlc": false, "...": "..." },
  "bar_basis": "periodic_last_price_snapshots",
  "source_class": "sample-derived",
  "is_exchange_ohlc": false,
  "volume_supported": false,
  "disclosure": "SAMPLE-DERIVED OHLC from periodic last-price snapshots (~30 s polled); not exchange or broker OHLC; volume is not available",
  "timeframes_supported": ["5m", "15m", "1h", "4h", "1D"],
  "data_mode": "LIVE",
  "simulated": false,
  "price_included": false,
  "data_state": "AVAILABLE",
  "storage": {
    "read_only": true, "sqlite_uri_mode": "ro", "query_only": true,
    "required_stored_mode": "LIVE", "stored_mode": "LIVE", "mode_source": "meta.mode"
  },
  "freshness": {
    "observed_at_utc": "2026-12-23T00:02:00.000000Z",
    "latest_accepted_observation_utc": "2026-12-23T00:01:30.000000Z",
    "latest_accepted_source_time_utc": "2026-12-23T00:01:25.000000Z",
    "age_seconds": 35.0, "limit_seconds": 90.0, "state": "LIVE"
  },
  "connection": {
    "state": "CONNECTED", "last_attempt_utc": "2026-12-23T00:01:30.000000Z",
    "last_success_utc": "2026-12-23T00:01:30.000000Z", "consecutive_failures": 0,
    "last_error": null, "freshness_seconds": 35.0, "freshness_limit_seconds": 90.0,
    "data_mode": "LIVE"
  },
  "observations": {
    "cycles_considered": 7, "cycles_excluded_after_cutoff": 0,
    "accepted_unique": 7, "rejected_total": 0,
    "rejection_reasons": { "endpoint_failed": 0, "stale_source": 0, "duplicate_source_timestamp": 0, "...": 0 },
    "trailing_rejected_cycles": 0, "last_rejection_reason": null,
    "observation_time_field": "cycle_completed_at", "source_timestamp_field": "updatedAt",
    "dedupe_rule": "exact updatedAt; keep earliest (cycle_completed_at, id)",
    "max_source_age_seconds": 90.0, "future_tolerance_seconds": 5.0
  },
  "latest_observation": {
    "observation_time_utc": "2026-12-23T00:01:30.000000Z",
    "source_time_utc": "2026-12-23T00:01:25.000000Z",
    "source_age_seconds": 5.0, "source_endpoint_key": "gold_usd",
    "provenance": "LIVE_SNAPSHOT"
  },
  "warnings": ["SAMPLE-DERIVED OHLC from periodic last-price snapshots (~30 s polled); not exchange or broker OHLC; volume is not available"]
}
```

States: `data_state` is `AVAILABLE`, `NO_VALID_OBSERVATIONS` or `UNAVAILABLE`; `freshness.state` is `LIVE` (age ≤ limit), `STALE` (age > limit) or `UNAVAILABLE`; `connection.state` is `CONNECTED`, `STALE` or `UNAVAILABLE`. `freshness.age_seconds` is measured from the latest accepted observation's source `updatedAt` (`latest_accepted_source_time_utc`), not from `cycle_completed_at`. No raw price is present in status.

### 4.2 `GET`/`HEAD /api/market/candles`

Query parameters:

| Parameter | Required | Rules |
|---|---|---|
| `timeframe` | yes | Exactly one of `5m`, `15m`, `1h`, `4h`, `1D`; tick formats (`25tick`, `500tick`) and all others → 400 |
| `from`, `to` | no | Timezone-aware ISO-8601 (`Z` or offset); filter by candle bucket start: `from <= bucket_start < to`; naive/invalid/`from > to` → 400 |
| `limit` | no | Integer 1–10,000; default 2,000; keeps the most recent observed buckets and sets `truncated: true` when exceeded |

Unknown or repeated parameters → JSON 400. Example request:

```sh
curl -s "http://127.0.0.1:8765/api/market/candles?timeframe=5m"
curl -s "http://127.0.0.1:8765/api/market/candles?timeframe=1h&from=2026-12-22T23:00:00Z&to=2026-12-23T00:00:00Z&limit=500"
```

Example response (abbreviated; synthetic fixture: 4 admitted samples at 00:00:10, 00:01:00, 00:02:00, 00:03:00 UTC with prices 100, 105, 95, 102; cutoff 00:03:00):

```json
{
  "schema_version": "gsi.chart-candles/0.1",
  "ok": true,
  "generated_at_utc": "2026-12-23T00:03:00.000000Z",
  "cutoff_utc": "2026-12-23T00:03:00.000000Z",
  "symbol": "XAUUSD",
  "timeframe": "5m",
  "interval_seconds": 300,
  "provider_id": "gold-api-snapshot-store",
  "source_id": "gold-api.com:price/XAU",
  "source": { "endpoint_key": "gold_usd", "endpoint_url": "https://api.gold-api.com/price/XAU", "expected_currency": "USD", "...": "..." },
  "bar_basis": "periodic_last_price_snapshots",
  "source_class": "sample-derived",
  "is_exchange_ohlc": false,
  "volume_supported": false,
  "disclosure": "SAMPLE-DERIVED OHLC from periodic last-price snapshots (~30 s polled); not exchange or broker OHLC; volume is not available",
  "data_mode": "LIVE",
  "simulated": false,
  "request": { "timeframe": "5m", "from_utc": null, "to_utc": null, "limit": 2000 },
  "storage": { "read_only": true, "sqlite_uri_mode": "ro", "query_only": true, "required_stored_mode": "LIVE", "stored_mode": "LIVE", "mode_source": "meta.mode" },
  "state": "AVAILABLE",
  "range": { "from_utc": "2026-12-23T00:00:00.000000Z", "to_utc": "2026-12-23T00:05:00.000000Z" },
  "candles": [],
  "forming_candle": {
    "symbol": "XAUUSD",
    "timeframe": "5m",
    "bucket_start_utc": "2026-12-23T00:00:00.000000Z",
    "bucket_end_utc": "2026-12-23T00:05:00.000000Z",
    "open": 100.0, "high": 105.0, "low": 95.0, "close": 102.0,
    "volume": null,
    "sample_count": 4, "unique_valid_samples": 4,
    "occupied_slots": 4, "nominal_samples": 10, "coverage_ratio": 0.4,
    "bar_basis": "periodic_last_price_snapshots",
    "source_class": "sample-derived",
    "is_exchange_ohlc": false,
    "is_closed": false, "is_complete": false, "is_forming": true,
    "source_id": "gold-api.com:price/XAU",
    "provenance": "DERIVED_FROM_STORED_POLL_SNAPSHOTS",
    "quality": {
      "flags": ["forming"],
      "sample_count": 4, "unique_valid_samples": 4, "nominal_samples": 10,
      "occupied_slots": 4, "missing_slots": 6, "coverage_ratio": 0.4,
      "sample_to_nominal_ratio": 0.4, "max_gap_seconds": 60.0,
      "start_gap_seconds": 10.0, "end_gap_seconds": 120.0,
      "first_sample_utc": "2026-12-23T00:00:10.000000Z",
      "last_sample_utc": "2026-12-23T00:03:00.000000Z",
      "first_source_time_utc": "2026-12-23T00:00:05.000000Z",
      "last_source_time_utc": "2026-12-23T00:02:55.000000Z",
      "rejected_sample_count": 0, "stale_rejected_count": 0,
      "duplicate_rejected_count": 0, "endpoint_failure_count": 0,
      "other_rejected_count": 0
    }
  },
  "gaps": [],
  "truncated": false,
  "total_observed_buckets_in_range": 1,
  "quality_summary": {
    "observed_buckets": 1, "missing_buckets": 0, "unique_valid_samples": 4,
    "rejected_samples_by_reason": { "stale_source": 0, "future_timestamp": 0, "duplicate_source_timestamp": 0, "endpoint_failed": 0, "...": 0 },
    "nominal_slots": 10, "occupied_slots": 4, "coverage_ratio": 0.4,
    "gap_count": 0, "largest_gap_seconds": 0.0, "max_internal_gap_seconds": 60.0
  },
  "observations": { "cycles_considered": 4, "accepted_unique": 4, "rejected_total": 0, "...": "..." },
  "freshness": { "state": "LIVE", "age_seconds": 5.0, "limit_seconds": 90.0, "latest_accepted_observation_utc": "2026-12-23T00:03:00.000000Z", "latest_accepted_source_time_utc": "2026-12-23T00:02:55.000000Z" },
  "warnings": ["SAMPLE-DERIVED OHLC from periodic last-price snapshots (~30 s polled); not exchange or broker OHLC; volume is not available"]
}
```

Notes on the contract:

- `candles` contains **closed** buckets only, ascending by `bucket_start_utc`. The current bucket at the cutoff is returned separately as `forming_candle` (or `null` when the cutoff bucket has no observations). A closed bucket with missing nominal slots stays in `candles` with `is_complete: false` and flag `incomplete`; it is never hidden.
- `gaps` lists contiguous missing closed-bucket runs inside the effective span: start at the requested `from` bucket boundary when `from` is supplied (unless `limit` truncation removes earlier buckets, then the first returned observed bucket), otherwise the first returned observed bucket; end at the last closed bucket allowed by the cutoff and `to`. An unclosed forming bucket is never reported as missing, so `end_utc` never passes the cutoff: `{start_utc, end_utc, buckets_missing, timeframe}`. Empty buckets never become candles. The returned `range` covers returned observed buckets (including a forming candle) and reported gap buckets; when no observed candles are returned but gaps are reported, `range` is the combined gap extent (first gap `start_utc` to last gap `end_utc`); when neither candles nor gaps are returned, `range` is `null`.
- `range` is `null` only when neither observed candles nor reported gaps exist; an empty bounded window with elapsed closed buckets reports its gap extent as `range`. `state` values: `AVAILABLE`, `NO_DATA_IN_RANGE` (no stored cycles in the window), `NO_VALID_OBSERVATIONS` (stored cycles exist but all were rejected), `UNAVAILABLE` (missing store or no cycles at/before cutoff).
- Simulated mode adds `data_mode: "SIMULATED"`, `simulated: true`, `provenance: "SIMULATED"` on candles, and a `SIMULATED` warning; a simulated store is rejected (503) for live mode and a live store is rejected for simulated mode.

### 4.3 Error responses

| Condition | HTTP | Body |
|---|---|---|
| Missing/unknown/repeated query parameter, unsupported timeframe (e.g. `1m`, `25tick`, `500tick`, `5M`), invalid/naive `from`/`to`, `from > to`, `limit` outside 1–10,000 or non-integer | 400 | `{"ok": false, "error": "<explicit message>", "status": 400}` |
| Stored mode mismatch, missing/malformed `meta.mode`, missing `meta` or `raw_cycles` table, unreadable/non-SQLite database | 503 | `{"ok": false, "error": "<explicit message>", "status": 503, "error_code": "MARKET_DATA_STORAGE_REJECTED"}` |
| Any method other than GET/HEAD (`POST`, `PUT`, `DELETE`, `PATCH`, `OPTIONS`, `TRACE`, `CONNECT`) | 405 | Existing read-only JSON error with `Allow: GET, HEAD` |
| Missing store / empty `raw_cycles` | 200 | Explicit `UNAVAILABLE` payload with warnings and no fabricated data |

---

## 5. Data-quality rules and limitations

### 5.1 Admission (implemented)

Input is read only from stored `raw_cycles` endpoint key `gold_usd` (`https://api.gold-api.com/price/XAU`). A cycle is admitted only when all of these hold:

1. `cycle_completed_at` parses as a timezone-aware ISO-8601 timestamp and is at or before the request cutoff.
2. Endpoint `gold_usd` exists, is an object, and has `ok is True`; its `payload` is a JSON object.
3. `payload.symbol == "XAU"` and `payload.currency == "USD"` (explicit value checks; never inferred from the endpoint key; `cad_per_usd` or any other endpoint is rejected/ignored).
4. `payload.price` is a JSON number (not bool/string), finite and strictly positive.
5. `payload.updatedAt` is a parseable **timezone-aware** ISO-8601 timestamp (naive timestamps rejected).
6. `source_age = cycle_completed_at − updatedAt` satisfies `−5 s <= source_age <= max_source_age_seconds` (default 90 s, matching the active model config's `quality.max_source_age_seconds`; stricter positive config values are honoured). Future beyond 5 s → `future_timestamp`; older than the limit → `stale_source`.

Deduplication: admitted observations are deduplicated by exact source timestamp (`updatedAt`), keeping the earliest by `(cycle_completed_at, id)`; later observations with the same `updatedAt` are rejected as `duplicate_source_timestamp`. Duplicates never inflate OHLC, sample counts or coverage.

Rejection reason codes (all reported in counts; rejected observations never enter OHLC/sample counts/occupied slots/coverage): `invalid_cycle_completed_at`, `invalid_cycle_payload`, `endpoint_missing`, `endpoint_failed`, `payload_not_object`, `symbol_mismatch`, `currency_mismatch`, `invalid_price`, `invalid_updated_at`, `future_timestamp`, `stale_source`, `duplicate_source_timestamp`.

### 5.2 Aggregation (implemented)

- Bucket assignment: UTC-aligned floor of `cycle_completed_at` with intervals 300 s (`5m`), 900 s (`15m`), 3,600 s (`1h`), 14,400 s (`4h`), 86,400 s (`1D`).
- `open` = first admitted sample in chronological availability order; `close` = last; `high` = maximum price; `low` = minimum price.
- `volume` is always `null`. Every candle and series carries `bar_basis: "periodic_last_price_snapshots"`, `source_class: "sample-derived"`, `is_exchange_ohlc: false` and the SAMPLE-DERIVED disclosure.
- `sample_count` = admitted unique observations; `occupied_slots` = distinct 30-second nominal slots containing at least one admitted observation; `nominal_samples` = 10/30/120/480/2,880; `coverage_ratio = occupied_slots / nominal_samples` (bounded 0–1).
- Forming vs completed: a bucket is forming when `bucket_end > cutoff`; forming is never complete. A closed bucket is complete only when `occupied_slots == nominal_samples`. Quality flags are non-hiding: `forming`, `incomplete`, `single_sample`, `sampling_gap` (internal gap > 120 s, the existing `max_gap_seconds` convention).
- Audit timestamps: each candle's `quality` preserves first/last observation availability times (`cycle_completed_at`) and first/last source times (`updatedAt`).
- No interpolation, no forward-fill, no volume fabrication, no empty-bucket candles; gaps are explicit.
- `from`/`to` filter by bucket start (`from <= bucket_start < to`). `limit` keeps the most recent observed buckets in range and marks `truncated: true`.
- Gaps cover missing closed buckets in the effective span: from the requested `from` boundary (unless truncated) or first returned observed bucket, to the last closed bucket allowed by cutoff and `to`; an unclosed forming bucket is never counted as missing.
- `quality_summary.rejected_samples_by_reason` is scoped to the requested `from`/`to` window (same bucket rule as candle filtering); unbounded requests include all cutoff-wide rejections, including cycles with unplaceable timestamps. Per-candle rejected counts are bucket-scoped; `observations.rejection_reasons` remains cutoff-wide.
- Freshness: `age_seconds = max(0, now − latest accepted observation source updatedAt)`; `state` is `LIVE` when `age_seconds <= limit_seconds`, otherwise `STALE`. `latest_accepted_observation_utc` remains the availability time.

### 5.3 Deferred (not implemented; owner decisions)

- `low_coverage` coverage-fraction threshold (proposal only; no candle is hidden or dropped based on coverage).
- Display quality labels (`QUALITY_OK`, `LOW_SAMPLE_COVERAGE`, `GAP_DETECTED`, `FORMING`, `NO_DATA_GAP`) and any UI rendering rule for low-quality candles.
- Caching/performance layer (each request reads the read-only store; implementation is simple and currently untuned; §13 targets remain unmeasured).

### 5.4 Limitations

- Candles are sample-derived from ~30 s last-price snapshots: intraperiod extremes can be missed; open/close are first/last polled snapshots; no volume, bid/ask or tick data.
- Stored history is short: at the last reconciled cutoff (`2026-12-25T15:04:21.576181Z`) there were 0 genuinely complete UTC daily candles and 1 complete 4h bucket. No backfill is permitted.
- If the stored data stops before the request cutoff, missing closed buckets up to the start of the cutoff bucket appear in `gaps`; the unclosed forming bucket is never reported as missing, and `forming_candle` is `null` unless the cutoff bucket has observations; this is intentional (no fabrication) and shows staleness together with `freshness`/`connection`.
- Gaps start at the requested `from` bucket boundary when `from` is supplied and not truncated; otherwise at the first returned observed bucket. Unbounded requests do not describe periods before the first returned observed bucket as gaps. Gap ends never pass the cutoff.
- `rejected_samples_by_reason` in `quality_summary` is scoped to the requested `from`/`to` window; unbounded requests include cutoff-wide rejections (including unplaceable timestamps). Per-bucket rejected counts cover that bucket.

---

## 6. Tests executed and exact results

The implementation was verified on 2026-12-26 and re-verified after the 2026-12-27 audit corrections (Python 3.14.1, Windows, Git Bash; no network used by tests). Counts below include the six regression tests added on 2026-12-27.

| Command | Result |
|---|---|
| `python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short` | **124 passed, 32 subtests passed** (117 before the 2026-12-27 corrections; 123 after the first three fixes) |
| `python -m pytest tests/ -q --tb=short` | **377 passed, 120 subtests passed** (370 before the 2026-12-27 corrections; 376 after the first three fixes); baseline before Phase 1: 253 passed, 88 subtests passed |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 187 tests — OK**; baseline: 174 (unchanged by the corrections; the new tests are pytest functions) |
| `git diff --check` | Clean (before implementation commit and before documentation commit) |
| Scope check (`git status`, `git diff --stat`) | Implementation commit: only 8 code/test files (`gsi/marketdata/*`, `gsi/chart_api.py`, `gsi/server.py`, `tests/test_marketdata.py`, `tests/test_chart_api.py`); documentation commit: spec, ROADMAP, README, REVIEWER_GUIDE, this report only |
| Read-only smoke against local gitignored `runtime/live.sqlite3` (direct provider calls) | SHA-256 and directory entries unchanged before/after `status` + `candles` (`5m`, `1h`, `1D`); status `AVAILABLE`/`STALE` (age stale at current clock), 3,882 unique accepted observations, 18 rejected cycles, 0 cycles after cutoff; 3 closed incomplete 1D candles, `volume: null`, `sample_count: 816`, `coverage_ratio: 0.283333`, `is_complete: false` for 2026-12-23 |

Test coverage mapping to the requirements:

- **Input validation:** valid XAU/USD observation; aware-offset timestamp; wrong symbol/currency/endpoint/`ok`; malformed payloads; missing/malformed/non-positive/NaN/infinite price; invalid/naive timestamps; future beyond 5 s; stale beyond 90 s; stricter source-age override; exact-`updatedAt` duplicates (order-independent, `id` tie-break); invalid `cycle_completed_at`; missing source data.
- **Aggregation:** correct OHLC; UTC boundaries for all five timeframes; boundary samples in the next bucket; all five intervals with nominal sample counts; forming vs completed; complete candle (all nominal slots); empty intervals → gaps without candles; sparse/single-sample; large internal gap flag; no interpolation/forward-fill; null volume; availability-time bucketing; causal cutoff exclusion; duplicate rejection without OHLC/coverage inflation; rejected-observation exclusion and diagnostics; all-rejected state; empty range; `from`/`to` range and `limit` truncation; invalid aggregate parameters; unsupported timeframes.
- **Storage and mode isolation:** LIVE store accepted; read-only hash/entries unchanged; missing DB not created and reported `UNAVAILABLE`; empty store `UNAVAILABLE`; SIMULATED store rejected for live data even when named `live.sqlite3`; LIVE store rejected for simulated mode; LIVE store named `simulated.sqlite3` accepted by live provider (filename never trusted); missing/malformed mode metadata (no meta table, no row, wrong case/whitespace/empty/unknown, duplicate rows) rejected with explicit errors and unchanged hash; missing `raw_cycles` table and non-SQLite file rejected; simulated mode labels and provenance; trailing-rejection diagnostics.
- **API:** valid GET for status and candles; HEAD with no body; invalid timeframe/parameters → JSON 400 (including tick formats, naive timestamps, `from > to`, bad/unbounded limits, unknown/duplicate parameters); empty historical range → `NO_DATA_IN_RANGE`; stale (`STALE`) and unavailable (`UNAVAILABLE`) data; incomplete candles and quality metadata; simulated labels; mismatched stored mode → JSON 503; POST/PUT/DELETE/PATCH/OPTIONS/TRACE/CONNECT → 405 with `Allow: GET, HEAD`; unknown market route → 404; DB state and fetch calls unchanged after GET/HEAD/405 requests.

---

## 7. Known issues and deferred work

- No Phase 2+ work: no chart UI, no chart library, no indicators, no drawing tools, no workspace persistence, no exhaustion ring/classifier, no GSI history panel or five-timeframe summary.
- Owner decisions in `specifications/charting-workspace.md` §16 items 2–9 remain open: chart library choice, exhaustion classifier/thresholds, `low_coverage`/quality-label policy, persistence location, per-timeframe GSI display rules, indicator defaults/computation side, daily boundary, and separate scope approval for each later phase.
- Short accumulated history means 1D/4h candles are mostly incomplete; indicators are not implemented and would require sufficient closed bars when later authorized.
- No server caching for market endpoints; repeated requests re-read the store read-only. Simple and safe at current sizes; performance is unmeasured for large series.
- When the collector is not running, `gaps` reports the closed buckets up to the start of the cutoff bucket as missing and `freshness` reports `STALE`; this is honest staleness reporting, not a defect. An unclosed forming bucket is not counted as missing.
- `quality_summary.rejected_samples_by_reason` is window-scoped to the requested `from`/`to`; per-candle rejection counts are bucket-scoped; `observations.rejection_reasons` is cutoff-wide.
- Three defects raised by the independent audit of `76e8a84` (gap reporting, rejection summary, freshness) were corrected in `96a7958`, and the remaining `range` defect was corrected in `ca2b94f`; see `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`.
- A non-SQLite/garbage file or missing `raw_cycles` table returns 503 rather than `UNAVAILABLE`; only a missing file, empty `raw_cycles` table, or cycles only after the cutoff yield 200 `UNAVAILABLE`.

---

## 8. Confirmation: no excluded functionality implemented

None of the following exists in the Phase 1 changes:

- No chart UI, no frontend JavaScript changes, no TradingView Lightweight Charts or any other chart library, no vendored assets, no CSP/static whitelist changes.
- No indicators (SMA, EMA, MACD, ADX, RSI, Stochastic, ATR, Bollinger Bands) and no indicator endpoints.
- No drawing tools, no workspace persistence, no browser storage, no IndexedDB/localStorage code.
- No overbought/oversold ring, arc, classifier, thresholds or `NOT_CONFIGURED` UI; no legacy 0–40/score-42 use.
- No new GSI sentiment model, no independent timeframe sentiment scores, no five-timeframe summary or GSI history panel, no GSI factor/model/weight/threshold/scoring change, no config change, no engine change, no outcome/evidence/archive change.
- No cTrader API, broker API, broker credentials, OAuth or trading functionality; no `ctrader.py` file.
- No paid data, no key-gated Gold-API endpoint, no additional data provider, no network fetch in the provider or endpoints; collector polling frequency unchanged.
- No schema change, no collector modification, no database initialization/migration/repair/write by the market layer (verified by code and by hash/entry tests and the live-store smoke).
- No historical research package or holdout use; no runtime database, exports, screenshots or archive content committed.

---

## 9. Commit hash and push evidence

**Implementation commit (pushed):**

```text
d739e9f3c8b8d3b69820049864286eb06f383358
feat(charting): add Phase 1 read-only market-data layer and candle API
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   41e76d6..d739e9f  main -> main
```

Local `main` matched the remote baseline `41e76d66f85e17b106b1c17ac06ac9680caddbd1` before the commit (`git fetch origin`; clean tree). The implementation commit was pushed directly to `origin/main` after an inspection of the staged diff (`git diff --cached --check` clean; 8 files, 3,131 insertions, 1 deletion).

The follow-up documentation/report commit (this file, `specifications/charting-workspace.md`, `ROADMAP.md`, `README.md`, `REVIEWER_GUIDE.md`) is pushed to `origin/main` immediately after the implementation commit; `git branch -r --contains d739e9f3c8b8d3b69820049864286eb06f383358` confirms the implementation commit is on `origin/main`. Final remote tip hash and final push output appear in the delivery summary. Working tree clean after delivery.

**Audit-correction commit (pushed 2026-12-27):**

```text
96a7958e7770c7d62fa773e3664ca1866452a53f
fix(charting): correct Phase 1 gap, rejection and freshness calculations
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   76e8a84..96a7958  main -> main
```

**Final range-correction commit (pushed 2026-12-27):**

```text
ca2b94fbf676055429dc8a83dfd69d14110fe6a0
fix(charting): report range from gap buckets when no candles are returned
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   69438a7..ca2b94f  main -> main
```

See `reports/2026-12-27-charting-workspace-phase1-audit-corrections.md`. The follow-up documentation/report commit for the corrections is pushed immediately after; Phase 1 awaits owner acceptance and re-audit.

---

## 10. Scope boundary

**Phase 1 does not authorize Phase 2 or any later phase.** Phase 1 is complete and delivered for owner review and independent adversarial audit. Do not begin Phase 2, chart UI implementation, or any subsequent milestone until the owner gives separate written authorization. **Step 0A remains pending owner review and is NOT approved.** GSI v1.0 and Step 0B remain separate, later approvals.
