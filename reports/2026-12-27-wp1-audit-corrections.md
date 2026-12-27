# GSI — WP-1 Adversarial-Audit Corrections Report (2026-12-27)

**Date:** 2026-12-27
**Type:** Audited-correction report for authorized WP-1 scope only.
**Status:** Five adversarial-audit findings corrected and locally validated; **pending independent re-audit**. This report does not claim owner acceptance or audit completion.
**Audit-correction baseline:** `919f8a8fdd81bf660a6c51f433aff484e4813df0` (`origin/main` and local `main`; clean tree at start).
**Original WP-1 implementation commit:** `5875e75631aa2a95db092cb7d027c6e5f9f3c5ef`.
**Correction code commit:** `278409ee228b4184af67ee87f19faeb6fd2301a8` (`fix(backup): correct WP-1 adversarial audit findings`).
**Authorization:** Existing owner authorization dated 2026-12-27 for WP-1 standalone database snapshot components only; no scope expansion.

**Policy preserved:** OD-6 and OD-10 remain unchanged. WP-1 is database-only and is **NOT** a complete OD-10 backup; it does not include `data/daily/` and cannot satisfy or weaken the OD-6 replacement gate. The unresolved daily/monthly retention-slot decision is unchanged. Windows namespace durability remains **UNPROVEN** (`NAMESPACE_DURABILITY_UNPROVEN`) and no durable-publication state is emitted. WP-2, LIVE backup/access, restore drills, retention rotation/cleanup/retirement/deletion, schema/config/ACL/encryption changes, Step 0B and Charting Workspace Phases 2–6 were not authorized and were not performed.

---

## 1. Executive outcome

All five independent adversarial-audit findings in `gsi/database_component.py` were corrected within existing WP-1 authorization:

1. Logical snapshot identity now requires a fresh `logical_snapshot_id` for every new capture and rejects caller-supplied reuse, including reuse when the snapshot hash matches.
2. Symlinked/reparse-point component directories, authoritative files, receipts and namespace directories are rejected before enumeration, reading, hashing, parsing or SQLite opening; `startup_scan` does not follow them.
3. Both final component and canonical receipt destinations are preflighted before snapshot creation/publication, and publication uses atomic no-replace moves for directories and receipt files, failing closed when unsupported.
4. Identity inventory now returns explicit completeness/errors/conflicts and fails closed on malformed, unreadable, contradictory or broken evidence without modifying existing records; `startup_scan` exposes the inventory result.
5. Source eligibility is explicitly synthetic/test-only: the stored `meta.mode` must be exactly `SIMULATED` before destination creation or the SQLite Online Backup API; missing/unknown/malformed/`LIVE` sources are rejected without creating a snapshot.

All tests use disposable synthetic SQLite databases and temporary directories. No actual LIVE database was opened, read, copied, backed up or modified.

---

## 2. Finding-by-finding corrections

### Finding 1 — Logical snapshot identity

**Original defect:** `publish_database_component()` allowed a caller-supplied `logical_snapshot_id` to be reused for a second new capture with the same snapshot hash, and the test `test_same_logical_snapshot_copy_preserves_identity` treated two separate publications as a legitimate copy.

**Correction in `gsi/database_component.py`:**

- New captures still generate a fresh UUID-based `logical_snapshot_id` by default; every new capture must have a logical identity not present in the existing identity inventory.
- Caller-supplied `logical_snapshot_id` reuse is rejected even if the new snapshot hash matches an existing binding. Reuse is checked against the complete inventory before staging and rechecked after capture before publication.
- A genuine immutable copy is treated as preserving the original `logical_snapshot_id` only as an unpublished filesystem copy/provenance scenario in tests: component metadata, checksums, hashes and receipt bytes remain unchanged, and the copied component passes exact snapshot/hash validation.
- The false two-separate-captures copy test was replaced with tests for distinct fresh identities, filesystem-copy identity preservation with provenance/checksum verification, rejection of existing logical-ID reuse, and the existing different-hash conflict check.
- No WP-2 ingestion, complete-set orchestration or copy API was added.

**Regression tests:**

- `test_two_separate_captures_with_identical_source_get_distinct_logical_ids`
- `test_filesystem_copy_of_immutable_component_preserves_identity`
- `test_reusing_existing_logical_id_for_new_capture_is_rejected`
- `test_same_logical_id_with_different_hash_is_identity_conflict`

