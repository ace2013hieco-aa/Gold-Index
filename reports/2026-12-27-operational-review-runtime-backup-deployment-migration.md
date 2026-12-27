# GSI — Operational Review: Runtime Backup, Deployment, Exposure and Migration (2026-12-27)

**Date:** 2026-12-27
**Type:** Read-only assessment and recommendation deliverable. No implementation changes.
**Status:** Assessment completed. **All operational policy recommendations are proposals awaiting owner decisions and are not approved.** No backup automation, retention cleanup, deployment change, network exposure change, authentication, TLS, schema/config change or migration implementation has been authorized, approved or started.
**Baseline:** `main` at `e96e41dc3711b4b1e9b55c3b31a343b2c3d36407` for this audit correction (original assessment baseline `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f`).
**Task:** Follow-up Item 2 — Operational Review, under bounded owner authorization (assessment and recommendation only).
**Audit correction (2026-12-27):** adds the read-only December 25 archive reconciliation (§4.5) and corrects configuration-provenance wording (§9.1) and restore-command syntax (§5.3, §5.5). No runtime data, archive or database was repaired or modified.
**OD-14 follow-up (2026-12-27):** separately authorized by the owner and **completed 2026-12-27**; full report `reports/2026-12-27-od14-december-25-archive-refresh.md`. The stale December 25 archive was preserved and refreshed from the LIVE database; see §4.6. §4.5 remains the original pre-refresh reconciliation evidence.

**How to read this report:** **Fact** = verified in repository code/config or in local read-only inspection on 2026-12-27. **Recommendation (proposal)** = proposed default awaiting owner decision, not approved. **Assumption** = stated but not verified. **Owner decision** = reserved to the owner (§12).

---

## 1. Executive recommendation

- **Deployment target (recommendation):** keep **local-only on the owner's workstation**, bound to loopback `127.0.0.1`. Do not expose the dashboard on a LAN or the public internet at the current stage. The application has no authentication, no TLS and no authorization controls.
- **Backup method (recommendation):** back up the live SQLite store with a **consistent online snapshot using the Python standard-library SQLite backup API** (or an equivalent supported SQLite backup command), never by plain-copying `runtime/live.sqlite3` while the server or collector is running in WAL mode. Back up the **whole `data/daily/` tree** (day folders plus `_audit/`, `_revisions/`, `_preserved/` if present) and verify it with the project's checksum verification.
- **Backup destination (recommendation):** keep at least one verified copy on a **separate device and preferably off the machine** (encrypted external drive or owner-chosen encrypted storage), not only on the same disk or in the git repository. Finalized archives and their revisions/audit log must never be auto-deleted.
- **Proposed defaults awaiting owner approval:** automatic backup after each UTC day finalizes plus a periodic database snapshot (for example every 6 hours while collection runs); retention 30 daily + 12 monthly database snapshots; RPO ≤ 6 hours for the database and ≤ next-day backup for archives (archives can also be rebuilt from an intact database); RTO ≤ 1 working hour; quarterly restore drill plus a drill after schema or config changes. These are proposals only.
- **Migration policy (recommendation):** add explicit schema-version checking at open (fail closed on mismatch), versioned ordered migration steps, a verified pre-migration backup and a restore-based rollback. No migration framework exists today; implementation needs a separate bounded authorization.
- **Verified current state (facts; original review plus OD-14 follow-up):** the live database is intact (`PRAGMA quick_check` = `ok`, expected mode `LIVE`, `schema_version` = `1`); 3 live daily archives exist with valid checksums. `2026-12-23` and `2026-12-24` are `FINALIZED` and reconcile exactly with the database. At the original review `2026-12-25` was `OPEN` and **stale** — its valid content ended at cycle ID 4321 / 2026-12-25T12:24:50.931797Z while the database held 317 later cycles through ID 4638 / 15:04:21.576181Z (§4.5). Under separately authorized OD-14 it was preserved and refreshed on 2026-12-27 to `PROVISIONAL` with 30,169 records, 402 pending outcomes and cycle 4638, exactly reconciling with the database (§4.6; `reports/2026-12-27-od14-december-25-archive-refresh.md`). No archive exists for `2026-12-26` or `2026-12-27`; no server was listening on ports 8765 or 8770 at inspection time; no backup tooling or backup scripts exist in the repository.
- **December 25 archive finding (fact; archive recovery completed under OD-14):** at the original review the archive was stale against the live database, not corrupt and not merely misunderstood: its checksums were valid for its stored content, but later database records were absent. Under explicit owner authorization dated 2026-12-27, OD-14 preserved the stale archive, refreshed `data/daily/2026-12-25` using the existing archive implementation and verified the result. **The historical root cause remains not conclusively proven** because the external bridge source was not found; the evidence supports, but does not prove, that the out-of-repo bridge wrote directly to SQLite without the repository archive-sync path. OD-14 did not approve any general backup or operational policy; see §4.6 and the OD-14 report.

---

## 2. Scope and explicit non-goals

**Authorized scope (this task only):**

1. Assess backup and retention of `runtime/live.sqlite3` and `data/daily/`.
2. Assess the deployment target: local-only, container or server.
3. Assess host binding, network exposure and security boundaries.
4. Assess database schema and configuration-version migration/recovery policy.

**Explicit non-goals (not authorized; none performed):**

- No backup creation, backup automation, retention cleanup, file deletion or archive modification.
- No database write, initialization, migration, repair, rebuild, checkpoint, `VACUUM`, collector run, archive export/finalization or configuration change.
- No schema, scoring, weight, config, data-source, collector-cadence or endpoint change.
- No host-binding, firewall, Docker/container, authentication, TLS, reverse-proxy or remote-access change.
- No Docker LIVE persistence test.
- No Step 0B, no Charting Phase 2, no GSI v1.0, no cTrader/broker/paid/key-gated integration.
- No implementation of any recommendation in this report.

---

## 3. Repository and runtime baseline; evidence sources

### 3.1 Repository baseline (facts)

- Branch `main`, latest commit `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f` (`docs(governance): record approval update commit hash and push evidence`); `origin/main` recorded at the same commit; working tree clean before this report.
- Application `GSI Step 0A` version `0.1.0`. Two model configs: `configs/gsi-free-composite@0.1.0.json` (SHA-256 `d3a5e4e3...2004e002`) and `configs/gsi-momentum-baseline@0.1.0.json` (SHA-256 `6974a4d1...e9c887a36`).
- `Dockerfile` uses `python:3.12.10-slim-bookworm`, runs as unprivileged user `10001:10001`, declares `VOLUME ["/app/runtime", "/app/data"]`, `EXPOSE 8765`, and starts with `CMD ["python", "run.py", "run", "--host", "0.0.0.0", "--port", "8765"]` (inside the container).
- `runtime/` and `data/daily/` plus `data/simulated/daily/` are gitignored local state. The committed sample archive `data/sample/daily/2026-12-23/` is SIMULATED format evidence only.

### 3.2 Inspections performed (facts)

- `ix map .` ran for orientation (reported 113 files, 26 regions, plus a tool graph warning that 1 of 7 file patches failed to commit; no repository file changed).
- Read the operational documentation and code: `ROADMAP.md`, `README.md`, `REVIEWER_GUIDE.md`, `specifications/daily-research-archive.md`, `specifications/charting-workspace.md`, `gsi/db.py`, `gsi/config.py`, `gsi/archive.py`, `gsi/collector.py`, `gsi/cli.py`, `gsi/simulate.py`, `gsi/server.py`, `run.py`, `start.bat`, `start.sh`, `Dockerfile`, `.dockerignore`, `.gitignore`, `tools/verify_archive.py`.
- Local runtime inspection on 2026-12-27 from the project workspace `D:/Software/gsi-step0a`:
  - Read-only SQLite connections for `runtime/live.sqlite3` and `runtime/simulated.sqlite3` using URI `mode=ro` plus `PRAGMA query_only=ON`. Only `SELECT` and read-only `PRAGMA` statements were executed.
  - File sizes, timestamps, SHA-256 hashes, `meta.mode`, `schema_version`, table counts, time spans, config hashes and outcome status counts were read.
  - `PRAGMA quick_check(1)` on the live database returned `ok`.
  - Archive folders were inspected read-only: manifests, lifecycle states, record counts, `checksums.sha256` against actual file SHA-256, absence of extra files, audit log events, and revision/preservation directories.
  - `netstat -ano` was filtered for ports 8765 and 8770; `icacls` was read for inherited Windows permissions.
  - Temporary inspection scripts were placed outside the project and deleted afterwards.

### 3.3 Read-only safeguards and observed side effect (facts)

- Live database SHA-256 before and after inspection: `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281` (identical). Main file size and modification time were unchanged; the `-wal` file was unchanged (0 bytes).
- Opening a WAL-mode database read-only updated the modification time of `runtime/live.sqlite3-shm` (the SQLite shared-memory index file; 32,768 bytes). No database content, WAL content or archive file was changed.
- No backup was created. No collector, archive sync, finalizer, rebuild, migration or server was started. No file inside the project was written except this report and the documentation updates in §13.

### 3.4 Evidence that could not be obtained or is not proven

- No backup files or backup jobs were observed in the repository or project workspace. Whether backups exist elsewhere (another disk, cloud, scheduled task, machine-level backup service) was **not** inspected and is **not** assumed. A backup is only proven by a successful restore test.
- The reason no data was collected after `2026-12-25T15:04:21.576181Z` was not investigated; the absence of a listener on 8765/8770 shows no server was running at inspection time.
- Windows ACLs were read for the database file and one archive directory only; other files inherit similar directory permissions.
- Docker was not exercised and no live Docker verification was performed (see §7).

---

## 4. Verified database and archive inventory

