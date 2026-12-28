# GSI — WP-1 Third Adversarial-Audit Corrections Report (2026-12-28)

**Date:** 2026-12-28
**Type:** Audited-correction report for authorized WP-1 scope only.
**Status:** Two additional independent adversarial-audit findings corrected and locally validated; **pending independent re-audit**. This report does not claim owner acceptance or audit completion.
**Audit-correction baseline:** `21ecd002f20aee5b55e30b9eabab775fad92c572` (`origin/main` and local `main`; clean tree at start).
**Prior correction code commits:** `278409ee228b4184af67ee87f19faeb6fd2301a8` and `58a7465d8813c8194f556e12bac28194ecd21046`; prior reports `reports/2026-12-27-wp1-audit-corrections.md` and `reports/2026-12-27-wp1-audit-corrections-2.md` remain unchanged.
**Correction code commit:** `bbe1652bb25467e460ac17cdeb9de7fa1a6421c9` (`fix(backup): inspect temporary receipts and harden component locks`).
**Documentation commit:** `92d3e7551b5b69045fd50e32c811489ed1f84f42` (`docs(operations): record WP-1 third audit corrections`).
**Authorization:** Existing owner authorization dated 2026-12-27 for WP-1 standalone database snapshot components only; no scope expansion.

**Policy preserved:** OD-6 and OD-10 remain unchanged. WP-1 is database-only and is **NOT** a complete OD-10 backup; it does not include `data/daily/` and cannot satisfy or weaken the OD-6 replacement gate. The unresolved daily/monthly retention-slot decision is unchanged. Windows namespace durability remains **UNPROVEN** (`NAMESPACE_DURABILITY_UNPROVEN`) and no durable-publication state is emitted. WP-2, LIVE backup/access, restore drills, retention rotation/cleanup/retirement/deletion, schema/config/ACL/encryption changes, Step 0B and Charting Workspace Phases 2–6 were not authorized and were not performed.

---

## 1. Executive outcome

Both additional independent adversarial-audit findings in `gsi/database_component.py` were corrected within existing WP-1 authorization:

1. **Abandoned temporary receipt identity accounting:** `.tmp-*` receipt staging entries are no longer skipped by identity inventory. They are inspected without following symlinks/junctions/reparse points, preserved byte-for-byte, and never mistaken for canonical receipts or used to establish missing expected generations. A valid temporary receipt reserves its logical identity/hash; malformed, partial, unreadable, symlinked, contradictory or conflicting temporary receipts make inventory incomplete and block new publication fail-closed. Publication also holds a global lock so concurrent publication cannot bypass these inventory checks.
2. **Lock-file symlink/reparse traversal:** `_ComponentLock` now validates lock names and namespaces, inspects existing lock entries without following links, opens lock files with race-resistant no-follow handling where supported, verifies the opened file is the expected regular lock file, and fails closed otherwise. Unsafe targets are never modified, deleted or followed.

All tests use disposable synthetic SQLite databases in the marked temporary synthetic-source namespace and temporary directories. No actual LIVE database path or content was opened, queried, copied, backed up or modified.

---

## 2. Finding-by-finding corrections

### Finding 1 — Abandoned temporary receipt files bypass identity inventory

**Original defect:** `_existing_logical_bindings()` skipped every hidden receipt-directory entry (`child.name.startswith(".")`), including `.tmp-{snapshot_id}-{random}.json` files created by `_write_receipt_no_overwrite()`. A process interruption after flushing a temporary receipt but before its atomic rename could leave a complete or partial receipt that `startup_scan()` reported as `INCOMPLETE_RECEIPT_TMP` but identity inventory ignored, allowing a new publication despite surviving receipt evidence that may contain a previously used logical snapshot ID.

**Correction in `gsi/database_component.py`:**

