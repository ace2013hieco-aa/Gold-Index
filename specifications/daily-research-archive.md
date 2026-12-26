# Permanent Daily Research Archive — Storage Specification

**Applies to:** GSI Step 0A (`v0.1.0`) only. This is research evidence storage, not a Step 1 feature and not a trading system.
**Scope:** automatic UTC daily archives of every committed research observation, read-only historical access, lifecycle, integrity verification, audited revisions and restoration on another machine.

---

## 1. Two storage layers

| Layer | Location | Role |
|---|---|---|
| **Primary operational database** | `runtime/live.sqlite3` (LIVE), `runtime/simulated.sqlite3` (SIMULATED) | Authoritative research store. Raw cycles first, then rebuilt snapshots and forward outcomes. Existing schema, migrations and incremental persistence are unchanged. Queries span calendar days. |
| **Permanent daily archive** | Live: `data/daily/YYYY-MM-DD/` · Simulated: `data/simulated/daily/YYYY-MM-DD/` | Self-contained, human-readable research evidence per UTC calendar day. Written from committed SQLite records only. Independent of `exports/` and of backup retention. Never deleted automatically. |

The archive is **not** a replacement for SQLite and SQLite is **not** replaced by daily databases. The SQLite store remains the source of truth; archives are deterministic exports of committed records. If an archive is lost or damaged, it can be rebuilt from SQLite (`archive --regenerate --date`) with an audit entry.

The two trees are isolated by mode and by path. LIVE code never reads or writes `data/simulated/`; SIMULATED code never reads or writes `data/daily/`. A manifest also carries `mode` (`LIVE` or `SIMULATED`) and `simulated` (`true`/`false`).

---

## 2. Directory layout

```
data/
├─ daily/                              LIVE archives
│  ├─ 2026-12-23/
│  ├─ 2026-12-24/
│  ├─ 2026-12-25/
│  ├─ _audit/audit.jsonl               append-only audit log (live)
│  └─ _revisions/<YYYY-MM-DD>/<revision-id>/   immutable revision folders
├─ simulated/
│  └─ daily/                           SIMULATED archives + _audit + _revisions
└─ sample/
   └─ daily/2026-12-23/                committed verified sample (SIMULATED fixture)
```

`data/daily/` and `data/simulated/daily/` are generated local research evidence and are gitignored (they are kept on disk and never deleted by an ordinary cleanup). A small, verified sample archive (`data/sample/daily/2026-12-23/`, built from the 82-minute SIMULATED fixture) is committed for inspection without an installation.

Archive date folders use the **UTC date** of the observation (`cycle_completed_at` / snapshot `as_of`). Forward outcomes are stored with the snapshot's UTC date, with `crosses_midnight: true` when `target_ts` falls on the next UTC date, so all three horizons of a snapshot stay in the day that produced the score.

---

## 3. Daily archive contents

Every day folder must contain exactly these eight files (verified by `verify_archive`):

| File | Content |
|---|---|
| `manifest.json` | Archive metadata, lifecycle, counts, file sizes and hashes, config hashes, checkpoint. |
| `raw_market_data.jsonl` | Original source observations for every endpoint at every cycle. |
| `factor_observations.jsonl` | One record per model × cycle × active factor with raw feature values, Z/normalized readings, median/MAD, scale floors, baseline sample counts, weights and weighted contributions. |
| `gsi_snapshots.jsonl` | One record per model × cycle: raw/smoothed composite, momentum-only baseline values, config ID/hash, suppression status/reason codes, provenance. |
| `forward_outcomes.jsonl` | One record per scored snapshot × horizon (15/30/60 m): entry timestamp/price, return, exit price, resolution timestamp, status `RESOLVED`/`PENDING`/`UNRESOLVED`, resolution reason. |
| `source_health.jsonl` | Per cycle × endpoint: availability, HTTP status, error, source age, quality status, collection failure flag, last successful update. |
| `configuration.json` | Frozen model configurations used for the day (public config payloads plus hashes) and mode/warning metadata. |
| `checksums.sha256` | SHA-256 of each of the seven files above plus `manifest.json`, one `digest  filename` line per file, sorted deterministically. |

