"""„Make me admin” w panelu botów: bot z prawem awansu nadaje adminowi panelu
prawa na kanale, a kto nie jest członkiem, dostaje jednorazowy link."""
import os
import tempfile

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import tgpanel  # noqa: E402
from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402

init_db()
client = TestClient(app)
ADMIN = {"X-Admin-Token": os.environ.get("ADMIN_TOKEN", "tajny-token")}
KANAL = "@forex_passing"
JA = "777"


@pytest.fixture
def tg(monkeypatch):
    stan = {"ja": "member", "ja_bot": False, "bot_wpuszczony": True, "wywolania": [],
            "boty": {"tok-free": (1, "fxpassing1bot", {"status": "member"}),
                     "tok-main": (2, "fxpassing2bot",
                                  {"status": "administrator", "can_be_edited": False,
                                   "can_promote_members": True, "can_post_messages": True,
                                   "can_edit_messages": True, "can_invite_users": True,
                                   "can_restrict_members": False})}}
    monkeypatch.setattr(tgpanel, "cfg", lambda s: {})
    monkeypatch.setattr(tgpanel, "czat_kanalu", lambda d, k: KANAL if k == "env:mgmt" else "")
    monkeypatch.setattr(tgpanel, "boty", lambda d: [{"key": k, "token": k} for k in stan["boty"]])
    monkeypatch.setattr(tgpanel, "get_me", lambda t: {"id": stan["boty"][t][0], "username": stan["boty"][t][1]})

    def api(metoda, pola, token, plik=None):
        stan["wywolania"].append((token, metoda, pola))
        if metoda == "getChatMember":
            if str(pola["user_id"]) == JA:
                return True, "", {"status": stan["ja"], "user": {"id": int(JA), "is_bot": stan["ja_bot"]}}
            return True, "", stan["boty"][token][2]
        if metoda == "createChatInviteLink":
            return True, "", {"invite_link": "https://t.me/+jednorazowy"}
        if metoda == "promoteChatMember":
            # Telegram awansuje spoza kanału tylko boty (i to nie zawsze).
            if stan["ja"] in ("member", "restricted") or (stan["ja_bot"] and stan["bot_wpuszczony"]):
                return True, "", True
            return False, "Bad Request: USER_NOT_PARTICIPANT", {}
        raise AssertionError(metoda)
    monkeypatch.setattr(tgpanel, "_api", api)
    return stan


def test_czlonek_dostaje_prawa_bota(tg):
    r = tgpanel.zrob_adminem(None, "env:mgmt", JA)
    assert r == {"status": "promoted", "bot": "fxpassing2bot",
                 "rights": ["can_edit_messages", "can_invite_users", "can_post_messages",
                            "can_promote_members"]}
    token, _, pola = tg["wywolania"][-1]
    assert token == "tok-main" and pola["user_id"] == JA and "can_be_edited" not in pola


def test_spoza_kanalu_dostaje_link_bez_awansu(tg):
    tg["ja"] = "left"
    r = tgpanel.zrob_adminem(None, "env:mgmt", JA)
    assert r["status"] == "join_first" and r["invite_link"] == "https://t.me/+jednorazowy"


def test_bot_spoza_kanalu_awansowany_wprost(tg):
    tg["ja"], tg["ja_bot"] = "left", True
    r = tgpanel.zrob_adminem(None, "env:mgmt", JA)
    assert r["status"] == "promoted"
    assert not any(m == "createChatInviteLink" for _, m, _ in tg["wywolania"])


def test_bot_odrzucony_dostaje_instrukcje_zamiast_linku(tg):
    tg["ja"], tg["ja_bot"], tg["bot_wpuszczony"] = "left", True, False
    with pytest.raises(tgpanel.ZlaZmiana, match="Add Admin"):
        tgpanel.zrob_adminem(None, "env:mgmt", JA)
    assert not any(m == "createChatInviteLink" for _, m, _ in tg["wywolania"])


def test_juz_admin(tg):
    tg["ja"] = "administrator"
    assert tgpanel.zrob_adminem(None, "env:mgmt", JA)["status"] == "already"


def test_bez_bota_z_prawem_awansu(tg):
    tg["boty"]["tok-main"][2]["can_promote_members"] = False
    with pytest.raises(tgpanel.ZlaZmiana, match="Add new admins"):
        tgpanel.zrob_adminem(None, "env:mgmt", JA)


def test_awans_po_id(tg):
    r = client.post("/api/admin/tg-panel/channels/env:mgmt/promote", headers=ADMIN, json={"user": JA})
    assert r.status_code == 200 and r.json()["status"] == "promoted" and r.json()["user_id"] == JA


def test_nieznany_nick_prosi_o_id(tg):
    r = client.post("/api/admin/tg-panel/channels/env:mgmt/promote", headers=ADMIN,
                    json={"user": "@ktos_obcy"})
    assert r.status_code == 400 and "numeric ID" in r.json()["detail"]


def test_nick_sparowanego_konta(tg):
    from app.db import SessionLocal
    from app.models import Trader
    s = SessionLocal()
    s.add(Trader(email="tgnick@example.com", password_hash="x",
                 telegram_username="@Sparowany", telegram_user_id=JA))
    s.commit()
    s.close()
    tg["ja"] = "left"
    r = client.post("/api/admin/tg-panel/channels/env:mgmt/promote", headers=ADMIN,
                    json={"user": "sparowany"})
    assert r.status_code == 200 and r.json()["status"] == "join_first" and r.json()["user_id"] == JA


def test_endpoint_wymaga_sparowanego_telegrama():
    r = client.post("/api/admin/tg-panel/channels/env:mgmt/make-me-admin", headers=ADMIN)
    assert r.status_code == 400 and "Link your Telegram" in r.json()["detail"]
