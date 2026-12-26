"""Build causal 5-minute features and forward targets from Tick50-derived bars.

All features at bar i use information available at the close of bar i (bucket
start + 5 minutes). Forward targets use the close of bar i+k and require every
5-minute grid slot from i through i+k to be filled (no gaps/session breaks).
The 1m/3m trailing returns are aligned from a 1-minute close grid built from the
raw 50-tick bars; they are NaN when the required 1-minute slot is missing.

Outputs:
  out/features_5m.pkl      dict of arrays (features, targets, metadata)
  out/features_5m_sample.csv first 5,000 rows for inspection
  out/feature_dictionary.json
"""
from __future__ import annotations

import csv
import json
import math
import os
import pickle
import sys
import time
from array import array
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_common import (  # noqa: E402
    OUT, ROOT, UTC, day_str, et_offset, load_bars5m, session_id, trading_dayno, utc_iso,
)

RAW = ROOT.parent / "XAUUSD_Tick50_All.csv"
NAN = math.nan


def nan_array(n):
    return array("d", [NAN]) * n


def main():
    t0 = time.perf_counter()
    bars = load_bars5m()
    ts = bars["ts"]; o = bars["o"]; h = bars["h"]; l = bars["l"]; c = bars["c"]; nraw = bars["nraw"]
    gidx = bars["gidx"]; gclose = bars["gclose"]; gfilled = bars["gfilled"]; prefix = bars["prefix"]
    n_grid = bars["n_grid"]; n_bars = len(ts); start = bars["start"]

    # grid OHLC / activity
    go = nan_array(n_grid); gh = nan_array(n_grid); gl = nan_array(n_grid); gn = nan_array(n_grid)
    for bi in range(n_bars):
        gi = gidx[bi]
        go[gi] = o[bi]; gh[gi] = h[bi]; gl[gi] = l[bi]; gn[gi] = nraw[bi]

    # 1-bar return on grid
    r1 = nan_array(n_grid)
    for i in range(1, n_grid):
        if gfilled[i] and gfilled[i - 1]:
            r1[i] = gclose[i] / gclose[i - 1] - 1.0

    # prefix sums (length n_grid+1)
    def pref_from(vals, valid=None):
        p = array("d", [0.0]) * (n_grid + 1)
        run = 0.0
        for i in range(n_grid):
            v = vals[i]
            if valid is None:
                if v == v:
                    run += v
            elif valid[i]:
                run += v
            p[i + 1] = run
        return p

    def pref_count(valid):
        p = array("i", [0]) * (n_grid + 1)
        run = 0
        for i in range(n_grid):
            if valid[i]:
                run += 1
            p[i + 1] = run
        return p

    valid_r1 = bytearray(n_grid)
    r1sq = array("d", [0.0]) * n_grid
    pos_r1 = array("d", [0.0]) * n_grid
    neg_r1 = array("d", [0.0]) * n_grid
    for i in range(n_grid):
        v = r1[i]
        if v == v:
            valid_r1[i] = 1
            r1sq[i] = v * v
            if v > 0: pos_r1[i] = v
            elif v < 0: neg_r1[i] = -v
    pr = pref_from(r1, valid_r1)
    pr2 = pref_from(r1sq, valid_r1)
    pcnt = pref_count(valid_r1)
    ppos = pref_from(pos_r1, valid_r1)
    pneg = pref_from(neg_r1, valid_r1)
    pclose = pref_from(gclose, gfilled)
    pclose2 = pref_from(array("d", (x * x if x == x else 0.0 for x in gclose)), gfilled)
    # true range
    tr = array("d", [0.0]) * n_grid
    for i in range(n_grid):
        if gfilled[i]:
            if i > 0 and gfilled[i - 1]:
                tr[i] = max(gh[i] - gl[i], abs(gh[i] - gclose[i - 1]), abs(gl[i] - gclose[i - 1]))
            else:
                tr[i] = gh[i] - gl[i]
    ptr = pref_from(tr, gfilled)
    pnraw = pref_from(gn, gfilled)

    # EMAs on the grid, reset at gaps
    def ema_series(period):
        a = 2.0 / (period + 1.0)
        out = nan_array(n_grid)
        prev = NAN
        for i in range(n_grid):
            if gfilled[i]:
                x = gclose[i]
                prev = x if prev != prev else a * x + (1 - a) * prev
                out[i] = prev
            else:
                prev = NAN
        return out

    ema5 = ema_series(5); ema10 = ema_series(10); ema20 = ema_series(20)
    ema50 = ema_series(50); ema100 = ema_series(100)
    ema12 = ema_series(12); ema26 = ema_series(26)
    macd_line = nan_array(n_grid)
    for i in range(n_grid):
        if gfilled[i]:
            macd_line[i] = (ema12[i] - ema26[i]) / gclose[i] * 1e4
    # signal EMA(9) of macd_line, reset at gaps
    macd_sig = nan_array(n_grid)
    a9 = 2.0 / 10.0
    prev = NAN
    for i in range(n_grid):
        if gfilled[i] and macd_line[i] == macd_line[i]:
            prev = macd_line[i] if prev != prev else a9 * macd_line[i] + (1 - a9) * prev
            macd_sig[i] = prev
        else:
            prev = NAN

    # feature arrays over bars
    names = [
        "ret_1m", "ret_3m", "ret_5m", "ret_10m", "ret_15m", "ret_30m", "ret_60m", "ret_120m",
        "accel_5_15", "accel_5_30", "rv_60m", "rv_5h", "rv_6h", "rv_12h", "rv_ratio_1h_12h",
        "atr_14_bps", "bb_width_20_bps", "rsi_14", "range_60m_bps", "dist_high_60m_bps",
        "dist_low_60m_bps", "dist_day_high_bps", "dist_day_low_bps", "breakout_60m",
        "failed_breakout_60m", "run_len", "ema5_20_sep_bps", "ema20_slope_60m_bps",
        "ema50_slope_60m_bps", "macd_line_bps", "macd_hist_bps", "tod_vol_bps",
        "activity_ratio_60m", "ret_5m_over_rv60", "ret_30m_over_rv60", "ret_60m_over_rv60",
    ]
    F = {nm: nan_array(n_bars) for nm in names}
    targets = {"fwd_15m": nan_array(n_bars), "fwd_30m": nan_array(n_bars), "fwd_60m": nan_array(n_bars)}
    sess = bytearray(n_bars); dayno_arr = array("i", [0]) * n_bars
    split = bytearray(n_bars)
    # split dates: train <= 2018-12-31, validation 2019-01-01..2022-12-31, holdout >= 2023-01-01
    split_ts = [datetime(2019, 1, 1, tzinfo=UTC).timestamp(), datetime(2023, 1, 1, tzinfo=UTC).timestamp()]

    # time-of-day causal volatility baseline (expanding RMS by ET 5m slot)
    tod_sum = [0.0] * 288; tod_cnt = [0] * 288
    cur_day = None; day_hi = NAN; day_lo = NAN
    prev_gi = -999; run_len = 0

    for bi in range(n_bars):
        gi = gidx[bi]
        t = ts[bi]
        sess[bi] = session_id(t)
        dno = trading_dayno(t); dayno_arr[bi] = dno
        split[bi] = 0 if t < split_ts[0] else (1 if t < split_ts[1] else 2)

        def ret_k(k):
            if gi - k >= 0 and prefix[gi + 1] - prefix[gi - k] == k + 1:
                return (gclose[gi] / gclose[gi - k] - 1.0) * 1e4
            return NAN

        r5 = ret_k(1); r10 = ret_k(2); r15 = ret_k(3); r30 = ret_k(6); r60 = ret_k(12); r120 = ret_k(24)
        F["ret_5m"][bi] = r5; F["ret_10m"][bi] = r10; F["ret_15m"][bi] = r15
        F["ret_30m"][bi] = r30; F["ret_60m"][bi] = r60; F["ret_120m"][bi] = r120
        F["accel_5_15"][bi] = r5 - r15 / 3.0 if r5 == r5 and r15 == r15 else NAN
        F["accel_5_30"][bi] = r5 - r30 / 6.0 if r5 == r5 and r30 == r30 else NAN

        # rolling vol of 1-bar returns over k bars ending at gi
        def rv(k):
            a = gi - k + 1
            if a < 0 or pcnt[gi + 1] - pcnt[a] != k:
                return NAN
            s = pr[gi + 1] - pr[a]; ss = pr2[gi + 1] - pr2[a]
            var = ss / k - (s / k) ** 2
            return math.sqrt(max(0.0, var)) * 1e4

        rv12 = rv(12); rv60 = rv(60); rv72 = rv(72); rv144 = rv(144)
        F["rv_60m"][bi] = rv12; F["rv_5h"][bi] = rv60; F["rv_6h"][bi] = rv72; F["rv_12h"][bi] = rv144
        # A 24h (288-bar) contiguous window is structurally impossible because a
        # trading-day session contains at most 276-287 five-minute slots
        # (18:00-17:00 ET), so rv_24h was replaced by rv_6h (72 bars).
        F["rv_ratio_1h_12h"][bi] = rv12 / rv144 if rv12 == rv12 and rv144 == rv144 and rv144 > 0 else NAN

        # ATR14 (simple average true range)
        a = gi - 13
        if a >= 0 and prefix[gi + 1] - prefix[a] == 14:
            F["atr_14_bps"][bi] = (ptr[gi + 1] - ptr[a]) / 14.0 / gclose[gi] * 1e4

        # Bollinger width 20
        a = gi - 19
        if a >= 0 and prefix[gi + 1] - prefix[a] == 20:
            n = 20
            mean = (pclose[gi + 1] - pclose[a]) / n
            var = (pclose2[gi + 1] - pclose2[a]) / n - mean * mean
            F["bb_width_20_bps"][bi] = 4.0 * math.sqrt(max(0.0, var)) / mean * 1e4

        # RSI14
        a = gi - 13
        if a >= 0 and pcnt[gi + 1] - pcnt[a] == 14:
            ag = (ppos[gi + 1] - ppos[a]) / 14.0
            al = (pneg[gi + 1] - pneg[a]) / 14.0
            if al == 0 and ag == 0:
                F["rsi_14"][bi] = 50.0
            elif al == 0:
                F["rsi_14"][bi] = 100.0
            else:
                F["rsi_14"][bi] = 100.0 - 100.0 / (1.0 + ag / al)

        # 60m range / distance / breakout
        a = gi - 11
        if a >= 0 and prefix[gi + 1] - prefix[a] == 12:
            hi = max(gh[j] for j in range(a, gi + 1)); lo = min(gl[j] for j in range(a, gi + 1))
            F["range_60m_bps"][bi] = (hi - lo) / gclose[gi] * 1e4
            F["dist_high_60m_bps"][bi] = (gclose[gi] / hi - 1.0) * 1e4
            F["dist_low_60m_bps"][bi] = (gclose[gi] / lo - 1.0) * 1e4
        if gi - 12 >= 0 and prefix[gi + 1] - prefix[gi - 12] == 13:
            prior_hi = max(gh[j] for j in range(gi - 12, gi))
            F["breakout_60m"][bi] = 1.0 if gclose[gi] > prior_hi else 0.0
        if gi - 13 >= 0 and prefix[gi + 1] - prefix[gi - 13] == 14:
            base_hi = max(gh[j] for j in range(gi - 13, gi - 1))
            F["failed_breakout_60m"][bi] = 1.0 if (gh[gi - 1] > base_hi and gclose[gi] < base_hi) else 0.0

        # day high/low distance (running from trading-day start)
        if dno != cur_day:
            cur_day = dno; day_hi = gh[gi]; day_lo = gl[gi]
        else:
            if gh[gi] > day_hi: day_hi = gh[gi]
            if gl[gi] < day_lo: day_lo = gl[gi]
        F["dist_day_high_bps"][bi] = (gclose[gi] / day_hi - 1.0) * 1e4
        F["dist_day_low_bps"][bi] = (gclose[gi] / day_lo - 1.0) * 1e4

        # consecutive 5m return sign run
        if gi == prev_gi + 1 and r1[gi] == r1[gi]:
            if r1[gi] > 0:
                run_len = run_len + 1 if run_len > 0 else 1
            elif r1[gi] < 0:
                run_len = run_len - 1 if run_len < 0 else -1
            else:
                run_len = 0
        else:
            run_len = 0
        F["run_len"][bi] = run_len
        prev_gi = gi

        # EMA-based features
        if ema5[gi] == ema5[gi] and ema20[gi] == ema20[gi]:
            F["ema5_20_sep_bps"][bi] = (ema5[gi] - ema20[gi]) / gclose[gi] * 1e4
        if gi - 12 >= 0 and prefix[gi + 1] - prefix[gi - 12] == 13:
            if ema20[gi] == ema20[gi] and ema20[gi - 12] == ema20[gi - 12]:
                F["ema20_slope_60m_bps"][bi] = (ema20[gi] / ema20[gi - 12] - 1.0) * 1e4
            if ema50[gi] == ema50[gi] and ema50[gi - 12] == ema50[gi - 12]:
                F["ema50_slope_60m_bps"][bi] = (ema50[gi] / ema50[gi - 12] - 1.0) * 1e4
        if macd_line[gi] == macd_line[gi]:
            F["macd_line_bps"][bi] = macd_line[gi]
            if macd_sig[gi] == macd_sig[gi]:
                F["macd_hist_bps"][bi] = macd_line[gi] - macd_sig[gi]

        # time-of-day causal volatility (prior days only)
        slot = int(((t + et_offset(t)) % 86400) // 300)
        if tod_cnt[slot] >= 20:
            F["tod_vol_bps"][bi] = math.sqrt(tod_sum[slot] / tod_cnt[slot]) * 1e4
        if r1[gi] == r1[gi]:
            tod_sum[slot] += r1[gi] * r1[gi]; tod_cnt[slot] += 1

        # activity ratio vs prior 12 bars
        a = gi - 11
        if a >= 0 and prefix[gi + 1] - prefix[a] == 12:
            mean_n = (pnraw[gi + 1] - pnraw[a]) / 12.0
            if mean_n > 0:
                F["activity_ratio_60m"][bi] = gn[gi] / mean_n

        # normalized momentum
        if r5 == r5 and rv12 == rv12 and rv12 > 0:
            F["ret_5m_over_rv60"][bi] = r5 / rv12
        if r30 == r30 and rv12 == rv12 and rv12 > 0:
            F["ret_30m_over_rv60"][bi] = r30 / rv12
        if r60 == r60 and rv12 == rv12 and rv12 > 0:
            F["ret_60m_over_rv60"][bi] = r60 / rv12

        # forward targets
        for nm, k in (("fwd_15m", 3), ("fwd_30m", 6), ("fwd_60m", 12)):
            if gi + k < n_grid and prefix[gi + k + 1] - prefix[gi] == k + 1:
                targets[nm][bi] = (gclose[gi + k] / gclose[gi] - 1.0) * 1e4

    # ---------- 1m close grid for 1m/3m trailing returns ----------
    print("building 1m close grid...", flush=True)
    with RAW.open("r", encoding="utf-8-sig", newline="") as fh:
        r = csv.reader(fh); next(r)
        first_row = next(r)
        first_ts = datetime.fromisoformat(first_row[0]).timestamp()
        # last timestamp from audit (avoid another full pass)
        aud = json.loads((OUT / "audit_tick50.json").read_text(encoding="utf-8"))
        last_ts = datetime.fromisoformat(aud["last_utc"]).timestamp()
        b1_start = int(first_ts // 60) * 60
        n1 = int((int(last_ts // 60) * 60 - b1_start) // 60) + 1
        g1close = nan_array(n1); g1filled = bytearray(n1)
        # process first row then rest
        idx = int((int(datetime.fromisoformat(first_row[0]).timestamp() // 60) * 60 - b1_start) // 60)
        g1close[idx] = float(first_row[4]); g1filled[idx] = 1
        for row in r:
            t = datetime.fromisoformat(row[0]).timestamp()
            idx = int((int(t // 60) * 60 - b1_start) // 60)
            g1close[idx] = float(row[4]); g1filled[idx] = 1
    for bi in range(n_bars):
        t = ts[bi]
        # last minute of the 5m bucket: t+4m; previous 1m: t+3m; 3m earlier: t+1m
        i_last = int((int(t // 60) * 60 + 240 - b1_start) // 60)
        if 0 <= i_last < n1 and g1filled[i_last]:
            cur = g1close[i_last]
            if i_last - 1 >= 0 and g1filled[i_last - 1]:
                F["ret_1m"][bi] = (cur / g1close[i_last - 1] - 1.0) * 1e4
            if i_last - 3 >= 0 and g1filled[i_last - 3]:
                F["ret_3m"][bi] = (cur / g1close[i_last - 3] - 1.0) * 1e4

    payload = {
        "ts": ts, "gidx": gidx, "sess": sess, "dayno": dayno_arr, "split": split,
        "features": F, "targets": targets, "feature_names": names,
        "split_bounds_utc": ["2013-07-24", "2019-01-01", "2023-01-01", "2026-09-07"],
        "n_bars": n_bars,
    }
    tmp_path = OUT / "features_5m.pkl.tmp"
    with tmp_path.open("wb") as fh:
        pickle.dump(payload, fh, protocol=4)
    os.replace(tmp_path, OUT / "features_5m.pkl")

    # sample CSV
    sample_cols = ["ts_utc", "ret_1m", "ret_3m", "ret_5m", "ret_15m", "ret_30m", "ret_60m", "rv_60m",
                   "atr_14_bps", "rsi_14", "dist_high_60m_bps", "dist_day_high_bps", "fwd_15m", "fwd_30m", "fwd_60m"]
    with (OUT / "features_5m_sample.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(sample_cols)
        for bi in range(0, min(n_bars, 5000)):
            row = [utc_iso(ts[bi])]
            for nm in sample_cols[1:]:
                v = F[nm][bi] if nm in F else targets[nm][bi]
                row.append("" if v != v else f"{v:.6f}")
            w.writerow(row)

    # feature dictionary
    fdict = {
        "n_bars": n_bars,
        "n_grid": n_grid,
        "features": {
            "ret_1m": "1-minute trailing return in bps from 1m close grid (NaN if 1m slot missing)",
            "ret_3m": "3-minute trailing return in bps from 1m close grid",
            "ret_5m": "5-minute trailing return in bps (close_t / close_{t-1} - 1)",
            "ret_10m": "10-minute trailing return in bps",
            "ret_15m": "15-minute trailing return in bps",
            "ret_30m": "30-minute trailing return in bps",
            "ret_60m": "60-minute trailing return in bps",
            "ret_120m": "120-minute trailing return in bps",
            "accel_5_15": "ret_5m - ret_15m/3 (bps)",
            "accel_5_30": "ret_5m - ret_30m/6 (bps)",
            "rv_60m": "std of last 12 5m returns (1h realized vol, bps)",
            "rv_5h": "std of last 60 5m returns (5h realized vol, bps)",
            "rv_6h": "std of last 72 5m returns (6h realized vol, bps); 24h contiguous window is structurally impossible in a <=23h session",
            "rv_12h": "std of last 144 5m returns (12h realized vol, bps)",
            "rv_ratio_1h_12h": "rv_60m / rv_12h",
            "atr_14_bps": "14-bar simple average true range / close * 1e4",
            "bb_width_20_bps": "4 * rolling 20-bar close std / mean * 1e4",
            "rsi_14": "14-bar simple-average RSI of 5m returns",
            "range_60m_bps": "(max high - min low over 60m) / close * 1e4",
            "dist_high_60m_bps": "(close / 60m high - 1) * 1e4",
            "dist_low_60m_bps": "(close / 60m low - 1) * 1e4",
            "dist_day_high_bps": "(close / running trading-day high - 1) * 1e4",
            "dist_day_low_bps": "(close / running trading-day low - 1) * 1e4",
            "breakout_60m": "1 if close > max high of prior 12 bars",
            "failed_breakout_60m": "1 if prior bar high broke prior 60m high and current close fell back below it",
            "run_len": "signed count of consecutive positive/negative 5m returns",
            "ema5_20_sep_bps": "(EMA5 - EMA20) / close * 1e4",
            "ema20_slope_60m_bps": "(EMA20_t / EMA20_{t-12} - 1) * 1e4",
            "ema50_slope_60m_bps": "(EMA50_t / EMA50_{t-12} - 1) * 1e4",
            "macd_line_bps": "(EMA12 - EMA26) / close * 1e4",
            "macd_hist_bps": "MACD line - EMA9(MACD line)",
            "tod_vol_bps": "causal expanding RMS of 5m returns for same ET 5m slot (prior days only, min 20)",
            "activity_ratio_60m": "raw 50-tick bar count / mean raw 50-tick bar count over the 12-bar window ending at the current bar (includes current bar)",
            "ret_5m_over_rv60": "ret_5m / rv_60m",
            "ret_30m_over_rv60": "ret_30m / rv_60m",
            "ret_60m_over_rv60": "ret_60m / rv_60m",
        },
        "targets": {
            "fwd_15m": "close_{t+3}/close_t - 1 in bps; requires 4 contiguous filled 5m slots",
            "fwd_30m": "close_{t+6}/close_t - 1 in bps; requires 7 contiguous filled 5m slots",
            "fwd_60m": "close_{t+12}/close_t - 1 in bps; requires 13 contiguous filled 5m slots",
        },
        "split_bounds_utc": payload["split_bounds_utc"],
        "elapsed_s": round(time.perf_counter() - t0, 1),
    }
    (OUT / "feature_dictionary.json").write_text(json.dumps(fdict, indent=2), encoding="utf-8")
    print("features built", n_bars, "bars; elapsed", round(time.perf_counter() - t0, 1), "s")
    for nm in ["ret_1m", "ret_3m", "ret_5m", "ret_15m", "ret_30m", "ret_60m", "rv_60m", "atr_14_bps", "rsi_14", "tod_vol_bps"]:
        vals = [x for x in F[nm] if x == x]
        print(nm, "valid", len(vals), "mean", round(sum(vals) / len(vals), 4) if vals else None)
    for nm, arr in targets.items():
        vals = [x for x in arr if x == x]
        print(nm, "valid", len(vals), "mean", round(sum(vals) / len(vals), 4) if vals else None)


if __name__ == "__main__":
    main()
