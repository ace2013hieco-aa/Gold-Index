# GSI — WP-1 Standalone Database Snapshot Component Implementation Report (2026-12-27)

**Date:** 2026-12-27
**Type:** Implementation report for authorized WP-1 scope only.
**Status:** Implemented and locally validated; **pending independent adversarial audit**. This report does not claim owner acceptance or audit completion.
**Baseline:** `517218ac1011ee44a8c5df43c9b0a9895469d1ba` (`origin/main`; clean tree at start).
**Authorization:** Owner authorization dated 2026-12-27 for WP-1 standalone database snapshot components and required staging infrastructure only.
**Policy preserved:** OD-6, OD-10 and all other owner-approved policy remain unchanged. The daily/monthly retention-slot choice remains unresolved. WP-2, Step 0B and Charting Workspace Phases 2–6 remain not authorized and not started.

---

## 1. Executive outcome

WP-1 was implemented as a database-only snapshot component facility with private same-volume staging, SQLite Online Backup API capture, independent read-only verification, immutable component metadata/checksums, external publication receipts, conservative recovery, and explicit non-durable Windows namespace reporting.

No LIVE database was accessed, opened, queried, copied or backed up. No WP-2 behavior, complete OD-10 backup set, archive capture, retention rotation, cleanup, deletion, restore drill, schema/config change, deployment or migration was implemented or performed.

## 2. Exact scope delivered

