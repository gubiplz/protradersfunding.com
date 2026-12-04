"""Payout BOT — silnik dobowych wypłat z certyfikatem i wpisem na kanale.

Admin włącza go raz w panelu (Settings -> Payout BOT), a od tego momentu raz na
dobę powstaje wypłata z aktualną datą: konto archiwalne, publiczny certyfikat
i post na kanale Telegrama z grafiką tego certyfikatu.

CAŁY czas silnika liczy się w strefie Europe/Warsaw (z automatycznym DST) —
w tej, w której admin siedzi i wpisuje godziny. Wcześniej była to US Eastern,
bo odbiorcy kanału to Amerykanie i Brytyjczycy, ale wpisywanie okna w cudzej
strefie kończyło się przeliczaniem w głowie przy każdej zmianie. Pora posta
dla odbiorców się nie zmieniła: przy przejściu zapisane okno zostało jednorazowo
przeliczone (`przenies_okno_na_warszawe`). Publikacja nie ma sztywnej godziny:
admin ustawia OKNO (od–do, pełne godziny czasu warszawskiego), a silnik losuje
na każdy dzień inną minutę w tym oknie (`slot_dnia`). Post o równej godzinie co
dobę wyglądałby jak automat.

Kto dostarcza ticki: na Vercelu ruch na stronie (middleware w `main.py` odpala
przebieg przy publicznych odczytach — landing pobiera `/api/leaderboard`), a raz
na dobę cron `/api/tick` jako BACKSTOP: cron nie zna slotu z przyszłości, więc
publikuje od początku okna, byle jeden post dziennie wyszedł nawet bez ruchu.

Cztery zasady, na których to stoi:

1. **Jedna ścieżka zapisu.** Trader, konto i wypłata powstają przez
   `payout_import.zapisz` — dokładnie tę samą funkcję, której używa import CSV
   z ewidencji. Gdyby silnik tworzył konto po swojemu, po pierwszej zmianie
   w imporcie obie ścieżki zaczęłyby się rozjeżdżać.

2. **Dzień determinuje wynik.** Losowość idzie z `random.Random("...:{dzien}")`
   (dzień w czasie warszawskim), więc dwa przebiegi tego samego dnia dają ten sam wynik. Razem
   z guardem `payoutbot_last_day` znaczy to, że nawet zdublowany tick nie zrobi
   drugiej, innej wypłaty.

3. **Certyfikat zawsze, landing czasem.** `cert_token` dostaje KAŻDA wypłata —
   bez niego nie ma czego zrzucić na Telegrama. Na pas certyfikatów na landingu
   trafia tylko część, sterowana `payoutbot_lp_pct`: przy jednej wypłacie
   dziennie pas zapchałby się w dwa tygodnie identycznymi wpisami.

4. **Publikacja nie może cofnąć zapisu.** Render i wysyłka są best-effort. Gdy
   usługa zrzutu padnie, na kanał idzie sam podpis z linkiem; gdy padnie i to,
   wypłata i tak zostaje w bazie, a błąd ląduje w logu.

Ustawienia siedzą w `app_settings` (klucz/wartość), nie w env — zmiana z panelu
ma działać od kliknięcia, a nie od deployu. Ten sam wzorzec co
`provisioning.SIM_FALLBACK_KEY`.
"""
from __future__ import annotations

import random
import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import certshot, payout_import, reach, telegram
from .config import get_settings
from .models import AppSetting, Payout, Product, Trader

settings = get_settings()

# Strefa, w której admin wpisuje okno i czyta slot. `tzdata` w requirements
# gwarantuje bazę stref także na odchudzonych obrazach Linuksa.
STREFA = ZoneInfo("Europe/Warsaw")
NAZWA_STREFY = "Warsaw"
# Strefa sprzed zmiany — potrzebna WYŁĄCZNIE do jednorazowego przeliczenia
# zapisanego okna (`przenies_okno_na_warszawe`).
_STREFA_DAWNA = ZoneInfo("America/New_York")
KLUCZ_STREFY = "tz"

