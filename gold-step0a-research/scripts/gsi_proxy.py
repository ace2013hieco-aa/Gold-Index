"""Compute the GSI gold-momentum baseline 0.1.0 proxy and the 4h trailing return.

Writes out/derived_features.pkl and out/gsi_proxy_meta.json. Causal rolling
robust normalization follows gsi-step0a/configs/gsi-momentum-baseline@0.1.0.json:
three positive-momentum subfeatures (0-5m 0.4, 5-15m 0.35, 15-60m 0.25), each
robustly z-scored against the prior 30 same-session-class observations, clipped
at +-3, then smoothed with a 5-minute half-life EMA that resets after >15m gaps.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from datetime import datetime, timezone

from research_lib import Data, OUT, write_json  # noqa: E402


def main():
    d = Data()
    derived = d.compute_derived()
    meta = derived["meta"]
    # distribution of the smoothed proxy by year for warm-up disclosure
    by_year = {}
    ts = d.ts
    sm = derived["gsi_smooth"]
    for i in range(d.n_bars):
        if sm[i] == sm[i]:
            y = str(datetime.fromtimestamp(ts[i], timezone.utc).year)
            by_year[y] = by_year.get(y, 0) + 1
    meta["valid_smooth_by_year"] = by_year
    write_json(OUT / "gsi_proxy_meta.json", meta)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