- Standalone SQLite database snapshot creation using the standard-library SQLite Online Backup API.
- Read-only, independent snapshot verification using `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, mode/schema validation, expected table/column presence, and self-containment checks.
- Component format under `components/database/<snapshot-id>/` with exactly:
  - `snapshot.sqlite3`
  - `component.json`
  - `checksums.sha256`
- Unique `snapshot_id` and `logical_snapshot_id` generation and preservation checks.
- Private staging and exclusive locking for snapshot IDs and logical snapshot identities.
- File-data flushing and hash verification of all three authoritative files before publication.
- Same-volume publication operation with actual operation-result recording.
- External receipt at `components/receipts/<snapshot-id>.json`.
- Conservative receipt validation, absent-receipt recovery, malformed/conflicting receipt preservation, and failed-publication recording.
- Read-only startup scan reporting visibility, content validation, receipt status, publication evidence/history and abandoned staging without cleanup.
- Automated tests using disposable synthetic SQLite databases and temporary directories.

## 3. Files/components changed

| File | Change |
|---|---|
| `gsi/database_component.py` | New WP-1 implementation module |
| `tests/test_database_component.py` | New 39-test WP-1 synthetic-data test suite |
| `ROADMAP.md` | Recording WP-1 implementation status and non-authorization boundaries |
| `README.md` | Updated test counts and added WP-1 module mention |
| `REVIEWER_GUIDE.md` | Updated test counts and test-suite description |
| `reports/2026-12-27-wp1-database-snapshot-component.md` | This dated report |

No production configuration, schema, LIVE data, archive, revision, audit or preserved artifact was modified.

## 4. Architecture and data flow

1. Caller supplies a synthetic/test SQLite source path and a target root.
2. WP-1 validates identifiers and rejects forbidden LIVE locations before opening the source.
3. Per-snapshot and per-logical-snapshot locks are acquired under `components/.locks/`.
4. Private staging is created under `components/database/.staging-<snapshot-id>-<random>/` on the same volume as the final component path.
5. The SQLite Online Backup API copies the source into staged `snapshot.sqlite3`; the destination is converted to a self-contained DELETE-journal database.
6. Staged snapshot, metadata and checksums are written, flushed and independently verified.
7. Existing logical-snapshot bindings are checked; a conflicting hash for the same `logical_snapshot_id` is rejected.
8. The staged directory is renamed to `components/database/<snapshot-id>/`.
9. The final component is re-verified; an external receipt is created without overwriting an existing receipt.
10. Failure before publication cleans only the current job's private staging. Failure after rename retains the visible component and never deletes published generations.
11. Startup scan inspects components/receipts read-only and reports state without cleanup.

## 5. SQLite snapshot method and verification

- Source is opened through a read-only SQLite URI and `PRAGMA query_only = ON`; active SQLite file copying is not used.
- `sqlite3.Connection.backup()` performs the transactionally consistent online backup.
- The backup API copies the source header, including WAL mode, so the completed destination is explicitly converted to `journal_mode = DELETE` and closed cleanly.
- Snapshot verification reopens the destination independently read-only and checks:
  - full `PRAGMA integrity_check` (not only `quick_check`);
  - `PRAGMA foreign_key_check`;
  - stored `meta.mode` is a valid project mode and matches expected metadata when supplied;
  - stored `meta.schema_version` matches the current project schema version;
  - expected project tables and required columns exist;
  - journal mode is not WAL and no `-wal`, `-shm` or `-journal` sidecars are required or left behind;
  - recorded byte size and SHA-256 match actual bytes.
- Verification metadata is generated from the destination snapshot and stored without hashing `component.json` inside itself.

## 6. Component and receipt formats

### 6.1 `component.json`

Includes format version, `snapshot_id`, `logical_snapshot_id`, `artifact_type = "database_snapshot_component"`, `set_id = null`, `od10_complete = false`, `archive_tree_included = false`, an explicit statement that it is **NOT a complete OD-10 backup**, snapshot filename/size/SHA-256, capture timestamps, non-credential source identity (basename and hashed resolved path), application version, database mode/schema/table metadata, read-only verification results, creation metadata, and explicit namespace-durability `UNPROVEN` metadata.

### 6.2 `checksums.sha256`

Deterministic two-line sidecar binding `snapshot.sqlite3` and `component.json`; it does not hash itself. Verification rejects missing/malformed/duplicate/unsafe entries and hash mismatches.

### 6.3 External receipt

`components/receipts/<snapshot-id>.json` binds snapshot/logical identity, artifact type, component location, hashes for all three authoritative files, publication attempt identity where an operation occurred, operation result, timestamps, publisher/application version, verification result, file-data flush evidence for all three authoritative files, and explicit `namespace_durability = UNPROVEN` / `NAMESPACE_DURABILITY_UNPROVEN` with the receipts-directory limitation stated.

Receipts distinguish publication attempts and outcomes:

- A successful/failed publication operation records `PUBLICATION_OUTCOME_RECORDED`.
- A successfully published component whose receipt could not be written is reported visible/content-valid with incomplete publication evidence (`ATTEMPT_RECORDED_OUTCOME_UNKNOWN`) and no fabricated receipt.
- Receipt recreation after absent-receipt recovery records `receipt_origin = RECOVERY_RECREATION`, `NO_ATTEMPT_RECORD_SURVIVES`, operation result `UNKNOWN`, no fabricated publication attempt ID, and no publication timestamp.

## 7. Staging and publication behavior

- Staging and final paths are sibling directories under `components/database/`, so publication uses a same-volume rename. No cross-volume copy-and-delete publication is used.
- Locks are exclusive lock files under `components/.locks/`; lock acquisition prevents concurrent jobs from claiming the same snapshot ID or logical identity.
- Existing final components are never overwritten.
- Existing `components/database/.staging-*` directories and `components/receipts/.tmp-*` files are reported by startup scan as incomplete/abandoned staging and are not deleted.
- On an exception before final rename, only the current job's private staging is removed. On an exception after final rename, the visible component is retained.
- On a failed rename, the observed failure is recorded in an external failure receipt when possible, and the failure is reported by startup scan as `PUBLICATION_OPERATION_REPORTED_FAILED_NO_GENERATION_VISIBLE`, not as a previously published generation that disappeared.
- Earlier generations are never removed or modified by WP-1 publication/recovery.

## 8. Windows durability limitations

- Windows application-level APIs do not currently establish directory-entry/namespace durability for published generation paths.
- Namespace durability MUST remain `UNPROVEN` and is reported as `NAMESPACE_DURABILITY_UNPROVEN`.
- No `PUBLISHED_DURABLE` state can be emitted, and receipt parsing rejects any attempted durable-publication declaration.
- File-data flushes (`os.fsync` / file-handle FlushFileBuffers semantics) are recorded only as file-data flush evidence, never as directory-entry durability.
- Successful same-volume rename is recorded as `PUBLICATION_OPERATION_SUCCEEDED`, not as durable namespace persistence.
- No undocumented NT API, `MoveFileExW` write-through claim, root-to-leaf directory-flush guarantee or volume-flush guarantee was introduced.
- Startup scan reports at most `RESTART_VISIBLE_CONTENT_VALIDATED`; it never reports `RESTORE_VERIFIED`. No restore drill was executed.

## 9. Tests and exact results

All tests used disposable synthetic SQLite databases and temporary directories; no LIVE database path was used.

| Command | Result |
|---|---|
| `python -m pytest tests/test_database_component.py -q --tb=short` | **39 passed in 2.73s** (final focused run) |
| `python -m pytest tests/ -q --tb=short` | **416 passed, 120 subtests passed in 55.66s** |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 226 tests in 52.316s — OK** |
| `python -m compileall -q gsi/database_component.py tests/test_database_component.py` | exit 0 |
| `git diff --check` | clean |

Coverage includes: normal and WAL-mode snapshots; synthetic concurrent writes; self-containment; truncated/invalid snapshots; schema/table mismatch; source unavailable/interrupted snapshot cleanup; metadata fields and no self-hash; checksum mismatch/malformed/missing/extra files/path traversal/duplicate entries; duplicate snapshot ID; same-logical-snapshot copy identity; conflicting logical ID/hash rejection; staging same-volume rename; lock collision; target-exists; publication failure; interruption before rename and after rename; incomplete/orphaned staging reporting without deletion; prior generation retention; valid/absent/malformed/conflicting receipt handling; receipt flush failure; receipt-without-component success/failure/recovery classifications; visible component with attempt/unknown outcome; failed receipt with visible component conflict; no false durable-publication output; startup never reports restore verification; scan makes no deletions.

No actual power-loss or filesystem crash experiment was performed, per authorization.

## 10. Security and LIVE-data isolation evidence

- WP-1 rejects repository `runtime/` locations, `live.sqlite3` paths and other forbidden LIVE-path patterns before opening the source.
- An additional stored `meta.mode == LIVE` check rejects a LIVE-labelled database before the SQLite backup operation.
- Tests create only temporary synthetic databases labelled `SIMULATED` under temporary directories; no repository runtime path or LIVE database was accessed.
- External receipt and component paths use constrained identifiers validated against path traversal/unsafe characters.
- Component verification rejects unexpected entries, symlink entries, unsafe checksum paths and malformed metadata.
- Source identity metadata records only basename and hashed resolved path, not credentials or raw sensitive connection data.
- No runtime logs, database contents or sensitive application data are printed by the module.

## 11. Known limitations and deferred work

Deferred by authorization and not implemented: WP-2 complete backup sets, OD-10 daily archive capture/manifest, archive/revision/audit preservation packaging, OD-6 replacement-gate implementation, retention counting/rotation, daily/monthly slot policy, WP-1 retention/deletion policy, generation retirement records, scheduled backups, restore drills, migrations, deployment/network/auth changes, and any LIVE backup.

Known operational limitation: WP-1 is database-only and cannot be represented as a complete OD-10 backup. Namespace durability remains unproven on current documented Windows APIs. No mechanism can prove a previous publication was namespace-durable.

## 12. Explicit confirmation of non-performed work

The following were **not** performed: WP-2 implementation; complete OD-10 backup-set creation; archive-tree copying or packaging; final backup-set manifest; archive reconciliation/capture; LIVE backup or LIVE database access; restore drills; retention rotation or cleanup; deletion of any backup, archive, revision, audit or preserved data; generation retirement; schema migration; configuration-versioning work; cTrader/broker integration; Step 0B; Charting Workspace Phases 2–6; commit/push of unauthorized scope.

## 13. Commit SHA(s)

- Baseline: `517218ac1011ee44a8c5df43c9b0a9895469d1ba`
- WP-1 implementation commit: `5875e75631aa2a95db092cb7d027c6e5f9f3c5ef` (`feat(backup): implement WP-1 standalone database snapshot component`)
- Documentation/report commit: `68fc0e46c00d0bdb59d8b48c9789103dfc01d469` (`docs(operations): record WP-1 database snapshot component implementation`)

## 14. Push result

Pushed complete implementation and documentation commits to `origin/main` without force-pushing or rewriting history:

```text
$ git push origin main
To https://github.com/ace2013hieco-aa/Gold-Index.git
   517218a..68fc0e4  main -> main
```

The record commit that fills in the documentation commit hash and push output above is pushed immediately after; the final remote tip and clean working-tree status are confirmed in the delivery message.

## 15. Working-tree status

Clean at baseline. After the implementation and documentation commits were pushed, only this report's delivery-record update remained, which is committed and pushed immediately as the follow-up record commit; final clean status and remote SHA are verified in the delivery message.

---

## Delivery record

- Baseline: `517218ac1011ee44a8c5df43c9b0a9895469d1ba`
- WP-1 implementation commit: `5875e75631aa2a95db092cb7d027c6e5f9f3c5ef` (`feat(backup): implement WP-1 standalone database snapshot component`)
- Documentation commit: `68fc0e46c00d0bdb59d8b48c9789103dfc01d469` (`docs(operations): record WP-1 database snapshot component implementation`)
- Push: `517218a..68fc0e4  main -> main` to `origin` (`https://github.com/ace2013hieco-aa/Gold-Index.git`)
