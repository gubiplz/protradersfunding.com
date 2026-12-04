"""Panel botów Telegrama: boty, kanały, lustra kanałów i zmiany do zatwierdzenia.

Po co to jest. Konto, na którym siedzi bot główny (`TELEGRAM_BOT_TOKEN`),
przestało być nasze: token działa, ale nikt nie może go zmienić ani zabrać,
a właściciel może w każdej chwili. Stąd trzy rzeczy, których env nie daje:

1. **Boty dodawane z panelu.** Token wklejony w zakładce Telegram trafia do
   bazy ZASZYFROWANY (klucz z `SECRET_KEY`), dostaje własny sekret webhooka
   i od razu widać, gdzie jest adminem. Boty z env są widoczne obok, tylko do
   odczytu — ich zmiana dalej wymaga deployu, i dobrze.
2. **Lustra kanałów.** Nowy kanał dostaje kopię starego: najpierw historię,
   RYTMEM (N postów na dobę w oknie godzin), potem na bieżąco każdy nowy post
   i każdą edycję. Kopia idzie przez `copyMessage`, więc post jest 1:1 —
   z linkami, formatowaniem i mediami. Archiwum `t.me/s` tego nie daje
   (gubi encje, patrz `contentbot`).
3. **Zatwierdzanie.** Każda zmiana konfiguracji najpierw czeka jako szkic,
   wchodzi dopiero po „Approve" i zostaje w historii — kto, co, kiedy.

Ograniczenie Telegrama, które ustawia całą resztę: `copyMessage` działa
wyłącznie botem, który jest adminem ZARÓWNO kanału źródłowego, jak i docelowego.
Bot spoza źródła dostaje „message to copy not found", czyli DOKŁADNIE ten sam
błąd co przy skasowanym poście. Dlatego lustro ma listę botów w kolejności
pierwszeństwa, a silnik najpierw sprawdza (`getChatMember`), który z nich
ma dostęp do obu stron — i dopiero wtedy „not found" znaczy „posta nie ma".

Na kanale nie widać, który bot opublikował post (podpisuje go kanał), więc
kolejność botów to sprawa niezawodności, nie wizerunku.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from . import telegram
from .config import get_settings
from .models import AppSetting, TgCopy

settings = get_settings()

KLUCZ_CFG = "tgpanel_cfg"
KLUCZ_ZMIANY = "tgpanel_changes"
KLUCZ_STAN = "tgpanel_state"
KLUCZ_SPRAWDZENIE = "tgpanel_check"
KLUCZ_ZAMEK = "tgpanel_lock"

# Typy update'ów, bez których panel nie działa w całości: `channel_post`
# i `edited_channel_post` napędzają lustra, `callback_query` przyciski kart.
POTRZEBNE_UPDATE = ["message", "channel_post", "edited_channel_post", "callback_query"]
HISTORIA_MAX = 200
ZAMEK_SEK = 55
# Ile kolejnych numerów wiadomości wolno sprawdzić w jednym przebiegu, zanim
# uznamy, że to dziura w numeracji, a nie koniec. Skasowane posty i wiadomości
# serwisowe nie kosztują slotu w rytmie, ale też nie mogą zjeść całego ticku.
SKOK_MAX = 25
# Dostęp botów do kanałów sprawdzamy raz na pół godziny, nie przy każdym poście.
DOSTEP_TTL_S = 1800
# Odczyt konfiguracji z gorącej ścieżki (webhook, karta leada) — z pamięci.
CACHE_TTL_S = 20

_NIE_MA_POSTA = ("message to copy not found", "message can't be copied",
                 "message_id_invalid", "message not found")


def _teraz() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
#  Szyfrowanie tokenów                                                        #
# --------------------------------------------------------------------------- #
def _fernet():
    from cryptography.fernet import Fernet
    klucz = hashlib.sha256(("tgpanel|" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(klucz))


def zaszyfruj(tekst: str) -> str:
    return _fernet().encrypt((tekst or "").encode()).decode()


def odszyfruj(szyfr: str) -> str:
    """Pusty string, gdy się nie da — np. po zmianie `SECRET_KEY`.

    Panel pokazuje wtedy bota jako „token unreadable", zamiast wywracać
    całą zakładkę: lepiej dodać bota jeszcze raz niż nie widzieć nic."""
    if not szyfr:
        return ""
    try:
        return _fernet().decrypt(szyfr.encode()).decode()
    except Exception:
        return ""


# --------------------------------------------------------------------------- #
#  Odczyt i zapis w app_settings                                              #
# --------------------------------------------------------------------------- #
def _wczytaj(session, klucz: str, domyslnie):
    row = session.get(AppSetting, klucz)
    if not row or not row.value:
        return domyslnie
    try:
        return json.loads(row.value)
    except Exception:
        return domyslnie


def _zapisz(session, klucz: str, wartosc) -> None:
    row = session.get(AppSetting, klucz) or AppSetting(key=klucz)
    row.value = json.dumps(wartosc, ensure_ascii=False)
    session.add(row)


def _pusty_cfg() -> dict:
    return {"bots": [], "channels": [], "mirrors": [], "leads_backup": "", "dm_bot": "",
            "off_bots": [], "off_channels": []}


def cfg(session) -> dict:
    dane = _wczytaj(session, KLUCZ_CFG, None) or {}
    wynik = _pusty_cfg()
    wynik.update({k: v for k, v in dane.items() if k in wynik})
    return wynik


_CACHE: dict = {"t": 0.0, "cfg": None, "blokady": None}


def _cfg_z_pamieci() -> dict:
    """Konfiguracja dla ścieżek bez sesji (webhook, karta leada), z cache."""
    if _CACHE["cfg"] is not None and time.monotonic() - _CACHE["t"] < CACHE_TTL_S:
        return _CACHE["cfg"]
    from .db import SessionLocal
    session = SessionLocal()
    try:
        dane = cfg(session)
        sprawdzenie = _wczytaj(session, KLUCZ_SPRAWDZENIE, None) or {}
    finally:
        session.close()
    _CACHE["blokady"] = _policz_blokady(dane, sprawdzenie)
    _CACHE["cfg"] = dane
    _CACHE["t"] = time.monotonic()
    return dane


def _uniewaznij_cache() -> None:
    _CACHE["cfg"] = None
    _CACHE["blokady"] = None


# --------------------------------------------------------------------------- #
#  Wyłączniki: bot i kanał                                                    #
# --------------------------------------------------------------------------- #
# Metody, które niczego nie publikują — działają także dla wyłączonego bota
# i kanału, bo bez nich panel nie umiałby nawet pokazać, co jest wyłączone.
_DIAGNOSTYKA = {"getMe", "getWebhookInfo", "setWebhook", "deleteWebhook", "getChat",
                "getChatMember", "getChatAdministrators", "getChatMemberCount", "getFile",
                "getUpdates"}


def _policz_blokady(dane: dict, sprawdzenie: dict) -> tuple[set, set]:
    """`(tokeny wyłączonych botów, adresy wyłączonych kanałów)` — małe litery."""
    off_b = set(dane.get("off_bots") or [])
    off_k = set(dane.get("off_channels") or [])
    tokeny = {b["token"] for b in boty(dane) if b["key"] in off_b and b["token"]}
    czaty = set()
    for k in kanaly(dane):
        if k["key"] not in off_k:
            continue
        czaty.add(str(k["chat"]).lower())
        if k.get("username"):
            czaty.add("@" + str(k["username"]).lower())
        info = (sprawdzenie.get("channels") or {}).get(k["key"]) or {}
        if info.get("id"):
            czaty.add(str(info["id"]).lower())
        if info.get("username"):
            czaty.add("@" + str(info["username"]).lower())
    return tokeny, czaty


def blokada(metoda: str, chat_id, token: str) -> str:
    """Powód odmowy, gdy bot albo kanał jest wyłączony w panelu; pusty = wolno.

    Wołane z `telegram._strzal_json`, czyli z KAŻDEJ wysyłki: wyłącznik
    w panelu ma działać naprawdę, a nie tylko chować pozycję z listy.
    Wyłączony bot leadów to automatycznie przejście na bota zapasowego,
    bo dla wywołującego wygląda jak zwykła odmowa Telegrama."""
    if metoda in _DIAGNOSTYKA:
        return ""
    try:
        _cfg_z_pamieci()
        tokeny, czaty = _CACHE["blokady"] or (set(), set())
    except Exception as e:  # pragma: no cover - baza; lepiej wysłać niż zgubić
        print(f"[tgpanel] wyłączniki nieczytelne: {e}")
        return ""
    if token and token in tokeny:
        return "bot is switched off in the admin panel"
    if chat_id is not None and str(chat_id).lower() in czaty:
        return "channel is switched off in the admin panel"
    return ""


# --------------------------------------------------------------------------- #
#  Boty                                                                       #
# --------------------------------------------------------------------------- #
def boty_env() -> list[dict]:
    """Boty z env — widoczne w panelu, zmieniane tylko deployem."""
    s = settings
    wynik = []
    for klucz, opis, env, tok, sek in (
            ("env:main", "Main bot", "TELEGRAM_BOT_TOKEN",
             s.telegram_bot_token, s.telegram_webhook_secret),
            ("env:leads", "Leads bot", "TELEGRAM_LEADS_BOT_TOKEN",
             s.telegram_leads_bot_token, s.telegram_leads_webhook_secret),
            ("env:free", "Free leads bot", "TELEGRAM_FREE_LEADS_BOT_TOKEN",
             s.telegram_free_leads_bot_token, s.telegram_free_leads_webhook_secret)):
        if tok:
            wynik.append({"key": klucz, "label": opis, "env": env, "source": "env",
                          "token": tok, "secret": sek or ""})
    return wynik


def boty(dane: dict) -> list[dict]:
    """Wszystkie boty z jawnym tokenem — WYŁĄCZNIE do użytku wewnętrznego."""
    wynik = boty_env()
    for b in dane.get("bots") or []:
        wynik.append({**b, "source": "panel", "label": "@" + (b.get("username") or "?"),
                      "token": odszyfruj(b.get("token", "")),
                      "secret": odszyfruj(b.get("secret", ""))})
    return wynik


def token_bota(dane: dict, klucz: str) -> str:
    return next((b["token"] for b in boty(dane) if b["key"] == klucz), "")


def boty_webhooka() -> list[tuple[str, str]]:
    """`(sekret, token)` botów dodanych w panelu — dla `/api/telegram/webhook`."""
    try:
        dane = _cfg_z_pamieci()
    except Exception as e:  # pragma: no cover - baza
        print(f"[tgpanel] konfiguracja nieczytelna: {e}")
        return []
    return [(b["secret"], b["token"]) for b in boty(dane)
            if b["source"] == "panel" and b["secret"] and b["token"]]


def klucz_tokenu(token: str) -> str:
    try:
        dane = _cfg_z_pamieci()
    except Exception:  # pragma: no cover - baza
        return ""
    return next((b["key"] for b in boty(dane) if b["token"] == token), "")


def token_zapasu_leadow() -> str:
    """Token bota zapasowego dla czatów leadów; pusty = brak zapasu."""
    try:
        dane = _cfg_z_pamieci()
    except Exception as e:  # pragma: no cover - baza
        print(f"[tgpanel] zapas leadów nieczytelny: {e}")
        return ""
    klucz = dane.get("leads_backup") or ""
    return token_bota(dane, klucz) if klucz else ""


def token_dm() -> str:
    """Token bota do prywatnych wiadomości dla adminów; pusty = bot główny."""
    try:
        dane = _cfg_z_pamieci()
    except Exception as e:  # pragma: no cover - baza
        print(f"[tgpanel] bot DM-ów nieczytelny: {e}")
        return ""
    klucz = dane.get("dm_bot") or ""
    return token_bota(dane, klucz) if klucz else ""


def _publiczny_bot(b: dict) -> dict:
    """Bot bez tokenu i sekretu — to, co wolno wysłać do przeglądarki."""
    return {k: b.get(k) for k in ("key", "label", "env", "source", "username",
                                   "tg_id", "name", "added_at", "added_by")} | {
        "token_ok": bool(b.get("token"))}


# --------------------------------------------------------------------------- #
#  Kanały                                                                     #
# --------------------------------------------------------------------------- #
def kanaly_env() -> list[dict]:
    """Kanały z env — tylko do odczytu, jak boty z env."""
    s = settings
    return [{**k, "source": "env"} for k in (
        {"key": "env:payouts", "title": "Payouts", "env": "TELEGRAM_CHAT_ID",
         "chat": s.telegram_chat_id},
        {"key": "env:leads", "title": "Leads", "env": "TELEGRAM_LEADS_CHAT_ID",
         "chat": s.telegram_leads_chat_id},
        {"key": "env:free_leads", "title": "Free leads", "env": "TELEGRAM_FREE_LEADS_CHAT_ID",
         "chat": s.telegram_free_leads_chat_id},
        {"key": "env:mgmt", "title": "Account Management", "env": "TELEGRAM_MGMT_CHAT_ID",
         "chat": s.telegram_mgmt_chat_id},
        {"key": "env:trackrecord", "title": "Track Record", "env": "TELEGRAM_TRACKRECORD_CHAT_ID",
         "chat": s.telegram_trackrecord_chat_id},
    ) if k["chat"]]


def kanaly(dane: dict) -> list[dict]:
    return kanaly_env() + [{**k, "source": "panel"} for k in dane.get("channels") or []]


def czat_kanalu(dane: dict, klucz: str) -> str:
    return next((k["chat"] for k in kanaly(dane) if k["key"] == klucz), "")


_LINK_POSTA = re.compile(r"t\.me/c/(\d+)(?:/\d+)?", re.I)
_LINK_PUBLICZNY = re.compile(r"(?:https?://)?t\.me/([A-Za-z]\w{3,31})(?:/\d+)?/?$", re.I)
_UCHWYT = re.compile(r"^@?([A-Za-z]\w{3,31})$")


def parsuj_czat(tekst: str) -> str:
    """`-100…` albo `@uchwyt` z tego, co admin wkleił. ValueError z podpowiedzią.

    Link zaproszenia (`t.me/+…`, `joinchat`) NIE zdradza numeru czatu i Bot API
    go nie rozwiąże — stąd prośba o link do dowolnego posta, który go zawiera.
    """
    t = (tekst or "").strip()
    if re.fullmatch(r"-100\d{5,}", t):
        return t
    if "t.me/+" in t or "joinchat" in t:
        raise ValueError("An invite link does not reveal the chat id. Right-click any post "
                         "in that channel → Copy link, and paste that (t.me/c/…/…).")
    if m := _LINK_POSTA.search(t):
        return "-100" + m.group(1)
    if m := _LINK_PUBLICZNY.fullmatch(t) or _LINK_PUBLICZNY.search(t):
        return "@" + m.group(1)
    if m := _UCHWYT.fullmatch(t):
        return "@" + m.group(1)
    raise ValueError("Paste a channel @username, a -100… id or a link to a post in it.")


def _ten_sam_czat(a: str, chat: dict) -> bool:
    """Czy czat (`{"id", "username"}`) to ten z konfiguracji.

    Konfiguracja bywa `@uchwytem` albo numerem, a czat z update'u ma oba;
    czat z naszej własnej wysyłki bywa samym tym, co stoi w env."""
    a = str(a or "").strip().lower()
    if not a:
        return False
    znane = {str(chat.get("id") or "").lower()}
    if chat.get("username"):
        znane.add("@" + str(chat["username"]).lower())
    return a in znane


def ostatni_post(chat: str) -> int:
    """Numer ostatniego posta publicznego kanału (z t.me/s). 0 = nie wiadomo."""
    if not str(chat).startswith("@"):
        return 0
    nazwa = chat[1:]
    try:
        req = urllib.request.Request(f"https://t.me/s/{nazwa}",
                                     headers={"User-Agent": "Mozilla/5.0 (panel)"})
        with urllib.request.urlopen(req, timeout=8) as odp:
            html_ = odp.read(600_000).decode("utf-8", "replace")
    except Exception as e:  # pragma: no cover - sieć
        print(f"[tgpanel] t.me/s/{nazwa}: {e}")
        return 0
    numery = [int(n) for n in re.findall(rf'data-post="{re.escape(nazwa)}/(\d+)"', html_, re.I)]
    return max(numery) if numery else 0


# --------------------------------------------------------------------------- #
#  Wywołania Bot API                                                          #
# --------------------------------------------------------------------------- #
def _api(metoda: str, pola: dict, token: str, plik=None) -> tuple[bool, str, dict]:
    return telegram._strzal_json(metoda, {k: str(v) for k, v in pola.items()},
                                 plik, None, token=token)


def get_me(token: str) -> dict:
    ok, powod, dane = _api("getMe", {}, token)
    return dane if ok else {"error": powod}


def uprawnienia(token: str, bot_tg_id: int, chat: str) -> dict:
    """Co bot może w kanale. `status` = administrator | creator | member | none | error."""
    ok, powod, dane = _api("getChatMember", {"chat_id": chat, "user_id": bot_tg_id}, token)
    if not ok:
        niema = any(s in powod.lower() for s in ("not found", "inaccessible", "kicked",
                                                  "not a member", "forbidden"))
        return {"status": "none" if niema else "error", "error": powod}
    status = dane.get("status") or "none"
    admin = status in ("administrator", "creator")
    return {"status": status,
            "can_post": bool(admin and (status == "creator" or dane.get("can_post_messages", True))),
            "can_edit": bool(admin and (status == "creator" or dane.get("can_edit_messages"))),
            "can_delete": bool(admin and (status == "creator" or dane.get("can_delete_messages")))}


def _webhook_stan(token: str, adres: str) -> dict:
    info = telegram.webhook_info(token=token)
    if info.get("error"):
        return {"state": "unknown", "error": info["error"]}
    url = info.get("url") or ""
    dozwolone = info.get("allowed_updates") or []
    braki = [u for u in POTRZEBNE_UPDATE if dozwolone and u not in dozwolone]
    stan = ("ok" if url.rstrip("/") == adres.rstrip("/") and not braki
            else "elsewhere" if url and url.rstrip("/") != adres.rstrip("/")
            else "none" if not url else "missing_updates")
    return {"state": stan, "url": url, "missing": braki,
            "pending": info.get("pending_update_count") or 0,
            "last_error": info.get("last_error_message") or ""}


def napraw_webhook(session, klucz: str, adres: str) -> tuple[bool, str]:
    """Kieruje webhook bota do nas, z jego sekretem i pełną listą update'ów."""
    dane = cfg(session)
    b = next((x for x in boty(dane) if x["key"] == klucz), None)
    if not b or not b["token"]:
        return False, "unknown bot"
    if not b["secret"]:
        return False, "this bot has no webhook secret configured"
    if not adres.startswith("https://"):
        return False, "APP_BASE_URL is not https — Telegram will not call it"
    return telegram.ustaw_webhook(adres, b["secret"], POTRZEBNE_UPDATE, token=b["token"])


