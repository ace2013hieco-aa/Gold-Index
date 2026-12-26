# GSI Roadmap

**Current stage:** Step 0A — GSI Browser-Based Intraday Feasibility Prototype
**Status date:** 2026-12-26
**Status:** Step 0A deliverables implemented and verified for feasibility demonstration, including the permanent daily research archive (2026-12-25) and the 2026-12-26 audit corrections; **pending owner review — Step 0A is NOT approved and no approval for GSI v1.0 or any work beyond Step 0A has been granted.** Nothing below the "Step 0A" section is authorized or started.

Guiding rules for every stage: free, access-respecting data sources only; no bypassing access controls; no paid feeds, broker credentials, OAuth or order execution unless explicitly authorized in a later scope; explicit provenance labels and disclosures; simulated data isolated and labelled; no look-ahead or neutral imputation; no predictive claim from tiny samples.

---

## Step 0A — Browser-based intraday feasibility prototype (current)

**Question:** can a browser-based intraday GSI be built and run from free, permissible data sources with transparent, causal methodology and honest handling of warm-up, missing data, staleness and evidence?

**Status: deliverables implemented and audited; PENDING OWNER REVIEW — NOT APPROVED (provisional research; not GSI v1.0).**

| Deliverable | Status | Where / verification |
|---|---|---|
| Versioned configs: Free-Data Composite and independent Gold Momentum Baseline | Done | `configs/gsi-free-composite@0.1.0.json`, `configs/gsi-momentum-baseline@0.1.0.json` (validated hashes pinned in methodology/README) |
| Live 30-second collector for 8 no-key Gold-API endpoints | Done | `gsi/collector.py`, `gsi/providers.py`; live store accumulating in `runtime/live.sqlite3`; poll log shows 8/8 endpoints and 30s cadence |
| Causal engine: 3 non-overlapping windows, 30-sample rolling baselines pooled across sessions, median/MAD normalization + floors, clipping, contributions, quality gates, suppression, irregular EMA smoothing | Done | `gsi/engine.py`; covered by `tests/test_engine.py` |
| Forward outcomes: 15/30/60m simple returns, target+tolerance resolution, PENDING/RESOLVED/UNRESOLVED, frozen resolved rows, no look-ahead | Done | `gsi/outcomes.py`; `tests/test_outcomes_evidence.py` |
| Exploratory evidence: counts, directional agreement, Spearman (average ranks), fixed score buckets, offline leave-one-factor-out ablation | Done | `gsi/evidence.py`; `/api/evidence`, `evidence.json`; live evidence markdown in `reports/` and `exports/live/` |
| Browser dashboard: Overview, Factor breakdown, Market & context, History/Observation browser, Historical archive (read-only), Evidence, Methodology, CSV/JSON export | Done | `web/`; headless-Chrome smoke/chart/archive checks and screenshots (`screenshots/live-*.png`, `screenshots/sim-*.png`, `screenshots/*-archive*.png`) |
| **Permanent daily research archive** (UTC day folders, automatic writes, lifecycle, checksums, revisions/audit, regeneration, historical navigation and matched comparisons) | Done 2026-12-25 | `gsi/archive.py`, collector/simulate/CLI/server integration, `web/` `#archive`, `tests/test_archive.py` (15 tests), sample archive `data/sample/daily/2026-12-23/`, docs `specifications/daily-research-archive.md` and `specifications/historical-dashboard.md`, report `reports/2026-12-25-daily-research-archive.md` |
| Provenance/status labels and disclosures (`LIVE`, `DELAYED`, `HISTORICAL`, `STALE`, `UNAVAILABLE`, `SIMULATED`, `SCHEDULED` for calendar) | Done | Dashboard, API payloads, exports, methodology, source register |
| Mode isolation: live vs simulated stores/exports, persistent simulated banner, no live fallback to simulated, simulated import rejected | Done | `gsi/db.py`, `gsi/simulate.py`, `gsi/cli.py`, `tests/test_db.py`, `tests/test_server.py` |
| Deterministic, clearly labelled simulated fixture + isolated exports | Done | 600 cycles / 1,200 snapshots / 900 evaluated; `exports/simulated/` (pinned seed 20261223, end 2026-12-23T21:00:00Z) |
| Real-data live exports + SHA-256 manifest | Done | `exports/live/` (see dated report for counts/hashes) |
| Source register with context-only, excluded and rejected sources | Done | `data-sources/source-register.md`; `/api/sources` |
| Methodology specification | Done | `specifications/GSI-browser-prototype-methodology.md` |
| Tests and QA | Done, passing | `python -m pytest tests/ -q --tb=short`: **253 passed, 88 subtests passed**; `python -m unittest discover -s tests -t . -p 'test_*.py'`: **Ran 174 tests, OK**; includes archive, timestamp-alignment, block-bootstrap, provenance-manifest, parse_ts and 54 read-only live-inventory tests (`tests/test_live_inventory.py`, including stored `meta.mode == LIVE` isolation); see `reports/2026-12-26-step0a-audit-corrections.md`, `reports/2026-12-26-charting-workspace-design-audit-corrections.md` and `reports/2026-12-26-charting-workspace-live-inventory-mode-isolation-correction.md` |
| Setup docs, launchers, Docker wrapper, dated report | Done | `README.md`, `start.bat`, `start.sh`, `Dockerfile`, `reports/2026-12-24-gsi-step0a-feasibility-report.md`, `reports/2026-12-26-step0a-audit-corrections.md` |
| Git repository and remote | `origin` configured (`https://github.com/ace2013hieco-aa/Gold-Index.git`, branch `main`); prior commits through `caa2334`, 2026-12-26 correction commit and charting-workspace design commit `4b60240` pushed; 2026-12-26 charting-design audit-correction commit recorded in the delivery summary and `git log -1`; no credentials or broker access stored |

