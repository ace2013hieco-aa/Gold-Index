# GSI Step 0A — Feasibility Report

**Project:** Gold Sentiment Index (GSI) Step 0A — browser-based intraday feasibility prototype
**Report date:** 2026-12-24
**Status:** Step 0A feasibility prototype complete (`v0.1.0`, provisional research)
**Scope guardrails:** research prototype only — **not a probability, not a forecast, not GSI v1.0, not investment advice, no trading, no broker connectivity, no paid/keyed data sources, no access-control bypassing**

> **Later status note (2026-12-26):** The counts, Docker-availability statement, and repository status in this 2026-12-24 report reflect that date and are superseded for current status. Current full suite: **199 passed, 88 subtests passed in 52.56s** (`python -m unittest discover` sees 174 test cases). Docker 29.10.2 is available; simulated archive persistence and image exclusion are verified, while valid LIVE real-observation persistence inside Docker remains **unverified** due to container TLS timeout (`0/8` endpoints). Remote `origin` is configured (`https://github.com/ace2013hieco-aa/Gold-Index.git`, branch `main`); prior commits through `caa2334` and the 2026-12-26 correction commit were pushed. The original historical CSV is absent, so `gold-history-analysis/out/*` remain legacy/unvalidated. **Step 0A remains pending owner review and NOT approved.** See `reports/2026-12-26-step0a-audit-corrections.md`.

This report closes Step 0A. It records the delivered prototype, the final frozen real-data evidence and exports, the isolated simulated demo, verification results, disclosed gaps and repository status. **It does not approve GSI v1.0 or any work beyond Step 0A.**

---

## 1. Feasibility question and result

**Question:** Can a browser-based intraday Gold Sentiment Index be built and run from free, access-respecting data sources, with transparent causal scoring, honest handling of warm-up/missing/stale data, and exploratory forward-outcome evidence?

**Result: feasible as a clearly labelled research prototype.** The delivered app runs live from eight no-key Gold-API.com endpoints (gold, silver, six per-USD FX rates), builds a three-factor provisional composite and an independent gold-momentum baseline, accumulates intraday history only by its own 30-second polling, suppresses scores whenever inputs or baselines are inadequate, and presents live and simulated modes with explicit provenance labels and strict isolation.

Feasibility is **bounded and partial** in three ways that are inherent to the free-source constraint, not defects to hide:

1. **No intraday warm-start history.** Gold-API minute/hour history is key/premium-gated; the prototype starts with a ~75-minute warm-up per session class and accumulates from polling only.
2. **Three provisional factors only.** COMEX order flow, live intraday Treasury yields and live safe-haven/equity-volatility signals had no verified free, permissible source and are excluded and disclosed.
3. **Evidence is exploratory.** The accumulated window is short, overlapping and serially dependent; no significance, predictive skill or v1.0 readiness is claimed.

---

## 2. What was delivered

| Deliverable | Location |
|---|---|
| Versioned model configs (Free-Data Composite; independent Gold Momentum Baseline) | `configs/gsi-free-composite@0.1.0.json`, `configs/gsi-momentum-baseline@0.1.0.json` |
| Live 30-second collector + raw-poll persistence | `gsi/collector.py`, `gsi/providers.py`, `runtime/raw_polls.jsonl` |
| Causal engine, quality gates, suppression, smoothing | `gsi/engine.py` |
| Forward outcomes (15/30/60m, tolerance, freeze) | `gsi/outcomes.py` |
| Exploratory evidence + offline leave-one-factor-out ablation | `gsi/evidence.py` |
| Context-only sources and source register API | `gsi/context.py` |
| Storage, incremental snapshots, cache invalidation, mode isolation | `gsi/db.py` |
| Dashboard/history/snapshot payloads, exports, simulator, CLI | `gsi/dashboard.py`, `gsi/export.py`, `gsi/simulate.py`, `gsi/pipeline.py`, `gsi/cli.py`, `gsi/server.py`, `run.py` |
| Browser app (six sections, Canvas charts, observation browser, persistent sim banner) | `web/index.html`, `web/app.js`, `web/styles.css`, `web/favicon.svg` |
| Methodology specification | `specifications/GSI-browser-prototype-methodology.md` |
| Source register | `data-sources/source-register.md` |
| Real-data exports + manifests | `exports/live/` |
| Isolated simulated exports + manifests | `exports/simulated/` |
| Evidence summaries | `reports/2026-12-24-live-evidence.md`, `reports/2026-12-24-simulated-evidence.md` |
| Screenshots (live + simulated, 14 PNGs) | `screenshots/` |
| Setup, launchers, Dockerfile, docs, roadmap | `README.md`, `ROADMAP.md`, `start.bat`, `start.sh`, `Dockerfile`, `.dockerignore`, `.gitignore` |
| Tests and headless-Chrome QA tools | `tests/` (141 tests), `tools/cdp_client.py`, `tools/ui_smoke.py`, `tools/ui_screens.py` |

