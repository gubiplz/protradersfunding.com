"""Automatyczne płatności USDT (TRC-20): unikalna kwota per zamówienie, serwer
czyta przelewy na portfel z TronGrid i sam domyka zamówienie.

TronGrid jest tu atrapą — testy sprawdzają dopasowanie, odporność na podróbki
tokena, podwójne użycie transakcji i dostęp, nie sieć.
"""
import io
import json
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

_db = os.path.join(tempfile.gettempdir(), f"pf_test_crypto_{os.getpid()}_{uuid.uuid4().hex}.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _db
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from tests.conftest import CHECKOUT_CONSENT  # noqa: E402
from app import auth, catalog, crypto_pay, notify, regional  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import CryptoTransfer, Order, Trader  # noqa: E402

init_db()
s = SessionLocal(); catalog.seed_products(s); s.close()
client = TestClient(app)
ADMIN = {"X-Admin-Token": get_settings().admin_token}
IN = {"x-vercel-ip-country": "IN"}
PORTFEL = "TQrY8tryqsYVCYS3MFbtffiPp2ccyn4STm"
LICZNIK = iter(range(10000))
TX = iter(range(100000))


@pytest.fixture(autouse=True)
def _ustawienia(monkeypatch):
    s = SessionLocal()
    regional.zapisz(s, True, None)
    crypto_pay.zapisz(s, True, PORTFEL)
    s.close()
    crypto_pay._OSTATNIO["ts"] = 0.0
    # Pelne dolary = 10 kwot na cene; zamowienia z poprzednich testow nie moga ich zajmowac.
    s = SessionLocal()
    s.query(Order).filter(Order.provider == "crypto", Order.status == "pending").update({"status": "failed"})
    s.commit(); s.close()
    monkeypatch.setattr(notify, "send", lambda *a, **k: True)
    yield
    s = SessionLocal()
    regional.zapisz(s, False, regional.DOMYSLNE_PCT)
    crypto_pay.zapisz(s, False, "")
    s.close()


def _trader():
    email = f"crypto{next(LICZNIK)}@test.pl"
    s = SessionLocal()
    tr = Trader(email=email, password_hash=auth.hash_password("haslo12345"),
                full_name="Coin Tester", first_name="Coin", last_name="Tester",
                phone="+2348012345678", phone_country="NG",
                referral_code=email.split("@")[0].upper())
    s.add(tr); s.commit(); tid = tr.id; s.close()
    return tid, {"Authorization": f"Bearer {auth.make_token(tid)}"}


def _kup(h, kraj=IN, product="2step-25k"):
    return client.post("/api/checkout", headers={**h, **kraj}, json={
        "product_key": product, "pay_method": "crypto", "first_name": "Coin",
        "last_name": "Tester", "phone": "8012345678", "phone_country": "NG", **CHECKOUT_CONSENT})


def _przelew(kwota, kiedy=None, tx=None, frm="TSender111111111111111111111111111"):
    return {"tx": tx or f"tx{next(TX):060d}", "from": frm, "amount": kwota,
            "at": kiedy or datetime.now(timezone.utc).replace(tzinfo=None)}


def test_checkout_krypto_daje_unikalna_kwote_i_adres():
    _, h = _trader()
    r = _kup(h)
    assert r.status_code == 200, r.text
    c = r.json()["crypto"]
    assert c["address"] == PORTFEL and c["network"] == "USDT (TRC-20)"
    # Pełne dolary: bez centów, nigdy więcej niż cena.
    assert 140 <= c["amount"] <= 149 and c["amount"] == int(c["amount"]) and c["status"] == "pending"
    # Odliczanie w portalu robi Date.parse — "…+00:00Z" dawało NaN i od razu „Still checking”.
    assert c["expires_at"].endswith("Z") and "+" not in c["expires_at"]
    _, h2 = _trader()
    c2 = _kup(h2).json()["crypto"]
    assert c2["amount"] != c["amount"]


def test_krypto_niedostepne_bez_ceny_regionalnej_i_po_wylaczeniu():
    _, h = _trader()
    assert _kup(h, kraj={"x-vercel-ip-country": "US"}).status_code == 400
    s = SessionLocal(); crypto_pay.zapisz(s, False, PORTFEL); s.close()
    assert _kup(h).status_code == 400


def test_dokladna_kwota_oplaca_zamowienie(monkeypatch):
    tid, h = _trader()
    c = _kup(h).json()["crypto"]
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [_przelew(c["amount"])])
    st = client.get(f"/api/checkout/crypto/{c['order_id']}", headers=h).json()
    assert st["status"] == "paid" and st["tx"]
    s = SessionLocal()
    o = s.get(Order, c["order_id"])
    assert o.provider == "crypto" and o.pay_method == "usdt_trc20" and o.account_id
    assert o.flag is None
    s.close()