JSONL files are sorted by `record_id` and serialized with sorted keys and compact separators, so a rebuild from the same SQLite state produces byte-identical files.

### 3.1 Stable record identifiers

| Record | ID format |
|---|---|
| Raw observation | `raw:<cycle_id>:<endpoint>` |
| Source health | `health:<cycle_id>:<endpoint>` |
| Factor observation | `factor:<config_id>:<cycle_id>:<factor_id>` |
| GSI snapshot | `snapshot:<config_id>:<cycle_id>` |
| Forward outcome | `outcome:<config_id>:<cycle_id>:<horizon_minutes>` |

All records carry `archive_date`, `data_mode` (`LIVE`/`SIMULATED`), `simulated` and `kind`, plus the original timestamps and configuration identifiers. Raw records keep `source_ts`/`observed_at` and `received_at`/`ingested_at` separate.

### 3.2 Suppression, provenance and historical outcomes

- Snapshots keep `evaluated`, `suppressed`, `suppression_reason_codes` and full `suppression_reasons`; suppressed snapshots are never silently dropped and have no invented score.
- Snapshot `calculation_provenance` is `ORIGINAL_STORED` for normal archive writes. Revision folders use `RECALCULATED_REVISION` and a separate `revision_id`, so an original score can always be distinguished from a later recalculation and from the model version that produced each.
- Pending outcomes are included with `resolution_status: "PENDING"`; missing future observations are never invented. A finalized day contains only matured (`RESOLVED`) or explicitly `UNRESOLVED` outcomes (`PENDING` count = 0).

### 3.3 Manifest fields

`manifest.json` contains: `schema_version` (`gsi.daily-archive-manifest/0.1`), `archive_date`, `created_utc`, `updated_utc`, `finalized_utc` (or `null`), `lifecycle_status`, `mode`, `simulated`, `application_version`, `database_schema_version`, `warning`, `record_counts`, `record_count_total`, `model_config_hashes` (config ID → list of SHA-256 values present that day), `configuration_files`, `files` (each content file with byte size and SHA-256), `source_health_summary` (per endpoint observation/ok/failed/stale/invalid counts and last success) and `checkpoint` (`last_cycle_id`, `record_ids_sha256`, `content_sha256`, `pending_outcomes`).

---

## 4. Automatic archival process

Write paths:

- **Collector** (`gsi/collector.py`): after each successful poll and rebuild, syncs the observed UTC day archive. Archive errors are logged and do not stop collection; the startup catch-up and next poll retry idempotently.
- **Simulated fixture** (`gsi/simulate.py`): creates the isolated simulated archive during fixture generation.
- **CLI** (`gsi/cli.py`): `import-raw`, `rebuild`, `export` and `archive` sync archives; `run` performs a startup catch-up sync before serving. The running server's `/api/archive/*` routes never write.
- **Manual**: `python run.py archive [--simulated] [--date YYYY-MM-DD]`.

The export is **idempotent and deterministic**:

1. Build canonical content in memory from committed SQLite rows for that UTC date, using injected `now` only for lifecycle decisions (no wall-clock data is written into data files except manifest timestamps).
2. Compare content hashes with an existing verified archive.
3. If identical and state matches, do nothing.
4. Write changed files atomically (temp file + replace) into a staging folder and swap it into place, with `manifest.json` and `checksums.sha256` written last, so a crash leaves either the previous valid archive or no manifest/checksums (detected as an interrupted OPEN/PROVISIONAL archive and repaired from SQLite with audit `recovered_after_interruption`).
5. Store a progress checkpoint in SQLite meta `archive_checkpoint:<YYYY-MM-DD>` (last cycle ID, record-ID hash, content hash, counts, status, last exported time). Record IDs make retries duplicate-free even if the checkpoint is lost.
6. Verify every written folder against its manifest and checksums.

The canonical SQLite state is verified against the archive on every sync: a tampered OPEN/PROVISIONAL folder is repaired from SQLite (audited); a tampered or changed FINALIZED folder is never overwritten (see §5–§6).

---

## 5. Lifecycle and finalization

