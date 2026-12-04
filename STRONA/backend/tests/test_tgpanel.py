"""Panel botów Telegrama: boty z panelu, zatwierdzanie zmian, lustra kanałów, zapas leadów.

Telegram jest tu udawany na poziomie transportu — po tokenie w URL-u widać,
KTÓRY bot pytał, więc da się odtworzyć to, na czym cała konstrukcja stoi:
`copyMessage` działa wyłącznie botem, który jest adminem OBU kanałów, a bot
spoza źródła dostaje ten sam błąd, co przy skasowanym poście.
"""
import json
import os
import tempfile
import urllib.parse
from datetime import datetime, timezone

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import telegram, tgpanel  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AppSetting, TgCopy  # noqa: E402

init_db()
client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ.get("ADMIN_TOKEN", "tajny-token")}

TOKEN_GLOWNY = "111111:" + "G" * 35       # stary bot — admin starych kanałów
TOKEN_NOWY = "333333:" + "N" * 35         # nasz bot — admin nowych kanałów
SEKRET_GLOWNY = "sekret-glowny"
STARY = "-1001000000001"
NOWY = "-1002000000002"
CZAT_LEADOW = "-1003000000003"


class FalszywyTelegram:
    def __init__(self):
        self.boty = {TOKEN_GLOWNY: (111111, "fxpassing2bot"), TOKEN_NOWY: (333333, "forexpassingbot")}
        # (token, czat) -> status
        self.czlonkostwo = {(TOKEN_GLOWNY, STARY): "administrator",
                            (TOKEN_NOWY, NOWY): "administrator"}
        self.posty = {STARY: {1: "a", 3: "c", 4: "d", 9: "i"}}
        self.wywolania = []
        self.odmowa = set()     # tokeny, którym wysyłka do leadów ma się nie udać
        self.nastepny = 500

    def __call__(self, url, body, content_type):
        token = url.split("/bot", 1)[1].split("/", 1)[0]
        metoda = url.rsplit("/", 1)[1]
        pola = self._pola(body, content_type)
        self.wywolania.append((token, metoda, pola))
        if token not in self.boty:
            return 401, b'{"ok":false,"description":"Unauthorized"}'
        bid, nazwa = self.boty[token]
        if metoda == "getMe":
            return self._ok({"id": bid, "is_bot": True, "username": nazwa, "first_name": nazwa})
        if metoda == "getChatMember":
            st = self.czlonkostwo.get((token, pola["chat_id"]))
            if not st:
                return 400, b'{"ok":false,"description":"Bad Request: chat not found"}'
            return self._ok({"status": st, "can_post_messages": True, "can_edit_messages": True})
        if metoda == "getChat":
            if (token, pola["chat_id"]) not in self.czlonkostwo:
                return 400, b'{"ok":false,"description":"Bad Request: chat not found"}'
            return self._ok({"id": int(pola["chat_id"]), "title": "Kanal " + pola["chat_id"][-1]})
        if metoda == "copyMessage":
            zrodlo, mid = pola["from_chat_id"], int(pola["message_id"])
            if ((token, zrodlo) not in self.czlonkostwo
                    or mid not in self.posty.get(zrodlo, {})):
                return 400, b'{"ok":false,"description":"Bad Request: message to copy not found"}'
            if (token, pola["chat_id"]) not in self.czlonkostwo:
                return 403, b'{"ok":false,"description":"Forbidden: bot is not a member of the channel chat"}'
            self.nastepny += 1
            self.posty.setdefault(pola["chat_id"], {})[self.nastepny] = self.posty[zrodlo][mid]
            return self._ok({"message_id": self.nastepny})
        if metoda == "forwardMessage":
            zrodlo, mid = pola["from_chat_id"], int(pola["message_id"])
            if ((token, zrodlo) not in self.czlonkostwo
                    or mid not in self.posty.get(zrodlo, {})):
                return 400, b'{"ok":false,"description":"Bad Request: message to forward not found"}'
            self.nastepny += 1
            return self._ok({"message_id": self.nastepny, "chat": {"id": int(pola["chat_id"])},
                             "photo": [{"file_id": f"F{mid}-{token[:6]}"}],
                             "caption": "nowy " + self.posty[zrodlo][mid]})
        if metoda in ("editMessageMedia", "deleteMessage"):
            if token in self.odmowa:
                return 400, b'{"ok":false,"description":"Bad Request: message can\'t be edited"}'
            return self._ok(True)
        if metoda in ("setWebhook", "deleteWebhook", "editMessageText", "editMessageCaption",
                      "answerCallbackQuery"):
            if metoda.startswith("edit") and token in self.odmowa:
                return 400, b'{"ok":false,"description":"Bad Request: message can\'t be edited"}'
            return self._ok(True)
        if metoda == "getWebhookInfo":
            return self._ok({"url": "", "allowed_updates": []})
        if metoda == "sendMessage":
            if token in self.odmowa:
                return 403, b'{"ok":false,"description":"Forbidden: bot was kicked"}'
            self.nastepny += 1
            return self._ok({"message_id": self.nastepny,
                             "chat": {"id": int(pola["chat_id"]) if str(pola.get("chat_id", "")).lstrip("-").isdigit() else 0}})
        return 400, b'{"ok":false,"description":"unknown method"}'

    @staticmethod
    def _ok(wynik):
        return 200, json.dumps({"ok": True, "result": wynik}).encode()

    @staticmethod
    def _pola(body, content_type):
        if content_type.startswith("multipart"):
            granica = content_type.split("boundary=")[1]
            pola = {}
            for czesc in body.split(("--" + granica).encode()):
                if b'name="' not in czesc:
                    continue
                naglowek, _, tresc = czesc.partition(b"\r\n\r\n")
                nazwa = naglowek.split(b'name="')[1].split(b'"')[0].decode()
                pola[nazwa] = tresc.rstrip(b"\r\n").decode("utf-8", "replace")
            return pola
        try:
            return json.loads(body or b"{}")
        except Exception:
            return dict(urllib.parse.parse_qsl(body.decode()))

    def ile(self, metoda, token=None):
        return sum(1 for t, m, _ in self.wywolania if m == metoda and (token is None or t == token))