### Finding 2 — Symlink/reparse-point safety

**Original defect:** Component verification used regular `is_dir()`/`is_file()` checks and could continue into metadata/checksum/hash/SQLite operations after encountering links; `startup_scan` followed generation directories; receipt parsing followed links; namespace directories were not validated without following links.

**Correction in `gsi/database_component.py`:**

- Added no-follow helpers (`_lexists`, `_is_link` covering symlinks and Windows junctions, `_lstat_mode`, `_path_namespace_error`, `_namespace_errors`, `_regular_file_error`).
- `verify_component()` rejects a symlinked/junction component directory before `iterdir()`, rejects any link entry before reading/parsing/hashing, requires authoritative entries to be regular files, and verifies resolved authoritative files remain within the expected component directory.
- `verify_snapshot()` rejects symlinked snapshot files and symlinked sidecars before SQLite opening; authoritative parsing helpers (`_parse_checksums`, `_metadata_checks`, `_parse_receipt`) reject symlinks before reading/parsing.
- `_create_snapshot()` rejects symlinked source files before SQLite opening.
- `publish_database_component()`, `recover_component()`, `_receipt_status()`, `_existing_logical_bindings()` and `startup_scan()` validate namespace directories without following links.
- `startup_scan()` does not follow symlinked generation directories; it reports them as `COMPONENT_SYMLINK_REJECTED` with content invalid and removes/repairs nothing. Non-directory generation entries are reported as `COMPONENT_ENTRY_INVALID`.
- Invalid/conflicting records are reported safely; symlinks and external targets are preserved untouched.

**Regression tests (`SymlinkSafetyTests`):**

- `test_component_directory_symlink_is_rejected_without_traversal`
- `test_snapshot_symlink_is_rejected_without_hashing_or_opening_target`
- `test_component_json_symlink_is_rejected_without_reading_target`
- `test_checksums_symlink_is_rejected_without_reading_target`
- `test_receipt_symlink_is_rejected_without_parsing_target`
- `test_symlinked_namespace_directory_is_reported_without_traversal`
- `test_publish_rejects_symlinked_namespace_directory`

Windows capability handling: `make_symlink` tries real `os.symlink` first and retains POSIX coverage without a platform skip. On this Windows host real file symlinks fail with `WinError 1314` (privilege not held), so the four file-symlink tests were skipped rather than falsely reported as passed. Directory-link tests fell back to unprivileged Windows junctions and ran/passed; POSIX runs use real symlinks.

### Finding 3 — Receipt collision and atomic no-overwrite publication

**Original defect:** Publication did not preflight the canonical receipt path; `_write_receipt_no_overwrite()` used check-then-`os.rename()`, which can replace an existing file on POSIX; component directory publication used plain rename and did not atomically enforce no-replace.

**Correction in `gsi/database_component.py`:**

- Before snapshot staging/creation/publication, `publish_database_component()` checks both final `components/database/<snapshot-id>/` and canonical `components/receipts/<snapshot-id>.json`. If either exists, the snapshot ID is rejected before snapshot creation and the existing receipt/component is preserved unchanged.
- Failed publication writes its failure receipt; retrying the same snapshot ID is rejected at preflight before snapshot creation/rename, preserving failure-receipt bytes. A retry with a new snapshot ID creates a separate record and does not overwrite the old failure receipt.
- Added `_atomic_move_no_replace()`: Windows uses `os.rename` (no-replace semantics, fails if destination exists); Linux uses `renameat2(..., RENAME_NOREPLACE)` via ctypes (with syscall fallback); other platforms or unsupported Linux support fail closed. Both staged component directories and receipt temporary files use this atomic move. No cross-volume copy-and-delete fallback exists.
- Receipt creation still performs a preliminary existence check, but the final move enforces no-replace atomically beyond that check; concurrent canonical receipt creation is preserved and reported as receipt-write failure/unknown outcome for the visible component.

**Regression tests (`NoOverwriteAndReceiptCollisionTests`):**

