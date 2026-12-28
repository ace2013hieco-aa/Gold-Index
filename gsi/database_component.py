"""WP-1 standalone database snapshot components and recovery-oriented staging.

These artifacts are database-only components. They are explicitly NOT complete
OD-10 backups and contain no daily archive tree. Namespace durability on Windows
remains UNPROVEN; this module never reports a durable-publication state.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import platform
import re
import sqlite3
import stat
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import APP_NAME, __version__, db
from .timeutil import format_utc, now_utc, parse_utc

FORMAT_VERSION = "gsi.database-snapshot-component/1.0"
RECEIPT_FORMAT_VERSION = "gsi.database-component-publication-receipt/1.0"
ARTIFACT_TYPE = "database_snapshot_component"
SNAPSHOT_FILE = "snapshot.sqlite3"
COMPONENT_FILE = "component.json"
CHECKSUM_FILE = "checksums.sha256"
AUTHORITATIVE_FILES = (SNAPSHOT_FILE, COMPONENT_FILE, CHECKSUM_FILE)
SYNTHETIC_SOURCE_NAMESPACE = "synthetic-sources"
SYNTHETIC_SOURCE_MARKER = ".wp1-synthetic-source-namespace"
SYNTHETIC_SOURCE_MARKER_CONTENT = "GSI WP-1 disposable synthetic/test SQLite source namespace\n"
NAMESPACE_DURABILITY = "UNPROVEN"
NAMESPACE_DURABILITY_STATE = "NAMESPACE_DURABILITY_UNPROVEN"
CONTENT_VALID_STATE = "CONTENT_VALID"
FILE_DATA_FLUSH_STATE = "FILE_DATA_FLUSH_EVIDENCE_RECORDED"
PUBLICATION_FAILED_STATE = "PUBLICATION_OPERATION_REPORTED_FAILED_NO_GENERATION_VISIBLE"
LOCK_TIMEOUT_SECONDS = 5.0
OD10_STATEMENT = (
    "This is a database-only snapshot component. It is NOT a complete OD-10 backup "
    "and does not contain the data/daily archive tree."
)
FLUSH_MECHANISM = "os.fsync (FlushFileBuffers file-handle operation where supported)"
_FORBIDDEN_DURABLE_STATE = "PUBLISHED_" + "DURABLE"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CHECKSUM_RE = re.compile(r"^([0-9a-f]{64})  (\S+)$")
_TEMP_RECEIPT_NAME_RE = re.compile(
    r"^\.tmp-([A-Za-z0-9][A-Za-z0-9._-]{0,127})-([0-9a-f]{12})\.json$"
)
_LOCK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.lock$")

REQUIRED_COLUMNS: dict[str, set[str]] = {
    "meta": {"key", "value"},
    "raw_cycles": {"id", "dedupe_key", "received_at", "completed_at", "source", "payload", "ingested_at"},
    "snapshots": {
        "cycle_id", "config_id", "as_of", "config_sha256", "raw_gsi", "smoothed_gsi",
        "evaluated", "payload",
    },
    "outcomes": {
        "cycle_id", "config_id", "horizon_minutes", "target_ts", "resolution_status",
        "resolved_ts", "entry_price", "exit_price", "forward_return", "prediction_direction",
        "outcome_direction", "directional_hit", "resolution_reason", "computed_at",
    },
    "context_cache": {"key", "value", "fetched_at"},
}


class ComponentError(RuntimeError):
    """Raised when a snapshot component cannot be created or verified."""


class PublicationError(RuntimeError):
    """Raised when the publication operation fails before final visibility."""


def component_paths(root: Path) -> dict[str, Path]:
    base = Path(root) / "components"
    return {
        "base": base,
        "database": base / "database",
        "receipts": base / "receipts",
        "locks": base / ".locks",
    }


def _validate_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise ValueError(f"invalid {label}: {value!r}")
    return value


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def _utc(now: datetime | None) -> str:
    return format_utc(now if now is not None else now_utc())


def _lexists(path: Path) -> bool:
    return os.path.lexists(os.fspath(Path(path)))


def _is_link(path: Path) -> bool:
    """Return True for symlinks, junctions and Windows reparse points."""
    raw = os.fspath(Path(path))
    try:
        if os.path.islink(raw):
            return True
        is_junction = getattr(os.path, "isjunction", None)
        if is_junction is not None and is_junction(raw):
            return True
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", None)
        if os.name == "nt" and reparse_flag is not None:
            try:
                st = os.lstat(raw)
            except OSError:
                return False
            return bool(getattr(st, "st_file_attributes", 0) & reparse_flag)
        return False
    except OSError:
        return False


def _lstat_mode(path: Path) -> int | None:
    try:
        return os.lstat(os.fspath(Path(path))).st_mode
    except OSError:
        return None


def _path_namespace_error(path: Path, label: str) -> str | None:
    if not _lexists(path):
        return None
    if _is_link(path):
        return f"namespace {label} is a symlink; refusing to traverse"
    try:
        st = os.lstat(os.fspath(Path(path)))
    except OSError as exc:
        return f"cannot inspect namespace {label}: {exc}"
    if not stat.S_ISDIR(st.st_mode):
        return f"namespace {label} is not a directory"
    return None


def _namespace_errors(root: Path, keys: tuple[str, ...] = ("base", "database", "receipts", "locks")) -> list[str]:
    """Return namespace-directory problems without following symlinks."""
    paths = component_paths(Path(root))
    base_error = _path_namespace_error(paths["base"], "components")
    if base_error is not None:
        return [base_error]
    labels = {
        "database": "components/database",
        "receipts": "components/receipts",
        "locks": "components/.locks",
    }
    errors: list[str] = []
    for key in keys:
        if key == "base":
            continue
        error = _path_namespace_error(paths[key], labels[key])
        if error is not None:
            errors.append(error)
    return errors


def _regular_file_error(path: Path, label: str, expected_dir: Path | None = None) -> str | None:
    """Check a regular, non-link file (and optionally containment) without opening it."""
    if _is_link(path):
        return f"{label} is a symlink; refusing to follow"
    try:
        st = os.lstat(os.fspath(Path(path)))
    except FileNotFoundError:
        return f"missing {label}"
    except OSError as exc:
        return f"cannot inspect {label}: {exc}"
    if not stat.S_ISREG(st.st_mode):
        return f"{label} is not a regular file"
    if expected_dir is not None:
        try:
            base_real = Path(expected_dir).resolve(strict=True)
            file_real = Path(path).resolve(strict=True)
            file_real.relative_to(base_real)
        except (OSError, ValueError):
            return f"{label} resolves outside expected directory"
    return None


_LINUX_RENAMEAT2_LOADED = False
_LINUX_RENAMEAT2_CALL: Callable[[bytes, bytes], int] | None = None


def _load_linux_renameat2() -> Callable[[bytes, bytes], int] | None:
    global _LINUX_RENAMEAT2_LOADED, _LINUX_RENAMEAT2_CALL
    if _LINUX_RENAMEAT2_LOADED:
        return _LINUX_RENAMEAT2_CALL
    _LINUX_RENAMEAT2_LOADED = True
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None
    at_fdcwd = -100
    rename_noreplace = 1
    fn = getattr(libc, "renameat2", None)
    if fn is not None:
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int

        def call_libc(src: bytes, dst: bytes) -> int:
            return int(fn(at_fdcwd, src, at_fdcwd, dst, rename_noreplace))

        _LINUX_RENAMEAT2_CALL = call_libc
        return _LINUX_RENAMEAT2_CALL
    syscall_numbers = {
        "x86_64": 316,
        "amd64": 316,
        "aarch64": 276,
        "arm64": 276,
        "riscv64": 276,
        "i386": 353,
        "i686": 353,
        "armv7l": 382,
        "ppc64le": 357,
        "s390x": 347,
    }
    number = syscall_numbers.get(platform.machine().lower())
    if number is None:
        return None
    syscall_fn = libc.syscall
    syscall_fn.restype = ctypes.c_long

    def call_syscall(src: bytes, dst: bytes) -> int:
        return int(syscall_fn(
            ctypes.c_long(number),
            ctypes.c_long(at_fdcwd),
            ctypes.c_char_p(src),
            ctypes.c_long(at_fdcwd),
            ctypes.c_char_p(dst),
            ctypes.c_uint(rename_noreplace),
        ))

    _LINUX_RENAMEAT2_CALL = call_syscall
    return _LINUX_RENAMEAT2_CALL


def _atomic_no_replace_supported() -> bool:
    if sys.platform == "win32":
        return True
    if sys.platform.startswith("linux"):
        return _load_linux_renameat2() is not None
    return False


def _atomic_move_no_replace(src: Path, dst: Path, kind: str) -> None:
    """Atomically move src to dst only if dst does not already exist.

    Windows os.rename uses no-replace semantics. Linux uses renameat2 with
    RENAME_NOREPLACE. Other platforms fail closed before publication.
    """
    src_path = Path(src)
    dst_path = Path(dst)
    if not _atomic_no_replace_supported():
        raise OSError(
            errno.ENOTSUP,
            f"atomic no-replace {kind} move is not supported on this platform",
            str(dst_path),
        )
    if sys.platform == "win32":
        # MoveFileExW without MOVEFILE_REPLACE_EXISTING: fails if dst exists.
        os.rename(src_path, dst_path)
        return
    fn = _load_linux_renameat2()
    if fn is None:
        raise OSError(errno.ENOTSUP, f"atomic no-replace {kind} move is unavailable", str(dst_path))
    ctypes.set_errno(0)
    result = fn(os.fsencode(src_path), os.fsencode(dst_path))
    if result != 0:
        error_number = ctypes.get_errno() or errno.EIO
        if error_number in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            error_number = errno.ENOTSUP
        raise OSError(error_number, os.strerror(error_number), str(dst_path))


def _write_flushed(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def flush_file_data(path: Path) -> None:
    """Flush an existing file without changing its bytes."""
    with Path(path).open("r+b") as fh:
        fh.flush()
        os.fsync(fh.fileno())


def _prepare_lock_parent(path: Path) -> None:
    """Validate/create the lock directory without traversing links or reparse points."""
    parent = path.parent
    check_paths = [parent]
    if parent.parent != parent:
        check_paths.append(parent.parent)
    for candidate in check_paths:
        if _lexists(candidate):
            if _is_link(candidate):
                raise ComponentError(
                    f"unsafe component lock namespace: {candidate} is a symlink or reparse point"
                )
            mode = _lstat_mode(candidate)
            if mode is None or not stat.S_ISDIR(mode):
                raise ComponentError(
                    f"unsafe component lock namespace: {candidate} is not a directory"
                )
    missing: list[Path] = []
    cursor = parent
    while not _lexists(cursor):
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    for directory in reversed(missing):
        try:
            directory.mkdir()
        except FileExistsError:
            pass
        except OSError as exc:
            raise ComponentError(f"cannot create safe lock directory {directory}: {exc}") from exc
    if _is_link(parent):
        raise ComponentError(
            f"unsafe component lock namespace: {parent} is a symlink or reparse point"
        )
    mode = _lstat_mode(parent)
    if mode is None or not stat.S_ISDIR(mode):
        raise ComponentError(f"unsafe component lock namespace: {parent} is not a directory")


def _inspect_lock_entry(path: Path) -> tuple[int, int] | None:
    """Inspect an existing lock entry without following links; return file identity."""
    if not _lexists(path):
        return None
    if _is_link(path):
        raise ComponentError(
            f"unsafe component lock {path}: symlink, junction or reparse point; refusing to follow"
        )
    try:
        st = os.lstat(os.fspath(path))
    except OSError as exc:
        raise ComponentError(f"cannot inspect component lock {path}: {exc}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise ComponentError(f"unsafe component lock {path}: not a regular file")
    return (int(st.st_dev), int(st.st_ino))


def _open_lock_fd_posix(path: Path, expected_identity: tuple[int, int] | None) -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise ComponentError(
            "safe no-follow component lock opening is not supported on this platform; "
            "refusing to lock"
        )
    flags = os.O_RDWR | os.O_CREAT | nofollow
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    try:
        fd = os.open(os.fspath(path), flags, 0o600)
    except OSError as exc:
        raise ComponentError(f"cannot safely open component lock {path}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ComponentError(f"unsafe component lock {path}: opened entry is not a regular file")
        if expected_identity is not None and (int(st.st_dev), int(st.st_ino)) != expected_identity:
            raise ComponentError(f"component lock {path} changed while opening; refusing lock")
    except Exception:
        os.close(fd)
        raise
    return fd


def _open_lock_fd_windows(path: Path, expected_identity: tuple[int, int] | None) -> int:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", FILETIME),
            ("ftLastAccessTime", FILETIME),
            ("ftLastWriteTime", FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    get_file_type = kernel32.GetFileType
    get_file_type.argtypes = [wintypes.HANDLE]
    get_file_type.restype = wintypes.DWORD
    get_info = kernel32.GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(BY_HANDLE_FILE_INFORMATION)]
    get_info.restype = wintypes.BOOL

    generic_read = 0x80000000
    generic_write = 0x40000000
    share_read = 0x00000001
    share_write = 0x00000002
    share_delete = 0x00000004
    open_always = 4
    file_attribute_normal = 0x00000080
    file_flag_open_reparse_point = 0x00200000
    invalid_handle = wintypes.HANDLE(-1).value

    handle = create_file(
        str(path),
        generic_read | generic_write,
        share_read | share_write | share_delete,
        None,
        open_always,
        file_attribute_normal | file_flag_open_reparse_point,
        None,
    )
    if handle is None or handle == invalid_handle:
        error_number = ctypes.get_last_error()
        raise ComponentError(
            f"cannot safely open component lock {path}: Windows error {error_number}"
        )
    try:
        info = BY_HANDLE_FILE_INFORMATION()
        if not get_info(handle, ctypes.byref(info)):
            error_number = ctypes.get_last_error()
            raise ComponentError(
                f"cannot inspect opened component lock {path}: Windows error {error_number}"
            )
        reparse_point = 0x00000400
        directory_attribute = 0x00000010
        file_type_disk = 1
        if info.dwFileAttributes & reparse_point:
            raise ComponentError(
                f"unsafe component lock {path}: opened entry is a reparse point; refusing to follow"
            )
        if info.dwFileAttributes & directory_attribute or get_file_type(handle) != file_type_disk:
            raise ComponentError(f"unsafe component lock {path}: opened entry is not a regular file")
        if expected_identity is not None:
            file_index = (int(info.nFileIndexHigh) << 32) | int(info.nFileIndexLow)
            if int(file_index) != expected_identity[1]:
                raise ComponentError(f"component lock {path} changed while opening; refusing lock")
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except OSError as exc:
            raise ComponentError(f"cannot adopt opened component lock {path}: {exc}") from exc
    except Exception:
        close_handle(handle)
        raise
    return fd


def _open_lock_fd_no_follow(path: Path, expected_identity: tuple[int, int] | None) -> int:
    if sys.platform == "win32":
        return _open_lock_fd_windows(path, expected_identity)
    if os.name == "posix":
        return _open_lock_fd_posix(path, expected_identity)
    raise ComponentError(
        "safe no-follow component lock opening is not supported on this platform; refusing to lock"
    )


class _ComponentLock:
    def __init__(self, path: Path, timeout: float | None = None):
        self.path = Path(path)
        self.timeout = LOCK_TIMEOUT_SECONDS if timeout is None else timeout
        self._fh: Any = None

    def __enter__(self) -> "_ComponentLock":
        if not _LOCK_NAME_RE.match(self.path.name):
            raise ComponentError(f"unsafe component lock name: {self.path.name!r}")
        _prepare_lock_parent(self.path)
        expected_identity = _inspect_lock_entry(self.path)
        fd = _open_lock_fd_no_follow(self.path, expected_identity)
        try:
            self._fh = os.fdopen(fd, "r+b", buffering=0)
        except Exception:
            os.close(fd)
            raise
        try:
            self._fh.seek(0, os.SEEK_END)
            if self._fh.tell() == 0:
                self._fh.write(b"0")
                self._fh.flush()
            self._fh.seek(0)
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    if sys.platform == "win32":
                        import msvcrt
                        msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"timed out waiting for component lock {self.path}")
                    time.sleep(0.02)
        except BaseException:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._fh is not None:
            try:
                self._fh.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def _sqlite_ro_uri(path: Path) -> str:
    return Path(path).resolve().as_uri() + "?mode=ro"


def _sidecars(path: Path) -> list[Path]:
    return [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]


def synthetic_source_namespace(root: Path) -> Path:
    """Return the dedicated disposable synthetic/test source namespace path.

    WP-1 source eligibility is a controlled filesystem boundary: only a source
    directly inside ``<root>/synthetic-sources`` whose namespace marker is
    present may be opened. The marker and directory are isolated from
    ``runtime/`` and from arbitrary external database paths. This is a bounded
    path/provenance control, not a claim of general LIVE-database detection.
    """
    return Path(root) / SYNTHETIC_SOURCE_NAMESPACE


def initialize_synthetic_source_namespace(root: Path) -> Path:
    """Create/validate the explicit disposable synthetic-source namespace.

    Callers must opt in to this namespace before publication. Publication never
    auto-creates it, so arbitrary external database locations cannot be
    accepted merely because they exist.
    """
    namespace = synthetic_source_namespace(root)
    if _is_link(namespace):
        raise ComponentError("synthetic-source namespace is a symlink; refusing to traverse")
    if _lexists(namespace):
        mode = _lstat_mode(namespace)
        if mode is None or not stat.S_ISDIR(mode):
            raise ComponentError(f"synthetic-source namespace is not a directory: {namespace}")
    else:
        try:
            namespace.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            pass
        except OSError as exc:
            raise ComponentError(f"cannot create synthetic-source namespace: {exc}") from exc
        if _is_link(namespace):
            raise ComponentError("synthetic-source namespace is a symlink; refusing to traverse")
    marker = namespace / SYNTHETIC_SOURCE_MARKER
    if _is_link(marker):
        raise ComponentError("synthetic-source namespace marker is a symlink; refusing to read")
    if _lexists(marker):
        error = _regular_file_error(marker, "synthetic-source namespace marker", namespace)
        if error is not None:
            raise ComponentError(error)
        try:
            content = marker.read_text(encoding="utf-8")
        except OSError as exc:
            raise ComponentError(f"cannot read synthetic-source namespace marker: {exc}") from exc
        if content != SYNTHETIC_SOURCE_MARKER_CONTENT:
            raise ComponentError("synthetic-source namespace marker content is invalid")
    else:
        _write_flushed(marker, SYNTHETIC_SOURCE_MARKER_CONTENT.encode("utf-8"))
    return namespace


def _source_is_live_path(root: Path, source_path: Path) -> bool:
    """Reject repository runtime/LIVE locations before opening the source file.

    LIVE backup is outside the current WP-1 authorization. This guard also
    keeps tests and callers from accidentally targeting the operational store.
    """
    resolved = Path(source_path).resolve()
    repo_runtime = Path(__file__).resolve().parents[1] / "runtime"
    forbidden_exact = {
        (Path(root).resolve() / "runtime" / "live.sqlite3").resolve(),
        (repo_runtime / "live.sqlite3").resolve(),
    }
    if resolved in forbidden_exact or resolved.name.lower() == "live.sqlite3":
        return True
    try:
        resolved.relative_to(repo_runtime.resolve())
        return True
    except ValueError:
        return False


def _ensure_source_allowed(root: Path, source_path: Path) -> None:
    """Enforce the controlled synthetic-source boundary before any SQLite open."""
    root = Path(root)
    source_path = Path(source_path)
    if _source_is_live_path(root, source_path):
        raise ComponentError(
            "refusing to snapshot a LIVE database path; WP-1 authorization covers "
            "disposable synthetic databases only"
        )
    if _is_link(source_path):
        raise ComponentError("refusing to open a symlinked source database")
    namespace = synthetic_source_namespace(root)
    boundary_message = (
        "refusing source database outside the approved WP-1 disposable synthetic-source "
        "namespace"
    )
    ns_error = _path_namespace_error(namespace, SYNTHETIC_SOURCE_NAMESPACE)
    if not _lexists(namespace):
        raise ComponentError(boundary_message + ": namespace does not exist")
    if ns_error is not None:
        raise ComponentError(boundary_message + f": {ns_error}")
    marker = namespace / SYNTHETIC_SOURCE_MARKER
    marker_error = _regular_file_error(marker, "synthetic-source namespace marker", namespace)
    if marker_error is not None:
        raise ComponentError(boundary_message + f": {marker_error}")
    try:
        marker_content = marker.read_text(encoding="utf-8")
    except OSError as exc:
        raise ComponentError(boundary_message + f": cannot read namespace marker: {exc}") from exc
    if marker_content != SYNTHETIC_SOURCE_MARKER_CONTENT:
        raise ComponentError(boundary_message + ": namespace marker content is invalid")
    try:
        namespace_real = namespace.resolve(strict=True)
        source_real = source_path.resolve(strict=False)
        relative = source_real.relative_to(namespace_real)
    except (OSError, ValueError) as exc:
        raise ComponentError(boundary_message) from exc
    if len(relative.parts) != 1:
        raise ComponentError(
            boundary_message
            + ": source database must be a direct child of the synthetic-source namespace"
        )


def _run_online_backup(source: sqlite3.Connection, destination: sqlite3.Connection) -> None:
    """Single invocation point for the SQLite Online Backup API."""
    source.backup(destination)


def _require_synthetic_source_mode(source: sqlite3.Connection) -> None:
    """Affirmatively qualify the source before any Online Backup API call.

    WP-1 source eligibility is intentionally synthetic/test-only: the stored
    project mode must be exactly SIMULATED. Missing, malformed, unknown and
    LIVE modes are rejected before destination creation or backup.
    """
    try:
        mode_row = source.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
    except sqlite3.Error as exc:
        raise ComponentError(f"source database metadata cannot be read: {exc}") from exc
    if mode_row is None:
        raise ComponentError(
            "refusing source database with missing meta.mode; WP-1 source eligibility "
            "requires an explicit SIMULATED synthetic/test database"
        )
    mode_value = mode_row[0]
    if not isinstance(mode_value, str) or mode_value.strip() != mode_value:
        raise ComponentError(
            f"refusing source database with malformed meta.mode {mode_value!r}; "
            "WP-1 requires an explicit SIMULATED synthetic/test database"
        )
    if mode_value == db.DATA_MODE_LIVE:
        raise ComponentError(
            "refusing to snapshot a database labelled LIVE; WP-1 authorization "
            "covers disposable synthetic databases only"
        )
    if mode_value != db.DATA_MODE_SIMULATED:
        raise ComponentError(
            f"refusing source database with mode {mode_value!r}; WP-1 source eligibility "
            "requires an explicit SIMULATED synthetic/test database"
        )


def verify_snapshot(
    snapshot_path: Path,
    *,
    expected_mode: str | None = None,
    expected_schema: str | None = None,
) -> dict[str, Any]:
    """Independently verify a self-contained snapshot using a read-only connection."""
    snapshot_path = Path(snapshot_path)
    errors: list[str] = []
    result: dict[str, Any] = {
        "ok": False,
        "errors": errors,
        "database_mode": None,
        "schema_version": None,
        "journal_mode": None,
        "self_contained": False,
        "integrity_check": None,
        "foreign_key_check": None,
        "tables": {},
        "table_row_counts": {},
    }
    file_error = _regular_file_error(snapshot_path, "snapshot file")
    if file_error is not None:
        errors.append(file_error)
        return result
    sidecars = _sidecars(snapshot_path)
    linked_sidecars = [p.name for p in sidecars if _is_link(p)]
    present_sidecars = [p.name for p in sidecars if _lexists(p)]
    if linked_sidecars:
        errors.append(f"snapshot sidecars are symlinks; refusing to open: {linked_sidecars}")
    if present_sidecars:
        errors.append(f"snapshot requires sidecar files: {present_sidecars}")
    if errors:
        return result
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(_sqlite_ro_uri(snapshot_path), uri=True, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA foreign_keys = ON")
        rows = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        result["integrity_check"] = rows
        if rows != ["ok"]:
            errors.append(f"SQLite integrity_check failed: {rows[:5]}")
        fk = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
        result["foreign_key_check"] = "ok" if not fk else fk[:10]
        if fk:
            errors.append(f"SQLite foreign_key_check reported {len(fk)} violation(s)")
        mode_row = conn.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()
        schema_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        mode_value = mode_row["value"] if mode_row else None
        schema_value = schema_row["value"] if schema_row else None
        result["database_mode"] = mode_value
        result["schema_version"] = schema_value
        if mode_value != db.DATA_MODE_SIMULATED:
            errors.append(
                f"stored database mode {mode_value!r} is not SIMULATED; "
                "WP-1 verification accepts synthetic/test-only databases only"
            )
        elif expected_mode is not None and mode_value != expected_mode:
            errors.append(f"stored database mode {mode_value!r} does not match expected {expected_mode!r}")
        wanted_schema = str(expected_schema) if expected_schema is not None else str(db.SCHEMA_VERSION)
        if schema_value != wanted_schema:
            errors.append(f"stored schema_version {schema_value!r} does not match expected {wanted_schema!r}")
        journal_row = conn.execute("PRAGMA journal_mode").fetchone()
        journal_mode = str(journal_row[0]).lower() if journal_row else None
        result["journal_mode"] = journal_mode
        if journal_mode == "wal":
            errors.append("snapshot journal_mode is WAL; standalone snapshot must be self-contained")
        master = conn.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','index')").fetchall()
        result["tables"] = {r["name"]: r["type"] for r in master}
        for table, required in REQUIRED_COLUMNS.items():
            if table not in result["tables"]:
                errors.append(f"required table missing: {table}")
                continue
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            missing = sorted(required - cols)
            if missing:
                errors.append(f"table {table} missing columns: {missing}")
            try:
                count_row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                result["table_row_counts"][table] = int(count_row["n"])
            except sqlite3.Error as exc:
                errors.append(f"cannot count {table}: {exc}")
    except (sqlite3.Error, OSError) as exc:
        errors.append(f"snapshot verification error: {exc}")
    finally:
        if conn is not None:
            conn.close()
    after_sidecars = [p.name for p in _sidecars(snapshot_path) if _lexists(p)]
    result["self_contained"] = not present_sidecars and not after_sidecars and result["journal_mode"] != "wal"
    if after_sidecars:
        errors.append(f"read-only verification left sidecar files: {after_sidecars}")
    result["ok"] = not errors
    return result


def _create_snapshot(
    source_path: Path,
    destination: Path,
    *,
    root: Path | None = None,
) -> tuple[str, str]:
    source_path = Path(source_path)
    destination = Path(destination)
    if root is None:
        # Destinations created by publication are
        # <root>/components/database/.staging-*/snapshot.sqlite3.
        parents = destination.parents
        if len(parents) > 3:
            root = parents[3]
        else:
            raise ComponentError(
                "refusing source database: publication root unavailable for synthetic-source boundary"
            )
    # Recheck the controlled source boundary before any SQLite connection is opened.
    _ensure_source_allowed(root, source_path)
    file_error = _regular_file_error(source_path, "source database")
    if file_error is not None:
        raise ComponentError(file_error)
    if _is_link(source_path):
        raise ComponentError("refusing to open a symlinked source database")
    started = _utc(None)
    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    try:
        src = sqlite3.connect(_sqlite_ro_uri(source_path), uri=True, timeout=30.0)
        src.execute("PRAGMA query_only = ON")
        src.execute("PRAGMA busy_timeout = 30000")
        _require_synthetic_source_mode(src)
        # Only after affirmative SIMULATED eligibility is destination opened.
        dst = sqlite3.connect(str(destination), timeout=30.0)
        dst.execute("PRAGMA journal_mode = DELETE")
        dst.execute("PRAGMA synchronous = FULL")
        dst.execute("PRAGMA foreign_keys = ON")
        _run_online_backup(src, dst)
        dst.commit()
        # The backup API copies the source header, including a WAL journal mode.
        # Convert the completed image to a self-contained DELETE-journal database.
        converted = dst.execute("PRAGMA journal_mode = DELETE").fetchone()
        if converted is None or str(converted[0]).lower() != "delete":
            raise ComponentError(f"could not make snapshot self-contained (journal_mode={converted!r})")
        dst.commit()
    except sqlite3.Error as exc:
        raise ComponentError(f"SQLite Online Backup API failed: {exc}") from exc
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()
    sidecars = [p.name for p in _sidecars(destination) if _lexists(p)]
    if sidecars:
        raise ComponentError(f"snapshot creation left sidecar files: {sidecars}")
    flush_file_data(destination)
    return started, _utc(None)


def _parse_checksums(path: Path) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    listed: dict[str, str] = {}
    file_error = _regular_file_error(path, CHECKSUM_FILE)
    if file_error is not None:
        return listed, [file_error]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return listed, [f"cannot read {CHECKSUM_FILE}: {exc}"]
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = _CHECKSUM_RE.match(line)
        if not match:
            errors.append(f"{CHECKSUM_FILE} line {lineno} is malformed")
            continue
        digest, name = match.group(1), match.group(2)
        if name not in (SNAPSHOT_FILE, COMPONENT_FILE):
            errors.append(f"{CHECKSUM_FILE} has unexpected or unsafe entry {name!r}")
            continue
        if name in listed:
            errors.append(f"{CHECKSUM_FILE} lists {name} more than once")
        listed[name] = digest
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        if name not in listed:
            errors.append(f"{CHECKSUM_FILE} does not list {name}")
    return listed, errors


def _metadata_checks(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    file_error = _regular_file_error(path, COMPONENT_FILE)
    if file_error is not None:
        return None, [file_error]
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"cannot parse {COMPONENT_FILE}: {exc}"]
    if not isinstance(meta, dict):
        return None, [f"{COMPONENT_FILE} is not a JSON object"]
    required = (
        "format_version", "snapshot_id", "logical_snapshot_id", "artifact_type", "set_id",
        "od10_complete", "archive_tree_included", "od10_statement", "snapshot",
        "capture", "source_identity", "application", "database", "verification", "created_utc",
    )
    for key in required:
        if key not in meta:
            errors.append(f"{COMPONENT_FILE} missing field {key}")
    if meta.get("format_version") != FORMAT_VERSION:
        errors.append(f"{COMPONENT_FILE} format_version invalid")
    if meta.get("artifact_type") != ARTIFACT_TYPE:
        errors.append(f"{COMPONENT_FILE} artifact_type invalid")
    if meta.get("set_id") is not None:
        errors.append(f"{COMPONENT_FILE} set_id must be null for standalone components")
    if meta.get("od10_complete") is not False:
        errors.append(f"{COMPONENT_FILE} od10_complete must be false")
    if meta.get("archive_tree_included") is not False:
        errors.append(f"{COMPONENT_FILE} archive_tree_included must be false")
    if not isinstance(meta.get("od10_statement"), str) or "NOT a complete OD-10 backup" not in meta["od10_statement"]:
        errors.append(f"{COMPONENT_FILE} lacks explicit non-OD-10 statement")
    for key in ("snapshot_id", "logical_snapshot_id"):
        try:
            _validate_id(str(meta.get(key)), key)
        except ValueError as exc:
            errors.append(str(exc))
    snapshot = meta.get("snapshot")
    if not isinstance(snapshot, dict):
        errors.append(f"{COMPONENT_FILE} snapshot metadata must be an object")
    else:
        if snapshot.get("filename") != SNAPSHOT_FILE:
            errors.append(f"{COMPONENT_FILE} snapshot filename invalid")
        if not isinstance(snapshot.get("bytes"), int) or snapshot.get("bytes", 0) <= 0:
            errors.append(f"{COMPONENT_FILE} snapshot byte size invalid")
        digest = snapshot.get("sha256")
        if not isinstance(digest, str) or not re.match(r"^[0-9a-f]{64}$", digest):
            errors.append(f"{COMPONENT_FILE} snapshot SHA-256 invalid")
    for key in ("capture", "source_identity", "application", "database", "verification"):
        if not isinstance(meta.get(key), dict):
            errors.append(f"{COMPONENT_FILE} {key} must be an object")
    capture = meta.get("capture")
    if isinstance(capture, dict):
        for key in ("started_utc", "completed_utc"):
            if not isinstance(capture.get(key), str) or not capture.get(key):
                errors.append(f"{COMPONENT_FILE} capture.{key} invalid")
    source_identity = meta.get("source_identity")
    if isinstance(source_identity, dict):
        if not isinstance(source_identity.get("basename"), str):
            errors.append(f"{COMPONENT_FILE} source_identity.basename invalid")
        if not isinstance(source_identity.get("resolved_path_sha256"), str) or not re.match(
            r"^[0-9a-f]{64}$", str(source_identity.get("resolved_path_sha256"))
        ):
            errors.append(f"{COMPONENT_FILE} source_identity.resolved_path_sha256 invalid")
    application = meta.get("application")
    if isinstance(application, dict):
        for key in ("name", "version"):
            if not isinstance(application.get(key), str) or not application.get(key):
                errors.append(f"{COMPONENT_FILE} application.{key} invalid")
    database = meta.get("database")
    if isinstance(database, dict):
        if database.get("mode") != db.DATA_MODE_SIMULATED:
            errors.append(f"{COMPONENT_FILE} database.mode must be SIMULATED for WP-1 synthetic-only components")
        if str(database.get("schema_version")) != str(db.SCHEMA_VERSION):
            errors.append(f"{COMPONENT_FILE} database.schema_version invalid")
    verification = meta.get("verification")
    if isinstance(verification, dict):
        if verification.get("result") != CONTENT_VALID_STATE:
            errors.append(f"{COMPONENT_FILE} verification.result invalid")
        if verification.get("self_contained") is not True:
            errors.append(f"{COMPONENT_FILE} verification.self_contained must be true")
    if not isinstance(meta.get("created_utc"), str) or not meta.get("created_utc"):
        errors.append(f"{COMPONENT_FILE} created_utc invalid")
    if meta.get("namespace_durability") not in (None, NAMESPACE_DURABILITY):
        errors.append(f"{COMPONENT_FILE} namespace_durability must be UNPROVEN")
    if meta.get("namespace_durability_state") not in (None, NAMESPACE_DURABILITY_STATE):
        errors.append(f"{COMPONENT_FILE} namespace_durability_state invalid")
    if errors:
        return None, errors
    return meta, []


def verify_component(
    component_dir: Path,
    *,
    expected_snapshot_id: str | None = None,
    expected_logical_snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Validate a component directory and all three authoritative files.

    Symlinks/junctions are rejected before enumerating, reading, hashing or
    opening their targets. No parse/hash/SQLite operation is attempted when a
    component directory or any entry is a link.
    """
    component_dir = Path(component_dir)
    errors: list[str] = []
    result: dict[str, Any] = {
        "ok": False,
        "errors": errors,
        "snapshot_id": None,
        "logical_snapshot_id": None,
        "component_sha256": None,
        "checksums_sha256": None,
        "snapshot_sha256": None,
        "metadata": None,
        "snapshot_verification": None,
    }
    if _is_link(component_dir):
        errors.append("component directory is a symlink; refusing to follow")
        return result
    try:
        st = os.lstat(os.fspath(component_dir))
    except FileNotFoundError:
        errors.append("component directory missing")
        return result
    except OSError as exc:
        errors.append(f"cannot inspect component directory: {exc}")
        return result
    if not stat.S_ISDIR(st.st_mode):
        errors.append("component path is not a directory")
        return result
    try:
        children = list(component_dir.iterdir())
        entries = {p.name for p in children}
    except OSError as exc:
        errors.append(f"cannot list component directory: {exc}")
        return result
    linked = sorted(p.name for p in children if _is_link(p))
    if linked:
        errors.append(f"component contains symlink entries; refusing to read: {linked}")
        return result
    non_regular = sorted(
        p.name for p in children
        if p.name in AUTHORITATIVE_FILES and not stat.S_ISREG(_lstat_mode(p) or 0)
    )
    if non_regular:
        errors.append(f"authoritative component entries are not regular files: {non_regular}")
        return result
    for name in AUTHORITATIVE_FILES:
        path = component_dir / name
        if not _lexists(path):
            continue
        containment_error = _regular_file_error(path, name, component_dir)
        if containment_error is not None:
            errors.append(containment_error)
            return result
    if entries != set(AUTHORITATIVE_FILES):
        missing = sorted(set(AUTHORITATIVE_FILES) - entries)
        extra = sorted(entries - set(AUTHORITATIVE_FILES))
        if missing:
            errors.append(f"missing authoritative files: {missing}")
        if extra:
            errors.append(f"unexpected component entries: {extra}")
    listed, checksum_errors = _parse_checksums(component_dir / CHECKSUM_FILE)
    errors.extend(checksum_errors)
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        path = component_dir / name
        if not _lexists(path):
            continue
        try:
            actual = _sha256_file(path)
        except OSError as exc:
            errors.append(f"cannot hash {name}: {exc}")
            continue
        if name in listed and listed[name] != actual:
            errors.append(f"checksum mismatch for {name}")
    meta, meta_errors = _metadata_checks(component_dir / COMPONENT_FILE)
    errors.extend(meta_errors)
    if meta is not None:
        result["snapshot_id"] = meta.get("snapshot_id")
        result["logical_snapshot_id"] = meta.get("logical_snapshot_id")
        if expected_snapshot_id is not None and meta.get("snapshot_id") != expected_snapshot_id:
            errors.append(
                f"component snapshot_id {meta.get('snapshot_id')!r} does not match expected {expected_snapshot_id!r}"
            )
        if expected_logical_snapshot_id is not None and meta.get("logical_snapshot_id") != expected_logical_snapshot_id:
            errors.append("component logical_snapshot_id does not match expected")
        snapshot_path = component_dir / SNAPSHOT_FILE
        snapshot_meta = meta.get("snapshot") or {}
        if _lexists(snapshot_path):
            try:
                actual_size = os.lstat(os.fspath(snapshot_path)).st_size
                actual_hash = _sha256_file(snapshot_path)
                result["snapshot_sha256"] = actual_hash
                if snapshot_meta.get("bytes") != actual_size:
                    errors.append("snapshot byte size does not match component metadata")
                if snapshot_meta.get("sha256") != actual_hash:
                    errors.append("snapshot SHA-256 does not match component metadata")
            except OSError as exc:
                errors.append(f"cannot read snapshot metadata: {exc}")
            database_meta = meta.get("database") if isinstance(meta.get("database"), dict) else {}
            sv = verify_snapshot(
                snapshot_path,
                expected_mode=database_meta.get("mode"),
                expected_schema=database_meta.get("schema_version"),
            )
            result["snapshot_verification"] = sv
            if not sv["ok"]:
                errors.extend(f"snapshot: {e}" for e in sv["errors"])
        for key in (COMPONENT_FILE, CHECKSUM_FILE, SNAPSHOT_FILE):
            p = component_dir / key
            if _regular_file_error(p, key, component_dir) is None:
                try:
                    digest = _sha256_file(p)
                except OSError:
                    continue
                if key == COMPONENT_FILE:
                    result["component_sha256"] = digest
                elif key == CHECKSUM_FILE:
                    result["checksums_sha256"] = digest
                elif key == SNAPSHOT_FILE:
                    result["snapshot_sha256"] = digest
    result["metadata"] = meta
    result["ok"] = not errors
    return result


