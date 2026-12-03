"""Publiczne API strony sprzedażowej: stats bez internali, ranking bez nazwisk,
szczegóły konta tylko dla właściciela, certyfikat po nieodgadywalnym tokenie.

UWAGA: pytest współdzieli moduły między plikami testów — env ustawia pierwszy
zaimportowany plik, a baza jest wspólna. Dlatego: unikalne e-maile/nazwiska,
asercje odporne na cudze wiersze i reset cache przed każdym odczytem statystyk.
"""
from conftest import zrodlo_portalu
import os
import tempfile
from pathlib import Path

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}")
os.environ.setdefault("FEED", "sim")
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("ADMIN_TOKEN", "tajny-token")

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, catalog  # noqa: E402
from app import main as main_mod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Account, Payout, Trader  # noqa: E402

init_db()
_s = SessionLocal()
catalog.seed_products(_s)
_s.close()

ADMIN_H = {"X-Admin-Token": get_settings().admin_token}


def _fresh_stats_cache():
    main_mod._PUBLIC_STATS_CACHE.update(ts=0.0, data=None)


def _trader(email: str, full_name: str):
    s = SessionLocal()
    tr = Trader(email=email, password_hash=auth.hash_password("haslo1234"),
                full_name=full_name, referral_code=auth.secrets.token_hex(3))
    s.add(tr); s.commit()
    tid = tr.id
    s.close()
    return tid, auth.make_token(tid)


def _konto(trader_id: int, trader_name: str, login: str, *, status="active", phase="eval_1",
           balance=None, initial=10_000.0):
    s = SessionLocal()
    acc = Account(login=login, trader_id=trader_id, trader_name=trader_name,
                  platform_login=login, platform_password="Sekret123",
                  platform_server="MetaQuotes-Demo",
                  product_key="2step-10k", initial_balance=initial,
                  balance=balance if balance is not None else initial,
                  equity=balance if balance is not None else initial,
                  peak_equity=initial, day_start_equity=initial, day_start_balance=initial,
                  status=status, phase=phase)
    s.add(acc); s.commit()
    aid = acc.id
    s.close()
    return aid


def test_public_stats_bez_internali():
    _trader("stats@test.pl", "Stat Owy")
    _fresh_stats_cache()
    with TestClient(app) as c:
        r = c.get("/api/public/stats")
    assert r.status_code == 200
    data = r.json()
    for zakazane in ("feed", "stripe", "pool_free", "orders_paid", "provisioning"):
        assert zakazane not in data, f"public stats ujawnia internal: {zakazane}"
    assert data["traders_total"] >= 1
    # Kwoty na kaflach LP w pelnych dolarach — ".96" przy szesciocyfrowej
    # liczbie to szum, ktory poszerzal kafel az do obciecia tekstu.
    for wyplaty in ("payouts_total_usd", "payouts_count", "largest_payout_usd"):
        assert wyplaty not in data


def test_operacyjne_stats_tylko_dla_admina():
    with TestClient(app) as c:
        bez = c.get("/api/stats")
        z = c.get("/api/stats", headers=ADMIN_H)
    assert bez.status_code in (401, 403)
    assert z.status_code == 200 and "feed" in z.json()


def test_leaderboard_maskuje_nazwiska():
    tid, _ = _trader("rank@test.pl", "Ranking Maskowany")
    # Ranking pokazuje wylacznie konta FUNDED. Zysk na tyle duzy, zeby miejsce
    # w TOP 10 bylo pewne: ranking zasilaja konta ze WSZYSTKICH plikow testow.
    _konto(tid, "Ranking Maskowany", "770001", status="funded", balance=95_000)
    with TestClient(app) as c:
        r = c.get("/api/leaderboard")
    assert r.status_code == 200
    assert "Maskowany" not in r.text, "pełne nazwisko wyciekło do publicznego rankingu"
    assert "login" not in (r.json()[0] if r.json() else {}), "ranking nie może ujawniać loginów MT5"
    assert any(row["trader"] == "Ranking M." for row in r.json())


def test_leaderboard_bez_kraju_i_z_profitem_usd():
    """Kraju NIE podajemy nawet po zatwierdzonym KYC — para „inicjały + kraj"
    potrafi zawęzić osobę na tyle, że maska nazwiska przestaje chronić. W zamian
    każdy wiersz niesie profit_usd (portal pokazuje kwotę pod procentem)."""
    tid, _ = _trader("kraj-ukryty@test.pl", "Kraj Ukryty")
    s = SessionLocal()
    tr = s.get(Trader, tid)
    tr.kyc_status, tr.kyc_country = "approved", "Belgium"
    s.commit(); s.close()
    # Zysk +1000% = pewne miejsce w TOP 10 niezaleznie od kont z innych plikow.
    _konto(tid, "Kraj Ukryty", "770077", status="funded", phase="funded",
           balance=550_000, initial=50_000.0)
    with TestClient(app) as c:
        r = c.get("/api/leaderboard")
    wiersz = next(row for row in r.json() if row["trader"] == "Kraj U.")
    assert "country" not in wiersz and "Belgium" not in r.text
    assert wiersz["profit_usd"] == 500_000.0
    assert all("country" not in row for row in r.json())