### 4.1 Live operational database — facts

| Property | Observed value |
|---|---|
| File | `runtime/live.sqlite3` |
| Size | 120,483,840 bytes (about 120.5 MB) |
| SHA-256 | `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281` |
| File modification time | 2026-12-25 18:34:29 +0330 |
| Related files | `runtime/live.sqlite3-wal` = 0 bytes; `runtime/live.sqlite3-shm` = 32,768 bytes |
| Stored `meta.mode` | `LIVE` |
| Stored `meta.schema_version` | `1` |
| `PRAGMA journal_mode` | `wal` |
| Page size / page count / freelist | 4,096 bytes / 29,415 pages / 0 free pages |
| `PRAGMA quick_check(1)` | `ok` |
| Tables | `meta`, `raw_cycles`, `snapshots`, `outcomes`, `context_cache`, `sqlite_sequence` |
| Row counts | `raw_cycles` 3,900; `snapshots` 7,800; `outcomes` 19,578; `context_cache` 4; `meta` 15 |
| Observation span | 2026-12-23T17:12:13.919925Z to 2026-12-25T15:04:21.576181Z |
| Snapshots by config | `gsi-free-composite@0.1.0` 3,900 rows, hash `d3a5e4e385fc9b26da477da54956fa8344417e5382a2df0f5382bc1d2004e002`; `gsi-momentum-baseline@0.1.0` 3,900 rows, hash `6974a4d1081acb60f3e243508cdd40456a2fa3e457e71e5d8803adce9c887a36` |
| Outcomes by status | `RESOLVED` 18,065; `UNRESOLVED` 1,111; `PENDING` 402 |
| Notable `meta` keys | `archive_checkpoint:2026-12-23`, `archive_checkpoint:2026-12-24`, `archive_checkpoint:2026-12-25`, `archive_last_sync_utc`, `snapshots_generation`, `outcomes_generation`, `snapshots_digest:<config_id>` for both models; no `config_identity:` keys were present at inspection |

### 4.2 Simulated store — facts (only as needed for separation and backup risk)

- `runtime/simulated.sqlite3`: 18,497,536 bytes; stored `meta.mode` = `SIMULATED`; `meta.schema_version` = `1`; `PRAGMA journal_mode` = `wal`; `-wal` 0 bytes, `-shm` 32,768 bytes; `raw_cycles` 600 rows; `outcomes` 2,700 rows. Separate file path and mode label from the live store.
- `data/simulated/daily/2026-12-23/`: life cycle `FINALIZED`, mode `SIMULATED`, `simulated: true`, total records 15,900, 8 files, checksums match, separate `_audit/audit.jsonl` (event `finalized`). Simulated tree total: 20,311,205 bytes.
- `gsi/simulate.py` resets only the dedicated simulated database files (`simulated.sqlite3`, `-wal`, `-shm`) after a filename guard; the compact `meta.mode` guard in `gsi/db.py` refuses to open a store under the wrong mode.

### 4.3 Live daily archives — facts

| Date folder | Lifecycle | Mode | Records | Size (bytes) | Checksums | Notes |
|---|---|---|---|---|---|---|
| `data/daily/2026-12-23` | `FINALIZED` | `LIVE` | 21,948 | 27,548,131 | match, 8 files | `finalized_utc` 2026-12-25T11:20:39.853158Z; audit event `finalized` |
| `data/daily/2026-12-24` | `FINALIZED` | `LIVE` | 53,261 | 66,329,998 | match, 8 files | `finalized_utc` 2026-12-25T11:20:39.853158Z; audit event `finalized` |
| `data/daily/2026-12-25` | `OPEN` | `LIVE` | 21,320 | 26,796,532 | match, 8 files | `finalized_utc` null; `pending_outcomes` 407; `updated_utc` 2026-12-25T12:25:06.246509Z; `last_cycle_id` 4321 |

- Total `data/daily/`: 120,674,969 bytes.
- Record counts per day cover `raw_market_data.jsonl`, `source_health.jsonl`, `gsi_snapshots.jsonl`, `factor_observations.jsonl`, `forward_outcomes.jsonl`; each day also has `configuration.json`, `manifest.json`, `checksums.sha256`.
- Model config hashes in all three manifests match the two current configs listed above; `database_schema_version` = `1`; `application_version` = `0.1.0`.
- `data/daily/_audit/audit.jsonl` (308 bytes) has two events: `finalized` for `2026-12-23` and `2026-12-24` (mode `LIVE`).
- No `_revisions/` and no `_preserved/` directories exist under `data/daily/` at inspection.
- No archive folders exist for `2026-12-26` or `2026-12-27`. The `2026-12-25` day has ended (UTC), yet its archive is still `OPEN` with 407 pending outcomes; no archive sync/finalization ran after 2026-12-25.
- Derived exports: `exports/live/` 8,964,847 bytes; `exports/simulated/` 3,685,999 bytes (not authoritative).

### 4.4 Authoritative versus derived data (facts)

- **Authoritative operational store:** SQLite (`runtime/live.sqlite3`, or `runtime/simulated.sqlite3` for the isolated demo). Raw cycles are stored first; snapshots and outcomes are rebuilt from them.
- **Derived research evidence:** daily archives under `data/daily/` and `data/simulated/daily/`, written from committed SQLite records only. They are deterministic exports; a lost or damaged archive can be regenerated from an intact SQLite store by the explicit, audited `archive --regenerate --date ... --reason ...` command. Finalized archive folders are immutable; changed canonical content is written to `_revisions/` with an audit entry, and damaged finalized folders are never silently overwritten.
- **Derived and disposable:** `exports/live/`, `exports/simulated/` (can be regenerated), dashboard caches (in memory), logs, screenshots. Code, configs and the SIMULATED format sample are tracked in git.
- If SQLite is lost but archives remain, archived days stay readable; new collection starts a fresh live store (confirmed in `gsi/cli.py` / `gsi/db.py`: `run` initializes the live database when missing).
- Live and simulated state stay isolated by path, by the stored `meta.mode` guard, by manifest `mode`/`simulated` flags, and by separate audit logs/revisions.

### 4.5 December 25 archive reconciliation (read-only audit correction, 2026-12-27)

This reconciliation was performed after an adversarial audit asked why the December 25 archive showed `OPEN`, `updated_utc` `2026-12-25T12:25:06.246509Z`, `pending_outcomes` 407 and `last_cycle_id` 4321 while the database held later data and 402 total pending outcomes. **Method:** read-only SQLite connection (`mode=ro`, `PRAGMA query_only=ON`), read-only inspection of archive JSONL/manifest/checksum files, and read-only inspection of runtime logs and database metadata. No archive sync, writer, repair or regeneration was called; no runtime file content was changed (only the `-shm` modification time changed from the read-only WAL open; see §14).

**A. Stored database checkpoint and sync metadata (facts):**

- `meta.archive_last_sync_utc` = `2026-12-25T12:25:06.246509Z`.
- `meta.archive_checkpoint:2026-12-25` = `archive_date` `2026-12-25`, `lifecycle_status` `OPEN`, `last_cycle_id` 4321, `last_exported_utc` `2026-12-25T12:25:06.246509Z`, `record_counts` `{raw_market_data.jsonl: 6544, factor_observations.jsonl: 3272, gsi_snapshots.jsonl: 1636, forward_outcomes.jsonl: 3324, source_health.jsonl: 6544}`, `record_ids_sha256` `d87c859be3308abd9a80030b099004fcd8331c2ad7dc1ffb65061f769da1260b`, `content_sha256` `c5c7a6a5ae2c59452654a7fc2600ff011a955a76706ad596e62796f3642878bb`. The stored meta checkpoint has no `pending_outcomes` key (only the manifest checkpoint carries 407); the checkpoints for `2026-12-23` and `2026-12-24` also lack that key in `meta`.
- `meta.last_collect_utc` = `2026-12-25T15:04:21.581905Z`; `meta.collector_source` = `gold-api-live`; `meta.last_import_utc` = `2026-12-24T04:06:25.815575Z` (not late); `meta.last_rebuild_utc` = `2026-12-25T05:52:18.152245Z` (before the archive update).
- `raw_cycles` total: 3,900 rows, IDs 1–4638, span `2026-12-23T17:12:13.919925Z` to `2026-12-25T15:04:21.576181Z`. Sources: `gold-api-live` 2,593 rows (IDs 2046–4638, 2026-12-24T04:27:54Z to 2026-12-25T15:04:21Z) and `raw-jsonl-import` 1,307 rows (IDs 1–2045, 2026-12-23T17:12:13Z to 2026-12-24T04:05:47Z).
- `archive_checkpoint:2026-12-23`: `FINALIZED`, last_cycle_id 1554, content hash `70b7ce89...47a21`, `last_exported_utc` `2026-12-25T11:20:39.853158Z`; `archive_checkpoint:2026-12-24`: `FINALIZED`, last_cycle_id 3503, content hash `b773f676...7f3019`, same `last_exported_utc`.

**B. Database checkpoint versus on-disk manifest 2026-12-25 (facts):**

| Field | Database meta checkpoint | Archive manifest | Match |
|---|---|---|---|
| `last_cycle_id` | 4321 | 4321 | yes |
| `record_counts` | raw 6,544; factor 3,272; snapshots 1,636; outcomes 3,324; health 6,544 | identical | yes |
| `pending_outcomes` | no key stored in meta checkpoint | 407 | not comparable (meta key absent; manifest value matches archived records) |
| `record_ids_sha256` | `d87c859b...1260b` | `d87c859b...1260b` | yes |
| `content_sha256` | `c5c7a6a5...878bb` | `c5c7a6a5...878bb` | yes |
| `last_exported_utc` / `updated_utc` | `2026-12-25T12:25:06.246509Z` | `2026-12-25T12:25:06.246509Z` | yes |

