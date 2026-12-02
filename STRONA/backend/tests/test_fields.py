"""Walidacja danych osobowych: imię, nazwisko, telefon, kraj.

Punktem wyjścia jest realny zrzut z produkcji: przez okno zakupu przeszły imię
„Dawid53", nazwisko „5Mazur" i telefon „+4851206". Te trzy pola wypełniają
formularz rejestracji konta demo u MetaQuotes, więc śmieć w nich oznacza konto,
którego klient nie dostanie mimo opłacenia zamówienia.

Testy pilnują dwóch rzeczy naraz, bo obie potrafią zaboleć:
odrzucania oczywistych śmieci ORAZ przepuszczania nazwisk i numerów, które są
nietypowe, ale prawdziwe. Fałszywa odmowa w kasie kosztuje więcej niż dziwny
zapis w bazie.
"""
from conftest import zrodlo_portalu
import os
import tempfile

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, catalog, countries, fields  # noqa: E402
from tests.conftest import CHECKOUT_CONSENT
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Account, Trader  # noqa: E402

init_db()
_s = SessionLocal()
catalog.seed_products(_s)
_s.close()

client = TestClient(app)
LICZNIK = iter(range(1000))

# Dane dokładnie ze zrzutu, który zgłosił właściciel produktu.
ZE_ZRZUTU = {"first_name": "Dawid53", "last_name": "5Mazur",
             "phone": "+4851206", "phone_country": "PL", **CHECKOUT_CONSENT}
POPRAWNE = {"first_name": "Dawid", "last_name": "Mazur",
            "phone": "512345678", "phone_country": "PL", **CHECKOUT_CONSENT}


def _trader(**pola):
    s = SessionLocal()
    tr = Trader(email=f"pola{next(LICZNIK)}@test.pl", password_hash=auth.hash_password("haslo1234"),
                referral_code=auth.secrets.token_hex(3), **pola)
    s.add(tr); s.commit()
    tid = tr.id
    s.close()
    return tid, {"Authorization": f"Bearer {auth.make_token(tid)}"}


# ---------------- imię i nazwisko ----------------
@pytest.mark.parametrize("smiec", ["Dawid53", "5Mazur", "123", "N", "", "   ",
                                   "Jan<script>", "a@b.pl", "Jan_Nowak"])
def test_nazwisko_ze_smieciem_odrzucone(smiec):
    with pytest.raises(ValueError):
        fields.person_name(smiec, "First name")


@pytest.mark.parametrize("dobre,oczekiwane", [
    ("Dawid", "Dawid"),
    ("  Anna   Maria  ", "Anna Maria"),          # nadmiarowe spacje zwijane
    ("Kowalska-Nowak", "Kowalska-Nowak"),
    ("O'Brien", "O'Brien"),
    ("D’Angelo", "D’Angelo"),
    ("Łukasz Ćwikliński", "Łukasz Ćwikliński"),
    ("Мария Иванова", "Мария Иванова"),          # cyrylica
    ("Γεώργιος", "Γεώργιος"),                    # greka
    ("محمد", "محمد"),                            # alfabet arabski
    ("J. R. Ewing", "J. R. Ewing"),
])
def test_prawdziwe_nazwiska_przechodza(dobre, oczekiwane):
    """Zawężenie do [A-Za-z] wycięłoby realnych klientów — to gorszy błąd niż
    wpuszczenie dziwnego zapisu."""
    assert fields.person_name(dobre, "Last name") == oczekiwane


def test_komunikat_mowi_o_co_chodzi():
    with pytest.raises(ValueError, match="cannot contain digits"):
        fields.person_name("Dawid53", "First name")


def test_za_dlugie_nazwisko_odrzucone():
    with pytest.raises(ValueError, match="too long"):
        fields.person_name("A" * 61, "Last name")


# ---------------- telefon ----------------
def test_numer_ze_zrzutu_odrzucony():
    """+4851206 to 5 cyfr numeru krajowego — polski ma 7–9."""
    with pytest.raises(ValueError, match="digits after"):
        fields.phone("PL", "+4851206")
    with pytest.raises(ValueError, match="digits after"):
        fields.phone("PL", "51206")


