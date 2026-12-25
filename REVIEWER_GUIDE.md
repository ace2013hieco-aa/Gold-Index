# Reviewer guide — GSI Step 0A

This is a short map of the project for an outside reviewer who has no repository access. The full detail is in `README.md` and `specifications/GSI-browser-prototype-methodology.md`.

## What the project is

A local, read-only prototype of a Gold Sentiment Index (GSI). It polls free Gold-API.com endpoints, scores the data causally, stores it in SQLite, and shows a browser dashboard with a provisional 0–100 sentiment reading. It never trades and is not a probability.

Runtime needs only Python 3.12 standard library, SQLite and a browser. No pip install.

## Key files

| Path | Purpose |
| --- | --- |
| `run.py`, `gsi/cli.py` | Entry point and CLI (`run`, `rebuild`, `export`, ...). |
| `gsi/providers.py`, `gsi/collector.py` | Fetch and poll 8 free endpoints at `:15`/`:45` UTC; store raw cycles first. |
| `gsi/engine.py` | Causal scoring: rolling 30-sample baseline, median/MAD normalization, quality gates, EMA smoothing (half-life 5 min). |
| `gsi/db.py` | SQLite schema, snapshots, outcomes, cache generation counters. |
| `gsi/outcomes.py`, `gsi/evidence.py` | Forward gold returns (15/30/60 min), counts, Spearman correlation, buckets, leave-one-factor-out ablation. |
| `gsi/dashboard.py` | Builds dashboard payloads and history series, including `reason_codes` for suppressed points. |
| `gsi/server.py` | Read-only HTTP API and static file server (default `127.0.0.1:8765`). |
| `gsi/context.py`, `gsi/export.py`, `gsi/simulate.py` | Context data, CSV/JSON exports + manifest, isolated simulated data. |
| `configs/*.json` | Versioned model parameters (weights, gates, smoothing, horizons). Config hash is tracked. |
| `web/index.html`, `web/app.js`, `web/styles.css` | Vanilla JS dashboard. `app.js` holds the chart, interaction and tooltip code. |
| `tests/` | 155 `unittest` tests. No network access. |
| `tools/ui_smoke.py`, `tools/ui_screens.py`, `tools/cdp_client.py` | Headless Chrome smoke checks and screenshot capture. |
| `specifications/`, `reports/`, `ROADMAP.md`, `data-sources/` | Methodology spec, dated evidence reports, roadmap, source register. |
| `exports/`, `screenshots/` | Generated CSV/JSON exports and dashboard captures (live and simulated). |

## Architecture

```
Gold-API.com (8 endpoints)
        |
   providers.py  ->  collector.py  ->  raw cycles in SQLite (db.py)
                                            |
                                       engine.py (two models: composite + momentum baseline)
                                            |
                                  snapshots + outcomes (outcomes.py)
                                            |
                    dashboard.py / evidence.py  ->  server.py (read-only GET/HEAD API)
                                            |          |
                                       web/app.js (dashboard)   exports/ (CSV, JSON, manifest)
```

- Two models run independently: a Free-Data Composite (gold 0.60, synthetic USD basket 0.25, silver 0.15) and a Gold Momentum Baseline (gold 1.00).
- Every read endpoint is side-effect free: no fetching, no writes, no outcome resolution. The collector or an explicit CLI write refreshes caches.
- Live and simulated modes use separate SQLite stores and separate exports. Simulated data cannot enter live.
- When any quality gate fails, the score is suppressed and the line breaks. Nothing is interpolated.

## Run and test

```sh
# Unit and integration tests (no network, temp stores)
python -m unittest discover -s tests -t . -p 'test_*.py'

# Start the live dashboard on http://127.0.0.1:8765/
python run.py run

# Start the simulated demo on http://127.0.0.1:8770/ (separate store)
python run.py run --simulated --port 8770

# Optional browser checks against a running server (needs Chrome)
python tools/ui_smoke.py http://127.0.0.1:8770/
python tools/ui_screens.py http://127.0.0.1:8770/ sim runtime/screens
```

Options: `--port`, `--host`, `--no-collector`. `start.sh` and `start.bat` wrap `run.py run`.

## Known limits

1. **Exploratory only.** Evidence is a short overlapping 30-second sample from one window. No significance tests or skill claims. It does not approve GSI v1.0.
2. **Not a probability or signal.** 0–100 is directional sentiment; 50 is neutral.
3. **Source quality.** Gold-API.com is an aggregator (~30 s updates), not exchange data. Staleness and skew gates reduce risk but do not remove it.
4. **No warm-start history.** Live scores start after ~75 minutes of warm-up (150 cycles). History exists only from polling; paid history is not used.
5. **Composite is provisional.** Order flow, live Treasury yields and safe-haven signals are excluded (no verified free source). The synthetic USD basket is not DXY.
6. **Context gaps.** BLS CPI/NFP calendar is unavailable (HTTP 403, not bypassed). Treasury/Frankfurter data are daily context only and never enter the live score. Sessions are time buckets, not a holiday calendar.
7. **Outcome gaps.** A missing tick in the 90-second tolerance gives `UNRESOLVED`; gaps are not filled.
8. **Security scope.** Local server, no authentication, no multi-user support, no broker or trading code. Do not expose it to untrusted networks.
9. **Simulated data is never evidence.** It exists only for UI demonstration.

## Zip contents

The review zip is made from committed files. It has no `.git`, `runtime/` database, logs or `.env`. The live and simulated exports and screenshots are included as samples.