@pytest.fixture
def tg(monkeypatch):
    u = get_settings()
    monkeypatch.setattr(u, "telegram_bot_token", TOKEN_GLOWNY, raising=False)
    monkeypatch.setattr(u, "telegram_webhook_secret", SEKRET_GLOWNY, raising=False)
    monkeypatch.setattr(u, "telegram_chat_id", "", raising=False)
    monkeypatch.setattr(u, "telegram_leads_chat_id", CZAT_LEADOW, raising=False)
    monkeypatch.setattr(u, "telegram_leads_bot_token", "", raising=False)
    monkeypatch.setattr(u, "telegram_free_leads_chat_id", "", raising=False)
    monkeypatch.setattr(u, "telegram_free_leads_bot_token", "", raising=False)
    monkeypatch.setattr(u, "telegram_mgmt_chat_id", "", raising=False)
    monkeypatch.setattr(u, "telegram_trackrecord_chat_id", "", raising=False)
    monkeypatch.setattr(u, "app_base_url", "https://example.test", raising=False)
    falszywy = FalszywyTelegram()
    monkeypatch.setattr(telegram, "_urllib_transport", falszywy)
    telegram._BOT_ID.clear()
    s = SessionLocal()
    for klucz in (tgpanel.KLUCZ_CFG, tgpanel.KLUCZ_ZMIANY, tgpanel.KLUCZ_STAN,
                  tgpanel.KLUCZ_SPRAWDZENIE, tgpanel.KLUCZ_ZAMEK):
        row = s.get(AppSetting, klucz)
        if row:
            s.delete(row)
    s.query(TgCopy).delete()
    s.commit()
    s.close()
    tgpanel._uniewaznij_cache()
    yield falszywy
    tgpanel._uniewaznij_cache()


def _zaproponuj(akcja, dane):
    r = client.post("/api/admin/tg-panel/changes", headers=ADMIN,
                    json={"action": akcja, "data": dane})
    assert r.status_code == 200, r.text
    return r.json()


