"""Rebuild manifest, package deliverables zip and write the external SHA-256 sidecar.

The archive contains exactly the manifest-listed deliverables plus the manifest
itself, under the `gold-step0a-research/` root prefix. Raw inputs and excluded
regenerable heavy intermediates are not included. The archive's own SHA-256 is
recorded in the adjacent `.sha256` file because embedding it would be circular.
"""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_manifest import MANIFEST_PATH, ROOT, build_manifest  # noqa: E402

ZIP_PATH = ROOT / "gold-step0a-research-deliverables.zip"
SIDECAR_PATH = ROOT / "gold-step0a-research-deliverables.sha256"
ZIP_PREFIX = "gold-step0a-research/"
MANIFEST_REL = "data-sources/historical-input-manifest.json"
CHUNK = 4 * 1024 * 1024


def sha256_size(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest().upper(), size


def collect_members(manifest: dict) -> list[str]:
    members = []
    for entries in manifest["deliverables"].values():
        for e in entries:
            members.append(e["path"])
    members.append(MANIFEST_REL)
    if len(set(members)) != len(members):
        raise SystemExit("duplicate member path in manifest")
    excluded = {e["path"] for e in manifest["excluded_intermediates"]}
    if set(members) & excluded:
        raise SystemExit(f"excluded intermediate listed as archive member: {set(members) & excluded}")
    return sorted(members)


def main() -> None:
    # Rebuild the manifest so sizes/hashes reflect the current on-disk files.
    manifest = build_manifest()
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8", newline="\n")
    m_sha, m_size = sha256_size(MANIFEST_PATH)
    print(f"manifest: {MANIFEST_REL} -> {m_size} bytes, SHA-256 {m_sha}")

    # Re-read exactly what will be embedded so the archive is byte-identical.
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    members = collect_members(manifest)

    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in members:
            path = ROOT / rel
            if not path.is_file():
                raise SystemExit(f"manifest deliverable missing on disk: {rel}")
            zf.write(path, ZIP_PREFIX + rel)

    z_sha, z_size = sha256_size(ZIP_PATH)
    SIDECAR_PATH.write_text(
        f"{z_sha}  {ZIP_PATH.name}\n"
        f"size_bytes {z_size}\n",
        encoding="utf-8", newline="\n",
    )
    print(f"archive:  {ZIP_PATH.name} -> {z_size} bytes, SHA-256 {z_sha}")
    print(f"members:  {len(members)}")
    print(f"sidecar:  {SIDECAR_PATH.name}")


if __name__ == "__main__":
    main()