**Config hashes (SHA-256 of canonical model config documents, as reported by `/api/health`):**

- `gsi-free-composite@0.1.0`: `6fc57020865bdaf464464d8a1af576ed76595672945dac12f9f1174882e1c61d`
- `gsi-momentum-baseline@0.1.0`: `ee6e31ed6bed4ed6db9e0559ac09f83364ef840cbf3c65337acbb5a6393125a7`

**Active composite (provisional):** gold momentum `0.60` (+1), synthetic USD basket `0.25` (−1), silver confirmation `0.15` (+1). **Baseline:** gold momentum `1.00` (+1). Excluded and disclosed in both configs: `order_flow`, `treasury_yields_live`, `safe_haven`.

---

## 3. Real (LIVE) data window and final frozen exports

The live collector ran at `:15`/`:45` UTC (30-second cadence, eight sequential Gold-API requests per cycle). All live data in the frozen export are real Gold-API.com observations accumulated by this project; earlier raw poll files were re-imported idempotently after collector restarts, so cycle continuity is preserved without duplication.

### 3.1 Window at export time

| Item | Value |
|---|---|
| Export timestamp (UTC) | `2026-12-24T07:08:02.807410Z` |
| First stored cycle (UTC) | `2026-12-23T17:12:13.919925Z` |
| Last cycle in frozen export (UTC) | `2026-12-24T07:07:48.115523Z` |
| Cycles / snapshots / evaluated (scored) snapshots | 1,460 / 2,920 / 2,336 |
| Composite scored / suppressed snapshots | 1,165 / 295 |
| Baseline scored / suppressed snapshots | 1,171 / 289 |
| Endpoint coverage | 8/8 endpoints per poll (collector log) |
| Latest composite raw / smoothed GSI | 41.71 / 45.35 |
| Latest baseline raw / smoothed GSI | 37.74 / 43.35 |
| Latest market tape at export | Gold `$3,654.70`, silver `$42.4725`, synthetic USD basket `106.118` |
| Session at export | `asia` (low-liquidity flag, 2026-12-24 ~02:07 ET) |
| Headline status / alerts | `LIVE` / none |

The collector remained running after export; the live store and app therefore continue to grow beyond the frozen figures above. **All numbers in this report refer to the frozen export at `2026-12-24T07:08:02.807410Z`.**

### 3.2 Export files and SHA-256

`exports/live/` (mode `LIVE`, `simulated: false`, 2,920 history rows):

| File | Bytes | SHA-256 |
|---|---:|---|
| `gsi_history.csv` | 1,328,160 | `e79e72d6c862f8b5eafa9064f77135fd76b1b08f0fbbc6ce2f15f4e6cd048926` |
| `gsi_history.json` | 6,291,493 | `4ca66b1414c855b9c8f43e9418ca062c2170aa84e620e4bad49099a4102c5e03` |
| `gsi_latest_dashboard.json` | 856,701 | `b095ef19fc8604f46022778ffe587056f9daa5555a6374eb61fcd63b3bf74403` |
| `gsi_latest_snapshots.json` | 42,004 | `223d1537246fae92df938cf9f6eab313a86f72573824107d55a88eca6cf73d53` |
| `evidence.json` | 26,412 | `c341d64e744eeac7a6ab7cafe4d98675a17b46323a50cf389cf19e1c048f25a4` |
| `evidence_summary.md` | 4,210 | `b7d5347a6e03430864109aafe001ec0fef4dab0c4a519341a9bfbad2dd3aa57f` |
| `context_snapshot.json` | 15,490 | `ad1b3ee788ee33e00e68c0371eae6b8d95ac1e4bdc88ed7d6da7def26d488228` |
| `export_manifest.json` | 1,363 | manifest of the above files |

---

## 4. Exploratory forward-outcome evidence (real data, frozen export)

