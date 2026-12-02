"""Izolacja testów od lokalnego `backend/.env`.

`config.py` woła `load_dotenv()`, więc bez tego pliku testy dziedziczyłyby
deweloperskie ustawienia — m.in. `METAQUOTES_WEB_ENABLED=true`, przez co
provisioning w testach startowałby prawdziwą przeglądarkę i strzelał do
MetaQuotes (7 testów padało po ~100 s zamiast 3 s).

conftest.py wykonuje się PRZED modułami testowymi, więc twarde przypisania
poniżej wygrywają z `.env` (load_dotenv nie nadpisuje istniejących zmiennych).
"""
import os

# Kanały provisioningu MUSZĄ być wyłączone — żaden test nie rusza sieci.
os.environ["METAQUOTES_WEB_ENABLED"] = "false"
os.environ["METAAPI_AUTO_CREATE"] = "false"
os.environ["METAAPI_TOKEN"] = ""
os.environ["METAAPI_PROVISIONING_PROFILE_ID"] = ""
os.environ["STRIPE_SECRET_KEY"] = ""     # checkout w trybie MOCK
os.environ["SMTP_HOST"] = ""             # maile na konsolę, bez wysyłki
os.environ["NOTIFY_WEBHOOK_URL"] = ""
# Kanał Telegram i usługa zrzutu certyfikatu — puste, żeby żaden test nie wyszedł
# do sieci ani nie opublikował niczego na prawdziwym kanale. Test Payout BOT-a
# włącza je sobie sam, podstawiając transport.
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""
os.environ["SHOT_API_URL"] = ""
# Dostawca zasięgu (Reach BOT) — puste, żeby żaden test nie zamówił niczego
# za prawdziwe pieniądze. Testy Reach BOT-a włączają go same, podstawiając
# transport, tym samym wzorcem co kanał Telegrama wyżej.
os.environ["REACH_API_URL"] = ""
# Testowe wypłaty vUSDT i okno wypłat — lokalny .env (preview) je włącza; testy
# zaczynają od zachowania produkcji, a test_vusdt_payouts.py włącza je sam.
os.environ["VUSDT_TEST_PAYOUTS"] = "false"
os.environ["PAYOUT_INTERVAL_DAYS"] = "0"
os.environ["REACH_API_KEY"] = ""
# Baza programu poleceń partnera — testy poleceń podstawiają transport same.
os.environ["REFERRAL_SYNC_URL"] = ""
os.environ["REFERRAL_SYNC_KEY"] = ""
# Poller nie moze chodzic w tle testow — przestawialby salda kont.
os.environ["POLLER_ENABLED"] = "false"
# Payout BOT nie moze publikowac „przy okazji" zwyklych odczytow dashboardu:
# middleware lazy-tick odpala go na ruchu, a testy bija w te sciezki o roznych
# porach zegara — wypłaty pojawialyby sie niedeterministycznie. Test piggybacku
# wlacza go sam monkeypatchem na singletonie settings.
os.environ["PAYOUTBOT_ON_TRAFFIC"] = "false"
# Ten sam powod dla dziennego recapu: request na sciezkach lazy-ticku po 06:00
# polskiego czasu zuzylby dzienny guard i pchnal wpisy do centrum powiadomien
# w srodku niezwiazanych testow. Testy recapu wolaja push.daily_recap wprost.
os.environ["RECAP_ON_TRAFFIC"] = "false"
# I dla follow-upow leadow: sweep z ruchu zuzylby jednorazowe przypomnienia
# (dedup po lead_events) w srodku niezwiazanych testow. Test sweepa wlacza go
# sam monkeypatchem na singletonie settings.
os.environ["LEADS_ON_TRAFFIC"] = "false"
# Skan kanałów Reach BOT-a z ruchu chodziłby po t.me w środku testów.
os.environ["REACH_SCAN_ON_TRAFFIC"] = "false"
# Web push: puste klucze VAPID = push wylaczony (settings.push_enabled to
# property liczone z kluczy). Testy pusha wlaczaja go same monkeypatchem
# kluczy na singletonie settings — dlatego NIE ustawiamy tu PUSH_ENABLED=false,
# ktore jest awaryjnym wylacznikiem silniejszym niz klucze.
os.environ["VAPID_PUBLIC_KEY"] = ""
os.environ["VAPID_PRIVATE_KEY"] = ""

# Sekrety musza byc znane JUZ TERAZ: `get_settings()` jest cache'owane, wiec
# obiekt ustawien powstaje przy pierwszym imporcie `app.config` — czyli w tym
# pliku testowym, ktory pytest zbierze jako pierwszy. Ustawianie ich dopiero
# w module testowym uzaleznialo wynik od kolejnosci alfabetycznej plikow.
os.environ.setdefault("CRON_SECRET", "sekret-crona")
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")

# Feed i seed: poszczególne pliki testów mogą nadpisać własnym setdefault-em
# tylko wtedy, gdy ustawimy to przez setdefault (nie twardo).
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")
# Zadania z ruchu strony bez ogranicznika — testy biją w nie request po requeście.
os.environ.setdefault("TRAFFIC_SWEEP_SEC", "0")

# Rate-limit endpointów auth trzyma licznik per PROCES, a TestClient zawsze
# przychodzi z tego samego "IP" — cała suita szybko wpadłaby w 429. Test
# rate-limitu włącza go sam (monkeypatch main._RL_DISABLED + czysty licznik).
os.environ["RATE_LIMIT_OFF"] = "true"
# Suita zakłada setki kont w kilka minut — dla wykrywania nalotu rejestracji to
# wzorcowy nalot. Wyłączone; test_signup_surge.py ustawia progi sam.
os.environ["SIGNUP_SURGE_15MIN"] = "0"
os.environ["SIGNUP_SURGE_HOUR"] = "0"

