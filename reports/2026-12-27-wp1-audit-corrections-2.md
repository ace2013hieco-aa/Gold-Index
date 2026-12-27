# GSI — WP-1 Second Adversarial-Audit Corrections Report (2026-12-27)

**Date:** 2026-12-27
**Type:** Audited-correction report for authorized WP-1 scope only.
**Status:** Three additional independent adversarial-audit findings corrected and locally validated; **pending independent re-audit**. This report does not claim owner acceptance or audit completion.
**Audit-correction baseline:** `9c7bb0769fc9e43ab409530a566dfa90e14c7232` (`origin/main` and local `main`; clean tree at start).
**Prior correction code commit:** `278409ee228b4184af67ee87f19faeb6fd2301a8`; prior report `reports/2026-12-27-wp1-audit-corrections.md` remains unchanged.
**Correction code commit:** `58a7465d8813c8194f556e12bac28194ecd21046` (`fix(backup): enforce WP-1 source boundary, staging identity, and receipt schema`).
**Authorization:** Existing owner authorization dated 2026-12-27 for WP-1 standalone database snapshot components only; no scope expansion.

**Policy preserved:** OD-6 and OD-10 remain unchanged. WP-1 is database-only and is **NOT** a complete OD-10 backup; it does not include `data/daily/` and cannot satisfy or weaken the OD-6 replacement gate. The unresolved daily/monthly retention-slot decision is unchanged. Windows namespace durability remains **UNPROVEN** (`NAMESPACE_DURABILITY_UNPROVEN`) and no durable-publication state is emitted. WP-2, LIVE backup/access, restore drills, retention rotation/cleanup/retirement/deletion, schema/config/ACL/encryption changes, Step 0B and Charting Workspace Phases 2–6 were not authorized and were not performed.

---

## 1. Executive outcome

All three additional independent adversarial-audit findings in `gsi/database_component.py` were corrected within existing WP-1 authorization:

1. **Synthetic source boundary before SQLite open:** source eligibility now requires a dedicated marked `<root>/synthetic-sources/` namespace (direct-child source, validated marker, no symlink traversal), enforced before any `sqlite3.connect()`, before staging/destination creation and before the Online Backup API. The stored `meta.mode == SIMULATED` check is retained as an additional validation layer after the approved read-only source connection.
2. **Abandoned staging identity reservation:** `.staging-*` entries are no longer skipped during identity inventory. Valid staging components reserve their logical snapshot ID/hash against reuse; malformed, partial, contradictory, unreadable or symlinked staging makes inventory incomplete and fails closed for new publication without modifying or deleting any abandoned staging evidence. Startup reporting and inventory results expose staging identity states/bindings/conflicts/incompleteness.
3. **Independent full receipt schema validation:** receipt structural and semantic validation now runs independently of component-directory existence. An absent-component receipt can establish `MISSING_EXPECTED_GENERATION` only when fully valid; invalid receipts report `RECEIPT_MALFORMED` or `RECEIPT_CONFLICT`, are preserved, mark inventory incomplete/conflicting, do not prove a generation and do not yield `MISSING_EXPECTED_GENERATION`.

All tests use disposable synthetic SQLite databases and temporary directories. No actual LIVE database path or content was opened, queried, copied, backed up or modified.

---

## 2. Finding-by-finding corrections

### Finding 1 — Synthetic source boundary before SQLite open

**Original defect:** Source rejection only blocked `runtime/`/`live.sqlite3`-shaped paths, and `_create_snapshot()` opened the source SQLite connection before the stored `meta.mode` check. Arbitrary external database paths with other filenames could reach SQLite opening and the Online Backup API.

**Correction in `gsi/database_component.py`:**

- Added explicit synthetic-source boundary helpers `synthetic_source_namespace()`, `initialize_synthetic_source_namespace()` and marker constants (`SYNTHETIC_SOURCE_NAMESPACE = "synthetic-sources"`, marker `.wp1-synthetic-source-namespace`).
- The eligibility contract is: the source must be a regular, non-symlink direct child of `<root>/synthetic-sources/`, the namespace must exist as a non-link directory, and the namespace marker must be a regular non-link file with the exact documented content. Publication never auto-creates the namespace or marker.
- `_ensure_source_allowed()` enforces the canonical live/runtime path rejection plus the marked namespace boundary before any SQLite connection, both at publication entry and again inside `_create_snapshot()` before opening the source. Arbitrary external databases, unapproved runtime locations and unmarked namespaces are rejected before `sqlite3.connect()`.
- `_create_snapshot()` now receives the publication root explicitly from `publish_database_component()` and rechecks the boundary before SQLite connection. After the approved read-only open, `_require_synthetic_source_mode()` still requires exact stored `meta.mode == SIMULATED` before destination snapshot creation or `_run_online_backup()`; missing, malformed, unknown and synthetic `LIVE`-labelled fixtures are rejected without a snapshot.
- **Limitation:** this is a controlled filesystem allowlist boundary for disposable test/synthetic sources, not a claim of general LIVE-database detection or LIVE-source mode/fallback. No LIVE workflow or fallback was added. Existing operators/tests must explicitly opt in to the synthetic namespace before publication.

