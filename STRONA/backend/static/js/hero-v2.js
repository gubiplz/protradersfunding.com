/* Hero v2 — widok kreatora (zakładki, suwak rozmiaru, oś „Path to payout”)
   + efekty sceny. Logika cen/kodów/add-onów zostaje w site.js; ten plik tylko
   rysuje i oddaje wybór przez callback. Mirror markup: _cfg_ctx w main.py
   i home.html (pierwszy paint z serwera). Ładowany defer w <head>, więc
   wykonuje się przed site.js. */
(function () {
  const $ = (s, r) => (r || document).querySelector(s), $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const fmt = n => Number(n).toLocaleString('en-US');
  const USD0 = { style: 'currency', currency: 'USD', maximumFractionDigits: 0 };
  /* Plakietki opisowe, nie statystyka sprzedaży; „Best value” idzie za p.popular. */
  const BADGES = { 300000: ['Sweet spot', 'b-steel'], 1000000: ['7-figure account', 'b-obsidian'] };
  let items = [], curKey = null, onSize = null;
  /* Phosphor hand-coins (duotone, MIT) — „wypłata trafia do Ciebie”, bez przypinania waluty */
  const COINS = '<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true"><path d="M16,152H48v56H16a8,8,0,0,1-8-8V160A8,8,0,0,1,16,152ZM204,56a28,28,0,0,0-12,2.71h0A28,28,0,1,0,176,85.29h0A28,28,0,1,0,204,56Z" opacity="0.2"/><path d="M230.33,141.06a24.43,24.43,0,0,0-21.24-4.23l-41.84,9.62A28,28,0,0,0,140,112H89.94a31.82,31.82,0,0,0-22.63,9.37L44.69,144H16A16,16,0,0,0,0,160v40a16,16,0,0,0,16,16H120a7.93,7.93,0,0,0,1.94-.24l64-16a6.94,6.94,0,0,0,1.19-.4L226,182.82l.44-.2a24.6,24.6,0,0,0,3.93-41.56ZM16,160H40v40H16Zm203.43,8.21-38,16.18L119,200H56V155.31l22.63-22.62A15.86,15.86,0,0,1,89.94,128H140a12,12,0,0,1,0,24H112a8,8,0,0,0,0,16h32a8.32,8.32,0,0,0,1.79-.2l67-15.41.31-.08a8.6,8.6,0,0,1,6.3,15.9ZM164,96a36,36,0,0,0,5.9-.48,36,36,0,1,0,28.22-47A36,36,0,1,0,164,96Zm60-12a20,20,0,1,1-20-20A20,20,0,0,1,224,84ZM164,40a20,20,0,0,1,19.25,14.61,36,36,0,0,0-15,24.93A20.42,20.42,0,0,1,164,80a20,20,0,0,1,0-40Z"/></svg>';

  function nf(el, v) {
    el.dataset.v = v;
    if (typeof el.update === 'function') { el.format = USD0; el.locales = 'en-US'; el.update(v); }
    else el.textContent = '$' + fmt(Math.round(v));
  }

  function tabs(gs, step, onPick) {
    const el = $('#cfg-tabs'); if (!el) return;
    const t = [['2step', '2-Step Evaluation'], ['instant', 'Instant Funding']].filter(([id]) => gs[id].length);
    const from = id => fmt(Math.min(...gs[id].map(p => p.price_usd)));
    const sig = t.map(x => x[0] + from(x[0])).join();
    if (el.dataset.sig !== sig || !$('.hx-thumb', el)) {
      el.dataset.sig = sig;
      el.toggleAttribute('data-one', t.length === 1);
      el.innerHTML = '<span class="hx-thumb" aria-hidden="true"></span>' + t.map(([id, nm]) =>
        `<button type="button" class="hx-tab" data-step="${id}" role="tab"><b>${nm}</b><small>from $${from(id)}</small></button>`).join('');
    }
    el.dataset.on = step;
    $$('.hx-tab', el).forEach(b => {
      const on = b.dataset.step === step;
      b.classList.toggle('on', on); b.setAttribute('aria-selected', on);
      b.onclick = () => { if (b.dataset.step !== el.dataset.on) onPick(b.dataset.step); };
    });
  }

  function size(list, p, sizeLabel, onPick) {
    const el = $('#cfg-sizes'), lab = $('#cfg-labels'); if (!el) return;
    items = list; curKey = p.key; onSize = onPick;
    const n = list.length, i = list.indexOf(p);
    const pct = k => n > 1 ? +(k / (n - 1) * 100).toFixed(4) : 0;
    const sig = list.map(x => x.key).join();
    if (el.dataset.sig !== sig || !$('.hx-knob', el)) {
      el.dataset.sig = sig;
      el.innerHTML = '<div class="hx-track"><div class="hx-fill"></div></div><div class="hx-stops">'
        + list.map((_, k) => `<i style="left:${pct(k)}%"></i>`).join('') + '</div><div class="hx-knob"></div>';
      if (lab) lab.innerHTML = list.map((x, k) =>
        `<button type="button" data-key="${x.key}" style="left:${pct(k)}%">${sizeLabel(x.account_size).slice(1)}</button>`).join('');
    }
    el.style.setProperty('--p', pct(i) + '%');
    el.setAttribute('aria-valuemin', 0); el.setAttribute('aria-valuemax', n - 1);
    el.setAttribute('aria-valuenow', i); el.setAttribute('aria-valuetext', '$' + fmt(p.account_size));
    $$('.hx-stops i', el).forEach((x, k) => x.classList.toggle('lit', k <= i));
    if (lab) $$('button', lab).forEach(b => b.classList.toggle('on', b.dataset.key === p.key));
    nf($('#cfg-size-big'), p.account_size);
    const bd = $('#cfg-badge'), b = p.popular ? ['Best value', 'b-gold'] : BADGES[Math.round(p.account_size)];
    if (bd) { if (b) { bd.textContent = b[0]; bd.className = 'hx-badge show ' + b[1]; } else bd.classList.remove('show'); }
    if (el._b) return;
    el._b = 1;
    const pick = k => { k = Math.max(0, Math.min(items.length - 1, k)); if (items[k].key !== curKey) onSize(items[k].key); };
    const fromX = x => { const r = el.getBoundingClientRect(); return Math.round(Math.max(0, Math.min(1, (x - r.left) / r.width)) * (items.length - 1)); };
    el.addEventListener('pointerdown', e => {
      el.setPointerCapture(e.pointerId); el.classList.add('drag'); pick(fromX(e.clientX));
      const mv = ev => pick(fromX(ev.clientX));
      const up = () => { el.classList.remove('drag'); el.removeEventListener('pointermove', mv); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up); };
      el.addEventListener('pointermove', mv); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
    });
    el.addEventListener('keydown', e => {
      const cur = items.findIndex(x => x.key === curKey);
      const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
      if (d) { e.preventDefault(); pick(cur + d); }
      else if (e.key === 'Home') { e.preventDefault(); pick(0); }
      else if (e.key === 'End') { e.preventDefault(); pick(items.length - 1); }
    });
    if (lab) lab.addEventListener('click', e => { const t = e.target.closest('button'); if (t && t.dataset.key !== curKey) onSize(t.dataset.key); });
  }

  /* Oś czasu z faktów planu: każda faza 2-Step ma własne minimum dni handlu
     (licznik zeruje się przy awansie, rules.py), funded czeka swoje minimum do
     1. wypłaty (poller.payout_days_left), potem PAYOUT_INTERVAL_DAYS albo on
     demand z add-onem. Długość odcinka = liczba dni, kreski = pojedyncze dni. */
  function path(p, splitPct, od, still) {
    const el = $('#cfg-path'); if (!el) return;
    const instant = p.steps === 0, sp = splitPct + '%', md = +p.min_trading_days || 0, every = +(el.dataset.every || 14);
    const t1 = Math.round(p.account_size * p.profit_target_p1 / 100), t2 = Math.round(p.account_size * (p.profit_target_p2 || 0) / 100);
    const sg = instant
      ? [['&#10003;', 'Funded · day one', `<span id="cfg-split">${sp}</span> split`, `${md} days to payout`, 1]]
      : [['1', 'Phase 1', `+${p.profit_target_p1}% · $${fmt(t1)}`, `${md} days`],
         ['2', 'Phase 2', `+${p.profit_target_p2 || 0}% · $${fmt(t2)}`, `${md} days`],
         ['&#10003;', 'Funded', `<span id="cfg-split">${sp}</span> split`, `${md} days`, 1]];
    const html = sg.map(([n, cap, val, note, g], i) =>
      `<div class="hx-sg${g ? ' gold' : ''}" style="--n:${Math.max(md, 1)};--i:${i}"><small>${cap}</small><b>${val}</b><div class="hx-bar"><span class="hx-node">${n}</span></div><em>${note}</em></div>`).join('')
      + '<div class="hx-pay"><small>&nbsp;</small><b>&nbsp;</b><div class="hx-bar"><span class="hx-node gold">' + COINS + '</span></div><em>Payout</em></div>';
    if (el.innerHTML !== html) el.innerHTML = html;
    el.style.setProperty('--last', sg.length);
    if (el.dataset.sig !== p.key) {
      el.dataset.sig = p.key;
      if (!still) { el.classList.remove('run'); void el.offsetWidth; el.classList.add('run'); }
    }
    const foot = $('#cfg-path-foot');
    if (foot) foot.innerHTML = `1st payout after <b>${md * sg.length} trading days</b>, ${od ? 'then on demand' : `then every ${every} days`}`;
    const rules = $('#cfg-rules');
    if (rules) rules.textContent = `Daily loss ${p.max_daily_loss_pct}% · Max loss ${p.max_overall_loss_pct}% · Static drawdown · News trading allowed`;
  }

  window.PTFHeroView = { nf, tabs, size, path };
})();

