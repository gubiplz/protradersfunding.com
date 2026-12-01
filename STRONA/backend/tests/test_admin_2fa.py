"""Zabezpieczenia z 01.12.2026: 2FA admina, rate-limit w bazie, nagłówki bezpieczeństwa.

Hasło admina (albo Google, albo reset) daje tylko bilet; sesję z prawami admina
wydaje dopiero kod z aplikacji. Sesja admina bez znacznika mfa nie działa nigdzie.
"""
import base64
import hashlib
import hmac
import os
import struct
import tempfile
import time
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
def _2fa_wlaczone(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_2fa", True)


def _kod(sekret: str, przesuniecie: int = 0) -> str:
    klucz = base64.b32decode(sekret)
    h = hmac.new(klucz, struct.pack(">Q", int(time.time() // 30) + przesuniecie), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def _konto(admin: bool = True, totp: str | None = None) -> str:
    n = next(LICZNIK)
    email = f"mfa{n}@ptf.test"
    s = SessionLocal()
    s.add(Trader(email=email, password_hash=auth.hash_password("haslo1234"), full_name="Mfa Test",
                 is_admin=admin, referral_code=f"MFA{n:05d}", totp_secret=totp))
    s.commit()
    s.close()
    return email


def _login(email: str, c: TestClient = client):
    return c.post("/api/auth/login", json={"email": email, "password": "haslo1234"})


def test_totp_zgodny_z_rfc6238():
    sekret = base64.b32encode(b"12345678901234567890").decode()
    assert auth.totp_ok(sekret, "287082", now=59)          # wektor RFC 6238, 6 cyfr
    assert not auth.totp_ok(sekret, "287083", now=59)
    assert not auth.totp_ok(sekret, "287082", now=59 + 120)  # poza oknem ±30 s
    assert not auth.totp_ok(sekret, "abcdef", now=59)


def test_parowanie_i_logowanie_kodem():
    email = _konto()
    c = TestClient(app)
    r = _login(email, c)
    assert r.status_code == 200
    d = r.json()
    assert d["mfa_required"] and d["enroll"] and "token" not in d
    assert "pf_session" not in c.cookies
    assert d["secret"] and "<svg" in d["qr_svg"]

    zly = c.post("/api/auth/2fa", json={"ticket": d["mfa_ticket"], "code": "000000", "secret": d["secret"]})
    assert zly.status_code == 401

    ok = c.post("/api/auth/2fa", json={"ticket": d["mfa_ticket"], "code": _kod(d["secret"]),
                                       "secret": d["secret"]})
    assert ok.status_code == 200
    token = ok.json()["token"]
    assert c.get(ADMIN_API, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.get("/admin").status_code == 200              # ciasteczko z sesją mfa

    # Drugie logowanie: bez QR, a podsunięty inny sekret nie podmienia sparowanego.
    d2 = _login(email).json()
    assert d2["mfa_required"] and not d2["enroll"] and "secret" not in d2
    obcy = auth.totp_new_secret()
    assert client.post("/api/auth/2fa", json={"ticket": d2["mfa_ticket"], "code": _kod(obcy),
                                              "secret": obcy}).status_code == 401
    assert client.post("/api/auth/2fa", json={"ticket": d2["mfa_ticket"],
                                              "code": _kod(d["secret"])}).status_code == 200


def test_sesja_admina_bez_mfa_nie_dziala():
    email = _konto(totp=auth.totp_new_secret())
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


def test_trader_loguje_sie_bez_zmian():
    d = _login(_konto(admin=False)).json()
    assert d["token"] and "mfa_required" not in d


def test_bilet_umiera_po_zmianie_hasla():
    sekret = auth.totp_new_secret()
    email = _konto(totp=sekret)
    bilet = _login(email).json()["mfa_ticket"]
    s = SessionLocal()
    tr = s.query(Trader).filter(Trader.email == email).first()
    tr.password_hash = auth.hash_password("nowe-haslo-99")
    s.commit()
    s.close()
    assert client.post("/api/auth/2fa", json={"ticket": bilet, "code": _kod(sekret)}).status_code == 401


def test_reset_hasla_admina_konczy_sie_na_kodzie():
    email = _konto(totp=auth.totp_new_secret())
    s = SessionLocal()
    tr = s.query(Trader).filter(Trader.email == email).first()
    reset = auth.make_reset_token(tr.id, tr.password_hash)
    s.close()
    d = client.post("/api/auth/reset", json={"token": reset, "password": "nowe-haslo-99"}).json()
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