@pytest.mark.parametrize("wpisane,e164", [
    ("512345678", "+48512345678"),
    ("+48 512 345 678", "+48512345678"),
    ("0048 512 345 678", "+48512345678"),
    ("(512) 345-678", "+48512345678"),
    ("0512345678", "+48512345678"),      # zero z zapisu krajowego
])
def test_ten_sam_numer_w_roznych_zapisach(wpisane, e164):
    assert fields.phone("PL", wpisane)[0] == e164


def test_wloski_numer_zachowuje_zero_wiodace():
    """We Włoszech zero NALEŻY do numeru krajowego. Bezwarunkowe obcinanie zera
    psułoby poprawne numery, więc zdejmujemy je tylko wtedy, gdy inaczej numer
    nie pasuje do żadnej dopuszczalnej długości."""
    assert fields.phone("IT", "0612345678")[0] == "+390612345678"


def test_numer_z_innego_kraju_niz_wybrany():
    with pytest.raises(ValueError, match=r"\+1"):
        fields.phone("PL", "+14155551234")


@pytest.mark.parametrize("iso,numer", [("US", "415555"), ("IN", "12345678901234"),
                                       ("GB", "1"), ("PL", "abc"), ("PL", "")])
def test_zle_numery_odrzucone(iso, numer):
    with pytest.raises(ValueError):
        fields.phone(iso, numer)


def test_nieznany_kraj_odrzucony():
    with pytest.raises(ValueError, match="country"):
        fields.phone("XX", "512345678")


def test_tablica_krajow_jest_kompletna():
    assert len(countries.COUNTRIES) > 200
    for iso2, nazwa, kierunkowy, mn, mx, glowny in countries.COUNTRIES:
        assert len(iso2) == 2 and iso2.isupper(), iso2
        assert nazwa and kierunkowy.isdigit()
        assert 1 <= mn <= mx <= countries.E164_MAX, (iso2, mn, mx)
    assert countries.BY_ISO["PL"][2] == "48"
    assert countries.BY_ISO["US"][2] == "1"


def test_kierunkowy_dzielony_wskazuje_kraj_glowny():
    """+44 nosi Wielka Brytania, Guernsey, Jersey i Wyspa Man, a +1 ponad
    dwadziescia krajow. Bez wskazania kraju glownego numer klienta sprzed
    zmiany trafial pod pierwsza alfabetycznie flage — o innych dopuszczalnych
    dlugosciach numeru — i przestawal przechodzic walidacje."""
    assert countries.MAIN_BY_DIAL["44"] == "GB"
    assert countries.MAIN_BY_DIAL["1"] == "US"
    assert countries.BY_ISO["GG"][5] is False, "Guernsey nie jest glowny dla +44"
    assert countries.BY_ISO["GB"][5] is True
    # kazdy kierunkowy dzielony przez kilka krajow ma dokladnie jednego glownego
    from collections import Counter
    ile = Counter(k[2] for k in countries.COUNTRIES)
    for dial, n in ile.items():
        if n > 1:
            assert dial in countries.MAIN_BY_DIAL, f"+{dial} bez kraju glownego"


# ---------------- kraj ----------------
def test_kraj_po_nazwie_i_po_kodzie():
    assert fields.country_name("Poland") == "Poland"
    assert fields.country_name("poland") == "Poland"
    assert fields.country_name("PL") == "Poland"


def test_wymyslony_kraj_odrzucony():
    with pytest.raises(ValueError):
        fields.country_name("Wakanda")


# ---------------- e-mail ----------------
@pytest.mark.parametrize("zly", ["bezmalpy.pl", "a@b", "@b.pl", "a b@c.pl", ""])
def test_email_bez_malpy_odrzucony(zly):
    with pytest.raises(ValueError):
        fields.email(zly)


def test_email_normalizowany():
    assert fields.email("  Dawid.Mazur@Gmail.COM ") == "dawid.mazur@gmail.com"


