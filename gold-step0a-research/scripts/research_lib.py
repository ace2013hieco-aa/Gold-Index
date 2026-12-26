"""Shared helpers for the GSI Step 0A historical research suite (stdlib only).

All statistics are computed on non-overlapping samples unless a study explicitly
documents otherwise (e.g. autocorrelation lags). Inference uses trading-day
cluster-robust standard errors and day-block bootstrap percentile intervals.
"""
from __future__ import annotations

import bisect
import json
import math
import pickle
import random
import sys
import time
from array import array
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_common import (  # noqa: E402
    CHARTS, OUT, TABLES, UTC, load_bars5m, pearson, qsorted, spearman, utc_iso,
    wilson_ci, write_csv,
)

SEED = 20261225
B_IC = 200
B_COND = 250
B_STRAT = 500
B_DAILY = 400
COSTS_BPS = [0.5, 1.0, 2.0, 3.0, 5.0]
SPLIT_NAMES = ["train", "validation", "holdout"]
SPLIT_LABELS = {
    "train": "Train 2013-07-24..2018-12-31",
    "validation": "Validation 2019-01-01..2022-12-31",
    "holdout": "Holdout 2023-01-01..2026-09-07",
}
HORIZONS = [("15m", 3, "fwd_15m"), ("30m", 6, "fwd_30m"), ("60m", 12, "fwd_60m")]
HORIZON_K = {"15m": 3, "30m": 6, "60m": 12}
HORIZON_Y = {"15m": "fwd_15m", "30m": "fwd_30m", "60m": "fwd_60m"}
EMBARGO_SEC = 3600
NAN = math.nan
MOMENTUM_FEATURES = ["ret_5m", "ret_15m", "ret_30m", "ret_60m", "ret_120m"]


