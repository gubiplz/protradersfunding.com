/* PTF terminal (Trade tab): KLineChart chart, book, trades, order ticket and
   position tables. Market data from terminal-feed.js (straight from exchanges),
   account and orders from /api/terminal/*. Sign-in uses the MT5 credentials of each account. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const $$ = (sel, el) => [...(el || document).querySelectorAll(sel)];
  const root = $('terminal');
  const F = window.PTFeed;
  const MKTS = JSON.parse($('tMarkets').textContent);
  const BY = Object.fromEntries(MKTS.map((m) => [m.sym, m]));
  const BY_COIN = Object.fromEntries(MKTS.map((m) => [m.hl, m]));
  const CLS = { crypto: 'Crypto', metal: 'Metals', energy: 'Energy', index: 'Indices', fx: 'Forex' };

  /* ---------- browser storage (may be blocked) ---------- */
  const ls = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
    del(k) { try { localStorage.removeItem(k); } catch (e) {} },
    json(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } },
  };

  /* ---------- formatting ---------- */
  const NF = {};
  const nf = (d) => NF[d] || (NF[d] = new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
  const ok = (v) => v != null && isFinite(v);
  const fx = (v, d) => (ok(v) ? nf(d).format(v) : '—');
  const usd = (v, d = 2) => (ok(v) ? (v < 0 ? '-$' : '$') + nf(d).format(Math.abs(v)) : '—');
  const sUsd = (v) => (ok(v) ? (v > 0 ? '+' : v < 0 ? '-' : '') + '$' + nf(2).format(Math.abs(v)) : '—');
  const big = (v) => (!ok(v) ? '—' : v >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : v >= 1e9 ? '$' + (v / 1e9).toFixed(2) + 'B' : v >= 1e6 ? '$' + (v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? '$' + (v / 1e3).toFixed(1) + 'K' : '$' + v.toFixed(0));
  const pct = (v) => (ok(v) ? (v > 0 ? '+' : '') + v.toFixed(2) + '%' : '—');
  const px = (m, v) => fx(v, m.px_dec);
  const qtyF = (m, v) => fx(v, Math.min(Math.max(m.qty_dec, 0), 6));
  // Lots as in MT5 (1 lot = m.contract units); fractions below 0.01 lot with 4 decimals.
  const lotsF = (v) => fx(v, v > 0 && v < 0.01 ? 4 : 2);
  const lotsOf = (m, q) => lotsF(q / m.contract) + ' lots';
  const sizeCell = (m, q) => `${lotsOf(m, q)} <span class="sub">${qtyF(m, q)} ${esc(m.base)}</span>`;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'dn' : '');
  // Number from a field: thousands commas and spaces don't break it ("65,000" → 65000, not NaN).
  const numOf = (v) => { const n = +String(v == null ? '' : v).replace(/[,\s]/g, ''); return isFinite(n) && n > 0 ? n : 0; };
  // Tabs: .on class and aria-selected together (screen readers know which is selected).
  const tabOn = (list, pred) => list.forEach((b) => {
    const on = !!pred(b);
    b.classList.toggle('on', on);
    if (b.getAttribute('role') === 'tab') b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  /* Time zone for the chart, clock and tables: '' = Auto (the browser's own zone, so it follows
     where the trader is); any other value is an IANA zone picked under the clock. */
  let TZ = ls.get('pf_term_tz', '');
  try { if (TZ) new Intl.DateTimeFormat('en-GB', { timeZone: TZ }); } catch (e) { TZ = ''; }
  const tzOf = () => TZ || Intl.DateTimeFormat().resolvedOptions().timeZone;
  const tzo = (o) => Object.assign({ timeZone: tzOf() }, o);
  const tm = (iso) => { if (!iso) return '—'; const d = new Date(iso); return d.toLocaleDateString('en-GB', tzo({ day: '2-digit', month: 'short' })) + ' ' + d.toLocaleTimeString('en-GB', tzo({ hour12: false })); };
  const notional = (m, q, p) => (m.quote_inverse ? q : q * p);
  const qtyFromUsd = (m, u, p) => (m.quote_inverse ? u : p ? u / p : 0);
  const pnlOf = (m, side, q, entry, p) => { const r = side === 'buy' ? p - entry : entry - p; return m.quote_inverse ? (p ? (q * r) / p : 0) : q * r; };

  /* ---------- market icons ---------- */
  const FLAG = (c) => `<img src="/static/img/markets/flag-${c}.svg" alt="">`;
  const HUE = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
  function mIcon(m, sm) {
    const k = m.icon || '';
    const c = 'mi' + (sm ? ' sm' : '');
    if (['btc', 'eth', 'ltc', 'sol', 'xrp'].includes(k)) return `<span class="${c}"><img src="/static/img/markets/coin-${k}.svg" alt=""></span>`;
    if (k.includes('-')) { const [a, b] = k.split('-'); return `<span class="${c} pair">${FLAG(a)}${FLAG(b)}</span>`; }
    if (['us', 'jp', 'de', 'gb', 'eu', 'au'].includes(k)) return `<span class="${c}">${FLAG(k)}</span>`;
    const metal = { xau: ['#f3d27a', '#b9862b', 'Au'], xag: ['#eef1f6', '#8d97a6', 'Ag'], xpt: ['#e4e9ef', '#6f7b8d', 'Pt'] }[k];
    if (metal) return `<span class="${c}" style="background:linear-gradient(135deg,${metal[0]},${metal[1]});color:#1b1406">${metal[2]}</span>`;
    if (k === 'oil') return `<span class="${c}" style="background:#1e2a3d"><svg viewBox="0 0 24 24" style="width:60%;height:60%;stroke:none;fill:#e6b450"><path d="M12 3c3 4 6 7.5 6 11a6 6 0 0 1-12 0c0-3.5 3-7 6-11z"/></svg></span>`;
    if (k === 'gas') return `<span class="${c}" style="background:#1e2a3d"><svg viewBox="0 0 24 24" style="width:62%;height:62%;stroke:none;fill:#5aa9ff"><path d="M12 2c1 3 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3.5 2-4.5 0 2 1 3 2 3 0-3-1-5 1-8.5z"/></svg></span>`;
    return `<span class="${c}" style="background:hsl(${HUE(m.sym)} 45% 38%)">${esc(m.base.slice(0, sm ? 1 : 2))}</span>`;
  }

  /* ---------- state ---------- */
  const startSym = BY[root.dataset.symbol] ? root.dataset.symbol : 'BTCUSD';
  const S = {
    sym: startSym, m: BY[startSym], venue: 'hyperliquid',
    interval: ls.get('pf_term_int', '15m'), ctype: ls.get('pf_term_ctype', 'candle_solid'),
    book: { bids: [], asks: [] }, trades: [], tk: {}, mids: {}, ctx: {},
    // Size field unit: lots (default, as in MT5), USD or the base unit (BTC, oz…).
    side: 'buy', kind: 'market', unit: ['lots', 'usd', 'base'].includes(ls.get('pf_term_unit2', 'lots')) ? ls.get('pf_term_unit2', 'lots') : 'lots', slip: +ls.get('pf_term_slip', '1'),
    watch: ls.json('pf_term_watch', ['BTCUSD', 'ETHUSD', 'XAUUSD']),
    token: null,    // session of the MT5 account in view; every saved account has its own
    logins: [],     // [{ token, id, login }], saved in this browser
    closing: new Set(),      // positions leaving the screen while the server confirms
    justClosed: new Set(),   // trades whose chart marker draws itself in
    ordDrag: null,           // pending order being dragged on the chart: { id, v }
    alerts: [],
    imp: false,     // admin view opened from the panel: read-only, never saved
    accounts: [], accId: +ls.get('pf_term_acc', '0') || null, st: null, ptab: 'positions',
    // Slippage hidden by default (it's in Columns): with it the table didn't fit under the chart even at 1440 px.
    cols: ls.json('pf_term_cols3', { value: true, slippage: false, lev: true, margin: true, tpsl: true }),
    fsyms: new Set(ls.json('pf_term_fsyms', [])),   // market filter of the lists (empty = all)
    sort: ls.json('pf_term_sort', {}),              // per list tab: { h: column label, dir: 'asc' | 'desc' }
    showTrades: ls.get('pf_term_trades', '1') === '1',     // trade history on the chart ("Trades" button)
    weekend: false, srvOff: 2, fee: 0.009, wclose: {}, group: null, top: [0, 0], bookUnit: 'base', tickMode: ls.get('pf_term_tick', 'trending'),
  };
  if (!F.venuesFor(S.m).includes(S.venue)) S.venue = 'hyperliquid';
  // Leverage isn't selectable: fixed per market (the server calculates with it anyway).
  const lev = () => S.m.max_lev;

  /* ---------- toasts and dialogs ---------- */
  function toast(title, msg, bad) {
    const el = document.createElement('div');
    el.className = 't-toast' + (bad ? ' bad' : '');
    el.innerHTML = `<b>${esc(title)}</b>${msg ? `<span>${esc(msg)}</span>` : ''}`;
    $('tToasts').appendChild(el);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 220); }, bad ? 6500 : 4200);
  }
  let modalOpen = null;
  function openModal(id) { closeModal(); modalOpen = $(id); modalOpen.hidden = false; const f = modalOpen.querySelector('input:not([type=hidden]),button.t-btn,a.t-btn'); if (f && window.innerWidth > 980) setTimeout(() => f.focus(), 30); }
  function closeModal() { if (modalOpen) { const md = modalOpen; md.hidden = true; modalOpen = null; if (md.onclose) md.onclose(); } }
  $$('.t-modal').forEach((md) => md.addEventListener('click', (e) => { if (e.target === md || e.target.closest('[data-close]')) closeModal(); }));
  function confirmBox(title, html, okLabel, cls) {
    return new Promise((res) => {
      $('tConfirmH').textContent = title;
      $('tConfirmBody').innerHTML = html;
      const b = $('tConfirmOk');
      b.textContent = okLabel || 'Confirm';
      b.className = 't-btn' + (cls ? ' ' + cls : '');
      openModal('tConfirm');
      const done = (v) => { b.onclick = null; obs.disconnect(); res(v); };
      b.onclick = () => { closeModal(); done(true); };
      const obs = new MutationObserver(() => { if ($('tConfirm').hidden) done(false); });
      obs.observe($('tConfirm'), { attributes: true, attributeFilter: ['hidden'] });
    });
  }

  /* ---------- dropdown menu ---------- */
  /* The menu is `fixed` to the screen: sideways-scrolling bars (chart tools,
     market bar, table tabs) would otherwise clip it or become scrollable
     themselves. Scrolling the page closes the menu. */
  function placeMenu(btn, menu) {
    const r = btn.getBoundingClientRect();
    const up = !!menu.closest('.t-dd.up');
    Object.assign(menu.style, { position: 'fixed', right: 'auto', left: '0px', top: up ? 'auto' : r.bottom + 4 + 'px', bottom: up ? innerHeight - r.top + 6 + 'px' : 'auto' });
    const w = menu.offsetWidth;
    menu.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px';
    if (up) return;
    // Too little room below the button (e.g. table tabs at the bottom edge) — menu opens up.
    const pod = innerHeight - r.bottom - 12, nad = r.top - 12;
    menu.style.maxHeight = '';
    const h = menu.offsetHeight;
    if (h > pod && nad > pod) {
      menu.style.maxHeight = nad + 'px';
      menu.style.top = Math.max(8, r.top - Math.min(h, nad) - 4) + 'px';
    } else menu.style.maxHeight = Math.max(120, pod) + 'px';
  }
  const closeMenus = () => $$('.t-menu').forEach((x) => (x.hidden = true));
  function dropdown(btn, menu, fill) {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const was = !menu.hidden;
      closeMenus();
      if (!was) { if (fill) fill(menu); menu.hidden = false; placeMenu(btn, menu); }
    });
  }
  document.addEventListener('click', (e) => { if (!e.target.closest('.t-menu')) closeMenus(); });
  window.addEventListener('scroll', closeMenus, { passive: true });
  window.addEventListener('resize', closeMenus);

  /* ---------- API ---------- */
  async function api(path, opts) {
    const h = { 'Content-Type': 'application/json' };
    const tok = S.token;
    if (tok) h.Authorization = 'Bearer ' + tok;
    let r;
    try { r = await fetch(path, { ...(opts || {}), headers: h }); } catch (e) { throw new Error('Network error. Check your connection.'); }
    let d = null;
    try { d = await r.json(); } catch (e) {}
    if (r.status === 401 && tok) { dropLogin(tok); throw new Error((d && d.detail) || 'Session expired. Connect again.'); }
    if (!r.ok) {
      const det = d && d.detail;
      throw new Error(Array.isArray(det) ? det.map((x) => x.msg).join('; ') : det || 'Error ' + r.status);
    }
    return d;
  }

  /* =====================================================================
     CHART
     ===================================================================== */
  const INT_LBL = { '1m': '1', '3m': '3', '5m': '5', '15m': '15', '30m': '30', '1h': '60', '4h': '240', '1d': '1D', '1w': '1W' };
  const PERIOD = { '1m': ['minute', 1], '3m': ['minute', 3], '5m': ['minute', 5], '15m': ['minute', 15], '30m': ['minute', 30], '1h': ['hour', 1], '4h': ['hour', 4], '1d': ['day', 1], '1w': ['week', 1] };
  let chart = null, barCb = null, histLimit = 500, lastBar = null;
  // Chart source in the tooltip title: thin markets draw from the server's spot feed.
  const venueLbl = () => (S.m && S.m.sampled ? 'Spot feed' : F.VENUES[S.venue].label);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  // Narrow screen: OHLC and indicator legend only under the crosshair (chart touch) —
  // a fixed one hid a quarter of the candles and the high label.
  const narrow = matchMedia('(max-width:980px)');

  /* ---------- chart settings (right click → Settings…, as in TradingView) ----------
     Only what the trader changed is saved (pf_term_chart). An empty colour follows the
     theme, so dark / light keeps working under the trader's own colours. Chart type, time
     zone and "Trades" keep their own keys (the toolbar buttons edit the same values). */
  const CS_KEY = 'pf_term_chart';
  const CS_DEF = {
    body: true, upBody: '', dnBody: '', border: true, upBorder: '', dnBorder: '', wick: true, upWick: '', dnWick: '',
    prevClose: false, prec: 'auto',
    stTitle: true, stOhlc: true, stChg: true, stVol: true, stInd: true, stRule: 'auto',
    axPos: 'right', axRev: false, axMode: 'normal', axSize: '12', lastLine: true, lastLabel: true, hiLo: true,
    cross: true, crossStyle: 'dashed', crossColor: '',
    bgType: 'solid', bg: '', bg2: '', gridV: true, gridH: true, gridStyle: 'dashed', gridColor: '', lineColor: '', textColor: '', wm: false,
    trPos: true, trOrd: true, trTpsl: true, trAlerts: true, trBuy: '', trSell: '',
  };
  // Theme colour behind each colour field (what "Theme" shows and resolves to).
  const CS_THEME = {
    upBody: '--up', dnBody: '--dn', upBorder: '--up', dnBorder: '--dn', upWick: '--up', dnWick: '--dn', crossColor: '--muted',
    bg: '--bg', bg2: '--bg', gridColor: '--line', lineColor: '--line', textColor: '--muted', trBuy: '--up', trSell: '--dn',
  };
  const csLoad = () => { const o = ls.json(CS_KEY, {}), r = {}; Object.keys(CS_DEF).forEach((k) => { if (o[k] !== undefined && typeof o[k] === typeof CS_DEF[k]) r[k] = o[k]; }); return r; };
  let CS = csLoad();
  const csv = (k) => (CS[k] !== undefined ? CS[k] : CS_DEF[k]);
  const csc = (k) => csv(k) || css(CS_THEME[k]);                // resolved colour
  const LSTYLE = { solid: { style: 'solid', dashedValue: [2, 2] }, dashed: { style: 'dashed', dashedValue: [4, 3] }, dotted: { style: 'dashed', dashedValue: [1, 3] } };
  const lstyle = (k) => LSTYLE[csv(k)] || LSTYLE.dashed;
  // "#rrggbb" + alpha suffix; other formats (rgba from the colour picker) pass as they are.
  const hexA = (c, a) => (/^#[0-9a-f]{6}$/i.test(c) ? c + a : c);
  const precOf = () => (csv('prec') === 'auto' ? S.m.px_dec : +csv('prec'));

  function chartStyles() {
    const up = csc('upBody'), dn = csc('dnBody'), line = csc('gridColor'), axLine = csc('lineColor'), muted = css('--muted'), tick = csc('textColor'),
      txt = css('--txt'), panel = css('--panel3'), acc = css('--acc'), cross = csc('crossColor'), NONE = 'rgba(0,0,0,0)';
    const rule = { always: 'always', follow_cross: 'follow_cross', none: 'none' }[csv('stRule')] || (narrow.matches ? 'follow_cross' : 'always');
    // Body off = hollow; border off = same colour as the body (as in TradingView).
    const upB = csv('body') ? up : NONE, dnB = csv('body') ? dn : NONE;
    const upBr = csv('border') ? csc('upBorder') : up, dnBr = csv('border') ? csc('dnBorder') : dn;
    const upW = csv('wick') ? csc('upWick') : NONE, dnW = csv('wick') ? csc('dnWick') : NONE;
    const legend = [];
    if (csv('stOhlc')) legend.push({ title: 'O ', value: '{open}' }, { title: 'H ', value: '{high}' }, { title: 'L ', value: '{low}' }, { title: 'C ', value: '{close}' });
    if (csv('stChg')) legend.push({ title: 'Chg ', value: '{change}' });
    if (csv('stVol')) legend.push({ title: 'Vol ', value: '{volume}' });
    const xs = csv('lastLine'), cmp = csv('prevClose') ? 'previous_close' : 'current_open', axSize = +csv('axSize') || 12;
    return {
      grid: { horizontal: { show: csv('gridH'), color: line, size: 1, ...lstyle('gridStyle') }, vertical: { show: csv('gridV'), color: line, size: 1, ...lstyle('gridStyle') } },
      candle: {
        type: S.ctype,
        bar: { compareRule: cmp, upColor: upB, downColor: dnB, noChangeColor: muted, upBorderColor: upBr, downBorderColor: dnBr, noChangeBorderColor: muted, upWickColor: upW, downWickColor: dnW, noChangeWickColor: muted },
        area: { lineColor: acc, backgroundColor: [{ offset: 0, color: acc + '33' }, { offset: 1, color: acc + '00' }] },
        priceMark: {
          high: { show: csv('hiLo'), color: muted }, low: { show: csv('hiLo'), color: muted },
          last: { show: xs || csv('lastLabel'), compareRule: cmp, upColor: up, downColor: dn, noChangeColor: muted, line: { show: xs, style: 'dashed', dashedValue: [1, 3], size: 1 }, text: { show: csv('lastLabel'), color: '#fff' } },
        },
        tooltip: {
          showRule: rule,
          title: { show: csv('stTitle'), color: txt, size: 14, template: `${S.sym} · ${INT_LBL[S.interval]} · ${venueLbl()}` },
          // Time is on the axis under the crosshair — without it the legend fits one line.
          legend: { color: muted, size: 12, template: legend },
        },
      },
      indicator: { tooltip: { showRule: csv('stInd') ? rule : 'none', title: { color: muted }, legend: { color: muted } }, bars: [{ upColor: hexA(up, '80'), downColor: hexA(dn, '80'), noChangeColor: muted }] },
      xAxis: { axisLine: { color: axLine }, tickLine: { color: axLine }, tickText: { color: tick, size: axSize } },
      yAxis: { axisLine: { color: axLine }, tickLine: { color: axLine }, tickText: { color: tick, size: axSize } },
      separator: { color: axLine, activeBackgroundColor: acc + '33' },
      crosshair: {
        show: csv('cross'),
        horizontal: { line: { color: cross, ...lstyle('crossStyle') }, text: { backgroundColor: panel, borderColor: panel, color: txt, size: axSize } },
        vertical: { line: { color: cross, ...lstyle('crossStyle') }, text: { backgroundColor: panel, borderColor: panel, color: txt, size: axSize } },
      },
      overlay: { line: { color: acc }, point: { color: acc, borderColor: acc + '55', activeColor: acc, activeBorderColor: acc + '55' }, rect: { color: acc + '22', borderColor: acc }, polygon: { color: acc + '22', borderColor: acc }, text: { color: txt } },
    };
  }

  // KLineChart draws line labels in this font; we measure width the same way so the
  // P&L box lands right after the entry label.
  const LINE_FONT = 'Helvetica Neue';
  const MIARA = document.createElement('canvas').getContext('2d');
  const szerTekstu = (t) => { MIARA.font = `600 11px ${LINE_FONT}`; return MIARA.measureText(t || '').width; };
  // KLineChart places an overlay timestamp on the nearest candle centre. On H1 a
  // fill at 10:37 is closer to 11:00 than to 10:00, so a 28-minute trade is drawn
  // across two hourly candles (the same shift shows up on M15). A trade marker sits
  // on the CENTRE of the candle that contains its moment, as in MT5: an entry at
  // 19:17 on M5 is drawn on the 19:15 candle (index = that bar, never a fraction).
  function barIndexAt(bars, ts) {
    const n = bars && bars.length;
    if (!n || !Number.isFinite(ts)) return null;
    const t0 = bars[0].timestamp, tN = bars[n - 1].timestamp;
    if (ts >= tN) {
      // Past the last candle (it hasn't been drawn yet): the slot it will take.
      const step = n >= 2 ? tN - bars[n - 2].timestamp : 0;
      return step > 0 ? (n - 1) + Math.floor((ts - tN) / step) : n - 1;
    }
    if (ts < t0) {
      const step = n >= 2 ? bars[1].timestamp - t0 : 0;
      return step > 0 ? Math.floor((ts - t0) / step) : 0;
    }
    let lo = 0, hi = n - 1, s = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (bars[mid].timestamp <= ts) { s = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return s;
  }
  function registerOverlays() {
    // Closed trade on the chart as in cTrader: a triangle at the entry (▲ long, ▼ short, in
    // the side's colour) and one at the exit pointing the other way, joined by a solid line
    // in the result colour. Hovering lights the line up and writes the deal out beside each
    // end: "Buy | 0.10 lots | price" at the entry, "Sell | 0.10 lots | price | Net profit |
    // Pips" at the exit, each boxed in its own side's colour.
    klinecharts.registerOverlay({
      name: 'ptfTrade', totalStep: 3, lock: true, needDefaultPointFigure: false, needDefaultXAxisFigure: false, needDefaultYAxisFigure: false,
      createPointFigures: ({ coordinates, overlay, chart, xAxis, bounding }) => {
        if (coordinates.length < 2) return [];
        const bars = chart.getDataList();
        const place = (i) => {
          const c = coordinates[i];
          const ts = overlay.points[i] && overlay.points[i].timestamp;
          const idx = barIndexAt(bars, ts);
          if (idx == null) return c;
          const x = xAxis.convertToPixel(idx);
          return Number.isFinite(x) ? { x, y: c.y } : c;
        };
        const a = place(0), b0 = place(1), e = overlay.extendData || {}, hov = !!e.hover, s = hov ? 6.5 : 5;
        const t = e.t == null ? 1 : e.t, b = { x: a.x + (b0.x - a.x) * t, y: a.y + (b0.y - a.y) * t };
        const buy = e.side === 'buy', wynik = e.pnl >= 0 ? e.up : e.dn, strona = buy ? e.up : e.dn, wyjscie = buy ? e.dn : e.up;
        const tri = (p, up, r) => (up
          ? [{ x: p.x, y: p.y - r }, { x: p.x - r, y: p.y + r * 0.85 }, { x: p.x + r, y: p.y + r * 0.85 }]
          : [{ x: p.x, y: p.y + r }, { x: p.x - r, y: p.y - r * 0.85 }, { x: p.x + r, y: p.y - r * 0.85 }]);
        const fig = [];
        if (hov) fig.push({ key: 'halo', type: 'line', attrs: { coordinates: [a, b] }, styles: { style: 'solid', color: e.halo, size: 9 }, ignoreEvent: true });
        fig.push(
          { key: 'line', type: 'line', attrs: { coordinates: [a, b] }, styles: { style: 'solid', color: wynik, size: hov ? 2 : 1.5 } },
          { key: 'in', type: 'polygon', attrs: { coordinates: tri(a, buy, s) }, styles: { style: 'fill', color: strona } },
          { key: 'out', type: 'polygon', attrs: { coordinates: tri(b, !buy, s * t) }, styles: { style: 'fill', color: wynik } },
        );
        if (!hov || !e.lin || t < 1) return fig;
        // Deal labels: a row of boxes sharing borders, like one table row. The entry label
        // sits on the side away from the line, the exit label past the exit; both stay
        // inside the pane.
        const PAD = 6, H = 18, W = bounding.width;
        const row = (parts, color, x, y) => {
          parts.forEach((txt) => {
            const w = szerTekstu(txt) + PAD * 2;
            fig.push({ type: 'text', ignoreEvent: true, attrs: { x, y, text: txt, align: 'left', baseline: 'middle' },
              // 'stroke_fill' is what makes the library draw the box's border as well as its fill
              styles: { style: 'stroke_fill', color, size: 11, weight: 600, family: LINE_FONT, paddingLeft: PAD, paddingRight: PAD, paddingTop: 3, paddingBottom: 3,
                borderRadius: 0, borderSize: 1, borderColor: color, backgroundColor: e.bg } });
            x += w - 1;
          });
        };
        const wid = (parts) => parts.reduce((n, txt) => n + szerTekstu(txt) + PAD * 2 - 1, 1);
        const fwd = b.x >= a.x, win = wid(e.lin), wout = wid(e.lout);
        let xin = fwd ? a.x - 10 - win : a.x + 10;
        xin = Math.min(Math.max(4, xin), W - win - 4);
        // The entry label goes under a long's ▲ and over a short's ▼, clear of the marker.
        const yin = a.y + (buy ? 1 : -1) * (s + H / 2 + 4);
        let xout = fwd ? b.x + 12 : b.x - 12 - wout;
        if (xout + wout > W - 4) xout = b.x - 12 - wout;
        xout = Math.min(Math.max(4, xout), Math.max(4, W - wout - 4));
        // The exit label goes on the other side of its marker (over a long's ▼, under a short's
        // ▲): beside the marker it would sit on the pointer's row, under the crosshair line.
        let yout = b.y - (buy ? 1 : -1) * (s + H / 2 + 4);
        // Same candle or nearly the same price: keep the two rows apart.
        if (Math.abs(yout - yin) < H + 2 && xout < xin + win && xin < xout + wout) yout = yin + (yout <= yin ? -1 : 1) * (H + 2);
        row(e.lin, strona, xin, yin);
        row(e.lout, wyjscie, xout, yout);
        return fig;
      },
    });
    // Shift + click measure (as in TradingView / cTrader / MT5): a box from the start point
    // to the cursor, arrows along both edges, and a label with the price move, %, pips,
    // $ per lot, bar count and time. The text is computed outside and passed in extendData.
    klinecharts.registerOverlay({
      name: 'ptfMeasure', totalStep: 3, lock: true, needDefaultPointFigure: false, needDefaultXAxisFigure: true, needDefaultYAxisFigure: true,
      createPointFigures: ({ coordinates, overlay }) => {
        if (coordinates.length < 2) return [];
        const [a, b] = coordinates, e = overlay.extendData || {};
        const x1 = Math.min(a.x, b.x), x2 = Math.max(a.x, b.x), y1 = Math.min(a.y, b.y), y2 = Math.max(a.y, b.y);
        const cx = (x1 + x2) / 2, cy = (y1 + y2) / 2, c = e.color, s = 5;
        const ln = (p, q) => ({ type: 'line', attrs: { coordinates: [p, q] }, styles: { color: c, size: 1 }, ignoreEvent: true });
        const vy = b.y < a.y ? 1 : -1, hx = b.x < a.x ? 1 : -1;
        const fig = [
          { type: 'rect', attrs: { x: x1, y: y1, width: x2 - x1, height: y2 - y1 }, styles: { style: 'fill', color: e.fill }, ignoreEvent: true },
          ln({ x: cx, y: a.y }, { x: cx, y: b.y }),
          ln({ x: a.x, y: cy }, { x: b.x, y: cy }),
        ];
        if (y2 - y1 > 2 * s) fig.push(ln({ x: cx - s, y: b.y + vy * s }, { x: cx, y: b.y }), ln({ x: cx + s, y: b.y + vy * s }, { x: cx, y: b.y }));
        if (x2 - x1 > 2 * s) fig.push(ln({ x: b.x + hx * s, y: cy - s }, { x: b.x, y: cy }), ln({ x: b.x + hx * s, y: cy + s }, { x: b.x, y: cy }));
        const box = { color: '#fff', size: 11, weight: 600, family: LINE_FONT, paddingLeft: 8, paddingRight: 8, paddingTop: 4, paddingBottom: 4, borderRadius: 4, borderSize: 0, backgroundColor: c };
        const up = b.y <= a.y, ty = up ? y1 - 8 : y2 + 8;
        (e.lines || []).forEach((t, i) => fig.push({
          type: 'text', ignoreEvent: true, styles: box,
          attrs: { x: cx, y: up ? ty - (e.lines.length - 1 - i) * 21 : ty + i * 21, text: t, align: 'center', baseline: up ? 'bottom' : 'top' },
        }));
        return fig;
      },
    });
    // Magnet crosshair: dashed horizontal line at a candle's O/H/L/C, exact price on the axis.
    klinecharts.registerOverlay({
      name: 'ptfSnap', totalStep: 2, lock: true, needDefaultPointFigure: false, needDefaultXAxisFigure: false, needDefaultYAxisFigure: false,
      createPointFigures: ({ coordinates, bounding }) => [{
        type: 'line', ignoreEvent: true, attrs: { coordinates: [{ x: 0, y: coordinates[0].y }, { x: bounding.width, y: coordinates[0].y }] },
        styles: { style: 'dashed', dashedValue: [4, 3], color: css('--muted'), size: 1 },
      }],
      // Price box on the axis, like the crosshair's own label (always shown, not only on hover).
      createYAxisFigures: ({ coordinates, overlay, bounding }) => [{
        type: 'text', ignoreEvent: true,
        attrs: { x: 0, y: coordinates[0].y, text: px(S.m, overlay.points[0].value), align: 'left', baseline: 'middle' },
        styles: { color: '#fff', size: 12, family: LINE_FONT, paddingLeft: 4, paddingRight: 4, paddingTop: 3, paddingBottom: 3,
          borderRadius: 2, borderSize: 0, backgroundColor: css('--panel3') || '#3b4354' },
      }],
    });
    // Price line with a label: entry, TP, SL, liquidation, pending orders.
    klinecharts.registerOverlay({
      name: 'ptfLine', totalStep: 2, lock: true, needDefaultPointFigure: false, needDefaultXAxisFigure: false, needDefaultYAxisFigure: true,
      createPointFigures: ({ coordinates, bounding, overlay }) => {
        const y = coordinates[0].y, e = overlay.extendData || {};
        const etykieta = { color: '#fff', size: 11, weight: 600, family: LINE_FONT, paddingLeft: 6, paddingRight: 6, paddingTop: 3, paddingBottom: 3, borderRadius: 4, borderSize: 0 };
        // Position (e.pos): a solid line in the side's colour, as in cTrader — its label is the
        // HTML chip in posBar. TP/SL and orders are dashed with a filled label; the last-price
        // line is dotted (chartStyles), so they never look alike.
        const fig = [
          { type: 'line', attrs: { coordinates: [{ x: 0, y }, { x: bounding.width, y }] }, styles: e.pos ? { style: 'solid', color: e.color, size: 1 } : { style: 'dashed', dashedValue: [5, 4], color: e.color, size: 1 }, ignoreEvent: true },
          { type: 'text', attrs: { x: 10, y, text: e.text, baseline: 'middle' }, styles: e.pos ? { ...etykieta, color: e.color, backgroundColor: e.bg, borderColor: e.color, borderSize: 1 } : { ...etykieta, backgroundColor: e.color }, ignoreEvent: true },
        ];
        if (e.noLabel || e.pos) fig.pop();   // TP/SL being edited and positions: the label is HTML
        return fig;
      },
    });
  }

  function initChart() {
    if (!window.klinecharts) return;
    registerOverlays();
    chart = klinecharts.init('tChart', { styles: chartStyles(), timezone: tzOf(), locale: 'en-US' });
    chart.setDataLoader({
      getBars: async ({ type, timestamp, callback }) => {
        // Each chart reset starts its own load; a response that arrives
        // after the next reset (other market/interval) is discarded.
        const nr = ++loadSeq;
        try {
          if (type === 'init') {
            const d = await histCached(S.venue, S.m, S.interval, histLimit);
            if (nr !== loadSeq) return;
            lastBar = d[d.length - 1] || null;
            callback(d, { forward: d.length > 10, backward: false });
            afterInit();
          } else if (type === 'forward') {
            const d = await F.history(S.venue, S.m, S.interval, timestamp - 1, 500);
            if (nr !== loadSeq) return;
            callback(openBars(S.m, S.interval, d).filter((k) => k.timestamp < timestamp), { forward: d.length > 10, backward: false });
            // Trade BOT markers older than the first bar were drawn at raw prices (no candle to
            // clamp to); re-clamp them now that those candles exist, not at the next 15 s refresh.
            drawTrades();
          } else callback([], { forward: false, backward: false });
        } catch (e) {
          if (nr !== loadSeq) return;
          $('tChart').classList.remove('t-swap');
          // A failed load drops its queued trade focus / range zoom; they'd fire at the next manual switch.
          if (type === 'init') { pendingFocus = null; pendingRange = null; histLimit = 500; }
          callback([], { forward: false, backward: false });
          toast('Chart data unavailable', `${venueLbl()}: ${e.message}`, true);
        }
      },
      subscribeBar: ({ callback }) => { barCb = callback; },
      unsubscribeBar: () => { barCb = null; },
    });
    loadIndicators();
    new ResizeObserver(() => chart && chart.resize()).observe($('tChart'));
    narrow.addEventListener('change', () => chart && chart.setStyles(chartStyles()));
    // KLineChart gives the canvas tabindex=1 (jumps ahead of the page nav) — use normal order.
    const cv = $('tChart').querySelector('[tabindex="1"]');
    if (cv) { cv.tabIndex = 0; cv.setAttribute('role', 'region'); cv.setAttribute('aria-label', 'Price chart'); }
  }
  let loadSeq = 0;
  /* Interval switches: history kept 30 s per market and interval (going back to one is
     instant), loaded ahead when the pointer is over an interval button. The live stream
     fills the seconds since. */
  const HIST_TTL = 30000, histMem = new Map();
  const histKey = (v, m, i, n) => `${v}|${m.sym}|${i}|${n}`;
  function histLoad(v, m, i, n) {
    const k = histKey(v, m, i, n), hit = histMem.get(k);
    if (hit && Date.now() - hit.at < HIST_TTL) return hit.p;
    const p = F.history(v, m, i, openEnd(m, Date.now()), n);
    histMem.set(k, { at: Date.now(), p });
    p.catch(() => histMem.delete(k));
    if (histMem.size > 40) histMem.delete(histMem.keys().next().value);
    return p;
  }
  /* Forex, metals, energy and indices are closed from Friday's close to Monday's open
     (server time). A bar that lies wholly in that window is a flat line at Friday's price,
     or a jump when the source changed: it is left off the chart, so Monday follows Friday. */
  const wkndDay = (t) => { const d = new Date(t + S.srvOff * 3600e3).getUTCDay(); return d === 6 || d === 0; };
  /* A bar that STARTS in the weekend is left off. Requiring the whole bar inside the weekend
     let daily, weekly and 4h bars through: they are aligned to UTC, so with a UTC+2 server the
     Sunday daily bar runs into Monday and drew Hyperliquid's weekend prints. */
  const closedBar = (m, t) => !!m && m.cls !== 'crypto' && wkndDay(t);
  const openBars = (m, i, bars) => (m && m.cls !== 'crypto' ? bars.filter((k) => !closedBar(m, k.timestamp, F.MS[i])) : bars);
  /* History of a closed market is loaded up to Friday's close (Saturday 00:00 server time):
     loaded up to now, late on Saturday the whole window is weekend, every bar is left off
     and the chart stays empty. */
  const openEnd = (m, t) => {
    if (!m || m.cls === 'crypto' || !wkndDay(t)) return t;
    const off = S.srvOff * 3600e3, d = new Date(t + off);
    d.setUTCHours(0, 0, 0, 0);
    return d.getTime() - (d.getUTCDay() === 0 ? 86400e3 : 0) - off;
  };
  // Copies: the chart may change the bars it was given.
  const histCached = async (v, m, i, n) => openBars(m, i, await histLoad(v, m, i, n)).map((k) => ({ ...k }));
  $('tInts').addEventListener('pointerover', (e) => {
    const b = e.target.closest('[data-i]');
    if (b && b.dataset.i !== S.interval && S.m) histLoad(S.venue, S.m, b.dataset.i, 500).catch(() => {});
  });
  /* Reload the chart with one call: setSymbol/setPeriod reset on their own. */
  function reloadChart() {
    if (!chart) return;
    const want = { type: PERIOD[S.interval][0], span: PERIOD[S.interval][1] };
    const s = chart.getSymbol(), p = chart.getPeriod();
    let zrobione = false;
    if (!s || s.ticker !== S.sym) {
      chart.setSymbol({ ticker: S.sym, pricePrecision: precOf(), volumePrecision: Math.min(S.m.qty_dec, 4) });
      zrobione = !!p;
    }
    if (!p || p.type !== want.type || p.span !== want.span) { chart.setPeriod(want); zrobione = true; }
    if (!zrobione) chart.resetData();
  }
  let pendingRange = null;
  function afterInit() {
    $('tChart').classList.remove('t-swap');
    loadDrawn();
    if (axType !== 'normal' || csv('axPos') !== 'right' || csv('axRev')) applyAxis();   // a new chart keeps the % / log, side and inversion choice
    applyCanvas();
    drawLines();          // new market's position lines and history markers at once, not after the next refresh
    if (pendingRange) { const r = pendingRange; pendingRange = null; setTimeout(() => fitRange(r), 30); }
    drawLines();
    if (pendingFocus) { const f = pendingFocus; pendingFocus = null; setTimeout(() => focusNow(f), 40); }
  }
  const RANGE = { '5y': ['1w', 5 * 365], '1y': ['1d', 365], '6m': ['1d', 182], '3m': ['4h', 91], '1mo': ['1h', 30], '5d': ['15m', 5], '1d': ['1m', 1] };
  function fitRange(r) {
    const [, days] = RANGE[r];
    const bars = (days * 864e5) / F.MS[S.interval];
    const w = $('tChart').clientWidth - 70;
    chart.setBarSpace(Math.max(1, Math.min(40, w / bars)));
    chart.scrollToRealTime();
  }

  // Drawing: undo/redo queue
  const DRAW = [
    ['cross', 'Crosshair', '<path d="M12 3v18M3 12h18"/>'],
    ['segment', 'Trend line', '<path d="M4 20 20 4"/><circle cx="4" cy="20" r="1.6"/><circle cx="20" cy="4" r="1.6"/>'],
    ['rayLine', 'Ray', '<path d="M4 18 21 5"/><circle cx="4" cy="18" r="1.6"/>'],
    ['horizontalStraightLine', 'Horizontal line', '<path d="M3 12h18"/><circle cx="12" cy="12" r="1.6"/>'],
    ['horizontalRayLine', 'Horizontal ray', '<path d="M6 12h15"/><circle cx="6" cy="12" r="1.6"/>'],
    ['verticalStraightLine', 'Vertical line', '<path d="M12 3v18"/><circle cx="12" cy="12" r="1.6"/>'],
    ['parallelStraightLine', 'Parallel channel', '<path d="M3 16 17 4M7 20 21 8"/>'],
    ['priceChannelLine', 'Price channel', '<path d="M3 6h18M3 18h18M3 12h18" stroke-dasharray="2 3"/>'],
    ['fibonacciLine', 'Fibonacci retracement', '<path d="M3 5h18M3 10h18M3 14h18M3 19h18"/><path d="M5 19 19 5" stroke-dasharray="2 2"/>'],
    ['rect', 'Rectangle', '<rect x="4" y="6" width="16" height="12" rx="1.5"/>'],
    ['circle', 'Circle', '<circle cx="12" cy="12" r="8"/>'],
    ['polygon', 'Polygon', '<path d="m12 3 8 6-3 10H7L4 9z"/>'],
    ['brush', 'Brush', '<path d="M4 18c2 0 3-1 3-3s1-3 3-3 2 2 4 2 3-4 6-9"/>'],
    ['simpleAnnotation', 'Note', '<path d="M5 5h14v10H9l-4 4z"/>'],
    ['priceLine', 'Price label', '<path d="M3 12h11"/><path d="M14 8h7v8h-7z"/>'],
  ];
  const DI = Object.fromEntries(DRAW.map((d) => [d[0], d]));
  /* Toolbar in groups (as in TradingView): 18 buttons didn't fit the chart height
     on any laptop and squeezed to ~20 px. A group shows the last used tool;
     the arrow (or a second tap) opens the rest. */
  const GROUPS = [
    ['cross'],
    ['segment', 'rayLine', 'horizontalStraightLine', 'horizontalRayLine', 'verticalStraightLine'],
    ['parallelStraightLine', 'priceChannelLine', 'fibonacciLine'],
    ['rect', 'circle', 'polygon', 'brush'],
    ['simpleAnnotation', 'priceLine'],
  ];
  const GNAME = ['', 'Lines', 'Channels and Fibonacci', 'Shapes', 'Notes'];
  const gSel = ls.json('pf_term_dgrp', {});
  /* Drawings belong to a market: a BTC line must not hang on ETH. We keep them
     per symbol in the browser, so they come back after a page reload. */
  let drawn = [], redo = [], drawnSym = null, selDraw = null;
  let magnet = ls.get('pf_term_magnet', '0') === '1';
  /* Magnet as in TradingView: points snap to the candle's open/high/low/close. Holding
     ⌘ (macOS) or Ctrl (Windows/Linux) flips it while held. The mode is applied to every
     drawing at once, including the one being drawn — set only at creation, a toggle
     mid-drawing and moving saved drawings ignored it. */
  const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  const MAG_KEY = IS_MAC ? 'Meta' : 'Control';
  let magnetHeld = false;
  const magMode = () => (magnet !== magnetHeld ? 'strong_magnet' : 'normal');
  function applyMagnet() {
    if (chart) chart.overrideOverlay({ groupId: 'draw', mode: magMode() });
    const b = $('tMagnet');
    if (b) b.classList.toggle('on', magnet !== magnetHeld);
  }
  document.addEventListener('keydown', (e) => { if (e.key === MAG_KEY && !magnetHeld) { magnetHeld = true; applyMagnet(); } });
  document.addEventListener('keyup', (e) => { if (e.key === MAG_KEY && magnetHeld) { magnetHeld = false; applyMagnet(); } });
  window.addEventListener('blur', () => { if (magnetHeld) { magnetHeld = false; applyMagnet(); } });
  const drawKey = (s) => 'pf_term_draw_' + s;
  const pts = (o) => o.points.map((p) => ({ timestamp: p.timestamp, value: p.value }));
  function saveDrawn() {
    if (drawnSym) ls.set(drawKey(drawnSym), JSON.stringify(drawn.slice(-200).map(({ name, points }) => ({ name, points }))));
  }
  // Events of each drawing: right-click removes, moving saves, selecting (Delete).
  const drawEvts = {
    onRightClick: ({ overlay }) => { prawyNaRysunku = Date.now(); removeDrawn(overlay.id); return true; },
    onPressedMoveEnd: ({ overlay }) => { const o = drawn.find((x) => x.id === overlay.id); if (o) { o.points = pts(overlay); saveDrawn(); } },
    onSelected: ({ overlay }) => { selDraw = overlay.id; },
    onDeselected: () => { selDraw = null; },
  };
  function mkOverlay(name, points) {
    return chart.createOverlay({ name, groupId: 'draw', points, mode: magMode(), visible: !$('tHideDraw').classList.contains('on'), ...drawEvts });
  }
  function loadDrawn() {
    if (!chart || drawnSym === S.sym) return;
    chart.removeOverlay({ groupId: 'draw' });
    drawnSym = S.sym; redo = []; selDraw = null;
    drawn = ls.json(drawKey(S.sym), []).map((o) => ({ ...o, id: mkOverlay(o.name, o.points) })).filter((o) => o.id);
  }
  function groupBtn(gi) {
    const g = GROUPS[gi];
    const [n, t, p] = DI[g.includes(gSel[gi]) ? gSel[gi] : g[0]];
    const more = g.length > 1 ? ` aria-haspopup="menu" title="${t} (click again for more)"` : ` title="${t}"`;
    return `<button type="button" data-d="${n}" data-g="${gi}"${more} aria-label="${t}"${n === 'cross' ? ' class="on"' : ''}><svg viewBox="0 0 24 24">${p}</svg></button>`;
  }
  const drawFly = document.createElement('div');
  drawFly.className = 't-menu t-dfly';
  drawFly.hidden = true;
  drawFly.setAttribute('role', 'menu');
  document.body.appendChild(drawFly);
  function openFly(gi, anchor) {
    const was = !drawFly.hidden && drawFly.dataset.g === String(gi);
    closeMenus();
    if (was) return;
    drawFly.dataset.g = gi;
    drawFly.innerHTML = `<h6>${GNAME[gi]}</h6>` + GROUPS[gi].map((n) => `<button type="button" role="menuitem" data-pick="${n}"><svg viewBox="0 0 24 24">${DI[n][2]}</svg>${DI[n][1]}</button>`).join('');
    drawFly.hidden = false;
    const r = anchor.closest('.t-dgrp').getBoundingClientRect();
    Object.assign(drawFly.style, { position: 'fixed', left: r.right + 6 + 'px', top: '0px', right: 'auto', bottom: 'auto' });
    drawFly.style.top = Math.max(8, Math.min(r.top, innerHeight - drawFly.offsetHeight - 8)) + 'px';
  }
  /* Esc (or picking another tool) drops a drawing that isn't finished yet — e.g. a trend
     line with only its first point placed — and goes back to the cursor. */
  let armedId = null;
  function cancelDrawing(toCursor) {
    if (!armedId) return false;
    if (chart) chart.removeOverlay({ id: armedId });
    armedId = null;
    if (toCursor) $$('[data-d]', $('tDraw')).forEach((x) => x.classList.toggle('on', x.dataset.d === 'cross'));
    return true;
  }
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !e.target.closest('input,textarea')) cancelDrawing(true); });

  /* With the magnet on, the crosshair snaps too (as in TradingView). The chart's own
     horizontal crosshair is hidden and a line of ours sits at the nearest open/high/low/close
     of the candle under the cursor, with that exact price on the axis — the chart rounds its
     crosshair to whole pixels, so moving it there would show a price a dollar or two off. */
  let snapId = null, snapOn = false;
  function snapMode(on) {
    if (on === snapOn || !chart) return;
    snapOn = on;
    chart.setStyles({ crosshair: { horizontal: { show: !on } } });
    if (!on && snapId) { chart.removeOverlay({ id: snapId }); snapId = null; }
  }
  $('tChart').addEventListener('mousemove', (ev) => {
    if (!chart) return;
    const on = magMode() !== 'normal';
    snapMode(on);
    if (!on || ev.buttons || ev.target.tagName !== 'CANVAS') return;
    const r = $('tChart').getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    try {
      const pane = chart.getSize('candle_pane');
      if (pane && (y < pane.top || y > pane.top + pane.height)) { if (snapId) { chart.removeOverlay({ id: snapId }); snapId = null; } return; }
      const pt = chart.convertFromPixel({ x, y }, { paneId: 'candle_pane', absolute: true });
      const k = pt && chart.getDataList()[pt.dataIndex];
      if (!k || !ok(pt.value)) return;
      const v = [k.open, k.high, k.low, k.close].reduce((a, c) => (Math.abs(c - pt.value) < Math.abs(a - pt.value) ? c : a));
      const points = [{ timestamp: k.timestamp, value: v }];
      if (snapId) chart.overrideOverlay({ id: snapId, points });
      else snapId = chart.createOverlay({ name: 'ptfSnap', groupId: 'snap', lock: true, points });
    } catch (e) {}
  });
  $('tChart').addEventListener('mouseleave', () => { if (snapId && chart) { chart.removeOverlay({ id: snapId }); snapId = null; } });

  function armTool(b) {
    const el = $('tDraw');
    $$('[data-d]', el).forEach((x) => x.classList.toggle('on', x === b));
    const n = b.dataset.d;
    cancelDrawing(false);
    if (n === 'cross' || !chart) return;
    loadDrawn();
    armedId = chart.createOverlay({
      name: n, groupId: 'draw', mode: magMode(), ...drawEvts,
      onDrawEnd: ({ overlay }) => {
        armedId = null;
        drawn.push({ id: overlay.id, name: overlay.name, points: pts(overlay) });
        redo = [];
        saveDrawn();
        $$('[data-d]', el).forEach((x) => x.classList.toggle('on', x.dataset.d === 'cross'));
        return false;
      },
    });
  }
  function buildDrawRail() {
    const el = $('tDraw');
    el.innerHTML = GROUPS.map((g, gi) => (gi === 1 ? '<hr>' : '') + (g.length > 1 ? `<div class="t-dgrp">${groupBtn(gi)}</div>` : groupBtn(gi))).join('')
      + '<hr>'
      + `<button type="button" id="tMagnet" title="Magnet mode (hold ${IS_MAC ? '⌘' : 'Ctrl'} to toggle)" aria-label="Magnet mode" class="${magnet ? 'on' : ''}"><svg viewBox="0 0 24 24"><path d="M6 4v8a6 6 0 0 0 12 0V4h-4v8a2 2 0 0 1-4 0V4z"/><path d="M6 8h4M14 8h4"/></svg></button>`
      + '<button type="button" id="tHideDraw" title="Hide drawings" aria-label="Hide drawings"><svg viewBox="0 0 24 24"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg></button>'
      + '<button type="button" id="tClearDraw" title="Remove all drawings" aria-label="Remove all drawings"><svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/></svg></button>';
    el.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b || !chart) return;
      e.stopPropagation();
      // The corner triangle (12 px) opens the group's list — no separate, too-small button.
      const grp = b.dataset.g && GROUPS[+b.dataset.g].length > 1;
      const r = b.getBoundingClientRect();
      if (grp && e.detail && e.clientX > r.right - 12 && e.clientY > r.bottom - 12) return openFly(+b.dataset.g, b);
      closeMenus();
      if (b.id === 'tMagnet') { magnet = !magnet; ls.set('pf_term_magnet', magnet ? '1' : '0'); applyMagnet(); return; }
      if (b.id === 'tHideDraw') {
        const hide = !b.classList.contains('on');
        b.classList.toggle('on', hide);
        drawn.forEach((o) => chart.overrideOverlay({ id: o.id, visible: !hide }));
        return;
      }
      if (b.id === 'tClearDraw') { chart.removeOverlay({ groupId: 'draw' }); drawn = []; redo = []; saveDrawn(); return; }
      // A second click (tap, Enter) on the group's active tool opens the list.
      if (grp && b.classList.contains('on')) return openFly(+b.dataset.g, b);
      armTool(b);
    });
    drawFly.addEventListener('click', (e) => {
      const b = e.target.closest('[data-pick]');
      if (!b) return;
      e.stopPropagation();
      const gi = +drawFly.dataset.g;
      gSel[gi] = b.dataset.pick;
      ls.set('pf_term_dgrp', JSON.stringify(gSel));
      drawFly.hidden = true;
      const old = $('tDraw').querySelector(`[data-g="${gi}"]`);
      old.outerHTML = groupBtn(gi);
      armTool($('tDraw').querySelector(`[data-g="${gi}"]`));
    });
  }
  function removeDrawn(id) {
    const i = drawn.findIndex((o) => o.id === id);
    if (i >= 0) redo.push(drawn.splice(i, 1)[0]);
    chart.removeOverlay({ id });
    if (selDraw === id) selDraw = null;
    saveDrawn();
  }
  $('tUndo').onclick = () => { const o = drawn[drawn.length - 1]; if (o) removeDrawn(o.id); };
  $('tRedo').onclick = () => {
    const o = redo.pop();
    if (!o || !chart) return;
    drawn.push({ ...o, id: mkOverlay(o.name, o.points) });
    saveDrawn();
  };
  document.addEventListener('keydown', (e) => {
    if (e.target.closest('input,textarea,select')) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); (e.shiftKey ? $('tRedo') : $('tUndo')).click(); }
    else if ((e.key === 'Delete' || e.key === 'Backspace') && selDraw) { e.preventDefault(); removeDrawn(selDraw); }
  });

  // Indicators
  const IND_MAIN = [['MA', 'Moving Average'], ['EMA', 'Exponential MA'], ['SMA', 'Smoothed MA'], ['BOLL', 'Bollinger Bands'], ['SAR', 'Parabolic SAR'], ['BBI', 'Bull and Bear Index']];
  const IND_SUB = [['VOL', 'Volume'], ['MACD', 'MACD'], ['RSI', 'Relative Strength Index'], ['KDJ', 'Stochastic (KDJ)'], ['CCI', 'Commodity Channel Index'], ['WR', 'Williams %R'], ['OBV', 'On Balance Volume'], ['DMI', 'Directional Movement'], ['AO', 'Awesome Oscillator'], ['MTM', 'Momentum'], ['TRIX', 'TRIX'], ['ROC', 'Rate of Change']];
  let inds = ls.json('pf_term_inds', ['VOL']);
  function addInd(n) {
    if (IND_MAIN.some(([k]) => k === n)) chart.createIndicator({ name: n, paneId: 'candle_pane' }, true);
    else { chart.createIndicator({ name: n, paneId: 'pane_' + n }); chart.setPaneOptions({ id: 'pane_' + n, height: n === 'VOL' ? 72 : 96 }); if (csv('axPos') === 'left') chart.overrideYAxis({ paneId: 'pane_' + n, position: 'left' }); }
  }
  function loadIndicators() { inds.forEach(addInd); }
  function toggleInd(n) {
    if (inds.includes(n)) {
      inds = inds.filter((x) => x !== n);
      chart.removeIndicator({ name: n });
    } else { inds.push(n); addInd(n); }
    ls.set('pf_term_inds', JSON.stringify(inds));
  }
  dropdown($('tIndBtn'), $('tIndMenu'), (menu) => {
    const row = ([k, t]) => `<button type="button" data-ind="${k}"><b>${k}</b><span style="color:var(--muted)">${t}</span>${inds.includes(k) ? '<span class="chk">✓</span>' : ''}</button>`;
    menu.innerHTML = '<h6>On the price chart</h6>' + IND_MAIN.map(row).join('') + '<h6>In a separate pane</h6>' + IND_SUB.map(row).join('');
  });
  $('tIndMenu').addEventListener('click', (e) => { const b = e.target.closest('[data-ind]'); if (b && chart) { toggleInd(b.dataset.ind); $('tIndMenu').hidden = true; } });

  dropdown($('tCType'), $('tCTypeMenu'), (menu) => $$('[data-ct]', menu).forEach((b) => b.classList.toggle('on', b.dataset.ct === S.ctype)));
  $('tCTypeMenu').addEventListener('click', (e) => {
    const b = e.target.closest('[data-ct]');
    if (!b) return;
    S.ctype = b.dataset.ct;
    ls.set('pf_term_ctype', S.ctype);
    chart && chart.setStyles({ candle: { type: S.ctype } });
    $('tCTypeMenu').hidden = true;
  });
  $('tInts').addEventListener('click', (e) => { const b = e.target.closest('[data-i]'); if (b) setInterval_(b.dataset.i); });
  function setInterval_(i, keepLimit) {
    if (i !== S.interval) $('tChart').classList.add('t-swap');   // dims while the new candles come in
    S.interval = i;
    ls.set('pf_term_int', i);
    $$('[data-i]', $('tInts')).forEach((b) => b.classList.toggle('on', b.dataset.i === i));
    if (!keepLimit) histLimit = 500;
    if (!strm || !strm.interval || !chart) return restream();
    // Interval only: swap the candles; book and trades keep flowing without reconnecting.
    strm.interval(i);
    lastBar = null; shownBar = null; glide = null;
    chart.setStyles({ candle: { tooltip: { title: { template: `${S.sym} · ${INT_LBL[S.interval]} · ${venueLbl()}` } } } });
    reloadChart();
  }
  $('tRanges').addEventListener('click', (e) => {
    const b = e.target.closest('[data-r]');
    if (!b) return;
    const [int, days] = RANGE[b.dataset.r];
    histLimit = Math.min(4800, Math.ceil((days * 864e5) / F.MS[int]) + 60);
    pendingRange = b.dataset.r;
    setInterval_(int, true);
  });
  /* % and log are toggles (a second click goes back to linear); "auto" turns auto-scale back on
     after a drag on the price axis and lights up while auto-scale is on, as in TradingView.
     overrideYAxis with the current type is the reset: it re-arms auto-scale and keeps log / %. */
  let axType = ['percentage', 'logarithm'].includes(csv('axMode')) ? csv('axMode') : 'normal';
  const yAxis = () => { try { return chart.getYAxes({ paneId: 'candle_pane' })[0]; } catch (er) { return null; } };
  function applyAxis() {
    if (!chart) return;
    const position = csv('axPos') === 'left' ? 'left' : 'right';
    chart.overrideYAxis({ position });   // indicator panes (volume, RSI…) follow the price scale's side
    chart.overrideYAxis({ paneId: 'candle_pane', name: axType, position, reverse: !!csv('axRev') });
  }
  function syncAxis() {
    const a = yAxis(), auto = !a || a.getAutoCalcTickFlag();
    $$('[data-ax]', $('tAxis')).forEach((x) => x.classList.toggle('on', x.dataset.ax === 'auto' ? auto : x.dataset.ax === axType));
  }
  $('tAxis').addEventListener('click', (e) => {
    const b = e.target.closest('[data-ax]');
    if (!b || !chart) return;
    if (b.dataset.ax !== 'auto') { axType = axType === b.dataset.ax ? 'normal' : b.dataset.ax; csSet({ axMode: axType }); }
    applyAxis();
    syncAxis();
  });
  setInterval(() => { if (!document.hidden) syncAxis(); }, 250);
  // Double-click on the time axis puts the time scale back (the price axis already resets on double-click).
  $('tChart').addEventListener('dblclick', (e) => {
    if (chart && e.target.parentElement && getComputedStyle(e.target.parentElement).cursor === 'ew-resize') resetView();
  });
  $('tShot').onclick = () => {
    if (!chart) return;
    const a = document.createElement('a');
    a.href = chart.getConvertPictureUrl(true, 'png', csc('bg'));
    a.download = `${S.sym}-${S.interval}.png`;
    a.click();
  };
  $('tFull').onclick = () => { root.classList.toggle('full-chart'); setTimeout(() => chart && chart.resize(), 30); };
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { if (root.classList.contains('full-chart')) { root.classList.remove('full-chart'); chart && chart.resize(); } closeModal(); $$('.t-menu').forEach((x) => (x.hidden = true)); } });

  // clock
  const utcOff = (tz, d) => { const n = (new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'shortOffset' }).formatToParts(d || new Date()).find((x) => x.type === 'timeZoneName') || {}).value || 'GMT'; return n.replace('GMT', 'UTC'); };
  function clock() {
    const d = new Date();
    $('tClockT').textContent = d.toLocaleTimeString('en-GB', tzo({ hour12: false })) + ' ' + utcOff(tzOf(), d);
  }
  setInterval(() => { if (!document.hidden) clock(); }, 1000); clock();
  const ZONES = ['UTC', 'Europe/London', 'Europe/Warsaw', 'Europe/Berlin', 'Europe/Athens', 'Europe/Moscow', 'Asia/Dubai', 'Asia/Kolkata', 'Asia/Singapore', 'Asia/Hong_Kong', 'Asia/Tokyo', 'Australia/Sydney', 'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles', 'America/Sao_Paulo'];
  const zoneName = (z) => (z === 'UTC' ? 'UTC' : z.split('/').pop().replace(/_/g, ' '));
  dropdown($('tClock'), $('tTzMenu'), (menu) => {
    const auto = Intl.DateTimeFormat().resolvedOptions().timeZone;
    menu.innerHTML = '<h6>Time zone</h6>' + [['', `Auto · ${zoneName(auto)}`, auto], ...ZONES.map((z) => [z, zoneName(z), z])]
      .map(([v, n, z]) => `<button type="button" data-tz="${v}"${v === TZ ? ' class="on"' : ''}>${esc(n)}<span class="tag">${utcOff(z)}</span></button>`).join('');
  });
  $('tTzMenu').addEventListener('click', (e) => {
    const b = e.target.closest('[data-tz]');
    if (!b) return;
    TZ = b.dataset.tz;
    ls.set('pf_term_tz', TZ);
    closeMenus();
    if (chart) chart.setTimezone(tzOf());
    clock(); renderTables();
  });

  // chart tabs
  let cTab = 'chart';
  $$('[data-ctab]').forEach((b) => b.addEventListener('click', () => {
    tabOn($$('[data-ctab]'), (x) => x === b);
    $$('[data-cpane]').forEach((p) => p.classList.toggle('on', p.dataset.cpane === b.dataset.ctab));
    cTab = b.dataset.ctab;
    if (cTab === 'chart') setTimeout(() => chart && chart.resize(), 20);
    else renderInfo(true);
  }));
  /* Trading Data and Info redraw only when they are open, and the slow parts (OI history,
     coin data) only when the market, venue or range changes — renderInfo is called on
     every market-head refresh. */
  function renderInfo(force) {
    if (cTab === 'data') drawData(force);
    else if (cTab === 'info') drawInfo(force);
  }
  const kv = (k, v, p) => `<div class="t-kv"><small>${k}</small><b class="num">${v}</b>${p ? `<p>${p}</p>` : ''}</div>`;
  const qtyBig = (v) => (!ok(v) ? '—' : v >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? (v / 1e3).toFixed(2) + 'K' : nf(2).format(v));
  // "31 Oct '26 14:00" — fixed English, the same style as the axis (never the browser's language).
  const when = (ms) => { const d = new Date(ms); return `${d.toLocaleDateString('en-GB', tzo({ day: '2-digit', month: 'short', year: '2-digit' })).replace(/ (\d\d)$/, " '$1")} ${d.toLocaleTimeString('en-GB', tzo({ hour: '2-digit', minute: '2-digit', hour12: false }))}`; };

  /* ---------- Trading Data: open interest ---------- */
  const OI_RANGE = { '24h': ['15m', 96, '24 Hours'], '7d': ['1h', 168, '7 Days'], '30d': ['4h', 180, '30 Days'] };
  let oiRange = '24h', dataKey = '', dataSeq = 0;
  function drawData(force) {
    const m = S.m, src = F.OI_SRC(m, S.venue), key = [m.sym, src, oiRange, S.venue].join('|');
    snapshotKv();
    if (!force && key === dataKey) return;
    dataKey = key;
    const nr = ++dataSeq, [per, n, lbl] = OI_RANGE[oiRange];
    const name = m.cls === 'crypto' ? m.base : m.sym;
    $('tData').innerHTML = `<div class="t-oi">
      <div class="t-oi-h"><div><h3>${esc(name)} Futures OI</h3><p>${src ? `Open interest at historical mark prices · ${F.VENUES[src].label}` : 'Current open interest on Hyperliquid. This market publishes no open interest history.'}</p></div><small id="tOiAt"></small></div>
      <div class="t-oi-cards" id="tOiCards">${['Positions', ...(src ? ['OI Change (1h)', 'OI Change (4h)', 'OI Change (12h)', 'OI Change (24h)'] : [])].map((k) => `<div class="t-kv"><small>${k}</small><b class="num">—</b></div>`).join('')}</div>
      <div class="t-oi-ch-h"><h4>Historical ${esc(name)} ${src ? 'Futures OI' : 'Price'}</h4>
        <span class="t-lg"><i style="background:var(--brand)"></i>${esc(name)} Price</span>${src ? '<span class="t-lg"><i style="background:var(--up)"></i>Open Interest</span>' : ''}
        <div class="t-rng" role="tablist">${Object.entries(OI_RANGE).map(([k, v]) => `<button type="button" data-oir="${k}" class="${k === oiRange ? 'on' : ''}">${v[2]}</button>`).join('')}</div></div>
      <div class="t-oi-chart" id="tOiChart"><div class="t-oi-msg">Loading…</div></div>
      <h4 class="t-oi-sub">Market snapshot</h4><div class="t-oi-snap" id="tOiSnap"></div></div>`;
    snapshotKv();
    const venuePx = src || 'hyperliquid';
    Promise.all([
      src ? F.oiHistory(m, S.venue, per, n + 1) : Promise.resolve(null),
      src ? F.oiHistory(m, S.venue, '15m', 97) : Promise.resolve(null),
      F.priceHistory(venuePx, m, per, n + 1),
    ]).then(([oi, oi24, pxs]) => {
      if (nr !== dataSeq) return;
      const c = S.ctx[m.hl] || {}, last = oi && oi.rows[oi.rows.length - 1];
      const now = last || (c.oi ? { usd: c.oi * (c.mark || 0), qty: c.oi } : null);
      const ch = (k) => { const r = oi24 && oi24.rows; if (!r || r.length <= k) return null; const a = r[r.length - 1 - k].usd, b = r[r.length - 1].usd; return a ? (b / a - 1) * 100 : null; };
      $('tOiCards').innerHTML = `<div class="t-kv"><small>Positions</small><b class="num">${now ? big(now.usd) : '—'}</b><p class="num">${now ? '≈ ' + qtyBig(now.qty) + ' ' + esc(m.base) : ''}</p></div>`
        + (src ? [[4, '1h'], [16, '4h'], [48, '12h'], [96, '24h']].map(([k, l]) => { const v = ch(k); return `<div class="t-kv"><small>OI Change (${l})</small><b class="num ${cls(v)}">${pct(v)}</b></div>`; }).join('') : '');
      $('tOiAt').textContent = 'Last updated: ' + when(last ? last.t : Date.now());
      oiChart($('tOiChart'), m, pxs || [], oi ? oi.rows : null, per);
    }).catch((e) => {
      if (nr !== dataSeq) return;
      dataKey = '';
      $('tOiChart').innerHTML = `<div class="t-oi-msg">Data unavailable right now (${esc(e.message)}).</div>`;
    });
  }
  function snapshotKv() {
    const el = $('tOiSnap');
    if (!el) return;
    const m = S.m, t = S.tk, c = S.ctx[m.hl] || {};
    el.innerHTML = [
      kv('Mark price', px(m, t.mark || c.mark)), kv('24h change', `<span class="${cls(t.chg)}">${pct(t.chg)}</span>`),
      kv('24h volume', big(t.vol || c.vol)),
      kv('Funding (1h)', ok(t.funding) ? (t.funding * 100).toFixed(4) + '%' : '—', 'Exchange funding rate, for reference. PTF positions do not pay funding.'),
      kv('Spread', $('tSpread').textContent), kv('Bid / ask depth', `${$('tBidD').textContent} / ${$('tAskD').textContent}`),
    ].join('');
  }
  $('tData').addEventListener('click', (e) => {
    const b = e.target.closest('[data-oir]');
    if (b && b.dataset.oir !== oiRange) { oiRange = b.dataset.oir; drawData(true); }
  });
  /* Two-axis chart: open interest (area, left axis) and price (line, right axis). */
  function oiChart(el, m, pxs, oi, per) {
    const W = Math.max(320, el.clientWidth), H = 300, L = 62, R = 64, T = 12, B = 28;
    const t0 = Math.min(...(oi && oi.length ? [oi[0].t] : []), pxs.length ? pxs[0].timestamp : Infinity);
    const t1 = Math.max(...(oi && oi.length ? [oi[oi.length - 1].t] : []), pxs.length ? pxs[pxs.length - 1].timestamp : 0);
    if (!(t1 > t0)) { el.innerHTML = '<div class="t-oi-msg">No data for this range.</div>'; return; }
    const X = (t) => L + ((t - t0) / (t1 - t0)) * (W - L - R);
    const rng = (vs) => { const lo = Math.min(...vs), hi = Math.max(...vs), p = (hi - lo) * 0.08 || hi * 0.01 || 1; return [lo - p, hi + p]; };
    const pr = rng(pxs.map((k) => k.close)), Yp = (v) => T + (1 - (v - pr[0]) / (pr[1] - pr[0])) * (H - T - B);
    const or = oi && oi.length ? rng(oi.map((r) => r.usd)) : null, Yo = (v) => T + (1 - (v - or[0]) / (or[1] - or[0])) * (H - T - B);
    const grid = [], ticks = 6;
    for (let i = 0; i <= ticks; i++) {
      const y = T + (i / ticks) * (H - T - B);
      grid.push(`<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" class="g"/>`);
      if (or) grid.push(`<text x="${L - 8}" y="${y + 4}" text-anchor="end">${big(or[1] - (i / ticks) * (or[1] - or[0]))}</text>`);
      grid.push(`<text x="${W - R + 8}" y="${y + 4}">${px(m, pr[1] - (i / ticks) * (pr[1] - pr[0]))}</text>`);
    }
    const day = per !== '15m';
    for (let i = 0; i <= 7; i++) {
      const t = t0 + (i / 7) * (t1 - t0), d = new Date(t);
      const s = day ? d.toLocaleDateString('en-GB', tzo({ day: '2-digit', month: 'short' })) : d.toLocaleTimeString('en-GB', tzo({ hour: '2-digit', minute: '2-digit', hour12: false }));
      grid.push(`<text x="${X(t)}" y="${H - 8}" text-anchor="middle">${s}</text>`);
    }
    let oiSvg = '';
    if (or) {
      const line = oi.map((r, i) => `${i ? 'L' : 'M'}${X(r.t).toFixed(1)},${Yo(r.usd).toFixed(1)}`).join('');
      oiSvg = `<path d="${line}L${X(oi[oi.length - 1].t).toFixed(1)},${H - B}L${X(oi[0].t).toFixed(1)},${H - B}Z" class="oa"/><path d="${line}" class="ol"/>`;
    }
    const pLine = pxs.map((k, i) => `${i ? 'L' : 'M'}${X(k.timestamp).toFixed(1)},${Yp(k.close).toFixed(1)}`).join('');
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Open interest and price history">
      <defs><linearGradient id="tOiGrad" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="var(--up)" stop-opacity=".28"/><stop offset="1" stop-color="var(--up)" stop-opacity="0"/></linearGradient></defs>
      ${grid.join('')}${oiSvg}<path d="${pLine}" class="pl"/><line class="xh" y1="${T}" y2="${H - B}" x1="-10" x2="-10"/></svg><div class="t-oi-tip" hidden></div>`;
    const svg = el.querySelector('svg'), xh = svg.querySelector('.xh'), tip = el.querySelector('.t-oi-tip');
    const near = (arr, t, k) => { let best = null, bd = Infinity; for (const a of arr) { const d = Math.abs(k(a) - t); if (d < bd) { bd = d; best = a; } } return best; };
    svg.addEventListener('mousemove', (e) => {
      const r = svg.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * W;
      if (x < L || x > W - R) { tip.hidden = true; xh.setAttribute('x1', -10); xh.setAttribute('x2', -10); return; }
      const t = t0 + ((x - L) / (W - L - R)) * (t1 - t0), k = near(pxs, t, (a) => a.timestamp), o = oi && near(oi, t, (a) => a.t);
      const tx = X(k ? k.timestamp : t);
      xh.setAttribute('x1', tx); xh.setAttribute('x2', tx);
      tip.innerHTML = `<b>${when(k ? k.timestamp : t)}</b>${o ? `<span><i style="background:var(--up)"></i>Open interest <b class="num">${big(o.usd)}</b></span>` : ''}<span><i style="background:var(--brand)"></i>Price <b class="num">${k ? px(m, k.close) : '—'}</b></span>`;
      tip.hidden = false;
      const left = (tx / W) * r.width;
      tip.style.left = Math.min(r.width - tip.offsetWidth - 4, Math.max(4, left + 12)) + 'px';
    });
    svg.addEventListener('mouseleave', () => { tip.hidden = true; xh.setAttribute('x1', -10); xh.setAttribute('x2', -10); });
  }
  new ResizeObserver(() => { if (cTab === 'data' && $('tOiChart')) { dataKey = ''; drawData(true); } }).observe($('tData'));

  /* ---------- Info ---------- */
  // CoinGecko ids for crypto markets; other markets get a short overview of our own.
  const CG = { BTC: 'bitcoin', ETH: 'ethereum', SOL: 'solana', XRP: 'ripple', LTC: 'litecoin', DOGE: 'dogecoin', BNB: 'binancecoin', ADA: 'cardano', AVAX: 'avalanche-2', LINK: 'chainlink', SUI: 'sui', HYPE: 'hyperliquid' };
  const ABOUT = {
    XAUUSD: 'Gold priced in US dollars per troy ounce. Central banks hold it as a reserve asset and traders use it as a hedge against inflation, currency weakness and market stress. It tends to react to real interest rates, the US dollar and geopolitical risk.',
    XAGUSD: 'Silver priced in US dollars per troy ounce. It trades partly as a precious metal alongside gold and partly as an industrial metal used in electronics and solar panels, so it usually moves more sharply than gold.',
    XPTUSD: 'Platinum priced in US dollars per troy ounce. Most demand comes from catalytic converters, industry and jewellery, and supply is concentrated in South Africa and Russia, which makes the price sensitive to mining and car-industry news.',
    USOIL: 'West Texas Intermediate, the US benchmark crude oil, priced in US dollars per barrel. It reacts to OPEC+ decisions, US inventory data, refinery demand and the global growth outlook.',
    UKOIL: 'Brent crude, the international oil benchmark from the North Sea, priced in US dollars per barrel. Around two thirds of the world’s physically traded crude is priced against it.',
    NATGAS: 'US natural gas (Henry Hub) priced in US dollars per million British thermal units. Weather, storage reports and LNG exports drive it, and it is one of the most volatile commodity markets.',
    SPX500: 'The S&P 500 index of 500 large US companies, the most followed measure of the US stock market. Technology, healthcare and financials carry the largest weights.',
    NAS100: 'The Nasdaq 100 index of the 100 largest non-financial companies listed on the Nasdaq. It is heavily weighted towards technology and tends to move more than the broader market.',
    JPN225: 'The Nikkei 225 index of leading companies listed in Tokyo, priced in yen points. It is sensitive to the yen exchange rate, exports and Bank of Japan policy.',
    EURUSD: 'The euro against the US dollar, the most traded currency pair in the world. It moves with the interest-rate gap between the European Central Bank and the Federal Reserve and with economic data from both regions.',
    GBPUSD: 'The British pound against the US dollar, often called “Cable”. Bank of England decisions, UK inflation and US data drive it.',
    USDJPY: 'The US dollar against the Japanese yen. The gap between US and Japanese interest rates drives it, and the yen often strengthens in risk-off moves.',
  };
  let infoKey = '', infoSeq = 0;
  function conditionsKv(m) {
    return [
      kv('Leverage', '1:' + m.max_lev, 'Set for each market, the same on every account. Margin is shared across the account.'),
      kv('Contract size', `1 lot = ${fx(m.contract, 0)} ${m.base}`, 'Lots count toward the exposure cap of your account.'),
      kv('Trading fee', S.fee.toFixed(3) + '% per side', 'Charged on the order value when a position opens and when it closes.'),
      kv('Trading hours', m.cls === 'crypto' ? '24/7' : 'Mon–Fri', m.cls === 'crypto' ? 'On weekends with the Weekend Trading add-on.' : 'Closed Saturday and Sunday (server time). Open positions are valued at the Friday close.'),
      kv('Prices', 'Hyperliquid', 'Orders, TP/SL and stop-outs settle at Hyperliquid prices.'),
    ].join('');
  }
  const stat = (k, v) => `<div class="t-st"><span>${k}</span><b class="num">${v}</b></div>`;
  const plain = (html) => (new DOMParser().parseFromString(html || '', 'text/html').body.textContent || '').trim();
  const LINK_ICO = {
    web: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    paper: '<path d="M4 5h6a2 2 0 0 1 2 2v12a2 2 0 0 0-2-2H4zM20 5h-6a2 2 0 0 0-2 2v12a2 2 0 0 1 2-2h6z"/>',
    code: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4M14 5l-4 14"/>',
    chain: '<path d="M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9"/>',
    x: '<path d="M4 4l16 16M20 4 4 20"/>',
  };
  function drawInfo(force) {
    const m = S.m, key = m.sym;
    if (!force && key === infoKey) { const c = $('tInfoCond'); if (c) c.innerHTML = conditionsKv(m); return; }
    infoKey = key;
    const nr = ++infoSeq, id = m.cls === 'crypto' && CG[m.base];
    const head = (rank, tags, links) => `<div class="t-in-h">${mIcon(m).replace('class="mi', 'class="mi lg')}<div><div class="t-in-name"><h3>${esc(m.name)}</h3><span>${esc(m.cls === 'crypto' ? m.base : m.sym)}</span>${rank ? `<em>Rank #${rank}</em>` : `<em>${CLS[m.cls]}</em>`}</div>
      ${tags.length ? `<div class="t-in-tags">${tags.map((t) => `<span>${esc(t)}</span>`).join('')}</div>` : ''}</div>
      ${links.length ? `<div class="t-in-links">${links.map(([k, u, t]) => `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${t}" aria-label="${t}"><svg viewBox="0 0 24 24">${LINK_ICO[k]}</svg></a>`).join('')}</div>` : ''}</div>`;
    const body = (h, about, stats1, stats2, credit) => `<div class="t-inf">${h}<div class="t-in-grid">
      <section><h4>Overview</h4><div class="t-in-about">${about}</div></section>
      <section>${stats1 ? `<h4>Market Statistics</h4>${stats1}` : ''}<h4>Price Statistics</h4><div id="tInfoPx">${stats2 || '<p class="t-oi-msg">Loading…</p>'}</div></section></div>
      <h4>Trading at PTF</h4><div class="t-in-cond" id="tInfoCond">${conditionsKv(m)}</div>${credit ? `<p class="t-in-credit">${credit}</p>` : ''}</div>`;
    if (!id) {
      $('tInfo').innerHTML = body(head(null, [], []), `<p>${esc(ABOUT[m.sym] || m.name)}</p>`, '', '', '');
      F.priceHistory('hyperliquid', m, '1d', 366).then((d) => {
        if (nr !== infoSeq || !d.length) return;
        const last = d[d.length - 1].close, back = (n) => { const k = d[d.length - 1 - n]; return k ? (last / k.close - 1) * 100 : null; };
        const yr = d.slice(-365), hi = Math.max(...yr.map((k) => k.high)), lo = Math.min(...yr.map((k) => k.low));
        const t = d[d.length - 1];
        $('tInfoPx').innerHTML = [stat('Day High', px(m, t.high)), stat('Day Low', px(m, t.low)),
          stat('7d Change', `<span class="${cls(back(7))}">${pct(back(7))}</span>`), stat('30d Change', `<span class="${cls(back(30))}">${pct(back(30))}</span>`),
          stat('52-Week High', px(m, hi)), stat('52-Week Low', px(m, lo))].join('');
      }).catch(() => { if (nr === infoSeq) $('tInfoPx').innerHTML = '<p class="t-oi-msg">Price history unavailable right now.</p>'; });
      return;
    }
    $('tInfo').innerHTML = body(head(null, [], []), '<p class="t-oi-msg">Loading…</p>', '', '', '');
    F.coinInfo(id).then((c) => {
      if (nr !== infoSeq) return;
      const md = c.market_data || {}, u = (o) => o && o.usd, L = c.links || {};
      const links = [
        L.homepage && L.homepage[0] && ['web', L.homepage[0], 'Website'],
        L.whitepaper && ['paper', L.whitepaper, 'Whitepaper'],
        L.repos_url && L.repos_url.github && L.repos_url.github[0] && ['code', L.repos_url.github[0], 'Source code'],
        L.blockchain_site && L.blockchain_site.find(Boolean) && ['chain', L.blockchain_site.find(Boolean), 'Explorer'],
        L.twitter_screen_name && ['x', 'https://x.com/' + L.twitter_screen_name, 'X'],
      ].filter((x) => x && /^https:\/\//.test(x[1]));
      const paras = plain(c.description && c.description.en).split(/\r?\n\s*\r?\n/).filter(Boolean).slice(0, 3);
      const sup = (v) => (ok(v) && v ? qtyBig(v) : '—');
      const ath = u(md.ath), athD = md.ath_date && md.ath_date.usd;
      $('tInfo').innerHTML = body(
        head(c.market_cap_rank, (c.categories || []).filter(Boolean).slice(0, 6), links),
        paras.map((p) => `<p>${esc(p)}</p>`).join('') || `<p>${esc(m.name)}</p>`,
        [stat('Market Cap', big(u(md.market_cap))), stat('Fully Diluted Value', big(u(md.fully_diluted_valuation))),
          stat('Circulating Supply', sup(md.circulating_supply)), stat('Total Supply', sup(md.total_supply)),
          stat('Maximum Supply', sup(md.max_supply)), stat('Market Cap Rank', c.market_cap_rank ? '#' + c.market_cap_rank : '—'),
          stat('Launch Date', c.genesis_date ? new Date(c.genesis_date).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '—')].join(''),
        [stat('24h High', px(m, u(md.high_24h))), stat('24h Low', px(m, u(md.low_24h))),
          stat('7d Change', `<span class="${cls(md.price_change_percentage_7d)}">${pct(md.price_change_percentage_7d)}</span>`),
          stat('30d Change', `<span class="${cls(md.price_change_percentage_30d)}">${pct(md.price_change_percentage_30d)}</span>`),
          stat('1y Change', `<span class="${cls(md.price_change_percentage_1y)}">${pct(md.price_change_percentage_1y)}</span>`),
          stat('All-Time High', `${px(m, ath)}${athD ? ` <small>${new Date(athD).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</small>` : ''}`),
          stat('All-Time Low', px(m, u(md.atl)))].join(''),
        'Coin data: CoinGecko');
    }).catch(() => {
      if (nr !== infoSeq) return;
      infoKey = '';
      $('tInfo').innerHTML = body(head(null, [], []), `<p>${esc(m.name)}</p>`, '', '<p class="t-oi-msg">Coin data unavailable right now.</p>', '');
    });
  }

  /* =====================================================================
     MARKET STREAM
     ===================================================================== */
  /* All socket data goes through requestAnimationFrame: at most one render
     per frame (busy markets send dozens of trades a second), and in a hidden tab the
     browser pauses rAF, so nothing paints then. */
  let strm = null, bookRaf = 0, tradesRaf = 0, tickRaf = 0, barRaf = 0;
  /* The live candle glides to each new price (about 120 ms, easing out) instead of
     jumping, and its wick grows with it, as on Bybit. A new candle starts at once; a
     price that arrives mid-glide continues from where the candle is. */
  const GLIDE_MS = 120;   // short enough that the candle never trails the price
  let shownBar = null, glide = null, glideRaf = 0;
  function pushBar(k) {
    if (!barCb) return;
    if (closedBar(S.m, k.timestamp, F.MS[S.interval])) return;   // no live candle on a closed market
    // New candle: close the last one at its final price, start the new one without a glide.
    if (!shownBar || shownBar.timestamp !== k.timestamp || REDUCED) {
      if (glide && shownBar && shownBar.timestamp !== k.timestamp) barCb(glide.to);
      glide = null;
      shownBar = k;
      if (!barRaf) barRaf = requestAnimationFrame(() => { barRaf = 0; if (barCb && shownBar) barCb(shownBar); });
      return;
    }
    glide = { from: shownBar, to: k, t0: performance.now() };
    if (!glideRaf) glideRaf = requestAnimationFrame(glideStep);
  }
  function glideStep(now) {
    glideRaf = 0;
    if (!glide || !barCb) return;
    const { from, to, t0 } = glide;
    const f = Math.min(1, Math.max(0, (now - t0) / GLIDE_MS)), e = 1 - Math.pow(1 - f, 3);
    const c = from.close + (to.close - from.close) * e;
    const bar = f >= 1 ? to : { ...to, close: c, high: Math.max(from.high, c), low: Math.min(from.low, c) };
    shownBar = bar;
    barCb(bar);
    if (f < 1) glideRaf = requestAnimationFrame(glideStep); else glide = null;
  }
  /* The live candle follows the mid quote, the way MT5 and cTrader draw from bid
     ticks. A Hyperliquid candle moves only when a trade prints, and on FX, metals
     and indices that is a few prints a minute: the last bar sat flat, then jumped.
     The mid between the best bid and ask moves with every requote and carries the
     full price precision (5 decimals on EUR/USD, where trades step by 0.0001).
     Hyperliquid's own candle still brings the volume and the traded range. */
  function tickBar(p) {
    if (!barCb || !lastBar || !(p > 0)) return;
    p = Math.round(p * 1e8) / 1e8;   // (bid + ask) / 2 leaves float dust such as 4048.8500000000004
    const step = F.MS[S.interval], now = Date.now();
    if (closedBar(S.m, now, step)) return;   // weekend on a closed market: the chart ends at Friday's close
    if (now >= lastBar.timestamp + step) {
      // Next bar only on the exact boundary: daily and weekly bars don't start
      // on epoch multiples, and after a hidden tab the exchange candle fills the gap.
      if (now >= lastBar.timestamp + 2 * step) return;
      lastBar = { timestamp: lastBar.timestamp + step, open: p, high: p, low: p, close: p, volume: 0 };
    } else if (now < lastBar.timestamp) return;
    else lastBar = { ...lastBar, high: Math.max(lastBar.high, p), low: Math.min(lastBar.low, p), close: p };
    pushBar(lastBar);
  }
  // Read-only hook for the UI checks in .tools: the last bar the chart was given.
  window.PTFTerm = {
    bar: () => lastBar,
    shown: () => shownBar,   // the live candle as drawn (mid-glide)
    tradeBox: () => (tipH ? tradeBox(tipH) : null),
    // closed-trade markers in #tChart pixels: [{ id, a: entry {x, y}, b: exit {x, y} }]
    marks: () => {
      if (!chart) return null;
      const d = chart.getDataList(), out = [];
      tradeOv.forEach(({ id }, hid) => {
        const ov = (chart.getOverlays({ id }) || [])[0];
        if (!ov) return;
        const xy = ov.points.map((pt) => { const c = chart.convertToPixel({ dataIndex: barIndexAt(d, pt.timestamp), value: pt.value }, { paneId: 'candle_pane', absolute: true }); return c && { x: Math.round(c.x), y: Math.round(c.y) }; });
        out.push({ id: hid, a: xy[0], b: xy[1], lit: !!(ov.extendData && ov.extendData.hover) });
      });
      return out;
    },
    // visible bars as [first, last] timestamps
    // trade markers vs candle centres: [{ entry ts, bar ts, marker x, candle centre x }]
    snap: () => {
      if (!chart) return null;
      const d = chart.getDataList(), out = [];
      tradeOv.forEach(({ id }) => {
        const o = chart.getOverlays({ id })[0] || chart.getOverlayById && chart.getOverlayById(id);
        const ov = Array.isArray(o) ? o[0] : o;
        if (!ov) return;
        ov.points.forEach((pt) => {
          const i = barIndexAt(d, pt.timestamp), k = d[i];
          const want = k && chart.convertToPixel({ timestamp: k.timestamp, value: pt.value }, { paneId: 'candle_pane' });
          out.push({ t: new Date(pt.timestamp).toISOString().slice(11, 19), bar: k && new Date(k.timestamp).toISOString().slice(11, 19), idx: i, centreX: want && Math.round(want.x) });
        });
      });
      return out;
    },
    // open-position rings: candle it sits on and that candle's centre x (chart coordinates)
    rings: () => {
      if (!chart) return null;
      const d = chart.getDataList();
      return Object.entries(posLines).map(([id, L]) => {
        const k = d[barIndexAt(d, L.opened)];
        const c = k && chart.convertToPixel({ timestamp: k.timestamp, value: L.entry }, { paneId: 'candle_pane', absolute: true });
        return { id, opened: new Date(L.opened).toISOString().slice(11, 19), bar: k && new Date(k.timestamp).toISOString().slice(11, 19), centreX: c && Math.round(c.x) };
      });
    },
    vis: () => { if (!chart) return null; const r = chart.getVisibleRange(), d = chart.getDataList(); return [d[Math.max(0, Math.floor(r.from))], d[Math.min(d.length - 1, Math.ceil(r.to) - 1)]].map((k) => k && k.timestamp); },
  };
  function mergeBar(k) {
    if (!barCb || closedBar(S.m, k.timestamp, F.MS[S.interval])) return;
    if (lastBar && k.timestamp === lastBar.timestamp) lastBar = { ...lastBar, high: Math.max(lastBar.high, k.high), low: Math.min(lastBar.low, k.low), volume: k.volume };
    else if (!lastBar || k.timestamp > lastBar.timestamp) lastBar = k;
    else return;
    pushBar(lastBar);
  }
  function restream() {
    if (strm) strm.close();
    S.book = { bids: [], asks: [] }; S.top = [0, 0]; S.trades = []; S.tk = {};
    shownBar = null; glide = null;
    clearMeasure();
    stopTpsl();
    $('tSpread').textContent = '—'; $('tSpreadPct').textContent = '—'; sideSpread();
    renderBook(); renderTrades(); renderTicker();
    if (chart) {
      lastBar = null;
      chart.setStyles({ candle: { tooltip: { title: { template: `${S.sym} · ${INT_LBL[S.interval]} · ${venueLbl()}` } } } });
      reloadChart();
    }
    /* Thin markets (FX, metals, JPN225): the chart follows the spot feed kept by the
       server (see /api/terminal/candles), polled every 2 s. Where that feed carries the
       broker's bid/ask (S.bq), orders fill on it, so the ticket, spread, mark and book
       show it too and the exchange's book, ticks and tape are left out. */
    const spot = !!S.m.sampled;
    S.bq = null;
    srcNote();
    strm = F.stream(S.venue, S.m, S.interval, {
      book: (b, a) => { if (S.bq) return; S.book = { bids: b, asks: a }; drawBook(); },
      top: (b, a) => { if (S.bq) return; S.top = [b, a]; drawBook(); if (!spot) tickBar((b + a) / 2); },
      trades: (list) => {
        if (S.bq) return;
        S.trades = list.concat(S.trades).sort((x, y) => y.t - x.t).slice(0, 80);
        if (!tradesRaf) tradesRaf = requestAnimationFrame(() => { tradesRaf = 0; renderTrades(); });
      },
      candle: (k) => { if (!spot) mergeBar(k); },
      ticker: (t) => { S.tk = { ...S.tk, ...t }; if (!tickRaf) tickRaf = requestAnimationFrame(() => { tickRaf = 0; renderTicker(); }); },
    });
    strm.group(S.group);
    spotPoll(spot);
  }
  /* Spot feed for thin markets: the last two bars of the open interval every 2 s. The
     server keeps them fresh from its own feed; the browser never talks to the provider. */
  let spotT = 0, spotSeq = 0;
  function spotPoll(on) {
    clearInterval(spotT); spotT = 0;
    if (!on) return;
    const seq = ++spotSeq;
    const tick = async () => {
      if (document.hidden || !barCb || seq !== spotSeq) return;
      try {
        const int = S.interval, days = int === '1d' || int === '1w';
        // The server builds bars up to 4h (and sends no quote for 1D/1W): there the live
        // candle follows the last 1m close, as the toolbar price does.
        const d = await (await fetch(`/api/terminal/candles?symbol=${S.sym}&interval=${days ? '1m' : int}&limit=2`)).json();
        // An interval switch doesn't restream: a poll sent before it carries the old interval's bars.
        if (seq !== spotSeq || int !== S.interval || !d.candles) return;
        if (d.quote) {
          const was = !!S.bq;
          S.bq = d.quote;
          S.top = [d.quote.bid, d.quote.ask];
          S.book = { bids: [[d.quote.bid, 0]], asks: [[d.quote.ask, 0]] };
          if (!was) { S.trades = []; renderTrades(); srcNote(); }
          drawBook(); renderTicker();
        }
        if (days) { const k = d.candles[d.candles.length - 1]; if (k) tickBar(k.close); return; }
        d.candles.forEach((k) => {
          if (!lastBar) return;
          if (k.timestamp === lastBar.timestamp) lastBar = { ...k, volume: lastBar.volume };
          else if (k.timestamp > lastBar.timestamp) lastBar = k;
          else return;
          pushBar(lastBar);
        });
      } catch (e) {}
    };
    tick(); spotT = setInterval(tick, 2000);
  }
  const drawBook = () => { if (!bookRaf) bookRaf = requestAnimationFrame(() => { bookRaf = 0; renderBook(); sideSpread(); updateTicket(); }); };
  // Live spread between the Buy and Sell buttons (best ask − best bid); amber when unusually wide.
  function sideSpread() {
    const el = $('tSideSpr'), [b, a] = S.top;
    const v = a && b && a >= b ? a - b : null, t = v == null ? '—' : px(S.m, v);
    const w = v != null && v / ((a + b) / 2) > 0.0005;
    const n = el.querySelector('b');
    if (n.textContent !== t) n.textContent = t;
    el.classList.toggle('wide', w);
    el.title = v == null ? 'Live spread' : `Live spread: ${t} (${((v / ((a + b) / 2)) * 100).toFixed(4)}%) on ${venueLbl()}`;
  }
  let hlState = 'connecting', latency = null;
  F.onHlState((s) => { hlState = s; renderConn(); });
  F.onLatency((l) => { latency = l; renderConn(); });
  function renderConn() {
    const st = hlState;
    const el = $('tConn');
    el.className = 't-conn ' + (st === 'open' ? 'ok' : st === 'closed' ? 'bad' : '');
    el.querySelector('b').textContent = st === 'open' ? 'Connected' : st === 'closed' ? 'Reconnecting' : 'Connecting';
    $('tLat').textContent = st === 'open' && latency != null ? latency + 'ms' : '';
  }

  /* Broker quote instead of a book: best bid and ask (fills go there), no depth. */
  function renderQuote() {
    const m = S.m, q = S.bq;
    const row = (p, k) => `<div class="t-row t-bqrow ${k}"><i></i><span>${px(m, p)}</span><span>—</span><span>—</span></div>`;
    $('tAsks').innerHTML = row(q.ask, 'ask');
    $('tBids').innerHTML = row(q.bid, 'bid') + `<p class="t-bqnote">${q.live ? 'Broker quote. Orders fill at this bid / ask.' : 'Broker quote is reconnecting. Orders wait until it is live again.'}</p>`;
    $('tSpread').textContent = px(m, q.ask - q.bid);
    $('tSpreadPct').textContent = (((q.ask - q.bid) / ((q.ask + q.bid) / 2)) * 100).toFixed(5) + '%';
    $('tBidD').textContent = '—'; $('tAskD').textContent = '—';
    $('tBidBar').style.flexGrow = 1; $('tAskBar').style.flexGrow = 1;
  }

  /* ---------- market bar ---------- */
  function markPx() {
    if (frozen(S.m) && S.wclose[S.m.sym]) return S.wclose[S.m.sym];
    const [b, a] = S.top;
    if (S.bq) return (S.bq.bid + S.bq.ask) / 2;
    return S.tk.mark || (b && a ? (b + a) / 2 : S.mids[S.m.hl]) || null;
  }
  /* ---------- weekend: market closed ----------
     S.weekend comes from the server (/api/terminal/markets, re-read every minute) and the
     Weekend Trading add-on from the account; the rule is market_closed() in terminal.py. */
  const frozen = (m) => !!m && S.weekend && m.cls !== 'crypto';
  function closedWhy(m) {
    if (!S.weekend || !m) return null;
    if (m.cls !== 'crypto') return 'Market closed for the weekend. It reopens Monday 00:00 server time. Open positions can be closed from the Positions tab at Friday\'s closing price.';
    if (!(S.st && S.st.account.weekend_trading)) return 'Crypto trades on weekends only on accounts with the Weekend Trading add-on.';
    return null;
  }
  // What the server still accepts on a closed market: close-only orders, but on a weekend-frozen
  // market not as a market order (that would fill on Hyperliquid's live book).
  const closedOk = (m) => $('tReduce').checked && (m.cls === 'crypto' || S.kind !== 'market');
  const wkFail = {};
  function loadWkClose(m) {
    if (!frozen(m) || m.sym in S.wclose || Date.now() - (wkFail[m.sym] || 0) < 60000) return;
    S.wclose[m.sym] = 0;
    fetch('/api/terminal/weekend-close?symbol=' + encodeURIComponent(m.sym))
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d && d.price) { S.wclose[m.sym] = d.price; if (S.m === m) { renderTicker(); updateTicket(); } } else { delete S.wclose[m.sym]; wkFail[m.sym] = Date.now(); }
      })
      .catch(() => { delete S.wclose[m.sym]; wkFail[m.sym] = Date.now(); });
  }
  function renderClosed() {
    const m = S.m, why = closedWhy(m);
    $('tClosed').hidden = !why;
    if (why) { $('tClosed').title = why; $('tClosed').textContent = m.cls === 'crypto' ? 'Weekend: add-on only' : 'Market closed'; }
    const blocked = !!why && !closedOk(m);
    $('tClosedNote').hidden = !blocked;
    if (blocked) $('tClosedNote').textContent = why;
    // A guest keeps a working button: it opens the connect window, the note says the rest.
    if (!$('tGo').classList.contains('busy')) $('tGo').disabled = blocked && !!S.token;
    root.classList.toggle('t-frozen', frozen(m));
    root.classList.toggle('t-frozen-lock', frozen(m) && !!S.token);   // guests keep the quick buttons (they open sign-in)
    loadWkClose(m);
  }
  function renderTicker() {
    const m = S.m, c = S.ctx[m.hl] || {};
    const mark = markPx();
    $('tMark').textContent = px(m, mark);
    const chg = ok(S.tk.chg) ? S.tk.chg : c.prev && mark ? (mark / c.prev - 1) * 100 : null;
    $('tChg').textContent = pct(chg);
    $('tChg').className = 'num ' + cls(chg);
    // Open interest and volume are Hyperliquid's own numbers: shown for crypto only.
    $('tOiBox').hidden = $('tVolBox').hidden = m.cls !== 'crypto';
    $('tOi').textContent = big(S.tk.oiUsd || (c.oi && c.mark ? c.oi * c.mark : null));
    $('tVol').textContent = big(S.tk.vol || c.vol);
    if (mark) document.title = `${px(m, mark)} | ${m.sym} · Trade`;
  }
  // Where prices and fills come from, for the market on screen (the broker quote arrives with the first 2 s poll).
  function srcNote() {
    const m = S.m;
    const note = S.bq ? 'Prices and fills come from the broker quote (bid / ask).'
      : m.sampled ? 'The chart follows the spot feed. The order book and fills come from Hyperliquid.'
        : 'Prices, the order book and fills come from Hyperliquid.';
    $('tSrc').textContent = note;
    $('tFillNote').textContent = note + ` Leverage on ${m.sym} is 1:${m.max_lev}, the same on every account. Margin is shared across the account; if equity falls to half of the margin in use, open positions are closed (stop-out).`;
  }
  function renderMarketHead() {
    const m = S.m;
    $('tSymIc').innerHTML = mIcon(m);
    $('tSymName').textContent = m.sym;
    $('tMaxLev').textContent = '1:' + m.max_lev;      // leverage written as across PTF (1:100), not "100×"
    srcNote();
    $('tEstLev').textContent = '1:' + m.max_lev;
    $('tSizeUnitLbl').textContent = unitLbl();
    $('tGo').textContent = (S.side === 'buy' ? 'Buy / Long ' : 'Sell / Short ') + baseName(m);
    buildBookCtl();
    renderInfo();
  }
  const baseName = (m) => (m.cls === 'crypto' ? m.base : m.sym);

  /* ---------- market switch ---------- */
  function setMarket(sym, push) {
    if (!BY[sym] || sym === S.sym) return;
    S.sym = sym; S.m = BY[sym];
    if (!F.venuesFor(S.m).includes(S.venue)) S.venue = 'hyperliquid';
    S.group = null;
    if (push !== false) history.replaceState(null, '', '/trade/' + sym);
    renderMarketHead();
    restream();
    renderStrip();
    resetTicket();
    renderTables();
  }

  /* =====================================================================
     BOOK AND TRADES
     ===================================================================== */
  function buildBookCtl() {
    const m = S.m;
    const t = Math.pow(10, -Math.min(m.px_dec, 6));
    groupOpts = [1, 10, 100, 1000].map((k) => +(t * k).toFixed(Math.max(0, m.px_dec)));
    groupFit = groupOpts.length;
    fillGroups();
    $('tUnit').innerHTML = `<option value="base"${S.bookUnit === 'base' ? ' selected' : ''}>${esc(m.base)}</option><option value="usd"${S.bookUnit === 'usd' ? ' selected' : ''}>USD</option>`;
    const u = S.bookUnit === 'usd' ? 'USD' : m.base;
    $('tBhSize').textContent = `Size (${u})`;
    $('tBhTot').textContent = `Total (${u})`;
    $('tThSize').textContent = `Size (${u})`;
  }
  let groupOpts = [], groupFit = 0;
  function fillGroups() {
    const opts = groupOpts.slice(0, groupFit);
    const g = opts.includes(S.group) ? S.group : (S.group && S.group > opts[opts.length - 1] ? opts[opts.length - 1] : opts[0]);
    $('tGroup').innerHTML = opts.map((x) => `<option value="${x}"${x === g ? ' selected' : ''}>${x}</option>`).join('');
    if (g !== S.group) { S.group = g; if (strm) strm.group(g); }
  }
  /* Binance and Bybit send the book at the finest tick only (up to 1000 levels), so a
     step the data can't fill with rows is hidden; Hyperliquid aggregates on its side. */
  function fitGroups() {
    if (!strm || strm.aggregates || !groupOpts.length) return;
    const { bids, asks } = S.book;
    if (bids.length < 2 || asks.length < 2) return;
    const span = Math.min(bids[0][0] - bids[bids.length - 1][0], asks[asks.length - 1][0] - asks[0][0]);
    const fit = Math.max(1, groupOpts.filter((g) => span / g >= Math.max(10, bookRows)).length);
    // Only shrinks (until the next market/venue switch), so a step doesn't blink in and out.
    if (fit < groupFit) { groupFit = fit; fillGroups(); }
  }
  $('tGroup').onchange = (e) => { S.group = +e.target.value; strm.group(S.group); renderBook(); };
  $('tUnit').onchange = (e) => { S.bookUnit = e.target.value; buildBookCtl(); renderBook(); renderTrades(); };
  function grouped(levels, side) {
    const g = S.group || 0, out = new Map();
    levels.forEach(([p, q]) => {
      const k = g ? (side === 'bid' ? Math.floor(p / g + 1e-9) * g : Math.ceil(p / g - 1e-9) * g) : p;
      const key = k.toFixed(8);
      out.set(key, (out.get(key) || 0) + q);
    });
    return [...out].map(([k, q]) => [+k, q]).sort((a, b) => (side === 'bid' ? b[0] - a[0] : a[0] - b[0]));
  }
  // Book row count from a ResizeObserver: reading clientHeight every frame after
  // DOM writes forced a page layout recalculation.
  let bookRows = 0;
  new ResizeObserver(() => { const h = $('tAsks').clientHeight; if (h) { bookRows = Math.max(5, Math.floor(h / 21)); renderBook(); } }).observe($('tAsks'));
  /* Book rows stay in the DOM; only numbers and bars change. Rebuilding innerHTML
     every frame swapped the row under the cursor and the highlight flickered. */
  const setTxt = (n, v) => { if (n.textContent !== v) n.textContent = v; };
  function fillBook(el, rows, m, sd, max) {
    while (el.children.length < rows.length) {
      const r = document.createElement('div');
      r.className = 't-row';
      r.innerHTML = '<i></i><span></span><span></span><span></span>';
      el.appendChild(r);
    }
    while (el.children.length > rows.length) el.lastElementChild.remove();
    rows.forEach(([p, q, t], i) => {
      const r = el.children[i], [bar, a, b, c] = r.children;
      r.dataset.px = p;
      const w = ((t / max) * 100).toFixed(1) + '%';
      if (bar.style.width !== w) bar.style.width = w;
      setTxt(a, px(m, p)); setTxt(b, fx(q, sd)); setTxt(c, fx(t, sd));
    });
  }
  function renderBook() {
    const m = S.m, el = $('tAsks');
    if (!S.tk.mark) renderTicker();
    if (!el.offsetParent) return;          // book hidden (phone, Trades tab) — it draws once shown
    if (S.bq) return renderQuote();
    if (el.querySelector('.t-bqrow')) { el.innerHTML = ''; $('tBids').innerHTML = ''; }   // left over from a broker-quoted market
    fitGroups();
    const rows = bookRows || 11;
    const asks = grouped(S.book.asks, 'ask').slice(0, rows), bids = grouped(S.book.bids, 'bid').slice(0, rows);
    const val = (p, q) => (S.bookUnit === 'usd' ? notional(m, q, p) : q);
    const sd = S.bookUnit === 'usd' ? 0 : Math.min(m.qty_dec, 4);
    let ca = 0, cb = 0;
    const aRows = asks.map(([p, q]) => { ca += val(p, q); return [p, val(p, q), ca]; });
    const bRows = bids.map(([p, q]) => { cb += val(p, q); return [p, val(p, q), cb]; });
    const max = Math.max(ca, cb) || 1;
    fillBook(el, aRows.slice().reverse(), m, sd, max);
    fillBook($('tBids'), bRows, m, sd, max);
    const [b, a] = S.top;
    if (a && b) {
      $('tSpread').textContent = px(m, a - b);
      $('tSpreadPct').textContent = (((a - b) / ((a + b) / 2)) * 100).toFixed(5) + '%';
    }
    const sum = (ca + cb) || 1;
    $('tBidD').textContent = ((cb / sum) * 100).toFixed(1) + '%';
    $('tAskD').textContent = ((ca / sum) * 100).toFixed(1) + '%';
    $('tBidBar').style.flexGrow = cb / sum;
    $('tAskBar').style.flexGrow = ca / sum;
  }
  [$('tAsks'), $('tBids')].forEach((el) => el.addEventListener('click', (e) => {
    const r = e.target.closest('[data-px]');
    if (!r) return;
    if (S.kind === 'market') setKind('limit');
    $('tPx').value = px(S.m, +r.dataset.px).replace(/,/g, '');
    updateTicket();
  }));
  const TIME = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  function renderTrades() {
    const el = $('tTrades');
    if (S.bq) {
      // Broker-quoted market: the exchange tape trades at other prices than our fills.
      if (!el.querySelector('.t-bq')) el.innerHTML = '<div class="t-empty t-bq">Prices on this market come from the broker quote. There is no public trade tape.</div>';
      return;
    }
    if (el.querySelector('.t-bq')) el.innerHTML = '';
    if (!el.offsetParent && S.trades.length) return;    // hidden — it draws after the tab switches
    const m = S.m, sd = S.bookUnit === 'usd' ? 0 : Math.min(m.qty_dec, 4), list = S.trades.slice(0, 60);
    while (el.children.length < list.length) {
      const r = document.createElement('div');
      r.className = 't-row';
      r.innerHTML = '<span></span><span></span><span></span>';
      el.appendChild(r);
    }
    while (el.children.length > list.length) el.lastElementChild.remove();
    list.forEach((t, i) => {
      const [a, b, c] = el.children[i].children, k = t.side === 'buy' ? 'up' : 'dn';
      if (a.className !== k) a.className = k;
      setTxt(a, px(m, t.px));
      setTxt(b, fx(S.bookUnit === 'usd' ? notional(m, t.sz, t.px) : t.sz, sd));
      setTxt(c, TIME.format(t.t));
    });
  }
  $$('[data-btab]').forEach((b) => b.addEventListener('click', () => {
    tabOn($$('[data-btab]'), (x) => x === b);
    $$('[data-bpane]').forEach((p) => p.classList.toggle('on', p.dataset.bpane === b.dataset.btab));
    renderBook(); renderTrades();
  }));

  /* =====================================================================
     TICKER BAR, SEARCH, FOOTER
     ===================================================================== */
  const mid = (m) => { const v = S.mids[m.hl]; return v != null ? +v : (S.ctx[m.hl] || {}).mid || null; };
  const chg24 = (m) => { const c = S.ctx[m.hl] || {}, p = mid(m); return c.prev && p ? (p / c.prev - 1) * 100 : null; };
  // No context (not arrived yet) = "—", not "$0" — sorting treats it as zero.
  const vol24 = (m) => { const v = (S.ctx[m.hl] || {}).vol; return v == null ? null : v; };
  function sorted(mode) {
    let list = MKTS.slice();
    if (mode === 'trending') list.sort((a, b) => Math.abs(chg24(b) || 0) - Math.abs(chg24(a) || 0));
    else if (mode === 'volume') list.sort((a, b) => vol24(b) - vol24(a));
    else if (mode === 'watch') list = list.filter((m) => S.watch.includes(m.sym));
    return list;
  }
  const MODES = { trending: 'Trending', volume: 'Top Volume', watch: 'Watchlist', all: 'All markets' };
  /* Ticker bar: when the market order hasn't changed, swap only prices and
     changes in the existing buttons (no icon rebuild every 250 ms). */
  let stripT = 0, stripKey = '';
  function renderStrip() {
    if (stripT) return;
    stripT = setTimeout(() => {
      stripT = 0;
      if (document.hidden) return;          // returning to the tab redraws anyway
      const el = $('tTicker'), list = sorted(S.tickMode);
      const key = S.tickMode + '|' + S.sym + '|' + list.map((m) => m.sym).join(',');
      if (key === stripKey && el.children.length === list.length) {
        list.forEach((m, i) => {
          const [p, ch] = el.children[i].querySelectorAll('.num'), c = chg24(m);
          const pt = px(m, mid(m)), ct = pct(c);
          if (p.textContent !== pt) p.textContent = pt;
          if (ch.textContent !== ct) { ch.textContent = ct; ch.className = 'num ' + cls(c); }
        });
        return;
      }
      stripKey = key;
      $('tTickModeLbl').textContent = MODES[S.tickMode];
      el.innerHTML = list.map((m) => {
        const c = chg24(m);
        return `<button class="t-ti${m.sym === S.sym ? ' on' : ''}" type="button" data-sym="${m.sym}">${mIcon(m, true)}<b>${m.sym}</b><span class="num">${px(m, mid(m))}</span><span class="num ${cls(c)}">${pct(c)}</span></button>`;
      }).join('') || '<span class="t-ti" style="color:var(--muted)">Star markets in search to build a watchlist.</span>';
    }, 250);
  }
  $('tTicker').addEventListener('click', (e) => { const b = e.target.closest('[data-sym]'); if (b) setMarket(b.dataset.sym); });
  $('tTickMode').onclick = () => {
    const keys = Object.keys(MODES);
    S.tickMode = keys[(keys.indexOf(S.tickMode) + 1) % keys.length];
    ls.set('pf_term_tick', S.tickMode);
    renderStrip();
  };
  $('tTickPrev').onclick = () => { $('tTicker').scrollLeft -= 360; };
  $('tTickNext').onclick = () => { $('tTicker').scrollLeft += 360; };

  /* Broker-quoted markets (FX, metals, JPN225) price from the broker on the server; the
     strip, search and live PnL take the same mids, not the exchange's. */
  S.bmids = {};
  async function loadQuotes() {
    if (document.hidden) return;
    try {
      const q = (await (await fetch('/api/terminal/quotes')).json()).quotes || {};
      S.bmids = {};
      for (const k in q) if (BY_COIN[k]) { S.bmids[k] = (q[k].bid + q[k].ask) / 2; S.mids[k] = S.bmids[k]; }
      renderStrip();
      if (S.st) renderLivePnl();
    } catch (e) {}
  }
  /* Every 3 s only when broker prices matter right now: a broker-quoted market on screen,
     an open position or order on one, or the search open; otherwise every 30 s (the
     ticker strip). The market on screen also gets its quote with the 2 s candle tail. */
  let quotesAt = 0;
  const quotesNeeded = () => {
    const bq = (sym) => { const m = BY[sym]; return !!(m && m.sampled); };
    return (S.m && S.m.sampled) || !$('tSearch').hidden
      || !!(S.st && (S.st.positions.some((p) => bq(p.symbol)) || S.st.orders.some((o) => bq(o.symbol))));
  };
  loadQuotes(); quotesAt = Date.now();
  setInterval(() => {
    if (Date.now() - quotesAt < (quotesNeeded() ? 3000 : 30000)) return;
    quotesAt = Date.now(); loadQuotes();
  }, 1000);
  F.allMids((mids) => {
    for (const k in mids) if (BY_COIN[k] && !(k in S.bmids)) S.mids[k] = +mids[k];
    renderStrip();
    if (S.st) renderLivePnl();
    // Search refreshes prices at most every half second (mids arrive twice per tick: main exchange and xyz).
    if (!$('tSearch').hidden && !searchT) searchT = setTimeout(() => { searchT = 0; if (!$('tSearch').hidden) searchPrices(); }, 500);
  });
  let searchT = 0;
  async function loadCtx() {
    try {
      S.ctx = await F.contexts();
      renderStrip(); renderTicker();
      if (!$('tSearch').hidden) searchPrices();     // list open on arrival (?list=all) — volumes at once
    } catch (e) {}
  }
  loadCtx();
  setInterval(() => { if (!document.hidden) loadCtx(); }, 30000);   // two big requests — not in a hidden tab

  // market search
  let sCat = 'all', sIdx = 0, sList = [];
  // Prices in the open list: only numbers in existing rows (a full rebuild every
  // half second flickered the highlight under the cursor and lost clicks).
  function searchPrices() {
    const rows = $('tSearchList').querySelectorAll('.t-sr[data-sym]');
    if (rows.length !== sList.length || [...rows].some((r, i) => r.dataset.sym !== sList[i].sym)) { renderSearch(); return; }
    rows.forEach((r, i) => {
      const m = sList[i], c = chg24(m), [p, ch, v] = r.querySelectorAll('.num'), ct = pct(c);
      setTxt(p, px(m, mid(m)));
      if (ch.textContent !== ct) { ch.textContent = ct; ch.className = 'num ' + cls(c); }
      setTxt(v, big(vol24(m)));
    });
  }
  function renderSearch() {
    const q = $('tSearchIn').value.trim().toLowerCase();
    $('tSearchCats').innerHTML = [['all', 'All'], ['watch', 'Watchlist'], ...Object.entries(CLS)].map(([k, l]) => `<button type="button" data-cat="${k}" class="${k === sCat ? 'on' : ''}">${l}</button>`).join('');
    sList = MKTS.filter((m) => (sCat === 'all' || (sCat === 'watch' ? S.watch.includes(m.sym) : m.cls === sCat))
      && (!q || m.sym.toLowerCase().includes(q) || m.name.toLowerCase().includes(q)));
    sIdx = Math.min(sIdx, Math.max(0, sList.length - 1));
    $('tSearchList').innerHTML = sList.map((m, i) => {
      const c = chg24(m), st = S.watch.includes(m.sym);
      return `<div class="t-sr${i === sIdx ? ' on' : ''}" data-sym="${m.sym}"><div class="nm">${mIcon(m)}<b>${m.sym}</b><small>${esc(m.name)}</small></div><span class="num">${px(m, mid(m))}</span><span class="num ${cls(c)}">${pct(c)}</span><span class="num vol">${big(vol24(m))}</span><button type="button" class="star${st ? ' on' : ''}" data-star="${m.sym}" aria-label="Watchlist"><svg viewBox="0 0 24 24"><path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/></svg></button></div>`;
    }).join('') || '<p class="t-empty">No markets match.</p>';
  }
  function toggleWatch(sym) {
    S.watch = S.watch.includes(sym) ? S.watch.filter((x) => x !== sym) : S.watch.concat(sym);
    ls.set('pf_term_watch', JSON.stringify(S.watch));
  }
  function openSearch(first) {
    $('tSearchIn').value = typeof first === 'string' ? first : ''; sCat = 'all'; sIdx = 0; renderSearch(); openModal('tSearch');
    // Focus at once: the next keys of a fast "xauusd" land in the field, not on the page.
    $('tSearchIn').focus(); setTimeout(() => $('tSearchIn').focus(), 30);
  }
  $('tSym').onclick = () => openSearch();
  $('tSearchBtn').onclick = () => openSearch();
  $('tSearchIn').oninput = () => { sIdx = 0; renderSearch(); };
  $('tSearchCats').addEventListener('click', (e) => { const b = e.target.closest('[data-cat]'); if (b) { sCat = b.dataset.cat; sIdx = 0; renderSearch(); } });
  $('tSearchList').addEventListener('click', (e) => {
    const st = e.target.closest('[data-star]');
    if (st) { e.stopPropagation(); toggleWatch(st.dataset.star); renderSearch(); renderStrip(); return; }
    const r = e.target.closest('[data-sym]');
    if (r) { closeModal(); setMarket(r.dataset.sym); }
  });
  $('tSearchIn').addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { sIdx = Math.min(sList.length - 1, sIdx + 1); renderSearch(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { sIdx = Math.max(0, sIdx - 1); renderSearch(); e.preventDefault(); }
    else if (e.key === 'Enter' && sList[sIdx]) { closeModal(); setMarket(sList[sIdx].sym); }
  });
  document.addEventListener('keydown', (e) => { if (e.key === '/' && !e.target.closest('input,textarea') && !modalOpen) { e.preventDefault(); openSearch(); } });
  /* Typing with no field focused, as in TradingView: a letter opens the market search with
     it; a digit starts an interval ("5" → 5m, "15", "4h", "1d", "1w"; 60 and 240 minutes
     become 1h and 4h), applied on Enter or after a short pause, Esc cancels. With
     Keyboard trading on, B / S / X / R keep trading. */
  let intBuf = '', intT = 0, intEl = null;
  const INT_OK = ['1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d', '1w'];
  const INT_NAME = { '1m': '1 minute', '3m': '3 minutes', '5m': '5 minutes', '15m': '15 minutes', '30m': '30 minutes', '1h': '1 hour', '4h': '4 hours', '1d': '1 day', '1w': '1 week' };
  function intParse(v) {
    const m = /^(\d+)([mhdw]?)$/.exec(v);
    if (!m) return null;
    let n = +m[1], u = m[2] || 'm';
    if (u === 'm' && n >= 60 && n % 60 === 0) { n /= 60; u = 'h'; }
    if (u === 'h' && n >= 24 && n % 24 === 0) { n /= 24; u = 'd'; }
    const k = n + u;
    return INT_OK.includes(k) ? k : null;
  }
  function intShow() {
    if (!intEl) { intEl = document.createElement('div'); intEl.className = 't-intbox'; intEl.setAttribute('role', 'status'); $('tChart').appendChild(intEl); }
    const k = intParse(intBuf);
    intEl.innerHTML = `<b>${esc(intBuf)}</b><small>${k ? INT_NAME[k] : 'Not available'}</small>`;
    intEl.classList.toggle('bad', !k);
    intEl.hidden = false;
  }
  function intDone(apply) {
    clearTimeout(intT);
    const k = apply && intParse(intBuf);
    intBuf = '';
    if (intEl) intEl.hidden = true;
    if (k && k !== S.interval) setInterval_(k);
  }
  document.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.repeat || modalOpen) return;
    if (e.target.closest('input,textarea,select,[contenteditable]')) return;
    if (intBuf) {
      if (e.key === 'Enter') { e.preventDefault(); return intDone(true); }
      if (e.key === 'Escape') { e.preventDefault(); return intDone(false); }
      if (e.key === 'Backspace') { e.preventDefault(); intBuf = intBuf.slice(0, -1); if (!intBuf) return intDone(false); intShow(); clearTimeout(intT); intT = setTimeout(() => intDone(true), 1500); return; }
      if (/^[0-9]$/.test(e.key) || (/^[mhdw]$/i.test(e.key) && !/[mhdw]$/.test(intBuf))) {
        e.preventDefault(); intBuf += e.key.toLowerCase(); intShow(); clearTimeout(intT); intT = setTimeout(() => intDone(true), 1500); return;
      }
      intDone(false);
    }
    if (e.key.length !== 1 || !/^[a-z0-9]$/i.test(e.key)) return;
    if (/^[0-9]$/.test(e.key)) { e.preventDefault(); intBuf = e.key; intShow(); intT = setTimeout(() => intDone(true), 1500); return; }
    if (PREF.keys && 'bsxr'.includes(e.key.toLowerCase())) return;
    e.preventDefault();
    openSearch(e.key);
  });

  // footer: market lists and calculator
  const flist = (list, star) => list.map((m) => { const c = chg24(m); return `<button type="button" class="fl" data-sym="${m.sym}">${mIcon(m, true)}<b>${m.sym}</b><span class="num">${px(m, mid(m))}</span><span class="num ${cls(c)}">${pct(c)}</span></button>`; }).join('') || `<p class="t-hint" style="padding:10px">${star ? 'Star markets in search to build a watchlist.' : 'Loading…'}</p>`;
  dropdown($('tFTickers'), $('tFTickersMenu'), (mn) => { mn.innerHTML = flist(MKTS); });
  dropdown($('tFTop'), $('tFTopMenu'), (mn) => { mn.innerHTML = flist(sorted('volume').slice(0, 12)); });
  dropdown($('tFWatch'), $('tFWatchMenu'), (mn) => { mn.innerHTML = flist(sorted('watch'), true); });
  ['tFTickersMenu', 'tFTopMenu', 'tFWatchMenu'].forEach((id) => $(id).addEventListener('click', (e) => { const b = e.target.closest('[data-sym]'); if (b) { $(id).hidden = true; setMarket(b.dataset.sym); } }));
  $('tFTickIc').innerHTML = '';
  dropdown($('tFCalc'), $('tCalcMenu'), (mn) => {
    const eq = S.st ? S.st.account.equity : 100000;
    mn.innerHTML = `<h6 style="padding:0">Position size calculator · ${S.m.sym}</h6>
      <label class="t-fld"><span>Account equity</span><div class="t-in"><input id="cEq" inputmode="decimal" value="${eq.toFixed(0)}"><em>USD</em></div></label>
      <label class="t-fld"><span>Risk per trade</span><div class="t-in"><input id="cRisk" inputmode="decimal" value="1"><em>%</em></div></label>
      <label class="t-fld"><span>Entry</span><div class="t-in"><input id="cEn" inputmode="decimal" value="${(markPx() || 0).toFixed(S.m.px_dec)}"><em>USD</em></div></label>
      <label class="t-fld"><span>Stop loss</span><div class="t-in"><input id="cSl" inputmode="decimal" placeholder="price"><em>USD</em></div></label>
      <div class="row"><span>Size</span><b class="num" id="cOut">—</b></div><div class="row"><span>Lots</span><b class="num" id="cLots">—</b></div><div class="row"><span>Value</span><b class="num" id="cVal">—</b></div>`;
  });
  // Listeners once, outside menu filling — before, every open added another one.
  $('tCalcMenu').addEventListener('input', () => {
    const eqv = numOf($('cEq').value), r = numOf($('cRisk').value) / 100, en = numOf($('cEn').value), sl = numOf($('cSl').value);
    if (!(eqv && r && en && sl && sl !== en)) { ['cOut', 'cLots', 'cVal'].forEach((id) => ($(id).textContent = '—')); return; }
    const risk = eqv * r;
    const q = S.m.quote_inverse ? (risk * sl) / Math.abs(en - sl) : risk / Math.abs(en - sl);
    $('cOut').textContent = qtyF(S.m, q) + ' ' + S.m.base;
    $('cLots').textContent = lotsF(q / S.m.contract);
    $('cVal').textContent = usd(notional(S.m, q, en));
  });
  $('tCalcMenu').addEventListener('click', (e) => e.stopPropagation());

  /* =====================================================================
     ORDER TICKET
     ===================================================================== */
  // Order types: a stop-limit waits for its trigger (`price`), then rests as a limit at
  // `limit_price`; once triggered its line on the chart is the limit.
  const KIND = { market: 'Market', limit: 'Limit', stop: 'Stop Market', stop_limit: 'Stop Limit' };
  const ordPx = (o) => (o.kind === 'stop_limit' && o.triggered ? o.limit_price : o.price);
  const ordTag = (o) => `${o.kind === 'limit' || (o.kind === 'stop_limit' && o.triggered) ? 'Limit' : o.kind === 'stop_limit' ? 'Stop limit' : 'Stop'} ${o.side}`;
  function setKind(k) {
    S.kind = k;
    const adv = k === 'stop' || k === 'stop_limit';
    $$('[data-ot]').forEach((b) => b.classList.toggle('on', b.dataset.ot === (adv ? 'adv' : k)));
    $('tAdvLbl').textContent = adv ? KIND[k] : 'Advanced';
    $('tPxRow').hidden = k === 'market';
    $('tPxLbl').textContent = k === 'limit' ? 'Limit price' : 'Trigger price';
    $('tLpxRow').hidden = k !== 'stop_limit';
    $('tExpRow').hidden = k === 'market';
    if (k !== 'market' && !$('tPx').value) { const p = markPx(); if (p) $('tPx').value = p.toFixed(S.m.px_dec); }
    if (k === 'stop_limit' && !$('tLpx').value) $('tLpx').value = $('tPx').value;
    updateTicket();
  }
  /* Expiry of a pending order: empty = good till cancelled; false = custom date missing or past. */
  function expiryIso() {
    const v = $('tExp').value;
    if (!v) return null;
    const t = v === 'c' ? wallToMs($('tExpAt').value) : Date.now() + +v * 3600e3;
    return t > Date.now() + 60e3 ? new Date(t).toISOString() : false;
  }
  $('tExp').onchange = () => {
    const c = $('tExp').value === 'c', el = $('tExpAt');
    el.hidden = !c;
    if (c && !el.value) el.value = new Date(Date.now() + 864e5).toLocaleString('sv-SE', tzo({ hour12: false })).replace(' ', 'T').slice(0, 16);
  };
  // "2026-11-30T14:00" read as wall time in the picked time zone (the table shows expiry in it too).
  function wallToMs(s) {
    const m = /^(\d+)-(\d+)-(\d+)T(\d+):(\d+)/.exec(s || '');
    if (!m) return NaN;
    const guess = Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5]);
    const offAt = (t) => { const w = new Date(t).toLocaleString('sv-SE', tzo({ hour12: false })); const q = /^(\d+)-(\d+)-(\d+) (\d+):(\d+):(\d+)/.exec(w); return Date.UTC(+q[1], q[2] - 1, +q[3], +q[4] % 24, +q[5], +q[6]) - Math.floor(t / 1000) * 1000; };
    let t = guess - offAt(guess);
    t = guess - offAt(t);
    return t;
  }
  $$('.t-otabs > [data-ot]').forEach((b) => b.addEventListener('click', () => setKind(b.dataset.ot)));
  dropdown($('tAdvBtn'), $('tAdvMenu'));
  $('tAdvMenu').addEventListener('click', (e) => { const b = e.target.closest('[data-adv]'); if (b) { $('tAdvMenu').hidden = true; setKind(b.dataset.adv); } });
  function setSide(s) {
    S.side = s;
    $$('[data-side]').forEach((b) => b.classList.toggle('on', b.dataset.side === s));
    $('tGo').className = 't-go ' + s;
    $('tGo').textContent = (s === 'buy' ? 'Buy / Long ' : 'Sell / Short ') + baseName(S.m);
    updateTicket();
  }
  $$('[data-side]').forEach((b) => b.addEventListener('click', () => setSide(b.dataset.side)));
  $('tPxMid').onclick = () => { const p = markPx(); if (p) { $('tPx').value = p.toFixed(S.m.px_dec); updateTicket(); } };
  /* Size field in the chosen unit: Lots → USD → base unit → Lots. */
  const UNITS = ['lots', 'usd', 'base'];
  const unitLbl = () => (S.unit === 'usd' ? 'USD' : S.unit === 'lots' ? 'Lots' : S.m.base);
  function toUnit(q) {
    if (!(q > 0)) return '';
    if (S.unit === 'usd') return notional(S.m, q, refPx()).toFixed(2);
    if (S.unit === 'lots') {
      // Down to the 0.01-lot step (so 100% never exceeds the cap); below 0.01 lots there is no order.
      const l = Math.floor((q / S.m.contract) * 100 + 1e-9) / 100;
      return l >= 0.01 ? l.toFixed(2) : '';
    }
    return q.toFixed(S.m.qty_dec);
  }
  $('tSizeUnit').onclick = () => {
    const q = orderQty();
    S.unit = UNITS[(UNITS.indexOf(S.unit) + 1) % UNITS.length];
    ls.set('pf_term_unit2', S.unit);
    $('tSizeUnitLbl').textContent = unitLbl();
    if (q > 0) $('tSize').value = toUnit(q);
    updateTicket();
  };
  function refPx() {
    if (S.kind === 'stop_limit') { const p = numOf($('tLpx').value); if (p) return p; }
    if (S.kind !== 'market') { const p = numOf($('tPx').value); if (p) return p; }
    if (frozen(S.m) && S.wclose[S.m.sym]) return S.wclose[S.m.sym];   // weekend: Friday's close, not Hyperliquid's live book
    const [b, a] = S.top;
    return (S.side === 'buy' ? a : b) || markPx() || 0;
  }
  function orderQty() {
    const v = numOf($('tSize').value);
    if (!v) return 0;
    return S.unit === 'usd' ? qtyFromUsd(S.m, v, refPx()) : S.unit === 'lots' ? v * S.m.contract : v;
  }
  /* 100% of the slider = the largest order the server accepts (terminal._check_open):
     free margin AND the account's lot cap (shared with Trade BOT). The account hedges:
     every order opens its own position, so an opposite position frees nothing. With
     Reduce Only the maximum is all opposite positions on this market together. */
  function maxQty() {
    if (!S.st) return 0;
    const a = S.st.account, m = S.m, p = refPx(), L = lev();
    if ($('tReduce').checked) return (S.st.positions || []).filter((x) => x.symbol === m.sym && x.side !== S.side).reduce((s, x) => s + x.qty, 0);
    const avail = a.available || 0;
    if (!p || !(avail > 0)) return 0;
    const byMargin = qtyFromUsd(m, (avail * L) / (1 + (S.fee / 100) * L), p);
    const cap = a.max_lots > 0 ? Math.max(0, a.max_lots - openLots(a)) * m.contract : Infinity;
    return Math.max(0, Math.min(byMargin, cap));
  }
  function setPct(p) {
    p = Math.max(0, Math.min(100, Math.round(p)));
    $('tPct').value = p; $('tPctIn').value = p;
    $('tSize').value = toUnit((maxQty() * p) / 100);
    updateTicket();
  }
  $('tPct').oninput = (e) => setPct(+e.target.value);
  $('tPctIn').onchange = (e) => setPct(+e.target.value || 0);
  $('tSize').oninput = () => { const mq = maxQty(), q = orderQty(); const p = mq ? Math.min(100, (q / mq) * 100) : 0; $('tPct').value = p; $('tPctIn').value = Math.round(p); updateTicket(); };
  $('tPx').oninput = updateTicket;
  $('tLpx').oninput = updateTicket;
  $('tReduce').onchange = updateTicket;
  $('tTpsl').onchange = () => { $('tTpslBox').hidden = !$('tTpsl').checked; updateTicket(); };
  [$('tTp'), $('tSl')].forEach((el) => (el.oninput = updateTicket));
  $('tSlipBtn').onclick = () => {
    const opts = [0.25, 0.5, 1, 2, 3, 5];
    S.slip = opts[(opts.indexOf(S.slip) + 1) % opts.length] || 1;
    ls.set('pf_term_slip', String(S.slip));
    updateTicket();
  };
  function resetTicket() {
    $('tSize').value = ''; $('tPx').value = ''; $('tLpx').value = ''; $('tTp').value = ''; $('tSl').value = '';
    $('tPct').value = 0; $('tPctIn').value = 0;
    if (S.kind !== 'market') setKind(S.kind);
    $('tSizeUnitLbl').textContent = unitLbl();
    updateTicket();
  }
  function updateTicket() {
    const m = S.m, q = orderQty(), p = refPx(), L = lev();
    const val = q > 0 ? notional(m, q, p) : 0;
    // Converter under the Size field: lots ⇄ base units (⇄ USD).
    $('tSizeHint').textContent = q > 0 ? `${lotsF(q / m.contract)} lots = ${qtyF(m, q)} ${m.base}${S.unit !== 'usd' && val ? ' ≈ ' + usd(val, 0) : ''}` : `1 lot = ${fx(m.contract, 0)} ${m.base}`;
    $('tEstPx').textContent = p ? px(m, p) : '—';
    $('tEstVal').textContent = val ? usd(val) : '—';
    $('tEstMargin').textContent = val ? usd(val / L) : '—';
    $('tSlip').textContent = S.kind === 'market' ? S.slip + '%' : '—';
    $('tFee').textContent = S.fee.toFixed(3) + '% / side';
    const tp = numOf($('tTp').value), sl = numOf($('tSl').value), ref = p || markPx();
    $('tTpPct').textContent = tp > 0 && ref ? pct(((S.side === 'buy' ? tp - ref : ref - tp) / ref) * 100 * L) : 'ROE';
    $('tSlPct').textContent = sl > 0 && ref ? pct(((S.side === 'buy' ? sl - ref : ref - sl) / ref) * 100 * L) : 'ROE';
    if (S.st) {
      const a = S.st.account;
      $('tCap').textContent = `${fx(openLots(a), 2)} / ${fx(a.max_lots, 2)} lots`;
    } else $('tCap').textContent = S.token ? '—' : '—';
    renderClosed();
  }
  // The lot cap is shared with Trade BOT: its open positions count too.
  const openLots = (a) => (a.open_lots || 0) + (a.other_lots || 0);
  let sending = false;
  async function submitOrder() {
    if (!S.token) return openModal('tReady');
    if (!S.st || !S.st.account.tradable) {
      return toast('This account cannot trade', (S.st && S.st.account.reason) || 'Choose an active challenge account.', true);
    }
    if (sending) return;
    const m = S.m, raw = orderQty();
    if (!(raw > 0)) return toast('Enter a size', 'Type an amount or use the slider.', true);
    // Volume in steps of 0.01 lots, minimum 0.01 (as on MT5); USD or units are rounded down to the step.
    const q = (Math.floor((raw / m.contract) * 100 + 1e-6) / 100) * m.contract;
    if (q / m.contract < 0.01 - 1e-9) return toast('Order too small', `Minimum size is 0.01 lots (${fx(0.01 * m.contract, Math.max(0, m.qty_dec))} ${m.base}).`, true);
    const body = {
      account_id: S.accId, symbol: m.sym, side: S.side, kind: S.kind, qty: +q.toFixed(Math.max(m.qty_dec, 2) + 2),
      reduce_only: $('tReduce').checked, max_slippage_pct: S.slip,
    };
    if (S.kind !== 'market') {
      body.price = numOf($('tPx').value);
      if (!body.price) return toast('Enter a price', S.kind === 'limit' ? 'Set the limit price for this order.' : 'Set the trigger price for this order.', true);
      if (S.kind === 'stop_limit') {
        body.limit_price = numOf($('tLpx').value);
        if (!body.limit_price) return toast('Enter a limit price', 'After the trigger the order rests as a limit at this price.', true);
      }
      const ex = expiryIso();
      if (ex === false) return toast('Check the expiry', 'Pick a date and time in the future.', true);
      if (ex) body.expires_at = ex;
    }
    if ($('tTpsl').checked) { const tp = numOf($('tTp').value), sl = numOf($('tSl').value); if (tp) body.tp = tp; if (sl) body.sl = sl; }
    sending = true;
    $('tGo').disabled = true;
    $('tGo').classList.add('busy');
    try {
      const st = await api('/api/terminal/orders', { method: 'POST', body: JSON.stringify(body) });
      applyState(st);
      const what = S.kind === 'market' ? 'Order filled' : 'Order placed';
      beep('fill');
      const z = st.order_history && st.order_history[0];
      toast(what, `${S.side === 'buy' ? 'Long' : 'Short'} ${lotsOf(m, body.qty)} (${qtyF(m, body.qty)} ${m.base}) ${m.sym}${z && z.fill_price && S.kind === 'market' ? ' at ' + px(m, z.fill_price) : body.price ? ' at ' + px(m, body.price) : ''}`);
      $('tSize').value = ''; $('tPct').value = 0; $('tPctIn').value = 0;
      updateTicket();
    } catch (e) {
      toast('Order rejected', e.message, true);
    } finally {
      sending = false;
      $('tGo').disabled = false;
      $('tGo').classList.remove('busy');
      renderClosed();
    }
  }
  $('tGo').onclick = () => submitOrder();

  /* =====================================================================
     ACCOUNT, SIGN-IN, STATE
     ===================================================================== */
  /* Several MT5 accounts stay signed in side by side, each with its own session. */
  function saveLogins() { if (!S.imp) ls.set('pf_term_logins', JSON.stringify(S.logins.filter((l) => !l.temp))); }
  function restoreLogins() {
    const m = /^#imp=(.+)$/.exec(location.hash);
    if (m) {
      S.imp = true;
      S.logins = [{ token: decodeURIComponent(m[1]) }];
      history.replaceState(null, '', location.pathname + location.search);
    } else {
      try { S.logins = JSON.parse(ls.get('pf_term_logins', '[]')) || []; } catch (e) { S.logins = []; }
    }
    const cur = S.logins.find((l) => l.id === S.accId) || S.logins[0];
    S.token = cur ? cur.token : null;
  }
  function clearView() {
    stateSeq++;
    S.st = null;
    S.closing.clear(); S.justClosed.clear();
    renderUser(); renderTables(); renderAccount(); drawLines(); updateTicket();
  }
  /* Removes one saved account. If it was the one in view, the next saved one takes over. */
  function dropLogin(token) {
    const gone = S.logins.find((l) => l.token === token);
    S.logins = S.logins.filter((l) => l.token !== token);
    if (gone) S.accounts = S.accounts.filter((a) => a.id !== gone.id);
    saveLogins();
    if (token !== S.token) { renderUser(); renderTables(); return; }
    const next = S.logins[0];
    S.token = next ? next.token : null;
    S.accId = next ? next.id : null;
    clearView();
    if (next) refresh(true);
  }
  function signOut(token) {
    const t = token || S.token;
    if (!t) return;
    fetch('/api/terminal/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + t } }).catch(() => {});
    dropLogin(t);
    toast('MT5 account disconnected');
  }
  function renderUser() {
    renderDock();
    $('tMMLogin').hidden = !!S.token;
    const a = S.accounts.find((x) => x.id === S.accId);
    $('tAccLbl').textContent = a ? `${a.login} · ${usd(a.balance, 0)}` : S.token ? 'Connecting…' : 'Not connected';
    $('tAccBtn').querySelector('.dot').classList.toggle('off', !(a && a.tradable));
  }
  const phaseLbl = (a) => (a.status === 'funded' || a.phase === 'funded' ? 'Funded' : a.phase === 'eval_2' ? 'Phase 2' : a.status === 'passed' ? 'Passed' : 'Phase 1');
  const statusLbl = (a) => (a.tradable ? 'Active' : a.status === 'failed' ? 'Breached' : a.status === 'passed' ? 'Passed' : 'Not tradable');

  async function loadAccounts() {
    if (!S.logins.length) { S.token = null; S.accounts = []; renderUser(); renderTables(); renderAccount(); return; }
    const res = await Promise.all(S.logins.map(async (l) => {
      try {
        const r = await fetch('/api/terminal/accounts', { headers: { Authorization: 'Bearer ' + l.token } });
        if (r.status === 401) return { l, gone: true };
        const d = await r.json();
        return { l, a: d.accounts && d.accounts[0] };
      } catch (e) { return { l, a: null }; }   // offline: keep the saved session, retry on the next load
    }));
    res.filter((x) => x.gone).forEach((x) => dropLogin(x.l.token));
    res.filter((x) => x.a).forEach((x) => { x.l.id = x.a.id; x.l.login = x.a.login; });
    saveLogins();
    S.accounts = res.filter((x) => x.a).map((x) => x.a);
    const cur = S.logins.find((l) => l.id === S.accId) || S.logins[0];
    S.token = cur ? cur.token : null;
    S.accId = cur ? cur.id : null;
    renderUser();
    if (S.accId) await refresh(); else { renderTables(); renderAccount(); }
  }
  function selectAccount(id) {
    if (id === S.accId && S.st) return;
    const l = S.logins.find((x) => x.id === id);
    if (!l) return;
    S.accId = id;
    S.token = l.token;
    ls.set('pf_term_acc', String(id));
    // The previous account's state goes at once: the ticket must not check margin or
    // status of the old account while an order would already go to the new one.
    clearView();
    refresh(true);
  }
  /* Each state response is numbered. A late read (poll sent before an order,
     an account switch or a sign-out) won't overwrite a newer one. */
  let refreshing = false, stateSeq = 0;
  async function refresh(force) {
    if (!S.token || !S.accId || (refreshing && !force)) return;
    refreshing = true;
    const nr = ++stateSeq, acc = S.accId;
    try {
      const st = await api('/api/terminal/state?account_id=' + acc);
      if (nr === stateSeq && acc === S.accId) setState(st);
    } catch (e) {} finally { refreshing = false; }
  }
  // State from an action response (order, close) — invalidates reads in flight.
  function applyState(st) { stateSeq++; setState(st); }
  function setState(st) {
    if (!S.token || !st || !st.account || st.account.id !== S.accId) return;
    const before = S.st;
    S.st = st;
    const a = S.accounts.find((x) => x.id === st.account.id);
    if (a) Object.assign(a, { balance: st.account.balance, status: st.account.status, tradable: st.account.tradable, phase: st.account.phase });
    if (before) {
      notifyFills(before, st);
      const open = new Set(st.positions.map((p) => p.id));
      before.positions.forEach((p) => { if (!open.has(p.id)) S.justClosed.add(p.id); });
    }
    S.closing.forEach((id) => { if (!st.positions.some((p) => p.id === id)) S.closing.delete(id); });
    S.fee = st.fee_pct;
    watchLimits(st);
    if (before && report && before.history[0] !== st.history[0] && (!before.history[0] || !st.history[0] || before.history[0].id !== st.history[0].id)) report = null;
    renderUser(); renderAccount(); renderTables(); drawLines(); updateTicket();
  }
  function notifyFills(a, b) {
    const was = new Set(a.positions.map((p) => p.id));
    const now = new Set(b.positions.map((p) => p.id));
    b.history.filter((h) => was.has(h.id) && !now.has(h.id) && ['tp', 'sl', 'liquidation', 'stop_out', 'breach', 'phase', 'admin'].includes(h.reason)).forEach((h) => {
      const L = { tp: 'Take profit hit', sl: 'Stop loss hit', liquidation: 'Position liquidated', stop_out: 'Stop-out: margin level too low', breach: 'Closed: account rule breached', phase: 'Phase passed: position closed', admin: 'Position closed by the PTF team' }[h.reason];
      signal(h.pnl < 0 ? 'bad' : 'good', L, `${h.symbol} ${sUsd(h.pnl)}`, h.pnl < 0);
    });
    b.positions.filter((p) => p.managed && !was.has(p.id)).forEach((p) => signal('fill', 'Position opened', `${p.symbol} ${p.side === 'buy' ? 'Long' : 'Short'} ${lotsF(p.lots)} lots`));
    b.history.filter((h) => h.managed && was.has(h.id) && !now.has(h.id) && h.reason === 'close' && !S.closing.has(h.id)).forEach((h) => signal(h.pnl < 0 ? 'bad' : 'good', 'Position closed', `${h.symbol} ${sUsd(h.pnl)}`, h.pnl < 0));
    const oldOpen = new Set(a.orders.map((o) => o.id));
    b.order_history.filter((o) => oldOpen.has(o.id) && o.status === 'filled').forEach((o) => signal('fill', 'Order filled', `${o.symbol} ${KIND[o.kind] || o.kind} ${o.side} at ${px(BY[o.symbol] || S.m, o.fill_price)}`));
    b.order_history.filter((o) => oldOpen.has(o.id) && o.status === 'expired').forEach((o) => toast('Order expired', `${o.symbol} ${KIND[o.kind] || o.kind} ${o.side} ${lotsOf(BY[o.symbol] || S.m, o.qty)}`));
    if (a.account.status !== b.account.status && b.account.status === 'failed') toast('Account closed', 'An account rule was breached. Check your dashboard for details.', true);
  }
  setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, 15000);
  // Back to the tab: account state, market context and ticker bar at once, not after the next cycle.
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') { refresh(); loadCtx(); renderStrip(); } });

  // live P&L in the browser (Hyperliquid mids, as on the server)
  function livePos() {
    if (!S.st) return [];
    return S.st.positions.filter((p) => !S.closing.has(p.id)).map((p) => {
      const m = BY[p.symbol];
      if (!m) return p;                     // market not in the terminal list: server price
      const closed = S.st && S.weekend && m.cls !== 'crypto';
      const mk = closed ? p.mark : (S.mids[m.hl] != null ? S.mids[m.hl] : p.mark);
      const pnl = mk != null ? pnlOf(m, p.side, p.qty, p.entry, mk) : p.pnl;
      return { ...p, mark: mk, pnl, roe: p.margin ? (pnl / p.margin) * 100 : null, value: mk ? notional(m, p.qty, mk) : p.value };
    });
  }
  let lastLive = 0;
  function renderLivePnl() {
    const t = performance.now();
    if (t - lastLive < 400) return;
    lastLive = t;
    renderAccount();
    if (S.ptab === 'positions') patchPositions();
    updatePosLines();
    checkTriggers();
  }
  // Each tick changes only price, value and P&L in existing rows. Rebuilding the whole
  // table every 400 ms swapped buttons mid-click and "Close" could fail to fire.
  function patchPositions() {
    const rows = $('tTable').querySelectorAll('tbody tr[data-pid]');
    const live = livePos();
    if (rows.length !== live.length || live.some((p, i) => rows[i].dataset.pid !== String(p.id))) { renderTables(); return; }
    live.forEach((p, i) => {
      const m = BY[p.symbol];
      const put = (f, txt, c) => {
        const td = rows[i].querySelector(`[data-f="${f}"]`);
        if (!td) return;
        if (td.textContent !== txt) td.textContent = txt;
        if (c != null) td.className = ('num ' + c).trim();
      };
      put('value', usd(p.value));
      put('mark', px(m, p.mark));
      put('pnl', `${sUsd(p.pnl)} (${pct(p.roe)})`, cls(p.pnl));
    });
  }
  // Price crossed TP/SL/limit — ask the server for a review at once (it decides).
  let trigT = 0;
  function checkTriggers() {
    if (!S.st || document.hidden || Date.now() - trigT < 4000) return;
    // A weekend-closed market triggers nothing (server prices it at Friday's) —
    // without this a crossed order asked the server every 4 s all weekend.
    const live = (m) => m && !(S.weekend && m.cls !== 'crypto');
    const hit = livePos().some((p) => live(BY[p.symbol]) && p.mark && ((p.side === 'buy' && ((p.tp && p.mark >= p.tp) || (p.sl && p.mark <= p.sl)))
      || (p.side === 'sell' && ((p.tp && p.mark <= p.tp) || (p.sl && p.mark >= p.sl)))))
      || S.st.orders.some((o) => { const m = BY[o.symbol]; const p = live(m) && S.mids[m.hl], v = ordPx(o); if (!p) return false; return o.kind === 'limit' || (o.kind === 'stop_limit' && o.triggered) ? (o.side === 'buy' ? p <= v : p >= v) : (o.side === 'buy' ? p >= v : p <= v); })
      || S.st.orders.some((o) => o.expires_at && Date.parse(o.expires_at) <= Date.now());
    if (hit) { trigT = Date.now(); refresh(); }
  }

  function renderAccount() {
    if (!S.st) {
      ['tMUsed', 'tMBal', 'tMAvail', 'tDayLeft', 'tDdLeft'].forEach((id) => ($(id).textContent = '—'));
      $('tMBar').style.width = '0';
      $('tAcLine').hidden = true;
      updateTicket();
      return;
    }
    const a = S.st.account, pos = livePos();
    const floating = pos.reduce((s, p) => s + (p.pnl || 0), 0);
    const eq = a.balance + floating + (a.other_floating || 0);
    const used = a.margin_used;
    $('tMUsed').textContent = usd(used);
    $('tMBar').style.width = Math.min(100, eq > 0 ? (used / eq) * 100 : 0) + '%';
    $('tMBal').textContent = usd(eq);
    $('tMAvail').textContent = usd(Math.max(0, eq - used));
    $('tDayLeft').textContent = usd(eq - a.metrics.daily_floor);
    $('tDdLeft').textContent = usd(eq - a.metrics.overall_floor);
    $('tDayLeft').className = 'num ' + (eq - a.metrics.daily_floor < a.size * 0.01 ? 'dn' : '');
    S.st.account.available = Math.max(0, eq - used);
    $('tAcLine').hidden = false;
    $('tAlBal').textContent = usd(a.balance);
    $('tAlEq').textContent = usd(eq);
    $('tAlMar').textContent = usd(used);
    $('tAlFree').textContent = usd(Math.max(0, eq - used));
    $('tAlLvl').textContent = used > 0 ? nf(0).format((eq / used) * 100) + '%' : '—';
    const al = $('tAlPnl');
    al.textContent = sUsd(floating);
    al.className = 'num ' + cls(floating);
  }

  /* ---------- chart lines ---------- */
  function drawLines() {
    if (!chart) return;
    chart.removeOverlay({ groupId: 'ptf' });
    drawTrades();             // also without state: after sign-out trades leave the chart
    const ts = lastBar ? lastBar.timestamp : Date.now();
    const up = csc('trBuy'), dn = csc('trSell'), acc = css('--acc'), warn = css('--warn');
    const line = (v, text, color, dod) => v && chart.createOverlay({ name: 'ptfLine', groupId: 'ptf', lock: true, points: [{ timestamp: ts, value: v }], extendData: { text, color, ...(dod || {}) } });
    if (csv('trAlerts')) S.alerts.filter((a) => a.sym === S.sym).forEach((a) => line(a.price, `Alert ${px(S.m, a.price)}`, css('--muted')));
    const was = posLines;
    posLines = {};            // before the sign-out return: otherwise the position chips stay on the chart
    if (!S.st) return;
    if (csv('trPos')) livePos().filter((p) => p.symbol === S.sym).forEach((p) => {
      // The line only; the label, live result and buttons are the HTML chip (placePosBtns).
      const id = line(p.entry, '', p.side === 'buy' ? up : dn, { pos: true });
      if (id) posLines[p.id] = { id, ts, entry: p.entry, side: p.side, lots: lotsOf(S.m, p.qty), opened: p.opened_at ? Date.parse(p.opened_at) : null, hotUntil: was[p.id] && was[p.id].hotUntil };
      if (csv('trTpsl') && !(tpslEd && tpslEd.id === p.id) && tpslVis.has(p.id)) {
        line(p.tp, 'TP ' + px(S.m, p.tp), acc);
        line(p.sl, `SL ${px(S.m, p.sl)}${p.trail ? ' · trailing' : ''}`, warn);
      }
    });
    if (csv('trOrd')) S.st.orders.filter((o) => o.symbol === S.sym).forEach((o) => line(S.ordDrag && S.ordDrag.id === o.id ? S.ordDrag.v : ordPx(o), `${ordTag(o)} ${lotsOf(S.m, o.qty)}`, o.side === 'buy' ? up : dn));
  }
  // Live result in the position chip (pips and USD, shown on hover): each price tick
  // changes only those two numbers.
  let posLines = {};
  /* A position's TP/SL lines show only while the pointer is on that position (its entry line
     or chip, or a tap on it on a phone) and stay while the pointer moves within the band from
     SL to TP, so their dots and × can be reached; leaving the band hides them again. */
  let tpslVis = new Set();
  function updTpslVis() {
    let pane = null;
    try { pane = chart.getSize('candle_pane'); } catch (e) {}
    // Only levels on screen count: an off-screen TP/SL would stretch the band past the pane's edge.
    const next = new Set(), yAt = (v) => { try { const c = chart.convertToPixel({ timestamp: lastBar ? lastBar.timestamp : Date.now(), value: v }, { paneId: 'candle_pane', absolute: true }); const y = c && c.y; return ok(y) && (!pane || (y > pane.top && y < pane.top + pane.height)) ? y : null; } catch (e) { return null; } };
    Object.keys(posLines).forEach((k) => {
      const id = +k, el = posBar.querySelector(`[data-pb="${id}"]`);
      if ((el && !el.hidden && el.classList.contains('on')) || (tpslEd && tpslEd.id === id)) return next.add(id);
      const p = posPtr && tpslVis.has(id) && S.st && S.st.positions.find((x) => x.id === id);
      if (!p) return;
      const ys = [p.entry, p.tp, p.sl].filter(Boolean).map(yAt).filter(ok);
      if (ys.length && posPtr.y >= Math.min(...ys) - 14 && posPtr.y <= Math.max(...ys) + 14) next.add(id);
    });
    if (next.size !== tpslVis.size || [...next].some((i) => !tpslVis.has(i))) { tpslVis = next; drawLines(); }
  }
  const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sgn = (v, d) => (ok(v) ? (v > 0 ? '+' : v < 0 ? '-' : '') + fx(Math.abs(v), d) : '—');
  function updatePosLines() {
    if (!chart || !S.st) return;
    livePos().filter((p) => p.symbol === S.sym).forEach((p) => {
      const L = posLines[p.id], el = L && posBar.querySelector(`[data-pb="${p.id}"]`);
      if (!el) return;
      const m = BY[p.symbol] || S.m, mk = p.mark;   // livePos: live mid, or Friday's mark at the weekend (as its USD)
      const pips = ok(mk) && ok(p.entry) ? ((mk - p.entry) * (p.side === 'buy' ? 1 : -1)) / pipOf(m) : null;
      const a = sgn(pips, 1), b = sgn(p.pnl, 2);
      const pe = el.querySelector('[data-pips]'), ue = el.querySelector('[data-usd]');
      if (pe && pe.textContent !== a) pe.textContent = a;
      if (ue && ue.textContent !== b) ue.textContent = b;
    });
  }

  /* The position on its entry line, as in cTrader. At rest: a chip in the side's colour at
     the left edge with the size and the direction ("0.10 lots ↑"), and a dot on the candle
     the position was opened on. With the pointer on the line (or after a tap on a phone) the
     chip opens up: live pips and USD, then Break-even, Trailing stop, Reverse and Close, and
     a TP and an SL handle above and below it (TP on the profit side) that start setting the
     levels on the chart. All of it is HTML over the chart; each frame it follows the line's
     y (scroll, zoom, price-scale changes) and hides when the line leaves the price pane. */
  const posBar = document.createElement('div');
  posBar.className = 't-posbtns';
  $('tChart').appendChild(posBar);
  const GRIP = '<svg class="g" viewBox="0 0 8 12" aria-hidden="true"><circle cx="2" cy="2" r="1"/><circle cx="6" cy="2" r="1"/><circle cx="2" cy="6" r="1"/><circle cx="6" cy="6" r="1"/><circle cx="2" cy="10" r="1"/><circle cx="6" cy="10" r="1"/></svg>';
  function placePosBtns() {
    const ids = Object.keys(posLines);
    const k = ids.map((id) => id + ':' + posLines[id].side + ':' + posLines[id].lots).join(',');
    if (posBar.dataset.k !== k) {
      posBar.dataset.k = k;
      const mgd = (id) => !!(S.st && S.st.positions.some((x) => x.id === +id && x.managed));
      posBar.innerHTML = ids.map((id) => {
        const L = posLines[id], buy = L.side !== 'sell';
        return `<div class="t-pb ${buy ? 'up' : 'dn'}" data-pb="${id}" hidden>
        <button type="button" class="t-pbh ${buy ? 'hi' : 'lo'}" data-pbt="tpsl" data-k="tp" title="Set take profit on the chart">${GRIP}TP</button>
        <button type="button" class="t-pbh ${buy ? 'lo' : 'hi'}" data-pbt="tpsl" data-k="sl" title="Set stop loss on the chart">${GRIP}SL</button>
        <span class="t-pbc"><b>${esc(L.lots)}<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${buy ? 'M12 20V5M5 12l7-7 7 7' : 'M12 4v15M5 12l7 7 7-7'}"/></svg></b><span class="t-pbx"><em>Pips: <span data-pips>—</span></em><em>USD: <span data-usd>—</span></em></span></span>
        <span class="t-pba">
        <button type="button" data-pbt="be" title="Move the stop to the entry price">BE</button>
        <button type="button" data-pbt="trail" title="Trailing stop">Trail</button>
        ${mgd(id) ? '' : '<button type="button" data-pbt="rev" title="Reverse position" aria-label="Reverse position"><svg viewBox="0 0 24 24"><path d="M7 4v14M3 14l4 4 4-4M17 20V6M13 10l4-4 4 4"/></svg></button>'}
        <button type="button" data-pbt="close" class="x" title="Close position" aria-label="Close position"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></span></div>`;
      }).join('')
        // Where it was opened: a dot on that candle at the entry price, under the chip.
        + ids.map((id) => `<i class="t-pring ${posLines[id].side === 'sell' ? 'dn' : 'up'}" data-pr="${id}" hidden></i>`).join('');
      updatePosLines();
    }
    if (!ids.length || !chart || cTab !== 'chart') { if (tpslVis.size) { tpslVis = new Set(); drawLines(); } return; }
    let pane = null;
    try { pane = chart.getSize('candle_pane'); } catch (e) {}
    const bars = chart.getDataList();
    ids.forEach((id) => {
      const L = posLines[id], el = posBar.querySelector(`[data-pb="${id}"]`), ring = posBar.querySelector(`[data-pr="${id}"]`);
      if (!L || !el) return;
      let y = null;
      try { const c = chart.convertToPixel({ timestamp: L.ts, value: L.entry }, { paneId: 'candle_pane', absolute: true }); y = c && c.y; } catch (e) {}
      const show = ok(y) && (!pane || (y > pane.top + 8 && y < pane.top + pane.height - 8));
      el.hidden = !show;
      if (ring) {
        let rx = null;
        const idx = L.opened ? barIndexAt(bars, L.opened) : null;
        if (show && idx != null) { try { const c = chart.convertToPixel({ dataIndex: idx, value: L.entry }, { paneId: 'candle_pane', absolute: true }); rx = c && c.x; } catch (e) {} }
        const inX = ok(rx) && rx > (pane ? pane.left : 0) + 4 && rx < (pane ? pane.left + pane.width : Infinity) - 4;
        ring.hidden = !inX;
        if (inX) { const t = `translate(${Math.round(rx)}px,${Math.round(y)}px) translate(-50%,-50%)`; if (ring.style.transform !== t) ring.style.transform = t; }
      }
      if (!show) return;
      const x = 10;
      const tr = `translate(${x}px,${Math.round(y)}px) translateY(-50%)`;
      if (el.style.transform !== tr) el.style.transform = tr;
      // The chip opens only while the pointer is on the entry line (anywhere along it), on
      // the chip or on what it opened, or after a tap on the line on a phone; a short grace
      // keeps it open while the pointer moves from the line onto the buttons. Once open, the
      // zone over the chip is tall enough to reach the TP / SL handles above and below it.
      const w = pane ? pane.left + pane.width : Infinity, strip = x + el.offsetWidth + 8;
      const reach = posPtr && posPtr.x <= strip ? (el.classList.contains('on') ? 38 : 13) : 7;
      const hot = posPtr && posPtr.x >= 0 && posPtr.x <= w && Math.abs(posPtr.y - y) <= reach;
      if (hot) L.hotUntil = performance.now() + 350;
      const ed = !!(tpslEd && tpslEd.id === +id);
      const on = pinnedPos === +id || (L.hotUntil || 0) > performance.now() || ed;
      if (el.classList.contains('on') !== on) el.classList.toggle('on', on);
      if (el.classList.contains('ed') !== ed) el.classList.toggle('ed', ed);   // levels being set: their own handles are on the chart
      L.hot = { x1: w, y };
    });
    updTpslVis();
  }
  let posPtr = null, pinnedPos = null;
  $('tChart').addEventListener('pointermove', (e) => {
    if (e.pointerType !== 'mouse') return;
    const r = $('tChart').getBoundingClientRect();
    posPtr = { x: e.clientX - r.left, y: e.clientY - r.top };
  });
  $('tChart').addEventListener('pointerleave', () => { posPtr = null; });
  // Phone: a tap on a position's entry line shows its buttons; a tap elsewhere hides them.
  $('tChart').addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'mouse' || e.target.closest('.t-pb,.t-grips button')) return;
    const r = $('tChart').getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    const hit = Object.entries(posLines).find(([, L]) => L.hot && x <= L.hot.x1 && Math.abs(y - L.hot.y) <= 16);
    pinnedPos = hit ? +hit[0] : null;
  }, true);
  (function loop() { if (!document.hidden) placePosBtns(); requestAnimationFrame(loop); })();
  /* Press and drag straight from the TP or SL handle: that one level starts at the entry
     price and follows the pointer, ✓ / ✕ on the line apply it. A plain click on the handle
     still opens both levels with the panel. */
  let pbDragged = false;
  posBar.addEventListener('pointerdown', (e) => {
    const h = e.target.closest('.t-pbh[data-k]');
    pbDragged = false;
    if (!h || (e.pointerType === 'mouse' && e.button)) return;
    const id = +h.closest('[data-pb]').dataset.pb, k = h.dataset.k, x0 = e.clientX, y0 = e.clientY;
    const off = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', off); window.removeEventListener('pointercancel', off); };
    const mv = (ev) => {
      if (Math.hypot(ev.clientX - x0, ev.clientY - y0) < 5) return;
      off();
      const p = S.st && S.st.positions.find((x) => x.id === id);
      if (!p || p.symbol !== S.sym) return;
      pbDragged = true;
      startTpsl(id, true);
      if (!tpslEd) return;
      if (!tpslEd[k]) tpslEd[k] = roundPx(BY[p.symbol], p.entry);
      tpslRender();
      dragLevel(k, ev);
    };
    window.addEventListener('pointermove', mv);
    window.addEventListener('pointerup', off);
    window.addEventListener('pointercancel', off);
  });
  posBar.addEventListener('click', (e) => {
    if (pbDragged) { pbDragged = false; return; }   // the click that ends a drag from a handle
    const b = e.target.closest('[data-pbt]');
    if (!b) return;
    const id = +b.closest('[data-pb]').dataset.pb;
    if (b.dataset.pbt === 'close') closePos(id, null, b);
    else if (b.dataset.pbt === 'rev') reversePos(id, b);
    else if (b.dataset.pbt === 'be') breakEven(id, b);
    else if (b.dataset.pbt === 'trail') trailDialog(id);
    else startTpsl(id);
  });

  /* TP/SL on the chart (as in cTrader): the TP/SL button puts both levels on the chart as
     lines with draggable handles — a level not set yet starts 0.4% from the price. The
     handle shows the price and the position's P&L there, live while dragging; a small
     panel beside the position line takes typed values (kept in sync with the lines) and
     saves or cancels. Nothing is sent until Save. */
  let tpslEd = null;   // { id, tp, sl, ov: {tp, sl} }
  const tpslBar = document.createElement('div');
  tpslBar.className = 't-tpsl-ed';
  tpslBar.hidden = true;
  $('tChart').appendChild(tpslBar);
  const roundPx = (m, v) => +(+v).toFixed(m.px_dec);
  function tpslOk(p, k, v) {
    if (!v) return true;
    const ref = markPx() || p.entry, long = p.side === 'buy';
    return k === 'tp' ? (long ? v > ref : v < ref) : (long ? v < ref : v > ref);
  }
  function tpslLabel(p, k, v) {
    const m = BY[p.symbol], pnl = pnlOf(m, p.side, p.qty, p.entry, v);
    return `${k.toUpperCase()} ${px(m, v)} · ${sUsd(pnl)}`;
  }
  function tpslDraw(k) {
    const p = S.st && S.st.positions.find((x) => x.id === tpslEd.id);
    if (!p || !chart) return;
    const v = tpslEd[k], col = css(k === 'tp' ? '--acc' : '--warn');
    if (tpslEd.ov[k]) { chart.removeOverlay({ id: tpslEd.ov[k] }); tpslEd.ov[k] = null; }
    if (!v) return;
    tpslEd.ov[k] = chart.createOverlay({ name: 'ptfLine', groupId: 'tpslEd', lock: true,
      points: [{ timestamp: lastBar ? lastBar.timestamp : Date.now(), value: v }],
      extendData: { text: '', noLabel: true, color: tpslOk(p, k, v) ? col : css('--dn') } });
  }
  function tpslRender() {
    if (!tpslEd) return;
    const p = S.st && S.st.positions.find((x) => x.id === tpslEd.id);
    if (!p) return stopTpsl();
    ['tp', 'sl'].forEach((k) => {
      tpslDraw(k);
      const h = tpslBar.querySelector(`[data-h="${k}"]`), v = tpslEd[k];
      h.hidden = !v;
      if (v) { h.querySelector('span').textContent = tpslLabel(p, k, v); h.classList.toggle('bad', !tpslOk(p, k, v)); }
      const inp = tpslBar.querySelector(`[data-in="${k}"]`);
      if (inp && document.activeElement !== inp) inp.value = v ? px(BY[p.symbol], v).replace(/,/g, '') : '';
    });
  }
  /* Two ways in: the TP/SL button (both levels + a panel with typed prices), or grabbing
     the dots on an existing TP/SL line (`line`: just the lines, applied when you let go). */
  function startTpsl(id, line) {
    const p = S.st && S.st.positions.find((x) => x.id === id);
    if (!p || p.symbol !== S.sym) return editTpsl(id);
    stopTpsl();
    const m = BY[p.symbol], ref = markPx() || p.entry, d = ref * 0.004, long = p.side === 'buy';
    tpslEd = line
      ? { id, tp: p.tp || null, sl: p.sl || null, ov: {}, line: true }
      : { id, tp: p.tp || roundPx(m, long ? ref + d : ref - d), sl: p.sl || roundPx(m, long ? ref - d : ref + d), ov: {} };
    const acts = '<b class="acts"><button type="button" data-tp-act="save" title="Apply" aria-label="Apply">✓</button><button type="button" data-tp-act="cancel" title="Cancel" aria-label="Cancel">✕</button></b>';
    tpslBar.classList.toggle('line', !!line);
    tpslBar.innerHTML = `
      <div class="t-th tp" data-h="tp"><i></i><span></span>${acts}</div>
      <div class="t-th sl" data-h="sl"><i></i><span></span>${acts}</div>
      ${line ? '' : `<div class="t-tp-panel" role="dialog" aria-label="Take profit and stop loss">
        <label><span>TP</span><input data-in="tp" inputmode="decimal" placeholder="price or 50p" aria-label="Take profit price"><button type="button" data-clr="tp" title="Remove take profit" aria-label="Remove take profit">✕</button></label>
        <label><span>SL</span><input data-in="sl" inputmode="decimal" placeholder="price or 50p" aria-label="Stop loss price"><button type="button" data-clr="sl" title="Remove stop loss" aria-label="Remove stop loss">✕</button></label>
        <div class="row"><button type="button" class="ok" data-tp-act="save">Save</button><button type="button" data-tp-act="cancel">Cancel</button></div>
        <small>Drag the lines or type a price.</small>
      </div>`}`;
    tpslBar.hidden = false;
    drawLines();          // the position's fixed TP/SL lines step aside while editing
    tpslRender();
  }
  function stopTpsl() {
    if (!tpslEd) return;
    if (chart) chart.removeOverlay({ groupId: 'tpslEd' });
    tpslEd = null;
    tpslBar.hidden = true;
    tpslBar.innerHTML = '';
    drawLines();
  }
  async function saveTpsl() {
    if (!tpslEd) return;
    const { id, tp, sl } = tpslEd;
    await once('pos' + id, tpslBar.querySelector('[data-tp-act="save"]'), async () => {
      try {
        applyState(await api(`/api/terminal/positions/${id}`, { method: 'PATCH', body: JSON.stringify({ account_id: S.accId, tp: tp || null, sl: sl || null }) }));
        toast('TP / SL updated', `${tp ? 'TP ' + px(S.m, tp) : 'No TP'} · ${sl ? 'SL ' + px(S.m, sl) : 'No SL'}`);
        stopTpsl();
      } catch (er) { toast('Could not update', er.message, true); if (tpslEd && tpslEd.line) stopTpsl(); }   // line mode has no ✓ / ✕ to close it with
    });
  }
  tpslBar.addEventListener('click', (e) => {
    const a = e.target.closest('[data-tp-act]'), c = e.target.closest('[data-clr]');
    if (c) { tpslEd[c.dataset.clr] = null; tpslRender(); return; }
    if (a) a.dataset.tpAct === 'save' ? saveTpsl() : stopTpsl();
  });
  tpslBar.addEventListener('input', (e) => {
    const k = e.target.dataset.in;
    if (!k || !tpslEd) return;
    const p = S.st && S.st.positions.find((x) => x.id === tpslEd.id), pm = /^\s*(\d+(?:\.\d+)?)\s*p\s*$/i.exec(e.target.value);
    // "50p" = 50 pips from the entry, on the profit side for TP and the loss side for SL
    tpslEd[k] = pm && p ? roundPx(BY[p.symbol], p.entry + (k === 'tp' ? 1 : -1) * (p.side === 'buy' ? 1 : -1) * numOf(pm[1]) * pipOf(BY[p.symbol])) : numOf(e.target.value) || null;
    tpslRender();
  });
  tpslBar.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); saveTpsl(); }
    if (e.key === 'Escape') { e.stopPropagation(); stopTpsl(); }
  });
  // Dragging a handle: the chart's own pan must not start under it.
  function dragLevel(k, ev0) {
    const h = tpslBar.querySelector(`[data-h="${k}"]`), m = S.m, r = $('tChart').getBoundingClientRect();
    if (!h) return;
    h.classList.add('drag');
    let moved = false;
    const mv = (ev) => {
      if (!tpslEd) return;   // Escape or a closed position ended the edit mid-drag
      let pt = null;
      try { pt = chart.convertFromPixel({ x: 40, y: ev.clientY - r.top }, { paneId: 'candle_pane', absolute: true }); } catch (er) {}
      if (pt && ok(pt.value) && pt.value > 0) { moved = true; tpslEd[k] = roundPx(m, pt.value); tpslRender(); }
    };
    // As in cTrader, a level dragged on the chart is applied on release; a level the position
    // can't take (TP on the loss side, SL on the profit side) or a drag that went nowhere is dropped.
    const up = (ev) => {
      h.classList.remove('drag'); window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      if (!tpslEd || !tpslEd.line) return;
      const p = S.st && S.st.positions.find((x) => x.id === tpslEd.id);
      if (ev.type === 'pointerup' && moved && p && tpslOk(p, k, tpslEd[k])) return saveTpsl();
      if (moved && p && ev.type === 'pointerup') toast('Level not set', k === 'tp' ? 'Take profit must be on the profit side of the price.' : 'Stop loss must be on the loss side of the price.', true);
      stopTpsl();
    };
    window.addEventListener('pointermove', mv);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    if (ev0) mv(ev0);
  }
  tpslBar.addEventListener('pointerdown', (e) => {
    const h = e.target.closest('[data-h]');
    if (!h || !tpslEd || e.target.closest('button')) return;
    e.preventDefault(); e.stopPropagation();
    dragLevel(h.dataset.h);
  }, true);

  /* Dots on the position's TP/SL lines (as in cTrader): grab one to move that level; the
     new price shows on the line and is applied when you let go. */
  const gripBar = document.createElement('div');
  gripBar.className = 't-grips';
  $('tChart').appendChild(gripBar);
  function placeGrips() {
    const want = [];
    if (S.st && chart && cTab === 'chart') {
      S.st.positions.filter((p) => p.symbol === S.sym && !(tpslEd && tpslEd.id === p.id) && tpslVis.has(p.id)).forEach((p) => {
        ['tp', 'sl'].forEach((k) => { if (p[k]) want.push({ id: p.id, k, v: p[k], text: `${k.toUpperCase()} ${px(S.m, p[k])}${k === 'sl' && p.trail ? ' · trailing' : ''}` }); });
      });
      S.st.orders.filter((o) => o.symbol === S.sym).forEach((o) => want.push({ id: o.id, k: 'ord', v: S.ordDrag && S.ordDrag.id === o.id ? S.ordDrag.v : ordPx(o), text: `${ordTag(o)} ${lotsOf(S.m, o.qty)}` }));
    }
    const key = want.map((w) => `${w.id}${w.k}`).join(',');
    if (gripBar.dataset.k !== key) {
      gripBar.dataset.k = key;
      const nm = { tp: 'take profit', sl: 'stop loss' };
      gripBar.innerHTML = want.map((w) => `<button type="button" class="t-grip ${w.k}" data-gp="${w.id}" data-gk="${w.k}" title="Drag to move ${w.k === 'ord' ? 'this order' : nm[w.k]}" aria-label="Move ${w.k === 'ord' ? 'order' : nm[w.k]}"><i></i></button>`
        + (w.k === 'ord' ? '' : `<button type="button" class="t-gx" data-gx="${w.id}" data-xk="${w.k}" title="Remove ${nm[w.k]}" aria-label="Remove ${nm[w.k]}"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>`)).join('');
    }
    if (!want.length) return;
    let pane = null;
    try { pane = chart.getSize('candle_pane'); } catch (e) {}
    want.forEach((w) => {
      const el = gripBar.querySelector(`[data-gp="${w.id}"][data-gk="${w.k}"]`);
      let y = null;
      try { const c = chart.convertToPixel({ timestamp: lastBar ? lastBar.timestamp : Date.now(), value: w.v }, { paneId: 'candle_pane', absolute: true }); y = c && c.y; } catch (e) {}
      const vis = ok(y) && (!pane || (y > pane.top + 8 && y < pane.top + pane.height - 8));
      const xb = w.k === 'ord' ? null : gripBar.querySelector(`[data-gx="${w.id}"][data-xk="${w.k}"]`), gx = Math.round(10 + szerTekstu(w.text) + 16);
      el.style.visibility = vis ? '' : 'hidden';
      if (xb) xb.style.visibility = el.style.visibility;
      if (vis) {
        el.style.transform = `translate(${gx}px,${Math.round(y)}px) translateY(-50%)`;
        if (xb) xb.style.transform = `translate(${gx + 22}px,${Math.round(y)}px) translateY(-50%)`;
      }
    });
  }
  // × beside the dots: that level is removed at once (as the ✕ in the TP/SL panel, without Save).
  ['pointerdown', 'mousedown'].forEach((t) => gripBar.addEventListener(t, (e) => { if (e.target.closest('[data-xk]')) e.stopPropagation(); }));
  gripBar.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-xk]');
    if (!b) return;
    const id = +b.dataset.gx, k = b.dataset.xk, p = S.st && S.st.positions.find((x) => x.id === id);
    if (!p) return;
    await once('pos' + id, b, async () => {
      try {
        applyState(await api(`/api/terminal/positions/${id}`, { method: 'PATCH', body: JSON.stringify({ account_id: S.accId, tp: k === 'tp' ? null : p.tp || null, sl: k === 'sl' ? null : p.sl || null }) }));
        toast(k === 'tp' ? 'Take profit removed' : 'Stop loss removed', `${p.symbol} ${p.side === 'buy' ? 'Long' : 'Short'}`);
      } catch (er) { toast('Could not update', er.message, true); }
    });
  });
  gripBar.addEventListener('pointerdown', (e) => {
    const g = e.target.closest('[data-gk]');
    if (!g) return;
    e.preventDefault(); e.stopPropagation();
    if (g.dataset.gk === 'ord') return dragOrder(+g.dataset.gp);
    startTpsl(+g.dataset.gp, true);
    if (tpslEd) dragLevel(g.dataset.gk);
  }, true);
  (function loop3() { if (!document.hidden) placeGrips(); requestAnimationFrame(loop3); })();
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && tpslEd) stopTpsl(); });
  function placeTpsl() {
    if (!tpslEd || !chart || cTab !== 'chart') return;
    if (S.st && !S.st.positions.some((x) => x.id === tpslEd.id)) return stopTpsl();   // position closed meanwhile
    const L = posLines[tpslEd.id];
    let pane = null;
    try { pane = chart.getSize('candle_pane'); } catch (e) {}
    const yOf = (v) => { try { const c = chart.convertToPixel({ timestamp: lastBar ? lastBar.timestamp : Date.now(), value: v }, { paneId: 'candle_pane', absolute: true }); return c && c.y; } catch (e) { return null; } };
    ['tp', 'sl'].forEach((k) => {
      const h = tpslBar.querySelector(`[data-h="${k}"]`);
      if (!h || !tpslEd[k]) return;
      // Off-screen levels stick to the pane's top/bottom edge, so ✓ / ✕ stay reachable.
      let y = yOf(tpslEd[k]);
      if (!ok(y)) return;
      if (pane) y = Math.min(pane.top + pane.height - 12, Math.max(pane.top + 12, y));
      h.style.transform = `translate(10px,${Math.round(y)}px) translateY(-50%)`;
    });
    const panel = tpslBar.querySelector('.t-tp-panel'), g = posBar.querySelector(`[data-pb="${tpslEd.id}"]`);
    if (panel && L) {
      const y = yOf(L.entry);
      const x = g && g.style.transform ? +(g.style.transform.match(/translate\((\d+)px/) || [0, 10])[1] : 10;
      if (ok(y)) panel.style.transform = `translate(${x}px,${Math.round(y) + 16}px)`;
    }
  }
  (function loop2() { if (!document.hidden) placeTpsl(); requestAnimationFrame(loop2); })();

  /* ---------- trade history on the chart ("Trades" button) ---------- */
  let tradesKey = '', tipXY = [0, 0], tipT = 0;
  const tradeOv = new Map();   // history id → { id: overlay id, ext } (a row click opens its tooltip)
  function drawTrades(force) {
    if (!chart) return;
    // Every trade of the list (the state sends the last 100): a cap of 60 left the oldest rows
    // of a busy market off the chart, so a click on them centred an empty chart.
    const hist = S.showTrades && S.st ? (S.st.history || []).filter((h) => h.symbol === S.sym && h.opened_at && h.closed_at && h.entry && h.close) : [];
    // Trade BOT entries (on_chart false) were priced on candles the broker feed rewrites later,
    // and each interval draws from a different source: their markers sit on the candle of that
    // moment as drawn now (clamped to its high/low), on every interval. The tooltip still shows
    // the recorded prices. Own terminal trades stay at their fill prices.
    const bars = chart.getDataList(), step = F.MS[S.interval];
    // The bar holding moment t (binary search; daily and weekly bars don't start on epoch multiples).
    // A moment whose bar was left off (weekend start on 4h/1D, a minute without prints) takes the
    // next bar, so a Monday-open trade isn't drawn on Friday or off the candles.
    const barAt = (t) => {
      let lo = 0, hi = bars.length - 1, k = null;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (bars[m].timestamp <= t) { k = bars[m]; lo = m + 1; } else hi = m - 1; }
      if (!k) return null;
      if (t < k.timestamp + step) return k;
      const nx = bars[lo];
      return nx && nx.timestamp - t < 3 * 864e5 ? nx : null;
    };
    // Markers sit in the middle of their candle (the bar's own timestamp), not at the minute inside it.
    const mid = (t) => { const k = barAt(t); return k ? k.timestamp : t; };
    const clamp = (k, v) => (k ? Math.min(k.high, Math.max(k.low, v)) : v);
    /* Off-chart prices: each end clamped to its candle, but the line keeps the trade's
       direction — a winning long ends higher than it started even when the recorded prices
       are outside both candles (then entry at one extreme, exit at the other). */
    const offChart = (h) => {
      const t0 = Date.parse(h.opened_at), t1 = Date.parse(h.closed_at), k0 = barAt(t0), k1 = barAt(t1);
      let e = clamp(k0, h.entry), x = clamp(k1, h.close);
      const want = Math.sign(h.close - h.entry);
      if (want && Math.sign(x - e) !== want && k0 && k1) {
        if (want > 0) { e = k0.low; x = k1.high; } else { e = k0.high; x = k1.low; }
      }
      return [{ timestamp: mid(t0), value: e }, { timestamp: mid(t1), value: x }];
    };
    // The 15 s state refresh doesn't redraw trades when they haven't changed (hover stays).
    // First bar in the key: a reload with the same bar count still re-clamps to the new candles.
    // No bar count: each new live candle changed it and the redraw closed an open trade tooltip.
    const key = S.sym + '|' + S.interval + '|' + (bars[0] ? bars[0].timestamp : '') + '|' + hist.map((h) => h.id).join(',');
    if (!force && key === tradesKey) return;
    tradesKey = key;
    // A trade picked from the list keeps its tooltip through the redraw: centring an older trade
    // loads earlier candles, which redraws the markers, and the tooltip vanished a second later.
    const keep = tipMode === 'focus' && tipH && tipH.symbol === S.sym ? tipH.id : null;
    chart.removeOverlay({ groupId: 'ptfTrades' });
    tradeOv.clear();
    hideTip();
    tipOv = null;
    const up = css('--up'), dn = css('--dn'), bg = css('--bg');
    hist.forEach((h) => {
      const fresh = S.justClosed.has(h.id) && !REDUCED;
      // Deal labels shown on hover (ptfTrade): the entry row and the exit row.
      const m = BY[h.symbol] || S.m, buy = h.side === 'buy', lots = `${lotsF(h.lots)} lots`;
      const pips = ((h.close - h.entry) * (buy ? 1 : -1)) / pipOf(m);
      const ext = { side: h.side, pnl: h.pnl, up, dn, bg, h, t: fresh ? 0 : 1, halo: (h.pnl >= 0 ? up : dn) + '40',
        lin: [buy ? 'Buy' : 'Sell', lots, px(m, h.entry)],
        lout: [buy ? 'Sell' : 'Buy', lots, px(m, h.close), `Net profit USD ${sgn(h.pnl, 2)}`, `Pips ${sgn(pips, 1)}`] };
      const id = chart.createOverlay({
        name: 'ptfTrade', groupId: 'ptfTrades', lock: true,
        points: h.on_chart === false
          ? offChart(h)
          : [{ timestamp: mid(Date.parse(h.opened_at)), value: h.entry }, { timestamp: mid(Date.parse(h.closed_at)), value: h.close }],
        extendData: ext,
        onMouseEnter: ({ overlay }) => { tipMode = 'hover'; hoverTrade(overlay, true); },
        onMouseLeave: ({ overlay }) => { if (tipMode === 'hover') hoverTrade(overlay, false); },
        onClick: ({ overlay }) => { tipMode = 'focus'; hoverTrade(overlay, true); return true; },
      });
      if (id) tradeOv.set(h.id, { id, ext });
      if (fresh && id) drawIn(id, ext);
    });
    S.justClosed.clear();
    const o = keep != null && tradeOv.get(keep);
    if (o) hoverTrade({ id: o.id, extendData: o.ext }, true);
  }
  function drawIn(id, ext) {
    const t0 = performance.now(), D = 520;
    (function step(now) {
      // The frame timestamp can precede t0 (taken mid-frame); a negative k gave the
      // exit circle a negative radius and the canvas threw on arc().
      const k = Math.min(1, Math.max(0, (now - t0) / D)), t = 1 - Math.pow(1 - k, 3);
      chart.overrideOverlay({ id, extendData: { ...ext, t } });
      if (k < 1) requestAnimationFrame(step);
    })(t0);
  }
  /* Trade tooltip: placed beside the trade (never over its markers or line), not at the
     cursor. Opened from a list row or by a click/tap on the trade ('focus') it closes on
     the first move away from the trade or a scroll or drag of the chart; on hover it
     lives while the cursor is on the trade. */
  let tipMode = 'hover', tipOv = null, tipH = null;
  function hoverTrade(overlay, on) {
    const e = overlay.extendData || {};
    // One trade is lit at a time. The chart does not always report leaving a trade (two
    // trades overlap, or the first one was picked by a click), so lighting one up puts
    // out the one before it, and a late "left" from another trade does not touch this one.
    const other = tipOv && tipOv.id !== overlay.id;
    if (on && other) chart.overrideOverlay({ id: tipOv.id, extendData: { ...tipOv.ext, hover: false } });
    chart.overrideOverlay({ id: overlay.id, extendData: { ...e, hover: on } });
    if (!on && other) return;
    // Hover: the deal is written out on the chart beside its two ends (ptfTrade). The box
    // with times and duration opens only for a trade picked by a click or from a list row.
    if (on) { tipOv = { id: overlay.id, ext: e }; if (tipMode === 'focus') showTip(e.h); else hideTip(); } else { tipOv = null; hideTip(); }
  }
  function closeTip() {
    if (tipOv) hoverTrade({ id: tipOv.id, extendData: tipOv.ext }, false); else hideTip();
  }
  // The trade's box on the chart (px, relative to #tChart): both markers and the line between them.
  function tradeBox(h) {
    if (!chart || !h) return null;
    const o = tradeOv.get(h.id), pts = [];
    const src = o && chart.getOverlays ? (chart.getOverlays({ id: o.id }) || [])[0] : null;
    const points = (src && src.points) || [{ timestamp: Date.parse(h.opened_at), value: h.entry }, { timestamp: Date.parse(h.closed_at), value: h.close }];
    points.forEach((q) => { try { const c = chart.convertToPixel({ timestamp: q.timestamp, value: q.value }, { paneId: 'candle_pane', absolute: true }); if (c && isFinite(c.x) && isFinite(c.y)) pts.push(c); } catch (e) {} });
    if (!pts.length) return null;
    const pad = 14;
    return { l: Math.min(...pts.map((c) => c.x)) - pad, r: Math.max(...pts.map((c) => c.x)) + pad, t: Math.min(...pts.map((c) => c.y)) - pad, b: Math.max(...pts.map((c) => c.y)) + pad };
  }
  $('tChart').addEventListener('mousemove', (ev) => {
    if ($('tTradeTip').hidden || tipMode !== 'focus') return;
    const r = $('tChart').getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, bx = tradeBox(tipH);
    if (!bx || x < bx.l || x > bx.r || y < bx.t || y > bx.b) closeTip();
  });
  ['wheel', 'pointerdown', 'touchstart'].forEach((n) => $('tChart').addEventListener(n, () => { if (tipMode === 'focus' && !$('tTradeTip').hidden) closeTip(); }, { passive: true }));
  function showTip(h) {
    if (!h) return;
    const m = BY[h.symbol] || S.m, t = $('tTradeTip');
    const dur = Math.max(0, Date.parse(h.closed_at) - Date.parse(h.opened_at)) / 60000;
    const czas = dur >= 1440 ? `${(dur / 1440).toFixed(1)} d` : dur >= 60 ? `${Math.floor(dur / 60)} h ${Math.round(dur % 60)} min` : `${Math.max(1, Math.round(dur))} min`;
    const pips = ((h.close - h.entry) * (h.side === 'buy' ? 1 : -1)) / pipOf(m);
    t.innerHTML = `<div class="hd"><b class="${h.side === 'buy' ? 'up' : 'dn'}">${h.side === 'buy' ? 'Long' : 'Short'}</b> ${lotsF(h.lots)} lots · ${esc(h.symbol)}</div>
      <div class="row"><span>Entry</span><b class="num">${px(m, h.entry)}</b><small>${tm(h.opened_at)}</small></div>
      <div class="row"><span>Exit</span><b class="num">${px(m, h.close)}</b><small>${tm(h.closed_at)}</small></div>
      <div class="row"><span>Pips</span><b class="num ${cls(pips)}">${pips >= 0 ? '+' : '-'}${fx(Math.abs(pips), 1)}</b></div>
      <div class="row"><span>P&amp;L</span><b class="num ${cls(h.pnl)}">${sUsd(h.pnl)}</b><small>${czas}</small></div>`;
    t.hidden = false;
    tipH = h;
    placeTip();
  }
  /* Beside the trade box: right, left, above, below — the first that fits in the chart
     (price axis excluded); otherwise the top corner farther from the trade. */
  function placeTip() {
    const t = $('tTradeTip'), c = $('tChart'), M = 8, G = 10;
    const W = c.clientWidth - 64, H = c.clientHeight - 30, tw = t.offsetWidth, th = t.offsetHeight;
    const bx = tradeBox(tipH);
    let x, y;
    if (bx) {
      const cy = Math.min(Math.max(M, (bx.t + bx.b) / 2 - th / 2), H - th - M), cx = Math.min(Math.max(M, (bx.l + bx.r) / 2 - tw / 2), W - tw - M);
      const opts = [[bx.r + G, cy], [bx.l - G - tw, cy], [cx, bx.t - G - th], [cx, bx.b + G]];
      const fit = opts.find(([a, b]) => a >= M && b >= M && a + tw <= W - M && b + th <= H - M);
      if (fit) [x, y] = fit;
      else { x = (bx.l + bx.r) / 2 > W / 2 ? M : W - tw - M; y = (bx.t + bx.b) / 2 > H / 2 ? M : H - th - M; }
    } else { x = Math.min(tipXY[0] + 14, W - tw - M); y = Math.min(tipXY[1] + 14, H - th - M); }
    t.style.left = Math.max(M, x) + 'px';
    t.style.top = Math.max(M, y) + 'px';
  }
  function hideTip() { const t = $('tTradeTip'); if (t) t.hidden = true; tipH = null; }
  $('tShowTrades').classList.toggle('on', S.showTrades);
  $('tShowTrades').setAttribute('aria-pressed', S.showTrades ? 'true' : 'false');
  $('tShowTrades').onclick = () => {
    S.showTrades = !S.showTrades;
    ls.set('pf_term_trades', S.showTrades ? '1' : '0');
    $('tShowTrades').classList.toggle('on', S.showTrades);
    $('tShowTrades').setAttribute('aria-pressed', S.showTrades ? 'true' : 'false');
    drawTrades(true);
  };

  /* =====================================================================
     BOTTOM TABLES
     ===================================================================== */
  $('tColsMenu').addEventListener('click', (e) => e.stopPropagation());
  dropdown($('tColsBtn'), $('tColsMenu'), (mn) => {
    const L = { value: 'Value', slippage: 'Slippage', lev: 'Leverage', margin: 'Margin', tpsl: 'TP / SL' };
    mn.innerHTML = '<h6>Positions columns</h6>' + Object.entries(L).map(([k, l]) => `<label class="ck"><input type="checkbox" data-col="${k}"${S.cols[k] ? ' checked' : ''}><span>${l}</span></label>`).join('');
  });
  $('tColsMenu').addEventListener('change', (e) => {
    const c = e.target.dataset.col;
    if (!c) return;
    S.cols[c] = e.target.checked;
    ls.set('pf_term_cols3', JSON.stringify(S.cols));
    renderTables();
  });
  /* ---------- Markets filter and sorting of the lists ---------- */
  const saveF = () => { ls.set('pf_term_fsyms', JSON.stringify([...S.fsyms])); ls.set('pf_term_sort', JSON.stringify(S.sort)); };
  function toggleSort(h) {
    const so = S.sort[S.ptab];
    if (!so || so.h !== h) S.sort[S.ptab] = { h, dir: 'asc' };
    else if (so.dir === 'asc') so.dir = 'desc';
    else delete S.sort[S.ptab];
    saveF(); renderTables();
  }
  function renderFiltN() {
    const n = S.fsyms.size;
    $('tFiltN').textContent = n ? ` (${n})` : '';
    $('tFiltBtn').classList.toggle('on', !!n);
  }
  function fillFilt(mn) {
    const st = S.st || {};
    const seen = new Set([].concat(st.positions || [], st.orders || [], st.history || [], st.order_history || []).map((x) => x.symbol));
    S.fsyms.forEach((s) => seen.add(s));
    const syms = [...seen].filter((s) => BY[s]).sort();
    const heads = $$('thead th[data-sort]', $('tTable')).map((x) => x.dataset.sort);
    const so = S.sort[S.ptab];
    mn.innerHTML = '<h6>Markets</h6>' + (syms.length
      ? `<label class="ck"><input type="checkbox" data-fall${S.fsyms.size ? '' : ' checked'}><span>All markets</span></label>` + syms.map((s) => `<label class="ck"><input type="checkbox" data-fsym="${s}"${S.fsyms.has(s) ? ' checked' : ''}><span class="sym">${mIcon(BY[s], true)}${s}</span></label>`).join('')
      : '<p class="t-hint" style="padding:4px 12px 8px">No trades yet</p>')
      + (heads.length ? `<h6>Sort by</h6><div class="t-fsort"><select data-fsort><option value="">Default</option>${heads.map((h) => `<option value="${esc(h)}"${so && so.h === h ? ' selected' : ''}>${esc(h)}</option>`).join('')}</select><button type="button" class="t-outline" data-fdir aria-label="Sort direction">${so && so.dir === 'desc' ? '↓' : '↑'}</button></div>` : '');
  }
  dropdown($('tFiltBtn'), $('tFiltMenu'), fillFilt);
  $('tFiltMenu').addEventListener('click', (e) => {
    e.stopPropagation();
    if (e.target.closest('[data-fdir]')) {
      const so = S.sort[S.ptab];
      if (so) { so.dir = so.dir === 'desc' ? 'asc' : 'desc'; saveF(); renderTables(); fillFilt($('tFiltMenu')); }
    }
  });
  $('tFiltMenu').addEventListener('change', (e) => {
    const t = e.target;
    if (t.matches('[data-fall]')) S.fsyms.clear();
    else if (t.dataset.fsym) { if (t.checked) S.fsyms.add(t.dataset.fsym); else S.fsyms.delete(t.dataset.fsym); }
    else if (t.matches('[data-fsort]')) { if (t.value) S.sort[S.ptab] = { h: t.value, dir: (S.sort[S.ptab] || {}).dir || 'asc' }; else delete S.sort[S.ptab]; }
    saveF(); renderFiltN(); renderTables(); fillFilt($('tFiltMenu'));
  });
  renderFiltN();
  $('tTable').addEventListener('keydown', (e) => {
    const th = e.target.closest && e.target.closest('th[data-sort]');
    if (th && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggleSort(th.dataset.sort); }
  });

  /* ---------- a row of the lists → that trade on the chart ----------
     Another market switches the chart first; the chart loads enough bars to reach the
     trade (a coarser interval when the current one can't), then centres the trade,
     zooms so it fills about half the width, and opens the closed trade's tooltip. */
  let pendingFocus = null;
  const INT_ORDER = ['1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d', '1w'];
  function focusRow(tr) {
    const sym = tr.dataset.go, t0 = +tr.dataset.t0 || 0, t1 = +tr.dataset.t1 || 0;
    // Instruments the terminal doesn't list (AUDUSD, GER40 from older Trade BOT history) have no chart.
    if (!BY[sym]) return toast(`${sym} has no chart here`, 'This market isn’t listed in the terminal, so the trade can’t be shown on a chart.');
    if (!chart) return;
    if (sym !== S.sym) closeTip();       // the old market's tooltip doesn't hang over the new chart
    const rec = { sym, t0: t0 || Date.now(), t1: t1 || 0, hid: +tr.dataset.hid || 0 };
    // Interval: the current one if 4 800 bars reach back to the trade, otherwise the first coarser one that does.
    const back = Date.now() - rec.t0;
    let int = S.interval;
    for (let i = Math.max(0, INT_ORDER.indexOf(S.interval)); i < INT_ORDER.length; i++) { int = INT_ORDER[i]; if (back / F.MS[int] + 80 <= 4800) break; }
    const need = Math.min(4800, Math.max(500, Math.ceil(back / F.MS[int]) + 120));
    const bars = chart.getDataList();
    const covered = sym === S.sym && int === S.interval && bars.length && bars[0].timestamp <= rec.t0 - 20 * F.MS[int];
    if (covered) return focusNow(rec);
    pendingFocus = rec;
    histLimit = need;
    if (sym !== S.sym) {
      if (int !== S.interval) { S.interval = int; ls.set('pf_term_int', int); $$('[data-i]', $('tInts')).forEach((b) => b.classList.toggle('on', b.dataset.i === int)); }
      setMarket(sym);
    } else setInterval_(int, true);
  }
  function focusNow(rec) {
    if (!chart || rec.sym !== S.sym) return;
    const step = F.MS[S.interval], w = Math.max(200, $('tChart').clientWidth - 70);
    const end = rec.t1 || Date.now();
    const span = Math.max(60, (end - rec.t0) / step);
    chart.setBarSpace(Math.max(1, Math.min(24, (w * 0.5) / span)));
    if (!rec.t1) { chart.scrollToRealTime(); } else {
      // scrollToDataIndex puts a bar at the right edge: put there the bar half a chart
      // width after the trade's middle, so the trade lands in the centre.
      const mid = rec.t0 + (end - rec.t0) / 2, d = chart.getDataList();
      let lo = 0, hi = d.length - 1, idx = 0;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (d[m].timestamp <= mid) { idx = m; lo = m + 1; } else hi = m - 1; }
      const bs = chart.getBarSpace(), bar = typeof bs === 'number' ? bs : (bs && bs.bar) || 8;
      const at = idx + Math.round(w / 2 / bar);
      if (at >= d.length - 1) chart.scrollToRealTime(); else chart.scrollToDataIndex(at);
    }
    if (rec.hid) {
      drawTrades();
      const o = tradeOv.get(rec.hid), h = S.st && S.st.history.find((x) => x.id === rec.hid);
      if (o && h) {
        setTimeout(() => {
          tipMode = 'focus';
          hoverTrade({ id: o.id, extendData: o.ext }, true);
        }, 60);
      }
    }
    // The list sits under the chart: bring the chart back into view when it's off screen.
    const r = $('tChart').getBoundingClientRect();
    if (r.top < 60 || r.bottom > innerHeight) $('tChart').scrollIntoView({ behavior: REDUCED ? 'auto' : 'smooth', block: 'center' });
  }
  $$('.t-ptabs > [data-pt]').forEach((b) => b.addEventListener('click', () => setPTab(b.dataset.pt)));
  dropdown($('tMoreBtn'), $('tMoreMenu'));
  $('tMoreMenu').addEventListener('click', (e) => { const b = e.target.closest('[data-pt]'); if (b) { $('tMoreMenu').hidden = true; setPTab(b.dataset.pt); } });
  function setPTab(t) {
    S.ptab = t;
    const tb = $('tTable');
    tb.classList.remove('t-fade'); void tb.offsetWidth; tb.classList.add('t-fade');
    $$('.t-ptabs [data-pt]').forEach((b) => b.classList.toggle('on', b.dataset.pt === t || (b.id === 'tMoreBtn' && ['rules', 'fills'].includes(t))));
    renderTables();
  }
  function renderTables() {
    drawTables();
    // column header as the cell label: on phones rows are cards (CSS td[data-l]::before)
    const el = $('tTable');
    const th = $$('thead th', el).map((x) => x.dataset.h || x.textContent);
    $$('tbody tr', el).forEach((tr) => [...tr.children].forEach((td, i) => { if (th[i]) td.dataset.l = th[i]; }));
    // A position that has just opened slides into the table.
    if (S.ptab === 'positions' && S.st) {
      const key = S.accId, known = rowsSeen.key === key;
      $$('tr[data-pid]', el).forEach((tr) => { if (known && !rowsSeen.ids.has(+tr.dataset.pid)) tr.classList.add('t-row-in'); });
      rowsSeen = { key, ids: new Set(S.st.positions.map((p) => p.id)) };
    }
  }
  let rowsSeen = { key: null, ids: new Set() };
  /* Closing feels instant: the row and the chart lines go at once, the server confirms
     behind them. If it refuses, the position comes back with the error. */
  function leaveRow(ids) {
    ids.forEach((id) => {
      S.closing.add(id);
      const tr = $('tTable').querySelector(`tr[data-pid="${id}"]`);
      if (tr) tr.classList.add('t-row-out');
    });
    drawLines();
    updateTicket();
  }
  function comeBack(ids) {
    ids.forEach((id) => S.closing.delete(id));
    renderTables(); drawLines(); updateTicket();
  }
  function drawTables() {
    const el = $('tTable');
    const st = S.st;
    $('tPosN').textContent = st && st.positions.length ? ` (${st.positions.length})` : '';
    $('tOrdN').textContent = st && st.orders.length ? ` (${st.orders.length})` : '';
    $('tCloseAll').disabled = !(st && st.positions.length);
    if (!S.token) {
      el.innerHTML = `<div class="t-empty"><div>Connect your MT5 account to see your trading activity<br><button class="t-btn" type="button" data-signin>Connect account</button></div></div>`;
      return;
    }
    if (S.ptab === 'accounts') {
      el.innerHTML = `<div class="t-accs">${S.accounts.map((a) => `<button type="button" class="t-accc${a.id === S.accId ? ' on' : ''}" data-acc="${a.id}"><small>#${esc(a.login)} · ${esc(a.server || '')}</small><b>${usd(a.balance)}</b><small>${big(a.size)} challenge · ${phaseLbl(a)} · <span class="t-pill ${a.tradable ? 'ok' : a.status === 'failed' ? 'bad' : ''}">${statusLbl(a)}</span></small></button>`).join('')}${S.imp ? '' : '<button type="button" class="t-accc add" data-add-acc="1"><b>+</b><small>Add MT5 account</small></button>'}</div>`;
      return;
    }
    if (!st) { el.innerHTML = `<div class="t-empty">${S.accounts.length ? 'Loading…' : 'No active challenge account yet.'}</div>`; return; }
    if (S.ptab === 'report') { if (!el.querySelector('input:focus')) el.innerHTML = reportHtml(); return; }
    const sym = (s) => { const m = BY[s]; return m ? `<span class="sym">${mIcon(m, true)}${s}</span>` : esc(s); };
    const side = (s) => `<span class="side ${s === 'buy' ? 'up' : 'dn'}">${s === 'buy' ? 'Long' : 'Short'}</span>`;
    /* Lists: market filter (Markets menu), sorting by a header (click: ascending, again:
       descending, a third time: back to the default order) and a click on a row moves the
       chart to that trade. A head entry: [label, numeric, sort key]. */
    const shown = (list) => (S.fsyms.size ? list.filter((x) => S.fsyms.has(x.symbol)) : list);
    const sortList = (list, head) => {
      const so = S.sort[S.ptab], col = so && head.find((c) => c[0] === so.h);
      if (!col || !col[2]) return list;
      const k = col[2], d = so.dir === 'desc' ? -1 : 1;
      return list.slice().sort((a, b) => {
        const x = k(a), y = k(b);
        if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1;
        return (typeof x === 'string' ? x.localeCompare(y) : x - y) * d;
      });
    };
    const table = (head, rows, empty, all) => {
      if (!rows.length) {
        return all && S.fsyms.size ? `<div class="t-empty"><div>Nothing for the selected markets<br><button class="t-btn" type="button" data-fclear>Show all markets</button></div></div>` : `<div class="t-empty">${empty}</div>`;
      }
      const so = S.sort[S.ptab];
      return `<table><thead><tr>${head.map(([h, n, k], i) => {
        const on = so && so.h === h;
        const srt = k ? ` data-sort="${h}" aria-sort="${on ? (so.dir === 'desc' ? 'descending' : 'ascending') : 'none'}" tabindex="0"` : '';
        return `<th class="${n ? 'num' : ''}${k ? ' srt' : ''}${on ? ' on' : ''}" data-h="${h}"${srt}>${h}${k ? `<i aria-hidden="true">${on ? (so.dir === 'desc' ? '↓' : '↑') : '↕'}</i>` : ''}</th>`;
      }).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
    };
    const ts = (v) => (v ? Date.parse(v) : null);
    const go = (sym, t0, t1, extra) => ` data-go="${esc(sym)}" data-t0="${t0 || ''}" data-t1="${t1 || ''}"${extra || ''}`;
    if (S.ptab === 'positions') {
      const c = S.cols;
      const head = [['Opened', 0, (p) => ts(p.opened_at)], ['Market', 0, (p) => p.symbol], ['Side', 0, (p) => p.side], ['Size', 1, (p) => p.value]].concat(c.value ? [['Value (USD)', 1, (p) => p.value]] : [], [['Entry Price', 1]], c.slippage ? [['Slippage', 1, (p) => p.slippage]] : [], [['Mark Price', 1]], [['PnL (ROE)', 1, (p) => p.pnl]], c.lev ? [['Leverage', 1, (p) => p.leverage]] : [], c.margin ? [['Margin', 1, (p) => p.margin]] : [], c.tpsl ? [['TP / SL', 1]] : [], [['', 1]]);
      const all = livePos();
      const rows = sortList(shown(all), head).map((p) => {
        const m = BY[p.symbol] || S.m;
        return `<tr data-pid="${p.id}"${go(p.symbol, ts(p.opened_at), '')}><td class="num" style="white-space:nowrap">${tm(p.opened_at)}</td><td>${sym(p.symbol)}</td><td>${side(p.side)}</td><td class="num">${sizeCell(m, p.qty)}</td>${c.value ? `<td class="num" data-f="value">${usd(p.value)}</td>` : ''}<td class="num">${px(m, p.entry)}</td>${c.slippage ? `<td class="num">${ok(p.slippage) ? p.slippage.toFixed(3) + '%' : '—'}</td>` : ''}<td class="num" data-f="mark">${px(m, p.mark)}</td><td class="num ${cls(p.pnl)}" data-f="pnl">${sUsd(p.pnl)} (${pct(p.roe)})</td>${c.lev ? `<td class="num">1:${p.leverage}</td>` : ''}${c.margin ? `<td class="num">${usd(p.margin)}</td>` : ''}${c.tpsl ? `<td class="num"><button type="button" class="tpsl" data-tpsl="${p.id}">${p.tp ? px(m, p.tp) : '—'} / ${p.sl ? px(m, p.sl) : '—'}</button></td>` : ''}<td><div class="act">${p.managed ? '' : `<button type="button" class="more" data-half="${p.id}" title="Close part of the position" aria-label="Close part of the position">…</button>`}<button type="button" class="dn" data-close="${p.id}">Close</button></div></td></tr>`;
      });
      el.innerHTML = table(head, rows, 'No open positions', all.length);
    } else if (S.ptab === 'orders') {
      const head = [['Time', 0, (o) => ts(o.created_at)], ['Market', 0, (o) => o.symbol], ['Type', 0, (o) => o.kind], ['Side', 0, (o) => o.side], ['Size', 1, (o) => o.qty * (o.price || 0)], ['Price', 1, (o) => o.price], ['Reduce Only'], ['TP / SL', 1], ['Expires', 0, (o) => (o.expires_at ? ts(o.expires_at) : Infinity)], ['', 1]];
      el.innerHTML = table(head, sortList(shown(st.orders), head).map((o) => {
        const m = BY[o.symbol];
        return `<tr${go(o.symbol, ts(o.created_at), '', ` data-px="${o.price || ''}"`)}><td>${tm(o.created_at)}</td><td>${sym(o.symbol)}</td><td>${KIND[o.kind] || esc(o.kind)}${o.triggered ? ' <span class="sub">triggered</span>' : ''}</td><td>${side(o.side)}</td><td class="num">${sizeCell(m, o.qty)}</td><td class="num">${px(m, o.price)}${o.kind === 'stop_limit' ? ' → ' + px(m, o.limit_price) : ''}</td><td>${o.reduce_only ? 'Yes' : 'No'}</td><td class="num">${o.tp ? px(m, o.tp) : '—'} / ${o.sl ? px(m, o.sl) : '—'}</td><td class="num" style="white-space:nowrap">${o.expires_at ? tm(o.expires_at) : 'GTC'}</td><td><div class="act"><button type="button" class="dn" data-cancel="${o.id}">Cancel</button></div></td></tr>`;
      }), 'No open orders', st.orders.length);
      if (st.orders.length) el.insertAdjacentHTML('afterbegin', '<div style="padding:8px 12px;text-align:right"><button class="t-danger" type="button" data-cancelall>Cancel all orders</button></div>');
    } else if (S.ptab === 'phist') {
      const R = { close: 'Closed', reduce: 'Reduced', tp: 'Take profit', sl: 'Stop loss', liquidation: 'Liquidation', stop_out: 'Stop-out', breach: 'Rule breach', phase: 'Phase passed', admin: 'Closed by admin' };
      const head = [['Closed', 0, (h) => ts(h.closed_at)], ['Market', 0, (h) => h.symbol], ['Side', 0, (h) => h.side], ['Size', 1, (h) => h.lots], ['Entry', 1], ['Exit', 1], ['PnL', 1, (h) => h.pnl], ['Fees', 1, (h) => h.fee], ['Reason', 0, (h) => R[h.reason] || h.reason || '']];
      el.innerHTML = table(head, sortList(shown(st.history), head).map((h) => {
        const m = BY[h.symbol] || S.m;
        // Lots from the server (account measure, as in portal and MT5) — same form for each trade.
        const size = `${lotsF(h.lots)} lots <span class="sub">${qtyF(m, h.qty)} ${esc(m.base)}</span>`;
        return `<tr${go(h.symbol, ts(h.opened_at), ts(h.closed_at), ` data-hid="${h.id}"`)}><td>${tm(h.closed_at)}</td><td>${sym(h.symbol)}</td><td>${side(h.side)}</td><td class="num">${size}</td><td class="num">${px(m, h.entry)}</td><td class="num">${px(m, h.close)}</td><td class="num ${cls(h.pnl)}">${sUsd(h.pnl)}</td><td class="num">${usd(h.fee)}</td><td><span class="t-pill ${h.reason === 'tp' ? 'ok' : ['sl', 'liquidation', 'stop_out', 'breach'].includes(h.reason) ? 'bad' : ''}">${R[h.reason] || esc(h.reason || '')}</span></td></tr>`;
      }), 'No closed positions yet', st.history.length);
      // The state carries the last 100 closed positions; say so instead of passing it off as the whole history.
      if (st.history.length >= 100) el.insertAdjacentHTML('beforeend', '<p class="t-hint" style="padding:8px 12px">The last 100 closed positions. The full history is in Report.</p>');
    } else if (S.ptab === 'ohist' || S.ptab === 'fills') {
      const list = S.ptab === 'fills' ? st.order_history.filter((o) => o.status === 'filled') : st.order_history;
      const K = KIND;
      const head = [['Time', 0, (o) => ts(o.done_at || o.created_at)], ['Market', 0, (o) => o.symbol], ['Type', 0, (o) => K[o.kind] || o.kind], ['Side', 0, (o) => o.side], ['Size', 1, (o) => o.qty * (o.fill_price || o.price || 0)], ['Price', 1, (o) => o.price], ['Filled at', 1, (o) => o.fill_price], ['Status', 0, (o) => o.status], ['Note']];
      el.innerHTML = table(head, sortList(shown(list), head).map((o) => {
        const m = BY[o.symbol] || S.m;
        const t = ts(o.done_at || o.created_at);
        return `<tr${go(o.symbol, t, t)}><td>${tm(o.done_at || o.created_at)}</td><td>${sym(o.symbol)}</td><td>${K[o.kind] || o.kind}${o.reduce_only ? ' · RO' : ''}</td><td>${side(o.side)}</td><td class="num">${sizeCell(m, o.qty)}</td><td class="num">${o.price ? px(m, o.price) : 'Market'}</td><td class="num">${o.fill_price ? px(m, o.fill_price) : '—'}</td><td><span class="t-pill ${o.status === 'filled' ? 'ok' : o.status === 'rejected' ? 'bad' : ''}">${o.status}</span></td><td style="color:var(--muted);white-space:normal;min-width:180px">${esc(o.note || '')}</td></tr>`;
      }), S.ptab === 'fills' ? 'No trades yet' : 'No orders yet', list.length);
      if (st.order_history.length >= 100) el.insertAdjacentHTML('beforeend', '<p class="t-hint" style="padding:8px 12px">The last 100 orders.</p>');
    } else if (S.ptab === 'rules') {
      const a = st.account, mt = a.metrics;
      const eq = a.balance + livePos().reduce((s, p) => s + (p.pnl || 0), 0);
      const meter = (used, max) => { const f = max > 0 ? Math.max(0, Math.min(100, (used / max) * 100)) : 0; return `<div class="t-meter"><i class="${f > 80 ? 'bad' : f > 50 ? 'warn' : ''}" style="width:${f}%"></i></div>`; };
      const dayLim = (mt.max_daily_loss_pct / 100) * a.size, ddLim = (mt.max_overall_loss_pct / 100) * a.size;
      el.innerHTML = `<div class="t-rules">
        <div class="t-kv"><small>Daily loss left</small><b class="num">${usd(eq - mt.daily_floor)}</b>${meter(dayLim - (eq - mt.daily_floor), dayLim)}<p>Limit ${mt.max_daily_loss_pct}% · floor ${usd(mt.daily_floor)}</p></div>
        <div class="t-kv"><small>Max drawdown left</small><b class="num">${usd(eq - mt.overall_floor)}</b>${meter(ddLim - (eq - mt.overall_floor), ddLim)}<p>Limit ${mt.max_overall_loss_pct}% · floor ${usd(mt.overall_floor)}</p></div>
        <div class="t-kv"><small>Profit target</small><b class="num">${mt.target_equity ? usd(mt.target_equity) : 'None'}</b>${mt.target_equity ? meter(a.balance - a.size, mt.target_equity - a.size) : ''}<p>Profit so far ${pct(mt.profit_pct)}</p></div>
        <div class="t-kv"><small>Trading days</small><b class="num">${mt.trading_days} / ${mt.min_trading_days}</b><p>A day counts when you hold a position.</p></div>
        <div class="t-kv"><small>Exposure cap</small><b class="num">${fx(openLots(a), 2)} / ${fx(a.max_lots, 2)} lots</b>${meter(openLots(a), a.max_lots)}<p>All open positions together${a.other_lots ? ', including Trade BOT' : ''}.</p></div>
      </div>`;
    }
  }
  /* Table actions one at a time per object: a double click on "Close 50%" sent two
     halves and closed the whole position. The button is disabled until the reply
     (rows are no longer rebuilt every tick, so this stays visible). */
  const busy = new Set();
  async function once(key, btn, fn) {
    if (busy.has(key)) return;
    busy.add(key);
    if (btn) btn.disabled = true;
    try { await fn(); } finally { busy.delete(key); if (btn && btn.isConnected) btn.disabled = false; }
  }
  $('tTable').addEventListener('click', async (e) => {
    const t = e.target;
    if (t.closest('[data-signin]')) return openLogin();
    if (t.closest('[data-add-acc]')) return openLogin(true);
    const acc = t.closest('[data-acc]');
    if (acc) return selectAccount(+acc.dataset.acc);
    const sh = t.closest('th[data-sort]');
    if (sh) return toggleSort(sh.dataset.sort);
    if (t.closest('[data-fclear]')) { S.fsyms.clear(); saveF(); renderFiltN(); return renderTables(); }
    const cl = t.closest('[data-close]'), hf = t.closest('[data-half]');
    if (hf) return closePart(+hf.dataset.half, hf);
    if (cl) return closePos(+cl.dataset.close, null, cl);
    const cn = t.closest('[data-cancel]');
    if (cn) {
      return once('ord' + cn.dataset.cancel, cn, async () => {
        try { applyState(await api(`/api/terminal/orders/${cn.dataset.cancel}?account_id=${S.accId}`, { method: 'DELETE' })); toast('Order cancelled'); } catch (er) { toast('Cancel failed', er.message, true); refresh(true); }
      });
    }
    const ca = t.closest('[data-cancelall]');
    if (ca) {
      return once('cancelall', ca, async () => {
        try { applyState(await api('/api/terminal/cancel-all', { method: 'POST', body: JSON.stringify({ account_id: S.accId }) })); toast('All orders cancelled'); } catch (er) { toast('Cancel failed', er.message, true); }
      });
    }
    const tps = t.closest('[data-tpsl]');
    if (tps) return editTpsl(+tps.dataset.tpsl);
    const row = t.closest('tr[data-go]');
    if (row && !t.closest('button, a, input, select, label')) focusRow(row);
  });
  /* Close a position: `lots` = part of it (0.01 steps, at least 0.01 lots stay open),
     null = all of it. */
  function closePos(id, lots, btn) {
    return once('pos' + id, btn, async () => {
      const p = S.st && S.st.positions.find((x) => x.id === id);
      if (!p) return;
      const m = BY[p.symbol];
      const part = lots != null && m && lots < p.qty / m.contract - 1e-9;
      try {
        const body = { account_id: S.accId, max_slippage_pct: Math.max(S.slip, 2) };
        if (part) body.qty = +(lots * m.contract).toFixed(8);
        else leaveRow([id]);
        applyState(await api(`/api/terminal/positions/${id}/close`, { method: 'POST', body: JSON.stringify(body) }));
        const h = S.st && S.st.history[0];
        toast(part ? `Closed ${lots.toFixed(2)} lots` : 'Position closed', h ? `${h.symbol} ${sUsd(h.pnl)}` : '');
        beep(h && h.pnl < 0 ? 'bad' : 'good');
      } catch (er) { if (!part) comeBack([id]); toast('Close failed', er.message, true); refresh(true); }
    });
  }
  /* "…" in the Positions row: choose how much to close, in lots or % of the position. */
  async function closePart(id, btn) {
    const p = S.st && S.st.positions.find((x) => x.id === id);
    const m = p && BY[p.symbol];
    if (!m) return;
    const all = Math.round((p.qty / m.contract) * 100) / 100;
    if (all < 0.02) return toast('Position too small to split', 'Use Close to close the whole position.', true);
    const pr = (v) => `<button type="button" class="t-cp-pr" data-cp="${v}">${v}%</button>`;
    const box = confirmBox(`Close part · ${p.symbol} ${p.side === 'buy' ? 'Long' : 'Short'} ${all.toFixed(2)} lots`, `
      <div class="t-cp">
        <label class="t-fld"><span>Lots to close</span><div class="t-in"><input id="cpLots" inputmode="decimal" value="${(Math.floor(all * 50) / 100).toFixed(2)}"></div></label>
        <input id="cpRange" type="range" min="1" max="100" step="1" value="50" aria-label="Share of the position">
        <div class="t-cp-row">${[25, 50, 75, 100].map(pr).join('')}</div>
        <p class="t-hint" id="cpInfo"></p>
      </div>`, 'Close');
    const L = $('cpLots'), R = $('cpRange'), I = $('cpInfo'), ok_ = $('tConfirmOk');
    const lotsOf_ = () => Math.round((numOf(L.value) || 0) * 100) / 100;
    const check = () => {
      const raw = numOf(L.value) || 0, v = lotsOf_(), rest = Math.round((all - v) * 100) / 100;
      let msg = '', bad = false;
      if (!(v >= 0.01)) { msg = 'Minimum is 0.01 lots.'; bad = true; }
      else if (Math.abs(raw - v) > 1e-9) { msg = 'Size goes in steps of 0.01 lots.'; bad = true; }
      else if (v > all + 1e-9) { msg = `The position has ${all.toFixed(2)} lots.`; bad = true; }
      else if (rest > 1e-9 && rest < 0.01) { msg = 'At least 0.01 lots must stay open, or close all of it.'; bad = true; }
      else msg = rest > 1e-9 ? `${v.toFixed(2)} lots close (${Math.round((v / all) * 100)}%), ${rest.toFixed(2)} lots stay open.` : 'The whole position closes.';
      I.textContent = msg; I.classList.toggle('bad', bad); ok_.disabled = bad;
    };
    // Nearest 0.01 lots to that share; below 100% it always leaves at least 0.01 lots open.
    const fromPct = (pc) => { L.value = (pc >= 100 ? all : Math.min(all - 0.01, Math.max(0.01, Math.round(all * pc) / 100))).toFixed(2); R.value = pc; check(); };
    L.addEventListener('input', () => { R.value = Math.max(1, Math.min(100, Math.round((lotsOf_() / all) * 100))); check(); });
    R.addEventListener('input', () => fromPct(+R.value));
    $('tConfirmBody').querySelectorAll('[data-cp]').forEach((b) => b.addEventListener('click', () => fromPct(+b.dataset.cp)));
    check();
    const go = await box;
    ok_.disabled = false;
    if (!go) return;
    const v = lotsOf_();
    if (v >= 0.01 && v <= all + 1e-9) closePos(id, v >= all - 1e-9 ? null : v, btn);
  }
  /* Reverse on a hedging account (as in MT5): close this position, then open the same
     size the other way. Positions never net, so one doubled order would only add a
     second, opposite position next to this one. */
  function reversePos(id, btn) {
    return once('pos' + id, btn, async () => {
      const p = S.st && S.st.positions.find((x) => x.id === id);
      const m = p && BY[p.symbol];
      if (!m) return;
      const side = p.side === 'buy' ? 'sell' : 'buy';
      try {
        applyState(await api(`/api/terminal/positions/${id}/close`, { method: 'POST', body: JSON.stringify({ account_id: S.accId, max_slippage_pct: Math.max(S.slip, 2) }) }));
      } catch (er) { toast('Reverse failed', er.message, true); refresh(true); return; }
      try {
        applyState(await api('/api/terminal/orders', { method: 'POST', body: JSON.stringify({
          account_id: S.accId, symbol: m.sym, side, kind: 'market', qty: p.qty,
          reduce_only: false, max_slippage_pct: Math.max(S.slip, 2),
        }) }));
        toast('Position reversed', `${side === 'buy' ? 'Long' : 'Short'} ${lotsOf(m, p.qty)} ${m.sym}`);
      } catch (er) { toast('Closed, new position not opened', er.message, true); refresh(true); }
    });
  }
  async function editTpsl(id) {
    const p = S.st.positions.find((x) => x.id === id);
    if (!p) return;
    const m = BY[p.symbol];
    const okk = await confirmBox(`TP / SL · ${p.symbol} ${p.side === 'buy' ? 'Long' : 'Short'}`, `<p>Entry ${px(m, p.entry)} · mark ${px(m, S.mids[m.hl] || p.mark)}</p>
      <div class="t-tpsl" style="margin-top:14px"><label class="t-fld"><span>Take profit</span><div class="t-in"><input id="eTp" inputmode="decimal" value="${p.tp || ''}" placeholder="—"></div></label>
      <label class="t-fld"><span>Stop loss</span><div class="t-in"><input id="eSl" inputmode="decimal" value="${p.sl || ''}" placeholder="—"></div></label></div>
      <p class="t-hint" style="margin-top:10px">Leave a field empty to remove it.</p>`, 'Save');
    if (!okk) return;
    const tp = numOf($('eTp').value) || null, sl = numOf($('eSl').value) || null;
    await once('pos' + id, null, async () => {
      try {
        applyState(await api(`/api/terminal/positions/${id}`, { method: 'PATCH', body: JSON.stringify({ account_id: S.accId, tp, sl }) }));
        toast('TP / SL updated');
      } catch (er) { toast('Could not update', er.message, true); refresh(true); }
    });
  }
  $('tCloseAll').onclick = async () => {
    if (!S.st || !S.st.positions.length) return;
    const okk = await confirmBox('Close all positions', `<p>Close <b>${S.st.positions.length}</b> open position(s) at market?</p>`, 'Close All', 'sell');
    if (!okk) return;
    await once('closeall', $('tCloseAll'), async () => {
      const ids = S.st.positions.map((p) => p.id);
      leaveRow(ids);
      try { applyState(await api('/api/terminal/close-all', { method: 'POST', body: JSON.stringify({ account_id: S.accId }) })); toast('All positions closed'); } catch (er) { comeBack(ids); toast('Close failed', er.message, true); refresh(true); }
    });
  };

  /* =====================================================================
     TRADING TOOLS: break-even, trailing stop, orders from the chart, one-click,
     keyboard, alerts, sounds and notifications, account report
     ===================================================================== */
  const lsJson = (k, d) => { try { return JSON.parse(ls.get(k, '')) || d; } catch (e) { return d; } };
  const PREF = Object.assign({ quick: true, keys: false, sounds: true, notify: false, lots: 0.01 }, lsJson('pf_term_prefs', {}));
  const savePref = () => ls.set('pf_term_prefs', JSON.stringify(PREF));
  const tradable = () => S.token && S.st && S.st.account && S.st.account.tradable && !S.imp;

  /* ---------- sounds and notifications ---------- */
  let audio = null;
  function beep(kind) {
    if (!PREF.sounds) return;
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const notes = { fill: [660, 880], good: [660, 990], bad: [440, 300], alert: [880, 880] }[kind] || [660];
      notes.forEach((f, i) => {
        const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + i * 0.11;
        o.type = 'sine'; o.frequency.value = f;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(0.09, t + 0.015);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.1);
        o.connect(g).connect(audio.destination);
        o.start(t); o.stop(t + 0.11);
      });
    } catch (e) {}
  }
  function pushNote(title, body) {
    if (!PREF.notify || !('Notification' in window) || Notification.permission !== 'granted' || !document.hidden) return;
    try { new Notification(title, { body, icon: '/static/img/icon-192.png' }); } catch (e) {}
  }
  function signal(kind, title, body, bad) {
    beep(kind);
    pushNote(title, body);
    if (title) toast(title, body, bad);
  }
  /* Warns once per account and day when equity gets close to a loss limit. */
  function watchLimits(st) {
    const a = st.account, m = a && a.metrics;
    if (!m || !a.tradable) return;
    const floor = Math.max(m.daily_floor || 0, m.overall_floor || 0), room = a.equity - floor;
    const near = (a.size || 0) * 0.005;
    const key = `${a.id}:${(st.server_time || '').slice(0, 10)}`;
    if (floor > 0 && room <= near && room > 0 && watchLimits.seen !== key) {
      watchLimits.seen = key;
      signal('bad', 'Close to your loss limit', `${usd(room)} left before an account rule is breached.`, true);
    }
  }

  /* ---------- break-even and trailing stop ---------- */
  function breakEven(id, btn) {
    return once('pos' + id, btn, async () => {
      try {
        applyState(await api(`/api/terminal/positions/${id}/break-even`, { method: 'POST', body: JSON.stringify({ account_id: S.accId }) }));
        toast('Stop moved to break-even');
      } catch (er) { toast('Break-even not set', er.message, true); }
    });
  }
  async function trailDialog(id) {
    const p = S.st.positions.find((x) => x.id === id);
    if (!p) return;
    const m = BY[p.symbol], mk = S.mids[m.hl] || p.mark || p.entry;
    const preset = (pc) => roundPx(m, mk * pc / 100);
    const okk = await confirmBox(`Trailing stop · ${p.symbol} ${p.side === 'buy' ? 'Long' : 'Short'}`, `
      <p>The stop follows the best price at this distance and never moves back.</p>
      <label class="t-fld" style="margin-top:12px"><span>Distance (price)</span><div class="t-in"><input id="eTrail" inputmode="decimal" value="${p.trail || preset(0.5)}"></div></label>
      <div class="t-trail-pre">${[0.25, 0.5, 1, 2].map((v) => `<button type="button" data-v="${preset(v)}">${v}%</button>`).join('')}</div>
      <p class="t-hint" style="margin-top:10px">Set 0 to turn trailing off. The current stop stays where it is.</p>`, 'Save');
    if (!okk) return;
    const trail = numOf($('eTrail').value) || 0;
    await once('pos' + id, null, async () => {
      try {
        applyState(await api(`/api/terminal/positions/${id}`, { method: 'PATCH', body: JSON.stringify({ account_id: S.accId, tp: p.tp, sl: p.sl, trail }) }));
        toast(trail ? 'Trailing stop on' : 'Trailing stop off', trail ? `Distance ${px(m, trail)}` : '');
      } catch (er) { toast('Trailing stop not set', er.message, true); }
    });
  }
  $('tConfirmBody').addEventListener('click', (e) => {
    const b = e.target.closest('.t-trail-pre [data-v]');
    if (b) $('eTrail').value = b.dataset.v;
  });

  /* ---------- candle countdown under the price label on the axis ---------- */
  const cdEl = document.createElement('div');
  cdEl.className = 't-cd'; cdEl.hidden = true;
  $('tChart').appendChild(cdEl);
  function cdText(ms) {
    const t = Math.max(0, Math.ceil(ms / 1000)), d = Math.floor(t / 86400), h = Math.floor(t / 3600) % 24;
    const m = Math.floor(t / 60) % 60, sec = t % 60, p2 = (v) => String(v).padStart(2, '0');
    if (d) return `${d}d ${p2(h)}:${p2(m)}`;
    return (h ? p2(h) + ':' : '') + p2(m) + ':' + p2(sec);
  }
  function placeCd() {
    if (!chart || !lastBar || cTab !== 'chart' || !csv('lastLabel')) { cdEl.hidden = true; return; }
    const step = F.MS[S.interval];
    let end = lastBar.timestamp + step;
    if (end <= Date.now()) end = Math.floor(Date.now() / step + 1) * step;   // no new candle yet
    let y = null, pane = null, w = 60;
    try {
      pane = chart.getSize('candle_pane');
      w = chart.getSize('candle_pane', 'yAxis').width;
      const c = chart.convertToPixel({ timestamp: lastBar.timestamp, value: lastBar.close }, { paneId: 'candle_pane', absolute: true });
      y = c && c.y;
    } catch (e) {}
    const show = ok(y) && (!pane || (y > pane.top && y + 24 < pane.top + pane.height));
    cdEl.hidden = !show;
    if (!show) return;
    const txt = cdText(end - Date.now());
    if (cdEl.textContent !== txt) cdEl.textContent = txt;
    cdEl.style.width = Math.round(Math.min(w, szerTekstu(px(S.m, lastBar.close)) + 12)) + 'px';
    cdEl.style.transform = `translate(${csv('axPos') === 'left' ? 0 : Math.round($('tChart').clientWidth - w)}px,${Math.round(y + 10)}px)`;
    cdEl.classList.toggle('dn', lastBar.close < lastBar.open);
  }
  (function cdLoop() { if (!document.hidden) placeCd(); requestAnimationFrame(cdLoop); })();

  /* ---------- orders and alerts from the chart ---------- */
  const plus = document.createElement('button');
  plus.type = 'button'; plus.className = 't-plus'; plus.hidden = true; plus.textContent = '+';
  plus.title = 'Order or alert at this price';
  const plusMenu = document.createElement('div');
  plusMenu.className = 't-plus-menu'; plusMenu.hidden = true;
  $('tChart').append(plus, plusMenu);
  let plusPx = null;
  const priceAtY = (y) => {
    try { const pt = chart.convertFromPixel({ x: 40, y }, { paneId: 'candle_pane', absolute: true }); return pt && ok(pt.value) && pt.value > 0 ? pt.value : null; } catch (e) { return null; }
  };
  $('tChart').addEventListener('mousemove', (e) => {
    if (!chart || !plusMenu.hidden || !matchMedia('(hover:hover)').matches) return;
    if (armedId || e.target.closest('.t-grip,.t-pb,.t-th,.t-tp-panel,.t-oc')) { plus.hidden = true; return; }
    const r = $('tChart').getBoundingClientRect(), y = e.clientY - r.top, v = priceAtY(y);
    let w = 60;
    try { w = chart.getSize('candle_pane', 'yAxis').width; } catch (er) {}
    if (v == null || !S.m) { plus.hidden = true; return; }
    plusPx = roundPx(S.m, v);
    plus.hidden = false;
    plus.style.transform = `translate(${Math.round(csv('axPos') === 'left' ? w + 6 : r.width - w - 26)}px,${Math.round(y - 10)}px)`;
  });
  $('tChart').addEventListener('mouseleave', () => { if (plusMenu.hidden) plus.hidden = true; });
  ['mousedown', 'mouseup', 'click'].forEach((t) => [plus, plusMenu].forEach((el) => el.addEventListener(t, (e) => e.stopPropagation())));
  plus.addEventListener('click', () => {
    const m = S.m, mk = S.mids[m.hl] || 0, above = plusPx > mk, l = lotsF(PREF.lots);
    const opt = (side, kind, label) => `<button type="button" data-po="${side}:${kind}"${tradable() ? '' : ' disabled'}><span class="${side === 'buy' ? 'up' : 'dn'}">${label}</span> ${l} lots</button>`;
    plusMenu.innerHTML = `<h6>${px(m, plusPx)}</h6>`
      + (above ? opt('sell', 'limit', 'Sell limit') + opt('buy', 'stop', 'Buy stop') : opt('buy', 'limit', 'Buy limit') + opt('sell', 'stop', 'Sell stop'))
      + '<button type="button" data-po="alert">Set price alert</button>';
    const r = $('tChart').getBoundingClientRect(), tr = plus.getBoundingClientRect();
    plusMenu.hidden = false;
    plusMenu.style.transform = `translate(${Math.round(tr.left - r.left - 170)}px,${Math.round(Math.min(tr.top - r.top, r.height - plusMenu.offsetHeight - 6))}px)`;
  });
  document.addEventListener('mousedown', (e) => { if (!plusMenu.hidden && !e.target.closest('.t-plus-menu,.t-plus')) { plusMenu.hidden = true; plus.hidden = true; } });
  plusMenu.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-po]');
    if (!b) return;
    plusMenu.hidden = true; plus.hidden = true;
    if (b.dataset.po === 'alert') return addAlert(S.sym, plusPx);
    const [side, kind] = b.dataset.po.split(':'), m = S.m;
    await placeOrder({ side, kind, price: plusPx, qty: +(PREF.lots * m.contract).toFixed(8) }, `${kind === 'limit' ? 'Limit' : 'Stop'} order placed`);
  });
  async function placeOrder(o, title) {
    if (!S.token) return openModal('tReady');
    const m = S.m;
    try {
      const st = await api('/api/terminal/orders', { method: 'POST', body: JSON.stringify({ account_id: S.accId, symbol: m.sym, reduce_only: false, max_slippage_pct: S.slip, ...o }) });
      applyState(st);
      toast(title, `${o.side === 'buy' ? 'Buy' : 'Sell'} ${lotsOf(m, o.qty)} ${m.sym}${o.price ? ' at ' + px(m, o.price) : ''}`);
      beep('fill');
    } catch (er) { toast('Order rejected', er.message, true); beep('bad'); }
  }
  /* Drag a pending order's dot: the line follows, the new price goes out on release. */
  function dragOrder(id) {
    const o = S.st && S.st.orders.find((x) => x.id === id);
    if (!o) return;
    const m = BY[o.symbol], r = $('tChart').getBoundingClientRect();
    S.ordDrag = { id, v: ordPx(o) };
    const mv = (ev) => {
      const v = priceAtY(ev.clientY - r.top);
      if (v != null) { S.ordDrag.v = roundPx(m, v); drawLines(); }
    };
    const up = async (ev) => {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      if (ev && ev.type === 'pointercancel') { S.ordDrag = null; return drawLines(); }   // a gesture the browser took over never moves a live order
      const price = S.ordDrag.v;
      if (price === ordPx(o)) { S.ordDrag = null; return drawLines(); }
      try {
        const st = await api(`/api/terminal/orders/${id}`, { method: 'PATCH', body: JSON.stringify({ account_id: S.accId, price }) });
        S.ordDrag = null;
        applyState(st);
        toast('Order moved', `${o.symbol} at ${px(m, price)}`);
      } catch (er) { S.ordDrag = null; drawLines(); toast('Order not moved', er.message, true); }
    };
    window.addEventListener('pointermove', mv);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  }

  /* ---------- price alerts: kept in this browser, checked while the tab is open ---------- */
  S.alerts = lsJson('pf_term_alerts', []);
  const saveAlerts = () => ls.set('pf_term_alerts', JSON.stringify(S.alerts));
  function addAlert(sym, price) {
    const m = BY[sym], mk = S.mids[m.hl];
    if (!mk) return toast('No live price yet', 'Try again in a moment.', true);
    S.alerts.push({ id: Date.now(), sym, price, above: price > mk });
    saveAlerts(); drawLines();
    toast('Price alert set', `${sym} at ${px(m, price)}`);
  }
  function checkAlerts() {
    if (!S.alerts.length) return;
    const hit = S.alerts.filter((a) => { const v = S.mids[BY[a.sym] ? BY[a.sym].hl : '']; return v && (a.above ? v >= a.price : v <= a.price); });
    if (!hit.length) return;
    S.alerts = S.alerts.filter((a) => !hit.includes(a));
    saveAlerts(); drawLines();
    hit.forEach((a) => signal('alert', `${a.sym} reached ${px(BY[a.sym], a.price)}`, 'Price alert'));
  }
  setInterval(checkAlerts, 1000);

  /* ---------- one-click trading and keyboard ---------- */
  const oc = document.createElement('div');
  oc.className = 't-oc'; oc.hidden = true;
  oc.innerHTML = `<span class="t-oc-grip" title="Drag to move · double-click to reset" aria-hidden="true"><svg viewBox="0 0 6 14" width="6" height="14"><circle cx="1.2" cy="2" r="1.1"/><circle cx="4.8" cy="2" r="1.1"/><circle cx="1.2" cy="7" r="1.1"/><circle cx="4.8" cy="7" r="1.1"/><circle cx="1.2" cy="12" r="1.1"/><circle cx="4.8" cy="12" r="1.1"/></svg></span>
    <button type="button" class="s" data-oc="sell"><small>Sell</small><b data-oc-b>—</b></button>
    <input data-oc-l inputmode="decimal" aria-label="Lots" title="Lots">
    <button type="button" class="b" data-oc="buy"><small>Buy</small><b data-oc-a>—</b></button>`;
  $('tChart').appendChild(oc);
  ['mousedown', 'mouseup', 'click', 'wheel'].forEach((t) => oc.addEventListener(t, (e) => e.stopPropagation()));
  /* The whole panel moves as one, by its grip. Kept as a share of the chart size, so it
     stays in the same spot (and inside the chart) when the window resizes. */
  const OC_KEY = 'pf_term_oc_pos', ocGrip = oc.querySelector('.t-oc-grip');
  let ocPos = null;
  try { ocPos = JSON.parse(localStorage.getItem(OC_KEY) || 'null'); } catch (e) { ocPos = null; }
  function placeOc() {
    if (!ocPos || oc.hidden) { oc.style.left = oc.style.top = oc.style.right = ''; return; }
    const ch = $('tChart'), W = ch.clientWidth, H = ch.clientHeight;
    const x = Math.max(0, Math.min(W - oc.offsetWidth, ocPos.x * W)), y = Math.max(0, Math.min(H - oc.offsetHeight, ocPos.y * H));
    oc.style.right = 'auto'; oc.style.left = `${x}px`; oc.style.top = `${y}px`;
  }
  ocGrip.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    const ch = $('tChart'), r0 = ch.getBoundingClientRect(), b0 = oc.getBoundingClientRect();
    const dx = e.clientX - b0.left, dy = e.clientY - b0.top;
    ocGrip.setPointerCapture(e.pointerId); oc.classList.add('drag');
    const move = (ev) => {
      const W = ch.clientWidth, H = ch.clientHeight;
      const x = Math.max(0, Math.min(W - oc.offsetWidth, ev.clientX - r0.left - dx));
      const y = Math.max(0, Math.min(H - oc.offsetHeight, ev.clientY - r0.top - dy));
      ocPos = { x: x / W, y: y / H }; placeOc();
    };
    const up = () => {
      ocGrip.removeEventListener('pointermove', move); ocGrip.removeEventListener('pointerup', up); ocGrip.removeEventListener('pointercancel', up);
      oc.classList.remove('drag');
      try { if (ocPos) localStorage.setItem(OC_KEY, JSON.stringify(ocPos)); } catch (er) {}
    };
    ocGrip.addEventListener('pointermove', move); ocGrip.addEventListener('pointerup', up); ocGrip.addEventListener('pointercancel', up);
  });
  ocGrip.addEventListener('dblclick', (e) => {
    e.stopPropagation(); ocPos = null; placeOc();
    try { localStorage.removeItem(OC_KEY); } catch (er) {}
  });
  window.addEventListener('resize', placeOc);
  const ocLots = oc.querySelector('[data-oc-l]');
  ocLots.addEventListener('change', () => {
    const v = Math.max(0.01, Math.round((numOf(ocLots.value) || 0.01) * 100) / 100);
    PREF.lots = v; savePref(); ocLots.value = v.toFixed(2);
  });
  function renderOc() {
    const was = oc.hidden;
    oc.hidden = !PREF.quick || cTab !== 'chart';
    if (was && !oc.hidden) placeOc();
    if (oc.hidden || !S.m) return;
    if (document.activeElement !== ocLots) ocLots.value = (+PREF.lots).toFixed(2);
    const [bid, ask] = S.top || [];
    oc.querySelector('[data-oc-b]').textContent = bid ? px(S.m, bid) : '—';
    oc.querySelector('[data-oc-a]').textContent = ask ? px(S.m, ask) : '—';
  }
  setInterval(() => { if (!document.hidden) renderOc(); }, 200);
  const quick = (side) => {
    if (!tradable()) return S.token ? toast('Trading is off on this account', '', true) : openModal('tReady');
    return placeOrder({ side, kind: 'market', qty: +(PREF.lots * S.m.contract).toFixed(8) }, 'Order filled');
  };
  oc.addEventListener('click', (e) => { const b = e.target.closest('[data-oc]'); if (b) quick(b.dataset.oc); });
  document.addEventListener('keydown', (e) => {
    if (!PREF.keys || e.repeat || e.metaKey || e.ctrlKey || e.altKey || modalOpen || e.target.closest('input,textarea,select')) return;
    // Several positions can be open on one market (hedging): X and R act on the newest.
    const k = e.key.toLowerCase(), p = S.st && S.st.positions.filter((x) => x.symbol === S.sym).sort((a, b) => b.id - a.id)[0];
    if (k === 'b') quick('buy');
    else if (k === 's') quick('sell');
    else if (k === 'x' && p) closePos(p.id, null, null);
    else if (k === 'r' && p) reversePos(p.id, null);
    else return;
    e.preventDefault();
  });

  /* ---------- settings menu in the footer ---------- */
  dropdown($('tFTools'), $('tToolsMenu'), (mn) => {
    const ck = (k, label, hint) => `<label class="t-tool"><input type="checkbox" data-pref="${k}"${PREF[k] ? ' checked' : ''}><span><b>${label}</b><small>${hint}</small></span></label>`;
    mn.innerHTML = ck('quick', 'Quick Trade buttons', 'Buy and Sell on the chart. One click sends a market order, with no confirmation.')
      + ck('keys', 'Keyboard trading', 'B buy, S sell, X close, R reverse. Orders go out at once.')
      + ck('sounds', 'Sounds', 'Fills, TP and SL, alerts and loss-limit warnings.')
      + ck('notify', 'Browser notifications', 'The same events while this tab is in the background.')
      + `<h6>Price alerts</h6>${S.alerts.map((a) => `<div class="t-al"><span>${esc(a.sym)} ${px(BY[a.sym], a.price)}</span><button type="button" data-al="${a.id}" aria-label="Remove alert">✕</button></div>`).join('') || '<p class="t-hint" style="padding:2px 12px 8px">Hover the chart and press + to add one.</p>'}`;
  });
  $('tToolsMenu').addEventListener('click', (e) => {
    e.stopPropagation();
    const b = e.target.closest('[data-al]');
    if (b) {
      S.alerts = S.alerts.filter((a) => a.id !== +b.dataset.al);
      saveAlerts(); drawLines();
      b.closest('.t-al').remove();
    }
  });
  $('tToolsMenu').addEventListener('change', async (e) => {
    const c = e.target.closest('[data-pref]');
    if (!c) return;
    const k = c.dataset.pref;
    if (k === 'notify' && c.checked && 'Notification' in window && Notification.permission !== 'granted') {
      const got = await Notification.requestPermission().catch(() => 'denied');
      if (got !== 'granted') { c.checked = false; toast('Notifications are blocked', 'Allow them for this site in your browser settings.', true); return; }
    }
    PREF[k] = c.checked; savePref(); renderOc();
    if (k === 'sounds' && c.checked) beep('fill');
  });

  /* ---------- account report and journal ---------- */
  let report = null;
  async function loadReport() {
    const acc = S.accId;
    try {
      const d = await api('/api/terminal/history?account_id=' + acc);
      if (acc !== S.accId) return;
      report = { acc, rows: d.history, start: d.initial_balance };
    } catch (er) { report = { acc, rows: [], start: 0, err: er.message }; }
    if (S.ptab === 'report') renderTables();
  }
  function reportHtml() {
    if (!report || report.acc !== S.accId) { loadReport(); return '<div class="t-empty">Loading…</div>'; }
    if (report.err) return `<div class="t-empty">${esc(report.err)}</div>`;
    const rows = report.rows;
    if (!rows.length) return '<div class="t-empty">The report starts with your first closed trade.</div>';
    const wins = rows.filter((r) => r.pnl > 0), losses = rows.filter((r) => r.pnl < 0);
    const gw = wins.reduce((s, r) => s + r.pnl, 0), gl = -losses.reduce((s, r) => s + r.pnl, 0);
    const net = gw - gl;
    // Drawdown on closed results, oldest trade first, from the starting balance.
    let bal = report.start || 0, peak = bal, dd = 0;
    [...rows].reverse().forEach((r) => { bal += r.pnl; peak = Math.max(peak, bal); dd = Math.max(dd, peak - bal); });
    const sym = {};
    rows.forEach((r) => { const x = sym[r.symbol] = sym[r.symbol] || { n: 0, pnl: 0 }; x.n++; x.pnl += r.pnl; });
    const kv = (l, v, c) => `<div class="t-rep-k"><small>${l}</small><b class="num ${c || ''}">${v}</b></div>`;
    return `<div class="t-rep"><div class="t-rep-head"><b>Account report</b><button type="button" class="t-link acc" data-rep-csv>Export CSV</button></div>
      <div class="t-rep-grid">
        ${kv('Net result', sUsd(net), cls(net))}${kv('Trades', rows.length)}${kv('Win rate', (wins.length / rows.length * 100).toFixed(1) + '%')}
        ${kv('Profit factor', gl ? (gw / gl).toFixed(2) : '—')}${kv('Average win', wins.length ? usd(gw / wins.length) : '—')}${kv('Average loss', losses.length ? usd(gl / losses.length) : '—')}
        ${kv('Best trade', sUsd(Math.max(...rows.map((r) => r.pnl))))}${kv('Worst trade', sUsd(Math.min(...rows.map((r) => r.pnl))))}${kv('Max drawdown', usd(dd))}
      </div>
      <div class="t-rep-syms">${Object.entries(sym).sort((a, b) => b[1].n - a[1].n).map(([s, x]) => `<span>${esc(s)} <em>${x.n}</em> <b class="num ${cls(x.pnl)}">${sUsd(x.pnl)}</b></span>`).join('')}</div>
      <table><thead><tr><th>Closed</th><th>Market</th><th>Side</th><th class="num">PnL</th><th>Journal note</th></tr></thead><tbody>
      ${rows.slice(0, 200).map((r) => `<tr><td>${tm(r.closed_at)}</td><td>${esc(r.symbol)}</td><td class="${r.side === 'buy' ? 'up' : 'dn'}">${r.side === 'buy' ? 'Long' : 'Short'}</td><td class="num ${cls(r.pnl)}">${sUsd(r.pnl)}</td><td class="t-note"><input data-note="${r.id}" maxlength="500" value="${esc(r.note || '')}" placeholder="Add a note"></td></tr>`).join('')}
      </tbody></table>${rows.length > 200 ? `<p class="t-hint" style="padding:8px 12px">The latest 200 of ${rows.length} trades are listed; the figures above cover all ${rows.length}.</p>` : ''}</div>`;
  }
  $('tTable').addEventListener('change', async (e) => {
    const n = e.target.closest('[data-note]');
    if (!n) return;
    try {
      await api(`/api/terminal/trades/${n.dataset.note}/note`, { method: 'PUT', body: JSON.stringify({ account_id: S.accId, note: n.value }) });
      const r = report && report.rows.find((x) => x.id === +n.dataset.note);
      if (r) r.note = n.value.trim() || null;
      n.classList.add('saved');
      setTimeout(() => n.classList.remove('saved'), 900);
    } catch (er) { toast('Note not saved', er.message, true); }
  });
  $('tTable').addEventListener('click', (e) => {
    if (!e.target.closest('[data-rep-csv]') || !report) return;
    const q = (v) => `"${String(v == null ? '' : v).replace(/"/g, '""')}"`;
    const lines = [['Closed', 'Opened', 'Market', 'Side', 'Lots', 'Entry', 'Exit', 'Fee', 'PnL', 'Reason', 'Note'].join(',')]
      .concat(report.rows.map((r) => [r.closed_at, r.opened_at, r.symbol, r.side, r.lots, r.entry, r.close, r.fee, r.pnl, r.reason, r.note].map(q).join(',')));
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
    a.download = `account-${(S.accounts.find((x) => x.id === S.accId) || {}).login || S.accId}-report.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  });

  /* ---------- sign-in with MT5 credentials ---------- */
  function deviceId() {
    let d = ls.get('pf_term_dev', '');
    if (!d) {
      d = [...crypto.getRandomValues(new Uint8Array(12))].map((x) => x.toString(16).padStart(2, '0')).join('');
      ls.set('pf_term_dev', d);
    }
    return d;
  }
  /* Account bar in the chart toolbar (as in cTrader): shows the account in view and opens
     a panel over the chart with the connected accounts and the MT5 connect form. */
  const panel = $('tLogin');
  let formOpen = false;
  function renderDock() {
    const off = !S.token;
    const list = $('tApList');
    list.hidden = off;
    list.innerHTML = S.accounts.map((a) => {
      const l = S.logins.find((x) => x.id === a.id);
      return `<div class="t-ap-acc${a.id === S.accId ? ' on' : ''}"><button type="button" data-acc="${a.id}"><i class="dot${a.tradable ? '' : ' off'}"></i><b>${esc(a.login)}</b><small>${esc(a.server || '')} · ${a.status === 'failed' ? 'Breached' : phaseLbl(a)}</small><em>${usd(a.balance)}</em></button>${!S.imp && l ? `<button type="button" class="x" data-out="${a.id}" title="Disconnect" aria-label="Disconnect ${esc(a.login)}">×</button>` : ''}</div>`;
    }).join('');
    $('tApAdd').hidden = off || formOpen || S.imp;
    $('tLoginMt5').hidden = !(off || formOpen);
    $('tLoginH').textContent = off ? 'Connect to account' : 'Add account';
  }
  function openPanel(show) {
    panel.hidden = !show;
    $('tAccBtn').classList.toggle('open', show);
    if (show) renderDock();
  }
  function focusForm() {
    const f = $('tLoginMt5');
    f.reset();
    f.keep.checked = true;
    f.querySelector('.t-err').hidden = true;
    f.login.value = ls.get('pf_term_prefill', '') || '';
    ls.del('pf_term_prefill');
    f.server.value = ls.get('pf_term_prefill_srv', '') || ls.get('pf_term_srv_last', '') || '';
    ls.del('pf_term_prefill_srv');
    (f.login.value ? f.password : f.login).focus();
  }
  function openLogin(adding) {
    formOpen = adding === true;
    if (window.matchMedia('(max-width:760px)').matches) setMPane('chart');
    const tab = document.querySelector('[data-ctab="chart"]');
    if (tab && !tab.classList.contains('on')) tab.click();
    closeModal();
    openPanel(true);
    window.scrollTo({ top: 0 });
    if (!S.token || formOpen) focusForm();
  }
  $('tAccBtn').addEventListener('click', (e) => {
    e.stopPropagation();
    if (!panel.hidden) return openPanel(false);
    openLogin(false);
  });
  $('tReadySignIn').onclick = openLogin;
  $('tApAdd').onclick = () => { formOpen = true; renderDock(); focusForm(); };
  panel.addEventListener('click', (e) => {
    e.stopPropagation();
    const out = e.target.closest('[data-out]');
    if (out) {
      const l = S.logins.find((x) => x.id === +out.dataset.out);
      if (l) signOut(l.token);
      renderDock();
      return;
    }
    const b = e.target.closest('[data-acc]');
    if (b) { selectAccount(+b.dataset.acc); openPanel(false); }
    if (!$('tSrvList').hidden && !e.target.closest('.t-ap-srv')) $('tSrvList').hidden = true;
  });
  document.addEventListener('click', (e) => { if (!panel.hidden && !e.target.closest('#tLogin,#tAccBtn,#tReadySignIn,#tMMLogin,[data-signin],[data-add-acc]')) { formOpen = false; openPanel(false); } });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) { formOpen = false; openPanel(false); } });

  /* Servers as in MT5: type a name once, it stays on the list for next time. */
  const srvs = () => lsJson('pf_term_servers', ['PTF-sim']);
  function saveServer(name) {
    const list = srvs().filter((x) => x.toLowerCase() !== name.toLowerCase());
    list.unshift(name);
    ls.set('pf_term_servers', JSON.stringify(list.slice(0, 20)));
    ls.set('pf_term_srv_last', name);
  }
  function renderServers() {
    const inp = $('tSrvIn'), q = inp.value.trim(), box = $('tSrvList'), all = srvs();
    const shown = all.filter((x) => !q || x.toLowerCase().includes(q.toLowerCase()) || x === q);
    const isNew = q && !all.some((x) => x.toLowerCase() === q.toLowerCase());
    box.innerHTML = shown.map((x) => `<div class="t-ap-sv"><button type="button" data-srv="${esc(x)}">${esc(x)}</button><button type="button" class="x" data-srvx="${esc(x)}" aria-label="Remove ${esc(x)}">×</button></div>`).join('')
      + (isNew ? `<button type="button" class="t-ap-svadd" data-srvadd="${esc(q)}">+ Add server “${esc(q)}”</button>` : '')
      + (!shown.length && !isNew ? '<p>Type your server name to add it. It stays on this list.</p>' : '');
    box.hidden = false;
  }
  $('tSrvIn').addEventListener('input', renderServers);
  $('tSrvIn').addEventListener('focus', renderServers);
  $('tSrvBtn').addEventListener('click', () => { if ($('tSrvList').hidden) renderServers(); else $('tSrvList').hidden = true; });
  $('tSrvList').addEventListener('click', (e) => {
    const pick = e.target.closest('[data-srv]'), add = e.target.closest('[data-srvadd]'), del = e.target.closest('[data-srvx]');
    if (del) {
      ls.set('pf_term_servers', JSON.stringify(srvs().filter((x) => x !== del.dataset.srvx)));
      return renderServers();
    }
    if (add) saveServer(add.dataset.srvadd);
    if (pick || add) {
      $('tSrvIn').value = (pick ? pick.dataset.srv : add.dataset.srvadd);
      $('tSrvList').hidden = true;
      $('tLoginMt5').password.focus();
    }
  });
  $('tLoginMt5').onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target, err = f.querySelector('.t-err'), btn = f.querySelector('button[type=submit]');
    err.hidden = true; btn.disabled = true; btn.textContent = 'Connecting…';
    try {
      const r = await fetch('/api/terminal/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ login: f.login.value.trim(), password: f.password.value, server: f.server.value.trim(), device: deviceId() }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Connection failed');
      S.logins = S.logins.filter((l) => l.id !== d.account.id).concat({ token: d.token, id: d.account.id, login: d.account.login, temp: !f.keep.checked });
      saveLogins();
      S.accId = d.account.id; S.token = d.token; S.st = null;
      ls.set('pf_term_acc', String(d.account.id));
      saveServer(f.server.value.trim());
      formOpen = false;
      f.password.value = '';
      openPanel(false);
      toast('Connected', `MT5 account #${d.account.login}`);
      await loadAccounts();
    } catch (er) { err.textContent = er.message; err.hidden = false; } finally { btn.disabled = false; btn.textContent = 'Connect'; }
  };

  /* ---------- phone: panel tabs ---------- */
  function setMPane(p) {
    root.dataset.mpane = p;
    tabOn($$('#tMTabs [data-pane]'), (b) => b.dataset.pane === p);
    $$('.t-grid > [data-pane]').forEach((s) => s.classList.toggle('on', s.dataset.pane.split(' ').includes(p)));
    if (p === 'book' || p === 'trades') $$('[data-btab]').find((b) => b.dataset.btab === (p === 'book' ? 'book' : 'trades')).click();
    if (p === 'chart') setTimeout(() => chart && chart.resize(), 30);
    renderBook();
  }
  $('tMTabs').addEventListener('click', (e) => { const b = e.target.closest('[data-pane]'); if (b) setMPane(b.dataset.pane); });
  $('tMBarBtns').addEventListener('click', (e) => {
    const b = e.target.closest('[data-quick]');
    if (!b) return;
    setSide(b.dataset.quick);
    setMPane('ticket');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });

  /* ---------- theme, sharing ---------- */
  // On phones the header toggle moves into the menu (room for the name on one line).
  const mmTheme = () => { const b = $('tMMTheme'); if (b) b.textContent = document.documentElement.dataset.theme === 'light' ? 'Dark mode' : 'Light mode'; };
  $('tTheme').onclick = () => {
    const light = document.documentElement.dataset.theme !== 'light';
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    ls.set('pf_term_theme', light ? 'light' : 'dark');
    if (chart) { chart.setStyles(chartStyles()); applyCanvas(); drawLines(); drawTrades(true); }
    mmTheme();
  };
  if ($('tMMTheme')) $('tMMTheme').onclick = () => $('tTheme').click();
  mmTheme();
  $('tShare').onclick = () => {
    const u = location.origin + '/trade/' + S.sym;
    // writeText returns a promise — a refusal (no permission, http) arrives asynchronously.
    const cb = navigator.clipboard && navigator.clipboard.writeText ? navigator.clipboard.writeText(u) : Promise.reject();
    cb.then(() => toast('Link copied', u), () => toast('Copy this link', u));
  };

  /* ---------- "Free Trade Case" prompt for guests ----------
     Not right after the privacy choice: the count starts once the consent bar is gone,
     then it needs a random 60–150 s with the tab visible AND 12–20 actions on the page
     (clicks, keys, chart scrolls at most one per 1.5 s), and it waits for a pause
     (2.5 s since the last action, no field focused, no menu or other dialog open). */
  function casePrompt() {
    if (S.token || ls.get('pf_token', null) || ls.get('pf_case_prompt', '0') === '1') return;
    const needSec = 60 + Math.floor(Math.random() * 91), needActs = 12 + Math.floor(Math.random() * 9);
    let seen = 0, acts = 0, lastAct = 0, lastWheel = 0;
    const consentOpen = () => { const c = document.getElementById('pfCk'); return !!(c && !c.hidden); };
    const act = (e) => {
      if (consentOpen() || (e.target && e.target.closest && e.target.closest('#pfCk'))) return;
      if (e.type === 'wheel') { if (Date.now() - lastWheel < 1500) return; lastWheel = Date.now(); }
      acts++; lastAct = Date.now();
    };
    const evs = ['pointerdown', 'keydown', 'wheel'];
    evs.forEach((n) => addEventListener(n, act, { passive: true, capture: true }));
    const t = setInterval(() => {
      if (S.token) { stop(); return; }
      if (document.visibilityState !== 'visible' || consentOpen()) return;
      seen++;
      if (seen < needSec || acts < needActs || modalOpen) return;
      if (Date.now() - lastAct < 2500) return;
      const f = document.activeElement;
      if (f && /^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName)) return;
      if ([...document.querySelectorAll('.t-menu')].some((m) => !m.hidden)) return;
      stop();
      ls.set('pf_case_prompt', '1');
      openModal('tCase');
    }, 1000);
    function stop() { clearInterval(t); evs.forEach((n) => removeEventListener(n, act, { capture: true })); }
  }

  /* ---------- chart right-click (as in TradingView) ---------- */
  // Order at the cursor price (limit or stop — depending on the market side), view,
  // copy price, trades and drawings on the chart, indicators.
  let prawyNaRysunku = 0, ctxPx = null;
  /* ---------- measure: Shift + left click ----------
     Shift + press starts the box at the cursor; drag and release, or move and click
     again, to finish. It stays on the chart until the next click or Esc. */
  // Pip as on MT5 / cTrader: 0.0001 FX (0.01 JPY), 0.1 gold, 0.01 oil, 1 point on indices and BTC.
  const pipOf = (m) => (m.cls === 'energy' ? Math.pow(10, -m.px_dec) : Math.pow(10, -Math.max(0, m.px_dec - 1)));
  const durTxt = (min) => {
    const d = Math.floor(min / 1440), h = Math.floor((min % 1440) / 60), mm = Math.round(min % 60);
    return [d && `${d}d`, h && `${h}h`, (mm || (!d && !h)) && `${mm}m`].filter(Boolean).join(' ');
  };
  let meas = null;
  function measLabel(p0, p1) {
    const m = S.m, d = p1.value - p0.value, up = d >= 0, sg = up ? '+' : '-';
    const pct = p0.value ? (d / p0.value) * 100 : 0;
    const perLot = m.quote_inverse ? (p1.value ? (d * m.contract) / p1.value : 0) : d * m.contract;
    const bars = Math.abs((p1.dataIndex || 0) - (p0.dataIndex || 0));
    const col = css(up ? '--up' : '--dn');
    return {
      color: col, fill: col + '26',
      lines: [
        `${sg}${px(m, Math.abs(d))} (${sg}${fx(Math.abs(pct), 2)}%) · ${sg}${fx(Math.abs(d) / pipOf(m), 1)} pips`,
        `${sUsd(perLot)} per lot · ${bars} ${bars === 1 ? 'bar' : 'bars'}, ${durTxt((bars * F.MS[S.interval]) / 60000)}`,
      ],
    };
  }
  function measPt(ev, inPane) {
    const r = $('tChart').getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    try {
      const pane = chart.getSize('candle_pane');
      if (inPane && pane && (y < pane.top || y > pane.top + pane.height || x > pane.left + pane.width)) return null;
      const pt = chart.convertFromPixel({ x, y }, { paneId: 'candle_pane', absolute: true });
      if (!pt || !ok(pt.value) || !Number.isFinite(pt.dataIndex)) return null;
      const out = { dataIndex: pt.dataIndex, value: pt.value };
      if (ok(pt.timestamp)) out.timestamp = pt.timestamp;
      return out;
    } catch (e) { return null; }
  }
  function clearMeasure() { if (meas && chart) chart.removeOverlay({ id: meas.id }); meas = null; }
  $('tChart').addEventListener('mousedown', (ev) => {
    if (!chart || ev.button !== 0) return;
    if (meas && meas.live) { ev.stopPropagation(); ev.preventDefault(); meas.live = false; return; }
    if (!ev.shiftKey) { clearMeasure(); return; }
    const pt = measPt(ev, true);
    if (!pt) return;
    // Capture phase: the chart must not start panning under the measure.
    ev.stopPropagation(); ev.preventDefault();
    clearMeasure();
    const id = chart.createOverlay({ name: 'ptfMeasure', groupId: 'measure', lock: true, points: [pt, pt], extendData: measLabel(pt, pt) });
    if (id) meas = { id, p0: pt, live: true, x0: ev.clientX, y0: ev.clientY };
  }, true);
  window.addEventListener('mousemove', (ev) => {
    if (!meas || !meas.live) return;
    const pt = measPt(ev, false);
    if (pt) chart.overrideOverlay({ id: meas.id, points: [meas.p0, pt], extendData: measLabel(meas.p0, pt) });
  });
  window.addEventListener('mouseup', (ev) => {
    if (meas && meas.live && Math.hypot(ev.clientX - meas.x0, ev.clientY - meas.y0) > 4) meas.live = false;
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') clearMeasure(); });

  const ctxMenu = document.createElement('div');
  ctxMenu.className = 't-menu t-ctx';
  ctxMenu.hidden = true;
  ctxMenu.setAttribute('role', 'menu');
  document.body.appendChild(ctxMenu);
  function resetView() { if (!chart) return; chart.setBarSpace(8); chart.scrollToRealTime(); }
  $('tChart').addEventListener('contextmenu', (ev) => {
    if (!chart) return;
    ev.preventDefault();
    const r = $('tChart').getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    setTimeout(() => {
      if (Date.now() - prawyNaRysunku < 400) return;      // right click removed a drawing — no menu
      let cena = null;
      try {
        const pane = chart.getSize('candle_pane');
        if (!pane || y <= pane.top + pane.height) {
          const pt = chart.convertFromPixel({ x, y }, { paneId: 'candle_pane', absolute: true });
          if (pt && ok(pt.value) && pt.value > 0) cena = pt.value;
        }
      } catch (e) {}
      ctxPx = cena;
      openCtx(ev.clientX, ev.clientY);
    }, 0);
  });
  function openCtx(cx, cy) {
    const m = S.m, mark = markPx(), it = [];
    const btn = (a, t, extra) => `<button type="button" role="menuitem" data-ctx="${a}">${t}${extra || ''}</button>`;
    if (ctxPx) {
      const ps = px(m, ctxPx), pod = !mark || ctxPx < mark;
      it.push(btn('buy', `${pod ? 'Buy Limit' : 'Buy Stop'} at <b class="num">${ps}</b>`), btn('sell', `${pod ? 'Sell Stop' : 'Sell Limit'} at <b class="num">${ps}</b>`), btn('alert', `Price alert at <b class="num">${ps}</b>`), '<hr>');
    }
    it.push(btn('reset', 'Reset chart view', '<kbd>⌥ R</kbd>'));
    if (ctxPx) it.push(btn('copy', `Copy price <span class="num">${px(m, ctxPx)}</span>`));
    it.push('<hr>', btn('trades', 'Show trades on chart', S.showTrades ? '<span class="chk">✓</span>' : ''),
      btn('hidedraw', 'Hide drawings', $('tHideDraw').classList.contains('on') ? '<span class="chk">✓</span>' : ''));
    if (drawn.length) it.push(btn('cleardraw', `Remove ${drawn.length} drawing${drawn.length > 1 ? 's' : ''}`));
    if (inds.length) it.push(btn('rmind', `Remove ${inds.length} indicator${inds.length > 1 ? 's' : ''}`));
    it.push('<hr>', btn('settings', GEAR + 'Settings…'));
    closeMenus();
    ctxMenu.innerHTML = it.join('');
    ctxMenu.hidden = false;
    Object.assign(ctxMenu.style, { position: 'fixed', left: '0px', top: '0px', right: 'auto', bottom: 'auto' });
    ctxMenu.style.left = Math.max(8, Math.min(cx, innerWidth - ctxMenu.offsetWidth - 8)) + 'px';
    ctxMenu.style.top = Math.max(8, Math.min(cy, innerHeight - ctxMenu.offsetHeight - 8)) + 'px';
  }
  ctxMenu.addEventListener('click', (e) => {
    const b = e.target.closest('[data-ctx]');
    if (!b) return;
    e.stopPropagation();
    ctxMenu.hidden = true;
    const a = b.dataset.ctx, m = S.m;
    if (a === 'alert') { ctxMenu.hidden = true; return addAlert(S.sym, roundPx(m, ctxPx)); }
    if (a === 'buy' || a === 'sell') {
      const pod = !markPx() || ctxPx < markPx();
      setSide(a);
      setKind((a === 'buy') === pod ? 'limit' : 'stop');
      $('tPx').value = ctxPx.toFixed(m.px_dec);
      updateTicket();
      if (narrow.matches) setMPane('ticket');
      $('tSize').focus();
    } else if (a === 'reset') resetView();
    else if (a === 'copy') {
      const v = ctxPx.toFixed(m.px_dec);
      const cb = navigator.clipboard && navigator.clipboard.writeText ? navigator.clipboard.writeText(v) : Promise.reject();
      cb.then(() => toast('Price copied', v), () => toast('Copy this price', v));
    } else if (a === 'trades') $('tShowTrades').click();
    else if (a === 'hidedraw') $('tHideDraw').click();
    else if (a === 'cleardraw') $('tClearDraw').click();
    else if (a === 'settings') openChartSettings();
    else if (a === 'rmind') {
      inds.forEach((n) => chart.removeIndicator({ name: n }));
      inds = [];
      ls.set('pf_term_inds', '[]');
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.altKey && e.code === 'KeyR' && !e.target.closest('input,textarea,select')) { e.preventDefault(); resetView(); }
  });

  /* ---------- chart settings dialog (right click → Settings…) ----------
     One schema renders every tab. Changes preview live on a draft; Ok saves it, Cancel,
     Esc or a click outside put back the look from when the dialog opened. */
  const GEAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>';
  const LINE_OPTS = [['solid', 'Solid'], ['dashed', 'Dashed'], ['dotted', 'Dotted']];
  const CS_TABS = [
    ['symbol', 'Symbol', '<path d="M7 3v4M7 17v4M17 3v6M17 19v2"/><rect x="5" y="7" width="4" height="10" rx="1"/><rect x="15" y="9" width="4" height="10" rx="1"/>', [
      { t: 'h', l: 'Candles' },
      { t: 'sel', k: 'ctype', l: 'Chart type', o: [['candle_solid', 'Candles'], ['candle_stroke', 'Hollow candles'], ['ohlc', 'Bars'], ['area', 'Area']] },
      { t: 'chk', k: 'body', l: 'Body', c: ['upBody', 'dnBody'] },
      { t: 'chk', k: 'border', l: 'Borders', c: ['upBorder', 'dnBorder'] },
      { t: 'chk', k: 'wick', l: 'Wick', c: ['upWick', 'dnWick'] },
      { t: 'chk', k: 'prevClose', l: 'Color bars based on previous close' },
      { t: 'h', l: 'Data' },
      { t: 'sel', k: 'prec', l: 'Precision', o: () => [['auto', `Default (${S.m.px_dec})`], ...[0, 1, 2, 3, 4, 5].map((d) => [String(d), d ? '0.' + '0'.repeat(d - 1) + '1' : '1'])] },
      { t: 'sel', k: 'tz', l: 'Time zone', o: () => [['', `Auto · ${zoneName(Intl.DateTimeFormat().resolvedOptions().timeZone)}`], ...ZONES.map((z) => [z, `${zoneName(z)} (${utcOff(z)})`])] },
    ]],
    ['status', 'Status line', '<path d="M4 6h16M4 12h10M4 18h6"/>', [
      { t: 'h', l: 'Symbol' },
      { t: 'chk', k: 'stTitle', l: 'Title' },
      { t: 'chk', k: 'stOhlc', l: 'Open, high, low and close values' },
      { t: 'chk', k: 'stChg', l: 'Bar change values' },
      { t: 'chk', k: 'stVol', l: 'Volume' },
      { t: 'h', l: 'Indicators' },
      { t: 'chk', k: 'stInd', l: 'Indicator titles and values' },
      { t: 'h', l: 'Visibility' },
      { t: 'sel', k: 'stRule', l: 'Show status line', o: [['auto', 'Auto'], ['always', 'Always'], ['follow_cross', 'Only under the crosshair'], ['none', 'Never']] },
    ]],
    ['scales', 'Scales and lines', '<path d="M20 4v16M20 8h-3M20 12h-5M20 16h-3M4 20h12"/>', [
      { t: 'h', l: 'Price scale' },
      { t: 'sel', k: 'axPos', l: 'Scale position', o: [['right', 'Right'], ['left', 'Left']] },
      { t: 'sel', k: 'axMode', l: 'Scale mode', o: [['normal', 'Regular'], ['percentage', 'Percent'], ['logarithm', 'Logarithmic']] },
      { t: 'chk', k: 'axRev', l: 'Invert scale' },
      { t: 'sel', k: 'axSize', l: 'Text size', o: ['10', '11', '12', '13', '14'].map((v) => [v, v + ' px']) },
      { t: 'h', l: 'Labels and lines' },
      { t: 'chk', k: 'lastLabel', l: 'Last price label' },
      { t: 'chk', k: 'lastLine', l: 'Last price line' },
      { t: 'chk', k: 'hiLo', l: 'High and low price marks' },
      { t: 'h', l: 'Crosshair' },
      { t: 'chk', k: 'cross', l: 'Crosshair', c: ['crossColor'], s: 'crossStyle' },
    ]],
    ['canvas', 'Canvas', '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/>', [
      { t: 'h', l: 'Chart basic styles' },
      { t: 'sel', k: 'bgType', l: 'Background', o: [['solid', 'Solid'], ['gradient', 'Gradient']], c: ['bg', 'bg2'] },
      { t: 'chk', k: 'gridV', l: 'Vertical grid lines' },
      { t: 'chk', k: 'gridH', l: 'Horizontal grid lines' },
      { t: 'clr', k: 'gridColor', l: 'Grid lines', s: 'gridStyle' },
      { t: 'clr', k: 'lineColor', l: 'Scale lines' },
      { t: 'clr', k: 'textColor', l: 'Scale text' },
      { t: 'h', l: 'Watermark' },
      { t: 'chk', k: 'wm', l: 'Symbol watermark' },
    ]],
    ['trading', 'Trading', '<path d="M4 17 9 11l4 4 7-8"/>', [
      { t: 'h', l: 'On the chart' },
      { t: 'chk', k: 'trPos', l: 'Positions' },
      { t: 'chk', k: 'trOrd', l: 'Pending orders' },
      { t: 'chk', k: 'trTpsl', l: 'Take profit and stop loss' },
      { t: 'chk', k: 'trAlerts', l: 'Price alerts' },
      { t: 'chk', k: 'trTrades', l: 'Closed trades' },
      { t: 'h', l: 'Colors' },
      { t: 'clr', k: 'trBuy', l: 'Buy lines' },
      { t: 'clr', k: 'trSell', l: 'Sell lines' },
    ]],
  ];
  const CS_LBL = { upBody: 'Up', dnBody: 'Down', upBorder: 'Up', dnBorder: 'Down', upWick: 'Up', dnWick: 'Down', bg: 'Top', bg2: 'Bottom' };
  // Saved settings without the defaults; chart type, time zone and Trades keep their own keys.
  const csClean = (d) => { const o = {}; Object.keys(CS_DEF).forEach((k) => { if (d[k] !== undefined && d[k] !== CS_DEF[k]) o[k] = d[k]; }); return o; };
  function csSet(patch) { CS = csClean({ ...CS, ...patch }); ls.set(CS_KEY, JSON.stringify(CS)); }
  const csState = () => ({ ...CS_DEF, ...CS, ctype: S.ctype, tz: TZ, trTrades: S.showTrades });

  // Background (solid / gradient) and the symbol watermark: HTML under the transparent canvas.
  function applyCanvas() {
    const el = $('tChart');
    el.style.background = csv('bgType') === 'gradient' ? `linear-gradient(180deg, ${csc('bg')}, ${csc('bg2')})` : csv('bg');
    let wm = $('tWm');
    if (!csv('wm')) { if (wm) wm.remove(); return; }
    if (!wm) { wm = document.createElement('div'); wm.id = 'tWm'; wm.className = 't-wm'; wm.setAttribute('aria-hidden', 'true'); el.prepend(wm); }
    wm.innerHTML = `<b>${esc(S.sym)}</b><span>${esc(S.interval)} · ${esc(venueLbl())}</span>`;
  }
  function csApply(d) {
    const prec = csv('prec');
    CS = csClean(d);
    if (d.ctype !== S.ctype) { S.ctype = d.ctype; ls.set('pf_term_ctype', S.ctype); }
    if (d.tz !== TZ) { TZ = d.tz; ls.set('pf_term_tz', TZ); if (chart) chart.setTimezone(tzOf()); clock(); renderTables(); }
    if (d.trTrades !== S.showTrades) $('tShowTrades').click();
    axType = d.axMode;
    if (!chart) return;
    chart.setStyles(chartStyles());
    applyAxis(); syncAxis();
    if (prec !== csv('prec')) chart.setSymbol({ ticker: S.sym, pricePrecision: precOf() });
    applyCanvas();
    drawLines();
  }

  let csDraft = null, csSnap = null, csTab = ls.get('pf_term_cstab', 'symbol');
  const csDlg = $('tChartSet');
  csDlg.onclose = () => { csPop.hidden = true; if (csSnap) csApply(csSnap); csSnap = csDraft = null; };
  function openChartSettings() {
    csSnap = csState();
    csDraft = csState();
    if (!CS_TABS.some((t) => t[0] === csTab)) csTab = 'symbol';
    renderCsTabs();
    renderCsPane();
    openModal('tChartSet');
    const t = $('tCsTabs').querySelector('[aria-selected="true"]');
    if (t) setTimeout(() => t.focus(), 30);
  }
  function renderCsTabs() {
    $('tCsTabs').innerHTML = CS_TABS.map(([id, name, ic]) => `<button type="button" role="tab" id="tCsT-${id}" data-cstab="${id}" aria-controls="tCsPane" aria-selected="${id === csTab}" tabindex="${id === csTab ? 0 : -1}"><svg viewBox="0 0 24 24" aria-hidden="true">${ic}</svg>${esc(name)}</button>`).join('');
  }
  const swatch = (k) => {
    const v = csDraft[k], c = v || css(CS_THEME[k]);
    return `<button type="button" class="t-sw${v ? '' : ' theme'}" data-csclr="${k}" style="--c:${esc(c)}" aria-label="${esc(CS_LBL[k] || 'Color')} color${v ? '' : ' (theme)'}" title="${v ? '' : 'Theme color'}"></button>`;
  };
  const selHtml = (k, opts, lbl, id) => `<select data-cs="${k}"${id ? ` id="${id}"` : ` aria-label="${esc(lbl)}"`}>${opts.map(([v, n]) => `<option value="${esc(v)}"${String(csDraft[k]) === v ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
  function renderCsPane() {
    const tab = CS_TABS.find((t) => t[0] === csTab);
    $('tCsPane').setAttribute('aria-labelledby', 'tCsT-' + csTab);
    $('tCsPane').innerHTML = tab[3].map((r) => {
      if (r.t === 'h') return `<h3>${esc(r.l)}</h3>`;
      const id = 'tCs-' + r.k;
      const sws = (r.c || []).filter((k) => k !== 'bg2' || csDraft.bgType === 'gradient').map(swatch).join('');
      const sty = r.s ? selHtml(r.s, LINE_OPTS, r.l + ' line style') : '';
      if (r.t === 'chk') return `<div class="t-csrow"><label class="t-cschk" for="${id}"><input type="checkbox" id="${id}" data-cs="${r.k}"${csDraft[r.k] ? ' checked' : ''}>${esc(r.l)}</label><span class="t-csctl">${sws}${sty}</span></div>`;
      if (r.t === 'clr') return `<div class="t-csrow"><span class="t-cslbl">${esc(r.l)}</span><span class="t-csctl">${swatch(r.k)}${sty}</span></div>`;
      const opts = typeof r.o === 'function' ? r.o() : r.o;
      return `<div class="t-csrow"><label class="t-cslbl" for="${id}">${esc(r.l)}</label><span class="t-csctl">${sws}${selHtml(r.k, opts, r.l, id)}</span></div>`;
    }).join('');
  }
  function csChange(k, v) {
    csDraft[k] = v;
    csApply(csDraft);
    if (k === 'bgType') renderCsPane();
  }
  $('tCsTabs').addEventListener('click', (e) => {
    const b = e.target.closest('[data-cstab]');
    if (!b) return;
    csTab = b.dataset.cstab; ls.set('pf_term_cstab', csTab);
    csPop.hidden = true;
    renderCsTabs(); renderCsPane();
    $('tCsTabs').querySelector(`[data-cstab="${csTab}"]`).focus();
  });
  // Arrow keys move between tabs (WAI-ARIA tabs pattern).
  $('tCsTabs').addEventListener('keydown', (e) => {
    const keys = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
    if (!(e.key in keys) && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    const ids = CS_TABS.map((t) => t[0]), i = ids.indexOf(csTab);
    const n = e.key === 'Home' ? 0 : e.key === 'End' ? ids.length - 1 : (i + keys[e.key] + ids.length) % ids.length;
    $('tCsTabs').querySelector(`[data-cstab="${ids[n]}"]`).click();
  });
  $('tCsPane').addEventListener('change', (e) => {
    const el = e.target.closest('[data-cs]');
    if (el) csChange(el.dataset.cs, el.type === 'checkbox' ? el.checked : el.value);
  });
  $('tCsPane').addEventListener('click', (e) => { const b = e.target.closest('[data-csclr]'); if (b) { e.stopPropagation(); openCsPop(b); } });
  $('tCsOk').onclick = () => { ls.set(CS_KEY, JSON.stringify(CS)); csSnap = null; closeModal(); };
  $('tCsCancel').onclick = closeModal;
  $('tCsX').onclick = closeModal;
  $('tCsReset').onclick = () => {
    csDraft = { ...csDraft, ...CS_DEF, ctype: 'candle_solid', tz: '', trTrades: true };
    csApply(csDraft); renderCsPane();
  };
  // Tab stays inside the dialog.
  csDlg.addEventListener('keydown', (e) => {
    if (e.key !== 'Tab') return;
    const f = $$('button,select,input', csDlg.querySelector('.t-card')).filter((x) => x.offsetParent && x.tabIndex >= 0);
    if (!f.length) return;
    const a = f[0], z = f[f.length - 1];
    if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
  });

  /* Colour popover: palette, any colour, opacity, or back to the theme colour. */
  const PALETTE = ['#ffffff', '#d1d4dc', '#b2b5be', '#9598a1', '#787b86', '#5d606b', '#434651', '#2a2e39', '#131722', '#000000',
    '#f23645', '#ff9800', '#ffeb3b', '#4caf50', '#089981', '#00bcd4', '#2962ff', '#673ab7', '#9c27b0', '#e91e63',
    '#faa1a4', '#ffcc80', '#fff59d', '#a5d6a7', '#70ccbd', '#80deea', '#90bff9', '#b39ddb', '#ce93d8', '#f48fb1',
    '#b22833', '#f57c00', '#fbc02d', '#388e3c', '#056656', '#0097a7', '#1848cc', '#512da8', '#7b1fa2', '#c2185b'];
  const h2 = (n) => Math.round(+n).toString(16).padStart(2, '0');
  function parseC(c) {
    let m = /^#([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(c || '');
    if (m) return { hex: '#' + m[1].toLowerCase(), a: m[2] ? parseInt(m[2], 16) / 255 : 1 };
    m = /rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+))?/i.exec(c || '');
    if (m) return { hex: '#' + h2(m[1]) + h2(m[2]) + h2(m[3]), a: m[4] != null ? +m[4] : 1 };
    return { hex: '#888888', a: 1 };
  }
  const mkC = (hex, a) => (a >= 0.995 ? hex : `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${+a.toFixed(2)})`);
  const csPop = document.createElement('div');
  csPop.className = 't-menu t-cpop';
  csPop.hidden = true;
  csPop.setAttribute('role', 'dialog');
  csPop.setAttribute('aria-label', 'Pick a color');
  document.body.appendChild(csPop);
  let popKey = null;
  function openCsPop(btn) {
    popKey = btn.dataset.csclr;
    const cur = parseC(csDraft[popKey] || css(CS_THEME[popKey]));
    csPop.innerHTML = `<div class="t-cpal">${PALETTE.map((c) => `<button type="button" data-pc="${c}" style="--c:${c}" aria-label="${c}"${cur.hex === c ? ' class="on"' : ''}></button>`).join('')}</div>
      <div class="t-cprow"><label class="t-cpcus"><input type="color" value="${cur.hex}" data-pcus>Custom</label>
      <button type="button" class="t-cpth${csDraft[popKey] ? '' : ' on'}" data-pth>Theme color</button></div>
      <label class="t-cpop-a"><span>Opacity</span><input type="range" min="0" max="100" value="${Math.round(cur.a * 100)}" data-pa><b class="num">${Math.round(cur.a * 100)}%</b></label>`;
    csPop.hidden = false;
    const r = btn.getBoundingClientRect();
    Object.assign(csPop.style, { position: 'fixed', left: '0px', top: '0px', right: 'auto', bottom: 'auto' });
    csPop.style.left = Math.max(8, Math.min(r.left, innerWidth - csPop.offsetWidth - 8)) + 'px';
    const below = r.bottom + 6, above = r.top - csPop.offsetHeight - 6;
    csPop.style.top = (below + csPop.offsetHeight < innerHeight - 8 || above < 8 ? below : above) + 'px';
    const first = csPop.querySelector('.on') || csPop.querySelector('button');
    if (first) first.focus();
  }
  function popSet(v) {
    csDraft[popKey] = v;
    csApply(csDraft);
    const b = $('tCsPane').querySelector(`[data-csclr="${popKey}"]`);
    if (b) { b.style.setProperty('--c', v || css(CS_THEME[popKey])); b.classList.toggle('theme', !v); }
    csPop.querySelector('[data-pth]').classList.toggle('on', !v);
  }
  const popA = () => +csPop.querySelector('[data-pa]').value / 100;
  csPop.addEventListener('click', (e) => {
    e.stopPropagation();
    const p = e.target.closest('[data-pc]');
    if (p) { $$('[data-pc]', csPop).forEach((x) => x.classList.toggle('on', x === p)); csPop.querySelector('[data-pcus]').value = p.dataset.pc; popSet(mkC(p.dataset.pc, popA())); }
    if (e.target.closest('[data-pth]')) { popSet(''); csPop.hidden = true; }
  });
  csPop.addEventListener('input', (e) => {
    const hex = csPop.querySelector('[data-pcus]').value;
    if (e.target.matches('[data-pa]')) csPop.querySelector('.t-cpop-a b').textContent = e.target.value + '%';
    if (e.target.matches('[data-pcus]')) $$('[data-pc]', csPop).forEach((x) => x.classList.remove('on'));
    popSet(mkC(hex, popA()));
  });
  csPop.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.stopPropagation(); csPop.hidden = true; const b = $('tCsPane').querySelector(`[data-csclr="${popKey}"]`); if (b) b.focus(); }
  });
  document.addEventListener('click', (e) => { if (!csPop.hidden && !e.target.closest('.t-cpop')) csPop.hidden = true; });
  $('tChartSetBtn').onclick = openChartSettings;

  /* ---------- menu (burger) — as on the PTF site, when links don't fit the header ---------- */
  function setMenu(open) {
    $('tMMenu').hidden = !open;
    $('tBurger').setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  $('tBurger').addEventListener('click', (e) => { e.stopPropagation(); closeMenus(); setMenu($('tMMenu').hidden); });
  $('tMMenu').addEventListener('click', (e) => {
    if (e.target.closest('#tMMLogin')) { setMenu(false); openLogin(); return; }
    if (e.target.closest('a')) setMenu(false);
  });
  document.addEventListener('click', (e) => { if (!$('tMMenu').hidden && !e.target.closest('#tMMenu')) setMenu(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('tMMenu').hidden) setMenu(false); });
  window.addEventListener('scroll', () => { if (!$('tMMenu').hidden) setMenu(false); }, { passive: true });

  // Market bar scrolling sideways: a soft edge only when there is more beyond it.
  const mktBar = document.querySelector('.t-mkt');
  const mktMore = () => mktBar.classList.toggle('more', mktBar.scrollLeft + mktBar.clientWidth < mktBar.scrollWidth - 2);
  mktBar.addEventListener('scroll', mktMore, { passive: true });
  new ResizeObserver(mktMore).observe(mktBar);

  /* ---------- start ---------- */
  function boot() {
    renderMarketHead();
    setSide('buy');
    $$('[data-i]', $('tInts')).forEach((b) => b.classList.toggle('on', b.dataset.i === S.interval));
    buildDrawRail();
    initChart();
    restream();
    renderStrip();
    setPTab('positions');
    setMPane('chart');
    restoreLogins();
    if (S.imp) toast('Admin view', 'Read-only view of this account. Trading is off.');
    loadAccounts();
    // Re-read every minute: a page left open over Friday's close must switch to "closed" by itself.
    const loadMkts = () => fetch('/api/terminal/markets').then((r) => r.json()).then((d) => {
      const was = S.weekend;
      S.weekend = !!d.weekend; if (Number.isFinite(d.server_utc_offset_h)) S.srvOff = d.server_utc_offset_h; S.fee = d.fee_pct;
      if (was !== S.weekend) { S.wclose = {}; renderTicker(); }
      updateTicket(); renderInfo();
    }).catch(() => {});
    loadMkts();
    setInterval(() => { if (!document.hidden) loadMkts(); }, 60000);
    if (root.dataset.missing) toast(`${root.dataset.missing} trades in MT5`, 'The web terminal has crypto, metals, energy, indices and EUR/GBP/JPY for now.');
    // "See the full list" from the home page: /trade?list=all opens the list of all markets.
    if (new URLSearchParams(location.search).has('list')) {
      history.replaceState(null, '', location.pathname);
      openSearch();
    }
    casePrompt();
  }
  if (window.klinecharts) boot(); else window.addEventListener('load', boot);
})();