**Regression tests (`SourceEligibilityTests`):**

- A. `test_approved_synthetic_source_namespace_fixture_succeeds` — valid synthetic fixture in the approved marked namespace publishes successfully.
- B. `test_synthetic_live_labelled_alternate_filename_rejected_before_backup` — synthetic `LIVE`-labelled fixture inside the boundary is rejected before backup with no snapshot; verifies no LIVE data is used.
- C. `test_arbitrary_external_database_rejected_before_sqlite_open` — arbitrary external DB rejected with `sqlite3.connect` and `_run_online_backup` both asserted not called.
- D. `test_unapproved_runtime_location_rejected_before_sqlite_open` / `test_unmarked_synthetic_namespace_rejected_before_sqlite_open` — unapproved runtime/external locations and synthetic-looking unmarked namespace rejected regardless of filename before SQLite opening; source bytes unchanged.
- E. `test_missing_mode_rejected_before_backup`, `test_invalid_modes_rejected_before_backup`, `test_malformed_source_metadata_rejected_before_backup` — missing/malformed/unknown modes still rejected before destination creation/Online Backup; only approved source inspection connection may occur; no snapshot connection and no snapshot.
- F. Instrumentation patches `dc.sqlite3.connect` and `dc._run_online_backup` separately to prove exactly which operations were not called (both not called for boundary rejections; source-only connection and no snapshot connection/backup for mode rejections).

### Finding 2 — Abandoned staging logical identity reservation

**Original defect:** `_existing_logical_bindings()` silently skipped all dot-prefixed entries, including abandoned `.staging-*` directories, so a logical snapshot ID/hash present in valid staging could be reused and malformed staging did not make inventory incomplete.

**Correction in `gsi/database_component.py`:**

- `_existing_logical_bindings()` now enumerates `.staging-*` entries and considers them in identity inventory. Publication passes only its own current in-flight staging name via `ignore_active_staging`; every other staging entry is accounted for.
- Symlinked/junction staging entries are rejected with no-follow checks before any traversal/read and reported as `STAGING_SYMLINK_REJECTED`; non-directory entries are `STAGING_ENTRY_INVALID`.
- Regular staging directories are validated read-only with `verify_component()` (which rejects links, validates authoritative files/hashes/metadata and uses read-only SQLite verification without modifying content). Valid staged bindings are recorded as `VALID_IDENTITY_RESERVED` and added to identity bindings, so reuse of the logical ID is rejected before snapshot creation and hash mismatches yield identity conflicts. Malformed, partial, unreadable or too-incomplete staging is reported as `STAGING_INCOMPLETE_OR_MALFORMED`/`STAGING_BINDING_INVALID`, makes inventory incomplete and fails closed before new publication.
- No abandoned staging is cleaned, deleted, renamed or repaired. The inventory result now exposes `staging_entries`, `staging_bindings`, `staging_errors`, `staging_conflicts` and `staging_incomplete`; `startup_scan()` retains `abandoned_staging` reporting and annotates each `.staging-*` report with identity state, errors, logical ID/hash and reservation flag.

**Regression tests (`StagingIdentityTests`):**

- A. `test_abandoned_valid_staging_reserves_logical_id_and_blocks_reuse` — valid abandoned staging with a logical ID blocks a new capture with that ID before `_create_snapshot`/move; staging bytes unchanged across scans/publication attempts.
- B. `test_staging_logical_id_bound_to_other_hash_is_identity_conflict` — staging logical ID bound to a different hash produces explicit staging/inventory conflicts and blocks publication.
- C. `test_malformed_and_partial_staging_blocks_publication` — malformed/partial staging marks inventory incomplete, blocks publication before capture and preserves bytes.
- D. `test_symlinked_staging_is_not_followed_and_marks_inventory_incomplete` — symlinked/junction staging is not followed, inventory incomplete, publication blocked, target sentinel unchanged.
- E. Startup scan assertions in the above tests verify abandoned staging remains reported (`INCOMPLETE_STAGING`, `accepted_as_backup=False`) with identity annotations and without modification/deletion.
- F. `test_normal_publication_without_abandoned_staging_succeeds` — normal publication works when no ambiguous/abandoned staging exists.

