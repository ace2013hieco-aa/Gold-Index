# GSI Step 0A — Browser Prototype Methodology

**Status:** provisional research prototype (`PROVISIONAL_RESEARCH_NOT_V1`)
**Configs:** `configs/gsi-free-composite@0.1.0.json` and `configs/gsi-momentum-baseline@0.1.0.json`
**Scope:** Step 0A feasibility only — not GSI v1.0, not a probability, not investment advice.

This document describes the exact rules implemented in `gsi/engine.py`, `gsi/outcomes.py`, `gsi/evidence.py` and `gsi/dashboard.py`. The versioned JSON configs are authoritative for numeric parameters; the engine reads every weight, floor, limit and horizon from them rather than hard-coding them.

---

## 1. What the index is

The Gold Sentiment Index (GSI) is a bounded **directional sentiment reading** on a 0–100 scale:

```
GSI = 50 + 50 × Σ_i ( w_i × F_i )        over active factors i
Σ_i w_i = 1   (for the active factor set)
```

- 50 is neutral; values above 50 lean bullish for gold, below 50 bearish.
- Endpoints 0 and 100 are reachable when every active factor is clipped at −1 or +1 in the same direction.
- GSI is **not** a probability, expected return, confidence score or trade signal.
- Each factor's contribution to the reading is `50 × w_i × F_i` points and is shown explicitly in the UI and exports.

### Active factors — Free-Data Composite (`gsi-free-composite@0.1.0`)

| Factor id | Label | Weight | Direction | Asset | Role |
|---|---|---|---|---|---|
| `gold_momentum` | Gold price momentum | 0.60 | +1 | `gold_usd` | Positive gold returns are bullish. |
| `synthetic_usd` | Synthetic USD basket (inverse) | 0.25 | −1 | `synthetic_usd_index` | USD strength is treated as bearish for gold, so the factor enters with a negative sign. |
| `silver_confirmation` | Silver confirmation | 0.15 | +1 | `silver_usd` | Positive silver returns confirm a precious-metals bid. |

### Independent comparator — Gold Momentum Baseline (`gsi-momentum-baseline@0.1.0`)

| Factor id | Label | Weight | Direction | Asset |
|---|---|---|---|---|
| `gold_momentum` | Gold price momentum | 1.00 | +1 | `gold_usd` |

The baseline uses the identical subfeature definitions, normalization, quality gates and smoothing as the composite's gold sleeve. It answers the question of whether a composite built with a synthetic USD basket and silver adds anything beyond gold's own recent returns.

### Excluded factors (disclosed, never proxied)

These factors are declared in `excluded_factors` in both configs and shown in the dashboard, `/api/sources`, and exports:

| Excluded id | Label | Reason |
|---|---|---|
| `order_flow` | Order flow / liquidity | No verified free source for COMEX aggressor-side flow, depth or volume; not fabricated or proxied by price alone. |
| `treasury_yields_live` | U.S. Treasury yields (live) | Official daily Treasury par yields are context only; no permitted intraday yield feed. |
| `safe_haven` | Safe-haven / equity volatility | No verified free, redistribution-permitted live ES futures or VIX feed; no ETF or proxy substituted. |

Their exclusion means the live composite uses three provisional factors, not a final factor set. No live weight redistribution happens at runtime; the active weights are fixed in the config and already sum to 1.

---

## 2. Subfeatures: returns over three non-overlapping windows