def _zatwierdz(z):
    r = client.post(f"/api/admin/tg-panel/changes/{z['id']}/approve", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _uklad(tg, *, per_day=96, okno=(0, 24), backlog_to=10):
    """Bot nowy z panelu + nowy kanał + lustro STARY → NOWY."""
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    _zatwierdz(_zaproponuj("add_channel", {"chat": STARY, "title": "Stary"}))
    _zatwierdz(_zaproponuj("add_channel", {"chat": NOWY, "title": "Nowy"}))
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    k = {c["title"]: c["key"] for c in widok["channels"]}
    lustro = _zatwierdz(_zaproponuj("set_mirror", {
        "source": k["Stary"], "target": k["Nowy"], "bots": ["db:forexpassingbot", "env:main"],
        "per_day": per_day, "hour_from": okno[0], "hour_to": okno[1],
        "backlog_from": 1, "backlog_to": backlog_to}))
    return lustro, k


# --------------------------------------------------------------------------- #
#  Kanały i parsowanie                                                        #
# --------------------------------------------------------------------------- #
def test_parsuj_czat_z_linku_posta_i_uchwytu():
    assert tgpanel.parsuj_czat("https://t.me/c/5675106945/3") == "-1005675106945"
    assert tgpanel.parsuj_czat("-1005675106945") == "-1005675106945"
    assert tgpanel.parsuj_czat("@forex_passing") == "@forex_passing"
    assert tgpanel.parsuj_czat("https://t.me/forex_passing/48") == "@forex_passing"


def test_link_zaproszenia_prosi_o_link_posta():
    with pytest.raises(ValueError, match="Copy link"):
        tgpanel.parsuj_czat("https://t.me/+4AOabmhyxeQ2Yzg0")


# --------------------------------------------------------------------------- #
#  Zatwierdzanie                                                              #
# --------------------------------------------------------------------------- #
def test_zmiana_czeka_na_zatwierdzenie(tg):
    z = _zaproponuj("add_channel", {"chat": NOWY, "title": "Nowy"})
    assert z["status"] == "pending"
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    assert not any(c["chat"] == NOWY for c in widok["channels"])
    _zatwierdz(z)
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    assert any(c["chat"] == NOWY for c in widok["channels"])
    assert widok["changes"][0]["status"] == "approved"


def test_odrzucona_zmiana_nic_nie_zmienia(tg):
    z = _zaproponuj("add_channel", {"chat": NOWY, "title": "Nowy"})
    r = client.post(f"/api/admin/tg-panel/changes/{z['id']}/reject", headers=ADMIN)
    assert r.json()["status"] == "rejected"
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    assert not any(c["chat"] == NOWY for c in widok["channels"])
    # Drugi raz rozstrzygnąć się nie da.
    assert client.post(f"/api/admin/tg-panel/changes/{z['id']}/approve", headers=ADMIN).status_code == 400


def test_bez_admina_nie_ma_wstepu(tg):
    assert client.get("/api/admin/tg-panel").status_code in (401, 403)
    assert client.post("/api/admin/tg-panel/changes",
                       json={"action": "add_channel", "data": {"chat": NOWY}}).status_code in (401, 403)


# --------------------------------------------------------------------------- #
#  Boty                                                                       #
# --------------------------------------------------------------------------- #
def test_dodanie_bota_szyfruje_token_i_ustawia_webhook(tg):
    z = _zaproponuj("add_bot", {"token": TOKEN_NOWY})
    assert "Add bot @forexpassingbot" == z["summary"]
    assert "token" not in z["payload"]
    _zatwierdz(z)
    assert tg.ile("setWebhook", TOKEN_NOWY) == 1
    s = SessionLocal()
    surowe = s.get(AppSetting, tgpanel.KLUCZ_CFG).value + s.get(AppSetting, tgpanel.KLUCZ_ZMIANY).value
    s.close()
    assert TOKEN_NOWY not in surowe
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).text
    assert TOKEN_NOWY not in widok
    assert "forexpassingbot" in widok


def test_webhook_przyjmuje_sekret_bota_z_panelu(tg):
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    sekret = next(json.loads(p["secret_token"]) if p["secret_token"].startswith('"') else p["secret_token"]
                  for t, m, p in tg.wywolania if m == "setWebhook" and t == TOKEN_NOWY)
    r = client.post("/api/telegram/webhook", json={"update_id": 1},
                    headers={"X-Telegram-Bot-Api-Secret-Token": sekret})
    assert r.status_code == 200
    r = client.post("/api/telegram/webhook", json={"update_id": 1},
                    headers={"X-Telegram-Bot-Api-Secret-Token": "zly"})
    assert r.status_code == 401


