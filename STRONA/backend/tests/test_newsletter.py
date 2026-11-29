"""Newsletter ze strony publicznej: zapis z kodem, wypisanie, lista i wysyłka w panelu.
Plus strona /contact i blok „Still need help?" na /faq."""
import os
import tempfile

_DB = os.path.join(tempfile.gettempdir(), "pf_test_newsletter.db")
if not os.environ.get("TEST_DATABASE_URL") and os.path.exists(_DB):
    os.remove(_DB)      # świeża baza: poprzedni przebieg zostawiał adresy i psuł asercje
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or "sqlite:///" + _DB
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import notify  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import NewsletterSubscriber  # noqa: E402

init_db()
ADMIN = {"X-Admin-Token": get_settings().admin_token}


@pytest.fixture
def maile(monkeypatch):
    out = []

    def _send(event, to, ctx=None):
        out.append((event, to, ctx or {}))
        return None
    monkeypatch.setattr(notify, "send", _send)
    monkeypatch.setattr(notify, "send_now", _send)
    return out


def _token(email):
    s = SessionLocal()
    try:
        return s.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == email).one().token
    finally:
        s.close()


def test_zapis_daje_kod_i_mail_powitalny_bez_zdradzania_duplikatu(maile):
    with TestClient(app) as c:
        r = c.post("/api/newsletter/subscribe", json={"email": "Nowy@Test.PL", "consent": True, "source": "popup"})
        assert r.status_code == 200, r.text
        assert r.json()["code"] == "WELCOME10" and r.json()["pct"] == 10
        assert maile[-1][0] == "newsletter_welcome" and maile[-1][1] == "nowy@test.pl"
        assert "/newsletter/unsubscribe/" in maile[-1][2]["unsubscribe_url"]
        # Duplikat: to samo 200, bez drugiego maila.
        n = len(maile)
        assert c.post("/api/newsletter/subscribe", json={"email": "nowy@test.pl", "consent": True}).status_code == 200
        assert len(maile) == n
        assert c.post("/api/newsletter/subscribe", json={"email": "zle", "consent": True}).status_code == 400
        assert c.post("/api/newsletter/subscribe", json={"email": "a@b.cc", "consent": False}).status_code == 400
        lista = c.get("/api/admin/newsletter", headers=ADMIN).json()
        assert any(s["email"] == "nowy@test.pl" and s["source"] == "popup" for s in lista["subscribers"])
        assert c.get("/api/admin/newsletter").status_code in (401, 403)


def test_wypisanie_i_powrot(maile):
    with TestClient(app) as c:
        c.post("/api/newsletter/subscribe", json={"email": "bye@test.pl", "consent": True})
        tok = _token("bye@test.pl")
        r = c.get(f"/newsletter/unsubscribe/{tok}")
        assert r.status_code == 200 and "unsubscribed" in r.text
        assert c.get("/newsletter/unsubscribe/nie-ma-takiego").status_code == 200
        po = {s["email"]: s for s in c.get("/api/admin/newsletter", headers=ADMIN).json()["subscribers"]}
        assert po["bye@test.pl"]["unsubscribed_at"]
        csv = c.get("/api/admin/newsletter.csv", headers=ADMIN).text
        assert csv.startswith("email,source,") and "bye@test.pl" in csv
        # Ponowny zapis przywraca i wysyła powitanie jeszcze raz.
        n = len(maile)
        c.post("/api/newsletter/subscribe", json={"email": "bye@test.pl", "consent": True})
        assert len(maile) == n + 1
        po = {s["email"]: s for s in c.get("/api/admin/newsletter", headers=ADMIN).json()["subscribers"]}
        assert not po["bye@test.pl"]["unsubscribed_at"]