# --------------------------------------------------------------------------- #
#  Ustawienia                                                                  #
# --------------------------------------------------------------------------- #
PREFIKS = "payoutbot_"
KLUCZ_DZIEN = PREFIKS + "last_day"
# Wynik OSTATNIEJ publikacji na kanale. Samo "last run" mowi tylko, ze wyplata
# powstala w bazie (guard i wyplata ida w jednej transakcji PRZED postem) —
# cicha porazka Telegrama wygladala w panelu jak "bot zadzialal", a kanal
# milczal. Panel pokazuje ten wpis obok daty.
KLUCZ_WYNIK = PREFIKS + "last_result"

DOMYSLNE: dict[str, str] = {
    "enabled": "0",
    "win_from": "15",                                # okno publikacji, godziny
    "win_to": "17",                                  # czasu warszawskiego
    "lp_pct": "30",                                  # szansa na pas na landingu
    "sizes": "50000,100000,200000,300000,400000",
    "gross_min_pct": "9",                            # zysk brutto jako % konta
    "gross_max_pct": "11.5",
}

# Zakresy dopuszczalne przy zapisie z panelu. Sufit zysku jest niski celowo:
# wypłata rzędu 40% rozmiaru konta w jeden cykl nie wygląda jak wynik tradera,
# tylko jak pomyłka w formularzu.
LIMITY: dict[str, tuple[float, float]] = {
    "win_from": (0, 23),
    "win_to": (0, 23),
    "lp_pct": (0, 100),
    "gross_min_pct": (0.5, 40),
    "gross_max_pct": (0.5, 40),
}

# Imiona i nazwiska amerykańskie oraz brytyjskie. Iloczyn daje ponad 2 tysiące
# kombinacji, więc powtórka przy jednej wypłacie dziennie jest mało prawdopodobna,
# a i tak sprawdzamy zajętość adresu przed zapisem.
IMIONA = (
    "James", "Michael", "Robert", "Daniel", "Ethan", "Ryan", "Tyler", "Jacob",
    "Nathan", "Connor", "Austin", "Brandon", "Marcus", "Trevor", "Garrett",
    "Oliver", "Harry", "Callum", "Rory", "Alfie", "Freddie", "Archie", "Louis",
    "Sophie", "Emily", "Chloe", "Hannah", "Megan", "Imogen", "Harriet", "Eleanor",
    "Amelia", "Charlotte", "Grace", "Lauren", "Natalie", "Danielle", "Chelsea",
)
NAZWISKA = (
    "Whitfield", "Hastings", "Blackwood", "Ellison", "Pemberton", "Kirkland",
    "Fitzgerald", "MacAllister", "Monroe", "Whitaker", "Ashford", "Bramley",
    "Caldwell", "Donovan", "Everett", "Fairbanks", "Grayson", "Hollister",
    "Ingram", "Jennings", "Kendrick", "Lockwood", "Marsden", "Northcott",
    "Osgood", "Prescott", "Quinley", "Radcliffe", "Sinclair", "Thornbury",
    "Underwood", "Vancroft", "Westbrook", "Yardley", "Ainsworth", "Beaumont",
)

# Ile razy próbować wylosować wolne nazwisko, zanim się poddamy. Przy 2 tysiącach
# kombinacji i garstce zajętych ten limit nigdy nie powinien się wyczerpać.
PROBY_NAZWISKA = 40

NOTATKA = "payout bot"


def _wiersz(session, klucz: str) -> AppSetting | None:
    return session.get(AppSetting, PREFIKS + klucz)


def ustawienia(session) -> dict:
    """Bieżąca konfiguracja silnika, z domyślnymi dla nieustawionych kluczy."""
    out: dict = {}
    for klucz, domyslne in DOMYSLNE.items():
        row = _wiersz(session, klucz)
        out[klucz] = (row.value if row and row.value != "" else domyslne)
    return {
        "enabled": out["enabled"] == "1",
        "win_from": int(float(out["win_from"])),
        "win_to": int(float(out["win_to"])),
        "lp_pct": float(out["lp_pct"]),
        "sizes": [float(x) for x in out["sizes"].split(",") if x.strip()],
        "gross_min_pct": float(out["gross_min_pct"]),
        "gross_max_pct": float(out["gross_max_pct"]),
        "last_day": (lambda r: r.value if r else None)(session.get(AppSetting, KLUCZ_DZIEN)),
    }