```
OPEN ──(UTC day ended)──▶ PROVISIONAL ──(all outcomes mature/UNRESOLVED)──▶ FINALIZED
  │                            │
  └────────────── damaged ────┴──▶ INTEGRITY_ERROR (protected; explicit regenerate required)
```

| State | Meaning |
|---|---|
| `OPEN` | The archive date is the current UTC date. New cycles/outcomes are added as they arrive. |
| `PROVISIONAL` | The UTC day has ended, but at least one eligible forward outcome is still `PENDING`. The day is updated as outcomes mature; it is not final. |
| `FINALIZED` | The day ended and all eligible outcomes are `RESOLVED` or `UNRESOLVED`. The folder is immutable; in-place updates are refused. |
| `INTEGRITY_ERROR` | A protected or corrupted archive failed verification. It is reported in the dashboard/API and is never used as valid data. |

A day becomes finalizable at **`next UTC midnight + max horizon (60 min) + outcome tolerance (90 s) + 1 s`** for the configured models. At that time `sync_archives(..., resolve=True)` resolves pending outcomes against real stored ticks; if none exist within tolerance they become `UNRESOLVED` with reason codes. A missing future tick never produces a synthetic price, return or date. If late data arrives after finalization, the original archive stays untouched and the corrected canonical content is written to a separate revision folder (§6).

As-of `now` is injected for tests and CLI `--now`; no future-dated data is included.

---

## 6. Immutability, revisions and regeneration

- **FINALIZED archive, canonical content unchanged:** sync returns `unchanged` (no writes).
- **FINALIZED archive, canonical content differs** (for example a late tick or a rebuild with changed scores): the original folder is left byte-for-byte unchanged. The new content is written to `data/<mode>/.../_revisions/<date>/<YYYYMMDDTHHMMSSZ>-<content-hash8>/` with lifecycle `REVISION`, `calculation_provenance: "RECALCULATED_REVISION"`, `revision_of_archive_date`, `original_checksums_sha256` and a reason. An audit entry `revision_recorded` is appended to `_audit/audit.jsonl`.
- **Damaged FINALIZED archive** (checksum mismatch, missing file, malformed manifest next to a checksum file): sync logs `integrity_error_detected`, returns `INTEGRITY_ERROR`, and refuses to overwrite. The dashboard and API expose the error and do not silently serve the damaged data. Recovery is the explicit, audited command `python run.py archive [--simulated] --regenerate --date YYYY-MM-DD`, which rewrites the day from SQLite and appends `regenerated` (previous checksum hash, previous errors, new content hash, lifecycle) to the audit log.
- **Damaged OPEN/PROVISIONAL archive:** treated as an interrupted write; repaired deterministically from SQLite and audited as `recovered_after_interruption`.
- **Audit log:** `<archive_base>/_audit/audit.jsonl` (live and simulated have separate logs). Events: `finalized`, `revision_recorded`, `integrity_error_detected`, `recovered_after_interruption`, `regenerated`.

Rebuilds have their own run identifier (`run_id` in `rebuild_state` output, stored in SQLite meta `last_rebuild_run_id`). A rebuild never overwrites raw observations and never overwrites a finalized archive; any changed historical result becomes a revision folder/audit entry.

---

## 7. Integrity verification

`verify_archive(day_dir, expected_date)` is read-only. It checks:

- folder exists and all eight required files exist;
- `checksums.sha256` has well-formed, safe entries, lists every required content file + manifest exactly once and no unexpected files;
- actual SHA-256 matches `checksums.sha256` for every listed file;
- `manifest.json` parses and has all required fields, valid lifecycle and `finalized_utc` when `FINALIZED`;
- manifest `archive_date` matches the expected date;
- each content file's byte size and SHA-256 match the manifest `files` list;
- every JSONL file parses and its record count matches `record_counts`; `record_count_total` matches the sum;
- `configuration.json` has a `models` list.

Any failure sets `ok=false` and lifecycle `INTEGRITY_ERROR` with error messages. The dashboard shows an integrity badge/warning; `/api/archive/day`, `/compare` and `/export` return an error (`ArchiveIntegrityError` → JSON error) instead of serving damaged data. `archive --verify` exits non-zero if any archive is not OK.

