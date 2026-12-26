"""Generate SVG charts for the GSI Step 0A historical research deliverables.

Stdlib only. Reads the tidy CSV tables and pickles under out/ and writes
self-contained SVG files to out/charts/.
"""
from __future__ import annotations

import csv
import json
import math
import pickle
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_common import CHARTS, OUT, TABLES, UTC  # noqa: E402

SPLIT_COLORS = {"train": "#1f77b4", "validation": "#d97706", "holdout": "#2e8b57"}
SPLIT_FILL = {"train": "#eef4fb", "validation": "#fdf4e7", "holdout": "#edf7f0"}
PALETTE = ["#1f77b4", "#d97706", "#2e8b57", "#b91c1c", "#6d28d9", "#0f766e", "#be185d", "#4b5563"]
GRID = "#e5e7eb"
AXIS = "#374151"
TEXT = "#111827"
MUTED = "#6b7280"


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def read_table(name):
    with (TABLES / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def fnum(v, default=None):
    try:
        x = float(v)
        return x if x == x else default
    except (TypeError, ValueError):
        return default


def nice_ticks(lo, hi, n=5):
    if lo == hi:
        return [lo]
    span = hi - lo
    raw = span / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if span / step <= n + 1:
            break
    start = math.ceil(lo / step - 1e-9) * step
    ticks = []
    v = start
    while v <= hi + step * 1e-6:
        ticks.append(round(v, 10))
        v += step
    return ticks


def fmt(v, nd=2):
    if v is None:
        return ""
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    if abs(v) >= 100:
        return f"{v:.1f}"
    return f"{v:.{nd}f}"


class Plot:
    def __init__(self, x0, y0, x1, y1, xlo, xhi, ylo, yhi, xlog=False):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.xlo, self.xhi, self.ylo, self.yhi = xlo, xhi, ylo, yhi
        self.xlog = xlog

    def sx(self, x):
        if self.xlog:
            lx, l0, l1 = math.log10(x), math.log10(self.xlo), math.log10(self.xhi)
            return self.x0 + (lx - l0) / (l1 - l0) * (self.x1 - self.x0)
        return self.x0 + (x - self.xlo) / (self.xhi - self.xlo) * (self.x1 - self.x0)

    def sy(self, y):
        return self.y1 - (y - self.ylo) / (self.yhi - self.ylo) * (self.y1 - self.y0)

    def frame(self, out, xticks=None, yticks=None, xfmt=None, yfmt=None, xlabel="", ylabel="", title=""):
        out.append(f'<rect x="{self.x0}" y="{self.y0}" width="{self.x1 - self.x0}" height="{self.y1 - self.y0}" fill="#ffffff" stroke="{AXIS}" stroke-width="1"/>')
        if yticks is None:
            yticks = nice_ticks(self.ylo, self.yhi, 5)
        if xticks is None:
            xticks = nice_ticks(self.xlo, self.xhi, 6)
        for t in yticks:
            if t < self.ylo - 1e-9 or t > self.yhi + 1e-9:
                continue
            y = self.sy(t)
            out.append(f'<line x1="{self.x0}" y1="{y:.1f}" x2="{self.x1}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
            out.append(f'<text x="{self.x0 - 6}" y="{y + 4:.1f}" font-size="11" fill="{MUTED}" text-anchor="end">{esc((xfmt or (lambda v: fmt(v)))(t))}</text>')
        for t in xticks:
            if t < self.xlo - 1e-9 or t > self.xhi + 1e-9:
                continue
            x = self.sx(t)
            out.append(f'<line x1="{x:.1f}" y1="{self.y0}" x2="{x:.1f}" y2="{self.y1}" stroke="{GRID}" stroke-width="1"/>')
            out.append(f'<text x="{x:.1f}" y="{self.y1 + 16}" font-size="11" fill="{MUTED}" text-anchor="middle">{esc((xfmt or (lambda v: fmt(v)))(t))}</text>')
        if xlabel:
            out.append(f'<text x="{(self.x0 + self.x1) / 2:.1f}" y="{self.y1 + 36}" font-size="12" fill="{TEXT}" text-anchor="middle">{esc(xlabel)}</text>')
        if ylabel:
            out.append(f'<text x="{self.x0 - 44}" y="{(self.y0 + self.y1) / 2:.1f}" font-size="12" fill="{TEXT}" text-anchor="middle" transform="rotate(-90 {self.x0 - 44} {(self.y0 + self.y1) / 2:.1f})">{esc(ylabel)}</text>')
        if title:
            out.append(f'<text x="{self.x0}" y="{self.y0 - 10}" font-size="13" font-weight="600" fill="{TEXT}">{esc(title)}</text>')

    def hline(self, out, y, color="#9ca3af", dash="4,3", width=1):
        if self.ylo <= y <= self.yhi:
            yy = self.sy(y)
            out.append(f'<line x1="{self.x0}" y1="{yy:.1f}" x2="{self.x1}" y2="{yy:.1f}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}"/>')

    def vline(self, out, x, color="#9ca3af", dash="4,3", width=1):
        if self.xlo <= x <= self.xhi:
            xx = self.sx(x)
            out.append(f'<line x1="{xx:.1f}" y1="{self.y0}" x2="{xx:.1f}" y2="{self.y1}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}"/>')

    def line(self, out, pts, color, width=2, dash=None, markers=False):
        seg = " ".join(f"{self.sx(x):.1f},{self.sy(y):.1f}" for x, y in pts if x is not None and y is not None)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<polyline points="{seg}" fill="none" stroke="{color}" stroke-width="{width}"{d}/>')
        if markers:
            for x, y in pts:
                if x is None or y is None:
                    continue
                out.append(f'<circle cx="{self.sx(x):.1f}" cy="{self.sy(y):.1f}" r="3" fill="{color}"/>')

    def bar(self, out, x, y, w, h, color, opacity=1.0, stroke=None):
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0.5, w):.1f}" height="{max(0.5, h):.1f}" fill="{color}" opacity="{opacity}"' + (f' stroke="{stroke}" stroke-width="1"' if stroke else "") + "/>")

    def dot(self, out, x, y, color, r=3.5):
        out.append(f'<circle cx="{self.sx(x):.1f}" cy="{self.sy(y):.1f}" r="{r}" fill="{color}"/>')

    def errbar(self, out, x, ylo, yhi, color, half=4):
        xx = self.sx(x)
        y1, y2 = self.sy(ylo), self.sy(yhi)
        out.append(f'<line x1="{xx:.1f}" y1="{y1:.1f}" x2="{xx:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="1.4"/>')
        out.append(f'<line x1="{xx - half:.1f}" y1="{y1:.1f}" x2="{xx + half:.1f}" y2="{y1:.1f}" stroke="{color}" stroke-width="1.4"/>')
        out.append(f'<line x1="{xx - half:.1f}" y1="{y2:.1f}" x2="{xx + half:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="1.4"/>')


