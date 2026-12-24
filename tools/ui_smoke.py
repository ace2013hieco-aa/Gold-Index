import sys, json
sys.path.insert(0, r'tools')
from cdp_client import CDP

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8770/'
c = CDP(width=1440, height=1000)
try:
    c.navigate(URL, wait_s=1.5)
    ok = c.wait_for("document.querySelectorAll('#historyBody tr').length > 1 && !document.querySelector('#historyBody').innerText.includes('Loading')", 20)
    print('history_loaded', ok)
    js = r"""(() => {
      const rect = (sel) => { const e = document.querySelector(sel); if(!e) return null; const r=e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
      const overflow = [...document.querySelectorAll('.card, .mini-table-wrap, .evidence-card, .ablation-grid, .panel, .card-body, .table-scroll')].filter(e => e.scrollWidth > e.clientWidth + 2).map(e => (e.id||e.className) + ':' + e.scrollWidth + '>' + e.clientWidth).slice(0,25);
      return {
        title: document.title,
        histRows: document.querySelectorAll('#historyBody tr').length,
        cards: document.querySelectorAll('#methodologyGrid .method-card').length,
        evCards: document.querySelectorAll('#evidenceModels .evidence-card').length,
        evTables: document.querySelectorAll('#evidenceModels table').length,
        ablTables: document.querySelectorAll('#ablationCard table').length,
        scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth,
        scrollH: document.documentElement.scrollHeight,
        overflow,
        chart: rect('#gsiChart'), gauge: rect('#gaugeCanvas'), chartWrap: rect('#chartWrap'),
        badge: document.querySelector('#modePill').innerText,
        simBannerVisible: !document.querySelector('#simBanner').classList.contains('hidden'),
        heroText: document.querySelector('#heroScore').innerText.replace(/\s+/g,' ').slice(0,220),
        historyFirst: document.querySelector('#historyBody tr').innerText.replace(/\s+/g,' ').slice(0,200),
        evFirstCard: (document.querySelector('#evidenceModels .evidence-card')?.innerText||'').replace(/\s+/g,' ').slice(0,220)
      };
    })()"""
    print(json.dumps(c.eval(js), ensure_ascii=False, indent=1))
    print('EVENTS', json.dumps(c.console_entries(), ensure_ascii=False, indent=1)[:3000])
finally:
    c.close()