The checkpoint, manifest and on-disk files are mutually consistent. Recomputing from the archive files gives the same `record_ids_sha256` (`d87c859b...1260b`) and `content_sha256` (`c5c7a6a5...878bb`); all 8 files match `checksums.sha256`, with 21,320 record IDs (all unique). So the archive was written correctly at 12:25:06Z for the database state at that time; it is simply out of date now.

**C. Database date-scoped values versus archive contents (facts):**

| UTC date | DB raw cycles (max ID, latest `completed_at`) | DB snapshots (latest `as_of`) | DB outcomes joined via snapshots | Archive record counts | Archive latest raw/snapshot content | Verdict |
|---|---|---|---|---|---|---|
| 2026-12-23 | 816 (1554, 23:59:47.595936Z) | 1,632 (23:59:47.595936Z) | RESOLVED 3,996 | raw 6,528; factor 3,264; snapshots 1,632; outcomes 3,996; health 6,528 | last cycle 1554; matches DB | Current and `FINALIZED` (reconciles exactly) |
| 2026-12-24 | 1,949 (3503, 18:55:22.185926Z) | 3,898 (18:55:22.185926Z) | RESOLVED 9,276; UNRESOLVED 1,107 (total 10,383) | raw 15,592; factor 7,796; snapshots 3,898; outcomes 10,383; health 15,592 | last cycle 3503; matches DB | Current and `FINALIZED` (reconciles exactly) |
| 2026-12-25 | 1,135 (4638, 15:04:21.576181Z); first 05:31:29.825728Z | 2,270 (15:04:21.576181Z; 1,135 cycles × 2 configs; 1,733 evaluated) | PENDING 402; RESOLVED 4,793; UNRESOLVED 4 (total 5,199) | raw 6,544; factor 3,272; snapshots 1,636; outcomes 3,324; health 6,544; total 21,320 | last raw `2026-12-25T12:24:50.931797Z`, cycle ID 4321; snapshots 818 cycles × 2 configs | **Stale** (missing later records) |

- **Archive 2026-12-25 exact contents:** raw records 6,544 = 818 cycles × 8 endpoints; snapshots 1,636 = 818 cycles × 2 configs; factor observations 3,272; forward outcomes 3,324 (RESOLVED 2,913, UNRESOLVED 4, PENDING 407; all 3,324 have `outcome_recorded: true`, so **no synthesized pending outcome records** are present in this archive; `computed_at` max `2026-12-25T12:25:06.246509Z`, `resolved_ts` max `2026-12-25T12:24:50.931797Z`, `target_ts` max `2026-12-25T13:24:50.931797Z`).
- **Database 2026-12-25 records present after the archive cutoff:** cycle IDs **4322–4638** (317 cycles, all source `gold-api-live`), from `2026-12-25T12:25:21.794204Z` to `2026-12-25T15:04:21.576181Z`. Database day cycles with ID ≤ 4321 = 818, latest `2026-12-25T12:24:50.931797Z` (exactly the archive cutoff); ID > 4321 = 317. Database snapshots for those late cycles = 634 (625 evaluated, 9 suppressed), and outcomes for late snapshots = 1,875 (PENDING 402, RESOLVED 1,473).
- **Missing records from the stale archive:** raw observations **+2,536**, source-health **+2,536**, snapshots **+634**, factor observations **+1,268**, forward outcomes **+1,875**; **total +8,849** records. An in-memory read-only build projection from the current database (`build_day_content`; no write/publish function called) gives desired counts raw 9,080; factor 4,540; snapshots 2,270; outcomes 5,199; health 9,080 = **30,169** records, versus the archived 21,320; desired lifecycle **`PROVISIONAL`** with 402 pending outcomes and `last_cycle_id` 4638 (the day has ended and 402 pending outcomes remain), and a different content hash (`eea74271...f83564`) from the archived `c5c7a6a5...878bb`. The 9 suppressed late snapshots explain why 634 new snapshots produce 1,875 outcomes (625 × 3 horizons).
- **Archived outcome statuses are also older than the database:** the archive shows 407 `PENDING` outcomes for the 818 archived cycles; in the current database, outcomes joined to snapshots at `as_of <= 2026-12-25T12:24:50.931797Z` have 0 `PENDING` (they have since resolved). The **402-versus-407 pending difference is a time-scope difference, not a discrepancy**: 407 was the day-scoped pending count at the 12:25:06Z archive snapshot; 402 is the current database total (all 402 are in the 2026-12-25 day) after later resolution and new cycles. No synthesized PENDING records exist in this archive.

**D. Logs and write-path evidence (facts):**

- `runtime/archive_live.log` records a manual/CLI sync at `synced_at` `2026-12-25T11:20:39.853158Z` that created `2026-12-23` (`FINALIZED`), `2026-12-24` (`FINALIZED`) and `2026-12-25` (`OPEN`, then 1,382 snapshots / 5,528 raw rows), written=3, unchanged=0, revisions=0, integrity_errors=0. No log file entry was found for the later 12:25:06Z update.
- `runtime/live-bridge-current.out.log` (1,094 lines) records a custom process `bridge started | root=D:\Software\gsi-step0a | live_db=... | transport=curl.exe(Schannel)` from 2026-12-25 09:22:43 +0330 and `bridge live poll` lines that continue through the last stored cycle `2026-12-25T15:04:21.576181Z` (local 18:34:29). Its line format differs from `gsi/collector.py`, it logs no archive activity, and it contains no `archive`, `error` or `fail` lines. `runtime/live-bridge-current.err.log` is 0 bytes. The bridge source script is not present in the repository (`find` found only its log/PID/raw JSONL files under `runtime/`).
- `runtime/raw_polls_bridge.jsonl` has 2,373 cycles from `2026-12-24T08:36:08.241148Z` to `2026-12-25T15:04:21.576181Z` (last matches the DB last cycle). Its raw content was not printed or modified.
- No `archive error`, `INTEGRITY_ERROR`, `recovered_after_interruption` or `revision_recorded` log evidence exists in available logs; `data/daily/_audit/audit.jsonl` has only the two `finalized` events for 2026-12-23 and 2026-12-24.
- **Repository code behavior (facts):** `gsi/collector.py` `collect_once()` sets `source="gold-api-live"`, `last_collect_utc` and `collector_source`, then calls `archive.sync_archives(...)` for the observed date after each successful poll; archive exceptions are caught and logged as `archive error: ...` without stopping collection. `gsi/archive.py` `_compute_lifecycle()` returns `OPEN` only before the UTC day ends; after day end it returns `PROVISIONAL` while pending outcomes remain or the finalization window has not elapsed, then `FINALIZED`. `_sync_day_locked()` rebuilds and publishes an outdated `OPEN` archive and updates the checkpoint when synchronization runs successfully.

**E. Conclusion supported by the evidence:**

- **Explanation supported: the archive is stale and missing later database records** (option: archive is stale and missing later database records). `2026-12-25` contains every database record up to cycle ID 4321 / `2026-12-25T12:24:50.931797Z` and nothing later; the database has 317 later cycles through ID 4638 / `2026-12-25T15:04:21.576181Z`. The archive is also lifecycle-stale: it is still `OPEN`, while current database content would compute `PROVISIONAL` (pending 402). `2026-12-23` and `2026-12-24` are current and reconcile exactly.
- **Rejected:** “archive contains all current database data but the timestamp/status was misunderstood” — false; 317 cycles / 8,849 records are missing.
- **Not conclusively identified:** the exact reason synchronization did not run/update after 12:25:06Z. The post-cutoff cycles carry `source = gold-api-live` and `collector_source = gold-api-live`, and the external `bridge` polling process (not in the repository) is the observed writer through the last cycle. A normal in-repo `collect_once()` would call archive sync and log an archive error on failure; no archive error is present in available logs. The evidence is therefore **insufficient to distinguish** between (a) the out-of-repo bridge bypassing the normal archive-sync path and (b) an archive sync failure whose error was not captured; “archive synchronization failed” is not proven, and “later database writes bypassed the normal archive-sync path” is plausible but not proven.

**F. Data-integrity / continuity risk and follow-up:**

- **Impact:** historical archive views for 2026-12-25 show data only through 12:24:50Z; 2h39m27s of stored live observations (317 of 1,135 cycles for that day, 27.9%) and the resolution updates of archived outcomes are absent from the archive. If the SQLite store were lost now, those later cycles and outcome updates could not be recovered from this archive; the raw bridge JSONL file exists locally but was not verified as a complete substitute and is not an archive. The existing archive files are internally valid (checksums match, no integrity error), and finalized days 2026-12-23/24 are unaffected. The archive is not `FINALIZED`, so correcting it does not require rewriting immutable evidence, but the correction is a write.
- **Follow-up required:** a **separate bounded operational task with explicit owner authorization** is needed to (1) determine why the bridge/live write path did not keep the archive synchronized (bridge code is outside the repository), (2) run the normal archive synchronization for `2026-12-25` from an intact, backed-up database state and verify the resulting `PROVISIONAL` archive counts/lifecycle/checkpoint, and (3) confirm the collector/bridge path actually calls archive sync on every successful cycle. This correction task did **not** repair, regenerate, sync, finalize or modify any archive, database, log or runtime file.

### 4.6 OD-14 follow-up — December 25 archive preservation and refresh (completed 2026-12-27)

**Historical note:** §4.5 above records the original read-only reconciliation and the state before OD-14. Its statements that the archive was stale and that follow-up awaited authorization were accurate at that time and are kept unchanged. This section records the separately authorized OD-14 recovery. Full evidence and root-cause analysis are in `reports/2026-12-27-od14-december-25-archive-refresh.md`.