def legend(out, x, y, items, cols=1, dx=150, dy=18, size=11):
    for i, (label, color) in enumerate(items):
        cx = x + (i % cols) * dx
        cy = y + (i // cols) * dy
        out.append(f'<rect x="{cx}" y="{cy - 9}" width="12" height="10" fill="{color}"/>')
        out.append(f'<text x="{cx + 17}" y="{cy}" font-size="{size}" fill="{TEXT}">{esc(label)}</text>')


def wrap_svg(w, h, body, title):
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="Segoe UI, Arial, Helvetica, sans-serif">')
    return "\n".join([head, f"<title>{esc(title)}</title>", f'<rect width="{w}" height="{h}" fill="#ffffff"/>'] + body + ["</svg>"])


def save(name, w, h, body, title):
    path = CHARTS / name
    path.write_text(wrap_svg(w, h, body, title), encoding="utf-8")
    print(f"wrote charts/{name} ({path.stat().st_size} bytes)", flush=True)


# --------------------------------------------------------------------------
# 1. price history
# --------------------------------------------------------------------------
def chart_price():
    rows = read_table("daily_bars.csv")
    pts = [(date.fromisoformat(r["day"]), fnum(r["close"])) for r in rows if fnum(r["close"]) is not None]
    pts = [(d, c) for d, c in pts if c is not None]
    d0, d1 = pts[0][0], pts[-1][0]
    lo = min(c for _, c in pts) * 0.95
    hi = max(c for _, c in pts) * 1.05
    out = []
    W, H = 1040, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">XAUUSD Tick50-derived daily close (17:00 ET trading days), 2013-07-24 to 2026-09-07</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Source: XAUUSD_Tick50_All.csv (50-tick bars) aggregated to UTC 5m bars, then to 17:00 ET trading days. Chronological splits shaded.</text>')
    p = Plot(70, 70, 1000, 360, d0.toordinal(), d1.toordinal(), lo, hi)
    # split shading
    for s, a, b in (("train", date(2013, 7, 24), date(2018, 12, 31)),
                    ("validation", date(2019, 1, 1), date(2022, 12, 31)),
                    ("holdout", date(2023, 1, 1), date(2026, 9, 7))):
        xa, xb = p.sx(a.toordinal()), p.sx(b.toordinal())
        out.append(f'<rect x="{xa:.1f}" y="{p.y0}" width="{xb - xa:.1f}" height="{p.y1 - p.y0}" fill="{SPLIT_FILL[s]}" opacity="0.7"/>')
        out.append(f'<text x="{(xa + xb) / 2:.1f}" y="{p.y0 + 16}" font-size="11" fill="{SPLIT_COLORS[s]}" text-anchor="middle" font-weight="600">{s}</text>')
    years = list(range(2014, 2027))
    p.frame(out, xticks=[date(y, 1, 1).toordinal() for y in years], xfmt=lambda t: str(date.fromordinal(int(t)).year),
            yfmt=lambda v: f"{v:,.0f}", xlabel="Year (UTC)", ylabel="USD per troy ounce")
    p.line(out, [(d.toordinal(), c) for d, c in pts], "#1f2937", width=1.6)
    # annotations
    hi_d, hi_c = max(pts, key=lambda x: x[1])
    lo_d, lo_c = min(pts, key=lambda x: x[1])
    p.dot(out, hi_d.toordinal(), hi_c, "#b91c1c", 4)
    out.append(f'<text x="{p.sx(hi_d.toordinal()) - 8:.1f}" y="{p.sy(hi_c) - 8:.1f}" font-size="11" fill="#b91c1c" text-anchor="end">High {hi_c:,.2f} ({hi_d})</text>')
    p.dot(out, lo_d.toordinal(), lo_c, "#1d4ed8", 4)
    out.append(f'<text x="{p.sx(lo_d.toordinal()) + 8:.1f}" y="{p.sy(lo_c) + 16:.1f}" font-size="11" fill="#1d4ed8">Low {lo_c:,.2f} ({lo_d})</text>')
    # 2026-01-30 annotation
    for d, c in pts:
        if d == date(2026, 1, 30):
            p.dot(out, d.toordinal(), c, "#b91c1c", 4)
            out.append(f'<text x="{p.sx(d.toordinal()) - 10:.1f}" y="{p.sy(c) + 26:.1f}" font-size="11" fill="#b91c1c" text-anchor="end">2026-01-30 close {c:,.2f} (-11.39%)</text>')
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Daily close = last 5m bar close in the 17:00 ET trading-day bucket; first (2013-07-24) and last (2026-09-07) buckets are partial. Not adjusted for costs or roll.</text>')
    save("price_history.svg", W, H, out, "Tick50-derived daily gold price history")


# --------------------------------------------------------------------------
# 2. gaps by year
# --------------------------------------------------------------------------
def chart_gaps():
    rows = read_table("quality_by_year.csv")
    years = [r["year"] for r in rows]
    vals = [fnum(r["gap_5_30m_pct"], 0.0) for r in rows]
    out = []
    W, H = 960, 400
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Intraday 5–30 minute gaps by year (share of 5m transitions)</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Gap = consecutive filled 5m bars 5–30 minutes apart inside the same 17:00 ET trading day. Early era (2013–2015) is materially gappier.</text>')
    p = Plot(70, 70, 930, 340, -0.5, len(years) - 0.5, 0, max(vals) * 1.2)
    p.frame(out, xticks=list(range(len(years))), xfmt=lambda i: years[int(round(i))] if 0 <= int(round(i)) < len(years) else "",
            yfmt=lambda v: f"{v:.0f}%", xlabel="Year (UTC)", ylabel="Share of transitions")
    bw = 0.62
    for i, v in enumerate(vals):
        x = p.sx(i - bw / 2)
        y = p.sy(v)
        col = "#b91c1c" if i < 3 else "#1f77b4"
        p.bar(out, x, y, p.sx(i + bw / 2) - x, p.y1 - y, col, opacity=0.85)
        out.append(f'<text x="{p.sx(i):.1f}" y="{y - 5:.1f}" font-size="10" fill="{TEXT}" text-anchor="middle">{v:.2f}%</text>')
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Red = 2013–2015 early era (7.5%, 12.9%, 10.4%); 2016+ falls below 3.1% and reaches 0.00% in 2025–2026.</text>')
    save("gaps_by_year.svg", W, H, out, "Intraday gap rate by year")


# --------------------------------------------------------------------------
# 3. return distributions
# --------------------------------------------------------------------------
def chart_returns():
    with (OUT / "features_5m.pkl").open("rb") as fh:
        P = pickle.load(fh)
    r5 = [v * 1e4 for v in P["features"]["ret_5m"] if v == v]
    daily = read_table("daily_bars.csv")
    full = [r for r in daily if r["partial"] == "False"]
    closes = [fnum(r["close"]) for r in full]
    rd = [(closes[i] / closes[i - 1] - 1.0) * 100.0 for i in range(1, len(closes))]
    out = []
    W, H = 1040, 420
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Return distributions: 5-minute bars (left) and full trading days (right)</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Histograms clipped for display; normal overlay uses full-sample mean and standard deviation. Both series are strongly leptokurtic.</text>')

    def panel(x0, y0, x1, y1, vals, clip, nbins, title, xlabel, color):
        mean = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
        lo, hi = -clip, clip
        bw = (hi - lo) / nbins
        counts = [0] * nbins
        for v in vals:
            if lo <= v < hi:
                counts[int((v - lo) / bw)] += 1
        dens = [c / (len(vals) * bw) for c in counts]
        ymax = max(max(dens), 1.0 / (sd * math.sqrt(2 * math.pi))) * 1.15
        p = Plot(x0, y0, x1, y1, lo, hi, 0, ymax)
        p.frame(out, yticks=nice_ticks(0, ymax, 4), xfmt=lambda v: f"{v:g}", yfmt=lambda v: f"{v:.3f}",
                xlabel=xlabel, ylabel="Density", title=title)
        for i, d in enumerate(dens):
            xa = p.sx(lo + i * bw)
            xb = p.sx(lo + (i + 1) * bw)
            p.bar(out, xa, p.sy(d), xb - xa, p.y1 - p.sy(d), color, opacity=0.75)
        npts = 200
        pts = []
        for i in range(npts + 1):
            x = lo + (hi - lo) * i / npts
            y = math.exp(-0.5 * ((x - mean) / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
            pts.append((x, y))
        p.line(out, pts, "#111827", width=1.8)
        out.append(f'<text x="{x0 + 8}" y="{y0 + 16}" font-size="11" fill="{TEXT}">n={len(vals):,}  mean={mean:.4f}  sd={sd:.4f}  min={min(vals):.2f}  max={max(vals):.2f}</text>')

    panel(70, 80, 510, 350, r5, 40.0, 80, "5m close-to-close returns (bps)", "Return (bps, clipped ±40)", "#1f77b4")
    panel(590, 80, 1010, 350, rd, 6.0, 60, "Daily close-to-close returns (%)", "Return (%, clipped ±6)", "#2e8b57")
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">5m returns: n=872,206, excess kurtosis 64.68, min −385.8 bps, max +298.2 bps. Daily returns: n=3,336, excess kurtosis 9.6, min −11.39%, max +5.86%.</text>')
    save("return_distribution.svg", W, H, out, "Return distributions")


# --------------------------------------------------------------------------
# 4. autocorrelation
# --------------------------------------------------------------------------
def chart_autocorr():
    rows = read_table("A_autocorr.csv")
    lags = sorted({int(r["lag_bars"]) for r in rows})
    by = defaultdict(dict)
    for r in rows:
        by[r["split"]][int(r["lag_bars"])] = fnum(r["autocorr"])
    out = []
    W, H = 960, 410
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">5-minute return autocorrelation by lag and split</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Overlapping pairs for lag &gt; 1 (naive SE ≈ 0.0018–0.0021); lag-1 negative autocorrelation is present in train and validation but vanishes in holdout.</text>')
    ymax = max(abs(v) for d in by.values() for v in d.values() if v is not None) * 1.25
    p = Plot(70, 70, 930, 350, 0, len(lags) - 1, -ymax, ymax)
    p.frame(out, xticks=list(range(len(lags))), xfmt=lambda i: f"{lags[int(round(i))] * 5}m" if 0 <= int(round(i)) < len(lags) else "",
            yfmt=lambda v: f"{v:+.3f}", xlabel="Lag (minutes; categorical spacing)", ylabel="Autocorrelation")
    p.hline(out, 0, color="#374151", dash="2,2")
    for s in ("train", "validation", "holdout"):
        pts = [(i, by[s].get(lag)) for i, lag in enumerate(lags)]
        p.line(out, pts, SPLIT_COLORS[s], width=1.8, markers=True)
    legend(out, 640, 86, [("train", SPLIT_COLORS["train"]), ("validation", SPLIT_COLORS["validation"]), ("holdout", SPLIT_COLORS["holdout"])], cols=3, dx=100)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Lag 1 (5m): train −0.0193, validation −0.0252, holdout +0.0013. Variance ratios at 10–15m are below 1 in all three splits (see A_variance_ratio.csv).</text>')
    save("autocorrelation.svg", W, H, out, "Autocorrelation by lag and split")


# --------------------------------------------------------------------------
# 5. IC summary
# --------------------------------------------------------------------------
def chart_ic():
    rows = read_table("B_horizon_ic.csv")
    feats = ["ret_5m", "ret_15m", "ret_30m", "ret_60m", "ret_120m"]
    out = []
    W, H = 1040, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Momentum feature IC (Pearson) with day-block bootstrap 95% CI</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Non-overlapping samples; error bars are day-block bootstrap CIs. Train-positive 60m momentum does not replicate in validation or holdout.</text>')

    def panel(x0, y0, x1, y1, horizon, title):
        sub = [r for r in rows if r["horizon"] == horizon]
        vals = [fnum(r["pearson"]) for r in sub if fnum(r["pearson"]) is not None]
        los = [fnum(r["ci_lo"]) for r in sub if fnum(r["ci_lo"]) is not None]
        his = [fnum(r["ci_hi"]) for r in sub if fnum(r["ci_hi"]) is not None]
        ymax = max(max(abs(v) for v in vals), max(abs(v) for v in los + his)) * 1.2
        p = Plot(x0, y0, x1, y1, -0.5, len(feats) - 0.5, -ymax, ymax)
        p.frame(out, xticks=list(range(len(feats))), xfmt=lambda i: feats[int(round(i))].replace("ret_", "") if 0 <= int(round(i)) < len(feats) else "",
                yfmt=lambda v: f"{v:+.3f}", xlabel="Trailing return feature", ylabel="Pearson IC", title=title)
        p.hline(out, 0, color="#374151", dash="2,2")
        bw = 0.24
        for fi, feat in enumerate(feats):
            for si, s in enumerate(("train", "validation", "holdout")):
                r = next((x for x in sub if x["feature"] == feat and x["split"] == s), None)
                if not r:
                    continue
                v = fnum(r["pearson"])
                lo, hi = fnum(r["ci_lo"]), fnum(r["ci_hi"])
                xc = fi + (si - 1) * bw
                xa = p.sx(xc - bw * 0.42)
                xb = p.sx(xc + bw * 0.42)
                if v >= 0:
                    p.bar(out, xa, p.sy(v), xb - xa, p.sy(0) - p.sy(v), SPLIT_COLORS[s], opacity=0.85)
                else:
                    p.bar(out, xa, p.sy(0), xb - xa, p.sy(v) - p.sy(0), SPLIT_COLORS[s], opacity=0.85)
                if lo is not None and hi is not None:
                    p.errbar(out, xc, lo, hi, "#111827", half=3)
        legend(out, x0 + 10, y0 + 16, [("train", SPLIT_COLORS["train"]), ("validation", SPLIT_COLORS["validation"]), ("holdout", SPLIT_COLORS["holdout"])], cols=3, dx=90)

    panel(70, 85, 510, 350, "30m", "Forward horizon: 30 minutes")
    panel(590, 85, 1010, 350, "60m", "Forward horizon: 60 minutes")
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Spearman ICs are similar or slightly more negative (see B_horizon_ic.csv). Directional hit rates are 47.7–49.7% across all splits and horizons.</text>')
    save("ic_summary.svg", W, H, out, "Momentum IC summary")


# --------------------------------------------------------------------------
# 6. cost sensitivity
# --------------------------------------------------------------------------
def chart_cost():
    rows = read_table("K_cost_sensitivity.csv")
    strategies = ["gsi_mom_smooth", "mom30_sign", "mom30_quintile", "breakout60_longshort", "failed_breakout60_short", "mom30_highvol_sign"]
    labels = {"gsi_mom_smooth": "GSI proxy", "mom30_sign": "mom30 sign", "mom30_quintile": "mom30 quintile",
              "breakout60_longshort": "breakout60", "failed_breakout60_short": "failed breakout", "mom30_highvol_sign": "mom30 high-vol"}
    out = []
    W, H = 1040, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Break-even cost and net return after costs (executable next-open entries)</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Left: gross executable bps per trade = break-even round-trip cost. Right: holdout net bps per trade vs assumed round-trip cost.</text>')
    # left: grouped bars of gross executable bps by strategy x split (30m horizon; gsi 30m)
    sub = [r for r in rows if r["horizon"] == "30m" and r["strategy"] in strategies]
    vals = [fnum(r["gross_executable_bps"], 0.0) for r in sub]
    ymax = max(max(vals), 0.5) * 1.25
    p = Plot(70, 85, 560, 350, -0.5, len(strategies) - 0.5, min(0, min(vals) * 1.15), ymax)
    p.frame(out, xticks=list(range(len(strategies))), xfmt=lambda i: labels[strategies[int(round(i))]] if 0 <= int(round(i)) < len(strategies) else "",
            yfmt=lambda v: f"{v:+.2f}", xlabel="Strategy (30m horizon)", ylabel="Gross executable bps / trade", title="Break-even cost by split")
    p.hline(out, 0, color="#374151", dash="2,2")
    for c, col in ((0.5, "#9ca3af"), (1.0, "#6b7280"), (2.0, "#374151")):
        p.hline(out, c, color=col, dash="5,3")
        out.append(f'<text x="{p.x1 - 4}" y="{p.sy(c) - 3:.1f}" font-size="9" fill="{col}" text-anchor="end">{c:g} bp cost</text>')
    bw = 0.25
    for fi, st in enumerate(strategies):
        for si, s in enumerate(("train", "validation", "holdout")):
            r = next((x for x in sub if x["strategy"] == st and x["split"] == s), None)
            if not r:
                continue
            v = fnum(r["gross_executable_bps"], 0.0)
            xc = fi + (si - 1) * bw
            xa, xb = p.sx(xc - bw * 0.42), p.sx(xc + bw * 0.42)
            if v >= 0:
                p.bar(out, xa, p.sy(v), xb - xa, p.sy(0) - p.sy(v), SPLIT_COLORS[s], opacity=0.85)
            else:
                p.bar(out, xa, p.sy(0), xb - xa, p.sy(v) - p.sy(0), SPLIT_COLORS[s], opacity=0.85)
    legend(out, 80, 100, [("train", SPLIT_COLORS["train"]), ("validation", SPLIT_COLORS["validation"]), ("holdout", SPLIT_COLORS["holdout"])], cols=3, dx=85)
    # right: holdout net bps vs cost
    costs = [0.0, 0.5, 1.0, 2.0, 3.0, 5.0]
    keys = ["gross_executable_bps", "net_0_5_bps", "net_1_0_bps", "net_2_0_bps", "net_3_0_bps", "net_5_0_bps"]
    series = []
    for st in ("gsi_mom_smooth", "mom30_sign", "failed_breakout60_short", "breakout60_longshort"):
        r = next((x for x in rows if x["strategy"] == st and x["horizon"] == "30m" and x["split"] == "holdout"), None)
        if r:
            series.append((labels[st], [(c, fnum(r[k], 0.0)) for c, k in zip(costs, keys)]))
    ymin = min(min(y for _, y in pts) for _, pts in series) * 1.1
    ymax2 = max(max(y for _, y in pts) for _, pts in series) * 1.15
    p2 = Plot(640, 85, 1010, 350, 0, 5, ymin, max(ymax2, 0.2))
    p2.frame(out, xticks=costs, xfmt=lambda v: f"{v:g}", yfmt=lambda v: f"{v:+.2f}", xlabel="Assumed round-trip cost (bps)", ylabel="Holdout net bps / trade", title="Holdout net return vs cost")
    p2.hline(out, 0, color="#374151", dash="2,2")
    for i, (lab, pts) in enumerate(series):
        p2.line(out, pts, PALETTE[i], width=1.8, markers=True)
    legend(out, 650, 100, [(lab, PALETTE[i]) for i, (lab, _) in enumerate(series)], cols=2, dx=170, dy=17)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Every strategy has a break-even cost below 0.7 bps; at 1 bp round-trip every split is negative. Spread in the raw data is a 0.0 placeholder, so costs are explicit scenarios.</text>')
    save("cost_sensitivity.svg", W, H, out, "Cost sensitivity and break-even cost")


# --------------------------------------------------------------------------
# 7. equity curves
# --------------------------------------------------------------------------
def chart_equity():
    rows = read_table("K_equity_curves.csv")
    keys = [("gsi_mom_smooth", "GSI proxy 30m"), ("mom30_sign", "mom30 sign 30m"),
            ("breakout60_longshort", "breakout60 30m"), ("failed_breakout60_short", "failed breakout 30m")]
    out = []
    W, H = 1100, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Cumulative net P&amp;L after 1 bp round-trip cost, by split (bps per trade summed)</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Executable next-open entries, non-overlapping windows. Each split starts at zero; y-axis differs by panel.</text>')
    panels = [("train", 70, 360), ("validation", 400, 690), ("holdout", 730, 1020)]
    for s, x0, x1 in panels:
        series = []
        for st, lab in keys:
            sub = [r for r in rows if r["split"] == s and r["strategy"] == st and r["horizon"] == "30m"]
            if not sub:
                continue
            pts = [(i, fnum(r["cum_net_1bp_bps"], 0.0)) for i, r in enumerate(sub)]
            series.append((lab, pts, sub[-1]["day"], fnum(sub[-1]["cum_net_1bp_bps"], 0.0)))
        ymin = min(min(y for _, y in pts) for _, pts, _, _ in series) * 1.08
        ymax = max(max(y for _, y in pts) for _, pts, _, _ in series) * 1.08
        if ymax <= 0:
            ymax = abs(ymin) * 0.08
        n = max(len(pts) for _, pts, _, _ in series)
        p = Plot(x0, 85, x1, 350, 0, max(1, n - 1), ymin, ymax)
        p.frame(out, xticks=nice_ticks(0, n - 1, 4), xfmt=lambda v: f"{int(v)}", yfmt=lambda v: f"{v:,.0f}",
                xlabel="Trading days in split", ylabel="Cumulative net bps", title=f"{s} ({series[0][2][:4]}–{series[-1][2][:4]})" if series else s)
        p.hline(out, 0, color="#374151", dash="2,2")
        for i, (lab, pts, _, _) in enumerate(series):
            p.line(out, pts, PALETTE[i], width=1.7)
        legend(out, x0 + 8, 104, [(f"{lab}: {end:,.0f}", PALETTE[i]) for i, (lab, _, _, end) in enumerate(series)], cols=1, dx=200, dy=15, size=10)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">At 1 bp cost every curve bleeds; the holdout failed-breakout short is the only positive gross holdout rule, but it was negative in train and validation.</text>')
    save("equity_curves.svg", W, H, out, "Cumulative net equity curves")


# --------------------------------------------------------------------------
# 8. GSI proxy
# --------------------------------------------------------------------------
def chart_gsi():
    with (OUT / "derived_features.pkl").open("rb") as fh:
        D = pickle.load(fh)
    sm = [v for v in D["gsi_smooth"] if v == v]
    rows = read_table("G_gsi_proxy.csv")
    out = []
    W, H = 1040, 420
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">GSI gold-momentum baseline 0.1.0 historical proxy: distribution and directional hit rate</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Proxy uses the prototype rules on 5m bars (prior 30 same-session-class observations, robust median/MAD, clip ±3, 5m half-life EMA).</text>')
    # histogram
    lo, hi, nb = -3.0, 3.0, 60
    bw = (hi - lo) / nb
    counts = [0] * nb
    for v in sm:
        if lo <= v < hi:
            counts[int((v - lo) / bw)] += 1
    ymax = max(counts) * 1.15
    p = Plot(70, 85, 510, 350, lo, hi, 0, ymax)
    p.frame(out, yfmt=lambda v: f"{v:,.0f}", xlabel="Smoothed GSI proxy score (z-like units)", ylabel="Bars", title="Distribution of smoothed proxy")
    for i, c in enumerate(counts):
        xa, xb = p.sx(lo + i * bw), p.sx(lo + (i + 1) * bw)
        p.bar(out, xa, p.sy(c), xb - xa, p.y1 - p.sy(c), "#6d28d9", opacity=0.75)
    p.vline(out, 0, color="#111827", dash="3,3")
    sm_mean = sum(sm) / len(sm)
    sm_sd = math.sqrt(sum((v - sm_mean) ** 2 for v in sm) / len(sm))
    out.append(f'<text x="{p.x0 + 8}" y="{p.y0 + 16}" font-size="11" fill="{TEXT}">n={len(sm):,}  mean={sm_mean:.4f}  sd={sm_sd:.4f}</text>')
    # hit rate bars
    horizons = ["15m", "30m", "60m"]
    p2 = Plot(590, 85, 1010, 350, -0.5, len(horizons) - 0.5, 44, 54)
    p2.frame(out, xticks=list(range(len(horizons))), xfmt=lambda i: horizons[int(round(i))] if 0 <= int(round(i)) < len(horizons) else "",
             yfmt=lambda v: f"{v:.0f}%", xlabel="Forward horizon", ylabel="Directional hit rate", title="Hit rate vs 50% (Wilson 95% CI)")
    p2.hline(out, 50, color="#374151", dash="3,3")
    bw2 = 0.25
    for hi_, h in enumerate(horizons):
        for si, s in enumerate(("train", "validation", "holdout")):
            r = next((x for x in rows if x["split"] == s and x["horizon"] == h), None)
            if not r:
                continue
            v = fnum(r["hit_pct"])
            lo_, hi_ = fnum(r["hit_ci_lo"]), fnum(r["hit_ci_hi"])
            xc = hi_ + (si - 1) * bw2
            xa, xb = p2.sx(xc - bw2 * 0.42), p2.sx(xc + bw2 * 0.42)
            p2.bar(out, xa, p2.sy(v), xb - xa, p2.sy(44) - p2.sy(v), SPLIT_COLORS[s], opacity=0.85)
            if lo_ is not None and hi_ is not None:
                p2.errbar(out, xc, lo_, hi_, "#111827", half=3)
    legend(out, 600, 100, [("train", SPLIT_COLORS["train"]), ("validation", SPLIT_COLORS["validation"]), ("holdout", SPLIT_COLORS["holdout"])], cols=3, dx=85)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Hit rate is below 50% and below the unconditional up-share (49.6–51.6%) in every split and horizon; mean signed executable return is at most +0.09 bps per trade.</text>')
    save("gsi_proxy.svg", W, H, out, "GSI proxy distribution and hit rate")


# --------------------------------------------------------------------------
# 9. session profile
# --------------------------------------------------------------------------
def chart_session():
    rows = read_table("F_session.csv")
    hourly = read_table("F_hourly.csv")
    sessions = ["asia", "london", "overlap", "new_york", "off_hours"]
    out = []
    W, H = 1040, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Session and time-of-day profile (30m forward returns and momentum hit rate)</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Left: mean 30m forward return by GSI session class and split. Right: holdout momentum hit rate (sign of ret_30m vs fwd_30m) by ET hour.</text>')
    vals = [fnum(r["mean_bps"]) for r in rows if r["session"] in sessions and fnum(r["mean_bps"]) is not None]
    ymax = max(abs(v) for v in vals) * 1.25
    p = Plot(70, 85, 520, 350, -0.5, len(sessions) - 0.5, -ymax, ymax)
    p.frame(out, xticks=list(range(len(sessions))), xfmt=lambda i: sessions[int(round(i))].replace("_", " ") if 0 <= int(round(i)) < len(sessions) else "",
            yfmt=lambda v: f"{v:+.2f}", xlabel="Session class (ET)", ylabel="Mean 30m forward return (bps)", title="Mean 30m forward return by session")
    p.hline(out, 0, color="#374151", dash="2,2")
    bw = 0.25
    for fi, sess in enumerate(sessions):
        for si, s in enumerate(("train", "validation", "holdout")):
            r = next((x for x in rows if x["session"] == sess and x["split"] == s), None)
            if not r:
                continue
            v = fnum(r["mean_bps"], 0.0)
            xc = fi + (si - 1) * bw
            xa, xb = p.sx(xc - bw * 0.42), p.sx(xc + bw * 0.42)
            if v >= 0:
                p.bar(out, xa, p.sy(v), xb - xa, p.sy(0) - p.sy(v), SPLIT_COLORS[s], opacity=0.85)
            else:
                p.bar(out, xa, p.sy(0), xb - xa, p.sy(v) - p.sy(0), SPLIT_COLORS[s], opacity=0.85)
    legend(out, 80, 100, [("train", SPLIT_COLORS["train"]), ("validation", SPLIT_COLORS["validation"]), ("holdout", SPLIT_COLORS["holdout"])], cols=3, dx=85)
    # hourly holdout hit rate
    sub = [r for r in hourly if r["split"] == "holdout" and fnum(r["mom_hit_pct"]) is not None]
    sub.sort(key=lambda r: int(r["et_hour"]))
    p2 = Plot(600, 85, 1010, 350, 0, 23, 44, 54)
    p2.frame(out, xticks=list(range(0, 24, 2)), xfmt=lambda v: f"{int(v):02d}", yfmt=lambda v: f"{v:.0f}%",
             xlabel="ET hour of signal bar", ylabel="Momentum hit rate", title="Holdout momentum hit rate by ET hour")
    p2.hline(out, 50, color="#374151", dash="3,3")
    p2.line(out, [(int(r["et_hour"]), fnum(r["mom_hit_pct"])) for r in sub], "#2e8b57", width=1.8, markers=True)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">Off-hours (17:00–19:00 ET) mean is +0.83 bps train, −0.08 validation, +0.92 holdout (not consistent). Hourly hit rates hover around 47–51% with no stable edge.</text>')
    save("session_profile.svg", W, H, out, "Session and hourly profile")


# --------------------------------------------------------------------------
# 10. year stability
# --------------------------------------------------------------------------
def chart_year_stability():
    rows = read_table("L_year_stability.csv")
    years = sorted({int(r["year"]) for r in rows})
    out = []
    W, H = 1040, 430
    out.append(f'<text x="24" y="26" font-size="16" font-weight="700" fill="{TEXT}">Year-by-year stability of key momentum signals</text>')
    out.append(f'<text x="24" y="44" font-size="11" fill="{MUTED}">Left: Pearson IC by calendar year (non-overlapping samples). Right: mean signed executable bps per trade for directional rules.</text>')
    sigs = [("ret_5m_ic_fwd15", "ret_5m → fwd 15m", "#1f77b4"),
            ("ret_30m_ic_fwd30", "ret_30m → fwd 30m", "#d97706"),
            ("gsi_smooth_ic_fwd30", "GSI proxy → fwd 30m", "#6d28d9")]
    by = defaultdict(dict)
    for r in rows:
        by[r["signal"]][int(r["year"])] = fnum(r["pearson"])
    vals = [v for s, _, _ in sigs for v in by[s].values() if v is not None]
    ymax = max(abs(v) for v in vals) * 1.25
    p = Plot(70, 85, 520, 350, years[0] - 0.5, years[-1] + 0.5, -ymax, ymax)
    p.frame(out, xticks=years, xfmt=lambda v: str(int(v)), yfmt=lambda v: f"{v:+.3f}", xlabel="Calendar year", ylabel="Pearson IC", title="IC by year")
    p.hline(out, 0, color="#374151", dash="2,2")
    for s, lab, col in sigs:
        p.line(out, [(y, by[s].get(y)) for y in years], col, width=1.7, markers=True)
    legend(out, 80, 100, [(lab, col) for _, lab, col in sigs], cols=1, dx=180, dy=16, size=10)
    # right: signed executable bps
    sigs2 = [("gsi_smooth_dir_exec_fwd30", "GSI proxy long/short 30m", "#6d28d9"),
             ("mom30_sign_exec_fwd30", "mom30 sign 30m", "#d97706")]
    by2 = defaultdict(dict)
    for r in rows:
        by2[r["signal"]][int(r["year"])] = fnum(r["mean_signed_exec_bps"])
    vals2 = [v for s, _, _ in sigs2 for v in by2[s].values() if v is not None]
    ymax2 = max(abs(v) for v in vals2) * 1.25
    p2 = Plot(600, 85, 1010, 350, years[0] - 0.5, years[-1] + 0.5, -ymax2, ymax2)
    p2.frame(out, xticks=years, xfmt=lambda v: str(int(v)), yfmt=lambda v: f"{v:+.2f}", xlabel="Calendar year", ylabel="Mean signed executable bps", title="Directional rule P&L by year")
    p2.hline(out, 0, color="#374151", dash="2,2")
    for s, lab, col in sigs2:
        p2.line(out, [(y, by2[s].get(y)) for y in years], col, width=1.7, markers=True)
    legend(out, 610, 100, [(lab, col) for _, lab, col in sigs2], cols=1, dx=180, dy=16, size=10)
    out.append(f'<text x="24" y="{H - 14}" font-size="10" fill="{MUTED}">IC signs flip repeatedly across years; 2026 (gold bull run) is the only strongly positive year for the GSI proxy directional rule (+0.57 bps/trade).</text>')
    save("year_stability.svg", W, H, out, "Year-by-year stability")


def main():
    CHARTS.mkdir(parents=True, exist_ok=True)
    chart_price()
    chart_gaps()
    chart_returns()
    chart_autocorr()
    chart_ic()
    chart_cost()
    chart_equity()
    chart_gsi()
    chart_session()
    chart_year_stability()
    print("charts complete", flush=True)


if __name__ == "__main__":
    main()
