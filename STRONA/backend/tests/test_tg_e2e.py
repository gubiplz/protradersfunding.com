"""End-to-end: every Telegram send path of the PTF backend against a fake Telegram.

The fake sits at the transport level (`telegram._urllib_transport`), so each test
sees exactly what Bot API would have received: WHICH bot (token in the URL),
to WHICH chat and with what text. Everything is driven through real HTTP
endpoints or the engine entry points (`/api/cron/lead-followups`,
`/api/admin/payout-engine/run`, `_alert_o_nalocie`, webhook updates).

Bots mirror production:
* MAIN  @fxpassing2bot   — admin of the old channels (payouts, mgmt, trackrecord)
                           and of the leads chat.
* LEADS @forexpassingbot — owns the leads chat and is admin of the 3 NEW channels.
"""
import itertools
import json
import os
import tempfile
import urllib.parse
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, catalog, certshot, telegram, tgpanel  # noqa: E402
from app import main as main_mod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (AppSetting, ChannelPost, Lead, LeadEvent,  # noqa: E402
                        LeadReminder, TgCopy, Trader)

init_db()
_s = SessionLocal()
catalog.seed_products(_s)
_s.commit()
_s.close()

client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ.get("ADMIN_TOKEN", "tajny-token")}

MAIN = "111111:" + "M" * 35
LEADS = "222222:" + "L" * 35
SEKRET_MAIN = "sekret-main"
SEKRET_LEADS = "sekret-leads"
TOKEN_LANDINGU = "sekret-landingu-e2e"

OLD_PAY = "-1001000000011"
OLD_MGMT = "-1001000000012"
OLD_TR = "-1001000000013"
CZAT_LEADOW = "-1001000000020"
NEW_PAY = "-1002000000011"
NEW_MGMT = "-1002000000012"
NEW_TR = "-1002000000013"

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

# Message ids unique for the whole run: the webhook matches replies to leads by
# `tg_message_id`, so a repeated number would bind a note to the wrong lead.
_NUMERY = itertools.count(10_000)
_UNIKAT = itertools.count(1)


class FalszywyTelegram:
    """Bot API in miniature: who is admin where, who owns which message."""

    def __init__(self):
        self.boty = {MAIN: (111111, "fxpassing2bot"), LEADS: (222222, "forexpassingbot")}
        self.admin = {(MAIN, OLD_PAY), (MAIN, OLD_MGMT), (MAIN, OLD_TR), (MAIN, CZAT_LEADOW),
                      (LEADS, CZAT_LEADOW), (LEADS, NEW_PAY), (LEADS, NEW_MGMT), (LEADS, NEW_TR)}
        self.nazwy = {OLD_PAY: "ptf_payouts_old"}       # one public channel
        self.posty: dict[str, dict[int, dict]] = {}     # chat -> mid -> {text, owner}
        self.wyrzucony: set[str] = set()                # tokens kicked from the leads chat
        self.bez_czatu: set[tuple[str, str]] = set()    # (token, user) that never pressed Start
        self.wywolania: list[tuple[str, str, dict, bool]] = []

    # -- transport ---------------------------------------------------------
    def __call__(self, url, body, content_type):
        token = url.split("/bot", 1)[1].split("/", 1)[0]
        metoda = url.rsplit("/", 1)[1]
        pola = self._pola(body, content_type)
        status, odp = self._obsluz(token, metoda, pola)
        self.wywolania.append((token, metoda, pola, status == 200))
        return status, odp

    def _obsluz(self, token, metoda, p):
        if token not in self.boty:
            return 401, b'{"ok":false,"description":"Unauthorized"}'
        bid, nazwa = self.boty[token]
        chat = str(p.get("chat_id", ""))
        kanal = chat.startswith("-")
        if metoda == "getMe":
            return self._ok({"id": bid, "is_bot": True, "username": nazwa, "first_name": nazwa})
        if metoda == "getChatMember":
            if (token, chat) not in self.admin:
                return self._blad(400, "Bad Request: chat not found")
            return self._ok({"status": "administrator", "can_post_messages": True,
                             "can_edit_messages": True, "can_delete_messages": True})
        if metoda == "getChat":
            if (token, chat) not in self.admin:
                return self._blad(400, "Bad Request: chat not found")
            return self._ok(self._czat(chat) | {"title": "Channel " + chat[-2:]})
        if metoda in ("getWebhookInfo",):
            return self._ok({"url": "", "allowed_updates": []})
        if metoda in ("setWebhook", "deleteWebhook"):
            return self._ok(True)
        if metoda == "answerCallbackQuery":
            if token in self.wyrzucony:
                return self._blad(400, "Bad Request: query is too old or query id is invalid")
            return self._ok(True)
        if metoda in ("sendMessage", "sendPhoto", "sendVideo"):
            if kanal and ((token, chat) not in self.admin or token in self.wyrzucony):
                return self._blad(403, "Forbidden: bot was kicked from the channel chat")
            if not kanal and (token, chat) in self.bez_czatu:
                return self._blad(400, "Bad Request: chat not found")
            mid = next(_NUMERY)
            self.posty.setdefault(chat, {})[mid] = {
                "text": p.get("text") or p.get("caption") or "", "owner": token}
            return self._ok({"message_id": mid, "chat": self._czat(chat)})
        if metoda in ("editMessageText", "editMessageCaption", "editMessageMedia"):
            post = self.posty.get(chat, {}).get(int(p.get("message_id") or 0))
            if not post or post["owner"] != token or token in self.wyrzucony:
                return self._blad(400, "Bad Request: message can't be edited")
            post["text"] = p.get("text") or p.get("caption") or post["text"]
            return self._ok({"message_id": int(p["message_id"]), "chat": self._czat(chat)})
        if metoda == "deleteMessage":
            mid = int(p.get("message_id") or 0)
            if (token, chat) not in self.admin or mid not in self.posty.get(chat, {}):
                return self._blad(400, "Bad Request: message to delete not found")
            del self.posty[chat][mid]
            return self._ok(True)
        if metoda == "copyMessage":
            zrodlo, mid = str(p["from_chat_id"]), int(p["message_id"])
            if (token, zrodlo) not in self.admin or mid not in self.posty.get(zrodlo, {}):
                return self._blad(400, "Bad Request: message to copy not found")
            if (token, chat) not in self.admin:
                return self._blad(403, "Forbidden: bot is not a member of the channel chat")
            nowy = next(_NUMERY)
            self.posty.setdefault(chat, {})[nowy] = {"text": self.posty[zrodlo][mid]["text"],
                                                     "owner": token}
            return self._ok({"message_id": nowy})
        return self._blad(400, f"unknown method {metoda}")

    def _czat(self, chat):
        try:
            d = {"id": int(chat)}
        except ValueError:
            d = {"id": 0}
        if chat in self.nazwy:
            d["username"] = self.nazwy[chat]
        return d

    @staticmethod
    def _ok(wynik):
        return 200, json.dumps({"ok": True, "result": wynik}).encode()

    @staticmethod
    def _blad(status, opis):
        return status, json.dumps({"ok": False, "description": opis}).encode()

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

    # -- queries -----------------------------------------------------------
    def udane(self, metoda=None, token=None, chat=None, fragment=None):
        """Successful calls matching the filters, as `(token, method, fields)`."""
        wynik = []
        for t, m, p, ok in self.wywolania:
            if not ok or (metoda and m != metoda) or (token and t != token):
                continue
            if chat is not None and str(p.get("chat_id")) != str(chat):
                continue
            if fragment and fragment not in (p.get("text") or p.get("caption") or ""):
                continue
            wynik.append((t, m, p))
        return wynik

    def wszystkie(self, metoda, token):
        return [p for t, m, p, _ in self.wywolania if m == metoda and t == token]