def test_zly_token_odrzucony_przed_szkicem(tg):
    r = client.post("/api/admin/tg-panel/changes", headers=ADMIN,
                    json={"action": "add_bot", "data": {"token": "999999:" + "X" * 35}})
    assert r.status_code == 400
    assert "rejected" in r.json()["detail"]


def test_bota_z_env_nie_da_sie_usunac_z_panelu(tg):
    r = client.post("/api/admin/tg-panel/changes", headers=ADMIN,
                    json={"action": "remove_bot", "data": {"key": "env:main"}})
    assert r.status_code == 400
    assert "TELEGRAM_BOT_TOKEN" in r.json()["detail"]


def test_usuniecie_bota_zdejmuje_webhook_i_go_z_luster(tg):
    lustro, _ = _uklad(tg)
    _zatwierdz(_zaproponuj("remove_bot", {"key": "db:forexpassingbot"}))
    assert tg.ile("deleteWebhook", TOKEN_NOWY) == 1
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    assert widok["mirrors"][0]["bots"] == ["env:main"]


# --------------------------------------------------------------------------- #
#  Lustra                                                                     #
# --------------------------------------------------------------------------- #
def _tick():
    s = SessionLocal()
    try:
        return tgpanel.tick(s)
    finally:
        s.close()


def test_bez_bota_z_dostepem_do_obu_stron_nic_nie_idzie(tg):
    _uklad(tg)
    assert _tick()["sent"] == 0
    widok = client.get("/api/admin/tg-panel", headers=ADMIN).json()
    m = widok["mirrors"][0]
    assert "not an admin of the source" in m["access_error"]
    assert m["next_id"] == 1          # kursor stoi, nic nie zostało „pominięte"


def test_historia_jeden_post_na_przebieg_pomija_dziury(tg, monkeypatch):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg)
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    assert _tick()["sent"] == 1                     # post 1
    assert _tick()["sent"] == 1                     # 2 nie ma, więc post 3
    s = SessionLocal()
    wyslane = [c.source_msg for c in s.query(TgCopy).filter(TgCopy.status == "sent").order_by(TgCopy.id)]
    s.close()
    assert wyslane == [1, 3]
    # Kopiował bot pierwszy na liście, nie stary.
    assert tg.ile("copyMessage", TOKEN_GLOWNY) == 0


def test_rytm_trzyma_odstep(tg):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, per_day=1)
    assert _tick()["sent"] == 1
    assert _tick()["sent"] == 0                     # następny dopiero za dobę


def test_poza_oknem_godzin_historia_czeka(tg):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    teraz = datetime.now(timezone.utc).hour
    _uklad(tg, okno=((teraz + 2) % 24, (teraz + 3) % 24 or 24))
    assert _tick()["sent"] == 0


def test_nowy_post_czeka_az_historia_dojdzie_do_konca(tg, monkeypatch):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, backlog_to=4)
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    tg.posty[STARY][20] = "nowy"
    r = client.post("/api/telegram/webhook",
                    json={"update_id": 5, "channel_post": {"message_id": 20,
                                                           "chat": {"id": int(STARY), "type": "channel"}}},
                    headers={"X-Telegram-Bot-Api-Secret-Token": SEKRET_GLOWNY})
    assert r.status_code == 200
    kolejnosc = []
    for _ in range(6):
        _tick()
    s = SessionLocal()
    kolejnosc = [c.source_msg for c in s.query(TgCopy).filter(TgCopy.status == "sent").order_by(TgCopy.sent_at, TgCopy.id)]
    s.close()
    assert kolejnosc == [1, 3, 4, 20]


