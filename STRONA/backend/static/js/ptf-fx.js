/* PTF FX: animacje w pętli (połysk CTA, złoty shimmer, biegnące ramki, unoszący się render) grają
   tylko, gdy element jest na ekranie. Poza ekranem dostają .fx-off (animation-play-state: paused
   w ptf-fx.css). Bez tego shimmer i ramki, które maluje główny wątek, wymuszały pełną klatkę
   (style + paint + commit) 60×/s na całej stronie — także wtedy, gdy nie było ich widać. */
(function () {
  if (!window.IntersectionObserver) return;
  const SEL = '.hx-bg,.hx-art,.hx-art-m,.hx-card,.hx-cue,.grad-text,.fx-rim,.risk-card,.btn,.btn-p,.final .fin-art,.aff-why-art';
  const io = new IntersectionObserver(es => es.forEach(e => e.target.classList.toggle('fx-off', !e.isIntersecting)), { rootMargin: '120px 0px' });
  const seen = new WeakSet();
  const scan = () => document.querySelectorAll(SEL).forEach(el => { if (!seen.has(el)) { seen.add(el); io.observe(el); } });
  scan();
  addEventListener('load', scan);
  /* przyciski i karty dorysowywane później (kreator, karty planów) */
  let q = 0;
  new MutationObserver(() => { if (!q) q = setTimeout(() => { q = 0; scan(); }, 400); }).observe(document.body, { childList: true, subtree: true });
})();

/* PTF FX: „przyciąganie” dużych CTA do kursora (desktop, bez reduced-motion). Max ±4 px. */
(function () {
  if (!matchMedia('(hover: hover) and (pointer: fine)').matches || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  document.addEventListener('pointermove', e => {
    const b = e.target.closest && e.target.closest('.btn-lg');
    if (!b) return;
    const r = b.getBoundingClientRect();
    b.style.setProperty('--fx-mx', (((e.clientX - r.left) / r.width - .5) * 8).toFixed(1) + 'px');
    b.style.setProperty('--fx-my', (((e.clientY - r.top) / r.height - .5) * 6).toFixed(1) + 'px');
  }, { passive: true });
  document.addEventListener('pointerout', e => {
    const b = e.target.closest && e.target.closest('.btn-lg');
    if (b && !b.contains(e.relatedTarget)) { b.style.removeProperty('--fx-mx'); b.style.removeProperty('--fx-my'); }
  }, { passive: true });
})();