def test_zla_kwota_trafia_do_nieprzypisanych_a_admin_przypisuje(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    zly = _przelew(c["amount"] + 5)
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [zly])
    r = client.get("/api/cron/crypto", headers=ADMIN)
    assert r.status_code == 200 and r.json()["paid"] == []
    lista = client.get("/api/admin/crypto-pay", headers=ADMIN).json()["unmatched"]
    assert any(t["tx"] == zly["tx"] for t in lista)
    r = client.post(f"/api/admin/crypto-transfers/{zly['tx']}/assign", headers=ADMIN,
                    json={"order_id": c["order_id"]})
    assert r.status_code == 200, r.text
    s = SessionLocal()
    assert s.get(Order, c["order_id"]).status == "paid"
    assert s.get(CryptoTransfer, zly["tx"]).status == "matched"
    s.close()
    # Ta sama wpłata nie opłaci drugiego zamówienia.
    _, h2 = _trader()
    c2 = _kup(h2).json()["crypto"]
    r = client.post(f"/api/admin/crypto-transfers/{zly['tx']}/assign", headers=ADMIN,
                    json={"order_id": c2["order_id"]})
    assert r.status_code == 400


def test_ta_sama_transakcja_nie_placi_dwa_razy(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    p = _przelew(c["amount"])
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [p])
    assert client.get("/api/cron/crypto", headers=ADMIN).json()["paid"] == [c["order_id"]]
    assert client.get("/api/cron/crypto", headers=ADMIN).json()["paid"] == []


def test_przelew_sprzed_zamowienia_nie_pasuje(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    stary = _przelew(c["amount"], kiedy=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=3))
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [stary])
    client.get("/api/cron/crypto", headers=ADMIN)
    s = SessionLocal()
    assert s.get(Order, c["order_id"]).status == "pending"
    s.close()


def test_spozniona_wplata_do_24h_dziala_a_po_24h_zamowienie_failed(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    s = SessionLocal()
    o = s.get(Order, c["order_id"])
    o.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=5)
    s.commit(); s.close()
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [_przelew(c["amount"])])
    assert client.get("/api/cron/crypto", headers=ADMIN).json()["paid"] == [c["order_id"]]

    _, h2 = _trader()
    c2 = _kup(h2).json()["crypto"]
    s = SessionLocal()
    o = s.get(Order, c2["order_id"])
    o.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=25)
    s.commit(); s.close()
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [])
    client.get("/api/cron/crypto", headers=ADMIN)
    s = SessionLocal()
    assert s.get(Order, c2["order_id"]).status == "failed"
    s.close()


def test_przelewy_odrzucaja_podrobiony_token_i_cudzy_adres(monkeypatch):
    dane = {"data": [
        {"transaction_id": "a" * 64, "to": PORTFEL, "from": "TX", "type": "Transfer", "value": "148990000",
         "block_timestamp": 1796428701000,
         "token_info": {"address": crypto_pay.USDT_TRC20, "decimals": 6, "symbol": "USDT"}},
        {"transaction_id": "b" * 64, "to": PORTFEL, "from": "TX", "type": "Transfer", "value": "148990000",
         "block_timestamp": 1796428701000,
         "token_info": {"address": "TFakeUSDTcontract11111111111111111", "decimals": 6, "symbol": "USDT"}},
        {"transaction_id": "c" * 64, "to": "TSomeoneElse1111111111111111111111", "from": "TX",
         "type": "Transfer", "value": "148990000", "block_timestamp": 1796428701000,
         "token_info": {"address": crypto_pay.USDT_TRC20, "decimals": 6}},
    ], "meta": {}}

    class _Odp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(crypto_pay.urllib.request, "urlopen",
                        lambda req, timeout=10: _Odp(json.dumps(dane).encode()))
    wynik = crypto_pay.przelewy(PORTFEL, datetime(2026, 12, 1))
    assert [w["tx"] for w in wynik] == ["a" * 64] and wynik[0]["amount"] == 148.99


def test_status_widzi_tylko_wlasciciel_a_cron_wymaga_sekretu():
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    _, obcy = _trader()
    assert client.get(f"/api/checkout/crypto/{c['order_id']}", headers=obcy).status_code == 404
    assert client.get("/api/cron/crypto").status_code == 401


def test_panel_odrzuca_zly_adres_i_wlaczenie_bez_adresu():
    r = client.post("/api/admin/crypto-pay", headers=ADMIN, json={"enabled": True, "address": "0xabc"})
    assert r.status_code == 400
    r = client.post("/api/admin/crypto-pay", headers=ADMIN, json={"enabled": True, "address": ""})
    assert r.status_code == 400
    r = client.post("/api/admin/crypto-pay", headers=ADMIN, json={"enabled": True, "address": PORTFEL})
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["address"] == PORTFEL