---

## 8. Live / simulated separation and governance

- Separate SQLite stores (`runtime/live.sqlite3`, `runtime/simulated.sqlite3`) and separate archive trees (`data/daily/`, `data/simulated/daily/`), audit logs and revisions.
- Manifest and every record carry mode/simulated flags; simulated warnings are embedded in configuration/manifest.
- Test `test_live_simulated_archive_isolation` checks that live sync never writes the simulated tree and vice versa.
- Archives are research evidence: no automatic deletion in the collector, CLI, rebuild or server. No cleanup routine removes them. To remove an archive, the owner must do it manually.
- Old configuration versions are preserved in each day's `configuration.json` and in snapshot/factor `config_id`, `config_sha256` and `model_version`. Changing current configs/weights never edits old archive files; a recalculation is a separate audit/revision.
- SQLite backups/restores remain separate from the archive: the existing `runtime/` copy procedure is unchanged and archive folders are not part of backup retention rules.

---

## 9. Commands and API

CLI:

```sh
python run.py archive --json                    # sync + finalize all live dates, print summary
python run.py archive --verify --json           # verify all live archives (read-only)
python run.py archive --date 2026-12-24         # one live date
python run.py archive --regenerate --date 2026-12-24   # explicit audited regeneration from SQLite
python run.py archive --simulated --verify      # simulated tree only
python tools/verify_archive.py data/sample/daily/2026-12-23   # any folder, including the sample
```

Read-only HTTP endpoints (file access only; no SQLite access or writes):
`GET /api/archive/dates`, `GET /api/archive/day?date=YYYY-MM-DD[&include_raw=1][&include_factors=1&config_id=...&cycle_id=...]`, `GET /api/archive/compare?a=&b=&model_a=&model_b=[&session_a=&session_b=]`, `GET /api/archive/export?date=&format=json|csv|zip`. See `specifications/historical-dashboard.md`.

---

## 10. Sample archive

`data/sample/daily/2026-12-23/` is a committed verified archive built from the deterministic 82-minute SIMULATED fixture (`--seed 7 --end 2026-12-23T17:00:00Z`):

- lifecycle `FINALIZED`; mode `SIMULATED`, `simulated: true`;
- 164 cycles; records: 1,312 raw, 656 factor observations, 328 snapshots, 84 forward outcomes, 1,312 health rows (total 3,692);
- config hashes: composite `d3a5e4e385fc9b26da477da54956fa8344417e5382a2df0f5382bc1d2004e002`, baseline `6974a4d1081acb60f3e243508cdd40456a2fa3e457e71e5d8803adce9c887a36`;
- verify with `python tools/verify_archive.py data/sample/daily/2026-12-23` (expected `ok=True`, 0 errors). It is a demonstration of the storage format only and is not market evidence.

---

## 11. Restore and access on another machine

The archived data is self-contained plain JSON/JSONL/SHA-256 files. No database is needed to read an archive.

1. **Copy the project** (preferred) to the new machine, keeping relative paths. Python 3.12+ is the only requirement.
2. **Copy the archive folders** if they were not already in the project copy:
   - live: `data/daily/` (including `_audit/` and `_revisions/` if present) → same path on the new machine;
   - simulated: `data/simulated/daily/` → same path.
3. **Verify** after copying: `python run.py archive --verify` (live) and `python run.py archive --simulated --verify` (simulated). Or verify any single folder, including the sample, with `python tools/verify_archive.py <folder>`.
4. **Access the data:**
   - Open the dashboard with `python run.py run --no-collector` (live tree) or `python run.py run --simulated --port 8770` (simulated tree) and select the Historical research archive section. Old days load from files even without a SQLite database.
   - Or read the JSONL files directly; every line is a JSON object described in §3.
