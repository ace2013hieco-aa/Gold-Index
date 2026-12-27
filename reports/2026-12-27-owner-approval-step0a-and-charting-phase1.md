# GSI — Owner Approval Record: Step 0A and Charting Workspace Phase 1 (2026-12-27)

**Date:** 2026-12-27
**Type:** Documentation and governance update only. No implementation code, tests, schemas, configs, data, scoring, weights, collectors, endpoints or runtime state was changed.
**Baseline:** `main` at `7dfd97a23162a64ff7b4000d992b7f2931d92d3a` (`origin/main`, clean working tree).

---

## 1. Owner approval decisions (2026-12-27)

On 2026-12-27 the owner explicitly approved:

1. **Step 0A — GSI Browser-Based Intraday Feasibility Prototype** — completed and owner-approved.
2. **Charting Workspace Phase 1 — Data Layer**, including the final audited corrections — implemented, audited and owner-accepted.

The final Phase 1 correction commits covered by this acceptance are:

- `ca2b94fbf676055429dc8a83dfd69d14110fe6a0` — `fix(charting): report range from gap buckets when no candles are returned`
- `7dfd97a23162a64ff7b4000d992b7f2931d92d3a` — `docs(charting): record final Phase 1 range correction and validation`

No other work was approved on 2026-12-27.

---

## 2. Step 0A acceptance boundary

Step 0A is **COMPLETED and OWNER-APPROVED on 2026-12-27 as a feasibility prototype only**.

Within the acceptance boundary:

- The Step 0A deliverables recorded in `ROADMAP.md` and the dated reports: live collector, causal engine, forward outcomes, exploratory evidence, browser dashboard, permanent daily research archive, provenance labels, LIVE/SIMULATED isolation, simulated fixture, exports, source register, methodology specification, tests and documentation.
- The recorded technical limitations and constraints remain unchanged: polling-only history accumulation, provisional factors, synthetic USD basket (not ICE DXY), BLS calendar unavailable (HTTP 403, not bypassed), exploratory-only evidence, short serially dependent sample, unverified LIVE persistence inside Docker, local archive files, legacy/unvalidated historical research outputs, and coarse non-exchange session buckets.

Explicitly **outside** the Step 0A acceptance:

- This acceptance is **not** approval of GSI v1.0.
- It makes **no claim of predictive validity** and approves no significance claim.
- It does **not** approve factor expansion, weight finalization, calibration, production use, advisory use, trading or execution features.
- It does **not** approve Step 0B or any later stage.
- It does **not** approve Charting Workspace Phase 2 or later phases.

---

## 3. Charting Workspace Phase 1 acceptance boundary

Charting Workspace Phase 1 — Data Layer is **IMPLEMENTED, AUDITED and OWNER-ACCEPTED on 2026-12-27**.

Within the acceptance boundary:

- The Phase 1 data layer in `gsi/marketdata/` (`base.py`, `candles.py`, `gold_api.py`, `__init__.py`) and `gsi/chart_api.py`, with the two read-only routes in `gsi/server.py`: `GET`/`HEAD /api/market/status` and `GET`/`HEAD /api/market/candles`.
- The audited corrections: gap span and closed-bucket clamping, window-scoped rejection summary, source-timestamp freshness, and `range` from the combined gap extent when no observed candles are returned (and `null` only when neither candles nor gaps are returned).
- The data rules and limitations remain unchanged: sample-derived UTC candles only from stored `gold_usd` observations (`bar_basis: periodic_last_price_snapshots`, `volume: null`, `is_exchange_ohlc: false`), exactly five timeframes (`5m`, `15m`, `1h`, `4h`, `1D`), no interpolation/forward-fill/invented buckets, read-only SQLite, stored `meta.mode` isolation, no new data source or network call, and the deferred owner decisions (`low_coverage` threshold, display quality labels, caching).

Explicitly **outside** the Phase 1 acceptance:

- Phase 1 acceptance does **not** authorize Phase 2.
- Phases 2–6 remain **NOT approved and NOT started**.
- No chart UI or chart library, indicators, drawing tools, workspace persistence, exhaustion ring/classifier, five-timeframe summary/GSI panel UI, GSI scoring/model/weight/config change, collector cadence change, new data source, cTrader/broker connection, credentials/OAuth, paid/keyed endpoint or trading code is approved or started by this acceptance.

---

## 4. Explicitly excluded and still-unauthorized work

- GSI v1.0, production release, advisory use, predictive or skill claims.
- Step 0B — **NOT approved and NOT started**; no Step 0B implementation scope has been approved.
- Charting Workspace Phases 2–6 — **NOT approved and NOT started**; the open decisions in `specifications/charting-workspace.md` §16 remain unresolved.
- Factor expansion, weight finalization, historical warm-start/backtesting, operational productization, broker/cTrader/API integrations, market/execution features, and additional calendar/data integrations — all remain deferred and unauthorized.
- Nothing in this approval changes GSI scoring, models, weights, thresholds, schema, data sources, LIVE/SIMULATED isolation, freshness rules, rejection summary or the read-only server posture.