- **Authorization and scope:** the owner authorized OD-14 on 2026-12-27 for investigation, preservation of the stale archive, refresh of `2026-12-25` only using the existing archive implementation, verification, and documentation. It did not authorize any general backup policy, backup automation, retention cleanup, deployment, schema migration, network exposure, Step 0B, Charting Phase 2 or later work, or any other pending owner decision.
- **Root-cause finding (not conclusively proven):** the external bridge was not running at inspection; no bridge source or startup/scheduled-task entry was found in inspected locations. `runtime/live-bridge-current.out.log` shows 317 post-cutoff cycles (2,373 poll cycles total) with no `archive`, `error`, `fail`, `exception` or `sync` lines; `.err.log` is 0 bytes. The repository `collector.collect_once()` calls `archive.sync_archives(resolve=False)` and logs `archive error:` on failure. The archive's last update at `2026-12-25T12:25:06.246509Z` (files written `12:25:14Z`) is consistent in timing with a one-off LIVE server startup catch-up (`runtime/test-live-8781.log`, last written `12:25:47Z`; `cmd_run()` runs archive catch-up before serving), but the exact process is not proven. The bridge implementation is absent, so the evidence cannot prove whether the bridge bypassed archive sync or called and swallowed an error.
- **One-time safety snapshot (outside Git):** `D:/Software/gsi-step0a-od14-recovery/od14-live-safety-20261227T074820Z.sqlite3` (120,483,840 bytes; SHA-256 `0430acd328b3bd6a725a5f0410f13ca9a8bcc2b010640dcc197a5c04ffbc6f76`; JSON note and `.sha256` sidecar alongside). Created from the LIVE database with the standard-library SQLite online backup API from a read-only connection; no plain file copy, checkpoint or vacuum. Verified read-only: `mode` `LIVE`, `schema_version` `1`, `quick_check` `ok`, row counts and table digests equal to the source baseline, all 15 pre-refresh `meta` values equal, and snapshot SHA-256 matches its sidecar. The snapshot hash differs from the live main-file hash because the backup API writes a fresh SQLite image; logical contents were verified. Retained; not a general backup policy.
- **Preserved stale archive:** `data/daily/_preserved/2026-12-25/20261227T074859Z-pre-OD14-refresh/archive/` contains exactly the original eight archive files, with `preservation-note.json` alongside the `archive/` folder (not inside it). All preserved file hashes match the original; `archive.verify_archive` on the preserved copy returned `ok=true`, lifecycle `OPEN`, 8 files, zero errors; preserved manifest matches the original (`OPEN`, `updated_utc` `2026-12-25T12:25:06.246509Z`, cycle 4321, 21,320 records, content hash `c5c7a6a5...878bb`, checksum-file SHA-256 `cacba9c9...bd95c`). No `.staging-*` or `.backup-*` folders existed before the refresh.
- **Refresh method:** preconditions were verified (healthy LIVE database, verified snapshot, verified and preserved original archive, no active writer/listener, projection calculated, no staging/backup evidence). Current configs were loaded; the database was opened through normal `gsi.db.connect(..., mode=LIVE)`; `archive.sync_day(root, conn, configs, db.MODE_LIVE, "2026-12-25", now=2026-12-27T07:49:46.963708Z, check_finalized=True)` was called once for `2026-12-25` only. `resolve_outcomes()` was **not** called. No archive CLI write path, `run`, `collect`, `rebuild`, `export` or `simulate` command was run; no archive file or checkpoint was hand-edited. Result: `status=PROVISIONAL`, `changed=true`, `wrote=true`, `repaired=false`, `revision_recorded=false`; archive lock file `data/daily/_locks/2026-12-25.lock` created; no audit event (not finalized).
- **Before/after archive:** `OPEN` 21,320 records / cycle 4321 / pending 407 / content hash `c5c7a6a5...878bb` → `PROVISIONAL` 30,169 records (raw 9,080; factor 4,540; snapshots 2,270; outcomes 5,199; health 9,080) / cycle 4638 / pending 402 / content hash `eea74271...f83564`, record-ID hash `423c7c66...6363d`. Added 8,849 records: 317 cycles (IDs 4322–4638), 2,536 raw, 2,536 health, 634 snapshots, 1,268 factor and 1,875 outcomes. `updated_utc`/`last_exported_utc` = `2026-12-27T07:49:46.963708Z`; `created_utc` stays `2026-12-25T11:20:39.853158Z`; `finalized_utc` null.
- **Verification:** `archive.verify_archive(data/daily/2026-12-25, expected_date="2026-12-25", expected_mode="live")` returned `ok=true`, `PROVISIONAL`, zero errors. A fresh read-only projection matched the manifest exactly on all record counts, total, `last_cycle_id`, `pending_outcomes`, lifecycle, `content_sha256`, `record_ids_sha256` and every content-file SHA-256. All 317 late cycles 4322–4638 are present; 30,169 record IDs are unique; outcomes PENDING 402 / RESOLVED 4,793 / UNRESOLVED 4; all outcomes have `outcome_recorded: true`.
- **Database changes:** table counts before and after are identical (`raw_cycles` 3,900; `snapshots` 7,800; `outcomes` 19,578; `context_cache` 4; `meta` 15) and content digests for `raw_cycles`, `snapshots` and `outcomes` are unchanged. Only two SQLite metadata keys changed: `archive_checkpoint:2026-12-25` (now `PROVISIONAL`, cycle 4638, pending 402, record counts, content/record-ID hashes, `last_exported_utc` `2026-12-27T07:49:46.963708Z`) and `archive_last_sync_utc` (`2026-12-27T07:49:46.963708Z`). Main DB file SHA-256 changed from `224e70e5...0cca281` to `259895a9...12db2` because the metadata write was checkpointed on close; file size stayed 120,483,840 bytes and WAL remained 0 bytes. No raw observations, snapshots, outcomes, configs, collector metadata or schema changed.
- **Other dates and mode isolation:** all 16 files of `2026-12-23` and `2026-12-24` matched their pre-refresh SHA-256 hashes; both remain `FINALIZED`; `_audit/audit.jsonl` unchanged. Only `2026-12-25` changed, plus the `_preserved/` copy and `_locks/` lock file. Simulated archive/store untouched; LIVE and SIMULATED remain separate.
- **Remaining risks:** historical root cause unproven (bridge source absent); if the same external bridge resumes without archive sync, future archives could become stale again; `2026-12-25` remains `PROVISIONAL` (402 pending outcomes) until a future authorized sync; defense copies must not be deleted without separate owner cleanup authorization. No general backup policy or external-service management was approved.

---

## 5. Backup architecture recommendation

All items in this section are **recommendations (proposals)** requiring owner approval.

### 5.1 What a backup must contain

1. **A consistent snapshot of `runtime/live.sqlite3`** plus a small sidecar metadata record: backup UTC time, application version, stored `schema_version`, stored `meta.mode`, file size, SHA-256, and the result of a read-only `PRAGMA quick_check`/`integrity_check` on the backup copy.
2. **The complete `data/daily/` tree**, preserving relative paths, including `_audit/` and any `_revisions/` and `_preserved/` folders. Finalized days are the primary historical evidence.
3. A **backup-set manifest** listing every included file/day with SHA-256, archive lifecycle states, and archive verification results. This manifest distinguishes a complete backup from a partial copy.
4. **Optional:** `exports/live/` (derived; recreate with `export`), logs, and the isolated simulated store/archives. If simulated data is backed up, keep it in a **separate prefix/folder** (for example `simulated/`) and never mix it with live backups. The deterministic simulated fixture is regenerable from its fixed seed, so backing it up is low priority.

### 5.2 WAL mode and why plain file copy is unsafe (facts + recommendation)

- **Fact:** `gsi/db.py` sets `PRAGMA journal_mode = WAL` and `synchronous = NORMAL` on every connection. In WAL mode, committed transactions are appended to `live.sqlite3-wal` and are only folded into the main file by a checkpoint.
- **Fact:** at inspection, `-wal` was 0 bytes and the live database had no active writer. That is a lucky state, not a guarantee: the collector and server normally keep connections open and commit frequently (every poll cycle).
- **Consequence:** plain-copying only `runtime/live.sqlite3` while the server/collector is active can omit committed WAL content or copy a file mid-write (inconsistent/torn copy). Including `-wal` and `-shm` in a plain copy is also unsafe while writers are active, and WAL/shared-memory re-use can defeat naive copy ordering.
- **Recommendation:** use the **SQLite online backup API** (Python standard-library `sqlite3.Connection.backup`, or `sqlite3 .backup` / `VACUUM INTO` via a SQLite connection) as the primary method while the application runs. This reads through SQLite and produces a transactionally consistent destination database that includes committed WAL content. Write to a temporary file, verify it, then atomically rename it into the backup set.
- **Alternative (offline):** stop the server and collector cleanly (closing connections checkpoints/retires the WAL), confirm the process stopped, then copy the database file; if a non-empty `-wal` remains, copy the database file together with its `-wal` and `-shm` as a matched set using SQLite-aware tooling, or checkpoint through SQLite first. Plain copy of an active database is not acceptable.
- **Never** run manual `PRAGMA wal_checkpoint`, `VACUUM` or repair against the production database as part of an unapproved operational change.

### 5.3 Daily archive backup handling (recommendation)

