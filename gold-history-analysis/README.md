# XAUUSD historical analysis and GSI gold-momentum replay

> **LEGACY / UNVALIDATED OUTPUTS (status as of 2026-12-26).** The original input CSV `C:\XAUUSD_Tick25_All.csv` is **not present in this workspace**, with no verified hash, size, recorder, licence or timezone metadata. Everything under `out/` (including `out/gsi_replay.pkl`, `out/summary_gsi.json`, `out/tables/`, `out/charts/`) and the findings in `REPORT.md` were generated **before** the MAJOR 7 effective-observation timing correction (`obs = bucket_start + 30s` for session/trading-day classification, EMA timing, baseline cutoffs and forward-outcome timing). They were **not recomputed** and must not be treated as validated under the corrected semantics. The original CSV remains read-only and absent; no historical results were fabricated or overwritten. See `data-sources/historical-input-manifest.json` and `out/LEGACY_UNVALIDATED.md`.
>
> The research scripts in `scripts/` have since been corrected: `build_dataset.py parse_ts()` rejects naive/invalid timestamps and requires explicit offsets; `gsi_replay.py` separates bucket-start labels from effective availability time; `gsi_evidence.py` emits no Wilson `ci95` columns and writes block-bootstrap sensitivity intervals instead. Synthetic tests validate the corrected code paths only; they are not historical validation.

Exploratory analysis of `C:\XAUUSD_Tick25_All.csv` (1,829,776 raw XAUUSD bars, 2025-06-15 23:59 UTC → 2026-04-15 02:53 UTC) and a research-only replay of the `gsi-momentum-baseline@0.1.0` rules on a 30-second close grid.

**Start with [REPORT.md](REPORT.md)** — it contains the full findings, tables, charts, method, caveats and reproduction commands.

## Scope and caveats

- **Research annex only.** Nothing in the frozen `gsi-step0a/` project (source, configs, exports, reports, git history or portable zip) was modified.
- `TickVolume` is always `25` and `Spread` is always `0.0`; neither field supports volume, liquidity or spread analysis.
- The file is XAUUSD only. The synthetic USD-basket (25%) and silver-confirmation (15%) factors cannot be tested here; the period also ends ~8 months before the Step 0A live export window.
- GSI results are in-sample and exploratory. Overlapping 30-second snapshots are not independent evidence; greedy non-overlapping samples and drift-adjusted no-skill baselines are reported alongside the overlapping results.
- The 2026-01-30 `−11.45%` daily close-to-close move is treated as a real end-of-week repricing (it persisted at the Sunday reopen), not a bad tick.

## Headline numbers

- **Market:** 214 completed trading days plus a final partial day (2026-04-15); first → last completed daily close 3,387.06 → 4,840.27 (**+42.9%**); annualised daily-close volatility **27.9%**; maximum drawdown **−19.25%**; worst day **−11.45%** (2026-01-30).
- **30-second grid:** 872,988 slots, 582,564 filled, 224 active segments, **99.28%** fill inside active segments; 224 gaps >120 s (164 daily 16:58 ET breaks, 5 early-close holidays, 45 weekend/holiday closures, 10 intraday outages).
- **GSI coverage:** same-session baseline scored **95.69%** of quoted cycles (557,480 / 582,564); `off_hours` received **0 / 23,872** scores. After all 214 reopens the first score arrived 60.0–80.0 minutes later (median 60.0).
- **Baseline key is not the blackout cause:** a continuous cross-session baseline scores only **90 more cycles** (95.71%) and does not remove the daily reopen wait; the 60-minute feature lookback against the 16:58–18:01 ET closure is the driver.
- **Directional evidence:** same-session hit rates 49.43% / 49.96% / 49.65% at 15 / 30 / 60 minutes vs drift-adjusted no-skill 49.89% / 49.90% / 49.90% (edges −0.47 / +0.05 / −0.25 pp). Continuous baseline: 49.51% / 50.05% / 49.80%. No reliable edge after drift.

## Folder contents

| Path | Contents |
|---|---|
| `REPORT.md` | Main report (findings, method, tables, charts, limitations) |
| `scripts/common.py` | Shared grid loading, ET session helpers, effective-observation timing helpers, quantiles, Pearson correlation, descriptive-only Wilson interval and validated block bootstrap |
| `scripts/quick_scan.py` | One-pass streaming integrity/cadence audit of the raw CSV |
| `scripts/build_dataset.py` | Raw CSV → 30-second UTC close grid, gaps, `dataset_meta.json` |
| `scripts/anomaly_check.py` | Extreme-move context scan (`out/anomaly_check.json`) |
| `scripts/analyze_market.py` | Descriptive market/session/daily/monthly/momentum statistics |
| `scripts/gsi_replay.py` | Research replica of the GSI gold-momentum baseline (both baseline modes) |
| `scripts/gsi_evidence.py` | Coverage, suppression, boundary, hit-rate, bucket, session evidence and block-bootstrap sensitivity (no Wilson CI output columns) |
| `scripts/make_charts.py` | Renders the six SVG charts embedded in the report |
| `out/` | Legacy/unvalidated grid (`grid30_close.csv`), replay pickle, JSON summaries, logs (not recomputed) |
| `out/tables/` | Legacy/unvalidated CSV tables used in the report |
| `out/charts/` | Six legacy SVG charts |

## Reproduce

The original CSV is absent from this workspace; the historical pipeline cannot currently be rerun from source. The commands below would require the original read-only CSV and would overwrite legacy outputs only after explicit owner approval. All scripts use only the Python standard library (Python 3.11+). From the project root:

```powershell
$py = 'C:\Users\Administrator\AppData\Local\Temp\2\opencode\tools\python\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
& $py gold-history-analysis\scripts\quick_scan.py > gold-history-analysis\out\quick_scan.log
& $py gold-history-analysis\scripts\build_dataset.py
& $py gold-history-analysis\scripts\anomaly_check.py
& $py gold-history-analysis\scripts\analyze_market.py
& $py gold-history-analysis\scripts\gsi_replay.py
& $py gold-history-analysis\scripts\gsi_evidence.py
& $py gold-history-analysis\scripts\make_charts.py
```

The raw input `C:\XAUUSD_Tick25_All.csv` is read-only and is not copied into this folder. It is not present in the current workspace, so the existing outputs remain legacy/unvalidated.
