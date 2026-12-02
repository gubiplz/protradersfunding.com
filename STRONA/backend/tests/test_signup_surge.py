"""Nalot rejestracji: konta założone w jego trakcie czekają na zwolnienie przez admina.

01.12.2026 przyszło 529 rejestracji z 280 adresów IP, w większości przez
prawdziwe konta Google. Limit na IP i captcha tego nie widzą — widać to dopiero
w sumie. Konto z nalotu powstaje i działa, ale nie dostaje darmowej Trade Case
ani powitania, dopóki admin go nie zwolni.

pytest współdzieli bazę i w ostatnim kwadransie są w niej rejestracje z innych
plików, więc próg liczony jest od stanu zastanego, a po teście wszystko wraca.
"""
import itertools
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, catalog, trade_case  # noqa: E402
from app import main as main_mod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AppSetting, MailLog, Trader  # noqa: E402

init_db()
_s = SessionLocal()
catalog.seed_products(_s)
_s.close()

LICZNIK = itertools.count(1)
client = TestClient(app)


def _admin():
    s = SessionLocal()
    tr = Trader(email=f"surge-admin-{auth.secrets.token_hex(3)}@test.pl",
                password_hash=auth.hash_password("haslo1234"), full_name="Surge Admin",
                referral_code=auth.secrets.token_hex(4), is_admin=True)
    s.add(tr); s.commit()
    naglowek = {"Authorization": f"Bearer {auth.make_token(tr.id)}"}
    s.close()
    return naglowek


ADMIN = _admin()


def _teraz():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sprzataj():
    s = SessionLocal()
    try:
        s.query(AppSetting).filter(AppSetting.key.in_(
            (main_mod.SIGNUP_SURGE_KLUCZ, trade_case.KLUCZ))).delete(synchronize_session=False)
        s.query(Trader).filter(Trader.signup_hold.is_(True)).update(
            {Trader.signup_hold: False}, synchronize_session=False)
        s.commit()
    finally:
        s.close()
    trade_case._CACHE.update(ts=0.0, val=None)


@pytest.fixture
def prog(monkeypatch):
    """`prog(k)`: nalot zaczyna się, gdy od TERAZ przybędzie k rejestracji."""
    s = get_settings()
    alerty = []
    monkeypatch.setattr(main_mod, "_alert_o_nalocie", lambda n15, n60: alerty.append((n15, n60)))
    monkeypatch.setattr(s, "signup_surge_hour", 0, raising=False)
    _sprzataj()

    def ustaw(k):
        sesja = SessionLocal()
        try:
            n15, _ = main_mod._nalot_liczby(sesja, _teraz())
        finally:
            sesja.close()
        monkeypatch.setattr(s, "signup_surge_15min", n15 + k, raising=False)
        return alerty
    yield ustaw
    _sprzataj()


def _signup():
    email = f"surge{next(LICZNIK)}-{auth.secrets.token_hex(3)}@test.pl"
    r = client.post("/api/auth/signup", json={"email": email, "password": "haslo12345",
                                              "terms_accepted": True})
    assert r.status_code == 200, r.text
    return email, {"Authorization": f"Bearer {r.json()['token']}"}


def _trader(email):
    s = SessionLocal()
    try:
        return s.query(Trader).filter(Trader.email == email).one()
    finally:
        s.close()


def _potwierdz(email, h):
    r = client.post("/api/me/verify-email", headers=h, json={"code": _trader(email).email_verify_code})
    assert r.status_code == 200, r.text


def _powitania(email):
    s = SessionLocal()
    try:
        return s.query(MailLog).filter(MailLog.event == "welcome", MailLog.to_email == email).count()
    finally:
        s.close()


def test_wylaczone_progi_nic_nie_wstrzymuja(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "signup_surge_15min", 0, raising=False)
    monkeypatch.setattr(s, "signup_surge_hour", 0, raising=False)
    email, _ = _signup()
    assert not _trader(email).signup_hold


def test_ponizej_progu_konto_jest_zwykle(prog):
    alerty = prog(5)
    email, h = _signup()
    assert not _trader(email).signup_hold
    _potwierdz(email, h)
    assert _powitania(email) == 1
    assert client.get("/api/me/case", headers=h).json()["available"] is True
    assert alerty == []