def test_leaderboard_liczy_z_biezacego_equity_bez_doliczania_wyplat():
    tid, _ = _trader("payout-rank@test.pl", "Wyplacony Zysk")
    # Ranking pokazuje STAN kont funded (bieżące equity/balance) — wypłacone
    # zyski NIE są doliczane, po wypłacie trader świadomie spada w rankingu.
    aid = _konto(tid, "Wyplacony Zysk", "770002", status="funded", phase="funded",
                 balance=10_400, initial=10_000)
    s = SessionLocal()
    s.add(Payout(account_id=aid, profit_amount=800.0, trader_share=640.0, paid=True))
    s.commit(); s.close()
    # Pelna lista zamiast endpointu: +4% nie ma szans na TOP 10, gdy baze
    # zasilaja konta ze wszystkich plikow testowych.
    from app.main import _leaderboard_rows
    row = next(row for row in _leaderboard_rows() if row["trader"] == "Wyplacony Z.")
    assert row["profit_pct"] == 4.0, "wypłacony zysk nie może wracać do rankingu"
    # 400 = biezacy stan minus initial; z doliczona wyplata byloby 1040.
    assert row["profit_usd"] == 400.0
    assert "equity" not in row, "biezacego equity nie publikujemy przy userach"


def test_leaderboard_pokazuje_tylko_konta_funded():
    """Ranking to lista tych, ktorzy PRZESZLI — konta w ewaluacji tam nie naleza."""
    tid, _ = _trader("rank-eval@test.pl", "Wciaz Ewaluacja")
    _konto(tid, "Wciaz Ewaluacja", "770010", status="active", phase="eval_1", balance=99_000)
    tid2, _ = _trader("rank-passed@test.pl", "Tylko Passed")
    _konto(tid2, "Tylko Passed", "770011", status="passed", phase="eval_2", balance=99_000)
    with TestClient(app) as c:
        rows = c.get("/api/leaderboard").json()
    imiona = {r["trader"] for r in rows}
    assert "Wciaz E." not in imiona and "Tylko P." not in imiona
    assert all(r["status"] == "funded" for r in rows)


def test_leaderboard_pomija_konta_bez_zysku():
    """Ranking ma pokazywać tych, którzy ZARABIAJĄ. Konto funded na zerze albo
    pod kreską nie jest wynikiem — wypełniało tablicę zerami i minusami.

    Próg jest OSTRY i liczony na wartości zaokrąglonej, więc nic, co
    wyświetliłoby się jako „0.00%", nie wchodzi.
    """
    tid, _ = _trader("rank-zero@test.pl", "Dokladnie Zero")
    _konto(tid, "Dokladnie Zero", "770020", status="funded", phase="funded",
           balance=10_000, initial=10_000)
    tid2, _ = _trader("rank-minus@test.pl", "Pod Kreska")
    _konto(tid2, "Pod Kreska", "770021", status="funded", phase="funded",
           balance=9_400, initial=10_000)
    # +0,004% zaokragla sie do 0.00 — tez odpada, inaczej w tabeli byloby „0.00%"
    tid3, _ = _trader("rank-grosz@test.pl", "Ulamek Grosza")
    _konto(tid3, "Ulamek Grosza", "770022", status="funded", phase="funded",
           balance=10_000.4, initial=10_000)
    tid4, _ = _trader("rank-plus@test.pl", "Realny Zysk")
    _konto(tid4, "Realny Zysk", "770023", status="funded", phase="funded",
           balance=10_150, initial=10_000)
    with TestClient(app) as c:
        rows = c.get("/api/leaderboard").json()
    imiona = {r["trader"] for r in rows}
    assert "Dokladnie Z." not in imiona
    assert "Pod K." not in imiona
    assert "Ulamek G." not in imiona
    assert all(r["profit_pct"] > 0 for r in rows), "zero i minus nie moga wejsc"
    # konto z realnym zyskiem wchodzi do rankingu — sprawdzane na PELNEJ liscie,
    # bo endpoint tnie do TOP 10, a baze zasilaja konta ze wszystkich plikow
    from app.main import _leaderboard_rows
    assert any(r["trader"] == "Realny Z." for r in _leaderboard_rows())


def test_leaderboard_pokazuje_najwyzej_10_pozycji():
    """Decyzja wlasciciela: publiczny ranking pokazuje naraz najwyzej 10 osob.
    Dosiewamy 12 kwalifikujacych sie kont — endpoint MUSI uciac do 10, i to
    zostawiajac najlepszych (ostatni widoczny >= kazdy odciety)."""
    for i in range(12):
        tid, _ = _trader(f"top10-{i}@test.pl", f"Dziesiatka Nr{i}")
        _konto(tid, f"Dziesiatka Nr{i}", f"7791{i:02d}", status="funded", phase="funded",
               balance=200_000 + i * 1_000, initial=10_000.0)
    with TestClient(app) as c:
        rows = c.get("/api/leaderboard").json()
    assert len(rows) == 10
    from app.main import _leaderboard_rows
    pelna = _leaderboard_rows()
    assert len(pelna) >= 12
    assert rows[-1]["profit_pct"] >= pelna[10]["profit_pct"]


