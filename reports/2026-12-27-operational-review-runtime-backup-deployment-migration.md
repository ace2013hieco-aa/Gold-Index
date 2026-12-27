# GSI — Operational Review: Runtime Backup, Deployment, Exposure and Migration (2026-12-27)

**Date:** 2026-12-27
**Type:** Read-only assessment and recommendation deliverable. No implementation changes.
**Status:** Assessment completed. **All operational policy recommendations are proposals awaiting owner decisions and are not approved.** No backup automation, retention cleanup, deployment change, network exposure change, authentication, TLS, schema/config change or migration implementation has been authorized, approved or started.
**Baseline:** `main` at `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f` (`origin/main`; clean working tree before this report).
**Task:** Follow-up Item 2 — Operational Review, under bounded owner authorization (assessment and recommendation only).

**How to read this report:** **Fact** = verified in repository code/config or in local read-only inspection on 2026-12-27. **Recommendation (proposal)** = proposed default awaiting owner decision, not approved. **Assumption** = stated but not verified. **Owner decision** = reserved to the owner (§12).

---

## 1. Executive recommendation

- **Deployment target (recommendation):** keep **local-only on the owner's workstation**, bound to loopback `127.0.0.1`. Do not expose the dashboard on a LAN or the public internet at the current stage. The application has no authentication, no TLS and no authorization controls.
- **Backup method (recommendation):** back up the live SQLite store with a **consistent online snapshot using the Python standard-library SQLite backup API** (or an equivalent supported SQLite backup command), never by plain-copying `runtime/live.sqlite3` while the server or collector is running in WAL mode. Back up the **whole `data/daily/` tree** (day folders plus `_audit/`, `_revisions/`, `_preserved/` if present) and verify it with the project's checksum verification.
- **Backup destination (recommendation):** keep at least one verified copy on a **separate device and preferably off the machine** (encrypted external drive or owner-chosen encrypted storage), not only on the same disk or in the git repository. Finalized archives and their revisions/audit log must never be auto-deleted.
- **Proposed defaults awaiting owner approval:** automatic backup after each UTC day finalizes plus a periodic database snapshot (for example every 6 hours while collection runs); retention 30 daily + 12 monthly database snapshots; RPO ≤ 6 hours for the database and ≤ next-day backup for archives (archives can also be rebuilt from an intact database); RTO ≤ 1 working hour; quarterly restore drill plus a drill after schema or config changes. These are proposals only.
- **Migration policy (recommendation):** add explicit schema-version checking at open (fail closed on mismatch), versioned ordered migration steps, a verified pre-migration backup and a restore-based rollback. No migration framework exists today; implementation needs a separate bounded authorization.
- **Verified current state (facts):** the live database is intact (`PRAGMA quick_check` = `ok`, expected mode `LIVE`, `schema_version` = `1`); 3 live daily archives exist with valid checksums (`2026-12-23` and `2026-12-24` `FINALIZED`; `2026-12-25` `OPEN` with 407 pending outcomes); no archive exists for `2026-12-26` or `2026-12-27`; no server was listening on ports 8765 or 8770 at inspection time; no backup tooling or backup scripts exist in the repository.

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
- After every copy, verify the backed-up copy with the project's read-only verification (`archive.verify_archive` / `python run.py archive --verify` pointed at the backup tree, or `tools/verify_archive.py <folder>`) and compare lifecycle/record counts with the manifest.

### 5.4 Interruption, partial copies and integrity verification (recommendation)