def _ustaw(session, klucz: str, wartosc: str) -> None:
    row = _wiersz(session, klucz)
    if row is None:
        row = AppSetting(key=PREFIKS + klucz)
        session.add(row)
    row.value = wartosc


def zapisz_ustawienia(session, **pola) -> dict:
    """Zapis z panelu. Rzuca `ValueError` z konkretnym komunikatem po angielsku."""
    if "enabled" in pola and pola["enabled"] is not None:
        _ustaw(session, "enabled", "1" if pola["enabled"] else "0")

    for klucz in ("win_from", "win_to", "lp_pct", "gross_min_pct", "gross_max_pct"):
        wartosc = pola.get(klucz)
        if wartosc is None:
            continue
        dol, gora = LIMITY[klucz]
        if not (dol <= float(wartosc) <= gora):
            raise ValueError(f"'{klucz}' must be between {dol:g} and {gora:g}")
        _ustaw(session, klucz, str(float(wartosc)))

    if pola.get("sizes") is not None:
        rozmiary = [float(x) for x in pola["sizes"]]
        if not rozmiary:
            raise ValueError("Pick at least one account size")
        znane = {p.account_size for p in session.query(Product).all()}
        obce = [r for r in rozmiary if r not in znane]
        if obce:
            raise ValueError("No plan for account size: "
                             + ", ".join(f"${r:,.0f}" for r in obce))
        _ustaw(session, "sizes", ",".join(f"{r:g}" for r in rozmiary))

    session.flush()
    cfg = ustawienia(session)
    if cfg["gross_min_pct"] > cfg["gross_max_pct"]:
        raise ValueError("Minimum profit cannot be higher than the maximum")
    if cfg["win_from"] > cfg["win_to"]:
        raise ValueError("The posting window cannot start after it ends")
    session.commit()
    return cfg


# --------------------------------------------------------------------------- #
#  Czas warszawski i dzienny slot publikacji                                   #
# --------------------------------------------------------------------------- #
def _czas_lokalny(now: datetime | None = None) -> datetime:
    base = now or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.astimezone(STREFA)


def _dzien(now: datetime | None = None) -> str:
    return _czas_lokalny(now).strftime("%Y-%m-%d")


def przenies_okno_na_warszawe(session, now: datetime | None = None) -> dict | None:
    """Jednorazowo przelicza zapisane okno z ET na czas warszawski.

    Bez tego zmiana strefy przesunęłaby posty: okno 11–15 zapisane w ET
    czytane jako czas warszawski to publikacja o 5–9 rano w USA. Przesuwamy
    o BIEŻĄCĄ różnicę stref (6 h przez większość roku, 5 h w tygodniach, gdy
    jedna strefa już zmieniła czas, a druga jeszcze nie), więc posty wychodzą
    o tej samej porze co przed zmianą, a admin widzi ją już w swoim czasie.

    Znacznik w `app_settings` robi z tego operację jednorazową. Okno, które po
    przesunięciu wyszłoby za północ, jest przycinane do 23 — pole godzin nie
    zna okna przez północ i tak było też przed zmianą.
    Zwraca `{"from": (stare, nowe), "to": (stare, nowe)}` albo `None`.
    """
    znacznik = _wiersz(session, KLUCZ_STREFY)
    if znacznik and znacznik.value == NAZWA_STREFY:
        return None
    teraz = now or datetime.now(timezone.utc)
    roznica = round((teraz.astimezone(STREFA).utcoffset()
                     - teraz.astimezone(_STREFA_DAWNA).utcoffset()).total_seconds() / 3600)
    zmiany = {}
    for klucz, pole in (("win_from", "from"), ("win_to", "to")):
        row = _wiersz(session, klucz)
        if row is None or row.value == "":
            continue          # nieustawione = nowe domyślne, już warszawskie
        stare = int(float(row.value))
        nowe = min(stare + roznica, 23)
        row.value = str(float(nowe))
        zmiany[pole] = (stare, nowe)
    _ustaw(session, KLUCZ_STREFY, NAZWA_STREFY)
    session.commit()
    return zmiany or None


