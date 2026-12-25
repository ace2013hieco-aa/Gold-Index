import sys, os
sys.path.insert(0, r'tools')
from cdp_client import CDP

url = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8770/'
prefix = sys.argv[2] if len(sys.argv) > 2 else 'sim'
outdir = sys.argv[3] if len(sys.argv) > 3 else r'runtime/screens'
os.makedirs(outdir, exist_ok=True)
c = CDP(width=1440, height=1000)
try:
    c.navigate(url, wait_s=1.5)
    c.wait_for("document.querySelectorAll('#historyBody tr').length > 1 && document.querySelectorAll('#archiveReadingsBody tr').length > 0", 30)
    for sel, name in [
        ('#overview', 'overview'), ('#factors', 'factors'), ('#context', 'context'),
        ('#history', 'history'), ('#archive', 'archive'), ('#evidence', 'evidence'), ('#methodology', 'methodology'),
    ]:
        offset = c.eval(f"window.scrollY")
        c.eval(f"document.querySelector({sel!r}).scrollIntoView({{block:'start'}})")
        c.screenshot(os.path.join(outdir, f'{prefix}-{name}.png'), selector=sel)
        print('saved', prefix, name)
    c.screenshot(os.path.join(outdir, f'{prefix}-full.png'), full_page=True)
    print('saved', prefix, 'full')
finally:
    c.close()
