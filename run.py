#!/usr/bin/env python3
"""GSI Step 0A launcher. Run `python run.py --help` for subcommands.

Default is LIVE mode: real free observations from Gold-API.com with a
background collector. `--simulated` uses only the isolated synthetic store
and is always clearly labelled. This prototype never trades and never uses
paid, credential-gated or restricted data sources.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gsi.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