# --------------------------------------------------------------------------- #
#  Weryfikacja: kto co może                                                   #
# --------------------------------------------------------------------------- #
def sprawdz(session, adres_webhooka: str) -> dict:
    """Pełna macierz bot × kanał + stan webhooków. Zapisywana do podglądu."""
    dane = cfg(session)
    lista = [b for b in boty(dane) if b["token"]]
    kan = kanaly(dane)

    def o_bocie(b):
        ja = get_me(b["token"])
        return b["key"], {"username": ja.get("username") or "", "tg_id": ja.get("id") or 0,
                          "error": ja.get("error") or "",
                          "webhook": _webhook_stan(b["token"], adres_webhooka)
                          if not ja.get("error") else {}}

    with ThreadPoolExecutor(max_workers=8) as ex:
        o_botach = dict(ex.map(o_bocie, lista))

    pary = [(b, k) for b in lista for k in kan if o_botach[b["key"]]["tg_id"]]

    def para(bk):
        b, k = bk
        return f'{b["key"]}|{k["key"]}', uprawnienia(b["token"], o_botach[b["key"]]["tg_id"], k["chat"])

    def tytul(k):
        for b in lista:
            ok, _, d = _api("getChat", {"chat_id": k["chat"]}, b["token"])
            if ok:
                return k["key"], {"title": d.get("title") or "", "username": d.get("username") or "",
                                  "id": d.get("id")}
        return k["key"], {}

    with ThreadPoolExecutor(max_workers=8) as ex:
        macierz = dict(ex.map(para, pary))
        tytuly = dict(ex.map(tytul, kan))

    wynik = {"at": _teraz().isoformat(), "bots": o_botach, "matrix": macierz, "channels": tytuly}
    _zapisz(session, KLUCZ_SPRAWDZENIE, wynik)
    # Świeża weryfikacja unieważnia też zapamiętany dostęp luster.
    stan = _wczytaj(session, KLUCZ_STAN, {})
    for s in stan.values():
        s.pop("access_at", None)
    _zapisz(session, KLUCZ_STAN, stan)
    session.commit()
    return wynik


