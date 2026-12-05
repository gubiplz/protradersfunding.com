"""Ceny regionalne (PPP): cena katalogowa przeliczona na siłę nabywczą kraju.

Kraj z IP (+ KYC) wybiera próg z danych Banku Światowego; cena regionalna
zastępuje katalogową dla tego kupującego, a kupony, oferty, BOGO i add-ony
liczą się od niej. Wyłącznik w panelu jest domyślnie OFF — wtedy wszyscy
widzą ceny katalogowe.
"""
import json
import os
import tempfile
import uuid

_db = os.path.join(tempfile.gettempdir(), f"pf_test_regional_{os.getpid()}_{uuid.uuid4().hex}.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _db
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
import stripe as stripe_sdk  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from tests.conftest import CHECKOUT_CONSENT  # noqa: E402
from app import auth, billing, catalog, crypto_pay, origin, regional  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AppSetting, Order, Trader  # noqa: E402

init_db()
s = SessionLocal(); catalog.seed_products(s); s.close()
client = TestClient(app)
ADMIN = {"X-Admin-Token": get_settings().admin_token}
IN = {"x-vercel-ip-country": "IN"}
LICZNIK = iter(range(10000))


@pytest.fixture(autouse=True)
def _wylacz_po_tescie():
    yield
    s = SessionLocal()
    regional.zapisz(s, False, regional.DOMYSLNE_PCT)
    crypto_pay.zapisz(s, False, "")
    bogo = s.get(AppSetting, billing.BOGO_KEY)
    if bogo:
        bogo.value = "0"
        s.commit()
    s.close()


def _wlacz(pct=None):
    s = SessionLocal()
    regional.zapisz(s, True, pct)
    s.close()


def _trader(kyc=None):
    email = f"regional{next(LICZNIK)}@test.pl"
    s = SessionLocal()
    tr = Trader(email=email, password_hash=auth.hash_password("haslo12345"),
                full_name="Reg Tester", first_name="Reg", last_name="Tester",
                phone="+919812345678", phone_country="IN", kyc_country=kyc,
                referral_code=email.split("@")[0].upper())
    s.add(tr); s.commit(); tid = tr.id; s.close()
    return tid, {"Authorization": f"Bearer {auth.make_token(tid)}"}


def _preview(h, extra="", kraj=IN):
    r = client.get("/api/checkout/preview?product_key=2step-25k" + extra, headers={**h, **kraj})
    assert r.status_code == 200, r.text
    return r.json()


# --- progi i zaokrąglenie ------------------------------------------------------

@pytest.mark.parametrize("iso,prog", [
    ("US", "T0"), ("PL", "T0"), ("SG", "T0"), ("AE", "T0"), ("QA", "T0"), ("KR", "T0"),
    ("IN", "T3"), ("NG", "T3"), ("PK", "T3"), ("BD", "T3"), ("EG", "T3"),
    ("KE", "T2"), ("ZA", "T2"), ("PH", "T2"),
    ("BR", "T1"), ("MX", "T1"), ("CN", "T1"),
    ("LR", "T3"),   # artefakt kursowy (0,0) + low-tier → najgłębszy próg
    ("IR", "T0"),   # artefakt kursowy (2,2) bez low-tier → pełna cena
    ("XX", "T0"), ("", "T0"), (None, "T0"),
])
def test_prog_kraju_z_danych(iso, prog):
    assert regional.prog_kraju(iso) == prog


def test_cena_w_dol_do_dziewiatki():
    t3 = regional.Region("T3", "IN", 50)
    assert [regional.cena(v, t3) for v in (299, 199, 149, 369, 8999)] == [149, 99, 69, 179, 4499]
    assert regional.cena(299, regional.Region("T1", "BR", 20)) == 239
    assert regional.cena(299, None) == 299


# --- kasa ----------------------------------------------------------------------

def test_wylacznik_off_daje_katalog():
    _, h = _trader()
    q = _preview(h)
    assert q["plan_price_usd"] == 299 and q["total_due_usd"] == 299


def test_indie_cena_i_addon_regionalne_a_checkout_zgodny_z_podgladem():
    _wlacz()
    tid, h = _trader()
    q = _preview(h, "&weekend=1")
    assert q["plan_price_usd"] == 149
    # Klient nie widzi, ze to cena regionalna — ani w UI, ani w JSON.
    assert "regional" not in q and "list_price_usd" not in q
    assert q["weekend_fee_usd"] == 99 and q["total_due_usd"] == 248
    r = client.post("/api/checkout", headers={**h, **IN}, json={
        "product_key": "2step-25k", "weekend_trading": True, "first_name": "Reg",
        "last_name": "Tester", "phone": "9812345678", "phone_country": "IN", **CHECKOUT_CONSENT})
    assert r.status_code == 200, r.text
    s = SessionLocal()
    o = s.get(Order, r.json()["order_id"])
    assert o.amount_usd == 248 and o.regional == "T3-IN" and o.coupon is None
    s.close()


def test_kyc_z_drozszego_kraju_wygrywa_z_ip():
    _wlacz()
    _, h = _trader(kyc="Poland")
    assert _preview(h)["plan_price_usd"] == 299


def test_ip_us_placi_katalog():
    _wlacz()
    _, h = _trader()
    assert _preview(h, kraj={"x-vercel-ip-country": "US"})["plan_price_usd"] == 299
    assert _preview(h, kraj={})["plan_price_usd"] == 299


def test_kupon_liczy_sie_od_ceny_regionalnej():
    _wlacz()
    _, h = _trader()
    q = _preview(h, "&coupon=WELCOME10")
    assert q["plan_price_usd"] == 149 and q["total_due_usd"] == round(149 * 0.9, 2)


def test_instant_2m_tez_ma_cene_regionalna():
    _wlacz()
    _, h = _trader()
    r = client.get("/api/checkout/preview?product_key=instant-2m", headers={**h, **IN})
    assert r.json()["plan_price_usd"] == 4499


def test_procent_progu_z_panelu():
    r = client.post("/api/admin/regional-pricing", headers=ADMIN,
                    json={"enabled": True, "pct": {"T3": 60}})
    assert r.status_code == 200 and r.json()["pct"]["T3"] == 60 and "IN" in r.json()["tiers"]["T3"]
    _, h = _trader()
    assert _preview(h)["plan_price_usd"] == 119


def test_bogo_dalej_dziala_na_cenie_regionalnej():
    _wlacz()
    s = SessionLocal()
    row = s.get(AppSetting, billing.BOGO_KEY) or AppSetting(key=billing.BOGO_KEY)
    row.value = "1"; s.add(row); s.commit(); s.close()
    _, h = _trader()
    r = client.post("/api/checkout", headers={**h, **IN}, json={
        "product_key": "2step-25k", "first_name": "Reg", "last_name": "Tester",
        "phone": "9812345678", "phone_country": "IN", **CHECKOUT_CONSENT})
    s = SessionLocal()
    o = s.get(Order, r.json()["order_id"])
    assert o.bogo is True and o.amount_usd == 149
    s.close()


# --- powierzchnie z ceną --------------------------------------------------------

def test_katalog_api_i_strony_po_cenie_regionalnej():
    _wlacz()
    p = {x["key"]: x for x in client.get("/api/products", headers=IN).json()}["2step-25k"]
    assert p["price_usd"] == 149 and p["weekend_fee_usd"] == 99
    assert "regional" not in p and "list_price_usd" not in p
    assert p["crypto_available"] is False
    bez = {x["key"]: x for x in client.get("/api/products").json()}["2step-25k"]
    assert bez["price_usd"] == 299

    faq_in = client.get("/faq", headers=IN).text
    assert "start at $149 for a $25,000 account" in faq_in and "($99)" in faq_in
    assert "start at $299" in client.get("/faq").text

    home = client.get("/", headers=IN)
    assert home.status_code == 200 and '"price_usd": 149' in home.text.replace('":149', '": 149')
    assert "list_price_usd" not in home.text and '"regional"' not in home.text
    # Strona różni się per kraj — nie wolno jej cache'ować publicznie na CDN.
    cc = (home.headers.get("cache-control") or "").lower()
    assert "s-maxage" not in cc and "public" not in cc


# --- panel: Free i wypłata --------------------------------------------------------

def test_placacy_z_kraju_low_tier_nie_jest_free():
    tr = Trader(email="x@y.z", signup_country="IN")
    assert origin.pochodzenie(tr, None).free is True
    assert origin.pochodzenie(tr, None, paid=True).free is False
    assert origin.pochodzenie(tr, None, free_grant=True, paid=True).free is True


def test_ostrzezenie_przy_wyplacie_gdy_kyc_z_drozszego_kraju():
    s = SessionLocal()
    o = Order(trader_id=1, product_key="2step-25k", amount_usd=149.0, regional="T3-IN")
    w = regional.ostrzezenie(s, o, "Poland")
    assert "KYC country PL" in w and "$150" in w
    assert regional.ostrzezenie(s, o, "India") is None
    o.pay_country, o.pay_method = "US", "card"
    assert "paid with a US card" in regional.ostrzezenie(s, o, "India")
    s.close()


# --- Stripe: metoda i kraj płatności ---------------------------------------------

class _FakeStripe:
    error = stripe_sdk.error

    class Webhook:
        @staticmethod
        def construct_event(payload, sig, secret):
            return json.loads(payload.decode())

    class PaymentIntent:
        @staticmethod
        def retrieve(pi, expand=None):
            return stripe_sdk.StripeObject.construct_from(
                {"id": pi, "latest_charge": {"payment_method_details": {"type": "upi", "upi": {}}}},
                "sk_test")


def test_webhook_async_provisionuje_i_zapisuje_metode(monkeypatch):
    monkeypatch.setattr(billing.settings, "stripe_webhook_secret", "whsec_atrapa")
    monkeypatch.setattr(billing, "_stripe", lambda: _FakeStripe)
    tid, _ = _trader()
    s = SessionLocal()
    o = Order(trader_id=tid, product_key="2step-25k", amount_usd=149.0, status="pending",
              provider="stripe", stripe_session_id="cs_async_1", regional="T3-IN")
    s.add(o); s.commit(); oid = o.id; s.close()
    event = {"type": "checkout.session.async_payment_succeeded", "data": {"object": {
        "id": "cs_async_1", "metadata": {"order_id": str(oid)}, "payment_status": "paid",
        "amount_total": 14900, "currency": get_settings().currency, "payment_intent": "pi_1"}}}
    r = client.post("/api/stripe/webhook", content=json.dumps(event), headers={"stripe-signature": "x"})
    assert r.status_code == 200, r.text
    s = SessionLocal()
    o = s.get(Order, oid)
    assert o.status == "paid" and o.pay_method == "upi" and o.pay_country == "IN"
    s.close()


def test_podglad_admina_pokazuje_cene_kraju_klienta():
    """Admin z polskim IP wchodzi „oczami klienta" z Indii: widzi i placi
    cene klienta, nie swoja. Zwykly token z PL IP dalej dostaje katalog."""
    _wlacz()
    tid, h = _trader()
    s = SessionLocal(); s.get(Trader, tid).last_login_country = "IN"; s.commit(); s.close()
    imp = {"Authorization": f"Bearer {auth.make_impersonation_token(tid)}"}
    PL = {"x-vercel-ip-country": "PL"}
    assert _preview(imp, kraj=PL)["plan_price_usd"] == 149
    prods = client.get("/api/products", headers={**imp, **PL}).json()
    assert next(p for p in prods if p["key"] == "2step-25k")["price_usd"] == 149
    assert _preview(h, kraj=PL)["plan_price_usd"] == 299
    zwykle = client.get("/api/products", headers={**h, **PL}).json()
    assert next(p for p in zwykle if p["key"] == "2step-25k")["price_usd"] == 299
