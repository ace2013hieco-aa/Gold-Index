#!/usr/bin/env sh
# CRITICAL 3B — simulated-archive Docker persistence verification (reproducible).
# Run from the project root. Uses the shared Dockerfile machine.
set -e
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT"

IMG="gsi-step0a:0.1.0"
DATA_VOL="gsi-step0a-data-$(date +%Y%m%d%H%M%S)"
RUNTIME_VOL="gsi-step0a-runtime-$(date +%Y%m%d%H%M%S)"
SAMPLE_DATE="2026-12-23"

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

# Step 1: generate the simulated store and archive onto the named volumes.
log "=== generate simulated store + archive onto data volume ==="
docker run --rm \
  -v "${RUNTIME_VOL}:/app/runtime" \
  -v "${DATA_VOL}:/app/data" \
  "$IMG" python run.py simulate \
    --minutes 300 \
    --seed 20261223 \
    --end 2026-12-23T21:00:00Z \
    --export

# Step 2: read the volume's host mountpoint, then mount it again so a local tool
# can verify it. This keeps the verify path identical to the local machine path.
HOST_DATA="$(docker volume inspect -f '{{.Mountpoint}}' "$DATA_VOL")"
mkdir -p tools 2>/dev/null || true
ln -sf "$HOST_DATA" tools/.docker_volume_data
SYMLINK="tools/.docker_volume_data"

log "=== archive on volume BEFORE recreation ==="
ls -la "${SYMLINK}/daily/${SAMPLE_DATE}" || true

log "=== verify archive BEFORE recreation ==="
python tools/verify_archive.py "${SYMLINK}/daily/${SAMPLE_DATE}"

# Step 3: remove and recreate the container with the same volumes (simulates --rm recreation).
log "=== remove throwaway container (same pattern as --rm recreation) ==="
docker run --rm -v "${RUNTIME_VOL}:/app/runtime" -v "${DATA_VOL}:/app/data" "$IMG" sh -c "echo alive" >/dev/null

log "=== archive on volume AFTER recreation ==="
ls -la "${SYMLINK}/daily/${SAMPLE_DATE}" || true

log "=== verify archive AFTER recreation ==="
python tools/verify_archive.py "${SYMLINK}/daily/${SAMPLE_DATE}"

# Step 4: image-exclusion check (local, non-destructive).
log "=== image-exclusion check ==="
docker run --rm "$IMG" sh -c '
  echo "data tree in image:"
  ls -la /app/data
  echo "daily/ in image (must be empty):"
  ls -la /app/data/daily
  echo "simulated/daily/ in image (must be empty):"
  ls -la /app/data/simulated/daily
  echo "sample/ in image (allowed):"
  ls -la /app/data/sample
'

log "=== done ==="
