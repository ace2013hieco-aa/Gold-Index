"""Replay the GSI gold-momentum baseline (0.1.0 rules) on the 30s history.

Modes:
  same_session  - 30 prior valid raw samples from the same coarse session class
  continuous    - 30 prior valid raw samples pooled across all sessions
Everything else follows configs/gsi-momentum-baseline@0.1.0.json (causal median/MAD,
scale floors, clip at 3, factor weights .40/.35/.25, 5-minute irregular EMA).
Research replica only; not a change to the frozen gsi-step0a project.
"""
from __future__ import annotations

import math
import pickle
import sys
import time
from array import array
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EPOCH_DATE,
    FEATURES,
    GRID_START,
    OUT,
    SLOT_SECONDS,
    day_number,
    load_grid,
    session_id,
)

LOOKBACK_SECONDS = 60.0 * 86400.0
MIN_N = 30
MAD_K = 1.4826
CLIP_Z = 3.0
HALF_LIFE_MIN = 5.0
RESET_GAP_SECONDS = 15.0 * 60.0


def build_raw_features(close, filled, last_filled, seg, filled_idx):
    c = len(filled_idx)
    raw_ret = [array("d", [0.0]) * c for _ in range(3)]
    raw_code = [bytearray(c) for _ in range(3)]
    for ci, idx in enumerate(filled_idx):
        # current bar index; features are anchored strictly as of idx
        for f, (new_off, old_off, sanity, _w, _floor) in enumerate(FEATURES):
            code = 0
            new_target = idx - new_off
            old_target = idx - old_off
            ni = last_filled[new_target] if new_target >= 0 else -1
            if ni < 0:
                code = 1  # anchor_unavailable
            elif new_target - ni > 3:
                code = 2  # anchor_too_old (>90s)
            else:
                oi = last_filled[old_target] if old_target >= 0 else -1
                if oi < 0:
                    code = 1
                elif old_target - oi > 3:
                    code = 2
                elif ni < oi:
                    code = 1  # anchor order invalid
                elif seg[ni] != seg[oi]:
                    code = 3  # gap_exceeded (>120s somewhere inside window)
                else:
                    r = close[ni] / close[oi] - 1.0
                    if not math.isfinite(r) or abs(r) > sanity:
                        code = 4
                    else:
                        raw_ret[f][ci] = r
            raw_code[f][ci] = code
    return raw_ret, raw_code


def eval_mode(mode, c, ts_arr, obs_arr, sess_arr, raw_ret, raw_code):
    """Evaluate one baseline mode.

    ``ts_arr`` holds original bucket-start labels (kept for tracing). All causal
    state and time-dependent calculations (baseline lookback cutoff, deque
    availability timestamps, EMA elapsed time and reset gap) use ``obs_arr``,
    the effective availability timestamp (bucket start + 30s). A signal from a
    slot is therefore never treated as available at its bucket-start label.
    """
    if len(obs_arr) != c or len(ts_arr) != c:
        raise ValueError("timestamp arrays must match cycle count")
    if mode == "same_session":
        n_keys = 6
        def key_of(sid):
            return sid
    elif mode == "continuous":
        n_keys = 1
        def key_of(sid):
            return 0
    else:
        raise ValueError(mode)
    # Per feature and key: deque of effective availability timestamps and
    # values (both maxlen 30)
    q_ts = [[deque(maxlen=MIN_N) for _ in range(n_keys)] for _ in range(3)]
    q_val = [[deque(maxlen=MIN_N) for _ in range(n_keys)] for _ in range(3)]
    weights = [f[3] for f in FEATURES]
    floors = [f[4] for f in FEATURES]
    raw_arr = array("d", [float("nan")]) * c
    sm_arr = array("d", [float("nan")]) * c
    evaluated = bytearray(c)
    reason = bytearray(c)
    last_sm_obs = None
    last_sm_val = None
    for ci in range(c):
        obs = obs_arr[ci]
        key = key_of(sess_arr[ci])
        cutoff = obs - LOOKBACK_SECONDS
        first_reason = 0
        ok_all = True
        fvals = [0.0, 0.0, 0.0]
        for f in range(3):
            rc = raw_code[f][ci]
            if rc == 0:
                qt = q_ts[f][key]
                qv = q_val[f][key]
                while qt and qt[0] < cutoff:
                    qt.popleft()
                    qv.popleft()
                if len(qv) < MIN_N:
                    rc = 5  # insufficient_baseline
                else:
                    sv = sorted(qv)
                    med = 0.5 * (sv[14] + sv[15])
                    dv = sorted(abs(v - med) for v in qv)
                    mad = 0.5 * (dv[14] + dv[15])
                    scale = mad * MAD_K
                    if scale < floors[f]:
                        scale = floors[f]
                    z = (raw_ret[f][ci] - med) / scale
                    zc = z / CLIP_Z
                    fvals[f] = 1.0 if zc > 1.0 else (-1.0 if zc < -1.0 else zc)
            if rc != 0:
                ok_all = False
                if first_reason == 0:
                    first_reason = rc
            # valid raw feature observations enter the baseline even while
            # the model is still warming up (as in the prototype engine)
            if raw_code[f][ci] == 0:
                q_ts[f][key].append(obs)
                q_val[f][key].append(raw_ret[f][ci])
        if ok_all:
            raw = 50.0 + 50.0 * (weights[0] * fvals[0] + weights[1] * fvals[1] + weights[2] * fvals[2])
            raw = 0.0 if raw < 0.0 else (100.0 if raw > 100.0 else raw)
            raw_arr[ci] = raw
            evaluated[ci] = 1
            if last_sm_obs is None:
                sm = raw
            else:
                dt = obs - last_sm_obs
                if dt <= 0 or dt > RESET_GAP_SECONDS:
                    sm = raw
                else:
                    alpha = 1.0 - 2.0 ** (-(dt / 60.0) / HALF_LIFE_MIN)
                    sm = (1.0 - alpha) * last_sm_val + alpha * raw
            sm_arr[ci] = sm
            last_sm_obs = obs
            last_sm_val = sm
        else:
            reason[ci] = first_reason
    return {"raw": raw_arr, "smooth": sm_arr, "evaluated": evaluated, "reason": reason}


