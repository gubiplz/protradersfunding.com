/* Rozmowa w bilecie jak w komunikatorze — wspólna dla panelu admina i portalu.
 *
 * Dawniej każda wiadomość była prostokątną kartką z nagłówkiem wersalikami
 * („YOU · SEP 24, 12:25"), a odpowiedź pisało się w zwykłym polu formularza.
 * Teraz jak iMessage / WhatsApp: moje dymki po prawej w kolorze akcentu,
 * rozmówcy po lewej na szarym, kolejne wiadomości jednej osoby zgrupowane
 * (ogonek tylko przy ostatniej), godzina w rogu dymka, separator dnia, linki
 * klikalne; pasek pisania to rosnące pole i okrągły przycisk wysyłania.
 *
 * chatHtml(thread, {me, them, tz})
 *   thread — [{author, body, ts}], me — autor „moich" dymków ('admin'|'trader'),
 *   them — podpis rozmówcy nad pierwszym dymkiem grupy, tz — strefa (IANA),
 *   names — opcjonalnie podpis per autor ({ai: 'Assistant', admin: 'Support'}),
 *   ważniejszy niż `them`; autor `ai_note` dostaje dymek notatki wewnętrznej.
 * chatCompose({id, send, placeholder}) — pasek pisania; `send` to kod onclick.
 * Enter wysyła na komputerze (Shift+Enter = nowa linia), na telefonie Enter
 * to nowa linia — jak w komunikatorach.
 */
/* Ikona dymka pomocy (trader i panel admina): Phosphor Icons v2 „chat-circle-dots"
   duotone, MIT, (c) Phosphor Icons, https://github.com/phosphor-icons/core */