def test_edycja_na_starym_kanale_przechodzi_na_kopie(tg, monkeypatch):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, backlog_to=1)
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    _tick()
    client.post("/api/telegram/webhook",
                json={"update_id": 6, "edited_channel_post": {
                    "message_id": 1, "chat": {"id": int(STARY), "type": "channel"},
                    "text": "poprawione", "entities": [{"type": "bold", "offset": 0, "length": 3}]}},
                headers={"X-Telegram-Bot-Api-Secret-Token": SEKRET_GLOWNY})
    # Edycja idzie na kopię od razu, w tym samym żądaniu — bez czekania na tick.
    assert tg.ile("editMessageText") == 1
    assert _tick()["edited"] == 0
    edycja = next(p for t, m, p in tg.wywolania if m == "editMessageText")
    assert edycja["text"] == "poprawione"
    assert edycja["chat_id"] == NOWY


def test_dwie_instancje_naraz_nie_kopiuja_podwojnie(tg, monkeypatch):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg)
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    s = SessionLocal()
    assert tgpanel._zamek(s)          # pierwsza instancja trzyma blokadę
    assert _tick() == {"sent": 0, "locked": True}
    tgpanel._zwolnij(s)
    s.close()
    assert _tick()["sent"] == 1


# --------------------------------------------------------------------------- #
#  Zapas leadów                                                               #
# --------------------------------------------------------------------------- #
def test_karta_leada_idzie_zapasem_gdy_glowny_odmawia(tg, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_leads_bot_token", TOKEN_NOWY, raising=False)
    _zatwierdz(_zaproponuj("set_leads_backup", {"bot": "env:main"}))
    tg.odmowa.add(TOKEN_NOWY)
    ok, powod, mid = telegram.send_lead_alert(1, "lead")
    assert ok and mid
    assert tg.ile("sendMessage", TOKEN_NOWY) == 1 and tg.ile("sendMessage", TOKEN_GLOWNY) == 1
    # Edycja karty wysłanej przez zapas też trafia w zapas.
    ok, _ = telegram.edit_lead_message(CZAT_LEADOW, mid, "nowa treść")
    assert ok


def test_dm_admina_idzie_nowym_botem_a_bez_starta_starym(tg):
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    _zatwierdz(_zaproponuj("set_dm_bot", {"bot": "db:forexpassingbot"}))
    assert telegram.send_dm(42, "kod 123")[0]
    assert tg.ile("sendMessage", TOKEN_NOWY) == 1 and tg.ile("sendMessage", TOKEN_GLOWNY) == 0
    # Admin nie kliknął Start u nowego bota → kod i tak dochodzi starym.
    tg.odmowa.add(TOKEN_NOWY)
    assert telegram.send_dm(42, "kod 456")[0]
    assert tg.ile("sendMessage", TOKEN_GLOWNY) == 1


def test_odpowiedz_na_start_zostaje_przy_bocie_ktory_dostal_start(tg):
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    _zatwierdz(_zaproponuj("set_dm_bot", {"bot": "db:forexpassingbot"}))
    telegram.send_dm(42, "linked", token=TOKEN_GLOWNY)
    assert tg.ile("sendMessage", TOKEN_NOWY) == 0


def test_skrypty_admina_nie_deklaruja_tej_samej_nazwy_dwa_razy():
    """Klasyczne skrypty dzielą jeden zasięg globalny: drugie `let x` w innym
    pliku wywraca CAŁY ten plik („Identifier has already been declared"),
    a panel botów po cichu znika z zakładki. Tak było z `_tgp` w pierwszym
    wdrożeniu — prefiks zajmował już edytor postów w admin-panel.js."""
    import re
    from pathlib import Path
    baza = Path(__file__).resolve().parents[1]
    szablon = (baza / "templates" / "dashboard.html").read_text(encoding="utf-8")
    pliki = re.findall(r'src="/static/js/(admin[\w-]*\.js)', szablon)
    assert "admin-tg-bots.js" in pliki
    deklaracja = re.compile(r"^(?:async\s+)?function\s+([\w$]+)|^(?:let|const|var)\s+(.+?)(?:;|$)", re.M)
    widziane = {}
    for plik in pliki:
        for m in deklaracja.finditer((baza / "static" / "js" / plik).read_text(encoding="utf-8")):
            if m.group(1):
                nazwy = [m.group(1)]
            else:
                # `let a={},b=null` — nazwy przed `=` na najwyższym poziomie listy.
                nazwy = re.findall(r"(?:^|,)\s*([\w$]+)\s*=", m.group(2))
            for n in nazwy:
                assert widziane.setdefault(n, plik) == plik, f"{n}: {widziane[n]} i {plik}"


def test_bez_zapasu_odmowa_zostaje_odmowa(tg, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_leads_bot_token", TOKEN_NOWY, raising=False)
    tg.odmowa.add(TOKEN_NOWY)
    ok, powod, _ = telegram.send_lead_alert(1, "lead")
    assert not ok and "kicked" in powod
    assert tg.ile("sendMessage", TOKEN_GLOWNY) == 0


# --------------------------------------------------------------------------- #
#  Posty, które PTF publikuje sam                                             #
# --------------------------------------------------------------------------- #
def test_post_z_kolejki_trafia_do_lustra_bez_webhooka(tg, monkeypatch):
    """Telegram nie przysyła botowi update'ów o jego własnych postach — kolejka
    treści musi sama zgłosić lustru, że coś wyszło."""
    from app import contentbot
    from app.models import ChannelPost
    monkeypatch.setattr(get_settings(), "telegram_mgmt_chat_id", STARY, raising=False)
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    _zatwierdz(_zaproponuj("add_channel", {"chat": NOWY, "title": "Nowy"}))
    k = {c["title"]: c["key"] for c in client.get("/api/admin/tg-panel", headers=ADMIN).json()["channels"]}
    _zatwierdz(_zaproponuj("set_mirror", {"source": "env:mgmt", "target": k["Nowy"],
                                          "bots": ["env:main"], "backlog_to": 0}))
    s = SessionLocal()
    post = ChannelPost(channel="mgmt", kind="text", body="Welcome to the channel", status="approved")
    s.add(post)
    s.commit()
    wynik = contentbot.opublikuj(s, post, transport_tg=tg)
    assert wynik.get("posted") is not False, wynik
    kolejka = s.query(TgCopy).filter(TgCopy.kind == "live").all()
    assert [w.source_msg for w in kolejka] == [post.message_id]
    s.close()


def test_kilka_nowych_postow_wychodzi_rytmem(tg):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, per_day=1, backlog_to=0)
    s = SessionLocal()
    m = tgpanel.cfg(s)["mirrors"][0]
    for mid in (3, 4, 9):
        s.add(TgCopy(mirror=m["id"], kind="live", source_msg=mid))
    s.commit()
    s.close()
    assert _tick()["sent"] == 1
    assert _tick()["sent"] == 0       # dwa czekają — następny po odstępie


def test_pojedynczy_nowy_post_idzie_od_razu(tg):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, per_day=1, backlog_to=1)
    s = SessionLocal()
    m = tgpanel.cfg(s)["mirrors"][0]
    s.close()
    assert _tick()["sent"] == 1       # historia: post 1
    s = SessionLocal()
    s.add(TgCopy(mirror=m["id"], kind="live", source_msg=9))
    s.commit()
    s.close()
    assert _tick()["sent"] == 1       # jeden nowy — bez czekania na odstęp



