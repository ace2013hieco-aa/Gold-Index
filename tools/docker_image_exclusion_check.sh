#!/usr/bin/env bash
# CRITICAL 3B - image-exclusion check (reproducible, non-destructive).
# Fails unless generated daily archives are absent from the image and the
# committed sample archive is present. Run from the project root.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT"

IMG="gsi-step0a:0.1.0"

need() { command -v "$1" >/dev/null 2>&1 || { echo "need $1"; exit 1; }; }
need docker
log() { printf '%s\n' "$*"; }

log "=== build (idempotent, for exclusion check) ==="
docker build -t "$IMG" . >/dev/null

log "=== image exclusion check ==="
docker run --rm "$IMG" sh -c '
  set -e
  echo "=== /app/data files in image ==="
  find /app/data -maxdepth 4 -type f | sort
  EXCLUDED_DAILY=$(find /app/data/daily -type f 2>/dev/null | wc -l | tr -d "[:space:]")
  EXCLUDED_SIM=$(find /app/data/simulated/daily -type f 2>/dev/null | wc -l | tr -d "[:space:]")
  echo "=== files under /app/data/daily (must be 0): ${EXCLUDED_DAILY} ==="
  echo "=== files under /app/data/simulated/daily (must be 0): ${EXCLUDED_SIM} ==="
  SAMPLE=$(find /app/data/sample/daily/2026-12-23 -type f 2>/dev/null | wc -l | tr -d "[:space:]")
  echo "=== files under committed sample archive (must be > 0): ${SAMPLE} ==="
  [ "$EXCLUDED_DAILY" = "0" ] || { echo "FAIL: generated daily archives present in image"; exit 1; }
  [ "$EXCLUDED_SIM" = "0" ] || { echo "FAIL: generated simulated daily archives present in image"; exit 1; }
  [ "$SAMPLE" -gt 0 ] || { echo "FAIL: committed sample archive missing from image"; exit 1; }
  echo "PASS: image excludes generated daily archive trees and includes the committed sample"
'
log "=== done ==="