Each factor has three subfeatures. At evaluation instant `t` (the cycle's `cycle_completed_at`), anchors are taken at cutoffs `t`, `t − 5m`, `t − 15m` and `t − 60m`:

| Subfeature id pattern | Window | Return | Internal weight |
|---|---|---|---|
| `*_ret_0_5m` | 0–5m | `P(t) / P(t−5m) − 1` | gold 0.40 / USD 0.40 / silver 0.35 |
| `*_ret_5_15m` | 5–15m | `P(t−5m) / P(t−15m) − 1` | gold 0.35 / USD 0.35 / silver 0.35 |
| `*_ret_15_60m` | 15–60m | `P(t−15m) / P(t−60m) − 1` | gold 0.25 / USD 0.25 / silver 0.30 |

For each asset, the anchor at a cutoff is the most recent stored observation at or before that cutoff, provided its lag is at most `anchor_max_lag_seconds = 90`. Internal weights per factor sum to 1.

For the synthetic USD asset, the observation at each stored cycle is the synthetic USD index computed from the six live Gold-API FX rates in that cycle:

```
USDX = 50.14348112
     × EURUSD^(−0.576) × USDJPY^(0.136) × GBPUSD^(−0.119)
     × USDCAD^(0.091)  × USDSEK^(0.042) × USDCHF^(0.036)
```

where `EURUSD = 1 / eur_per_usd`, `GBPUSD = 1 / gbp_per_usd`, `USDJPY = jpy_per_usd`, `USDCAD = cad_per_usd`, `USDCHF = chf_per_usd`, `USDSEK = sek_per_usd`. The formula follows the official ICE USDX FAQ (`https://www.ice.com/publicdocs/USDX_FAQ.pdf`). The output is always labelled **“Synthetic USD basket — not official ICE DXY.”** No ICE quote is fetched or redistributed.

### Factor aggregation

```
F_factor = Σ_j ( v_j × f_j )          over the factor's three subfeatures
```

where `v_j` is the subfeature's internal weight and `f_j = clip(Z_j / 3, −1, +1)` is its normalized, clipped signal. If **any** subfeature of a factor is missing or rejected, the whole factor is `MISSING` — there is no partial weighting, no renormalization across the remaining subfeatures, and no neutral imputation.

---

## 3. Causal normalization

Each subfeature's raw return `X` is standardized against a historical baseline `B` made only of the **30 most recent valid strictly prior** raw observations of the same subfeature:

- Any coarse session class: the baseline pool is not partitioned by session bucket (`same_session_class = false`), so the 30-sample baseline and warm-up continue across session boundaries; session buckets remain display metadata;
- Within a 60-day lookback window (`lookback_days = 60`);
- Strictly prior to the current observation and timestamp (`strictly_prior = true`);
- Exactly 30 samples are required (`min_baseline_samples = max_baseline_samples = 30`).

```
Z = (X − median(B)) / max(1.4826 × MAD(B), scale_floor)
```

- `MAD(B) = median(|b − median(B)|)`; the consistency constant is 1.4826.
- If `1.4826 × MAD(B)` is below the feature-specific `scale_floor`, the floor is used as the denominator (`zero_mad_fallback = feature_scale_floor`).
- The current observation is excluded from its own baseline. There is no look-ahead: baselines are recomputed from stored prior cycles only.
- When fewer than 30 valid prior samples exist, the subfeature is `MISSING` with reason `insufficient_baseline` (`N valid prior sample(s) across all sessions; 30 required`). If a config sets `same_session_class = true`, the pool is restricted to the current coarse session class and the detail says `same-session` instead.
- Overlapping 30-second samples are serially dependent. The baseline dispersion is a descriptive normalization window, not a confidence interval and not independent statistical evidence.

### Scale floors and sanity limits (decimal returns)

| Subfeature | Scale floor | `sanity_max_abs_return` |
|---|---|---|
| Gold 0–5m | 0.0002 | 0.03 |
| Gold 5–15m | 0.0003 | 0.04 |
| Gold 15–60m | 0.0005 | 0.06 |
| Synthetic USD 0–5m | 0.0001 | 0.02 |
| Synthetic USD 5–15m | 0.00015 | 0.03 |
| Synthetic USD 15–60m | 0.00025 | 0.04 |
| Silver 0–5m | 0.0004 | 0.05 |
| Silver 5–15m | 0.0005 | 0.07 |
| Silver 15–60m | 0.0008 | 0.10 |

A raw return with `|X|` above its sanity limit is rejected as `sanity_threshold_exceeded`, which makes the subfeature — and therefore its factor and the model score — missing/suppressed rather than clipped as a signal.

### Signal clipping

```
f = clip(Z / 3, −1, +1)
F_i = direction_i × Σ_j ( v_j × f_j )
Z_over_clip = Z / 3    (raw standardized value before clipping)
```

Both `z`, `z_over_clip`, `f` and the factor's `F` are exported so clipping is visible. Note that each subfeature clips individually before the factor sum; the factor sum therefore stays within [−1, +1], and the factor's `F` is not clipped again.

---

## 4. Quality gates and suppression

All limits are read from each config's `quality` block:

| Check | Limit | Applies to |
|---|---|---|
| `max_source_age_seconds` | 90 s | Every required endpoint, and the maximum across the model's full required endpoint set; measured between source timestamp and cycle evaluation instant |
| future timestamp | 5 s skew tolerance | Source endpoint/anchor timestamps, raw cycles and snapshots later than the evaluation clock by more than 5 s are rejected as future-dated (never admitted with negative age) |
| `max_cross_endpoint_skew_seconds` | 5 s | (a) per endpoint: newest − oldest source timestamp inside one cycle; (b) across the full required endpoint set of the model |
| `anchor_max_lag_seconds` | 90 s | Each anchor used by a return window (cutoff − observation timestamp) |
| `max_gap_seconds` | 120 s | Consecutive stored observations between the oldest and newest anchors inside a return window |

The composite's required endpoint set is all eight polled endpoints (`gold_usd`, `silver_usd`, `eur_per_usd`, `gbp_per_usd`, `jpy_per_usd`, `cad_per_usd`, `chf_per_usd`, `sek_per_usd`). The baseline's required endpoint set is `gold_usd` only. Every endpoint's payload must be finite and positive; FX rates must be usable in the USDX formula.

Reasons recorded (each snapshot carries a `suppression_reasons` list with codes, human details, asset/factor id where applicable):

- Endpoint/quality codes: `missing_endpoint`, `endpoint_error`, `invalid_payload`, `stale_source`, `source_skew`, `required_set_skew_exceeded`, `required_set_stale_source`, `future_source_timestamp`.
- Anchor/return codes: `anchor_unavailable`, `anchor_stale_source`, `anchor_source_skew`, `anchor_future_source_timestamp`, `anchor_order_invalid`, `gap_exceeded`, `non_finite_return`, `sanity_threshold_exceeded`.
- Baseline codes: `insufficient_baseline`.

**Suppression policy**

- If any required factor is missing (after no-substitution aggregation), the **entire model score** for that cycle is suppressed: `raw_gsi = null`, `smoothed_gsi = null`, `evaluated = false`, `evaluation_status = SUPPRESSED`.
- Suppressed scores never update the smoothing state and never enter outcome/evidence statistics.
- No neutral imputation, no forward-fill, no carry-forward of a stale score as live, no automatic live weight redistribution.
- A model can be suppressed while the other model scores (e.g. a silver or FX endpoint failure suppresses the composite but not the gold-only baseline).

---

## 5. Smoothing

Raw GSI is smoothed with an irregular-interval exponential moving average:

```
alpha = 1 − 2^(−Δt / H)
smoothed_t = alpha × raw_t + (1 − alpha) × smoothed_prev
```

- Half-life `H = 5 minutes`.
- `Δt` is the actual elapsed time in minutes between the current snapshot's `as_of` and the previous valid smoothed snapshot.
- The first valid score sets `smoothed = raw`.
- If the gap since the last valid smoothed observation exceeds 15 minutes, smoothing resets to `smoothed = raw`. Session-class transitions are not data gaps and do not reset smoothing while observations continue.
- Suppressed snapshots do not update the smoothing state; when scoring resumes, the elapsed time is measured from the last valid smoothed observation.
- Raw and smoothed values are always displayed and exported separately; the UI and evidence use `smoothed_gsi` for directional/evidence classification, and chart/table overlays expose raw GSI.

---

## 6. Session classes

Session labels use a custom U.S. Eastern time conversion with U.S. DST rules (second Sunday in March to first Sunday in November); no tz database is required. Buckets are coarse time-of-day labels, **not** an exchange calendar and not holiday-aware:

| Session | Local Eastern window (weekdays) | Low-liquidity flag |
|---|---|---|
| `overlap` | 08:00–12:00 | No |
| `new_york` | 12:00–17:00 | No |
| `london` | 03:00–08:00 | No |
| `asia` | 19:00–03:00 | Yes |
| `off_hours` | 17:00–19:00 | Yes |
| `closed` | Friday 17:00 – Sunday 17:00 | Yes |

Low-liquidity flags are disclosed alongside every snapshot. Session buckets are metadata/display labels and do not reset the baseline or smoothing state (active configs use `same_session_class = false`). There is no COMEX maintenance-break handling beyond the weekend close.

---

## 7. Forward outcomes

For every evaluated snapshot, three forward horizons are tracked from the config's `evidence` block: **15, 30 and 60 minutes**.

- **Entry:** the snapshot's cycle gold price (`gold_usd` value at that cycle).
- **Target:** `as_of + horizon`.
- **Resolution rule:** the forward price is the **first stored future gold observation with timestamp at or after the target** within the tolerance window `[target, target + 90 s]`. Observations before the target are never used; there is no interpolation or look-ahead.
- **Forward return:** simple return `exit / entry − 1`.
- **Outcome direction:** `UP` if return > 0, `DOWN` if < 0, `FLAT` if exactly 0.
- **Prediction direction:** from `smoothed_gsi`: `> 50` BULLISH, `< 50` BEARISH, `= 50` NEUTRAL. NEUTRAL predictions and FLAT outcomes are excluded from directional agreement (`directional_hit = null`).
- **States:** `PENDING` (target not yet reached, or inside the tolerance grace period awaiting a tick), `RESOLVED`, `UNRESOLVED` (grace period ended without a qualifying tick). Resolution is idempotent and `RESOLVED` rows are frozen. An `UNRESOLVED` row can only become resolved if a qualifying stored observation is later imported (backfill within the tolerance window).
- **Strict forward-only rule:** outcomes are stored only for gold observations that exist at or after the target; nothing is computed before the horizon actually elapses.
- **Future-data rejection:** raw cycles and snapshots timestamped later than the evaluation clock by more than the 5-second skew tolerance are ignored by `normalize_cycles`, `evaluate_all`, `resolve_outcomes`, `compute_evidence`, dashboard/history building and snapshot detail. A snapshot exactly at the tolerance boundary is admitted; anything beyond it is excluded, never treated as current or as a resolving tick.

---

## 8. Evidence and ablation (exploratory only)

Evidence is computed from scored snapshots and their resolved 15/30/60-minute outcomes. It is descriptive, single-session, tiny-N and non-independent; no significance or predictive claim is made. Snapshots timestamped in the future beyond the 5-second skew tolerance relative to the evaluation clock are excluded from both the horizon statistics and the offline ablation.

Per model and per horizon, `/api/evidence` and `evidence.json` include:

- `scored_n`, `resolved_n`, `pending_n`, `unresolved_n` (with `scored_n = resolved_n + pending_n + unresolved_n` where outcome rows exist);
- `directional_n`, `directional_hits`, `directional_misses`, `directional_agreement`;
- **Spearman rank correlation** between smoothed GSI and forward returns, computed with average ranks in pure Python. It returns `null` with a reason when fewer than 3 resolved observations or when either series is constant;
- **Score-bucket diagnostics** using fixed smoothed-GSI buckets: `<45`, `45–<50`, `50–<55`, `≥55`, with count, mean forward return and hit rate where defined.

### Leave-one-factor-out ablation (offline research only)

`ablation` in `/api/evidence` recomputes scores offline for the composite with one factor omitted at a time, renormalizing the remaining active weights to sum to 1:

- omit `gold_momentum` → remaining weight sum 0.40;
- omit `synthetic_usd` → 0.75;
- omit `silver_confirmation` → 0.85.

This is a research diagnostic only. It never changes the live composite's weights, config, or displayed live score; it is labelled `offline_research_only: true` and `live_weights_renormalized: false`.

---

## 9. Provenance and data modes

Six status labels are used consistently across API, dashboard and exports:

| Label | Meaning |
|---|---|
| `LIVE` | Real Gold-API observation currently passing quality checks and fresh (within limits). |
| `DELAYED` | Real data that updates less frequently than intraday (e.g. ECB daily reference rates via Frankfurter). |
| `HISTORICAL` | Official data for a prior date/period (e.g. Treasury daily yield curve; accumulated stored snapshots in history rows). |
| `STALE` | Real data present but older than freshness limits (or cached context whose refresh failed, or expired cached context on a read-only GET). |
| `UNAVAILABLE` | No verified source available; never fabricated or substituted (BLS calendar, order flow, live yields, ES/VIX); on a read-only GET, no cached context is available. |
| `SIMULATED` | Synthetic fixture for software demonstration only; never real market observations. |

**Mode isolation**

- Live data live in `runtime/live.sqlite3`; simulated data live in `runtime/simulated.sqlite3`.
- `db.connect(path, mode)` enforces a stored `meta.mode` label. Opening a database in the wrong mode raises `ModeMismatchError` and refuses to proceed.
- The live app is the default. Simulated mode is available only with the explicit `--simulated` flag; the live server can never fall back to simulated data.
- Simulated mode shows a persistent, non-dismissible banner and `SIMULATED` badges throughout the UI, and writes only to `exports/simulated/`.
- Exports and history rows carry `mode`, `simulated`, `provenance` and `data_mode` fields. Simulated exports include a `SIMULATED DATA` warning in JSON, Markdown and CSV-adjacent metadata.
- `import-raw` rejects any cycle labelled simulated (top-level or endpoint payload) from entering the live store.

---

## 10. Data sources (summary)

| Source | Status | In score? | Notes |
|---|---|---|---|
| Gold-API.com public endpoints | LIVE | Yes (8 endpoints) | Free, no key, ~30 s updates; aggregator of unnamed upstream providers; not exchange-level. |
| ICE USDX FAQ formula | HISTORICAL (attribution) | Yes (formula only) | Synthetic USD basket, always labelled not official ICE DXY. |
| U.S. Treasury daily par yield curve | HISTORICAL | No | Official daily CSV, prior business day, context only. |
| Frankfurter (ECB daily reference rates) | DELAYED | No | Daily reference cross-check, context only. |
| Federal Reserve FOMC calendar | SCHEDULED | No | Date-level official meetings, context only. |
| U.S. BEA release schedule JSON | SCHEDULED | No | Official statistical release dates, context only. |
| BLS CPI/NFP calendar | UNAVAILABLE | No | HTTP 403 encountered; access controls not bypassed; no dates invented. |
| COMEX order flow, live Treasury yields, live ES/VIX | UNAVAILABLE | No (excluded) | No verified free permitted source; not proxied. |

Rejected sources and further detail are in `data-sources/source-register.md` and `gsi/context.py` (`SOURCE_REGISTER`).

---

## 11. API and export surface

Read-only JSON API on `http://127.0.0.1:8765` (default):

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness, mode, DB counts, configs. |
| `GET /api/dashboard` | Headline score, both models, latest snapshot detail, series, market tape, context, alerts, disclaimers. |
| `GET /api/history?model=&status=&session=&page=&page_size=` | Paginated observation browser rows (newest first; `page_size` ≤ 200). Outcomes embedded per horizon. |
| `GET /api/snapshot?cycle_id=&config_id=` | Full snapshot detail: factors, subfeatures with anchors/baselines, quality, smoothing, outcomes list. |
| `GET /api/evidence` | Exploratory forward-outcome evidence, buckets and offline ablation. |
| `GET /api/export?dataset=history\|latest\|evidence\|context&format=csv\|json` | Download exports; CSV only for `history`. |
| `GET /api/context` | Context-only data (Treasury, Frankfurter, FOMC/BEA events) from cache with cache metadata, reported as `OK`/`STALE`/`UNAVAILABLE`. `?refresh=1` is rejected with JSON `400`; GET never fetches or writes. |
| `GET /api/sources` | Source register, excluded factors, limitations. |
| `GET /api/config` | Public (stripped) model configs and SHA-256 hashes. |
| `GET /api/meta` | App metadata and status-label definitions. |
| `GET /api/archive/dates` | Read-only list of archived UTC day folders, lifecycle status, integrity and record counts. |
| `GET /api/archive/day?date=YYYY-MM-DD` | Read-only archived day: manifest, snapshots, gold/GSI series, suppression/gaps, source health, factor summary; `include_raw=1` / `include_factors=1&config_id=&cycle_id=` add raw/factor detail. |
| `GET /api/archive/compare?a=&b=&model_a=&model_b=` | Read-only matched-observation comparison (exact `as_of` same day; exact UTC time-of-day across days; optional `session_a`/`session_b`). |
| `GET /api/archive/export?date=&format=json\|csv\|zip` | Read-only export of the archived day from archive files (ZIP contains all eight archive files). |

Only read-only `GET`/`HEAD` are supported. Every GET/HEAD route is side-effect free: it never calls context fetchers, writes cache entries, resolves or updates outcomes, or commits state. Context cache refreshes occur only through explicit local write paths (`collect`, `rebuild`, `export`, CLI/collector). Unsupported methods return JSON `405` with `Allow: GET, HEAD`, including `POST`/`PUT`/`DELETE`/`PATCH`/`OPTIONS`/`TRACE`/`CONNECT`. `GET /api/context?refresh=1` (or `true`/`yes`/`on`) returns JSON `400` explaining that refresh is unsupported on the read-only API. Unknown API routes return JSON `404`; redirects also carry security headers. Responses suppress Python version disclosure (`Server: GSI-Step0A/0.1.0`). Snapshots and API payloads strip internal storage keys (leading underscore). CSV exports neutralize spreadsheet-formula-like string values by prefixing `'` when a string starts with `=`, `+`, `-`, `@`, tab or CR, while numeric and boolean fields remain machine-readable.

The archive routes read daily archive files only. They never open SQLite, run the collector, resolve outcomes or write state.

File exports (`python run.py export [--simulated]`) write eight files into `exports/live/` or `exports/simulated/`: `gsi_history.csv` (37 columns), `gsi_history.json`, `gsi_latest_dashboard.json`, `gsi_latest_snapshots.json`, `evidence.json`, `evidence_summary.md`, `context_snapshot.json`, `export_manifest.json` (byte counts and SHA-256 for each file).

---

## 12. Versioning and reproducibility

- Every scored snapshot stores its config's `config_id` and `config_sha256`; changing a config invalidates and clears stored outcomes for that config on rebuild so evidence is never silently mixed across rules. With an unchanged config hash, newly appended snapshots preserve existing outcomes; if a rebuild changes or removes a previously stored snapshot, outcomes for only those changed/removed cycles are invalidated.
- `python run.py rebuild [--simulated]` recomputes all snapshots and outcomes deterministically from raw stored cycles and assigns its own rebuild run identifier (`run_id`, stored in SQLite meta `last_rebuild_run_id`). Original raw observations are never overwritten, and finalized daily archives are never overwritten by a rebuild: changed canonical content becomes an audited revision folder.
- Raw poll cycles are stored verbatim (deduplicated by canonical payload hash) with source timestamps; `import-raw` and `collect` are idempotent.
- Simulation is deterministic for a given `(seed, minutes, end)` and isolated to the simulated store.

---

## 13. Honest limitations

- Step 0A feasibility prototype only; Step 0A was owner-approved on 2026-12-27 as a completed feasibility prototype. This is not approval of GSI v1.0, Step 0B or any production or advisory use.
- Live intraday history begins only at the start of this run; no pre-run minute history was seeded (Gold-API `/history` and `/ohlc` require an API key — the free plan includes 10 requests/hour shared between them and Premium is unlimited — and no key was requested or bypassed; see `https://gold-api.com/faqs` and `https://gold-api.com/pricing`, accessed 2026-12-26).
- Sample sizes are tiny, single-session and serially dependent; evidence is exploratory with no statistical power claims.
- Gold-API is an aggregator with ~30 s updates and unnamed upstream providers; it is not exchange-level or consolidated-tape data.
- Factor set is provisional and missing order flow, live yields and safe-haven inputs.
- Treasury, Frankfurter and calendar data are context only and excluded from the score; BLS dates are unavailable.
- Session buckets are coarse, holiday-unaware time-of-day labels.
- The synthetic USD basket is not official ICE DXY.

---

## 14. Permanent daily research archive

Every UTC day with collected data is exported from committed SQLite records into a self-contained folder:

- LIVE: `data/daily/YYYY-MM-DD/`; SIMULATED: `data/simulated/daily/YYYY-MM-DD/` (isolated trees, audit logs and revisions).
- Files: `manifest.json`, `raw_market_data.jsonl`, `factor_observations.jsonl`, `gsi_snapshots.jsonl`, `forward_outcomes.jsonl`, `source_health.jsonl`, `configuration.json`, `checksums.sha256`.
- Records keep stable IDs (`raw:<cycle>:<endpoint>`, `health:<cycle>:<endpoint>`, `factor:<cfg>:<cycle>:<factor>`, `snapshot:<cfg>:<cycle>`, `outcome:<cfg>:<cycle>:<horizon>`), original source and receipt timestamps, data-mode/provenance labels, suppression reasons and archived model configuration (`config_id`, `config_sha256`, `model_version`).
- Export is deterministic and idempotent (JSONL sorted by record ID, atomic writes, progress checkpoints in SQLite meta `archive_checkpoint:<date>`, no duplicates on retry).
- Lifecycle: `OPEN` (current UTC day) → `PROVISIONAL` (day ended, some outcomes `PENDING`) → `FINALIZED` (all eligible outcomes `RESOLVED` or `UNRESOLVED`), or `INTEGRITY_ERROR`. Finalization is allowed only at/after next UTC midnight + max horizon (60 min) + tolerance (90 s) + 1 s. Missing future ticks are never invented.
- Forward outcomes belong to the snapshot's UTC date; `crosses_midnight` flags targets on the next UTC date.
- Finalized archives are immutable. Changed canonical content (late data or a rebuild) writes a separate `_revisions/<date>/<revision-id>/` folder (`REVISION`, `calculation_provenance: "RECALCULATED_REVISION"`) and an audit entry `revision_recorded`; the original folder and its checksums remain untouched. Damaged `OPEN`/`PROVISIONAL` folders are repaired from SQLite (`recovered_after_interruption`). Damaged/protected folders report `INTEGRITY_ERROR` and require explicit, audited `archive --regenerate --date` (`regenerated`). Audit log: `<archive_base>/_audit/audit.jsonl`.
- Archives are never deleted automatically and are independent of `exports/` and backup retention. Old configuration versions stay frozen in each day's `configuration.json` and record hashes; changing current weights never edits old archives.
- Full schema, integrity checks and restore steps on another machine: `specifications/daily-research-archive.md`.

---

## 15. Historical archive views and comparisons

- Dashboard section **Historical archive** is read-only and reads only archive files through `/api/archive/*`. It never recalculates old scores with current model parameters; every reading shows the original archived configuration and provenance.
- It supports Today/Yesterday/any archived date, historical GSI and gold price history, factor contributions (including suppressed cycles with `MISSING` values), 15/30/60-minute outcomes, data gaps and suppressed reasons, source health, and CSV/JSON/ZIP day export.
- Comparisons support two days, intraday session filters, composite vs momentum-only model, and different model configuration versions. Only matched observations are compared: exact `as_of` within a day, exact UTC time-of-day across days; disjoint sessions give 0 matched observations. No interpolation or filling of `PENDING`/`UNRESOLVED` outcomes. Results show both configuration versions/hashes and matched/comparable counts.
- If an archive fails verification, the UI/API shows an integrity warning/error and does not serve the damaged data as valid.
- Controls, API payloads and screenshots: `specifications/historical-dashboard.md`.