def slot_dnia(cfg: dict, now: datetime | None = None) -> datetime:
    """Wylosowana NA DZIŚ minuta publikacji wewnątrz okna, w czasie warszawskim.

    Seed z samej daty — slot nie może się przesuwać między tickami tej samej
    doby, inaczej pierwszy tick po północy „przelosowałby" godzinę w nieskończoność.
    Górny kres `win_to*60` oznacza: ostatni możliwy slot to RÓWNO koniec okna.
    Godzina i minuta idą przez `replace` (czas ścienny), nie przez dodawanie
    timedelty do północy — w dni zmiany DST arytmetyka absolutna przesuwałaby
    okno o godzinę.
    """
    lok = _czas_lokalny(now)
    rng = random.Random(f"payoutbot-slot:{lok.strftime('%Y-%m-%d')}")
    minuta = rng.randint(int(cfg["win_from"]) * 60, int(cfg["win_to"]) * 60)
    return lok.replace(hour=min(minuta // 60, 23), minute=minuta % 60,
                      second=0, microsecond=0)


def nalezy_odpalic(session, now: datetime | None = None, *,
                   backstop: bool = False) -> tuple[bool, str]:
    """`(czy odpalać, powód odmowy)`. Powód wraca do panelu i do logu crona.

    `backstop=True` to dobowy cron: przychodzi raz i nie może „poczekać" na slot,
    więc publikuje od początku okna. Ticki z ruchu (backstop=False) czekają na
    wylosowaną minutę — to one dają kanałowi inną godzinę każdego dnia.
    """
    cfg = ustawienia(session)
    if not cfg["enabled"]:
        return False, "engine off"
    lok = _czas_lokalny(now)
    if cfg["last_day"] == lok.strftime("%Y-%m-%d"):
        return False, "already ran today"
    if backstop and lok.hour < cfg["win_from"]:
        return False, f"waiting for the {cfg['win_from']:02d}:00 {NAZWA_STREFY} window"
    # Backstop dosyla BEZWARUNKOWO dopiero PO koncu okna (dzien calkiem bez
    # ruchu). W srodku okna czeka na slot jak kazdy tick: geometria zalezy od
    # panelu (wtedy okno 11-15 ET + cron 15:00 UTC = poczatek okna) i publikacja od
    # progu okna oznaczalaby post codziennie o stalej godzinie crona — czyli
    # dokladnie ten "typowy bot", ktorego slot ma unikac. Tak wyszla wpadka
    # z 2026-08-08: cron z dryfem trafil 11:29 ET, przed slotem 11:48.
    if backstop and lok.hour >= cfg["win_to"]:
        return True, ""
    slot = slot_dnia(cfg, now)
    if lok < slot:
        return False, f"waiting for today's slot {slot.strftime('%H:%M')} {NAZWA_STREFY}"
    return True, ""


# --------------------------------------------------------------------------- #
#  Generowanie wypłaty                                                         #
# --------------------------------------------------------------------------- #
def kwota_txt(wartosc: float) -> str:
    """Kwota tak, jak drukuje ją certyfikat: bez groszy, gdy okrągła.

    Używane w DWÓCH miejscach — na dokumencie i w podpisie posta — więc siedzi
    w jednym. Rozjazd między grafiką a podpisem byłby od razu widoczny na kanale.
    """
    return (f"${wartosc:,.0f}" if float(wartosc).is_integer()
            else f"${wartosc:,.2f}")


def podpis(imie: str, wartosc: float) -> str:
    """Podpis pod grafiką, 1:1 z formatem używanym na kanale."""
    return (f"<b><u>PAYOUT ALERT: {imie} Has Just Received "
            f"{kwota_txt(wartosc)}</u></b> 🚨")


def _wolne_nazwisko(session, rng) -> tuple[str, str]:
    """Imię i nazwisko, którego nie ma jeszcze w bazie."""
    for _ in range(PROBY_NAZWISKA):
        imie, nazwisko = rng.choice(IMIONA), rng.choice(NAZWISKA)
        nazwa = f"{imie} {nazwisko}"
        email = payout_import._email_techniczny(nazwa)
        if session.query(Trader).filter(Trader.email == email).first() is None:
            return nazwa, email
    # Pula wyczerpana — dokładamy liczbę, żeby silnik nie stanął w miejscu.
    nazwa = f"{rng.choice(IMIONA)} {rng.choice(NAZWISKA)}"
    return nazwa, payout_import._email_techniczny(nazwa).replace(
        "@", f"{rng.randint(2, 99)}@")


def _plan(session, rng, rozmiar: float) -> Product | None:
    """Plan dla wylosowanego rozmiaru. 2-Step częściej niż Instant — to on jest
    głównym produktem, więc i wypłaty powinny wyglądać na jego przewagę."""
    dostepne = (session.query(Product)
                .filter(Product.account_size == rozmiar).all())
    if not dostepne:
        return None
    dwustopniowe = [p for p in dostepne if p.steps == 2]
    instant = [p for p in dostepne if p.steps == 0]
    if dwustopniowe and (not instant or rng.random() < 0.7):
        return dwustopniowe[0]
    return (instant or dwustopniowe)[0]


def wygeneruj(session, now: datetime | None = None) -> Payout:
    """Tworzy komplet trader + konto + wypłata z certyfikatem. Bez commita."""
    cfg = ustawienia(session)
    kiedy = now or datetime.now(timezone.utc)
    # Seed z dnia ORAZ liczby dotychczasowych wypłat silnika. Sam dzień nie
    # wystarcza: „Run once now" pomija guard, więc kilka przebiegów tej samej
    # doby losowało IDENTYCZNIE — ten sam rozmiar konta i tę samą kwotę, zmieniało
    # się tylko nazwisko (zajęte są pomijane). Licznik rośnie dopiero po UDANYM
    # zapisie, więc powtórka po nieudanym dalej odtwarza tę samą wypłatę.
    dotad = session.query(Payout).filter(Payout.note == NOTATKA).count()
    rng = random.Random(f"payoutbot:{_dzien(kiedy)}:{dotad}")

    rozmiar = rng.choice(cfg["sizes"])
    prod = _plan(session, rng, rozmiar)
    if prod is None:
        raise LookupError(f"No plan for account size ${rozmiar:,.0f}")

    split = prod.profit_split_pct or 90.0
    brutto = prod.account_size * rng.uniform(cfg["gross_min_pct"],
                                             cfg["gross_max_pct"]) / 100.0
    # PEŁNE DOLARY, bez groszy. Przy wypłatach rzędu kilku tysięcy końcówka „,24"
    # nic nie wnosi, a na certyfikacie zabiera miejsce największej liczbie na
    # dokumencie i rozbija ją wizualnie. `kwota_txt` i tak drukuje grosze, gdy
    # kwota nie jest okrągła — zostaje dla wierszy wgranych ręcznie z ewidencji.
    udzial = float(max(1, round(brutto * split / 100.0)))
    # Zysk brutto liczony WSTECZ z udziału — dokładnie jak w imporcie CSV, żeby
    # kwoty w panelu zgadzały się ze splitem planu.
    brutto = round(udzial * 100.0 / split, 2)

    nazwa, email = _wolne_nazwisko(session, rng)
    wiersz = {
        "full_name": nazwa, "email": email,
        "amount_usd": udzial, "date": kiedy.replace(tzinfo=None),
        "product_key": prod.key, "account_size": prod.account_size,
        "steps": prod.steps, "split_pct": split, "profit_amount": brutto,
        "note": NOTATKA,
        # Wypłata bez weryfikacji tożsamości nie ma sensu, a data przeglądu
        # ustawia się z daty wypłaty (patrz payout_import.zapisz).
        "kyc": "approved",
    }
    wyplata, _ = payout_import.zapisz(session, wiersz,
                                      payout_import._nastepny_login(session))
    # Certyfikat dostaje KAŻDA wypłata — bez tokenu nie ma czego zrzucić na kanał.
    wyplata.cert_token = secrets.token_urlsafe(16)[:32]
    wyplata.show_on_lp = rng.random() < (cfg["lp_pct"] / 100.0)
    session.flush()
    return wyplata


# --------------------------------------------------------------------------- #
#  Przebieg                                                                    #
# --------------------------------------------------------------------------- #
def opublikuj(wyplata: Payout, nazwa: str, *, base_url: str | None = None,
              transport_shot=None, transport_tg=None) -> dict:
    """Zrzut certyfikatu + wpis na kanale. Best-effort, nigdy nie rzuca."""
    baza = (base_url or settings.app_base_url or "").rstrip("/")
    link = f"{baza}/payout/{wyplata.cert_token}"
    tekst = podpis((nazwa or "").split(" ")[0] or "A trader", wyplata.trader_share)

    if not telegram.is_enabled():
        return {"posted": False, "photo": False, "reason": "telegram off"}

    png = certshot.render(f"{link}?bare=1", transport=transport_shot)
    if png:
        ok, powod, dane = telegram.send_photo_json(png, tekst, transport=transport_tg)
        if ok:
            # `post_url` jest pusty dla kanału prywatnego — Reach BOT pominie
            # wtedy zamówienie, bo nie ma publicznego linku do podbicia.
            return {"posted": True, "photo": True, "post_url": telegram.post_url(dane),
                    "message_id": dane.get("message_id"), "chat": dane.get("chat") or {}}
        # Powód prosto od Telegrama („bot is not a member of the channel chat",
        # „not enough rights to send photos"). Bez niego admin widzi samo
        # „odrzucone" i musi szukać przyczyny w logach hostingu.
        return {"posted": False, "photo": True, "reason": powod}

    # Bez grafiki idzie sam podpis z linkiem — cisza na kanale byłaby myląca,
    # skoro wypłata i jej publiczny certyfikat już istnieją.
    ok, powod, dane = telegram.send_message_json(f"{tekst}\n{link}", transport=transport_tg)
    return {"posted": ok, "photo": False, "reason": "" if ok else powod,
            "post_url": telegram.post_url(dane) if ok else "",
            "message_id": dane.get("message_id") if ok else None, "chat": (dane.get("chat") or {}) if ok else {}}


def uruchom(session, now: datetime | None = None, *, force: bool = False,
            backstop: bool = False, base_url: str | None = None,
            transport_shot=None, transport_tg=None, transport_reach=None) -> dict:
    """Jeden przebieg silnika. Zwraca liczniki, jak pozostałe zadania crona."""
    czy, powod = nalezy_odpalic(session, now, backstop=backstop)
    if not czy and not force:
        return {"created": 0, "skipped": powod}

    kiedy = now or datetime.now(timezone.utc)
    try:
        wyplata = wygeneruj(session, kiedy)
    except Exception as e:
        print(f"[payoutbot] nie udało się wygenerować wypłaty: {e}")
        return {"created": 0, "error": str(e)}

    nazwa = wyplata.account.trader_name if wyplata.account else ""
    # Guard i wypłata w JEDNEJ transakcji: gdyby zapis dnia poszedł osobno i padł,
    # następny tick zrobiłby drugą wypłatę tego samego dnia.
    _ustaw(session, "last_day", _dzien(kiedy))
    session.commit()

    wynik = opublikuj(wyplata, nazwa, base_url=base_url,
                      transport_shot=transport_shot, transport_tg=transport_tg)
    # Wynik publikacji laduje w panelu obok "last run" — patrz KLUCZ_WYNIK.
    # Osobna, best-effortowa transakcja: wyplata i guard juz sa zapisane.
    try:
        if wynik.get("posted"):
            opis = f"{_dzien(kiedy)} OK ({'photo' if wynik.get('photo') else 'text'})"
        else:
            opis = f"{_dzien(kiedy)} FAILED: {wynik.get('reason') or 'unknown'}"
        _ustaw(session, "last_result", opis[:200])
        session.commit()
    except Exception:  # pragma: no cover
        session.rollback()

    # Lustro na nowy kanał (panel Telegram) — własnych postów bota webhook nie
    # przyniesie. Best-effort, jak zasięg niżej.
    if wynik.get("posted"):
        from . import tgpanel
        tgpanel.po_publikacji(session, wynik.pop("chat", None) or {"id": settings.telegram_chat_id},
                              wynik.get("message_id"))
    else:
        wynik.pop("chat", None)

    # Zasięg pod świeżym postem. Best-effort i po zapisie wypłaty: nieudane
    # zamówienie nie ma prawa ruszyć ani wypłaty, ani guardu dnia.
    if wynik.get("posted") and wynik.get("post_url"):
        wynik["reach"] = reach.po_publikacji(session, wynik["post_url"],
                                             transport=transport_reach)

    return {"created": 1, "payout_id": wyplata.id, "trader": nazwa,
            "amount_usd": wyplata.trader_share, "on_lp": bool(wyplata.show_on_lp),
            "cert_token": wyplata.cert_token, **wynik}