### Finding 3 — Full receipt schema validation when component is absent

**Original defect:** When a component directory was absent, receipt parsing/validation was weaker than for visible components, so structurally/semantically invalid receipts could still be classified as valid or establish a missing expected generation expectation.

**Correction in `gsi/database_component.py`:**

- Expanded required receipt fields (`_receipt_required_fields`) and split structural validation (`_parse_receipt`) from full independent semantic validation (`_receipt_semantic_errors`), which now runs for visible and absent receipts and in identity inventory.
- Standalone semantic validation checks: format version; artifact type; `receipt_id`/`snapshot_id`/`logical_snapshot_id` ID syntax; exact canonical `component_location` (`components/database/<snapshot_id>`); lowercase 64-hex SHA-256 format for `component_json_sha256`, `checksums_sha256`, `snapshot_sha256`; `receipt_origin` values; publication result/state/evidence-state consistency and operation state; publication attempt-ID rules for `PUBLICATION` vs `RECOVERY_RECREATION` and `NO_ATTEMPT_RECORD_SURVIVES`/`ATTEMPT_RECORDED_OUTCOME_UNKNOWN`/`PUBLICATION_OUTCOME_RECORDED`; operation type/result/completed timestamp/write-through consistency; required UTC `recorded_utc`/`published_utc` timestamps and timestamp consistency; publisher name/version fields; `content_valid`, `content_state`, and complete `verification_result` consistency (valid result, content valid, snapshot self-contained, integrity `["ok"]`, foreign-key `"ok"`); `file_data_flush_state`; exact three authoritative `file_data_flush_evidence` entries each with `flushed == true`, valid UTC timestamp, valid lowercase SHA-256 matching the corresponding top-level hash, and documented flush mechanism; namespace and receipt-directory durability both `UNPROVEN` with `NAMESPACE_DURABILITY_UNPROVEN`; and rejection of any durable-publication state token/equivalent.
- `startup_scan()` absent-receipt handling uses the full semantic validator; invalid absent receipts are reported as `RECEIPT_MALFORMED` or `RECEIPT_CONFLICT` and are not added to `missing_expected_generations`. `_existing_logical_bindings()` also validates absent receipts fully, preserving conflicts/malformed errors as inventory incomplete/conflicting. Invalid receipts remain untouched on disk.

**Regression tests (`ReceiptSchemaValidationTests`):**

- A. `test_valid_absent_success_receipt_establishes_expected_generation` — fully valid receipt with component removed yields exactly one `MISSING_EXPECTED_GENERATION`/`receipt_status=valid`.
- B. `test_invalid_component_and_checksums_hashes_rejected` — invalid/uppercase/wrong-length hashes for component/checksums/snapshot rejected.
- C. `test_invalid_component_location_rejected` — non-canonical/traversal/empty component location rejected.
- D. `test_missing_or_incomplete_file_data_flush_evidence_rejected` — missing top-level, empty, missing file entry, `flushed=false`, bad timestamp, wrong mechanism, missing flush state rejected.
- E. `test_file_flush_hash_mismatch_with_top_level_hash_rejected` — per-file flush hash mismatch rejected.
- F. `test_content_valid_and_verification_result_consistency_rejected` — `content_valid=false`, bad content state, bad verification result/content-valid/self-contained/integrity/foreign-key rejected.
- G. `test_invalid_format_and_artifact_type_rejected` — invalid format version and artifact type rejected.
- H. `test_invalid_ids_timestamps_and_publisher_rejected` — invalid receipt/logical/snapshot IDs, timestamps and publisher fields/types rejected.
- I. `test_attempt_origin_evidence_and_operation_consistency_rejected` — attempt-ID/origin/evidence/operation result/type/write-through/completed-timestamp mismatch cases rejected.
- J. `test_namespace_or_receipt_directory_durability_confirmed_rejected` — namespace/receipt-directory durability confirmation and forbidden durable state rejected.
- K. Scanner/inventory classification assertions in `assert_invalid_absent_receipt`: every invalid absent receipt yields `RECEIPT_MALFORMED` or `RECEIPT_CONFLICT`, remains byte-identical, marks inventory incomplete/errors, yields no `MISSING_EXPECTED_GENERATION`, and blocks new publication before capture. Existing tests also cover `test_receipt_declaring_published_durable_is_rejected`, malformed receipt preservation and conflict preservation.
- L. `test_valid_receipts_pass_visible_and_absent_validation` — valid receipt passes both visible and absent validation paths; visible component remains `RESTART_VISIBLE_CONTENT_VALIDATED` and absent component yields expected missing generation.

---

## 3. Files changed