def test_wlasciciel_widzi_szczegoly_konta_a_obcy_nie():
    tid, token = _trader("detal@test.pl", "Detal Owner")
    aid = _konto(tid, "Detal Owner", "770003")
    _, token_obcy = _trader("obcy-detal@test.pl", "Obcy Detal")
    with TestClient(app) as c:
        moje = c.get(f"/api/me/accounts/{aid}", headers={"Authorization": f"Bearer {token}"})
        cudze = c.get(f"/api/me/accounts/{aid}", headers={"Authorization": f"Bearer {token_obcy}"})
        anonim = c.get(f"/api/me/accounts/{aid}")
    assert moje.status_code == 200
    d = moje.json()
    assert "equity_curve" in d and "breaches" in d and "payout_requests" in d
    assert d["platform_password"] == "Sekret123"
    assert cudze.status_code == 404
    assert anonim.status_code == 401


def test_certyfikat_po_tokenie_a_nie_po_id():
    tid, token = _trader("cert@test.pl", "Cert Owski")
    aid = _konto(tid, "Cert Owski", "770004", status="funded", phase="funded")
    with TestClient(app) as c:
        lista = c.get("/api/me/accounts", headers={"Authorization": f"Bearer {token}"}).json()
        cert_token = next(a["cert_token"] for a in lista if a["id"] == aid)
        assert cert_token, "konto funded powinno dostać token certyfikatu"
        cert = c.get(f"/certificate/{cert_token}")
        zly = c.get("/certificate/nie-ma-takiego-tokenu")
        stary = c.get(f"/api/accounts/{aid}/certificate")
    assert cert.status_code == 200 and "Cert Owski" in cert.text
    assert zly.status_code == 404
    assert stary.status_code in (404, 405), "stary enumerowalny endpoint ma nie istnieć"


def test_wszystkie_strony_publiczne_odpowiadaja():
    # /admin celowo NIE ma tu byc — panel jest zamkniety i dla goscia nie istnieje.
    strony = ["/", "/faq", "/affiliate", "/affiliate-terms", "/objectives", "/terms", "/privacy",
              "/risk-disclosure", "/refund-policy", "/verify", "/portal", "/robots.txt"]
    with TestClient(app) as c:
        for path in strony:
            r = c.get(path)
            assert r.status_code == 200, f"{path} -> {r.status_code}"


def test_tabela_zasad_ma_wlasna_strone_a_landing_juz_jej_nie_ma():
    """Tabela objectives zjechala z landingu na /objectives.

    Wiersze rysuje site.js, wiec serwer musi oddac DWIE rzeczy: pusta tabele do
    wypelnienia i wstrzykniety katalog. Bez tego drugiego strona pokazywalaby
    same „—", bo `renderObjectives()` liczy z PRODUCTS.
    """
    with TestClient(app) as c:
        strona = c.get("/objectives").text
        lp = c.get("/").text
    assert 'id="objBody"' in strona and 'id="pf-products"' in strona
    assert '"2step-25k"' in strona and '"instant-25k"' in strona, "katalog musi byc w HTML"
    assert 'id="objBody"' not in lp, "sekcja zniknela z landingu"
    # martwa kotwica to najgorszy wynik tej zmiany: linki maja prowadzic na strone
    assert 'href="/#objectives"' not in lp and 'href="#objectives"' not in lp
    assert 'href="/objectives"' in lp, "menu i hero prowadza na nowa strone"


def test_site_js_wypelnia_tabele_na_stronie_bez_konfiguratora():
    """Kanarek na cichy błąd: strona wraca 200 z PUSTĄ tabelą.

    `products()` w site.js wychodzi wcześniej, gdy na stronie nie ma
    konfiguratora — a /objectives ma samą tabelę. Serwerowo tego nie widać,
    bo wiersze dorabia dopiero JS.
    """
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "site.js").read_text()
    guard = next(l for l in js.splitlines() if "if (!$('#pcfg')" in l)
    assert "#objBody" in guard, "products() musi uznawać stronę z samą tabelą"


def test_stopka_bez_plakietek_ale_z_pelnym_disclaimerem():
    """Plakietki wypadly; obowiazek informacyjny zostaje przy pelnym tekscie."""
    with TestClient(app) as c:
        html = c.get("/").text
    assert "foot-tags" not in html
    assert "Important disclaimers" in html and "demo accounts with virtual funds" in html
    # Cztery bloki z _disclaimers.html i link do wyborów cookies obok dokumentów prawnych.
    for naglowek in ("Simulated environment and reference prices", "Difficulty, hypothetical results and risk",
                     "Abuse monitoring, testimonials and no advice", "Fees, jurisdictions, intellectual property and contact"):
        assert naglowek in html
    assert 'data-ck-prefs>Cookie Preferences' in html