def main_and_return_payload(root: Path) -> dict:
    import sys as _sys
    import json as _json
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    import common
    common.ROOT = root
    common.OUT = root / "out"
    common.TABLES = common.OUT / "tables"
    common.TABLES.mkdir(parents=True, exist_ok=True)
    meta = _json.loads((common.OUT / "dataset_meta.json").read_text(encoding="utf-8"))
    grid_start = int(meta["grid_start_epoch"])
    common.GRID_START = grid_start
    common.N_GRID = int(meta["grid_slots"])
    t0 = time.perf_counter()
    close, filled, seg, prefix, filled_idx, seg_ranges = load_grid()
    n = len(filled)
    last_filled = array("i", [-1]) * n
    last = -1
    for i in range(n):
        if filled[i]:
            last = i
        last_filled[i] = last
    c = len(filled_idx)
    idx_arr = array("i", filled_idx)
    # Original grid labels (bucket starts) are preserved for tracing/reporting.
    ts_arr = array("d", (grid_start + i * SLOT_SECONDS for i in filled_idx))
    # Effective observation time: a 30-second slot labeled at its start covers
    # [start, start + 30s) and is only complete at start + 30s. Signals must not
    # be usable before this availability time, and time-dependent state uses it.
    obs_arr = array("d", (grid_start + i * SLOT_SECONDS + SLOT_SECONDS for i in filled_idx))
    sess_arr = bytearray(c)
    day_arr = array("i", [0]) * c
    for ci in range(c):
        # Session and trading-day classification use effective availability
        # time, so a slot whose end crosses a session/day boundary belongs to
        # the bucket it is actually observed in.
        obs = obs_arr[ci]
        sess_arr[ci] = session_id(obs)
        day_arr[ci] = day_number(obs)
    print(f"cycles={c} prepared in {time.perf_counter()-t0:.1f}s")
    t1 = time.perf_counter()
    raw_ret, raw_code = build_raw_features(close, filled, last_filled, seg, filled_idx)
    for f in range(3):
        from collections import Counter
        print(" raw feature", f, Counter(raw_code[f]))
    print(f"raw features built in {time.perf_counter()-t1:.1f}s")
    modes = {}
    for mode in ("same_session", "continuous"):
        t2 = time.perf_counter()
        modes[mode] = eval_mode(mode, c, ts_arr, obs_arr, sess_arr, raw_ret, raw_code)
        ev = modes[mode]["evaluated"]
        print(f"{mode}: evaluated={sum(ev)}/{c} ({sum(ev)/c*100:.2f}%) in {time.perf_counter()-t2:.1f}s")
        payload = {
        "c": c,
        "idx": idx_arr,
        "ts": ts_arr,
        "obs": obs_arr,
        "sess": sess_arr,
        "day": day_arr,
        "timing": {
            "slot_seconds": SLOT_SECONDS,
            "bucket_label": "bucket_start_utc",
            "effective_observation": "bucket_start_utc + 30s",
            "state_and_session_day_classification": "effective_observation",
        },
        "modes": modes,
    }
    return payload


def main() -> None:
    payload = main_and_return_payload(Path(__file__).resolve().parent.parent)
    with (OUT / "gsi_replay.pkl").open("wb") as fh:
        pickle.dump(payload, fh, protocol=4)
    print(f"saved {OUT/'gsi_replay.pkl'}")


if __name__ == "__main__":
    main()