# --------------------------------------------------------------------------
# basic statistics
# --------------------------------------------------------------------------
def clean(v, nd=5):
    """Round floats and convert NaN/inf to None for JSON safety."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        return round(v, nd)
    return v


def clean_row(row, nd=5):
    return {k: clean(v, nd) for k, v in row.items()}


def pctile(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] * (1 - (pos - lo)) + s[hi] * (pos - lo)


def norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def two_sided_p(z):
    if z is None or z != z:
        return None
    return math.erfc(abs(z) / math.sqrt(2.0))


def fisher_p(r, n):
    if r is None or n is None or n < 5 or abs(r) >= 1.0:
        return None
    z = math.atanh(r) * math.sqrt(n - 3)
    return two_sided_p(z)


def bh_fdr(pvals):
    """Benjamini-Hochberg adjusted q-values; None p-values get q=None."""
    idx = [i for i, p in enumerate(pvals) if p is not None]
    q = [None] * len(pvals)
    m = len(idx)
    if m == 0:
        return q
    order = sorted(idx, key=lambda i: pvals[i])
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        val = min(1.0, pvals[i] * m / rank)
        prev = min(prev, val)
        q[i] = prev
    return q


def assign_q(rows, p_field="p", q_field="q"):
    qs = bh_fdr([r.get(p_field) for r in rows])
    for r, q in zip(rows, qs):
        r[q_field] = q
    return rows


def boot_ci(vals, lo=0.025, hi=0.975):
    vals = [v for v in vals if v is not None and v == v]
    if len(vals) < 10:
        return (None, None)
    return (pctile(vals, lo), pctile(vals, hi))


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")


def read_json(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# IC statistics on day-aggregated sufficient statistics
# --------------------------------------------------------------------------
def day_ic_stats(idxs, xarr, yarr, dayno):
    """Per-day sums (n, sx, sy, sxx, syy, sxy) plus pooled x/y lists."""
    days = {}
    xs = []
    ys = []
    for i in idxs:
        x = xarr[i]
        y = yarr[i]
        if x != x or y != y:
            continue
        d = dayno[i]
        st = days.get(d)
        if st is None:
            st = days[d] = [0, 0.0, 0.0, 0.0, 0.0, 0.0]
        st[0] += 1
        st[1] += x
        st[2] += y
        st[3] += x * x
        st[4] += y * y
        st[5] += x * y
        xs.append(x)
        ys.append(y)
    return days, xs, ys


def ic_from_day_list(day_list):
    n = sx = sy = sxx = syy = sxy = 0.0
    for st in day_list:
        n += st[0]
        sx += st[1]
        sy += st[2]
        sxx += st[3]
        syy += st[4]
        sxy += st[5]
    if n < 3:
        return None
    vx = sxx - sx * sx / n
    vy = syy - sy * sy / n
    if vx <= 0 or vy <= 0:
        return None
    return (sxy - sx * sy / n) / math.sqrt(vx * vy)


def ic_test(idxs, xarr, yarr, dayno, rng, boot=B_IC, want_spearman=True):
    """Pearson IC with Fisher p-value, day-block bootstrap CI, Spearman, hit rate."""
    days, xs, ys = day_ic_stats(idxs, xarr, yarr, dayno)
    n = len(xs)
    if n < 20:
        return {"n": n, "days": len(days), "pearson": None, "p": None, "spearman": None,
                "ci_lo": None, "ci_hi": None, "hit_pct": None, "hit_n": 0}
    r = pearson(xs, ys)
    p = fisher_p(r, n)
    day_list = [st for st in days.values() if st[0] > 0]
    boots = []
    D = len(day_list)
    for _ in range(boot):
        samp = rng.choices(day_list, k=D)
        v = ic_from_day_list(samp)
        if v is not None:
            boots.append(v)
    lo, hi = boot_ci(boots)
    sp = spearman(xs, ys) if want_spearman else None
    hits = nz = 0
    for x, y in zip(xs, ys):
        if x == 0 or y == 0:
            continue
        nz += 1
        if (x > 0 and y > 0) or (x < 0 and y < 0):
            hits += 1
    return {
        "n": n, "days": len(days), "pearson": clean(r, 5), "p": clean(p, 6),
        "spearman": clean(sp, 5), "ci_lo": clean(lo, 5), "ci_hi": clean(hi, 5),
        "hit_pct": clean(100.0 * hits / nz, 2) if nz else None, "hit_n": nz,
    }


def rank_pairs(xs, ys):
    """Spearman rank IC for two lists (used by daily-block bootstrap)."""
    return spearman(xs, ys)


# --------------------------------------------------------------------------
# conditional mean / difference tests
# --------------------------------------------------------------------------
def group_day_stats(idxs, yarr, dayno, mask_fn):
    """Per-day [n_group, sum_group, n_all, sum_all] for the condition mask_fn(i)."""
    days = {}
    for i in idxs:
        y = yarr[i]
        if y != y:
            continue
        d = dayno[i]
        st = days.get(d)
        if st is None:
            st = days[d] = [0, 0.0, 0, 0.0]
        st[2] += 1
        st[3] += y
        if mask_fn(i):
            st[0] += 1
            st[1] += y
    return days


def cond_summary(days, rng, boot=B_COND, want_boot=True):
    """Mean of group, baseline mean, difference, cluster-robust SE, bootstrap CI."""
    day_list = [st for st in days.values() if st[2] > 0]
    D = len(day_list)
    NG = sum(st[0] for st in day_list)
    SG = sum(st[1] for st in day_list)
    N = sum(st[2] for st in day_list)
    S = sum(st[3] for st in day_list)
    out = {"n": NG, "days": D, "baseline_n": N, "mean_bps": None, "baseline_bps": None,
           "diff_bps": None, "se": None, "p": None, "ci_lo": None, "ci_hi": None,
           "se_diff": None, "p_diff": None, "diff_ci_lo": None, "diff_ci_hi": None}
    if NG < 5 or N < 5 or D < 2:
        out["n"] = NG
        out["baseline_bps"] = clean(S / N, 4) if N else None
        return out, []
    mean_g = SG / NG
    mean_all = S / N
    diff = mean_g - mean_all
    infl = [(st[1] - st[0] * mean_g) / NG for st in day_list]
    scale = D / (D - 1.0)
    se = math.sqrt(scale * sum(v * v for v in infl))
    infl_d = [((st[1] - st[0] * mean_g) / NG) - ((st[3] - st[2] * mean_all) / N) for st in day_list]
    se_d = math.sqrt(scale * sum(v * v for v in infl_d))
    out.update({
        "baseline_bps": clean(mean_all, 4), "mean_bps": clean(mean_g, 4), "diff_bps": clean(diff, 4),
        "se": clean(se, 4), "p": clean(two_sided_p(mean_g / se) if se > 0 else None, 6),
        "se_diff": clean(se_d, 4), "p_diff": clean(two_sided_p(diff / se_d) if se_d > 0 else None, 6),
    })
    if want_boot:
        boots_g = []
        boots_d = []
        for _ in range(boot):
            ng = sg = n = s = 0.0
            for st in rng.choices(day_list, k=D):
                ng += st[0]
                sg += st[1]
                n += st[2]
                s += st[3]
            if ng > 0:
                boots_g.append(sg / ng)
                boots_d.append(sg / ng - s / n)
        lo, hi = boot_ci(boots_g)
        dlo, dhi = boot_ci(boots_d)
        out.update({"ci_lo": clean(lo, 4), "ci_hi": clean(hi, 4),
                    "diff_ci_lo": clean(dlo, 4), "diff_ci_hi": clean(dhi, 4)})
    return out, day_list


def two_group_day_stats(idxs, yarr, dayno, pred_a, pred_b):
    days = {}
    for i in idxs:
        y = yarr[i]
        if y != y:
            continue
        in_a = pred_a(i)
        in_b = (not in_a) and pred_b(i)
        if not in_a and not in_b:
            continue
        d = dayno[i]
        st = days.get(d)
        if st is None:
            st = days[d] = [0, 0.0, 0, 0.0]
        if in_a:
            st[0] += 1
            st[1] += y
        else:
            st[2] += 1
            st[3] += y
    return days


def two_group_summary(days, rng, boot=B_COND):
    day_list = [st for st in days.values() if st[0] + st[2] > 0]
    D = len(day_list)
    NA = sum(st[0] for st in day_list)
    SA = sum(st[1] for st in day_list)
    NB = sum(st[2] for st in day_list)
    SB = sum(st[3] for st in day_list)
    out = {"n_a": NA, "n_b": NB, "days": D, "mean_a": None, "mean_b": None, "diff": None,
           "se_diff": None, "p_diff": None, "diff_ci_lo": None, "diff_ci_hi": None}
    if NA < 5 or NB < 5 or D < 2:
        return out
    ma = SA / NA
    mb = SB / NB
    diff = ma - mb
    infl = [((st[1] - st[0] * ma) / NA) - ((st[3] - st[2] * mb) / NB) for st in day_list]
    se = math.sqrt(D / (D - 1.0) * sum(v * v for v in infl))
    boots = []
    for _ in range(boot):
        na = sa = nb = sb = 0.0
        for st in rng.choices(day_list, k=D):
            na += st[0]
            sa += st[1]
            nb += st[2]
            sb += st[3]
        if na > 0 and nb > 0:
            boots.append(sa / na - sb / nb)
    lo, hi = boot_ci(boots)
    out.update({"mean_a": clean(ma, 4), "mean_b": clean(mb, 4), "diff": clean(diff, 4),
                "se_diff": clean(se, 4),
                "p_diff": clean(two_sided_p(diff / se) if se > 0 else None, 6),
                "diff_ci_lo": clean(lo, 4), "diff_ci_hi": clean(hi, 4)})
    return out


def group_hit_stats(idxs, yarr, mask_fn=None):
    """Fraction y>0 in group (and full sample)."""
    ng = hg = n = h = 0
    for i in idxs:
        y = yarr[i]
        if y != y or y == 0:
            continue
        n += 1
        if y > 0:
            h += 1
        if mask_fn is None or mask_fn(i):
            ng += 1
            if y > 0:
                hg += 1
    hit = 100.0 * hg / ng if ng else None
    base = 100.0 * h / n if n else None
    return {"group_n": ng, "hit_pct": clean(hit, 2),
            "hit_ci_lo": clean(100 * wilson_ci(hg, ng)[0], 2) if ng else None,
            "hit_ci_hi": clean(100 * wilson_ci(hg, ng)[1], 2) if ng else None,
            "base_hit_pct": clean(base, 2), "hit_edge_pp": clean(hit - base, 2) if hit is not None and base is not None else None}


# --------------------------------------------------------------------------
# strategy execution stats (study K)
# --------------------------------------------------------------------------
def strategy_summary(records, rng, years, boot=B_STRAT):
    """records: list of (dayno, theoretical_signed_bps, executable_signed_bps)."""
    days = {}
    n = hits = 0
    stheo = sexec = 0.0
    for d, theo, ex in records:
        st = days.get(d)
        if st is None:
            st = days[d] = [0, 0.0, 0.0]
        st[0] += 1
        st[1] += theo
        st[2] += ex
        n += 1
        stheo += theo
        sexec += ex
        if ex > 0:
            hits += 1
    if n < 10:
        return None
    mean_ex = sexec / n
    mean_th = stheo / n
    day_list = [st for st in days.values() if st[0] > 0]
    D = len(day_list)
    infl = [(st[2] - st[0] * mean_ex) / n for st in day_list]
    se = math.sqrt(D / (D - 1.0) * sum(v * v for v in infl)) if D > 1 else NAN
    p = two_sided_p(mean_ex / se) if se == se and se > 0 else None
    boots = []
    for _ in range(boot):
        nn = ss = 0.0
        for st in rng.choices(day_list, k=D):
            nn += st[0]
            ss += st[2]
        if nn > 0:
            boots.append(ss / nn)
    lo, hi = boot_ci(boots)
    out = {
        "trades": n, "days": D, "trades_per_year": clean(n / years if years > 0 else None, 1),
        "gross_theoretical_bps": clean(mean_th, 4),
        "entry_drag_bps": clean(mean_ex - mean_th, 4),
        "gross_executable_bps": clean(mean_ex, 4),
        "se": clean(se, 4), "p": clean(p, 6),
        "ci_lo": clean(lo, 4), "ci_hi": clean(hi, 4),
        "hit_pct": clean(100.0 * hits / n, 2),
        "break_even_cost_bps": clean(mean_ex, 4),
    }
    for c in COSTS_BPS:
        tag = str(c).replace(".", "_")
        out[f"net_{tag}_bps"] = clean(mean_ex - c, 4)
        out[f"net_annual_{tag}_bps"] = clean((mean_ex - c) * n / years if years > 0 else None, 1)
    return out


# --------------------------------------------------------------------------
# data container
# --------------------------------------------------------------------------
K_TO_TARGET = {3: "fwd_15m", 6: "fwd_30m", 12: "fwd_60m"}


class Data:
    def __init__(self):
        t0 = time.perf_counter()
        with (OUT / "features_5m.pkl").open("rb") as fh:
            P = pickle.load(fh)
        self.P = P
        self.ts = P["ts"]
        self.gidx = P["gidx"]
        self.sess = P["sess"]
        self.dayno = P["dayno"]
        self.split = P["split"]
        self.F = P["features"]
        self.T = P["targets"]
        self.feature_names = P["feature_names"]
        self.n_bars = len(self.ts)
        self.bars = load_bars5m()
        b = self.bars
        self.o, self.h, self.l, self.c, self.nraw = b["o"], b["h"], b["l"], b["c"], b["nraw"]
        self.start = b["start"]
        self.n_grid = b["n_grid"]
        self.gc = b["gclose"]
        self.gfilled = b["gfilled"]
        self.prefix = b["prefix"]
        self.go = array("d", [NAN]) * self.n_grid
        self.gh = array("d", [NAN]) * self.n_grid
        self.gl = array("d", [NAN]) * self.n_grid
        self.bar_at = array("i", [-1]) * self.n_grid
        for bi in range(self.n_bars):
            gi = self.gidx[bi]
            self.bar_at[gi] = bi
            self.go[gi] = self.o[bi]
            self.gh[gi] = self.h[bi]
            self.gl[gi] = self.l[bi]
        b1 = datetime(2019, 1, 1, tzinfo=UTC).timestamp()
        b2 = datetime(2023, 1, 1, tzinfo=UTC).timestamp()
        self.split_starts = [float(self.ts[0]), b1, b2]
        self.split_ends = [b1, b2, float(self.ts[-1]) + 300.0]
        self._sel_cache = {}
        self.load_s = round(time.perf_counter() - t0, 1)

    # ----- grid helpers ---------------------------------------------------
    def contig(self, a, b):
        if a < 0 or b >= self.n_grid or a > b:
            return False
        p = self.prefix
        return p[b + 1] - p[a] == b - a + 1

    # ----- eligible non-overlapping samples -------------------------------
    def eligible(self, i, s, k):
        t = self.ts[i]
        lo = self.split_starts[s] + (EMBARGO_SEC if s > 0 else 0.0)
        hi = self.split_ends[s] - (EMBARGO_SEC if s < 2 else 0.0)
        if t < lo - 1e-6 or t + k * 300.0 > hi + 1e-6:
            return False
        gi = self.gidx[i]
        end_gi = gi + k
        if end_gi >= self.n_grid:
            return False
        bi_end = self.bar_at[end_gi]
        return bi_end >= 0 and self.split[bi_end] == s

    def select(self, k, s, spacing=None):
        """Non-overlapping signal bars for horizon k in split s.

        Signals are anchored at the first eligible bar and then spaced by
        `spacing` (default k) 5-minute grid slots, so forward windows do not
        overlap. Requires valid target, target endpoint in the same split,
        and a 60-minute embargo at split boundaries.
        """
        spacing = spacing or k
        key = (k, s, spacing)
        cached = self._sel_cache.get(key)
        if cached is not None:
            return cached
        yarr = self.T[K_TO_TARGET[k]]
        split = self.split
        gidx = self.gidx
        out = []
        next_gi = -10 ** 9
        for i in range(self.n_bars):
            if split[i] != s:
                continue
            y = yarr[i]
            if y != y:
                continue
            gi = gidx[i]
            if gi < next_gi:
                continue
            if not self.eligible(i, s, k):
                continue
            out.append(i)
            next_gi = gi + spacing
        self._sel_cache[key] = out
        return out

    def split_years(self, s):
        return (self.split_ends[s] - self.split_starts[s]) / (365.25 * 86400.0)

    # ----- derived features ----------------------------------------------
    def compute_derived(self):
        """GSI gold-momentum proxy (prototype 0.1.0 rules on 5m bars) and ret_240m."""
        t0 = time.perf_counter()
        F = self.F
        r5 = F["ret_5m"]
        r15 = F["ret_15m"]
        r60 = F["ret_60m"]
        floors = [2.0, 3.0, 5.0]
        weights = [0.4, 0.35, 0.25]
        hist = [[deque(maxlen=30) for _ in range(6)] for _ in range(3)]
        srt = [[[] for _ in range(6)] for _ in range(3)]
        zs = [array("d", [NAN]) * self.n_bars for _ in range(3)]
        n = self.n_bars
        for i in range(n):
            sc = self.sess[i]
            a = r5[i]
            b = r15[i]
            c = r60[i]
            sub = [a, (b - a) if (b == b and a == a) else NAN, (c - b) if (c == c and b == b) else NAN]
            for j in range(3):
                v = sub[j]
                if v != v:
                    continue
                dq = hist[j][sc]
                sl = srt[j][sc]
                if len(dq) >= 30:
                    med = 0.5 * (sl[14] + sl[15])
                    dev = sorted(abs(x - med) for x in sl)
                    mad = 0.5 * (dev[14] + dev[15])
                    scale = max(1.4826 * mad, floors[j])
                    z = (v - med) / scale
                    if z > 3.0:
                        z = 3.0
                    elif z < -3.0:
                        z = -3.0
                    zs[j][i] = z
                if len(dq) == 30:
                    old = dq.popleft()
                    pos = bisect.bisect_left(sl, old)
                    sl.pop(pos)
                dq.append(v)
                bisect.insort(sl, v)
        raw = array("d", [NAN]) * n
        for i in range(n):
            z0 = zs[0][i]
            z1 = zs[1][i]
            z2 = zs[2][i]
            if z0 == z0 and z1 == z1 and z2 == z2:
                raw[i] = weights[0] * z0 + weights[1] * z1 + weights[2] * z2
        smooth = array("d", [NAN]) * n
        prev = NAN
        last_t = None
        for i in range(n):
            v = raw[i]
            if v != v:
                prev = NAN
                last_t = None
                continue
            t = self.ts[i]
            if prev != prev or last_t is None or (t - last_t) > 15 * 60:
                sm = v
            else:
                delta_min = (t - last_t) / 60.0
                alpha = 1.0 - 2.0 ** (-delta_min / 5.0)
                sm = alpha * v + (1.0 - alpha) * prev
            smooth[i] = sm
            prev = sm
            last_t = t
        # 4h (240m) trailing return at each bar
        r240 = array("d", [NAN]) * n
        gidx = self.gidx
        prefix = self.prefix
        gc = self.gc
        for i in range(n):
            gi = gidx[i]
            if gi >= 48 and prefix[gi + 1] - prefix[gi - 48] == 49:
                r240[i] = (gc[gi] / gc[gi - 48] - 1.0) * 1e4
        valid_raw = [i for i in range(n) if raw[i] == raw[i]]
        valid_sm = [i for i in range(n) if smooth[i] == smooth[i]]
        meta = {
            "valid_raw": len(valid_raw), "valid_smooth": len(valid_sm),
            "pct_smooth": clean(100.0 * len(valid_sm) / n, 2),
            "first_raw_utc": utc_iso(self.ts[valid_raw[0]]) if valid_raw else None,
            "first_smooth_utc": utc_iso(self.ts[valid_sm[0]]) if valid_sm else None,
            "smooth_mean": clean(sum(smooth[i] for i in valid_sm) / len(valid_sm), 4) if valid_sm else None,
            "smooth_std": None,
            "elapsed_s": round(time.perf_counter() - t0, 1),
            "definition": ("GSI gold-momentum baseline 0.1.0 proxy: subfeatures 0-5m (0.4), 5-15m (0.35), "
                           "15-60m (0.25), each robustly z-scored against the prior 30 same-session-class "
                           "observations (median / max(1.4826*MAD, floor 2/3/5 bps)), clipped +-3; "
                           "smoothed with half-life 5 min EMA reset after gaps >15 min."),
        }
        if valid_sm:
            mu = sum(smooth[i] for i in valid_sm) / len(valid_sm)
            meta["smooth_std"] = clean(math.sqrt(sum((smooth[i] - mu) ** 2 for i in valid_sm) / len(valid_sm)), 4)
        payload = {"gsi_raw": raw, "gsi_smooth": smooth, "ret_240m": r240, "meta": meta}
        tmp = OUT / "derived_features.pkl.tmp"
        with tmp.open("wb") as fh:
            pickle.dump(payload, fh, protocol=4)
        import os
        os.replace(tmp, OUT / "derived_features.pkl")
        write_json(OUT / "gsi_proxy_meta.json", meta)
        return payload

    def load_derived(self):
        p = OUT / "derived_features.pkl"
        if not p.exists():
            return self.compute_derived()
        with p.open("rb") as fh:
            return pickle.load(fh)


def save_study(name, payload):
    payload = dict(payload)
    payload["generated_utc"] = utc_iso(datetime.now(timezone.utc).timestamp())
    write_json(OUT / f"results_{name}.json", payload)
    print(f"[{name}] wrote results_{name}.json", flush=True)


def write_table(name, rows, fields=None):
    if not rows:
        print(f"  (no rows for {name})")
        return
    if fields is None:
        fields = list(rows[0].keys())
    write_csv(TABLES / name, [clean_row(r) for r in rows], fields)
    print(f"  wrote tables/{name} ({len(rows)} rows)", flush=True)

