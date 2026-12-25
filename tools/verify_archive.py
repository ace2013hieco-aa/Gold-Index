"""Verify any daily archive folder (including the committed sample archive).

Usage:
  python tools/verify_archive.py data/sample/daily/2026-12-23 [--date 2026-12-23] [--json]

Checks required files, manifest schema, file sizes, SHA-256 checksums, JSONL
parsing, record counts and lifecycle status. Exit code 0 when valid, 1 when the
archive is damaged or inconsistent, 2 for usage errors.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gsi import archive  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a permanent daily archive folder")
    parser.add_argument("path", help="archive day folder, e.g. data/sample/daily/2026-12-23")
    parser.add_argument("--date", default=None, help="expected UTC archive date (default: folder name)")
    parser.add_argument(
        "--mode",
        default=None,
        choices=("live", "simulated"),
        help="expected archive mode (rejects wrong-mode folders)",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    day_dir = Path(args.path)
    expected = args.date or day_dir.name
    if not day_dir.is_dir():
        print(f"error: archive folder not found: {day_dir}", file=sys.stderr)
        return 2
    try:
        archive.validate_date(expected)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = archive.verify_archive(day_dir, expected_date=expected, expected_mode=args.mode)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{day_dir} ({expected})")
        print(f"  ok={result['ok']} lifecycle={result['lifecycle_status']} errors={len(result['errors'])}")
        if result.get("manifest"):
            m = result["manifest"]
            print(
                f"  mode={m.get('mode')} app={m.get('application_version')} "
                f"schema_version={m.get('database_schema_version')} records={m.get('record_counts')}"
            )
            hashes = m.get("model_config_hashes") or {}
            for config_id, values in hashes.items():
                digest_list = values if isinstance(values, list) else [values]
                for digest in digest_list:
                    print(f"  config {config_id} sha256={digest}")
        for err in result["errors"]:
            print(f"  ERROR: {err}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
