/* GSI Step 0A — vanilla JS dashboard application. No dependencies, no inline handlers. */
(function () {
  'use strict';

  // ===================================================================
  // DOM & formatting helpers
  // ===================================================================
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function appendChildren(el, children) {
    for (const c of children.flat(Infinity)) {
      if (c == null || c === false) continue;
      el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
    }
  }

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'dataset') Object.assign(el.dataset, v);
        else if (k === 'style' && typeof v === 'object') {
          for (const [sk, sv] of Object.entries(v)) {
            if (sv == null) continue;
            if (sk.startsWith('--')) el.style.setProperty(sk, sv);
            else el.style[sk] = sv;
          }
        } else if (k === 'value') el.value = v;
        else if (k === 'checked' || k === 'selected') el[k] = !!v;
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, String(v));
      }
    }
    appendChildren(el, children);
    return el;
  }

  function clear(el) { while (el && el.firstChild) el.removeChild(el.firstChild); return el; }
  function setChildren(el, ...children) { if (!el) return el; clear(el); appendChildren(el, children); return el; }

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function isNum(v) { return v != null && Number.isFinite(Number(v)); }
  function n(v, digits = 2) { return isNum(v) ? Number(v).toFixed(digits) : '—'; }
  function signed(v, digits = 2) {
    if (!isNum(v)) return '—';
    const x = Number(v);
    return (x > 0 ? '+' : '') + x.toFixed(digits);
  }
  function pct(v, digits = 2, withSign = true) {
    if (!isNum(v)) return '—';
    const x = Number(v) * 100;
    return (withSign && x > 0 ? '+' : '') + x.toFixed(digits) + '%';
  }
  function pts(v, digits = 2) { return isNum(v) ? signed(v, digits) + ' pts' : '—'; }
  function int(v) { return isNum(v) ? Math.round(Number(v)).toLocaleString('en-US') : '—'; }
  function price(v, digits = 2) {
    return isNum(v) ? '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }) : '—';
  }
  function anchorValue(asset, v) {
    if (!isNum(v)) return '—';
    if (asset === 'gold_usd' || asset === 'silver_usd') {
      return '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 3 });
    }
    return n(v, 4) + ' idx';
  }

  function parseMs(iso) {
    if (typeof iso === 'number') return Number.isFinite(iso) ? iso : null;
    if (!iso) return null;
    const t = Date.parse(iso);
    return Number.isFinite(t) ? t : null;
  }
  function pad2(x) { return String(x).padStart(2, '0'); }
  function fmtUtcTime(iso, seconds = true) {
    const ms = parseMs(iso);
    if (ms == null) return '—';
    const d = new Date(ms);
    return pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes()) + (seconds ? ':' + pad2(d.getUTCSeconds()) : '');
  }
  function fmtUtcDate(iso) {
    const ms = parseMs(iso);
    if (ms == null) return '—';
    const d = new Date(ms);
    return d.getUTCFullYear() + '-' + pad2(d.getUTCMonth() + 1) + '-' + pad2(d.getUTCDate());
  }
  function fmtUtcDateTime(iso) {
    const ms = parseMs(iso);
    if (ms == null) return '—';
    return fmtUtcDate(ms) + ' ' + fmtUtcTime(ms) + ' UTC';
  }
  function fmtAge(sec) {
    if (!isNum(sec)) return '—';
    const s = Math.max(0, Number(sec));
    if (s < 90) return s.toFixed(1) + 's';
    if (s < 5400) return (s / 60).toFixed(1) + 'm';
    if (s < 172800) return (s / 3600).toFixed(1) + 'h';
    return (s / 86400).toFixed(1) + 'd';
  }
  function fmtDuration(sec) {
    if (!isNum(sec)) return '—';
    const s = Math.max(0, Number(sec));
    if (s < 60) return Math.round(s) + 's';
    const totalMin = Math.round(s / 60);
    const hh = Math.floor(totalMin / 60);
    const mm = totalMin % 60;
    return hh > 0 ? hh + 'h ' + mm + 'm' : mm + 'm';
  }

  let etTimeFmt = null;
  try {
    etTimeFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hour12: false });
  } catch (e) { etTimeFmt = null; }
  function fmtEtTime(iso) {
    const ms = parseMs(iso);
    if (ms == null || !etTimeFmt) return null;
    try { return etTimeFmt.format(new Date(ms)); } catch (e) { return null; }
  }

  // ===================================================================
  // Status helpers
  // ===================================================================
  function badgeClass(status) {
    const k = String(status == null ? '' : status).toUpperCase();
    if (k === 'LIVE' || k === 'SCORED' || k === 'ACTIVE' || k === 'RESOLVED' || k === 'PASS' || k === 'OPEN') return 'badge-live';
    if (k === 'OK' || k === 'FINALIZED') return 'badge-ok';
    if (k === 'SIMULATED') return 'badge-simulated';
    if (k === 'HISTORICAL' || k === 'RECENT') return 'badge-historical';
    if (k === 'DELAYED') return 'badge-delayed';
    if (k === 'SCHEDULED') return 'badge-scheduled';
    if (k === 'STALE' || k === 'PENDING' || k === 'PARTIAL' || k === 'PROVISIONAL') return 'badge-stale';
    if (k === 'UNAVAILABLE' || k === 'SUPPRESSED' || k === 'MISSING' || k === 'UNRESOLVED' || k === 'FAILED' || k === 'INTEGRITY_ERROR' || k === 'INTEGRITY ERROR') return 'badge-unavailable';
    if (k === 'EXCLUDED') return 'badge-excluded';
    return 'badge-neutral';
  }
  function badge(label, title) {
    return h('span', { class: 'badge ' + badgeClass(label), title: title || undefined }, String(label));
  }
  function dirFromScore(score) {
    if (!isNum(score)) return null;
    return Number(score) > 50 ? 'BULLISH' : (Number(50) && Number(score) < 50 ? 'BEARISH' : 'NEUTRAL');
  }
  function dirClass(dir) {
    return (dir === 'BULLISH' || dir === 'UP') ? 'pos' : ((dir === 'BEARISH' || dir === 'DOWN') ? 'neg' : 'flat');
  }
  function valClass(v) {
    if (!isNum(v)) return '';
    return Number(v) > 0 ? 'up' : (Number(v) < 0 ? 'down' : 'flat');
  }
  const FACTOR_COLORS = {
    gold_momentum: '#e8b44a',
    synthetic_usd: '#6cb6ff',
    silver_confirmation: '#c3cfdf',
  };
  function factorColor(id, index) {
    return FACTOR_COLORS[id] || ['#e8b44a', '#6cb6ff', '#c3cfdf', '#c4a1ff'][index % 4];
  }
  const FALLBACK_COLOR = '#8b9bb3';

  function setToast(message, isError) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = message;
    el.classList.toggle('error', !!isError);
    el.classList.remove('hidden');
    window.clearTimeout(setToast._t);
    setToast._t = window.setTimeout(() => el.classList.add('hidden'), isError ? 5200 : 3200);
  }
  function showGlobalError(message) {
    const el = $('#globalError');
    if (!el) return;
    setChildren(el,
      h('span', null, message),
      ' ',
      h('button', { type: 'button', class: 'btn btn-ghost btn-sm', dataset: { action: 'refresh' } }, 'Retry')
    );
    el.classList.remove('hidden');
  }
  function hideGlobalError() {
    const el = $('#globalError');
    if (el) { el.classList.add('hidden'); clear(el); }
  }

  // ===================================================================
  // App state & API
  // ===================================================================
  const state = {
    dashboard: null,
    evidence: null,
    evidenceError: null,
    history: null,
    historyError: null,
    archiveDates: null,
    archiveDatesError: null,
    archiveDay: null,
    archiveDayError: null,
    archiveSelectedDate: null,
    archiveModel: null,
    archiveCycle: null,
    archiveFactors: null,
    archiveFactorsKey: null,
    archiveLoading: false,
    archiveSeq: 0,
    archiveCompareSeq: 0,
    archiveCompare: null,
    archiveCompareError: null,
    archiveCompareLoading: false,
    archiveCompareDateA: null,
    archiveCompareDateB: null,
    historyQuery: { model: 'all', status: 'all', session: 'all', page: 1, page_size: 25 },
    selectedModel: null,
    showRaw: false,
    chartRange: 'all',
    chartZoom: null,
    loading: false,
    clockSkewMs: 0,
    lastRefreshAt: 0,
    gauge: { score: null },
    chart: { hoverT: null, pointerY: 0, layout: null, drag: null },
    drawerOpen: false,
    lastFocus: null,
  };

  async function getJSON(url) {
    const res = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
    const dateHeader = res.headers.get('Date');
    if (dateHeader) {
      const serverMs = Date.parse(dateHeader);
      if (Number.isFinite(serverMs)) {
        const skew = serverMs - Date.now();
        // The Date header has one-second resolution; only adopt large skews so
        // the local clock is not jittered by up to a second on every response.
        if (Math.abs(skew) > 2500) state.clockSkewMs = skew;
      }
    }
    const text = await res.text();
    let data = null;
    if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
    if (!res.ok) {
      const msg = data && data.error ? data.error : ('HTTP ' + res.status);
      throw new Error(msg);
    }
    if (data == null) throw new Error('Empty or invalid JSON response');
    return data;
  }

  function compositeModel(d) {
    if (!d || !Array.isArray(d.models)) return null;
    return d.models.find((m) => m.model_id === d.headline_model_id) || d.models[0] || null;
  }
  function baselineModel(d) {
    if (!d || !Array.isArray(d.models)) return null;
    const comp = compositeModel(d);
    return d.models.find((m) => m.model_id === 'gsi-momentum-baseline')
      || d.models.find((m) => comp && m.config_id !== comp.config_id) || null;
  }
  function modelByConfigId(d, configId) {
    return d && Array.isArray(d.models) ? (d.models.find((m) => m.config_id === configId) || null) : null;
  }
  function selectedModel() {
    const d = state.dashboard;
    if (!d) return null;
    return modelByConfigId(d, state.selectedModel) || compositeModel(d);
  }
  function setRefreshSpin(on) {
    const btn = $('#refreshBtn');
    if (!btn) return;
    const icon = btn.querySelector('svg');
    if (icon) icon.classList.toggle('spin', !!on);
    btn.disabled = !!on;
  }

  // ===================================================================
  // Mode banner & topbar
  // ===================================================================
  function applyMode() {
    const d = state.dashboard;
    if (!d) return;
    const sim = !!d.simulated;
    document.body.classList.toggle('has-sim-banner', sim);
    const banner = $('#simBanner');
    if (banner) banner.classList.toggle('hidden', !sim);
    const pill = $('#modePill');
    const pillText = $('#modePillText');
    if (pill) pill.className = 'mode-pill ' + (sim ? 'mode-simulated' : 'mode-live');
    if (pillText) pillText.textContent = sim ? 'SIMULATED MODE' : 'LIVE MODE';
    const footerMode = $('#footerMode');
    if (footerMode) footerMode.textContent = sim ? 'SIMULATED demo data — not real market observations' : 'LIVE data mode — real public free sources only';
    document.title = (sim ? 'SIMULATED — ' : '') + 'GSI Step 0A — Intraday Gold Sentiment Feasibility';
    document.documentElement.dataset.mode = sim ? 'SIMULATED' : 'LIVE';
  }

  function updateClockAndFreshness() {
    const now = Date.now();
    const clock = $('#utcClock');
    if (clock) clock.textContent = fmtUtcTime(now);
    const pill = $('#freshnessPill');
    const d = state.dashboard;
    if (!pill || !d) return;
    if (d.simulated) {
      pill.className = 'freshness-pill sim';
      pill.textContent = 'synthetic fixture · demo only';
      return;
    }
    const comp = compositeModel(d);
    const latest = comp && comp.latest;
    if (!latest) {
      pill.className = 'freshness-pill stale';
      pill.textContent = 'no observations yet';
      return;
    }
    const serverNow = now + (state.clockSkewMs || 0);
    const asOf = parseMs(latest.as_of);
    const age = asOf == null ? 0 : Math.max(0, (serverNow - asOf) / 1000);
    const st = latest.display ? latest.display.display_status : 'UNAVAILABLE';
    if (!latest.evaluated) {
      pill.className = 'freshness-pill stale';
      pill.textContent = 'UNAVAILABLE · warm-up · snapshot ' + Math.round(age) + 's ago';
    } else if (age <= 90 && (st === 'LIVE' || st === 'HISTORICAL')) {
      pill.className = 'freshness-pill fresh';
      pill.textContent = 'LIVE · ' + age.toFixed(1) + 's old';
    } else {
      pill.className = 'freshness-pill stale';
      pill.textContent = 'STALE · ' + Math.round(age) + 's old';
    }
  }

  function renderOverviewMeta() {
    const d = state.dashboard;
    const host = $('#overviewMeta');
    if (!host || !d) return;
    const items = [];
    items.push(badge(d.simulated ? 'SIMULATED' : 'LIVE', d.simulated ? 'Synthetic demonstration data in an isolated database' : 'Real free public data mode'));
    items.push(h('span', { class: 'pill-inline' }, 'Step 0A · provisional research'));
    items.push(h('span', { class: 'pill-inline' }, 'GSI ≠ probability'));
    if (d.generated_at) items.push(h('span', { class: 'pill-inline info', title: 'Server time when this payload was assembled' }, 'Rendered ' + fmtUtcTime(d.generated_at) + ' UTC'));
    setChildren(host, items);
  }

  // ===================================================================
  // Gauge (Canvas)
  // ===================================================================
  function drawGauge(canvas, score) {
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const w = rect.width || canvas.clientWidth || 260;
    const hgt = rect.height || canvas.clientHeight || 260;
    if (w < 10 || hgt < 10) return;
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(hgt * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, hgt);

    const cx = w / 2;
    const cy = hgt / 2;
    const R = Math.min(w, hgt) / 2 - Math.max(13, Math.min(w, hgt) * 0.06);
    const width = Math.max(9, R * 0.105);
    const start = Math.PI * 0.75;
    const sweep = Math.PI * 1.5;
    const hasScore = isNum(score);

    // soft ambient inner ring
    ctx.beginPath();
    ctx.arc(cx, cy, R - width * 0.95, 0, Math.PI * 2);
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.07)';
    ctx.lineWidth = 1;
    ctx.stroke();

    // track
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.arc(cx, cy, R, start, start + sweep);
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
    ctx.lineWidth = width;
    ctx.stroke();

    // ticks every 5 points; major every 25
    for (let i = 0; i <= 20; i++) {
      const a = start + sweep * (i / 20);
      const major = i % 5 === 0;
      const r1 = R - width / 2 - 5;
      const r2 = r1 - (major ? 11 : 6);
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
      ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
      ctx.strokeStyle = major ? 'rgba(232, 180, 74, 0.55)' : 'rgba(148, 163, 184, 0.26)';
      ctx.lineWidth = major ? 1.7 : 1;
      ctx.stroke();
    }

    // arc labels at the open bottom ends
    ctx.font = '600 10px "Segoe UI", system-ui, sans-serif';
    ctx.fillStyle = 'rgba(148, 163, 184, 0.75)';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const labelR = R - width * 1.75;
    ctx.fillText('0', cx + Math.cos(start) * labelR, cy + Math.sin(start) * labelR + 2);
    ctx.fillText('100', cx + Math.cos(start + sweep) * labelR, cy + Math.sin(start + sweep) * labelR + 2);

    if (hasScore) {
      const frac = clamp(Number(score) / 100, 0, 1);
      const grad = ctx.createLinearGradient(cx - R, cy, cx + R, cy);
      grad.addColorStop(0, '#f06a6a');
      grad.addColorStop(0.45, '#e8b44a');
      grad.addColorStop(0.55, '#f1c667');
      grad.addColorStop(1, '#3ecf96');
      ctx.beginPath();
      ctx.arc(cx, cy, R, start, start + Math.max(0.006, sweep * frac));
      ctx.strokeStyle = grad;
      ctx.lineWidth = width;
      ctx.lineCap = 'round';
      ctx.stroke();

      const ang = start + sweep * frac;
      const mx = cx + Math.cos(ang) * R;
      const my = cy + Math.sin(ang) * R;
      ctx.save();
      ctx.shadowColor = 'rgba(247, 210, 126, 0.85)';
      ctx.shadowBlur = 16;
      ctx.beginPath();
      ctx.arc(mx, my, width * 0.58, 0, Math.PI * 2);
      ctx.fillStyle = '#fff4d6';
      ctx.fill();
      ctx.restore();
      ctx.beginPath();
      ctx.arc(mx, my, width * 0.58, 0, Math.PI * 2);
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#8a5d16';
      ctx.stroke();
    } else {
      // neutral 50 marker: no active arc while suppressed / warming up
      const ang = start + sweep * 0.5;
      ctx.beginPath();
      ctx.arc(cx + Math.cos(ang) * R, cy + Math.sin(ang) * R, width * 0.3, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(148, 163, 184, 0.5)';
      ctx.fill();
    }
  }

  function redrawGauge() {
    const canvas = $('#gaugeCanvas');
    if (canvas) drawGauge(canvas, state.gauge.score);
  }
  // ===================================================================
  // Overview: alerts, hero, model compare, quality, KPI strip
  // ===================================================================
  function factorShortName(id, fallback) {
    return ({ gold_momentum: 'Gold', synthetic_usd: 'USD basket', silver_confirmation: 'Silver' })[id] || fallback || id;
  }
  function fmtLimit(v) {
    const x = Number(v);
    return Number.isFinite(x) ? (Number.isInteger(x) ? String(x) : String(x)) : '—';
  }
  function readingBox(label, value, sub, cls) {
    return h('div', { class: 'reading-box' },
      h('span', null, label),
      h('b', { class: cls || '' }, value),
      h('em', null, sub)
    );
  }

  function renderAlerts() {
    const d = state.dashboard;
    const host = $('#alerts');
    if (!host || !d) return;
    const items = (d.alerts || []).map((a) => {
      const lvl = a.level === 'simulated' ? 'alert-simulated' : (a.level === 'warning' ? 'alert-warning' : 'alert-info');
      const icon = a.level === 'simulated' ? '▲' : (a.level === 'warning' ? '!' : 'i');
      return h('div', { class: 'alert ' + lvl, role: 'status' },
        h('span', { class: 'alert-icon', 'aria-hidden': 'true' }, icon),
        h('div', null, h('strong', null, a.title), ' — ', h('span', null, a.detail))
      );
    });
    setChildren(host, items);
  }

  function smoothingText(s) {
    if (!s) return 'No smoothing state recorded for this snapshot.';
    const H = fmtLimit(s.half_life_minutes);
    const gap = fmtLimit(s.reset_gap_minutes);
    if (s.applied) {
      return `EMA α = ${n(s.alpha, 4)} over Δt = ${n(s.delta_seconds, 1)}s (H = ${H} min). Previous smoothed ${n(s.previous_smoothed_gsi, 2)} at ${fmtUtcTime(s.previous_as_of)} UTC. Formula: α = 1 − 2^(−Δt/H).`;
    }
    if (s.reason === 'first_valid_score') {
      return `First valid score: smoothed = raw. Later steps use α = 1 − 2^(−Δt/H) with H = ${H} min; reset after gaps > ${gap} min.`;
    }
    if (s.reason === 'gap_exceeded_reset') {
      return `Smoothed reset to raw: Δt = ${n(s.delta_seconds, 1)}s exceeds the ${gap}-minute reset gap (previous ${n(s.previous_smoothed_gsi, 2)} at ${fmtUtcTime(s.previous_as_of)} UTC).`;
    }
    if (s.reason === 'score_suppressed') {
      return `Score suppressed: smoothing state unchanged. Suppressed snapshots never update the EMA; the next valid score resumes from the last valid smoothed value, or resets if the gap exceeds ${gap} min.`;
    }
    if (s.reset) return `Smoothed reset to raw (${s.reason || 'interval reset'}).`;
    return `Smoothed = raw (${s.reason || 'no EMA step'}).`;
  }

  function renderHero() {
    const d = state.dashboard;
    const host = $('#heroScore');
    if (!host || !d) return;
    const model = compositeModel(d);
    if (!model) { setChildren(host, h('div', { class: 'loading-block' }, 'No model configured.')); return; }
    const latest = model.latest;
    const display = latest ? latest.display : model.latest_status;
    const st = (display && display.display_status) || 'UNAVAILABLE';
    const hasScore = !!(latest && latest.evaluated && isNum(latest.smoothed_gsi));
    const liveScore = hasScore && (st === 'LIVE' || st === 'SIMULATED');
    const staleScore = hasScore && st === 'STALE';
    const scoreValue = liveScore ? Number(latest.smoothed_gsi) : null;
    state.gauge.score = scoreValue;

    const dir = liveScore ? dirFromScore(latest.smoothed_gsi) : null;
    const scoreText = hasScore ? n(latest.smoothed_gsi, 1) : '—';
    const scoreCls = liveScore ? (Number(latest.smoothed_gsi) < 50 ? 'neg' : 'pos') : 'unavailable';
    const dirText = liveScore ? dir : (staleScore ? 'STALE' : st);
    const dirCls = liveScore ? dirClass(dir) : (staleScore ? 'neg' : 'flat');
    const caption = liveScore
      ? 'Composite GSI · 0–100 · not a probability'
      : (staleScore ? 'Last recorded score · STALE, not live' : (latest ? 'Score suppressed / unavailable · no imputation' : 'Waiting for the first observation'));
    const gaugeAria = liveScore
      ? `Composite GSI gauge: smoothed score ${n(latest.smoothed_gsi, 2)} of 100, ${dir}.`
      : `Composite GSI gauge: score unavailable (${st}).`;

    const gaugeWrap = h('div', { class: 'gauge-wrap' },
      h('canvas', { id: 'gaugeCanvas', class: 'gauge-canvas', role: 'img', 'aria-label': gaugeAria }),
      h('div', { class: 'gauge-center', 'aria-hidden': 'true' },
        h('div', { class: 'gauge-score ' + scoreCls }, scoreText),
        h('div', { class: 'gauge-direction ' + dirCls }, dirText),
        h('div', { class: 'gauge-caption' }, caption)
      )
    );

    const rawV = latest ? latest.raw_gsi : null;
    const smV = latest ? latest.smoothed_gsi : null;
    const contribSum = isNum(rawV) ? Number(rawV) - 50 : null;
    const readingRow = h('div', { class: 'hero-reading-row' },
      readingBox('Raw GSI', isNum(rawV) ? n(rawV, 2) : '—',
        isNum(rawV) ? `${dirFromScore(rawV)} · pre-smoothing` : (latest ? 'suppressed' : 'no observation'),
        isNum(rawV) ? (Number(rawV) >= 50 ? 'up' : 'down') : 'muted'),
      readingBox('Smoothed', isNum(smV) ? n(smV, 2) : '—',
        isNum(smV) ? (liveScore ? 'EMA H = 5m · live reading' : 'STALE recorded value') : (latest ? 'suppressed' : '—'),
        isNum(smV) ? (liveScore ? (Number(smV) >= 50 ? 'up' : 'down') : 'muted') : 'muted'),
      readingBox('Σ contributions', isNum(contribSum) ? pts(contribSum, 2) : '—',
        isNum(contribSum) ? 'raw − 50 = 50·Σ wᵢFᵢ' : 'not scored',
        isNum(contribSum) ? (contribSum >= 0 ? 'up' : 'down') : 'muted')
    );

    let explanation;
    if (liveScore) {
      const factorBits = (latest.factors || []).map((f) => {
        const ok = f.status === 'OK' && isNum(f.weighted_contribution_points);
        return factorShortName(f.id, f.label) + ' ' + (ok ? pts(f.weighted_contribution_points, 2) + ' (F ' + signed(f.F, 3) + ')' : 'unavailable');
      });
      explanation = h('p', { class: 'hero-explanation' },
        h('b', null, `${n(smV, 2)} is ${dir}`), ` — smoothed composite GSI; raw ${n(rawV, 2)}. `,
        'Contributions: ' + factorBits.join(' · ') + '.',
        (latest.smoothing && latest.smoothing.applied) ? '' : ' First valid score (smoothed = raw).'
      );
    } else if (staleScore) {
      explanation = h('p', { class: 'hero-explanation' },
        h('b', null, 'Latest stored evaluation is STALE. '), (display && display.explanation) || ''
      );
    } else if (latest) {
      const reasons = (latest.suppression_reasons || []).slice(0, 2).map((r) => `${r.code}${r.factor_id ? ' (' + r.factor_id + ')' : ''}: ${r.detail}`);
      explanation = h('p', { class: 'hero-explanation' },
        h('b', null, `Composite ${st}. `), (display && display.explanation) || '',
        reasons.length ? ' First blockers: ' + reasons.join('; ') + '.' : '',
        ' No neutral value is imputed and weights are never renormalised live.'
      );
    } else {
      explanation = h('p', { class: 'hero-explanation' },
        h('b', null, 'No observations collected yet. '),
        d.simulated ? 'Generate synthetic days with the simulate command or wait for the fixture to be created.' :
          'Start the collector with `python run.py run` (or import a raw poll file). The live dashboard never falls back to simulated data.'
      );
    }

    const factorDefs = (latest && latest.factors && latest.factors.length)
      ? latest.factors
      : (model.config.factors || []).map((f) => ({ id: f.id, label: f.label, weight: f.weight, status: 'MISSING', F: null, weighted_contribution_points: null, direction_note: f.direction_note }));
    const factorStrip = h('div', { class: 'hero-factor-strip' }, factorDefs.map((f, i) => {
      const ok = f.status === 'OK' && isNum(f.weighted_contribution_points);
      return h('div', { class: 'hfs-item', title: f.direction_note || f.label },
        h('div', { class: 'hfs-top' }, h('span', { class: 'hfs-dot', style: { background: factorColor(f.id, i) } }),
          f.label + ' · ' + Math.round(Number(f.weight) * 100) + '%'),
        h('div', { class: 'hfs-val ' + (ok ? valClass(f.weighted_contribution_points) : 'muted') },
          ok ? pts(f.weighted_contribution_points, 2) + ' · F ' + signed(f.F, 2) : 'missing / not scored')
      );
    }));

    const smoothingLine = h('div', { class: 'smoothing-line' },
      h('b', null, 'Smoothing: '), latest ? smoothingText(latest.smoothing) : 'EMA applies once a valid raw score exists.'
    );

    const chips = [];
    if (latest) {
      const sess = latest.session || {};
      chips.push(h('span', { class: 'pill-inline ' + (sess.low_liquidity ? 'warn' : ''), title: sess.note || '' },
        (sess.label || sess.name || 'Session') + ' session' + (sess.low_liquidity ? ' · low liquidity' : '')));
      chips.push(h('span', { class: 'pill-inline' }, 'Cycle #' + latest.cycle_id));
      if (latest.quality) {
        chips.push(latest.quality.quality_gate_ok
          ? h('span', { class: 'pill-inline good' }, 'Quality gate passed')
          : h('span', { class: 'pill-inline bad' }, 'Quality gate failed'));
      }
      if (latest.config_sha256) chips.push(h('span', { class: 'pill-inline', title: 'Config SHA-256: ' + latest.config_sha256 }, 'config ' + latest.config_sha256.slice(0, 12) + '…'));
    } else {
      chips.push(h('span', { class: 'pill-inline warn' }, 'awaiting first poll cycle'));
    }
    chips.push(h('span', { class: 'pill-inline info' }, 'provisional research · not v1.0'));

    // Readiness strip
    const warm = latest && latest.warmup ? latest.warmup : null;
    const features = (warm && warm.features) || [];
    const readyN = features.filter((f) => f.status === 'OK').length;
    const pills = features.length
      ? features.map((f) => h('span', {
          class: 'rp-pill ' + (f.status === 'OK' ? 'ok' : 'missing'),
          title: (f.label || '') + ' — ' + f.status + (f.reason_detail ? ': ' + f.reason_detail : '') + ' · baseline ' + f.baseline_n + '/' + f.baseline_required + ' prior samples',
        }, f.label.replace(/ return$/, '') + ' ', h('b', null, f.baseline_n + '/' + f.baseline_required)))
      : [h('span', { class: 'rp-pill' }, 'awaiting first cycle')];
    const countText = features.length
      ? `${readyN}/${features.length} subfeatures ready · ${warm.factor_ready}/${warm.factor_total} factors ready`
      : 'warm-up has not started';
    const readiness = h('div', { class: 'readiness-strip' },
      h('div', { class: 'readiness-head' },
        h('span', { class: 'rh-title' }, 'Causal baseline readiness'),
        h('span', { class: 'rh-count' }, countText)
      ),
      h('div', { class: 'rp-list' }, pills),
      h('p', { class: 'readiness-caption' },
        'Each subfeature needs 30 valid, strictly-prior samples pooled across sessions (60-day lookback) before its robust z-score exists. Any missing subfeature makes its factor unavailable and suppresses the whole model — never imputed or renormalised live.')
    );

    const stamp = latest
      ? h('div', { class: 'hero-stamp' },
          'Latest observation',
          h('b', null, fmtUtcDateTime(latest.as_of)),
          h('span', null, (latest.session ? latest.session.label : '') + ' session · ' + (d.simulated ? 'synthetic fixture' : 'real public quotes'))
        )
      : h('div', { class: 'hero-stamp' }, 'Latest observation', h('b', null, 'none yet'), h('span', null, d.simulated ? 'synthetic fixture' : 'live mode'));

    const leftTop = h('div', null,
      h('p', { class: 'eyebrow' }, 'Headline model · ' + (d.simulated ? 'SIMULATED DEMO — NOT MARKET EVIDENCE' : 'REAL FREE DATA')),
      h('h2', { class: 'hero-model-name' },
        model.display_name,
        h('span', { class: 'version-chip' }, 'v' + model.model_version),
        badge(st),
        h('span', { class: 'pill-inline' }, model.role || 'Headline')
      )
    );

    setChildren(host,
      h('div', { class: 'hero-top' }, leftTop, stamp),
      h('div', { class: 'hero-main' },
        gaugeWrap,
        h('div', { class: 'hero-detail' },
          readingRow,
          explanation,
          factorStrip,
          smoothingLine,
          h('div', { class: 'hero-chips' }, chips)
        )
      ),
      readiness
    );

    window.requestAnimationFrame(() => {
      const canvas = $('#gaugeCanvas');
      if (canvas) drawGauge(canvas, state.gauge.score);
    });
  }

  function renderModelCompare() {
    const d = state.dashboard;
    const host = $('#modelCompare');
    if (!host || !d) return;
    const comp = compositeModel(d);
    const base = baselineModel(d);
    const items = (d.models || []).map((m) => {
      const isComp = !!(comp && m.config_id === comp.config_id);
      const latest = m.latest;
      const st = latest ? ((latest.display && latest.display.display_status) || 'UNAVAILABLE')
        : ((m.latest_status && m.latest_status.display_status) || 'UNAVAILABLE');
      const sm = latest ? latest.smoothed_gsi : null;
      const raw = latest ? latest.raw_gsi : null;
      const dir = dirFromScore(sm);
      const pos = isNum(sm) ? clamp(Number(sm), 0, 100) : 50;
      const weights = (m.config.factors || []).map((f) => `${factorShortName(f.id, f.label)} ${Math.round(Number(f.weight) * 100)}%`).join(' · ');
      return h('button', {
        type: 'button',
        class: 'compare-item' + (state.selectedModel === m.config_id ? ' active' : ''),
        dataset: { action: 'select-model', config: m.config_id },
        'aria-pressed': state.selectedModel === m.config_id ? 'true' : 'false',
        title: 'Inspect ' + m.display_name + ' factor breakdown',
      },
        h('div', { class: 'ci-top' },
          h('span', { class: 'ci-role' }, isComp ? 'Headline · composite' : (m.role || 'Comparator')),
          badge(st)
        ),
        h('div', { class: 'ci-name' }, m.display_name),
        h('div', { class: 'ci-score-row' },
          h('span', { class: 'ci-score' + (isComp ? '' : ' blue') + (isNum(sm) ? '' : ' dim') }, isNum(sm) ? n(sm, 1) : '—', h('small', null, '/100')),
          h('span', { class: 'ci-dir ' + (dir ? dirClass(dir) : 'flat') }, dir || st)
        ),
        h('div', { class: 'ci-raw' }, 'Raw ' + (isNum(raw) ? n(raw, 2) : '—') + (latest ? ' · ' + fmtUtcTime(latest.as_of) + ' UTC' : ' · no data yet')),
        h('div', { class: 'ci-bar' }, isNum(sm) ? h('span', { class: 'ci-pin' + (isComp ? '' : ' blue'), style: { left: pos + '%' } }) : null),
        h('div', { class: 'ci-foot' },
          h('span', null, weights),
          h('span', null, `${m.scored_count || 0} scored / ${m.suppressed_count || 0} suppressed`)
        )
      );
    });
    let spreadNode;
    if (comp && base && comp.latest && base.latest && isNum(comp.latest.smoothed_gsi) && isNum(base.latest.smoothed_gsi)
        && (comp.latest.display && comp.latest.display.display_status !== 'STALE')) {
      const spread = Number(comp.latest.smoothed_gsi) - Number(base.latest.smoothed_gsi);
      spreadNode = h('div', { class: 'compare-spread' },
        h('span', null, 'Composite − baseline (smoothed)'),
        h('b', { class: spread > 0 ? 'up' : (spread < 0 ? 'down' : 'flat') }, pts(spread, 2))
      );
    } else {
      spreadNode = h('div', { class: 'compare-spread' },
        h('span', null, 'Composite − baseline (smoothed)'),
        h('b', { class: 'muted' }, '—')
      );
    }
    setChildren(host,
      h('div', { class: 'compare-head' }, h('h3', null, 'Model comparison'), h('span', null, 'both causal · same warm-up')),
      h('div', { class: 'compare-grid' }, items),
      spreadNode,
      h('div', { class: 'compare-hint' }, 'Independent gold-only baseline vs the three-factor free-data composite. Select a card to open its factor breakdown. The baseline is never mixed into the composite, and the composite never renormalises when a factor is missing.')
    );
  }

  function qItem(label, value, note) {
    return h('div', { class: 'q-item' },
      h('span', { class: 'q-label' }, label),
      h('span', { class: 'q-value' }, value),
      note ? h('span', { class: 'q-note' }, note) : null
    );
  }
  function renderQualityCard() {
    const d = state.dashboard;
    const host = $('#qualityCard');
    if (!host || !d) return;
    const comp = compositeModel(d);
    const latest = comp && comp.latest;
    const q = latest && latest.quality ? latest.quality : null;
    const qo = d.quality_overview || {};
    const eps = (q && Array.isArray(q.required_endpoints) && q.required_endpoints.length)
      ? q.required_endpoints.map((k) => Object.assign({ key: k }, (q.endpoints && q.endpoints[k]) || {}))
      : (qo.required_endpoints || []);
    const okCount = eps.filter((e) => e.ok).length;
    const maxAge = q && q.limits ? q.limits.max_source_age_seconds : 90;
    const maxSkew = q && q.limits ? q.limits.max_cross_endpoint_skew_seconds : 5;
    const skew = q ? q.required_set_skew_seconds : null;
    const age = q ? q.required_set_max_source_age_seconds : null;
    const gateOk = q ? !!q.quality_gate_ok : null;
    const epLabels = { gold_usd: 'XAU', silver_usd: 'XAG', eur_per_usd: 'EUR', gbp_per_usd: 'GBP', jpy_per_usd: 'JPY', cad_per_usd: 'CAD', chf_per_usd: 'CHF', sek_per_usd: 'SEK' };
    const dots = eps.map((e) => h('span', {
      class: 'ep-dot' + (e.ok ? '' : ' bad'),
      title: `${epLabels[e.key] || e.key} — ${e.ok ? 'OK' : 'FAILED'}`
        + (e.source_ts ? ' · source ' + fmtUtcTime(e.source_ts) + ' UTC' : '')
        + (isNum(e.age_seconds) ? ' · age ' + fmtAge(e.age_seconds) : '')
        + (e.error ? ' · ' + e.error : ''),
    }, epLabels[e.key] || e.key));

    const grid = [
      qItem('Provenance', d.simulated ? 'SIMULATED demo' : 'LIVE real feed',
        d.simulated ? 'Isolated synthetic database; never used in LIVE mode.' : 'Real free public sources; no simulated fallback exists.'),
      qItem('Oldest required source', isNum(age) ? `${fmtAge(age)} / ${fmtLimit(maxAge)}s limit` : '—',
        q ? (Number(age) <= Number(maxAge) ? 'Within freshness limit.' : 'Exceeded → quality gate fails.') : 'Awaiting a snapshot.'),
      qItem('Cross-endpoint skew', isNum(skew) ? `${fmtAge(skew)} / ${fmtLimit(maxSkew)}s limit` : '—',
        q ? (Number(skew) <= Number(maxSkew) ? 'Required endpoint timestamps consistent.' : 'Exceeded → quality gate fails.') : 'Across all required endpoints.'),
      qItem('Quality gate', gateOk == null ? '—' : (gateOk ? 'PASS' : 'FAIL'),
        q ? (gateOk ? 'All required quotes fresh and consistent.' : 'Model score suppressed by a quality check.') : 'No snapshot yet.'),
      qItem('Endpoint coverage', `${okCount}/${eps.length || 8} OK`, 'All 8 endpoints must be valid in a poll cycle.'),
      qItem('Observation window', `${int(d.cycles ? d.cycles.count : 0)} cycles`,
        (d.cycles && d.cycles.first_cycle_utc)
          ? fmtDuration((parseMs(d.cycles.last_cycle_utc) - parseMs(d.cycles.first_cycle_utc)) / 1000) + ' accrued'
          : 'No cycles stored yet.'),
    ];

    setChildren(host,
      h('div', { class: 'quality-head' },
        h('h3', null, 'Data quality & provenance'),
        h('span', null, `${okCount}/${eps.length || 8} endpoints OK · ${d.simulated ? 'synthetic' : 'live'}`)
      ),
      h('div', { class: 'quality-grid' }, grid),
      h('div', { class: 'ep-dots' }, dots.length ? dots : [h('span', { class: 'pill-inline' }, 'endpoint checks appear after first poll')]),
      h('div', { class: 'quality-foot' },
        `Limits: source age ≤ ${fmtLimit(maxAge)}s · cross-endpoint skew ≤ ${fmtLimit(maxSkew)}s · anchor lag ≤ 90s · max gap 120s. Missing inputs suppress the affected factor and the whole model score — never imputed, never renormalised live.`)
    );
  }

  function kpiCard(opts) {
    return h('div', { class: 'kpi', style: { '--kpi-accent': opts.accent || 'var(--gold)' } },
      h('div', { class: 'kpi-label' }, h('span', null, opts.label)),
      h('div', { class: 'kpi-value ' + (opts.valueClass || '') }, opts.value, opts.unit ? h('small', null, opts.unit) : null),
      h('div', { class: 'kpi-sub' }, opts.sub),
      opts.note ? h('div', { class: 'kpi-note' }, opts.note) : null
    );
  }
  function renderKpiStrip() {
    const d = state.dashboard;
    const host = $('#kpiStrip');
    if (!host || !d) return;
    const market = d.market;
    const ctx = d.context;
    const comp = compositeModel(d);
    const base = baselineModel(d);
    const compL = comp && comp.latest;
    const baseL = base && base.latest;
    const sim = !!d.simulated;

    // Gold
    let goldSub;
    if (market && market.gold) {
      goldSub = [h('span', null, 'Source age ' + fmtAge(market.gold.source_age_seconds)), h('span', { class: 'sep' }, '·'), h('span', null, (market.session && market.session.label ? market.session.label : '—') + ' session')];
    } else { goldSub = [h('span', { class: 'muted' }, 'No quote yet')]; }

    // Silver
    let silverSub;
    if (market && market.silver) {
      const gs = (market.gold && isNum(market.gold.value) && isNum(market.silver.value)) ? Number(market.gold.value) / Number(market.silver.value) : null;
      silverSub = [h('span', null, 'G/S ' + n(gs, 1)), h('span', { class: 'sep' }, '·'), h('span', null, 'age ' + fmtAge(market.silver.source_age_seconds))];
    } else { silverSub = [h('span', { class: 'muted' }, 'No quote yet')]; }

    // Synthetic USD
    let usdSub;
    const idx = market && market.synthetic_usd_index;
    if (ctx && ctx.comparison && isNum(ctx.comparison.difference_points)) {
      const diff = Number(ctx.comparison.difference_points);
      usdSub = [h('span', null, 'Live − ECB daily ref '), h('b', { class: diff >= 0 ? 'up' : 'down' }, pts(diff, 2))];
    } else {
      usdSub = [h('span', { class: 'muted' }, 'ECB daily reference comparison unavailable')];
    }

    // Composite minus baseline
    let spreadVal = '—'; let spreadSub; let spreadCls = '';
    const bothUsable = compL && baseL && isNum(compL.smoothed_gsi) && isNum(baseL.smoothed_gsi)
      && compL.display && (compL.display.display_status === 'LIVE' || compL.display.display_status === 'SIMULATED');
    if (bothUsable) {
      const diff = Number(compL.smoothed_gsi) - Number(baseL.smoothed_gsi);
      spreadVal = pts(diff, 2);
      spreadCls = diff > 0 ? 'up' : (diff < 0 ? 'down' : '');
      spreadSub = [
        h('span', null, 'Smoothed ' + n(compL.smoothed_gsi, 1) + ' vs ' + n(baseL.smoothed_gsi, 1)),
        h('span', { class: 'sep' }, '·'),
        h('span', null, 'raw ' + n(compL.raw_gsi, 1) + ' vs ' + n(baseL.raw_gsi, 1))
      ];
    } else {
      spreadSub = [h('span', { class: 'muted' }, 'Awaiting scored observations')];
    }

    // Window
    const cyc = d.cycles || {};
    let windowSub;
    if (cyc.count) {
      windowSub = [
        h('span', null, fmtDuration((parseMs(cyc.last_cycle_utc) - parseMs(cyc.first_cycle_utc)) / 1000)),
        h('span', { class: 'sep' }, '·'),
        h('span', null, 'last ' + fmtUtcTime(cyc.last_cycle_utc) + ' UTC')
      ];
    } else { windowSub = [h('span', { class: 'muted' }, 'No polls stored yet')]; }

    // Forward outcomes (headline composite)
    let ocVal = '—'; let ocSub;
    const ev = state.evidence;
    const evM = ev && ev.models && comp ? ev.models[comp.config_id] : null;
    if (evM && evM.horizons) {
      let resolved = 0; let pending = 0; let unresolved = 0;
      for (const hk of Object.keys(evM.horizons)) {
        const hz = evM.horizons[hk];
        resolved += Number(hz.resolved_n) || 0;
        pending += Number(hz.pending_n) || 0;
        unresolved += Number(hz.unresolved_n) || 0;
      }
      ocVal = int(resolved);
      ocSub = [
        h('span', null, int(pending) + ' pending'),
        h('span', { class: 'sep' }, '·'),
        h('span', null, int(unresolved) + ' unresolved'),
        h('span', { class: 'sep' }, '·'),
        h('span', null, '15/30/60m')
      ];
    } else if (state.evidenceError) {
      ocSub = [h('span', { class: 'muted' }, 'Evidence endpoint unavailable')];
    } else {
      ocSub = [h('span', { class: 'muted' }, 'No scored outcomes yet')];
    }

    setChildren(host,
      kpiCard({
        label: 'Gold spot', value: idx ? price(market.gold && market.gold.value, 2) : '—', unit: '/oz', accent: '#e8b44a',
        sub: goldSub, note: 'XAU/USD · Gold-API.com public quote',
      }),
      kpiCard({
        label: 'Silver spot', value: price(market && market.silver && market.silver.value, 2), unit: '/oz', accent: '#c3cfdf',
        sub: silverSub, note: 'XAG/USD · confirmation factor (+15%)',
      }),
      kpiCard({
        label: 'Synthetic USD basket', value: idx ? n(idx.value, 3) : '—', unit: 'idx', accent: '#6cb6ff',
        sub: usdSub, note: 'Synthetic USD basket — not official ICE DXY',
      }),
      kpiCard({
        label: 'Composite − baseline', value: spreadVal, unit: 'pts', accent: '#3ecf96', valueClass: spreadCls,
        sub: spreadSub, note: 'Smoothed GSI points · positive = composite more bullish',
      }),
      kpiCard({
        label: 'Observation window', value: int(cyc.count || 0), unit: 'cycles', accent: '#6cb6ff',
        sub: windowSub, note: '1 cycle = 8 endpoints polled every 30s',
      }),
      kpiCard({
        label: 'Forward outcomes', value: ocVal, unit: 'resolved', accent: '#c4a1ff',
        sub: ocSub, note: 'Composite across horizons · overlapping, exploratory only',
      })
    );
  }
  // ===================================================================
  // Factor breakdown + methodology math
  // ===================================================================
  function factorStat(label, value, sub, cls) {
    return h('div', { class: 'factor-stat' },
      h('span', null, label),
      h('b', { class: cls || '' }, value),
      h('em', null, sub)
    );
  }
  function sfCell(label, value, cls) {
    return h('div', { class: 'sf-cell' },
      h('span', null, label),
      h('b', { class: cls || '' }, value)
    );
  }
  function baselineMeta(sub) {
    const scope = sub.baseline_scope === 'all_sessions'
      ? 'pooled across all sessions'
      : (sub.baseline_session ? 'in ' + sub.baseline_session : 'same-session');
    if (isNum(sub.median)) {
      return `Causal baseline: ${sub.baseline_n}/${sub.baseline_required} strictly-prior samples ${scope} `
        + `(${fmtLimit(sub.baseline_lookback_days)}d lookback) · median ${pct(sub.median, 3)} · MAD ${pct(sub.mad, 3)} · `
        + `1.4826×MAD ${pct(sub.robust_scale_1_4826, 3)} · denominator ${pct(sub.scale_denominator, 3)} `
        + `(floor ${pct(sub.scale_floor, 3)})`
        + (sub.zero_mad_fallback_used ? ' · floor fallback active (robust scale at/below floor).' : '.');
    }
    return `Causal baseline: ${sub.baseline_n}/${sub.baseline_required} strictly-prior samples ${scope} available `
      + `· scale floor ${pct(sub.scale_floor, 3)} · z-score not computed for a missing subfeature.`;
  }
  function subfeatureBlock(sub) {
    const ok = sub.status === 'OK';
    const details = h('details', { class: 'sf-details' },
      h('summary', { title: 'Show anchor timestamps, prices, lags and robust baseline stats' },
        `Anchors & causal baseline · n ${sub.baseline_n}/${sub.baseline_required}`
        + (sub.zero_mad_fallback_used ? ' · floor fallback' : '')
        + (ok ? '' : ' · missing')
      ),
      h('div', { class: 'anchor-list' }, (sub.anchors || []).map((a) => h('div', { class: 'anchor-row' },
        h('span', { class: 'ar-role', title: 'Hard cutoff ' + fmtUtcDateTime(a.cutoff_utc) }, a.role),
        h('div', null,
          h('div', null,
            h('b', null, fmtUtcTime(a.anchor_utc) + ' UTC'), ' · ', anchorValue(sub.asset, a.value),
            ' · lag ', n(a.lag_seconds, 1) + 's'
          ),
          h('div', { class: 'anchor-meta' },
            `cutoff ${fmtUtcTime(a.cutoff_utc)} UTC · source age ${n(a.source_age_seconds, 1)}s · skew ${n(a.skew_seconds, 1)}s`
          )
        )
      ))),
      h('p', { class: 'anchor-meta' }, baselineMeta(sub))
    );
    return h('div', { class: 'subfeature' },
      h('div', { class: 'sf-head' },
        h('span', { class: 'sf-title' }, sub.label || sub.id),
        h('span', { class: 'sf-weight' }, `${Math.round(Number(sub.internal_weight) * 100)}% of factor`)
      ),
      h('div', { class: 'sf-grid' },
        sfCell('Raw return', ok ? pct(sub.raw_return, 3, true) : '—', ok ? valClass(sub.raw_return) : ''),
        sfCell('Robust Z', ok ? signed(sub.z, 2) : '—', ok ? valClass(sub.z) : ''),
        sfCell('Clipped signal', ok ? signed(sub.f, 3) : '—', ok ? valClass(sub.f) : ''),
        sfCell('Share of F', ok ? signed(Number(sub.internal_weight) * Number(sub.f), 3) : '—', ok ? valClass(sub.f) : '')
      ),
      (!ok && sub.reason) ? h('p', { class: 'anchor-meta', style: { color: '#ffc9c9' } },
        `Missing: ${sub.reason.code} — ${sub.reason.detail}`) : null,
      details
    );
  }
  function factorCard(f, index) {
    const col = factorColor(f.id, index);
    const ok = f.status === 'OK';
    const F = isNum(f.F) ? Number(f.F) : null;
    const contrib = isNum(f.weighted_contribution_points) ? Number(f.weighted_contribution_points) : null;
    const maxPts = 50 * Number(f.weight || 0);
    const fillPct = F == null ? 0 : Math.min(50, Math.abs(F) * 50);
    const dirNum = Number(f.direction) > 0 ? '+1' : '−1';
    const noteBits = [];
    if (f.direction_note) noteBits.push(f.direction_note);
    noteBits.push(`Direction ${dirNum}, weight ${Math.round(Number(f.weight) * 100)}% of active score; maximum contribution ±${n(maxPts, 1)} pts.`);
    if (f.asset_note) noteBits.push(f.asset_note);
    return h('article', { class: 'card factor-card' + (ok ? '' : ' missing') },
      h('div', { class: 'factor-head' },
        h('div', { class: 'factor-title-wrap' },
          h('span', { class: 'factor-dot', style: { background: col } }),
          h('h3', { class: 'factor-title' }, f.label)
        ),
        h('div', { class: 'factor-badges' },
          badge(ok ? 'OK' : 'MISSING'),
          h('span', { class: 'pill-inline' }, `${Math.round(Number(f.weight) * 100)}% weight`),
          h('span', { class: 'pill-inline ' + (Number(f.direction) < 0 ? 'info' : '') }, `direction ${dirNum}`)
        )
      ),
      h('div', { class: 'factor-main' },
        factorStat('Weighted signal F', F == null ? '—' : signed(F, 3), `direction ${dirNum} applied`, F == null ? '' : valClass(F)),
        factorStat('Contribution', contrib == null ? '—' : pts(contrib, 2), '50 × wᵢ × Fᵢ', contrib == null ? '' : valClass(contrib)),
        factorStat('Factor reading', isNum(f.factor_reading) ? n(f.factor_reading, 2) : '—', '50 + 50 × Fᵢ · 0–100', isNum(f.factor_reading) ? (Number(f.factor_reading) >= 50 ? 'up' : 'down') : '')
      ),
      h('div', { class: 'contrib-track' },
        h('span', { class: 'contrib-zero' }),
        F != null ? h('span', { class: 'contrib-fill ' + (F >= 0 ? 'pos' : 'neg'), style: { width: fillPct + '%' } }) : null
      ),
      h('div', { class: 'contrib-caption' },
        h('span', null, `−${n(maxPts, 1)} pts max bearish`),
        h('span', null, `+${n(maxPts, 1)} pts max bullish`)
      ),
      h('p', { class: 'factor-direction-note' }, noteBits.join(' ')),
      (!ok) ? h('div', { class: 'reason-box stack' },
        (f.missing_reasons || []).length
          ? f.missing_reasons.map((r) => h('div', { class: 'reason-item' }, h('code', null, r.code), h('span', null, r.detail)))
          : h('span', null, 'Factor unavailable; no reason recorded.')
      ) : null,
      (f.subfeatures || []).map((sub) => subfeatureBlock(sub))
    );
  }
  function renderFactors() {
    const d = state.dashboard;
    if (!d) return;
    const model = selectedModel();
    if (!model) return;
    const comp = compositeModel(d);
    const cfg = model.config || {};
    const latest = model.latest;
    const tabsHost = $('#factorTabs');
    if (tabsHost) {
      setChildren(tabsHost, (d.models || []).map((m) => {
        const active = m.config_id === model.config_id;
        const isComp = !!(comp && comp.config_id === m.config_id);
        return h('button', {
          type: 'button', class: 'tab' + (active ? ' active' : ''), role: 'tab',
          'aria-selected': active ? 'true' : 'false',
          dataset: { action: 'select-model', config: m.config_id },
          title: m.description || m.display_name,
        },
          h('span', { class: 'tab-role' }, isComp ? 'Composite' : 'Baseline'),
          m.display_name
        );
      }));
    }

    const sumHost = $('#factorSummary');
    if (sumHost) {
      const totalW = (cfg.factors || []).reduce((a, f) => a + Number(f.weight || 0), 0) || 1;
      const bar = h('div', { class: 'weight-bar' }, (cfg.factors || []).map((f, i) => h('span', {
        class: 'weight-seg',
        style: { width: (Number(f.weight) / totalW * 100) + '%', background: factorColor(f.id, i) },
        title: `${f.label} — ${Math.round(Number(f.weight) * 100)}%`,
      })));
      const legend = h('div', { class: 'weight-legend' }, (cfg.factors || []).map((f, i) => h('span', null,
        h('i', { style: { background: factorColor(f.id, i) } }),
        `${f.label} · ${Math.round(Number(f.weight) * 100)}%`
      )));
      setChildren(sumHost, h('div', { class: 'factor-summary' },
        h('div', { class: 'fs-block' },
          h('span', { class: 'fs-title' }, model.display_name),
          latest ? badge((latest.display && latest.display.display_status) || 'UNAVAILABLE') : badge('UNAVAILABLE'),
          h('span', { class: 'fs-note' }, `${model.role || ''} · ${model.description || ''}`)
        ),
        h('div', { class: 'fs-block' }, bar, legend),
        h('div', { class: 'fs-block' },
          h('span', { class: 'fs-note' }, latest
            ? `Latest snapshot ${fmtUtcDateTime(latest.as_of)} · ${latest.evaluated ? 'scored' : 'suppressed'} · raw ${n(latest.raw_gsi, 2)} · smoothed ${n(latest.smoothed_gsi, 2)}`
            : 'No snapshot yet — weights shown from the versioned config.')
        )
      ));
    }

    const cardsHost = $('#factorCards');
    if (cardsHost) {
      if (!latest) {
        const facs = (cfg.factors || []).map((f, i) => h('span', { class: 'rp-pill missing', title: f.direction_note || '' },
          h('span', { class: 'hfs-dot', style: { background: factorColor(f.id, i) } }),
          `${f.label} · ${Math.round(Number(f.weight) * 100)}%`));
        setChildren(cardsHost, h('article', { class: 'card', style: { 'grid-column': '1 / -1' } },
          h('p', { class: 'empty-inline' }, 'No snapshot has been evaluated for this model yet. Factor cards appear after the first poll cycle; configured factor weights: '),
          h('div', { class: 'rp-list' }, facs)
        ));
      } else {
        setChildren(cardsHost, (latest.factors || []).map((f, i) => factorCard(f, i)));
      }
    }

    const exHost = $('#excludedFactors');
    if (exHost) {
      const ex = d.excluded_factors || [];
      setChildren(exHost,
        h('h3', { class: 'card-title' }, 'Excluded from the live score'),
        h('p', { class: 'card-sub' }, 'These factors carry zero weight and are never replaced with neutral values, proxies or synthetic data. Exclusions apply to the composite model; the baseline is gold-only by design.'),
        h('div', { class: 'excluded-list' }, ex.length ? ex.map((item) => h('div', { class: 'excluded-item' },
          h('div', { class: 'excluded-head' }, h('span', null, item.label), badge('EXCLUDED')),
          h('p', null, item.reason)
        )) : [h('p', { class: 'empty-inline' }, 'No excluded factors recorded in the configuration.')])
      );
    }

    const fc = $('#formulaCard');
    if (fc) {
      const sc = cfg.score || {};
      const sm = cfg.smoothing || {};
      const nm = cfg.normalization || {};
      const clipZ = fmtLimit(sc.clip_z != null ? sc.clip_z : 3);
      const madConst = fmtLimit(nm.mad_consistency_constant != null ? nm.mad_consistency_constant : 1.4826);
      const halfLife = fmtLimit(sm.half_life_minutes != null ? sm.half_life_minutes : 5);
      const resetGap = fmtLimit(sm.reset_gap_minutes != null ? sm.reset_gap_minutes : 15);
      const rows = [
        ['Raw score', `GSI_raw = ${fmtLimit(sc.neutral != null ? sc.neutral : 50)} + ${fmtLimit(sc.span != null ? sc.span : 50)} × Σ wᵢ·Fᵢ`],
        ['Contribution', `pointsᵢ = ${fmtLimit(sc.span != null ? sc.span : 50)} × wᵢ × Fᵢ   ⇒   Σ pointsᵢ = raw − 50`],
        ['Factor signal', `Fᵢ = directionᵢ × Σⱼ vᵢⱼ · clip(Zᵢⱼ / ${clipZ}, −1, +1)`],
        ['Normalization', `Z = (X − median(B)) / max(${madConst} × MAD(B), feature scale floor)`],
        ['Smoothing', `α = 1 − 2^(−Δt / ${halfLife} min); smoothed = (1 − α)·prev + α·raw; reset if gap > ${resetGap} min`],
        ['Missing data', 'any missing vᵢⱼ ⇒ factor missing ⇒ whole model suppressed (no live renormalisation)'],
      ];
      setChildren(fc,
        h('h3', { class: 'card-title' }, 'Scoring math — ' + model.display_name),
        h('div', { class: 'formula-list' }, rows.map(([k, v]) => h('div', { class: 'formula-row' }, h('span', null, k), h('code', null, v)))),
        h('p', { class: 'formula-foot' },
          `Active weights sum to ${n((cfg.factors || []).reduce((a, f) => a + Number(f.weight || 0), 0), 2)}; F ∈ [−1, +1]. With all F = +1 the raw score is 100; with all F = −1 it is 0. Causal baseline: ${fmtLimit(nm.min_baseline_samples)}–${fmtLimit(nm.max_baseline_samples)} strictly-prior samples ${nm.same_session_class ? 'in the same session class' : 'pooled across all sessions'}, ${fmtLimit(nm.lookback_days)}-day lookback, zero-MAD fallback to the feature scale floor.`),
        h('div', { class: 'config-link-row' }, (d.models || []).map((m) => h('a', {
          class: 'inline-link', href: '/configs/' + encodeURIComponent(m.config.source_file), target: '_blank', rel: 'noopener',
          title: 'SHA-256 ' + m.config.config_sha256,
        }, m.config.source_file + ' (' + String(m.config.config_sha256).slice(0, 10) + '…)'))),
        h('p', { class: 'formula-foot' }, 'Selected model config is versioned and hashed; the UI shows only values computed by the backend from stored raw cycles.')
      );
    }
  }

  // ===================================================================
  // Market tape + context-only cards + calendar
  // ===================================================================
  function renderMarketCards() {
    const d = state.dashboard;
    const host = $('#marketGrid');
    if (!host || !d) return;
    const market = d.market;
    const provLabel = d.simulated ? 'SIMULATED' : 'LIVE';
    const sess = market && market.session ? market.session : null;
    const gold = market && market.gold;
    const silver = market && market.silver;
    const idx = market && market.synthetic_usd_index;
    const ctx = d.context;
    const comp = compositeModel(d);
    const compLatest = comp && comp.latest;
    const goldFactor = compLatest ? (compLatest.factors || []).find((f) => f.id === 'gold_momentum') : null;
    const silverFactor = compLatest ? (compLatest.factors || []).find((f) => f.id === 'silver_confirmation') : null;
    const usdFactor = compLatest ? (compLatest.factors || []).find((f) => f.id === 'synthetic_usd') : null;
    const getSub = (factor, id) => (factor && factor.subfeatures ? factor.subfeatures.find((s) => s.id === id) : null);

    // --- Gold card ---
    const goldSeries = ((d.series && d.series.gold) || []).map((p) => ({ t: parseMs(p.t), v: Number(p.v) }))
      .filter((p) => p.t != null && Number.isFinite(p.v));
    let hi = null; let lo = null;
    for (const p of goldSeries) { if (hi == null || p.v > hi) hi = p.v; if (lo == null || p.v < lo) lo = p.v; }
    const goldChange = (minutes) => {
      if (!gold || !isNum(gold.value) || !goldSeries.length) return null;
      const target = goldSeries[goldSeries.length - 1].t - minutes * 60000;
      let best = null;
      for (const p of goldSeries) { if (p.t <= target) best = p; else break; }
      if (!best || best.v <= 0) return null;
      if (target - best.t > 120000) return null;
      return Number(gold.value) / best.v - 1;
    };
    const changeChips = [5, 15, 60].map((m) => {
      const c = goldChange(m);
      return h('span', { class: 'pill-inline ' + (c == null ? '' : (c > 0 ? 'up' : (c < 0 ? 'down' : ''))), title: `Change in spot gold over the stored window (${m} minutes ago → latest)` },
        `${m}m ` + (c == null ? '—' : pct(c, 3, true)));
    });
    const goldCard = h('article', { class: 'card market-card' },
      h('div', { class: 'mc-top' },
        h('div', null, h('h3', { class: 'mc-title' }, 'Gold (XAU/USD)'), h('div', { class: 'mc-sub' }, 'Primary momentum input · 60% weight')),
        h('div', { class: 'badge-row' }, badge(provLabel), goldFactor ? badge(goldFactor.status === 'OK' ? 'OK' : 'MISSING') : null)
      ),
      gold ? [
        h('div', { class: 'mc-sub', style: { marginTop: '7px' } }, 'Gold-API.com /price/XAU · source ' + fmtUtcTime(gold.source_ts) + ' UTC · age ' + fmtAge(gold.source_age_seconds)),
        h('div', { class: 'mc-price' }, price(gold.value, 2), h('small', null, '/ troy oz')),
        h('div', { class: 'mc-change-row' }, h('span', { class: 'muted', style: { fontSize: '9.5px' } }, 'Stored-window change:'), changeChips),
        h('div', { class: 'mc-stats' },
          h('div', { class: 'mc-stat' }, h('span', null, 'Source age'), h('b', null, fmtAge(gold.source_age_seconds))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Source timestamp'), h('b', null, fmtUtcTime(gold.source_ts) + ' UTC')),
          h('div', { class: 'mc-stat' }, h('span', null, 'Window high'), h('b', null, price(hi, 2))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Window low'), h('b', null, price(lo, 2)))
        ),
        h('p', { class: 'mc-note' }, 'Real free quote (aggregator of unnamed upstream providers, ~30s cadence; not exchange-level). Price changes use only stored snapshots from this run; no pre-run intraday history was seeded.')
      ] : h('p', { class: 'empty-inline' }, 'No gold quote stored yet. The live collector populates this card after the first poll cycle.')
    );

    // --- Silver card ---
    const ratio = (gold && silver && isNum(gold.value) && isNum(silver.value) && Number(silver.value) > 0)
      ? Number(gold.value) / Number(silver.value) : null;
    const silverChips = silverFactor
      ? (silverFactor.subfeatures || []).map((sub) => h('span', {
          class: 'pill-inline ' + (sub.status === 'OK' ? (Number(sub.raw_return) >= 0 ? 'up' : 'down') : ''),
          title: sub.label + (sub.status === 'OK' ? ' — raw return ' + pct(sub.raw_return, 3, true) : ' — ' + ((sub.reason && sub.reason.code) || 'missing')),
        }, `${sub.short_label || sub.interval_label || sub.id} ` + (sub.status === 'OK' ? pct(sub.raw_return, 3, true) : '—')))
      : [];
    const silverCard = h('article', { class: 'card market-card' },
      h('div', { class: 'mc-top' },
        h('div', null, h('h3', { class: 'mc-title' }, 'Silver (XAG/USD)'), h('div', { class: 'mc-sub' }, 'Confirmation input · 15% weight · direction +1')),
        h('div', { class: 'badge-row' }, badge(provLabel), silverFactor ? badge(silverFactor.status === 'OK' ? 'OK' : 'MISSING') : null)
      ),
      silver ? [
        h('div', { class: 'mc-sub', style: { marginTop: '7px' } }, 'Gold-API.com /price/XAG · source ' + fmtUtcTime(silver.source_ts) + ' UTC · age ' + fmtAge(silver.source_age_seconds)),
        h('div', { class: 'mc-price' }, price(silver.value, 2), h('small', null, '/ troy oz')),
        h('div', { class: 'mc-change-row' }, h('span', { class: 'muted', style: { fontSize: '9.5px' } }, 'Anchored returns (latest snapshot):'), silverChips.length ? silverChips : h('span', { class: 'pill-inline' }, 'no snapshot yet')),
        h('div', { class: 'mc-stats' },
          h('div', { class: 'mc-stat' }, h('span', null, 'Gold / silver ratio'), h('b', null, n(ratio, 1))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Source age'), h('b', null, fmtAge(silver.source_age_seconds))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Endpoint skew'), h('b', null, fmtAge(silver.skew_seconds))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Factor status'), h('b', null, silverFactor ? (silverFactor.status === 'OK' ? 'OK · F ' + signed(silverFactor.F, 2) : 'MISSING') : '—'))
        ),
        h('p', { class: 'mc-note' }, 'Silver is a lower-weighted confirmation factor. Only stored quote-derived returns are used; no fabricated volume, futures basis or lease-rate input.')
      ] : h('p', { class: 'empty-inline' }, 'No silver quote stored yet.')
    );

    // --- Synthetic USD card ---
    const fx = (market && market.fx) || {};
    const fxKeys = ['eur_per_usd', 'gbp_per_usd', 'jpy_per_usd', 'cad_per_usd', 'chf_per_usd', 'sek_per_usd'];
    const fxNodes = fxKeys.map((k) => {
      const x = fx[k];
      if (!x) return null;
      const pair = x.pair || k;
      const decimals = (pair === 'USDJPY' || pair === 'USDSEK') ? 3 : 5;
      return h('div', { class: 'fx-item', title: `${x.label || pair} · ${x.ok ? 'OK' : 'FAILED'}${x.source_ts ? ' · source ' + fmtUtcTime(x.source_ts) + ' UTC' : ''}${x.error ? ' · ' + x.error : ''}` },
        h('span', { class: 'fx-pair' }, pair),
        h('span', { class: 'fx-val' }, x.ok && isNum(x.pair_value) ? n(x.pair_value, decimals) : '—'),
        h('span', { class: 'fx-age' }, x.ok && isNum(x.age_seconds) ? fmtAge(x.age_seconds) : '')
      );
    }).filter(Boolean);
    const usdSub15 = getSub(usdFactor, 'usd_ret_15_60m');
    const cmp = ctx && ctx.comparison ? ctx.comparison : null;
    const usdCard = h('article', { class: 'card market-card' },
      h('div', { class: 'mc-top' },
        h('div', null, h('h3', { class: 'mc-title' }, 'Synthetic USD basket'), h('div', { class: 'mc-sub' }, 'Inverse input · 25% weight · direction −1')),
        h('div', { class: 'badge-row' }, badge(provLabel), usdFactor ? badge(usdFactor.status === 'OK' ? 'OK' : 'MISSING') : null)
      ),
      idx ? [
        h('div', { class: 'mc-sub', style: { marginTop: '7px' } }, 'ICE USDX formula × 6 live FX rates · oldest source ' + fmtUtcTime(idx.source_ts) + ' UTC'),
        h('div', { class: 'mc-price blue' }, n(idx.value, 3), h('small', null, 'index level')),
        h('div', { class: 'disclosure-inline blue' }, d.synthetic_usd_disclosure || 'Synthetic USD basket — not official ICE DXY.'),
        h('div', { class: 'mc-stats' },
          h('div', { class: 'mc-stat' }, h('span', null, 'Oldest source age'), h('b', null, fmtAge(idx.source_age_seconds))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Endpoint skew'), h('b', null, fmtAge(idx.skew_seconds))),
          h('div', { class: 'mc-stat' }, h('span', null, 'Basket 15–60m return'), h('b', { class: usdSub15 && usdSub15.status === 'OK' ? valClass(usdSub15.raw_return) : '' }, usdSub15 && usdSub15.status === 'OK' ? pct(usdSub15.raw_return, 3, true) : '—')),
          h('div', { class: 'mc-stat' }, h('span', null, 'Live − ECB daily ref'), h('b', { class: cmp && isNum(cmp.difference_points) ? (cmp.difference_points >= 0 ? 'pos' : 'neg') : '' }, cmp && isNum(cmp.difference_points) ? pts(cmp.difference_points, 2) : '—'))
        ),
        h('div', { class: 'fx-grid' }, fxNodes.length ? fxNodes : [h('span', { class: 'muted' }, 'No FX rates stored yet')]),
        h('div', { class: 'spot-source-row' },
          h('span', null, 'Pairs: EURUSD, GBPUSD, USDJPY, USDCAD, USDCHF, USDSEK (derived from per-USD rates)'),
          (cmp && isNum(cmp.live_synthetic_usd_index) && isNum(cmp.daily_reference_synthetic_usd_index))
            ? h('code', null, `live ${n(cmp.live_synthetic_usd_index, 2)} vs daily ref ${n(cmp.daily_reference_synthetic_usd_index, 2)}`)
            : null
        ),
        h('p', { class: 'mc-note' }, 'ICE USDX weights: EUR −0.576, JPY +0.136, GBP −0.119, CAD +0.091, SEK +0.042, CHF +0.036. Rising basket ⇒ lower GSI contribution (inverse direction). Synthetic basket — not official ICE DXY.')
      ] : h('p', { class: 'empty-inline' }, 'No synthetic USD basket stored yet. It requires all six FX endpoints to be valid in one cycle.')
    );

    setChildren(host, goldCard, silverCard, usdCard);
  }

  function fmtPairValue(pair, v) {
    if (!isNum(v)) return '—';
    return n(v, (pair === 'USDJPY' || pair === 'USDSEK') ? 3 : 5);
  }

  function renderContextCards() {
    const d = state.dashboard;
    if (!d) return;
    const ctx = d.context;
    const host = $('#contextGrid');
    const calHost = $('#calendarCard');
    const sim = !!d.simulated;

    // --- Treasury ---
    const tr = ctx && ctx.treasury ? ctx.treasury : null;
    let trCard;
    if (!tr) {
      trCard = h('article', { class: 'card context-card' },
        h('div', { class: 'cc-head' }, h('h3', { class: 'cc-title' }, 'U.S. Treasury yields'), badge('UNAVAILABLE')),
        h('div', { class: 'context-error' }, 'Context payload unavailable — Treasury was not fetched.')
      );
    } else {
      const data = tr.data;
      const latest = data && data.latest ? data.latest : null;
      const prev = data && data.previous ? data.previous : null;
      const body = [];
      if (latest) {
        const spread = Number(latest.spread_10y_2y_bp);
        const tenPrev = prev && isNum(prev.ten_year_pct) ? Number(prev.ten_year_pct) : null;
        const tenChg = (tenPrev != null && isNum(latest.ten_year_pct)) ? (Number(latest.ten_year_pct) - tenPrev) * 100 : null;
        body.push(
          h('div', { class: 'cc-big-row' },
            h('span', { class: 'cc-big' }, n(latest.ten_year_pct, 2), h('small', null, '% · 10Y')),
            h('span', { class: 'cc-big', style: { fontSize: '18px', color: 'var(--text-2)' } }, n(latest.two_year_pct, 2), h('small', null, '% · 2Y')),
            h('span', { class: 'pill-inline ' + (spread >= 0 ? 'info' : 'warn') }, `10Y−2Y ${signed(spread, 0)} bp`),
            isNum(data.spread_change_bp) ? h('span', { class: 'pill-inline ' + (data.spread_change_bp > 0 ? 'warn' : 'info') }, `spread d/d ${signed(data.spread_change_bp, 0)} bp`) : null
          ),
          h('div', { class: 'cc-asof' }, `Official daily par yield curve · as of ${latest.date} (prior business day) · fetched ${fmtUtcTime(tr.fetched_at)} UTC`),
          h('div', { class: 'mini-bars' },
            h('div', { class: 'mini-bar-row' }, h('span', { class: 'mbr-label' }, '10Y yield'), h('span', { class: 'mini-bar-track' }, h('span', { class: 'mini-bar-fill', style: { width: clamp(Number(latest.ten_year_pct) / 6 * 100, 0, 100) + '%' } })), h('span', { class: 'mini-bar-val' }, n(latest.ten_year_pct, 2) + '%')),
            h('div', { class: 'mini-bar-row' }, h('span', { class: 'mbr-label' }, '2Y yield'), h('span', { class: 'mini-bar-track' }, h('span', { class: 'mini-bar-fill blue', style: { width: clamp(Number(latest.two_year_pct) / 6 * 100, 0, 100) + '%' } })), h('span', { class: 'mini-bar-val' }, n(latest.two_year_pct, 2) + '%'))
          ),
          h('div', { class: 'mc-stats' },
            h('div', { class: 'mc-stat' }, h('span', null, '2Y yield'), h('b', null, n(latest.two_year_pct, 2) + '%')),
            h('div', { class: 'mc-stat' }, h('span', null, '10Y yield'), h('b', null, n(latest.ten_year_pct, 2) + '%')),
            h('div', { class: 'mc-stat' }, h('span', null, '10Y−2Y spread'), h('b', { class: spread < 0 ? 'neg' : '' }, signed(spread, 0) + ' bp')),
            h('div', { class: 'mc-stat' }, h('span', null, '10Y change d/d'), h('b', { class: tenChg == null ? '' : (tenChg > 0 ? 'neg' : (tenChg < 0 ? 'pos' : '')) }, isNum(tenChg) ? signed(tenChg, 1) + ' bp' : '—'))
          ),
          (data.recent && data.recent.length) ? h('div', { class: 'mini-table-wrap', style: { marginTop: '10px' } },
            h('table', { class: 'mini-table' },
              h('thead', null, h('tr', null, h('th', null, 'Date'), h('th', null, '2Y %'), h('th', null, '10Y %'), h('th', null, '10Y−2Y bp'))),
              h('tbody', null, data.recent.slice().reverse().map((r) => h('tr', null,
                h('td', null, r.date), h('td', null, n(r.two_year_pct, 2)), h('td', null, n(r.ten_year_pct, 2)), h('td', null, signed(r.spread_10y_2y_bp, 0))
              )))
            )
          ) : null
        );
      }
      if (tr.status !== 'OK' || tr.stale) {
        body.push(h('div', { class: 'context-error' }, `${tr.status}${tr.stale ? ' — serving last cached data' : ''}${tr.error ? ': ' + tr.error : ''}`));
      }
      if (!body.length) body.push(h('p', { class: 'empty-inline' }, 'No Treasury data available yet.'));
      trCard = h('article', { class: 'card context-card' },
        h('div', { class: 'cc-head' },
          h('div', { class: 'cc-title-row' }, h('h3', { class: 'cc-title' }, 'U.S. Treasury yields'), badge(tr.provenance_label || 'HISTORICAL'), badge(tr.status)),
          h('span', { class: 'cc-asof' }, latest ? 'as of ' + latest.date : '')
        ),
        body,
        h('div', { class: 'disclosure-inline' }, 'Context only — daily/prior-business-day yields are excluded from every live GSI value. No intraday yield feed was verified as free and permitted.')
      );
    }

    // --- Frankfurter / ECB ---
    const fr = ctx && ctx.frankfurter ? ctx.frankfurter : null;
    let frCard;
    if (!fr) {
      frCard = h('article', { class: 'card context-card' },
        h('div', { class: 'cc-head' }, h('h3', { class: 'cc-title' }, 'ECB daily FX reference (Frankfurter)'), badge('UNAVAILABLE')),
        h('div', { class: 'context-error' }, 'Context payload unavailable — daily reference rates were not fetched.')
      );
    } else {
      const data = fr.data;
      const cmp = ctx.comparison || null;
      const body = [];
      if (data) {
        const pairs = ['EURUSD', 'GBPUSD', 'USDJPY', 'USDCAD', 'USDCHF', 'USDSEK'];
        const pairVals = data.fx_pairs || {};
        body.push(
          h('div', { class: 'cc-big-row' },
            h('span', { class: 'cc-big' }, n(data.synthetic_usd_basket_reference, 3), h('small', null, 'synthetic USD basket · daily ref')),
            badge('DELAYED')
          ),
          h('div', { class: 'cc-asof' }, `ECB reference date ${data.date} · published once per TARGET business day (~16:00 CET) · fetched ${fmtUtcTime(fr.fetched_at)} UTC`),
          h('div', { class: 'mc-stats' },
            h('div', { class: 'mc-stat' }, h('span', null, 'Live synthetic index'), h('b', null, cmp && isNum(cmp.live_synthetic_usd_index) ? n(cmp.live_synthetic_usd_index, 3) : '—')),
            h('div', { class: 'mc-stat' }, h('span', null, 'Live − daily ref'), h('b', { class: cmp && isNum(cmp.difference_points) ? (cmp.difference_points >= 0 ? 'pos' : 'neg') : '' }, cmp && isNum(cmp.difference_points) ? pts(cmp.difference_points, 2) : '—')),
            h('div', { class: 'mc-stat' }, h('span', null, 'Reference base'), h('b', null, data.base || 'USD')),
            h('div', { class: 'mc-stat' }, h('span', null, 'Cache age'), h('b', null, fmtAge(fr.cache_age_seconds)))
          ),
          h('div', { class: 'fx-grid' }, pairs.map((p) => h('div', { class: 'fx-item' },
            h('span', { class: 'fx-pair' }, p),
            h('span', { class: 'fx-val' }, fmtPairValue(p, pairVals[p]))
          ))),
          h('p', { class: 'mc-note' }, 'Same ICE USDX formula applied to ECB daily reference rates. Levels differ from the live synthetic basket by construction (once-a-day fixing vs intraday quotes); shown for cross-check only.')
        );
      }
      if (fr.status !== 'OK' || fr.stale) {
        body.push(h('div', { class: 'context-error' }, `${fr.status}${fr.stale ? ' — serving last cached data' : ''}${fr.error ? ': ' + fr.error : ''}`));
      }
      if (!body.length) body.push(h('p', { class: 'empty-inline' }, 'No daily FX reference data available yet.'));
      frCard = h('article', { class: 'card context-card' },
        h('div', { class: 'cc-head' },
          h('div', { class: 'cc-title-row' }, h('h3', { class: 'cc-title' }, 'ECB daily FX reference'), badge(fr.provenance_label || 'DELAYED'), badge(fr.status)),
          h('span', { class: 'cc-asof' }, data ? 'reference date ' + data.date : '')
        ),
        body,
        h('div', { class: 'disclosure-inline blue' }, (fr.synthetic_disclosure || d.synthetic_usd_disclosure || 'Synthetic USD basket — not official ICE DXY.') + ' DELAYED daily context only; excluded from the live score.')
      );
    }
    setChildren(host, trCard, frCard);

    // --- Calendar ---
    if (!calHost) return;
    const ev = ctx && ctx.events ? ctx.events : null;
    if (!ev) {
      setChildren(calHost,
        h('div', { class: 'cc-head' }, h('h3', { class: 'cc-title' }, 'Official event calendar'), badge('UNAVAILABLE')),
        h('div', { class: 'context-error' }, 'Context payload unavailable — official calendars were not fetched.')
      );
      return;
    }
    const relOrder = { ONGOING: 0, UPCOMING: 1, RECENT: 2, UNKNOWN: 3 };
    const sortEvents = (arr) => (arr || []).slice().sort((a, b) => {
      const oa = relOrder[a.relation] != null ? relOrder[a.relation] : 3;
      const ob = relOrder[b.relation] != null ? relOrder[b.relation] : 3;
      if (oa !== ob) return oa - ob;
      const da = String(a.datetime_utc || ((a.start_date || a.date || '') + 'T00:00:00Z'));
      const db = String(b.datetime_utc || ((b.start_date || b.date || '') + 'T00:00:00Z'));
      if (da === db) return 0;
      return a.relation === 'RECENT' ? (da < db ? 1 : -1) : (da < db ? -1 : 1);
    });
    const fomcEvents = sortEvents((ev.fomc && ev.fomc.events) || []);
    const beaEvents = sortEvents((ev.bea && ev.bea.events) || []);

    const fomcRows = fomcEvents.length ? fomcEvents.map((e) => {
      const short = e.start_date === e.end_date ? e.start_date.slice(5) : (e.start_date.slice(5) + '→' + e.end_date.slice(5));
      const tip = `${e.title} · ${e.decision_time_note || ''} · Source: ${e.source || 'Federal Reserve Board'}`;
      return h('div', { class: 'event-row', title: tip },
        h('span', { class: 'event-date' }, short),
        h('span', { class: 'event-title' }, e.title, e.seps ? h('span', { class: 'fomc-flag', title: 'Includes Summary of Economic Projections' }, 'SEP') : null),
        h('span', { class: 'relation ' + (e.relation || '') }, e.relation || '—')
      );
    }) : [h('div', { class: 'event-empty' }, ev.fomc && ev.fomc.status !== 'OK' ? `FOMC calendar ${ev.fomc.status}: ${ev.fomc.error || 'unavailable'}` : 'No FOMC meetings in the current window.')];

    const beaRows = beaEvents.length ? beaEvents.map((e) => {
      const dateTxt = String(e.date || '').slice(5) + ' ' + String(e.datetime_utc || '').slice(11, 16);
      return h('div', { class: 'event-row', title: `${e.title} · ${fmtUtcDateTime(e.datetime_utc)} · Source: ${e.source || 'U.S. BEA'}` },
        h('span', { class: 'event-date' }, dateTxt),
        h('span', { class: 'event-title' }, e.title),
        h('span', { class: 'relation ' + (e.relation || '') }, e.relation || '—')
      );
    }) : [h('div', { class: 'event-empty' }, ev.bea && ev.bea.status !== 'OK' ? `BEA schedule ${ev.bea.status}: ${ev.bea.error || 'unavailable'}` : 'No BEA releases in the current window.')];

    const unavailable = (ev.unavailable || []).map((u) => h('div', { class: 'unavailable-item' },
      h('span', { class: 'u-dot' }),
      h('div', null, h('b', null, u.label + ' — '), u.detail)
    ));

    setChildren(calHost,
      h('div', { class: 'cc-head' },
        h('div', { class: 'cc-title-row' }, h('h3', { class: 'cc-title' }, 'Official event calendar'), badge('SCHEDULED'), badge(ev.status)),
        h('span', { class: 'cc-asof' }, `FOMC + BEA schedules · ${fomcEvents.length} meeting(s) · ${beaEvents.length} BEA release(s) in window`)
      ),
      h('div', { class: 'calendar-cols' },
        h('div', { class: 'event-col' },
          h('h4', null, 'FOMC meetings', h('span', null, (ev.fomc && ev.fomc.status) ? 'Fed Board · ' + ev.fomc.status : 'Fed Board')),
          h('div', { class: 'event-list' }, fomcRows)
        ),
        h('div', { class: 'event-col' },
          h('h4', null, 'BEA statistical releases', h('span', null, (ev.bea && ev.bea.status) ? 'BEA release_dates.json · ' + ev.bea.status : 'BEA')),
          h('div', { class: 'event-list' }, beaRows)
        )
      ),
      (unavailable.length ? h('div', { class: 'unavailable-box' }, unavailable) : null),
      h('p', { class: 'mc-note' }, ev.note || 'Calendar context only; events never enter the GSI score. Date-level schedule information — no surprise, expectation or consensus values are fetched or inferred.')
    );
  }

  function renderContext() {
    renderMarketCards();
    renderContextCards();
  }
  // ===================================================================
  // History chart (Canvas, stacked GSI + gold panels, null breaks, hover)
  // ===================================================================
  const CHART_COLORS = {
    comp: '#e8b44a', compRaw: '#f7d28c', base: '#6cb6ff', baseRaw: '#a8d6ff',
    gold: '#cbd5e1', grid: 'rgba(148, 163, 184, 0.1)',
    gridStrong: 'rgba(148, 163, 184, 0.18)',
    axis: 'rgba(129, 144, 167, 0.92)', font: '"Cascadia Mono", Consolas, monospace',
    suppressed: 'rgba(240, 106, 106, 0.085)',
    suppressedEdge: 'rgba(240, 106, 106, 0.34)',
    session: 'rgba(148, 163, 184, 0.17)',
  };
  const SESSION_LABELS = {
    overlap: 'OVERLAP', new_york: 'NEW YORK', london: 'LONDON',
    asia: 'ASIA', off_hours: 'OFF-HOURS', closed: 'CLOSED',
  };
  const CHART_TIME_STEPS = [
    60000, 2 * 60000, 5 * 60000, 10 * 60000, 15 * 60000, 30 * 60000,
    3600000, 2 * 3600000, 3 * 3600000, 6 * 3600000, 12 * 3600000,
    86400000, 2 * 86400000, 7 * 86400000,
  ];
  const CHART_GAP_BREAK_MS = 3 * 60000;

  let chartCacheDashboard = null;
  let chartCacheValue = null;
  function chartDataNormalized() {
    const d = state.dashboard;
    if (d && d === chartCacheDashboard && chartCacheValue) return chartCacheValue;
    const comp = compositeModel(d);
    const base = baselineModel(d);
    const models = (d && d.series && d.series.models) || {};
    const norm = (pts) => (pts || []).map((p) => ({
      t: parseMs(p.t),
      raw: isNum(p.raw) ? Number(p.raw) : null,
      smoothed: isNum(p.smoothed) ? Number(p.smoothed) : null,
      evaluated: !!p.evaluated,
      suppressed: !!p.suppressed,
      session: p.session,
      reasonCodes: Array.isArray(p.reason_codes) ? p.reason_codes.slice() : [],
    })).filter((p) => p.t != null).sort((a, b) => a.t - b.t);
    const gold = ((d && d.series && d.series.gold) || []).map((p) => ({ t: parseMs(p.t), v: Number(p.v) }))
      .filter((p) => p.t != null && Number.isFinite(p.v)).sort((a, b) => a.t - b.t);
    chartCacheDashboard = d;
    chartCacheValue = {
      compId: comp && comp.config_id,
      baseId: base && base.config_id,
      comp: norm(comp ? models[comp.config_id] : []),
      base: norm(base ? models[base.config_id] : []),
      gold,
    };
    return chartCacheValue;
  }
  function rangeLabel(range) {
    if (range === 'all') return 'all stored history';
    if (range === 'custom') return 'custom zoom';
    const mins = Number(range);
    if (!Number.isFinite(mins) || mins <= 0) return String(range);
    if (mins % 1440 === 0) return 'last ' + (mins / 1440) + 'd';
    if (mins % 60 === 0) return 'last ' + (mins / 60) + 'h';
    return 'last ' + mins + 'm';
  }
  function chartDomain(data, range, zoom) {
    let dataMin = Infinity; let dataMax = -Infinity;
    for (const arr of [data.comp, data.base, data.gold]) {
      for (const p of arr) {
        if (p.t < dataMin) dataMin = p.t;
        if (p.t > dataMax) dataMax = p.t;
      }
    }
    if (!Number.isFinite(dataMin) || !Number.isFinite(dataMax)) return null;
    if (dataMax <= dataMin) dataMax = dataMin + 60000;
    if (zoom && Number.isFinite(zoom.min) && Number.isFinite(zoom.max) && zoom.max > zoom.min) {
      const zmin = Math.max(dataMin, zoom.min);
      const zmax = Math.min(dataMax, zoom.max);
      if (zmax > zmin) return { min: zmin, max: zmax, dataMin, dataMax };
    }
    let min = dataMin; let max = dataMax;
    if (range !== 'all') {
      const mins = Number(range);
      if (Number.isFinite(mins) && mins > 0) {
        const start = Math.max(dataMin, dataMax - mins * 60000);
        if (start < dataMax) min = start;
      }
    }
    return { min, max, dataMin, dataMax };
  }
  function findNear(points, t, tol) {
    let lo = 0; let hi = points.length - 1; let best = null; let bestD = Infinity;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const d = points[mid].t - t;
      if (Math.abs(d) < bestD) { bestD = Math.abs(d); best = points[mid]; }
      if (d === 0) break;
      if (d < 0) lo = mid + 1; else hi = mid - 1;
    }
    return best && bestD <= (tol == null ? 1500 : tol) ? best : null;
  }
  function lastFinite(points, key) {
    for (let i = points.length - 1; i >= 0; i--) {
      if (isNum(points[i][key])) return points[i];
    }
    return null;
  }
  function lastScoredWithin(points, key, dom) {
    for (let i = points.length - 1; i >= 0; i--) {
      const p = points[i];
      if (p.t < dom.min - 1 || p.t > dom.max + 1) continue;
      if (p.evaluated && isNum(p[key])) return p;
    }
    return null;
  }
  function valueRange(points, key) {
    let lo = Infinity; let hi = -Infinity;
    for (const p of points) {
      const v = p[key];
      if (!isNum(v)) continue;
      const x = Number(v);
      if (x < lo) lo = x;
      if (x > hi) hi = x;
    }
    return Number.isFinite(lo) ? [lo, hi] : null;
  }
  function nearestCandidate(times, t) {
    if (!times.length) return null;
    let lo = 0; let hi = times.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (times[mid] < t) lo = mid + 1; else hi = mid;
    }
    if (lo > 0 && Math.abs(times[lo - 1] - t) <= Math.abs(times[lo] - t)) lo -= 1;
    return times[lo];
  }
  function chartTimeTicks(dom, plotW, narrow) {
    const span = dom.max - dom.min;
    if (!(span > 0)) return [];
    const target = clamp(Math.floor(plotW / (narrow ? 84 : 112)), 3, 10);
    const step = CHART_TIME_STEPS.find((s) => span / s <= target) || CHART_TIME_STEPS[CHART_TIME_STEPS.length - 1];
    const first = Math.ceil(dom.min / step) * step;
    const ticks = [];
    for (let t = first; t <= dom.max; t += step) ticks.push(t);
    if (!ticks.length) ticks.push(dom.min, dom.max);
    return ticks;
  }
  function tickLabel(ms, spanMs) {
    const dt = new Date(ms);
    const hm = pad2(dt.getUTCHours()) + ':' + pad2(dt.getUTCMinutes());
    const md = pad2(dt.getUTCMonth() + 1) + '-' + pad2(dt.getUTCDate());
    if (spanMs >= 20 * 3600000) return md + ' ' + hm;
    if (spanMs >= 12 * 3600000 && hm === '00:00') return md;
    return hm;
  }
  function goldAxisLabel(v, span) {
    const digits = span < 2 ? 2 : (span < 20 ? 1 : 0);
    return '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function sessionSegments(points, dom) {
    const segs = [];
    let cur = null;
    for (const p of points) {
      if (p.t < dom.min - 1 || p.t > dom.max + 1) continue;
      const name = p.session || null;
      if (!name) continue;
      if (!cur) {
        cur = { start: Math.max(dom.min, p.t), end: dom.max, name, boundary: false };
        segs.push(cur);
      } else if (name !== cur.name) {
        const boundary = clamp(p.t, dom.min, dom.max);
        cur.end = boundary;
        cur = { start: boundary, end: dom.max, name, boundary: true };
        segs.push(cur);
      }
    }
    return segs.filter((s) => s.end > s.start + 1);
  }
  function sessionTitle(name) {
    const map = {
      overlap: 'Overlap', new_york: 'New York', london: 'London',
      asia: 'Asia', off_hours: 'Off-hours', closed: 'Closed',
    };
    if (!name) return null;
    return map[name] || String(name).replace(/_/g, ' ');
  }

  function drawChart() {
    const canvas = $('#gsiChart');
    if (!canvas) return;
    const w = canvas.clientWidth;
    const hgt = canvas.clientHeight;
    if (w < 20 || hgt < 20) return;
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(hgt * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, hgt);

    const data = chartDataNormalized();
    const dom = chartDomain(data, state.chartRange, state.chartZoom);
    if (!dom) { state.chart.layout = null; return; }
    const narrow = w < 620;
    const left = narrow ? 36 : 44;
    const right = narrow ? 60 : 72;
    const top = 22;
    const bottom = narrow ? 38 : 40;
    const gap = narrow ? 24 : 30;
    const plotW = Math.max(40, w - left - right);
    const availH = Math.max(80, hgt - top - bottom - gap);
    const goldH = clamp(availH * 0.24, 54, 104);
    const gsiH = availH - goldH;
    const gsiTop = top;
    const gsiBottom = top + gsiH;
    const goldTop = gsiBottom + gap;
    const goldBottom = goldTop + goldH;
    const xOf = (t) => left + ((t - dom.min) / (dom.max - dom.min)) * plotW;
    const yGsi = (v) => gsiTop + (1 - clamp(Number(v), 0, 100) / 100) * gsiH;
    const inDom = (p) => p.t >= dom.min - 1 && p.t <= dom.max + 1;

    const compV = data.comp.filter(inDom);
    const baseV = data.base.filter(inDom);
    const goldV = data.gold.filter(inDom);

    // Independent gold panel scale
    let gmin = Infinity; let gmax = -Infinity;
    for (const p of goldV) { if (p.v < gmin) gmin = p.v; if (p.v > gmax) gmax = p.v; }
    const hasGold = Number.isFinite(gmin) && Number.isFinite(gmax);
    let gLo = hasGold ? gmin : 0; let gHi = hasGold ? gmax : 1;
    let gSpan = gHi - gLo;
    if (gSpan < 1e-9) { gLo -= 0.5; gHi += 0.5; gSpan = 1; }
    const padG = gSpan * 0.08;
    const gAxisLo = gLo - padG;
    const gAxisHi = gHi + padG;
    const yGold = (v) => goldTop + (1 - ((v - gAxisLo) / (gAxisHi - gAxisLo))) * goldH;

    const spanMs = dom.max - dom.min;
    const ticks = chartTimeTicks(dom, plotW, narrow);
    const segs = sessionSegments(compV.length ? compV : baseV, dom);

    // Subtle gold panel background
    ctx.fillStyle = 'rgba(148, 163, 184, 0.028)';
    ctx.fillRect(left, goldTop, plotW, goldH);

    // Suppressed bands for the composite (GSI panel only). Runs that cross the
    // left edge of the view are anchored at the edge; long runs get a faint
    // full-height band, isolated suppressed snapshots become small ticks along
    // the bottom so they do not read as vertical barcode stripes.
    const shortSuppressedTicks = [];
    if (data.comp.length) {
      const isSuppressed = (p) => p.suppressed || !p.evaluated;
      let startT = null; let lastT = null; let runCount = 0;
      const flushBand = (endT, count) => {
        if (startT == null) return;
        const s0 = Math.max(startT, dom.min);
        const e0 = Math.min(endT, dom.max);
        const duration = endT - startT;
        const longRun = duration >= 3 * 60000 || count >= 6;
        if (longRun) {
          if (e0 > s0) {
            let x0 = xOf(s0);
            let x1 = xOf(e0);
            x0 = clamp(x0, left, left + plotW);
            x1 = clamp(x1, left, left + plotW);
            if (x1 - x0 < 2) { const mid = (x0 + x1) / 2; x0 = mid - 1; x1 = mid + 1; }
            if (x1 > x0) {
              ctx.fillStyle = CHART_COLORS.suppressed;
              ctx.fillRect(x0, gsiTop, Math.max(1, x1 - x0), gsiH);
              ctx.fillStyle = CHART_COLORS.suppressedEdge;
              ctx.fillRect(x0, gsiBottom - 2, Math.max(1, x1 - x0), 2);
            }
          }
        } else if (e0 >= s0) {
          const mid = clamp((xOf(s0) + xOf(e0)) / 2, left, left + plotW);
          shortSuppressedTicks.push(mid);
        }
        startT = null; lastT = null; runCount = 0;
      };
      for (const p of data.comp) {
        if (p.t < dom.min - 1) {
          // Track whether a suppression run is already open at the left edge.
          if (isSuppressed(p)) {
            if (startT == null) startT = p.t;
            lastT = p.t; runCount += 1;
          } else {
            startT = null; lastT = null; runCount = 0;
          }
          continue;
        }
        if (p.t > dom.max + 1) break;
        if (isSuppressed(p)) {
          if (startT == null) { startT = p.t; runCount = 0; }
          lastT = p.t;
          runCount += 1;
        } else if (startT != null) {
          flushBand(p.t, runCount);
        }
      }
      if (startT != null) {
        const step = data.comp.length > 1 ? Math.max(30000, data.comp[data.comp.length - 1].t - data.comp[data.comp.length - 2].t) : 30000;
        flushBand(Math.min(dom.max, lastT + step), runCount);
      }
    }

    // Vertical time grid across both panels
    ctx.lineWidth = 1;
    for (const t of ticks) {
      const x = Math.round(xOf(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, gsiTop); ctx.lineTo(x, goldBottom);
      ctx.strokeStyle = CHART_COLORS.grid;
      ctx.stroke();
    }
    // UTC midnight separators
    const dayMs = 86400000;
    for (let d = Math.ceil(dom.min / dayMs) * dayMs; d <= dom.max; d += dayMs) {
      const x = Math.round(xOf(d)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, gsiTop); ctx.lineTo(x, goldBottom);
      ctx.strokeStyle = CHART_COLORS.gridStrong;
      ctx.setLineDash([2, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Session boundaries + labels in the top strip
    ctx.font = '8.5px ' + CHART_COLORS.font;
    ctx.textBaseline = 'middle';
    let lastLabelRight = -Infinity;
    for (const seg of segs) {
      const x0 = xOf(seg.start);
      const x1 = xOf(seg.end);
      if (seg.boundary && seg.start > dom.min + 1) {
        const bx = Math.round(x0) + 0.5;
        ctx.beginPath(); ctx.moveTo(bx, gsiTop); ctx.lineTo(bx, goldBottom);
        ctx.strokeStyle = CHART_COLORS.session;
        ctx.setLineDash([2, 3]);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      const label = SESSION_LABELS[seg.name] || String(seg.name).replace(/_/g, ' ').toUpperCase();
      if (label && !narrow) {
        const lx = Math.max(left + 4, x0 + 4);
        const rightLimit = Math.min(left + plotW - 4, x1 - 4);
        const tw = ctx.measureText(label).width;
        if (lx + tw <= rightLimit && lx >= lastLabelRight + 8) {
          ctx.fillStyle = 'rgba(129, 144, 167, 0.8)';
          ctx.textAlign = 'left';
          ctx.fillText(label, lx, 8);
          lastLabelRight = lx + tw;
        }
      }
    }

    // GSI panel horizontal grid + left axis labels
    ctx.font = '9.5px ' + CHART_COLORS.font;
    ctx.textBaseline = 'middle';
    for (const g of [0, 25, 50, 75, 100]) {
      const y = Math.round(yGsi(g)) + 0.5;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(left + plotW, y);
      ctx.strokeStyle = g === 50 ? 'rgba(232, 180, 74, 0.4)'
        : ((g === 0 || g === 100) ? CHART_COLORS.gridStrong : CHART_COLORS.grid);
      ctx.lineWidth = 1;
      ctx.setLineDash(g === 50 ? [4, 4] : []);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.textAlign = 'right';
      ctx.fillStyle = g === 50 ? 'rgba(232, 180, 74, 0.9)' : CHART_COLORS.axis;
      ctx.fillText(String(g), left - 8, y);
    }
    // Isolated suppressed snapshot markers along the bottom of the GSI panel
    ctx.fillStyle = 'rgba(240, 106, 106, 0.72)';
    for (const x of shortSuppressedTicks) {
      ctx.fillRect(Math.round(x) - 1, gsiBottom - 8, 2, 6);
    }

    // Gold panel horizontal grid + right axis labels
    if (hasGold) {
      const gTicks = [gHi, (gHi + gLo) / 2, gLo];
      for (const v of gTicks) {
        const y = Math.round(yGold(v)) + 0.5;
        ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(left + plotW, y);
        ctx.strokeStyle = CHART_COLORS.grid;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.textAlign = 'left';
        ctx.fillStyle = 'rgba(148, 163, 184, 0.88)';
        ctx.fillText(goldAxisLabel(v, gSpan), left + plotW + 8, y);
      }
    } else {
      ctx.textAlign = 'left';
      ctx.fillStyle = CHART_COLORS.axis;
      ctx.font = '10px ' + CHART_COLORS.font;
      ctx.fillText('no gold observations in view', left + 8, goldTop + goldH / 2);
    }

    // Gold price tape in its own panel (breaks across data gaps)
    if (goldV.length) {
      const goldSegs = [];
      let gseg = [];
      for (let i = 0; i < goldV.length; i++) {
        if (i > 0 && goldV[i].t - goldV[i - 1].t > CHART_GAP_BREAK_MS) {
          if (gseg.length) goldSegs.push(gseg);
          gseg = [];
        }
        gseg.push(goldV[i]);
      }
      if (gseg.length) goldSegs.push(gseg);
      const grad = ctx.createLinearGradient(0, goldTop, 0, goldTop + goldH);
      grad.addColorStop(0, 'rgba(203, 213, 225, 0.11)');
      grad.addColorStop(1, 'rgba(203, 213, 225, 0.0)');
      ctx.lineWidth = 1.35;
      ctx.lineJoin = 'round';
      ctx.strokeStyle = CHART_COLORS.gold;
      for (const gs of goldSegs) {
        if (gs.length > 1) {
          ctx.beginPath();
          gs.forEach((p, i) => { const x = xOf(p.t); const y = yGold(p.v); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
          ctx.lineTo(xOf(gs[gs.length - 1].t), goldBottom);
          ctx.lineTo(xOf(gs[0].t), goldBottom);
          ctx.closePath();
          ctx.fillStyle = grad;
          ctx.fill();
        }
        ctx.beginPath();
        gs.forEach((p, i) => { const x = xOf(p.t); const y = yGold(p.v); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
        ctx.stroke();
        if (gs.length === 1) {
          const p = gs[0];
          ctx.beginPath();
          ctx.arc(xOf(p.t), yGold(p.v), 1.4, 0, Math.PI * 2);
          ctx.fillStyle = CHART_COLORS.gold;
          ctx.fill();
        }
      }
    }

    // GSI lines (null breaks at suppressed observations)
    function line(points, key, color, width, dash, alpha) {
      ctx.save();
      ctx.globalAlpha = alpha == null ? 1 : alpha;
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.setLineDash(dash || []);
      ctx.beginPath();
      let drawing = false;
      let lastT = null;
      for (const p of points) {
        const v = p[key];
        if (!isNum(v)) { drawing = false; continue; }
        if (drawing && lastT != null && p.t - lastT > CHART_GAP_BREAK_MS) drawing = false;
        const x = xOf(p.t); const y = yGsi(v);
        if (!drawing) { ctx.moveTo(x, y); drawing = true; } else ctx.lineTo(x, y);
        lastT = p.t;
      }
      ctx.stroke();
      ctx.restore();
    }
    function dot(x, y, color, r) {
      ctx.beginPath();
      ctx.arc(x, y, r || 3.2, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#0c1320';
      ctx.stroke();
    }

    if (state.showRaw) {
      line(baseV, 'raw', CHART_COLORS.baseRaw, 1.2, [3, 3], 0.55);
      line(compV, 'raw', CHART_COLORS.compRaw, 1.2, [3, 3], 0.7);
    }
    line(baseV, 'smoothed', CHART_COLORS.base, 1.8, null, 0.96);
    line(compV, 'smoothed', CHART_COLORS.comp, 2.3, null, 1);

    const lastComp = lastFinite(compV, 'smoothed');
    const lastBase = lastFinite(baseV, 'smoothed');
    const lastGold = goldV.length ? goldV[goldV.length - 1] : null;
    if (lastBase) dot(xOf(lastBase.t), yGsi(lastBase.smoothed), CHART_COLORS.base, 3.1);
    if (lastComp) dot(xOf(lastComp.t), yGsi(lastComp.smoothed), CHART_COLORS.comp, 3.6);
    if (lastGold) dot(xOf(lastGold.t), yGold(lastGold.v), 'rgba(226, 232, 240, 0.85)', 2.4);

    // Axis titles
    ctx.font = '8.5px ' + CHART_COLORS.font;
    ctx.fillStyle = 'rgba(129, 144, 167, 0.72)';
    ctx.textAlign = 'left';
    ctx.fillText('GSI', Math.max(2, left - 36), gsiTop + 10);
    ctx.fillText('GOLD', left, goldTop - 10);
    if (!narrow) {
      ctx.textAlign = 'right';
      ctx.fillText('USD/oz · independent scale from GSI', left + plotW, goldTop - 10);
    }

    // Time axis labels
    ctx.font = narrow ? '8.5px ' + CHART_COLORS.font : '9.5px ' + CHART_COLORS.font;
    ctx.textBaseline = 'middle';
    for (const t of ticks) {
      const x = xOf(t);
      const label = tickLabel(t, spanMs);
      ctx.fillStyle = 'rgba(129, 144, 167, 0.88)';
      if (x < left + 26) ctx.textAlign = 'left';
      else if (x > left + plotW - 26) ctx.textAlign = 'right';
      else ctx.textAlign = 'center';
      ctx.fillText(label, x, goldBottom + 15);
    }
    ctx.textAlign = 'right';
    ctx.font = '8px ' + CHART_COLORS.font;
    ctx.fillStyle = 'rgba(129, 144, 167, 0.68)';
    ctx.fillText('UTC', left + plotW, goldBottom + 29);
    ctx.textAlign = 'left';

    // Hover crosshair
    const hoverT = state.chart.hoverT;
    if (hoverT != null && hoverT >= dom.min && hoverT <= dom.max) {
      const hx = Math.round(xOf(hoverT)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(hx, gsiTop); ctx.lineTo(hx, goldBottom);
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
      const cp = findNear(compV, hoverT, 1500);
      const bp = findNear(baseV, hoverT, 1500);
      const gp = findNear(goldV, hoverT, 90000);
      if (cp && isNum(cp.smoothed)) {
        const hy = yGsi(cp.smoothed);
        ctx.beginPath(); ctx.moveTo(left, hy); ctx.lineTo(left + plotW, hy);
        ctx.strokeStyle = 'rgba(232, 180, 74, 0.24)';
        ctx.lineWidth = 1;
        ctx.stroke();
        dot(xOf(cp.t), hy, CHART_COLORS.comp, 3.6);
      }
      if (bp && isNum(bp.smoothed)) dot(xOf(bp.t), yGsi(bp.smoothed), CHART_COLORS.base, 3.4);
      if (gp) dot(xOf(gp.t), yGold(gp.v), '#e2e8f0', 2.8);
    }

    // Drag-to-zoom selection overlay
    const drag = state.chart.drag;
    if (drag && drag.moved && drag.x1 != null) {
      const dx0 = clamp(Math.min(drag.x0, drag.x1), left, left + plotW);
      const dx1 = clamp(Math.max(drag.x0, drag.x1), left, left + plotW);
      if (dx1 > dx0) {
        ctx.fillStyle = 'rgba(232, 180, 74, 0.12)';
        ctx.fillRect(dx0, gsiTop, dx1 - dx0, gsiH);
        ctx.fillRect(dx0, goldTop, dx1 - dx0, goldH);
        ctx.strokeStyle = 'rgba(232, 180, 74, 0.65)';
        ctx.lineWidth = 1;
        const rw = Math.max(1, Math.round(dx1 - dx0) - 1);
        ctx.strokeRect(Math.round(dx0) + 0.5, Math.round(gsiTop) + 0.5, rw, Math.round(gsiH) - 1);
        ctx.strokeRect(Math.round(dx0) + 0.5, Math.round(goldTop) + 0.5, rw, Math.round(goldH) - 1);
      }
    }

    // Candidate hover timestamps (union of stored observation times in domain)
    const tset = new Set();
    for (const arr of [compV, baseV, goldV]) for (const p of arr) tset.add(p.t);
    const times = Array.from(tset).sort((a, b) => a - b);
    state.chart.layout = {
      dom, left, top: gsiTop, plotW,
      gsiTop, gsiBottom, goldTop, goldBottom,
      times, goldV, compV, baseV,
    };
  }

  function tooltipRow(color, label, value, cls) {
    return h('div', { class: 'tt-row' },
      h('span', null, color ? h('span', { class: 'tt-dot', style: { background: color } }) : null, label),
      h('b', { class: cls || '' }, value)
    );
  }
  function setChartHover(t, pointerY) {
    state.chart.hoverT = t == null ? null : t;
    if (t != null && isNum(pointerY)) state.chart.pointerY = Number(pointerY);
    const tip = $('#chartTooltip');
    const wrap = $('#chartWrap');
    drawChart();
    const layout = state.chart.layout;
    if (t == null || !tip || !wrap || !layout) {
      if (tip) tip.classList.add('hidden');
      return;
    }
    const data = chartDataNormalized();
    const compP = findNear(data.comp, t, 1500);
    const baseP = findNear(data.base, t, 1500);
    const goldP = findNear(data.gold, t, 90000);
    const sess = (compP && compP.session) || (baseP && baseP.session) || null;
    const rows = [];
    rows.push(h('div', { class: 'tt-head' },
      h('span', null, fmtUtcDateTime(t)),
      sess ? h('small', null, sessionTitle(sess)) : null
    ));

    if (compP) {
      if (compP.evaluated && isNum(compP.smoothed)) {
        rows.push(tooltipRow(CHART_COLORS.comp, 'Composite smoothed', n(compP.smoothed, 2) + ' · ' + dirFromScore(compP.smoothed), valClass(compP.smoothed - 50)));
        rows.push(tooltipRow(CHART_COLORS.compRaw, 'Composite raw', n(compP.raw, 2)));
      } else {
        rows.push(tooltipRow(null, 'Composite', 'SUPPRESSED', 'down'));
      }
    } else {
      rows.push(tooltipRow(null, 'Composite', 'no snapshot', 'muted'));
    }
    rows.push(h('div', { class: 'tt-sep' }));
    if (baseP) {
      if (baseP.evaluated && isNum(baseP.smoothed)) {
        rows.push(tooltipRow(CHART_COLORS.base, 'Baseline smoothed', n(baseP.smoothed, 2) + ' · ' + dirFromScore(baseP.smoothed), valClass(baseP.smoothed - 50)));
        rows.push(tooltipRow(CHART_COLORS.baseRaw, 'Baseline raw', n(baseP.raw, 2)));
      } else {
        rows.push(tooltipRow(null, 'Baseline', 'SUPPRESSED', 'down'));
      }
    } else {
      rows.push(tooltipRow(null, 'Baseline', 'no snapshot', 'muted'));
    }
    if (compP && baseP && compP.evaluated && baseP.evaluated && isNum(compP.smoothed) && isNum(baseP.smoothed)) {
      const diff = compP.smoothed - baseP.smoothed;
      rows.push(tooltipRow(null, 'Composite − baseline', signed(diff, 2) + ' pts', valClass(diff)));
    }
    rows.push(h('div', { class: 'tt-sep' }));
    rows.push(tooltipRow(null, 'Gold' + (goldP && Math.abs(goldP.t - t) > 1000 ? ' (' + fmtUtcTime(goldP.t) + ')' : ''), goldP ? price(goldP.v, 2) : '—'));
    const codes = [];
    const addCodes = (p) => {
      if (!p || !Array.isArray(p.reasonCodes)) return;
      for (const c of p.reasonCodes) if (codes.indexOf(c) === -1) codes.push(c);
    };
    const compSupp = !!(compP && (compP.suppressed || !compP.evaluated));
    const baseSupp = !!(baseP && (baseP.suppressed || !baseP.evaluated));
    if (compSupp) addCodes(compP);
    if (baseSupp) addCodes(baseP);
    if (codes.length) {
      const text = codes.slice(0, 5).join(' · ') + (codes.length > 5 ? ' …' : '');
      rows.push(h('div', { class: 'tt-note' }, 'Suppressed: ', h('code', null, text)));
      const which = compSupp && baseSupp ? 'Composite and baseline had' : (compSupp ? 'Composite had' : 'Baseline had');
      rows.push(h('div', { class: 'tt-note' }, `${which} no causal score at this snapshot; lines break rather than interpolate.`));
    } else if (compSupp || baseSupp) {
      rows.push(h('div', { class: 'tt-note' }, 'Suppressed snapshot — no causal score; smoothing state unchanged.'));
    }
    setChildren(tip, rows);
    tip.classList.remove('hidden');
    const wrapRect = wrap.getBoundingClientRect();
    const tipRect = tip.getBoundingClientRect();
    const dom = layout.dom;
    const hx = layout.left + ((clamp(t, dom.min, dom.max) - dom.min) / (dom.max - dom.min)) * layout.plotW;
    let leftPos = hx + 14;
    if (leftPos + tipRect.width > wrapRect.width - 6) leftPos = hx - tipRect.width - 14;
    leftPos = clamp(leftPos, 6, Math.max(6, wrapRect.width - tipRect.width - 6));
    const py = isNum(state.chart.pointerY) ? state.chart.pointerY : layout.gsiTop + 10;
    let topPos = py + 18;
    if (topPos + tipRect.height > wrapRect.height - 6) topPos = py - tipRect.height - 18;
    topPos = clamp(topPos, 6, Math.max(6, wrapRect.height - tipRect.height - 6));
    tip.style.left = Math.round(leftPos) + 'px';
    tip.style.top = Math.round(topPos) + 'px';
  }

  function renderChartMeta() {
    const d = state.dashboard;
    if (!d) return;
    const legend = $('#chartLegend');
    const foot = $('#chartFoot');
    const empty = $('#chartEmpty');
    const sub = $('#chartSub');
    const resetBtn = $('#chartResetZoom');
    const data = chartDataNormalized();
    const dom = chartDomain(data, state.chartRange, state.chartZoom);
    const compN = data.comp.length; const baseN = data.base.length; const goldN = data.gold.length;
    const compScoredAll = data.comp.filter((p) => p.evaluated).length;
    const anyPts = compN + baseN + goldN > 0;

    // Controls state
    $$('[data-action="toggle-raw"]').forEach((b) => {
      const on = (b.dataset.raw === 'true') === !!state.showRaw;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    $$('[data-action="range"]').forEach((b) => {
      const on = state.chartRange !== 'custom' && b.dataset.range === state.chartRange;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    if (resetBtn) resetBtn.classList.toggle('hidden', !state.chartZoom);
    if (sub) {
      let rlabel;
      if (state.chartZoom && dom) {
        rlabel = `zoomed ${fmtUtcDateTime(dom.min)} → ${fmtUtcDateTime(dom.max)}`;
      } else {
        rlabel = `range: ${rangeLabel(state.chartRange)}`;
      }
      sub.textContent = `Causal, quality-gated observations · GSI panel 0–100 over independent gold panel · ${rlabel} · drag to zoom · hover for values`;
    }

    const domFilter = (p) => dom && p.t >= dom.min - 1 && p.t <= dom.max + 1;
    const lastComp = dom ? lastScoredWithin(data.comp, 'smoothed', dom) : null;
    const lastBase = dom ? lastScoredWithin(data.base, 'smoothed', dom) : null;
    const goldInView = dom ? data.gold.filter(domFilter) : [];
    const lastGold = goldInView.length ? goldInView[goldInView.length - 1] : null;

    const items = [
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch' }), 'Composite GSI', h('b', null, lastComp ? n(lastComp.smoothed, 2) : '—')),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch blue' }), 'Baseline GSI', h('b', null, lastBase ? n(lastBase.smoothed, 2) : '—')),
    ];
    if (state.showRaw) {
      items.push(h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch dashed' }), 'Composite raw', h('b', null, lastComp && isNum(lastComp.raw) ? n(lastComp.raw, 2) : '—')));
      items.push(h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch blue-dashed' }), 'Baseline raw', h('b', null, lastBase && isNum(lastBase.raw) ? n(lastBase.raw, 2) : '—')));
    }
    items.push(h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch silver' }), 'Gold $/oz', h('b', null, lastGold ? price(lastGold.v, 2) : '—')));
    items.push(h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch band' }), 'Suppressed (composite)'));
    items.push(h('span', { class: 'legend-note' }, 'Neutral = 50 · gold panel uses a separate scale'));
    setChildren(legend, items);

    if (empty) {
      if (!anyPts) {
        setChildren(empty, h('div', null,
          h('b', null, 'No stored observations yet. '),
          d.simulated ? 'No synthetic cycles have been generated for this database yet.'
            : 'The chart starts accumulating after the first live poll cycle. A 60-minute return can exist only after 60 minutes of stored ticks, and 30 prior samples per subfeature (pooled across sessions) are then required before the first causal score appears.'
        ));
        empty.classList.remove('hidden');
      } else {
        empty.classList.add('hidden');
      }
    }

    if (foot) {
      let text = '';
      if (!anyPts) {
        text = 'Waiting for the first stored cycle. Nothing is seeded or backfilled in LIVE mode.';
      } else if (compN === 0) {
        text = 'No composite snapshots stored yet; gold tape and any available baseline snapshots are shown.';
      } else if (compScoredAll === 0) {
        const comp = compositeModel(d);
        const disp = comp && comp.latest && comp.latest.display ? comp.latest.display.explanation : '';
        text = `Warm-up in progress — ${compN} snapshot${compN === 1 ? '' : 's'} stored, 0 scored yet. Gold tape and suppression bands are shown; GSI lines begin once all nine subfeature baselines hold 30 prior samples (pooled across sessions). ${disp || ''}`;
      } else {
        const compVisible = data.comp.filter(domFilter);
        const baseVisible = data.base.filter(domFilter);
        const compScoredV = compVisible.filter((p) => p.evaluated && isNum(p.smoothed));
        const baseScoredV = baseVisible.filter((p) => p.evaluated && isNum(p.smoothed));
        const compSuppressedV = compVisible.length - compScoredV.length;
        if (compScoredV.length === 0) {
          if (compVisible.length === 0) {
            text = `No stored snapshots in this ${state.chartZoom ? 'zoomed window' : 'range'}. Widen the selection or press Reset zoom.`;
          } else {
            text = `No scored composite snapshots in this ${state.chartZoom ? 'zoomed window' : 'range'} — ${compVisible.length} suppressed snapshot${compVisible.length === 1 ? '' : 's'}. Widen the range or reset zoom.`;
          }
        } else {
          const compRange = valueRange(compScoredV, 'smoothed');
          const baseRange = valueRange(baseScoredV, 'smoothed');
          const goldRange = valueRange(goldInView, 'v');
          const lastC = lastComp || compScoredV[compScoredV.length - 1];
          const parts = [`${state.chartZoom ? 'Zoomed window' : 'Visible window'}: Composite ${compScoredV.length} scored / ${compSuppressedV} suppressed`];
          if (compRange) parts.push(`Composite ${n(compRange[0], 2)}–${n(compRange[1], 2)} (latest ${n(lastC.smoothed, 2)})`);
          if (baseRange) parts.push(`Baseline ${n(baseRange[0], 2)}–${n(baseRange[1], 2)}`);
          if (goldRange) {
            let goldBit = `Gold ${price(goldRange[0], 2)}–${price(goldRange[1], 2)}`;
            if (goldInView.length > 1 && goldInView[0].v) {
              goldBit += ` (${pct(goldInView[goldInView.length - 1].v / goldInView[0].v - 1, 2)} in view)`;
            }
            parts.push(goldBit);
          }
          text = parts.join(' · ') + '. Lines break at suppressed snapshots; nothing is interpolated across gaps. '
            + (d.simulated ? 'SIMULATED fixture — synthetic cycles for software demonstration only; not market history.' : 'History is accumulated only from stored live poll cycles; no pre-run intraday history was seeded.');
        }
      }
      foot.textContent = text;
    }
  }

  function renderChart() {
    renderChartMeta();
    window.requestAnimationFrame(() => drawChart());
  }

  // ===================================================================
  // History browser + snapshot drawer
  // ===================================================================
  function historyQueryString(includePage) {
    const q = state.historyQuery;
    const p = new URLSearchParams();
    if (q.model && q.model !== 'all') p.set('model', q.model);
    if (q.status && q.status !== 'all') p.set('status', q.status);
    if (q.session && q.session !== 'all') p.set('session', q.session);
    if (includePage) {
      p.set('page', String(q.page || 1));
      p.set('page_size', String(q.page_size || 25));
    }
    return p.toString();
  }
  function updateExportLinks() {
    const qs = historyQueryString(false);
    for (const [id, fmt] of [['#exportHistoryCsv', 'csv'], ['#exportHistoryJson', 'json']]) {
      const a = $(id);
      if (!a) continue;
      a.href = '/api/export?dataset=history&format=' + fmt + (qs ? '&' + qs : '');
    }
  }
  function renderHistoryFilterOptions() {
    const d = state.dashboard;
    const sel = $('#filterModel');
    if (!d || !sel) return;
    const opts = [h('option', { value: 'all' }, 'All models')];
    for (const m of d.models || []) {
      opts.push(h('option', { value: m.config_id }, m.display_name));
    }
    setChildren(sel, opts);
    const q = state.historyQuery;
    if (q.model !== 'all' && !(d.models || []).some((m) => m.config_id === q.model)) q.model = 'all';
    sel.value = q.model;
    const st = $('#filterStatus'); if (st) st.value = q.status;
    const se = $('#filterSession'); if (se) se.value = q.session;
    const ps = $('#filterPageSize'); if (ps) ps.value = String(q.page_size);
  }

  async function loadHistory() {
    state.historyLoading = true;
    const qs = historyQueryString(true);
    try {
      const data = await getJSON('/api/history' + (qs ? '?' + qs : ''));
      state.history = data;
      state.historyError = null;
      if (data.page) state.historyQuery.page = Number(data.page);
    } catch (err) {
      state.historyError = err && err.message ? err.message : String(err);
    } finally {
      state.historyLoading = false;
      renderHistory();
      updateExportLinks();
    }
  }

  function signalNode(score) {
    if (!isNum(score)) return h('span', { class: 'sig flat' }, '—');
    const v = Number(score);
    if (v > 50) return h('span', { class: 'sig bull' }, '▲ BULLISH');
    if (v < 50) return h('span', { class: 'sig bear' }, '▼ BEARISH');
    return h('span', { class: 'sig flat' }, '• NEUTRAL');
  }
  function outcomeCell(oc) {
    if (!oc) return h('span', { class: 'muted', title: 'No stored outcome for this horizon' }, '—');
    const st = String(oc.resolution_status || '').toUpperCase();
    if (st === 'PENDING') {
      return h('div', { class: 'outcome', title: 'Target time has not yet been reached' },
        h('span', { class: 'pill-mini pending' }, 'PENDING'),
        h('span', { class: 'oc-meta' }, 'target ' + fmtUtcTime(oc.target_ts))
      );
    }
    if (st === 'UNRESOLVED') {
      return h('div', { class: 'outcome', title: oc.resolution_reason || 'No stored future tick within tolerance' },
        h('span', { class: 'pill-mini unresolved' }, 'UNRESOLVED'),
        h('span', { class: 'oc-meta' }, 'target ' + fmtUtcTime(oc.target_ts) + ' · no tick')
      );
    }
    if (st !== 'RESOLVED') return h('span', { class: 'muted' }, st || '—');
    const ret = Number(oc.forward_return);
    const retCls = !Number.isFinite(ret) ? '' : (ret > 0 ? 'up' : (ret < 0 ? 'down' : ''));
    let hitNode = null;
    if (oc.directional_hit === 1 || oc.directional_hit === 0) {
      const hit = oc.directional_hit === 1;
      hitNode = h('span', { class: 'hit-mark ' + (hit ? 'pos' : 'neg') }, hit ? '✓ hit' : '✗ miss');
    } else if (oc.directional_hit == null) {
      hitNode = h('span', { class: 'muted' }, 'neutral / flat');
    }
    return h('div', { class: 'outcome', title: `Resolved ${fmtUtcDateTime(oc.resolved_ts)} · ${oc.resolution_reason || ''}` },
      h('span', { class: 'oc-ret ' + retCls }, isNum(oc.forward_return) ? pct(oc.forward_return, 3, true) : '—'),
      h('span', { class: 'oc-meta' }, hitNode || '—')
    );
  }

  function renderHistory() {
    const host = $('#historyBody');
    if (!host) return;
    const hdata = state.history;
    const err = state.historyError;
    const metaHost = $('#historyMeta');
    const countsHost = $('#historyCounts');
    const infoHost = $('#historyPageInfo');
    const prev = $('#prevPage');
    const next = $('#nextPage');

    if (metaHost) {
      const items = [];
      if (hdata) {
        items.push(h('span', { class: 'pill-inline' }, `${int(hdata.total)} matching row${hdata.total === 1 ? '' : 's'}`));
        items.push(badge(hdata.simulated ? 'SIMULATED' : 'HISTORICAL', hdata.simulated ? 'Synthetic demonstration rows in an isolated database' : 'Stored live observations — not a live reading'));
        items.push(h('span', { class: 'pill-inline info' }, `page ${hdata.page || 1}/${hdata.total_pages || 1}`));
      } else if (err) {
        items.push(h('span', { class: 'pill-inline bad' }, 'history unavailable'));
      }
      setChildren(metaHost, items);
    }

    if (err) {
      setChildren(host, h('tr', null, h('td', { colspan: '12', class: 'empty-cell' },
        'Could not load observations: ' + err + '. ',
        h('button', { type: 'button', class: 'btn btn-ghost btn-sm', dataset: { action: 'refresh' } }, 'Retry')
      )));
      if (countsHost) countsHost.textContent = 'history unavailable';
      if (infoHost) infoHost.textContent = '';
      if (prev) prev.disabled = true;
      if (next) next.disabled = true;
      return;
    }
    if (!hdata) {
      setChildren(host, h('tr', null, h('td', { colspan: '12', class: 'empty-cell' }, 'Loading observations…')));
      if (prev) prev.disabled = true;
      if (next) next.disabled = true;
      return;
    }
    const rows = hdata.rows || [];
    if (countsHost) {
      const c = hdata.counts || {};
      countsHost.textContent = `${int(c.all)} rows in scope · ${int(c.scored)} scored · ${int(c.suppressed)} suppressed`;
      countsHost.title = 'Counts reflect the selected model, before status and session filters.';
    }
    if (prev) prev.disabled = (hdata.page || 1) <= 1;
    if (next) next.disabled = (hdata.page || 1) >= (hdata.total_pages || 1);
    if (!rows.length) {
      if (infoHost) infoHost.textContent = 'No matching rows';
      setChildren(host, h('tr', null, h('td', { colspan: '12', class: 'empty-cell' },
        hdata.total === 0 && (!hdata.filters || (hdata.filters.model === 'all' && hdata.filters.status === 'all' && hdata.filters.session === 'all'))
          ? 'No observations stored yet. Start the live collector (python run.py run) or generate the simulated fixture; nothing is fabricated in the browser.'
          : 'No stored observations match these filters.'
      )));
      return;
    }
    if (infoHost) {
      const from = (hdata.page - 1) * hdata.page_size + 1;
      const to = Math.min(hdata.total, from + rows.length - 1);
      infoHost.textContent = `Showing ${from}–${to} of ${hdata.total} · page ${hdata.page} of ${hdata.total_pages}`;
    }

    const trs = rows.map((r) => {
      const scored = r.evaluation_status === 'SCORED';
      const isComp = r.model_id === 'gsi-free-composite';
      const sigTxt = scored ? r.smoothed_gsi : null;
      const ds = {
        action: 'inspect', cycleId: String(r.cycle_id), configId: r.config_id,
        model: r.model_id,
      };
      const tip = scored ? '' : ('Suppressed: ' + (r.suppression_summary || 'see details'));
      const tr = h('tr', {
        class: scored ? '' : 'suppressed-row',
        dataset: ds,
        tabindex: '0',
        role: 'button',
        'aria-label': `${r.display_name} at ${fmtUtcTime(r.as_of)} UTC — ${scored ? 'scored' : 'suppressed'}. Inspect snapshot.`,
      },
        h('td', null, h('div', { class: 'time-cell' }, h('b', null, fmtUtcTime(r.as_of) + ' UTC'), h('span', null, fmtUtcDate(r.as_of) + ' · cycle #' + r.cycle_id))),
        h('td', null, h('div', { class: 'model-cell' },
          h('span', { class: 'model-chip ' + (isComp ? 'composite' : 'baseline') }, r.display_name),
          h('span', { class: 'model-sub' }, r.model_id + ' v' + r.model_version)
        )),
        h('td', null, h('div', { class: 'session-cell' },
          h('b', null, r.session_label || r.session),
          h('span', null, (r.session || '').replace(/_/g, ' ') + (r.low_liquidity ? ' · low liquidity' : ''))
        )),
        h('td', { class: 'num' }, h('span', { class: scored ? 'num-strong' : 'num-muted' }, scored ? n(r.raw_gsi, 2) : '—')),
        h('td', { class: 'num' }, h('span', { class: scored ? 'num-strong' : 'num-muted' }, scored ? n(r.smoothed_gsi, 2) : '—')),
        h('td', null, signalNode(sigTxt)),
        h('td', null, h('div', { class: 'status-cell', title: tip || 'Scored' },
          badge(scored ? 'SCORED' : 'SUPPRESSED'),
          scored ? null : h('span', { class: 'status-reason' }, r.suppression_summary || 'see detail')
        )),
        h('td', { class: 'num' }, isNum(r.gold_price) ? price(r.gold_price, 2) : '—'),
        h('td', null, outcomeCell(r.outcomes && r.outcomes['15'])),
        h('td', null, outcomeCell(r.outcomes && r.outcomes['30'])),
        h('td', null, outcomeCell(r.outcomes && r.outcomes['60'])),
        h('td', null, h('button', {
          type: 'button', class: 'inspect-btn', tabindex: '-1',
          dataset: { action: 'inspect', cycleId: String(r.cycle_id), configId: r.config_id },
          'aria-label': 'Inspect snapshot details',
        }, 'Inspect →'))
      );
      return tr;
    });
    setChildren(host, trs);
  }

  // ---- Drawer ----
  function dstat(label, value, sub, cls) {
    return h('div', { class: 'dstat ' + (cls || '') },
      h('span', null, label),
      h('b', null, value),
      sub ? h('div', { class: 'df-sub-detail' }, sub) : null
    );
  }
  function kv(label, value, mono) {
    return h('div', { class: 'kv' },
      h('span', null, label),
      h('b', { class: mono ? 'hash' : '' }, value == null || value === '' ? '—' : value)
    );
  }
  function outcomeText(oc) {
    const st = String(oc.resolution_status || '').toUpperCase();
    if (st === 'RESOLVED') {
      const ret = Number(oc.forward_return);
      return h('span', { class: ret > 0 ? 'up' : (ret < 0 ? 'down' : '') }, pct(oc.forward_return, 4, true));
    }
    return badge(st || '—');
  }
  function hitText(oc) {
    if (oc.directional_hit === 1) return h('span', { class: 'hit-mark pos' }, '✓ hit');
    if (oc.directional_hit === 0) return h('span', { class: 'hit-mark neg' }, '✗ miss');
    return h('span', { class: 'muted' }, '—');
  }
  function snapshotGold(s) {
    if (!s) return null;
    if (isNum(s.gold_price)) return Number(s.gold_price);
    const oc = s.outcomes || {};
    for (const k of Object.keys(oc)) {
      const o = oc[k];
      if (o && isNum(o.entry_price)) return Number(o.entry_price);
    }
    return null;
  }
  function renderSnapshotDrawer(s, requested) {
    const d = state.dashboard;
    const body = $('#drawerBody');
    const title = $('#drawerTitle');
    const eyebrow = $('#drawerEyebrow');
    if (!body) return;
    if (!s) {
      if (title) title.textContent = 'Snapshot unavailable';
      setChildren(body, h('div', { class: 'drawer-empty' }, 'The snapshot could not be loaded. It may have been removed or the mode changed.'));
      return;
    }
    const cfg = (d && d.models || []).find((m) => m.config_id === s.config_id);
    const display = s.display || {};
    const st = display.display_status || 'UNAVAILABLE';
    const evaluated = !!s.evaluated;
    const isSim = !!(d && d.simulated);
    if (eyebrow) eyebrow.textContent = (isSim ? 'SIMULATED observation detail' : 'Stored observation detail') + ' · cycle #' + s.cycle_id;
    if (title) title.textContent = s.display_name + ' · ' + fmtUtcTime(s.as_of) + ' UTC';

    // Section: score summary
    const sumV = isNum(s.raw_gsi) ? Number(s.raw_gsi) - 50 : null;
    const scoreSection = h('section', { class: 'drawer-section' },
      h('h4', null, 'Score summary', h('span', { class: 'muted' }, fmtUtcDateTime(s.as_of))),
      h('div', { class: 'dscore-grid' },
        dstat('Raw GSI', evaluated ? n(s.raw_gsi, 2) : '—', evaluated ? (dirFromScore(s.raw_gsi) || '') : 'suppressed'),
        dstat('Smoothed GSI', evaluated ? n(s.smoothed_gsi, 2) : '—', evaluated ? (dirFromScore(s.smoothed_gsi) || '') : 'no EMA update', 'blue'),
        dstat('Σ contributions', isNum(sumV) ? pts(sumV, 2) : '—', 'raw − 50'),
        dstat('Gold entry', isNum(snapshotGold(s)) ? price(snapshotGold(s), 2) : '—', 'stored cycle quote')
      ),
      h('div', { class: 'hero-chips', style: { marginTop: '8px' } },
        badge(st),
        badge(s.evaluated ? 'SCORED' : 'SUPPRESSED'),
        badge(s.session && s.session.low_liquidity ? 'STALE' : 'OK', 'Session liquidity flag'),
        s.quality ? (s.quality.quality_gate_ok ? h('span', { class: 'pill-inline good' }, 'Quality gate passed') : h('span', { class: 'pill-inline bad' }, 'Quality gate failed')) : null,
        h('span', { class: 'pill-inline' }, (s.session ? s.session.label : '—') + ' session' + (s.session && s.session.low_liquidity ? ' · low liquidity' : '')),
        h('span', { class: 'pill-inline info' }, 'config ' + String(s.config_sha256 || '').slice(0, 12) + '…')
      ),
      display.explanation ? h('p', { class: 'dscore-note' }, display.explanation) : null,
      (s.suppression_reasons || []).length ? h('div', { class: 'drawer-reasons' },
        (s.suppression_reasons || []).map((r) => h('div', { class: 'drawer-reason-item' },
          h('code', null, r.code + (r.factor_id ? ' · ' + r.factor_id : '')),
          h('span', null, r.detail || '')
        ))
      ) : null,
      h('p', { class: 'dscore-note' }, 'GSI is directional sentiment on 0–100, not a probability. Suppressed snapshots keep null scores and never update the smoothing state.')
    );

    // Section: provenance and timing
    const q = s.quality || {};
    const sm = s.smoothing || null;
    const provSection = h('section', { class: 'drawer-section' },
      h('h4', null, 'Provenance, quality & smoothing', liveTag(d)),
      h('div', { class: 'kv-grid' },
        kv('Model', s.display_name + ' v' + s.model_version),
        kv('Model ID', s.model_id),
        kv('Config ID', s.config_id),
        kv('Config SHA-256', String(s.config_sha256 || '').slice(0, 24) + '…', true),
        kv('Session bucket', s.session ? s.session.label + ' (' + s.session.utc_offset_label + ')' : '—'),
        kv('Low-liquidity flag', s.session && s.session.low_liquidity ? 'Yes — coarse bucket' : 'No'),
        kv('Quality gate', q.quality_gate_ok == null ? '—' : (q.quality_gate_ok ? 'PASS' : 'FAIL')),
        kv('Oldest required source', isNum(q.required_set_max_source_age_seconds) ? fmtAge(q.required_set_max_source_age_seconds) + ' (limit ' + fmtLimit(q.limits ? q.limits.max_source_age_seconds : 90) + 's)' : '—'),
        kv('Endpoint skew', isNum(q.required_set_skew_seconds) ? fmtAge(q.required_set_skew_seconds) + ' (limit ' + fmtLimit(q.limits ? q.limits.max_cross_endpoint_skew_seconds : 5) + 's)' : '—'),
        kv('Baseline policy', s.normalization_policy ? `${fmtLimit(s.normalization_policy.min_baseline_samples)}–${fmtLimit(s.normalization_policy.max_baseline_samples)} prior ${s.normalization_policy.same_session_class ? 'same-session' : 'pooled all-session'} samples · ${fmtLimit(s.normalization_policy.lookback_days)}d lookback` : '30 prior pooled samples · 60d'),
        kv('Cycle / snapshot', '#' + s.cycle_id + (s.provisional ? ' · provisional' : '')),
        kv('Smoothing half-life', sm ? fmtLimit(sm.half_life_minutes) + ' min · reset gap ' + fmtLimit(sm.reset_gap_minutes) + ' min' : '—')
      ),
      h('p', { class: 'drawer-note' }, 'Smoothing: ' + (sm ? smoothingText(sm) : 'not recorded')),
      q.endpoint_issues && q.endpoint_issues.length ? h('div', { class: 'drawer-reasons' },
        q.endpoint_issues.map((it) => h('div', { class: 'drawer-reason-item' }, h('code', null, it.key || it.endpoint || 'endpoint'), h('span', null, it.detail || it.error || '')))
      ) : null
    );

    // Section: factors
    const factorNodes = (s.factors || []).map((f, i) => {
      const ok = f.status === 'OK';
      const col = factorColor(f.id, i);
      const subs = (f.subfeatures || []).map((sub) => {
        const so = sub.status === 'OK';
        return h('tr', { title: so ? '' : ((sub.reason && (sub.reason.code + ': ' + sub.reason.detail)) || 'missing') },
          h('td', null, h('div', null, h('b', null, sub.label || sub.id), h('div', { class: 'df-sub-detail' }, sub.short_label || sub.interval_label || ''))),
          h('td', null, Math.round(Number(sub.internal_weight) * 100) + '%'),
          h('td', null, so ? pct(sub.raw_return, 3, true) : '—'),
          h('td', null, so ? signed(sub.z, 2) : '—'),
          h('td', null, so ? signed(sub.f, 3) : '—'),
          h('td', null, `${sub.baseline_n}/${sub.baseline_required}`),
          h('td', { class: 'muted-cell' }, so ? '' : ((sub.reason && sub.reason.code) || 'missing'))
        );
      });
      return h('div', { class: 'drawer-factor' },
        h('div', { class: 'df-head' },
          h('span', { class: 'df-name' }, h('span', { class: 'factor-dot', style: { background: col } }), f.label),
          h('div', { class: 'factor-badges' }, badge(ok ? 'OK' : 'MISSING'), h('span', { class: 'pill-inline' }, `${Math.round(Number(f.weight) * 100)}% weight`), h('span', { class: 'pill-inline info' }, `direction ${Number(f.direction) > 0 ? '+1' : '−1'}`))
        ),
        h('p', { class: 'df-meta' },
          'F ', h('b', null, isNum(f.F) ? signed(f.F, 3) : '—'),
          ' · contribution ', h('b', { class: isNum(f.weighted_contribution_points) ? valClass(f.weighted_contribution_points) : '' }, isNum(f.weighted_contribution_points) ? pts(f.weighted_contribution_points, 2) : '—'),
          ' · factor reading ', h('b', null, isNum(f.factor_reading) ? n(f.factor_reading, 2) : '—'),
          ' · ' + (f.direction_note || '')
        ),
        (f.missing_reasons || []).length ? h('div', { class: 'drawer-reasons' },
          f.missing_reasons.map((r) => h('div', { class: 'drawer-reason-item' }, h('code', null, r.code), h('span', null, r.detail || '')))
        ) : null,
        h('div', { class: 'mini-table-wrap' },
          h('table', { class: 'mini-table' },
            h('thead', null, h('tr', null,
              h('th', null, 'Subfeature'), h('th', null, 'Weight'), h('th', null, 'Raw return'), h('th', null, 'Robust Z'), h('th', null, 'Signal F'), h('th', null, 'Baseline'), h('th', null, 'Note')
            )),
            h('tbody', null, subs)
          )
        ),
        !ok ? h('p', { class: 'drawer-note' }, 'This factor is unavailable. Per policy, the whole model score is suppressed; weights are never renormalised live.') : null
      );
    });
    const factorSection = h('section', { class: 'drawer-section' },
      h('h4', null, 'Factor breakdown', h('span', { class: 'muted' }, (s.factors || []).length + ' factors · no live renormalisation')),
      factorNodes.length ? factorNodes : h('div', { class: 'drawer-empty' }, 'No factor rows stored for this snapshot.'),
      h('p', { class: 'drawer-note' }, 'Subfeature raw returns come from anchored stored quotes. Robust Z uses the causal median/MAD baseline of strictly prior samples pooled across sessions, with the configured feature scale floor; signals are clipped to [−1, +1].')
    );

    // Section: outcomes
    const outs = s.outcomes || {};
    const horizons = (d && d.evidence_policy && d.evidence_policy.horizons_minutes) || [15, 30, 60];
    const outRows = horizons.map((hzn) => {
      const oc = outs[String(hzn)];
      if (!oc) return h('tr', null, h('td', null, hzn + ' min'), h('td', null, h('span', { class: 'muted' }, '—')), h('td', { colspan: '7', class: 'muted-cell' }, 'No outcome row recorded.'));
      return h('tr', null,
        h('td', null, hzn + ' min'),
        h('td', null, outcomeText(oc)),
        h('td', null, fmtUtcTime(oc.target_ts) + ' UTC'),
        h('td', null, oc.resolved_ts ? fmtUtcTime(oc.resolved_ts) + ' UTC' : '—'),
        h('td', null, isNum(oc.entry_price) ? price(oc.entry_price, 2) : '—'),
        h('td', null, isNum(oc.exit_price) ? price(oc.exit_price, 2) : '—'),
        h('td', null, isNum(oc.forward_return) ? pct(oc.forward_return, 4, true) : '—'),
        h('td', null, (oc.outcome_direction || '—') + (oc.prediction_direction ? ' vs ' + oc.prediction_direction : '')),
        h('td', null, hitText(oc))
      );
    });
    const outSection = h('section', { class: 'drawer-section' },
      h('h4', null, 'Forward gold outcomes', h('span', { class: 'muted' }, 'simple returns · resolved only after target')),
      h('div', { class: 'mini-table-wrap' },
        h('table', { class: 'mini-table' },
          h('thead', null, h('tr', null,
            h('th', null, 'Horizon'), h('th', null, 'Status'), h('th', null, 'Target'), h('th', null, 'Resolved'), h('th', null, 'Entry'), h('th', null, 'Exit'), h('th', null, 'Return'), h('th', null, 'Outcome vs prediction'), h('th', null, 'Hit')
          )),
          h('tbody', null, outRows)
        )
      ),
      h('p', { class: 'drawer-note' }, 'Outcomes resolve only from the first stored future gold tick at or after the target time (within 90s tolerance). Pending and unresolved outcomes are never filled or inferred. Exploratory research only — not a validation sample.')
    );

    // Section: raw links
    const rawHref = '/api/snapshot?cycle_id=' + encodeURIComponent(requested.cycleId) + '&config_id=' + encodeURIComponent(requested.configId);
    const cfgHref = cfg && cfg.config ? '/configs/' + encodeURIComponent(cfg.config.source_file || '') : null;
    const linkSection = h('section', { class: 'drawer-section' },
      h('h4', null, 'Machine-readable snapshot', h('span', { class: 'muted' }, 'stored evaluation record')),
      h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' } },
        h('a', { class: 'btn btn-ghost btn-sm drawer-json-link', href: rawHref, target: '_blank', rel: 'noopener' }, 'Open raw snapshot JSON ↗'),
        cfgHref && cfg.config.source_file ? h('a', { class: 'btn btn-ghost btn-sm drawer-json-link', href: cfgHref, target: '_blank', rel: 'noopener' }, 'View model config ↗') : null,
        h('span', { class: 'drawer-table-sub' }, (isSim ? 'SIMULATED database' : 'LIVE database') + ' · cycle #' + s.cycle_id)
      )
    );

    setChildren(body, scoreSection, provSection, factorSection, outSection, linkSection);
  }
  function liveTag(d) {
    return d && d.simulated ? h('span', { class: 'pill-inline warn' }, 'SIMULATED') : h('span', { class: 'pill-inline info' }, 'LIVE STORE');
  }

  async function openSnapshot(cycleId, configId, trigger) {
    const req = { cycleId: String(cycleId), configId: String(configId) };
    state.drawerOpen = true;
    state.lastFocus = trigger || document.activeElement;
    state.drawerReq = req;
    const token = (state.drawerToken = (state.drawerToken || 0) + 1);
    document.body.classList.add('drawer-open');
    const bd = $('#drawerBackdrop'); if (bd) bd.classList.remove('hidden');
    const panel = $('#drawer'); if (panel) panel.setAttribute('aria-hidden', 'false');
    const title = $('#drawerTitle'); if (title) title.textContent = 'Loading snapshot…';
    const eb = $('#drawerEyebrow'); if (eb) eb.textContent = 'Observation detail';
    const body = $('#drawerBody'); if (body) setChildren(body, h('div', { class: 'drawer-empty' }, 'Loading stored snapshot…'));
    const closeBtn = $('#drawerClose'); if (closeBtn) closeBtn.focus({ preventScroll: true });
    try {
      const qs = '?cycle_id=' + encodeURIComponent(req.cycleId) + '&config_id=' + encodeURIComponent(req.configId);
      const snap = await getJSON('/api/snapshot' + qs);
      if (token !== state.drawerToken) return;
      renderSnapshotDrawer(snap, req);
    } catch (err) {
      if (token !== state.drawerToken) return;
      renderSnapshotDrawer(null, req);
      const body2 = $('#drawerBody');
      if (body2) setChildren(body2, h('div', { class: 'drawer-empty' }, 'Could not load snapshot: ' + (err && err.message ? err.message : String(err))));
      setToast('Snapshot could not be loaded: ' + (err && err.message ? err.message : String(err)), true);
    }
  }
  function closeDrawer() {
    if (!state.drawerOpen) return;
    state.drawerOpen = false;
    state.drawerToken = (state.drawerToken || 0) + 1;
    document.body.classList.remove('drawer-open');
    const bd = $('#drawerBackdrop'); if (bd) bd.classList.add('hidden');
    const panel = $('#drawer'); if (panel) panel.setAttribute('aria-hidden', 'true');
    const f = state.lastFocus;
    state.lastFocus = null;
    if (f && typeof f.focus === 'function' && document.contains(f)) {
      try { f.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
  }
  // ===================================================================
  // Permanent daily research archive (read-only historical browser)
  // ===================================================================
  const ARCHIVE_SESSION_OPTIONS = [
    ['all', 'All sessions'], ['overlap', 'Overlap (08–12 ET)'], ['new_york', 'New York (12–17 ET)'],
    ['london', 'London (03–08 ET)'], ['asia', 'Asia (19–03 ET)'], ['off_hours', 'Off-hours (17–19 ET)'],
    ['closed', 'Closed (weekend)'],
  ];

  function archiveEntryFor(date) {
    const list = (state.archiveDates && state.archiveDates.dates) || [];
    return list.find((d) => d.archive_date === date) || null;
  }

  function archiveErrorText(err) {
    return err && err.message ? err.message : String(err);
  }

  function populateArchiveDateSelect() {
    const sel = $('#archiveDateSelect');
    if (!sel) return;
    const list = (state.archiveDates && state.archiveDates.dates) || [];
    const opts = list.map((d) => h('option', { value: d.archive_date }, d.archive_date + ' · ' + d.lifecycle_status));
    if (!opts.length) opts.push(h('option', { value: '' }, 'No archived days yet'));
    setChildren(sel, opts);
    sel.value = state.archiveSelectedDate && list.some((d) => d.archive_date === state.archiveSelectedDate) ? state.archiveSelectedDate : (list[0] ? list[0].archive_date : '');
  }

  async function loadArchiveDates() {
    try {
      const data = await getJSON('/api/archive/dates');
      state.archiveDates = data;
      state.archiveDatesError = null;
    } catch (err) {
      state.archiveDates = null;
      state.archiveDatesError = archiveErrorText(err);
      renderArchive();
      return;
    }
    populateArchiveDateSelect();
    const list = (state.archiveDates.dates || []);
    const hasDate = (d) => !!d && list.some((x) => x.archive_date === d);
    const firstDate = list[0] ? list[0].archive_date : null;
    state.archiveCompareDateA = hasDate(state.archiveCompareDateA) ? state.archiveCompareDateA
      : (hasDate(state.archiveSelectedDate) ? state.archiveSelectedDate : firstDate);
    state.archiveCompareDateB = hasDate(state.archiveCompareDateB) ? state.archiveCompareDateB : firstDate;
    populateArchiveCompareDates();
    const target = hasDate(state.archiveSelectedDate) ? state.archiveSelectedDate : firstDate;
    if (target) {
      state.archiveSelectedDate = target;
      await loadArchiveDay(target);
    } else {
      state.archiveDay = null;
      state.archiveDayError = null;
      renderArchive();
    }
  }

  function selectArchiveDate(date) {
    if (!date) return;
    state.archiveSelectedDate = date;
    const entry = archiveEntryFor(date);
    if (!entry) {
      state.archiveDay = null;
      state.archiveDayError = 'No archive exists for UTC date ' + date + ' yet. A daily folder is created automatically as observations arrive. Live and simulated archives are kept separate.';
      const sel = $('#archiveDateSelect');
      if (sel) sel.value = '';
      renderArchive();
      return;
    }
    const sel = $('#archiveDateSelect');
    if (sel) sel.value = date;
    loadArchiveDay(date);
  }

  async function loadArchiveDay(date) {
    const seq = ++state.archiveSeq;
    state.archiveLoading = true;
    try {
      const data = await getJSON('/api/archive/day?date=' + encodeURIComponent(date));
      if (seq !== state.archiveSeq) return;
      state.archiveDay = data;
      state.archiveDayError = null;
      const models = data.models || [];
      const keepModel = models.some((m) => m.config_id === state.archiveModel);
      if (!keepModel) {
        const comp = models.find((m) => m.model_id === 'gsi-free-composite') || models[0];
        state.archiveModel = comp ? comp.config_id : null;
      }
      const snaps = (data.snapshots || []).filter((s) => s.config_id === state.archiveModel);
      const chosen = snaps.slice().reverse().find((s) => s.evaluated) || snaps[snaps.length - 1] || null;
      state.archiveCycle = chosen ? chosen.cycle_id : null;
      state.archiveFactors = null;
      state.archiveFactorsKey = null;
    } catch (err) {
      if (seq !== state.archiveSeq) return;
      state.archiveDay = null;
      state.archiveDayError = archiveErrorText(err);
    } finally {
      if (seq === state.archiveSeq) {
        state.archiveLoading = false;
        renderArchive();
        if (state.archiveDay && state.archiveDay.usable && state.archiveModel && state.archiveCycle != null) {
          loadArchiveFactors(state.archiveModel, state.archiveCycle);
        }
      }
    }
  }

  async function loadArchiveFactors(configId, cycleId) {
    const day = state.archiveDay;
    if (!day || !day.usable) return;
    const key = configId + '|' + cycleId;
    state.archiveModel = configId;
    state.archiveCycle = Number(cycleId);
    state.archiveFactorsKey = key;
    const modelSel = $('#archiveModelSelect');
    if (modelSel) modelSel.value = configId;
    const obsSel = $('#archiveObservationSelect');
    if (obsSel) obsSel.value = key;
    renderArchiveReadings();
    try {
      const qs = 'date=' + encodeURIComponent(day.archive_date)
        + '&include_factors=1&config_id=' + encodeURIComponent(configId)
        + '&cycle_id=' + encodeURIComponent(String(cycleId));
      const data = await getJSON('/api/archive/day?' + qs);
      if (state.archiveFactorsKey !== key) return;
      state.archiveFactors = { key, factors: data.factor_observations || [], error: null };
    } catch (err) {
      if (state.archiveFactorsKey !== key) return;
      state.archiveFactors = { key, factors: [], error: archiveErrorText(err) };
    }
    renderArchiveFactors();
  }

  function archiveExportLinks(day) {
    const usable = !!(day && day.usable && day.archive_date);
    for (const [id, fmt] of [['#archiveExportCsv', 'csv'], ['#archiveExportJson', 'json'], ['#archiveExportZip', 'zip']]) {
      const a = $(id);
      if (!a) continue;
      if (usable) a.href = '/api/archive/export?date=' + encodeURIComponent(day.archive_date) + '&format=' + fmt;
      else a.removeAttribute('href');
    }
  }

  function renderArchiveChartLegend(day) {
    const host = $('#archiveLegend');
    if (!host) return;
    if (!day || !day.usable) { clear(host); return; }
    const items = [
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch' }), 'Composite GSI (archived smoothed)'),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch blue' }), 'Momentum baseline GSI'),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-swatch silver' }), 'Gold price (USD/oz)'),
    ];
    setChildren(host, items);
  }

  function drawArchiveChart() {
    const canvas = $('#archiveChart');
    if (!canvas) return;
    const day = state.archiveDay;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const wrap = canvas.parentElement;
    const cssW = Math.max(320, Math.floor((wrap && wrap.clientWidth) || 640));
    const cssH = Math.max(220, Math.floor((wrap && wrap.clientHeight) || 340));
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.floor(cssW * dpr) || canvas.height !== Math.floor(cssH * dpr)) {
      canvas.width = Math.floor(cssW * dpr);
      canvas.height = Math.floor(cssH * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    if (!day || !day.usable) return;
    const series = day.series || {};
    const models = series.models || {};
    const modelList = day.models || [];
    const compId = (modelList.find((m) => m.model_id === 'gsi-free-composite') || {}).config_id;
    const baseId = (modelList.find((m) => m.model_id === 'gsi-momentum-baseline') || {}).config_id;
    const comp = (compId && models[compId]) || [];
    const base = (baseId && models[baseId]) || [];
    const gold = series.gold || [];
    const allTimes = [];
    for (const p of comp) { const t = parseMs(p.t); if (t != null) allTimes.push(t); }
    for (const p of base) { const t = parseMs(p.t); if (t != null) allTimes.push(t); }
    for (const p of gold) { const t = parseMs(p.t); if (t != null) allTimes.push(t); }
    const note = $('#archiveChartNote');
    if (!allTimes.length) {
      if (note) note.textContent = 'No archived timestamps for this day.';
      return;
    }
    if (note) note.textContent = '';
    const tMin = Math.min.apply(null, allTimes);
    const tMax = Math.max.apply(null, allTimes);
    const span = Math.max(1, tMax - tMin);
    const padL = 54, padR = 16, padT = 16, padB = 24, gap = 18;
    const plotW = Math.max(50, cssW - padL - padR);
    const usableH = Math.max(100, cssH - padT - padB - gap);
    const gsiH = usableH * 0.62;
    const goldTop = padT + gsiH + gap;
    const goldH = usableH - gsiH;
    const xOf = (t) => padL + ((t - tMin) / span) * plotW;
    const yGsi = (v) => padT + (1 - clamp(Number(v), 0, 100) / 100) * gsiH;
    const goldVals = gold.map((g) => Number(g.v)).filter((v) => Number.isFinite(v));
    let gMin = goldVals.length ? Math.min.apply(null, goldVals) : 0;
    let gMax = goldVals.length ? Math.max.apply(null, goldVals) : 1;
    if (gMax === gMin) { gMax += 1; gMin -= 1; }
    const yGold = (v) => goldTop + (1 - (Number(v) - gMin) / (gMax - gMin)) * goldH;

    // Panels and grid.
    ctx.fillStyle = 'rgba(8, 13, 21, 0.4)';
    ctx.fillRect(padL, padT, plotW, gsiH);
    ctx.fillRect(padL, goldTop, plotW, goldH);
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
    ctx.lineWidth = 1;
    ctx.font = '10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillStyle = '#7f8ea5';
    ctx.textAlign = 'right';
    for (const v of [0, 25, 50, 75, 100]) {
      const y = yGsi(v);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
      ctx.fillText(String(v), padL - 6, y + 3);
    }
    for (const v of [gMax, (gMax + gMin) / 2, gMin]) {
      const y = yGold(v);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
      ctx.fillText('$' + Number(v).toFixed(2), padL - 6, y + 3);
    }
    // 50 line emphasis.
    ctx.strokeStyle = 'rgba(232, 180, 74, 0.24)';
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(padL, yGsi(50)); ctx.lineTo(padL + plotW, yGsi(50)); ctx.stroke();
    ctx.setLineDash([]);
    // Time ticks.
    ctx.textAlign = 'center';
    ctx.fillStyle = '#7f8ea5';
    for (let i = 0; i <= 4; i++) {
      const t = tMin + (span * i) / 4;
      const x = xOf(t);
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.1)';
      ctx.beginPath(); ctx.moveTo(x, padT); ctx.lineTo(x, goldTop + goldH); ctx.stroke();
      const d = new Date(t);
      ctx.fillText(pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes()), x, cssH - 7);
    }

    const GAP_MS = 120000;
    function drawSeries(points, valueFn, yFn, color, width, dash) {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      if (dash) ctx.setLineDash(dash);
      let started = false;
      let prevT = null;
      ctx.beginPath();
      for (const p of points) {
        const t = parseMs(p.t);
        const v = valueFn(p);
        if (t == null || v == null || !Number.isFinite(Number(v))) { started = false; prevT = null; continue; }
        const x = xOf(t);
        const y = yFn(v);
        if (!started || (prevT != null && t - prevT > GAP_MS)) { ctx.moveTo(x, y); started = true; }
        else ctx.lineTo(x, y);
        prevT = t;
      }
      ctx.stroke();
      ctx.restore();
    }
    // Gold panel line first.
    drawSeries(gold, (p) => p.v, yGold, '#b7c4d6', 1.5);
    // Composite and baseline break on suppressed/gap points (null values).
    drawSeries(base, (p) => (p.evaluated ? p.smoothed : null), yGsi, '#6cb6ff', 1.6);
    drawSeries(comp, (p) => (p.evaluated ? p.smoothed : null), yGsi, '#e8b44a', 2.2);
    const foot = $('#archiveChartFoot');
    if (foot) {
      foot.textContent = 'Archived day ' + day.archive_date + ' · ' + comp.length + ' composite and ' + base.length + ' baseline snapshot(s) · ' + gold.length + ' gold quote(s). Lines break at suppressed readings and data gaps; nothing is interpolated or recalculated.';
    }
  }

  function renderArchiveMeta() {
    const host = $('#archiveMeta');
    if (!host) return;
    const day = state.archiveDay;
    const items = [];
    items.push(h('span', { class: 'pill-inline info' }, 'Read-only historical view'));
    if (state.archiveDates && state.archiveDates.mode) items.push(badge(state.archiveDates.simulated ? 'SIMULATED' : 'HISTORICAL', 'Archive data mode'));
    if (day && day.archive_date) items.push(h('span', { class: 'pill-inline' }, 'Day ' + day.archive_date));
    if (day && day.manifest) items.push(badge(day.manifest.lifecycle_status || '—'));
    setChildren(host, items);
  }

  function renderArchiveSummary() {
    const host = $('#archiveSummary');
    const statusHost = $('#archiveStatusText');
    if (!host) return;
    const day = state.archiveDay;
    const entry = state.archiveDates && state.archiveSelectedDate ? archiveEntryFor(state.archiveSelectedDate) : null;
    const manifest = day && day.manifest ? day.manifest : null;
    const stats = [];
    function stat(label, value, sub) {
      stats.push(h('div', { class: 'archive-stat' },
        h('span', null, label),
        h('b', null, value),
        sub ? h('small', null, sub) : null
      ));
    }
    const date = (day && day.archive_date) || state.archiveSelectedDate || '—';
    const lifecycle = (day && day.integrity && day.integrity.lifecycle_status) || (manifest && manifest.lifecycle_status) || (entry && entry.lifecycle_status) || '—';
    stat('Archived UTC day', date, (state.archiveDates && state.archiveDates.simulated ? 'SIMULATED archive tree' : 'LIVE archive tree'));
    stat('Lifecycle', lifecycle, manifest && manifest.finalized_utc ? 'Finalized ' + fmtUtcDateTime(manifest.finalized_utc) : (lifecycle === 'OPEN' ? 'Still collecting observations' : (lifecycle === 'PROVISIONAL' ? 'Waiting for 15/30/60m outcomes to mature' : '')));
    if (manifest) {
      const counts = manifest.record_counts || {};
      stat('Archived records', int(manifest.record_count_total), `${int(counts['gsi_snapshots.jsonl'])} snapshots · ${int(counts['factor_observations.jsonl'])} factor rows · ${int(counts['forward_outcomes.jsonl'])} outcomes`);
      const hashes = manifest.model_config_hashes || {};
      const hashLines = Object.keys(hashes).map((k) => k + ' [' + String((hashes[k] || [])[0] || '').slice(0, 12) + '…]');
      stat('Model configuration', Object.keys(hashes).length + ' config(s)', hashLines.join(' · '));
      const health = manifest.source_health_summary || {};
      const eps = Object.keys(health);
      const ok = eps.reduce((acc, k) => acc + Number(health[k].ok || 0), 0);
      const total = eps.reduce((acc, k) => acc + Number(health[k].observations || 0), 0);
      const failed = eps.reduce((acc, k) => acc + Number(health[k].failed || 0), 0);
      stat('Source health', int(ok) + ' / ' + int(total) + ' OK', eps.length + ' endpoint(s) · ' + int(failed) + ' failed');
      stat('Integrity', 'Verified', 'SHA-256 checksums and manifest counts match');
    } else if (day && day.integrity) {
      stat('Integrity', 'FAILED', (day.integrity.errors || []).slice(0, 2).join('; '));
    }
    setChildren(host, stats);
    if (statusHost) {
      if (state.archiveDayError) statusHost.textContent = 'Archive unavailable';
      else if (manifest) statusHost.textContent = `${manifest.lifecycle_status} · updated ${fmtUtcTime(manifest.updated_utc)} UTC · read-only`;
      else statusHost.textContent = '';
    }
  }

  function renderArchiveReadings() {
    const body = $('#archiveReadingsBody');
    const note = $('#archiveReadingsNote');
    const day = state.archiveDay;
    if (!body) return;
    if (!day || !day.usable) { setChildren(body); if (note) note.textContent = ''; return; }
    const modelId = state.archiveModel;
    const snaps = (day.snapshots || []).filter((s) => s.config_id === modelId).sort((a, b) => (parseMs(b.as_of) || 0) - (parseMs(a.as_of) || 0));
    const compMap = {}; const baseMap = {};
    for (const s of day.snapshots || []) {
      if (s.model_id === 'gsi-free-composite') compMap[s.as_of] = s.smoothed_gsi;
      if (s.model_id === 'gsi-momentum-baseline') baseMap[s.as_of] = s.smoothed_gsi;
    }
    const outcomesMap = {};
    for (const o of day.outcomes || []) outcomesMap[o.config_id + '|' + o.cycle_id + '|' + o.horizon_minutes] = o;
    const goldByCycle = {};
    for (const g of (day.series && day.series.gold) || []) { if (g.cycle_id != null) goldByCycle[g.cycle_id] = g.v; }
    const limit = 250;
    const shown = snaps.slice(0, limit);
    if (note) {
      const model = (day.models || []).find((m) => m.config_id === modelId);
      note.textContent = model ? `${model.display_name} v${model.model_version} · showing latest ${shown.length} of ${snaps.length} observation(s)` : `showing latest ${shown.length} of ${snaps.length}`;
    }
    if (!shown.length) {
      setChildren(body, h('tr', null, h('td', { colspan: '12', class: 'empty-cell' }, 'No archived snapshots for this model on this day.')));
      return;
    }
    const trs = shown.map((s) => {
      const oc = (hzn) => outcomesMap[s.config_id + '|' + s.cycle_id + '|' + hzn] || null;
      const comp = isNum(compMap[s.as_of]) ? compMap[s.as_of] : null;
      const bse = isNum(baseMap[s.as_of]) ? baseMap[s.as_of] : null;
      const spread = (isNum(comp) && isNum(bse)) ? Number(comp) - Number(bse) : null;
      const scored = !!s.evaluated;
      const selected = s.config_id === state.archiveModel && Number(s.cycle_id) === Number(state.archiveCycle);
      return h('tr', {
        class: (scored ? '' : 'suppressed-row ') + (selected ? 'selected-row' : ''),
        dataset: { action: 'archive-inspect', configId: s.config_id, cycleId: String(s.cycle_id) },
        tabindex: '0', role: 'button',
        'aria-label': 'Inspect archived factor contributions at ' + fmtUtcTime(s.as_of) + ' UTC',
      },
        h('td', null, h('div', { class: 'time-cell' }, h('b', null, fmtUtcTime(s.as_of) + ' UTC'), h('span', null, 'cycle #' + s.cycle_id))),
        h('td', null, (s.session_label || s.session || '—') + (s.low_liquidity ? ' · low' : '')),
        h('td', null, badge(scored ? 'SCORED' : 'SUPPRESSED', scored ? '' : ((s.suppression_reason_codes || []).join(', ')))),
        h('td', { class: 'num' }, scored ? n(s.raw_gsi, 2) : '—'),
        h('td', { class: 'num' }, scored ? n(s.smoothed_gsi, 2) : '—'),
        h('td', { class: 'num' }, isNum(comp) ? n(comp, 2) : '—'),
        h('td', { class: 'num' }, isNum(bse) ? n(bse, 2) : '—'),
        h('td', { class: 'num ' + (isNum(spread) ? valClass(spread) : '') }, isNum(spread) ? signed(spread, 2) : '—'),
        h('td', { class: 'num' }, isNum(goldByCycle[s.cycle_id]) ? price(goldByCycle[s.cycle_id], 2) : '—'),
        h('td', null, outcomeCell(oc(15))),
        h('td', null, outcomeCell(oc(30))),
        h('td', null, outcomeCell(oc(60)))
      );
    });
    setChildren(body, trs);
  }

  function renderArchiveFactors() {
    const host = $('#archiveFactors');
    const note = $('#archiveFactorsNote');
    const sel = $('#archiveObservationSelect');
    const day = state.archiveDay;
    if (!host) return;
    if (!day || !day.usable) { setChildren(host); if (note) note.textContent = ''; return; }
    const modelId = state.archiveModel;
    const snaps = (day.snapshots || []).filter((s) => s.config_id === modelId).sort((a, b) => (parseMs(b.as_of) || 0) - (parseMs(a.as_of) || 0));
    if (sel) {
      const opts = snaps.map((s) => h('option', {
        value: s.config_id + '|' + s.cycle_id,
        selected: Number(s.cycle_id) === Number(state.archiveCycle),
      }, fmtUtcTime(s.as_of) + ' UTC · ' + (s.evaluated ? 'SCORED' : 'SUPPRESSED') + ' · cycle #' + s.cycle_id));
      setChildren(sel, opts);
      const key = modelId + '|' + state.archiveCycle;
      if (snaps.some((s) => (s.config_id + '|' + s.cycle_id) === key)) sel.value = key;
    }
    const snap = (day.snapshots || []).find((s) => s.config_id === modelId && Number(s.cycle_id) === Number(state.archiveCycle));
    if (!snap) {
      if (note) note.textContent = '';
      setChildren(host, h('p', { class: 'empty-inline' }, 'Select an archived observation to inspect its factor contributions.'));
      return;
    }
    if (note) note.textContent = 'Original archived model version ' + snap.model_version + ' · config ' + String(snap.config_sha256 || '').slice(0, 12) + '…';
    const head = h('div', { class: 'kv-grid' },
      kv('Observation', fmtUtcTime(snap.as_of) + ' UTC · cycle #' + snap.cycle_id),
      kv('Model', (snap.display_name || snap.model_id) + ' v' + snap.model_version),
      kv('Config ID', snap.config_id),
      kv('Config SHA-256', String(snap.config_sha256 || '').slice(0, 24) + '…', true),
      kv('Raw GSI', snap.evaluated ? n(snap.raw_gsi, 2) : '—'),
      kv('Smoothed GSI', snap.evaluated ? n(snap.smoothed_gsi, 2) : '—'),
      kv('Status', snap.evaluated ? 'SCORED' : 'SUPPRESSED'),
      kv('Provenance', snap.calculation_provenance || 'ORIGINAL_STORED')
    );
    const factors = state.archiveFactors && state.archiveFactors.key === (modelId + '|' + state.archiveCycle) ? state.archiveFactors : null;
    if (!factors) {
      setChildren(host, head, h('p', { class: 'empty-inline' }, 'Loading archived factor observations…'));
      return;
    }
    if (factors.error) {
      setChildren(host, head, h('p', { class: 'empty-inline' }, 'Could not load archived factor observations: ' + factors.error));
      return;
    }
    if (!factors.factors.length) {
      setChildren(host, head, h('p', { class: 'empty-inline' }, 'No archived factor records for this observation.'));
      return;
    }
    const factorNodes = factors.factors.map((f, i) => {
      const subs = (f.subfeatures || []).map((sub) => h('tr', null,
        h('td', null, sub.label || sub.id),
        h('td', null, Math.round(Number(sub.internal_weight) * 100) + '%'),
        h('td', null, sub.status === 'OK' ? pct(sub.raw_return, 3, true) : '—'),
        h('td', null, isNum(sub.median) ? pct(sub.median, 3, true) : '—'),
        h('td', null, isNum(sub.mad) ? pct(sub.mad, 3, true) : '—'),
        h('td', null, isNum(sub.scale_floor) ? pct(sub.scale_floor, 3, false) : '—'),
        h('td', null, `${sub.baseline_n}/${sub.baseline_required}`),
        h('td', null, sub.status === 'OK' ? signed(sub.z, 2) : '—'),
        h('td', null, sub.status === 'OK' ? signed(sub.f, 3) : '—'),
        h('td', { class: 'muted' }, sub.status === 'OK' ? '' : ((sub.reason && sub.reason.code) || 'missing'))
      ));
      return h('div', { class: 'drawer-factor' },
        h('div', { class: 'df-head' },
          h('span', { class: 'df-name' }, h('span', { class: 'factor-dot', style: { background: factorColor(f.factor_id, i) } }), f.label || f.factor_id),
          h('div', { class: 'factor-badges' }, badge(f.status === 'OK' ? 'OK' : 'MISSING'), h('span', { class: 'pill-inline' }, Math.round(Number(f.weight) * 100) + '% weight'), h('span', { class: 'pill-inline info' }, 'direction ' + (Number(f.direction) > 0 ? '+1' : '−1')))
        ),
        h('p', { class: 'df-meta' },
          'F ', h('b', null, isNum(f.F) ? signed(f.F, 3) : '—'),
          ' · contribution ', h('b', { class: isNum(f.weighted_contribution_points) ? valClass(f.weighted_contribution_points) : '' }, isNum(f.weighted_contribution_points) ? pts(f.weighted_contribution_points, 2) : '—'),
          ' · factor reading ', h('b', null, isNum(f.factor_reading) ? n(f.factor_reading, 2) : '—')
        ),
        (f.missing_reasons || []).length ? h('div', { class: 'archive-reasons' }, (f.missing_reasons || []).map((r) => h('span', { class: 'archive-reason-chip' }, r.code))) : null,
        h('div', { class: 'mini-table-wrap' },
          h('table', { class: 'mini-table' },
            h('thead', null, h('tr', null,
              h('th', null, 'Subfeature'), h('th', null, 'Weight'), h('th', null, 'Raw return'), h('th', null, 'Median'), h('th', null, 'MAD'), h('th', null, 'Floor'), h('th', null, 'Baseline'), h('th', null, 'Z'), h('th', null, 'Signal F'), h('th', null, 'Note')
            )),
            h('tbody', null, subs)
          )
        )
      );
    });
    setChildren(host, head, factorNodes);
  }

  function renderArchiveGaps() {
    const host = $('#archiveGaps');
    const note = $('#archiveGapsNote');
    const day = state.archiveDay;
    if (!host) return;
    if (!day || !day.usable) { setChildren(host); if (note) note.textContent = ''; return; }
    const suppressed = day.suppressed || [];
    const gaps = day.gaps || [];
    const codeCounts = {};
    for (const s of suppressed) {
      const codes = (s.reason_codes && s.reason_codes.length) ? s.reason_codes : ['unspecified'];
      for (const c of codes) codeCounts[c] = (codeCounts[c] || 0) + 1;
    }
    const codes = Object.keys(codeCounts).sort((a, b) => codeCounts[b] - codeCounts[a]);
    if (note) note.textContent = `${suppressed.length} suppressed snapshot(s) · ${gaps.length} gap(s) > 120s`;
    const codeNodes = codes.length
      ? h('div', { class: 'archive-reasons', style: { marginTop: '0', marginBottom: '8px' } }, codes.map((c) => h('span', { class: 'archive-reason-chip' }, c + ' × ' + codeCounts[c])))
      : h('p', { class: 'empty-inline' }, 'No suppressed snapshots on this archived day.');
    const supRows = suppressed.slice(0, 15).map((s) => h('div', { class: 'archive-mini-row' },
      h('span', null, fmtUtcTime(s.as_of) + ' UTC · ' + (s.config_id || '') + ' · cycle #' + s.cycle_id),
      h('span', { class: 'archive-reasons', style: { marginTop: '0' } }, ((s.reason_codes || []).length ? s.reason_codes : ['unspecified']).map((c) => h('span', { class: 'archive-reason-chip' }, c)))
    ));
    const gapRows = gaps.slice(0, 30).map((g) => h('div', { class: 'archive-mini-row' },
      h('span', null, 'Gap ' + fmtUtcTime(g.from) + ' → ' + fmtUtcTime(g.to) + ' UTC'),
      h('b', null, fmtDuration(g.seconds))
    ));
    setChildren(host,
      h('div', { class: 'archive-side-label' }, 'Suppressed readings by reason code'),
      codeNodes,
      suppressed.length ? h('div', { class: 'archive-mini-list' }, supRows) : null,
      suppressed.length > 15 ? h('p', { class: 'chart-foot' }, 'Showing first 15 suppressed snapshots of ' + suppressed.length + '.') : null,
      h('div', { class: 'archive-side-label', style: { marginTop: '10px' } }, 'Data gaps between archived observations'),
      gaps.length ? h('div', { class: 'archive-mini-list' }, gapRows) : h('p', { class: 'empty-inline' }, 'No observation gaps longer than 120 seconds.'),
      gaps.length > 30 ? h('p', { class: 'chart-foot' }, 'Showing first 30 gaps of ' + gaps.length + '.') : null
    );
  }

  function renderArchiveHealth() {
    const host = $('#archiveHealth');
    const note = $('#archiveHealthNote');
    const day = state.archiveDay;
    if (!host) return;
    if (!day || !day.usable) { setChildren(host); if (note) note.textContent = ''; return; }
    const summary = day.source_health_summary || {};
    const keys = Object.keys(summary);
    if (note) note.textContent = `${int(day.raw_market_data_count || 0)} archived raw quote(s) · ${int(day.source_health_count || 0)} health check(s)`;
    if (!keys.length) {
      setChildren(host, h('p', { class: 'empty-inline' }, 'No source health summary in the archive manifest.'));
      return;
    }
    const rows = keys.map((k) => {
      const s = summary[k];
      return h('tr', null,
        h('td', null, (s.instrument || k) + ' ', h('small', { class: 'muted' }, k)),
        h('td', null, int(s.observations)),
        h('td', null, int(s.ok)),
        h('td', null, int(s.failed)),
        h('td', null, int(s.stale)),
        h('td', null, int(s.invalid)),
        h('td', null, s.last_success_utc ? fmtUtcTime(s.last_success_utc) + ' UTC' : '—')
      );
    });
    setChildren(host, h('div', { class: 'mini-table-wrap' },
      h('table', { class: 'mini-table' },
        h('thead', null, h('tr', null,
          h('th', null, 'Endpoint'), h('th', null, 'Obs'), h('th', null, 'OK'), h('th', null, 'Failed'), h('th', null, 'Stale'), h('th', null, 'Invalid'), h('th', null, 'Last success')
        )),
        h('tbody', null, rows)
      )
    ));
  }

  function populateArchiveCompareDates() {
    const list = (state.archiveDates && state.archiveDates.dates) || [];
    for (const [id, key] of [['#archiveCompareA', 'archiveCompareDateA'], ['#archiveCompareB', 'archiveCompareDateB']]) {
      const sel = $(id);
      if (!sel) continue;
      setChildren(sel, list.map((d) => h('option', { value: d.archive_date }, d.archive_date + ' · ' + d.lifecycle_status)));
      if (state[key] && list.some((d) => d.archive_date === state[key])) sel.value = state[key];
      else if (list[0]) { state[key] = list[0].archive_date; sel.value = list[0].archive_date; }
    }
    for (const id of ['#archiveCompareSessionA', '#archiveCompareSessionB']) {
      const sel = $(id);
      if (!sel) continue;
      if (!sel.options.length) {
        setChildren(sel, ARCHIVE_SESSION_OPTIONS.map(([v, label]) => h('option', { value: v }, label)));
        sel.value = 'all';
      }
    }
    populateArchiveCompareModels('A');
    populateArchiveCompareModels('B');
  }

  function populateArchiveCompareModels(side) {
    const sel = $(side === 'A' ? '#archiveCompareModelA' : '#archiveCompareModelB');
    if (!sel) return;
    const date = side === 'A' ? state.archiveCompareDateA : state.archiveCompareDateB;
    const entry = archiveEntryFor(date);
    const hashes = (entry && entry.model_config_hashes) || {};
    const options = [];
    for (const cfgId of Object.keys(hashes).sort()) {
      const shas = hashes[cfgId] && hashes[cfgId].length ? hashes[cfgId] : [''];
      for (const sha of shas) {
        options.push({ value: cfgId + '|' + sha, label: cfgId + ' · ' + (sha ? sha.slice(0, 12) + '…' : 'no hash') });
      }
    }
    if (!options.length) {
      setChildren(sel, h('option', { value: '' }, 'No archived models'));
      return;
    }
    const prev = sel.value;
    setChildren(sel, options.map((o) => h('option', { value: o.value }, o.label)));
    const prefer = side === 'A' ? 'gsi-free-composite' : 'gsi-momentum-baseline';
    if (prev && options.some((o) => o.value === prev)) sel.value = prev;
    else {
      const pick = options.find((o) => o.value.indexOf(prefer) === 0) || options[0];
      sel.value = pick.value;
    }
  }

  function renderArchiveCompare() {
    const host = $('#archiveCompareResult');
    if (!host) return;
    if (state.archiveCompareLoading) {
      setChildren(host, h('p', { class: 'empty-inline' }, 'Comparing archived selections…'));
      return;
    }
    if (state.archiveCompareError) {
      setChildren(host, h('div', { class: 'archive-compare-error' }, state.archiveCompareError));
      return;
    }
    const cmp = state.archiveCompare;
    if (!cmp) {
      setChildren(host, h('p', { class: 'empty-inline' }, 'Choose two archived selections (days, sessions, models or configuration versions) and click Compare matched observations.'));
      return;
    }
    function sideCard(label, side) {
      const m = side.metrics || {};
      const hz = m.horizons || {};
      const rows = Object.keys(hz).map((hk) => {
        const s = hz[hk];
        return h('tr', null,
          h('td', null, hk + ' min'),
          h('td', null, int(s.scored_n)),
          h('td', null, int(s.resolved_n)),
          h('td', null, int(s.pending_n)),
          h('td', null, int(s.unresolved_n)),
          h('td', null, isNum(s.directional_agreement) ? pct(s.directional_agreement, 1, false) : '—'),
          h('td', null, isNum(s.mean_forward_return) ? pct(s.mean_forward_return, 3, true) : '—')
        );
      });
      return h('div', { class: 'archive-compare-side-card' },
        h('h4', null, label + ' · ' + side.date + ' · ' + (side.model_id || '') + ' v' + (side.model_version || '?')),
        h('div', { class: 'archive-cfg' }, 'config ' + (side.config_id || '—') + ' · SHA-256 ' + (side.config_sha256 || '—')),
        h('div', { class: 'policy-strip' },
          h('span', { class: 'policy-chip' }, 'Session ', h('b', null, Array.isArray(side.session) ? side.session.join(', ') : String(side.session))),
          h('span', { class: 'policy-chip' }, 'Observations ', h('b', null, int(m.observation_count))),
          h('span', { class: 'policy-chip' }, 'Scored ', h('b', null, int(m.scored_n))),
          h('span', { class: 'policy-chip' }, 'Suppressed ', h('b', null, int(m.suppressed_n))),
          h('span', { class: 'policy-chip' }, 'Mean smoothed GSI ', h('b', null, isNum(m.mean_smoothed_gsi) ? n(m.mean_smoothed_gsi, 2) : '—'))
        ),
        h('div', { class: 'mini-table-wrap' },
          h('table', { class: 'mini-table' },
            h('thead', null, h('tr', null,
              h('th', null, 'Horizon'), h('th', null, 'Scored'), h('th', null, 'Resolved'), h('th', null, 'Pending'), h('th', null, 'Unresolved'), h('th', null, 'Dir. agreement'), h('th', null, 'Mean fwd return')
            )),
            h('tbody', null, rows)
          )
        )
      );
    }
    const matched = cmp.matched || {};
    const mhz = matched.horizons || {};
    const mRows = Object.keys(mhz).map((hk) => {
      const s = mhz[hk];
      return h('tr', null,
        h('td', null, hk + ' min'),
        h('td', null, int(s.matched_scored_n)),
        h('td', null, int(s.both_classified_n)),
        h('td', null, int(s.both_resolved_n)),
        h('td', null, isNum(s.directional_agreement_a) ? pct(s.directional_agreement_a, 1, false) : '—'),
        h('td', null, isNum(s.directional_agreement_b) ? pct(s.directional_agreement_b, 1, false) : '—'),
        h('td', null, isNum(s.mean_forward_return_a) ? pct(s.mean_forward_return_a, 3, true) : '—'),
        h('td', null, isNum(s.mean_forward_return_b) ? pct(s.mean_forward_return_b, 3, true) : '—')
      );
    });
    setChildren(host,
      h('div', { class: 'policy-strip' },
        h('span', { class: 'policy-chip' }, cmp.same_day ? 'Same calendar day' : 'Different calendar days'),
        h('span', { class: 'policy-chip' }, 'Matching key ', h('b', null, cmp.matching_key === 'as_of' ? 'exact UTC timestamp' : 'exact UTC time-of-day')),
        h('span', { class: 'policy-chip' }, 'Comparable observations ', h('b', null, int(matched.matched_observations))),
        h('span', { class: 'policy-chip' }, 'Comparable scored observations ', h('b', null, int(matched.matched_scored_observations))),
        h('span', { class: 'policy-chip' }, 'Only A / only B ', h('b', null, int(matched.only_a) + ' / ' + int(matched.only_b)))
      ),
      h('div', { class: 'archive-compare-grid' },
        sideCard('Selection A', cmp.side_a || {}),
        sideCard('Selection B', cmp.side_b || {})
      ),
      h('div', { class: 'archive-compare-matched' },
        h('h4', null, 'Matched observations only · ' + int(matched.matched_observations) + ' matched, ' + int(matched.matched_scored_observations) + ' scored on both sides'),
        h('div', { class: 'policy-strip' },
          h('span', { class: 'policy-chip' }, 'Mean smoothed GSI A ', h('b', null, isNum(matched.mean_smoothed_gsi_a) ? n(matched.mean_smoothed_gsi_a, 2) : '—')),
          h('span', { class: 'policy-chip' }, 'Mean smoothed GSI B ', h('b', null, isNum(matched.mean_smoothed_gsi_b) ? n(matched.mean_smoothed_gsi_b, 2) : '—')),
          h('span', { class: 'policy-chip' }, 'Mean spread B − A ', h('b', null, isNum(matched.mean_spread_b_minus_a) ? signed(matched.mean_spread_b_minus_a, 2) : '—')),
          h('span', { class: 'policy-chip' }, 'Directional overlap ', h('b', null, isNum(matched.directional_overlap_rate) ? pct(matched.directional_overlap_rate, 1, false) + ' (n=' + int(matched.directional_overlap_n) + ')' : '—'))
        ),
        h('div', { class: 'mini-table-wrap' },
          h('table', { class: 'mini-table' },
            h('thead', null, h('tr', null,
              h('th', null, 'Horizon'), h('th', null, 'Matched scored'), h('th', null, 'Both classified'), h('th', null, 'Both resolved'), h('th', null, 'Agreement A'), h('th', null, 'Agreement B'), h('th', null, 'Mean fwd A'), h('th', null, 'Mean fwd B')
            )),
            h('tbody', null, mRows)
          )
        )
      ),
      h('ul', { class: 'archive-notes' }, (cmp.notes || []).map((t) => h('li', null, t)))
    );
  }

  async function runArchiveCompare() {
    const seq = ++state.archiveCompareSeq;
    const dateA = $('#archiveCompareA') ? $('#archiveCompareA').value : '';
    const dateB = $('#archiveCompareB') ? $('#archiveCompareB').value : '';
    const modelA = $('#archiveCompareModelA') ? $('#archiveCompareModelA').value : '';
    const modelB = $('#archiveCompareModelB') ? $('#archiveCompareModelB').value : '';
    if (!dateA || !dateB || !modelA || !modelB) {
      state.archiveCompare = null;
      state.archiveCompareError = 'Choose a day and a model for both selections.';
      renderArchiveCompare();
      return;
    }
    const [cfgA, shaA] = modelA.split('|');
    const [cfgB, shaB] = modelB.split('|');
    const p = new URLSearchParams();
    p.set('a', dateA); p.set('b', dateB);
    p.set('model_a', cfgA); if (shaA) p.set('config_sha_a', shaA);
    p.set('model_b', cfgB); if (shaB) p.set('config_sha_b', shaB);
    const sessA = $('#archiveCompareSessionA') ? $('#archiveCompareSessionA').value : 'all';
    const sessB = $('#archiveCompareSessionB') ? $('#archiveCompareSessionB').value : 'all';
    if (sessA && sessA !== 'all') p.set('session_a', sessA);
    if (sessB && sessB !== 'all') p.set('session_b', sessB);
    state.archiveCompareLoading = true;
    state.archiveCompareError = null;
    renderArchiveCompare();
    try {
      const res = await getJSON('/api/archive/compare?' + p.toString());
      if (seq !== state.archiveCompareSeq) return;
      state.archiveCompare = res;
      state.archiveCompareError = null;
    } catch (err) {
      if (seq !== state.archiveCompareSeq) return;
      state.archiveCompare = null;
      state.archiveCompareError = 'Comparison failed: ' + archiveErrorText(err);
    } finally {
      if (seq === state.archiveCompareSeq) {
        state.archiveCompareLoading = false;
        renderArchiveCompare();
      }
    }
  }

  function renderArchive() {
    const meta = $('#archiveMeta');
    const empty = $('#archiveEmpty');
    const body = $('#archiveBody');
    const integrity = $('#archiveIntegrity');
    const day = state.archiveDay;
    renderArchiveMeta();
    renderArchiveSummary();
    archiveExportLinks(day);
    const modelSel = $('#archiveModelSelect');
    if (modelSel) {
      const models = (day && day.usable && day.models) || [];
      setChildren(modelSel, models.map((m) => h('option', { value: m.config_id }, (m.display_name || m.config_id) + ' v' + m.model_version)));
      if (state.archiveModel) modelSel.value = state.archiveModel;
    }
    // Integrity warning (corrupted archive content is never rendered).
    if (integrity) {
      const corrupt = !!(day && day.integrity && !day.integrity.ok && day.available);
      if (corrupt) {
        const errs = day.integrity.errors || [];
        setChildren(integrity,
          h('b', null, 'Archive integrity warning — corrupted data is not used. '),
          h('span', null, day.warning || 'Verification failed.'),
          errs.length ? h('div', null, errs.slice(0, 5).map((e) => h('div', null, h('code', null, e)))) : null
        );
        integrity.classList.remove('hidden');
      } else {
        integrity.classList.add('hidden');
        clear(integrity);
      }
    }
    if (state.archiveDatesError) {
      if (body) body.classList.add('hidden');
      if (empty) { empty.classList.remove('hidden'); empty.textContent = 'Could not load archived dates: ' + state.archiveDatesError + '. Use Refresh to retry.'; }
      return;
    }
    if (state.archiveDayError) {
      if (body) body.classList.add('hidden');
      if (empty) { empty.classList.remove('hidden'); empty.textContent = state.archiveDayError; }
      return;
    }
    if (!day) {
      if (body) body.classList.add('hidden');
      if (empty) {
        empty.classList.remove('hidden');
        empty.textContent = state.archiveLoading ? 'Loading archived day…' : 'No archived day selected. Choose an archived UTC date above.';
      }
      return;
    }
    if (!day.usable) {
      if (body) body.classList.add('hidden');
      if (empty) {
        empty.classList.remove('hidden');
        empty.textContent = 'This archived day failed integrity verification. No corrupted values are shown. Regenerate it from the SQLite store to repair it.';
      }
      return;
    }
    if (empty) { empty.classList.add('hidden'); empty.textContent = ''; }
    if (body) body.classList.remove('hidden');
    renderArchiveChartLegend(day);
    drawArchiveChart();
    renderArchiveReadings();
    renderArchiveFactors();
    renderArchiveGaps();
    renderArchiveHealth();
    renderArchiveCompare();
  }

  // ===================================================================
  // Exploratory evidence + offline ablation
  // ===================================================================
  function retSpan(v, digits) {
    if (!isNum(v)) return h('span', { class: 'muted' }, '—');
    return h('span', { class: 'oc-ret ' + valClass(v) }, pct(v, digits == null ? 3 : digits, true));
  }
  function agreementSpan(hz) {
    if (!isNum(hz.directional_agreement)) return h('span', { class: 'muted' }, '—');
    const v = Number(hz.directional_agreement);
    const cls = v > 0.5 ? 'pos' : (v < 0.5 ? 'neg' : '');
    return h('span', { class: 'oc-ret ' + cls, title: `${int(hz.directional_hits)} hits / ${int(hz.directional_misses)} misses of ${int(hz.directional_n)} directional predictions` }, pct(v, 1, false));
  }
  function spearmanSpan(obj) {
    let val = null; let nObs = null; let reason = null;
    if (obj && isNum(obj.spearman)) { val = Number(obj.spearman); nObs = obj.spearman_n; reason = obj.spearman_reason; }
    else if (obj && isNum(obj.spearman_rho)) { val = Number(obj.spearman_rho); nObs = obj.spearman_n; reason = obj.spearman_reason; }
    if (val == null) return h('span', { class: 'muted', title: reason || '' }, reason ? 'n/a' : '—');
    return h('span', { title: (reason || 'Spearman rank correlation; exploratory only.') + (nObs != null ? ' n=' + nObs : '') },
      h('span', { class: val > 0 ? 'pos' : (val < 0 ? 'neg' : '') }, n(val, 3)),
      nObs != null ? h('small', { class: 'muted' }, ' n=' + nObs) : null
    );
  }
  function horizonMetricsTable(horizons, keysInOrder, labelFn) {
    const summary = h('div', { class: 'mini-table-wrap' },
      h('table', { class: 'mini-table' },
        h('thead', null, h('tr', null,
          h('th', null, 'Horizon'), h('th', null, 'Scored N'), h('th', null, 'Resolved'), h('th', null, 'Pending'), h('th', null, 'Unresolved'),
          h('th', null, 'Dir. N'), h('th', null, 'Agreement'), h('th', null, 'Hits / misses')
        )),
        h('tbody', null, keysInOrder.map((hk) => {
          const hz = horizons[hk];
          if (!hz) return h('tr', null, h('td', null, labelFn(hk)), h('td', { colspan: '7', class: 'muted-cell' }, 'No observations'));
          return h('tr', null,
            h('td', null, labelFn(hk)),
            h('td', null, int(hz.scored_n)),
            h('td', null, int(hz.resolved_n)),
            h('td', null, int(hz.pending_n)),
            h('td', null, int(hz.unresolved_n)),
            h('td', null, int(hz.directional_n)),
            h('td', null, agreementSpan(hz)),
            h('td', null, int(hz.directional_hits) + ' / ' + int(hz.directional_misses))
          );
        }))
      )
    );
    const diagnostics = h('div', { class: 'mini-table-wrap' },
      h('table', { class: 'mini-table' },
        h('thead', null, h('tr', null,
          h('th', null, 'Horizon'), h('th', null, 'Neutral pred.'), h('th', null, 'Flat outcomes'), h('th', null, 'Mean forward return'), h('th', null, 'Spearman ρ'), h('th', null, 'Spearman N')
        )),
        h('tbody', null, keysInOrder.map((hk) => {
          const hz = horizons[hk];
          if (!hz) return h('tr', null, h('td', null, labelFn(hk)), h('td', { colspan: '5', class: 'muted-cell' }, 'No observations'));
          return h('tr', null,
            h('td', null, labelFn(hk)),
            h('td', null, int(hz.neutral_predictions_n)),
            h('td', null, int(hz.flat_outcomes_n)),
            h('td', null, retSpan(hz.mean_forward_return, 3)),
            h('td', null, spearmanSpan(hz)),
            h('td', null, int(hz.spearman_n))
          );
        }))
      )
    );
    return h('div', null, summary, diagnostics);
  }
  function bucketTable(buckets) {
    if (!Array.isArray(buckets) || !buckets.length) return h('p', { class: 'empty-inline' }, 'No bucket observations.');
    return h('div', { class: 'mini-table-wrap' },
      h('table', { class: 'mini-table' },
        h('thead', null, h('tr', null,
          h('th', null, 'Smoothed GSI bucket'), h('th', null, 'Resolved N'), h('th', null, 'Mean forward return'), h('th', null, 'Positive rate')
        )),
        h('tbody', null, buckets.map((b) => h('tr', null,
          h('td', null, b.label),
          h('td', null, int(b.n)),
          h('td', null, retSpan(b.mean_forward_return, 3)),
          h('td', null, isNum(b.positive_rate) ? pct(b.positive_rate, 1, false) : '—')
        )))
      )
    );
  }

  function renderEvidence() {
    const ev = state.evidence;
    const d = state.dashboard;
    const metaHost = $('#evidenceMeta');
    const warnHost = $('#evidenceWarnings');
    const policyHost = $('#evidencePolicy');
    const modelsHost = $('#evidenceModels');
    const ablHost = $('#ablationCard');
    if (!modelsHost) return;

    if (metaHost) {
      const items = [];
      if (ev) {
        items.push(h('span', { class: 'pill-inline info' }, 'Exploratory only · no significance claims'));
        if (ev.generated_at) items.push(h('span', { class: 'pill-inline' }, 'computed ' + fmtUtcTime(ev.generated_at) + ' UTC'));
      } else {
        items.push(h('span', { class: 'pill-inline bad' }, 'evidence unavailable'));
      }
      setChildren(metaHost, items);
    }
    if (!ev) {
      const msg = state.evidenceError || 'Evidence endpoint has not returned yet.';
      if (warnHost) setChildren(warnHost, h('div', { class: 'warning-item' }, h('span', { class: 'wi-mark' }, '!'), h('span', null, 'Evidence unavailable: ' + msg + '. Forward outcome diagnostics cannot be shown; the live dashboard is unaffected.')));
      if (policyHost) setChildren(policyHost);
      if (modelsHost) setChildren(modelsHost, h('article', { class: 'card evidence-card' }, h('p', { class: 'empty-inline' }, 'No evidence payload. Use Refresh to retry.')));
      if (ablHost) setChildren(ablHost, h('h3', { class: 'card-title' }, 'Offline leave-one-factor-out ablation'), h('p', { class: 'empty-inline' }, 'Ablation results appear when the evidence endpoint is available.'));
      return;
    }

    // Warnings
    if (warnHost) {
      const ws = ev.warnings || [];
      setChildren(warnHost, ws.map((w, i) => {
        const sim = !!ev.simulated && /SIMULATED/i.test(String(w));
        return h('div', { class: 'warning-item' + (sim ? ' sim' : '') },
          h('span', { class: 'wi-mark' }, sim ? '▲' : '!'),
          h('span', null, String(w))
        );
      }));
    }

    // Policy strip
    if (policyHost) {
      const p = ev.policy || {};
      const chips = [];
      chips.push(h('span', { class: 'policy-chip' }, h('b', null, 'Horizons '), (p.horizons_minutes || [15, 30, 60]).join(' / ') + ' min'));
      chips.push(h('span', { class: 'policy-chip' }, h('b', null, 'Score used '), String(p.score_used || 'smoothed_gsi').replace(/_/g, ' ')));
      chips.push(h('span', { class: 'policy-chip' }, h('b', null, 'Rule '), String(p.prediction_rule || '> 50 bullish · < 50 bearish · = 50 neutral excluded')));
      chips.push(h('span', { class: 'policy-chip' }, h('b', null, 'Forward price '), String(p.forward_price_asset || 'gold_usd').replace(/_/g, ' ') + ' · ' + String(p.forward_return || 'simple') + ' return'));
      chips.push(h('span', { class: 'policy-chip' }, h('b', null, 'Resolution '), 'first stored tick ≥ target, tolerance ≤ ' + fmtLimit(p.resolution_tolerance_seconds != null ? p.resolution_tolerance_seconds : 90) + 's; otherwise unresolved'));
      setChildren(policyHost, chips);
    }

    // Model evidence cards
    const modelEntries = Object.values(ev.models || {});
    const cardFor = (entry) => {
      const hs = entry.horizons || {};
      const keys = (ev.policy && ev.policy.horizons_minutes ? ev.policy.horizons_minutes : [15, 30, 60]).map(String);
      const tot = { scored: 0, resolved: 0, pending: 0, unresolved: 0 };
      for (const k of keys) {
        const hz = hs[k];
        if (!hz) continue;
        tot.scored += Number(hz.scored_n) || 0;
        tot.resolved += Number(hz.resolved_n) || 0;
        tot.pending += Number(hz.pending_n) || 0;
        tot.unresolved += Number(hz.unresolved_n) || 0;
      }
      const isComp = entry.model_id === 'gsi-free-composite';
      return h('article', { class: 'card evidence-card' },
        h('div', { class: 'ec-head' },
          h('div', null,
            h('h3', { class: 'ec-title' }, entry.display_name),
            h('p', { class: 'ec-sub' }, entry.short_name + ' · ' + entry.config_id + ' · forward outcomes of scored snapshots only')
          ),
          h('div', { class: 'badge-row' }, h('span', { class: 'pill-inline ' + (isComp ? '' : 'info') }, isComp ? 'Composite · 3 factors' : 'Baseline · gold only'), badge('EXPLORATORY', 'Descriptive research statistics only, not validation'))
        ),
        h('div', { class: 'hero-chips', style: { marginBottom: '8px' } },
          h('span', { class: 'pill-inline' }, 'Scored snapshot-horizons ' + int(tot.scored)),
          h('span', { class: 'pill-inline good' }, 'Resolved ' + int(tot.resolved)),
          h('span', { class: 'pill-inline info' }, 'Pending ' + int(tot.pending)),
          tot.unresolved ? h('span', { class: 'pill-inline warn' }, 'Unresolved ' + int(tot.unresolved)) : null,
          h('span', { class: 'pill-inline' }, 'Overlapping 30s observations')
        ),
        horizonMetricsTable(hs, keys, (k) => k + ' min'),
        keys.map((k) => {
          const hz = hs[k];
          if (!hz) return null;
          const reasonNode = hz.spearman_reason && !isNum(hz.spearman)
            ? h('p', { class: 'evidence-foot-note' }, 'Spearman: ' + hz.spearman_reason)
            : null;
          return h('div', null,
            h('div', { class: 'bucket-title' }, `${k}-minute forward return by smoothed GSI bucket`),
            bucketTable(hz.buckets),
            reasonNode
          );
        }),
        h('p', { class: 'evidence-foot-note' },
          'Scored N includes snapshots awaiting or lacking resolution. Directional agreement counts only predictions not equal to 50 with a non-flat outcome; neutral predictions and flat outcomes are reported separately. Mean forward simple return is arithmetic over resolved observations. Spearman uses average ranks. No p-values or significance tests are reported.'
        )
      );
    };
    setChildren(modelsHost, modelEntries.length ? modelEntries.map(cardFor) : h('article', { class: 'card evidence-card' }, h('p', { class: 'empty-inline' }, 'No models found in the evidence payload.')));

    // Ablation
    if (ablHost) {
      const ab = ev.ablation || {};
      const abModels = ab.models || {};
      const blocks = Object.entries(abModels).map(([cid, factorsObj]) => {
        const meta = (ev.models && ev.models[cid]) || {};
        const name = meta.display_name || cid;
        const rows = [];
        for (const [fid, hzMap] of Object.entries(factorsObj || {})) {
          const keys = (ev.policy && ev.policy.horizons_minutes ? ev.policy.horizons_minutes : [15, 30, 60]).map(String);
          for (const hk of keys) {
            const hz = (hzMap || {})[hk];
            if (!hz) continue;
            rows.push(h('tr', null,
              h('td', null, hz.omitted_factor || fid),
              h('td', null, isNum(hz.remaining_weight_sum) ? n(hz.remaining_weight_sum, 2) : '—'),
              h('td', null, hk + ' min'),
              h('td', null, int(hz.resolved_n)),
              h('td', null, int(hz.directional_n)),
              h('td', null, agreementSpan(hz), ' (', int(hz.directional_hits) + ' / ' + int(hz.directional_misses), ')'),
              h('td', null, retSpan(hz.mean_forward_return, 3)),
              h('td', null, spearmanSpan(hz))
            ));
          }
        }
        return h('div', { class: 'ablation-block' },
          h('h4', null, name + ' · leave-one-factor-out'),
          rows.length ? h('div', { class: 'mini-table-wrap' },
            h('table', { class: 'mini-table compact-table' },
              h('thead', null, h('tr', null,
                h('th', null, 'Omitted factor'), h('th', null, 'Rem. wt'), h('th', null, 'Horizon'), h('th', null, 'Resolved N'),
                h('th', null, 'Dir. N'), h('th', null, 'Agreement (hits / misses)'), h('th', null, 'Mean fwd return'), h('th', null, 'Spearman ρ')
              )),
              h('tbody', null, rows)
            )
          ) : h('p', { class: 'empty-inline' }, 'No ablations available (at least two factors are needed for leave-one-out).')
        );
      });
      setChildren(ablHost,
        h('div', { class: 'ec-head' },
          h('div', null,
            h('h3', { class: 'card-title' }, 'Offline leave-one-factor-out ablation'),
            h('p', { class: 'card-sub' }, 'Research diagnostic only — isolates how each factor changes the offline renormalised score’s forward-outcome association. The live model and its weights are unchanged.')
          ),
          h('div', { class: 'badge-row' },
            ab.offline_research_only === false ? badge('LIVE') : badge('HISTORICAL', 'Offline research computation — not used live'),
            h('span', { class: 'pill-inline ' + (ab.live_weights_renormalized ? 'warn' : 'good') }, ab.live_weights_renormalized ? 'live weights renormalised (unexpected)' : 'live weights NOT renormalised')
          )
        ),
        h('div', { class: 'ablation-note' },
          h('span', { 'aria-hidden': 'true' }, 'i'),
          h('span', null, (ab.description || 'Offline ablation renormalises the remaining factor weights only for this diagnostic; live scoring suppresses the whole model whenever any factor is missing.') + ' Bucket and Spearman diagnostics appear in the JSON export; the table below reports the headline horizon statistics.')
        ),
        h('div', { class: 'ablation-grid' }, blocks.length ? blocks : h('p', { class: 'empty-inline' }, 'No ablation blocks available.'))
      );
    }
  }
  // ===================================================================
  // Methodology, provenance, sources, limitations & footer
  // ===================================================================
  function methodCard(num, title, ...children) {
    return h('article', { class: 'card method-card' },
      h('h3', null, h('span', { class: 'm-num' }, String(num)), title),
      ...children
    );
  }
  const SESSION_ROWS = [
    ['overlap', 'London/NY overlap', '08:00–12:00 ET, weekdays', false],
    ['new_york', 'New York', '12:00–17:00 ET, weekdays', false],
    ['london', 'London', '03:00–08:00 ET, weekdays', false],
    ['asia', 'Asia', '19:00–03:00 ET (overnight; Sun from 19:00 ET)', true],
    ['off_hours', 'Off-hours', '17:00–19:00 ET (Mon–Thu and Sun)', true],
    ['closed', 'Closed (weekend)', 'Fri 17:00 ET – Sun 17:00 ET', true],
  ];

  function renderSourcesCard() {
    const d = state.dashboard;
    const host = $('#sourcesCard');
    if (!host || !d) return;
    const srcs = d.sources || [];
    const rows = srcs.map((s) => {
      const used = s.used_in_score === true;
      const nameNode = s.url
        ? h('a', { href: s.url, target: '_blank', rel: 'noopener noreferrer', title: 'Open source URL' }, s.name + ' ↗')
        : s.name;
      return h('tr', null,
        h('td', { class: 'src-name' }, nameNode, h('div', { class: 'model-sub', style: { marginTop: '2px' } }, s.id)),
        h('td', null, badge(s.status || 'UNAVAILABLE')),
        h('td', { class: 'src-role' }, s.role || '—'),
        h('td', { class: 'src-used' }, used ? h('span', { class: 'pill-inline good' }, 'Yes · in score') : h('span', { class: 'pill-inline' }, 'No · context only')),
        h('td', { class: 'src-detail' }, s.detail || '')
      );
    });
    setChildren(host,
      h('div', { class: 'ec-head' },
        h('div', null,
          h('h3', { class: 'card-title' }, 'Source register'),
          h('p', { class: 'card-sub' }, 'Every data source and considered-but-rejected input, with its role, provenance label and whether it enters the live score. No paid, credentialed or access-controlled source is bypassed.')
        ),
        h('div', { class: 'badge-row' },
          h('a', { class: 'btn btn-ghost btn-sm', href: '/api/sources', target: '_blank', rel: 'noopener' }, 'Source register JSON ↗'),
          h('span', { class: 'pill-inline info' }, srcs.length + ' entries')
        )
      ),
      h('div', { class: 'table-scroll' },
        h('table', { class: 'sources-table' },
          h('thead', null, h('tr', null, h('th', null, 'Source'), h('th', null, 'Label'), h('th', null, 'Role'), h('th', null, 'Used in GSI'), h('th', null, 'Detail & constraints'))),
          h('tbody', null, rows.length ? rows : h('tr', null, h('td', { colspan: '5', class: 'empty-cell' }, 'No source register entries.')))
        )
      )
    );
  }

  function renderLimitationsCard() {
    const d = state.dashboard;
    const host = $('#limitationsCard');
    if (!host || !d) return;
    const lims = (d.limitations || []).map((l) => h('li', null, l));
    const disc = d.disclaimers || {};
    const discRows = [];
    if (disc.research_only) discRows.push(h('div', null, h('b', null, 'Scope: '), disc.research_only));
    if (disc.forward_outcomes) discRows.push(h('div', null, h('b', null, 'Forward outcomes: '), disc.forward_outcomes));
    if (disc.provenance) discRows.push(h('div', null, h('b', null, 'Provenance labels: '), disc.provenance));
    discRows.push(h('div', null, h('b', null, 'Simulated data: '), 'SIMULATED mode runs against an isolated database and is never mixed with LIVE data; LIVE mode has no simulated fallback.'));
    discRows.push(h('div', null, h('b', null, 'Synthetic USD disclosure: '), d.synthetic_usd_disclosure || 'Synthetic USD basket — not official ICE DXY.'));
    setChildren(host,
      h('h3', { class: 'card-title' }, 'Limitations, exclusions & disclaimers'),
      h('p', { class: 'card-sub' }, 'Known constraints of this Step 0A prototype, stated explicitly so the dashboard is not mistaken for a validated production sentiment index.'),
      h('ul', { class: 'limitations-list' }, lims.length ? lims : [h('li', null, 'No limitations recorded.')]),
      h('div', { class: 'disclaimer-box' }, discRows)
    );
  }

  function renderMethodology() {
    const d = state.dashboard;
    if (!d) return;
    const comp = compositeModel(d);
    const base = baselineModel(d);
    const metaHost = $('#methodologyMeta');
    const gridHost = $('#methodologyGrid');
    if (metaHost) {
      setChildren(metaHost,
        h('span', { class: 'pill-inline info' }, 'GSI Step 0A · not v1.0'),
        h('span', { class: 'pill-inline' }, (d.models || []).length + ' versioned configs'),
        h('span', { class: 'pill-inline' }, 'schema ' + d.schema_version)
      );
    }
    if (!gridHost) return;

    const cfgC = comp ? comp.config : {};
    const cfgB = base ? base.config : {};
    const sm = cfgC.smoothing || (cfgB.smoothing || {});
    const sc = cfgC.score || (cfgB.score || {});
    const nm = cfgC.normalization || (cfgB.normalization || {});
    const latestC = comp && comp.latest;
    const np = (latestC && latestC.normalization_policy) || {};
    const qLimits = (latestC && latestC.quality && latestC.quality.limits) || {};
    const maxAge = qLimits.max_source_age_seconds != null ? qLimits.max_source_age_seconds : 90;
    const maxSkew = qLimits.max_cross_endpoint_skew_seconds != null ? qLimits.max_cross_endpoint_skew_seconds : 5;
    const anchorLag = qLimits.anchor_max_lag_seconds != null ? qLimits.anchor_max_lag_seconds : 90;
    const maxGap = qLimits.max_gap_seconds != null ? qLimits.max_gap_seconds : 120;
    const baselineN = np.baseline_samples != null ? np.baseline_samples : (nm.min_baseline_samples != null ? nm.min_baseline_samples : 30);
    const lookback = np.lookback_days != null ? np.lookback_days : (nm.lookback_days != null ? nm.lookback_days : 60);

    // 1. What the GSI is
    const card1 = methodCard(1, 'What the GSI is — and is not',
      h('p', null, `A directional sentiment reading on a 0–100 scale built from a transparent weighted sum of clipped, robustly normalised factor signals. It is not a probability, expected return, confidence score or trade instruction.`),
      h('code', { class: 'method-code' }, `GSI_raw = 50 + 50 × Σᵢ wᵢ·Fᵢ      (active Σwᵢ = 1, Fᵢ ∈ [−1, +1])
pointsᵢ = 50 × wᵢ × Fᵢ      ⇒  GSI_raw − 50 = Σᵢ pointsᵢ`),
      h('ul', null,
        h('li', null, '50 is neutral; 100 is maximally bullish and 0 maximally bearish. Both endpoints are reachable when every active Fᵢ = ±1.'),
        h('li', null, 'Factor signal: Fᵢ = directionᵢ × Σⱼ vᵢⱼ · clip(Zᵢⱼ / ' + fmtLimit(sc.clip_z != null ? sc.clip_z : 3) + ', −1, +1), with subfeature weights Σⱼ vᵢⱼ = 1.'),
        h('li', null, 'Raw and exponentially smoothed readings are shown separately; the smoothed GSI is the headline when a valid evaluation exists.')
      )
    );

    // 2. Causal normalization
    const card2 = methodCard(2, 'Causal robust normalization',
      h('code', { class: 'method-code' }, `Z = (X − median(B)) / max(${fmtLimit(nm.mad_consistency_constant != null ? nm.mad_consistency_constant : 1.4826)} × MAD(B), feature scale floor)`),
      h('p', null, `For each subfeature, the baseline B is the last ${fmtLimit(baselineN)} valid, strictly-prior observations of the same subfeature ${nm.same_session_class ? 'with the same coarse session class' : 'pooled across coarse sessions (the baseline continues across session boundaries)'}, within a ${fmtLimit(lookback)}-day lookback. The current observation is never in its own baseline. Min and max baseline size are both ${fmtLimit(baselineN)}; insufficient history means the subfeature is missing.`),
      h('ul', null,
        h('li', null, 'Median and MAD are recomputed from prior observations on every snapshot. If 1.4826 × MAD falls at or below the feature-specific scale floor, the floor becomes the denominator (zero-MAD fallback) and the subfeature discloses this.'),
        h('li', null, 'Each subfeature uses non-overlapping anchored returns 0–5m, 5–15m and 15–60m, constructed from stored quote timestamps at the cutoff.'),
        h('li', null, 'Overlapping 30-second samples are serially dependent; the baseline is descriptive normalization only, not a confidence interval.'),
        h('li', null, 'No neutral imputation, zero-fill, forward-fill or proxy substitution: missing data stay missing and suppress the score.')
      ),
      h('p', { class: 'evidence-foot-note' }, 'Scale floors and sanity limits are feature-specific and live in the versioned model configs. Any raw return beyond the sanity limit or any missing anchor makes the subfeature missing.')
    );

    // 3. Factors & weights
    const factorRows = [];
    for (const m of d.models || []) {
      for (const f of (m.config && m.config.factors) || []) {
        const subs = (f.subfeatures || []).map((s) => `${s.short_label || s.label} ${Math.round(Number(s.internal_weight) * 100)}%`).join(' · ');
        factorRows.push(h('tr', null,
          h('td', null, h('span', { class: 'model-chip ' + (m.model_id === 'gsi-free-composite' ? 'composite' : 'baseline') }, m.short_name || m.display_name)),
          h('td', null, h('b', null, f.label), h('div', { class: 'df-sub-detail' }, 'Subfeatures: ' + (subs || '—'))),
          h('td', null, Math.round(Number(f.weight) * 100) + '%'),
          h('td', null, (Number(f.direction) > 0 ? '+1' : '−1') + (Number(f.direction) > 0 ? ' trend' : ' inverse'))
        ));
      }
    }
    const card3 = methodCard(3, 'Active factor weights & models',
      h('p', null, 'Two independent models share the same causal machinery and warm-up rules: the headline three-factor free-data composite and an independent gold-only momentum baseline. Baseline weights are never mixed into the composite.'),
      h('div', { class: 'mini-table-wrap' },
        h('table', { class: 'mini-table method-factor-table' },
          h('thead', null, h('tr', null, h('th', null, 'Model'), h('th', null, 'Factor & subfeatures'), h('th', null, 'Weight'), h('th', null, 'Direction'))),
          h('tbody', null, factorRows.length ? factorRows : h('tr', null, h('td', { colspan: '4', class: 'muted-cell' }, 'No factors configured.')))
        )
      ),
      h('p', { class: 'evidence-foot-note' }, 'Excluded factors carry zero weight and are disclosed below: order flow / liquidity, live Treasury yields, and safe-haven / equity volatility. They were excluded for lack of verified free, permitted sources — never replaced with fabricated or neutral values.')
    );

    // 4. Quality & missing data
    const card4 = methodCard(4, 'Quality gates & missing data',
      h('p', null, 'A snapshot must pass hard gates before any score is recorded. The same policy applies to both models (the baseline checks gold inputs only).'),
      h('ul', null,
        h('li', null, `Source freshness: oldest required endpoint age ≤ ${fmtLimit(maxAge)}s; all 8 required endpoints must be valid, finite and positive.`),
        h('li', null, `Cross-endpoint skew: required endpoint timestamps within ${fmtLimit(maxSkew)}s of each other (per asset and across the required set).`),
        h('li', null, `Anchor lag ≤ ${fmtLimit(anchorLag)}s and consecutive anchors for each subfeature ≤ ${fmtLimit(maxGap)}s apart.`),
        h('li', null, 'Any missing subfeature makes its factor missing; any missing factor or failed quality check suppresses the entire model score.'),
        h('li', null, 'Stale or old evaluations are shown as STALE with provenance, never carried forward as a live value. No automatic live weight redistribution.')
      ),
      h('p', { class: 'evidence-foot-note' }, 'Provenance statuses distinguish current LIVE readings, DELAYED daily context, HISTORICAL stored context/older history, STALE failed freshness, UNAVAILABLE missing history/input, and SIMULATED synthetic demonstration data.')
    );

    // 5. Smoothing
    const halfLife = sm.half_life_minutes != null ? sm.half_life_minutes : 5;
    const resetGap = sm.reset_gap_minutes != null ? sm.reset_gap_minutes : 15;
    const card5 = methodCard(5, 'Irregular-interval smoothing',
      h('code', { class: 'method-code' }, `α = 1 − 2^(−Δt / H)       H = ${fmtLimit(halfLife)} minutes, Δt = actual elapsed minutes
smoothed = α·raw + (1 − α)·previous_smoothed
reset to raw if first valid score, gap > ${fmtLimit(resetGap)} min, or invalid Δt`),
      h('p', null, `Smoothing uses actual elapsed snapshot time, so irregular polling intervals are handled without assuming a fixed grid. When a snapshot is suppressed, smoothing state is not updated; the next valid score resumes from the last valid smoothed value, or resets if the gap exceeds ${fmtLimit(resetGap)} minutes.`),
      h('p', { class: 'evidence-foot-note' }, 'Raw GSI, smoothed GSI, α, Δt, prior value and reset reason are all recorded on every snapshot and shown in the factor breakdown and snapshot drawer.')
    );

    // 6. Outcomes
    const card6 = methodCard(6, 'Forward outcomes & exploratory evidence',
      h('p', null, 'For every scored snapshot, forward gold outcomes at 15, 30 and 60 minutes use simple returns from the snapshot entry quote to the first stored future gold tick at or after the target timestamp (within 90 seconds tolerance).'),
      h('ul', null,
        h('li', null, 'An outcome remains PENDING until its target time is reached; it becomes UNRESOLVED if no qualifying future tick exists after target + tolerance. Nothing is backfilled, interpolated or inferred.'),
        h('li', null, 'Directional agreement uses smoothed GSI > 50 as bullish and < 50 as bearish; = 50 is neutral and excluded. Flat outcomes are counted separately.'),
        h('li', null, 'Evidence reports N, pending/unresolved counts, directional hits/misses, Spearman rank correlation (average ranks) and fixed smoothed-score bucket means.'),
        h('li', null, 'Leave-one-factor-out ablation renormalises remaining factor weights offline for research comparison only. It is never applied to the live score.'),
        h('li', null, 'All evidence is exploratory, overlapping, tiny-N and single-session — no significance tests or predictive-skill claims.')
      )
    );

    // 7. Sessions
    const curSession = d.market && d.market.session ? d.market.session.name : null;
    const card7 = methodCard(7, 'Coarse session buckets (U.S. Eastern)',
      h('p', null, 'Sessions are custom U.S. Eastern-time DST-aware buckets without an exchange holiday calendar. They affect baseline matching and low-liquidity flags only — never a fabricated liquidity adjustment.'),
      h('div', { class: 'mini-table-wrap' },
        h('table', { class: 'mini-table session-table' },
          h('thead', null, h('tr', null, h('th', null, 'Bucket'), h('th', null, 'When (ET)'), h('th', null, 'Liquidity flag'))),
          h('tbody', null, SESSION_ROWS.map(([id, label, when, low]) => h('tr', { class: curSession === id ? 'current' : '' },
            h('td', null, label),
            h('td', null, when),
            h('td', null, low ? h('span', { class: 'pill-inline warn' }, 'Low liquidity') : h('span', { class: 'pill-inline good' }, 'Normal bucket'))
          )))
        )
      ),
      h('p', { class: 'evidence-foot-note' }, 'Current bucket is marked with a gold dot and is also shown on the hero and quality panels. DST follows the post-2007 U.S. rule (second Sunday in March – first Sunday in November).')
    );

    // 8. Provenance labels
    const labels = [
      ['LIVE', 'Real free public quote/evaluation, fresh within the 90-second limit and passing quality gates.'],
      ['DELAYED', 'Known-lag source, e.g. daily ECB reference rates via Frankfurter (~16:00 CET once per TARGET business day). Context only.'],
      ['HISTORICAL', 'Stored older observation, prior-business-day Treasury curve, or offline research computation. Not a live reading.'],
      ['STALE', 'Real source/evaluation that failed freshness or endpoint-skew limits, or whose latest evaluation is older than 90s. Never shown as live.'],
      ['UNAVAILABLE', 'Required input, baseline history or source is missing. The affected score is suppressed; no neutral placeholder is used.'],
      ['SIMULATED', 'Deterministic synthetic fixture in an isolated database for software demonstration only. Never mixed with live data or shown as market evidence.'],
      ['SCHEDULED', 'Official future calendar events (FOMC, BEA). Context only; not in any score.'],
      ['EXCLUDED', 'Factor considered but given zero weight because no verified free permitted source exists.'],
    ];
    const card8 = methodCard(8, 'Provenance & status labels',
      h('div', { class: 'legend-list' }, labels.map(([lab, desc]) => h('div', { class: 'legend-row' }, badge(lab), h('span', null, desc))))
    );

    // 9. Configs & reproducibility
    const configRows = (d.models || []).map((m) => h('div', { class: 'config-row' },
      h('div', null,
        h('b', null, m.display_name),
        h('div', { class: 'model-sub' }, m.config_id + ' · model ' + m.model_id + ' v' + m.model_version),
        h('div', { class: 'hash', title: 'Config SHA-256' }, m.config.config_sha256 || '—')
      ),
      h('div', { style: { display: 'flex', gap: '5px', flexWrap: 'wrap' } },
        h('a', { class: 'btn btn-ghost btn-sm', href: '/configs/' + encodeURIComponent(m.config.source_file), target: '_blank', rel: 'noopener' }, 'View JSON ↗'),
        badge(m.latest ? ((m.latest.display && m.latest.display.display_status) || 'UNAVAILABLE') : 'UNAVAILABLE')
      )
    ));
    const card9 = methodCard(9, 'Versioned configs & reproducibility',
      h('p', null, `All weights, direction signs, subfeature definitions, scale floors, baseline size, quality limits and smoothing constants are versioned in JSON configs and hashed (SHA-256). Every number shown by the UI is computed by the backend from stored raw cycles; the browser never invents or adjusts values.`),
      h('div', { class: 'config-list' }, configRows.length ? configRows : h('p', { class: 'empty-inline' }, 'No configs loaded.')),
      h('div', { class: 'docs-links' },
        h('a', { class: 'inline-link', href: '/api/meta', target: '_blank', rel: 'noopener' }, 'Status metadata JSON ↗'),
        h('a', { class: 'inline-link', href: '/api/config', target: '_blank', rel: 'noopener' }, 'Public config JSON ↗'),
        h('a', { class: 'inline-link', href: '/api/sources', target: '_blank', rel: 'noopener' }, 'Sources JSON ↗'),
        h('a', { class: 'inline-link', href: '/api/export?dataset=history&format=json', download: '' }, 'Full history export ↓'),
        h('a', { class: 'inline-link', href: '/api/export?dataset=evidence&format=json', download: '' }, 'Evidence export ↓')
      ),
      h('p', { class: 'evidence-foot-note' }, `Current run: ${d.simulated ? 'SIMULATED (isolated synthetic database)' : 'LIVE (real free sources only)'} · schema ${d.schema_version} · config hashes shown in full above. Step 0A is a feasibility prototype, not GSI v1.0 approval.`)
    );

    setChildren(gridHost, card1, card2, card3, card4, card5, card6, card7, card8, card9);
    renderSourcesCard();
    renderLimitationsCard();
  }

  function updateFooterMeta() {
    const d = state.dashboard;
    const host = $('#footerMeta');
    const foot = $('#footerDisclaimer');
    if (!host || !d) return;
    const hashes = (d.models || []).map((m) => m.model_id + ' v' + m.model_version + ' [' + String(m.config.config_sha256 || '').slice(0, 12) + '…]').join(' · ');
    host.textContent = `Schema ${d.schema_version} · generated ${fmtUtcDateTime(d.generated_at)} · provenance ${d.data_provenance} · ${hashes || 'no configs'}. Source is available in local files; no paid feeds, broker connections or external scripts are used by this page.`;
    if (foot) {
      foot.textContent = (d.disclaimers && d.disclaimers.research_only)
        || 'Research prototype only. Not GSI v1.0, not a probability, not investment advice. No broker connection, no order execution, no paid data.';
    }
  }

  // ===================================================================
  // Selection, rendering orchestration, refresh
  // ===================================================================
  function setSelectedModel(configId) {
    const d = state.dashboard;
    if (!d || !modelByConfigId(d, configId)) return;
    state.selectedModel = configId;
    renderModelCompare();
    renderFactors();
    const m = modelByConfigId(d, configId);
    if (m) setToast('Factor breakdown now showing ' + m.display_name);
  }

  function renderAll() {
    const d = state.dashboard;
    if (!d) return;
    applyMode();
    renderOverviewMeta();
    renderAlerts();
    renderHero();
    renderModelCompare();
    renderQualityCard();
    renderFactors();
    renderKpiStrip();
    renderContext();
    renderHistoryFilterOptions();
    renderHistory();
    renderChartMeta();
    drawChart();
    renderEvidence();
    renderMethodology();
    updateFooterMeta();
    updateExportLinks();
  }

  function renderInitialFailure(msg) {
    const hero = $('#heroScore');
    if (hero) setChildren(hero, h('div', { class: 'loading-block' }, 'Could not load dashboard data. ' + msg));
    const mc = $('#modelCompare');
    if (mc) setChildren(mc, h('div', { class: 'loading-block' }, 'Model comparison unavailable.'));
    const qc = $('#qualityCard');
    if (qc) setChildren(qc, h('div', { class: 'loading-block' }, 'No data.'));
    const pill = $('#modePill'); const pt = $('#modePillText');
    if (pill) pill.className = 'mode-pill mode-loading';
    if (pt) pt.textContent = 'DISCONNECTED';
  }

  async function refreshAll(manual) {
    if (state.loading) return;
    state.loading = true;
    setRefreshSpin(true);
    try {
      const results = await Promise.allSettled([
        getJSON('/api/dashboard'),
        getJSON('/api/evidence'),
      ]);
      const [dr, er] = results;
      if (dr.status === 'fulfilled') {
        const d = dr.value;
        state.dashboard = d;
        if (!state.selectedModel || !modelByConfigId(d, state.selectedModel)) {
          const comp = compositeModel(d);
          state.selectedModel = comp ? comp.config_id : ((d.models && d.models[0]) ? d.models[0].config_id : null);
        }
        hideGlobalError();
      } else {
        const msg = dr.reason && dr.reason.message ? dr.reason.message : String(dr.reason);
        showGlobalError('Could not load dashboard data: ' + msg);
        if (!state.dashboard) renderInitialFailure(msg);
      }
      if (er.status === 'fulfilled') {
        state.evidence = er.value;
        state.evidenceError = null;
      } else {
        state.evidence = null;
        state.evidenceError = er.reason && er.reason.message ? er.reason.message : String(er.reason);
      }
      state.lastRefreshAt = Date.now();
      if (state.dashboard) renderAll();
      await loadHistory();
      if (manual) await loadArchiveDates();
    } finally {
      state.loading = false;
      setRefreshSpin(false);
      updateClockAndFreshness();
    }
  }

  async function refreshContext() {
    const btn = $('#refreshContextBtn');
    if (btn && btn.disabled) return;
    if (btn) { btn.disabled = true; btn.classList.add('loading'); }
    try {
      // Browser GET endpoints are strictly read-only: reload the cached
      // context via the normal read path. Refreshing source caches is a
      // local write-path task (CLI/collector/export), never a GET side effect.
      await refreshAll(false);
      setToast('Reloaded cached context (browser reads are read-only; local CLI/collector refreshes source caches).');
    } catch (err) {
      setToast('Context reload failed: ' + (err && err.message ? err.message : String(err)), true);
    } finally {
      if (btn) { btn.disabled = false; btn.classList.remove('loading'); }
    }
  }

  // ===================================================================
  // Chart pointer interaction, nav scroll spy, events & init
  // ===================================================================
  function chartPointerPosition(e) {
    const wrap = $('#chartWrap');
    if (!wrap) return null;
    const rect = wrap.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top, wrap };
  }
  function chartPlotContains(layout, x, y) {
    return !!layout && x >= layout.left && x <= layout.left + layout.plotW
      && y >= layout.gsiTop && y <= layout.goldBottom;
  }
  function chartPointerMove(e) {
    const pos = chartPointerPosition(e);
    const layout = state.chart.layout;
    if (!pos || !layout) return;
    if (state.chart.drag) {
      state.chart.drag.x1 = clamp(pos.x, layout.left, layout.left + layout.plotW);
      state.chart.drag.moved = Math.abs(state.chart.drag.x1 - state.chart.drag.x0) > 3;
      const tip = $('#chartTooltip');
      if (tip) tip.classList.add('hidden');
      drawChart();
      return;
    }
    if (!chartPlotContains(layout, pos.x, pos.y)) {
      if (state.chart.hoverT != null) setChartHover(null);
      return;
    }
    const t = layout.dom.min + ((pos.x - layout.left) / layout.plotW) * (layout.dom.max - layout.dom.min);
    const near = nearestCandidate(layout.times, t);
    if (near == null) { if (state.chart.hoverT != null) setChartHover(null); return; }
    if (state.chart.hoverT !== near || Math.abs((state.chart.pointerY || 0) - pos.y) > 40) {
      setChartHover(near, pos.y);
    }
  }
  function chartPointerDown(e) {
    const layout = state.chart.layout;
    const wrap = $('#chartWrap');
    if (!layout || !wrap || e.button !== 0) return;
    const rect = wrap.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    if (!chartPlotContains(layout, x, y)) return;
    e.preventDefault();
    state.chart.hoverT = null;
    const tip = $('#chartTooltip');
    if (tip) tip.classList.add('hidden');
    const x0 = clamp(x, layout.left, layout.left + layout.plotW);
    state.chart.drag = { pointerId: e.pointerId, x0, x1: x0, moved: false };
    wrap.classList.add('dragging');
    try { wrap.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    drawChart();
  }
  function resetChartZoom() {
    const base = state.chartZoom && state.chartZoom.baseRange ? state.chartZoom.baseRange : 'all';
    state.chartZoom = null;
    state.chartRange = base === 'custom' ? 'all' : base;
    state.chart.hoverT = null;
    renderChartMeta();
    drawChart();
  }
  function chartPointerUp(e) {
    const wrap = $('#chartWrap');
    const drag = state.chart.drag;
    if (!drag) return;
    state.chart.drag = null;
    if (wrap) {
      wrap.classList.remove('dragging');
      try { wrap.releasePointerCapture(drag.pointerId); } catch (err) { /* ignore */ }
    }
    const layout = state.chart.layout;
    if (drag.moved && drag.x1 != null && layout && Math.abs(drag.x1 - drag.x0) >= 8) {
      const span = layout.dom.max - layout.dom.min;
      const xa = Math.min(drag.x0, drag.x1);
      const xb = Math.max(drag.x0, drag.x1);
      const t0 = layout.dom.min + ((xa - layout.left) / layout.plotW) * span;
      const t1 = layout.dom.min + ((xb - layout.left) / layout.plotW) * span;
      if (t1 - t0 >= 1000) {
        const baseRange = state.chartZoom && state.chartZoom.baseRange
          ? state.chartZoom.baseRange
          : (state.chartRange === 'custom' ? 'all' : state.chartRange);
        state.chartZoom = {
          min: Math.max(layout.dom.min, t0),
          max: Math.min(layout.dom.max, t1),
          baseRange,
        };
        state.chartRange = 'custom';
        state.chart.hoverT = null;
        renderChartMeta();
        drawChart();
        return;
      }
    }
    drawChart();
    const newLayout = state.chart.layout;
    if (newLayout && wrap) {
      const rect = wrap.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (chartPlotContains(newLayout, x, y) && newLayout.times.length) {
        const t = newLayout.dom.min + ((x - newLayout.left) / newLayout.plotW) * (newLayout.dom.max - newLayout.dom.min);
        const near = nearestCandidate(newLayout.times, t);
        if (near != null) setChartHover(near, y);
      }
    }
  }
  function chartPointerCancel() {
    const wrap = $('#chartWrap');
    const drag = state.chart.drag;
    if (!drag) return;
    state.chart.drag = null;
    if (wrap) {
      wrap.classList.remove('dragging');
      try { wrap.releasePointerCapture(drag.pointerId); } catch (err) { /* ignore */ }
    }
    drawChart();
  }
  function chartPointerLeave() {
    if (state.chart.drag) return;
    if (state.chart.hoverT != null) setChartHover(null);
  }
  function chartDoubleClick(e) {
    if (!state.chartZoom) return;
    e.preventDefault();
    resetChartZoom();
  }

  let scrollSpyRaf = null;
  function updateNavActive() {
    scrollSpyRaf = null;
    const links = $$('.section-nav .nav-link');
    if (!links.length) return;
    const topOffset = ($('#sectionNav') ? $('#sectionNav').getBoundingClientRect().bottom : 110) + 32;
    let currentId = links[0].dataset.nav;
    for (const link of links) {
      const id = link.dataset.nav;
      const sec = document.getElementById(id);
      if (!sec) continue;
      if (sec.getBoundingClientRect().top <= topOffset) currentId = id;
    }
    // near bottom: last section
    if ((window.innerHeight + window.scrollY) >= document.documentElement.scrollHeight - 4) {
      currentId = links[links.length - 1].dataset.nav;
    }
    for (const link of links) {
      const on = link.dataset.nav === currentId;
      link.classList.toggle('active', on);
      if (on) link.setAttribute('aria-current', 'true'); else link.removeAttribute('aria-current');
    }
  }
  function onScroll() {
    if (scrollSpyRaf != null) return;
    scrollSpyRaf = window.requestAnimationFrame(updateNavActive);
  }

  function bindEvents() {
    document.addEventListener('click', (e) => {
      // close export menu on outside click
      const menu = $('#exportMenu');
      if (menu && menu.open && !menu.contains(e.target)) menu.open = false;
      const el = e.target.closest ? e.target.closest('[data-action]') : null;
      if (!el) return;
      const action = el.dataset.action;
      if (action === 'refresh') {
        e.preventDefault();
        if (menu) menu.open = false;
        refreshAll(true);
      } else if (action === 'select-model') {
        e.preventDefault();
        setSelectedModel(el.dataset.config);
      } else if (action === 'toggle-raw') {
        e.preventDefault();
        state.showRaw = el.dataset.raw === 'true';
        renderChartMeta();
        drawChart();
      } else if (action === 'range') {
        e.preventDefault();
        state.chartRange = el.dataset.range || 'all';
        state.chartZoom = null;
        state.chart.hoverT = null;
        renderChartMeta();
        drawChart();
      } else if (action === 'reset-zoom') {
        e.preventDefault();
        resetChartZoom();
      } else if (action === 'page') {
        e.preventDefault();
        const q = state.historyQuery;
        const hdata = state.history;
        const maxPage = hdata ? (hdata.total_pages || 1) : 1;
        if (el.dataset.page === 'prev') q.page = Math.max(1, (q.page || 1) - 1);
        else q.page = Math.min(maxPage, (q.page || 1) + 1);
        loadHistory();
      } else if (action === 'inspect') {
        e.preventDefault();
        openSnapshot(el.dataset.cycleId, el.dataset.configId, el);
      } else if (action === 'close-drawer') {
        e.preventDefault();
        closeDrawer();
      } else if (action === 'refresh-context') {
        e.preventDefault();
        refreshContext();
      } else if (action === 'archive-today') {
        e.preventDefault();
        if (state.archiveDates) selectArchiveDate(state.archiveDates.today_utc);
      } else if (action === 'archive-yesterday') {
        e.preventDefault();
        if (state.archiveDates) selectArchiveDate(state.archiveDates.yesterday_utc);
      } else if (action === 'archive-inspect') {
        e.preventDefault();
        loadArchiveFactors(el.dataset.configId, el.dataset.cycleId);
      } else if (action === 'archive-compare') {
        e.preventDefault();
        runArchiveCompare();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (state.drawerOpen) { e.preventDefault(); closeDrawer(); return; }
        const menu = $('#exportMenu');
        if (menu && menu.open) { menu.open = false; const sum = menu.querySelector('summary'); if (sum) sum.focus(); }
        return;
      }
      if (e.key === 'Tab' && state.drawerOpen) {
        const panel = $('#drawer');
        if (!panel) return;
        const focusables = $$('a[href], button:not([disabled]), select, input, textarea, [tabindex]:not([tabindex="-1"])', panel)
          .filter((n) => n.offsetParent !== null || n === document.activeElement);
        if (!focusables.length) return;
        const first = focusables[0]; const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        return;
      }
      if (e.key === 'Enter' || e.key === ' ') {
        const el = e.target && e.target.closest ? e.target.closest('[data-action]') : null;
        if (!el) return;
        const tag = el.tagName;
        if (tag === 'BUTTON' || tag === 'A' || tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'SUMMARY') return;
        e.preventDefault();
        el.click();
      }
    });

    // Secondary nav: selection highlight immediate; scroll spy refines
    for (const link of $$('.section-nav .nav-link')) {
      link.addEventListener('click', () => {
        for (const l of $$('.section-nav .nav-link')) l.classList.toggle('active', l === link);
      });
    }

    // Export menu links close the menu after selecting
    const exportMenu = $('#exportMenu');
    if (exportMenu) {
      exportMenu.addEventListener('click', (e) => {
        const a = e.target.closest ? e.target.closest('a') : null;
        if (a) window.setTimeout(() => { exportMenu.open = false; }, 30);
      });
    }

    // History filters
    const onFilter = () => {
      const q = state.historyQuery;
      const m = $('#filterModel'); const st = $('#filterStatus'); const se = $('#filterSession'); const ps = $('#filterPageSize');
      if (m) q.model = m.value || 'all';
      if (st) q.status = st.value || 'all';
      if (se) q.session = se.value || 'all';
      if (ps) q.page_size = Number(ps.value) || 25;
      q.page = 1;
      updateExportLinks();
      loadHistory();
    };
    for (const id of ['#filterModel', '#filterStatus', '#filterSession', '#filterPageSize']) {
      const el = $(id);
      if (el) el.addEventListener('change', onFilter);
    }

    // Historical archive controls (read-only API reads only)
    const archDate = $('#archiveDateSelect');
    if (archDate) archDate.addEventListener('change', () => selectArchiveDate(archDate.value));
    const archModel = $('#archiveModelSelect');
    if (archModel) archModel.addEventListener('change', () => {
      state.archiveModel = archModel.value;
      const day = state.archiveDay;
      const snaps = ((day && day.snapshots) || []).filter((s) => s.config_id === state.archiveModel);
      const chosen = snaps.slice().reverse().find((s) => s.evaluated) || snaps[snaps.length - 1] || null;
      state.archiveCycle = chosen ? chosen.cycle_id : null;
      state.archiveFactors = null;
      state.archiveFactorsKey = null;
      renderArchiveReadings();
      renderArchiveFactors();
      if (state.archiveCycle != null) loadArchiveFactors(state.archiveModel, state.archiveCycle);
    });
    const archObs = $('#archiveObservationSelect');
    if (archObs) archObs.addEventListener('change', () => {
      const parts = String(archObs.value || '').split('|');
      if (parts.length === 2 && parts[0] && parts[1]) loadArchiveFactors(parts[0], parts[1]);
    });
    const cmpA = $('#archiveCompareA');
    if (cmpA) cmpA.addEventListener('change', () => { state.archiveCompareDateA = cmpA.value; populateArchiveCompareModels('A'); });
    const cmpB = $('#archiveCompareB');
    if (cmpB) cmpB.addEventListener('change', () => { state.archiveCompareDateB = cmpB.value; populateArchiveCompareModels('B'); });

    // Chart pointer
    const wrap = $('#chartWrap');
    if (wrap) {
      wrap.addEventListener('pointerdown', chartPointerDown);
      wrap.addEventListener('pointermove', chartPointerMove);
      wrap.addEventListener('pointerup', chartPointerUp);
      wrap.addEventListener('pointercancel', chartPointerCancel);
      wrap.addEventListener('pointerleave', chartPointerLeave);
      wrap.addEventListener('dblclick', chartDoubleClick);
    }

    // Resize
    let resizeRaf = null;
    const redraw = () => {
      if (resizeRaf != null) return;
      resizeRaf = window.requestAnimationFrame(() => {
        resizeRaf = null;
        redrawGauge();
        drawChart();
        drawArchiveChart();
        if (state.chart.hoverT != null) setChartHover(state.chart.hoverT, state.chart.pointerY);
      });
    };
    window.addEventListener('resize', redraw);
    if (window.ResizeObserver) {
      try {
        const ro = new ResizeObserver(redraw);
        const cw = $('#chartWrap'); if (cw) ro.observe(cw);
        const gw = $('.gauge-wrap'); if (gw) ro.observe(gw);
      } catch (e) { /* ignore */ }
    }

    // Scroll spy
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);

    // Visibility-aware auto-refresh
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && Date.now() - (state.lastRefreshAt || 0) > 30000 && !state.loading && !state.drawerOpen) {
        refreshAll(false);
      }
    });
    window.setInterval(() => {
      updateClockAndFreshness();
    }, 1000);
    window.setInterval(() => {
      if (document.hidden || state.drawerOpen || state.loading) return;
      refreshAll(false);
    }, 30000);
  }

  function init() {
    bindEvents();
    // Set UTC clock immediately; freshness appears after first payload.
    const clock = $('#utcClock');
    if (clock) clock.textContent = fmtUtcTime(Date.now());
    refreshAll(false);
    loadArchiveDates();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