# ---------------- kasa (to jest test, który naprawdę broni prowizji) ----------------
def test_checkout_odrzuca_dane_ze_zrzutu():
    """JS da się ominąć jednym curl-em, więc regułą jest ta na serwerze."""
    _, h = _trader()
    r = client.post("/api/checkout", headers=h, json={"product_key": "2step-25k", **ZE_ZRZUTU})
    assert r.status_code == 400, r.text
    assert "digits" in r.json()["detail"]


def test_checkout_przepuszcza_poprawne_dane_i_zapisuje_e164():
    tid, h = _trader()
    r = client.post("/api/checkout", headers=h, json={"product_key": "2step-25k", **POPRAWNE})
    assert r.status_code == 200, r.text
    s = SessionLocal()
    tr = s.get(Trader, tid)
    assert tr.first_name == "Dawid" and tr.last_name == "Mazur"
    assert tr.phone == "+48512345678", "numer ma isc do brokera w postaci miedzynarodowej"
    assert tr.phone_country == "PL"
    s.close()


@pytest.mark.parametrize("pole,wartosc", [("first_name", "Dawid53"), ("last_name", "5Mazur")])
def test_checkout_odrzuca_cyfry_w_nazwisku(pole, wartosc):
    _, h = _trader()
    r = client.post("/api/checkout", headers=h,
                    json={"product_key": "2step-25k", **{**POPRAWNE, pole: wartosc}})
    assert r.status_code == 400 and "digits" in r.json()["detail"]


def test_checkout_bez_danych_wymaga_ich_od_nowego_klienta():
    _, h = _trader()
    r = client.post("/api/checkout", headers=h, json={"product_key": "2step-25k", **CHECKOUT_CONSENT})
    assert r.status_code == 400, "pusty formularz nie moze byc furtka wokol walidacji"


def test_drugi_zakup_nie_kaze_wpisywac_wszystkiego_od_nowa():
    """Klient z kompletem danych na profilu kupuje ponownie bez formularza."""
    _, h = _trader(first_name="Dawid", last_name="Mazur", phone="+48512345678",
                   phone_country="PL")
    r = client.post("/api/checkout", headers=h, json={"product_key": "2step-25k", **CHECKOUT_CONSENT})
    assert r.status_code == 200, r.text


# ---------------- pozostale formularze ----------------
def test_signup_odrzuca_nazwe_z_cyframi():
    r = client.post("/api/auth/signup", json={"email": "nowy-smiec@test.pl",
                                              "password": "haslo1234",
                                              "full_name": "Dawid53",
                                              "terms_accepted": True})
    assert r.status_code == 400 and "digits" in r.json()["detail"]


def test_signup_bez_nazwy_dalej_dziala():
    """Pole bywa ukryte (rejestracja przez Google) — puste nie moze blokowac."""
    r = client.post("/api/auth/signup", json={"email": "nowy-bez-nazwy@test.pl",
                                              "password": "haslo1234",
                                              "terms_accepted": True})
    assert r.status_code == 200, r.text


def test_profil_odrzuca_nazwe_z_cyframi():
    _, h = _trader()
    assert client.patch("/api/me", headers=h, json={"full_name": "Dawid53"}).status_code == 400
    assert client.patch("/api/me", headers=h, json={"full_name": "Dawid Mazur"}).status_code == 200


def test_kyc_odrzuca_wymyslony_kraj():
    tid, h = _trader()
    # Weryfikacja otwiera sie dopiero po ewaluacji (`main.kyc_dostepne`) — bez
    # konta funded ten test sprawdzalby bramke zamiast walidacji kraju.
    s = SessionLocal()
    s.add(Account(login=f"96{tid:05d}", trader_id=tid, trader_name="Pola Kyc",
                  product_key="2step-25k", preset="2step-25k", initial_balance=25_000.0,
                  steps=2, phase="funded", status="funded", balance=25_000.0,
                  equity=25_000.0, peak_equity=25_000.0, day_start_equity=25_000.0,
                  day_start_balance=25_000.0))
    s.commit(); s.close()
    zly = client.post("/api/me/kyc", headers=h,
                      json={"full_name": "Dawid Mazur", "country": "Wakanda"})
    assert zly.status_code == 400
    dobry = client.post("/api/me/kyc", headers=h,
                        json={"full_name": "Dawid Mazur", "country": "Poland"})
    assert dobry.status_code == 200