# --------------------------------------------------------------------------- #
#  Zmiany do zatwierdzenia                                                    #
# --------------------------------------------------------------------------- #
AKCJE = ("add_bot", "remove_bot", "add_channel", "remove_channel",
         "set_mirror", "remove_mirror", "set_leads_backup", "set_dm_bot",
         "set_bot_on", "set_channel_on")


class ZlaZmiana(ValueError):
    """Zmiana, której nie da się nawet zaproponować — z opisem dla admina."""


def zrob_adminem(session, klucz_kanalu: str, uid: str) -> dict:
    """Admin panelu dostaje prawa admina na kanale — nadaje je bot, który sam je ma.

    Tokeny botów siedzą tylko na serwerze, a właściciel bywa poza kanałem, który
    prowadzi bot. Telegram pozwala botowi AWANSOWAĆ członka, ale nie dodać kogoś
    do kanału: kto jeszcze nie jest członkiem, dostaje jednorazowy link
    i klika przycisk drugi raz. Bot daje dokładnie te prawa, które sam ma."""
    dane = cfg(session)
    chat = czat_kanalu(dane, klucz_kanalu)
    if not chat:
        raise ZlaZmiana("Unknown channel")
    wybrany = None
    for b in boty(dane):
        if not b["token"]:
            continue
        ja = get_me(b["token"])
        if not ja.get("id"):
            continue
        ok, _, d = _api("getChatMember", {"chat_id": chat, "user_id": ja["id"]}, b["token"])
        if ok and d.get("status") == "administrator" and d.get("can_promote_members"):
            wybrany = (b["token"], ja.get("username") or "", d)
            break
    if not wybrany:
        raise ZlaZmiana("No bot on this channel has the “Add new admins” right")
    token, bot, prawa_bota = wybrany
    ok, _, czlonek = _api("getChatMember", {"chat_id": chat, "user_id": uid}, token)
    status = czlonek.get("status") if ok else "none"
    if status in ("creator", "administrator"):
        return {"status": "already", "bot": bot}
    # `can_be_edited` opisuje bota, a nie jest prawem do nadania.
    prawa = {k: "true" for k, v in prawa_bota.items()
             if k.startswith("can_") and k != "can_be_edited" and v is True}
    if status not in ("member", "restricted"):
        # Boty wchodzą do kanału WYŁĄCZNIE jako admini — link zaproszenia ich
        # nie wpuści. Najpierw więc awans wprost; dla człowieka spoza kanału
        # Telegram go odrzuci i wtedy zostaje jednorazowy link.
        ok, powod, _ = _api("promoteChatMember", {"chat_id": chat, "user_id": uid, **prawa}, token)
        if ok:
            return {"status": "promoted", "bot": bot, "rights": sorted(prawa)}
        if (czlonek.get("user") or {}).get("is_bot"):
            raise ZlaZmiana(
                f"Telegram did not let @{bot} add this bot ({powod}). A bot cannot join through "
                "an invite link — add it in the Telegram app: channel → Administrators → "
                "Add Admin → search the bot's @username.")
        ok, powod, link = _api("createChatInviteLink",
                               {"chat_id": chat, "member_limit": 1, "name": f"admin {uid}"[:32]},
                               token)
        if not ok:
            raise ZlaZmiana(f"Telegram refused the invite link: {powod}")
        return {"status": "join_first", "bot": bot, "invite_link": link.get("invite_link", "")}
    ok, powod, _ = _api("promoteChatMember", {"chat_id": chat, "user_id": uid, **prawa}, token)
    if not ok:
        raise ZlaZmiana(f"Telegram refused: {powod}")
    return {"status": "promoted", "bot": bot, "rights": sorted(prawa)}


def _int(v, od: int, do: int, nazwa: str) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ZlaZmiana(f"{nazwa} must be a whole number")
    if not od <= n <= do:
        raise ZlaZmiana(f"{nazwa} must be between {od} and {do}")
    return n


