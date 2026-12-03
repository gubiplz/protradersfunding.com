/* Schody przez całą stronę główną (wariant A z dema, wybór usera 2026-11-29).
   Jeden render szklanego stopnia z Figmy (static/img/hero/slab-{light,dark}-f.webp,
   z wygaszeniem brzegów wypalonym w kanale alfa: maska CSS na każdym stopniu to osobna
   powierzchnia renderowania na klatkę)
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
  /* Ruch w bok przy scrollu (user 2026-11-30, wariant d z dema): ~35 px na 100 px scrolla zamiast ~100–160.
     SPIN = obrót stopnia na krok spirali; brzegi 60/40% zamiast 80/20% (przeskok środka co sekcję był głównym ruchem). */
  const SPIN = .15, XS_DESK = [.5, .6, .4], XS_MOB = [.46, .56, .44];
  /* Głębia (user 2026-12-03: „za mało 3D”), demo ?st=b|c, bez parametru stary wygląd.
     F = ogniskowa (mniejsza → dalsze stopnie mocniej maleją); dz = o ile każdy stopień niżej jest
     bliżej kamery (schody „idą na widza”); near = limit powiększenia najbliższych; fog = przygaszenie
     dalekich. Do tego poświata pod stopniem wypalona w obrazie (slab-*-g.webp, zero pracy na klatkę)
     i wstęga jako taśma o zmiennej szerokości zamiast kreski. */
  const V = (new URLSearchParams(location.search).get('st') || '').toLowerCase();
  /* user 2026-12-03: wariant c, z większym odstępem stopni (gap) i cienką nicią zamiast szerokiej taśmy */
  const D3 = V === 'a' ? null : V === 'b' ? { F: 600, dz: 26, near: 1.12, fog: .5, gap: 1 } : { F: 430, dz: 46, near: 1.22, fog: .75, gap: 1.32 };
  if (D3) stage.classList.add('lps-3d');
  const dark = () => document.documentElement.dataset.theme === 'dark';
  /* ten sam ?v= co skrypt: obraz pod wersjonowanym adresem wisi w cache rok (bez ?v= tylko dobę) */
  const ver = ((document.currentScript || {}).src || '').split('?')[1], q = ver ? '?' + ver : '';
  const src = () => `/static/img/hero/slab-${dark() ? 'dark' : 'light'}-${D3 ? 'g' : 'f'}.webp${q}`;
  /* taśma: dwa brzegi odsunięte od osi o połowę szerokości, wygładzone krzywymi przez środki odcinków */
  function band(p, w) {
    const L = [], Rr = [], n = p.length, f1 = v => v.toFixed(1);
    for (let i = 0; i < n; i++) {
      const a = p[i - 1] || p[i], b = p[i + 1] || p[i];
      let nx = a[1] - b[1], ny = b[0] - a[0]; const len = Math.hypot(nx, ny) || 1; nx /= len; ny /= len;
      L.push([p[i][0] + nx * w[i] / 2, p[i][1] + ny * w[i] / 2]); Rr.unshift([p[i][0] - nx * w[i] / 2, p[i][1] - ny * w[i] / 2]);
    }
    const q = a => { let d = ''; for (let i = 1; i < a.length - 1; i++) d += `Q${f1(a[i][0])},${f1(a[i][1])} ${f1((a[i][0] + a[i + 1][0]) / 2)},${f1((a[i][1] + a[i + 1][1]) / 2)} `; return d + `L${f1(a[a.length - 1][0])},${f1(a[a.length - 1][1])} `; };
    return `M${f1(L[0][0])},${f1(L[0][1])} ${q(L)}L${f1(Rr[0][0])},${f1(Rr[0][1])} ${q(Rr)}Z`;
  }
  const slabs = [], tags = [];
  /* etykieta przystanku = „pill” sekcji (Markets, Evaluation process…), a bez niej jej h2 */
  const label = s => { const e = s.querySelector('.pill, .eyebrow, h2'); return e ? e.textContent.trim().replace(/\s+/g, ' ').slice(0, 28) : ''; };
  const cap = t => t ? t[0].toUpperCase() + t.slice(1).toLowerCase() : t;
  for (let i = 0; i < N; i++) {
    const el = document.createElement('img');
    el.className = 'lps-slab'; el.alt = ''; el.decoding = 'async'; el.loading = 'lazy'; el.src = src();
    wrap.appendChild(el); slabs.push(el);
    const si = i / PER - 1;                     // stopień-przystanek co PER, zaczynając od drugiego bloku
    if (i % PER === 0 && si >= 0 && si < stops.length) {
      el.classList.add('stop');
      const t = document.createElement('span'); t.className = 'lps-tag';
      t.innerHTML = `<span class="lps-tx"><small>Stop ${String(si + 1).padStart(2, '0')}</small><b>${cap(label(stops[si]))}</b></span>`;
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
    finK = toFin; edgeK = enter * out;
    return Math.max(mid * enter, .62 * toFin) * out;
  }

  let finK = 0, edgeK = 0, side = 1, sxS = null;
  let f = PER + stopPos() * PER, mx = 0, my = 0;
  if (fine && !reduced) addEventListener('pointermove', e => { mx = e.clientX / innerWidth - .5; my = e.clientY / innerHeight - .5; }, { passive: true });
  const t0 = performance.now();
  /* false na starcie: scena ma w CSS krycie 0 i odsłania ją dopiero pierwsza widoczna klatka. Z true strona
     odświeżona w połowie (przeglądarka przywraca scroll) nie pokazywała schodów aż do powrotu na samą górę. */
  let wasVisible = false;

  const lowFps = innerWidth < 760 || (navigator.hardwareConcurrency || 8) <= 4;
  /* telefony i dotyk: bez ruchu „w spoczynku”. Schody ruszają się tylko ze scrollem, a gdy dojadą
     na miejsce, pętla nic nie zapisuje do DOM — strona stojąca w miejscu nie rysuje żadnej klatki */
  const calm = reduced || !fine || innerWidth < 760;
  let lastT = 0, sig = '';
  const show = (el, on) => { if (el._on !== on) { el._on = on; el.style.visibility = on ? '' : 'hidden'; } };
  function frame(now) {
    requestAnimationFrame(frame);
    if (document.hidden) return;
    /* słabsze CPU bez dotyku: ~30 kl./s. Na telefonie pełna płynność — przy 30 kl./s schody
       szarpały względem treści przewijanej palcem w 60/120 Hz; koszt klatki trzyma mniejszy zasięg */
    if (lowFps && !calm && now - lastT < 32) return;
    lastT = now;
    const op = opacity();
    /* niewidoczne: nie rysujemy, ale pozycja trzyma się scrolla — inaczej po zjechaniu z hero
       schody „dogoniłyby” stronę same, przewijając się szybko bez udziału użytkownika */
    if (op < .01) { f = PER + stopPos() * PER; sxS = null; if (wasVisible) { wasVisible = false; stage.style.opacity = 0; stage.style.visibility = 'hidden'; sig = ''; } return; }
    if (!wasVisible) { wasVisible = true; stage.style.opacity = 1; stage.style.visibility = ''; }
    /* bezwładność + limit prędkości: przy szybkim scrollu schody nie „lecą”, tylko płynnie doganiają */
    const tf = PER + stopPos() * PER, df = (tf - f) * (reduced ? 1 : .045);
    /* końcówkę dociągamy od razu: wykładniczy „ogon” trzymałby pętlę przy pracy jeszcze przez sekundy */
    f = Math.abs(tf - f) < .004 ? tf : f + (reduced ? df : Math.max(-.08, Math.min(.08, df)));           // bezwładność zamiast GSAP
    const W = innerWidth, H = innerHeight, mob = W < 760;
    /* wstęga: pełnoekranowe SVG z mieszaniem — przerysowanie ścieżki to raster całego ekranu.
       W środku strony ma kilka procent krycia, więc na telefonie rysujemy ją dopiero, gdy ją widać */
    /* stopnie w środku strony: wyraźne, ale wszystkie jednakowe (bez wyróżniania przystanków);
       wstęga zostaje przygaszona jak dotąd */
    const slabOp = Math.max(op, (dark() ? .26 : .3) * edgeK);
    const ribOp = Math.min(.45, op * .6), ribOn = !calm || ribOp >= .06;
    if (rib._on !== ribOn) { rib._on = ribOn; rib.parentNode.style.display = ribOn ? '' : 'none'; }
    if (ribOn) { rib.style.opacity = ribOp.toFixed(3); ribHi.style.opacity = calm ? 0 : (D3 ? ribOp * .18 : Math.min(.35, op * .5)).toFixed(3); }
    const R = mob ? W * .34 : Math.min(330, W * .2), dy = (mob ? 46 : 62) * (D3 ? D3.gap : 1), F = D3 ? D3.F : 900;
    const zNear = D3 ? F * (1 - 1 / D3.near) : 0, wid = [];
    /* start tam, gdzie kończą się schody z hero (niżej, bardziej w lewo), potem na swoje miejsce;
       przy final CTA lekko w prawo, żeby nie wchodzić pod akapit */
    /* tor spirali: wychodzi spod schodów z hero, potem łukiem na zmianę na prawą i lewą stronę,
       tak żeby każdy przystanek stał przy wolnym brzegu swojej sekcji; na końcu wraca do środka */
    const xs = mob ? XS_MOB : XS_DESK;
    const anchors = [[0, xs[0]]];
    for (let k = 0; k < stops.length; k++) anchors.push([PER * (k + 1), k % 2 ? xs[2] : xs[1]]);
    anchors.push([PER * (stops.length + 1), mob ? .55 : .62]);
    let sx = anchors[anchors.length - 1][1];
    for (let k = 1; k < anchors.length; k++) if (f <= anchors[k][0]) {
      const a = anchors[k - 1], b = anchors[k], t = smooth(a[0], b[0], f); sx = a[1] + (b[1] - a[1]) * t; break; }
    /* przejście między brzegami: osobna, wolna bezwładność z limitem (max ~0.25% szerokości na klatkę) */
    if (sxS === null || reduced || Math.abs(sx - sxS) < .002) sxS = sx;
    else sxS += Math.max(-.0025, Math.min(.0025, (sx - sxS) * .025));
    side = sxS > .5 ? 1 : -1;
    if (calm) {
      /* nic się nie zmieniło od ostatniej klatki (pozycja, krycie, rozmiar okna, motyw) → zero pracy */
      const s = f.toFixed(3) + '|' + op.toFixed(3) + '|' + edgeK.toFixed(3) + '|' + W + '|' + H + '|' + (sxS === null ? '' : sxS.toFixed(4)) + (dark() ? 'd' : 'l');
      if (s === sig) return;
      sig = s;
    }
    const lead = smooth(PER * .2, PER * 1.8, f);
    const cx = W * sxS + mx * 18, cy = H * (.62 - lead * .12) + my * 12;
    /* stały ruch: spirala powoli się obraca i „oddycha”, każdy stopień lekko się unosi */
    const tt = (now - t0) / 1000, idle = calm ? 0 : tt * .025 + Math.sin(tt / 3.2) * .03;
    /* telefon: mniej stopni naraz — każdy to osobna warstwa składana co klatkę, a nad nimi
       nagłówek i karta newslettera liczą rozmycie tła od nowa przy każdym ruchu */
    const RNG = mob ? 5.5 : 9, pts = [];
    for (let i = 0; i < N; i++) {
      const r = i - f, el = slabs[i];
      const tag = tags[i];
      /* poza zasięgiem: visibility zamiast krycia 0 — przeglądarka zwalnia teksturę warstwy */
      if (Math.abs(r) > RNG) { show(el, false); if (tag) show(tag, false); continue; }
      show(el, true); if (tag) show(tag, true);
      const th = r * SPIN + idle + mx * .08;
      const x = R * Math.sin(th), y = r * dy + (calm ? 0 : Math.sin(tt * .9 + i * .8) * 3);
      /* 3D: stopnie wyżej są dalej, niżej bliżej (do limitu), więc schody zbiegają się w górze i rosną ku dołowi */
      const z = D3 ? Math.min(zNear, R * (Math.cos(th) - 1) + r * D3.dz) : R * (Math.cos(th) - 1);
      const k = F / (F - z), px = cx + x * k, py = cy + y * k;
      const front = (Math.cos(th) + 1) / 2, fade = Math.max(0, 1 - Math.abs(r) / RNG);
      const sc = k * (mob ? .62 : .78);
      /* obraz z poświatą jest wyższy o 30% w dół: środek stopnia wypada na 38.5% wysokości */
      el.style.transform = `translate3d(${px.toFixed(1)}px,${py.toFixed(1)}px,0) translate(-50%,${D3 ? '-38.5%' : '-50%'}) scale(${sc.toFixed(3)}) rotate(${(-th * 6).toFixed(2)}deg)`;
      const depth = fade * (.35 + .65 * front) * (D3 ? 1 - D3.fog * (1 - Math.min(1, k)) : 1);
      el.style.opacity = (depth * slabOp).toFixed(3);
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
        tag.style.opacity = (Math.max(0, 1 - Math.abs(r) / 1.6) * .45 * (front > .5 ? 1 : .35) * (1 - finK)).toFixed(3);
        tag.style.zIndex = 101;
      }
      el.style.zIndex = D3 ? Math.round(50 + r * 5) : Math.round(front * 100);   // 3D: bliższy (niższy) stopień na wierzchu
      /* głębia bez filter:blur — blur na ruchomych elementach co klatkę zjadał budżet klatki na telefonach */
      pts.push([px, py + 10 * k]);
      /* nić: grubość maleje z odległością (ok. 5 px przy widzu, 1–2 px w głębi) */
      if (D3) wid.push(Math.max(1.2, (mob ? 3 : 4.5) * k));
    }
    if (ribOn && pts.length > 2) {
      let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
      for (let i = 0; i < pts.length - 1; i++) {
        const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
        d += ` C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
      }
      rib.setAttribute('d', D3 ? band(pts, wid) : d); ribHi.setAttribute('d', d);
      if (!calm && !D3) ribHi.style.strokeDashoffset = (-tt * 140 % 1400).toFixed(0);   // błysk biegnący po wstędze
    }
  }
  requestAnimationFrame(frame);
})();
