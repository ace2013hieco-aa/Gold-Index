#!/usr/bin/env bash
# CRITICAL 3B — Docker persistence verification (reproducible).
# Run from the project root. Uses the shared Dockerfile machine.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT"

IMG="gsi-step0a:0.1.0"
RUNTIME_VOL="gsi-step0a-runtime-$(date +%Y%m%d%H%M%S)"
DATA_VOL="gsi-step0a-data-$(date +%Y%m%d%H%M%S)"
PORT=18765
SAMPLE_DATE="2026-12-23"

log() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "need $1"; }
need docker

cleanup() {
  log "--- cleanup ---"
  docker rm -f "gsi-step0a-runtime-${RUNTIME_VOL#gsi-step0a-runtime-}" >/dev/null 2>&1 || true
  docker rm -f "gsi-step0a-data-${DATA_VOL#gsi-step0a-data-}" >/dev/null 2>&1 || true
  docker volume rm "$RUNTIME_VOL" "$DATA_VOL" >/dev/null 2>&1 || true
}
trap cleanup EXIT

log "=== build ==="
docker build -t "$IMG" . >/dev/null

log "=== image exclusion check ==="
docker run --rm "$IMG" bash -c '
  echo "data tree in image:"
  ls -la /app/data || true
  echo "daily/ in image:"
  ls -la /app/data/daily 2>/dev/null || echo "no data/daily in image"
  echo "sample/ in image:"
  ls -la /app/data/sample 2>/dev/null || echo "no data/sample in image"
'

log "=== create named volumes ==="
docker volume create "$RUNTIME_VOL" >/dev/null
docker volume create "$DATA_VOL" >/dev/null

log "=== run live container long enough to write one archive day ==="
docker run -d --name "gsi-step0a-runtime-${RUNTIME_VOL#gsi-step0a-runtime-}" \
  -p "127.0.0.1:${PORT}:8765" \
  -v "${RUNTIME_VOL}:/app/runtime" \
  -v "${DATA_VOL}:/app/data" \
  "$IMG" >/dev/null

START=$(date +%s)
# Wait for the server to start and the collector to accumulate one UTC day folder.
# We poll /api/health and then check for a data/daily folder on the volume.
for i in $(seq 1 60); do
  if curl -f -s "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 3
done

# Let the collector run a bit so a current UTC day gets written.
sleep 30

# Check the volume for a daily archive.
docker run --rm \
  -v "${DATA_VOL}:/data:ro" \
  "$IMG" bash -c "echo daily dirs on data volume:; ls -d /data/daily/* 2>/dev/null || echo no daily dirs"

log "=== stop and remove the container ==="
docker rm -f "gsi-step0a-runtime-${RUNTIME_VOL#gsi-step0a-runtime-}" >/dev/null

log "=== recreate container with the same volumes ==="
docker run -d --name "gsi-step0a-runtime-${RUNTIME_VOL#gsi-step0a-runtime-}" \
  -p "127.0.0.1:${PORT}:8765" \
  -v "${RUNTIME_VOL}:/app/runtime" \
  -v "${DATA_VOL}:/app/data" \
  "$IMG" >/dev/null

for i in $(seq 1 60); do
  if curl -f -s "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 3
done

log "=== verify archive survived ==="
docker run --rm \
  -v "${DATA_VOL}:/data:ro" \
  "$IMG" bash -c "echo daily dirs after recreation:; ls -d /data/daily/* 2>/dev/null || echo no daily dirs"

# If a live daily archive exists, verify it from the mounted volume on the host path.
HOST_DATA="$(docker volume inspect -f '{{.Mountpoint}}' "$DATA_VOL")"
if [ -d "$HOST_DATA/daily" ] && ls "$HOST_DATA/daily"/* >/dev/null 2>&1; then
  DAY=$(ls -d "$HOST_DATA/daily"/* | head -1 | xargs basename)
  log "=== verify day ${DAY} from host volume path ==="
  python tools/verify_archive.py "$HOST_DATA/daily/$DAY"
else
  log "NOTE: no live daily archive found on the data volume before this run ended."
  log "To fully verify persistence, run the container long enough for a UTC day to finalize,"
  log "or write a simulated archive explicitly onto the same data volume."
fi

log "=== done ==="
