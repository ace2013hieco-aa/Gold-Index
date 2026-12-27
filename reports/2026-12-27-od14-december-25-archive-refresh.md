# OD-14 — December 25, 2026 Archive Investigation and Refresh (2026-12-27)

**Date:** 2026-12-27
**Task:** OD-14 — investigate why `data/daily/2026-12-25` stopped synchronizing with the LIVE SQLite database, preserve the stale archive, refresh it from the authoritative LIVE database using the existing archive implementation, verify the result, and document the outcome.
**Owner authorization:** explicit owner authorization dated 2026-12-27 for OD-14 only, including the narrow one-time safety snapshot and archive-preservation copy described below.
**Baseline:** `main` at `2d18f4d11e825082a29bd0c92cfced250d8738f3` (`origin/main`; clean working tree before this task's documentation changes).
**Operational report:** `reports/2026-12-27-operational-review-runtime-backup-deployment-migration.md` (original §4.5 reconciliation kept as historical evidence; OD-14 result recorded in §4.6).

---

## 1. Owner authorization and task boundary

The owner authorized OD-14 on 2026-12-27 to:

1. Investigate why `data/daily/2026-12-25` stopped synchronizing with the LIVE SQLite database.
2. Preserve the existing stale archive as forensic evidence.
3. Refresh the December 25 archive from the authoritative LIVE database with the existing archive implementation.
4. Verify the refreshed archive against the database, manifest, lifecycle and checksums.
5. Update the operational report and ROADMAP with the investigation and recovery results.

The authorization covers only the narrowly necessary one-time SQLite safety snapshot and archive-preservation copy. **It does not authorize or approve a general backup policy, backup automation, retention cleanup, deployment changes, schema migrations, network exposure changes, Step 0B, Charting Phase 2, Phases 3–6, GSI v1.0, or any other pending operational-review decision.** All decisions OD-1 through OD-13 remain awaiting owner decisions; OD-14 is a completed bounded recovery task, not approval of a policy.

No application code, tests, schema, model configs, collector metadata or archive implementation were changed. No collector, server, external bridge or scheduled task was started, stopped or reconfigured. No raw cycles, snapshots or outcomes were rebuilt or recomputed. Only `2026-12-25` was synchronized; `resolve_outcomes()` was not called. No deployment, firewall, Docker, network or startup configuration was changed.

---

## 2. Repository and runtime baseline

- Branch `main` at `2d18f4d11e825082a29bd0c92cfced250d8738f3`; `origin/main` recorded at the same commit; working tree clean before changes.
- `ix map .` ran for orientation (reported 113 files, 26 regions, plus a tool warning that 1 of 4 file patches failed to commit; no repository file changed). Inspected `gsi/archive.py`, `gsi/collector.py`, `gsi/db.py`, `gsi/pipeline.py`, `gsi/cli.py`, `specifications/daily-research-archive.md`, `ROADMAP.md`, and the operational review report. `ix explain archive` was ambiguous across modules and was not needed for the targeted inspection.
- Fresh read-only inspection on 2026-12-27 from `D:/Software/gsi-step0a`:
  - `runtime/live.sqlite3`: 120,483,840 bytes; SHA-256 `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281`; stored `meta.mode` = `LIVE`; `meta.schema_version` = `1`; `PRAGMA journal_mode` = `wal`; `PRAGMA quick_check(1)` = `ok`; `-wal` = 0 bytes; `-shm` = 32,768 bytes.
  - Tables: `meta`, `raw_cycles`, `snapshots`, `outcomes`, `context_cache`, `sqlite_sequence`; row counts `raw_cycles` 3,900; `snapshots` 7,800; `outcomes` 19,578; `context_cache` 4; `meta` 15.
  - Raw cycle span: ID 1 at `2026-12-23T17:12:13.919925Z` through ID 4638 at `2026-12-25T15:04:21.576181Z`; sources `raw-jsonl-import` 1,307 (IDs 1–2045) and `gold-api-live` 2,593 (IDs 2046–4638).
  - `meta.last_collect_utc` = `2026-12-25T15:04:21.581905Z`; `meta.collector_source` = `gold-api-live`.
- No active writer was present before the refresh: no collector/server Python process was running (the only Python process was an unrelated Hermes gateway), no bridge process matched `runtime/live-bridge.pid` (PID 16424 was not running), no TCP listener existed on ports 8765 or 8781, and the SQLite WAL was 0 bytes. The external bridge was not started, stopped or reconfigured.
- Opening the WAL database read-only updated the `runtime/live.sqlite3-shm` modification time. Main database content and `-wal` were unchanged by read-only inspection.

---

## 3. Diagnosis of the original archive synchronization failure

**Root-cause conclusion: not conclusively proven.** The external bridge source script was not found. The available evidence supports a plausible explanation but cannot prove whether the bridge bypassed the repository archive-sync path or suffered an uncaptured sync failure.

### 3.1 Verified evidence

- `data/daily/2026-12-25` was valid but stale before refresh: `lifecycle_status` `OPEN`, `updated_utc` `2026-12-25T12:25:06.246509Z`, `last_cycle_id` 4321, total 21,320 records, content hash `c5c7a6a5ae2c59452654a7fc2600ff011a955a76706ad596e62796f3642878bb`. All checksums matched.
- The database contains cycles 4322–4638 (317 cycles, all `gold-api-live`), from `2026-12-25T12:25:21.794204Z` through `2026-12-25T15:04:21.576181Z`, absent from the pre-refresh archive.
- `runtime/live-bridge-current.out.log` (1,094 lines) starts at `2026-12-25 09:22:43+0330` (`05:52:43Z`) with `bridge started | root=D:\Software\gsi-step0a | live_db=D:\Software\gsi-step0a\runtime\live.sqlite3 | transport=curl.exe(Schannel)`. It logs `bridge live poll ... | endpoints ... | inserted | valid snapshots ... | outcomes {...} | transport=curl(Schannel)` through the last stored cycle `2026-12-25T15:04:21.576181Z` (local `18:34:29`).
- The bridge log contains **zero** lines matching `archive`, `error`, `fail`, `exception`, `traceback` or `sync`. `runtime/live-bridge-current.err.log` is 0 bytes.
- `runtime/raw_polls_bridge.jsonl` has 2,373 cycles from `2026-12-24T08:36:08.241148Z` to `2026-12-25T15:04:21.576181Z`; exactly 317 occur after the archive cutoff, matching database cycles 4322–4638.
- Repository behavior: `gsi/collector.py` `collect_once()` calls `archive.sync_archives(..., dates=[observed_date], resolve=False, check_finalized=True)` after each committed cycle, and logs `archive error: ...` if the archive call raises. The bridge log format differs from `collect_once()` output and shows no archive or error messages.
- Last archive update timing: manifest `updated_utc` is `2026-12-25T12:25:06.246509Z`, while the archive files were written at local `15:55:14` (`12:25:14Z`), about 9 seconds after the 12:24:50.931797Z cycle was inserted and before the next 12:25:21.794204Z cycle.
- `runtime/test-live-8781.log` is a LIVE server log for port 8781 with `Collector disabled (--no-collector)` and a last-write time of `2026-12-25 15:55:47+0330` (`12:25:47Z`). `gsi/cli.py` `cmd_run()` runs an archive startup catch-up (`archive.sync_archives(..., now=now_utc(), resolve=True, check_finalized=True)`) before serving. The 12:25:06–12:25:14 archive write is consistent with such a one-off server-startup catch-up. The test log has no timestamp for process start, so the exact process that made the 12:25:06 update is not proven.
- After 12:25:06Z the bridge continued polling until 15:04:21Z without any further archive update, and no CLI archive sync log entry exists for 12:25:06Z (`runtime/archive_live.log` ends at the 11:20:39Z initial sync).

### 3.2 Plausible explanation (not proven)

The external bridge appears to write directly to `runtime/live.sqlite3` using its own poll/rebuild/outcome path rather than the repository `collector.collect_once()` path, and it did not keep the archive synchronized. The last successful archive update at 12:25:06Z may have been a one-off side effect of a LIVE server startup catch-up rather than a bridge sync. This explanation fits the logs and timing, but the bridge implementation is unavailable, so a silent archive exception inside the bridge cannot be excluded.

### 3.3 What would be needed to prove the cause

The actual bridge source script and its invocation command or console history, or logs from inside the bridge showing whether it called `archive.sync_archives()` and whether it caught/swallowed an exception. Those items were not found in the repository, the project runtime folder, the sibling `D:/Software` directory, Desktop/Documents/Downloads, the Windows startup folder, Task Scheduler, or the searched shell history.

---

## 4. Bridge source search result

- **Not found.** No bridge script is present in the repository. A search of the project folder, sibling `D:/Software` directories, desktop/documents/downloads, startup entries and Task Scheduler found only the bridge logs, PID file and raw-poll JSONL under `runtime/`; no source script, startup entry or scheduled task was found.
- Therefore the investigation **does not assert that the bridge bypassed synchronization**. The bridge's internal behavior, error handling and archive-call presence remain unverified. The historical root cause remains **unknown / not conclusively established**.
- The archive recovery succeeded independently of the historical diagnosis.

---

## 5. Fresh database inventory and projection before refresh

Read-only calculation with SQLite URI `mode=ro` and `PRAGMA query_only=ON`; `archive.build_day_content()` was run on the read-only connection only, with no publish or write function.

### 2026-12-25 date-scoped database inventory

| Item | Value |
|---|---|
| Raw cycles | 1,135 cycles, IDs 3504–4638; first `2026-12-25T05:31:29.825728Z`, last `2026-12-25T15:04:21.576181Z` |
| Snapshots | 2,270 total (1,135 per config); 1,733 evaluated; 537 suppressed/not evaluated; last `as_of` `2026-12-25T15:04:21.576181Z` |
| Outcomes joined through snapshots | PENDING 402; RESOLVED 4,793; UNRESOLVED 4; total 5,199 |
| Total database PENDING outcomes | 402 |
| Cycles after old archive cutoff (ID > 4321) | 317 cycles (IDs 4322–4638); 634 snapshots (625 evaluated, 9 suppressed); 1,875 outcomes (PENDING 402, RESOLVED 1,473) |

### Fresh read-only projection (expected state)

| Field | Value |
|---|---|
| `raw_market_data.jsonl` | 9,080 |
| `source_health.jsonl` | 9,080 |
| `gsi_snapshots.jsonl` | 2,270 |
| `factor_observations.jsonl` | 4,540 |
| `forward_outcomes.jsonl` | 5,199 (PENDING 402; RESOLVED 4,793; UNRESOLVED 4; no synthesized rows) |
| Total unique records | 30,169 |
| `last_cycle_id` | 4638 |
| `pending_outcomes` | 402 |
| Lifecycle | `PROVISIONAL` (UTC day ended; pending outcomes remain) |
| `content_sha256` | `eea74271ff4de2ba1c79c2f0df4e324a561ea1c83979464cc75f8c9b42f83564` |
| `record_ids_sha256` | `423c7c66e52b596bf36f5e8acee5b793ce9ed88232de856677b15e3e7ac6363d` |
| Current configuration file SHA-256 | `ec795eec43c35454117777d2e738580b7b080b6d7f184e497976fea687cdeff2` (same as old archive) |

The pre-refresh archive had 21,320 records and 8,849 fewer records than the projection. The database file SHA-256 at this point remained `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281`.

---

## 6. One-time safety snapshot

- **Method:** opened `runtime/live.sqlite3` with a read-only SQLite URI (`mode=ro`, `PRAGMA query_only=ON`) and used Python standard-library `sqlite3.Connection.backup()` to create a fresh SQLite database file. The live file was not plain-copied; no manual checkpoint or `VACUUM` was run.
- **Destination (outside the Git repository):** `D:/Software/gsi-step0a-od14-recovery/od14-live-safety-20261227T074820Z.sqlite3` (120,483,840 bytes).
- **Sidecars:** `od14-live-safety-20261227T074820Z.json` (metadata and verification record) and `od14-live-safety-20261227T074820Z.sqlite3.sha256`.
- **Snapshot SHA-256:** `0430acd328b3bd6a725a5f0410f13ca9a8bcc2b010640dcc197a5c04ffbc6f76`. This differs from the live main-file hash `224e70e5...0cca281` because the backup API writes a fresh SQLite image; logical equivalence was verified by table counts, table content digests and all 15 `meta` values matching the pre-refresh source exactly.
- **Independent verification (read-only):** `meta.mode == LIVE`; `meta.schema_version == 1`; `PRAGMA quick_check(1) == ok`; journal mode `wal`; same 6 table names; row counts `raw_cycles` 3,900, `snapshots` 7,800, `outcomes` 19,578, `context_cache` 4, `meta` 15; table content digests equal to the source baseline for `raw_cycles`, `snapshots` and `outcomes`; SHA-256 matches the sidecar note. The live source SHA-256 was unchanged before and after the backup. Opening the snapshot read-only created its own `-shm`/`-wal` sidecars next to the snapshot (32,768 and 0 bytes); the snapshot file itself did not change.
- **Retention:** kept in place; not deleted or added to Git. This is a one-time OD-14 rollback safeguard, not a general backup policy or automated backup.

---

## 7. Preservation copy of the stale archive

- **Destination:** `data/daily/_preserved/2026-12-25/20261227T074859Z-pre-OD14-refresh/archive/`.
- **Preservation note (outside the archive folder):** `data/daily/_preserved/2026-12-25/20261227T074859Z-pre-OD14-refresh/preservation-note.json`. No extra file was placed inside `archive/`; the folder contains exactly the original eight archive files.
- **Preserved UTC:** `2026-12-27T07:49:01.242726Z`.
- **Reason recorded:** preserve the valid but stale archive before the authorized OD-14 refresh.
- **Original state:** `lifecycle_status` `OPEN`; manifest `updated_utc` `2026-12-25T12:25:06.246509Z`; `finalized_utc` null; `last_cycle_id` 4321; record counts raw 6,544, factor 3,272, snapshots 1,636, outcomes 3,324, health 6,544; total 21,320; manifest content hash `c5c7a6a5ae2c59452654a7fc2600ff011a955a76706ad596e62796f3642878bb`; record-ID hash `d87c859be3308abd9a80030b099004fcd8331c2ad7dc1ffb65061f769da1260b`; checksum-file SHA-256 `cacba9c95c37b6d31536dff027f2395c870adbb56fc8b8c6d0ad3619990bd95c`; manifest-file SHA-256 `6ab528c70e70ea1b44763ff791b1b71605c69ee56ae6756ed317bbe56e9fbb7f`.
- **Preserved file hashes (all match the original):**

| File | Bytes | SHA-256 |
|---|---:|---|
| `raw_market_data.jsonl` | 5,343,957 | `6304e47c8c083aea0d553cc0ee72e8222dae49011387faabc09b59f39f56ecc3` |
| `factor_observations.jsonl` | 12,549,185 | `92d923777572e19e7db9860e8d351fcc196a04d9bdbe8a3147944527c8587fa3` |
| `gsi_snapshots.jsonl` | 2,468,125 | `599eb6298c626f8fd4be0aefbf2fb526096d5d02b8754ce563545d32dc05585a` |
| `forward_outcomes.jsonl` | 2,888,090 | `d1f4c84d947b1df4d934fbe067ab0029e346f4d9ca49d248b93ab0e8d5db6ed0` |
| `source_health.jsonl` | 3,526,856 | `6e8ff8989d44af13012636cdc2d000c3709ce3ba51edc2ee895a5a6fcba758db` |
| `configuration.json` | 15,585 | `ec795eec43c35454117777d2e738580b7b080b6d7f184e497976fea687cdeff2` |
| `manifest.json` | 4,128 | `6ab528c70e70ea1b44763ff791b1b71605c69ee56ae6756ed317bbe56e9fbb7f` |
| `checksums.sha256` | 606 | `cacba9c95c37b6d31536dff027f2395c870adbb56fc8b8c6d0ad3619990bd95c` |

- **Verification:** `archive.verify_archive(preserved archive/, expected_date="2026-12-25", expected_mode="live")` returned `ok=true`, lifecycle `OPEN`, 8 files, zero errors; all file hashes matched the original and the preserved manifest matched the original. No `.staging-*` or `.backup-*` folders existed for December 25 before the refresh.

---

## 8. Exact archive refresh method and date scope

All preconditions were verified first: LIVE database healthy with `meta.mode == LIVE`; one-time safety snapshot verified; existing archive verified and exactly preserved; no active writer or listener; projection calculated; no staging/backup evidence to lose.

- Loaded current model configs with `gsi.config.load_configs(root/"configs")`.
- Opened `runtime/live.sqlite3` through the normal `gsi.db.connect(..., mode=db.MODE_LIVE)` connection.
- Called the existing implementation exactly once:

```text
archive.sync_day(root, conn, configs, db.MODE_LIVE, "2026-12-25",
                 now=2026-12-27T07:49:46.963708Z, check_finalized=True)
```

- Date scope: **only `2026-12-25`**. `resolve_outcomes()` was **not** called; no `python run.py archive` write path, `run`, `collect`, `rebuild`, `export`, `import-raw` or `simulate` command was run. No manifest, checksum, JSONL file or SQLite checkpoint was hand-edited.
- Result: `status=PROVISIONAL`, `changed=true`, `wrote=true`, `repaired=false`, `revision_recorded=false`, `finalized_utc=null`, `record_counts` raw 9,080 / factor 4,540 / snapshots 2,270 / outcomes 5,199 / health 9,080. Started `2026-12-27T07:49:46.963708Z`; finished `2026-12-27T07:49:51.914946Z`.
- The existing publisher used staging/backup directory names internally and removed its own temporary backup; no pre-existing staging/backup evidence was present. A normal archive lock file `data/daily/_locks/2026-12-25.lock` was created. No audit event was added because the archive is `PROVISIONAL`, not `FINALIZED`.

---

## 9. Before/after archive record counts and lifecycle

| Field | Before refresh | After refresh | Change |
|---|---:|---:|---:|
| Lifecycle | `OPEN` | `PROVISIONAL` | expected for ended day with pending outcomes |
| `last_cycle_id` | 4321 | 4638 | +317 cycles |
| `raw_market_data.jsonl` | 6,544 | 9,080 | +2,536 |
| `source_health.jsonl` | 6,544 | 9,080 | +2,536 |
| `gsi_snapshots.jsonl` | 1,636 | 2,270 | +634 |
| `factor_observations.jsonl` | 3,272 | 4,540 | +1,268 |
| `forward_outcomes.jsonl` | 3,324 | 5,199 | +1,875 |
| Total records | 21,320 | 30,169 | +8,849 |
| Pending outcomes | 407 | 402 | current database state |
| Outcome statuses | RESOLVED 2,913; UNRESOLVED 4; PENDING 407 | RESOLVED 4,793; UNRESOLVED 4; PENDING 402 | reflects later resolutions and new cycles |
| `content_sha256` | `c5c7a6a5ae2c59452654a7fc2600ff011a955a76706ad596e62796f3642878bb` | `eea74271ff4de2ba1c79c2f0df4e324a561ea1c83979464cc75f8c9b42f83564` | matches projection |
| `record_ids_sha256` | `d87c859be3308abd9a80030b099004fcd8331c2ad7dc1ffb65061f769da1260b` | `423c7c66e52b596bf36f5e8acee5b793ce9ed88232de856677b15e3e7ac6363d` | matches projection |
| `last_exported_utc` / manifest `updated_utc` | `2026-12-25T12:25:06.246509Z` | `2026-12-27T07:49:46.963708Z` | refresh time |

The refreshed manifest keeps `created_utc` `2026-12-25T11:20:39.853158Z`, `mode` `LIVE`, `simulated` false, `finalized_utc` null, application version `0.1.0`, schema version `1`, and the same two model config hashes.

---

## 10. Database table counts before/after and metadata changes

| Table | Before | After | Content digest unchanged |
|---|---:|---:|---|
| `raw_cycles` | 3,900 | 3,900 | yes (`0bc97820...dfc27`) |
| `snapshots` | 7,800 | 7,800 | yes (`a8196b88...52fcc`) |
| `outcomes` | 19,578 | 19,578 | yes (`ce3b6a2f...ce54b`) |
| `context_cache` | 4 | 4 | not modified |
| `meta` | 15 | 15 | only the two allowed keys below changed |

- Main database file SHA-256 changed from `224e70e5395a52185d81c6a954dbaac91091dd33031427f21db1b885d0cca281` to `259895a977431ebb5decc45918de8754d66d9009f1172d27d3eb944701712db2` because the two metadata rows were committed/checkpointed into the database file on connection close. File size remained 120,483,840 bytes; `-wal` remained 0 bytes.
- **Exact SQLite metadata keys changed:** `archive_checkpoint:2026-12-25` and `archive_last_sync_utc`. No other `meta` key changed.
- New `archive_checkpoint:2026-12-25`: `lifecycle_status` `PROVISIONAL`, `last_cycle_id` 4638, `pending_outcomes` 402, `record_counts` raw 9,080 / factor 4,540 / snapshots 2,270 / outcomes 5,199 / health 9,080, `content_sha256` `eea74271...f83564`, `record_ids_sha256` `423c7c66...6363d`, `last_exported_utc` `2026-12-27T07:49:46.963708Z`.
- New `meta.archive_last_sync_utc`: `2026-12-27T07:49:46.963708Z`.
- No change to `raw_cycles`, `snapshots`, `outcomes`, model configurations, schema version, `meta.mode`, collector metadata (`last_collect_utc`, `collector_source`, `last_import_utc`, `last_rebuild_utc`), `context_cache`, other archive dates or `_audit/audit.jsonl`.

---

## 11. Final archive checksum and projection reconciliation

- `archive.verify_archive(data/daily/2026-12-25, expected_date="2026-12-25", expected_mode="live")`: **`ok=true`**, lifecycle `PROVISIONAL`, zero errors, all 7 listed files checked.
- Fresh read-only database projection computed after refresh matched the refreshed manifest exactly: all five record counts, total 30,169, `last_cycle_id` 4638, `pending_outcomes` 402, lifecycle `PROVISIONAL`, `content_sha256`, `record_ids_sha256`, and every content-file SHA-256. The database checkpoint matched the same values.
- **Refreshed archive files:**

| File | Bytes | SHA-256 |
|---|---:|---|
| `raw_market_data.jsonl` | 7,417,253 | `bdc7f15f98bfa2915945c4fca6c21e6505de5437d7fc53b96b70eaa4ae556063` |
| `factor_observations.jsonl` | 17,337,833 | `6df5a72caf631d2f639c3c2fb99ad52b25654476030af76ccd5605aa2f236d63` |
| `gsi_snapshots.jsonl` | 3,311,354 | `84d54e8c3fe80130b726275531f284f3cdd2929108405474dd65b14e307c4f2e` |
| `forward_outcomes.jsonl` | 4,529,740 | `1e18a93299251c47ec3c4a108b5bfad1950c2ea9ce446ad8710a983d017141b5` |
| `source_health.jsonl` | 4,893,445 | `296168a307153a7c93b569bd8a5adadad1c01091142c0b1c33d482a1acfea9d4` |
| `configuration.json` | 15,585 | `ec795eec43c35454117777d2e738580b7b080b6d7f184e497976fea687cdeff2` |
| `manifest.json` | 4,152 | `7e64b28b990a020eb1913ad233424e868e1b26a7ba85c4d217bc981800030291` |
| `checksums.sha256` | 606 | `b9b63cbaef9f1b325672139fd355a1bc3c6c3e1a9a250970fe6fef9b0f66900d` |

- Record-level checks: 30,169 unique record IDs (all unique), 1,135 archive raw cycles with IDs 3504–4638; all 317 previously missing cycles 4322–4638 are present; snapshots 2,270 with maximum cycle ID 4638; outcomes 5,199 with maximum cycle ID 4638 and statuses PENDING 402 / RESOLVED 4,793 / UNRESOLVED 4; all outcomes have `outcome_recorded: true` (no synthesized pending rows).
- The archive pending count now reflects current committed database state (402); the old archive's 407 pending outcomes remain in the preserved copy only.

---

## 12. December 23 and December 24 remained unchanged

- Pre-refresh SHA-256 hashes of all 16 files in `data/daily/2026-12-23/` and `data/daily/2026-12-24/` (8 files each, including manifests and checksum files) were checked after refresh: **all 16 matched** (`sha256sum -c` exit 0).
- Both days remain `FINALIZED`; neither was synchronized or modified. The `_audit/audit.jsonl` file was unchanged (still the two original `finalized` events).
- Only `data/daily/2026-12-25/` changed, with new `data/daily/_preserved/` forensic copy and normal `data/daily/_locks/` lock file. The simulated store and `data/simulated/daily/` were not touched; LIVE and SIMULATED remain separate.

---

## 13. Remaining unresolved risks and root-cause uncertainty

- **Root cause is not proven:** the external bridge script and its invocation/console history were not found. Whether the bridge never called archive sync or called it and swallowed an error remains unknown. The bridge is not running now and was not restarted or managed by this task.
- **Recurrence risk if collection resumes:** if the same external bridge is used again without archive synchronization, future archives may again become stale. Confirming or correcting that path requires the missing bridge source and a separate authorized change if needed.
- **Archive state:** `2026-12-25` is refreshed and verified as `PROVISIONAL`, not `FINALIZED`, because 402 outcomes are still pending in the database. It will not finalize unless the database outcomes resolve and a later authorized sync runs; no further synchronization or outcome resolution is authorized by OD-14.
- **One-time artifacts retained:** the safety snapshot outside Git and the preserved stale archive under `_preserved/` must not be deleted without separate owner cleanup authorization. They are not a general backup policy or automation.
- **No general backup policy or external service management:** no retention cleanup, off-machine backup, monitoring, schema/config migration, deployment or network change was implemented or approved.

---

## 14. Explicit statement of non-authorization

This OD-14 authorization **does not approve** a general backup policy, backup automation, retention cleanup, deployment changes, network exposure/firewall/Docker changes, authentication/TLS changes, schema/config migrations, Step 0B, Charting Phase 2, Phases 3–6, GSI v1.0, or any other pending operational-review recommendation. All owner decisions OD-1 through OD-13 remain pending and unapproved. No application code or tests were changed; no tests or CI were run or claimed.

---

## 15. Delivery record

**Baseline:** `2d18f4d11e825082a29bd0c92cfced250d8738f3` (`origin/main`; clean tree).

**Documentation commit (OD-14):**

```text
ba3bee4a280e41bc08dfbd2adab04136e4acd067
docs(operations): complete OD-14 December 25 archive refresh and verification
```

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   2d18f4d..ba3bee4  main -> main
```

The record commit that fills in the commit hash and push output above is pushed immediately after; the final remote tip and clean working-tree status are confirmed in the delivery message.