**Rules implemented:** score used is `smoothed_gsi`; forward return is the **simple gold return** from the snapshot to the first stored future gold observation at/after target `t+15`, `t+30`, `t+60` minutes within a 90-second tolerance; gaps remain `UNRESOLVED`; resolved rows are frozen; no interpolation, carry-forward, neutral imputation or look-ahead. Direction buckets are fixed: `<45`, `45–<50`, `50–<55`, `≥55`. Full fixed-bucket tables and all ablation rows are in `reports/2026-12-24-live-evidence.md`.

### 4.1 Free-Data Composite GSI (`gsi-free-composite@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 1,165 | 1,112 | 22 | 31 | 1,044 | 51.8% (541/1,044) | 0.009 | +0.023% |
| 30m | 1,165 | 1,072 | 40 | 53 | 1,032 | 54.9% (567/1,032) | 0.133 | +0.048% |
| 60m | 1,165 | 985 | 74 | 106 | 985 | 70.8% (697/985) | 0.348 | +0.097% |

Bucket means (15m): `<45` +0.071% (n=41), `45–<50` +0.018% (n=445), `50–<55` +0.018% (n=547), `≥55` +0.058% (n=79). At 60m: `<45` −0.037% (n=44), `45–<50` +0.030% (n=394), `50–<55` +0.151% (n=500), `≥55` +0.200% (n=47).

### 4.2 Gold Momentum Baseline (`gsi-momentum-baseline@0.1.0`)

| Horizon | Scored N | Resolved N | Pending | Unresolved | Directional N | Agreement | Spearman ρ | Mean fwd return |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15m | 1,171 | 1,118 | 22 | 31 | 1,050 | 52.3% (549/1,050) | 0.022 | +0.023% |
| 30m | 1,171 | 1,078 | 40 | 53 | 1,038 | 56.0% (581/1,038) | 0.140 | +0.048% |
| 60m | 1,171 | 991 | 74 | 106 | 991 | 72.4% (717/991) | 0.385 | +0.096% |

Bucket means (15m): `<45` +0.083% (n=114), `45–<50` +0.004% (n=365), `50–<55` +0.021% (n=479), `≥55` +0.031% (n=160). At 60m: `<45` +0.064% (n=111), `45–<50` −0.003% (n=317), `50–<55` +0.145% (n=453), `≥55` +0.210% (n=110).

### 4.3 Offline leave-one-factor-out ablation (research only; live weights never change)

Offline renormalization of the remaining fixed weights from stored factor signals. At 60m, omitting `gold_momentum` moves composite agreement from 70.8% to 58.5% (ρ 0.348 → 0.056); omitting `synthetic_usd` gives 62.4% (ρ 0.100); omitting `silver_confirmation` gives 61.5% (ρ 0.095). Full nine-row table (three omitted factors × three horizons) is in `reports/2026-12-24-live-evidence.md` and `exports/live/evidence.json`.

### 4.4 Interpretation guardrails

- This is a **single short accumulation window** (~13.9 hours, Asia/London/New York/off-hours sessions) of **overlapping 30-second observations**. Observations are serially dependent and horizon outcomes overlap heavily; effective independent sample size is far smaller than N.
- The higher 60-minute agreement and ρ at export mostly reflect **directional drift and persistence** in the sample (gold moved with a persistent trend while scores stayed below 50), not validated predictive skill. Directional agreement counts are not balanced-class accuracy. No significance tests are warranted or performed.
- The composite tracks the gold-heavy baseline closely because gold momentum is 60% of the composite weight. The USD and silver tilts are visible but small in this window.
- **These numbers are descriptive curiosity about the prototype's plumbing, not evidence that GSI predicts gold.** No trading, allocation or v1.0 decision should rely on them.

---

## 5. Simulated demonstration fixture (isolated, labelled)

Generated with `python run.py simulate --minutes 300 --seed 20261223 --end 2026-12-23T21:00:00Z --export`; stored only in `runtime/simulated.sqlite3`; the live store was not touched.

| Item | Value |
|---|---|
| Mode / labels | `SIMULATED`, `simulated: true`, persistent banner, `SIMULATED DATA` warnings |
| Window (UTC) | `2026-12-23T16:00:00.000000Z` → `2026-12-23T20:59:30.000000Z` |
| Cycles / snapshots / evaluated | 600 / 1,200 / 900 (450 scored per model; 150 suppressed per model) |
| Forward outcomes per model | 1,140 resolved (15m 420, 30m 390, 60m 330), 0 pending, 210 unresolved |
| Export timestamp (UTC) | `2026-12-24T07:08:12.368586Z` |
| Export directory | `exports/simulated/` only (1,200 rows, `mode: "SIMULATED"`) |