- Stage every backup in a temporary location; mark it complete only after all checks pass, then publish by atomic rename and update the backup-set manifest. On interruption, delete or quarantine the partial staging copy; never treat it as a valid backup. Keep the last verified backup until a new one is verified.
- Verify database backups read-only: `PRAGMA quick_check` (or `integrity_check`), expected `meta.mode == "LIVE"`, expected `schema_version`, expected table counts and row counts, and SHA-256 against the sidecar metadata. Verify archive backups with SHA-256/checksum verification and manifest field checks; verify that every expected UTC archive date is present in the backup and that the set matches SQLite `archive_checkpoint:<date>` entries and/or the UTC dates present in `raw_cycles`.
- Add a simple backup status record (for example a JSON or text log next to the backup set) so a human can detect the last successful backup time, verified dates, and any warnings. No monitoring/alerting system exists today; this can start as a manual checklist.

### 5.5 Restore and restore drills (recommendation)

- Restore the database only while the server and collector are stopped. Put the verified snapshot into `runtime/live.sqlite3` with no stray `-wal`/`-shm` from a different database state (clean removal or matched movement handled by SQLite), then verify `meta.mode`, `schema_version`, `quick_check`, row counts and recent timestamps before starting the collector. **Starting `run` while the database is missing creates a fresh empty live store**, so restore before starting the app.
- Restore the archive tree by copying `data/daily/` back to the same relative path; verify with `python run.py archive --verify` (read-only). Do not copy live archives into `data/simulated/daily/` or the reverse.
- Test restores on an isolated copy, not production: copy the project (or use `python run.py --root <temp-copy>`) and place the backup inside that copy; run read-only verification there. A drill can use `tools/verify_archive.py` and read-only SQLite checks; a controlled `status --json` on the isolated copy is acceptable because it opens the database in read-write mode, so never point it at the production folder during a drill. The committed sample archive can be used to rehearse archive verification without any live data.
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
- **Configuration identity:** model configs are JSON files validated by `gsi/config.py`; `config_id = model_id@model_version`; effective SHA-256 is computed from canonical JSON. Snapshots and outcomes store `config_id`, `config_sha256` and embedded `config` metadata. `db.register_config_identity` records `config_identity:<config_id>` in `meta` and rejects a changed hash for the same `config_id` with `ConfigIdentityError`; parameter changes require a new `model_version` and `config_id`. In the current live DB no `config_identity:` meta keys were present at inspection (snapshot rows carry the hashes; the guard registers on the next write using the existing single stored hash).
- **Config directory limitation (fact):** `load_configs` rejects duplicate `model_id` values across config files, so only one version of a given model can be loaded from `configs/` at a time. Historical version provenance is preserved in archived `configuration.json`, snapshot payloads and config hashes, not by loading multiple versions concurrently.
- **Archive provenance:** every daily archive freezes public model configs and hashes in `configuration.json`; manifest records `application_version`, `database_schema_version`, `model_config_hashes`. `verify_archive` checks manifest fields, checksums, counts and lifecycle, but does not require `database_schema_version` to match the current code. Archived historical files remain readable plain JSON/JSONL even without a database.
- **Documentation corrections:** README previously said a changed config hash would replace that model's snapshots while provisional, which contradicted the code's config-identity guard; the sentence was corrected in this task (§13). `specifications/daily-research-archive.md` says "Existing schema, migrations and incremental persistence are unchanged" and refers to "the existing `runtime/` copy procedure"; in the actual code there is no migration framework and no scripted online backup procedure. No policy was changed there; wording should be updated once the owner approves an operational policy.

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
- The live collection stopped after 2026-12-25T15:04:21Z because the app was not running; no data loss cause is asserted.
- Windows ACL inheritance is assumed representative for other `runtime/` and `data/` files; only the DB and one archive day were checked.
- The proposed backup timings and storage sizes assume continued single-user local operation and modest data growth; growth must be measured as archives accumulate.

**Risks and trade-offs:**

