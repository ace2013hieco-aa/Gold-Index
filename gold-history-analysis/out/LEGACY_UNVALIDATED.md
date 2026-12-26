# Legacy / unvalidated historical outputs

**Status as of 2026-12-26:** All files in this `out/` directory were produced before the MAJOR 7 effective-observation timing correction and the MAJOR 8/9 statistical/provenance corrections.

- The original input CSV `C:\XAUUSD_Tick25_All.csv` is **not present in the workspace**; no hash, size, recorder, licence or timezone is verified.
- Nothing here was recomputed or fabricated. The files are retained as legacy artefacts only.
- Do not treat these results (`summary_gsi.json`, `tables/*`, `charts/*`, `gsi_replay.pkl`, and the findings in `../REPORT.md`) as validated under the corrected timing semantics (`slot label = bucket start`; effective availability = `bucket start + 30 s`).
- Corrected scripts are in `../scripts/`; they are validated by synthetic regression tests only. Current evidence generation removes legacy Wilson `ci95` columns and reports exploratory block-bootstrap sensitivity intervals instead. In this legacy `tables/gsi_evidence.csv`, the misleading `hit_ci95_*` / `nonoverlap_ci95_*` headers were relabelled `legacy_descriptive_wilson_band_*` / `legacy_descriptive_nonoverlap_wilson_band_*` **without recomputation or value changes**; they are not inferential confidence intervals.
- Provenance and recomputation status: `data-sources/historical-input-manifest.json`. Dated audit report: `reports/2026-12-26-step0a-audit-corrections.md`.