- Copy whole day folders with relative paths preserved, plus `_audit/` and all revision/preservation folders. Do not hand-edit any archived file.
- Exclude transient `.staging-*` / `.backup-*` publication folders if any exist; they are interrupted-publication residue, not archive evidence. The day folder itself is published by directory rename and verified before publish, so a present day folder should be complete.
- `FINALIZED` days are immutable: after the first verified copy, they can be skipped or copied incrementally on later backups, but a periodic re-verification is still recommended. `OPEN` and `PROVISIONAL` days change as outcomes mature, so copy them fresh on each backup (or copy after catch-up finalization). Never overwrite a finalized archive with a different version; a later correction is a `_revisions/` folder plus audit entry.
- After every copy, verify the backed-up copy with the project's read-only verification (`archive.verify_archive`, `python run.py archive --root <backup-copy-root> --verify`, or `tools/verify_archive.py <folder>`) and compare lifecycle/record counts with the manifest. `--root` is an option of the `archive` subcommand, not a top-level option.

### 5.4 Interruption, partial copies and integrity verification (recommendation)

- Stage every backup in a temporary location; mark it complete only after all checks pass, then publish by atomic rename and update the backup-set manifest. On interruption, delete or quarantine the partial staging copy; never treat it as a valid backup. Keep the last verified backup until a new one is verified.
- Verify database backups read-only: `PRAGMA quick_check` (or `integrity_check`), expected `meta.mode == "LIVE"`, expected `schema_version`, expected table counts and row counts, and SHA-256 against the sidecar metadata. Verify archive backups with SHA-256/checksum verification and manifest field checks; verify that every expected UTC archive date is present in the backup and that the set matches SQLite `archive_checkpoint:<date>` entries and/or the UTC dates present in `raw_cycles`.
- Add a simple backup status record (for example a JSON or text log next to the backup set) so a human can detect the last successful backup time, verified dates, and any warnings. No monitoring/alerting system exists today; this can start as a manual checklist.

### 5.5 Restore and restore drills (recommendation)

- Restore the database only while the server and collector are stopped. Put the verified snapshot into `runtime/live.sqlite3` with no stray `-wal`/`-shm` from a different database state (clean removal or matched movement handled by SQLite), then verify `meta.mode`, `schema_version`, `quick_check`, row counts and recent timestamps before starting the collector. **Starting `run` while the database is missing creates a fresh empty live store**, so restore before starting the app.
- Restore the archive tree by copying `data/daily/` back to the same relative path; verify with `python run.py archive --verify` from the restored project root (or `python run.py archive --root <restored-root> --verify`); this is read-only. Do not copy live archives into `data/simulated/daily/` or the reverse.
- Test restores on an isolated copy, not production: copy the project to a temporary folder `<temp-copy>` and place the backup inside that copy. `--root` is defined on individual subcommands, not on the top-level parser; valid examples are `python run.py status --root <temp-copy> --json` and `python run.py archive --root <temp-copy> --verify`. `status` opens SQLite in read-write mode even for reporting, so **never** point `status --root` at the production runtime during a restore drill; `archive --verify` is read-only. A drill can also use `tools/verify_archive.py <folder>` and read-only SQLite checks. The committed sample archive can be used to rehearse archive verification without any live data.
- Proposed drill cadence: quarterly, and after any schema, config or backup-tool change (owner decision).

---

## 6. Proposed retention and recovery targets

All values below are **proposals awaiting owner approval**, not existing decisions.

| Item | Proposed default | Rationale and trade-offs |
|---|---|---|
| Backup frequency / triggers | Automatic after each UTC day becomes finalizable (for example first catch-up after about 01:01 UTC, when the 60-minute horizon + 90-second tolerance has passed), plus a live database snapshot every 6 hours while the collector is active, and after any schema/config change | Daily-only backups could lose up to a day of live observations; 6-hourly snapshots reduce loss to hours at small storage cost (database is about 120 MB at inspection). More frequent snapshots (for example every 30 minutes) reduce RPO further but add I/O and versions to manage |
| Archive backup | Copy the archive tree with each backup; re-copy `OPEN`/`PROVISIONAL` days, keep verified copies of all `FINALIZED` days | Archives are smaller than the DB when compressed per day and are the human-readable evidence; finalized days are immutable so copies stay valid |
| Backup destination | Separate physical disk and at least one encrypted copy off the machine (owner-chosen storage) | Same-disk copies do not survive disk failure or machine loss. Cloud/remote storage adds credentials and privacy decisions; offline media adds manual handling |
| Encryption / access control | Encrypt off-site or removable backups; restrict backup destination and `runtime/` + `data/daily/` ACLs to the owner account (and administrators); keep credentials out of the repository | Protects research evidence and any future account identifiers; adds key-management overhead. Offline/cloud encryption is a decision for the owner |
| Retention (proposed) | Keep 30 daily + 12 monthly database snapshots; keep at least one verified copy of every archive day indefinitely; never auto-delete original archived days, `_revisions/` or `_audit/` | Balances forensic history with disk use (current project drive has ample space; data will grow). Retention cleanup is a separate future authorized task; until approved, nothing is deleted automatically |
| RPO (proposed) | Database ≤ 6 hours of observation loss with 6-hourly snapshots (≤ 1 day if only daily); archives ≤ next backup or rebuildable from an intact database snapshot | Trades snapshot frequency against how much recent live evidence can be lost. Archive loss is less severe because archives are deterministic exports; a database loss is more severe because new collection cannot backfill missing polls |
| RTO (proposed) | ≤ 1 working hour to restore and verify on the same or a replacement machine (local copy + verification; grows with archive size; measure in a drill) | Restore is mostly file copy plus `quick_check` and archive checksum verification; the current data size is small |

**Handling each archive state in retention/backup:** `OPEN` and `PROVISIONAL` are copied fresh and may change; `FINALIZED` is immutable and kept; revisions (`_revisions/`) and `_preserved/` forensic copies are preserved with the audit log; `INTEGRITY_ERROR` is detected by verification and restored from a verified copy or regenerated only through the explicit audited command. Never silently overwrite historical finalized evidence.

---

## 7. Deployment comparison and recommended target

| Criterion | A. Local-only workstation (Windows/Linux) | B. Container | C. Remote server/VPS |
|---|---|---|---|
| Operational complexity | Lowest; Python 3.12+ and a browser only; `start.bat`/`start.sh` | Medium; image build, volumes, Docker daemon, platform differences | Highest; OS hardening, service management, firewall, updates, TLS/reverse proxy, auth |
| Availability / reliability | Runs only when the workstation is on and the app is running; no service manager by default | Restart policies possible; still depends on host and volumes | Highest uptime potential, but needs monitoring and maintenance |
| Data persistence / backup | `runtime/` and `data/daily/` local gitignored files; backup path is local disks/removable media; clear but manual | Named or bind-mounted `/app/runtime` and `/app/data`; without both volumes `--rm` recreation loses state; backups must copy from volumes or bind mount | Persistent disk/block storage needed; snapshots/provider backups; more backup options but also cost/ops |
| Filesystem permissions / mounts | Inherited Windows ACLs currently allow `Authenticated Users` modify and `Users` read on `runtime/` and `data/daily/` — broad; should be restricted | Runs as unprivileged `10001:10001`; volume ownership and host UID mapping must be managed; `.dockerignore` excludes runtime/exports/generated archives; sample included | Linux service account and SSH/host ACLs; needs explicit hardening |
| SQLite suitability / concurrency | Good: single app process, collector thread + short-lived HTTP connections, single writer process; WAL + 30 s busy timeout | Good if one container instance only; SQLite is inside the container volume — no multi-container concurrent shared access | Works for one server and one writer, but hosting adds network latency/concurrency and multi-user risk; SQLite is a single-host store |
| Network exposure / attack surface | Loopback only by default; lowest | Container `CMD` binds `0.0.0.0` inside the container (required for port publishing); host publishing choice is critical — `-p 127.0.0.1:8765:8765` is loopback only, `-p 8765:8765` exposes all host interfaces | Public IP unless firewall restricts; app has no auth/TLS → high risk |
| Update / recovery | Simple: pull/checkout code, restart process; restore by file copy | Rebuild image, recreate container on same volumes; rollback by previous image + volumes | Deploy/rollback pipelines, OS patching; higher chance of config drift |
| LIVE / SIMULATED separation | Separate files/folders and mode guard, easy to keep separate | Separate volumes/trees inside container; easy to mix if mounts are wrong | Same paths but must be careful with service user and backups |
| Practical consequences for the current Python server/collector | Single process runs threaded HTTP server (read-only GET/HEAD), background collector thread at :15/:45 UTC, startup archive catch-up; no auth/TLS; designed for local use | Existing Dockerfile works for SIMULATED persistence (verified); **LIVE capture inside Docker remains unverified** (2026-12-26 container TLS handshake timeouts `0/8` endpoints). Would need a separate bounded Docker validation task | Would require authentication, authorization, TLS termination/reverse proxy, rate limiting, logging and possibly a read-only service account; none exists and all are out of current scope |

**Recommendation (proposal): A — local-only workstation.** It matches the documented threat model and server design, keeps today's verified data paths and backups simple, and avoids unverified Docker LIVE collection and unauthenticated remote exposure. Choose B only after a separate Docker LIVE-capture validation task using the committed scripts, with explicit volume backup and loopback publishing. Do not choose C at the current stage.

---

## 8. Host binding and network exposure findings

### 8.1 Verified binding defaults (facts)

- `gsi/cli.py`: `DEFAULT_HOST = "127.0.0.1"`, `DEFAULT_PORT = 8765`; `run` accepts `--host` and `--port`.
- `gsi/server.py`: `create_server(..., host: str = "127.0.0.1", port: int = 8765)`; `GSIServer` is a `ThreadingHTTPServer`; request logging is silent unless `GSI_HTTP_LOG=1`.
- `start.bat` and `start.sh` call `run.py run` without `--host`, so the default loopback binding applies.
- `Dockerfile` `CMD` passes `--host 0.0.0.0 --port 8765` inside the container and declares `EXPOSE 8765`. The Dockerfile comment explicitly warns not to publish to `0.0.0.0` on untrusted networks because the API is unauthenticated; README examples use `-p 127.0.0.1:8765:8765` for loopback publishing.
- At inspection time, no TCP listener existed on ports 8765 or 8770 on this machine.