**Known Step 0A constraints / accepted gaps (documented, not hidden):**
- Live minute history is accumulated by polling only (Gold-API `/history` and `/ohlc` require an API key; free plan 10 requests/hour shared between them, Premium unlimited, not bypassed; project avoids key-gated endpoints unless separately authorized); ~75 minutes of initial warm-up before scores appear. Baselines are pooled across sessions, so session transitions do not reset warm-up.
- Active composite has three provisional factors (gold momentum 60%, synthetic USD 25%, silver 15%). Order flow, live Treasury yields and live safe-haven/VIX are excluded and disclosed due to lack of verified free sources.
- Synthetic USD basket follows the official ICE USDX formula but is **not official ICE DXY**.
- BLS CPI/NFP calendar returns HTTP 403 at discovery; not bypassed; disclosed as `UNAVAILABLE`.
- Evidence is a short, serially dependent, non-independent sample. Current evidence-generation schema emits no Wilson `ci95` columns; exploratory block-bootstrap intervals with explicit block-length sensitivity and dependence assumptions are reported instead. No significance or predictive validity is claimed.
- Historical research replay outputs under `gold-history-analysis/out/` predate the MAJOR 7 effective-availability timing correction and are retained as legacy/unvalidated; the original CSV is absent, so they were not recomputed or replaced with fabricated evidence.
- Sessions are coarse, DST-aware time buckets, not an exchange calendar or holiday-aware schedule; research replay classification uses effective availability times (bucket start + 30 s).
- Docker 29.10.2 is available in the current environment. Committed scripts verify SIMULATED archive persistence across container recreation (identical manifest/checksum hashes) and image exclusion of generated daily archive trees. A controlled LIVE-mode attempt with the approved free Gold-API.com collector captured `0/8` endpoints inside the container because outbound TLS handshakes timed out (host HTTPS succeeded); valid real live-observation persistence in Docker therefore remains **unverified**.
- Daily archives are local evidence files: generated trees under `data/daily/` (live) and `data/simulated/daily/` (simulated) are gitignored and must be copied explicitly to move full history to another machine. The committed `data/sample/daily/2026-12-23/` is a SIMULATED format example only. Archives are never deleted automatically; backup retention stays separate from the archive.

---

## Owner-requested future scope — Integrated candlestick charting workspace (design proposal only; NOT approved; NOT started)

**Status:** Design proposal delivered 2026-12-26 and corrected by the dated 2026-12-26 audit-correction pass (on top of design commit `4b60240`). **NOT approved. NOT started.** This entry records scope/design only; Step 0A remains pending owner review and NOT approved, and no implementation phase is authorized.