/* Efekty sceny (paralaksa renderu, przechył karty, drobinki).
   Czysta dekoracja — bez wpływu na kreator; wyłączone przy reduced-motion
   i na ekranach dotykowych (paralaksa), drobinki tylko gdy hero jest widoczne. */
document.addEventListener('DOMContentLoaded', function () {
  const hero = document.querySelector('.hx'); if (!hero) return;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const art = document.getElementById('hxArt'), card = document.getElementById('cfg');
  /* `top:20%` w CSS liczy sie od wysokosci hero, a ta rosnie, gdy kreator sie rozwija
     („Have a promo code?”, +60 px) — render schodow zjezdzal wtedy o ~12 px. Zamrazamy
     pozycje z chwili wczytania i przeliczamy tylko przy zmianie rozmiaru okna. */
  if (art) {
    let vw = 0, vh = 0;
    const pin = () => {
      if (innerWidth === vw && innerHeight === vh) return;
      vw = innerWidth; vh = innerHeight;
      art.style.top = '';
      art.style.top = Math.round(parseFloat(getComputedStyle(art).top)) + 'px';
    };
    pin(); addEventListener('resize', pin, { passive: true });
  }

  if (fine && !reduced && art && card) {
    let raf = 0, ev = null;
    hero.addEventListener('pointermove', e => {
      ev = e; if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const nx = ev.clientX / innerWidth - .5, ny = ev.clientY / innerHeight - .5;
        art.style.transform = `translate3d(${(-nx * 26).toFixed(1)}px,${(-ny * 16).toFixed(1)}px,0)`;
        const r = card.getBoundingClientRect();
        const inX = ev.clientX > r.left - 60 && ev.clientX < r.right + 60, inY = ev.clientY > r.top - 60 && ev.clientY < r.bottom + 60;
        card.style.setProperty('--mx', (ev.clientX - r.left) + 'px');
        card.style.setProperty('--my', (ev.clientY - r.top) + 'px');
        card.style.setProperty('--ry', inX && inY ? (((ev.clientX - r.left) / r.width - .5) * 3.2).toFixed(2) + 'deg' : '0deg');
        card.style.setProperty('--rx', inX && inY ? ((.5 - (ev.clientY - r.top) / r.height) * 2.4).toFixed(2) + 'deg' : '0deg');
      });
    });
    hero.addEventListener('pointerleave', () => { card.style.setProperty('--ry', '0deg'); card.style.setProperty('--rx', '0deg'); });
  }

  const c = document.getElementById('hxDust');
  if (!c || reduced) return;
  const x = c.getContext('2d'); let w, h, ps = [], on = true, dark = false;
  const mobile = innerWidth < 760;
  const dpr = mobile ? 1 : Math.min(devicePixelRatio || 1, 2);   // telefon: tańszy canvas
  function size() {
    w = c.width = c.offsetWidth * dpr; h = c.height = c.offsetHeight * dpr;
    const n = Math.min(mobile ? 22 : 60, Math.round(w * h / (34000 * dpr * dpr)));
    ps = Array.from({ length: n }, () => ({ x: Math.random() * w, y: Math.random() * h, r: (Math.random() * 1.3 + .4) * dpr, v: (Math.random() * .22 + .05) * dpr, a: Math.random() * 6.28, g: Math.random() < .6 }));
  }
  size(); addEventListener('resize', size, { passive: true });
  /* pył na całej stronie głównej (canvas fixed), pauza gdy karta w tle */
  /* jedna pętla naraz: wcześniej powrót do karty odpalał drugą i od tej chwili rysowały dwie */
  let running = false, last = 0, near = true;
  const start = () => { if (on && near && !running) { running = true; requestAnimationFrame(loop); } };
  document.addEventListener('visibilitychange', () => { on = !document.hidden; start(); });
  /* telefon: pył tylko przy hero. Pełnoekranowy canvas odświeżany 30×/s pod szklanym nagłówkiem
     trzymał kompozytor w ciągłej pracy na całej stronie, także w trakcie przewijania */
  if (mobile && window.IntersectionObserver) new IntersectionObserver(es => { near = es[es.length - 1].isIntersecting; start(); }).observe(hero);
  start();
  function loop(now) {
    if (!on || !near) { running = false; if (!near) x.clearRect(0, 0, w, h); return; }
    if (mobile && now - last < 32) { requestAnimationFrame(loop); return; }   // telefon: ~30 kl./s
    last = now;
    dark = document.documentElement.dataset.theme === 'dark';
    x.clearRect(0, 0, w, h);
    for (const p of ps) {
      p.y -= p.v; p.a += .02; p.x += Math.sin(p.a) * .15 * dpr;
      if (p.y < -5) { p.y = h + 5; p.x = Math.random() * w; }
      const al = (dark ? .22 : .32) + .3 * Math.sin(p.a * 1.3) ** 2;
      x.fillStyle = p.g ? (dark ? `rgba(230,203,148,${al})` : `rgba(161,123,57,${al * .8})`) : (dark ? `rgba(54,185,169,${al})` : `rgba(8,127,115,${al * .6})`);
      x.beginPath(); x.arc(p.x, p.y, p.r, 0, 6.28); x.fill();
    }
    requestAnimationFrame(loop);
  }
});