- `test_failed_publication_receipt_persists_and_same_id_retry_is_rejected`
- `test_retry_with_new_snapshot_id_preserves_old_failure_record`
- `test_concurrent_component_destination_creation_is_not_overwritten`
- `test_concurrent_empty_component_destination_is_not_overwritten`
- `test_receipt_no_replace_direct_existing_and_race_cases`
- `test_publish_receipt_race_after_component_move_preserves_competitor`
- `test_unsupported_atomic_no_replace_fails_closed_before_capture`
- Existing staging/publication tests updated to observe `_atomic_move_no_replace` and verify sibling same-volume staging and receipt moves.

### Finding 4 — Complete fail-closed identity inventory

**Original defect:** `_existing_logical_bindings()` silently skipped malformed/unreadable component or receipt records, so unsafe reuse or broken evidence could be ignored; `startup_scan` did not expose inventory completeness/errors/conflicts.

**Correction in `gsi/database_component.py`:**

- `_existing_logical_bindings()` now returns an explicit inventory object with `complete`, `bindings`, `errors`, `conflicts` and `namespace_errors`.
- Every visible component is verified via `verify_component()`; malformed/unreadable/invalid component records, malformed/unreadable/symlinked receipts, invalid receipt logical-ID/SHA-256 formats, canonical filename mismatches, contradictory component/receipt bindings, success receipts missing their expected generation, and conflicting same-logical-ID/different-hash bindings make the inventory incomplete and/or conflicting.
- Publication fails closed before staging/snapshot creation when inventory is incomplete, and rechecks completeness after capture. Existing malformed/broken records are never overwritten, deleted or repaired.
- `startup_scan()` exposes `identity_inventory`, `identity_inventory_complete`, `identity_inventory_errors`, `logical_identity_conflicts` and marks affected entries with `identity_inventory_incomplete` / conflict state. No-cleanup behavior is preserved.
- Valid unrelated components continue to permit publication with a fresh logical ID.

**Regression tests (`IdentityInventoryTests`):**

- `test_malformed_component_json_blocks_new_publication`
- `test_unreadable_receipt_marks_identity_inventory_incomplete`
- `test_permission_unreadable_receipt_marks_inventory_incomplete_posix` (skipped on Windows, runs on POSIX non-root)
- `test_contradictory_component_receipt_bindings_block_publication`
- `test_receipt_reporting_success_without_component_blocks_publication`
- `test_malformed_logical_binding_in_receipt_marks_inventory_incomplete`
- `test_valid_unrelated_component_permits_fresh_id_publication`

### Finding 5 — Synthetic-only source eligibility

**Original defect:** `_create_snapshot()` rejected only `meta.mode == "LIVE"` after opening the source; missing/unknown/malformed modes could reach the Online Backup API, and `verify_snapshot()` accepted `LIVE` as a valid stored mode.

**Correction in `gsi/database_component.py`:**

- Added `_require_synthetic_source_mode()` requiring an explicit stored `meta.mode` value exactly equal to `SIMULATED` before destination creation and before the Online Backup API call. Missing row, non-string/malformed, whitespace variants, lowercase variants, unknown values and `LIVE` are rejected with `ComponentError`.
- Added `_run_online_backup()` as the single Online Backup API invocation point for testability; rejection occurs before it is called and before destination creation/snapshot file creation.
- Preserved canonical repository/forbidden runtime-path and `live.sqlite3` path rejection before source opening; this is a canonical path guard, not a claim of arbitrary LIVE-database detection.
- `verify_snapshot()` and component metadata validation now also require stored/declared mode exactly `SIMULATED` for WP-1 synthetic-only artifacts.
- Tests use only synthetic temporary SQLite databases labelled `SIMULATED` or `LIVE` (the synthetic `LIVE` fixture uses an alternate filename and exists solely to prove rejection); no actual LIVE DB is used and no LIVE workflow exists.

**Regression tests (`SourceEligibilityTests`):**

- `test_synthetic_live_labelled_alternate_filename_rejected_before_backup`
- `test_missing_mode_rejected_before_backup`
- `test_invalid_modes_rejected_before_backup` (subtests: `UNKNOWN`, `SIMULATED `, `simulated`, empty)
- `test_malformed_source_metadata_rejected_before_backup`
- Existing `test_live_named_path_is_rejected_without_publishing` asserts snapshot creation is never invoked.

---