# --------------------------------------------------------------------------- #
#  Fixture                                                                    #
# --------------------------------------------------------------------------- #
@pytest.fixture
def tg(monkeypatch):
    u = get_settings()
    for pole, wartosc in {
            "telegram_bot_token": MAIN, "telegram_webhook_secret": SEKRET_MAIN,
            "telegram_leads_bot_token": LEADS, "telegram_leads_webhook_secret": SEKRET_LEADS,
            "telegram_leads_chat_id": CZAT_LEADOW,
            "telegram_free_leads_chat_id": "", "telegram_free_leads_bot_token": "",
            "telegram_free_leads_webhook_secret": "",
            "telegram_chat_id": OLD_PAY, "telegram_mgmt_chat_id": OLD_MGMT,
            "telegram_trackrecord_chat_id": OLD_TR,
            "lead_ingest_token": TOKEN_LANDINGU, "app_base_url": "https://example.test",
            "admin_2fa": True,
            "content_on_traffic": False, "leads_on_traffic": False,
            "payoutbot_on_traffic": False, "recap_on_traffic": False,
            "reach_scan_on_traffic": False, "partner_ping_on_traffic": False}.items():
        monkeypatch.setattr(u, pole, wartosc, raising=False)
    monkeypatch.setattr(certshot, "render", lambda url, transport=None: PNG)
    falszywy = FalszywyTelegram()
    monkeypatch.setattr(telegram, "_urllib_transport", falszywy)
    telegram._BOT_ID.clear()
    telegram._BOT_USERNAME.clear()
    # `bot_username` goes through raw urllib, not the transport.
    telegram._BOT_USERNAME.update({MAIN: "fxpassing2bot", LEADS: "forexpassingbot"})
    s = SessionLocal()
    for klucz in (tgpanel.KLUCZ_CFG, tgpanel.KLUCZ_ZMIANY, tgpanel.KLUCZ_STAN,
                  tgpanel.KLUCZ_SPRAWDZENIE, tgpanel.KLUCZ_ZAMEK, "leadbot_cisza_alert"):
        row = s.get(AppSetting, klucz)
        if row:
            s.delete(row)
    s.query(TgCopy).delete()
    s.query(LeadReminder).delete()
    s.query(LeadEvent).delete()
    s.query(Lead).delete()
    s.query(ChannelPost).delete()
    s.query(Trader).filter(Trader.telegram_user_id.isnot(None)).update(
        {Trader.telegram_user_id: None}, synchronize_session=False)
    s.commit()
    s.close()
    tgpanel._uniewaznij_cache()
    yield falszywy
    tgpanel._uniewaznij_cache()
    telegram._BOT_ID.clear()
    telegram._BOT_USERNAME.clear()