def test_teksty_prawne_spojne_z_regulaminem():
    """Przegląd dokumentów (XI 2026): strona główna nie może obiecywać więcej niż Terms,
    zakazy egzekwowane przy przeglądzie konta stoją w Terms §6, a nie tylko w FAQ."""
    import pathlib
    with TestClient(app) as c:
        home, terms, faq = c.get("/").text, c.get("/terms").text, c.get("/faq").text
        risk, refund, contact = c.get("/risk-disclosure").text, c.get("/refund-policy").text, c.get("/contact").text
    # Wypłaty: domyślnie co 14 dni, a opłata to kredyt (tylko 2-Step), nie zwrot.
    assert "profits at any time" not in home and "full refund" not in home
    assert "14 calendar days" in home and "Instant Funding has no fee credit" in home
    assert "Instant Funding accounts carry no fee credit" in terms
    # Terms: bez języka wewnętrznego i bez komentarza w źródle strony; pełna lista zakazów.
    assert "admin toggle" not in terms and "<!--" not in terms.split('<div class="wrap prose">')[1].split("</section>")[0]
    for zakaz in ("opposite or offsetting positions", "single trade across repeated Challenges",
                  "high-frequency order activity", "VPN, a proxy", "copying trades between accounts"):
        assert zakaz in terms
    assert "Price errors and outages" in terms and "mandatory consumer-protection" in terms
    assert "disputes)" not in terms and "Complaints." in terms
    # FAQ nie przeczy już Terms w sprawie przeglądu nagród ani nie odsyła do nieistniejącej listy krajów.
    assert "no discretionary reviews" not in faq and "country restrictions below" not in faq
    assert "consolidated spot feed" not in faq
    # Każdy dokument pokazuje WERSJĘ i pełną datę — tę samą wersję zapisujemy przy zgodach.
    from app import legal
    for strona in (risk, refund, terms):
        assert f"Version {legal.DOCS_VERSION}" in strona and f"Last updated: {legal.DOCS_DATE}" in strona
    assert "Section&nbsp;11" in risk and "not directed at residents" in home
    # Pytanie o kredyt opłaty wróciło do popularnych na stronie kontaktu.
    assert "When is my challenge fee credited?" in contact
    # Zgody: przełączniki opcjonalne startują wyłączone, dopóki użytkownik nie wybierze.
    js = pathlib.Path(__file__).resolve().parents[1].joinpath("static/js/consent.js").read_text()
    assert "c.analytics:false" in js and "c.referral:false" in js and ":true; rf.checked" not in js


def test_link_afiliacyjny_bierze_host_z_zadania():
    """Instrukcja na /affiliate pokazywala „http://localhost:8000/?ref=KOD" na
    produkcji, bo APP_BASE_URL nie bylo ustawione. Adres bierzemy z ZADANIA."""
    with TestClient(app, base_url="https://mypropfunds.example") as c:
        html = c.get("/affiliate").text
    assert "https://mypropfunds.example/?ref=YOURCODE" in html
    assert "localhost" not in html and "127.0.0.1" not in html
    assert "store credit" in html and "vUSDT" in html
    assert "/affiliate-terms" in html
    assert "$50" not in html
    assert "handled by our team" not in html
    terms = c.get("/affiliate-terms").text
    assert "Affiliate Program Terms" in terms and "store credit" in terms


def test_portal_ma_domyslny_ciemny_motyw_i_przelacznik():
    """Od 2026-12-01 domyslny jest DARK: pre-paintowy skrypt wlacza go, chyba ze w pf_theme2
    zapisano 'light' (kto wybral jasny, temu zostaje). Serwer nie wpisuje atrybutu sam,
    a przelacznik mieszka na dole sidebara (klasa theme-toggle)."""
    with TestClient(app) as c:
        html = c.get("/portal").text
        home = c.get("/").text
    assert 'data-theme="dark"' not in html
    assert "theme-toggle" in html and 'id="theme-btn"' in html
    assert "pf_theme2" in html and "t!=='light'" in html
    assert "t!=='light'" in home


def test_portal_laduje_sortowanie_tabel():
    """Kolumny tabel sortuja sie po kliknieciu w naglowek (sortable.js);
    skrypt jest podpiety w portalu i serwowany ze statykow."""
    with TestClient(app) as c:
        html = c.get("/portal").text
        assert "/static/js/sortable.js" in html
        js = c.get("/static/js/sortable.js")
        assert js.status_code == 200 and "data-tkey" in js.text


