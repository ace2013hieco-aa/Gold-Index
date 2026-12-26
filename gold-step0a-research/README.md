# GSI Gold Step 0A Historical Research

**Deliverable date:** 2026-12-25  
**Status:** exploratory, offline, gold-only research — **GSI gold-momentum candidate `GSI-gold-momentum-candidate@0.1.0` is NOT VALIDATED / NO-GO.**  
**Research folder:** `C:\Users\Administrator\Documents\Default Project\gold-step0a-research` (standalone; not a git repository)  
**Workspace / host root:** `C:\Users\Administrator\Documents\Default Project`  
**Frozen reference (unchanged):** `gsi-step0a\` at git commit `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`, clean.

This package is an offline audit and historical test of the gold momentum component of the GSI Step 0A prototype. It does **not** connect to brokers or APIs, use credentials or paid data, trade, alter production weights, or modify the frozen prototype or earlier deliverables (`gold-history-analysis/`, `m5-quality-check/`). It cannot validate the USD-basket, silver-confirmation or full composite GSI.

**Bottom line: 0 GO / 13 NO-GO.** All 13 tested strategy/horizon configurations fail the pre-registered gates. The GSI proxy has no demonstrated directional edge (hit rate below 50% and below unconditional up-share in every split/horizon); no configuration is positive net of 1.0 bp; only short-horizon mean reversion (`variance_ratio_k3 < 1`) survives global FDR in every split and it is not cost-tradable. The 2023-01-01 to 2026-09-07 holdout was consumed once and must not be reused for tuning.

---

## 1. Contents

| Path | What it is |
|---|---|
| `reports/2026-12-25-gold-historical-data-audit.md` | Raw Tick50 audit, placeholder semantics, gaps, 5m grid quality, M5/Tick25 comparison, fitness for purpose |
| `reports/2026-12-25-gold-momentum-research.md` | Studies A–L: methods, gates, results, honest synthesis, limitations, next steps |
| `specifications/GSI-gold-momentum-candidate.md` | Research-only candidate v0.1: proxy definition, 13 configurations, protocol, six gates, NO-GO decision |
| `data-sources/historical-recorder-data-dictionary.md` | Field-level schema/formulas/units for raw inputs, 5m bars, features, targets, proxy, splits and costs |
| `data-sources/historical-input-manifest.json` | Sizes and SHA-256 hashes of raw inputs, frozen references, deliverables and excluded intermediates |
| `ROADMAP.md` | Research roadmap, completed phases, gate outcome and exit gates for any future work |
| `scripts/` | 18 Python 3.12 standard-library scripts (see Section 3) |
| `tests/` | Standard-library `unittest` tests for data integrity, methods, proxy/features and deliverables |
| `out/tables/` | 43 tidy CSVs: 8 data-quality tables + 35 study/gate/robustness tables |
| `out/charts/` | 10 SVG charts |
| `out/results_*.json` | Machine-readable results for studies AB, CD, EF, GH, IJ and L |
| `out/*.json` + `out/*.log` | Metadata JSONs and run logs |
| `gold-step0a-research-deliverables.zip` | Portable archive of this package (regenerable intermediates and raw inputs excluded) |
| `gold-step0a-research-deliverables.sha256` | SHA-256 and size of the archive, recorded after packaging (outside the archive) |

Key machine-readable metadata: `out/audit_tick50.json`, `out/bars_meta.json`, `out/quality_summary.json`, `out/source_comparison.json`, `out/feature_dictionary.json`, `out/gsi_proxy_meta.json`. `out/results_k.json` is intentionally absent: Study K writes `K_cost_sensitivity.csv` and `K_equity_curves.csv`, which Study L consumes.

---

## 2. Inputs, environment and boundaries

| Item | Value |
|---|---|
| Primary raw input (read-only) | `C:\Users\Administrator\Documents\Default Project\XAUUSD_Tick50_All.csv` — 438,698,340 bytes; 6,595,047 data rows; SHA-256 `8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6` |
| Comparison raw inputs (read-only, not primary grid) | `XAUUSD_Minute5_All.csv` — 10,419,757 bytes, 152,669 rows, SHA-256 `E7A259CEC1DD7F7DEDC9E59B368047B036ACE6A195EEEC1FADA6B45EA58D6CE0`; `C:\XAUUSD_Tick25_All.csv` — 121,716,315 bytes, 1,829,776 rows, SHA-256 `5B038F5BEB2D84FD76498411A32EB4EF8368C35BE6F30EFC96DD6E8758A7C29A` |
| Working Python (host) | `C:\Users\Administrator\AppData\Local\Temp\2\opencode\pyrun\python.exe` (Python 3.12.10, stdlib only); set `PYTHONIOENCODING=utf-8` for smooth CSV/report output |
| Primary bar grid | UTC 5-minute buckets of raw 50-tick bar start timestamps: 896,690 bars over 1,380,451 calendar slots (64.956% overall; 97.128% inside active segments) |
| Generated heavy intermediates (excluded from zip) | `out/bars5m.csv` (106,006,824 bytes), `out/features_5m.pkl` (295,909,808 bytes), `out/derived_features.pkl` (21,521,265 bytes), `out/features_5m_sample.csv` (670,145 bytes) |
| Frozen prototype (must remain unchanged) | `gsi-step0a\` — clean at commit `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`; portable zip `gsi-step0a\dist\gsi-step0a-portable.zip`, 11,823,270 bytes, SHA-256 `CE1C81ABA9762D7A883B3A41F8D84D693415A7EB413766C3DFDFD3C0FFFB660A`; baseline config `configs/gsi-momentum-baseline@0.1.0.json` (`PROVISIONAL_RESEARCH_NOT_V1`) |
| Earlier deliverables (must remain unchanged, not git repos) | `gold-history-analysis\`, `m5-quality-check\`, `gold-history-analysis-deliverables.zip` (22,312,884 bytes, SHA-256 `89C0F38F90179EAE267AF06609544F34755CB39DD9B50139710DEEBFC4AD1F5B`) |

**Data caveats (full detail in the audit):** the Tick50 file is 50-tick bars, not true ticks. `TickVolume` is 50 on 6,595,046 rows and 15 on the final row; `Spread` is 0.0 everywhere — both are placeholders. `raw_bar_count` per 5m bucket is the only activity proxy. The 1-minute grid is diagnostic only (50-tick cadence; 77.087% fill inside 5m-active segments). M5 and Tick50 disagree on a few closing prints, notably 2026-01-30 16:50 ET (202.29 bps); the authoritative source is unresolved offline and the day is isolated in tail sensitivity. No holiday calendar exists; session buckets are coarse DST-aware ET clocks.

**Scope caveats:** gold-only; 2013–2026 Tick50 history; no true volume, spread, slippage or order-flow data; no broker/API access; no live execution. The holdout is consumed. Full composite GSI validation remains out of scope.

---

## 3. Reproduction

Run from `gold-step0a-research\` with Python 3.12 (on this host, `C:\Users\Administrator\AppData\Local\Temp\2\opencode\pyrun\python.exe`). Scripts are deterministic where seeded (`SEED = 20261225`) but bootstrap runtime is significant; the heavy intermediates are not needed to read results.

```powershell
$py = 'C:\Users\Administrator\AppData\Local\Temp\2\opencode\pyrun\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
& $py scripts/audit_input.py        # raw structural audit -> out/audit_tick50.json
& $py scripts/build_bars.py         # UTC 5m bars -> out/bars5m.csv, out/bars_meta.json
& $py scripts/quality_report.py     # quality summary and quality tables
& $py scripts/compare_sources.py    # Tick50 vs M5 vs Tick25
& $py scripts/research_features.py  # 36 features + 3 targets -> out/features_5m.pkl
& $py scripts/gsi_proxy.py          # GSI proxy + 4h return -> out/derived_features.pkl
& $py scripts/study_ab.py
& $py scripts/study_cd.py
& $py scripts/study_ef.py
& $py scripts/study_gh.py
& $py scripts/study_ij.py
& $py scripts/study_k.py
& $py scripts/study_l.py
& $py scripts/make_charts.py        # 10 SVGs -> out/charts/
& $py scripts/make_manifest.py      # rebuild manifest hashes/sizes
& $py scripts/package_deliverables.py  # rebuild manifest + zip + external .sha256
& $py -m unittest discover -s tests -v
```

Scripts: `audit_input.py`, `build_bars.py`, `quality_report.py`, `compare_sources.py`, `research_common.py`, `research_lib.py`, `research_features.py`, `gsi_proxy.py`, `study_ab.py`, `study_cd.py`, `study_ef.py`, `study_gh.py`, `study_ij.py`, `study_k.py`, `study_l.py`, `make_charts.py`, `make_manifest.py`, `package_deliverables.py`.

**Regenerating excluded files** (with a fresh run; requires the raw 438 MB input and several minutes):

- `out/bars5m.csv`: `scripts/build_bars.py`
- `out/features_5m_sample.csv`: `scripts/research_features.py`
- `out/features_5m.pkl`: `scripts/research_features.py`
- `out/derived_features.pkl`: `scripts/gsi_proxy.py` (after features exist; or it computes them via `Data.compute_derived()`)

The raw input files are never copied into the research folder; scripts reference them at their original host paths. Scripts must be run in the order above because later studies load the earlier outputs. The manifest records hashes/sizes; the archive is built from manifest-listed deliverables plus the manifest itself.

**Archive hash:** the zip's SHA-256 and byte count are recorded in `gold-step0a-research-deliverables.sha256` and the final delivery message, outside the archive (embedding a zip's own hash inside it is circular). Verify with `Get-FileHash .\gold-step0a-research-deliverables.zip -Algorithm SHA256` or `certutil -hashfile`.

---

## 4. Verification and tests

Run the suite from `gold-step0a-research\`:

```powershell
& $py -m unittest discover -s tests -v
```

The four test modules cover:

- **`test_data_integrity.py`** — raw Tick50/M5/Tick25 sizes and SHA-256, Tick50 header/placeholder structure, key audit metadata, 5m bar invariants (896,690 bars, 0 OHLC violations, timestamp alignment, raw counts, placeholder volume), quality metadata and grid consistency, sample CSV warm-up/targets, and that all 43 tables, 10 charts and metadata JSONs parse.
- **`test_methods.py`** — DST/session/trading-day rollover (17:00 ET), `contiguous`, quantile/rank/correlation helpers, `Data.select` embargo/same-split/non-overlap behavior on a synthetic grid, and BH-FDR synthetic cases.
- **`test_features_and_proxy.py`** — 36-feature/3-target dictionary, sample CSV warm-up/missingness, GSI proxy warm-up/robust z-score/clip/gap EMA/reset rules via synthetic `Data.compute_derived()` in a temporary directory, and `ret_240m`.
- **`test_deliverables.py`** — required files, candidate gates all NO-GO with expected passed-gate patterns, no G2/G3/G4 passes, cost rows all negative net 1 bp, proxy hit rates below 50% and below base up-share, global ledger 666 rows / 222 per split, holdout survivor set, manifest file presence/hash consistency, report status/disclosures, and zip integrity/exclusion checks when the archive exists.

The full suite validates the working folder on this host: it reads the raw inputs at their original paths and expects the excluded regenerable intermediates (`out/bars5m.csv`, `out/features_5m_sample.csv`, `out/features_5m.pkl`, `out/derived_features.pkl`) to exist with their manifest hashes, as in the working folder after reproduction. The tests do not need to load the heavy pickles, but they do check their sizes and hashes. Those files are not inside the portable archive, so an extracted copy needs them regenerated (and the raw inputs available) before the full suite can pass; the archive's own member hashes and exclusions are checked from the archive alone.

Raw/frozen integrity evidence (verified after all runs):

- `XAUUSD_Tick50_All.csv`: 438,698,340 bytes; SHA-256 `8712B7207529E60B4B42BFBDCD7B36467046E2EE127C95DFC0C40D6920E6F3E6`.
- `gsi-step0a\`: `git status --porcelain` empty; HEAD `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`; zip SHA-256 `CE1C81ABA9762D7A883B3A41F8D84D693415A7EB413766C3DFDFD3C0FFFB660A`; remote list empty.
- Prior deliverables zip: 22,312,884 bytes; SHA-256 `89C0F38F90179EAE267AF06609544F34755CB39DD9B50139710DEEBFC4AD1F5B`.

---

## 5. Git / remote status (blocker recorded, not bypassed)

- `gsi-step0a/` is a git repo on `main` at `2a44d421283aad0094b06abe7dcc73c83e4b5f9d`, **clean**, with **no remote configured**. It was not modified.
- `gold-step0a-research/` is **not a git repository**; neither is the workspace root `Default Project`. No repository or remote was invented or initialized.
- Git is not on the system `PATH`; read-only checks used a temporary extracted MinGit `2.56.1.windows.2`. No commit or push was performed for this research folder. Supplying an authorized clean GSI repository and remote is required before any commit/push; the portable zip is the delivery artifact for now.

---

## 6. Release / use restrictions

This package is **research evidence of a null result, not a trading system**. Do not deploy, paper trade, promote, tune on the consumed holdout, or modify `gsi-step0a` weights/configs/version status on the basis of it. The candidate specification is retained for reproducibility only. Any future confirmatory work requires fresh untouched data, resolved provenance/cost evidence, pre-registration and explicit owner sign-off as listed in `ROADMAP.md` and the specification.