# --------------------------------------------------------------------------- #
#  Helpers                                                                    #
# --------------------------------------------------------------------------- #
def _zaproponuj(akcja, dane):
    r = client.post("/api/admin/tg-panel/changes", headers=ADMIN,
                    json={"action": akcja, "data": dane})
    assert r.status_code == 200, r.text
    return r.json()


def _zatwierdz(z):
    r = client.post(f"/api/admin/tg-panel/changes/{z['id']}/approve", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved", r.json()
    return r.json()


def _zmien(akcja, dane):
    return _zatwierdz(_zaproponuj(akcja, dane))


def _widok():
    return client.get("/api/admin/tg-panel", headers=ADMIN).json()


def _lead(**extra):
    n = next(_UNIKAT)
    dane = {"email": f"e2e-lead-{n}@test.pl", "name": f"Lead E2E {n}",
            "telegram": f"lead_e2e_{n}", "source": "lp",
            "quality": {"tier": "high", "score": 7}} | extra
    r = client.post("/api/leads/ingest", json=dane, headers={"X-Lead-Token": TOKEN_LANDINGU})
    assert r.status_code == 200, r.text
    return r.json()["id"], dane


def _lead_db(lead_id):
    s = SessionLocal()
    try:
        lead = s.get(Lead, lead_id)
        s.expunge(lead)
        return lead
    finally:
        s.close()


def _webhook(update, sekret):
    update = {"update_id": next(_UNIKAT)} | update
    r = client.post("/api/telegram/webhook", json=update,
                    headers={"X-Telegram-Bot-Api-Secret-Token": sekret})
    assert r.status_code == 200, r.text
    return r.json()


def _admin(email_prefix="e2e-admin", uid=None, haslo="haslo1234"):
    s = SessionLocal()
    tr = Trader(email=f"{email_prefix}-{next(_UNIKAT)}@test.pl",
                password_hash=auth.hash_password(haslo), full_name="E2E Admin",
                referral_code=auth.secrets.token_hex(4), is_admin=True,
                telegram_user_id=uid)
    s.add(tr)
    s.commit()
    tid, email, token = tr.id, tr.email, auth.make_token(tr.id, tr.password_hash, mfa=True)
    s.close()
    return tid, email, token


def _wyplata():
    r = client.post("/api/admin/payout-engine/run", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _post_tresci(body, channel="mgmt"):
    r = client.post("/api/admin/channel-posts", headers=ADMIN,
                    json={"channel": channel, "kind": "text", "body": body})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.post(f"/api/admin/channel-posts/{pid}/approve", headers=ADMIN)
    assert r.status_code == 200, r.text
    return pid


def _opublikuj(pid):
    return client.post(f"/api/admin/channel-posts/{pid}/publish", headers=ADMIN)


def _cron_leadow():
    r = client.post("/api/cron/lead-followups", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _przesun_lead(lead_id, **delta):
    s = SessionLocal()
    lead = s.get(Lead, lead_id)
    lead.created_at = datetime.now(timezone.utc) - timedelta(**delta)
    s.commit()
    s.close()


# --------------------------------------------------------------------------- #
#  1-8. Leads                                                                 #
# --------------------------------------------------------------------------- #
def test_01_ingest_karta_z_klawiatura_od_bota_leadow(tg):
    lead_id, dane = _lead()
    wyslane = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment=dane["name"])
    assert len(wyslane) == 1
    token, _, p = wyslane[0]
    assert token == LEADS
    klawiatura = json.loads(p["reply_markup"])
    assert klawiatura["inline_keyboard"][0][0]["callback_data"] == f"lead:{lead_id}:claim"
    assert tg.wszystkie("sendMessage", MAIN) == []
    lead = _lead_db(lead_id)
    assert lead.tg_chat_id == CZAT_LEADOW
    assert lead.tg_message_id in tg.posty[CZAT_LEADOW]


def test_02_lead_reczny_karta_od_bota_leadow(tg):
    r = client.post("/api/admin/leads", headers=ADMIN,
                    json={"email": f"manual-{next(_UNIKAT)}@test.pl", "name": "Reczny Lead",
                          "telegram": "reczny_lead"})
    assert r.status_code == 200, r.text
    wyslane = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="Reczny Lead")
    assert [t for t, _, _ in wyslane] == [LEADS]
    assert f"lead:{r.json()['id']}:claim" in wyslane[0][2]["reply_markup"]


def test_03_klikniecie_claim_odpowiada_i_edytuje_bot_leadow(tg):
    lead_id, _ = _lead()
    mid = _lead_db(lead_id).tg_message_id
    _webhook({"callback_query": {
        "id": "cb-1", "data": f"lead:{lead_id}:claim", "from": {"id": 9001, "first_name": "Ola"},
        "message": {"message_id": mid, "chat": {"id": int(CZAT_LEADOW), "type": "supergroup"}}}},
        SEKRET_LEADS)
    odp = tg.udane("answerCallbackQuery")
    assert [t for t, _, _ in odp] == [LEADS]
    assert odp[0][2]["callback_query_id"] == "cb-1"
    edycje = tg.udane("editMessageText", chat=CZAT_LEADOW)
    assert [t for t, _, _ in edycje] == [LEADS]
    assert str(edycje[0][2]["message_id"]) == str(mid)
    assert "Ola" in edycje[0][2]["text"]
    assert _lead_db(lead_id).owner == "Ola"


def test_04_odpowiedz_na_karte_zapisuje_notatke(tg):
    lead_id, _ = _lead()
    mid = _lead_db(lead_id).tg_message_id
    _webhook({"message": {"message_id": next(_NUMERY), "text": "Called him, wants 50k",
                          "from": {"id": 9002, "first_name": "Bartek"},
                          "chat": {"id": int(CZAT_LEADOW), "type": "supergroup"},
                          "reply_to_message": {"message_id": mid}}}, SEKRET_LEADS)
    assert "Bartek: Called him, wants 50k" in (_lead_db(lead_id).note or "")
    s = SessionLocal()
    notatki = [e.detail for e in s.query(LeadEvent).filter(LeadEvent.lead_id == lead_id,
                                                           LeadEvent.kind == "note")]
    s.close()
    assert notatki == ["Called him, wants 50k"]
    edycje = tg.udane("editMessageText", chat=CZAT_LEADOW, fragment="Called him")
    assert [t for t, _, _ in edycje] == [LEADS]
    assert str(edycje[0][2]["message_id"]) == str(mid)


def test_05_przypomnienia_no_contact_i_bought(tg):
    cichy, d1 = _lead()
    kupil, d2 = _lead()
    _przesun_lead(cichy, days=4)
    r = client.post(f"/api/admin/leads/{kupil}", headers=ADMIN, json={"bought": True})
    assert r.status_code == 200, r.text
    _cron_leadow()
    brak = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="czeka bez kontaktu")
    assert any(d1["email"] in p["text"] for _, _, p in brak)
    assert {t for t, _, _ in brak} == {LEADS}
    kupione = [x for x in tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="KUPIŁ")
               if d2["email"] in x[2]["text"]]
    assert [t for t, _, _ in kupione] == [LEADS]
    # Dedup: a second run does not repeat either of them.
    przed = len(tg.udane("sendMessage"))
    _cron_leadow()
    nowe = tg.udane("sendMessage")[przed:]
    assert not any(d1["email"] in p["text"] or d2["email"] in p["text"] for _, _, p in nowe)