def test_publiczny_pas_certyfikatow_maskuje_i_nie_ujawnia_tokenow():
    """Landing pokazuje pas OSTATNIO wystawionych certyfikatów WYPŁAT: nazwisko
    zamaskowane jak w rankingu, zero tokenów i ID — link do certyfikatu
    publikuje jego właściciel, nie my.

    Certyfikaty za zaliczony etap i za funded na pas NIE idą — dowodem jest
    przelew, a nie zaliczona ewaluacja."""
    from app.models import Certificate

    tid, _ = _trader("certstrip@test.pl", "Certowy Pasek")
    aid = _konto(tid, "Certowy Pasek", "770100", status="funded", phase="funded")
    s = SessionLocal()
    s.add(Certificate(account_id=aid, kind="funded", cert_token="pas-sekret-token-1"))
    s.add(Payout(account_id=aid, profit_amount=1000.0, trader_share=900.0, paid=True,
                 cert_token="pas-sekret-token-2"))
    s.commit(); s.close()
    main_mod._PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
    with TestClient(app) as c:
        r = c.get("/api/public/certificates/recent")
    assert r.status_code == 200
    dane = r.json()
    assert any(x["kind"] == "payout" and x["amount_usd"] == 900 for x in dane)
    assert all(x["kind"] == "payout" for x in dane), \
        "na pas trafil certyfikat inny niz wyplata"
    assert "pas-sekret-token" not in r.text, "token certyfikatu wyciekł do publicznej listy"
    assert "Pasek" not in r.text, "pełne nazwisko wyciekło do publicznej listy"
    for x in dane:
        for zakazane in ("cert_token", "id", "account_id", "trader_id"):
            assert zakazane not in x


def test_landing_ma_katalog_wstrzykniety_w_html():
    """Konfigurator w hero nie moze mrugac pustymi "—" przez pol sekundy —
    serwer wstrzykuje caly katalog w HTML (#pf-products), a liczby ida z BAZY.

    Bazę trzyma w ryzach kod: przy starcie `sync_catalog()` wgrywa cennik z
    `catalog._CATALOG`, wiec recznie podmieniona cena w bazie wraca do wartosci
    z katalogu. Inaczej podwyzka wdrozona w kodzie nigdy nie dotarlaby na
    produkcje, gdzie AUTO_SEED jest wylaczony."""
    import json as _json

    s = SessionLocal()
    prod = s.query(main_mod.Product).filter(main_mod.Product.key == "2step-100k").first()
    prod.price_usd = 777.0          # recznie rozjechana cena...
    s.commit()
    s.close()

    with TestClient(app) as c:      # ...start aplikacji przywraca ja z katalogu
        html = c.get("/").text
    assert 'id="pf-products"' in html
    surowy = html.split('id="pf-products" type="application/json">', 1)[1].split("</script>", 1)[0]
    dane = _json.loads(surowy)
    wpis = next(p for p in dane if p["key"] == "2step-100k")
    assert wpis["price_usd"] == 549.0
    assert any(p["steps"] == 0 for p in dane)   # oba modele obecne
    # wejsciem do oferty jest 25k za 299 — 10k wypadlo calkowicie
    assert next(p for p in dane if p["key"] == "2step-25k")["price_usd"] == 299.0
    assert not any(p["key"].endswith("-10k") for p in dane)
    # konfigurator hero jest WYRENDEROWANY serwerowo (nie czeka na JS):
    # domyślny wybór to 2step-100k, więc cena z bazy stoi w pierwszym HTML
    assert 'data-v="549"' in html and "$549" in html
    assert 'data-key="2step-100k"' in html
    assert "2-Step Evaluation" in html and "Start $100K challenge" in html


def test_panel_admina_nie_jest_strona_publiczna():
    """Gosc nie moze nawet stwierdzic, ze panel istnieje — stad 404."""
    with TestClient(app) as c:
        r = c.get("/admin")
    assert r.status_code == 404
    assert "Built-in Terminal" not in r.text


def test_weryfikacja_certyfikatu_na_stronie():
    tid, token = _trader("verify@test.pl", "Vera Fikacja")
    _konto(tid, "Vera Fikacja", "770006", status="funded", phase="funded")
    with TestClient(app) as c:
        lista = c.get("/api/me/accounts", headers={"Authorization": f"Bearer {token}"}).json()
        ct = next(a["cert_token"] for a in lista if a["trader_name"] == "Vera Fikacja")
        ok = c.get(f"/verify/{ct}")
        zly = c.get("/verify/xxx-nie-istnieje")
    assert ok.status_code == 200 and "Certificate is valid" in ok.text
    assert "Vera F." in ok.text and "Fikacja" not in ok.text.replace("Vera F.", "")
    assert zly.status_code == 200 and "Certificate not found" in zly.text


def test_konto_w_trakcie_eval1_nie_ma_certyfikatu():
    tid, token = _trader("nocert@test.pl", "Bez Certa")
    _konto(tid, "Bez Certa", "770005", status="active", phase="eval_1")
    with TestClient(app) as c:
        lista = c.get("/api/me/accounts", headers={"Authorization": f"Bearer {token}"}).json()
    assert all(not a["cert_token"] for a in lista if a["trader_name"] == "Bez Certa")