- `_existing_logical_bindings()` now processes `.tmp-*` entries after canonical receipts and visible components, using `_TEMP_RECEIPT_NAME_RE` (`.tmp-{snapshot_id}-{12 hex}.json`); every other dot-prefixed receipt entry remains ignored as before.
- Temporary entries are inspected with `_is_link()` (symlink/junction/Windows reparse-point check) and `lstat` before any read. Symlinked/junction/reparse-point entries are rejected as `TEMP_RECEIPT_SYMLINK_REJECTED` without opening or following the target; non-regular entries are rejected as `TEMP_RECEIPT_ENTRY_INVALID`. No temporary receipt is cleaned, deleted, renamed or repaired.
- Regular temporary receipts are parsed with `_parse_receipt()` and fully validated with `_receipt_semantic_errors()`; filename/snapshot-ID consistency, agreement with any visible component for the same snapshot ID (`_receipt_binding_errors`), and agreement with any canonical receipt for the same snapshot ID (identity/result/evidence fields) are also checked.
- Malformed, partial, unreadable, invalid or contradictory temporary receipts are classified as `TEMP_RECEIPT_MALFORMED`/`TEMP_RECEIPT_CONFLICT`/`TEMP_RECEIPT_BINDING_INVALID`, recorded in `receipt_tmp_errors`/`receipt_tmp_conflicts`, make the global identity inventory incomplete and block new publication before snapshot creation.
- Valid temporary receipts reserve their logical snapshot ID and snapshot hash as binding source `receipt-tmp:{name}` with state `TEMP_RECEIPT_VALID_IDENTITY_RESERVED`. Reuse of the logical ID is rejected before snapshot creation; a logical ID bound to multiple hashes is reported as `TEMP_RECEIPT_IDENTITY_CONFLICT` and fails closed. Valid temporary receipts do not enter the canonical receipt/component sets, do not add to `absent_generations`/`missing_expected_generations`, and are not accepted as backups.
- `startup_scan()` keeps reporting `INCOMPLETE_RECEIPT_TMP` and now annotates each entry with `identity_state`, `identity_errors`, `logical_snapshot_id`, `snapshot_sha256`, `identity_reserved`, `temporary_receipt_identity_status`, `temporary_receipt_identity_errors` and `temporary_receipt_identity_reserved`. Identity inventory exposes `receipt_tmp_entries`, `receipt_tmp_bindings`, `receipt_tmp_errors`, `receipt_tmp_conflicts` and `receipt_tmp_incomplete`.
- `_existing_logical_bindings()` already re-runs after snapshot capture and before metadata/receipt publication, so temporary receipt evidence appearing during capture is detected. `publish_database_component()` now also holds `components/.locks/publish-global.lock` around the entire publication flow, serializing concurrent publications so another active publication's staging/temporary evidence cannot be mistaken for abandoned evidence or bypass inventory protection.

**Regression tests (`TemporaryReceiptIdentityTests`):**

- A. `test_valid_abandoned_temp_receipt_reserves_logical_id` — valid abandoned temporary receipt is accounted as `TEMP_RECEIPT_VALID_IDENTITY_RESERVED`, reports its logical ID/hash, does not establish a missing expected generation, and blocks reuse of its logical ID before `_create_snapshot`/move; temporary receipt bytes remain unchanged.
- B. `test_malformed_or_partial_temp_receipt_blocks_publication` — partial JSON, empty temporary receipt and structurally invalid JSON all report `TEMP_RECEIPT_MALFORMED`, make inventory incomplete, block publication before capture and preserve bytes.
- C. `test_symlinked_temp_receipt_is_not_followed` — symlinked/junction temporary receipt is reported `TEMP_RECEIPT_SYMLINK_REJECTED`, is not parsed or followed, blocks publication, and leaves the external target unchanged.
- D. `test_conflicting_temp_receipt_and_component_identity_detected` — temporary receipt contradicting a visible component and canonical receipt logical identity is reported as `TEMP_RECEIPT_CONFLICT`/`TEMP_RECEIPT_IDENTITY_CONFLICT`, marks inventory incomplete, blocks publication and preserves bytes/component.
- E. `test_temp_receipt_hash_conflict_with_component_blocks_publication` — temporary receipt snapshot-hash contradiction with a visible component is detected and blocks publication.
- F. `test_existing_temp_receipt_bytes_remain_unchanged_across_scans_and_attempts` — scans and blocked publication attempts leave temporary receipt bytes and existence unchanged.

### Finding 2 — Lock-file symlink/reparse traversal

**Original defect:** `_ComponentLock.__enter__()` opened lock files with `self.path.open("a+b")` without first proving the lock entry was a regular non-symlink file. A symlink/junction at `components/.locks/{snapshot_id}.lock` or `components/.locks/logical-{logical_snapshot_id}.lock` could be followed to an unintended external file, and lock initialization could append its initial `b"0"` byte to an empty target.