def test_wysylka_pomija_wypisanych_i_ma_link_wypisania(maile):
    with TestClient(app) as c:
        for e in ("w1@test.pl", "w2@test.pl"):
            c.post("/api/newsletter/subscribe", json={"email": e, "consent": True})
        c.get(f"/newsletter/unsubscribe/{_token('w2@test.pl')}")
        maile.clear()
        r = c.post("/api/admin/newsletter/send", headers=ADMIN,
                   json={"subject": "News", "body": "Hello\n\nNew tier."})
        assert r.status_code == 200, r.text
        wyslane = [m for m in maile if m[0] == "newsletter_blast"]
        assert r.json()["sent"] == len(wyslane) and all(m[1] != "w2@test.pl" for m in wyslane)
        assert all("/newsletter/unsubscribe/" in m[2]["unsubscribe_url"] for m in wyslane)
        assert all(m[2]["subject"] == "News" for m in wyslane)
        # Próbny mail na jeden adres nie rusza listy.
        maile.clear()
        r = c.post("/api/admin/newsletter/send", headers=ADMIN,
                   json={"subject": "Test", "body": "x", "test_to": "ja@test.pl"})
        assert r.json() == {"sent": 1, "test": True} and maile[0][1] == "ja@test.pl"


def test_mail_powitalny_renderuje_kod():
    subject, body = notify._render("newsletter_welcome", {"code": "WELCOME10", "pct": 10,
                                                           "unsubscribe_url": "https://x/u/t"})
    assert "WELCOME10" in body and "https://x/u/t" in body and "10%" in subject
    html = notify._render_html("newsletter_welcome", {"code": "WELCOME10", "pct": 10,
                                                      "unsubscribe_url": "https://x/u/t"}, subject)
    assert "WELCOME10" in html and "Unsubscribe" in html


def test_strona_kontaktu_i_faq_z_pomoca():
    with TestClient(app) as c:
        r = c.get("/contact")
        assert r.status_code == 200
        assert "Still need help?" in r.text and "Message support" in r.text
        assert "How do I start a challenge?" in r.text and "/faq#q-" in r.text
        faq = c.get("/faq").text
        assert "Still need help?" in faq and 'id="faqQ"' in faq and 'id="getting-started"' in faq
        assert faq.count("<summary>") == 57   # 56 + dwa dopisane przed 11.2026 − pytanie o MT5 i terminal naraz (26.11)
        home = c.get("/").text
        assert 'id="nlModal"' in home and 'data-source="footer"' in home
        assert "/static/img/steps/step-1-light.webp" in home and "1. Choose your challenge" in home
        assert "/contact" in c.get("/sitemap.xml").text


# ---- Popup: wyłącznik, warianty, kampania ----

def _popup(c, **cfg):
    r = c.post("/api/admin/newsletter/popup", headers=ADMIN, json=cfg)
    assert r.status_code == 200, r.text
    return r.json()