def test_assety_maja_dlugi_cache_a_html_nie():
    """Bez tego przeglądarka odpytuje o KAŻDY plik przy każdej nawigacji.

    Linki z szablonów mają ?v=<sha deployu>, więc treść pod danym adresem nigdy
    się nie zmienia — stąd `immutable`. HTML musi zostać świeży, inaczej po
    deployu zostałby ze starymi linkami ?v=.
    """
    with TestClient(app) as c:
        wersjonowany = c.get("/static/css/site.css?v=deadbeef")
        goly = c.get("/static/css/site.css")          # bez ?v= treść może się zmienić
        font = c.get("/static/fonts/inter.woff2")
        strona = c.get("/")
        sw = c.get("/sw.js")

    assert wersjonowany.status_code == 200
    assert "immutable" in wersjonowany.headers["cache-control"]
    assert "max-age=31536000" in wersjonowany.headers["cache-control"]

    assert "immutable" not in goly.headers["cache-control"]
    assert "max-age=86400" in goly.headers["cache-control"]

    assert "max-age=2592000" in font.headers["cache-control"]

    assert strona.headers["cache-control"] == "no-cache"
    assert sw.headers["cache-control"] == "no-cache"


def test_portal_serwuje_kod_z_pliku_a_nie_w_html():
    """HTML jest `no-cache`, więc kod wklejony w stronę leci przy KAŻDYM wejściu.

    Portal miał 155 kB JS w dokumencie (47 kB po kompresji) — tyle szło po
    łączu za każdym razem, mimo że między deployami nie zmienia się ani bajt.
    W pliku z `?v=<sha>` idzie raz. W szkielecie zostają tylko dwie wartości
    z serwera, bez których skrypt nie ruszy.
    """
    with TestClient(app) as c:
        html = c.get("/portal").text
        bundle = c.get("/static/js/portal-app.js")

    assert 'src="/static/js/portal-app.js?v=' in html
    assert len(html) < 30_000, f"szkielet portalu spuchł do {len(html)} B — kod wrócił do HTML-a"
    assert "GOOGLE_CLIENT_ID" in html and "SITE_NAME" in html

    assert bundle.status_code == 200
    assert "function doAuth(" in bundle.text, "bundle nie zawiera logiki logowania"
    # Jinja renderuje tylko szablony — znacznik, który tu przeciekł, poszedłby
    # do przeglądarki dosłownie i wysypał parser.
    assert "{{" not in bundle.text and "{%" not in bundle.text


def test_assety_z_pierwszego_wejscia_miesza_sie_w_budzecie():
    """Budżet wagowy na pliki, które ciągnie KAŻDE pierwsze wejście na stronę.

    Logo trafiło tu z 90 kB — było zapisane jako pełne RGBA, choć to płaski
    dwukolorowy znak; sam szum ±2 na kanale ważył dziesięć razy więcej niż
    kształt. Limity są luźne (ok. 1,5× obecnego stanu), więc łapią wrzucenie
    nieprzetworzonego eksportu, a nie normalną edycję.
    """
    budzet = {
        "static/img/logo.png": 20_000,
        "static/img/favicon.png": 10_000,
        "static/css/site.css": 70_000,
        "static/js/site.js": 70_000,
    }
    korzen = Path(__file__).resolve().parent.parent
    za_ciezkie = {p: (korzen / p).stat().st_size for p, limit in budzet.items()
                  if (korzen / p).stat().st_size > limit}
    assert not za_ciezkie, f"assety poza budżetem (limity: {budzet}): {za_ciezkie}"


# ---------------- „Best value" ----------------
def test_dokladnie_jeden_rozmiar_oznaczony_w_kazdej_rodzinie():
    """Plakietka ma wskazywać JEDEN plan, a nie kilka albo żaden."""
    with TestClient(app) as c:
        r = c.get("/api/products")
    assert r.status_code == 200
    prods = r.json()
    assert prods, "katalog nie moze byc pusty"
    oznaczone = [p for p in prods if p.get("popular")]
    assert {p["account_size"] for p in oznaczone} == {100_000.0}
    # po jednym w 2-Step i w Instant Funding — w sklepie widac jedna rodzine naraz
    assert sorted(p["steps"] for p in oznaczone) == [0, 2]
    assert all("popular" in p for p in prods), "pole musi byc na kazdym planie"


def test_landing_oznacza_ten_sam_plan_co_sklep():
    """Kanarek na dwie sprzeczne obietnice.

    Plakietka na landingu byla przybita do NAJWIEKSZEGO planu (`maxSize`), wiec
    strona chwalila $2M, a sklep miałby chwalić $100k. Obie muszą czytać z tego
    samego pola.
    """
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "site.js").read_text()
    assert "p.popular ? ' hot'" in js, "plakietka musi isc za polem z API"
    assert "maxSize" not in js, "stary wybor (najwiekszy plan) musi zniknac"

    html = zrodlo_portalu()
    # Sklep w portalu ma od przebudowy te same karty co landing (chal-card):
    # plakietka idzie za tym samym polem `popular`.
    assert "p.popular?'<i>Best value</i>'" in html and "p.popular?' hot'" in html