### 8.2 Security controls present and absent (facts)

- **Present:** read-only `GET`/`HEAD` method policy (other methods return JSON 405 with `Allow: GET, HEAD`); static-file whitelist; strict Content-Security-Policy for HTML; security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`); `Cache-Control: no-store`; Python version disclosure suppressed; `GET /api/context?refresh=1` rejected; Phase 1 market endpoints open SQLite read-only (`mode=ro`, `query_only=ON`) and validate stored `meta.mode`; archive file reads verify integrity and return errors for damaged folders.
- **Absent:** no authentication, login, session, API key, authorization/roles, TLS/HTTPS, CORS headers, rate limiting, or access audit logging. Request logging is off unless an environment variable is set.
- **Important nuance:** ordinary server handlers open SQLite through `db.connect(...)`, which is a read-write connection (`PRAGMA journal_mode = WAL`, `CREATE TABLE IF NOT EXISTS`, potential initial `meta` insert, archive checkpoints during write paths). The HTTP surface has no write routes, but the server process has filesystem/DB write capability. OS file permissions are therefore a real boundary. Error responses can include exception class/message text (including paths) to a local client.
- **File permissions observed (facts):** on Windows, `runtime/live.sqlite3` inherits `BUILTIN\Administrators` full, `NT AUTHORITY\SYSTEM` full, `NT AUTHORITY\Authenticated Users` modify, `BUILTIN\Users` read. `data/daily/2026-12-24` has similar inherited directory permissions. This is broader than needed for single-user local operation.

### 8.3 Exposure recommendation (proposal)

- Preserve the **default local-only posture**: loopback `127.0.0.1` only. Do not change host binding, firewall rules, Docker publishing or startup defaults.
- `127.0.0.1` is reachable only from the local machine. `0.0.0.0` listens on all interfaces (subject to firewall); in Docker it is the in-container bind needed for publishing, and the safe host publish is `-p 127.0.0.1:8765:8765`. Publishing `-p 8765:8765` exposes to the LAN/all interfaces.
- LAN-only access is **not** a safe substitute for authentication: any LAN client could read endpoints and any browser on the LAN could reach the unauthenticated service. If the owner later wants LAN or remote access, require explicit approval of an exposure model plus at minimum authentication/authorization, TLS (or a TLS reverse proxy), firewall allow-listing, restricted OS permissions, and review of logging — all new scope.
- Public internet exposure is **not recommended** and must not be enabled without a dedicated security scope. No remote access is approved.
- Later (separately authorized) hardening consideration: restrict `runtime/` and `data/daily/` ACLs to the owner account/administrators; run the server without write access except through the collector/explicit CLI paths; review error-message detail exposed to clients.

---

## 9. Schema and configuration migration policy

### 9.1 Current mechanisms (facts)

- **Database schema version:** `gsi/db.py` defines `SCHEMA_VERSION = 1`. `db.connect()` opens/creates the database file, sets `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, `busy_timeout = 30000`, `foreign_keys = ON`, executes `CREATE TABLE IF NOT EXISTS` for `meta`, `raw_cycles`, `snapshots`, `outcomes`, `context_cache` (and indexes), and enforces `meta.mode` against the requested mode. Stored `meta.schema_version` is written with `INSERT OR IGNORE` only when a new database is initialized (when no `meta.mode` row exists).
- **No migration framework:** no code reads or compares the stored `schema_version` with `SCHEMA_VERSION` on open; no migration scripts, ordered migration list, migration-history table or rollback logic exist. An existing database with an unexpected/older/newer schema version is not rejected. `CREATE TABLE IF NOT EXISTS` can add missing tables but cannot add missing columns or transform data. A schema change would today require a code change and manual database work, with no safe startup check.
- **Startup behavior:** `run.py run` validates/initializes the live DB (`db.connect`, creating an empty store if missing), runs an archive catch-up sync that can write/finalize old UTC days before serving (exceptions are caught and the server still starts), warms the read cache, and starts the collector thread unless `--no-collector`. Starting against a newer/older database is not blocked.
- **Configuration identity:** model configs are JSON files validated by `gsi/config.py`; `config_id = model_id@model_version`; effective SHA-256 is computed from canonical JSON. The SQLite `snapshots` table stores `config_id`, `config_sha256` and the snapshot payload metadata (which carries model/config identifiers and hashes). The SQLite `outcomes` table does **not** have a `config_sha256` column or an embedded configuration column: it stores `config_id` and outcome fields, and its snapshot row (joined by `cycle_id` and `config_id`) is the provenance link for its outcomes. Daily archives preserve configuration data and hashes separately in `configuration.json`, and also carry `config_id`/`config_sha256` in archive snapshot and outcome records and `model_config_hashes` in the manifest. `db.register_config_identity` records `config_identity:<config_id>` in `meta` and rejects a changed hash for the same `config_id` with `ConfigIdentityError`; parameter changes require a new `model_version` and `config_id`. In the current live DB no `config_identity:` meta keys were present at inspection (snapshot rows carry the hashes; the guard initializes on the next write from the existing single stored hash per config).
- **Config directory limitation (fact):** `load_configs` rejects duplicate `model_id` values across config files, so only one version of a given model can be loaded from `configs/` at a time. Historical version provenance is preserved in archived `configuration.json`, snapshot payloads and config hashes, not by loading multiple versions concurrently.
- **Archive provenance:** every daily archive freezes public model configs and hashes in `configuration.json`; manifest records `application_version`, `database_schema_version`, `model_config_hashes`. `verify_archive` checks manifest fields, checksums, counts and lifecycle, but does not require `database_schema_version` to match the current code. Archived historical files remain readable plain JSON/JSONL even without a database.
- **Documentation corrections:** README previously said a changed config hash would replace that model's snapshots while provisional, which contradicted the code's config-identity guard; the sentence was corrected in the original review commit `1dfa3a3` (§13). `specifications/daily-research-archive.md` says "Existing schema, migrations and incremental persistence are unchanged" and refers to "the existing `runtime/` copy procedure"; in the actual code there is no migration framework and no scripted online backup procedure. No policy was changed there; wording should be updated once the owner approves an operational policy.

### 9.2 Recommended migration policy (proposal; not implemented)

1. **Explicit schema-version tracking:** every database carries `meta.schema_version` (already present). On open, read it before any write and compare with the code's supported version. Define supported behavior for missing/unknown/newer versions.
2. **Fail closed:** if migration is required but not authorized/possible, or the database is newer than the code, refuse to open/serve/collect with a clear error and no schema change. Do not silently initialize or alter an existing database. (Today `run` will create a fresh database if the file is missing; after this policy, a missing database should be an explicit operator decision on live mode, or clearly logged.)
3. **Versioned, ordered migration steps:** represent schema changes as numbered, deterministic, forward-only steps (for example `1→2`, `2→3`) shipped with code, with a migration history record. Reversibility is not assumed; rollback is restore-from-backup unless a step explicitly provides a safe down-path.
4. **Pre-migration consistent backup:** before any migration, take and verify a consistent SQLite snapshot (as in §5) and record its hash and schema version. Keep the old binary/commit available for rollback pairing.
5. **Migration validation:** run the migration in a controlled single-writer state, then validate stored schema version, expected tables/columns, row counts of preserved tables, `PRAGMA integrity_check`/`quick_check`, mode label, and a read-only smoke check of key payload builders. Run a dry run on a restored copy before touching the live store.
6. **Failure handling and rollback:** on validation failure, stop and do not serve/collect; restore the pre-migration backup (or roll back only if the step is genuinely transactional) and verify again. Never modify finalized archives; archive outputs are versioned exports and any changed historical result follows the revision workflow. LIVE and SIMULATED databases migrate separately under their own `meta.mode` guards; never mix them.
7. **Config version/hash provenance:** keep the immutable `config_id@model_version` + SHA-256 identity rule; changes require a new model version/config file. Keep old config payloads in archives; if future code needs multiple versions loaded at once, design and approve that separately. Never edit a released config in place.
8. **Startup behavior:** on startup, if the stored schema version is not supported, print a clear operator message and exit non-zero without touching the database or archives. Archive catch-up sync must run only after schema compatibility is confirmed. No automatic migration executes unless shipped and approved in a bounded task.

---

## 10. Failure-mode analysis