def test_popup_wylacznik_i_warianty(maile):
    from datetime import date, datetime, timedelta, timezone
    with TestClient(app) as c:
        try:
            # Domyślnie: zniżka WELCOME10, popup po 3 min.
            d = c.get("/api/admin/newsletter/popup", headers=ADMIN).json()
            assert d["config"]["variant"] == "discount" and d["config"]["delay_s"] == 180
            home = c.get("/").text
            assert 'data-delay="180"' in home and "Get 10% off your first challenge." in home

            # Wyłączony: brak popupu, pasek nad stopką dalej działa.
            _popup(c, on=False, variant="discount")
            home = c.get("/").text
            assert 'id="nlModal"' not in home and 'data-source="footer"' in home

            # Kupon spoza koszyka i flash bez przyszłego końca — odmowa.
            assert c.post("/api/admin/newsletter/popup", headers=ADMIN,
                          json={"variant": "discount", "code": "NIEMA"}).status_code == 400
            assert c.post("/api/admin/newsletter/popup", headers=ADMIN,
                          json={"variant": "flash", "code": "VIP20"}).status_code == 400
            assert c.post("/api/admin/newsletter/popup", headers=ADMIN,
                          json={"variant": "discount", "title": "Bad {oops}"}).status_code == 400

            # Flash: kod VIP20 z odliczaniem.
            koniec = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
            d = _popup(c, on=True, variant="flash", code="VIP20", ends_at=koniec, delay_s=300)
            assert d["live"]["variant"] == "flash" and d["live"]["pct"] == 20
            home = c.get("/").text
            assert "Flash sale: 20% off every challenge." in home and "data-ends=" in home
            r = c.post("/api/newsletter/subscribe", json={"email": "flash@test.pl", "source": "popup", "consent": True}).json()
            assert r["code"] == "VIP20" and r["variant"] == "flash"
            assert maile[-1][2]["variant"] == "flash"

            # Giveaway: bez kodu, zapis oznaczony kampanią, CSV per kampania.
            dzien = (date.today() + timedelta(days=10)).isoformat()
            _popup(c, on=True, variant="giveaway", prize="$100K", draw_date=dzien,
                   title="Win {prize} now")
            home = c.get("/").text
            assert "Win $100K now" in home
            r = c.post("/api/newsletter/subscribe", json={"email": "gw@test.pl", "source": "footer", "consent": True}).json()
            assert r["variant"] == "giveaway" and "code" not in r
            lista = c.get("/api/admin/newsletter", headers=ADMIN).json()
            assert f"giveaway:{dzien}" in lista["campaigns"]
            csv = c.get(f"/api/admin/newsletter.csv?campaign=giveaway:{dzien}", headers=ADMIN).text
            assert "gw@test.pl" in csv and "flash@test.pl" not in csv
            subject, body = notify._render("newsletter_welcome", {"variant": "giveaway",
                                           "prize": "$100K", "draw_date": "November 9",
                                           "unsubscribe_url": "u"})
            assert "giveaway" in subject and "No purchase necessary" in body
        finally:
            _popup(c, on=True, variant="discount", code="WELCOME10")


def test_flash_po_terminie_spada_do_samego_zapisu(monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    from app import main
    stary = {"variant": "flash", "code": "VIP20",
             "ends_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
    oferta = main._nl_oferta(main._nl_czysc(json.loads(json.dumps(stary))))
    assert oferta["variant"] == "updates" and "code" not in oferta


def test_zalogowany_zapisany_albo_klient_nie_dostaje_popupu(maile):
    """Popup pamięta zapis tylko w jednej przeglądarce — dla zalogowanego
    serwer mówi, czy ta osoba już jest na liście, wypisała się albo kupiła."""
    from app import auth
    from app.models import Order, Trader
    s = SessionLocal()
    tr = Trader(email="nl-portal@test.pl", password_hash=auth.hash_password("haslo1234"),
                full_name="Nl Portal", referral_code=auth.secrets.token_hex(3))
    s.add(tr); s.commit(); tid = tr.id; s.close()
    h = {"Authorization": f"Bearer {auth.make_token(tid)}"}
    with TestClient(app) as c:
        assert c.get("/api/me/newsletter").status_code in (401, 403)
        d = c.get("/api/me/newsletter", headers=h).json()
        # Od 27.11 zgoda marketingowa jest osobna i domyślnie wyłączona.
        assert d == {"subscribed": False, "unsubscribed": False, "customer": False, "marketing": False}
        # Zapis z innego urządzenia (ten sam mail, inna wielkość liter).
        c.post("/api/newsletter/subscribe", json={"email": "NL-Portal@test.pl", "source": "footer", "consent": True})
        assert c.get("/api/me/newsletter", headers=h).json()["subscribed"] is True
        c.get(f"/newsletter/unsubscribe/{_token('nl-portal@test.pl')}")
        d = c.get("/api/me/newsletter", headers=h).json()
        assert d["subscribed"] is False and d["unsubscribed"] is True
        s = SessionLocal()
        s.add(Order(trader_id=tid, product_key="2step-50k", amount_usd=299.0, status="paid", provider="mock"))
        s.commit(); s.close()
        assert c.get("/api/me/newsletter", headers=h).json()["customer"] is True
    # Link w mailu powitalnym oznacza wejście z newslettera (site.js nie pokaże popupu).
    _, body = notify._render("newsletter_welcome", {"code": "WELCOME10", "pct": 10, "unsubscribe_url": "u"})
    assert "utm_source=newsletter" in body
