"""Headless-Chrome checks for the Historical research archive section.

Usage:
  python tools/ui_archive_check.py URL [mode] [outdir] [--no-screens] [--require-archive]

Checks archived date selection, lifecycle/integrity display, chart rendering,
historical readings, factor contribution inspection, suppressed/gap display,
read-only labels, day exports and matched-observation comparison. Exits 1 when
any check fails. If no archive exists yet the checks are skipped with exit 0,
unless --require-archive is given. Needs a running server and local Chrome.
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
    parser = argparse.ArgumentParser(description="Historical archive UI checks")
    parser.add_argument("url")
    parser.add_argument("mode", nargs="?", default="run")
    parser.add_argument("outdir", nargs="?", default="runtime/screens")
    parser.add_argument("--no-screens", action="store_true")
    parser.add_argument("--require-archive", action="store_true")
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
            c.screenshot(os.path.join(args.outdir, f"{args.mode}-{name}.png"), selector="#archive")

    if not args.no_screens:
        os.makedirs(args.outdir, exist_ok=True)

    c = CDP(width=1440, height=1000)
    try:
        c.navigate(args.url, wait_s=1.5)
        ready = c.wait_for(
            "document.querySelector('#archiveMeta') && "
            "document.querySelector('#archiveMeta').innerText.includes('Read-only')",
            30,
        )
        check("archive section and date selector loaded", bool(ready))
        dates = c.eval(
            "(() => [...document.querySelectorAll('#archiveDateSelect option')].map(o => o.value).filter(Boolean))()"
        )
        if not dates:
            detail = c.eval("document.querySelector('#archiveEmpty') ? document.querySelector('#archiveEmpty').innerText : ''")
            if args.require_archive:
                check("at least one archived day is available", False, detail[:200])
            else:
                print("SKIP no archived day exists on this server yet:", detail[:160])
                return 0 if not failed else 1
        else:
            check("archived dates are listed", len(dates) >= 1, json.dumps(dates))

        # Wait for readings, chart, factors and gaps to render.
        rendered = c.wait_for(
            "document.querySelectorAll('#archiveReadingsBody tr').length > 0 && "
            "document.querySelectorAll('#archiveFactors .drawer-factor').length > 0 && "
            "document.querySelector('#archiveSummary .archive-stat') !== null",
            25,
        )
        check("historical readings, summary and factor contributions rendered", bool(rendered))
        read_only = c.eval(
            "(() => ({meta: document.querySelector('#archiveMeta').innerText, "
            "note: document.querySelector('#archiveFactorsNote').innerText, "
            "chart: (() => { const cv = document.querySelector('#archiveChart'); const r = cv.getBoundingClientRect(); return [cv.width, cv.height, Math.round(r.width), Math.round(r.height)]; })(), "
            "rows: document.querySelectorAll('#archiveReadingsBody tr').length, "
            "factors: document.querySelectorAll('#archiveFactors .drawer-factor').length, "
            "summary: document.querySelector('#archiveSummary').innerText, "
            "exportHref: document.querySelector('#archiveExportCsv').getAttribute('href'), "
            "legend: document.querySelector('#archiveLegend').innerText, "
            "gaps: document.querySelector('#archiveGaps').innerText, "
            "health: document.querySelector('#archiveHealth').innerText }))()"
        )
        check("archive view is labelled read-only", "Read-only" in read_only["meta"] or "read-only" in read_only["note"], read_only["meta"])
        check("archived chart canvas is drawn", read_only["chart"][0] > 200 and read_only["chart"][1] > 100, json.dumps(read_only["chart"]))
        check("chart legend shows composite, baseline and gold", "Composite" in read_only["legend"] and "baseline" in read_only["legend"] and "Gold" in read_only["legend"], read_only["legend"])
        check("historical readings table has rows", read_only["rows"] > 0, str(read_only["rows"]))
        check("factor contributions are shown from the archive", read_only["factors"] >= 1, str(read_only["factors"]))
        check("day export link is set", bool(read_only["exportHref"]) and "format=csv" in str(read_only["exportHref"]), str(read_only["exportHref"]))
        summary_lower = read_only["summary"].lower()
        check("lifecycle and record summary are shown", "lifecycle" in summary_lower and "records" in summary_lower, read_only["summary"][:200])
        check("source health summary is shown", "last success" in read_only["health"].lower() and "endpoint" in read_only["health"].lower() and "[object" not in read_only["health"], read_only["health"][:200])
        check("gaps and suppressed readings panel is populated", len(read_only["gaps"]) > 0, read_only["gaps"][:120])
        shot(c, "archive-day")

        # Inspect a different archived observation through the factor selector.
        c.eval(
            "(() => { const s = document.querySelector('#archiveObservationSelect'); "
            "if (s && s.options.length > 1) { s.selectedIndex = Math.max(0, s.options.length - 1); "
            "s.dispatchEvent(new Event('change', { bubbles: true })); } })()"
        )
        time.sleep(0.8)
        factor_note = c.eval("document.querySelector('#archiveFactorsNote').innerText")
        check("observation selector updates factor inspection", "Original archived model version" in factor_note, factor_note[:160])

        # Compare composite vs momentum baseline for the selected day.
        c.eval("document.querySelector('#archiveCompareBtn').click()")
        compared = c.wait_for(
            "document.querySelector('#archiveCompareResult') && "
            "document.querySelector('#archiveCompareResult').innerText.includes('Comparable observations')",
            25,
        )
        cmp_text = c.eval("document.querySelector('#archiveCompareResult').innerText")
        check("historical comparison returns matched observations", bool(compared), cmp_text[:200])
        check("comparison shows configuration version and SHA-256", "SHA-256" in cmp_text and "config " in cmp_text, cmp_text[:200])
        check("comparison shows comparable observation count", "Comparable observations" in cmp_text and "Comparable scored observations" in cmp_text, cmp_text[:200])
        c.eval("document.querySelector('#archiveCompareCard').scrollIntoView({block:'start'})")
        time.sleep(0.3)
        shot(c, "archive-compare")

        # Selecting another archived date, where available.
        if len(dates) > 1:
            c.eval(
                "(() => { const s = document.querySelector('#archiveDateSelect'); "
                "if (s && s.options.length > 1) { s.selectedIndex = 1; "
                "s.dispatchEvent(new Event('change', { bubbles: true })); } })()"
            )
            changed = c.wait_for(
                "document.querySelector('#archiveMeta').innerText.includes('Day ' + document.querySelector('#archiveDateSelect').value)",
                20,
            )
            check("selecting another archived date loads that day", bool(changed))
        else:
            print("SKIP only one archived date is present; second-date selection not exercised")

        events = c.console_entries()
        check("no browser console errors or warnings", len(events) == 0, json.dumps(events, ensure_ascii=False)[:500])
    except Exception as exc:  # noqa: BLE001 - keep failure visible and exit non-zero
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