def _przygotuj(session, akcja: str, d: dict) -> tuple[dict, str]:
    """Walidacja i normalizacja — zwraca `(payload, opis)` szkicu."""
    dane = cfg(session)
    if akcja == "add_bot":
        token = str(d.get("token") or "").strip()
        if not re.fullmatch(r"\d{5,12}:[A-Za-z0-9_-]{30,}", token):
            raise ZlaZmiana("That does not look like a bot token (123456789:AA…).")
        if any(b["token"] == token for b in boty(dane)):
            raise ZlaZmiana("This bot is already configured.")
        ja = get_me(token)
        if ja.get("error") or not ja.get("is_bot"):
            raise ZlaZmiana("Telegram rejected the token: " + (ja.get("error") or "not a bot"))
        return ({"token": zaszyfruj(token), "username": ja.get("username") or "",
                 "tg_id": ja.get("id") or 0, "name": ja.get("first_name") or ""},
                f'Add bot @{ja.get("username")}')
    if akcja == "remove_bot":
        klucz = str(d.get("key") or "")
        b = next((x for x in boty(dane) if x["key"] == klucz), None)
        if not b:
            raise ZlaZmiana("Unknown bot.")
        if b["source"] == "env":
            raise ZlaZmiana(f'{b["label"]} comes from {b["env"]} — remove it in Vercel, not here.')
        return {"key": klucz}, f'Remove bot {b["label"]}'
    if akcja == "add_channel":
        try:
            chat = parsuj_czat(d.get("chat") or "")
        except ValueError as e:
            raise ZlaZmiana(str(e))
        if any(k["chat"] == chat for k in kanaly(dane)):
            raise ZlaZmiana("This channel is already on the list.")
        info = {}
        for b in boty(dane):
            if not b["token"]:
                continue
            ok, _, info = _api("getChat", {"chat_id": chat}, b["token"])
            if ok:
                break
            info = {}
        tytul = str(d.get("title") or "").strip() or info.get("title") or chat
        if info.get("id"):
            chat = str(info["id"])
        return ({"chat": chat, "title": tytul[:80], "username": info.get("username") or ""},
                f"Add channel {tytul}" + ("" if info else " (no bot can see it yet)"))
    if akcja == "remove_channel":
        klucz = str(d.get("key") or "")
        k = next((x for x in kanaly(dane) if x["key"] == klucz), None)
        if not k:
            raise ZlaZmiana("Unknown channel.")
        if k["source"] == "env":
            raise ZlaZmiana(f'{k["title"]} comes from {k["env"]} — change it in Vercel.')
        if any(klucz in (m.get("source"), m.get("target")) for m in dane["mirrors"]):
            raise ZlaZmiana("A mirror uses this channel — remove the mirror first.")
        return {"key": klucz}, f'Remove channel {k["title"]}'
    if akcja == "set_mirror":
        klucze_kan = {k["key"]: k for k in kanaly(dane)}
        zrodlo, cel = str(d.get("source") or ""), str(d.get("target") or "")
        if zrodlo not in klucze_kan or cel not in klucze_kan:
            raise ZlaZmiana("Pick both channels from the list.")
        if zrodlo == cel:
            raise ZlaZmiana("Source and target must be different channels.")
        klucze_botow = {b["key"] for b in boty(dane)}
        # Pusta lista = automat (patrz `_kolejnosc_botow`): który bot da radę,
        # ten kopiuje. Ręczna kolejność zostaje dla „Advanced".
        lista = [str(x) for x in (d.get("bots") or []) if str(x) in klucze_botow]
        lista = list(dict.fromkeys(lista))
        mid = str(d.get("id") or "") or secrets.token_hex(4)
        istnieje = any(m["id"] == mid for m in dane["mirrors"])
        if not istnieje and any(m["source"] == zrodlo and m["target"] == cel for m in dane["mirrors"]):
            raise ZlaZmiana("This mirror already exists — edit it instead.")
        p = {"id": mid, "source": zrodlo, "target": cel, "bots": lista,
             "per_day": _int(d.get("per_day", 4), 1, 96, "Posts per day"),
             "hour_from": _int(d.get("hour_from", 8), 0, 23, "Window start"),
             "hour_to": _int(d.get("hour_to", 22), 1, 24, "Window end"),
             "backlog_from": _int(d.get("backlog_from", 1), 1, 10_000_000, "First post"),
             "backlog_to": _int(d.get("backlog_to", 0), 0, 10_000_000, "Last post"),
             "live": bool(d.get("live", True)), "active": bool(d.get("active", True))}
        # Historia: `history` w uproszczonym formularzu. Koniec zakresu bierzemy
        # sami z publicznego archiwum kanału — admin nie musi znać numerów.
        if "history" in d:
            if not d.get("history"):
                p["backlog_to"] = 0
            elif not p["backlog_to"]:
                spr = (_wczytaj(session, KLUCZ_SPRAWDZENIE, None) or {}).get("channels") or {}
                kan = klucze_kan[zrodlo]
                uchwyt = (str(kan["chat"]) if str(kan["chat"]).startswith("@")
                          else "@" + (kan.get("username") or (spr.get(zrodlo) or {}).get("username") or ""))
                p["backlog_to"] = ostatni_post(uchwyt) if len(uchwyt) > 1 else 0
                if not p["backlog_to"]:
                    raise ZlaZmiana("Could not read the old channel's last post number — "
                                    "type it under Advanced, or untick the history.")
        if p["backlog_to"] and p["backlog_to"] < p["backlog_from"]:
            raise ZlaZmiana("Last post must not be before the first one.")
        opis = (f'{"Edit" if istnieje else "Add"} mirror {klucze_kan[zrodlo]["title"]} → '
                f'{klucze_kan[cel]["title"]}' + ("" if p["active"] else " (paused)"))
        return p, opis
    if akcja == "remove_mirror":
        mid = str(d.get("id") or "")
        if not any(m["id"] == mid for m in dane["mirrors"]):
            raise ZlaZmiana("Unknown mirror.")
        return {"id": mid}, "Remove mirror"
    if akcja == "set_leads_backup":
        klucz = str(d.get("bot") or "")
        if klucz and not any(b["key"] == klucz for b in boty(dane)):
            raise ZlaZmiana("Unknown bot.")
        nazwa = next((b["label"] for b in boty(dane) if b["key"] == klucz), "none")
        return {"bot": klucz}, f"Leads backup bot: {nazwa}"
    if akcja == "set_dm_bot":
        klucz = str(d.get("bot") or "")
        if klucz and not any(b["key"] == klucz for b in boty(dane)):
            raise ZlaZmiana("Unknown bot.")
        nazwa = next((b["label"] for b in boty(dane) if b["key"] == klucz), "main bot")
        return {"bot": klucz}, f"Admin DMs bot: {nazwa}"
    if akcja == "set_bot_on":
        klucz = str(d.get("key") or "")
        b = next((x for x in boty(dane) if x["key"] == klucz), None)
        if not b:
            raise ZlaZmiana("Unknown bot.")
        wl = bool(d.get("on"))
        return {"key": klucz, "on": wl}, f'{"Switch ON" if wl else "Switch OFF"} bot {b.get("username") and "@" + b["username"] or b["label"]}'
    if akcja == "set_channel_on":
        klucz = str(d.get("key") or "")
        k = next((x for x in kanaly(dane) if x["key"] == klucz), None)
        if not k:
            raise ZlaZmiana("Unknown channel.")
        wl = bool(d.get("on"))
        return {"key": klucz, "on": wl}, f'{"Switch ON" if wl else "Switch OFF"} channel {k["title"]}'
    raise ZlaZmiana("Unknown action.")


def zaproponuj(session, akcja: str, d: dict, kto: str) -> dict:
    if akcja not in AKCJE:
        raise ZlaZmiana("Unknown action.")
    payload, opis = _przygotuj(session, akcja, d or {})
    zmiany = _wczytaj(session, KLUCZ_ZMIANY, [])
    zmiana = {"id": secrets.token_hex(5), "action": akcja, "payload": payload,
              "summary": opis, "status": "pending", "by": kto, "at": _teraz().isoformat()}
    zmiany.insert(0, zmiana)
    _zapisz(session, KLUCZ_ZMIANY, zmiany[:HISTORIA_MAX])
    session.commit()
    return _publiczna_zmiana(zmiana)


def _publiczna_zmiana(z: dict) -> dict:
    p = dict(z.get("payload") or {})
    p.pop("token", None)
    return {**z, "payload": p}


