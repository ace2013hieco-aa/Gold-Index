#!/usr/bin/env bash
# CRITICAL 3B — image-exclusion check (reproducible, non-destructive).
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
docker run --rm "$IMG" bash -c '
  echo "=== /app/data in image ==="
  ls -la /app/data || true
  echo "=== /app/data/daily in image (must be empty) ==="
  ls -la /app/data/daily 2>/dev/null || echo "no data/daily in image"
  echo "=== /app/data/simulated/daily in image (must be empty) ==="
  ls -la /app/data/simulated/daily 2>/dev/null || echo "no data/simulated/daily in image"
  echo "=== /app/data/sample in image (sample archive is allowed) ==="
  ls -la /app/data/sample 2>/dev/null || echo "no data/sample in image"
  echo "=== counts of JSONL/JSON lines in any pre-existing daily trees (must be 0) ==="
  for d in /app/data/daily/* /app/data/simulated/daily/*; do
    if [ -d "$d" ]; then
      echo "DAY $d:"
      find "$d" -name "*.jsonl" -o -name "*.json" | while read -r f; do
        printf "%s lines: " "$f"; wc -l < "$f"
      done
    fi
  done
'
log "=== done ==="