def test_portal_ma_kierunkowe_zanim_ruszy_jego_kod():
    """Okno zakupu potrzebuje kierunkowych OD RAZU, a nie po doczytaniu.

    Lista jechała wklejona w stronę, ale to 31 kB przy każdym wejściu, bo HTML
    musi być `no-cache`. Teraz idzie osobnym plikiem z rocznym cache — warunek:
    countries.js wykonuje się PRZED kodem portalu. Kolejność dokumentu to
    gwarantuje, ale tylko gdy oba skrypty mają TEN SAM tryb ładowania (dziś oba
    `defer` — odroczone wykonują się po kolei; klasyczne też). `async` albo
    `fetch` łamią kolejność i flaga przy numerze mrugnęłaby przy starcie.
    """
    html = client.get("/portal").text
    kraje = next(l for l in html.splitlines() if "/countries.js" in l)
    bundle = next(l for l in html.splitlines() if "portal-app.js" in l)
    assert "async" not in kraje, f"async gubi kolejnosc wykonania: {kraje}"
    assert ("defer" in kraje) == ("defer" in bundle), \
        "rozne tryby ladowania = kod portalu moze ruszyc przed danymi"
    assert html.index("/countries.js") < html.index("portal-app.js"), \
        "kod portalu ruszy przed danymi"

    dane = client.get("/countries.js")
    assert dane.status_code == 200
    assert "immutable" in dane.headers["cache-control"], "bez cache to gorzej niz w HTML-u"
    assert dane.text.startswith("window.PF_GEO="), "bundle czyta wlasnie to okno"
    assert '"PL"' in dane.text and '"48"' in dane.text

    assert "pf-countries" not in html, "lista wrocila do strony"
    assert len(html) < 20_000, f"strona portalu spuchla do {len(html)} B"


# ---------------- domyslny kraj: strefa czasowa, potem jezyk, na koncu +1 ----
def test_mapa_stref_czasowych_pokrywa_glowne_rynki():
    """Domyślny numer kierunkowy ma iść z LOKALIZACJI urządzenia, a nie z języka
    przeglądarki: ktoś w Nowym Jorku z polskim interfejsem ma `pl-PL`, ale
    strefę `America/New_York`.

    Mapa jest generowana z IANA tzdata razem ze starymi nazwami stref, bo część
    przeglądarek wciąż zwraca je zamiast kanonicznych.
    """
    tz = countries.TZ_COUNTRY
    assert len(tz) > 300, "mapa stref wyglada na obcieta"
    for strefa, iso2 in (("Europe/Warsaw", "PL"), ("America/New_York", "US"),
                         ("Europe/London", "GB"), ("America/Sao_Paulo", "BR"),
                         ("Australia/Sydney", "AU"), ("Asia/Tokyo", "JP"),
                         ("Europe/Kyiv", "UA"), ("Asia/Dubai", "AE")):
        assert tz.get(strefa) == iso2, f"{strefa} -> {tz.get(strefa)}, oczekiwane {iso2}"
    # stare nazwy stref (plik `backward`) — bez nich starsze Safari dostaje pudlo
    assert tz.get("Asia/Calcutta") == "IN"
    assert tz.get("Europe/Kiev") == "UA"
    # kazda strefa wskazuje kraj, ktory FAKTYCZNIE jest w tablicy kierunkowych
    assert all(iso2 in countries.BY_ISO for iso2 in tz.values())


def test_payload_niesie_kraje_i_strefy():
    p = countries.payload()
    assert set(p) == {"c", "tz"}
    assert len(p["c"]) == len(countries.COUNTRIES)
    assert p["tz"]["Europe/Warsaw"] == "PL"


