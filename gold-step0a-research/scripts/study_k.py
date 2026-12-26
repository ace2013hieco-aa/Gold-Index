"""Study K: theoretical close-to-close vs executable next-open returns and cost sensitivity."""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_lib import (  # noqa: E402
    B_STRAT, COSTS_BPS, Data, SPLIT_NAMES, SEED, assign_q, clean, pctile, save_study,
    strategy_summary, write_table,
)
from research_common import day_str  # noqa: E402


def train_quantile(d, arr, k, s=0, q=0.2):
    vals = sorted(arr[i] for i in d.select(k, s) if arr[i] == arr[i])
    return pctile(vals, q)


def main():
    t0 = time.perf_counter()
    d = Data()
    rng = random.Random(SEED)
    der = d.load_derived()
    gsi = der["gsi_smooth"]
    F = d.F
    r30, r60 = F["ret_30m"], F["ret_60m"]
    q20_30 = train_quantile(d, r30, 6, q=0.2)
    q80_30 = train_quantile(d, r30, 6, q=0.8)
    q20_g = train_quantile(d, gsi, 6, q=0.2)
    q80_g = train_quantile(d, gsi, 6, q=0.8)
    vol_vals = sorted(F["rv_60m"][i] for i in d.select(6, 0) if F["rv_60m"][i] == F["rv_60m"][i])
    vol_q66 = pctile(vol_vals, 2.0 / 3.0)
    n_grid = d.n_grid
    gc, go, gh, gl, prefix = d.gc, d.go, d.gh, d.gl, d.prefix

    def dir_gsi(i):
        x = gsi[i]
        if x != x or x == 0:
            return 0
        return 1 if x > 0 else -1

    def dir_mom30(i):
        x = r30[i]
        if x != x or x == 0:
            return 0
        return 1 if x > 0 else -1

    def dir_mom60(i):
        x = r60[i]
        if x != x or x == 0:
            return 0
        return 1 if x > 0 else -1

    def dir_rev30(i):
        return -dir_mom30(i)

    def dir_mom30_q(i):
        x = r30[i]
        if x != x:
            return 0
        if x > q80_30:
            return 1
        if x < q20_30:
            return -1
        return 0

    def dir_gsi_q(i):
        x = gsi[i]
        if x != x:
            return 0
        if x > q80_g:
            return 1
        if x < q20_g:
            return -1
        return 0

    def _break_flags(i, n):
        gi = d.gidx[i]
        if gi - n < 0 or prefix[gi] - prefix[gi - n] != n:
            return 0
        hi = max(gh[j] for j in range(gi - n, gi))
        lo = min(gl[j] for j in range(gi - n, gi))
        c = gc[gi]
        if c > hi:
            return 1
        if c < lo:
            return -1
        return 0

    flag30_cache = {}

    def dir_break30(i):
        v = flag30_cache.get(i)
        if v is None:
            v = _break_flags(i, 6)
            flag30_cache[i] = v
        return v

    flag60_cache = {}

    def dir_break60(i):
        v = flag60_cache.get(i)
        if v is None:
            v = _break_flags(i, 12)
            flag60_cache[i] = v
        return v

    def dir_failed60(i):
        return -1 if F["failed_breakout_60m"][i] == 1.0 else 0

    def dir_mom30_highvol(i):
        v = F["rv_60m"][i]
        if v != v or v <= vol_q66:
            return 0
        return dir_mom30(i)

    strategies = [
        ("gsi_mom_smooth", ["15m", "30m", "60m"], dir_gsi),
        ("mom30_sign", ["30m"], dir_mom30),
        ("mom60_sign", ["60m"], dir_mom60),
        ("mom30_quintile", ["30m"], dir_mom30_q),
        ("gsi_mom_smooth_quintile", ["30m"], dir_gsi_q),
        ("rev30_sign", ["30m"], dir_rev30),
        ("breakout30_longshort", ["30m"], dir_break30),
        ("breakout60_longshort", ["30m", "60m"], dir_break60),
        ("failed_breakout60_short", ["30m"], dir_failed60),
        ("mom30_highvol_sign", ["30m"], dir_mom30_highvol),
    ]
    rows = []
    curves = []
    for s in range(3):
        years = d.split_years(s)
        rows_s = []
        for sname, horizons, fn in strategies:
            for hname in horizons:
                k = {"15m": 3, "30m": 6, "60m": 12}[hname]
                yarr = d.T[{"15m": "fwd_15m", "30m": "fwd_30m", "60m": "fwd_60m"}[hname]]
                idxs = d.select(k, s)
                records = []
                for i in idxs:
                    direction = fn(i)
                    if direction == 0:
                        continue
                    gi = d.gidx[i]
                    y = yarr[i]
                    if y != y:
                        continue
                    theo = direction * y
                    # executable: enter at open of bar gi+1, exit at close of bar gi+k
                    ex = direction * (gc[gi + k] / go[gi + 1] - 1.0) * 1e4
                    records.append((d.dayno[i], theo, ex))
                st = strategy_summary(records, rng, years, boot=B_STRAT)
                if st is None:
                    continue
                row = {"strategy": sname, "horizon": hname, "split": SPLIT_NAMES[s]}
                row.update(st)
                rows_s.append(row)
                # daily equity curve for every strategy x horizon
                by_day = {}
                for dayno_, theo, ex in records:
                    by_day.setdefault(dayno_, [0, 0.0, 0.0])
                    by_day[dayno_][0] += 1
                    by_day[dayno_][1] += ex
                    by_day[dayno_][2] += ex - 1.0
                cum_g = cum_1 = cum_2 = 0.0
                for dayno_ in sorted(by_day):
                    n_, sg, s1 = by_day[dayno_]
                    cum_g += sg
                    cum_1 += s1
                    cum_2 += sg - 2.0 * n_
                    curves.append({"day": day_str(dayno_), "split": SPLIT_NAMES[s], "strategy": sname,
                                   "horizon": hname, "n_trades": n_, "daily_exec_bps": sg,
                                   "cum_exec_bps": cum_g, "cum_net_1bp_bps": cum_1, "cum_net_2bp_bps": cum_2})
        assign_q(rows_s, "p")
        rows.extend(rows_s)
    write_table("K_cost_sensitivity.csv", rows)
    write_table("K_equity_curves.csv", curves)
    print(f"  study K done in {time.perf_counter() - t0:.1f}s", flush=True)
    return {
        "method": "All signals are evaluated on non-overlapping windows. Theoretical return = direction * (close_{t+k}/close_t - 1). Executable return = direction * (close_{t+k}/open_{t+1} - 1): entry at the open of the next 5m bar after the signal bar close, exit at the close of the k-th bar. Costs are round-trip bps per traded leg (spread placeholder is 0.0, so costs are explicit scenarios 0.5/1/2/3/5 bps, not observed). Break-even cost = mean gross executable bps per trade. Net annual bps is a crude sum (mean net per trade x trades/year), not compounded. CI = day-block bootstrap (B=%d)." % B_STRAT,
        "thresholds": {"mom30_q20_bps": clean(q20_30, 4), "mom30_q80_bps": clean(q80_30, 4),
                       "gsi_q20": clean(q20_g, 4), "gsi_q80": clean(q80_g, 4),
                       "rv_60m_q66_bps": clean(vol_q66, 4)},
        "costs_bps": COSTS_BPS,
        "strategies": rows,
    }


if __name__ == "__main__":
    main()