# --------------------------------------------------------------------------- #
#  Odświeżenie kopii Track Recordu                                            #
# --------------------------------------------------------------------------- #
def _lustro_track_recordu(tg, monkeypatch, backlog_to=4):
    """Stary kanał = env:trackrecord, nowy = kanał z panelu, @forexpassingbot w obu."""
    monkeypatch.setattr(get_settings(), "telegram_trackrecord_chat_id", STARY, raising=False)
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _zatwierdz(_zaproponuj("add_bot", {"token": TOKEN_NOWY}))
    _zatwierdz(_zaproponuj("add_channel", {"chat": NOWY, "title": "Nowy TR"}))
    k = {c["title"]: c["key"] for c in client.get("/api/admin/tg-panel", headers=ADMIN).json()["channels"]}
    _zatwierdz(_zaproponuj("set_mirror", {"source": "env:trackrecord", "target": k["Nowy TR"],
                                          "per_day": 96, "hour_from": 0, "hour_to": 24,
                                          "backlog_from": 1, "backlog_to": backlog_to}))
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    for _ in range(4):
        _tick()
    s = SessionLocal()
    m = tgpanel.cfg(s)["mirrors"][0]
    s.close()
    return m


def test_odswiezenie_kopii_podmienia_plakat_w_miejscu(tg, monkeypatch):
    m = _lustro_track_recordu(tg, monkeypatch)
    przed = tg.ile("copyMessage")
    r = client.post("/api/admin/trackrecord/refresh", headers=ADMIN,
                    json={"site": False, "copies": [m["id"]]})
    assert r.status_code == 200, r.text
    wynik = r.json()["copies"][m["id"]]
    assert wynik["refreshed"] == 3 and wynik["failed"] == 0      # posty 1, 3, 4
    # W miejscu: zero nowych kopii, trzy podmiany mediów tym samym botem,
    # a każdy pomocniczy forward od razu skasowany.
    assert tg.ile("copyMessage") == przed
    media = [(t, p) for t, mt, p in tg.wywolania if mt == "editMessageMedia"]
    assert len(media) == 3 and all(t == TOKEN_NOWY for t, _ in media)
    assert json.loads(media[0][1]["media"])["media"].startswith("F1-")
    assert tg.ile("deleteMessage") == tg.ile("forwardMessage") == 3