def test_kolejnosc_wykrywania_kraju_konczy_sie_na_plus_jeden():
    """Fallback musi być twardo +1. Wcześniej ostatnią deską ratunku był
    `COUNTRIES[0]`, czyli kraj, który akurat wypadł pierwszy alfabetycznie.
    """
    from pathlib import Path
    html = zrodlo_portalu()

    assert "function tzCountry(){" in html
    assert "Intl.DateTimeFormat().resolvedOptions().timeZone" in html
    # kolejnosc: strefa -> jezyk -> US
    assert "return tzCountry()||localeCountry()||(COUNTRY_BY_ISO['US']?'US':null)" in html
    # ostatnia deska ratunku to kraj z kierunkowym 1, nie pierwszy z brzegu
    assert "COUNTRIES.find(c=>c.d==='1')" in html
    # przy kierunkowym dzielonym przez kilka krajow strefa tez idzie przed jezykiem
    assert "for(const skad of [tzCountry(),localeCountry()])" in html
    # stary fallback zniknal
    assert "return localeCountry()||(COUNTRY_BY_ISO['US']?'US':(COUNTRIES[0]||{i:''}).i);" not in html


def test_flagi_wektorowe_tam_gdzie_sa_lzejsze():
    """SVG dla WSZYSTKICH flag to 3,6 MB — kilkanaście z nich niesie herb w
    krzywych (Salwador 249 KB). Generator koduje każdą flagę obiema drogami i
    zostawia mniejszą, więc wektory wchodzą tam, gdzie nic nie kosztują.
    """
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "static" / "css" / "flags.css").read_text()
    svg = css.count("data:image/svg+xml,")
    png = css.count("data:image/png;base64,")
    assert svg + png == len(countries.COUNTRIES), "kazdy kraj musi miec flage"
    assert svg >= 20, "wektory mialy wejsc tam, gdzie sa lzejsze"
    assert len(css) < 130_000, "plik z flagami nie moze urosnac przez SVG z herbami"
    # `#` w SVG niesie kolory i musi byc zakodowany, inaczej urywa data: URI
    assert "%23" in css and 'url("data:image/svg+xml,#' not in css


# --- adres przy rejestracji: literówki, skrzynki jednorazowe, jeden Gmail = jedno konto ---
@pytest.mark.parametrize("adres,fragment", [
    ("jan@gmail.con", "jan@gmail.com"),
    ("jan@gmaiol.com", "jan@gmail.com"),
    ("jan@hotmial.com", "jan@hotmail.com"),
    ("jan@linuzer.com", "permanent"),
    ("jan@aluminico.com", "permanent"),
])
def test_signup_email_problem(adres, fragment):
    assert fragment in fields.signup_email_problem(adres)


@pytest.mark.parametrize("adres", ["jan@gmail.com", "jan@test.pl", "jan@proton.me", "jan@firma.co"])
def test_signup_email_zwykly_adres_przechodzi(adres):
    assert fields.signup_email_problem(adres) is None


def test_email_canon():
    assert fields.email_canon("J.Kowal.Ski+promo@Gmail.com") == "jkowalski@gmail.com"
    assert fields.email_canon("jkowalski@googlemail.com") == "jkowalski@gmail.com"
    assert fields.email_canon("j.kowalski+x@firma.pl") == "j.kowalski+x@firma.pl"   # poza Gmailem bez zmian


def test_signup_odrzuca_literowke_i_skrzynke_jednorazowa():
    for adres in ("canon-lit@gmail.con", "canon-jedn@linuzer.com"):
        r = client.post("/api/auth/signup", json={"email": adres, "password": "haslo12345",
                                                  "terms_accepted": True})
        assert r.status_code == 400, r.text


def test_ten_sam_gmail_w_innym_zapisie_to_to_samo_konto():
    dane = {"password": "haslo12345", "terms_accepted": True}
    assert client.post("/api/auth/signup", json={**dane, "email": "canon.test.x9@gmail.com"}).status_code == 200
    for wariant in ("canontestx9@gmail.com", "c.anontestx9+2@gmail.com"):
        r = client.post("/api/auth/signup", json={**dane, "email": wariant})
        assert r.status_code == 400 and "already registered" in r.json()["detail"], r.text