| File | Change |
|---|---|
| `gsi/database_component.py` | Marked synthetic-source namespace boundary before SQLite open; staging identity reservation/incompleteness; complete independent receipt schema validation |
| `tests/test_database_component.py` | Adapted synthetic source helper/tests to marked namespace; new `SourceEligibilityTests`, `StagingIdentityTests`, `ReceiptSchemaValidationTests` coverage |
| `ROADMAP.md` | WP-1 second audit-correction status, tests/evidence, preserved boundaries and decision-log entry |
| `README.md`, `REVIEWER_GUIDE.md` | Updated test counts only |
| `reports/2026-12-27-wp1-audit-corrections-2.md` | This dated audit-correction report |

Prior reports `reports/2026-12-27-wp1-database-snapshot-component.md` and `reports/2026-12-27-wp1-audit-corrections.md` were left unchanged.

---

## 4. Tests and validation evidence

All tests used disposable synthetic SQLite databases in the marked temporary synthetic-source namespace and temporary directories. No actual LIVE database path or content was accessed. No power-loss or filesystem crash experiment was run.

| Command | Result |
|---|---|
| `python -m pytest tests/test_database_component.py -q --tb=short` | **81 passed, 5 skipped, 55 subtests passed in 9.75s** |
| `python -m pytest tests/ -q --tb=short` | **458 passed, 5 skipped, 175 subtests passed in 83.43s (0:01:23)** |
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **Ran 273 tests in 76.164s — OK (skipped=5)** |
| `python -m compileall -q gsi/database_component.py tests/test_database_component.py` | exit 0 |
| `git diff --check` | clean |

Skips on this Windows host: four file-symlink tests (`WinError 1314` symlink privilege unavailable) and one POSIX permission-unreadability test (`skipIf(os.name == "nt")`). Directory-link tests ran using Windows junctions; POSIX coverage uses real symlinks. The Linux `renameat2(RENAME_NOREPLACE)` branch was not executable on this Windows host; unsupported-platform fail-closed behavior is unit-tested and Windows no-replace behavior is exercised by race tests. No skipped or platform-unexecuted path is claimed as passed.

---

## 5. Known limitations and scope boundaries

- WP-1 remains database-only; it is not a complete OD-10 backup, contains no `data/daily/` tree and does not satisfy or weaken the OD-6 replacement gate.
- Windows namespace durability remains **UNPROVEN**; no durable-publication state can be emitted. File-data flush evidence and successful rename are not namespace-durability proof. Receipt directory durability is likewise explicitly `UNPROVEN`.
- The unresolved daily/monthly retention-slot decision is unchanged; no retention rotation, cleanup, deletion or retirement policy was implemented.
- Source eligibility is an explicit controlled marked-namespace allowlist plus stored `meta.mode == SIMULATED`; it is not a claim of arbitrary LIVE-database detection. Only disposable synthetic/test source fixtures are eligible; there is no LIVE-source mode or fallback.
- Abandoned staging is preserved, never cleaned or repaired; ambiguity blocks new publication fail-closed until resolved by an authorized human/process outside WP-1.
- Receipt schema validation is structural/semantic over the documented receipt format; it does not establish namespace durability, restore correctness, or authenticity against an adversarial forger with write access.
- Atomic no-replace publication is implemented for Windows and Linux and fails closed on unsupported platforms; only Windows was executed in this environment.

---

## 6. Explicit confirmation of non-performed work

The following were **not** performed: WP-2 implementation; complete OD-10 backup-set creation or final backup-set manifest; archive-tree capture/copy/packaging or archive reconciliation; LIVE backup, LIVE database access or LIVE workflow; restore drills; retention counting/rotation/cleanup/retirement; deletion/cleanup of any abandoned staging, backup, archive, revision, audit or preserved data; schema/config/ACL/encryption/migration changes; deployment/network/auth changes; Step 0B; Charting Workspace Phases 2–6; force-push or history rewrite.

---

## 7. Commit and push record

- Audit-correction baseline: `9c7bb0769fc9e43ab409530a566dfa90e14c7232` (`origin/main`, local `main`)
- Correction code commit: `58a7465d8813c8194f556e12bac28194ecd21046` (`fix(backup): enforce WP-1 source boundary, staging identity, and receipt schema`)
- Documentation/report commit: `3f0126cfba99e502be4ffbafb0e73380eb4f37bc` (`docs(operations): record WP-1 second audit corrections`)
- Push: `9c7bb07..3f0126c  main -> main` to `origin` (`https://github.com/ace2013hieco-aa/Gold-Index.git`) without force-pushing or rewriting history.
- A follow-up documentation record commit updates this report with the push evidence above and is pushed immediately; the final remote SHA and clean working-tree status are confirmed in the delivery message.
