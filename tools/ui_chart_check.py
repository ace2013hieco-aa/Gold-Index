"""Headless-Chrome interaction checks for the History chart.

Usage:
  python tools/ui_chart_check.py URL [mode] [outdir] [--no-screens]

Checks the hover tooltip (suppressed point with reason codes, scored point with
composite, baseline and spread), range presets, raw overlay, drag-to-zoom,
Reset zoom, double-click reset and browser console errors. Exits 1 when any
check fails. Needs a running server and a local Chrome/Chromium (set CHROME_PATH
if it is not auto-detected).
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDP


def main() -> int:
    parser = argparse.ArgumentParser(description="History chart interaction checks")
    parser.add_argument("url")
    parser.add_argument("mode", nargs="?", default="run", help="label used in screenshot names")
    parser.add_argument("outdir", nargs="?", default="runtime/screens")
    parser.add_argument("--no-screens", action="store_true", help="do not write screenshots")
    args = parser.parse_args()

    passed: list[str] = []
    failed: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        if ok:
            passed.append(name)
            print("PASS", name)
        else:
            failed.append(name)
            print("FAIL", name + ((" - " + detail) if detail else ""))

    def shot(c: CDP, name: str) -> None:
        if not args.no_screens:
            c.screenshot(os.path.join(args.outdir, f"{args.mode}-{name}.png"), selector="#chartCard")

    if not args.no_screens:
        os.makedirs(args.outdir, exist_ok=True)

    c = CDP(width=1440, height=1000)
    try:
        c.navigate(args.url, wait_s=1.5)
        loaded = c.wait_for("document.querySelectorAll('#historyBody tr').length > 1", 25)
        check("history rows loaded", bool(loaded))
        c.eval(
            "document.documentElement.style.scrollBehavior='auto';"
            "window.scrollTo(0, Math.max(0, document.querySelector('#chartCard').getBoundingClientRect().top + window.scrollY - 90))"
        )
        time.sleep(1.0)
        rect = c.eval(
            "(() => { const r = document.querySelector('#chartWrap').getBoundingClientRect();"
            " return {x:r.left, y:r.top, w:r.width, h:r.height}; })()"
        )
        check(
            "chart wrap is visible",
            bool(rect and rect["w"] > 200 and rect["h"] > 200),
            json.dumps(rect),
        )
        if not rect or rect["w"] <= 200 or rect["h"] <= 200:
            raise RuntimeError("chart wrap not usable: " + json.dumps(rect))

        def move(x: float, y: float, buttons: int = 0) -> None:
            c.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "buttons": buttons})
            time.sleep(0.1)

        def mouse(kind: str, x: float, y: float, buttons: int, click_count: int = 1) -> None:
            c.call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": x, "y": y, "button": "left", "buttons": buttons, "clickCount": click_count},
            )
            time.sleep(0.08)

        def tip_state() -> dict:
            return c.eval(
                "(() => { const t = document.querySelector('#chartTooltip');"
                " return {hidden: t.classList.contains('hidden'), text: t.innerText}; })()"
            )

        # Scan across the GSI panel for a suppressed tooltip and a scored tooltip.
        y = rect["y"] + min(150.0, rect["h"] * 0.35)
        suppressed = None
        scored = None
        for i in range(24):
            x = rect["x"] + 70 + (rect["w"] - 140) * i / 23.0
            move(x, y)
            tip = tip_state()
            if tip["hidden"]:
                continue
            text = tip["text"] or ""
            if suppressed is None and "Suppressed:" in text and "lines break rather than interpolate" in text:
                suppressed = text
                shot(c, "tooltip-suppressed")
            elif scored is None and "Composite smoothed" in text and "Composite \u2212 baseline" in text:
                scored = text
                shot(c, "tooltip-scored")
            if suppressed and scored:
                break
        check("tooltip shows suppression reason codes", suppressed is not None, "no suppressed tooltip with reason codes in scan")
        check(
            "tooltip shows scored composite, baseline and spread",
            scored is not None,
            "no scored tooltip with composite, baseline and spread in scan",
        )

        # Range preset 2h.
        c.eval("document.querySelector('[data-range=\"120\"]').click()")
        time.sleep(0.3)
        range_state = c.eval(
            "(() => ({sub: document.querySelector('#chartSub').innerText,"
            " active: [...document.querySelectorAll('[data-action=\"range\"].active')].map(b => b.dataset.range)}))()"
        )
        check(
            "range 2h becomes active and labelled",
            "last 2h" in range_state["sub"] and range_state["active"] == ["120"],
            json.dumps(range_state),
        )

        # Raw overlay toggle.
        c.eval("document.querySelector('[data-action=\"toggle-raw\"][data-raw=\"true\"]').click()")
        time.sleep(0.2)
        legend = c.eval("document.querySelector('#chartLegend').innerText")
        check("raw overlay adds Composite raw to the legend", "Composite raw" in legend, legend[:200])

        xa = rect["x"] + rect["w"] * 0.35
        xb = rect["x"] + rect["w"] * 0.75
        yd = rect["y"] + rect["h"] * 0.35

        def drag() -> None:
            move(xa, yd)
            mouse("mousePressed", xa, yd, 1)
            move((xa + xb) / 2.0, yd, 1)
            move(xb, yd, 1)
            mouse("mouseReleased", xb, yd, 0)
            time.sleep(0.3)

        drag()
        zoom = c.eval(
            "(() => ({sub: document.querySelector('#chartSub').innerText,"
            " resetHidden: document.querySelector('#chartResetZoom').classList.contains('hidden')}))()"
        )
        check(
            "drag zooms the chart",
            "zoomed" in zoom["sub"] and not zoom["resetHidden"],
            json.dumps(zoom),
        )
        shot(c, "zoomed")

        # Reset zoom button restores the previous range.
        c.eval("document.querySelector('#chartResetZoom').click()")
        time.sleep(0.3)
        after = c.eval(
            "(() => ({sub: document.querySelector('#chartSub').innerText,"
            " resetHidden: document.querySelector('#chartResetZoom').classList.contains('hidden'),"
            " active: [...document.querySelectorAll('[data-action=\"range\"].active')].map(b => b.dataset.range)}))()"
        )
        check(
            "Reset zoom restores the previous range",
            "last 2h" in after["sub"] and after["resetHidden"] and after["active"] == ["120"],
            json.dumps(after),
        )

        # Raw overlay off and range back to all.
        c.eval(
            "document.querySelector('[data-action=\"toggle-raw\"][data-raw=\"false\"]').click();"
            "document.querySelector('[data-range=\"all\"]').click()"
        )
        time.sleep(0.25)
        legend_off = c.eval("document.querySelector('#chartLegend').innerText")
        check("raw overlay toggles off", "Composite raw" not in legend_off, legend_off[:200])

        # Drag again, then double-click to reset.
        drag()
        z1 = c.eval("!document.querySelector('#chartResetZoom').classList.contains('hidden')")
        check("second drag zooms again", bool(z1))
        move(xa, yd)
        mouse("mousePressed", xa, yd, 1, click_count=2)
        mouse("mouseReleased", xa, yd, 0, click_count=2)
        time.sleep(0.3)
        z2 = c.eval(
            "(() => ({resetHidden: document.querySelector('#chartResetZoom').classList.contains('hidden'),"
            " active: [...document.querySelectorAll('[data-action=\"range\"].active')].map(b => b.dataset.range),"
            " sub: document.querySelector('#chartSub').innerText}))()"
        )
        check(
            "double-click resets zoom to full range",
            z2["resetHidden"] and z2["active"] == ["all"] and "all stored history" in z2["sub"],
            json.dumps(z2),
        )

        events = c.console_entries()
        check("no browser console errors or warnings", len(events) == 0, json.dumps(events, ensure_ascii=False)[:500])
    except Exception as exc:  # noqa: BLE001 - keep the failure visible and exit non-zero
        failed.append("unexpected error")
        print("FAIL unexpected error:", type(exc).__name__, exc)
    finally:
        c.close()

    print(f"\n{len(passed)} passed, {len(failed)} failed")
    if failed:
        print("Failed: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
