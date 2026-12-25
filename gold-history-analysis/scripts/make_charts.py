"""Render lightweight SVG charts for the XAUUSD history report (stdlib only)."""
from __future__ import annotations

import csv
import json
import math
import pickle
import sys
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, TABLES, ny_parts  # noqa: E402

CHARTS = OUT / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)
INK = "#1f2937"
MUTED = "#6b7280"
GRID = "#e5e7eb"
BLUE = "#2563eb"
RED = "#dc2626"
GREEN = "#16a34a"
ORANGE = "#f59e0b"
PALE = "#e5e7eb"


def esc(s) -> str:
    return escape(str(s))


def svg(w: int, h: int, body: list[str]) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="12">\n'
            + "\n".join(body) + "\n</svg>\n")


def text(x, y, s, anchor="start", size=12, fill=INK, weight="normal", extra="") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" fill="{fill}" font-weight="{weight}" {extra}>{esc(s)}</text>'


def line(x1, y1, x2, y2, stroke=GRID, sw=1, dash=None) -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw}"{d}/>'


def rect(x, y, w, h, fill, stroke="none", sw=0, opacity=1.0, rx=0) -> str:
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0.1, w):.1f}" height="{max(0.1, h):.1f}" '
            f'fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{sw}" rx="{rx}"/>')


def poly(points, stroke, sw=2, fill="none", opacity=1.0) -> str:
    p = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polyline points="{p}" fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"/>'


def chart_title(body, title, subtitle=None, w=980):
    body.append(text(20, 26, title, size=17, weight="600"))
    if subtitle:
        body.append(text(20, 46, subtitle, size=11, fill=MUTED))


def write_svg(name: str, content: str) -> None:
    (CHARTS / name).write_text(content, encoding="utf-8")