- **No backup automation exists now:** a machine or disk failure today can lose all live evidence not copied manually. Implementing automation is a new bounded task after owner decisions.
- **WAL active-copy hazard:** plain file copying is the easiest mistake to make. Any future backup script must use the SQLite backup API and verify copies.
- **Broad local permissions:** inherited Windows ACLs allow `Authenticated Users` modify; combined with an unauthenticated loopback service this is acceptable only for a trusted single-user workstation.
- **Unverified browser-network assumptions:** loopback `127.0.0.1` is accessible to local processes and local users; a local shared machine could access the dashboard.
- **Archive 2026-12-25 is `OPEN`** with 407 pending outcomes; next authorized `run` startup would attempt catch-up/finalization (a write). Not performed in this review. Finalization depends on stored outcomes and the designed lifecycle.
- **No schema compatibility guard:** a future schema change without an explicit check could run new code against an old database. Implement the proposed fail-closed policy before any schema change.
- **Single-version config loading:** only one version per `model_id` in `configs/`; historical archives freeze old configs, but operating two model versions side-by-side needs a separate design decision.
- **Docker LIVE mode unverified:** container live collection previously timed out (`0/8` endpoints); if the owner chooses Docker, a separate bounded validation task is required; simulated persistence is verified.
- **Storage growth and encryption key management:** off-machine/encrypted backup adds operational burden; owner must choose destination and key handling.
- **Exports are not authoritative:** backing up exports is optional; they can be regenerated and should not be confused with archives or the database.

**Unresolved questions for the owner:** see §12.

---

## 12. Owner decision register

All decisions below are **awaiting explicit owner approval**; none is approved or implemented.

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

---

## 13. Files changed and justification

Documentation/report only:

| File | Change and reason |
|---|---|
| `reports/2026-12-27-operational-review-runtime-backup-deployment-migration.md` | New dated assessment/recommendation report (this file). |
| `ROADMAP.md` | Records Follow-up Item 2 — Operational Review as completed as an assessment/recommendation deliverable, links this report, states the operational policy recommendations are awaiting owner decisions, and states no backup automation, retention cleanup, deployment change, network exposure or migration implementation is authorized. Updates exit-gate item 5 and appends a decision-log row. Preserves all Step 0A and Phase 1 approvals and all Step 0B / Phase 2–6 boundaries. |
| `README.md` | One factual sentence in "Configuration & versioning" corrected: it stated that rebuilding with a changed config hash replaces that model's snapshots while provisional, but `gsi/db.py` `register_config_identity` rejects a changed hash for the same `config_id` (`ConfigIdentityError`) and requires a new `model_version`/`config_id`. This correction is necessary to prevent a direct contradiction with inspected code for the configuration-versioning part of this review; no policy or code changed. |

Other documents were not changed. `specifications/daily-research-archive.md` wording about "schema, migrations" and "existing `runtime/` copy procedure" is imprecise relative to the code (no migration framework / no scripted online backup); it is not a direct approval-status contradiction and was left unchanged. Recommend updating it in a later documentation change after the owner decides the operational policy.

No implementation code, tests, schemas, configs, databases, runtime files, backups, archives, deployment or server settings were changed. No tests were run; no CI was run or claimed.

---

## 14. Validation performed

- Approved-status and scope check: baseline `main` at `5fa6c16ff2cd1d9eed01501fd3d31997955eb71f`, clean tree before changes; Step 0A and Phase 1 approval records and Step 0B / Phase 2–6 boundaries preserved.
- Read-only database inspection: live `PRAGMA quick_check` = `ok`; main DB SHA-256 identical before/after; only `-shm` mtime updated by the read-only WAL open; `-wal` unchanged at 0 bytes; no database writes or migrations performed.
- Archive inspection: all live and simulated archive days' checksum files match their files; 8 files per day; manifests parsed; `_audit/audit.jsonl` events read; no `_revisions` or `_preserved` directories present; no archive for 2026-12-26 or 2026-12-27.
- `git diff --check` clean; working-tree scope limited to the three files listed in §13.
- No runtime-state-changing command run (no `run`, `collect`, `archive`, `rebuild`, `status`, `simulate`, backup or migration). No CI result exists or is claimed.
- No backup was created or deleted.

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
