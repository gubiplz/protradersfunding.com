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