---

## 5. Next governance gate

Define and submit a bounded written scope for any subsequent GSI work and obtain explicit owner approval before implementation. Any Charting Workspace Phase 2 work also requires separate explicit owner approval and resolution of `specifications/charting-workspace.md` §16. Any further stage still must ship with versioned configs, updated methodology/source register, honest provenance labels, tests and a dated report.

---

## 6. Files changed and why

Documentation/governance only:

| File | Change and reason |
|---|---|
| `ROADMAP.md` | Status, Step 0A section and Phase 1 record set to COMPLETED/OWNER-APPROVED and IMPLEMENTED/AUDITED/OWNER-ACCEPTED on 2026-12-27; acceptance boundaries, next governance gate, preserved Phase 2–6 and Step 0B exclusions, and new decision-log row added. Existing decision history preserved. |
| `README.md` | Stale "pending owner review / Step 0A not approved" status corrected in the header, Phase 1 market-data section, repository status and documentation map; owner approval report linked; limitations wording updated without changing caveats. |
| `REVIEWER_GUIDE.md` | Known-limits items 1 and 12 updated from pending/unapproved to the 2026-12-27 acceptance boundaries; technical limits unchanged. |
| `specifications/charting-workspace.md` | Status, revision note, §15 plan status, §16 status note, §20 status and §20.5/§20.6 scope wording updated for owner acceptance; Phases 2–6 remain NOT approved and NOT started; technical content unchanged. |
| `specifications/GSI-browser-prototype-methodology.md` | Stale "not approved" wording updated to record Step 0A owner approval as a feasibility prototype only; not GSI v1.0 and not approved for production or advisory use. |
| `reports/2026-12-27-owner-approval-step0a-and-charting-phase1.md` | New dated report recording the owner decisions, both acceptance boundaries, excluded work, changed files, validation, commits and push evidence. |

Historical audit reports (`reports/2026-12-24-*`, `2026-12-25-*`, `2026-12-26-*`, `2026-12-27-charting-workspace-phase1-audit-corrections.md`) were **not** edited: their pending/unapproved statements were accurate on their dates and are preserved as history. Earlier dated reports that carry status notes were left unchanged for the same reason.

No implementation files, tests, schemas, configs, data, scoring, weights, collectors, endpoints or runtime state were modified.

---

## 7. Validation performed

- Approved-status consistency check across current-facing docs (`ROADMAP.md`, `README.md`, `REVIEWER_GUIDE.md`, `specifications/charting-workspace.md`, `specifications/GSI-browser-prototype-methodology.md`, `specifications/daily-research-archive.md`, `specifications/historical-dashboard.md`): no remaining "pending owner review", "awaiting owner acceptance" or "Step 0A not approved" claims for the current state; all current docs consistently state Step 0A completed/owner-approved (feasibility prototype only), Phase 1 accepted, Phase 2–6 and Step 0B not approved/not started, and no GSI v1.0 or predictive claim.
- Historical reports check: dated reports from 2026-12-24, 2026-12-25 and 2026-12-26 (and the 2026-12-27 Phase 1 audit-correction report) still record the pending status that was accurate when written; none was rewritten.
- `git diff --check`: clean.
- Scope check: `git status --short` shows only the six documentation/report files listed above.
- Report check: this report matches the owner's 2026-12-27 decision, cites the final Phase 1 correction commits, and states both acceptance boundaries and all exclusions.
- No test-suite run was needed or claimed for a documentation-only change; no CI result exists or is claimed.
- No implementation code, tests, configs, data or runtime state changed.

---

## 8. Commit hashes and push evidence

**Baseline:** `7dfd97a23162a64ff7b4000d992b7f2931d92d3a` (`origin/main`; clean working tree).

**Prior Phase 1 correction commits covered by the owner acceptance (already pushed before this update):**

```text
ca2b94fbf676055429dc8a83dfd69d14110fe6a0  fix(charting): report range from gap buckets when no candles are returned
7dfd97a23162a64ff7b4000d992b7f2931d92d3a  docs(charting): record final Phase 1 range correction and validation
```

**Documentation update commit (this governance update):**

```text
ed8cf7c9bd2bd6806a055769bd06923ae9203898
docs(governance): record owner approval of Step 0A and Charting Phase 1
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   7dfd97a..ed8cf7c  main -> main
```

This follow-up record commit adds the documentation commit hash and push output above to this report and is pushed immediately after. The final remote tip (expected to contain `ed8cf7c` plus this record commit) and the clean working-tree status are confirmed in the delivery message.