**Correction in `gsi/database_component.py`:**

- `_is_link()` now also detects Windows reparse-point file attributes (`FILE_ATTRIBUTE_REPARSE_POINT` from `lstat` where available), in addition to symlinks and junctions.
- `_ComponentLock.__enter__()` validates the lock filename against `_LOCK_NAME_RE` (`{id}.lock` form), rejects unsafe names, and calls `_prepare_lock_parent()` to verify existing lock directory and immediate parent are non-link directories before creating missing directory components without traversing links.
- `_inspect_lock_entry()` uses no-follow/lstat checks to reject existing symlinks, junctions, reparse points and non-regular entries before any open, returning the pre-open file identity for regular files.
- Non-Windows POSIX opens use `O_RDWR | O_CREAT | O_NOFOLLOW` (plus `O_CLOEXEC` where available), then `fstat` verifies the opened descriptor is a regular file and still matches the pre-open `(st_dev, st_ino)` identity. Platforms without `O_NOFOLLOW` fail closed.
- Windows opens use `CreateFileW` with `FILE_FLAG_OPEN_REPARSE_POINT`, sharing read/write/delete for normal concurrent locking, then `GetFileInformationByHandle`/`GetFileType` reject reparse points, directories and non-disk handles and compare the opened file index with the pre-open lstat file index; the handle is adopted only after verification. If safe handling cannot be established, the entry fails closed with `ComponentError`.
- Verification runs before the initial `b"0"` byte is written or any lock is attempted. Unsafe lock targets are never modified, deleted, renamed or followed, and the existing descriptor is closed on failure.
- Both snapshot and logical locks use the same hardened class. Existing namespace validation, atomic no-replace publication, identity inventory and receipt protections are unchanged and retained.

**Regression tests (`LockSafetyTests`):**

- A. `test_snapshot_lock_symlink_is_rejected_and_empty_target_unchanged` — snapshot lock symlink is rejected before `_create_snapshot`, `_run_online_backup` or SQLite connection; empty external sentinel stays byte-identical (size 0), symlink remains and no component/receipt/staging/snapshot is created.
- B. `test_logical_lock_symlink_is_rejected_and_empty_target_unchanged` — logical lock symlink is rejected with the same no-capture/no-publication and unchanged-target assertions.
- C. `test_non_regular_and_unsafe_lock_entries_are_rejected` — directory at lock path and unsafe lock name are rejected before capture; directory contents preserved.
- D. `test_symlinked_lock_namespace_is_rejected_before_capture` — symlinked/junction `.locks` namespace is rejected before capture with external target untouched.
- E. `test_windows_reparse_point_lock_entry_is_rejected` — Windows-only junction/reparse-point lock entry is rejected before capture; target contents and junction preserved. (Runs on Windows; platform-dependent skip documented on non-Windows.)
- F. `test_normal_locking_and_concurrent_publication_still_work` — two concurrent publications with distinct IDs both succeed with valid components and regular non-link lock files; identity inventory remains complete.

---

## 3. Files changed

| File | Change |
|---|---|
| `gsi/database_component.py` | Temporary receipt identity inspection/reservation/conflicts and startup reporting; global publication lock; safe no-follow lock namespace/entry validation and verified lock opening |
| `tests/test_database_component.py` | New `TemporaryReceiptIdentityTests` and `LockSafetyTests` regression coverage |
| `ROADMAP.md` | WP-1 third audit-correction status, identity/lock/test evidence, preserved boundaries and decision-log entry; WP-1 remains pending independent re-audit |
| `README.md`, `REVIEWER_GUIDE.md` | Corrected test counts only |
| `reports/2026-12-28-wp1-audit-corrections-3.md` | This dated audit-correction report |

Prior reports `reports/2026-12-27-wp1-database-snapshot-component.md`, `reports/2026-12-27-wp1-audit-corrections.md` and `reports/2026-12-27-wp1-audit-corrections-2.md` were left unchanged.

---

## 4. Tests and validation evidence

All tests used disposable synthetic SQLite databases in the marked temporary synthetic-source namespace and temporary directories. No actual LIVE database path or content was accessed. No power-loss or filesystem crash experiment was run.