def test_wyroznienie_planu_mowi_jednym_glosem_w_trzech_miejscach():
    """Plakietka pojawia się w sklepie (New challenge), w pasie „Scale your
    progress" i na landingu. Trzy kopie łatwo się rozjeżdżają — w treści i w
    wyglądzie.

    Sama bursztynowa ramka była za słabym sygnałem: karta różniła się od
    sąsiadek jedną linią. Doszła pigułka na górnej krawędzi i ciepły nalot
    schodzący z góry karty, więc wyróżnienie widać przed przeczytaniem napisu.
    """
    from pathlib import Path
    baza = Path(__file__).resolve().parents[1]
    html = zrodlo_portalu()
    pcss = (baza / "static" / "css" / "portal.css").read_text()
    scss = (baza / "static" / "css" / "site.css").read_text()
    js = (baza / "static" / "js" / "site.js").read_text()

    # jedna tresc we wszystkich trzech miejscach
    assert "p.popular?'<i>Best value</i>'" in html   # sklep (karty jak na landingu)
    assert '<span class="uc-ribbon">Best value</span>' in html
    assert "<i>Best value</i>" in js
    for plik, nazwa in ((html, "portal.html"), (js, "site.js")):
        assert "Most popular" not in plik, f"stara tresc zostala w {nazwa}"
        assert "<i>POPULAR</i>" not in plik, f"stara tresc zostala w {nazwa}"

    # jeden wyglad: gradientowa pigulka zamiast plaskiego prostokata
    assert pcss.count("linear-gradient(180deg,#fbbf4e,#f2860f)") == 2, \
        "sklep i upsell musza uzywac tej samej pigulki"
    assert "linear-gradient(180deg,#fbbf4e,#f2860f)" in scss
    assert "#f0a53c" not in pcss and "#f0a53c" not in scss, "stary plaski bursztyn"

    # pigulka na srodku gornej krawedzi karty (w portalu), nie w rogu
    assert ".plan-ribbon{position:absolute;top:-13px;left:50%;transform:translateX(-50%)" in pcss
    assert ".uc-ribbon{position:absolute;top:-11px;left:50%;transform:translateX(-50%)" in pcss

    # cieply nalot z gory na wyroznionej karcie — w kazdym z trzech miejsc
    assert "background:linear-gradient(180deg,rgba(240,165,60,.13),rgba(240,165,60,0) 170px),var(--panel)" in pcss
    assert "background:linear-gradient(180deg,rgba(240,165,60,.14),rgba(240,165,60,0) 70px),var(--bg3,var(--bg))" in pcss
    assert "linear-gradient(180deg,rgba(240,165,60,.18),rgba(240,165,60,0)),var(--bg3)" in scss

    # wejscie z linku ?buy=… nakłada `.hl`, ktore przejmuje tlo pod gradientowa
    # ramke — bez tej reguly gasilo nalot na karcie polecanej
    assert ".plan-card.pop.hl{background:" in pcss