def test_06_alarm_ciszy_od_bota_leadow(tg):
    lead_id, _ = _lead()
    _przesun_lead(lead_id, hours=30)
    _cron_leadow()
    cisza = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="Zero nowych leadów")
    assert [t for t, _, _ in cisza] == [LEADS]
    _cron_leadow()                     # once per 24 h, not per run
    assert len(tg.udane("sendMessage", fragment="Zero nowych leadów")) == 1


def test_07_skasowanie_leada_zdejmuje_karte(tg):
    lead_id, _ = _lead()
    mid = _lead_db(lead_id).tg_message_id
    r = client.delete(f"/api/admin/leads/{lead_id}", headers=ADMIN)
    assert r.status_code == 200, r.text
    kasowane = tg.udane("deleteMessage", chat=CZAT_LEADOW)
    assert [t for t, _, _ in kasowane] == [LEADS]
    assert str(kasowane[0][2]["message_id"]) == str(mid)
    assert mid not in tg.posty[CZAT_LEADOW]


def test_08_zapas_leadow_przejmuje_karte_i_edycje(tg):
    _zmien("set_leads_backup", {"bot": "env:main"})
    tg.wyrzucony.add(LEADS)
    lead_id, dane = _lead()
    karty = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment=dane["name"])
    assert [t for t, _, _ in karty] == [MAIN]
    assert len(tg.wszystkie("sendMessage", LEADS)) == 1        # tried first, refused
    mid = _lead_db(lead_id).tg_message_id
    assert tg.posty[CZAT_LEADOW][mid]["owner"] == MAIN
    # Click on a card the backup sent: Telegram delivers it to the backup bot's webhook.
    _webhook({"callback_query": {
        "id": "cb-2", "data": f"lead:{lead_id}:claim", "from": {"id": 9003, "first_name": "Ewa"},
        "message": {"message_id": mid, "chat": {"id": int(CZAT_LEADOW), "type": "supergroup"}}}},
        SEKRET_MAIN)
    edycje = tg.udane("editMessageText", chat=CZAT_LEADOW)
    assert [t for t, _, _ in edycje] == [MAIN]
    assert "Ewa" in edycje[0][2]["text"]
    assert [t for t, _, _ in tg.udane("answerCallbackQuery")] == [MAIN]