Simulated export hashes: `gsi_history.csv` SHA-256 `c4f8b9876cc888b76808bb79e986890cff4cb7bd66bd6b7275e380d388078bf9`; `evidence_summary.md` SHA-256 `26725bb63fd4e0ad183466464482a2e631ff9da8eabb5b69b0cd092abdbfb9ee`; full manifest in `exports/simulated/export_manifest.json`.

The synthetic fixture exhibits a deliberately simple trending/mean-reverting generator; its negative 60m rank correlations (e.g. composite ρ −0.392) are **not market evidence** and exist only to exercise the UI, evidence pipeline and simulated-mode labelling.

---

## 6. Sources, context and access-control disclosures

- **Only live scoring input:** Gold-API.com — 8 keyless endpoints (`XAU`, `XAG`, `XAU/EUR`, `XAU/GBP`, `XAU/JPY`, `XAU/CAD`, `XAU/CHF`, `XAU/SEK`), polled every 30 seconds with 0.25 s spacing between sequential requests (well below the provider's 6 req/s guidance). Gold-API.com is an aggregator of unnamed providers, not exchange-level data and not COMEX order flow.
- **Synthetic USD basket:** official ICE USDX formula applied locally to the six live per-USD FX rates from the same poll; always labelled **“Synthetic USD basket — not official ICE DXY.”** No ICE quote is fetched or redistributed.
- **Context-only (never enter the live score):**
  - U.S. Treasury daily par yield curve (`HISTORICAL`, official CSV): latest 2026-12-23 — 2Y 4.86%, 10Y 5.03%, 10Y–2Y spread +17 bp; fetched/cached at 04:09:56Z.
  - Frankfurter API / ECB daily reference rates (`DELAYED`, daily): date 2026-12-23; used as a cross-check of the synthetic USD basket.
  - Federal Reserve FOMC calendar and BEA release schedule (`SCHEDULED`): parsed OK; next FOMC 2027-01-27; upcoming BEA releases listed.
- **Disclosed context gap:** `https://www.bls.gov/schedule/` returned **HTTP 403** during discovery. Access controls were not bypassed; official BLS CPI/NFP dates are shown as `UNAVAILABLE` and are not guessed or substituted from third parties.
- **Excluded factors (declared in configs and dashboard):** `order_flow` (no verified free COMEX flow/depth source), `treasury_yields_live` (official yields are daily only), `safe_haven` (no verified free redistribution-permitted live ES/VIX feed). No proxies were substituted.
- **Rejected candidates:** Yahoo Finance (terms restrict automated collection), Stooq (JS verification wall), Massive/Polygon (keyed, ~30-min delayed), cTrader/broker feeds (credentials/OAuth), FRED (registration key), Deriv public WebSocket (no USDSEK; unclear terms), Gold-API minute history (key/premium-gated), ICE official DXY quote feed (licensed). Details in `data-sources/source-register.md`.
- **No paid feeds, API keys, broker credentials, OAuth, order execution, spoofing or access-control bypassing** exist anywhere in the project. No live mode fallback to simulated data exists.

---

## 7. Verification performed

| Check | Result |
|---|---|
| Unit/integration tests (stdlib `unittest`, no network) | **141 tests passed** — `Ran 141 tests in 114.478s`, `OK` (log: `runtime/test_all.log`) |
| Live incremental persistence regression test | Added and passing: unchanged rebuild writes 0 snapshots; new cycle appends only new rows while preserving existing outcomes; changed stored payload triggers full replacement; readers invalidated via committed generation counters (immune to WAL file reuse) |
| Headless Chrome smoke — live `http://127.0.0.1:8765/` | History loaded (25 rows), 9 methodology cards, 2 evidence cards, 10 evidence tables, 1 ablation table, badge `LIVE MODE`, simulated banner hidden, zero console events, horizontal overflow only the benign clipped score-digit box (`heroScore:1003>813`) |
| Headless Chrome smoke — simulated `http://127.0.0.1:8770/` | History loaded (25 rows), same panel counts, badge `SIMULATED MODE`, simulated banner visible, zero console events, same benign overflow only |
| Screenshots | 14 PNGs (`live-*.png`, `sim-*.png`, each six sections + full page) re-captured against the final running servers at ~07:06–07:07Z and copied to `screenshots/` |
| API health and mode isolation | `/api/health` live: `mode LIVE`, `simulated false`, 2 configs with pinned hashes; simulated: `mode SIMULATED`, `simulated true`, 600 cycles. Mode mismatch is refused at the DB layer and simulated-labelled raw cycles are rejected by live import |
| Export verification | Live manifest 2,920 rows, `mode LIVE`, `simulated false`, no `SIMULATED` provenance; simulated manifest 1,200 rows, `mode SIMULATED`, `simulated true`; files only in their own directories |
| Docker | `Dockerfile` written as a stdlib-only `python:3.12-slim` wrapper; **Docker was not available** in the build environment, so the image was not built or run |
| Git for Windows | Not on PATH; official portable MinGit 2.56.1.windows.2 fetched into the session temp tools directory for local repository initialization (not installed system-wide) |

Test coverage includes config validation, time/DST/session logic, causal normalization and factor invariants, quality gates/suppression, smoothing, outcomes/freeze/tolerance, evidence/Spearman/buckets/ablation, DB persistence/incremental append/cache invalidation, mode isolation and import rejection, context parsing, exports, CLI and HTTP API/security headers.

---

## 8. Limitations and accepted gaps

1. **Warm-up and history depth:** no pre-seeded intraday history; first ~150 cycles score as suppressed while same-session 30-sample baselines form. Multi-session evidence would require longer accumulation under an explicitly approved plan.
2. **Provisional factor set:** three factors, with the composite dominated by gold momentum; order flow, live yields and safe-haven signals are absent, not approximated.
3. **Source quality:** Gold-API.com is a free aggregator with ~30-second updates; the prototype's age/skew/gap gates suppress suspicious scores, but this is not exchange-grade data.
4. **Coarse sessions:** custom U.S. Eastern DST logic without a holiday calendar; `closed`/`off_hours`/`asia` are flagged low-liquidity and should not be interpreted as exchange sessions.
5. **Data gaps are real:** endpoint failures suppress the whole affected model; missing future ticks beyond 90 s leave outcomes `UNRESOLVED`; no imputation or carry-forward.
6. **Single-window exploratory statistics:** overlapping, serially dependent observations; no significance, calibration or out-of-sample skill claims. The 60m agreement/ρ numbers in this window are not evidence of predictive validity.
7. **Operational scope:** local read-only single-user server bound to `127.0.0.1` by default, no auth, no TLS, no migrations framework, no HA/backup beyond copying `runtime/`; SQLite WAL state lives under `runtime/`.
8. **BLS calendar 403** and **unbuilt Docker image** as disclosed above.

---

## 9. Repository and publication status

- There was **no authorized remote URL or credentials** supplied for this work, and no remote was invented.
- A **local git repository** was initialized in the project directory using portable MinGit 2.56.1.windows.2 (fetched from the official `git-for-windows/git` release assets into the session temp directory). All deliverables were committed locally; `git remote -v` is empty and **nothing has been pushed** anywhere.
- Because a commit cannot contain its own hash, the exact local commit hash is recorded in the delivery summary and can be verified at any time with `git log -1` (and is written to the gitignored `runtime/git-commit.txt`). See `runtime/git-commit.txt` in the build environment.
- `runtime/` (SQLite stores, WAL/SHM, logs, PIDs, raw polls) is gitignored local state and excluded from the source commit; curated exports and screenshots are included. A portable source zip is written to `dist/gsi-step0a-portable.zip` (excluded from git) for sharing.
- To publish later, the owner must explicitly supply an authorized remote and credentials; only then should `git remote add origin <url>` and `git push -u origin <branch>` be run.

---

## 10. Recommendation and next gates

**Recommendation:** accept Step 0A as a completed feasibility prototype and stop there unless the owner explicitly opens the next stage. Before any Step 0B, factor/weight finalization, or GSI v1.0 consideration, the owner should review and sign off on the gates in `ROADMAP.md`:

1. methodology sign-off (factors, weights, windows, gates, smoothing, sessions);
2. decision on accumulating a longer live sample or approving a permissible history source;
3. source/terms review, including the BLS calendar and excluded-factor gaps;
4. evidence review explicitly treating current figures as descriptive only;
5. operational review (persistence, deployment, exposure);
6. written scope approval for any next deliverable, with trading/broker integration remaining out of scope.

**No GSI v1.0 approval is requested or implied by this report.**

---

*Prepared 2026-12-24. Accompanying artefacts: `reports/2026-12-24-live-evidence.md`, `reports/2026-12-24-simulated-evidence.md`, `exports/live/export_manifest.json`, `exports/simulated/export_manifest.json`, `screenshots/`.*