window.HD_CHAT_ICO = '<svg viewBox="0 0 256 256" fill="currentColor"><path d="M224,128A96,96,0,0,1,79.93,211.11h0L42.54,223.58a8,8,0,0,1-10.12-10.12l12.47-37.39h0A96,96,0,1,1,224,128Z" opacity="0.2"/><path d="M128,24A104,104,0,0,0,36.18,176.88L24.83,210.93a16,16,0,0,0,20.24,20.24l34.05-11.35A104,104,0,1,0,128,24Zm0,192a87.87,87.87,0,0,1-44.06-11.81,8,8,0,0,0-4-1.08,7.85,7.85,0,0,0-2.53.42L40,216,52.47,178.6a8,8,0,0,0-.66-6.54A88,88,0,1,1,128,216Zm12-88a12,12,0,1,1-12-12A12,12,0,0,1,140,128Zm-44,0a12,12,0,1,1-12-12A12,12,0,0,1,96,128Zm88,0a12,12,0,1,1-12-12A12,12,0,0,1,184,128Z"/></svg>';
(function () {
  'use strict';
  var GRUPA_MS = 5 * 60 * 1000;
  var esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  // Baza zapisuje nagie UTC (bez strefy) — bez „Z" przeglądarka wzięłaby je za czas lokalny.
  var utc = function (iso) {
    var s = String(iso || '').replace(' ', 'T');
    return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + 'Z');
  };
  // Na tekście już escapowanym: & w adresie jest &amp;, co w atrybucie href jest poprawne.
  var linki = function (t) {
    return t.replace(/(https?:\/\/[^\s<]+[^\s<.,;:!?)\]'"])/g,
      '<a href="$1" target="_blank" rel="noopener">$1</a>');
  };
  var klucz = function (d, tz) { return d.toLocaleDateString('en-CA', tz); };

  function dzien(d, tz) {
    var k = klucz(d, tz), teraz = new Date();
    if (k === klucz(teraz, tz)) return 'Today';
    if (k === klucz(new Date(teraz.getTime() - 864e5), tz)) return 'Yesterday';
    var o = { month: 'short', day: 'numeric' };
    if (d.getFullYear() !== teraz.getFullYear()) o.year = 'numeric';
    return d.toLocaleDateString('en-US', Object.assign(o, tz));
  }

  var TICK1 = '<svg viewBox="0 0 16 12" aria-hidden="true"><path d="M1.5 6.5l3.2 3.2L11 2.5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  var TICK2 = '<svg viewBox="0 0 18 12" aria-hidden="true"><path d="M1 6.5l3.2 3.2L10.5 2.5M7.5 9.2l.5.5L14.5 2.5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  // Trzy skaczące kropki „pisze…" — ten sam dymek u tradera i w panelu.
  window.chatTyping = function (kto) {
    return '<div class="chat-row them first last chat-typing" aria-live="polite">'
      + (kto ? '<div class="chat-who">' + esc(kto) + '</div>' : '')
      + '<div class="bub" aria-label="' + esc((kto || 'Someone') + ' is typing') + '"><i></i><i></i><i></i></div></div>';
  };

  window.chatHtml = function (thread, o) {
    o = o || {};
    var tz = o.tz ? { timeZone: o.tz } : {};
    var out = [], dzienPoprz = null;
    // Ostatnia MOJA wiadomość dostaje ✓ (wysłana) albo ✓✓ Seen (druga strona otworzyła rozmowę po niej).
    var mojaOst = -1;
    (thread || []).forEach(function (m, i) { if (m.author === o.me) mojaOst = i; });
    (thread || []).forEach(function (m, i) {
      var d = utc(m.ts), k = klucz(d, tz);
      if (k !== dzienPoprz) {
        out.push('<div class="chat-day"><span>' + dzien(d, tz) + '</span></div>');
        dzienPoprz = k;
      }
      var prev = thread[i - 1], next = thread[i + 1];
      var ciagDalej = function (a, b) {
        return a && b && a.author === b.author && klucz(utc(a.ts), tz) === klucz(utc(b.ts), tz)
          && Math.abs(utc(b.ts) - utc(a.ts)) < GRUPA_MS;
      };
      var pierwsza = !ciagDalej(prev, m), ostatnia = !ciagDalej(m, next);
      var moja = m.author === o.me;
      var godz = d.toLocaleTimeString('en-GB', Object.assign({ hour: '2-digit', minute: '2-digit' }, tz));
      var kto = (o.names && o.names[m.author]) || o.them;
      // Nowa od poprzedniego rysowania = wjeżdża (o.newFrom: id ostatniej już pokazanej).
      var nowa = o.newFrom != null && m.id != null && m.id > o.newFrom;
      var seen = moja && i === mojaOst && o.seenId != null && m.id != null
        ? (m.id <= o.seenId ? '<span class="bub-ok seen" title="Seen">' + TICK2 + '</span>'
          : '<span class="bub-ok" title="Sent">' + TICK1 + '</span>') : '';
      out.push('<div class="chat-row ' + (moja ? 'me' : 'them') + (pierwsza ? ' first' : '')
        + (ostatnia ? ' last' : '') + (nowa ? ' pop' : '') + ' by-' + esc(m.author) + '">'
        + (!moja && pierwsza && kto ? '<div class="chat-who">' + esc(kto) + '</div>' : '')
        // .bub-sp rezerwuje w ostatniej linii miejsce na godzinę (sztuczka WhatsAppa),
        // żeby tekst nigdy nie wszedł pod nią
        + '<div class="bub">' + linki(esc(m.body)) + '<span class="bub-sp' + (seen ? ' w' : '') + '"></span>'
        + '<span class="bub-t">' + godz + seen + '</span></div></div>');
    });
    if (o.typing) out.push(window.chatTyping(o.typing === true ? '' : o.typing));
    return '<div class="chat">' + out.join('') + '</div>';
  };

  window.chatCompose = function (o) {
    return '<div class="chat-compose">'
      + '<textarea id="' + esc(o.id) + '" class="chat-inp" rows="1" enterkeyhint="send" placeholder="'
      + esc(o.placeholder || 'Message') + '"></textarea>'
      + '<button type="button" class="chat-send" aria-label="Send" disabled onclick="' + esc(o.send) + '">'
      + '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"'
      + ' stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button></div>';
  };

  function rosnij(t) {
    // Rosnące pole zabiera miejsce rozmowie nad nim: gdy czytający był na dole,
    // zostaje na dole (inaczej ostatnie wiadomości wjeżdżały pod pasek pisania).
    var body = t.closest('.hd-panel') && t.closest('.hd-panel').querySelector('.hd-body');
    var naDole = body && body.scrollHeight - body.scrollTop - body.clientHeight < 80;
    // border-box: wysokość = treść z paddingiem (scrollHeight) + ramki; przewijanie dopiero przy limicie.
    t.style.height = 'auto';
    var ramka = t.offsetHeight - t.clientHeight, cala = t.scrollHeight + ramka;
    t.style.height = Math.min(cala, 140) + 'px';
    t.style.overflowY = cala > 140 ? 'auto' : 'hidden';
    if (naDole) body.scrollTop = body.scrollHeight;
    // Przycisk szukamy w całym pasku pisania: pole może siedzieć w otoczce (beam w helpdesku).
    var komp = t.closest('.chat-compose') || t.parentElement;
    var b = komp && komp.querySelector('.chat-send');
    if (b) b.disabled = !t.value.trim();
  }
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (t && t.classList && t.classList.contains('chat-inp')) rosnij(t);
  });
  document.addEventListener('keydown', function (e) {
    var t = e.target;
    if (!t || !t.classList || !t.classList.contains('chat-inp')) return;
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    if (!matchMedia('(hover: hover) and (pointer: fine)').matches) return;   // telefon: nowa linia
    e.preventDefault();
    var b = (t.closest('.chat-compose') || t.parentElement).querySelector('.chat-send');
    if (b && !b.disabled) b.click();
  });
})();