| Command | Result |
|---|---|
| `python -m pytest tests/test_database_component.py -q --tb=short` | **90 passed, 8 skipped, 55 subtests passed** |
| `python -m pytest tests/ -q --tb=short` | **467 passed, 8 skipped, 175 subtests passed** |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 285 tests — OK (skipped=8)** |
| `python -m compileall -q gsi/database_component.py tests/test_database_component.py` | exit 0 |
| `git diff --check` | clean |

**Skipped tests on this Windows host (5 → 8 total):** seven Windows file-symlink tests were skipped with `WinError 1314` because this host lacks symlink privilege — the four existing component-authoritative-file/receipt symlink tests plus the three new temporary-receipt symlink and snapshot/logical lock symlink tests; one POSIX chmod-unreadability test is Windows-skipped (`skipIf(os.name == "nt")`). The new Windows junction/reparse-point lock test (`test_windows_reparse_point_lock_entry_is_rejected`) ran and passed via a Windows junction. Directory-link tests ran via Windows junctions; POSIX symlink coverage remains in the tests for a host with symlink support. The Linux `renameat2(RENAME_NOREPLACE)` branch was not executable on this Windows host; unsupported-platform fail-closed behavior is unit-tested. No skipped or platform-unexecuted path is claimed as passed.

---

## 5. Known limitations and scope boundaries

- WP-1 remains database-only; it is not a complete OD-10 backup, contains no `data/daily/` tree and does not satisfy or weaken the OD-6 replacement gate.
- Windows namespace durability remains **UNPROVEN**; no durable-publication state can be emitted. File-data flush evidence and successful rename are not namespace-durability proof. Receipt directory durability is likewise explicitly `UNPROVEN`.
- The unresolved daily/monthly retention-slot decision is unchanged; no retention rotation, cleanup, deletion or retirement policy was implemented.
- Temporary receipt and staging evidence are preserved, never cleaned or repaired; ambiguity blocks new publication fail-closed until resolved by an authorized human/process outside WP-1.
- The global publication lock serializes `publish_database_component()` calls; `recover_component()` still uses only the snapshot lock. In-flight temporary receipt evidence from a concurrent recovery on a different snapshot ID is seen as possibly partial and fails closed rather than bypassing inventory; this is intentional fail-closed behavior.
- POSIX lock no-follow behavior (`O_NOFOLLOW` + fstat identity checks) and POSIX file-symlink test cases were not executable on this Windows host; Windows file-symlink tests were skipped due to missing symlink privilege, while the Windows junction/reparse-point lock test ran.
- Source eligibility remains an explicit controlled marked-namespace allowlist plus stored `meta.mode == SIMULATED`; there is no LIVE-source mode or fallback.
- Atomic no-replace publication is implemented for Windows and Linux and fails closed on unsupported platforms; only Windows was executed in this environment.

---

## 6. Explicit confirmation of non-performed work

The following were **not** performed: WP-2 implementation; complete OD-10 backup-set creation or final backup-set manifest; archive-tree capture/copy/packaging or archive reconciliation; LIVE backup, LIVE database access or LIVE workflow; restore drills; retention counting/rotation/cleanup/retirement; deletion/cleanup of any abandoned staging, temporary receipt, backup, archive, revision, audit or preserved data; schema/config/ACL/encryption/migration changes; deployment/network/auth changes; Step 0B; Charting Workspace Phases 2–6; force-push or history rewrite.

---

## 7. Commit and push record

- Audit-correction baseline: `21ecd002f20aee5b55e30b9eabab775fad92c572` (`origin/main`, local `main`)
- Correction code commit: `bbe1652bb25467e460ac17cdeb9de7fa1a6421c9` (`fix(backup): inspect temporary receipts and harden component locks`)
- Documentation, ROADMAP, README and REVIEWER_GUIDE commit: `92d3e7551b5b69045fd50e32c811489ed1f84f42` (`docs(operations): record WP-1 third audit corrections`)
- Push: `21ecd00..92d3e75  main -> main` to `origin` (`https://github.com/ace2013hieco-aa/Gold-Index.git`) without force-pushing or rewriting history; remote `main` verified at `92d3e7551b5b69045fd50e32c811489ed1f84f42`.
- A follow-up documentation record commit (`docs(operations): record WP-1 third correction push evidence`) updates this report with the push evidence above and is pushed immediately; the final remote SHA and clean working-tree status are confirmed in the delivery message.