def _zastosuj(session, z: dict, adres_webhooka: str) -> str:
    """Wprowadza zatwierdzoną zmianę. Zwraca notatkę do historii."""
    dane = cfg(session)
    p, akcja = z["payload"], z["action"]
    notatka = ""
    if akcja == "add_bot":
        token = odszyfruj(p["token"])
        if not token:
            raise ZlaZmiana("The stored token is unreadable — propose the bot again.")
        if any(b["token"] == token for b in boty(dane)):
            raise ZlaZmiana("This bot is already configured.")
        sekret = secrets.token_urlsafe(32)
        klucz = "db:" + (p.get("username") or str(p.get("tg_id")))
        dane["bots"].append({"key": klucz, "username": p.get("username"), "tg_id": p.get("tg_id"),
                             "name": p.get("name"), "token": p["token"],
                             "secret": zaszyfruj(sekret), "added_at": _teraz().isoformat(),
                             "added_by": z.get("by", "")})
        if adres_webhooka.startswith("https://"):
            ok, powod = telegram.ustaw_webhook(adres_webhooka, sekret, POTRZEBNE_UPDATE, token=token)
            notatka = "webhook set" if ok else f"webhook NOT set: {powod}"
        else:
            notatka = "webhook not set: APP_BASE_URL is not https"
    elif akcja == "remove_bot":
        b = next((x for x in boty(dane) if x["key"] == p["key"]), None)
        if b and b["token"]:
            ok, powod = telegram._strzal("deleteWebhook", {}, None, None, b["token"])
            notatka = "webhook removed" if ok else f"webhook not removed: {powod}"
        dane["bots"] = [x for x in dane["bots"] if x["key"] != p["key"]]
        dane["off_bots"] = [k for k in dane.get("off_bots") or [] if k != p["key"]]
        for m in dane["mirrors"]:
            if m["bots"]:
                m["bots"] = [k for k in m["bots"] if k != p["key"]]
        if dane["leads_backup"] == p["key"]:
            dane["leads_backup"] = ""
        if dane["dm_bot"] == p["key"]:
            dane["dm_bot"] = ""
    elif akcja == "add_channel":
        n = 1 + max([int(k["key"].split(":")[1]) for k in dane["channels"]
                     if k["key"].split(":")[1].isdigit()] or [0])
        dane["channels"].append({"key": f"db:{n}", **p, "added_at": _teraz().isoformat()})
    elif akcja == "remove_channel":
        if any(p["key"] in (m.get("source"), m.get("target")) for m in dane["mirrors"]):
            raise ZlaZmiana("A mirror uses this channel — remove the mirror first.")
        dane["channels"] = [k for k in dane["channels"] if k["key"] != p["key"]]
        dane["off_channels"] = [k for k in dane.get("off_channels") or [] if k != p["key"]]
    elif akcja == "set_mirror":
        stare = next((m for m in dane["mirrors"] if m["id"] == p["id"]), None)
        dane["mirrors"] = [m for m in dane["mirrors"] if m["id"] != p["id"]] + [p]
        stan = _wczytaj(session, KLUCZ_STAN, {})
        if (not stare or stare.get("source") != p["source"] or stare.get("target") != p["target"]
                or stare.get("backlog_from") != p["backlog_from"]):
            stan[p["id"]] = {"next_id": p["backlog_from"]}
        else:
            stan.setdefault(p["id"], {"next_id": p["backlog_from"]}).pop("access_at", None)
        _zapisz(session, KLUCZ_STAN, stan)
    elif akcja == "remove_mirror":
        dane["mirrors"] = [m for m in dane["mirrors"] if m["id"] != p["id"]]
        stan = _wczytaj(session, KLUCZ_STAN, {})
        stan.pop(p["id"], None)
        _zapisz(session, KLUCZ_STAN, stan)
        (session.query(TgCopy).filter(TgCopy.mirror == p["id"], TgCopy.status == "queued")
         .update({"status": "skipped", "error": "mirror removed"}))
    elif akcja == "set_leads_backup":
        dane["leads_backup"] = p["bot"]
    elif akcja == "set_dm_bot":
        dane["dm_bot"] = p["bot"]
    elif akcja in ("set_bot_on", "set_channel_on"):
        pole = "off_bots" if akcja == "set_bot_on" else "off_channels"
        off = [k for k in dane.get(pole) or [] if k != p["key"]]
        dane[pole] = off if p["on"] else off + [p["key"]]
        # Nowy zestaw botów lustra trzeba sprawdzić od nowa, nie za pół godziny.
        stan = _wczytaj(session, KLUCZ_STAN, {})
        for st in stan.values():
            st.pop("access_at", None)
        _zapisz(session, KLUCZ_STAN, stan)
    _zapisz(session, KLUCZ_CFG, dane)
    return notatka


def rozstrzygnij(session, zid: str, zatwierdz: bool, kto: str, adres_webhooka: str) -> dict:
    zmiany = _wczytaj(session, KLUCZ_ZMIANY, [])
    z = next((x for x in zmiany if x["id"] == zid), None)
    if not z:
        raise ZlaZmiana("Unknown change.")
    if z["status"] != "pending":
        raise ZlaZmiana(f'This change is already {z["status"]}.')
    z["decided_by"], z["decided_at"] = kto, _teraz().isoformat()
    if zatwierdz:
        try:
            z["note"] = _zastosuj(session, z, adres_webhooka)
            z["status"] = "approved"
        except ZlaZmiana as e:
            z["status"], z["note"] = "failed", str(e)
    else:
        z["status"] = "rejected"
    # Token zostaje w konfiguracji bota; w historii nie ma po co leżeć.
    z["payload"].pop("token", None)
    _zapisz(session, KLUCZ_ZMIANY, zmiany)
    session.commit()
    _uniewaznij_cache()
    return _publiczna_zmiana(z)


# --------------------------------------------------------------------------- #
#  Lustra: webhook → kolejka                                                  #
# --------------------------------------------------------------------------- #
def _lustra_zrodla(dane: dict, chat: dict) -> list[dict]:
    return [m for m in dane["mirrors"]
            if m.get("active") and m.get("live", True)
            and _ten_sam_czat(czat_kanalu(dane, m["source"]), chat)]


def z_kanalu(session, post: dict) -> int:
    """Nowy post na kanale źródłowym → wiersz `live` w kolejce każdego lustra."""
    dane = cfg(session)
    mid = post.get("message_id")
    if not isinstance(mid, int):
        return 0
    n = 0
    for m in _lustra_zrodla(dane, post.get("chat") or {}):
        # Post z zakresu historii skopiuje backlog — drugi wiersz dałby dubel.
        if m.get("backlog_to") and mid <= m["backlog_to"]:
            continue
        if session.query(TgCopy).filter(TgCopy.mirror == m["id"], TgCopy.source_msg == mid,
                                        TgCopy.kind.in_(("live", "backlog"))).first():
            continue
        session.add(TgCopy(mirror=m["id"], kind="live", source_msg=mid))
        n += 1
    session.commit()
    if n:
        _od_razu(session)
    return n


def _od_razu(session) -> None:
    """Kopia w tym samym żądaniu, w którym post wyszedł na stary kanał.

    Lustro ma działać jak wysyłka na oba kanały naraz, a tick z ruchu albo
    z crona potrafi przyjść za kilka godzin. Rytm i blokada zostają —
    gdy trwa odbudowa historii albo inna instancja trzyma blokadę, wiersz
    czeka na zwykły przebieg."""
    try:
        tick(session, skok=1)
    except Exception as e:  # pragma: no cover - wiersz i tak czeka w kolejce
        session.rollback()
        print(f"[tgpanel] kopia od razu nieudana: {e}")


def po_publikacji(session, chat: dict, message_id) -> int:
    """Post, który PTF sam wysłał na kanał źródłowy → kolejka luster.

    Webhook tu nie pomoże: Telegram nie przysyła botowi update'ów o jego
    WŁASNYCH postach, a payouty i kolejka treści wychodzą właśnie botem,
    który jest w starym kanale. Ten sam powód, dla którego Reach dostaje
    posty z `po_publikacji`, a nie z webhooka. Best-effort."""
    try:
        if not isinstance(message_id, int):
            return 0
        return z_kanalu(session, {"message_id": message_id, "chat": chat or {}})
    except Exception as e:  # pragma: no cover - publikacja już się odbyła
        session.rollback()
        print(f"[tgpanel] po publikacji: {e}")
        return 0


