/* Challenge cards: pieces shared by the landing (site.js) and the portal shop (portal-app.js).
   Two classes drive the look:
     t-2step / t-instant      = the finish (guilloche + teal accent / brushed diagonal + amber accent)
     tier-starter|pro|elite   = the metal (silver / gold / obsidian); k0..k2 = position inside the tier
   Icons: Phosphor Icons v2 (duotone), MIT, (c) Phosphor Icons, https://github.com/phosphor-icons/core */
(function () {
  var I = {
    bolt: '<path d="M96,240l16-80L48,136,160,16,144,96l64,24Z" opacity="0.2"/><path d="M215.79,118.17a8,8,0,0,0-5-5.66L153.18,90.9l14.66-73.33a8,8,0,0,0-13.69-7l-112,120a8,8,0,0,0,3,13l57.63,21.61L88.16,238.43a8,8,0,0,0,13.69,7l112-120A8,8,0,0,0,215.79,118.17ZM109.37,214l10.47-52.38a8,8,0,0,0-5-9.06L62,132.71l84.62-90.66L136.16,94.43a8,8,0,0,0,5,9.06l52.8,19.8Z"/>',
    steps: '<path d="M240,56V184a16,16,0,0,1-16,16H72V152h56V104h56V56Z" opacity="0.2"/><path d="M248,56a8,8,0,0,1-8,8H192v40a8,8,0,0,1-8,8H136v40a8,8,0,0,1-8,8H80v40a8,8,0,0,1-8,8H16a8,8,0,0,1,0-16H64V152a8,8,0,0,1,8-8h48V104a8,8,0,0,1,8-8h48V56a8,8,0,0,1,8-8h56A8,8,0,0,1,248,56Z"/>',
    target: '<path d="M176,128a48,48,0,1,1-48-48A48,48,0,0,1,176,128Z" opacity="0.2"/><path d="M221.87,83.16A104.1,104.1,0,1,1,195.67,49l22.67-22.68a8,8,0,0,1,11.32,11.32l-96,96a8,8,0,0,1-11.32-11.32l27.72-27.72a40,40,0,1,0,17.87,31.09,8,8,0,1,1,16-.9,56,56,0,1,1-22.38-41.65L184.3,60.39a87.88,87.88,0,1,0,23.13,29.67,8,8,0,0,1,14.44-6.9Z"/>',
    daily: '<path d="M216,48V88H40V48a8,8,0,0,1,8-8H208A8,8,0,0,1,216,48Z" opacity="0.2"/><path d="M208,32H184V24a8,8,0,0,0-16,0v8H88V24a8,8,0,0,0-16,0v8H48A16,16,0,0,0,32,48V208a16,16,0,0,0,16,16H208a16,16,0,0,0,16-16V48A16,16,0,0,0,208,32ZM72,48v8a8,8,0,0,0,16,0V48h80v8a8,8,0,0,0,16,0V48h24V80H48V48ZM208,208H48V96H208V208Zm-38.34-85.66a8,8,0,0,1,0,11.32l-48,48a8,8,0,0,1-11.32,0l-24-24a8,8,0,0,1,11.32-11.32L116,164.69l42.34-42.35A8,8,0,0,1,169.66,122.34Z"/>',
    dd: '<path d="M216,56v56c0,96-88,120-88,120S40,208,40,112V56a8,8,0,0,1,8-8H208A8,8,0,0,1,216,56Z" opacity="0.2"/><path d="M208,40H48A16,16,0,0,0,32,56v56c0,52.72,25.52,84.67,46.93,102.19,23.06,18.86,46,25.26,47,25.53a8,8,0,0,0,4.2,0c1-.27,23.91-6.67,47-25.53C198.48,196.67,224,164.72,224,112V56A16,16,0,0,0,208,40Zm0,72c0,37.07-13.66,67.16-40.6,89.42A129.3,129.3,0,0,1,128,223.62a128.25,128.25,0,0,1-38.92-21.81C61.82,179.51,48,149.3,48,112l0-56,160,0ZM82.34,141.66a8,8,0,0,1,11.32-11.32L112,148.69l50.34-50.35a8,8,0,0,1,11.32,11.32l-56,56a8,8,0,0,1-11.32,0Z"/>',
    split: '<path d="M95.8,56.2a28,28,0,1,1-39.6,0A28,28,0,0,1,95.8,56.2Zm104,104a28,28,0,1,0,0,39.6A28,28,0,0,0,199.8,160.2Z" opacity="0.2"/><path d="M205.66,61.64l-144,144a8,8,0,0,1-11.32-11.32l144-144a8,8,0,0,1,11.32,11.31ZM50.54,101.44a36,36,0,0,1,50.92-50.91h0a36,36,0,0,1-50.92,50.91ZM56,76A20,20,0,1,0,90.14,61.84h0A20,20,0,0,0,56,76ZM216,180a36,36,0,1,1-10.54-25.46h0A35.76,35.76,0,0,1,216,180Zm-16,0a20,20,0,1,0-5.86,14.14A19.87,19.87,0,0,0,200,180Z"/>'
  };
  function ico(n) {
    return '<svg class="ci" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false">' + (I[n] || '') + '</svg>';
  }
  function instant(p) { return !!p && p.steps === 0; }
  window.PTFChal = {
    ico: ico,
    /* card classes: finish + metal + position inside the tier */
    cls: function (p, tier, i) {
      return ' t-' + (instant(p) ? 'instant' : '2step') + ' tier-' + tier + ' k' + Math.min(i || 0, 2);
    },
    /* type chip under the price, so 2-Step and Instant differ before anyone reads the rules */
    chip: function (p) {
      return instant(p)
        ? '<span class="chal-type">' + ico('bolt') + 'Instant funding</span>'
        : '<span class="chal-type">' + ico('steps') + '2-phase evaluation</span>';
    },
    /* spec row with icons; the split comes from the caller (Split Boost lives in its state) */
    specs: function (p, split) {
      var tgt = instant(p) ? 'None' : p.profit_target_p1 + '/' + p.profit_target_p2 + '%';
      var row = function (ic, l, v) { return '<li>' + ico(ic) + '<small>' + l + '</small><b>' + v + '</b></li>'; };
      return '<ul class="chal-specs">' + row('target', 'Target', tgt) + row('daily', 'Daily', p.max_daily_loss_pct + '%')
        + row('dd', 'Max DD', p.max_overall_loss_pct + '%') + row('split', 'Split', split + '%') + '</ul>';
    }
  };
})();