# --------------------------------------------------------------------------- #
#  9-10. Payout BOT and the content queue                                     #
# --------------------------------------------------------------------------- #
def test_09_payout_bot_wysyla_glownym_na_kanal_wyplat(tg):
    wynik = _wyplata()
    assert wynik["created"] == 1 and wynik["posted"] is True and wynik["photo"] is True
    zdjecia = tg.udane("sendPhoto", chat=OLD_PAY, fragment="PAYOUT ALERT")
    assert [t for t, _, _ in zdjecia] == [MAIN]
    assert wynik["post_url"].startswith("https://t.me/ptf_payouts_old/")
    assert tg.wszystkie("sendPhoto", LEADS) == []


def test_10_kolejka_tresci_publikacja_edycja_kasowanie(tg):
    pid = _post_tresci("Weekly update for traders")
    r = _opublikuj(pid)
    assert r.status_code == 200, r.text
    mid = r.json()["message_id"]
    wyslane = tg.udane("sendMessage", chat=OLD_MGMT, fragment="Weekly update for traders")
    assert [t for t, _, _ in wyslane] == [MAIN]
    r = client.patch(f"/api/admin/channel-posts/{pid}", headers=ADMIN,
                     json={"channel": "mgmt", "kind": "text", "body": "Weekly update v2"})
    assert r.status_code == 200, r.text
    edycje = tg.udane("editMessageText", chat=OLD_MGMT, fragment="Weekly update v2")
    assert [t for t, _, _ in edycje] == [MAIN]
    assert str(edycje[0][2]["message_id"]) == str(mid)
    r = client.delete(f"/api/admin/channel-posts/{pid}", headers=ADMIN)
    assert r.status_code == 200 and r.json()["removed_from_channel"] is True
    kasowane = tg.udane("deleteMessage", chat=OLD_MGMT)
    assert [t for t, _, _ in kasowane] == [MAIN]
    assert str(kasowane[0][2]["message_id"]) == str(mid)


# --------------------------------------------------------------------------- #
#  11-12. Admin DMs and pairing                                               #
# --------------------------------------------------------------------------- #
def _zaloguj(email):
    r = client.post("/api/auth/login", json={"email": email, "password": "haslo1234"})
    assert r.status_code == 200, r.text
    assert r.json().get("mfa_required") is True, r.json()


def test_11_dm_admina_kod_i_nalot(tg):
    uid = str(5_550_000 + next(_UNIKAT))
    _, email, token = _admin(uid=uid)

    def kto_wyslal(fragment):
        return [t for t, _, _ in tg.udane("sendMessage", chat=uid, fragment=fragment)]

    sesja = {"Authorization": f"Bearer {token}"}

    def wszystkie_dm():
        _zaloguj(email)                                  # sign-in code (new network)
        main_mod._alert_o_nalocie(12, 40)                # signup surge alert
        r = client.post("/api/me/telegram-link/test", headers=sesja)   # test DM
        assert r.status_code == 200, r.text

    # Default: MAIN bot.
    wszystkie_dm()
    for fragment in ("Code:", "Signup surge", "Test from the panel"):
        assert kto_wyslal(fragment) == [MAIN], fragment

    # Panel switches admin DMs to the LEADS bot.
    _zmien("set_dm_bot", {"bot": "env:leads"})
    wszystkie_dm()
    for fragment in ("Code:", "Signup surge", "Test from the panel"):
        assert kto_wyslal(fragment) == [MAIN, LEADS], fragment

    # Admin never pressed Start at the LEADS bot → falls back to MAIN.
    tg.bez_czatu.add((LEADS, uid))
    wszystkie_dm()
    for fragment in ("Code:", "Signup surge", "Test from the panel"):
        assert kto_wyslal(fragment) == [MAIN, LEADS, MAIN], fragment
    odmowy = [p for t, m, p, ok in tg.wywolania if t == LEADS and m == "sendMessage" and not ok]
    assert len(odmowy) == 3


