#!/usr/bin/env sh
# Run the UI smoke check, chart interaction check and historical archive check
# against a running server.
# Usage: tools/check_ui.sh [URL] [mode] [outdir]
# Stops on the first failure.
set -eu
cd "$(dirname "$0")/.."
URL="${1:-http://127.0.0.1:8770/}"
MODE="${2:-sim}"
OUTDIR="${3:-runtime/screens}"
if [ -n "${PYTHON:-}" ]; then
  :
elif command -v python3 >/dev/null 2>&1; then
  PYTHON=python3
else
  PYTHON=python
fi
"$PYTHON" tools/ui_smoke.py "$URL"
"$PYTHON" tools/ui_chart_check.py "$URL" "$MODE" "$OUTDIR" --no-screens
"$PYTHON" tools/ui_archive_check.py "$URL" "$MODE" "$OUTDIR" --no-screens
