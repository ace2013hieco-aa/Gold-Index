# GSI Step 0A — Charting Workspace Phase 1 Audit Corrections (2026-12-27)

**Date:** 2026-12-27
**Status:** Three targeted audit defects on the Phase 1 data layer (commit `76e8a84`) were corrected in `96a7958`, and the remaining audit defect (`range` with gap buckets but no observed candles) was corrected in `ca2b94f`. **Phase 1 is still awaiting owner acceptance and re-audit.** **Phases 2–6 are NOT approved and NOT started.** **Step 0A remains pending owner review and is NOT approved.** No new functionality was added.

**Baseline:** `76e8a84ee8157092679bc4794df0dbb8024af28d` (`origin/main`; clean working tree).
**Correction commit:** `96a7958e7770c7d62fa773e3664ca1866452a53f` — `fix(charting): correct Phase 1 gap, rejection and freshness calculations`, pushed to `origin/main` (`76e8a84..96a7958 main -> main`). Its documentation commit is `69438a75a6f1b446f8cd9f2b48b2ef5c61522bbe`.
**Final correction commit:** `ca2b94fbf676055429dc8a83dfd69d14110fe6a0` — `fix(charting): report range from gap buckets when no candles are returned` (on `69438a7`), pushed to `origin/main` (`69438a7..ca2b94f main -> main`).
**Documentation/report commit:** the follow-up commit that updates this report, the specification, ROADMAP, README, REVIEWER_GUIDE and the Phase 1 report (pushed immediately after the final correction commit).

---

## 1. Defects corrected

| # | Location | Defect in `76e8a84` | Correction in `96a7958` |
|---|---|---|---|
| 1 | Gap reporting (`gsi/marketdata/candles.py`, `aggregate_candles`) | The gap span started at the first observed bucket even when `from` requested an earlier window, so empty buckets at the start of the requested range were omitted. The gap end also used the bucket containing a non-aligned cutoff, so an unclosed forming bucket could be reported as a whole missing bucket and a gap `end_utc` could be after the cutoff (and after `to` when `to` was later). `range.to_utc` could likewise extend into an unobserved forming bucket. | Gaps now cover missing buckets in the effective span: start at the requested `from` bucket boundary (unless `limit` truncation removes earlier buckets, then the first returned observed bucket), otherwise the first returned observed bucket. End at the last closed bucket allowed by `cutoff` and `to`; a bucket that is still forming at the cutoff is never counted as missing. The returned `range` covers returned observed buckets (including a forming candle) and reported gap buckets only. Empty bounded windows with elapsed closed buckets now report a gap (`gap_count`, `buckets_missing`) instead of silently omitting it. |
| 2 | Rejection summary (`gsi/marketdata/candles.py`, `aggregate_candles`) | `quality_summary.rejected_samples_by_reason` copied the cutoff-wide admission counts. It ignored the requested `from`/`to` window and did not match the window-scoped condition used for `state` `NO_VALID_OBSERVATIONS`. | `quality_summary.rejected_samples_by_reason` now counts rejected cycles whose bucket lies in the requested `from`/`to` window (`from <= bucket_start < to`), using the same window rule as the rejection state. For unbounded requests it includes rejections without a placeable timestamp. Per-candle rejection counts remain bucket-scoped, and the cutoff-wide `observations.rejection_reasons` block is unchanged. |
| 3 | Freshness calculation (`gsi/marketdata/gold_api.py`, `_freshness`) | `freshness.age_seconds` was `now - cycle_completed_at`; the provider source timestamp `updatedAt` was ignored. Because admission already allows up to 90 s source age at cycle completion, a price whose source timestamp was up to 180 s old could still be reported `LIVE` with the 90 s limit. | Freshness now uses the latest accepted observation's source timestamp (`updatedAt`): `age_seconds = max(0, now - source_time)`, and `state` is `LIVE` when `age_seconds <= limit_seconds`, otherwise `STALE`. `freshness` also exposes `latest_accepted_source_time_utc`; `latest_accepted_observation_utc` remains the availability (`cycle_completed_at`) time. The STALE warning wording states that the source timestamp exceeded the freshness limit. |
| 4 | `range` metadata with gaps only (`gsi/marketdata/candles.py`, `aggregate_candles`) | `range_block` was assigned only when `selected_keys` was nonempty. A bounded historical window with no observations but elapsed closed buckets returned `candles: []`, populated `gaps` and `quality_summary.missing_buckets > 0`, yet `range: null`, which contradicted the documented contract that `range` covers returned observed candles and reported gap buckets. The regression test `test_empty_bounded_window_reports_gap_not_candles` asserted `range is None`. | When no observed candles are returned but gaps are reported, `range` is now the combined gap extent: `from_utc` = first reported gap `start_utc`, `to_utc` = last reported gap `end_utc`. When neither candles nor gaps are returned, `range` stays `null`. Observed-candle behavior, UTC alignment, `from`/`to` filtering, cutoff handling, forming-bucket exclusion, limit truncation, gap compression and counts are unchanged. No candles are generated for missing periods; no interpolation, forward-fill or invented observations. |

## 2. Files changed