| Item | Status | Where |
|---|---|---|
| Technical design proposal: XAUUSD candlestick workspace (exactly 5m/15m/1h/4h/1D; no tick charts), provider abstraction (Gold-API snapshot adapter now; future cTrader adapter design-only, never connected), audit-corrected candle admission/currency/freshness/dedupe/coverage/quality rules, standard indicators (SMA/EMA/MACD/ADX/RSI/Stochastic/ATR/Bollinger), 4 drawing tools shared across timeframes, versioned workspace persistence, independent exhaustion ring on the existing GSI gauge, GSI history panel downsampled from global GSI, five-timeframe summary honestly labelled as views of one global reading (model identity/timestamp/horizons; no timeframe-specific claim, no aggregate), separate future multi-timeframe methodology requirement, security/performance/testing/phased plan, primary-source references | Design proposal + 2026-12-26 audit corrections — pending owner review | `specifications/charting-workspace.md`; dated report `reports/2026-12-26-charting-workspace-design.md`; audit report `reports/2026-12-26-charting-workspace-design-audit-corrections.md` |
| Read-only aggregate live-inventory helper and tests | Added (documentation/tooling audit support only; no app implementation); later 2026-12-26 safety correction requires the database's own stored `meta.mode == LIVE` (filename never trusted; `SIMULATED`/missing/unknown/malformed rejected) | `tools/live_inventory.py`, `tests/test_live_inventory.py` (54 tests), usage in `README.md`, specification §4/§2.6 and mode-isolation correction report |