def edycja_po_publikacji(session, chat: dict, message_id, html_tresc: str,
                         podpis: bool) -> int:
    """Edycja posta z panelu PTF → ta sama zmiana na kopii. Best-effort."""
    try:
        if not isinstance(message_id, int):
            return 0
        dane = cfg(session)
        n = 0
        for m in _lustra_zrodla(dane, chat or {}):
            session.add(TgCopy(mirror=m["id"], kind="edit", source_msg=message_id,
                               payload=json.dumps({"html": html_tresc, "caption": podpis},
                                                  ensure_ascii=False)))
            n += 1
        session.commit()
        if n:
            _od_razu(session)
        return n
    except Exception as e:  # pragma: no cover
        session.rollback()
        print(f"[tgpanel] edycja po publikacji: {e}")
        return 0


def _tresc_edycji(post: dict, via: str) -> dict:
    tresc = {"via": via}
    if "text" in post:
        tresc.update(text=post["text"], entities=post.get("entities") or [])
        return tresc
    tresc.update(caption=post.get("caption") or "",
                 caption_entities=post.get("caption_entities") or [])
    for typ in ("photo", "video", "animation", "document", "audio"):
        if typ in post:
            obiekt = post[typ][-1] if typ == "photo" else post[typ]
            tresc["media"] = {"type": typ, "file_id": obiekt.get("file_id"),
                              "name": obiekt.get("file_name") or f"{typ}.bin"}
            break
    return tresc


def edycja_z_kanalu(session, post: dict, token_odbiorcy: str) -> int:
    """Edycja posta na źródle → wiersz `edit` (zastosowany przez tick)."""
    dane = cfg(session)
    mid = post.get("message_id")
    if not isinstance(mid, int):
        return 0
    via = next((b["key"] for b in boty(dane) if b["token"] == token_odbiorcy), "")
    n = 0
    for m in _lustra_zrodla(dane, post.get("chat") or {}):
        session.add(TgCopy(mirror=m["id"], kind="edit", source_msg=mid,
                           payload=json.dumps(_tresc_edycji(post, via), ensure_ascii=False)))
        n += 1
    session.commit()
    if n:
        _od_razu(session)
    return n


# --------------------------------------------------------------------------- #
#  Lustra: tick                                                               #
# --------------------------------------------------------------------------- #
def _zamek(session) -> bool:
    """Jedna instancja naraz — dwie z ruchu skopiowałyby ten sam post dwa razy."""
    row = session.get(AppSetting, KLUCZ_ZAMEK)
    if row is None:
        session.add(AppSetting(key=KLUCZ_ZAMEK, value="0"))
        try:
            session.commit()
        except Exception:
            session.rollback()
        row = session.get(AppSetting, KLUCZ_ZAMEK)
    stara = row.value or "0"
    try:
        zajety = float(stara) > time.time() - ZAMEK_SEK
    except ValueError:
        zajety = False
    if zajety:
        return False
    wynik = session.execute(update(AppSetting)
                            .where(AppSetting.key == KLUCZ_ZAMEK, AppSetting.value == stara)
                            .values(value=str(time.time())))
    session.commit()
    return wynik.rowcount == 1


def _zwolnij(session) -> None:
    session.execute(update(AppSetting).where(AppSetting.key == KLUCZ_ZAMEK).values(value="0"))
    session.commit()


def _w_oknie(m: dict, teraz: datetime) -> bool:
    od, do, h = m.get("hour_from", 0), m.get("hour_to", 24), teraz.hour
    return od <= h < do if od < do else (h >= od or h < do)


def _odstep_s(m: dict) -> float:
    od, do = m.get("hour_from", 0), m.get("hour_to", 24)
    godzin = (do - od) if od < do else (24 - od + do)
    return godzin * 3600 / max(1, int(m.get("per_day") or 1))


def _kolejnosc_botow(dane: dict, m: dict) -> list[str]:
    """Boty lustra w kolejności prób. Pusta lista w lustrze = automat: najpierw
    boty dodane w panelu (nasze), potem z env. Wyłączone odpadają zawsze."""
    off = set(dane.get("off_bots") or [])
    lista = m.get("bots") or ([b["key"] for b in boty(dane) if b["source"] == "panel"]
                              + [b["key"] for b in boty(dane) if b["source"] == "env"])
    return [k for k in lista if k not in off]


def _boty_z_dostepem(dane: dict, m: dict, s: dict) -> list[str]:
    """Boty lustra, które są adminem źródła i mogą pisać w celu (z cache)."""
    if s.get("access_at") and time.time() - s["access_at"] < DOSTEP_TTL_S:
        return s.get("access") or []
    zrodlo, cel = czat_kanalu(dane, m["source"]), czat_kanalu(dane, m["target"])
    wszystkie = {b["key"]: b for b in boty(dane)}
    dobre, powody = [], []
    for klucz in _kolejnosc_botow(dane, m):
        b = wszystkie.get(klucz)
        if not b or not b["token"]:
            powody.append(f"{klucz}: no token")
            continue
        ja = get_me(b["token"])
        if ja.get("error"):
            powody.append(f'{b["label"]}: {ja["error"]}')
            continue
        u_zrodla = uprawnienia(b["token"], ja["id"], zrodlo)
        u_celu = uprawnienia(b["token"], ja["id"], cel)
        if u_zrodla["status"] not in ("administrator", "creator"):
            powody.append(f'@{ja.get("username")}: not an admin of the source')
        elif not u_celu.get("can_post"):
            powody.append(f'@{ja.get("username")}: cannot post in the target')
        else:
            dobre.append(klucz)
    s["access"], s["access_at"] = dobre, time.time()
    s["access_error"] = "" if dobre else "; ".join(powody) or "no bot"
    return dobre


def _kopiuj(dane: dict, m: dict, s: dict, mid: int) -> tuple[str, int | None, str]:
    """`("sent"|"missing"|"error", nowy_id, bot_lub_powod)` — pierwszy bot, który da radę."""
    zrodlo, cel = czat_kanalu(dane, m["source"]), czat_kanalu(dane, m["target"])
    bledy = []
    for klucz in _boty_z_dostepem(dane, m, s):
        ok, powod, wynik = _api("copyMessage", {"chat_id": cel, "from_chat_id": zrodlo,
                                                "message_id": mid}, token_bota(dane, klucz))
        if ok:
            return "sent", wynik.get("message_id"), klucz
        if any(x in powod.lower() for x in _NIE_MA_POSTA):
            return "missing", None, powod
        bledy.append(powod)
        # Bot, który przestał móc, nie powinien być pierwszy w kolejnym przebiegu.
        s.pop("access_at", None)
    return "error", None, "; ".join(bledy) or s.get("access_error") or "no bot can copy"


def _edytuj(dane: dict, m: dict, kopia: TgCopy, tresc: dict) -> tuple[bool, str]:
    cel = czat_kanalu(dane, m["target"])
    token = token_bota(dane, kopia.bot)
    if not token:
        return False, "the bot that made the copy is gone"
    if "html" in tresc:
        if tresc.get("caption"):
            ok, powod, _ = _api("editMessageCaption", {
                "chat_id": cel, "message_id": kopia.target_msg,
                "caption": telegram.przytnij_html(tresc["html"], 1024), "parse_mode": "HTML"}, token)
        else:
            ok, powod, _ = _api("editMessageText", {
                "chat_id": cel, "message_id": kopia.target_msg,
                "text": telegram.przytnij_html(tresc["html"], 4096), "parse_mode": "HTML"}, token)
    elif "text" in tresc:
        ok, powod, _ = _api("editMessageText", {
            "chat_id": cel, "message_id": kopia.target_msg, "text": tresc["text"],
            "entities": json.dumps(tresc.get("entities") or [])}, token)
    elif tresc.get("media") and tresc.get("via"):
        dane_pliku = _pobierz_plik(token_bota(dane, tresc["via"]), tresc["media"]["file_id"])
        if dane_pliku is None:
            return False, "could not download the new media"
        media = {"type": tresc["media"]["type"], "media": "attach://plik",
                 "caption": tresc.get("caption") or "",
                 "caption_entities": tresc.get("caption_entities") or []}
        ok, powod, _ = _api("editMessageMedia", {
            "chat_id": cel, "message_id": kopia.target_msg, "media": json.dumps(media)},
            token, plik=("plik", tresc["media"]["name"], dane_pliku))
    else:
        ok, powod, _ = _api("editMessageCaption", {
            "chat_id": cel, "message_id": kopia.target_msg, "caption": tresc.get("caption") or "",
            "caption_entities": json.dumps(tresc.get("caption_entities") or [])}, token)
    if not ok and "not modified" in powod.lower():
        return True, ""
    return ok, powod