def _valid_logical_binding(logical_id: Any, digest: Any) -> bool:
    if not isinstance(logical_id, str) or not _ID_RE.match(logical_id):
        return False
    return isinstance(digest, str) and bool(re.fullmatch(r"[0-9a-f]{64}", digest))


def _existing_logical_bindings(
    root: Path,
    *,
    ignore_active_staging: str | None = None,
) -> dict[str, Any]:
    """Return an explicit identity-inventory result.

    Malformed, unreadable, symlinked or contradictory existing records make the
    inventory incomplete. Callers must fail closed for new publication in that
    case; this function never modifies or repairs existing evidence. The single
    ``ignore_active_staging`` name is only used by publication for its own
    private in-flight staging directory; all other ``.staging-*`` entries are
    inspected and accounted for.
    """
    root = Path(root)
    paths = component_paths(root)
    database_dir = paths["database"]
    receipts_dir = paths["receipts"]
    errors: list[str] = []
    conflicts: list[str] = []
    bindings: list[dict[str, str]] = []
    namespace_errors: list[str] = []

    base_error = _path_namespace_error(paths["base"], "components")
    if base_error is not None:
        namespace_errors.append(base_error)
        errors.append(base_error)
        comp_safe = False
        receipt_safe = False
    else:
        comp_ns_error = _path_namespace_error(database_dir, "components/database")
        receipt_ns_error = _path_namespace_error(receipts_dir, "components/receipts")
        comp_safe = comp_ns_error is None
        receipt_safe = receipt_ns_error is None
        if comp_ns_error is not None:
            namespace_errors.append(comp_ns_error)
            errors.append(comp_ns_error)
        if receipt_ns_error is not None:
            namespace_errors.append(receipt_ns_error)
            errors.append(receipt_ns_error)

    components: dict[str, dict[str, Any]] = {}
    staging_entries: list[dict[str, Any]] = []
    staging_bindings: list[dict[str, str]] = []
    staging_errors: list[str] = []
    receipt_tmp_entries: list[dict[str, Any]] = []
    receipt_tmp_bindings: list[dict[str, str]] = []
    receipt_tmp_errors: list[str] = []
    receipt_tmp_conflicts: list[str] = []
    canonical_receipts: dict[str, dict[str, Any]] = {}
    if comp_safe and _lexists(database_dir):
        try:
            children = sorted(database_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            message = f"cannot list components/database for identity inventory: {exc}"
            errors.append(message)
            staging_errors.append(message)
            children = []
        for child in children:
            if child.name.startswith(".staging-"):
                if ignore_active_staging is not None and child.name == ignore_active_staging:
                    continue
                entry: dict[str, Any] = {
                    "name": child.name,
                    "path": str(child),
                    "state": "STAGING_IDENTITY_UNKNOWN",
                    "logical_snapshot_id": None,
                    "snapshot_sha256": None,
                    "errors": [],
                }
                if _is_link(child):
                    message = (
                        f"abandoned staging {child.name!r} is a symlink; refusing to follow; "
                        "identity inventory is incomplete"
                    )
                    entry["state"] = "STAGING_SYMLINK_REJECTED"
                    entry["errors"].append(message)
                    errors.append(message)
                    staging_errors.append(message)
                else:
                    mode = _lstat_mode(child)
                    if mode is None or not stat.S_ISDIR(mode):
                        message = (
                            f"abandoned staging {child.name!r} is not a regular directory; "
                            "cannot establish identity; inventory is incomplete"
                        )
                        entry["state"] = "STAGING_ENTRY_INVALID"
                        entry["errors"].append(message)
                        errors.append(message)
                        staging_errors.append(message)
                    else:
                        verification = verify_component(child)
                        if not verification["ok"]:
                            message = (
                                f"abandoned staging {child.name!r} is malformed, partial or unreadable; "
                                "cannot establish whether it contains a prior identity binding; "
                                "inventory is incomplete: " + "; ".join(verification["errors"])
                            )
                            entry["state"] = "STAGING_INCOMPLETE_OR_MALFORMED"
                            entry["errors"].append(message)
                            errors.append(message)
                            staging_errors.append(message)
                        else:
                            logical_id = verification.get("logical_snapshot_id")
                            digest = verification.get("snapshot_sha256")
                            if not _valid_logical_binding(logical_id, digest):
                                message = (
                                    f"abandoned staging {child.name!r} has no valid complete logical "
                                    "identity binding; inventory is incomplete"
                                )
                                entry["state"] = "STAGING_BINDING_INVALID"
                                entry["errors"].append(message)
                                errors.append(message)
                                staging_errors.append(message)
                            else:
                                binding = {
                                    "logical_snapshot_id": logical_id,
                                    "snapshot_sha256": digest,
                                    "source": f"staging:{child.name}",
                                }
                                entry["state"] = "VALID_IDENTITY_RESERVED"
                                entry["logical_snapshot_id"] = logical_id
                                entry["snapshot_sha256"] = digest
                                staging_bindings.append(binding)
                                bindings.append(binding)
                staging_entries.append(entry)
                continue
            if child.name.startswith("."):
                continue
            if _is_link(child):
                errors.append(
                    f"component entry {child.name!r} is a symlink; identity inventory is incomplete"
                )
                continue
            mode = _lstat_mode(child)
            if mode is None or not stat.S_ISDIR(mode):
                errors.append(
                    f"component entry {child.name!r} is not a directory; identity inventory is incomplete"
                )
                continue
            verification = verify_component(child, expected_snapshot_id=child.name)
            if not verification["ok"]:
                errors.append(
                    f"component {child.name!r} is invalid or unreadable; identity inventory is incomplete: "
                    + "; ".join(verification["errors"])
                )
                continue
            logical_id = verification.get("logical_snapshot_id")
            digest = verification.get("snapshot_sha256")
            if not _valid_logical_binding(logical_id, digest):
                errors.append(
                    f"component {child.name!r} has no valid complete logical identity binding; inventory incomplete"
                )
                continue
            components[child.name] = verification
            bindings.append({
                "logical_snapshot_id": logical_id,
                "snapshot_sha256": digest,
                "source": f"component:{child.name}",
            })

    if receipt_safe and _lexists(receipts_dir):
        try:
            children = sorted(receipts_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            errors.append(f"cannot list components/receipts for identity inventory: {exc}")
            children = []
        for child in children:
            if child.name.startswith(".tmp-"):
                continue
            if child.name.startswith("."):
                continue
            if not child.name.endswith(".json"):
                message = (
                    f"unexpected receipt namespace entry {child.name!r}; "
                    "identity inventory is incomplete"
                )
                errors.append(message)
                conflicts.append(message)
                continue
            snapshot_id = child.name[:-5]
            receipt, status, parse_errors = _parse_receipt(child)
            if status == "absent":
                message = (
                    f"receipt {child.name!r} disappeared during identity inventory; "
                    "inventory is incomplete"
                )
                errors.append(message)
                conflicts.append(message)
                continue
            if status != "parsed" or receipt is None:
                message = (
                    f"receipt {child.name!r} is unreadable or malformed; identity inventory is incomplete: "
                    + "; ".join(parse_errors)
                )
                errors.append(message)
                conflicts.append(message)
                continue
            canonical_receipts[snapshot_id] = receipt
            record_errors = _receipt_semantic_errors(receipt)
            if receipt.get("snapshot_id") != snapshot_id:
                record_errors.append("receipt snapshot_id does not match canonical receipt filename")
            if snapshot_id in components:
                binding_errors = _receipt_binding_errors(receipt, snapshot_id, components[snapshot_id])
                if receipt.get("publication_operation_result") == "FAILED":
                    binding_errors.append("receipt reports publication failure but component is visible")
                record_errors.extend(binding_errors)
            elif (
                receipt.get("publication_operation_result") == "SUCCEEDED"
                and receipt.get("publication_evidence_state") == "PUBLICATION_OUTCOME_RECORDED"
            ):
                record_errors.append(
                    "receipt reports publication success but expected component generation is missing"
                )
            if record_errors:
                message = (
                    f"receipt {child.name!r} contradicts component/identity evidence: "
                    + "; ".join(record_errors)
                )
                conflicts.append(message)
                errors.append(message)
                continue
            logical_id = receipt.get("logical_snapshot_id")
            digest = receipt.get("snapshot_sha256")
            if not _valid_logical_binding(logical_id, digest):
                message = (
                    f"receipt {child.name!r} has no valid complete logical identity binding; "
                    "inventory incomplete"
                )
                errors.append(message)
                conflicts.append(message)
                continue
            bindings.append({
                "logical_snapshot_id": logical_id,
                "snapshot_sha256": digest,
                "source": f"receipt:{child.name}",
            })

        for child in children:
            if not child.name.startswith(".tmp-"):
                continue
            entry: dict[str, Any] = {
                "name": child.name,
                "path": str(child),
                "state": "TEMP_RECEIPT_IDENTITY_UNKNOWN",
                "logical_snapshot_id": None,
                "snapshot_sha256": None,
                "errors": [],
            }

            def add_tmp_error(message: str, state: str, *, conflict: bool = True) -> None:
                entry["state"] = state
                entry["errors"].append(message)
                errors.append(message)
                receipt_tmp_errors.append(message)
                if conflict:
                    if message not in conflicts:
                        conflicts.append(message)
                    receipt_tmp_conflicts.append(message)

            if _is_link(child):
                add_tmp_error(
                    f"temporary receipt {child.name!r} is a symlink, junction or reparse point; "
                    "refusing to follow; identity inventory is incomplete",
                    "TEMP_RECEIPT_SYMLINK_REJECTED",
                )
            else:
                mode = _lstat_mode(child)
                if mode is None or not stat.S_ISREG(mode):
                    add_tmp_error(
                        f"temporary receipt {child.name!r} is not a regular file; "
                        "identity inventory is incomplete",
                        "TEMP_RECEIPT_ENTRY_INVALID",
                    )
                else:
                    receipt, status, parse_errors = _parse_receipt(child)
                    if status == "absent":
                        add_tmp_error(
                            f"temporary receipt {child.name!r} disappeared during identity inventory; "
                            "inventory is incomplete",
                            "TEMP_RECEIPT_MALFORMED",
                        )
                    elif status != "parsed" or receipt is None:
                        add_tmp_error(
                            f"temporary receipt {child.name!r} is unreadable or malformed; "
                            "identity inventory is incomplete: " + "; ".join(parse_errors),
                            "TEMP_RECEIPT_MALFORMED",
                        )
                    else:
                        record_errors = _receipt_semantic_errors(receipt)
                        match = _TEMP_RECEIPT_NAME_RE.match(child.name)
                        tmp_snapshot_id = match.group(1) if match else None
                        if match is None:
                            record_errors.append(
                                "temporary receipt filename does not match .tmp-{snapshot_id}-{random}.json"
                            )
                        elif receipt.get("snapshot_id") != tmp_snapshot_id:
                            record_errors.append(
                                "temporary receipt snapshot_id does not match temporary receipt filename"
                            )
                        if tmp_snapshot_id is not None and tmp_snapshot_id in components:
                            record_errors.extend(
                                _receipt_binding_errors(
                                    receipt, tmp_snapshot_id, components[tmp_snapshot_id]
                                )
                            )
                            if receipt.get("publication_operation_result") == "FAILED":
                                record_errors.append(
                                    "temporary receipt reports publication failure but component is visible"
                                )
                        if tmp_snapshot_id is not None and tmp_snapshot_id in canonical_receipts:
                            canonical = canonical_receipts[tmp_snapshot_id]
                            for field in (
                                "snapshot_id", "logical_snapshot_id", "snapshot_sha256",
                                "component_json_sha256", "checksums_sha256", "component_location",
                                "publication_operation_result", "publication_evidence_state",
                            ):
                                if receipt.get(field) != canonical.get(field):
                                    record_errors.append(
                                        f"temporary receipt contradicts canonical receipt field {field}"
                                    )
                        if record_errors:
                            add_tmp_error(
                                f"temporary receipt {child.name!r} is malformed, contradictory or "
                                "invalid; identity inventory is incomplete: " + "; ".join(record_errors),
                                "TEMP_RECEIPT_CONFLICT",
                            )
                        else:
                            logical_id = receipt.get("logical_snapshot_id")
                            digest = receipt.get("snapshot_sha256")
                            if not _valid_logical_binding(logical_id, digest):
                                add_tmp_error(
                                    f"temporary receipt {child.name!r} has no valid complete logical "
                                    "identity binding; inventory incomplete",
                                    "TEMP_RECEIPT_BINDING_INVALID",
                                )
                            else:
                                binding = {
                                    "logical_snapshot_id": logical_id,
                                    "snapshot_sha256": digest,
                                    "source": f"receipt-tmp:{child.name}",
                                }
                                entry["state"] = "TEMP_RECEIPT_VALID_IDENTITY_RESERVED"
                                entry["logical_snapshot_id"] = logical_id
                                entry["snapshot_sha256"] = digest
                                receipt_tmp_bindings.append(binding)
                                bindings.append(binding)
            receipt_tmp_entries.append(entry)

    hash_conflicts = validate_logical_snapshot_identity([
        {
            "logical_snapshot_id": item["logical_snapshot_id"],
            "snapshot_sha256": item["snapshot_sha256"],
        }
        for item in bindings
    ])
    for conflict in hash_conflicts:
        if conflict not in conflicts:
            conflicts.append(conflict)
        if conflict not in errors:
            errors.append(conflict)
    staging_logical_ids = {item["logical_snapshot_id"] for item in staging_bindings}
    staging_conflicts = [
        conflict for conflict in hash_conflicts
        if any(f"logical_snapshot_id {logical_id!r}" in conflict for logical_id in staging_logical_ids)
    ]
    receipt_tmp_logical_ids = {item["logical_snapshot_id"] for item in receipt_tmp_bindings}
    tmp_hash_conflicts = [
        conflict for conflict in hash_conflicts
        if any(f"logical_snapshot_id {logical_id!r}" in conflict for logical_id in receipt_tmp_logical_ids)
    ]
    for conflict in tmp_hash_conflicts:
        if conflict not in receipt_tmp_conflicts:
            receipt_tmp_conflicts.append(conflict)
        if conflict not in receipt_tmp_errors:
            receipt_tmp_errors.append(conflict)
    for entry in receipt_tmp_entries:
        logical_id = entry.get("logical_snapshot_id")
        if logical_id is not None and any(
            f"logical_snapshot_id {logical_id!r}" in conflict for conflict in tmp_hash_conflicts
        ):
            entry["state"] = "TEMP_RECEIPT_IDENTITY_CONFLICT"
            message = (
                f"temporary receipt {entry['name']!r} logical_snapshot_id is bound to multiple "
                "snapshot hashes"
            )
            entry["errors"].append(message)
            if message not in receipt_tmp_errors:
                receipt_tmp_errors.append(message)
            if message not in receipt_tmp_conflicts:
                receipt_tmp_conflicts.append(message)

    return {
        "complete": not errors,
        "bindings": bindings,
        "errors": errors,
        "conflicts": conflicts,
        "namespace_errors": namespace_errors,
        "staging_entries": staging_entries,
        "staging_bindings": staging_bindings,
        "staging_errors": staging_errors,
        "staging_conflicts": staging_conflicts,
        "staging_incomplete": bool(staging_errors or staging_conflicts),
        "receipt_tmp_entries": receipt_tmp_entries,
        "receipt_tmp_bindings": receipt_tmp_bindings,
        "receipt_tmp_errors": receipt_tmp_errors,
        "receipt_tmp_conflicts": receipt_tmp_conflicts,
        "receipt_tmp_incomplete": bool(receipt_tmp_errors or receipt_tmp_conflicts),
    }


def validate_logical_snapshot_identity(entries: list[dict[str, Any]]) -> list[str]:
    """Return conflicts when one logical_snapshot_id is bound to different hashes."""
    seen: dict[str, set[str]] = {}
    for entry in entries:
        logical_id = entry.get("logical_snapshot_id")
        digest = entry.get("snapshot_sha256")
        if isinstance(logical_id, str) and isinstance(digest, str):
            seen.setdefault(logical_id, set()).add(digest)
    return [
        f"logical_snapshot_id {lid!r} is bound to multiple snapshot hashes: {sorted(hashes)}"
        for lid, hashes in sorted(seen.items()) if len(hashes) > 1
    ]


def _component_metadata(
    *,
    snapshot_id: str,
    logical_snapshot_id: str,
    source_path: Path,
    snapshot_size: int,
    snapshot_sha256: str,
    started_utc: str,
    completed_utc: str,
    verified_utc: str,
    verification: dict[str, Any],
) -> dict[str, Any]:
    resolved = str(Path(source_path).resolve())
    return {
        "format_version": FORMAT_VERSION,
        "snapshot_id": snapshot_id,
        "logical_snapshot_id": logical_snapshot_id,
        "artifact_type": ARTIFACT_TYPE,
        "set_id": None,
        "od10_complete": False,
        "archive_tree_included": False,
        "od10_statement": OD10_STATEMENT,
        "snapshot": {"filename": SNAPSHOT_FILE, "bytes": snapshot_size, "sha256": snapshot_sha256},
        "capture": {"started_utc": started_utc, "completed_utc": completed_utc},
        "source_identity": {
            "kind": "sqlite_database_file",
            "basename": Path(source_path).name,
            "resolved_path_sha256": _sha256_bytes(resolved.encode("utf-8")),
        },
        "application": {"name": APP_NAME, "version": __version__},
        "database": {
            "mode": verification["database_mode"],
            "schema_version": verification["schema_version"],
            "journal_mode": verification["journal_mode"],
            "tables": verification["tables"],
            "table_row_counts": verification["table_row_counts"],
        },
        "verification": {
            "verified_utc": verified_utc,
            "result": "CONTENT_VALID",
            "integrity_check": verification["integrity_check"],
            "foreign_key_check": verification["foreign_key_check"],
            "self_contained": verification["self_contained"],
            "errors": [],
        },
        "created_utc": completed_utc,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
    }


def _checksum_bytes(component_dir: Path) -> bytes:
    lines = []
    for name in (SNAPSHOT_FILE, COMPONENT_FILE):
        lines.append(f"{_sha256_file(component_dir / name)}  {name}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _receipt_required_fields() -> tuple[str, ...]:
    return (
        "format_version", "receipt_id", "receipt_origin", "snapshot_id", "logical_snapshot_id",
        "artifact_type", "component_location", "component_json_sha256", "checksums_sha256",
        "snapshot_sha256", "publication_attempt_id", "publication_operation_result",
        "publication_operation_state", "publication_evidence_state", "publication_operation",
        "timestamps", "publisher", "verification_result", "file_data_flush_state",
        "file_data_flush_evidence", "content_valid", "content_state", "namespace_durability",
        "namespace_durability_state", "namespace_durability_statement",
        "receipt_directory_durability", "receipt_directory_durability_state",
    )


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def _valid_utc_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        parse_utc(value)
    except (TypeError, ValueError):
        return False
    return True


def _parse_receipt(path: Path) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """Return (receipt, status, errors); status is absent|malformed|parsed."""
    path = Path(path)
    if not _lexists(path):
        return None, "absent", []
    if _is_link(path):
        return None, "malformed", ["receipt path is a symlink; refusing to follow"]
    try:
        st = os.lstat(os.fspath(path))
    except OSError as exc:
        return None, "malformed", [f"cannot inspect receipt: {exc}"]
    if not stat.S_ISREG(st.st_mode):
        return None, "malformed", ["receipt path is not a regular file"]
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, "malformed", [f"cannot parse receipt: {exc}"]
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return None, "malformed", ["receipt is not a JSON object"]
    for field in _receipt_required_fields():
        if field not in receipt:
            errors.append(f"receipt missing field {field}")
    if receipt.get("format_version") != RECEIPT_FORMAT_VERSION:
        errors.append("receipt format_version invalid")
    if receipt.get("artifact_type") != ARTIFACT_TYPE:
        errors.append("receipt artifact_type invalid")
    if receipt.get("namespace_durability") != NAMESPACE_DURABILITY:
        errors.append("receipt namespace_durability must be UNPROVEN")
    if receipt.get("namespace_durability_state") != NAMESPACE_DURABILITY_STATE:
        errors.append("receipt namespace_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    if receipt.get("receipt_directory_durability") != NAMESPACE_DURABILITY:
        errors.append("receipt receipt_directory_durability must be UNPROVEN")
    if receipt.get("receipt_directory_durability_state") != NAMESPACE_DURABILITY_STATE:
        errors.append("receipt receipt_directory_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    if _FORBIDDEN_DURABLE_STATE in json.dumps(receipt, sort_keys=True):
        errors.append("receipt must not declare a durable-publication state")
    if receipt.get("publication_operation_result") not in ("SUCCEEDED", "FAILED", "UNKNOWN"):
        errors.append("receipt publication_operation_result invalid")
    if receipt.get("publication_evidence_state") not in (
        "NO_ATTEMPT_RECORD_SURVIVES", "ATTEMPT_RECORDED_OUTCOME_UNKNOWN", "PUBLICATION_OUTCOME_RECORDED",
    ):
        errors.append("receipt publication_evidence_state invalid")
    if errors:
        return None, "malformed", errors
    return receipt, "parsed", []


def _receipt_semantic_errors(receipt: dict[str, Any]) -> list[str]:
    """Validate the complete receipt schema independently of any component dir."""
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return ["receipt is not a JSON object"]
    if receipt.get("format_version") != RECEIPT_FORMAT_VERSION:
        errors.append("receipt format_version invalid")
    if receipt.get("artifact_type") != ARTIFACT_TYPE:
        errors.append("receipt artifact_type invalid")
    for field in ("receipt_id", "snapshot_id", "logical_snapshot_id"):
        try:
            _validate_id(receipt.get(field), field)
        except ValueError:
            errors.append(f"receipt {field} invalid")
    snapshot_id = receipt.get("snapshot_id")
    if isinstance(snapshot_id, str) and _ID_RE.match(snapshot_id):
        expected_location = f"components/database/{snapshot_id}"
        if receipt.get("component_location") != expected_location:
            errors.append("receipt component_location does not match canonical component path")
    else:
        if not isinstance(receipt.get("component_location"), str) or not receipt.get("component_location"):
            errors.append("receipt component_location invalid")

    for field in ("snapshot_sha256", "component_json_sha256", "checksums_sha256"):
        if not _valid_sha256(receipt.get(field)):
            errors.append(f"receipt {field} is not a valid lowercase 64-character SHA-256 digest")

    origin = receipt.get("receipt_origin")
    if origin not in ("PUBLICATION", "RECOVERY_RECREATION"):
        errors.append("receipt receipt_origin invalid")
    result = receipt.get("publication_operation_result")
    state = receipt.get("publication_evidence_state")
    if result not in ("SUCCEEDED", "FAILED", "UNKNOWN"):
        errors.append("receipt publication_operation_result invalid")
    if state not in (
        "NO_ATTEMPT_RECORD_SURVIVES", "ATTEMPT_RECORDED_OUTCOME_UNKNOWN", "PUBLICATION_OUTCOME_RECORDED",
    ):
        errors.append("receipt publication_evidence_state invalid")
    if receipt.get("publication_operation_state") != _publication_operation_state(str(result)):
        errors.append("receipt publication_operation_state does not match result")
    if result in ("SUCCEEDED", "FAILED") and state != "PUBLICATION_OUTCOME_RECORDED":
        errors.append("reported publication result requires PUBLICATION_OUTCOME_RECORDED evidence state")
    if result == "UNKNOWN" and state not in (
        "NO_ATTEMPT_RECORD_SURVIVES", "ATTEMPT_RECORDED_OUTCOME_UNKNOWN",
    ):
        errors.append("unknown publication result contradicts publication evidence state")

    attempt_id = receipt.get("publication_attempt_id")
    if attempt_id is not None:
        try:
            _validate_id(attempt_id, "publication_attempt_id")
        except ValueError:
            errors.append("receipt publication_attempt_id invalid")
    if origin == "RECOVERY_RECREATION":
        if result != "UNKNOWN":
            errors.append("recovery recreation receipt must report UNKNOWN publication result")
        if state != "NO_ATTEMPT_RECORD_SURVIVES":
            errors.append("recovery recreation receipt requires NO_ATTEMPT_RECORD_SURVIVES evidence state")
        if attempt_id is not None:
            errors.append("recovery recreation receipt must not carry a publication attempt ID")
    elif origin == "PUBLICATION":
        if result in ("SUCCEEDED", "FAILED"):
            if not isinstance(attempt_id, str):
                errors.append("publication outcome receipt requires a publication attempt ID")
        elif result == "UNKNOWN":
            if state == "NO_ATTEMPT_RECORD_SURVIVES":
                if attempt_id is not None:
                    errors.append("NO_ATTEMPT_RECORD_SURVIVES receipt must not carry a publication attempt ID")
            elif state == "ATTEMPT_RECORDED_OUTCOME_UNKNOWN":
                if not isinstance(attempt_id, str):
                    errors.append("ATTEMPT_RECORDED_OUTCOME_UNKNOWN receipt requires a publication attempt ID")

    operation = receipt.get("publication_operation")
    timestamps = receipt.get("timestamps")
    recorded_utc = None
    published_utc = None
    if not isinstance(timestamps, dict):
        errors.append("receipt timestamps must be an object")
    else:
        recorded_utc = timestamps.get("recorded_utc")
        published_utc = timestamps.get("published_utc")
        if "recorded_utc" not in timestamps or not _valid_utc_timestamp(recorded_utc):
            errors.append("receipt timestamps.recorded_utc is invalid")
        if origin == "RECOVERY_RECREATION":
            if "published_utc" not in timestamps or published_utc is not None:
                errors.append("recovery recreation receipt timestamps.published_utc must be null")
        elif "published_utc" not in timestamps or not _valid_utc_timestamp(published_utc):
            errors.append("receipt timestamps.published_utc is invalid")
    if not isinstance(operation, dict):
        errors.append("receipt publication_operation must be an object")
    else:
        for key in ("type", "result", "completed_utc", "write_through_requested"):
            if key not in operation:
                errors.append(f"receipt publication_operation missing field {key}")
        expected_type = None
        if origin == "PUBLICATION":
            expected_type = "same_volume_directory_rename"
        elif origin == "RECOVERY_RECREATION":
            expected_type = "no_publication_operation_observed_receipt_recovery"
        if expected_type is not None and operation.get("type") != expected_type:
            errors.append("receipt publication_operation.type is inconsistent with receipt_origin")
        if operation.get("result") != result:
            errors.append("receipt publication_operation.result does not match publication_operation_result")
        if operation.get("write_through_requested") is not False:
            errors.append("receipt publication_operation.write_through_requested must be false")
        completed_utc = operation.get("completed_utc")
        if origin == "RECOVERY_RECREATION":
            if completed_utc is not None:
                errors.append("recovery recreation receipt publication_operation.completed_utc must be null")
        elif origin == "PUBLICATION":
            if not _valid_utc_timestamp(completed_utc):
                errors.append("receipt publication_operation.completed_utc is invalid")
            elif _valid_utc_timestamp(published_utc) and completed_utc != published_utc:
                errors.append("receipt publication_operation.completed_utc does not match timestamps.published_utc")

    publisher = receipt.get("publisher")
    if not isinstance(publisher, dict):
        errors.append("receipt publisher must be an object")
    else:
        if publisher.get("name") != APP_NAME:
            errors.append("receipt publisher.name invalid")
        if not isinstance(publisher.get("version"), str) or not publisher.get("version"):
            errors.append("receipt publisher.version invalid")

    verification_result = receipt.get("verification_result")
    if not isinstance(verification_result, dict):
        errors.append("receipt verification_result must be an object")
    else:
        if verification_result.get("result") != CONTENT_VALID_STATE:
            errors.append("receipt verification_result.result invalid")
        if verification_result.get("content_valid") is not True:
            errors.append("receipt verification_result.content_valid must be true")
        if verification_result.get("snapshot_self_contained") is not True:
            errors.append("receipt verification_result.snapshot_self_contained must be true")
        if verification_result.get("sqlite_integrity_check") != ["ok"]:
            errors.append("receipt verification_result.sqlite_integrity_check invalid")
        if verification_result.get("sqlite_foreign_key_check") != "ok":
            errors.append("receipt verification_result.sqlite_foreign_key_check invalid")

    if receipt.get("content_valid") is not True:
        errors.append("receipt content_valid must be true")
    if receipt.get("content_state") != CONTENT_VALID_STATE:
        errors.append("receipt content_state invalid")
    if receipt.get("file_data_flush_state") != FILE_DATA_FLUSH_STATE:
        errors.append("receipt file_data_flush_state invalid")
    evidence = receipt.get("file_data_flush_evidence")
    if not isinstance(evidence, dict):
        errors.append("receipt file_data_flush_evidence must be an object")
    else:
        if set(evidence) != set(AUTHORITATIVE_FILES):
            errors.append("receipt file_data_flush_evidence must contain exactly the three authoritative files")
        expected_hashes = {
            SNAPSHOT_FILE: receipt.get("snapshot_sha256"),
            COMPONENT_FILE: receipt.get("component_json_sha256"),
            CHECKSUM_FILE: receipt.get("checksums_sha256"),
        }
        for name in AUTHORITATIVE_FILES:
            item = evidence.get(name)
            if not isinstance(item, dict):
                errors.append(f"receipt file_data_flush_evidence missing object for {name}")
                continue
            if item.get("flushed") is not True:
                errors.append(f"receipt file_data_flush_evidence.flushed must be true for {name}")
            if not _valid_utc_timestamp(item.get("flushed_utc")):
                errors.append(f"receipt file_data_flush_evidence.flushed_utc invalid for {name}")
            if not _valid_sha256(item.get("sha256")):
                errors.append(f"receipt file_data_flush_evidence.sha256 invalid for {name}")
            elif item.get("sha256") != expected_hashes.get(name):
                errors.append(f"receipt file_data_flush_evidence.sha256 does not match top-level hash for {name}")
            if item.get("mechanism") != FLUSH_MECHANISM:
                errors.append(f"receipt file_data_flush_evidence.mechanism invalid for {name}")

    if receipt.get("namespace_durability") != NAMESPACE_DURABILITY:
        errors.append("receipt namespace_durability must be UNPROVEN")
    if receipt.get("namespace_durability_state") != NAMESPACE_DURABILITY_STATE:
        errors.append("receipt namespace_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    if receipt.get("receipt_directory_durability") != NAMESPACE_DURABILITY:
        errors.append("receipt receipt_directory_durability must be UNPROVEN")
    if receipt.get("receipt_directory_durability_state") != NAMESPACE_DURABILITY_STATE:
        errors.append("receipt receipt_directory_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    if not isinstance(receipt.get("namespace_durability_statement"), str) or not receipt.get(
        "namespace_durability_statement"
    ):
        errors.append("receipt namespace_durability_statement invalid")
    if _FORBIDDEN_DURABLE_STATE in json.dumps(receipt, sort_keys=True):
        errors.append("receipt must not declare a durable-publication state")
    return errors


def _receipt_binding_errors(receipt: dict[str, Any], snapshot_id: str, component: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if receipt.get("snapshot_id") != snapshot_id:
        errors.append("receipt snapshot_id does not match component")
    if receipt.get("logical_snapshot_id") != component.get("logical_snapshot_id"):
        errors.append("receipt logical_snapshot_id does not match component")
    if receipt.get("component_location") != f"components/database/{snapshot_id}":
        errors.append("receipt component_location does not match expected path")
    if receipt.get("snapshot_sha256") != component.get("snapshot_sha256"):
        errors.append("receipt snapshot hash does not match component")
    if receipt.get("component_json_sha256") != component.get("component_sha256"):
        errors.append("receipt component.json hash does not match component")
    if receipt.get("checksums_sha256") != component.get("checksums_sha256"):
        errors.append("receipt checksums hash does not match component")
    if receipt.get("content_valid") is not True:
        errors.append("receipt content_valid is not true")
    evidence = receipt.get("file_data_flush_evidence")
    expected_keys = set(AUTHORITATIVE_FILES)
    if not isinstance(evidence, dict) or not expected_keys.issubset(set(evidence)):
        errors.append("receipt file_data_flush_evidence does not cover all three authoritative files")
    else:
        extra = set(evidence) - expected_keys
        if extra:
            errors.append(f"receipt file_data_flush_evidence has unexpected entries: {sorted(extra)}")
        expected_hashes = {
            SNAPSHOT_FILE: component.get("snapshot_sha256"),
            COMPONENT_FILE: component.get("component_sha256"),
            CHECKSUM_FILE: component.get("checksums_sha256"),
        }
        for name in AUTHORITATIVE_FILES:
            item = evidence.get(name)
            if not isinstance(item, dict) or item.get("flushed") is not True:
                errors.append(f"receipt file_data_flush_evidence invalid for {name}")
                continue
            if item.get("sha256") != expected_hashes.get(name):
                errors.append(f"receipt file_data_flush_evidence hash mismatch for {name}")
    if receipt.get("namespace_durability_state") not in (None, NAMESPACE_DURABILITY_STATE):
        errors.append("receipt namespace_durability_state must be NAMESPACE_DURABILITY_UNPROVEN")
    return errors


def _receipt_status(
    root: Path,
    snapshot_id: str,
    component_verification: dict[str, Any] | None = None,
) -> dict[str, Any]:
    paths = component_paths(root)
    path = paths["receipts"] / f"{snapshot_id}.json"
    namespace_errors = _namespace_errors(root, ("receipts",))
    if namespace_errors:
        return {
            "status": "malformed",
            "receipt_path": str(path),
            "receipt": None,
            "errors": list(namespace_errors),
        }
    receipt, status, errors = _parse_receipt(path)
    if status != "parsed":
        return {"status": status, "receipt_path": str(path), "receipt": None, "errors": errors}
    semantic = _receipt_semantic_errors(receipt)
    if component_verification is not None:
        binding = _receipt_binding_errors(receipt, snapshot_id, component_verification)
        if receipt.get("publication_operation_result") == "FAILED":
            binding.append("receipt reports publication failure but component is visible")
        if binding or semantic:
            return {
                "status": "conflict", "receipt_path": str(path), "receipt": receipt,
                "errors": binding + semantic,
            }
    else:
        if receipt.get("snapshot_id") != snapshot_id:
            semantic = semantic + ["receipt snapshot_id does not match canonical receipt filename"]
        if semantic:
            return {
                "status": "conflict", "receipt_path": str(path), "receipt": receipt,
                "errors": semantic,
            }
    return {"status": "valid", "receipt_path": str(path), "receipt": receipt, "errors": []}


def _publication_operation_state(operation_result: str) -> str:
    if operation_result == "SUCCEEDED":
        return "PUBLICATION_OPERATION_SUCCEEDED"
    if operation_result == "FAILED":
        return "PUBLICATION_OPERATION_REPORTED_FAILED"
    return "PUBLICATION_OPERATION_OUTCOME_UNKNOWN"


def _build_receipt(
    *,
    receipt_id: str,
    attempt_id: str | None,
    snapshot_id: str,
    logical_snapshot_id: str,
    component_verification: dict[str, Any],
    operation_result: str,
    evidence_state: str,
    now_utc_value: str,
    origin: str,
    publisher_now: str | None = None,
    operation_type: str = "same_volume_directory_rename",
) -> dict[str, Any]:
    return {
        "format_version": RECEIPT_FORMAT_VERSION,
        "receipt_id": receipt_id,
        "receipt_origin": origin,
        "snapshot_id": snapshot_id,
        "logical_snapshot_id": logical_snapshot_id,
        "artifact_type": ARTIFACT_TYPE,
        "component_location": f"components/database/{snapshot_id}",
        "component_json_sha256": component_verification["component_sha256"],
        "checksums_sha256": component_verification["checksums_sha256"],
        "snapshot_sha256": component_verification["snapshot_sha256"],
        "publication_attempt_id": attempt_id,
        "publication_operation_result": operation_result,
        "publication_operation_state": _publication_operation_state(operation_result),
        "publication_evidence_state": evidence_state,
        "publication_operation": {
            "type": operation_type,
            "result": operation_result,
            "completed_utc": publisher_now,
            "write_through_requested": False,
        },
        "timestamps": {
            "recorded_utc": now_utc_value,
            "published_utc": publisher_now,
        },
        "publisher": {"name": APP_NAME, "version": __version__},
        "verification_result": {
            "result": CONTENT_VALID_STATE,
            "content_valid": True,
            "sqlite_integrity_check": component_verification["snapshot_verification"]["integrity_check"],
            "sqlite_foreign_key_check": component_verification["snapshot_verification"]["foreign_key_check"],
            "snapshot_self_contained": component_verification["snapshot_verification"]["self_contained"],
        },
        "file_data_flush_state": FILE_DATA_FLUSH_STATE,
        "file_data_flush_evidence": {
            SNAPSHOT_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["snapshot_sha256"], "mechanism": FLUSH_MECHANISM,
            },
            COMPONENT_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["component_sha256"], "mechanism": FLUSH_MECHANISM,
            },
            CHECKSUM_FILE: {
                "flushed": True, "flushed_utc": now_utc_value,
                "sha256": component_verification["checksums_sha256"], "mechanism": FLUSH_MECHANISM,
            },
        },
        "content_valid": True,
        "content_state": CONTENT_VALID_STATE,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
        "namespace_durability_statement": (
            "Windows application-level directory-entry durability is not established by the "
            "currently documented mechanisms. File-data flush success and a successful rename "
            "are not proof of namespace persistence after power loss."
        ),
        "receipt_directory_durability": NAMESPACE_DURABILITY,
        "receipt_directory_durability_state": NAMESPACE_DURABILITY_STATE,
    }


def _write_receipt_no_overwrite(root: Path, receipt: dict[str, Any]) -> Path:
    namespace_errors = _namespace_errors(root, ("receipts",))
    if namespace_errors:
        raise ComponentError("unsafe receipt namespace: " + "; ".join(namespace_errors))
    paths = component_paths(root)
    receipts_dir = paths["receipts"]
    receipts_dir.mkdir(parents=True, exist_ok=True)
    snapshot_id = _validate_id(receipt["snapshot_id"], "snapshot_id")
    canonical = receipts_dir / f"{snapshot_id}.json"
    if _lexists(canonical):
        raise ComponentError(f"receipt already exists: {canonical}")
    data = _json_bytes(receipt)
    tmp = receipts_dir / f".tmp-{snapshot_id}-{uuid.uuid4().hex[:12]}.json"
    try:
        _write_flushed(tmp, data)
        if _sha256_file(tmp) != _sha256_bytes(data):
            raise ComponentError("receipt temporary file failed hash verification")
        _atomic_move_no_replace(tmp, canonical, "file")
    except Exception:
        if _lexists(tmp) and not _is_link(tmp):
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return canonical


def publish_database_component(
    root: Path,
    source_db: Path,
    *,
    snapshot_id: str | None = None,
    logical_snapshot_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create and publish one standalone database-only component."""
    root = Path(root)
    source_db = Path(source_db)
    snapshot_id = _validate_id(snapshot_id or _new_id("snap"), "snapshot_id")
    logical_snapshot_id = _validate_id(logical_snapshot_id or _new_id("logical"), "logical_snapshot_id")
    _ensure_source_allowed(root, source_db)
    namespace_errors = _namespace_errors(root, ("base", "database", "receipts", "locks"))
    if namespace_errors:
        raise ComponentError("unsafe component namespace: " + "; ".join(namespace_errors))
    if not _atomic_no_replace_supported():
        raise ComponentError(
            "atomic no-replace component/receipt publication is not supported on this platform; "
            "refusing to publish"
        )
    paths = component_paths(root)
    database_dir = paths["database"]
    receipts_dir = paths["receipts"]
    final_dir = database_dir / snapshot_id
    canonical_receipt = receipts_dir / f"{snapshot_id}.json"
    lock_path = paths["locks"] / f"{snapshot_id}.lock"
    logical_lock_path = paths["locks"] / f"logical-{logical_snapshot_id}.lock"
    publish_global_lock_path = paths["locks"] / "publish-global.lock"

    with (
        _ComponentLock(publish_global_lock_path),
        _ComponentLock(lock_path),
        _ComponentLock(logical_lock_path),
    ):
        # Preflight both final destinations before staging or Online Backup API.
        if _lexists(final_dir):
            raise ComponentError(f"component target already exists: {final_dir}")
        if _lexists(canonical_receipt):
            raise ComponentError(
                f"receipt target already exists for snapshot_id {snapshot_id!r}: {canonical_receipt}"
            )
        inventory = _existing_logical_bindings(root)
        if not inventory["complete"]:
            raise ComponentError(
                "identity inventory is incomplete; refusing new publication until existing "
                "component/receipt evidence is resolved: " + "; ".join(inventory["errors"])
            )
        existing_sources = [
            item["source"] for item in inventory["bindings"]
            if item["logical_snapshot_id"] == logical_snapshot_id
        ]
        if existing_sources:
            raise ComponentError(
                f"logical_snapshot_id {logical_snapshot_id!r} already exists in identity inventory "
                f"({', '.join(existing_sources)}); every new capture requires a fresh "
                "logical_snapshot_id"
            )
        database_dir.mkdir(parents=True, exist_ok=True)
        staging = database_dir / f".staging-{snapshot_id}-{uuid.uuid4().hex[:12]}"
        try:
            staging.mkdir(parents=False, exist_ok=False)
        except OSError as exc:
            raise ComponentError(f"cannot create private staging: {exc}") from exc
        staging_owned = True
        try:
            snapshot_path = staging / SNAPSHOT_FILE
            started_utc, completed_utc = _create_snapshot(source_db, snapshot_path, root=root)
            verification = verify_snapshot(snapshot_path)
            if not verification["ok"]:
                raise ComponentError("snapshot verification failed: " + "; ".join(verification["errors"]))
            snapshot_hash = _sha256_file(snapshot_path)
            snapshot_size = os.lstat(os.fspath(snapshot_path)).st_size
            inventory = _existing_logical_bindings(root, ignore_active_staging=staging.name)
            if not inventory["complete"]:
                raise ComponentError(
                    "identity inventory became incomplete during capture; refusing publication: "
                    + "; ".join(inventory["errors"])
                )
            if any(
                item["logical_snapshot_id"] == logical_snapshot_id
                for item in inventory["bindings"]
            ):
                raise ComponentError(
                    f"logical_snapshot_id {logical_snapshot_id!r} was bound concurrently; "
                    "every new capture requires a fresh logical_snapshot_id"
                )
            metadata = _component_metadata(
                snapshot_id=snapshot_id,
                logical_snapshot_id=logical_snapshot_id,
                source_path=source_db,
                snapshot_size=snapshot_size,
                snapshot_sha256=snapshot_hash,
                started_utc=started_utc,
                completed_utc=completed_utc,
                verified_utc=_utc(now),
                verification=verification,
            )
            _write_flushed(staging / COMPONENT_FILE, _json_bytes(metadata))
            _write_flushed(staging / CHECKSUM_FILE, _checksum_bytes(staging))
            staged_check = verify_component(
                staging, expected_snapshot_id=snapshot_id, expected_logical_snapshot_id=logical_snapshot_id,
            )
            if not staged_check["ok"]:
                raise ComponentError("staged component verification failed: " + "; ".join(staged_check["errors"]))
            attempt_id = _new_id("attempt")
            publication_utc = _utc(now)
            try:
                # Same-volume atomic no-replace move; staging and final are siblings.
                _atomic_move_no_replace(staging, final_dir, "directory")
            except OSError as exc:
                failure_receipt_path: str | None = None
                try:
                    failure_receipt = _build_receipt(
                        receipt_id=_new_id("receipt"),
                        attempt_id=attempt_id,
                        snapshot_id=snapshot_id,
                        logical_snapshot_id=logical_snapshot_id,
                        component_verification=staged_check,
                        operation_result="FAILED",
                        evidence_state="PUBLICATION_OUTCOME_RECORDED",
                        now_utc_value=_utc(now),
                        origin="PUBLICATION",
                        publisher_now=publication_utc,
                    )
                    failure_receipt_path = str(_write_receipt_no_overwrite(root, failure_receipt))
                except Exception:
                    failure_receipt_path = None
                publication_error = PublicationError(f"publication rename failed: {exc}")
                publication_error.receipt_path = failure_receipt_path
                raise publication_error from exc
            staging_owned = False
            final_check = verify_component(final_dir, expected_snapshot_id=snapshot_id)
            if not final_check["ok"]:
                # Do not delete or modify the now-visible generation.
                return {
                    "snapshot_id": snapshot_id,
                    "logical_snapshot_id": logical_snapshot_id,
                    "component_path": str(final_dir),
                    "receipt_path": None,
                    "content_valid": False,
                    "content_state": "CONTENT_INVALID",
                    "errors": final_check["errors"],
                    "file_data_flush_evidence_recorded": True,
                    "file_data_flush_state": FILE_DATA_FLUSH_STATE,
                    "publication_operation_result": "SUCCEEDED",
                    "publication_operation_state": "PUBLICATION_OPERATION_SUCCEEDED",
                    "namespace_durability": NAMESPACE_DURABILITY,
                    "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                    "publication_evidence_state": "ATTEMPT_RECORDED_OUTCOME_UNKNOWN",
                    "generation_visibility": "GENERATION_VISIBLE",
                    "receipt_status": "NOT_CREATED_CONTENT_INVALID",
                }
            receipt = _build_receipt(
                receipt_id=_new_id("receipt"),
                attempt_id=attempt_id,
                snapshot_id=snapshot_id,
                logical_snapshot_id=logical_snapshot_id,
                component_verification=final_check,
                operation_result="SUCCEEDED",
                evidence_state="PUBLICATION_OUTCOME_RECORDED",
                now_utc_value=_utc(now),
                origin="PUBLICATION",
                publisher_now=publication_utc,
            )
            try:
                receipt_path = _write_receipt_no_overwrite(root, receipt)
                receipt_status = "PUBLICATION_OUTCOME_RECORDED"
                evidence_state = "PUBLICATION_OUTCOME_RECORDED"
                result_receipt_path: str | None = str(receipt_path)
            except Exception as exc:  # visible component is retained
                receipt_status = f"RECEIPT_WRITE_FAILED: {type(exc).__name__}: {exc}"
                evidence_state = "ATTEMPT_RECORDED_OUTCOME_UNKNOWN"
                result_receipt_path = None
            return {
                "snapshot_id": snapshot_id,
                "logical_snapshot_id": logical_snapshot_id,
                "component_path": str(final_dir),
                "receipt_path": result_receipt_path,
                "content_valid": True,
                "content_state": CONTENT_VALID_STATE,
                "file_data_flush_evidence_recorded": True,
                "file_data_flush_state": FILE_DATA_FLUSH_STATE,
                "publication_operation_result": "SUCCEEDED",
                "publication_operation_state": "PUBLICATION_OPERATION_SUCCEEDED",
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "publication_evidence_state": evidence_state,
                "generation_visibility": "GENERATION_VISIBLE",
                "generation_visibility_state": "GENERATION_VISIBLE",
                "receipt_status": receipt_status,
                "receipt_error": None if result_receipt_path else receipt_status,
            }
        except Exception:
            if staging_owned and staging.exists():
                # Only this job's private, unpublished staging is disposable.
                import shutil
                shutil.rmtree(staging, ignore_errors=True)
            raise


def recover_component(root: Path, snapshot_id: str) -> dict[str, Any]:
    """Conservative receipt recovery without changing the immutable component."""
    root = Path(root)
    snapshot_id = _validate_id(snapshot_id, "snapshot_id")
    namespace_errors = _namespace_errors(root, ("base", "database", "receipts", "locks"))
    if namespace_errors:
        return {
            "snapshot_id": snapshot_id,
            "content_valid": False,
            "errors": list(namespace_errors),
            "receipt_status": "UNSAFE_NAMESPACE",
            "namespace_durability": NAMESPACE_DURABILITY,
        }
    paths = component_paths(root)
    component_dir = paths["database"] / snapshot_id
    lock_path = paths["locks"] / f"{snapshot_id}.lock"
    with _ComponentLock(lock_path):
        verification = verify_component(component_dir, expected_snapshot_id=snapshot_id)
        if not verification["ok"]:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": False,
                "errors": verification["errors"],
                "receipt_status": "COMPONENT_INVALID",
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        receipt_info = _receipt_status(root, snapshot_id, verification)
        status = receipt_info["status"]
        if status in ("malformed", "conflict"):
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "RECEIPT_MALFORMED" if status == "malformed" else "RECEIPT_CONFLICT",
                "errors": receipt_info["errors"],
                "receipt_preserved": True,
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        if status == "valid":
            receipt_path = Path(receipt_info["receipt_path"])
            before_hash = _sha256_file(receipt_path)
            try:
                flush_file_data(receipt_path)
            except OSError as exc:
                return {
                    "snapshot_id": snapshot_id,
                    "content_valid": True,
                    "receipt_status": "RECEIPT_FILE_FLUSH_FAILED",
                    "errors": [str(exc)],
                    "namespace_durability": NAMESPACE_DURABILITY,
                }
            if _sha256_file(receipt_path) != before_hash:
                return {
                    "snapshot_id": snapshot_id,
                    "content_valid": True,
                    "receipt_status": "RECEIPT_CHANGED_DURING_FLUSH",
                    "namespace_durability": NAMESPACE_DURABILITY,
                }
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "VALID_EXISTING_RECEIPT",
                "receipt_file_flushed": True,
                "receipt_directory_durability": NAMESPACE_DURABILITY,
                "namespace_durability": NAMESPACE_DURABILITY,
                "publication_evidence_state": receipt_info["receipt"].get("publication_evidence_state"),
            }
        # Absent receipt: fully validate, reflush all three files, verify unchanged, then create.
        before = {
            SNAPSHOT_FILE: _sha256_file(component_dir / SNAPSHOT_FILE),
            COMPONENT_FILE: _sha256_file(component_dir / COMPONENT_FILE),
            CHECKSUM_FILE: _sha256_file(component_dir / CHECKSUM_FILE),
        }
        try:
            for name in AUTHORITATIVE_FILES:
                flush_file_data(component_dir / name)
        except OSError as exc:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "FILE_DATA_FLUSH_FAILED",
                "errors": [str(exc)],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        after = {name: _sha256_file(component_dir / name) for name in AUTHORITATIVE_FILES}
        if after != before:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": "COMPONENT_CHANGED_DURING_FLUSH",
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        recheck = verify_component(component_dir, expected_snapshot_id=snapshot_id)
        if not recheck["ok"]:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": False,
                "receipt_status": "COMPONENT_INVALID_AFTER_FLUSH",
                "errors": recheck["errors"],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        receipt = _build_receipt(
            receipt_id=_new_id("receipt"),
            attempt_id=None,
            snapshot_id=snapshot_id,
            logical_snapshot_id=recheck["logical_snapshot_id"],
            component_verification=recheck,
            operation_result="UNKNOWN",
            evidence_state="NO_ATTEMPT_RECORD_SURVIVES",
            now_utc_value=_utc(None),
            origin="RECOVERY_RECREATION",
            operation_type="no_publication_operation_observed_receipt_recovery",
        )
        try:
            receipt_path = _write_receipt_no_overwrite(root, receipt)
        except Exception as exc:
            return {
                "snapshot_id": snapshot_id,
                "content_valid": True,
                "receipt_status": f"RECEIPT_CREATION_FAILED: {type(exc).__name__}: {exc}",
                "errors": [str(exc)],
                "namespace_durability": NAMESPACE_DURABILITY,
            }
        return {
            "snapshot_id": snapshot_id,
            "content_valid": True,
            "receipt_status": "RECEIPT_RECREATED",
            "receipt_path": str(receipt_path),
            "receipt_origin": "RECOVERY_RECREATION",
            "file_data_flush_evidence_recorded": True,
            "publication_evidence_state": "NO_ATTEMPT_RECORD_SURVIVES",
            "namespace_durability": NAMESPACE_DURABILITY,
        }


def startup_scan(root: Path) -> dict[str, Any]:
    """Read-only scan of visible components, receipts and abandoned staging.

    The scan never follows symlinks/junctions, never deletes or repairs
    evidence, and reports incomplete identity inventory explicitly.
    """
    root = Path(root)
    paths = component_paths(root)
    database_dir = paths["database"]
    receipts_dir = paths["receipts"]
    components: list[dict[str, Any]] = []
    staging: list[dict[str, Any]] = []
    absent: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    seen_component_ids: set[str] = set()
    namespace_errors = _namespace_errors(root, ("base", "database", "receipts", "locks"))

    base_error = _path_namespace_error(paths["base"], "components")
    if base_error is not None:
        db_namespace_error = base_error
        receipts_namespace_error = base_error
        db_safe = False
        receipts_safe = False
    else:
        db_namespace_error = _path_namespace_error(database_dir, "components/database")
        receipts_namespace_error = _path_namespace_error(receipts_dir, "components/receipts")
        db_safe = db_namespace_error is None
        receipts_safe = receipts_namespace_error is None

    if db_safe and _lexists(database_dir):
        try:
            database_children = sorted(database_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            namespace_errors.append(f"cannot list components/database: {exc}")
            database_children = []
        for child in database_children:
            if child.name.startswith(".staging-"):
                staging.append({
                    "name": child.name, "path": str(child),
                    "classification": "INCOMPLETE_STAGING", "accepted_as_backup": False,
                    "is_symlink": _is_link(child),
                })
                continue
            if child.name.startswith("."):
                continue
            mode = _lstat_mode(child)
            if mode is None:
                continue
            snapshot_id = child.name
            if _is_link(child):
                seen_component_ids.add(snapshot_id)
                components.append({
                    "snapshot_id": snapshot_id,
                    "logical_snapshot_id": None,
                    "snapshot_sha256": None,
                    "component_path": str(child),
                    "generation_visibility": "GENERATION_SYMLINK_REJECTED",
                    "generation_visibility_state": "GENERATION_SYMLINK_REJECTED",
                    "content_valid": False,
                    "content_state": "CONTENT_INVALID",
                    "errors": ["component directory is a symlink; refusing to follow"],
                    "namespace_durability": NAMESPACE_DURABILITY,
                    "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                    "receipt_status": "NOT_INSPECTED_COMPONENT_SYMLINK",
                    "restore_verified": False,
                    "state": "COMPONENT_SYMLINK_REJECTED",
                    "publication_history": "UNKNOWN_PUBLICATION_HISTORY",
                })
                continue
            if not stat.S_ISDIR(mode):
                seen_component_ids.add(snapshot_id)
                components.append({
                    "snapshot_id": snapshot_id,
                    "logical_snapshot_id": None,
                    "snapshot_sha256": None,
                    "component_path": str(child),
                    "generation_visibility": "GENERATION_ENTRY_INVALID",
                    "generation_visibility_state": "GENERATION_ENTRY_INVALID",
                    "content_valid": False,
                    "content_state": "CONTENT_INVALID",
                    "errors": ["component entry is not a regular directory"],
                    "namespace_durability": NAMESPACE_DURABILITY,
                    "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                    "receipt_status": "NOT_INSPECTED_GENERATION_ENTRY_INVALID",
                    "restore_verified": False,
                    "state": "COMPONENT_ENTRY_INVALID",
                    "publication_history": "UNKNOWN_PUBLICATION_HISTORY",
                })
                continue
            seen_component_ids.add(snapshot_id)
            verification = verify_component(child, expected_snapshot_id=snapshot_id)
            if receipts_safe:
                receipt_info = _receipt_status(root, snapshot_id)
            else:
                receipt_info = {
                    "status": "UNSAFE_NAMESPACE",
                    "receipt_path": str(receipts_dir / f"{snapshot_id}.json"),
                    "receipt": None,
                    "errors": [receipts_namespace_error] if receipts_namespace_error else [],
                }
            entry: dict[str, Any] = {
                "snapshot_id": snapshot_id,
                "logical_snapshot_id": verification.get("logical_snapshot_id"),
                "snapshot_sha256": verification.get("snapshot_sha256"),
                "component_path": str(child),
                "generation_visibility": "GENERATION_VISIBLE",
                "generation_visibility_state": "GENERATION_VISIBLE",
                "content_valid": verification["ok"],
                "content_state": CONTENT_VALID_STATE if verification["ok"] else "CONTENT_INVALID",
                "errors": list(verification["errors"]),
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "receipt_status": receipt_info["status"],
                "restore_verified": False,
            }
            if not verification["ok"]:
                entry["state"] = "COMPONENT_INVALID"
                entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            else:
                entry["state"] = "RESTART_VISIBLE_CONTENT_VALIDATED"
                entry["file_data_flush_evidence_recorded"] = True
                entry["file_data_flush_state"] = FILE_DATA_FLUSH_STATE
                if receipt_info["status"] == "valid":
                    expected_binding = _receipt_binding_errors(
                        receipt_info["receipt"], snapshot_id, verification,
                    )
                    semantic_errors = _receipt_semantic_errors(receipt_info["receipt"])
                    if expected_binding or semantic_errors:
                        entry["receipt_status"] = "RECEIPT_CONFLICT"
                        entry["receipt_errors"] = expected_binding + semantic_errors
                        entry["state"] = "RECEIPT_CONFLICT"
                        entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                    else:
                        receipt = receipt_info["receipt"]
                        result = receipt.get("publication_operation_result")
                        evidence = receipt.get("publication_evidence_state")
                        entry["publication_evidence_state"] = evidence
                        entry["publication_operation_result"] = result
                        entry["publication_operation_state"] = _publication_operation_state(str(result))
                        if result == "FAILED":
                            entry["state"] = "PUBLICATION_EVIDENCE_CONFLICT"
                            entry["publication_evidence_conflict"] = True
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        elif result == "SUCCEEDED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        elif evidence == "ATTEMPT_RECORDED_OUTCOME_UNKNOWN":
                            entry["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                        else:
                            entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                elif receipt_info["status"] == "malformed":
                    entry["receipt_status"] = "RECEIPT_MALFORMED"
                    entry["state"] = "RECEIPT_MALFORMED"
                    entry["receipt_errors"] = receipt_info["errors"]
                    entry["publication_evidence_state"] = "NO_ATTEMPT_RECORD_SURVIVES"
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                elif receipt_info["status"] == "conflict":
                    entry["receipt_status"] = "RECEIPT_CONFLICT"
                    entry["state"] = "RECEIPT_CONFLICT"
                    entry["receipt_errors"] = receipt_info["errors"]
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                elif receipt_info["status"] == "UNSAFE_NAMESPACE":
                    entry["receipt_status"] = "UNSAFE_NAMESPACE"
                    entry["state"] = "RECEIPT_NAMESPACE_UNSAFE"
                    entry["receipt_errors"] = receipt_info["errors"]
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                else:
                    entry["receipt_status"] = "absent"
                    entry["publication_evidence_state"] = "NO_ATTEMPT_RECORD_SURVIVES"
                    entry["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            components.append(entry)

    if receipts_safe and _lexists(receipts_dir):
        try:
            receipt_children = sorted(receipts_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            namespace_errors.append(f"cannot list components/receipts: {exc}")
            receipt_children = []
        for child in receipt_children:
            if child.name.startswith(".tmp-"):
                staging.append({
                    "name": child.name, "path": str(child),
                    "classification": "INCOMPLETE_RECEIPT_TMP", "accepted_as_backup": False,
                    "is_symlink": _is_link(child),
                })
                continue
            if child.name.startswith(".") or not child.name.endswith(".json"):
                continue
            snapshot_id = child.name[:-5]
            if snapshot_id in seen_component_ids:
                continue
            receipt, status, errors = _parse_receipt(child)
            item: dict[str, Any] = {
                "snapshot_id": snapshot_id,
                "receipt_path": str(child),
                "receipt_parse_status": status,
                "errors": list(errors),
                "generation_visibility": "NO_VISIBLE_GENERATION",
                "generation_visibility_state": "NO_VISIBLE_GENERATION",
                "content_valid": False,
                "content_state": "NO_VISIBLE_GENERATION",
                "namespace_durability": NAMESPACE_DURABILITY,
                "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
                "restore_verified": False,
            }
            if status != "parsed" or receipt is None:
                item["receipt_status"] = "RECEIPT_MALFORMED"
                item["state"] = "RECEIPT_MALFORMED"
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                absent.append(item)
                continue
            semantic = _receipt_semantic_errors(receipt)
            if receipt.get("snapshot_id") != snapshot_id:
                semantic.append("receipt snapshot_id does not match canonical receipt filename")
            if semantic:
                item["receipt_parse_status"] = "conflict"
                item["receipt_status"] = "RECEIPT_CONFLICT"
                item["state"] = "RECEIPT_CONFLICT"
                item["errors"] = item["errors"] + semantic
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
                absent.append(item)
                continue
            item["receipt_status"] = "valid"
            item["logical_snapshot_id"] = receipt.get("logical_snapshot_id")
            item["snapshot_sha256"] = receipt.get("snapshot_sha256")
            evidence = receipt.get("publication_evidence_state")
            result = receipt.get("publication_operation_result")
            item["publication_evidence_state"] = evidence
            item["publication_operation_result"] = result
            item["publication_operation_state"] = _publication_operation_state(str(result))
            if result == "SUCCEEDED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                item["generation_visibility"] = "MISSING_EXPECTED_GENERATION"
                item["generation_visibility_state"] = "MISSING_EXPECTED_GENERATION"
                item["state"] = "MISSING_EXPECTED_GENERATION"
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
                missing.append(item)
            elif result == "FAILED" and evidence == "PUBLICATION_OUTCOME_RECORDED":
                item["state"] = PUBLICATION_FAILED_STATE
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
            elif evidence == "ATTEMPT_RECORDED_OUTCOME_UNKNOWN":
                item["state"] = "ATTEMPT_RECORDED_OUTCOME_UNKNOWN"
                item["publication_history"] = "PUBLICATION_HISTORY_ESTABLISHED"
            else:
                item["state"] = "NO_VISIBLE_GENERATION_PUBLICATION_HISTORY_UNKNOWN"
                item["publication_history"] = "UNKNOWN_PUBLICATION_HISTORY"
            absent.append(item)

    identity_inputs = [
        {"logical_snapshot_id": c.get("logical_snapshot_id"), "snapshot_sha256": c.get("snapshot_sha256")}
        for c in components if c.get("content_valid")
    ] + [
        {"logical_snapshot_id": m.get("logical_snapshot_id"), "snapshot_sha256": m.get("snapshot_sha256")}
        for m in absent if m.get("logical_snapshot_id") and m.get("snapshot_sha256")
    ]
    conflicts = validate_logical_snapshot_identity(identity_inputs)
    conflict_logical_ids: set[str] = set()
    grouped: dict[str, set[str]] = {}
    for entry in identity_inputs:
        logical_id = entry.get("logical_snapshot_id")
        digest = entry.get("snapshot_sha256")
        if isinstance(logical_id, str) and isinstance(digest, str):
            grouped.setdefault(logical_id, set()).add(digest)
    for logical_id, hashes in grouped.items():
        if len(hashes) > 1:
            conflict_logical_ids.add(logical_id)
    for collection in (components, absent):
        for entry in collection:
            if entry.get("logical_snapshot_id") in conflict_logical_ids:
                entry["logical_identity_conflict"] = True
                if entry.get("state") == "RESTART_VISIBLE_CONTENT_VALIDATED":
                    entry["state"] = "LOGICAL_IDENTITY_CONFLICT"

    inventory = _existing_logical_bindings(root)
    inventory_conflicts = list(inventory.get("conflicts", []))
    for conflict in inventory_conflicts:
        if conflict not in conflicts:
            conflicts.append(conflict)
    for collection in (components, absent):
        for entry in collection:
            if not inventory["complete"]:
                entry["identity_inventory_incomplete"] = True

    staging_by_name = {
        item["name"]: item for item in inventory.get("staging_entries", [])
    }
    for item in staging:
        if item.get("classification") != "INCOMPLETE_STAGING":
            continue
        info = staging_by_name.get(item["name"])
        if info is None:
            continue
        item["identity_state"] = info["state"]
        item["identity_errors"] = list(info["errors"])
        item["logical_snapshot_id"] = info.get("logical_snapshot_id")
        item["snapshot_sha256"] = info.get("snapshot_sha256")
        item["identity_reserved"] = info["state"] == "VALID_IDENTITY_RESERVED"

    receipt_tmp_by_name = {
        item["name"]: item for item in inventory.get("receipt_tmp_entries", [])
    }
    for item in staging:
        if item.get("classification") != "INCOMPLETE_RECEIPT_TMP":
            continue
        info = receipt_tmp_by_name.get(item["name"])
        if info is None:
            continue
        item["identity_state"] = info["state"]
        item["identity_errors"] = list(info["errors"])
        item["logical_snapshot_id"] = info.get("logical_snapshot_id")
        item["snapshot_sha256"] = info.get("snapshot_sha256")
        item["identity_reserved"] = info["state"] == "TEMP_RECEIPT_VALID_IDENTITY_RESERVED"
        item["temporary_receipt_identity_status"] = info["state"]
        item["temporary_receipt_identity_errors"] = list(info["errors"])
        item["temporary_receipt_identity_reserved"] = item["identity_reserved"]

    return {
        "components": components,
        "absent_generations": absent,
        "missing_expected_generations": missing,
        "abandoned_staging": staging,
        "logical_identity_conflicts": conflicts,
        "identity_inventory": inventory,
        "identity_inventory_complete": inventory["complete"],
        "identity_inventory_errors": inventory["errors"],
        "namespace_errors": namespace_errors,
        "namespace_durability": NAMESPACE_DURABILITY,
        "namespace_durability_state": NAMESPACE_DURABILITY_STATE,
        "restore_verified": False,
    }