def test_katalog_mowi_portalowi_ze_krypto_jest_dostepne():
    p = {x["key"]: x for x in client.get("/api/products", headers=IN).json()}["2step-25k"]
    assert p["crypto_available"] is True
    us = {x["key"]: x for x in client.get("/api/products", headers={"x-vercel-ip-country": "US"}).json()}
    assert us["2step-25k"]["crypto_available"] is False


def test_ponowne_kup_zostawia_zamowienie_kwote_i_czas(monkeypatch):
    """Klient zapłacił, zamknął okno i kliknął „Buy” jeszcze raz — wpłata
    wysłana na pierwszą kwotę dalej musi trafić do tego zamówienia."""
    _, h = _trader()
    c1 = _kup(h).json()["crypto"]
    s = SessionLocal()
    o = s.get(Order, c1["order_id"])
    o.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=20)
    s.commit(); s.close()
    wyslany = _przelew(c1["amount"], kiedy=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=10))
    c2 = _kup(h).json()["crypto"]
    assert c2["order_id"] == c1["order_id"] and c2["amount"] == c1["amount"]
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [wyslany])
    assert client.get("/api/cron/crypto", headers=ADMIN).json()["paid"] == [c1["order_id"]]


def test_adres_z_literowka_odrzucony():
    zly = PORTFEL[:-1] + ("n" if PORTFEL[-1] != "n" else "m")
    assert crypto_pay.adres_poprawny(PORTFEL) and not crypto_pay.adres_poprawny(zly)
    r = client.post("/api/admin/crypto-pay", headers=ADMIN, json={"enabled": True, "address": zly})
    assert r.status_code == 400


def test_mail_automatu_podaje_dokladna_kwote_i_siec_bez_prosby_o_hash():
    ctx = {"name": "Coin", "product_label": "2-Step 25K", "amount": 148.99, "reference": "PTF-1",
           "wallet": PORTFEL, "network": "USDT (TRC-20)", "auto": True}
    _, tekst = notify._render("order_awaiting_payment", ctx)
    assert "$148.99" in tekst and "TRON (TRC-20)" in tekst and "transaction hash" not in tekst
    html = notify._render_html("order_awaiting_payment", ctx, "x") or ""
    assert "Complete payment" in html and "TXID" in tekst and "transaction hash" not in html
    _, reczny = notify._render("order_awaiting_payment", {**ctx, "auto": False})
    assert "transaction hash" in reczny


def test_mail_krypto_bez_centow_przy_pelnej_kwocie():
    ctx = {"name": "Coin", "product_label": "2-Step 25K", "amount": 148.0, "reference": "PTF-1",
           "wallet": PORTFEL, "network": "USDT (TRC-20)", "auto": True}
    _, tekst = notify._render("order_awaiting_payment", ctx)
    assert "$148\n" in tekst and "$148.00" not in tekst


def test_txid_od_klienta_placi_takze_przy_nadplacie(monkeypatch):
    """Gielda wyslala wiecej (albo inna kwote) — TXID wklejony w oknie i tak
    domyka zamowienie, jesli kwota nie jest mniejsza niz nalezna."""
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    tx = "ab" * 32
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [_przelew(c["amount"] + 3.5, tx=tx)])
    crypto_pay._OSTATNIO["ts"] = 0
    r = client.post(f"/api/checkout/crypto/{c['order_id']}/tx", headers=h, json={"tx": tx.upper()})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paid"


def test_txid_z_mniejsza_kwota_czeka_na_admina(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    tx = "cd" * 32
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [_przelew(c["amount"] - 1, tx=tx)])
    crypto_pay._OSTATNIO["ts"] = 0
    r = client.post(f"/api/checkout/crypto/{c['order_id']}/tx", headers=h, json={"tx": tx})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert r.json()["review"]["amount"] == c["amount"] - 1


def test_zly_txid_odrzucony_i_cudzy_hash_nie_przechodzi(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    assert client.post(f"/api/checkout/crypto/{c['order_id']}/tx", headers=h, json={"tx": "abc"}).status_code == 400
    _, h2 = _trader()
    assert client.post(f"/api/checkout/crypto/{c['order_id']}/tx", headers=h2, json={"tx": "ef" * 32}).status_code == 404


def test_stare_zamowienie_z_centami_dostaje_pelne_dolary_przy_otwarciu(monkeypatch):
    _, h = _trader()
    c = _kup(h).json()["crypto"]
    s = SessionLocal(); s.get(Order, c["order_id"]).amount_usd = 190.19; s.commit(); s.close()
    monkeypatch.setattr(crypto_pay, "przelewy", lambda adres, od, **k: [])
    st = client.get(f"/api/checkout/crypto/{c['order_id']}", headers=h).json()
    assert st["amount"] == int(st["amount"]) and 181 <= st["amount"] <= 190
