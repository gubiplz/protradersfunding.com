"""Czat pomocy w portalu: asystent AI na FAQ, a gdy nie pomoże — człowiek.

Rozmowa to zwykły `SupportTicket` ze statusem `bot`: admin go nie widzi, dopóki
asystent nie przekaże sprawy (status `open`, powiadomienie jak przy nowym
bilecie). Od tej chwili odpowiada człowiek, a asystent milknie w tej rozmowie.

Granica jest w KODZIE, nie tylko w prompcie:
- asystent nie widzi danych konta (wyników, sald, statusu) ani wypłat — zna
  tylko FAQ bez pytań o pieniądze i zasady planów z katalogu;
- wiadomość o pieniądzach, wyniku konta, reklamacji albo z prośbą o człowieka
  idzie do admina od razu, cokolwiek odpowie model (`_TYLKO_CZLOWIEK`);
- błąd, brak klucza albo niepoprawna odpowiedź modelu = przekazanie do admina,
  nigdy cisza.

Model: oficjalne SDK `anthropic` z kluczem (`ANTHROPIC_API_KEY`). Lokalnie bez
klucza można włączyć `HELPDESK_LOCAL_CLI=1` — wtedy idzie przez `claude -p`
(tylko podgląd na własnej maszynie, nigdy na Vercelu).
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("helpdesk")

MODEL = os.getenv("HELPDESK_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("HELPDESK_EFFORT", "low")   # czat: niski wysiłek wystarcza, szybciej
TIMEOUT_S = float(os.getenv("HELPDESK_TIMEOUT_S", "60"))

KATEGORIE = ["how_to", "platform", "rules", "kyc", "account_result", "payout",
             "billing", "complaint", "other"]
# Te kategorie zawsze idą do człowieka: asystent nie zna danych konta ani wypłat.
# „billing" nie jest tu z rozmysłem: model wrzucał do niego pytania o cenę planu
# („and the instant one?"), a problemy z płatnością łapie twarda bramka niżej
# („charged", „billed") albo model sam daje needs_human.
KATEGORIE_CZLOWIEKA = {"account_result", "payout", "complaint"}

# Twarda bramka na treść wiadomości klienta — niezależna od modelu.
# Pieniądze, skargi i prośba o człowieka: zawsze do zespołu.
_TYLKO_CZLOWIEK = re.compile(
    r"\b(payout|withdraw\w*|refund\w*|chargeback|money back|reimburs\w*|"
    r"fee back|fee credit\w*|fee return\w*|"      # kredyt opłaty zależy od planu i daty zakupu
    r"charged|overcharged|double charge\w*|billed twice|charged twice|"
    r"scam\w*|fraud\w*|lawyer|legal action|police|dispute|"
    r"rigged|manipulat\w*|human|real person|agent|manager|admin)\b",
    re.I)
# Wynik konta („failed", „closed", „breach"…) idzie do człowieka tylko wtedy, gdy mowa
# o konkretnym koncie. Samo słowo łapało też pytania o zasady: „What if I fail — can I
# try again?" albo „Is the market closed on weekends?" — te zostają u asystenta.
_WYNIK = re.compile(r"\b(breach\w*|fail\w*|terminat\w*|suspend\w*|lost|closed|blocked|blown|disabled|banned)\b", re.I)
_WYNIK_PRZESZLY = re.compile(r"\b(failed|breached|lost|closed|terminated|blocked|blown|disabled|banned|suspended)\b",
                             re.I)
_CZYJES = re.compile(r"\b(i|i'm|i've|we|my|me|mine|our|account|accounts|challenge|login)\b", re.I)
_MOJE = re.compile(r"\b(my|mine|our|why)\b", re.I)
_HIPOTEZA = re.compile(r"^\W*(what if|what happens (if|when)|what would happen|if i|if my)\b", re.I)

SCHEMAT = {
    "type": "object",
    "properties": {
        "reply": {"type": "string",
                  "description": "Message shown to the trader, plain text, English."},
        "resolution": {"type": "string", "enum": ["answered", "needs_human"]},
        "category": {"type": "string", "enum": KATEGORIE},
        "subject": {"type": "string",
                    "description": "Short ticket subject for the support team (max 80 chars)."},
        "summary": {"type": "string",
                    "description": "1-3 short lines for the support team when needs_human: "
                                   "'Issue: … / Tried: … / Needs: …'. Empty when answered."},
    },
    "required": ["reply", "resolution", "category", "subject", "summary"],
    "additionalProperties": False,
}

# Pytania z FAQ, których asystent NIE dostaje: dotyczą pieniędzy (wypłaty,
# zwrot opłaty, skalowanie po zysku). Takie sprawy rozstrzyga człowiek.
_FAQ_POMIN = re.compile(r"payout|fee back|fee credited|refund|scaling", re.I)
# Zdania o wypłatach/zwrotach wycinane z pozostałych odpowiedzi.
_ZDANIE_O_PIENIADZACH = re.compile(r"[^.]*\b(payout|refund\w*|reward\w*)\b[^.]*\.\s*", re.I)


def ceny_katalogowe(przelicz=lambda v: v) -> dict:
    """Kwoty, które faq.html i home.html biorą ze zmiennych `ceny.*`.

    Strona podaje `przelicz` = cena regionalna kraju z IP; asystent i centrum
    pomocy czytają plik bez requestu, więc dostają ceny katalogowe."""
    from . import catalog
    start = min((r for r in catalog._CATALOG if r[3] == 2), key=lambda r: r[4])
    f = lambda v: f"{przelicz(v):,.0f}"  # noqa: E731
    return {"weekend": f(catalog.WEEKEND_ADDON_USD), "ct": f(catalog.COPYTRADING_ADDON_USD),
            "sb": f(catalog.SPLIT_BOOST_ADDON_USD), "od_2step": f(catalog.ONDEMAND_PAYOUT_2STEP_USD),
            "od_instant": f(catalog.ONDEMAND_PAYOUT_INSTANT_USD), "start": f(start[4]),
            "start_size": f"${start[2]:,.0f}"}


def _tekst(fragment: str, kontekst: dict) -> str:
    # `[\w.]+`: regulamin ma też `{{ legal.server_utc }}` — klucz z kropką w kontekście.
    ceny = {f"ceny.{k}": v for k, v in ceny_katalogowe().items()}
    fragment = re.sub(r"\{\{\s*([\w.]+)\s*\}\}",
                      lambda m: str(kontekst.get(m.group(1), ceny.get(m.group(1), ""))), fragment)
    fragment = re.sub(r"\{%.*?%\}", "", fragment, flags=re.S)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return re.sub(r"\s+", " ", html.unescape(fragment)).strip()


def faq_wpisy(sciezka: Path, kontekst: dict) -> list[tuple[str, str]]:
    """Pary (pytanie, odpowiedź) z faq.html — ta sama treść, którą widzą klienci,
    bez pytań o pieniądze i bez zdań o wypłatach w pozostałych odpowiedziach."""
    src = sciezka.read_text(encoding="utf-8")
    wpisy = []
    for q, a in re.findall(r"<summary>(.*?)</summary>\s*<div class=\"a\">(.*?)</div>", src, re.S):
        pytanie, odpowiedz = _tekst(q, kontekst), _tekst(a, kontekst)
        if _FAQ_POMIN.search(pytanie):
            continue
        odpowiedz = re.sub(r"\s+", " ", _ZDANIE_O_PIENIADZACH.sub(" ", odpowiedz)).strip()
        if odpowiedz:
            wpisy.append((pytanie, odpowiedz))
    return wpisy


# Sekcje regulaminu, które asystent może cytować: środowisko symulacji, kto może
# dołączyć, zasady challenge'u, zakazane praktyki, konta zarządzane. Sekcje
# o nagrodach/opłatach/zwrotach i zamykaniu kont celowo pominięte — to sprawy zespołu.
_SEKCJE_REGULAMINU = {2, 3, 4, 6, 7}
_REGULA_O_PIENIADZACH = re.compile(r"\b(payout|reward|refund|withdraw|chargeback)", re.I)


@lru_cache(maxsize=4)
def regulamin(terms_path: str, site_name: str, support_email: str, server_utc: str = "UTC+2") -> tuple:
    """Krótkie fragmenty Terms (punkt listy albo akapit) do cytowania słowo w słowo:
    ((etykieta „Terms §6", tekst), …). Bez fragmentów o pieniądzach."""
    p = Path(terms_path)
    if not p.exists():
        return ()
    kontekst = {"site_name": site_name, "support_email": support_email, "legal.server_utc": server_utc}
    out = []
    for m in re.finditer(r"<h2>\s*(\d+)\.\s*(.*?)</h2>(.*?)(?=<h2>|\{% endblock|\Z)", p.read_text(encoding="utf-8"),
                         re.S):
        nr = int(m.group(1))
        if nr not in _SEKCJE_REGULAMINU:
            continue
        etykieta = f"Terms §{nr} ({_tekst(m.group(2), kontekst)})"
        for frag in re.findall(r"<li>(.*?)</li>|<p>(.*?)</p>", m.group(3), re.S):
            tekst = _tekst(frag[0] or frag[1], kontekst)
            if len(tekst) < 30 or _REGULA_O_PIENIADZACH.search(tekst):
                continue
            out.append((etykieta, tekst))
    return tuple(out)


@dataclass(frozen=True)
class Fakty:
    """Liczby i zasady wzięte z KODU (katalog planów, catalog.py), nie z FAQ.
    FAQ bywa nieaktualne — asystent mówi to, co faktycznie egzekwuje platforma."""
    dni_2step: int
    dni_instant: int
    dzienna: float
    max_2step: float
    max_instant: float
    drawdown: str
    loty_min: float
    loty_max: float
    rozmiar_min: float
    rozmiar_max: float
    weekend_usd: float


def fakty(produkty) -> Fakty | None:
    """None, gdy katalog jest pusty — wtedy poprawki faktami są pomijane."""
    from . import catalog
    akt = [p for p in produkty if p.active] or list(produkty)
    if not akt:
        return None
    dwa = [p for p in akt if p.steps >= 2] or akt
    inst = [p for p in akt if p.steps <= 1] or akt
    najm, najw = min(akt, key=lambda p: p.account_size), max(akt, key=lambda p: p.account_size)
    return Fakty(
        dni_2step=max(p.min_trading_days for p in dwa), dni_instant=max(p.min_trading_days for p in inst),
        dzienna=max(p.max_daily_loss_pct for p in akt),
        max_2step=max(p.max_overall_loss_pct for p in dwa), max_instant=max(p.max_overall_loss_pct for p in inst),
        drawdown="static" if all(p.drawdown_type == "static" for p in akt) else "static or trailing",
        loty_min=najm.max_lots, loty_max=najw.max_lots, rozmiar_min=najm.account_size, rozmiar_max=najw.account_size,
        weekend_usd=catalog.WEEKEND_ADDON_USD)


def _k(v: float) -> str:
    return f"${v / 1e6:g}M" if v >= 1e6 else f"${v / 1e3:g}K"


# Odpowiedzi FAQ niezgodne z kodem — nadpisane wersją zgodną z tym, co platforma
# egzekwuje (rules.py, katalog planów). Klucz: początek pytania z faq.html.
POPRAWKI = {
    "what counts as a trading day": lambda f: (
        "A trading day is a calendar day (server time) on which your account has at least one open position, "
        "including one opened or closed that day. "
        f"Minimum trading days: {f.dni_2step} per phase on 2-Step plans, and again {f.dni_2step} on the funded "
        f"account; {f.dni_instant} on an Instant Funding account, which is funded from day one."),
    "is news trading allowed": lambda f: (
        "Yes. There are no news blackouts and no weekend-flat requirement. EAs and other automated trading "
        "are allowed only on accounts bought with the EA Allowed add-on. The only other strategy bans concern "
        "abuse of the simulation, listed in Section 6 of the Terms. "
        f"The rules that apply are the loss limits ({f.dzienna:g}% daily; {f.max_2step:g}% maximum on 2-Step and "
        f"{f.max_instant:g}% on Instant Funding, {f.drawdown}), the profit targets, the minimum trading days and a "
        f"maximum open volume that depends on the account size (from {f.loty_min:g} lots on {_k(f.rozmiar_min)} to "
        f"{f.loty_max:g} lots on {_k(f.rozmiar_max)}). Everything except crypto is closed on Saturday and Sunday; "
        f"crypto trades on weekends only with the Weekend Trading add-on (${f.weekend_usd:,.0f})."),
    "what happens when i break a rule": lambda f: (
        "If your equity crosses the daily or maximum loss limit, or your open volume goes above your plan's lot "
        "limit, the risk engine fails the account and closes open positions. The breach reason is shown in your "
        "account dashboard. For a question about a specific account, our support team can help."),
}


def popraw_wiedze(wpisy: list[tuple[str, str]], f: Fakty | None) -> list[tuple[str, str]]:
    if f is None:
        return list(wpisy)
    out = []
    for q, a in wpisy:
        klucz = next((k for k in POPRAWKI if q.lower().startswith(k)), None)
        out.append((q, POPRAWKI[klucz](f) if klucz else a))
    return out


_DOZWOLONE = re.compile(r"</?(b|strong|em|i|br)\s*/?>", re.I)
_LINK = re.compile(r"<a\s+[^>]*href=\"([^\"]*)\"[^>]*>(.*?)</a>", re.I | re.S)


def _tresc_artykulu(fragment: str, kontekst: dict) -> str:
    """HTML odpowiedzi z faq.html do okienka pomocy: zmienne szablonu podstawione,
    zostają tylko pogrubienia, przełamania i linki (względne, https, mailto)."""
    ceny = {f"ceny.{k}": v for k, v in ceny_katalogowe().items()}
    fragment = re.sub(r"\{\{\s*([\w.]+)\s*\}\}",
                      lambda m: html.escape(str(kontekst.get(m.group(1), ceny.get(m.group(1), "")))), fragment)
    fragment = re.sub(r"\{%.*?%\}", "", fragment, flags=re.S)
    linki: list[str] = []

    def _link(m):
        href, tekst = m.group(1), re.sub(r"<[^>]+>", "", m.group(2))
        if not re.match(r"^(/|https://|mailto:)", href):
            return tekst
        cel = ' target="_blank" rel="noopener"' if href.startswith("https://") else ""
        linki.append(f'<a href="{html.escape(href, quote=True)}"{cel}>{tekst}</a>')
        return f"\x00{len(linki) - 1}\x00"

    fragment = _LINK.sub(_link, fragment)
    fragment = _DOZWOLONE.sub(lambda m: "\x01" + m.group(0).lower().replace(" ", "") + "\x01", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    fragment = re.sub(r"\x01(.*?)\x01", r"\1", fragment)
    fragment = re.sub(r"\x00(\d+)\x00", lambda m: linki[int(m.group(1))], fragment)
    return re.sub(r"\s+", " ", fragment).strip()


def _slug(tekst: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", tekst.lower()).strip("-")[:60]


def link_wpisu(pytanie: str) -> str:
    """Pełny adres artykułu: wpis przewodnika po portalu → ekran portalu, wpis FAQ →
    kotwica pytania na /faq (`q-<slug>` nadaje site.js tym samym algorytmem).
    Adres bezwzględny, bo okienko czatu zamienia na linki tylko http(s)://."""
    sciezka = PORTAL_LINKI.get(pytanie) or "/faq#q-" + _slug(pytanie)
    return _URL + sciezka


@lru_cache(maxsize=4)
def artykuly(faq_path: str, site_name: str, support_email: str, f: Fakty | None) -> tuple[dict, ...]:
    """Artykuły centrum pomocy = WSZYSTKIE pytania ze strony /faq, w kolejności
    i kategoriach strony. To treść publiczna, więc bez filtra tematów pieniędzy,
    którego używa asystent. Odpowiedzi niezgodne z kodem (POPRAWKI) dostają
    wersję z liczbami z katalogu planów — ta sama prawda, którą mówi asystent."""
    src = Path(faq_path).read_text(encoding="utf-8")
    kontekst = {"site_name": site_name, "support_email": support_email}
    kategoria, out = "", []
    for m in re.finditer(r"<div class=\"faq-cat\">(.*?)</div>|<summary>(.*?)</summary>\s*<div class=\"a\">(.*?)</div>",
                         src, re.S):
        if m.group(1) is not None:
            kategoria = _tekst(m.group(1), kontekst)
            continue
        tytul = _tekst(m.group(2), kontekst)
        klucz = next((k for k in POPRAWKI if tytul.lower().startswith(k)), None)
        tresc = html.escape(POPRAWKI[klucz](f)) if (klucz and f is not None) else _tresc_artykulu(m.group(3), kontekst)
        out.append({"id": _slug(tytul), "title": tytul, "category": kategoria, "body": tresc})
    return tuple(out)


def zasady_planow(produkty) -> str:
    """Aktywne plany z katalogu (wiersze `Product`). Podział zysku celowo pominięty:
    to obietnica wypłaty, a o wypłatach rozmawia człowiek."""
    wiersze = []
    for p in sorted(produkty, key=lambda p: (p.steps, p.account_size)):
        if not p.active:
            continue
        cel = (f"profit target {p.profit_target_p1:g}% phase 1 / {p.profit_target_p2:g}% phase 2" if p.steps >= 2
               else "no profit target (funded from day one)" if p.steps == 0
               else f"profit target {p.profit_target_p1:g}%")
        wiersze.append(
            f"- {p.label}: account size ${p.account_size:,.0f}, one-time fee ${p.price_usd:,.0f}, "
            f"{cel}, max daily loss {p.max_daily_loss_pct:g}%, max overall loss "
            f"{p.max_overall_loss_pct:g}% ({p.drawdown_type}), min trading days {p.min_trading_days}, "
            f"max open volume {p.max_lots:g} lots")
    return "\n".join(wiersze)


def _zasady_rozmowy(site_name: str, support_email: str) -> str:
    """Rdzeń promptu — wspólny dla pełnego (Claude) i kompaktowego (darmowe API).
    Zwięzły celowo: Groq na darmowym planie ma ~8K tokenów na minutę."""
    return f"""You are the support assistant in the {site_name} trader portal (prop trading challenges on \
simulated accounts). You chat with logged-in traders. You are an AI: say so plainly if asked, never pretend to \
be on the team, and don't announce it otherwise.

How to answer:
1. Work out the real problem behind the message. If it is too vague to act on, ask ONE short question that gets \
the missing detail; otherwise answer straight away.
2. Lead with the answer or the fix, then concrete steps (a short numbered list when there are 2+ steps). Name \
the exact place: menu item, button, page.
3. Point to the right place: end with the one most relevant link from the knowledge (every entry has one), \
written as the full URL.
4. When a rule decides the answer, quote it word for word, short, in curly quotes, with its source, e.g. \
Per our Terms (§6): “…”. Quote only text that appears in the knowledge or rules below.
5. Use the numbers from Plan facts / Plans; they override any other number in the knowledge.
6. Sound like a sharp, friendly human agent: 2-6 sentences or a short list, plain text, no headings, no filler \
("Great question", "I hope this helps", "As an AI"), don't restate the question, vary your wording, and build on \
earlier answers instead of repeating them.

Hand over to the support team (resolution "needs_human") only when:
- it is about a specific account's results, balance, status, breach or closure, or about payouts, withdrawals, \
refunds, charges or any money owed: you cannot see accounts and must not guess;
- it is a complaint, dispute or legal threat, or the trader asks for a person;
- only staff can fix it (a bug, a missing or wrong account, wrong data) or the trader says your answer did not \
help, and you already know what happened, which account login, and the exact error.
For a vague problem ("help", "it doesn't work") ask once for those details before handing over. Never hand over \
greetings, thanks, tests or questions the knowledge answers. If the knowledge does not cover a general \
question, say so in one line, point to the closest article and offer the team.
When you hand over: tell the trader in 1-2 sentences that the support team has it and will reply in this chat. \
No time frames ("within 24h", "shortly", "in minutes") and no promised outcome. The summary is 1-3 short lines \
for the team: "Issue: … / Tried: … / Needs: …".

Never invent rules, numbers, prices, dates or policies. Never promise payouts, refunds, approvals or time \
frames. Every account is a demo account with simulated capital, never "live" or "real money". English only. \
Support email: {support_email}."""


def _wpis_promptu(q: str, a: str) -> str:
    return f"Q: {q}\nA: {a}\nLink: {link_wpisu(q)}"


@lru_cache(maxsize=4)
def prompt_systemowy(site_name: str, support_email: str, faq_path: str, plany: str, f: Fakty) -> str:
    """Stały prompt (cache'owany po stronie API): rola, granice, FAQ (poprawione
    faktami z kodu) z linkami, przewodnik po portalu, zasady planów i cytowalne
    fragmenty Terms. Zero danych zmiennych (daty, imiona) — każda zmiana bajtu psuje cache."""
    wpisy = popraw_wiedze(faq_wpisy(Path(faq_path), {"site_name": site_name, "support_email": support_email}), f)
    faq = "\n\n".join(_wpis_promptu(q, a) for q, a in wpisy + PORTAL)
    reguly = "\n".join(f"- {e}: {t}" for e, t in
                       regulamin(str(Path(faq_path).parent / "legal" / "terms.html"), site_name, support_email))
    return f"""{_zasady_rozmowy(site_name, support_email)}

<knowledge source="FAQ">
{faq}
</knowledge>

<rules source="Terms of Service" link="{_URL}/terms">
{reguly}
</rules>

<knowledge source="Plans" link="{_URL}/objectives">
{plany}
</knowledge>"""


def _historia_dla_modelu(thread: list[dict]) -> list[dict]:
    """Wiadomości tradera i asystenta jako tura user/assistant (bez notatek i admina)."""
    msgs = []
    for m in thread:
        rola = {"trader": "user", "ai": "assistant"}.get(m["author"])
        if rola:
            msgs.append({"role": rola, "content": m["body"]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def _przez_sdk(system: str, msgs: list[dict]) -> dict:
    import anthropic   # leniwie: bez klucza moduł nie jest potrzebny

    client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=1)
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMAT}},
        messages=msgs,
    )
    if resp.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"model stopped: {resp.stop_reason}")
    return json.loads(next(b.text for b in resp.content if b.type == "text"))


def _przez_cli(system: str, msgs: list[dict]) -> dict:
    """Podgląd lokalny bez klucza: `claude -p` bez narzędzi, w katalogu tymczasowym
    (inaczej czyta CLAUDE.md projektu i zachowuje się jak asystent kodowania)."""
    zapis = "\n\n".join(("Trader: " if m["role"] == "user" else "Assistant: ") + m["content"] for m in msgs)
    prompt = ("Conversation so far (the last message is the trader's newest one):\n\n" + zapis +
              "\n\nWrite the assistant's next turn.")
    out = subprocess.run(
        ["claude", "-p", "--model", MODEL, "--system-prompt", system, "--tools", "",
         "--no-session-persistence", "--output-format", "json",
         "--json-schema", json.dumps(SCHEMAT), prompt],
        cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=TIMEOUT_S + 60)
    if out.returncode != 0:
        raise RuntimeError(f"claude -p exited {out.returncode}: {out.stderr[-300:]}")
    koperta = json.loads(out.stdout)
    wynik = koperta.get("structured_output")
    if wynik is None:
        wynik = json.loads(koperta.get("result") or "")
    return wynik


_FORMAT_JSON = (
    "\n\nAnswer ONLY with one JSON object, no other text, with exactly these keys: "
    '"reply" (your message to the trader, plain text, may contain line breaks), '
    '"resolution" ("answered" or "needs_human"), '
    f'"category" (one of: {", ".join(KATEGORIE)}; plan prices, fees and rules are "rules", '
    '"billing" only for a problem with the trader\'s own payment), '
    '"subject" (short title of the conversation, max 80 characters), '
    '"summary" (when needs_human: 1-3 short lines for the team, "Issue: … / Tried: … / Needs: …"; '
    'otherwise empty).')


def _json_z_tekstu(tekst: str) -> dict:
    """JSON z odpowiedzi modelu — także owinięty w ```json … ``` albo z dopiskiem."""
    t = (tekst or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _przez_openai(system: str, msgs: list[dict]) -> dict:
    """Dowolne API w formacie OpenAI (/v1/chat/completions): lokalna Ollama (Llama,
    za darmo, bez klucza), Groq, Gemini (endpoint OpenAI), OpenRouter, OpenAI.
    Konfiguracja: HELPDESK_LLM_URL (np. http://127.0.0.1:11434/v1),
    HELPDESK_LLM_MODEL (np. llama3.1:8b), opcjonalnie HELPDESK_LLM_KEY."""
    import httpx

    url = os.environ["HELPDESK_LLM_URL"].rstrip("/") + "/chat/completions"
    naglowki = {"Content-Type": "application/json"}
    if os.getenv("HELPDESK_LLM_KEY"):
        naglowki["Authorization"] = "Bearer " + os.environ["HELPDESK_LLM_KEY"]
    r = httpx.post(url, headers=naglowki, timeout=TIMEOUT_S, json={
        "model": os.getenv("HELPDESK_LLM_MODEL", "llama3.1:8b"),
        "messages": [{"role": "system", "content": system + _FORMAT_JSON}] + msgs,
        "temperature": 0.3,   # odrobina zmienności: te same pytania nie dostają co do słowa tej samej formułki
        "max_tokens": 600,
        "response_format": {"type": "json_object"},
    })
    r.raise_for_status()
    return _json_z_tekstu(r.json()["choices"][0]["message"]["content"])


def dostawca() -> str | None:
    """Kto odpowiada, w tej kolejności: Claude przez API (klucz), dowolne API
    w formacie OpenAI (Ollama/Groq/Gemini/OpenRouter — HELPDESK_LLM_URL), lokalne
    CLI (tylko podgląd), a bez niczego — silnik FAQ. `HELPDESK_ENGINE=off`
    wyłącza asystenta (wszystko od razu do zespołu)."""
    if os.getenv("HELPDESK_ENGINE") == "off":
        return None
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return "sdk"
    url = os.getenv("HELPDESK_LLM_URL", "")
    # Chmura (Groq/Gemini/OpenRouter) wymaga klucza; lokalna Ollama — nie.
    if url and (os.getenv("HELPDESK_LLM_KEY") or re.match(r"https?://(127\.0\.0\.1|localhost)", url)):
        return "openai"
    if os.getenv("HELPDESK_LOCAL_CLI") == "1" and not os.getenv("VERCEL") and shutil.which("claude"):
        return "cli"
    return "faq"


# --------------------------------------------------------------------------- #
#  Silnik FAQ — asystent bez API: dopasowuje pytanie do bazy wiedzy PTF        #
# --------------------------------------------------------------------------- #
# Przewodnik po portalu: tylko to, co faktycznie jest w portalu (nazwy z menu
# i przycisków), bez obietnic wypłat.
PORTAL = [
    # Terms §2: dane „MT5" otwierają Built-in Terminal; aplikacje MetaTrader 5 tylko
    # na serwerze MT5 (np. z add-onem EA Allowed). Stara wersja kazała instalować MT5.
    ("How do I log in to MT5 and connect my account to MT5?",
     "Here's how to log in:\n"
     "1. In the portal open Challenges, click Dashboard on your account, then Credentials. Note the login, "
     "password and server.\n"
     "2. Open the Built-in Terminal at /trade and sign in with exactly those three. Nothing to install, it runs "
     "in the browser on desktop and mobile.\n"
     "3. The MetaTrader 5 apps work only if the server shown in Credentials is a MetaTrader 5 server (for "
     "example accounts with the EA Allowed add-on). There use File → Login to Trade Account, search the server "
     "name exactly as shown, then enter the login and password.\n"
     "If MT5 says \"invalid account\", the account is almost always on the Built-in Terminal server, so use /trade."),
    ("Where do I find my MT5 login, password and server credentials?",
     "Open Challenges, click Dashboard on your account and then Credentials. Your MT5 login, password "
     "and server are listed there. You also received them by email when the account was created."),
    ("How do I complete KYC identity verification?",
     "Here's how to complete KYC:\n"
     "1. Open KYC in the menu.\n"
     "2. Fill in your full name, date of birth, address and country.\n"
     "3. Choose the ID type (passport, national ID or driver's license), enter its number and upload the "
     "front (and the back if asked).\n"
     "4. Upload a proof of residence and submit. You'll get a notification once it's reviewed. You only need "
     "to do it once."),
    ("How do I change or reset my password?",
     "To change your password, open Settings in the menu and use Change Password. If you're logged out, click "
     "\"Forgot password?\" on the login screen and follow the link we email you."),
    ("How do I change my notification settings or email preferences?",
     "Open Settings in the menu and go to Notification Preferences."),
    ("Where are my invoices and payment history?",
     "Open Invoice in the menu. It lists your payment history, delivered accounts and invoices."),
    ("How do I buy or start a new challenge in the portal?",
     "Here's how to start a new challenge:\n"
     "1. Click + New challenge at the top right of the portal.\n"
     "2. Choose 2-Step Evaluation or Instant Funding and the account size.\n"
     "3. Add a coupon code if you have one and complete checkout.\n"
     "4. Your MT5 credentials are created automatically and appear under Credentials on the account."),
    ("What is the leaderboard?",
     "Leaderboard shows the top traders across the platform, ranked by profit and by discipline."),
    ("What is the trading journal?",
     "Journal in the menu is your private space for trading notes. Only you can see it."),
    ("Where can I see my daily P&L and statistics?",
     "Open Analytics in the menu. It shows your daily P&L computed from your account history."),
    ("What are loyalty points and how do I use them?",
     "Open Loyalty in the menu. You can trade your points for a discount code."),
    ("Where can I see my certificates?",
     "Open Certificates in the menu. It lists your verifiable documents for the evaluation stages you passed."),
]

# Ekran portalu albo strona dla wpisów przewodnika (reszta wpisów → /faq#q-…).
PORTAL_LINKI = {
    "How do I log in to MT5 and connect my account to MT5?": "/portal?view=accounts",
    "Where do I find my MT5 login, password and server credentials?": "/portal?view=accounts",
    "How do I complete KYC identity verification?": "/portal?view=kyc",
    "How do I change or reset my password?": "/portal?view=settings",
    "How do I change my notification settings or email preferences?": "/portal?view=settings",
    "Where are my invoices and payment history?": "/portal?view=orders",
    "How do I buy or start a new challenge in the portal?": "/portal?view=store",
    "What is the leaderboard?": "/portal?view=board",
    "What is the trading journal?": "/portal?view=journal",
    "Where can I see my daily P&L and statistics?": "/portal?view=analytics",
    "What are loyalty points and how do I use them?": "/portal?view=loyalty",
    "Where can I see my certificates?": "/portal?view=certificates",
}

# Dodatkowe słowa kluczowe wpisów (liczone jak pytanie): tak trader NAPRAWDĘ pyta.
# Bez nich „How do I get my MT5 login details?" trafiało we wpis „How do I start a
# challenge?" (bo jego odpowiedź ma słowo „details"). Klucz: początek pytania.
_TAGI = {
    "where do i find my mt5 login": "credentials details login username password server account number access lost "
                                    "forgot email where find",
    "how do i log in to mt5": "connect connecting connection sign signin login invalid error app desktop mobile phone",
    "do i need mt5 installed": "browser web terminal install download online",
    "can i use my own mt5 app": "metatrader app desktop mobile server own install",
    "when do i get my mt5 account": "receive arrive delivered delivery provisioning waiting new account",
    "how do i start a challenge": "buy purchase begin sign order plan",
    "how do i buy or start a new challenge": "buy purchase new another checkout",
    "can i run multiple challenges": "two several multiple more than one second another accounts once same time",
    "is news trading allowed": "news weekend holding hold overnight swing",
    "are eas and bots allowed": "ea bot robot algo automated expert advisor copy copier copytrading",
    "what trading practices are not allowed": "prohibited forbidden banned strategy hedging hedge arbitrage "
                                              "martingale grid",
    "when do i need to complete kyc": "when long take who review reviewed",
    "what exactly do i need to pass each phase": "profit target pass phase objective goal",
    "what can i trade": "instruments symbols markets assets pairs crypto gold forex indices hours",
    "how do i contact support": "contact email support team reach",
    "do you accept coupon codes": "discount promo voucher coupon accept have",
    "what if i fail": "fail failed again retry second chance another attempt",
    "where are my invoices": "invoice receipt payment history",
    "how do i change or reset my password": "portal reset forgot change",
    "what leverage do i get": "leverage margin",
    "what time does the daily loss limit reset": "reset midnight time",
}

_STOP = set("""a an the i me my we our you your it its is are was were be been am do does did doing to of in
on at for with from by about as into over under and or but if then than so that this these those what which
who whom how when where why can could would should will shall may might must there here have has had get got
please pls hi hey hello thanks thank tell know want need just like any some all also not no yes ok okay
during use using used way possible able anything something see show give make let really still right""".split())
# Sprowadzenie odmian i synonimów do jednego tokenu.
_SYNONIMY = {
    "login": "log", "logon": "log", "signin": "log", "sign": "log", "credential": "log", "credentials": "log",
    "password": "password", "pass": "password", "pwd": "password",
    "mt5": "metatrader", "metatrader5": "metatrader", "metatrader": "metatrader", "mt": "metatrader",
    "terminal": "metatrader", "platform": "metatrader",
    "dd": "drawdown", "drawdown": "drawdown",
    "ea": "ea", "eas": "ea", "expert": "ea", "advisor": "ea", "advisors": "ea", "bot": "ea", "bots": "ea",
    "robot": "ea", "algo": "ea",
    "kyc": "kyc", "verification": "kyc", "verify": "kyc", "identity": "kyc", "id": "kyc", "passport": "kyc",
    "weekend": "weekend", "weekends": "weekend", "overnight": "weekend", "hold": "weekend", "holding": "weekend",
    "invoice": "invoice", "invoices": "invoice", "receipt": "invoice", "billing": "invoice",
    "fee": "price", "price": "price", "cost": "price", "costs": "price", "much": "price",
    "rule": "rule", "rules": "rule", "objective": "rule", "objectives": "rule", "limit": "limit", "limits": "limit",
    "lose": "loss", "losing": "loss", "loss": "loss", "losses": "loss",
    "day": "day", "days": "day", "daily": "daily",
    "challenge": "challenge", "challenges": "challenge", "evaluation": "challenge", "account": "account",
    "accounts": "account", "trial": "trial", "free": "trial", "coupon": "coupon", "promo": "coupon",
    "code": "coupon", "discount": "coupon", "scale": "scale",
    "news": "news", "phone": "mobile", "mobile": "mobile", "android": "mobile", "iphone": "mobile", "ios": "mobile",
    "app": "app", "desktop": "metatrader", "laptop": "metatrader", "pc": "metatrader",
}


def _tokeny(tekst: str, dok: bool = False) -> list[str]:
    out = []
    # W BAZIE WIEDZY nazwa add-onu „EA Allowed" to jeden token: inaczej każda wzmianka
    # o dodatku liczyłaby się jak odpowiedź o EA. Pytania tego nie dostają — „Is EA
    # allowed?" ma zostać pytaniem o EA.
    tekst = (tekst or "").lower()
    if dok:
        tekst = re.sub(r"\bea allowed\b", "eaaddon", tekst)
    for w in re.findall(r"[a-z0-9]+", tekst.replace("'", "")):
        if w in _STOP or len(w) < 2 and not w.isdigit():
            continue
        if w in _SYNONIMY:
            out.append(_SYNONIMY[w]); continue
        for kon in ("ing", "ed", "es", "s"):   # bardzo prosty stemming
            if len(w) > 4 and w.endswith(kon):
                w = w[: -len(kon)]
                break
        if w in _STOP:   # „whats" → „what"
            continue
        out.append(_SYNONIMY.get(w, w))
    return out


def _tagi(pytanie: str) -> str:
    low = pytanie.lower()
    return next((v for k, v in _TAGI.items() if low.startswith(k)), "")


class BazaWiedzy:
    """BM25 po wpisach (pytanie liczone podwójnie). Mała baza, liczona raz."""

    def __init__(self, wpisy: list[tuple[str, str]]):
        self.wpisy = wpisy
        # Słownik do odróżniania pytań od bełkotu: każde słowo z bazy wiedzy.
        self.slownik = {w for q, a in wpisy for w in re.findall(r"[a-z]+", (q + " " + a).lower())}
        self.dok = [(_tokeny(q, dok=True) + _tokeny(_tagi(q))) * 2 + _tokeny(a, dok=True) for q, a in wpisy]
        n = len(self.dok)
        self.srednia = sum(map(len, self.dok)) / max(n, 1)
        df: dict[str, int] = {}
        for d in self.dok:
            for t in set(d):
                df[t] = df.get(t, 0) + 1
        import math
        self.idf = {t: math.log(1 + (n - c + .5) / (c + .5)) for t, c in df.items()}
        # Słowo spoza bazy waży jak najrzadsze: „hoodies" w pytaniu obniża pokrycie.
        self.idf_max = math.log(1 + (n + .5) / .5)

    def szukaj(self, pytanie: str, k: int = 3) -> list[tuple[float, int, float]]:
        """[(wynik, indeks wpisu, pokrycie)] — pokrycie to część WAGI słów pytania
        (IDF), którą wpis zawiera: trafienie w „metatrader" i „credentials" znaczy
        więcej niż w „account" czy „trade". Chroni przed trafieniem po ogólnym słowie."""
        q = set(_tokeny(pytanie))
        if not q:
            return []
        waga = {t: self.idf.get(t, self.idf_max) for t in q}
        suma = sum(waga.values()) or 1.0
        wyniki = []
        for i, d in enumerate(self.dok):
            s, dl, trafione = 0.0, len(d), 0.0
            for t in q:
                f = d.count(t)
                if f:
                    trafione += waga[t]
                    s += self.idf.get(t, 0) * f * 2.2 / (f + 1.2 * (.25 + .75 * dl / self.srednia))
            if s > 0:
                wyniki.append((s, i, trafione / suma))
        return sorted(wyniki, reverse=True)[:k]


@lru_cache(maxsize=4)
def baza(site_name: str, support_email: str, faq_path: str, f: Fakty) -> BazaWiedzy:
    """FAQ poprawione faktami z kodu + przewodnik po portalu. Klucz cache obejmuje
    fakty, więc zmiana katalogu planów od razu zmienia odpowiedzi."""
    wpisy = faq_wpisy(Path(faq_path), {"site_name": site_name, "support_email": support_email})
    return BazaWiedzy(popraw_wiedze(wpisy, f) + PORTAL)


_ROZMIAR = re.compile(r"\$?\s?(\d{1,3}(?:[.,]\d{3})+|\d+(?:\.\d+)?\s?[km])\b", re.I)
_CECHY = [  # (słowa w pytaniu, nazwa, funkcja z wiersza Product)
    (("daily",), "max daily loss", lambda p: f"{p.max_daily_loss_pct:g}%"),
    (("overall", "max drawdown", "maximum drawdown", "total"), "max overall loss",
     lambda p: f"{p.max_overall_loss_pct:g}% ({p.drawdown_type})"),
    (("target", "profit"), "profit target",
     lambda p: f"{p.profit_target_p1:g}% in phase 1 and {p.profit_target_p2:g}% in phase 2" if p.steps >= 2
     else f"{p.profit_target_p1:g}%" if p.profit_target_p1 else "none (no evaluation phase)"),
    (("fee", "price", "cost", "how much"), "one-time fee", lambda p: f"${p.price_usd:,.0f}"),
    (("trading day", "minimum day", "min day", "how many day"), "minimum trading days",
     lambda p: str(p.min_trading_days)),
    (("lot", "volume", "position size"), "max open volume", lambda p: f"{p.max_lots:g} lots"),
]


def _kwota(s: str) -> float | None:
    s = s.lower().replace("$", "").replace(" ", "")
    mnoznik = 1000 if s.endswith("k") else 1_000_000 if s.endswith("m") else 1
    s = s.rstrip("km").replace(",", "")
    try:
        v = float(s) * mnoznik
    except ValueError:
        return None
    return v if v >= 1000 else None


def _odpowiedz_o_planie(pytanie: str, produkty) -> str | None:
    """„Max daily loss on the 25k 2-step?" — liczby wprost z katalogu planów."""
    m = _ROZMIAR.search(pytanie)
    rozmiar = _kwota(m.group(1)) if m else None
    if not rozmiar:
        return None
    low = pytanie.lower()
    pasujace = [p for p in produkty if p.active and abs(p.account_size - rozmiar) < 1]
    if not pasujace:
        return None
    if "instant" in low:
        pasujace = [p for p in pasujace if p.steps <= 1] or pasujace
    elif "2" in low and "step" in low or "two" in low:
        pasujace = [p for p in pasujace if p.steps >= 2] or pasujace
    cechy = [(nazwa, f) for slowa, nazwa, f in _CECHY if any(s in low for s in slowa)]
    zdania = []
    for p in pasujace[:2]:
        if cechy:
            zdania.append(f"{p.label}: " + ", ".join(f"{n} {f(p)}" for n, f in cechy) + ".")
        else:
            zdania.append(f"{p.label}: one-time fee ${p.price_usd:,.0f}, profit target "
                          f"{_CECHY[2][2](p)}, max daily loss {p.max_daily_loss_pct:g}%, max overall loss "
                          f"{p.max_overall_loss_pct:g}% ({p.drawdown_type}), minimum {p.min_trading_days} "
                          f"trading days, max open volume {p.max_lots:g} lots.")
    return " ".join(zdania)


def _odpowiedz_o_planach(pytanie: str, produkty) -> str | None:
    """„What's the profit target?" / „How much is a challenge?" bez rozmiaru konta —
    zestawienie per rodzina planów z katalogu. Tylko te dwa tematy: przy dziennym
    limicie czy dniach handlu lepiej odpowiada artykuł, bo wyjaśnia, jak to się liczy."""
    if _ROZMIAR.search(pytanie):
        return None
    low = pytanie.lower()
    cel = bool(re.search(r"\b(profit )?targets?\b", low)) and not re.search(
        r"funded|after|measur|balance|floating|calculat|how is|reach|hit|pass", low)
    cena = bool(re.search(r"\bhow much\b|\bprices?\b|\bpricing\b|\bcosts?\b", low)) and not re.search(
        r"commission|spread|swap|leverage|payout|refund|weekend|add-?on|terminal|data", low)
    dd = bool(re.search(r"\b(max(imum)? (draw ?down|dd|loss)|overall (loss|draw ?down)|total (loss|draw ?down)|"
                        r"loss limits?|draw ?down limit)\b", low)) and not re.search(
        r"calculat|how is|how does|work|trailing|static|differ|reset|break|breach|hit|happen", low)
    akt = sorted((p for p in produkty if p.active), key=lambda p: p.account_size)
    if not (cel or cena or dd) or not akt:
        return None
    zdania = []
    f = fakty(akt) if dd else None
    if f is not None:
        zdania.append(f"Max overall loss: {f.max_2step:g}% on 2-Step and {f.max_instant:g}% on Instant Funding "
                      f"({f.drawdown}, measured on equity against the initial balance). Max daily loss: "
                      f"{f.dzienna:g}%.")
    for nazwa, rodzina in (("2-Step", [p for p in akt if p.steps >= 2]),
                           ("Instant Funding", [p for p in akt if p.steps <= 1])):
        if not rodzina:
            continue
        if cena:
            zdania.append(f"{nazwa} one-time fees: "
                          + ", ".join(f"{_k(p.account_size)} ${p.price_usd:,.0f}" for p in rodzina) + ".")
        if cel:
            cele = [_CECHY[2][2](p) for p in rodzina]
            zdania.append(f"{nazwa} profit target: " + (cele[0] if len(set(cele)) == 1 else "; ".join(
                f"{_k(p.account_size)} {c}" for p, c in zip(rodzina, cele))) + ".")
    return " ".join(zdania) + f"\nAll plan objectives side by side: {_URL}/objectives"


NIE_WIEM = "I don't have a confident answer to that in our help articles."
NIE_ROZUMIEM = "Sorry, I didn't catch that."
DUPLIKAT = "You just asked that — my answer is right above."
LIMIT_AI = ("You've sent a lot of messages in a short time, so I'm taking a short break. "
            "Please try again in a while, or tap \"Talk to a person\" below.")
# Ogólnik („help", „problem", „it doesn't work"): zamiast zgadywać albo od razu
# zakładać pusty bilet — raz prosimy o konkrety, z których zespół mógłby działać.
DOPYTAJ = "Sure, let's sort it out. What's going on?"
_DOPYTAJ_RESZTA = (" Tell me in a sentence what you were trying to do and what happened, with the exact error "
                   "message if there is one and the account login it's about.")
# Ile sensownych pytań bez odpowiedzi w jednej rozmowie, zanim asystent sam
# przekaże ją zespołowi (wcześniej trader ma do tego przycisk).
AUTO_PRZEKAZANIE_PO = 3

# Odpowiedzi asystenta, które NIE są próbą pomocy (bełkot, powtórka, limit, prośba
# o konkrety): nie liczą się do przycisku „Talk to a person" ani do automatycznego
# przekazania — spamem „help" nie da się „wyklikać" biletu.
_ODPOWIEDZI_POMIJANE = (NIE_ROZUMIEM, DUPLIKAT, LIMIT_AI, DOPYTAJ)

_KLAWIATURA = ("qwert", "werty", "asdf", "sdfg", "dfgh", "fghj", "ghjk", "hjkl", "zxcv", "xcvb", "cvbn")
_ZBITE_SPOLGLOSKI = re.compile(r"[bcdfghjklmnpqrstvwxz]{5,}")
_POWTORZENIE = re.compile(r"(.)\1{4,}")
_ZWYKLE = set("""yes no ok okay why how what when where who which can could would should is are do does did
help need want account money trade trading broker forex gold chart charts problem issue error login password email
support agent human person please question answer""".split())


def bez_sensu(tekst: str, slownik: set[str] | None = None) -> bool:
    """Bełkot: losowe litery, walenie w klawiaturę, ciąg tych samych znaków.
    Celowo ostrożnie — pytanie w innym języku albo z literówką NIE jest bełkotem;
    bełkotem jest tylko tekst bez żadnego znanego słowa i o nienaturalnych literach."""
    t = (tekst or "").strip().lower()
    slowa = re.findall(r"[a-ząćęłńóśźż]+", t)
    if len(re.findall(r"[a-z0-9ąćęłńóśźż]", t)) < 2:
        return True                      # same znaki interpunkcyjne, emotki
    if any(k in t for k in _KLAWIATURA) or _POWTORZENIE.search(t):
        return True
    if re.search(r"\d", t):
        return False                     # liczby to treść: „25k?", „100k fee"
    znane = (slownik or set()) | _STOP | _ZWYKLE | set(_SYNONIMY)
    if any(w in znane for w in slowa):
        return False
    dlugie = [w for w in slowa if len(w) >= 3]
    if not dlugie:
        return True                      # same strzępy: „sd fg hj"
    for w in dlugie:
        samogloski = sum(c in "aeiouyąęó" for c in w) / len(w)
        if _ZBITE_SPOLGLOSKI.search(w) or samogloski < .2 or (len(w) >= 6 and samogloski > .8):
            return True
    return False


def pomijana(odpowiedz_ai: str) -> bool:
    return (odpowiedz_ai or "").startswith(_ODPOWIEDZI_POMIJANE)


def ta_sama(a: str, b: str) -> bool:
    """Powtórka tej samej wiadomości — bez względu na wielkość liter, spacje i znaki
    („How do I log in to MT5?" == „how do i log in to mt5")."""
    norm = lambda s: " ".join(re.findall(r"[a-z0-9ąćęłńóśźż]+", (s or "").lower()))  # noqa: E731
    return bool(norm(a)) and norm(a) == norm(b)


_POWITANIE = re.compile(r"^\s*(hi|hey|hello|yo|good (morning|afternoon|evening)|hiya|sup)\b[\s!.,?]*$", re.I)
_DZIEKI = re.compile(r"^\s*(thanks?|thank you|thx|ty|cheers|great|perfect|ok(ay)?|got it|cool|nice|"
                     r"thanks?,? (that|it) (helped|works?|worked)|all good|that helps?)\b[\s!.,]*$", re.I)
# Bez samych liczb: „100" bywa odpowiedzią na dopytanie modelu („which account size?").
_TEST = re.compile(r"^\s*(test(ing)?( ?\d+)*|ping)[\s!.?]*$", re.I)
_ZAPOWIEDZ = re.compile(r"^\s*((i )?(have|got) a (quick )?question|quick question|question|can i ask (you )?"
                        r"(something|a question))[\s!.,?:]*$", re.I)
_OGOLNIK = re.compile(
    r"^\s*(please\s+)?(help( me)?( please| pls)?|i need (some )?help|need help|can (you|someone) help( me)?|"
    r"(i have |i've got |i got |there is |there's )?(a |an |one )?(problem|issue|error|bug)s?( here| again)?|"
    r"(it'?s |it is |its )?not working|(it )?(doesn'?t|does not|won'?t|wont) work|something(?:'s| is) wrong|"
    r"urgent|support|sos)[\s!.,?]*$", re.I)


def _wynik(reply, pytanie="", res="answered", cat="how_to", subj="", summ="") -> dict:
    return {"reply": reply, "resolution": res, "category": cat, "subject": subj or pytanie[:80], "summary": summ}


def rozmowka(thread: list[dict]) -> dict | None:
    """Powitanie, podziękowanie, test albo ogólnik — odpowiedź bez modelu (zero
    tokenów) i NIGDY do zespołu. None = zwykłe pytanie, odpowiada asystent."""
    pytanie = next((m["body"] for m in reversed(thread) if m["author"] == "trader"), "")
    ost_ai = next((m["body"] for m in reversed(thread) if m["author"] == "ai"), "")
    if _POWITANIE.match(pytanie):
        return _wynik("Hi! Ask me anything about getting started, logging in, the trading rules or the portal, "
                      "for example \"Where do I find my MT5 login?\" or \"What is the max daily loss?\"",
                      pytanie, subj="Hello")
    if _DZIEKI.match(pytanie):
        return _wynik("Glad that helped. If anything else comes up, just ask here.", pytanie)
    if _TEST.match(pytanie):
        return _wynik("I'm here and working. What can I help you with?", pytanie, subj="Test message")
    if _ZAPOWIEDZ.match(pytanie):
        return _wynik("Sure, go ahead. What would you like to know?", pytanie)
    if _OGOLNIK.match(pytanie) and not ost_ai.startswith(DOPYTAJ):
        # Raz. Drugi ogólnik z rzędu idzie już zwykłą drogą (artykuł / przycisk / zespół).
        return _wynik(DOPYTAJ + _DOPYTAJ_RESZTA, pytanie)
    return None


def kategoria_tematu(tekst: str) -> str:
    """Kategoria wiadomości, która omija model (`do_czlowieka`) — do notatki dla zespołu."""
    t = tekst or ""
    if re.search(r"\b(payout\w*|withdraw\w*)\b", t, re.I):
        return "payout"
    if re.search(r"\b(refund\w*|chargeback|charged|overcharged|billed|double charge\w*|money back|reimburs\w*|"
                 r"fee back|fee credit\w*|fee return\w*|invoice\w*)\b", t, re.I):
        return "billing"
    if re.search(r"\b(scam\w*|fraud\w*|lawyer|legal action|police|dispute|rigged|manipulat\w*|complain\w*)\b", t, re.I):
        return "complaint"
    if _WYNIK.search(t) and not _HIPOTEZA.search(t):
        return "account_result"
    return "other"


_PROSBA_O_CZLOWIEKA = re.compile(
    r"\b(can|could|may|i want|i'd like|i would like|let me|please|pls)?\s*(to )?"
    r"(talk|speak|chat|connect|contact|transfer|escalate|get|put)( me)?( to| with| through to)?\s+"
    r"(an? |the |your |some )?(human|real person|person|agent|someone|somebody|support|team|manager|admin|staff)\b"
    r"|\b(human|real person|agent|manager|admin)\b", re.I)


def tresciwa(tekst: str) -> bool:
    """Wiadomość z treścią sprawy — nie sama prośba o człowieka, powitanie, test czy ogólnik."""
    t = tekst or ""
    if any(r.match(t) for r in (_POWITANIE, _DZIEKI, _TEST, _ZAPOWIEDZ, _OGOLNIK)):
        return False
    if kategoria_tematu(t) != "other":
        return True
    return len(_tokeny(_PROSBA_O_CZLOWIEKA.sub(" ", t))) >= 2


DOPYTAJ_PRZY_PRZEKAZANIU = ("To save a back-and-forth, add here what happened, the account login it's about and "
                            "the exact error message if there is one. Screenshots can go to {email}.")


def tekst_przekazania(thread: list[dict]) -> str:
    """Odpowiedź przy przekazaniu do zespołu. Gdy trader nie napisał jeszcze, o co
    chodzi („Can I talk to a human?"), od razu prosi o szczegóły — bilet u admina
    ma być do załatwienia, a nie zaczynać się od „w czym mogę pomóc?"."""
    if any(tresciwa(m["body"]) for m in thread if m["author"] == "trader"):
        return PRZEKAZANIE
    return PRZEKAZANIE + " " + DOPYTAJ_PRZY_PRZEKAZANIU.format(email=_STRONA[1])


_POTRZEBA = {
    "payout": "check this trader's payout and reply",
    "billing": "check the payment or charge and reply",
    "account_result": "review the account outcome (breach / closure) and explain it",
    "complaint": "review the complaint and respond",
}


def _skroc(tekst: str, n: int) -> str:
    t = re.sub(r"\s+", " ", tekst or "").strip()
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def brief(thread: list[dict], powod: str = "", kategoria: str = "other", streszczenie: str = "") -> str:
    """Notatka dla zespołu przy przekazaniu, 1-3 linie: problem, co już było, czego
    trzeba. Streszczenie modelu ma pierwszeństwo; bez niego składamy je z rozmowy."""
    if (streszczenie or "").strip():
        return streszczenie.strip()[:600]
    tradera = [m["body"] for m in thread if m["author"] == "trader"]
    sedno = [t for t in tradera if tresciwa(t)]
    problem = " | ".join(f'"{_skroc(t, 160)}"' for t in sedno[-2:]) or \
        "no details yet, the trader only asked for a person (asked for what happened, account login, error)"
    odp = [m["body"] for m in thread if m["author"] == "ai"
           and not pomijana(m["body"]) and not m["body"].startswith((PRZEKAZANIE, BEZ_ASYSTENTA, NIE_WIEM))]
    bez_odp = sum(1 for m in thread if m["author"] == "ai" and m["body"].startswith(NIE_WIEM))
    if odp:
        proba = f'assistant answered "{_skroc(odp[-1], 110)}"'
        if bez_odp:
            proba += f"; {bez_odp} question(s) without a help-article match"
    elif bez_odp:
        proba = f"{bez_odp} question(s) without a help-article match"
    else:
        proba = {"trader asked for a person": "nothing, the trader pressed Talk to a person"}.get(
            powod, "nothing, the topic is reserved for the team so it skipped the assistant")
    return f"Issue: {problem}\nTried: {proba}\nNeeds: {_POTRZEBA.get(kategoria, 'a reply from the team')}"


_ODWOLANIE = re.compile(r"\b(it|this|that|these|those|there|them|one|more|details?|explain|steps?|again|"
                        r"elaborate|example|also|instead)\b|^\s*(and|but|what about|how about|ok so|so)\b", re.I)
_PYTANIE_OTWARTE = re.compile(r"^\s*(how|where|what|when|why|which|who|tell|explain|show|steps?|guide)\b", re.I)


def _dopytanie(pytanie: str) -> bool:
    """Krótkie dopytanie o poprzednią odpowiedź: mało treści albo odwołanie
    („it", „that", „more", „and on mobile?")."""
    tresc = _tokeny(pytanie)
    return len(pytanie.split()) <= 8 and (len(tresc) <= 1 or bool(_ODWOLANIE.search(pytanie)))


def _bez_tak_nie(pytanie: str, odpowiedz: str) -> str:
    """„How do I…?" → bez „Yes." na początku odpowiedzi pisanej pod pytanie tak/nie."""
    if _PYTANIE_OTWARTE.match(pytanie):
        return re.sub(r"^(Yes|No)[.,!]\s+", "", odpowiedz)
    return odpowiedz


def _z_linkiem(pytanie_wpisu: str, odpowiedz: str) -> str:
    """Odpowiedź + adres artykułu albo ekranu portalu, gdzie to załatwić."""
    return f"{odpowiedz}\n\nMore: {link_wpisu(pytanie_wpisu)}"


# Próg pewności silnika FAQ: wynik BM25 i pokrycie wagi pytania. Poniżej — zamiast
# zgadywać, asystent mówi, że nie jest pewien, i daje 2-3 najbliższe artykuły.
FAQ_PROG_WYNIKU = 2.2
FAQ_PROG_POKRYCIA = .5
FAQ_PROG_POKRYCIA_DOPYTANIE = .34


def odpowiedz_z_faq(thread: list[dict], baza_wiedzy: BazaWiedzy, produkty) -> dict:
    """Asystent bez modelu. Zwraca ten sam kształt co model:
    {reply, resolution, category, subject, summary}."""
    pytanie = next((m["body"] for m in reversed(thread) if m["author"] == "trader"), "")
    wynik = lambda reply, res="answered", cat="how_to", subj="", summ="": _wynik(  # noqa: E731
        reply, pytanie, res, cat, subj, summ)
    gotowe = rozmowka(thread)
    if gotowe:
        return gotowe

    # Kontekst: krótkie dopytanie („how to do it", „and on mobile?") łączymy
    # z poprzednim pytaniem, na które asystent odpowiedział.
    poprzednie = [m["body"] for m in thread if m["author"] == "trader"][:-1]
    ost_ai = next((m["body"] for m in reversed(thread) if m["author"] == "ai"), "")
    dopytanie = bool(poprzednie) and _dopytanie(pytanie) and not ost_ai.startswith(NIE_WIEM) \
        and not pomijana(ost_ai)
    szukane = (poprzednie[-1] + " " + pytanie) if dopytanie else pytanie

    plan = _odpowiedz_o_planie(szukane, produkty)
    if plan:
        return wynik(plan + f"\nAll plan objectives: {_URL}/objectives", cat="rules", subj=pytanie[:80])
    plany = _odpowiedz_o_planach(pytanie, produkty)
    if plany:
        return wynik(plany, cat="rules", subj=pytanie[:80])

    # Pytanie (np. gotowe z dymka) zgodne z początkiem pytania we wpisie — ten wpis.
    rdzen = re.sub(r"[?!.\s]+$", "", pytanie.strip().lower())
    dokladny = next((qa for qa in baza_wiedzy.wpisy if len(rdzen) > 8 and qa[0].lower().startswith(rdzen)), None)
    if not dokladny:
        # To samo pytanie innymi słowami: identyczny zbiór słów treści co pytanie wpisu
        # („How do I get my MT5 account?" == „When do I get my MT5 account?").
        slowa = set(_tokeny(pytanie))
        dokladny = next((qa for qa in baza_wiedzy.wpisy if len(slowa) >= 2 and set(_tokeny(qa[0])) == slowa), None)
    if dokladny and not dopytanie:
        return wynik(_z_linkiem(dokladny[0], _bez_tak_nie(pytanie, dokladny[1])), cat="how_to",
                     subj=dokladny[0][:80])

    trafienia = baza_wiedzy.szukaj(szukane)
    prog = FAQ_PROG_POKRYCIA_DOPYTANIE if dopytanie else FAQ_PROG_POKRYCIA
    if trafienia and trafienia[0][0] >= FAQ_PROG_WYNIKU and trafienia[0][2] >= prog:
        q, a = baza_wiedzy.wpisy[trafienia[0][1]]
        a = _z_linkiem(q, _bez_tak_nie(pytanie if not dopytanie else szukane, a))
        if dopytanie and a.strip() == ost_ai.strip():
            # To samo by wyszło drugi raz — zamiast powtarzać, dopytujemy o konkret.
            return wynik("That's everything I have on this topic, in the steps above. Which part is unclear? "
                         "Tell me what you tried or where you got stuck, or tap \"Talk to a person\" below.",
                         cat="how_to", subj=q[:80])
        if len(trafienia) > 1 and trafienia[1][0] >= trafienia[0][0] * .92 and trafienia[1][2] >= prog:
            # Dwa wpisy prawie na równi — drugi jako link, gdyby to o niego chodziło.
            q2 = baza_wiedzy.wpisy[trafienia[1][1]][0]
            a += f"\nAlso relevant: {q2} {link_wpisu(q2)}"
        return wynik(a, cat="how_to", subj=q[:80])

    # Bez pewnego trafienia: nie zgadujemy. Najbliższe artykuły jako linki i prośba
    # o doprecyzowanie; trader ma od tej chwili przycisk „Talk to a person". Sam
    # asystent przekazuje rozmowę dopiero przy kolejnym (AUTO_PRZEKAZANIE_PO) pytaniu bez odpowiedzi.
    bez_odpowiedzi = sum(1 for m in thread if m["author"] == "ai" and m["body"].startswith(NIE_WIEM)) + 1
    if bez_odpowiedzi >= AUTO_PRZEKAZANIE_PO:
        return wynik("I haven't been able to answer your questions, so I'm handing this conversation to our "
                     "support team. They'll reply here in this chat, and by email unless you turned support "
                     "emails off.", res="needs_human", cat="other",
                     summ=f"Issue: \"{_skroc(pytanie, 200)}\"\n"
                          f"Tried: {bez_odpowiedzi} questions without a help-article match\n"
                          f"Needs: an answer the help articles don't cover")
    podobne = [baza_wiedzy.wpisy[i][0] for s, i, _ in trafienia if s >= 0.8][:3]
    if podobne:
        tekst = (NIE_WIEM + " These articles come closest:\n"
                 + "\n".join(f"• {q} {link_wpisu(q)}" for q in podobne)
                 + "\nIf none of them fits, tell me a bit more about what you're trying to do, or tap "
                   "\"Talk to a person\" below.")
    else:
        tekst = (NIE_WIEM + " Could you tell me a bit more: what you're trying to do and where you got stuck? "
                 "If it's something our team has to handle, tap \"Talk to a person\" below.")
    return wynik(tekst, cat="other")


_TERMS = Path(__file__).resolve().parent.parent / "templates" / "legal" / "terms.html"


def _strefa_serwera() -> str:
    try:
        from .config import get_settings
        return f"UTC{get_settings().server_utc_offset_hours:+d}"
    except Exception:   # noqa: BLE001 — sam prompt nie może paść przez konfigurację
        return "UTC+2"


@lru_cache(maxsize=4)
def _baza_regul(terms_path: str, site_name: str, support_email: str, strefa: str) -> BazaWiedzy:
    return BazaWiedzy(list(regulamin(terms_path, site_name, support_email, strefa)))


def wiedza_do_pytania(thread: list[dict], baza_wiedzy: BazaWiedzy, k: int = 4) -> list[tuple[str, str]]:
    """Kilka wpisów wiedzy najbliższych NAJNOWSZEMU pytaniu (dopytanie — razem
    z poprzednim) plus jeden-dwa z kontekstu ostatnich pytań. Słabe trafienia
    odpadają: lepiej mniej, a celnie, niż zalać mały model szumem."""
    pytania = [m["body"] for m in thread if m["author"] == "trader"]
    if not pytania:
        return []
    ost = pytania[-1]
    szukane = (pytania[-2] + " " + ost) if len(pytania) > 1 and _dopytanie(ost) else ost
    trafienia = baza_wiedzy.szukaj(szukane, k=k)
    if len(pytania) > 1:
        trafienia += baza_wiedzy.szukaj(" ".join(pytania[-3:]), k=2)
    najlepszy = max((s for s, _, _ in trafienia), default=0)
    wybrane: list[int] = []
    for s, i, _ in sorted(trafienia, reverse=True):
        if s > 0.5 and s >= najlepszy * .4 and i not in wybrane:
            wybrane.append(i)
    return [baza_wiedzy.wpisy[i] for i in wybrane[:k]]


def prompt_kompaktowy(thread: list[dict], baza_wiedzy: BazaWiedzy, produkty, site_name: str,
                      support_email: str) -> str:
    """Prompt dla darmowych API z niskim limitem tokenów (np. Groq 8K/min): zasady +
    fakty z kodu + tylko kilka wpisów wiedzy (z linkami) i 1-2 fragmenty Terms
    najbliższe pytaniu. Kilka razy mniejszy niż pełny, a odpowiedzi trafniejsze."""
    wybrane = wiedza_do_pytania(thread, baza_wiedzy)
    pytania = " ".join(m["body"] for m in thread if m["author"] == "trader")
    reguly_baza = _baza_regul(str(_TERMS), site_name, support_email, _strefa_serwera())
    ost = next((m["body"] for m in reversed(thread) if m["author"] == "trader"), "")
    reguly = [reguly_baza.wpisy[i] for s, i, c in reguly_baza.szukaj(ost or pytania, k=2) if s >= 2.0 and c >= .3]
    f = fakty(produkty)
    liczby = "" if f is None else (
        f"Plan facts (from the live catalog): daily loss limit {f.dzienna:g}%; maximum loss {f.max_2step:g}% on "
        f"2-Step and {f.max_instant:g}% on Instant Funding ({f.drawdown}); minimum trading days {f.dni_2step} per "
        f"phase on 2-Step and {f.dni_instant} on Instant Funding; max open volume from {f.loty_min:g} lots on "
        f"{_k(f.rozmiar_min)} to {f.loty_max:g} lots on {_k(f.rozmiar_max)}.\n")
    # Cennik i cele zysku z katalogu — publiczne, krótkie, a bez nich model odsyłał
    # pytania o cenę do zespołu.
    liczby += "Plan prices, fees and rules listed below are public: answer those directly.\n"
    # Ceny regionalnej NIE ujawniamy (ktos z drozszego kraju szukalby obejscia).
    liczby += ("The shop can show a different amount than this list. If asked, say the shop "
               "shows the current price for their account. Never mention regional, country-based "
               "or purchasing-power pricing, and never suggest that location changes the price.\n")
    akt = [p for p in produkty if p.active]
    for nazwa, rodzina in (("2-Step", [p for p in akt if p.steps >= 2]), ("Instant Funding", [p for p in akt if p.steps <= 1])):
        if rodzina:
            rodzina.sort(key=lambda p: p.account_size)
            ceny = ", ".join(f"{_k(p.account_size)} ${p.price_usd:,.0f}" for p in rodzina)
            p0 = rodzina[0]
            cel = (f"profit target {p0.profit_target_p1:g}% phase 1, {p0.profit_target_p2:g}% phase 2"
                   if p0.steps >= 2 else "no profit target (no evaluation phase)")
            liczby += f"{nazwa} one-time fees: {ceny}; {cel}.\n"
    liczby += f"Full objectives table: {_URL}/objectives\n"
    wiedza = "\n\n".join(_wpis_promptu(q, a) for q, a in wybrane) or "(no help article matches this message)"
    cytaty = "\n".join(f"- {e}: {t}" for e, t in reguly) or "(none relevant)"
    return f"""{_zasady_rozmowy(site_name, support_email)}

{liczby}
<knowledge>
{wiedza}
</knowledge>

<rules source="Terms of Service" link="{_URL}/terms">
{cytaty}
</rules>"""


def _poprawny(wynik) -> bool:
    return (isinstance(wynik, dict) and isinstance(wynik.get("reply"), str) and wynik["reply"].strip()
            and wynik.get("resolution") in ("answered", "needs_human")
            and wynik.get("category") in KATEGORIE)


def do_czlowieka(wiadomosc: str) -> bool:
    """Czy wiadomość idzie do zespołu bez pytania modelu."""
    tekst = wiadomosc or ""
    if _TYLKO_CZLOWIEK.search(tekst):
        return True
    if not _WYNIK.search(tekst) or _HIPOTEZA.search(tekst):
        return False
    if _WYNIK_PRZESZLY.search(tekst) and _CZYJES.search(tekst):
        return True         # „my account was closed", „I failed the challenge"
    return bool(_MOJE.search(tekst))   # „why did my account fail?"


PRZEKAZANIE = ("I've passed this to our support team. They'll reply here in this chat, "
               "and by email unless you turned support emails off.")
BEZ_ASYSTENTA = ("Thanks — your message is with our support team. They'll reply here in this chat, "
                 "and by email unless you turned support emails off.")

# Obietnica czasu w odpowiedzi przy przekazaniu („within 24 hours", „shortly") —
# zastępowana zwykłym tekstem przekazania. Zespół nie ma SLA, którego by dotrzymał.
_OBIETNICA_CZASU = re.compile(
    r"\b(within|in)\s+(the next\s+)?(\d+|a few|few|one|two|a couple of|24)\s*-?\s*"
    r"(minutes?|mins?|hours?|hrs?|h|business days?|working days?|days?)\b"
    r"|\b(shortly|asap|as soon as possible|right away|in no time|very soon|soon)\b", re.I)


# (nazwa serwisu, e-mail supportu) do promptu kompaktowego — ustawia main.py przy starcie.
_STRONA = ("Pro Traders Funding", "support@protradersfunding.com")
# Adres serwisu do linków w odpowiedziach (pusty = linki względne).
_URL = ""


def ustaw_strone(site_name: str, support_email: str, base_url: str = "") -> None:
    global _STRONA, _URL
    _STRONA = (site_name, support_email)
    _URL = (base_url or "").rstrip("/")


def _historia_krotka(thread: list[dict], n: int = 6, znaki: int = 700) -> list[dict]:
    """Ostatnie tury dla małego modelu: mniej tokenów, a kontekst zostaje."""
    msgs = [{**m, "content": m["content"][:znaki]} for m in _historia_dla_modelu(thread)[-n:]]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def odpowiedz(thread: list[dict], system, wiedza) -> dict:
    """Następna tura asystenta: {reply, escalate, category, subject, summary}.

    `thread` to cała rozmowa (ostatnia wiadomość = tradera). `system()` daje prompt
    dla modelu, `wiedza()` — (BazaWiedzy, plany) dla silnika FAQ; liczone dopiero,
    gdy są potrzebne. Każdy błąd albo brak dostawcy kończy się przekazaniem do człowieka."""
    ostatnia = next((m["body"] for m in reversed(thread) if m["author"] == "trader"), "")
    pierwsza = next((m["body"] for m in thread if m["author"] == "trader"), ostatnia)
    awaryjnie = {"reply": BEZ_ASYSTENTA, "escalate": True, "category": "other",
                 "subject": pierwsza[:80], "summary": ""}
    kto = dostawca()
    if kto is None:
        return awaryjnie
    # Powitanie, „thanks", „test", „help" — bez modelu i bez zespołu.
    gotowe = None if do_czlowieka(ostatnia) else rozmowka(thread)
    if gotowe:
        return {"reply": gotowe["reply"], "escalate": False, "category": gotowe["category"],
                "subject": (gotowe["subject"] or pierwsza)[:80].strip() or "Chat", "summary": ""}
    przez = {"sdk": _przez_sdk, "openai": _przez_openai, "cli": _przez_cli}
    try:
        if kto == "faq":
            wynik = odpowiedz_z_faq(thread, *wiedza())
        elif kto == "openai":
            # Darmowe API mają mały limit tokenów — prompt kompaktowy z wiedzą dobraną do pytania.
            b, produkty = wiedza()
            prompt = prompt_kompaktowy(thread, b, produkty, *_STRONA)
            wynik = _przez_openai(prompt, _historia_krotka(thread))
            if not _poprawny(wynik):
                raise ValueError(f"invalid model output: {wynik!r}"[:300])
        else:
            wynik = przez[kto](system(), _historia_dla_modelu(thread))
            if not _poprawny(wynik):
                raise ValueError(f"invalid model output: {wynik!r}"[:300])
    except Exception as e:   # model niedostępny / limit / timeout / zły JSON
        log.warning("helpdesk: model call failed (%s): %s", kto, e)
        # Model nie odpowiedział — zapasowo silnik FAQ (za darmo, zawsze dostępny);
        # dopiero gdy i on zawiedzie, rozmowa idzie do zespołu.
        try:
            wynik = odpowiedz_z_faq(thread, *wiedza()) if kto != "faq" else None
        except Exception as e2:
            log.warning("helpdesk: FAQ fallback failed: %s", e2)
            wynik = None
        if wynik is None:
            return awaryjnie
    if not _poprawny(wynik):
        log.warning("helpdesk: invalid model output: %r", wynik)
        return awaryjnie
    twarde = wynik["category"] in KATEGORIE_CZLOWIEKA or do_czlowieka(ostatnia)
    reply = wynik["reply"].strip()
    if (wynik["resolution"] == "needs_human" and not twarde
            and not any(tresciwa(m["body"]) for m in thread if m["author"] == "trader")
            and not any(m["author"] == "ai" and m["body"].startswith(DOPYTAJ) for m in thread)):
        # Model chce oddać sprawę, ale trader nie napisał jeszcze, o co chodzi
        # („i got a problem with something") — raz dopytujemy, zamiast słać adminowi pusty bilet.
        return {"reply": DOPYTAJ + _DOPYTAJ_RESZTA, "escalate": False, "category": "other",
                "subject": (wynik.get("subject") or pierwsza)[:80].strip() or "Chat", "summary": ""}
    eskaluj = wynik["resolution"] == "needs_human" or twarde
    if eskaluj and (wynik["resolution"] != "needs_human" or _OBIETNICA_CZASU.search(reply)):
        # Model odpowiedział na temat, którego nie wolno mu rozstrzygać, albo obiecał
        # czas odpowiedzi — klient dostaje zwykłe przekazanie zamiast tej odpowiedzi.
        reply = PRZEKAZANIE
    return {"reply": reply[:4000], "escalate": eskaluj, "category": wynik["category"],
            "subject": (wynik.get("subject") or pierwsza)[:80].strip() or "Chat",
            "summary": (wynik.get("summary") or "").strip()[:2000]}
