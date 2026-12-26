#!/usr/bin/env bash
# CRITICAL 3B - controlled LIVE-mode Docker persistence check (reproducible).
# Fetches one real cycle from the existing approved free Gold-API.com source via
# run.py collect into named volumes that start empty (never touches host data),
# verifies the resulting LIVE daily archive inside containers, recreates the
# container on the same volumes and proves manifest/checksum content is
# identical. Requires outbound network access to api.gold-api.com.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT"

IMG="gsi-step0a:0.1.0"
STAMP="$(date +%Y%m%d%H%M%S)"
DATA_VOL="gsi-step0a-live-data-$STAMP"
RUNTIME_VOL="gsi-step0a-live-runtime-$STAMP"
DAY=""

log() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "need $1"; }
need docker

cleanup() {
  log "--- cleanup ---"
  docker volume rm "$DATA_VOL" "$RUNTIME_VOL" >/dev/null 2>&1 || true
}
trap cleanup EXIT

log "=== build ==="
docker build -t "$IMG" . >/dev/null

log "=== create fresh named volumes (no pre-existing data) ==="
docker volume create "$DATA_VOL" >/dev/null
docker volume create "$RUNTIME_VOL" >/dev/null

log "=== collect one LIVE cycle from existing approved free Gold-API source ==="
docker run --rm \
  -v "${RUNTIME_VOL}:/app/runtime" \
  -v "${DATA_VOL}:/app/data" \
  "$IMG" python run.py collect --cycles 1 --json

log "=== live data volume contents BEFORE recreation ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c '
  echo "/app/data/daily:"; ls -la /app/data/daily
  echo "/app/runtime:"; ls -la /app/runtime
'

DAY="$(docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c '
  ls -1 /app/data/daily 2>/dev/null | grep -E "^[0-9]{4}-[0-9]{2}-[0-9]{2}$" | tail -n 1
')"
[ -n "$DAY" ] || die "no LIVE daily archive directory was written to the data volume"
ARCHIVE_DIR="/app/data/daily/$DAY"

log "=== exact LIVE archive date folder: $ARCHIVE_DIR ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "test -d '$ARCHIVE_DIR' && echo 'archive exists: $ARCHIVE_DIR'"

log "=== verify LIVE archive BEFORE recreation (container-side) ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "python tools/verify_archive.py '$ARCHIVE_DIR'"

BEFORE="$(docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c "
  sha256sum '$ARCHIVE_DIR/manifest.json' '$ARCHIVE_DIR/checksums.sha256'
")"
log "=== LIVE manifest/checksums sha256 BEFORE recreation ==="
printf '%s\n' "$BEFORE"

log "=== recreate container with same named volumes ==="
docker run --rm -v "${RUNTIME_VOL}:/app/runtime" -v "${DATA_VOL}:/app/data" \
  "$IMG" python run.py status --json >/dev/null

log "=== live data volume contents AFTER recreation ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c '
  echo "/app/data/daily:"; ls -la /app/data/daily
  echo "/app/runtime:"; ls -la /app/runtime
'

log "=== check same LIVE archive date folder exists AFTER recreation: $ARCHIVE_DIR ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "test -d '$ARCHIVE_DIR' && echo 'archive exists: $ARCHIVE_DIR'"

log "=== verify LIVE archive AFTER recreation (container-side) ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "python tools/verify_archive.py '$ARCHIVE_DIR'"

AFTER="$(docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c "
  sha256sum '$ARCHIVE_DIR/manifest.json' '$ARCHIVE_DIR/checksums.sha256'
")"
log "=== LIVE manifest/checksums sha256 AFTER recreation ==="
printf '%s\n' "$AFTER"

log "=== compare manifest/checksum content before vs after ==="
[ "$BEFORE" = "$AFTER" ] || die "LIVE manifest/checksums content changed across container recreation"
log "IDENTICAL: LIVE manifest.json and checksums.sha256 hashes match before and after recreation"

log "=== done ==="