| # | Scenario | Impact | Detection | Prevention | Recovery |
|---|---|---|---|---|---|
| 1 | Workstation or VPS disk failure | Loss of the live DB, daily archives and any same-disk backups; collection stops | OS/boot errors, missing files, SMART/disk alerts | Off-machine verified backups; separate disk; document restore steps; keep code/configs in git | Rebuild/replace disk or machine, restore code/configs at matching commit, restore latest verified DB snapshot and archive tree, verify, then resume collection |
| 2 | Accidental deletion of `runtime/live.sqlite3` | Full operational live store lost (~3,900 cycles / 120 MB at inspection); archives remain readable; **starting `run` creates a fresh empty live DB** | Missing file; `run.py status` shows not initialized; archive dates no longer match DB checkpoints | Restricted ACLs; verified backups; stop before restoring; avoid starting app on missing store | Stop server/collector, restore the latest verified DB snapshot to `runtime/live.sqlite3` (with consistent WAL handling), verify `meta.mode`/schema/counts and archive consistency, then start; if no backup exists, start fresh only knowingly (archives preserve historical evidence; raw cycles cannot be backfilled from polling) |
| 3 | SQLite corruption or incomplete WAL handling | Unreadable or partially updated DB; committed WAL records missing from a naive copy; app errors | `PRAGMA quick_check`/`integrity_check` failures, SQLite `SQLITE_CORRUPT`/`BUSY` errors, count/timestamp anomalies, backup hash mismatch | Online backup API instead of active plain copy; clean shutdown; do not delete/mix `-wal`/`-shm` manually; periodic integrity check on backups | If live DB corrupts: stop app, preserve the damaged files for diagnosis, restore verified snapshot and verify; if only archives survive, keep historical archive access and start fresh only after explicit decision; never overwrite finalized archives |
| 4 | Incomplete or damaged daily archive | A day fails verification; dashboard/API refuses the day; evidence gap until repaired | `verify_archive` checksum/manifest/count errors; missing day folder; integrity badge; audit `integrity_error_detected` | Atomic staged publish with pre-publish verification; backups with checksums; do not hand-edit archive files; never overwrite finalized days | Restore the verified day folder from backup; if damaged finalized day and intact SQLite exists, use explicit audited `archive --regenerate --date ... --reason ...` (writes `_preserved/` and audit); damaged OPEN/PROVISIONAL is repaired from SQLite with audit; if SQLite is also lost, restore archive backup |
| 5 | Backup job interruption / partial copy | Incomplete backup could be mistaken for valid; restore fails or loses data | Temp/partial marker, missing backup-set manifest or hash, `quick_check`/checksum verification failure, missing expected dates | Stage to temp, verify, atomic rename, manifest marker with counts/hashes; keep previous verified backup until new one verifies; log last success | Discard/quarantine partial output, retry backup, continue relying on last verified backup; investigate disk/lock cause before retrying |
| 6 | Restore from outdated database/config version | Current code or configs may not match restored DB; writes may fail (config identity/schema assumptions) or app may behave unexpectedly | Stored `schema_version`, `application_version` in archive manifests, config hashes, `config_identity`/snapshot hashes; manual comparison | Record app commit, schema version and config hashes in backup metadata; fail-closed schema check (recommended); restore code at matching commit or approved migration first | Stop app; pair restored DB with matching code/config commit (from git) or apply approved migration after backup; verify schema/mode/integrity and archive consistency; do not start collector against a mismatched store |
| 7 | Unauthorized public network exposure | Unauthenticated read access to dashboards, exports, configs, diagnostics; privacy and integrity risk; server process has DB write capability | Unexpected `0.0.0.0` bind, `-p 8765:8765` publish, firewall/port-forward rule, external scan, access from non-local client | Keep loopback default; Docker publish on `127.0.0.1`; host firewall default deny; never port-forward without an approved security scope; request logging review | Disconnect/block the port/firewall rule, stop the server/container, confirm loopback binding, review exposed data and (if any suspicious access) treat files as untrusted and verify/restore from backup; add auth/TLS only under later approval |
| 8 | LIVE/SIMULATED data accidentally mixed | Synthetic data treated as live evidence, or live data contaminating isolated demo; research record invalidated | Mode mismatch errors from `db.connect`/`meta.mode`; manifest `mode`/`simulated` checks; dashboard SIMULATED banner; `verify_archive --mode` | Separate stores/trees/exports/backup prefixes; hard stored-mode guard; explicit `--simulated`; never copy simulated files into live paths or the reverse; separate audit logs | Stop app, identify affected files by `meta.mode`, manifest and audit log, quarantine them, restore the correct verified live backup, never hand-merge; document any contaminated evidence |
| 9 | Failed schema migration | Partial schema/data change; app errors or silent data loss | Migration validation failure, integrity check failure, startup errors, unexpected schema version/columns | Pre-migration verified backup; ordered versioned steps; transactional where possible; dry run on restored copy; fail-closed checks | Roll back only if safe; otherwise restore pre-migration backup and previous code commit, verify `schema_version`/integrity/archives, fix migration in a new authorized task |
| 10 | Loss of local machine while archives exist only on that machine | All local live history and archives lost; repository still has code/configs and SIMULATED sample only | Machine unavailable; backup inventory shows no off-machine copy | Maintain encrypted off-machine backup of DB snapshots and the full archive tree (including `_audit/`, `_revisions/`, `_preserved/`); test restores | On a new machine, clone the repository at the recorded commit, restore the archive tree to `data/daily/` and the verified DB snapshot to `runtime/live.sqlite3`, verify archives and database, then start (use `--no-collector` initially if desired) |

---

## 11. Risks, trade-offs and unresolved questions

**Assumptions (not verified):**

- No existing external backup or scheduled task was found in the repository; backups outside the project folder may exist but are unproven until restored.
- Live collection stopped after the last stored cycle 2026-12-25T15:04:21.576181Z (the bridge log also ends at that cycle); the reason collection stopped was not investigated.
- Windows ACL inheritance is assumed representative for other `runtime/` and `data/` files; only the DB and one archive day were checked.
- The proposed backup timings and storage sizes assume continued single-user local operation and modest data growth; growth must be measured as archives accumulate.

**Risks and trade-offs:**

- **No backup automation exists now:** a machine or disk failure today can lose all live evidence not copied manually. Implementing automation is a new bounded task after owner decisions.
- **WAL active-copy hazard:** plain file copying is the easiest mistake to make. Any future backup script must use the SQLite backup API and verify copies.
- **Broad local permissions:** inherited Windows ACLs allow `Authenticated Users` modify; combined with an unauthenticated loopback service this is acceptable only for a trusted single-user workstation.
- **Unverified browser-network assumptions:** loopback `127.0.0.1` is accessible to local processes and local users; a local shared machine could access the dashboard.
- **Archive 2026-12-25 stale risk (archive refreshed under OD-14 on 2026-12-27; historical root cause still open):** at the original review the archive was valid only through cycle ID 4321 / `2026-12-25T12:24:50.931797Z`, missing 317 later cycles (IDs 4322–4638), 634 snapshots and 8,849 records total, with older pending statuses (§4.5). Under explicit owner authorization, OD-14 preserved the stale archive in `_preserved/` and refreshed `2026-12-25` from the LIVE database with the existing `archive.sync_day()`; the refreshed archive verified as `PROVISIONAL` with 30,169 records, 402 pending outcomes and cycle 4638, and matches a fresh database projection exactly (§4.6; OD-14 report). The exact reason sync did not update after 12:25:06Z is **not conclusively proven** (external bridge source absent). If the same external bridge later writes without archive synchronization, future archives can again become stale. Finalized days 2026-12-23 and 2026-12-24 are current and unaffected; the one-time snapshot and preserved archive remain on disk.
- **No schema compatibility guard:** a future schema change without an explicit check could run new code against an old database. Implement the proposed fail-closed policy before any schema change.
- **Single-version config loading:** only one version per `model_id` in `configs/`; historical archives freeze old configs, but operating two model versions side-by-side needs a separate design decision.
- **Docker LIVE mode unverified:** container live collection previously timed out (`0/8` endpoints); if the owner chooses Docker, a separate bounded validation task is required; simulated persistence is verified.
- **Storage growth and encryption key management:** off-machine/encrypted backup adds operational burden; owner must choose destination and key handling.
- **Exports are not authoritative:** backing up exports is optional; they can be regenerated and should not be confused with archives or the database.

**Unresolved questions for the owner:** see §12.

---

## 12. Owner decision register

All decisions below except OD-14 (authorized and completed 2026-12-27 as a bounded archive-recovery task; §4.6 and `reports/2026-12-27-od14-december-25-archive-refresh.md`) are **awaiting explicit owner approval**; none is approved or implemented.

| ID | Decision required | Recommendation / options | Status |
|---|---|---|---|
| OD-1 | Deployment target | Recommend local-only workstation (A); container (B) only after separate LIVE Docker validation; remote server (C) not recommended now | Awaiting owner decision |
| OD-2 | Permitted network exposure | Recommend loopback `127.0.0.1` only; LAN/public access requires a separate approved security scope | Awaiting owner decision |
| OD-3 | Whether remote access is allowed | Recommend no remote access at the current stage | Awaiting owner decision |
| OD-4 | Backup destination | Separate disk and encrypted off-machine/removable location; owner chooses the specific destination | Awaiting owner decision |
| OD-5 | Backup frequency and triggers | Propose after each UTC-day finalization + every 6 hours while collector runs + after schema/config changes | Awaiting owner decision |
| OD-6 | Backup retention period | Propose 30 daily + 12 monthly DB snapshots; keep all finalized archive days, revisions and audit logs; no auto-deletion without separate approval | Awaiting owner decision |
| OD-7 | RPO / RTO targets | Propose DB RPO ≤ 6 h (≤ 1 day if daily only), archive RPO ≤ next-day backup or DB rebuild; RTO ≤ 1 working hour | Awaiting owner decision |
| OD-8 | Encryption and access control for backups and local state | Propose encrypt off-site/removable copies; restrict `runtime/` and `data/daily/` ACLs to owner/administrators | Awaiting owner decision |
| OD-9 | Restore drill cadence | Propose quarterly and after schema/config/tool changes, on an isolated copy | Awaiting owner decision |
| OD-10 | Backup scope | Propose DB snapshot + full `data/daily/` tree (including audit/revisions/preserved) + manifest; simulated optional and separate; exports optional/derived | Awaiting owner decision |
| OD-11 | Schema migration policy | Propose explicit schema-version check at open, fail-closed on mismatch, versioned ordered migrations, pre-migration verified backup, validation and restore-based rollback; no implementation now | Awaiting owner decision |
| OD-12 | Configuration versioning approach | Propose keep immutable `config_id@model_version` + SHA-256; new config version/file for any parameter change; multi-version coexistence separate design | Awaiting owner decision |
| OD-13 | Authorization to implement backup/migration/permission changes | Separate bounded implementation task(s) required after the above decisions; nothing authorized by this review | Awaiting owner decision |
| OD-14 | Authorization for December 25 archive follow-up | Bounded task to investigate non-sync cause, preserve the stale archive, refresh and verify `data/daily/2026-12-25` from the LIVE database | **Completed 2026-12-27** under explicit owner authorization: stale archive preserved; refreshed to `PROVISIONAL` 30,169 records / cycle 4638 / 402 pending and verified; root cause not conclusively proven (bridge source absent); see `reports/2026-12-27-od14-december-25-archive-refresh.md` and §4.6; no general backup policy or other OD approved |