def _pobierz_plik(token: str, file_id: str) -> bytes | None:
    """Plik z update'u — `file_id` jest ważny tylko dla bota, który go dostał."""
    if not token or not file_id:
        return None
    ok, _, d = _api("getFile", {"file_id": file_id}, token)
    if not ok or not d.get("file_path"):
        return None
    try:
        with urllib.request.urlopen(f"{telegram.API}/file/bot{token}/{d['file_path']}",
                                    timeout=20) as odp:
            return odp.read(20 * 1024 * 1024)
    except Exception as e:  # pragma: no cover - sieć
        print(f"[tgpanel] pobranie pliku nieudane: {e}")
        return None


# --------------------------------------------------------------------------- #
#  Odświeżenie kopii w miejscu (plakaty Track Record)                         #
# --------------------------------------------------------------------------- #
# Plakaty Track Record są EDYTOWANE na starym kanale przez workflow w repo
# strony. Gdy edytuje bot, który jest tu botem głównym, Telegram nie przysyła
# nam `edited_channel_post` (bot nie dostaje update'ów o własnych zmianach),
# więc kopie zostałyby na starych liczbach. Odświeżamy je sami: forward
# świeżego posta do kanału docelowego daje `file_id` ważny dla TEGO bota,
# nim podmieniamy media i podpis w istniejącej kopii (zostaje przy swoich
# wyświetleniach), a forward od razu znika.
ODSWIEZ_CO_S = 24 * 3600


def _tresc_z_wiadomosci(msg: dict) -> dict:
    if "text" in msg:
        return {"text": msg["text"], "entities": msg.get("entities") or []}
    tresc = {"caption": msg.get("caption") or "",
             "caption_entities": msg.get("caption_entities") or []}
    for typ in ("photo", "video", "animation", "document", "audio"):
        if typ in msg:
            obiekt = msg[typ][-1] if typ == "photo" else msg[typ]
            tresc["media"] = {"type": typ, "file_id": obiekt.get("file_id")}
            break
    return tresc


def odswiez_kopie(session, mid: str, bot_klucz: str = "") -> dict:
    """Przepisuje każdą kopię lustra na aktualną wersję posta ze starego kanału.

    Edytować kopię może tylko bot, który ją wysłał — to on robi forward.
    `bot_klucz` (z panelu) wchodzi, gdy tamtego bota już nie ma, jest
    wyłączony albo admin wybrał innego: wtedy kopia powstaje na nowo wybranym
    botem, a stara znika."""
    dane = cfg(session)
    m = next((x for x in dane["mirrors"] if x["id"] == mid), None)
    if not m:
        raise ZlaZmiana("Unknown mirror.")
    zrodlo, cel = czat_kanalu(dane, m["source"]), czat_kanalu(dane, m["target"])
    off = set(dane.get("off_bots") or [])
    wybrany = bot_klucz if bot_klucz and bot_klucz not in off else ""
    raport = {"refreshed": 0, "recopied": 0, "failed": 0, "errors": []}
    kopie = (session.query(TgCopy)
             .filter(TgCopy.mirror == mid, TgCopy.status == "sent",
                     TgCopy.kind.in_(("backlog", "live")))
             .order_by(TgCopy.source_msg, TgCopy.id.desc()).all())
    ostatnie = {}
    for k in kopie:
        ostatnie.setdefault(k.source_msg, k)
    for src, kopia in sorted(ostatnie.items()):
        wlasciciel = kopia.bot if kopia.bot and kopia.bot not in off else ""
        if wybrany and wlasciciel and wybrany != wlasciciel:
            wlasciciel = ""
        token = token_bota(dane, wlasciciel) if wlasciciel else ""
        if token:
            ok, powod, msg = _api("forwardMessage", {"chat_id": cel, "from_chat_id": zrodlo,
                                                     "message_id": src,
                                                     "disable_notification": "true"}, token)
            if not ok:
                raport["failed"] += 1
                raport["errors"].append(f"#{src}: {powod}")
                continue
            try:
                tresc = _tresc_z_wiadomosci(msg)
                if "media" in tresc:
                    media = {"type": tresc["media"]["type"], "media": tresc["media"]["file_id"],
                             "caption": tresc["caption"],
                             "caption_entities": tresc["caption_entities"]}
                    ok, powod, _ = _api("editMessageMedia", {
                        "chat_id": cel, "message_id": kopia.target_msg,
                        "media": json.dumps(media)}, token)
                elif "text" in tresc:
                    ok, powod, _ = _api("editMessageText", {
                        "chat_id": cel, "message_id": kopia.target_msg, "text": tresc["text"],
                        "entities": json.dumps(tresc["entities"])}, token)
                else:
                    ok, powod, _ = _api("editMessageCaption", {
                        "chat_id": cel, "message_id": kopia.target_msg,
                        "caption": tresc["caption"],
                        "caption_entities": json.dumps(tresc["caption_entities"])}, token)
            finally:
                _api("deleteMessage", {"chat_id": cel, "message_id": msg.get("message_id")}, token)
            if ok or "not modified" in (powod or "").lower():
                raport["refreshed"] += 1
            else:
                raport["failed"] += 1
                raport["errors"].append(f"#{src}: {powod}")
            continue
        # Właściciela kopii nie ma albo admin wybrał innego bota: nowa kopia
        # wybranym botem, stara do kosza (admin z prawem kasowania może).
        m_proba = {**m, "bots": [wybrany]} if wybrany else m
        wynik = _kopiuj(dane, m_proba, {}, src)
        if wynik[0] != "sent":
            raport["failed"] += 1
            raport["errors"].append(f"#{src}: {wynik[2]}")
            continue
        _api("deleteMessage", {"chat_id": cel, "message_id": kopia.target_msg},
             token_bota(dane, wynik[2]))
        kopia.status, kopia.error = "skipped", "replaced by a fresh copy"
        _zapisz_kopie(session, m, "backlog", src, wynik)
        raport["recopied"] += 1
    stan = _wczytaj(session, KLUCZ_STAN, {})
    st = stan.setdefault(mid, {})
    st["refreshed_at"] = time.time()
    st.pop("refresh_at", None)
    st["refresh_result"] = (f'{raport["refreshed"]} refreshed, {raport["recopied"]} recopied, '
                            f'{raport["failed"]} failed')[:200]
    _zapisz(session, KLUCZ_STAN, stan)
    session.commit()
    return raport


def zaplanuj_odswiezenie(session, mid: str, za_min: int, bot_klucz: str = "") -> None:
    stan = _wczytaj(session, KLUCZ_STAN, {})
    st = stan.setdefault(mid, {})
    st["refresh_at"] = time.time() + max(0, za_min) * 60
    st["refresh_bot"] = bot_klucz
    _zapisz(session, KLUCZ_STAN, stan)
    session.commit()


def lustra_track_recordu(dane: dict) -> list[dict]:
    return [m for m in dane["mirrors"] if m["source"] == "env:trackrecord"]


def _zapisz_kopie(session, m: dict, kind: str, mid: int, wynik: tuple) -> None:
    stan, nowy, info = wynik
    session.add(TgCopy(mirror=m["id"], kind=kind, source_msg=mid,
                       status={"sent": "sent", "missing": "skipped"}.get(stan, "failed"),
                       target_msg=nowy, bot=info if stan == "sent" else "",
                       error="" if stan == "sent" else info[:300],
                       sent_at=_teraz() if stan == "sent" else None))