def test_karty_planow_maja_widoczna_krawedz():
    """W ciemnym motywie karta miala obramowanie `--line` (7% bieli), cien
    czernia na prawie czarnym tle i tlo rozne od strony o dwa punkty jasnosci —
    dwie karty obok siebie zlewaly sie w jeden prostokat."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "static" / "css" / "portal.css").read_text()
    assert "border:1px solid var(--line2);border-radius:var(--r);padding:22px;\n  display:flex" in css, \
        "karta planu musi uzywac mocniejszej linii niz --line"
    assert "minmax(270px,1fr));gap:20px" in css
    assert ".plan-card.pop" in css and ".plan-ribbon" in css


def test_kafelki_fork_maja_rowna_wysokosc():
    """Karta B ma pod tekstem drabinkę o stałej wysokości, więc była wyższa od
    karty A (334 vs 291 px przy 1440) i dolne krawędzie się nie schodziły.

    Nadmiar wysokości idzie POD akapit, nie pod listę: kroki dociągają się do
    dołu karty tak jak drabinka obok, zamiast zostawiać pusty pas nad krawędzią.
    """
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "static" / "css" / "site.css").read_text()

    assert ".fork{display:grid;grid-template-columns:1fr 1fr;gap:18px;align-items:stretch}" in css
    assert "align-items:start}" not in css.split(".fork{")[1].split("\n")[0]
    assert "box-shadow:var(--shadow);display:flex;flex-direction:column}" in css
    # `padding-top`, nie `margin-top` — automatyczny margines zjadłby odstęp
    # w karcie, która akurat jest tą wyższą.
    assert ".fork-steps{list-style:none;margin-top:auto;padding-top:14px" in css


def test_landing_nie_wystaje_poza_ekran_telefonu():
    """Wejście z linku w Telegramie pokazywało stronę przyciętą po prawej.

    Dwie przyczyny, obie zmierzone w WebKit (silnik Safari i przeglądarek
    wbudowanych) przy 360/390/430px:

    1. `<form class="promo-form" hidden>` ma własne `display:flex`, które BIJE
       regułę przeglądarki dla atrybutu `hidden` — ukryte pole z kodem i
       przycisk „Apply" zajmowały 175px i wypychały krzyżyk zamknięcia poza
       ekran (prawa krawędź 401px przy oknie 390px), więc paska nie dało się
       zamknąć na telefonie.
    2. `.cfg` jest elementem gridu, a te mają `min-width:auto`, więc karta
       konfiguratora nie schodziła poniżej szerokości swojej treści: 391px
       przy oknie 360px.
    """
    from pathlib import Path
    baza = Path(__file__).resolve().parents[1]
    css = (baza / "static" / "css" / "site.css").read_text()
    base_html = (baza / "templates" / "base.html").read_text()

    # 1. atrybut `hidden` musi wygrywac z kazdym `display` z klasy
    assert "[hidden]{display:none!important}" in css
    assert 'class="promo-form" id="promoForm" hidden' in base_html, (
        "formularz kodu w pasku ma byc domyslnie ukryty")

    # 2. element gridu moze sie zwezic
    assert ".hero-grid>*{min-width:0}" in css

    # 3. zabezpieczenie: nic nie rozepchnie strony szerzej niz ekran.
    #    `clip`, nie `hidden` — `hidden` zrobilby z <html> kontener przewijania
    #    i zabil `position:sticky`.
    assert "html{overflow-x:clip}" in css
    assert "html{overflow-x:hidden}" not in css


def test_ga4_na_kazdej_stronie_odwiedzajacego_i_poza_panelem(monkeypatch):
    """Pomiar ruchu ma obejmować KAŻDĄ stronę, którą widzi odwiedzający.

    Strony sprzedażowe dziedziczą po `base.html` i dostawały znacznik za darmo,
    ale portal i certyfikaty to osobne dokumenty — stały poza pomiarem, a tego
    nie widać, bo brak danych wygląda dokładnie jak brak ruchu.

    Dwa miejsca są poza pomiarem CELOWO i test tego pilnuje, żeby nikt ich nie
    „naprawił": panel admina (to nasze własne sesje, nie ruch klientów) oraz
    `?bare=1`, czyli render dla bota robiącego grafikę certyfikatu.
    """
    from app.models import Certificate

    monkeypatch.setattr(main_mod.settings, "ga_measurement_id", "G-TESTOWY")
    tid, _ = _trader("ga4@test.pl", "Ga Czwarty")
    aid = _konto(tid, "Ga Czwarty", "770400", status="funded", phase="funded")
    s = SessionLocal()
    s.add(Certificate(account_id=aid, kind="funded", cert_token="ga4-cert-token"))
    s.add(Payout(account_id=aid, profit_amount=1000.0, trader_share=900.0, paid=True,
                 cert_token="ga4-payout-token"))
    s.commit(); s.close()

    z_pomiarem = ["/", "/faq", "/objectives", "/affiliate", "/affiliate-terms", "/install", "/terms",
                  "/privacy", "/refund-policy", "/risk-disclosure", "/portal",
                  "/certificate/ga4-cert-token", "/payout/ga4-payout-token"]
    with TestClient(app) as c:
        for sciezka in z_pomiarem:
            r = c.get(sciezka)
            assert r.status_code == 200, f"{sciezka} -> {r.status_code}"
            assert "G-TESTOWY" in r.text, f"{sciezka} stoi poza pomiarem ruchu"
        bez = c.get("/payout/ga4-payout-token?bare=1")
        assert bez.status_code == 200 and "G-TESTOWY" not in bez.text, \
            "zrzut dla bota podbija statystyki"


def test_okienko_pomocy_na_stronie_i_artykuly_z_faq():
    """Okienko pomocy jest też na stronie publicznej (gość: Home + Help), a jego
    artykuły to wszystkie pytania ze strony /faq — z liczbami z katalogu planów
    i bez HTML-a spoza białej listy."""
    with TestClient(app) as c:
        strona = c.get("/").text
        assert "/static/js/helpdesk.js" in strona and "data-hd-public" in strona
        r = c.get("/api/help/articles")
        assert r.status_code == 200
        arts = r.json()["articles"]
        faq = c.get("/faq").text
    assert len(arts) == faq.count("<summary>") and len(arts) >= 20
    assert len({a["id"] for a in arts}) == len(arts)
    for a in arts:
        assert a["title"] and a["body"] and a["category"]
        assert "<script" not in a["body"] and "{{" not in a["body"] and "onclick" not in a["body"]
    po_tytule = {a["title"]: a for a in arts}
    assert "first payout" in po_tytule["When is my challenge fee credited?"]["body"]
    # Nieaktualne „3–4" zastąpione liczbami z katalogu (te same co u asystenta).
    assert "3–4" not in po_tytule["What counts as a trading day?"]["body"]


def test_security_txt():
    with TestClient(app) as c:
        r = c.get("/.well-known/security.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "Expires: " in r.text and "Canonical: https://" in r.text