# Testy panelu wystawiają sobie tokeny admina wprost (auth.make_token). 2FA admina
# sprawdza test_admin_2fa.py, który włącza je sam (monkeypatch settings.admin_2fa).
os.environ["ADMIN_2FA"] = "false"

# Trade BOT na żywych cenach pyta Hyperliquid o świece. Testy silnika bota liczą
# na ceny syntetyczne (bez sieci); testy trybu żywego włączają go same
# (monkeypatch BOT_LIVE_PRICES + podstawione świece).
os.environ["BOT_LIVE_PRICES"] = "false"

# Promocja „Upgrade Your Size" jest domyślnie WŁĄCZONA w produkcji, ale w
# testach musi być wyłączona: upgrade wymaga wprawdzie kodu promo, ale sama
# aktywna promocja renderuje pasek na stronach publicznych i pola
# promo_upgrade_* w /api/products — asercje o treści strony przestałyby być
# deterministyczne. Testy promocji włączają ją same (monkeypatch na
# catalog.settings).
os.environ["PROMO_UPGRADE"] = "false"


import pytest  # noqa: E402

# Trzy obowiązkowe deklaracje z modala „Before you purchase" — testy checkoutu
# doklejają je do POST /api/checkout (chyba że sprawdzają właśnie ich brak).
CHECKOUT_CONSENT = {
    "consent_terms": True,
    "consent_risk": True,
    "consent_immediate": True,
    "consent_version": "checkout-consent-2026-11",
}


@pytest.fixture(autouse=True)
def _bez_progu_wyplaty(request, monkeypatch):
    """Minimalna wypłata ($500 / 2% konta) wyłączona w testach, które sprawdzają
    INNE reguły wniosku na małych kwotach (dni handlu, pula, pending, split).
    Sam próg testuje tests/test_payout_minimum.py — ustawia PAYOUT_MIN_REAL."""
    import sys
    if getattr(request.module, "PAYOUT_MIN_REAL", False):
        return
    _m = sys.modules.get("app.main")      # tylko gdy test sam załadował aplikację
    if _m is None:
        return
    monkeypatch.setattr(_m, "PAYOUT_MIN_USD", 0.0)
    monkeypatch.setattr(_m, "PAYOUT_MIN_PCT", 0.0)


def zrodlo_portalu() -> str:
    """Szkielet portalu RAZEM z jego kodem — logika siedzi w bundlu, nie w HTML-u.

    Kod portalu wyjechał z `portal.html` do `static/js/portal-app.js` (HTML leci
    z `no-cache`, więc wklejony w stronę szedł po łączu przy każdym wejściu).
    Testy pilnujące treści widoku muszą patrzeć w oba pliki naraz, inaczej
    zaczęłyby przechodzić przez samo przeniesienie kodu, a nie przez jego stan.
    """
    from pathlib import Path
    baza = Path(__file__).resolve().parents[1]
    return ((baza / "templates" / "portal.html").read_text()
            + (baza / "static" / "js" / "portal-app.js").read_text())


#: Portfel USDT, którym helper wypełnia krok 2, gdy test podał inną metodę.
PORTFEL_TESTOWY = {"network": "TRC20", "address": "TQrZ9wBzFHtBPHm9bRUGbn3zW6r3mJ8YkS"}


def zloz_wniosek(client, account_id, headers=None, json=None):
    """Wniosek o wypłatę tak, jak przechodzi go trader z adminem: prośba →
    admin odblokowuje → trader podaje kwotę i portfel USDT.

    Zwraca odpowiedź OSTATNIEGO kroku, który się wykonał — błąd bramki z kroku 1
    (dni handlu, KYC, otwarty wniosek) wraca od razu, tak jak w starym jednym
    kroku. W trybie vUSDT krok 1 jest jedynym krokiem i też wraca od razu."""
    from app.config import get_settings
    body = dict(json or {})
    # Odrzucony krok 2 (np. kwota ponad dostępną) zostawia wniosek odblokowany —
    # trader poprawia go w tym samym oknie, więc helper też do niego wraca.
    konto = next((a for a in client.get("/api/me/accounts", headers=headers).json()
                  if a["id"] == account_id), {})
    otwarty = konto.get("payout_open") or {}
    if otwarty.get("status") == "unlocked":
        rid = otwarty["id"]
    else:
        r = client.post(f"/api/accounts/{account_id}/payout-request", headers=headers, json=body)
        if r.status_code != 200 or r.json().get("status") != "review":
            return r
        rid = r.json()["id"]
        u = client.post(f"/api/admin/payout-requests/{rid}/approve",
                        headers={"X-Admin-Token": get_settings().admin_token})
        assert u.status_code == 200, u.text
    det = body.get("details") or {}
    if body.get("method", "usdt") != "usdt":
        det = PORTFEL_TESTOWY
    amount = body.get("amount")
    if amount is None:
        amount = next(a for a in client.get("/api/me/accounts", headers=headers).json()
                      if a["id"] == account_id)["payout_available"]
    return client.post(f"/api/me/payout-requests/{rid}/details", headers=headers, json={
        "amount": amount, "network": det.get("network", ""), "address": det.get("address", "")})