def test_12_parowanie_start_odpowiada_bot_leadow(tg):
    tid, email, token = _admin()
    r = client.post("/api/me/telegram-link", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    kod = r.json()["code"]
    uid = 7_770_000 + next(_UNIKAT)
    for tekst in ("/start", "/start NIEZNANY1"):
        _webhook({"message": {"message_id": 1, "text": tekst, "from": {"id": uid},
                              "chat": {"id": uid, "type": "private"}}}, SEKRET_LEADS)
    assert [t for t, _, _ in tg.udane("sendMessage", chat=uid,
                                      fragment="Send /start <code>")] == [LEADS]
    assert [t for t, _, _ in tg.udane("sendMessage", chat=uid,
                                      fragment="Unknown or already used")] == [LEADS]
    _webhook({"message": {"message_id": 1, "text": f"/start {kod}",
                          "from": {"id": uid, "username": "adm_e2e", "first_name": "Adm"},
                          "chat": {"id": uid, "type": "private"}}}, SEKRET_LEADS)
    odp = tg.udane("sendMessage", chat=uid, fragment="Linked")
    assert [t for t, _, _ in odp] == [LEADS]
    assert email in odp[0][2]["text"]
    assert tg.wszystkie("sendMessage", MAIN) == []
    s = SessionLocal()
    tr = s.get(Trader, tid)
    assert tr.telegram_user_id == str(uid) and tr.telegram_link_code is None
    s.close()


# --------------------------------------------------------------------------- #
#  13-14. Mirrors                                                             #
# --------------------------------------------------------------------------- #
def _nowe_kanaly():
    for chat, tytul in ((NEW_PAY, "New payouts"), (NEW_MGMT, "New mgmt"), (NEW_TR, "New track")):
        z = _zaproponuj("add_channel", {"chat": chat, "title": tytul})
        assert z["status"] == "pending"
        _zatwierdz(z)
    return {c["chat"]: c["key"] for c in _widok()["channels"]}


def test_13_lustra_pelny_przeplyw(tg):
    # LEADS is admin of the old channels too → the only bot with access to both sides.
    tg.admin |= {(LEADS, OLD_PAY), (LEADS, OLD_MGMT), (LEADS, OLD_TR)}
    k = _nowe_kanaly()
    for zrodlo, cel in (("env:payouts", NEW_PAY), ("env:mgmt", NEW_MGMT),
                        ("env:trackrecord", NEW_TR)):
        _zmien("set_mirror", {"source": zrodlo, "target": k[cel], "history": False})
    assert all(m["bots"] == [] and m["backlog_to"] == 0 for m in _widok()["mirrors"])

    # a) Payout run → copied in the same request.
    wynik = _wyplata()
    assert wynik["posted"] is True
    kopie = tg.udane("copyMessage", chat=NEW_PAY)
    assert [t for t, _, _ in kopie] == [LEADS]
    assert kopie[0][2]["from_chat_id"] == OLD_PAY
    assert int(kopie[0][2]["message_id"]) == wynik["message_id"]

    # b) Content queue publish to mgmt → copied immediately.
    pid = _post_tresci("Mirror me please")
    r = _opublikuj(pid)
    assert r.status_code == 200, r.text
    mid_mgmt = r.json()["message_id"]
    kopie = tg.udane("copyMessage", chat=NEW_MGMT)
    assert [t for t, _, _ in kopie] == [LEADS]
    assert int(kopie[0][2]["message_id"]) == mid_mgmt
    kopia_mgmt = next(m for m, p in tg.posty[NEW_MGMT].items() if "Mirror me" in p["text"])

    # c) Edit of the published post → same edit on the copy.
    r = client.patch(f"/api/admin/channel-posts/{pid}", headers=ADMIN,
                     json={"channel": "mgmt", "kind": "text", "body": "Mirror me, edited"})
    assert r.status_code == 200, r.text
    assert [t for t, _, _ in tg.udane("editMessageText", chat=OLD_MGMT)] == [MAIN]
    na_kopii = tg.udane("editMessageText", chat=NEW_MGMT, fragment="Mirror me, edited")
    assert [t for t, _, _ in na_kopii] == [LEADS]
    assert int(na_kopii[0][2]["message_id"]) == kopia_mgmt

    # d) Manual post on trackrecord (webhook, MAIN secret) → copied.
    reczny = next(_NUMERY)
    tg.posty.setdefault(OLD_TR, {})[reczny] = {"text": "manual track post", "owner": "human"}
    _webhook({"channel_post": {"message_id": reczny, "text": "manual track post",
                               "chat": {"id": int(OLD_TR), "type": "channel"}}}, SEKRET_MAIN)
    kopie = tg.udane("copyMessage", chat=NEW_TR)
    assert [t for t, _, _ in kopie] == [LEADS]
    assert int(kopie[0][2]["message_id"]) == reczny
    kopia_tr = next(m for m, p in tg.posty[NEW_TR].items() if p["text"] == "manual track post")

    # e) edited_channel_post → editMessageText on the copy.
    _webhook({"edited_channel_post": {"message_id": reczny, "text": "manual track post v2",
                                      "chat": {"id": int(OLD_TR), "type": "channel"}}},
             SEKRET_MAIN)
    edycje = tg.udane("editMessageText", chat=NEW_TR)
    assert [t for t, _, _ in edycje] == [LEADS]
    assert edycje[0][2]["text"] == "manual track post v2"
    assert int(edycje[0][2]["message_id"]) == kopia_tr

    s = SessionLocal()
    wyslane = s.query(TgCopy).filter(TgCopy.status == "sent", TgCopy.kind == "live").count()
    s.close()
    assert wyslane == 3


def _cofnij_rytm(sekund):
    """Time travel: pretend the last history copy happened `sekund` earlier."""
    s = SessionLocal()
    stan = json.loads(s.get(AppSetting, tgpanel.KLUCZ_STAN).value)
    for st in stan.values():
        if st.get("last_at"):
            st["last_at"] -= sekund
    s.get(AppSetting, tgpanel.KLUCZ_STAN).value = json.dumps(stan)
    s.commit()
    s.close()


def _tick():
    r = client.post("/api/admin/tg-panel/tick", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _uklad_historii(tg, per_day):
    tg.admin |= {(LEADS, OLD_TR)}
    tg.posty[OLD_TR] = {n: {"text": f"old {n}", "owner": MAIN} for n in (1, 2, 4, 5)}
    k = _nowe_kanaly()
    _zmien("set_mirror", {"source": "env:trackrecord", "target": k[NEW_TR], "history": True,
                          "backlog_to": 5, "per_day": per_day, "hour_from": 0, "hour_to": 24})


def test_14_odbudowa_historii_po_jednym_z_pominieciem_dziury(tg):
    _uklad_historii(tg, per_day=96)            # one post every 15 min
    wyslane = []
    for _ in range(5):
        wyslane.append(_tick()["sent"])
        _cofnij_rytm(901)
    assert wyslane == [1, 1, 1, 1, 0]
    kolejne = [int(p["message_id"]) for _, _, p in tg.udane("copyMessage", chat=NEW_TR)]
    assert kolejne == [1, 2, 4, 5]
    assert {t for t, _, _ in tg.udane("copyMessage")} == {LEADS}
    s = SessionLocal()
    zrodla = [c.source_msg for c in s.query(TgCopy).filter(TgCopy.kind == "backlog",
                                                           TgCopy.status == "sent")
              .order_by(TgCopy.id)]
    s.close()
    assert zrodla == [1, 2, 4, 5]
    assert _widok()["mirrors"][0]["backlog_done"] is True


def test_14b_jeden_tick_jeden_post(tg):
    _uklad_historii(tg, per_day=96)
    assert _tick()["sent"] == 1
    assert _tick()["sent"] == 0                # gap of 15 min not over yet
    _cofnij_rytm(901)
    assert _tick()["sent"] == 1
    assert [int(p["message_id"]) for _, _, p in tg.udane("copyMessage")] == [1, 2]


def test_14c_rytm_raz_na_dobe(tg):
    _uklad_historii(tg, per_day=1)
    assert _tick()["sent"] == 1
    _cofnij_rytm(901)
    assert _tick()["sent"] == 0
    assert len(tg.udane("copyMessage")) == 1


# --------------------------------------------------------------------------- #
#  15. Switches                                                               #
# --------------------------------------------------------------------------- #
def test_15a_wylaczony_bot_glowny_nic_nie_publikuje(tg):
    _zmien("set_bot_on", {"key": "env:main", "on": False})
    wynik = _wyplata()
    assert wynik["posted"] is False and "switched off" in wynik["reason"]
    pid = _post_tresci("Should not go out")
    r = _opublikuj(pid)
    assert r.status_code == 502 and "switched off" in r.text
    publikacje = {"sendPhoto", "sendMessage", "sendVideo", "copyMessage", "editMessageText"}
    assert not [m for t, m, _, _ in tg.wywolania if t == MAIN and m in publikacje]
    # Diagnostics still allowed for a switched-off bot.
    r = client.post("/api/admin/tg-panel/check", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["bots"]["env:main"]["username"] == "fxpassing2bot"
    assert r.json()["matrix"]["env:main|env:payouts"]["status"] == "administrator"
    assert tg.udane("getMe", token=MAIN) and tg.udane("getChatMember", token=MAIN)

    _zmien("set_bot_on", {"key": "env:main", "on": True})
    assert _wyplata()["posted"] is True
    r = client.post(f"/api/admin/channel-posts/{pid}/approve", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert _opublikuj(pid).status_code == 200
    assert [t for t, _, _ in tg.udane("sendPhoto", chat=OLD_PAY)] == [MAIN]
    assert [t for t, _, _ in tg.udane("sendMessage", chat=OLD_MGMT,
                                      fragment="Should not go out")] == [MAIN]


def test_15b_wylaczony_kanal_tylko_ten_kanal(tg):
    _zmien("set_channel_on", {"key": "env:mgmt", "on": False})
    pid = _post_tresci("Blocked channel post")
    r = _opublikuj(pid)
    assert r.status_code == 502 and "channel is switched off" in r.text
    assert not [p for t, m, p, _ in tg.wywolania if str(p.get("chat_id")) == OLD_MGMT]
    assert _wyplata()["posted"] is True              # other chats unaffected
    assert [t for t, _, _ in tg.udane("sendPhoto", chat=OLD_PAY)] == [MAIN]
    lead_id, dane = _lead()
    assert [t for t, _, _ in tg.udane("sendMessage", chat=CZAT_LEADOW,
                                      fragment=dane["name"])] == [LEADS]


def test_15c_wylaczony_bot_leadow_karta_idzie_zapasem(tg):
    _zmien("set_leads_backup", {"bot": "env:main"})
    _zmien("set_bot_on", {"key": "env:leads", "on": False})
    lead_id, dane = _lead()
    karty = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment=dane["name"])
    assert [t for t, _, _ in karty] == [MAIN]
    assert tg.wszystkie("sendMessage", LEADS) == []   # refused before reaching Telegram
    assert _lead_db(lead_id).tg_message_id in tg.posty[CZAT_LEADOW]


# --------------------------------------------------------------------------- #
#  16. Approval gate                                                          #
# --------------------------------------------------------------------------- #
def test_16_zmiana_czeka_a_odrzucona_nic_nie_zmienia(tg):
    wylacz = _zaproponuj("set_bot_on", {"key": "env:main", "on": False})
    zapas = _zaproponuj("set_leads_backup", {"bot": "env:main"})
    assert wylacz["status"] == zapas["status"] == "pending"
    assert _wyplata()["posted"] is True              # pending = nothing happened
    w = _widok()
    assert w["off_bots"] == [] and w["leads_backup"] == ""
    for z in (wylacz, zapas):
        r = client.post(f"/api/admin/tg-panel/changes/{z['id']}/reject", headers=ADMIN)
        assert r.json()["status"] == "rejected"
    w = _widok()
    assert w["off_bots"] == [] and w["leads_backup"] == ""
    assert _wyplata()["posted"] is True
    assert [t for t, _, _ in tg.udane("sendPhoto", chat=OLD_PAY)] == [MAIN, MAIN]
    # Without the (rejected) backup a kicked leads bot stays refused.
    tg.wyrzucony.add(LEADS)
    _, dane = _lead()
    assert tg.udane("sendMessage", chat=CZAT_LEADOW, fragment=dane["name"]) == []
    proby = [(t, ok) for t, m, p, ok in tg.wywolania
             if m == "sendMessage" and dane["name"] in (p.get("text") or "")]
    assert proby == [(LEADS, False)]           # one refused try, no MAIN fallback


# --------------------------------------------------------------------------- #
#  Extra paths: card resend, dead card, planned reminder, photo/video posts   #
# --------------------------------------------------------------------------- #
def test_17_cron_dosyla_karte_i_zglasza_martwa(tg):
    tg.wyrzucony.add(LEADS)                    # no backup: both cards fail
    swiezy, d1 = _lead()
    martwy, d2 = _lead()
    assert _lead_db(swiezy).tg_message_id is None
    _przesun_lead(martwy, hours=30)            # past the 24 h resend window
    tg.wyrzucony.discard(LEADS)
    _cron_leadow()
    karty = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment=d1["name"])
    assert [t for t, _, _ in karty] == [LEADS]
    assert f"lead:{swiezy}:claim" in karty[0][2]["reply_markup"]
    assert _lead_db(swiezy).tg_message_id in tg.posty[CZAT_LEADOW]
    martwe = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="Karta nie wyszła")
    assert [t for t, _, _ in martwe] == [LEADS]
    assert d2["email"] in martwe[0][2]["text"]


def test_18_zaplanowane_przypomnienie(tg):
    lead_id, _ = _lead()
    r = client.post(f"/api/admin/leads/{lead_id}/reminders", headers=ADMIN,
                    json={"text": "Call back about the 100k plan", "due_in_days": 1})
    assert r.status_code == 200, r.text
    s = SessionLocal()
    for rem in s.query(LeadReminder).filter(LeadReminder.lead_id == lead_id):
        rem.due_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    s.commit()
    s.close()
    _cron_leadow()
    wyslane = tg.udane("sendMessage", chat=CZAT_LEADOW, fragment="Call back about the 100k plan")
    assert [t for t, _, _ in wyslane] == [LEADS]


def test_19_post_ze_zdjeciem_i_klipem_z_lustrem(tg):
    tg.admin |= {(LEADS, OLD_MGMT)}
    k = _nowe_kanaly()
    _zmien("set_mirror", {"source": "env:mgmt", "target": k[NEW_MGMT], "history": False})
    foto = "https://cdn.example.test/pic.jpg"
    r = client.post("/api/admin/channel-posts", headers=ADMIN,
                    json={"channel": "mgmt", "kind": "photo", "body": "Photo caption one",
                          "media_url": foto})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert client.post(f"/api/admin/channel-posts/{pid}/approve", headers=ADMIN).status_code == 200
    r = _opublikuj(pid)
    assert r.status_code == 200, r.text
    zdjecia = tg.udane("sendPhoto", chat=OLD_MGMT, fragment="Photo caption one")
    assert [t for t, _, _ in zdjecia] == [MAIN]
    assert zdjecia[0][2]["photo"] == foto
    assert [t for t, _, _ in tg.udane("copyMessage", chat=NEW_MGMT)] == [LEADS]
    r = client.patch(f"/api/admin/channel-posts/{pid}", headers=ADMIN,
                     json={"channel": "mgmt", "kind": "photo", "body": "Photo caption two",
                           "media_url": foto})
    assert r.status_code == 200, r.text
    assert [t for t, _, _ in tg.udane("editMessageCaption", chat=OLD_MGMT)] == [MAIN]
    na_kopii = tg.udane("editMessageCaption", chat=NEW_MGMT, fragment="Photo caption two")
    assert [t for t, _, _ in na_kopii] == [LEADS]

    r = client.post("/api/admin/channel-posts", headers=ADMIN,
                    json={"channel": "mgmt", "kind": "video", "body": "Clip caption",
                          "media_url": "https://cdn.example.test/clip.mp4"})
    vid = r.json()["id"]
    assert client.post(f"/api/admin/channel-posts/{vid}/approve", headers=ADMIN).status_code == 200
    assert _opublikuj(vid).status_code == 200
    klipy = tg.udane("sendVideo", chat=OLD_MGMT, fragment="Clip caption")
    assert [t for t, _, _ in klipy] == [MAIN]
    assert klipy[0][2]["video"] == "https://cdn.example.test/clip.mp4"
    assert len(tg.udane("copyMessage", chat=NEW_MGMT)) == 2