---

## 13. Files changed and justification

Documentation/report only:

| File | Change and reason |
|---|---|
| `reports/2026-12-27-operational-review-runtime-backup-deployment-migration.md` | New dated assessment/recommendation report (this file). Audit correction 2026-12-27 adds §4.5 December 25 archive reconciliation; corrects §9.1 configuration-provenance wording (SQLite `outcomes` table has no `config_sha256`/embedded config; snapshots are the provenance link) and §5.3/§5.5 restore-command syntax (`--root` is a subcommand option). OD-14 follow-up 2026-12-27 adds §4.6 with the preservation/refresh result, root-cause uncertainty and database changes, updates current-state/link references, and keeps original §4.5 as historical evidence. |
| `reports/2026-12-27-od14-december-25-archive-refresh.md` | New dated OD-14 report: authorization/boundary, diagnosis and bridge-source search, fresh database/projection inventory, one-time safety snapshot, preservation copy and hashes, exact `sync_day` refresh method, before/after counts, DB metadata changes, checksum/projection verification, unchanged finalized days, remaining risks, and delivery record. |
| `ROADMAP.md` | Records Follow-up Item 2 — Operational Review as completed as an assessment/recommendation deliverable, links this report, states the operational policy recommendations are awaiting owner decisions, and states no general backup policy/automation, retention cleanup, deployment change, network exposure or migration implementation is authorized. Updates exit-gate item 5 and appends decision-log rows. Audit correction adds the confirmed stale `2026-12-25` archive finding, missing-record counts and the required separate follow-up; OD-14 follow-up records the authorization and completed verified refresh, preserved archive, root-cause uncertainty and unchanged boundary; preserves all Step 0A and Phase 1 approvals and all Step 0B / Phase 2–6 boundaries. |
| `README.md` | Corrected in the original review commit `1dfa3a3` only: one factual sentence in "Configuration & versioning" now matches the `gsi/db.py` config-identity guard. **Not changed again in the audit correction or OD-14.** |

**Audit correction changes (2026-12-27):** only this report and `ROADMAP.md` were modified. `README.md` was not changed again, and no historical report was changed. The documentation corrections in this task are: (1) §9.1 configuration provenance, now distinguishing SQLite `snapshots` (`config_id`, `config_sha256`, payload metadata) from SQLite `outcomes` (`config_id` and outcome fields only; snapshot is the provenance link) and from archive `configuration.json`/records; (2) §5.3/§5.5 restore-command syntax, now using valid per-subcommand `--root` examples (`python run.py status --root <temp-copy> --json`, `python run.py archive --root <temp-copy> --verify`) while keeping the warning that `status` opens SQLite read-write and must never target production during a drill. The new §4.5 reports the reconciliation evidence.

Other documents were not changed. `specifications/daily-research-archive.md` wording about "schema, migrations" and "existing `runtime/` copy procedure" is imprecise relative to the code (no migration framework / no scripted online backup); it is not a direct approval-status contradiction and was left unchanged. Recommend updating it in a later documentation change after the owner decides the operational policy.

**For the original review and its audit correction,** no implementation code, tests, schemas, configs, databases, runtime files, backups, archives, deployment or server settings were changed; **no runtime data was repaired or modified**; no tests were run and no CI was run or claimed. **For the separately authorized OD-14 follow-up (§4.6),** runtime changes were limited to the authorized archive recovery: the one-time SQLite safety snapshot outside the Git repository, the preserved stale archive under `data/daily/_preserved/`, the refresh of `data/daily/2026-12-25`, the normal archive lock file, and updates to only `meta.archive_checkpoint:2026-12-25` and `meta.archive_last_sync_utc`. Table counts and content digests for `raw_cycles`, `snapshots` and `outcomes` are unchanged; no implementation code, tests, schema or configs changed; no tests or CI were run or claimed; no general backup policy or other owner decision was approved.

---

## 14. Validation performed

- Original review baseline `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f`; audit-correction baseline `e96e41dc3711b4b1e9b55c3b31a343b2c3d36407`; clean tree before changes; Step 0A and Phase 1 approval records and Step 0B / Phase 2–6 boundaries preserved; historical reports untouched.
- Read-only database inspection: live `PRAGMA quick_check` = `ok`; during the reconciliation, main DB size and mtime were unchanged before/after, the main file SHA-256 remained `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281`, and `-wal` stayed 0 bytes with unchanged size/mtime. Only the `-shm` file modification time changed from the read-only WAL open (SQLite shared-memory index side effect); no database content changed. No database writes, migrations, checkpoints or repairs performed.
- Reconciliation method: read-only SQLite URI `mode=ro` + `PRAGMA query_only=ON`; read-only inspection of `meta` checkpoints, date-scoped raw/snapshot/outcome queries, archive manifest/checksum/JSONL records, audit log and runtime logs. An in-memory `archive.build_day_content` projection was computed on the read-only connection only to obtain expected current counts/lifecycle/hash; no archive write, publish, sync, regenerate or finalize function was called, and no raw prices were printed. Archive files were not modified; checksums stayed valid; recomputed `record_ids_sha256`/`content_sha256` matched the manifest.
- Archive inspection: `2026-12-23` and `2026-12-24` reconcile exactly with the database and are `FINALIZED`; `2026-12-25` is `OPEN` and stale (missing records quantified in §4.5); all live and simulated archive day checksum files match their files, 8 files per day; no `_revisions` or `_preserved` directories; no archive for 2026-12-26 or 2026-12-27.
- `git diff --check` clean; this audit correction changed only `reports/2026-12-27-operational-review-runtime-backup-deployment-migration.md` and `ROADMAP.md`.
- Restore-command examples checked against the `gsi/cli.py` parser: `--root` is defined on individual subcommands, not the top-level parser; no `status`, `archive`, `run`, `collect`, `rebuild`, `export`, `import-raw` or `simulate` command was executed during this correction. No tests or CI were run or claimed.
- No runtime-state-changing command, archive repair, regeneration, sync, backup creation or deletion was performed during the original review/audit correction. The only side effect observed was the `-shm` mtime update from the read-only WAL open.
- **OD-14 follow-up validation (2026-12-27):** read-only checks before/after: `meta.mode` `LIVE`, `schema_version` `1`, `quick_check` `ok`; fresh `build_day_content` projection matched the refreshed manifest exactly (30,169 records; `last_cycle_id` 4638; pending 402; `PROVISIONAL`; content hash `eea74271...f83564`; record-ID hash `423c7c66...6363d`; all file SHA-256 values); `archive.verify_archive` `ok=true` with zero errors; all 317 late cycles 4322–4638 present; 30,169 unique record IDs; `raw_cycles` 3,900 / `snapshots` 7,800 / `outcomes` 19,578 before and after with identical content digests; only `archive_checkpoint:2026-12-25` and `archive_last_sync_utc` changed in `meta`; preserved archive verified with hashes and manifest matching the original; one-time snapshot verified independently (counts, digests, meta values, SHA-256); all 16 files of `2026-12-23` and `2026-12-24` matched pre-refresh SHA-256 hashes; `_audit/audit.jsonl` unchanged; no staging/backup leftovers. Main DB size stayed 120,483,840 bytes; WAL stayed 0 bytes; read-only opens updated `-shm` mtime. `git diff --check` clean; only the three tracked documentation files listed in §13 changed; runtime, preserved-archive and snapshot files are gitignored and not committed. No tests or CI were run or claimed.

---

## 15. Commit hashes and push evidence

**Baseline:** `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f` (`origin/main`; clean tree).

**Documentation commit (this review):**

```text
1dfa3a39bdb114860633a1c6935c060860f960fd
docs(operations): complete operational review assessment and recommendations
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   5fa6c16..1dfa3a3  main -> main
```

This record commit adds the documentation commit hash and push output above to this report and is pushed immediately after. The final remote tip and clean working-tree status are confirmed in the delivery message.

**Audit correction baseline:** `e96e41dc3711b4b1e9b55c3b31a343b2c3d36407` (`origin/main`; clean tree).

**Audit correction commit (2026-12-27):**

```text
cf96aa9fd4d145d6423068f8867b16ab8c1cb097
docs(operations): reconcile December 25 archive and correct review details
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   e96e41d..cf96aa9  main -> main
```

The correction record commit that fills in the commit hash and push output above is pushed immediately after; the final remote tip and clean working-tree status are confirmed in the delivery message.

**OD-14 follow-up baseline:** `2d18f4d11e825082a29bd0c92cfced250d8738f3` (`origin/main`; clean tree).

**OD-14 follow-up commit (2026-12-27):**

```text
ba3bee4a280e41bc08dfbd2adab04136e4acd067
docs(operations): complete OD-14 December 25 archive refresh and verification
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   2d18f4d..ba3bee4  main -> main
```

The OD-14 record commit that fills in the commit hash and push output above is pushed immediately after; the final remote tip and clean working-tree status are confirmed in the delivery message.