def test_odswiezenie_innym_botem_robi_nowa_kopie(tg, monkeypatch):
    m = _lustro_track_recordu(tg, monkeypatch, backlog_to=1)
    tg.czlonkostwo[(TOKEN_GLOWNY, NOWY)] = "administrator"
    r = client.post("/api/admin/trackrecord/refresh", headers=ADMIN,
                    json={"site": False, "copies": [m["id"]], "bot": "env:main"})
    assert r.json()["copies"][m["id"]]["recopied"] == 1
    assert tg.ile("copyMessage", TOKEN_GLOWNY) == 1


def test_z_pipelinem_strony_kopie_ida_pozniej(tg, monkeypatch):
    m = _lustro_track_recordu(tg, monkeypatch, backlog_to=1)
    monkeypatch.setattr(get_settings(), "trackrecord_deploy_hook", "", raising=False)
    # Bez hooka strona się nie odświeży — endpoint odmawia.
    r = client.post("/api/admin/trackrecord/refresh", headers=ADMIN,
                    json={"site": True, "copies": [m["id"]]})
    assert r.status_code == 400
    s = SessionLocal()
    tgpanel.zaplanuj_odswiezenie(s, m["id"], 12)
    s.close()
    _tick()
    assert tg.ile("forwardMessage") == 0                     # za wcześnie
    s = SessionLocal()
    tgpanel.zaplanuj_odswiezenie(s, m["id"], 0)
    s.close()
    _tick()
    assert tg.ile("forwardMessage") == 1


def test_wylaczony_kanal_nic_nie_dostaje(tg, monkeypatch):
    tg.czlonkostwo[(TOKEN_NOWY, STARY)] = "administrator"
    _uklad(tg, backlog_to=1)
    k = {c["title"]: c["key"] for c in client.get("/api/admin/tg-panel", headers=ADMIN).json()["channels"]}
    _zatwierdz(_zaproponuj("set_channel_on", {"key": k["Nowy"], "on": False}))
    monkeypatch.setattr(tgpanel, "_odstep_s", lambda m: 0)
    assert _tick()["sent"] == 0
    assert tg.ile("copyMessage") == 0
    _zatwierdz(_zaproponuj("set_channel_on", {"key": k["Nowy"], "on": True}))
    assert _tick()["sent"] == 1


def test_wylaczony_bot_leadow_oddaje_karte_zapasowi(tg, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_leads_bot_token", TOKEN_NOWY, raising=False)
    _zatwierdz(_zaproponuj("set_leads_backup", {"bot": "env:main"}))
    _zatwierdz(_zaproponuj("set_bot_on", {"key": "env:leads", "on": False}))
    ok, _, _ = telegram.send_lead_alert(1, "lead")
    assert ok
    assert tg.ile("sendMessage", TOKEN_NOWY) == 0 and tg.ile("sendMessage", TOKEN_GLOWNY) == 1
    # Diagnostyka wyłączonego bota działa — inaczej panel nie umiałby go pokazać.
    assert tgpanel.get_me(TOKEN_NOWY).get("username") == "forexpassingbot"