5. **Restore the operational database (optional, separate from archives):** copy the SQLite store from its own backup to `runtime/live.sqlite3` (or `runtime/simulated.sqlite3`) with any `-wal`/`-shm` handled by SQLite, then run `python run.py status` and `python run.py archive --verify`. If the SQLite store is missing or damaged but archives exist, browsing archived days still works; new collection starts a fresh live store.
6. **Regenerate archives from SQLite (only if an archive copy was lost/damaged):** `python run.py archive --date YYYY-MM-DD` (or `--regenerate --date YYYY-MM-DD` for a protected day; this is audited). Deterministic output matches the original content hashes when SQLite is unchanged.
7. **Do not** copy live archives into `data/simulated/daily/` or the reverse; keep the two trees separate. Never hand-edit archived files when you need a correction: use a rebuild/revision workflow so the audit log and checksums stay consistent.

A portable source zip (`dist/gsi-step0a-portable.zip`, when built) excludes `runtime/` and the generated `data/daily/` / `data/simulated/daily/` trees, and includes the committed sample archive under `data/sample/`. Include `data/` explicitly if you need the full live history on the other machine.

---

## 12. Docker persistence

The container runs the prototype as an unprivileged user (`10001:10001`) and writes two kinds of state:

- **Operational state — `/app/runtime`:** the live or simulated SQLite database, WAL/SHM files, logs, PID/lock files and any raw import files. This is the authoritative store. Without it the container starts a fresh warm-up on every run.
- **Research evidence — `/app/data`:** the permanent daily research archives under `/app/data/daily/` (LIVE) and `/app/data/simulated/daily/` (SIMULATED), plus `_audit/` and `_revisions/`. These are deterministic exports of committed SQLite records. They are separate from the operational database and must survive a `--rm` container recreation.

Both are declared as `VOLUME` in the Dockerfile:

```
VOLUME ["/app/runtime", "/app/data"]
```

The `.dockerignore` keeps the generated local trees `data/daily/` and `data/simulated/daily/` out of the image. A built image ships only source and the committed sample archive under `data/sample/`; it does not package your accumulated research archives into the image. If you copy a built image to another machine and run it without both volumes, the operational database is lost and the daily archives the container wrote since the last volume mount are lost.

Committed verification scripts (run from the project root; outputs committed under `tools/`):

1. `sh tools/docker_persistence_sim.sh`, `powershell -File tools/docker_persistence_sim.ps1` or `cmd /c tools\docker_persistence_sim.cmd` — builds the image, creates fresh runtime/data named volumes, writes the SIMULATED fixture archive to `/app/data/simulated/daily/2026-12-23`, verifies the exact folder inside containers with `tools/verify_archive.py`, recreates the container on the same volumes, re-verifies, and compares `sha256sum` of `manifest.json` and `checksums.sha256` before/after. Outputs: `tools/docker_persistence_output.txt`, `tools/docker_persistence_output_ps1.txt`, `tools/docker_persistence_output_cmd.txt`.
2. `bash tools/docker_image_exclusion_check.sh` — exits non-zero unless `/app/data/daily` and `/app/data/simulated/daily` contain zero files in the image and the committed sample archive is present. Output: `tools/docker_image_exclusion_output.txt`.
3. `bash tools/docker_persistence.sh` — controlled LIVE-mode attempt using the approved free Gold-API.com collector on fresh named volumes, verifying the resulting `/app/data/daily/YYYY-MM-DD` archive before/after recreation and comparing manifest/checksum hashes. Output: `tools/docker_live_persistence_output.txt`.

2026-12-26 results: the SIMULATED archive persisted across container recreation with identical `manifest.json` and `checksums.sha256` hashes and zero verification errors; image exclusion passed (0 files under both generated daily trees, 8 files in the committed sample). The `.sh`, `.ps1` and `.cmd` simulated runs all exited 0 (each run's before/after hashes are in its own output file; hashes differ across runs because manifest timestamps differ, but each run proves identity across recreation). The LIVE-mode script ran and archived/recreated hashes matched, but container HTTPS requests to `api.gold-api.com` timed out (`endpoints_ok: 0/8`, `URLError: handshake operation timed out`) even though the host request succeeded. Valid real live-observation capture and persistence inside Docker therefore remain **unverified**; no endpoints were fabricated.

The authoritative evidence is the committed scripts and their captured outputs. If Docker is unavailable in another environment, persistence is **not verified** there and must be completed with the committed scripts.
