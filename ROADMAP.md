# GSI Roadmap

**Current stage:** Step 0A — GSI Browser-Based Intraday Feasibility Prototype
**Status date:** 2026-12-25
**Status:** Step 0A deliverables complete and verified, including the permanent daily research archive (2026-12-25); **no approval for GSI v1.0 and no work beyond Step 0A has been granted.** Nothing below the "Step 0A" section is authorized or started.

Guiding rules for every stage: free, access-respecting data sources only; no bypassing access controls; no paid feeds, broker credentials, OAuth or order execution unless explicitly authorized in a later scope; explicit provenance labels and disclosures; simulated data isolated and labelled; no look-ahead or neutral imputation; no predictive claim from tiny samples.

---

## Step 0A — Browser-based intraday feasibility prototype (current)

**Question:** can a browser-based intraday GSI be built and run from free, permissible data sources with transparent, causal methodology and honest handling of warm-up, missing data, staleness and evidence?

**Status: COMPLETE for feasibility demonstration (provisional research; not GSI v1.0).**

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
| Tests and QA | Done | stdlib test suite passing (current run `python -m pytest tests/ -q --tb=short`: 174 passed, 88 subtests passed; includes archive, timestamp-alignment, block-bootstrap and provenance-manifest tests); see dated reports |
| Setup docs, launchers, Docker wrapper, dated report | Done | `README.md`, `start.bat`, `start.sh`, `Dockerfile`, `reports/2026-12-24-gsi-step0a-feasibility-report.md` |
| Local git repository | Initialized and committed locally with portable MinGit 2.56.1.windows.2; **no remote configured and nothing pushed** | Commit hash recorded in the delivery summary and `git log -1`; no remote URL/credentials were supplied and none was invented |

**Known Step 0A constraints / accepted gaps (documented, not hidden):**
- Live minute history is accumulated by polling only (Gold-API minute history is key/premium-gated and not bypassed); ~75 minutes of initial warm-up before scores appear. Baselines are pooled across sessions, so session transitions do not reset warm-up.
- Active composite has three provisional factors (gold momentum 60%, synthetic USD 25%, silver 15%). Order flow, live Treasury yields and live safe-haven/VIX are excluded and disclosed due to lack of verified free sources.
- Synthetic USD basket follows the official ICE USDX formula but is **not official ICE DXY**.
- BLS CPI/NFP calendar returns HTTP 403 at discovery; not bypassed; disclosed as `UNAVAILABLE`.
- Evidence is a short, serially dependent, non-independent sample; no significance or predictive validity is claimed.
- Sessions are coarse, DST-aware time buckets, not an exchange calendar or holiday-aware schedule.
- Dockerfile was written as a standard wrapper but Docker was not available in the build environment to execute it. Browser QA was run in headless Chrome on the build host.
- Daily archives are local evidence files: generated trees under `data/daily/` (live) and `data/simulated/daily/` (simulated) are gitignored and must be copied explicitly to move full history to another machine. The committed `data/sample/daily/2026-12-23/` is a SIMULATED format example only. Archives are never deleted automatically; backup retention stays separate from the archive.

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
| 2026-12-24 | Remaining docs/scripts/screenshots/exports finalized; no remote/push | No authorized GitHub remote or credentials were supplied |
| 2026-12-25 | Add permanent UTC daily research archive as a Step 0A requirement: live `data/daily/YYYY-MM-DD/`, simulated `data/simulated/daily/YYYY-MM-DD/`, eight files with exact checksums and manifest | Owner requirement: every day collected must stay inspectable from the dashboard; SQLite remains the authoritative store and the archive is a deterministic idempotent export |
| 2026-12-25 | Lifecycle `OPEN` → `PROVISIONAL` → `FINALIZED` (or `INTEGRITY_ERROR`); finalize only after all eligible 15/30/60 m outcomes are `RESOLVED` or `UNRESOLVED` | Prevent finalising an incomplete day; never invent future observations |
| 2026-12-25 | Finalized archives are immutable: late/changed canonical content goes to `_revisions/<date>/<revision-id>/` with audit entry; regeneration from SQLite is explicit and audited | Preserve original evidence and distinguish original scores from later recalculation runs |
| 2026-12-25 | Historical views read archive files only; same-day comparisons match exact `as_of`, cross-day comparisons match exact UTC time-of-day; no interpolation | Read-only history must not silently recalculate old scores with current configs; compare only matched observations |
| 2026-12-25 | Commit a small verified SIMULATED sample archive (`data/sample/daily/2026-12-23/`); keep generated live/simulated archive trees gitignored and never auto-deleted | Provide visible proof of format/checksums without committing personal live research state or 100+ MB runtime archives |
| 2026-12-25 | Permanent daily research archive completed and verified within Step 0A; no remote configured, nothing pushed | Deliverable requested inside Step 0A; `git remote -v` is empty so no push was possible and none was claimed |
| 2026-12-25 | Adversarial audit continuations added: CRITICAL 3A/3B, MAJOR 6–9, full suite re-run, dated report | Corrections and evidence added for independent review; Step 0A not approved by this work |