def price_drawdown() -> None:
    rows = [r for r in csv.DictReader((TABLES / "daily_prices.csv").open(encoding="utf-8")) if r["partial"] != "True"]
    dates = [date.fromisoformat(r["trading_date"]) for r in rows]
    closes = [float(r["close"]) for r in rows]
    d0, d1 = dates[0], dates[-1]
    span = max(1, (d1 - d0).days)
    w, h = 980, 560
    L, R = 70, 24
    top1, bot1 = 62, 360
    top2, bot2 = 418, 520
    def x_of(d): return L + (d - d0).days / span * (w - L - R)
    pmin, pmax = min(closes), max(closes)
    pad = (pmax - pmin) * 0.06
    ymin, ymax = pmin - pad, pmax + pad
    def y1_of(v): return bot1 - (v - ymin) / (ymax - ymin) * (bot1 - top1)
    body: list[str] = []
    chart_title(body, "XAUUSD daily close and drawdown (30s-grid closes, 17:00 ET trading day)",
                f"{d0.isoformat()} to {d1.isoformat()}  |  first {closes[0]:,.2f}, last {closes[-1]:,.2f}, max {pmax:,.2f}, min {pmin:,.2f}", w)
    # price grid + y labels
    for k in range(6):
        v = ymin + (ymax - ymin) * k / 5
        y = y1_of(v)
        body.append(line(L, y, w - R, y, GRID, 1))
        body.append(text(L - 8, y + 4, f"{v:,.0f}", "end", 11, MUTED))
    # date ticks at month starts-ish
    tick_dates = []
    cur = date(d0.year, d0.month, 1)
    while cur <= d1:
        if cur >= d0:
            tick_dates.append(cur)
        cur = date(cur.year + (cur.month // 12), (cur.month % 12) + 1, 1)
    step = max(1, math.ceil(len(tick_dates) / 10))
    for td in tick_dates[::step]:
        x = x_of(td)
        body.append(line(x, top1, x, bot2, "#f3f4f6", 1))
        body.append(text(x, bot2 + 18, td.strftime("%Y-%m"), "middle", 10, MUTED))
    pts = [(x_of(d), y1_of(c)) for d, c in zip(dates, closes)]
    body.append(poly(pts, BLUE, 2.2))
    # drawdown panel
    peak = closes[0]; dd = []
    for c in closes:
        peak = max(peak, c)
        dd.append((c / peak - 1.0) * 100.0)
    dd_min = min(dd)
    lo_dd = math.floor(dd_min / 5) * 5 - 2
    def y2_of(v): return top2 + (0 - v) / (0 - lo_dd) * (bot2 - top2)
    for gv in [0, -5, -10, -15, -20]:
        if gv < lo_dd - 0.01:
            continue
        y = y2_of(gv)
        body.append(line(L, y, w - R, y, GRID, 1))
        body.append(text(L - 8, y + 4, f"{gv}%", "end", 11, MUTED))
    dd_pts = [(x_of(d), y2_of(v)) for d, v in zip(dates, dd)]
    area = dd_pts + [(x_of(d1), y2_of(0)), (x_of(d0), y2_of(0))]
    body.append('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in area) + f'" fill="{RED}" fill-opacity="0.12"/>')
    body.append(poly(dd_pts, RED, 1.8))
    trough_i = min(range(len(dd)), key=lambda i: dd[i])
    body.append(f'<circle cx="{x_of(dates[trough_i]):.1f}" cy="{y2_of(dd[trough_i]):.1f}" r="4" fill="{RED}"/>')
    body.append(text(L, top2 - 12, "Drawdown from running peak", size=12, weight="600"))
    # legend (top-right header area)
    body.append(line(w - 180, 32, w - 150, 32, BLUE, 2.2))
    body.append(text(w - 144, 36, "Daily close", size=11, fill=MUTED))
    body.append(line(w - 180, 49, w - 150, 49, RED, 1.8))
    body.append(text(w - 144, 53, "Drawdown", size=11, fill=MUTED))
    # trough annotation in the empty lower-left of the drawdown panel
    label = f"max drawdown {dd[trough_i]:.2f}% (trough {dates[trough_i].isoformat()})"
    body.append(rect(L + 4, 491, 6.4 * len(label) + 12, 18, "#ffffff", opacity=0.88, rx=2))
    body.append(text(L + 10, 504, label, size=11, fill=RED, weight="600"))
    write_svg("price_drawdown.svg", svg(w, h, body))


def monthly_returns() -> None:
    rows = [r for r in csv.DictReader((TABLES / "monthly_returns.csv").open(encoding="utf-8")) if r["return_pct"] != ""]
    w, h = 980, 360
    L, R, T, B = 64, 24, 62, 70
    body: list[str] = []
    chart_title(body, "Monthly close-to-close return", "Trading-day closes at 17:00 ET; final bar is partial-month (Apr 1-14, 2026)", w)
    vals = [float(r["return_pct"]) for r in rows]
    lo, hi = min(-15.0, min(vals) - 2), max(14.0, max(vals) + 2)
    def y_of(v): return T + (hi - v) / (hi - lo) * (h - T - B)
    for gv in [-12, -6, 0, 6, 12]:
        y = y_of(gv)
        body.append(line(L, y, w - R, y, GRID if gv else "#9ca3af", 1.2 if gv == 0 else 1))
        body.append(text(L - 8, y + 4, f"{gv:+d}%", "end", 11, MUTED))
    n = len(rows)
    slot = (w - L - R) / n
    bw = min(56, slot * 0.62)
    for i, r in enumerate(rows):
        v = float(r["return_pct"])
        cx = L + slot * (i + 0.5)
        y0, yv = y_of(0), y_of(v)
        col = GREEN if v >= 0 else RED
        body.append(rect(cx - bw / 2, min(y0, yv), bw, abs(yv - y0), col, opacity=0.82, rx=2))
        body.append(text(cx, (yv - 6) if v >= 0 else (yv + 14), f"{v:+.1f}%", "middle", 10, col, "600"))
        label = r["month"] + ("*" if r["partial_month"] == "True" else "")
        body.append(text(cx, h - B + 18, label, "middle", 10, MUTED))
    write_svg("monthly_returns.svg", svg(w, h, body))


def hourly_vol() -> None:
    rows = list(csv.DictReader((TABLES / "hourly_stats.csv").open(encoding="utf-8")))
    w, h = 980, 360
    L, R, T, B = 64, 24, 62, 64
    body: list[str] = []
    chart_title(body, "Intraday activity by New York local hour (ET)",
                "Mean realized volatility per ET hour from 30-second returns; quotes stop 16:58 ET and resume 18:01 ET (daily break)", w)
    ymax = 50.0
    def y_of(v): return T + (ymax - v) / ymax * (h - T - B)
    for gv in [0, 10, 20, 30, 40, 50]:
        y = y_of(gv)
        body.append(line(L, y, w - R, y, GRID, 1))
        body.append(text(L - 8, y + 4, f"{gv}", "end", 11, MUTED))
    body.append(text(L - 8, T - 10, "bps", "end", 10, MUTED))
    slot = (w - L - R) / 24
    bw = slot * 0.7
    peak = max(float(r["mean_hourly_realized_vol_bps"] or 0) for r in rows)
    for i, r in enumerate(rows):
        v = float(r["mean_hourly_realized_vol_bps"] or 0)
        cx = L + slot * (i + 0.5)
        col = BLUE
        if i in (9, 10) and v >= peak - 0.01:
            col = "#1d4ed8"
        if i == 17:
            col = PALE
        yv = y_of(v)
        body.append(rect(cx - bw / 2, yv, bw, y_of(0) - yv, col, rx=2))
        if i % 2 == 0:
            body.append(text(cx, h - B + 18, f"{i:02d}", "middle", 10, MUTED))
        if i in (9, 10):
            body.append(text(cx, yv - 6, f"{v:.1f}", "middle", 10, "#1d4ed8", "600"))
    body.append(text(L + slot * 17.5, y_of(0) - 10, "no quotes", "middle", 10, MUTED))
    # annotate 18:00 reopen
    body.append(text(L + slot * 18.5, y_of(float(rows[18]["mean_hourly_realized_vol_bps"])) - 6,
                     "reopen hour", "middle", 10, ORANGE, "600"))
    write_svg("hourly_vol_et.svg", svg(w, h, body))


def gsi_blackout_clock() -> None:
    payload = pickle.load((OUT / "gsi_replay.pkl").open("rb"))
    ts_arr = payload["ts"]
    modes = payload["modes"]
    counts = [0] * 48
    ev_counts = {m: [0] * 48 for m in modes}
    for ci, ts in enumerate(ts_arr):
        _, _, sec = ny_parts(ts)
        b = min(47, int(sec // 1800))
        counts[b] += 1
        for m in modes:
            if modes[m]["evaluated"][ci]:
                ev_counts[m][b] += 1
    w, h = 980, 388
    L, R, T, B = 64, 24, 82, 72
    body: list[str] = []
    chart_title(body, "Share of quoted 30-second cycles with a GSI score, by ET half-hour",
                "GSI gold-momentum baseline replay (same-session baseline); continuous baseline differs by only 90 cycles.", w)
    ymax = 100.0
    def y_of(v): return T + (ymax - v) / ymax * (h - T - B)
    for gv in [0, 25, 50, 75, 100]:
        y = y_of(gv)
        body.append(line(L, y, w - R, y, GRID, 1))
        body.append(text(L - 8, y + 4, f"{gv}%", "end", 11, MUTED))
    slot = (w - L - R) / 48
    bw = slot * 0.82
    values = []
    for b in range(48):
        cx = L + slot * (b + 0.5)
        if counts[b] == 0:
            body.append(rect(cx - bw / 2, T, bw, y_of(0) - T, "#f3f4f6", rx=1))
            values.append("no quotes")
            continue
        share = ev_counts["same_session"][b] / counts[b] * 100.0
        values.append(share)
        col = BLUE if share >= 99 else (ORANGE if share > 0 else RED)
        yv = y_of(share)
        body.append(rect(cx - bw / 2, yv, bw, max(0.5, y_of(0) - yv), col, rx=1))
        if b % 4 == 0:
            body.append(text(cx, h - B + 18, f"{b // 2:02d}:00", "middle", 10, MUTED))
    # annotate blackout (second header line, clear of the subtitle)
    body.append(f'<path d="M {L + slot*36:.1f} {T+8} L {L + slot*36:.1f} {T-7}" stroke="{RED}" stroke-width="1.2"/>')
    body.append(text(L + slot * 36, T - 13, "16:58-19:01 ET: no score (60m anchor returns at 19:01)",
                     "middle", 11, RED, "600"))
    # legend
    lx = L
    ly = h - 22
    for col, lab in ((BLUE, ">=99% scored"), (ORANGE, "partly scored"), (RED, "0% scored"), ("#f3f4f6", "no quotes")):
        body.append(rect(lx, ly - 10, 12, 10, col))
        body.append(text(lx + 16, ly - 1, lab, size=10, fill=MUTED))
        lx += 135
    write_svg("gsi_blackout_clock.svg", svg(w, h, body))


def gsi_hit_rates() -> None:
    rows = list(csv.DictReader((TABLES / "gsi_evidence.csv").open(encoding="utf-8")))
    w, h = 980, 380
    L, R, T, B = 64, 24, 70, 86
    body: list[str] = []
    chart_title(body, "GSI directional hit rate: overlapping vs. non-overlapping samples",
                "50% reference line. Drift-adjusted no-skill rates for these samples are 49.83-49.91%; Wilson 95% CIs are too narrow for overlapping data.", w)
    ylo, yhi = 47.0, 51.5
    def y_of(v): return T + (yhi - v) / (yhi - ylo) * (h - T - B)
    for gv in [47, 48, 49, 50, 51]:
        y = y_of(gv)
        body.append(line(L, y, w - R, y, "#9ca3af" if gv == 50 else GRID, 1.4 if gv == 50 else 1, "5,4" if gv == 50 else None))
        body.append(text(L - 8, y + 4, f"{gv}%", "end", 11, MUTED))
    # group: 2 modes x 3 horizons x 2 sample types = 12 bars
    groups = []
    for mode in ("same_session", "continuous"):
        for hz in (15, 30, 60):
            r = next(x for x in rows if x["mode"] == mode and int(x["horizon_min"]) == hz)
            groups.append((f"{'Same' if mode == 'same_session' else 'Cont'} {hz}m all", float(r["hit_rate_pct"]),
                           float(r["hit_ci95_low_pct"]), float(r["hit_ci95_high_pct"])))
            groups.append((f"{'Same' if mode == 'same_session' else 'Cont'} {hz}m non-ov", float(r["nonoverlap_hit_rate_pct"]),
                           float(r["nonoverlap_ci95_low_pct"]), float(r["nonoverlap_ci95_high_pct"])))
    n = len(groups)
    slot = (w - L - R) / n
    bw = slot * 0.72
    for i, (lab, v, lo, hi) in enumerate(groups):
        cx = L + slot * (i + 0.5)
        col = BLUE if i % 2 == 0 else "#60a5fa"
        yv = y_of(v)
        body.append(rect(cx - bw / 2, yv, bw, y_of(ylo) - yv, col, rx=2))
        # clipped error bar (only if within y range; note visually)
        ylo_c, yhi_c = max(ylo, lo), min(yhi, hi)
        if yhi_c > ylo_c:
            body.append(line(cx, y_of(ylo_c), cx, y_of(yhi_c), "#111827", 1.2))
            body.append(line(cx - 3, y_of(yhi_c), cx + 3, y_of(yhi_c), "#111827", 1.2))
            body.append(line(cx - 3, y_of(ylo_c), cx + 3, y_of(ylo_c), "#111827", 1.2))
        body.append(text(cx, yv - 5, f"{v:.2f}", "middle", 9, INK, "600",
                         extra='paint-order="stroke" stroke="#ffffff" stroke-width="3.2" stroke-linejoin="round"'))
        short = lab.replace("Same ", "S ").replace("Cont ", "C ")
        body.append(f'<text x="{cx:.1f}" y="{h-B+14}" font-size="9" fill="{MUTED}" text-anchor="end" transform="rotate(-40 {cx:.1f} {h-B+14})">{esc(short)}</text>')
    write_svg("gsi_hit_rates.svg", svg(w, h, body))


def gsi_bucket_hit() -> None:
    rows = [r for r in csv.DictReader((TABLES / "gsi_score_buckets.csv").open(encoding="utf-8"))
            if r["mode"] == "same_session" and int(r["horizon_min"]) == 60]
    w, h = 980, 380
    L, R, T, B = 64, 24, 70, 82
    body: list[str] = []
    chart_title(body, "60-minute hit rate by smoothed GSI score bucket (same-session replay)",
                "Bars left of 50 are bearish calls (hit = forward return < 0); bars right are bullish calls (hit = forward return > 0).", w)
    ylo, yhi = 38.0, 58.0
    def y_of(v): return T + (yhi - v) / (yhi - ylo) * (h - T - B)
    for gv in [40, 45, 50, 55]:
        y = y_of(gv)
        body.append(line(L, y, w - R, y, "#9ca3af" if gv == 50 else GRID, 1.4 if gv == 50 else 1, "5,4" if gv == 50 else None))
        body.append(text(L - 8, y + 4, f"{gv}%", "end", 11, MUTED))
    n = len(rows)
    slot = (w - L - R) / n
    bw = min(80, slot * 0.6)
    for i, r in enumerate(rows):
        v = float(r["hit_rate_pct"])
        cx = L + slot * (i + 0.5)
        col = RED if i < 3 else GREEN
        yv = y_of(v)
        body.append(rect(cx - bw / 2, yv, bw, y_of(ylo) - yv, col, opacity=0.8, rx=2))
        body.append(text(cx, yv - 6, f"{v:.1f}%", "middle", 11, INK, "600"))
        body.append(text(cx, y_of(ylo) + 16, r["score_bucket"], "middle", 11, MUTED))
        body.append(text(cx, y_of(ylo) + 30, f"n={int(r['n']):,}", "middle", 9, MUTED))
    body.append(text(L, h - 16, "Low-score buckets rose more often than they fell; the 0-40 bucket had 57.1% non-negative outcomes (42.9% bearish hits).", size=10, fill=MUTED))
    write_svg("gsi_bucket_hit.svg", svg(w, h, body))


def main() -> None:
    price_drawdown()
    monthly_returns()
    hourly_vol()
    gsi_blackout_clock()
    gsi_hit_rates()
    gsi_bucket_hit()
    print("wrote charts:", ", ".join(sorted(p.name for p in CHARTS.glob("*.svg"))))


if __name__ == "__main__":
    main()
