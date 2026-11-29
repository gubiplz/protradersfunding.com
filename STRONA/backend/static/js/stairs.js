/* Schody przez całą stronę główną (wariant A z dema, wybór usera 2026-11-29).
   Jeden render szklanego stopnia z Figmy (static/img/hero/slab-{light,dark}.webp)
   ustawiany na spirali transformacjami CSS (2.5D: obraz zawsze przodem do kamery,
   głębia = skala, krycie, rozmycie) + złota wstęga w SVG. Każda sekcja LP to
   „przystanek”: spirala schodzi razem ze scrollem, a stopień przy aktualnej sekcji
   się podświetla. Wchodzi dopiero, gdy render z hero schodzi z ekranu; w środku
   strony ledwo widoczna, przy końcowym CTA mocna. Bez bibliotek, sama dekoracja. */
(function () {
  const stage = document.getElementById('lpStairs');
  const hero = document.querySelector('.hx'), fin = document.querySelector('.final');
  if (!stage || !hero || !fin) return;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const wrap = stage.querySelector('.lps-slabs'), rib = stage.querySelector('.lps-rib'), ribHi = stage.querySelector('.lps-rib-hi');

  /* przystanki = sekcje między hero a końcowym CTA, pomijamy cienkie pasy */
  const stops = [...document.querySelectorAll('section')].filter(s =>
    s !== hero && s !== fin && !s.closest('.final') && s.offsetHeight > 260 &&
    (hero.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING) &&
    (s.compareDocumentPosition(fin) & Node.DOCUMENT_POSITION_FOLLOWING));
  if (!stops.length) return;

  const PER = 3, N = (stops.length + 3) * PER;
  const dark = () => document.documentElement.dataset.theme === 'dark';
  const src = () => dark() ? '/static/img/hero/slab-dark.webp' : '/static/img/hero/slab-light.webp';
  const slabs = [], tags = [];
  /* etykieta przystanku = „pill” sekcji (Markets, Evaluation process…), a bez niej jej h2 */
  const label = s => { const e = s.querySelector('.pill, .eyebrow, h2'); return e ? e.textContent.trim().replace(/\s+/g, ' ').slice(0, 28) : ''; };
  /* ikona przystanku: Phosphor duotone (MIT), dobrana do sekcji */
  const ICONS = {"markets": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M224,64V208H32V48H208A16,16,0,0,1,224,64Z\" opacity=\"0.2\"/><path d=\"M232,208a8,8,0,0,1-8,8H32a8,8,0,0,1-8-8V48a8,8,0,0,1,16,0V156.69l50.34-50.35a8,8,0,0,1,11.32,0L128,132.69,180.69,80H160a8,8,0,0,1,0-16h40a8,8,0,0,1,8,8v40a8,8,0,0,1-16,0V91.31l-58.34,58.35a8,8,0,0,1-11.32,0L96,123.31l-56,56V200H224A8,8,0,0,1,232,208Z\"/></svg>", "how": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M224,200a24,24,0,1,1-24-24A24,24,0,0,1,224,200Z\" opacity=\"0.2\"/><path d=\"M200,168a32.06,32.06,0,0,0-31,24H72a32,32,0,0,1,0-64h96a40,40,0,0,0,0-80H72a8,8,0,0,0,0,16h96a24,24,0,0,1,0,48H72a48,48,0,0,0,0,96h97a32,32,0,1,0,31-40Zm0,48a16,16,0,1,1,16-16A16,16,0,0,1,200,216Z\"/></svg>", "pricing": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M200,48v63.1c0,39.7-31.75,72.6-71.45,72.9A72,72,0,0,1,56,112V48Z\" opacity=\"0.2\"/><path d=\"M232,64H208V48a8,8,0,0,0-8-8H56a8,8,0,0,0-8,8V64H24A16,16,0,0,0,8,80V96a40,40,0,0,0,40,40h3.65A80.13,80.13,0,0,0,120,191.61V216H96a8,8,0,0,0,0,16h64a8,8,0,0,0,0-16H136V191.58c31.94-3.23,58.44-25.64,68.08-55.58H208a40,40,0,0,0,40-40V80A16,16,0,0,0,232,64ZM48,120A24,24,0,0,1,24,96V80H48v32q0,4,.39,8Zm144-8.9c0,35.52-29,64.64-64,64.9a64,64,0,0,1-64-64V56H192ZM232,96a24,24,0,0,1-24,24h-.5a81.81,81.81,0,0,0,.5-8.9V80h24Z\"/></svg>", "scaling": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M232,56v64L168,56Z\" opacity=\"0.2\"/><path d=\"M232,48H168a8,8,0,0,0-5.66,13.66L188.69,88,136,140.69l-34.34-34.35a8,8,0,0,0-11.32,0l-72,72a8,8,0,0,0,11.32,11.32L96,123.31l34.34,34.35a8,8,0,0,0,11.32,0L200,99.31l26.34,26.35A8,8,0,0,0,240,120V56A8,8,0,0,0,232,48Zm-8,52.69L187.31,64H224Z\"/></svg>", "terminal": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M224,56V200a8,8,0,0,1-8,8H40a8,8,0,0,1-8-8V56a8,8,0,0,1,8-8H216A8,8,0,0,1,224,56Z\" opacity=\"0.2\"/><path d=\"M128,128a8,8,0,0,1-3,6.25l-40,32a8,8,0,1,1-10-12.5L107.19,128,75,102.25a8,8,0,1,1,10-12.5l40,32A8,8,0,0,1,128,128Zm48,24H136a8,8,0,0,0,0,16h40a8,8,0,0,0,0-16Zm56-96V200a16,16,0,0,1-16,16H40a16,16,0,0,1-16-16V56A16,16,0,0,1,40,40H216A16,16,0,0,1,232,56ZM216,200V56H40V200H216Z\"/></svg>", "certs": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M232,128c0,12.51-17.82,21.95-22.68,33.69-4.68,11.32,1.42,30.65-7.78,39.85s-28.53,3.1-39.85,7.78C150,214.18,140.5,232,128,232s-22-17.82-33.69-22.68c-11.32-4.68-30.65,1.42-39.85-7.78s-3.1-28.53-7.78-39.85C41.82,150,24,140.5,24,128s17.82-22,22.68-33.69C51.36,83,45.26,63.66,54.46,54.46S83,51.36,94.31,46.68C106.05,41.82,115.5,24,128,24S150,41.82,161.69,46.68c11.32,4.68,30.65-1.42,39.85,7.78s3.1,28.53,7.78,39.85C214.18,106.05,232,115.5,232,128Z\" opacity=\"0.2\"/><path d=\"M225.86,102.82c-3.77-3.94-7.67-8-9.14-11.57-1.36-3.27-1.44-8.69-1.52-13.94-.15-9.76-.31-20.82-8-28.51s-18.75-7.85-28.51-8c-5.25-.08-10.67-.16-13.94-1.52-3.56-1.47-7.63-5.37-11.57-9.14C146.28,23.51,138.44,16,128,16s-18.27,7.51-25.18,14.14c-3.94,3.77-8,7.67-11.57,9.14C88,40.64,82.56,40.72,77.31,40.8c-9.76.15-20.82.31-28.51,8S41,67.55,40.8,77.31c-.08,5.25-.16,10.67-1.52,13.94-1.47,3.56-5.37,7.63-9.14,11.57C23.51,109.72,16,117.56,16,128s7.51,18.27,14.14,25.18c3.77,3.94,7.67,8,9.14,11.57,1.36,3.27,1.44,8.69,1.52,13.94.15,9.76.31,20.82,8,28.51s18.75,7.85,28.51,8c5.25.08,10.67.16,13.94,1.52,3.56,1.47,7.63,5.37,11.57,9.14C109.72,232.49,117.56,240,128,240s18.27-7.51,25.18-14.14c3.94-3.77,8-7.67,11.57-9.14,3.27-1.36,8.69-1.44,13.94-1.52,9.76-.15,20.82-.31,28.51-8s7.85-18.75,8-28.51c.08-5.25.16-10.67,1.52-13.94,1.47-3.56,5.37-7.63,9.14-11.57C232.49,146.28,240,138.44,240,128S232.49,109.73,225.86,102.82Zm-11.55,39.29c-4.79,5-9.75,10.17-12.38,16.52-2.52,6.1-2.63,13.07-2.73,19.82-.1,7-.21,14.33-3.32,17.43s-10.39,3.22-17.43,3.32c-6.75.1-13.72.21-19.82,2.73-6.35,2.63-11.52,7.59-16.52,12.38S132,224,128,224s-9.15-4.92-14.11-9.69-10.17-9.75-16.52-12.38c-6.1-2.52-13.07-2.63-19.82-2.73-7-.1-14.33-.21-17.43-3.32s-3.22-10.39-3.32-17.43c-.1-6.75-.21-13.72-2.73-19.82-2.63-6.35-7.59-11.52-12.38-16.52S32,132,32,128s4.92-9.15,9.69-14.11,9.75-10.17,12.38-16.52c2.52-6.1,2.63-13.07,2.73-19.82.1-7,.21-14.33,3.32-17.43S70.51,56.9,77.55,56.8c6.75-.1,13.72-.21,19.82-2.73,6.35-2.63,11.52-7.59,16.52-12.38S124,32,128,32s9.15,4.92,14.11,9.69,10.17,9.75,16.52,12.38c6.1,2.52,13.07,2.63,19.82,2.73,7,.1,14.33.21,17.43,3.32s3.22,10.39,3.32,17.43c.1,6.75.21,13.72,2.73,19.82,2.63,6.35,7.59,11.52,12.38,16.52S224,124,224,128,219.08,137.15,214.31,142.11ZM173.66,98.34a8,8,0,0,1,0,11.32l-56,56a8,8,0,0,1-11.32,0l-24-24a8,8,0,0,1,11.32-11.32L112,148.69l50.34-50.35A8,8,0,0,1,173.66,98.34Z\"/></svg>", "aff": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M200,152l-40,40L96,176,40,136,72.68,70.63,128,56l55.32,14.63L183.6,72H144L98.34,116.29a8,8,0,0,0,1.38,12.42C117.23,139.9,141,139.13,160,120Z\" opacity=\"0.2\"/><path d=\"M254.3,107.91,228.78,56.85a16,16,0,0,0-21.47-7.15L182.44,62.13,130.05,48.27a8.14,8.14,0,0,0-4.1,0L73.56,62.13,48.69,49.7a16,16,0,0,0-21.47,7.15L1.7,107.9a16,16,0,0,0,7.15,21.47l27,13.51,55.49,39.63a8.06,8.06,0,0,0,2.71,1.25l64,16a8,8,0,0,0,7.6-2.1l55.07-55.08,26.42-13.21a16,16,0,0,0,7.15-21.46Zm-54.89,33.37L165,113.72a8,8,0,0,0-10.68.61C136.51,132.27,116.66,130,104,122L147.24,80h31.81l27.21,54.41ZM41.53,64,62,74.22,36.43,125.27,16,115.06Zm116,119.13L99.42,168.61l-49.2-35.14,28-56L128,64.28l9.8,2.59-45,43.68-.08.09a16,16,0,0,0,2.72,24.81c20.56,13.13,45.37,11,64.91-5L188,152.66Zm62-57.87-25.52-51L214.47,64,240,115.06Zm-87.75,92.67a8,8,0,0,1-7.75,6.06,8.13,8.13,0,0,1-1.95-.24L80.41,213.33a7.89,7.89,0,0,1-2.71-1.25L51.35,193.26a8,8,0,0,1,9.3-13l25.11,17.94L126,208.24A8,8,0,0,1,131.82,217.94Z\"/></svg>", "faq": "<svg viewBox=\"0 0 256 256\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M224,128a96,96,0,1,1-96-96A96,96,0,0,1,224,128Z\" opacity=\"0.2\"/><path d=\"M140,180a12,12,0,1,1-12-12A12,12,0,0,1,140,180ZM128,72c-22.06,0-40,16.15-40,36v4a8,8,0,0,0,16,0v-4c0-11,10.77-20,24-20s24,9,24,20-10.77,20-24,20a8,8,0,0,0-8,8v8a8,8,0,0,0,16,0v-.72c18.24-3.35,32-17.9,32-35.28C168,88.15,150.06,72,128,72Zm104,56A104,104,0,1,1,128,24,104.11,104.11,0,0,1,232,128Zm-16,0a88,88,0,1,0-88,88A88.1,88.1,0,0,0,216,128Z\"/></svg>"};
  const iconFor = s => ICONS[s.id] || (s.querySelector('.aff-band, [href="/affiliate"]') ? ICONS.aff : ICONS.how);
  const cap = t => t ? t[0].toUpperCase() + t.slice(1).toLowerCase() : t;
  for (let i = 0; i < N; i++) {
    const el = document.createElement('img');
    el.className = 'lps-slab'; el.alt = ''; el.decoding = 'async'; el.loading = 'lazy'; el.src = src();
    wrap.appendChild(el); slabs.push(el);
    const si = i / PER - 1;                     // stopień-przystanek co PER, zaczynając od drugiego bloku
    if (i % PER === 0 && si >= 0 && si < stops.length) {
      el.classList.add('stop');
      const t = document.createElement('span'); t.className = 'lps-tag';
      t.innerHTML = `<span class="lps-ic">${iconFor(stops[si])}</span><span class="lps-tx"><small>Stop ${String(si + 1).padStart(2, '0')}</small><b>${cap(label(stops[si]))}</b></span>`;
      wrap.appendChild(t); tags[i] = t;
    }
  }
  /* motyw przełączany w locie (site.js zmienia data-theme na <html>) */
  new MutationObserver(() => { const s = src(); slabs.forEach(e => { if (!e.src.endsWith(s)) e.src = s; }); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  const smooth = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
  let geo = null;
  function measure() {
    const top = el => el.getBoundingClientRect().top + scrollY;
    geo = {
      hb: top(hero) + hero.offsetHeight, ft: top(fin), fh: fin.offsetHeight,
      mids: stops.map(s => top(s) + s.offsetHeight / 2), heroMid: top(hero) + hero.offsetHeight / 2,
      finMid: top(fin) + fin.offsetHeight / 2,
    };
  }
  measure();
  addEventListener('resize', () => { measure(); tags.forEach(t => t && (t._w = 0)); }, { passive: true });
  addEventListener('load', measure);
  if (window.ResizeObserver) { let q = 0; new ResizeObserver(() => { if (!q) q = requestAnimationFrame(() => { q = 0; measure(); }); }).observe(document.body); }

  /* ułamkowa pozycja na przystankach: -1 = hero, 0..n-1 = sekcje, n = final */
  function stopPos() {
    const c = scrollY + innerHeight / 2, m = geo.mids;
    if (c < m[0]) return -1 + smooth(geo.heroMid, m[0], c);
    for (let i = 1; i < m.length; i++) if (c < m[i]) return i - 1 + (c - m[i - 1]) / (m[i] - m[i - 1]);
    return m.length - 1 + Math.min(1, (c - m[m.length - 1]) / (geo.finMid - m[m.length - 1]));
  }
  function opacity() {
    const vb = scrollY + innerHeight, mob = innerWidth < 760;
    const mid = mob ? .055 : (dark() ? .06 : .075);
    const enter = smooth(geo.hb + innerHeight * .35, geo.hb + innerHeight * .95, vb);
    const toFin = smooth(geo.ft, geo.ft + geo.fh * .8, vb);
    /* za końcowym CTA (newsletter, stopka, teksty prawne) schody gasną */
    const out = 1 - smooth(geo.ft + geo.fh, geo.ft + geo.fh + innerHeight * .7, scrollY + innerHeight * .5);
    finK = toFin;
    return Math.max(mid * enter, .62 * toFin) * out;
  }

  let finK = 0, side = 1, sxS = null;
  let f = PER + stopPos() * PER, mx = 0, my = 0;
  if (fine && !reduced) addEventListener('pointermove', e => { mx = e.clientX / innerWidth - .5; my = e.clientY / innerHeight - .5; }, { passive: true });
  const t0 = performance.now();
  let wasVisible = true;

  function frame(now) {
    requestAnimationFrame(frame);
    const op = opacity();
    if (op < .01) { if (wasVisible) { wasVisible = false; stage.style.opacity = 0; } return; }   // niewidoczne: nie liczymy
    if (!wasVisible) { wasVisible = true; stage.style.opacity = 1; }
    rib.style.opacity = ribHi.style.opacity = Math.min(.85, op * 1.05).toFixed(3);
    /* przystanki mają być widoczne także w przygaszonym środku strony */
    const stopOp = Math.max(op, dark() ? .3 : .36), litOp = Math.max(op, .7);
    /* bezwładność + limit prędkości: przy szybkim scrollu schody nie „lecą”, tylko płynnie doganiają */
    const df = (PER + stopPos() * PER - f) * (reduced ? 1 : .045);
    f += reduced ? df : Math.max(-.08, Math.min(.08, df));           // bezwładność zamiast GSAP
    const W = innerWidth, H = innerHeight, mob = W < 760;
    const R = mob ? W * .34 : Math.min(330, W * .2), dy = mob ? 46 : 62, F = 900;
    /* start tam, gdzie kończą się schody z hero (niżej, bardziej w lewo), potem na swoje miejsce;
       przy final CTA lekko w prawo, żeby nie wchodzić pod akapit */
    /* tor spirali: wychodzi spod schodów z hero, potem łukiem na zmianę na prawą i lewą stronę,
       tak żeby każdy przystanek stał przy wolnym brzegu swojej sekcji; na końcu wraca do środka */
    const xs = mob ? [.46, .7, .3] : [.5, .8, .2];
    const anchors = [[0, xs[0]]];
    for (let k = 0; k < stops.length; k++) anchors.push([PER * (k + 1), k % 2 ? xs[2] : xs[1]]);
    anchors.push([PER * (stops.length + 1), mob ? .55 : .62]);
    let sx = anchors[anchors.length - 1][1];
    for (let k = 1; k < anchors.length; k++) if (f <= anchors[k][0]) {
      const a = anchors[k - 1], b = anchors[k], t = smooth(a[0], b[0], f); sx = a[1] + (b[1] - a[1]) * t; break; }
    /* przejście między brzegami: osobna, wolna bezwładność z limitem (max ~0.25% szerokości na klatkę) */
    if (sxS === null || reduced) sxS = sx;
    else sxS += Math.max(-.0025, Math.min(.0025, (sx - sxS) * .025));
    side = sxS > .5 ? 1 : -1;
    const lead = smooth(PER * .2, PER * 1.8, f);
    const cx = W * sxS + mx * 18, cy = H * (.62 - lead * .12) + my * 12;
    /* stały ruch: spirala powoli się obraca i „oddycha”, każdy stopień lekko się unosi */
    const tt = (now - t0) / 1000, idle = reduced ? 0 : tt * .025 + Math.sin(tt / 3.2) * .03;
    const lit = Math.round(f), pts = [];
    for (let i = 0; i < N; i++) {
      const r = i - f, el = slabs[i];
      const tag = tags[i];
      if (Math.abs(r) > 9) { if (el.style.opacity !== '0') el.style.opacity = 0; if (tag) tag.style.opacity = 0; continue; }
      const th = r * .45 + idle + mx * .08;
      const x = R * Math.sin(th), z = R * (Math.cos(th) - 1), y = r * dy + (reduced ? 0 : Math.sin(tt * .9 + i * .8) * 3);
      const k = F / (F - z), px = cx + x * k, py = cy + y * k;
      const front = (Math.cos(th) + 1) / 2, fade = Math.max(0, 1 - Math.abs(r) / 9);
      const isStop = !!tag, isLit = isStop && Math.abs(r) < .5;
      const sc = k * (mob ? .62 : .78) * (isLit ? 1.22 : isStop ? 1.12 : 1);
      el.style.transform = `translate3d(${px.toFixed(1)}px,${py.toFixed(1)}px,0) translate(-50%,-50%) scale(${sc.toFixed(3)}) rotate(${(-th * 6).toFixed(2)}deg)`;
      const depth = fade * (.35 + .65 * front);
      el.style.opacity = (depth * (isLit ? litOp : isStop ? stopOp : op)).toFixed(3);
      if (tag) {
        /* etykieta po stronie, gdzie jest miejsce: po prawej stopnia, a przy prawej krawędzi po lewej */
        const tw = tag._w || (tag._w = tag.offsetWidth || 200);
        /* etykieta tylko na wolnym marginesie poza kolumną treści (.wrap 1180px), po stronie spirali;
           gdy marginesu brak — sama ikona przy krawędzi ekranu, żeby nie wchodzić na nagłówki */
        const gutter = (W - Math.min(W, 1180)) / 2, full = gutter >= tw + 24;
        tag.classList.toggle('compact', !full);
        const w = full ? tw : 40;
        const tx = side > 0 ? W - Math.max(12, (gutter - w) / 2) - w : Math.max(12, (gutter - w) / 2);
        const ty = Math.max(90, Math.min(H - 60, py - 40 * sc));
        tag.style.transform = `translate3d(${tx.toFixed(1)}px,${ty.toFixed(1)}px,0) translateY(-50%)`;
        tag.style.opacity = ((isLit ? 1 : Math.max(0, 1 - Math.abs(r) / 1.6) * .45) * (front > .5 ? 1 : .35) * (1 - finK)).toFixed(3);
        tag.style.zIndex = 101;
        tag.classList.toggle('lit', isLit);
      }
      el.style.zIndex = Math.round(front * 100);
      el.style.filter = front < .45 ? `blur(${((.45 - front) * 6).toFixed(1)}px)` : '';
      el.classList.toggle('lit', isLit);
      pts.push([px, py + 10 * k]);
    }
    if (pts.length > 2) {
      let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
      for (let i = 0; i < pts.length - 1; i++) {
        const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
        d += ` C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
      }
      rib.setAttribute('d', d); ribHi.setAttribute('d', d);
      if (!reduced) ribHi.style.strokeDashoffset = (-tt * 140 % 1400).toFixed(0);   // błysk biegnący po wstędze
    }
  }
  requestAnimationFrame(frame);
})();