def _lustro(session, dane: dict, m: dict, s: dict, teraz: datetime,
            skok: int = SKOK_MAX) -> dict:
    raport = {"sent": 0, "edited": 0}
    historia_koniec = m.get("backlog_to") or 0
    w_historii = historia_koniec and s.get("next_id", 1) <= historia_koniec

    # 1) Historia — rytmem: jeden post na odstęp, tylko w oknie godzin.
    if w_historii:
        ostatni = s.get("last_at") or 0
        if _w_oknie(m, teraz) and time.time() - ostatni >= _odstep_s(m):
            for _ in range(skok):
                mid = s["next_id"]
                if mid > historia_koniec:
                    break
                wynik = _kopiuj(dane, m, s, mid)
                if wynik[0] == "error":
                    s["error"] = wynik[2][:300]
                    break
                s["next_id"] = mid + 1
                if wynik[0] == "sent":
                    _zapisz_kopie(session, m, "backlog", mid, wynik)
                    s["last_at"], s["error"] = time.time(), ""
                    raport["sent"] += 1
                    break
        return raport  # nowe posty czekają, aż historia dojdzie do końca

    # 2) Na żywo i edycje. Pojedynczy nowy post idzie od razu; gdy czeka ich
    # więcej (np. wypłaty z czasu odbudowy historii), obowiązuje ten sam rytm
    # co dla historii — inaczej kilkadziesiąt postów wyszłoby w kilka minut.
    # Edycje nie mają rytmu: poprawiają post, który już jest na kanale.
    kolejka = (session.query(TgCopy)
               .filter(TgCopy.mirror == m["id"], TgCopy.status == "queued")
               .order_by(TgCopy.id).limit(5).all())
    nowych = sum(1 for w in kolejka if w.kind == "live")
    rytm = nowych > 1
    for w in kolejka:
        if w.kind == "live":
            if rytm and (not _w_oknie(m, teraz)
                         or time.time() - (s.get("last_at") or 0) < _odstep_s(m)):
                break
            wynik = _kopiuj(dane, m, s, w.source_msg)
            if wynik[0] == "error":
                w.error, s["error"] = wynik[2][:300], wynik[2][:300]
                break
            w.status = "sent" if wynik[0] == "sent" else "skipped"
            w.target_msg, w.bot = wynik[1], wynik[2] if wynik[0] == "sent" else ""
            w.error, w.sent_at = ("" if wynik[0] == "sent" else wynik[2][:300]), _teraz()
            raport["sent"] += wynik[0] == "sent"
            s["error"] = ""
            if wynik[0] == "sent":
                s["last_at"] = time.time()
                if rytm:
                    break
        else:
            kopia = (session.query(TgCopy)
                     .filter(TgCopy.mirror == m["id"], TgCopy.source_msg == w.source_msg,
                             TgCopy.kind.in_(("backlog", "live")), TgCopy.status == "sent")
                     .order_by(TgCopy.id.desc()).first())
            if not kopia:
                w.status, w.error = "skipped", "no copy of this post yet"
                continue
            ok, powod = _edytuj(dane, m, kopia, json.loads(w.payload or "{}"))
            w.status, w.error, w.sent_at = ("sent" if ok else "failed"), powod[:300], _teraz()
            raport["edited"] += ok
    return raport


def tick(session, teraz: datetime | None = None, *, skok: int = SKOK_MAX) -> dict:
    """Jeden przebieg wszystkich aktywnych luster. Bezpieczny do wołania często."""
    dane = cfg(session)
    aktywne = [m for m in dane["mirrors"] if m.get("active")]
    if not aktywne:
        return {"sent": 0}
    if not _zamek(session):
        return {"sent": 0, "locked": True}
    teraz = teraz or _teraz()
    raport = {"sent": 0, "edited": 0}
    try:
        stan = _wczytaj(session, KLUCZ_STAN, {})
        for m in aktywne:
            s = stan.setdefault(m["id"], {"next_id": m.get("backlog_from", 1)})
            try:
                r = _lustro(session, dane, m, s, teraz, skok)
            except Exception as e:  # pragma: no cover - jedno lustro nie zatrzymuje reszty
                print(f"[tgpanel] lustro {m['id']}: {e}")
                s["error"] = str(e)[:300]
                continue
            raport["sent"] += r["sent"]
            raport["edited"] += r["edited"]
        _zapisz(session, KLUCZ_STAN, stan)
        session.commit()
        # Odświeżenia kopii: zaplanowane (po „Refresh track record") i dobowe
        # dla luster Track Recordu. Dopiero po historii — kopia musi istnieć.
        for m in aktywne:
            s = stan.get(m["id"]) or {}
            koniec = m.get("backlog_to") or 0
            if koniec and s.get("next_id", 1) <= koniec:
                continue
            teraz_s = time.time()
            zaplanowane = bool(s.get("refresh_at")) and teraz_s >= s["refresh_at"]
            if m["source"] == "env:trackrecord" and not s.get("refreshed_at"):
                # Świeże kopie są aktualne — zegar doby rusza od teraz, inaczej
                # pierwszy przebieg po historii od razu przepisywałby je drugi raz.
                stan.setdefault(m["id"], {})["refreshed_at"] = teraz_s
                _zapisz(session, KLUCZ_STAN, stan)
                session.commit()
                s = stan[m["id"]]
            dobowe = (m["source"] == "env:trackrecord"
                      and teraz_s - (s.get("refreshed_at") or teraz_s) >= ODSWIEZ_CO_S
                      and session.query(TgCopy).filter(TgCopy.mirror == m["id"],
                                                       TgCopy.status == "sent").first() is not None)
            if zaplanowane or dobowe:
                try:
                    r = odswiez_kopie(session, m["id"], s.get("refresh_bot") or "")
                    raport["refreshed"] = raport.get("refreshed", 0) + r["refreshed"] + r["recopied"]
                except Exception as e:  # pragma: no cover
                    session.rollback()
                    print(f"[tgpanel] odświeżenie {m['id']}: {e}")
                stan = _wczytaj(session, KLUCZ_STAN, {})
    finally:
        _zwolnij(session)
    return raport


# --------------------------------------------------------------------------- #
#  Widok dla panelu                                                           #
# --------------------------------------------------------------------------- #
def widok(session) -> dict:
    dane = cfg(session)
    stan = _wczytaj(session, KLUCZ_STAN, {})
    lustra = []
    for m in dane["mirrors"]:
        s = stan.get(m["id"], {})
        koniec = m.get("backlog_to") or 0
        nastepny = s.get("next_id", m.get("backlog_from", 1))
        kolejka = (session.query(TgCopy)
                   .filter(TgCopy.mirror == m["id"], TgCopy.status == "queued").count())
        skopiowane = (session.query(TgCopy)
                      .filter(TgCopy.mirror == m["id"], TgCopy.status == "sent").count())
        lustra.append({**m, "next_id": nastepny, "backlog_done": not koniec or nastepny > koniec,
                       "queued": kolejka, "copied": skopiowane, "error": s.get("error", ""),
                       "access": s.get("access"), "access_error": s.get("access_error", ""),
                       "last_at": datetime.fromtimestamp(s["last_at"], timezone.utc).isoformat()
                       if s.get("last_at") else None,
                       "gap_min": round(_odstep_s(m) / 60),
                       "refresh_at": datetime.fromtimestamp(s["refresh_at"], timezone.utc).isoformat()
                       if s.get("refresh_at") else None,
                       "refreshed_at": datetime.fromtimestamp(s["refreshed_at"], timezone.utc).isoformat()
                       if s.get("refreshed_at") else None,
                       "refresh_result": s.get("refresh_result", "")})
    ostatnie = (session.query(TgCopy).order_by(TgCopy.id.desc()).limit(40).all())
    zmiany = _wczytaj(session, KLUCZ_ZMIANY, [])
    return {"bots": [_publiczny_bot(b) for b in boty(dane)],
            "channels": kanaly(dane),
            "mirrors": lustra,
            "leads_backup": dane["leads_backup"],
            "dm_bot": dane["dm_bot"],
            "off_bots": dane.get("off_bots") or [],
            "off_channels": dane.get("off_channels") or [],
            "changes": [_publiczna_zmiana(z) for z in zmiany[:60]],
            "check": _wczytaj(session, KLUCZ_SPRAWDZENIE, None),
            "copies": [{"id": c.id, "mirror": c.mirror, "kind": c.kind, "source_msg": c.source_msg,
                        "target_msg": c.target_msg, "status": c.status, "bot": c.bot,
                        "error": c.error, "at": (c.sent_at or c.created_at).isoformat()
                        if (c.sent_at or c.created_at) else None} for c in ostatnie]}


def pomin_kopie(session, cid: int) -> bool:
    w = session.get(TgCopy, cid)
    if not w or w.status != "queued":
        return False
    w.status, w.error = "skipped", "skipped by admin"
    session.commit()
    return True


def przesun_historie(session, mid: str, next_id: int) -> bool:
    """Ręczne przestawienie kursora historii (np. pominięcie dziury)."""
    dane = cfg(session)
    if not any(m["id"] == mid for m in dane["mirrors"]):
        return False
    stan = _wczytaj(session, KLUCZ_STAN, {})
    stan.setdefault(mid, {})["next_id"] = max(1, int(next_id))
    _zapisz(session, KLUCZ_STAN, stan)
    session.commit()
    return True
