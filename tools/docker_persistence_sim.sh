#!/usr/bin/env sh
# CRITICAL 3B - simulated-archive Docker persistence verification (reproducible).
# Run from the project root with Docker available. Verifies inside containers
# (no host volume-path symlink assumptions) that a SIMULATED archive written to
# a named data volume survives --rm container recreation byte-for-byte.
set -e
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT"

IMG="gsi-step0a:0.1.0"
STAMP="$(date +%Y%m%d%H%M%S)"
DATA_VOL="gsi-step0a-data-$STAMP"
RUNTIME_VOL="gsi-step0a-runtime-$STAMP"
SAMPLE_DATE="2026-12-23"
ARCHIVE_DIR="/app/data/simulated/daily/$SAMPLE_DATE"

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

log "=== create named volumes ==="
docker volume create "$DATA_VOL" >/dev/null
docker volume create "$RUNTIME_VOL" >/dev/null

# Step 1: generate the SIMULATED store and archive onto the named volumes.
log "=== generate simulated store + archive onto data volume ==="
docker run --rm \
  -v "${RUNTIME_VOL}:/app/runtime" \
  -v "${DATA_VOL}:/app/data" \
  "$IMG" python run.py simulate \
    --minutes 300 \
    --seed 20261223 \
    --end 2026-12-23T21:00:00Z \
    --export

log "=== list data volume contents BEFORE recreation ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c '
  echo "/app/data contents:"
  ls -la /app/data
  echo "--- /app/data/simulated/daily ---"
  ls -la /app/data/simulated/daily
'

log "=== check exact archive date folder exists BEFORE recreation: $ARCHIVE_DIR ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "test -d '$ARCHIVE_DIR' && echo 'archive exists: $ARCHIVE_DIR'"

log "=== verify archive BEFORE recreation (container-side) ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "python tools/verify_archive.py '$ARCHIVE_DIR'"

BEFORE="$(docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c "
  sha256sum '$ARCHIVE_DIR/manifest.json' '$ARCHIVE_DIR/checksums.sha256'
")"
log "=== manifest/checksums sha256 BEFORE recreation ==="
printf '%s\n' "$BEFORE"

# Step 2: remove and recreate the container with the same volumes (simulates --rm recreation).
log "=== recreate container with same named volumes ==="
docker run --rm -v "${RUNTIME_VOL}:/app/runtime" -v "${DATA_VOL}:/app/data" "$IMG" sh -c "echo alive" >/dev/null

log "=== list data volume contents AFTER recreation ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c '
  echo "/app/data contents:"
  ls -la /app/data
  echo "--- /app/data/simulated/daily ---"
  ls -la /app/data/simulated/daily
'

log "=== check exact archive date folder exists AFTER recreation: $ARCHIVE_DIR ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "test -d '$ARCHIVE_DIR' && echo 'archive exists: $ARCHIVE_DIR'"

log "=== verify archive AFTER recreation (container-side) ==="
docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" \
  sh -c "python tools/verify_archive.py '$ARCHIVE_DIR'"

AFTER="$(docker run --rm -v "${DATA_VOL}:/app/data" "$IMG" sh -c "
  sha256sum '$ARCHIVE_DIR/manifest.json' '$ARCHIVE_DIR/checksums.sha256'
")"
log "=== manifest/checksums sha256 AFTER recreation ==="
printf '%s\n' "$AFTER"

log "=== compare manifest/checksum content before vs after ==="
[ "$BEFORE" = "$AFTER" ] || die "manifest/checksums content changed across container recreation"
log "IDENTICAL: manifest.json and checksums.sha256 hashes match before and after recreation"

# Step 3: image-exclusion check (local, non-destructive).
log "=== image-exclusion check ==="
docker run --rm "$IMG" sh -c '
  echo "data tree files in image:"
  find /app/data -maxdepth 3 -type f | sort
  echo "file count under /app/data/daily (0 required):"
  find /app/data/daily -type f | wc -l
  echo "file count under /app/data/simulated/daily (0 required):"
  find /app/data/simulated/daily -type f | wc -l
  echo "sample archive files (allowed):"
  find /app/data/sample -type f | sort
'

log "=== done ==="