Key findings recorded by the proposal (2026-12-26 audit-corrected):
- The current Gold-API collector supplies periodic last-price snapshots (~30 s polled) only. It does **not** supply genuine OHLC, volume, bid/ask or tick data. Candles would be **sample-derived** and must be labelled as such. The chart input is only endpoint key `gold_usd` = `https://api.gold-api.com/price/XAU`, with payload `symbol == "XAU"` and `currency == "USD"` validated explicitly; the inspected `"currency":"CAD"` example belongs to `cad_per_usd` (`/price/XAU/CAD`), not chart input. Failed/stale/invalid/future/duplicate samples are excluded from OHLC/coverage and disclosed only as metadata; `cycle_completed_at` is availability time; no forward-fill/interpolation/volume fabrication.
- Reconciled historical availability from local read-only `runtime/live.sqlite3` at cutoff `2026-12-25T15:04:21.576181Z`: 3,900 cycles; elapsed 165,127.656256 s = 1.9112 days; 3 UTC dates touched; 3,882 unique admitted observations; 18 rejected cycles (all `endpoint_failed`); 9 cycle gaps >120 s and 11 accepted-observation gaps >120 s; estimated usable-data time at ≤120 s = 33.234434 h (72.4554% of accepted span). Buckets observed: 5m 409/complete 331, 15m 141/90, 1h 37/14, 4h 10/1, 1D 3/**0** (2 closed-but-incomplete, 1 forming; **0 genuinely complete UTC daily candles**). No backfill is permitted.
- Five-timeframe summary/GSI panel entries are downsampled views of the same stored global GSI observation, labelled with actual model identity/version, original observation timestamp and existing model calculation horizons (15/30/60 m); the engine does **not** produce independently validated 5m/15m/1h/4h/daily GSI models and the UI must never label global observations as timeframe-specific sentiment. Genuine timeframe-specific models are a separate unapproved future methodology/scope requiring separate data/testing/validation approval.
- Recommended library: locally vendored TradingView Lightweight Charts v5 (evaluated v5.4.0; Apache-2.0 with required TradingView NOTICE attribution notice/link) with own pure-Python indicators and own time/price drawing model. KLineChart (evaluated v10.1.1, Apache-2.0) is the main alternative; TradingView Advanced Charts is rejected (official docs state not redistributable and prohibited in public repositories); custom Canvas is the fallback. Provider and library claims link to primary sources accessed 2026-12-26 in specification §19.
- Gold-API `/history` and `/ohlc` require an API key; the free plan includes 10 requests/hour shared between the history API and OHLC endpoint, while Premium ($10/month) offers unlimited history/OHLC and minute/hour aggregations. The project avoids key-gated endpoints unless the owner separately authorizes them (do not describe history/OHLC as exclusively paid).
- Exhaustion overbought/oversold classification must be price-only and independent of the GSI score; method and thresholds are unapproved. The legacy 0–40 bucket and score-42 observation are not used.
- No server write path is proposed for the initial workspace: persistence would be browser-local, versioned and mode-isolated, with export/import. Server-side persistence requires separate approval.

**Nothing in this scope is approved, promised or started.** Implementation requires the owner's explicit written decision on the open items in §16 of the specification and a separate bounded scope approval.

---

## Exit gates before any further GSI work

No Step 0B, factor expansion, weight finalization or v1.0 approval should occur until the owner explicitly reviews Step 0A outputs and signs off on each gate below (proposed; not yet approved):

1. **Methodology sign-off:** confirm factor set, weights, windows, normalization/floor/quality parameters, smoothing and session definitions in the v0.1.0 configs — or direct a new versioned config.
2. **Live sample adequacy:** decide whether the accumulated live window is long enough or whether a longer multi-session accumulation (no look-ahead, still polling-only unless a permissible source is explicitly approved) is required before interpreting evidence.
3. **Source/terms review:** confirm continued Gold-API.com availability, rate limits and redistribution posture; resolve or formally accept the BLS calendar and excluded-factor gaps; no paid/keyed/broker source is introduced without explicit approval.
4. **Evidence review:** inspect the exploratory tables and offline ablation with explicit acceptance that they are descriptive only and cannot validate predictive skill; define what a legitimate out-of-sample evaluation would require (separate scope).
5. **Operational review:** persistence/backup of live SQLite state, host binding/exposure, deployment target (local vs container vs server), migration/versioning policy for schema and configs.
6. **Scope approval for next stage:** written approval of a bounded next deliverable and explicit non-goals (GSI v1.0 approval is a separate, later gate; trading/execution is out of scope).

---

## Explicitly deferred / not authorized beyond Step 0A

Listed for clarity; **none of these is approved, promised or started**:

- **Factor expansion / replacement:** COMEX order flow, intraday Treasury yields, live ES/VIX or any other factor requiring a paid, keyed, broker or unverified source; proxy substitution is not planned.
- **Model promotion / GSI v1.0:** final weight selection, factor-set approval, calibration or public release as a production index; any claim of predictive validity.
- **Historical warm-start / backtesting:** obtaining minute history from Gold-API or another provider (premium/key-gated) or building multi-day historical backtests; would require a permissible source decision and new scope.
- **Operational productization:** multi-user auth, remote hosting/TLS, high availability, long-term data retention beyond SQLite, monitoring/alerting, API keys for consumers, mobile app.
- **Market/execution features:** broker OAuth, order placement, paper trading, portfolio or P&L features — explicitly forbidden in Step 0A and not planned here.
- **Additional calendar/data integrations:** BLS CPI/NFP via an approved permissible route, other official calendars, news/sentiment feeds, alternative FX/metal providers.

Any future stage must ship with: versioned configs, updated methodology/source register, honest provenance labels, tests, and a dated report. Simulated data must remain isolated and labelled.

---

## Decision log (Step 0A)

| Date (UTC) | Decision | Rationale |
|---|---|---|
| 2026-12-23 | Use Gold-API.com 8 no-key endpoints for live inputs; accumulate history by polling only | Free, no-key, ~30s updates; minute history is gated and bypassing was not allowed |
| 2026-12-23 | Compute synthetic USD basket with official ICE USDX formula; always label as not official ICE DXY | Transparent FX-driven factor without licensing/redistribution of an ICE quote |
| 2026-12-23 | Reject Yahoo Finance, Stooq, Massive/Polygon, cTrader, FRED, Deriv WS, BLS (403) as live sources | Terms, access walls, key/credential gates, coverage gaps, or HTTP 403; access controls not bypassed |
| 2026-12-23 | Exclude order flow, live Treasury yields and safe haven; disclose as `UNAVAILABLE` | No verified free, permissible sources; no proxies or fabrication |
| 2026-12-23 | Text-only MVP with embedded Python stdlib, SQLite, vanilla JS and Canvas charts | Zero install/CDN dependencies; shareable on systems with Python 3.12+; strict CSP |
| 2026-12-24 | Treat live evidence and ablation as exploratory only; no predictive claim; no GSI v1.0 approval | Tiny, overlapping, serially dependent sample from a single accumulation window |
| 2026-12-24 | Remaining docs/scripts/screenshots/exports finalized; no remote/push at that time (superseded: origin later configured and commits through 2026-12-26 pushed) | No authorized GitHub remote or credentials were supplied on 2026-12-24 |
| 2026-12-25 | Add permanent UTC daily research archive as a Step 0A requirement: live `data/daily/YYYY-MM-DD/`, simulated `data/simulated/daily/YYYY-MM-DD/`, eight files with exact checksums and manifest | Owner requirement: every day collected must stay inspectable from the dashboard; SQLite remains the authoritative store and the archive is a deterministic idempotent export |
| 2026-12-25 | Lifecycle `OPEN` → `PROVISIONAL` → `FINALIZED` (or `INTEGRITY_ERROR`); finalize only after all eligible 15/30/60 m outcomes are `RESOLVED` or `UNRESOLVED` | Prevent finalising an incomplete day; never invent future observations |
| 2026-12-25 | Finalized archives are immutable: late/changed canonical content goes to `_revisions/<date>/<revision-id>/` with audit entry; regeneration from SQLite is explicit and audited | Preserve original evidence and distinguish original scores from later recalculation runs |
| 2026-12-25 | Historical views read archive files only; same-day comparisons match exact `as_of`, cross-day comparisons match exact UTC time-of-day; no interpolation | Read-only history must not silently recalculate old scores with current configs; compare only matched observations |
| 2026-12-25 | Commit a small verified SIMULATED sample archive (`data/sample/daily/2026-12-23/`); keep generated live/simulated archive trees gitignored and never auto-deleted | Provide visible proof of format/checksums without committing personal live research state or 100+ MB runtime archives |
| 2026-12-25 | Permanent daily research archive completed and verified within Step 0A; no remote configured, nothing pushed at that time (superseded: origin later configured and commits through 2026-12-26 pushed) | Deliverable requested inside Step 0A; `git remote -v` was empty on 2026-12-25 so no push was possible then |
| 2026-12-25 | Adversarial audit continuations added: CRITICAL 3A/3B, MAJOR 6–9, full suite re-run, dated report | Corrections and evidence added for independent review; Step 0A not approved by this work |
| 2026-12-26 | Recorded owner-requested future charting-workspace scope as a design proposal only (not approved, not started) | Owner requested a technical design for an integrated XAUUSD candlestick workspace; deliverable is documentation only, Step 0A remains pending review, and all open decisions are listed in the specification |
| 2026-12-26 | Fixed MAJOR 6–9 and CRITICAL 3B per audit: isolated SIMULATED archive benchmark phases; effective observation timing vs bucket-start labels; block-bootstrap sensitivity replacing Wilson columns in generated outputs; strict aware ISO-8601 timestamp parsing; reproducible Docker simulated persistence/image-exclusion scripts run | Defects reproduced and regression-tested; original CSV absent so historical outputs remain legacy/unvalidated; container live TLS blocked; Step 0A remains unapproved pending owner review |
| 2026-12-26 | Charting-workspace design audit corrections: five-timeframe summary honesty (downsampled global GSI views labelled with model identity/timestamp/15-30-60m horizons; no timeframe-specific claim; separate future methodology required); reconciled live availability via new read-only aggregate inventory tool (1.9112 elapsed days over 3 UTC dates; 0 complete daily candles, 1 complete 4h bucket; 33.234434 h usable at ≤120 s); normative `gold_usd`-only USD/XAU candle admission/freshness/dedupe/coverage rules and CAD-payload endpoint clarification; primary-source references with access dates and accurate Gold-API key/free-tier wording | Fixes four audit defects on top of design commit `4b60240`; no chart implementation/Phase 1 start, no GSI scoring/model/weight change, no new/paid/keyed data source, no cTrader/broker/OAuth, no historical holdout use; Step 0A remains pending owner review and NOT approved |
| 2026-12-26 | Additional adversarial audit correction: `tools/live_inventory.py` now validates the database's own stored `meta.mode == 'LIVE'` read-only before selecting any rows, rejecting `SIMULATED`, missing `meta`/`meta.mode`, unknown, malformed and invalid mode metadata with exit 2 and no report; filename/path is never trusted, so `--db runtime/simulated.sqlite3` cannot produce a live inventory | Targeted LIVE/SIMULATED isolation fix on baseline commit `5a125cb`; 25 regression tests added (54 inventory tests total; full suite 253 passed + 88 subtests; unittest 174 OK); DBs remain read-only/unmodified; reporting figures unchanged; no implementation or GSI scoring change; Step 0A still pending owner review and NOT approved |
