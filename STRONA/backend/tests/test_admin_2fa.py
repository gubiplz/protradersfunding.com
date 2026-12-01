"""Zabezpieczenia z 01.12.2026: 2FA admina, rate-limit w bazie, nagłówki bezpieczeństwa.

Admin logujący się z nowego IP dostaje kod od bota na Telegramie; sesję z prawami
admina wydaje dopiero ten kod, a IP trafia na listę zaufanych. Sesja admina bez
znacznika mfa nie działa nigdzie.
"""
import os
import re
import tempfile
from itertools import count

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.requests import Request  # noqa: E402

from app import auth, main  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import RateLimitHit, Trader  # noqa: E402

init_db()
client = TestClient(app)
LICZNIK = count(1)
ADMIN_API = "/api/admin/payout-engine"


@pytest.fixture(autouse=True)
def dm(monkeypatch):
    """2FA włączone, a DM-y bota lądują w liście zamiast na Telegramie."""
    monkeypatch.setattr(get_settings(), "admin_2fa", True)
    wyslane: list[tuple[str, str]] = []

    def _dm(chat_id, text, **_):
        wyslane.append((str(chat_id), text))
        return True, ""
    monkeypatch.setattr(main.telegram, "send_dm", _dm)
    return wyslane


def _kod(wyslane) -> str:
    return re.search(r"Code: (\d{6})", wyslane[-1][1]).group(1)


def _konto(admin: bool = True, tg: str | None = None) -> str:
    n = next(LICZNIK)
    email = f"mfa{n}@ptf.test"
    s = SessionLocal()
    s.add(Trader(email=email, password_hash=auth.hash_password("haslo1234"), full_name="Mfa Test",
                 is_admin=admin, referral_code=f"MFA{n:05d}", telegram_user_id=tg))
    s.commit()
    s.close()
    return email


def _ip() -> str:
    return f"203.0.{next(LICZNIK) % 250}.{next(LICZNIK) % 250}"


def _login(email: str, ip: str, c: TestClient = client):
    return c.post("/api/auth/login", json={"email": email, "password": "haslo1234"},
                  headers={"x-forwarded-for": ip})


def _2fa(bilet: str, kod: str, ip: str, c: TestClient = client):
    return c.post("/api/auth/2fa", json={"ticket": bilet, "code": kod}, headers={"x-forwarded-for": ip})


def test_kod_w_bilecie_tylko_jako_hmac():
    bilet, kod = auth.make_mfa_ticket(7, "hash", "1.2.3.4")
    dane = auth.parse_mfa_ticket(bilet)
    assert kod not in bilet and auth.mfa_code_ok(dane, kod)
    assert not auth.mfa_code_ok(dane, f"{(int(kod) + 1) % 1_000_000:06d}")


def test_nowe_ip_wymaga_kodu_a_znane_juz_nie(dm):
    email, ip = _konto(tg="111"), _ip()
    c = TestClient(app)
    d = _login(email, ip, c).json()
    assert d["mfa_required"] and "token" not in d and "pf_session" not in c.cookies
    assert dm[-1][0] == "111" and ip in dm[-1][1]

    assert _2fa(d["mfa_ticket"], "000000" if _kod(dm) != "000000" else "111111", ip, c).status_code == 401
    ok = _2fa(d["mfa_ticket"], _kod(dm), ip, c)
    assert ok.status_code == 200
    token = ok.json()["token"]
    assert c.get(ADMIN_API, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.get("/admin").status_code == 200

    wyslanych = len(dm)
    znane = _login(email, ip).json()                 # to samo IP: od razu sesja z mfa
    assert znane["token"] and len(dm) == wyslanych
    assert client.get(ADMIN_API, headers={"Authorization": f"Bearer {znane['token']}"}).status_code == 200
    assert _login(email, _ip()).json()["mfa_required"]   # inne IP: znowu kod


def test_admin_bez_telegrama_kod_idzie_do_adminow_z_telegramem(dm):
    _konto(tg="222")
    email = _konto(tg=None)
    assert _login(email, _ip()).json()["mfa_required"]
    assert "222" in {c for c, _ in dm} and email in dm[-1][1]


def test_kod_nie_doszedl_to_brak_sesji(monkeypatch):
    monkeypatch.setattr(main.telegram, "send_dm", lambda *a, **k: (False, "chat not found"))
    r = _login(_konto(tg="333"), _ip())
    assert r.status_code == 503 and "token" not in r.json()


def test_bilet_z_innego_ip_odrzucony(dm):
    email, ip = _konto(tg="444"), _ip()
    bilet = _login(email, ip).json()["mfa_ticket"]
    assert _2fa(bilet, _kod(dm), _ip()).status_code == 401


def test_sesja_admina_bez_mfa_nie_dziala():
    email = _konto(tg="555")
    s = SessionLocal()
    tr = s.query(Trader).filter(Trader.email == email).first()
    stary = auth.make_token(tr.id, tr.password_hash)
    s.close()
    h = {"Authorization": f"Bearer {stary}"}
    assert client.get(ADMIN_API, headers=h).status_code == 403
    assert client.get("/api/auth/me", headers=h).status_code == 401
    c = TestClient(app)
    c.cookies.set("pf_session", stary)
    assert c.get("/admin").status_code == 404


def test_trader_loguje_sie_bez_zmian(dm):
    d = _login(_konto(admin=False), _ip()).json()
    assert d["token"] and "mfa_required" not in d and not dm


def test_bilet_umiera_po_zmianie_hasla(dm):
    email, ip = _konto(tg="666"), _ip()
    bilet = _login(email, ip).json()["mfa_ticket"]
    s = SessionLocal()
    tr = s.query(Trader).filter(Trader.email == email).first()
    tr.password_hash = auth.hash_password("nowe-haslo-99")
    s.commit()
    s.close()
    assert _2fa(bilet, _kod(dm), ip).status_code == 401


def test_reset_hasla_admina_konczy_sie_na_kodzie():
    email = _konto(tg="777")
    s = SessionLocal()
    tr = s.query(Trader).filter(Trader.email == email).first()
    reset = auth.make_reset_token(tr.id, tr.password_hash)
    s.close()
    d = client.post("/api/auth/reset", json={"token": reset, "password": "nowe-haslo-99"},
                    headers={"x-forwarded-for": _ip()}).json()
    assert d["mfa_required"] and "token" not in d


def _request(ip: str) -> Request:
    return Request({"type": "http", "headers": [(b"x-forwarded-for", ip.encode())],
                    "client": (ip, 1), "method": "POST", "path": "/"})


def test_rate_limit_liczy_w_bazie_wspolnie_dla_instancji(monkeypatch):
    monkeypatch.setattr(main, "_RL_DISABLED", False)
    ip = f"10.9.{next(LICZNIK)}.1"
    for _ in range(3):
        main._rate_limit(_request(ip), "test_rl", 3)
        main._RL_HITS.clear()                 # inna instancja = pusta pamięć
    with pytest.raises(HTTPException) as e:
        main._rate_limit(_request(ip), "test_rl", 3)
    assert e.value.status_code == 429
    main._rate_limit(_request(ip + "0"), "test_rl", 3)   # inne IP ma własny licznik
    s = SessionLocal()
    assert s.query(RateLimitHit).filter(RateLimitHit.key == f"test_rl:{ip}").one().hits == 4
    s.close()


def test_naglowki_bezpieczenstwa():
    for sciezka in ("/", "/api/products"):
        h = client.get(sciezka).headers
        assert h["x-frame-options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in h["content-security-policy"]
        assert h["strict-transport-security"].startswith("max-age=")
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "strict-origin-when-cross-origin"