## 3. Files changed

| File | Change |
|---|---|
| `gsi/database_component.py` | Five audit corrections: logical identity/inventory, symlink hardening, atomic no-replace publication/receipt collision, complete inventory exposure, synthetic-only source eligibility |
| `tests/test_database_component.py` | Regression tests for all five findings; capability-aware symlink tests with Windows junction fallback for directory links; updated publication/staging tests |
| `ROADMAP.md` | WP-1 audit-correction status, tests/evidence, preserved boundaries and decision-log entry |
| `README.md`, `REVIEWER_GUIDE.md` | Updated test counts only |
| `reports/2026-12-27-wp1-audit-corrections.md` | This dated audit-correction report |

The prior implementation report `reports/2026-12-27-wp1-database-snapshot-component.md` was left unchanged.

---

## 4. Tests and validation evidence

All tests used disposable synthetic SQLite databases and temporary directories. No actual LIVE database path or content was accessed. No power-loss or filesystem crash experiment was run.

| Command | Result |
|---|---|
| `python -m pytest tests/test_database_component.py -q --tb=short` | **61 passed, 5 skipped, 4 subtests passed in 4.70s** |
| `python -m pytest tests/ -q --tb=short` | **438 passed, 5 skipped, 124 subtests passed in 55.47s** |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 253 tests in 51.000s — OK (skipped=5)** |
| `python -m compileall -q gsi/database_component.py tests/test_database_component.py` | exit 0 |
| `git diff --check` | clean |

Skips on this Windows host: four file-symlink tests (`WinError 1314` symlink privilege unavailable) and one POSIX permission-unreadability test (`skipIf(os.name == "nt")`). The three directory-link tests ran using Windows junctions; POSIX coverage uses real symlinks. The Linux `renameat2(RENAME_NOREPLACE)` branch was not executable on this Windows host; unsupported-platform fail-closed behavior is unit-tested and Windows no-replace behavior is exercised by race tests. No skipped or platform-unexecuted path is claimed as passed.

---

## 5. Known limitations and scope boundaries

- WP-1 remains database-only; it is not a complete OD-10 backup, contains no `data/daily/` tree and does not satisfy or weaken the OD-6 replacement gate.
- Windows namespace durability remains **UNPROVEN**; no durable-publication state can be emitted. File-data flush evidence and successful rename are not namespace-durability proof.
- The unresolved daily/monthly retention-slot decision is unchanged; no retention rotation, cleanup, deletion or retirement policy was implemented.
- Synthetic-only eligibility is enforced by the canonical path guard plus stored `meta.mode == SIMULATED`; this is not a claim of arbitrary LIVE-path detection.
- Genuine immutable copy preservation is demonstrated only by the test-only filesystem copy/provenance scenario; no WP-2 ingestion/copy API was implemented.
- Atomic no-replace publication is implemented for Windows and Linux and fails closed on unsupported platforms; only Windows was executed in this environment.

---

## 6. Explicit confirmation of non-performed work

The following were **not** performed: WP-2 implementation; complete OD-10 backup-set creation or final backup-set manifest; archive-tree capture/copy/packaging or archive reconciliation; LIVE backup, LIVE database access or LIVE workflow; restore drills; retention counting/rotation/cleanup/retirement; deletion of any backup, archive, revision, audit or preserved data; schema/config/ACL/encryption/migration changes; deployment/network/auth changes; Step 0B; Charting Workspace Phases 2–6; force-push or history rewrite.

---

## 7. Commit and push record

- Audit-correction baseline: `919f8a8fdd81bf660a6c51f433aff484e4813df0` (`origin/main`, local `main`)
- Correction code commit: `278409ee228b4184af67ee87f19faeb6fd2301a8` (`fix(backup): correct WP-1 adversarial audit findings`)
- Documentation/report commit: `fbff121b02db54c050c37291094e1a55a1f70ce1` (`docs(operations): record WP-1 adversarial-audit corrections`)
- Push: `919f8a8..fbff121  main -> main` to `origin` (`https://github.com/ace2013hieco-aa/Gold-Index.git`) without force-pushing or rewriting history.
- A follow-up documentation record commit updates this report with the push evidence above and is pushed immediately; the final remote SHA and clean working-tree status are confirmed in the delivery message.
