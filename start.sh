#!/usr/bin/env sh
# Start the GSI Step 0A dashboard (LIVE mode by default; pass --simulated for the
# isolated synthetic demo). Requires Python 3.12+; no third-party packages.
set -eu
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
exec "$PYTHON" run.py run "$@"
