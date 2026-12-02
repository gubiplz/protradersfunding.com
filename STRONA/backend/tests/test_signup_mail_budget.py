"""Budżet maili rejestracyjnych: farma kont nie może przepalić dziennego limitu SMTP.

01.12.2026 farma wygenerowała 855 maili (kod + powitanie) w dwie godziny, a Brevo
Free (300/dobę) wypuszczał nadmiar przez kolejne dni — resety hasła i zakupy
czekały za nimi. Rejestracje mają swój budżet; po jego wyczerpaniu rejestracja
dostaje 429 PRZED założeniem konta, a maile spoza rejestracji idą jak zwykle.

pytest współdzieli bazę — progi podmieniane na czas testu, wiersze sprzątane.
"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import catalog, notify  # noqa: E402
from app import main as main_mod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import MailLog, Trader  # noqa: E402

init_db()
_s = SessionLocal()
catalog.seed_products(_s)
_s.close()


@pytest.fixture
def progi(monkeypatch):
    s = get_settings()

    def ustaw(godzina, doba):
        monkeypatch.setattr(s, "signup_mail_hourly_cap", godzina, raising=False)
        monkeypatch.setattr(s, "signup_mail_daily_cap", doba, raising=False)
    ustaw(10_000, 10_000)
    main_mod._RL_HITS.clear()
    yield ustaw
    main_mod._RL_HITS.clear()


def _signup(c, email):
    return c.post("/api/auth/signup", json={"email": email, "password": "haslo12345",
                                            "terms_accepted": True})


def _ile_kont(email):
    s = SessionLocal()
    try:
        return s.query(Trader).filter(Trader.email == email).count()
    finally:
        s.close()


def test_wyczerpany_budzet_429_bez_zakladania_konta(progi):
    progi(0, 10_000)
    with TestClient(app) as c:
        r = _signup(c, "budzet-pelny@test.pl")
    assert r.status_code == 429 and "try again" in r.json()["detail"]
    assert _ile_kont("budzet-pelny@test.pl") == 0


def test_wolny_budzet_rejestracja_przechodzi(progi):
    with TestClient(app) as c:
        r = _signup(c, "budzet-wolny@test.pl")
    assert r.status_code == 200
    assert _ile_kont("budzet-wolny@test.pl") == 1


def test_dobowy_prog_tez_zatrzymuje(progi):
    progi(10_000, 0)
    assert notify.budzet_rejestracji_wyczerpany() is True


def test_licza_sie_tylko_udane_maile_rejestracyjne_z_okna(progi):
    s = SessionLocal()
    teraz = datetime.now(timezone.utc).replace(tzinfo=None)
    przed = s.query(MailLog).filter(MailLog.event.in_(notify.BUDZET_REJESTRACJI),
                                    MailLog.ok.is_(True),
                                    MailLog.ts >= teraz - timedelta(hours=1)).count()
    wiersze = [MailLog(event="verify_email", to_email="b1@test.pl", subject="t", ok=True, ts=teraz),
               MailLog(event="welcome", to_email="b2@test.pl", subject="t", ok=True, ts=teraz),
               MailLog(event="verify_email", to_email="b3@test.pl", subject="t", ok=False, ts=teraz),
               MailLog(event="password_reset", to_email="b4@test.pl", subject="t", ok=True, ts=teraz)]
    s.add_all(wiersze)
    s.commit()
    try:
        progi(przed + 2, 10_000)
        assert notify.budzet_rejestracji_wyczerpany() is True
        progi(przed + 3, 10_000)
        assert notify.budzet_rejestracji_wyczerpany() is False
    finally:
        for w in wiersze:
            s.delete(w)
        s.commit()
        s.close()


def test_powitanie_pominiete_a_reset_hasla_nie(progi):
    progi(0, 0)
    powod = notify.send_now("welcome", "budzet-powitanie@test.pl", {"name": "X"})
    assert powod and "budżet" in powod
    reset = notify.send_now("password_reset", "budzet-reset@test.pl",
                            {"name": "X", "reset_url": "https://example.com/r"})
    assert not reset or "budżet" not in reset


def test_wyczerpany_budzet_wskazuje_google_gdy_jest_wlaczone(progi, monkeypatch):
    monkeypatch.setattr(get_settings(), "google_client_id", "klient.apps.googleusercontent.com",
                        raising=False)
    progi(0, 10_000)
    with TestClient(app) as c:
        r = _signup(c, "budzet-google@test.pl")
    assert r.status_code == 429 and "Continue with Google" in r.json()["detail"]
    assert _ile_kont("budzet-google@test.pl") == 0