def test_nalot_wstrzymuje_nowe_konta_i_te_ktore_go_wywolaly(prog):
    alerty = prog(2)
    pierwszy, _ = _signup()
    drugi, _ = _signup()
    assert not _trader(pierwszy).signup_hold and not _trader(drugi).signup_hold
    trzeci, _ = _signup()                     # dwie rejestracje już są: próg osiągnięty
    assert _trader(trzeci).signup_hold
    # konta sprzed wykrycia, które próg wywołały, też czekają
    assert _trader(pierwszy).signup_hold and _trader(drugi).signup_hold
    czwarty, _ = _signup()
    assert _trader(czwarty).signup_hold
    assert len(alerty) == 1                   # alert raz na nalot, nie co rejestrację


def test_wstrzymane_konto_bez_skrzynki_i_bez_powitania_az_do_zwolnienia(prog):
    prog(0)
    email, h = _signup()
    assert _trader(email).signup_hold
    _potwierdz(email, h)
    assert _powitania(email) == 0
    stan = client.get("/api/me/case", headers=h).json()
    assert stan["available"] is False and stan["reason"] == "review"
    assert client.post("/api/me/case/open", headers=h, json={"card": 0}).status_code == 403

    lista = client.get("/api/admin/traders", headers=ADMIN).json()
    assert next(t for t in lista if t["email"] == email)["signup_hold"] is True
    stan_nalotu = client.get("/api/admin/signup-surge", headers=ADMIN).json()
    assert stan_nalotu["active"] is True and stan_nalotu["held"] >= 1

    r = client.post("/api/admin/signup-hold/release", headers=ADMIN,
                    json={"ids": [_trader(email).id]})
    assert r.json() == {"released": 1}
    assert client.get("/api/me/case", headers=h).json()["available"] is True
    assert client.post("/api/me/case/open", headers=h, json={"card": 0}).status_code == 200


def test_nalot_wygasa_sam_i_da_sie_go_zakonczyc_recznie(prog):
    prog(0)
    a, _ = _signup()
    assert _trader(a).signup_hold
    assert client.post("/api/admin/signup-surge/end", headers=ADMIN).status_code == 200
    b, _ = _signup()                          # liczniki dalej ponad progiem, ale admin wyciszył
    assert not _trader(b).signup_hold
    assert client.get("/api/admin/signup-surge", headers=ADMIN).json()["active"] is False
    assert _trader(a).signup_hold             # wstrzymane wcześniej zostają wstrzymane

    # minął czas: nalot bez nowych przekroczeń kończy się sam
    prog(1000)
    s = SessionLocal()
    s.get(AppSetting, main_mod.SIGNUP_SURGE_KLUCZ).value = json.dumps(
        {"until": (_teraz() - timedelta(minutes=1)).isoformat()})
    s.commit(); s.close()
    c, _ = _signup()
    assert not _trader(c).signup_hold
    # a trwający jeszcze nalot wstrzymuje także poniżej progu
    s = SessionLocal()
    s.get(AppSetting, main_mod.SIGNUP_SURGE_KLUCZ).value = json.dumps(
        {"until": (_teraz() + timedelta(hours=1)).isoformat()})
    s.commit(); s.close()
    d, _ = _signup()
    assert _trader(d).signup_hold


def test_hurtowe_usuwanie_tylko_wstrzymanych(prog):
    prog(0)
    wstrzymany, _ = _signup()
    assert client.post("/api/admin/signup-surge/end", headers=ADMIN).status_code == 200
    zwykly, _ = _signup()
    ids = [_trader(wstrzymany).id, _trader(zwykly).id]
    r = client.post("/api/admin/signup-hold/delete", headers=ADMIN, json={"ids": ids})
    assert r.json() == {"deleted": 1, "kept_paying": 0}
    s = SessionLocal()
    try:
        assert s.query(Trader).filter(Trader.email == wstrzymany).count() == 0
        assert s.query(Trader).filter(Trader.email == zwykly).count() == 1
    finally:
        s.close()


def test_alert_idzie_do_adminow(monkeypatch):
    zlapane = []
    monkeypatch.setattr(main_mod.notify, "notify_admins",
                        lambda event, title, body="", url="/admin", tag=None: zlapane.append((event, url)))
    monkeypatch.setattr(main_mod.notify, "w_tle", lambda fn, *a: None)
    main_mod._alert_o_nalocie(12, 30)
    assert zlapane == [("admin_signup_surge", "/admin#clients:held")]