| File | Change |
|---|---|
| `gsi/marketdata/candles.py` | Gap span and closed-bucket clamping; returned `range` consistency; window-scoped rejection counts; removed the empty-selection `gap_count` override that hid bounded empty-window gaps. Final correction `ca2b94f`: when no candles are returned but gaps are reported, `range` is set to the combined gap extent; when neither exists, `range` stays `null`. |
| `gsi/marketdata/gold_api.py` | Freshness age measured from the latest accepted observation's source `updatedAt`; added `latest_accepted_source_time_utc`; updated STALE warning wording. |
| `tests/test_marketdata.py` | Updated freshness expectations; added 6 regression tests: source-timestamp freshness (including boundary and 80 s admission lag), leading gap with `from`, forming cutoff bucket never reported missing, aligned cutoff gap end, empty bounded window gap, and window-scoped rejection summary. Final correction `ca2b94f`: `test_empty_bounded_window_reports_gap_not_candles` now asserts `range == {from_utc: BASE+10m, to_utc: BASE+20m}`, and new `test_no_candles_and_no_gaps_keeps_range_null` confirms `range` stays `null` for an empty store and for a bounded window after the cutoff. |
| `tests/test_chart_api.py` | Updated freshness age expectations (source timestamp adds the fixture's 5 s source age). |
| `specifications/charting-workspace.md` | §20 implementation record updated; new §20.6 correction record. |
| `ROADMAP.md` | Phase 1 record, status and decision log updated for the 2026-12-27 correction. |
| `README.md`, `REVIEWER_GUIDE.md` | Test counts and Phase 1 notes updated; correction report linked. |
| `reports/2026-12-26-charting-workspace-phase1-data-layer.md` | Stale statements about gaps, rejection summary, freshness and counts corrected with a pointer to this report. |

Unchanged: `web/`, `configs/`, `gsi/server.py`, `gsi/db.py`, `gsi/engine.py`, `gsi/collector.py`, `gsi/providers.py`, runtime databases. No new endpoint, query parameter, field family, UI, dependency, data source or network call.

## 3. Verification

| Command | Result |
|---|---|
| `python -m pytest tests/test_marketdata.py tests/test_chart_api.py -q --tb=short` | **124 passed, 32 subtests passed** (after `ca2b94f`; was 123 after `96a7958` and 117 before the corrections; 7 regression tests added in total). |
| `python -m pytest tests/ -q --tb=short` | **377 passed, 120 subtests passed** (was 376 after `96a7958` and 370 before the corrections). |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 187 tests — OK** (the new tests are pytest functions, so the unittest count is unchanged). |
| `git diff --check` | Clean. |
| Scope check | `96a7958` changed only `gsi/marketdata/candles.py`, `gsi/marketdata/gold_api.py`, `tests/test_marketdata.py`, `tests/test_chart_api.py` (4 files, 239 insertions, 47 deletions). `ca2b94f` changed only `gsi/marketdata/candles.py` and `tests/test_marketdata.py` (2 files, 33 insertions, 1 deletion). |

Behavior checks covered by the new/updated tests:

- Source-time freshness: a cycle completed at `BASE` with `updatedAt = BASE - 80 s` is admitted, but at `BASE + 20 s` (`age = 100 s`) freshness is `STALE`; at `BASE + 10 s` (`age = 90 s`) it is `LIVE`.
- Leading gap: request `from = BASE` with first observation at `BASE + 15m` reports the three leading empty 5m buckets as a gap and sets `range.from_utc = BASE`.
- Closed-bucket clamp: with a non-aligned cutoff inside the `BASE + 10m` bucket, the gap ends at `BASE + 10m` (not after the cutoff), and the forming bucket is not counted as missing.
- Aligned cutoff: gap ends at the cutoff boundary and excludes the zero-elapsed next bucket.
- Window-scoped rejection reason counts exclude stale/failed cycles before `from` and after `to`; unbounded requests still include all cutoff-wide rejections.
- Empty bounded window with elapsed closed buckets: `state = NO_DATA_IN_RANGE`, `candles = []`, `forming_candle = None`, one gap from `BASE + 10m` to `BASE + 20m` with `buckets_missing = 2`, `quality_summary.gap_count = 1`, `quality_summary.missing_buckets = 2`, and `range = {from_utc: BASE + 10m, to_utc: BASE + 20m}` (the combined gap extent).
- Neither candles nor gaps: `range` remains `null` for an empty store and for a bounded window entirely after the cutoff (`test_no_candles_and_no_gaps_keeps_range_null`).
- Existing regression tests for leading gaps, trailing gaps, forming-bucket exclusion, aligned cutoff, limit truncation and empty stores keep their expected results (leading gap and observed-candle ranges still cover observed plus gap buckets; truncated responses still start `range` at the first returned observed bucket; empty-store and post-cutoff windows still return `range: null`).

## 4. Scope boundary

These are implementation corrections only. **Phase 1 does not authorize Phase 2 or any later phase.** No chart UI, chart library, indicators, drawings, workspace persistence, exhaustion ring/classifier, GSI model/weight/scoring change, new data source, collector cadence change, cTrader/broker connection, credentials/OAuth, paid/keyed endpoint or trading code exists. Phases 2–6 remain NOT approved and NOT started. **Step 0A remains pending owner review and is NOT approved.**

## 5. Commit hash and push evidence

**Correction commit (pushed):**

```text
96a7958e7770c7d62fa773e3664ca1866452a53f
fix(charting): correct Phase 1 gap, rejection and freshness calculations
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   76e8a84..96a7958  main -> main
```

**Final correction commit (pushed):**

```text
ca2b94fbf676055429dc8a83dfd69d14110fe6a0
fix(charting): report range from gap buckets when no candles are returned
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   69438a7..ca2b94f  main -> main
```

Local `main` matched `origin/main` at `69438a75a6f1b446f8cd9f2b48b2ef5c61522bbe` with a clean tree before the final correction. The documentation/report commit follows on `main` and is pushed immediately after; the final remote tip and working-tree status are recorded in the delivery message.
