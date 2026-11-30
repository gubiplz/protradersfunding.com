"""Trade BOT — generator aktywnosci handlowej dla konta challenge.

Admin wlacza bota na konkretnym koncie, a ten od tego momentu prowadzi na nim
transakcje tak, jakby handlowal pro trader: rozne instrumenty, przewaga wygranych,
rosnaca krzywa equity. Poller zamiast czytac MT5 bierze snapshot stad — reszta
lancucha (rules.evaluate, snapshoty, breache, przejscia faz) zostaje bez zmian,
wiec bot przechodzi fazy PRAWDZIWYM silnikiem regul, a nie obok niego.

Trzy zasady, ktore trzymaja to w ryzach:

1. **Kazdy bot jest inny.** Persona wyprowadzana jest deterministycznie z konta
   (`bot_seed`): wlasny koszyk instrumentow, win rate, wielkosc pozycji, dzienny
   cel, szansa na dzien stratny. Dwa konta nie moga wygenerowac tej samej serii.
   Admin wybiera tylko STYL (`STYLE_PLAN`): scalp, intraday albo swing. Styl
   mowi, jak dlugo bot trzyma pozycje i ile ich robi — ten sam horyzont w historii
   i na zywo, wiec na kazdym interwale wyglada to jak jeden trader.

2. **Liczby sie zgadzaja.** Wolumen wynika z ryzyka i dystansu stopa, a cena
   zamkniecia jest policzona WSTECZ z P&L:
   `close = open ± pnl / (lots * point_value)`. Kto sprawdzi kalkulatorem,
   dostanie dokladnie te kwote, ktora widzi w tabeli.

3. **Bot nie lamie regul konta.** Dzienny cel jest ulamkiem limitu straty, wolumen
   jest przycinany do `max_lots`, a wychylenie floatingu ma twardy sufit. To nie
   jest „mam nadzieje, ze sie zmiesci" — to ograniczenia przy planowaniu pozycji.

4. **Bot handluje tylko wtedy, gdy rynek jest otwarty.** Forex, indeksy i towary
   stoja przez caly weekend, wiec konto BEZ dodatku Weekend Trading nie dostaje
   w sobote i niedziele ani jednego wejscia. Konto Z dodatkiem handluje dalej,
   ale wylacznie krypto — bo tylko ono chodzi 24/7.

Pozycja otwarta zyje w tabeli `trades` (`status='open'`), nie w pamieci procesu,
wiec restart serwera nie gubi transakcji ani ciaglosci krzywej.
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from . import bot_ceny, markets, rules
from .config import get_settings
from .feed import MarketSnapshot
from .models import Account, TerminalOrder, Trade

settings = get_settings()

MIN_LOT = 0.01
STYLES = ("scalper", "balanced", "swing")
PACES = ("light", "steady", "busy")

# Najmniejsza transakcja, jaka ma jeszcze sens w dolarach. Ponizej tego progu
# `_close_trade` zaokragla cene do ticka instrumentu i ruch wychodzi ponizej
# jednego ticka: cena zamkniecia rowna cenie otwarcia, `pnl = 0.00`, saldo stoi
# w miejscu i bot probuje w kolko. Przy suficie zysku to jest roznica miedzy
# „ostatnie wejscie ladu je na suficie" a nieskonczona seria transakcji-widm.
MIN_FILL = 1.0

# --- tryb zjazdu (`bot_mode='doom'`) ---
# Ile z DZIENNEGO limitu straty wolno oddac w jednym dniu, gdy celem jest
# limit CALKOWITY. Bez tego pierwszy dzien zjazdu zlamalby limit dzienny
# i breach padlby z niewlasciwego powodu.
DOOM_DAILY_SAFE = 0.85
# Win rate persony przemnozony przez to w trybie zjazdu. Nie zero: kilka
# wygranych w serii strat to roznica miedzy „trader sie posypal" a „admin
# kliknal ubij konto".
DOOM_WIN_SCALE = 0.45

# Sufit dziennego zysku (% salda) przy jeździe na termin (`bot_target_deadline`).
# Termin w przeszłości albo bardzo krótki dałby jeden heroiczny dzień +8% —
# a takich dni prawdziwi zdający nie mają; bot dojedzie „tak szybko, jak
# wiarygodnie się da".
TARGET_DAILY_MAX = 2.5
# Ujemny cel (np. −2%): zejście do zadanego poziomu, nie zjazd na złamanie
# limitu (to robi doom). NIE równe osuwanie — właściciel chce, żeby wyglądało
# naturalnie: trochę zysku, potem większy spadek. Co trzeci dzień zielony
# (+0,1–0,4%), reszta czerwona i wyraźnie większa (−0,35–0,9%), średnio około
# −0,3% dziennie; w środku dnia straty większe niż wygrane.
DESCENT_DAILY_PCT = (0.35, 0.90)
DESCENT_GREEN_ODDS = 0.30
DESCENT_GREEN_PCT = (0.10, 0.30)
# Trafienie w zejściu: najwyżej 50%, niezależnie od persony — persona z
# win-rate 0.7 miała w zejściu wartość oczekiwaną bliską zera i konto potrafiło
# stać tygodniami nad celem.
DESCENT_WIN_MAX = 0.50
DESCENT_WIN_SCALE = 0.8


# --------------------------------------------------------------------------- #
#  Instrumenty                                                                 #
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Instrument:
    """`point_value` = USD na 1.0 lota przy ruchu ceny o 1.0.

    `stop_move` to typowy dystans stop-lossa w jednostkach ceny — z niego wychodzi
    wolumen, a z wolumenu cena zamkniecia. Dzieki temu ruch ceny na kazdym
    instrumencie wyglada wiarygodnie niezaleznie od wielkosci konta.
    """
    symbol: str
    price: float
    tick: float
    point_value: float
    stop_move: float
    usd_base: bool = False      # USDJPY/USDCAD: wartosc punktu zalezy od kursu


INSTRUMENTS: dict[str, Instrument] = {i.symbol: i for i in [
    Instrument("XAUUSD", 2385.00, 0.01, 100, 6.5),
    Instrument("EURUSD", 1.08500, 0.00001, 100_000, 0.0028),
    Instrument("GBPUSD", 1.27200, 0.00001, 100_000, 0.0034),
    Instrument("USDJPY", 157.400, 0.001, 100_000, 0.420, usd_base=True),
    Instrument("AUDUSD", 0.66500, 0.00001, 100_000, 0.0022),
    Instrument("USDCAD", 1.36900, 0.00001, 100_000, 0.0030, usd_base=True),
    Instrument("NAS100", 19850.0, 0.1, 10, 62.0),
    Instrument("US30", 39420.0, 0.1, 10, 105.0),
    Instrument("GER40", 18320.0, 0.1, 10, 48.0),
    Instrument("USOIL", 78.500, 0.01, 1000, 0.55),
    Instrument("BTCUSD", 68500.0, 0.1, 1, 520.0),
    Instrument("ETHUSD", 3550.00, 0.01, 10, 34.0),
]}

# Jedyne instrumenty czynne 24/7. Cala reszta stoi od piatkowej polnocy czasu
# serwera do poniedzialku, wiec w weekend moze pojawic sie WYLACZNIE to.
CRYPTO_SYMBOLS: frozenset[str] = frozenset({"BTCUSD", "ETHUSD"})


def _point_value(inst: Instrument, price: float) -> float:
    return (inst.point_value / price) if inst.usd_base else inst.point_value


def _decimals(step: float) -> int:
    return max(0, -int(math.floor(math.log10(step) + 1e-9)))


def _round_to(value: float, step: float) -> float:
    return round(round(value / step) * step, _decimals(step))


# --------------------------------------------------------------------------- #
#  Persona — charakter konkretnego bota                                        #
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Persona:
    style: str
    pace: str
    win_rate: float
    avg_r: float
    risk_pct: float          # % balansu ryzykowane na jedna pozycje
    daily_target_pct: float  # dzienny cel zysku w % konta
    red_day_odds: float
    trades_per_day: float    # ze stylu; swing ponizej 1 (kilka tygodniowo)
    symbols: tuple[str, ...]
    weights: tuple[float, ...]


# Tempo mowi, ILE TRANSAKCJI DZIENNIE robi bot — i nic wiecej. Reszta (czas
# trzymania pozycji, dlugosc przerwy) wynika z tej liczby, patrz `_cykl_sek`.
# Wczesniej tempo bylo ustawiane „co ile sekund": najszybszy tryb otwieral
# pozycje co 45 s, czyli grubo ponad tysiac dziennie, i historia konta wygladala
# jak spam bota, a nie dzien tradera.
PACE_TRADES: dict[str, tuple[int, int]] = {
    "light": (1, 2),
    "steady": (4, 8),
    # Widelki wyzsze niz etykieta „okolo 20" w panelu, bo dzien konczy sie takze
    # na osiagnietym dziennym celu: czesc zaplanowanych wejsc nie dochodzi do
    # skutku i realnie wychodzi ~85% planu. Zmierzone na 5 dobach: 17-22 dziennie.
    "busy": (20, 26),
}

# Nazwy sprzed przejscia na „transakcje dziennie". Konta z wlaczonym botem maja
# stara wartosc zapisana w kolumnie `bot_pace`, wiec musi sie dalej rozwiazywac —
# po kolejnosci: najwolniejsze na najwolniejsze.
PACE_ALIASY: dict[str, str] = {"realistic": "light", "active": "steady", "demo": "busy"}

DZIEN_SEK = 24 * 3600

# Styl wyznacza horyzont pozycji i tempo: (transakcje na dobe od-do, trzymanie
# w sekundach od-do). Wczesniej czas trzymania wynikal z tempa i byl przyciety
# do 6 h, a styl ruszal tylko skutecznosc — w historii scalper i swing trader
# wygladali tak samo. Swing to 2-5 transakcji TYGODNIOWO.
STYLE_PLAN: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {
    "scalper": ((10.0, 25.0), (5 * 60, 45 * 60)),
    "balanced": ((2.0, 6.0), (45 * 60, 6 * 3600)),
    "swing": ((2 / 7, 5 / 7), (6 * 3600, 3 * DZIEN_SEK)),
}
# Trzymanie zajmuje najwyzej taka czesc cyklu (reszta to przerwa przed kolejnym wejsciem).
HOLD_CYKL_MAX = 0.8

# Mnozniki stylu: (win_rate, avg_r, risk_pct). Liczba transakcji i horyzont: `STYLE_PLAN`.
_STYLE_TUNING: dict[str, tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = {
    "scalper": ((0.66, 0.78), (1.1, 1.7), (0.12, 0.28)),
    "balanced": ((0.60, 0.72), (1.5, 2.2), (0.18, 0.38)),
    "swing": ((0.52, 0.64), (2.1, 3.2), (0.25, 0.50)),
}



def normalize_pace(value: str | None) -> str:
    """Nazwa tempa sprowadzona do obowiazujacej — z obsluga starych wartosci."""
    v = (value or "").strip().lower()
    v = PACE_ALIASY.get(v, v)
    return v if v in PACES else "steady"


def _cykl_sek(p: Persona) -> float:
    """Ile sekund przypada na jedna transakcje: trzymanie + przerwa po niej.

    Doba podzielona przez liczbe wejsc ze stylu. Dzieki temu „10-25 transakcji
    dziennie" albo „2-5 tygodniowo" da sie policzyc w historii konta.
    """
    return DZIEN_SEK / max(0.05, p.trades_per_day)


def trzymanie_stylu(style: str | None) -> tuple[float, float]:
    """Widelki trzymania pozycji (s) dla stylu — te same dla historii i pozycji na zywo."""
    return STYLE_PLAN.get(style if style in STYLES else "balanced")[1]


def _wybierz_trzymanie(p: Persona, rng: random.Random) -> float:
    """Czas trzymania z widelek stylu, rozlozony logarytmicznie (krotkie i dlugie
    pozycje wystepuja rownie czesto w skali), nie dluzszy niz `HOLD_CYKL_MAX` cyklu."""
    lo, hi = trzymanie_stylu(p.style)
    hi = max(lo, min(hi, _cykl_sek(p) * HOLD_CYKL_MAX))
    return math.exp(rng.uniform(math.log(lo), math.log(hi)))


def seed_for(acc: Account) -> int:
    """Stabilny, unikalny seed konta — decyduje o calym charakterze bota.

    Maska 31 bitow jest OBOWIAZKOWA: kolumna `bot_seed` to INTEGER, czyli int4
    w PostgreSQL (max 2 147 483 647). SQLite typuje dynamicznie i przyjmowal
    szersza wartosc bez mrugniecia, wiec na Supabase wychodzilo dopiero
    `NumericValueOutOfRange` przy starcie bota. 2 mld wariantow w zupelnosci
    wystarcza, zeby persony sie nie powtarzaly.
    """
    raw = f"{acc.id}:{acc.login}".encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:4], "big") & 0x7FFFFFFF


def auto_persona(acc: Account) -> Persona:
    """Deterministyczna persona konta. To ona gwarantuje, ze leaderboard nie
    zamieni sie w liste klonow z identycznymi transakcjami."""
    rng = random.Random(acc.bot_seed if acc.bot_seed is not None else seed_for(acc))
    style = acc.bot_style if acc.bot_style in STYLES else "balanced"
    pace = normalize_pace(acc.bot_pace)
    wr, ar, rp = _STYLE_TUNING[style]

    pool = list(INSTRUMENTS)
    rng.shuffle(pool)
    symbols = tuple(pool[:rng.randint(4, 6)])
    # Wagi: jeden-dwa instrumenty „ulubione", reszta rzadziej — jak u ludzi.
    weights = tuple(rng.uniform(0.5, 3.0) for _ in symbols)

    dolna, gorna = STYLE_PLAN[style][0]
    udzial = rng.uniform(0.0, 1.0)
    return Persona(
        style=style,
        pace=pace,
        win_rate=rng.uniform(*wr),
        avg_r=rng.uniform(*ar),
        risk_pct=rng.uniform(*rp),
        # Dzienny cel NIE zalezy od tempa: ile trader zarabia dziennie to co
        # innego niz w ilu wejsciach to robi. Wczesniej szybsze tempo mnozylo
        # tez cel, wiec „wiecej transakcji" po cichu znaczylo „szybsza krzywa".
        daily_target_pct=rng.uniform(0.25, 1.10),
        red_day_odds=rng.uniform(0.08, 0.20),
        trades_per_day=round(dolna + (gorna - dolna) * udzial, 3),
        symbols=symbols,
        weights=weights,
    )


# Widelki recznych nadpisan. Sa szersze niz zakresy stylow (admin ma prawo
# ustawic konto skrajne), ale nie wypuszczaja wartosci, ktore rozwalilyby
# matematyke wejscia — win_rate 0 lub avg_r 0 zeruje `edge` w `_open_new`.
OVERRIDE_LIMITS: dict[str, tuple[float, float]] = {
    "win_rate": (0.05, 0.98),
    "avg_r": (0.2, 8.0),
    "risk_pct": (0.01, 5.0),
    "daily_target_pct": (0.01, 10.0),
    "red_day_odds": (0.0, 0.9),
    "swing": (0.0, 2.0),
}

# Domyslna amplituda buja otwartej pozycji — bez nadpisania konta obowiazuje ta.
SWING_DOMYSLNY = 0.55


def clamp_override(field: str, value: float) -> float:
    lo, hi = OVERRIDE_LIMITS[field]
    return min(hi, max(lo, float(value)))


def parse_symbols(raw: str | None) -> tuple[str, ...]:
    """Lista instrumentow z pola tekstowego panelu — tylko te, ktore znamy."""
    if not raw:
        return ()
    chosen = []
    for part in raw.replace(";", ",").split(","):
        sym = part.strip().upper()
        if sym in INSTRUMENTS and sym not in chosen:
            chosen.append(sym)
    return tuple(chosen)


def swing_for(acc: Account) -> float:
    return clamp_override("swing", acc.bot_swing) if acc.bot_swing is not None else SWING_DOMYSLNY


def persona_for(acc: Account) -> Persona:
    """Persona konta po nalozeniu recznych nadpisan admina. Puste kolumny =
    wartosc z ziarna, czyli zachowanie sprzed dolozenia tego panelu."""
    p = auto_persona(acc)
    zmiany: dict[str, object] = {}
    for field, kolumna in (("win_rate", acc.bot_win_rate), ("avg_r", acc.bot_avg_r),
                           ("risk_pct", acc.bot_risk_pct),
                           ("daily_target_pct", acc.bot_daily_target_pct),
                           ("red_day_odds", acc.bot_red_day_odds)):
        if kolumna is not None:
            zmiany[field] = clamp_override(field, kolumna)
    symbols = parse_symbols(acc.bot_symbols)
    if symbols:
        # Wagi po rowno: skoro admin wskazal instrumenty palcem, „ulubiony"
        # wylosowany z ziarna tylko by mu ten wybor przekrzywil.
        zmiany["symbols"] = symbols
        zmiany["weights"] = tuple(1.0 for _ in symbols)
    return replace(p, **zmiany) if zmiany else p


# --------------------------------------------------------------------------- #
#  Czas serwera (ta sama strefa co poller, bez importu poller -> brak cyklu)    #
# --------------------------------------------------------------------------- #
def _server_now(now: datetime | None = None) -> datetime:
    base = now or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base + timedelta(hours=settings.server_utc_offset_hours)


def _day_key(now: datetime | None = None) -> str:
    return _server_now(now).strftime("%Y-%m-%d")


def _naive(dt: datetime) -> datetime:
    """Baza trzyma daty bez strefy — porownania musza byc na wspolnym typie."""
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


# --------------------------------------------------------------------------- #
#  Kalendarz rynku                                                             #
# --------------------------------------------------------------------------- #
def is_weekend(now: datetime | None = None) -> bool:
    """Czy rynek stoi (poza krypto). Liczone w czasie SERWERA MT5 (domyslnie
    UTC+2) — akurat w tej strefie tydzien handlowy zaczyna sie w poniedzialek
    o 00:00 i konczy w piatek o 23:59, wiec sama nazwa dnia wystarcza za
    kalendarz sesji i niedzielne otwarcie wychodzi samo z siebie."""
    return _server_now(now).weekday() >= 5


def market_closed_for(acc: Account, now: datetime | None = None) -> bool:
    """Czy dla TEGO konta rynek jest teraz zamkniety.

    Weekend Trading to platny dodatek do challenge'u (`Account.weekend_trading`).
    Bez niego bot w sobote i niedziele nie ma czego handlowac i musi stac.
    """
    return is_weekend(now) and not bool(getattr(acc, "weekend_trading", False))


def _week_close(now: datetime) -> datetime:
    """Najblizsze zamkniecie tygodnia (sobota 00:00 czasu serwera), zwrocone
    w tej samej strefie co `now` — do przyciecia pozycji z piatku."""
    srv = _server_now(now)
    sobota = (srv + timedelta(days=5 - srv.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return sobota - timedelta(hours=settings.server_utc_offset_hours)


def _do_zamkniecia_tygodnia(acc: Account, symbol: str, now: datetime) -> float | None:
    """Ile sekund pozycja na `symbol` moze jeszcze trwac przed weekendem, albo None, gdy
    moze go przetrzymac (krypto na koncie z dodatkiem Weekend Trading)."""
    if symbol in CRYPTO_SYMBOLS and bool(getattr(acc, "weekend_trading", False)):
        return None
    return (_naive(_week_close(now)) - _naive(now)).total_seconds()


def _koszyk(acc: Account, p: Persona, now: datetime) -> tuple[tuple[str, ...], tuple[float, ...]]:
    """Koszyk na teraz bez rynkow, ktore trzeba by zamknac przed weekendem, zanim minie
    najkrotsze trzymanie stylu — swing nie wchodzi w FX w piatek wieczorem na godzine."""
    symbols, weights = _tradable(p, is_weekend(now))
    lo = trzymanie_stylu(p.style)[0]
    pary = [(s, w) for s, w in zip(symbols, weights)
            if (_do_zamkniecia_tygodnia(acc, s, now) is None or _do_zamkniecia_tygodnia(acc, s, now) >= lo)]
    return tuple(s for s, _ in pary), tuple(w for _, w in pary)


def _tradable(p: Persona, weekend: bool) -> tuple[tuple[str, ...], tuple[float, ...]]:
    """Koszyk instrumentow na teraz. W weekend zostaje samo krypto — a persona,
    ktora nie ma go w koszyku, dostaje je na ten czas z listy, bo inaczej konto
    z dodatkiem Weekend Trading sterczaloby bezczynnie mimo otwartego rynku.
    Na żywych cenach tylko instrumenty notowane w terminalu (patrz `bot_ceny`)."""
    pary = list(zip(p.symbols, p.weights))
    if bot_ceny.wlaczone():
        pary = [(s, w) for s, w in pary if bot_ceny.rynek(s)]
        if not pary:
            zywe = tuple(s for s in INSTRUMENTS if bot_ceny.rynek(s))
            pary = [(s, 1.0) for s in zywe]
    if not weekend:
        return tuple(s for s, _ in pary), tuple(w for _, w in pary)
    pary = [(s, w) for s, w in pary if s in CRYPTO_SYMBOLS]
    if not pary:
        krypto = tuple(sorted(CRYPTO_SYMBOLS))
        return krypto, tuple(1.0 for _ in krypto)
    return tuple(s for s, _ in pary), tuple(w for _, w in pary)


# --------------------------------------------------------------------------- #
#  Żywe ceny: plan w toku jest ukryty, transakcja powstaje przy zamknięciu      #
# --------------------------------------------------------------------------- #
PLAN = "plan"                       # Trade.venue planu w toku (klient go nie widzi)
OGON = "tail"                       # żywa końcówka na koncie zarządzanym (klient ją widzi jako Managed)
OGON_OD_S, OGON_DO_S = 180, 480     # na tyle przed planowanym zamknięciem pozycja staje się widoczna
OGON_CEL = 0.85                     # bieżący wynik na starcie: ten ułamek planu; resztę musi dać rynek
OGON_PODDAJ = timedelta(minutes=30) # bez bieżącej ceny tak długo po terminie — zamknięcie po ostatniej świecy
OPLATA = 0.00009                    # jak w terminalu: $9/lot ≈ 0,009% wartości przy zamknięciu
LIVE_CZEKAJ = timedelta(hours=2)    # po planowanym zamknięciu: czekamy na ruch, potem większy wolumen
LIVE_PODDAJ = timedelta(hours=8)    # bez danych tak długo — zamknięcie po staremu (syntetycznie)
# Dla krótkich stylów oba progi maleją z horyzontem planu: scalp z planem na 20 minut
# nie może wisieć 8 godzin, bo w historii wyglądałby jak swing.
LIVE_MIN = timedelta(minutes=10)


def _progi_dogrywki(tr: Trade) -> tuple[timedelta, timedelta]:
    """(czekaj, poddaj) dla planu: najwyżej LIVE_CZEKAJ / LIVE_PODDAJ, a dla krótkich
    planów odpowiednio ułamek i całość ich długości (nie mniej niż LIVE_MIN)."""
    if tr.plan_close_at is None or tr.opened_at is None:
        return LIVE_CZEKAJ, LIVE_PODDAJ
    plan = _naive(tr.plan_close_at) - _naive(tr.opened_at)
    poddaj = min(LIVE_PODDAJ, max(LIVE_MIN, plan))
    return min(LIVE_CZEKAJ, max(LIVE_MIN / 2, poddaj / 4)), poddaj


def _plan_w_toku(tr: Trade | None) -> bool:
    return tr is not None and tr.venue == PLAN


def okno_ogona(acc: Account, tr: Trade) -> int:
    return random.Random(f"{acc.bot_seed}:tail:{tr.id}").randint(OGON_OD_S, OGON_DO_S)


def _ogon_mozliwy(session, acc: Account, tr: Trade, now: datetime) -> bool:
    """Tylko na żywo, za zgodą klienta, po zysk, na notowanym i otwartym rynku,
    a na tym rynku klient nie może mieć własnej pozycji ani zlecenia (saldowałyby się)."""
    if not (acc.managed_consent_at and acc.bot_mode == "profit" and bot_ceny.wlaczone()):
        return False
    if tr.plan_close_at is None or abs((_naive(datetime.now(timezone.utc)) - _naive(now)).total_seconds()) > 300:
        return False
    do_konca = (_naive(tr.plan_close_at) - _naive(now)).total_seconds()
    if do_konca <= 30 or do_konca > okno_ogona(acc, tr) or abs(tr.plan_pnl or 0.0) < 0.5:
        return False
    if bot_ceny.rynek(tr.symbol) is None:
        return False
    if tr.symbol not in CRYPTO_SYMBOLS and (is_weekend(now) or _naive(tr.plan_close_at) >= _naive(_week_close(now))):
        return False
    inne = (session.query(Trade.id).filter(Trade.account_id == acc.id, Trade.symbol == tr.symbol,
                                           Trade.status == "open", Trade.source == "terminal").first())
    zlecenie = (session.query(TerminalOrder.id).filter(TerminalOrder.account_id == acc.id, TerminalOrder.symbol == tr.symbol,
                                                       TerminalOrder.status == "open").first())
    # Widoczna pozycja wchodzi w limit lotów konta: bez wolnej 0,01 nie otwieramy jej, bo
    # 0,01 ponad limit oblewa konto (reguła wolumenu) — plan zamyka się wtedy jak zwykle.
    miejsce = (not acc.max_lots or acc.max_lots <= 0) or _wolne_loty(session, acc) >= MIN_LOT - 1e-9
    return not inne and not zlecenie and miejsce


def _otworz_ogon(session, acc: Account, tr: Trade, now: datetime) -> bool:
    """Plan staje się prawdziwą, widoczną pozycją z żywym P&L. Od tej chwili wynik daje rynek."""
    m = bot_ceny.rynek(tr.symbol)
    try:
        mid = markets.mids({m.hl}).get(m.hl)
    except Exception:  # pragma: no cover - sieć
        mid = None
    if not mid:
        return False
    przed = tr.lots
    if acc.max_lots and acc.max_lots > 0:
        tr.lots = min(float(tr.lots or 0.0), max(MIN_LOT, math.floor(_wolne_loty(session, acc) * 100) / 100))
    rng = random.Random(f"{acc.bot_seed}:tailopen:{tr.id}")
    if not bot_ceny.otworz_ogon(tr, INSTRUMENTS[tr.symbol], _point_value, tr.plan_pnl * OGON_CEL, mid, now, rng):
        tr.lots = przed           # nieudane otwarcie nie przycina planu
        return False
    tr.qty = round(float(tr.lots) * m.contract, 8)
    tr.leverage = float(m.max_lev)
    tr.margin = round(markets.notional_usd(m, tr.qty, tr.open_price) / tr.leverage, 2)
    tr.fee, tr.tp, tr.sl, tr.trail, tr.liq_price = 0.0, None, None, None, None
    tr.tpsl_at = now
    tr.pnl = round(markets.pnl_usd(m, tr.side, tr.qty, tr.open_price, mid), 2)
    tr.venue = OGON
    acc.terminal_used = True
    if not acc.terminal_open:
        acc.terminal_sync_at = acc.terminal_candle_at = now
    acc.terminal_open = True
    return True


def _zamknij_ogon(tr: Trade, px: float, now: datetime) -> None:
    """Zamknięcie po cenie rynkowej: wynik jest prawdziwy, może się trochę różnić od planu."""
    m = bot_ceny.rynek(tr.symbol)
    brutto = markets.pnl_usd(m, tr.side, tr.qty, tr.open_price, px)
    tr.fee = round(float(tr.fee or 0.0) + markets.notional_usd(m, tr.qty, px) * OPLATA, 4)
    tr.close_price, tr.closed_at, tr.status, tr.close_reason = px, now, "closed", "close"
    tr.pnl = round(brutto - tr.fee, 2)
    tr.venue = "hyperliquid"


def _prowadz_ogon(tr: Trade, now: datetime) -> bool:
    """Zamyka końcówkę, gdy wynik doszedł do planu, a najpóźniej w planowanym terminie."""
    m = bot_ceny.rynek(tr.symbol)
    try:
        mid = markets.mids({m.hl}).get(m.hl)
    except Exception:  # pragma: no cover - sieć
        mid = None
    if not mid:
        # Bez bieżącej ceny końcówka nie może wisieć bez końca (a klient ją widzi): po
        # OGON_PODDAJ od planowanego zamknięcia zamyka się po ostatniej cenie z wykresu.
        if tr.plan_close_at is not None and _naive(now) >= _naive(tr.plan_close_at) + OGON_PODDAJ:
            px = bot_ceny.ostatnia_cena(tr.symbol, now)
            if px:
                _zamknij_ogon(tr, px, now)
                return True
        return False
    wynik = markets.pnl_usd(m, tr.side, tr.qty, tr.open_price, mid)
    cel = float(tr.plan_pnl or 0.0)
    doszedl = wynik >= cel if cel >= 0 else wynik <= cel
    if doszedl or _naive(now) >= _naive(tr.plan_close_at):
        _zamknij_ogon(tr, mid, now)
        return True
    return False


DOPASUJ_KLUCZ = "bot_trades_on_chart"          # AppSetting: {"cursor": id, "done": bool, liczniki}
DOPASUJ_KOPIA = "bot_chart_bak:"               # AppSetting: wartości sprzed przeniesienia, per partia
# Drugie przejście (2026-11-30): transakcje bota bez venue — zamknięte syntetycznie albo sprzed
# żywych cen — mają wejście/wyjście wylosowane wokół ceny z tabeli INSTRUMENTS (GBPUSD ~1,27
# przy wykresie ~1,35). Pierwsze przejście brało tylko venue='hyperliquid', więc ich nie ruszyło.
DOPASUJ_KLUCZ_TABELA = "bot_trades_on_chart_table"


def dopasuj_historie(limit: int = 40, budzet_s: float = 4.0) -> dict:
    """Jednorazowe przejście po zamkniętych transakcjach bota na rynkach z zapisanymi
    świecami (feed brokera, próbki mid): każda, która nie leży na świecach wykresu,
    jest na nie przenoszona (`bot_ceny.dopasuj`; wynik i strona bez zmian).
    Partiami z crona świec, z kursorem w AppSetting; po dojściu do końca nic nie robi.
    Wartości sprzed zmiany zostają w AppSetting `bot_chart_bak:<pierwsze id>`."""
    import json
    import time as _time
    from .db import SessionLocal
    from .models import AppSetting
    if not bot_ceny.wlaczone():
        return {"skipped": True}
    session = SessionLocal()
    try:
        przebiegi = ((DOPASUJ_KLUCZ, Trade.source != "terminal", Trade.venue == "hyperliquid"),
                     (DOPASUJ_KLUCZ_TABELA, Trade.source == "bot", Trade.venue.is_(None)))
        for klucz, zrodlo, venue in przebiegi:
            row = session.get(AppSetting, klucz)
            try:
                stan = json.loads(row.value) if row and row.value else {}
            except ValueError:
                stan = {}
            if not stan.get("done"):
                break
        else:
            return {"done": True}
        symbole = [s for s in INSTRUMENTS if (m := bot_ceny.rynek(s)) and m.hl in markets.PROBKOWANE]
        partia = (session.query(Trade)
                  .filter(Trade.id > int(stan.get("cursor", 0)), Trade.status == "closed", zrodlo,
                          venue, Trade.symbol.in_(symbole))
                  .order_by(Trade.id).limit(limit).all())
        start, kopia, licz = _time.monotonic(), [], {}
        from . import catalog
        # Największy wolumen, jaki konto może mieć (jak w terminalu): max_lots albo domyślny z katalogu.
        limity = {aid: float(ml or catalog.max_lots_for(ib or 0.0))
                  for aid, ml, ib in session.query(Account.id, Account.max_lots, Account.initial_balance)
                  .filter(Account.id.in_({t.account_id for t in partia})).all()} if partia else {}
        for tr in partia:
            if _time.monotonic() - start > budzet_s:
                break
            przed = (tr.open_price, tr.close_price, tr.opened_at, tr.closed_at, tr.lots)
            zamkniety = tr.symbol not in CRYPTO_SYMBOLS
            # Większy wolumen najwyżej do limitu lotów konta (bez żadnego limitu: najwyżej 10x pierwotny).
            limit_konta = limity.get(tr.account_id)
            sufit = limit_konta if limit_konta and limit_konta > 0 else 10 * float(tr.lots or 0.0)
            try:
                wynik = bot_ceny.dopasuj(tr, INSTRUMENTS[tr.symbol], _point_value, sufit_lotow=sufit,
                                         pomin=(lambda ms: is_weekend(datetime.fromtimestamp(ms / 1000, tz=timezone.utc))) if zamkniety else None)
            except Exception as e:  # pragma: no cover - baza
                print(f"[tradebot] dopasowanie transakcji {tr.id}: {e}", flush=True)
                wynik = "error"
            licz[wynik] = licz.get(wynik, 0) + 1
            if wynik == "moved":
                kopia.append([tr.id, przed[0], przed[1], przed[2].isoformat(), przed[3].isoformat(), przed[4]])
            stan["cursor"] = tr.id
        if not partia:
            stan["done"] = True
        for k, v in licz.items():
            stan[k] = int(stan.get(k, 0)) + v
        if kopia:
            session.merge(AppSetting(key=f"{DOPASUJ_KOPIA}{kopia[0][0]}", value=json.dumps(kopia)))
        session.merge(AppSetting(key=klucz, value=json.dumps(stan)))
        session.commit()
        if licz:
            print(f"[tradebot] transakcje na świecach wykresu ({klucz}): {licz}, kursor {stan.get('cursor')}", flush=True)
        return {"pass": klucz, "batch": licz, "cursor": stan.get("cursor"), "done": bool(stan.get("done"))}
    finally:
        session.close()


def _zamknij_na_wykresie(session, acc: Account, tr: Trade, pnl: float, now: datetime) -> bool:
    """Zamyka plan na prawdziwych świecach z wynikiem `pnl`. Najpierw tym samym
    wolumenem; gdy rynek przez `LIVE_CZEKAJ` nie dał ruchu na plan — większym
    (do wolnego limitu lotów konta). Po `LIVE_PODDAJ` bez danych: syntetycznie."""
    plan_koniec = tr.plan_close_at or now
    po = _naive(now) - _naive(plan_koniec)
    czekaj, poddaj = _progi_dogrywki(tr)
    koniec_tyg = None if tr.symbol in CRYPTO_SYMBOLS else _week_close(tr.opened_at)
    # Pierwsza próba wychodzi w zaplanowanej chwili (dogrywka tyka co ~20 min,
    # więc „teraz" bywa po planie); gdy rynek nie dał ruchu, czekamy i okno rośnie do „teraz".
    wyj = bot_ceny.okno_wyjscia(tr, now, None) if po <= min(timedelta(minutes=30), czekaj) else now
    if koniec_tyg is not None and _naive(wyj) >= _naive(koniec_tyg):
        wyj = koniec_tyg - timedelta(minutes=1)
    wolne = None
    if acc.max_lots and acc.max_lots > 0:
        # Limit lotów konta minus pozycje z terminala (plan bota sam w nim nie siedzi):
        # transakcja bota musi się zmieścić w tym, co trader zostawił wolne.
        miejsce = max(MIN_LOT, math.floor(_wolne_loty(session, acc) * 100) / 100)
        if (tr.lots or 0.0) > miejsce:
            tr.lots = miejsce
        if po > czekaj:
            wolne = miejsce
    if po <= czekaj:
        # Przed LIVE_CZEKAJ tylko ten sam wolumen: bez sufitu `zamknij` brał tyle lotów, ile
        # trzeba na plan (np. 68 lotów przy limicie 6), z pominięciem limitu konta.
        wolne = float(tr.lots or 0.0)
    rng = random.Random(f"{acc.bot_seed}:live:{tr.id}")
    # Na wykresie pozycja trwa co najmniej tyle, ile najkrótsze trzymanie stylu.
    min_hold = trzymanie_stylu(acc.bot_style)[0]
    if bot_ceny.zamknij(tr, INSTRUMENTS[tr.symbol], _point_value, pnl, wyj, wolne, rng, min_hold_s=min_hold):
        return True
    if po > poddaj:
        print(f"[tradebot] {acc.login}: brak świec dla {tr.symbol} od {poddaj} — zamknięcie syntetyczne", flush=True)
        tr.venue = None
        # Wejście planu pochodzi z tabeli instrumentów (złoto ~2385 przy rynku ~3900): bez świec
        # kotwiczymy je na bieżącym midzie, żeby wpis w historii stał przy prawdziwej cenie.
        m = bot_ceny.rynek(tr.symbol)
        try:
            mid = markets.mids({m.hl}).get(m.hl) if m else None
        except Exception:  # pragma: no cover - sieć
            mid = None
        inst = INSTRUMENTS.get(tr.symbol)
        if mid and inst:
            tr.open_price = _round_to(float(mid), inst.tick)
        _close_trade(tr, pnl, now)
        return True
    return False


# --------------------------------------------------------------------------- #
#  Sterowanie botem                                                            #
# --------------------------------------------------------------------------- #
DOOM_DAYS_DEFAULT = 5.0


def start(session, acc: Account, *, style: str = "balanced", pace: str = "steady",
          target_pct: float = 0.0, mode: str = "profit",
          doom_days: float | None = None, doom_limit: str = "overall") -> None:
    acc.bot_enabled = True
    acc.bot_style = style if style in STYLES else "balanced"
    acc.bot_pace = normalize_pace(pace)
    acc.bot_target_pct = round(float(target_pct or 0.0), 2)
    acc.bot_target_deadline = None  # świeży start nie dziedziczy starego terminu
    acc.bot_paused = False
    if acc.bot_seed is None:
        acc.bot_seed = seed_for(acc)
    acc.bot_started_at = datetime.now(timezone.utc)
    _apply_mode(acc, mode, doom_days, doom_limit)
    session.commit()


def _apply_mode(acc: Account, mode: str, doom_days: float | None,
                doom_limit: str) -> None:
    """Ustawia kierunek jazdy. Bez commita — wołane pod cudzą transakcją."""
    if mode == "doom":
        acc.bot_mode = "doom"
        # Sufit zysku i zjazd wykluczają się: jedno mówi „stań na +9,97%",
        # drugie „zjedź na podłogę". Zostawienie obu dałoby konto, które
        # nie rusza się w żadną stronę.
        acc.bot_target_pct = 0.0
        acc.bot_target_deadline = None
        acc.bot_doom_limit = doom_limit if doom_limit in ("overall", "daily") else "overall"
        dni = max(0.5, float(doom_days if doom_days is not None else DOOM_DAYS_DEFAULT))
        acc.bot_doom_deadline = datetime.now(timezone.utc) + timedelta(days=dni)
    else:
        acc.bot_mode = "profit"
        acc.bot_doom_deadline = None


def set_mode(session, acc: Account, mode: str, *, doom_days: float | None = None,
             doom_limit: str = "overall") -> dict:
    """Przełącza bota między jazdą po zysk a zjazdem na drawdown."""
    _apply_mode(acc, mode, doom_days, doom_limit)
    session.commit()
    return {"mode": acc.bot_mode, "target_pct": acc.bot_target_pct,
            "doom_deadline": (acc.bot_doom_deadline.isoformat()
                              if acc.bot_doom_deadline else None)}


def stop(session, acc: Account, now: datetime | None = None) -> None:
    """Wylacza bota. Otwarta pozycja jest domykana po BIEZACYM floatingu — trader
    widzial juz to equity, wiec balans nie moze sie cofnac."""
    now = now or datetime.now(timezone.utc)
    open_tr = _open_trade(session, acc)
    if _plan_w_toku(open_tr):
        # Plan na żywych cenach nie był pokazany i nie ma floatingu — znika bez śladu.
        session.delete(open_tr)
        open_tr = None
    if open_tr is not None and open_tr.venue == OGON:
        # Końcówkę klient widział, więc zamyka się po rynku, a nie znika.
        m = bot_ceny.rynek(open_tr.symbol)
        try:
            px = markets.mids({m.hl}).get(m.hl)
        except Exception:  # pragma: no cover - sieć
            px = None
        _zamknij_ogon(open_tr, px or bot_ceny.ostatnia_cena(open_tr.symbol, now) or open_tr.open_price, now)
        acc.balance = round((acc.balance or 0.0) + open_tr.pnl, 2)
        acc.equity = acc.balance
        acc.open_pnl = 0.0
        open_tr = None
    if open_tr is not None:
        _close_trade(open_tr, _floating_pnl(open_tr, now, swing_for(acc)), now)
        acc.balance = round((acc.balance or 0.0) + open_tr.pnl, 2)
        acc.equity = acc.balance
        acc.open_pnl = 0.0
    acc.bot_enabled = False
    acc.bot_paused = False
    _apply_mode(acc, "profit", None, "overall")
    session.commit()


def set_paused(session, acc: Account, paused: bool) -> None:
    """Pauza vs Stop: pauza wstrzymuje tylko OTWIERANIE nowych pozycji. Konto
    zostaje pod kontrolą bota, więc saldo nie resynchronizuje się do feedu i
    krzywa equity nie dostaje uskoku — po wznowieniu bot płynnie wraca."""
    acc.bot_paused = bool(paused)
    session.commit()


def is_doom(acc: Account) -> bool:
    """Czy bot jedzie w dół, na złamanie limitu, zamiast w górę po zysk."""
    return (getattr(acc, "bot_mode", None) or "profit") == "doom"


def target_equity(acc: Account) -> float | None:
    """Saldo, w które celuje `bot_target_pct` — w obie strony. None = bez celu."""
    if is_doom(acc) or not acc.bot_target_pct or not acc.initial_balance:
        return None
    return round(acc.initial_balance * (1 + acc.bot_target_pct / 100.0), 2)


def cap_equity(acc: Account) -> float | None:
    """Saldo, ponad które bot nie ma prawa wyjść. None = bez limitu.

    Sufit liczymy w DOLARACH, nie w procentach, bo tylko tak da się go porównać
    z progiem fazy: `rules.profit_target_equity` też jest kwotą, a `Float` nie
    trzyma 9,97 dokładnie i porównanie procentów rozjeżdżałoby się na ostatnim
    miejscu po przecinku.

    Dodatni cel zawsze jest sufitem (od niego liczy się, czy konto zda fazę).
    Ujemny jest sufitem tylko wtedy, gdy konto stoi PONIŻEJ niego. Gdy saldo
    stoi NAD celem — dowolnego znaku — bot do niego schodzi (`descent_floor`).
    """
    cel = target_equity(acc)
    if cel is None:
        return None
    if acc.bot_target_pct > 0:
        return cel
    return cel if float(acc.balance or acc.initial_balance or 0.0) < cel else None


def descent_floor(acc: Account) -> float | None:
    """Cel, do którego bot SCHODZI, bo saldo stoi nad nim. None = nie schodzi.

    Cel jest punktem docelowym w obie strony: konto na +6% z nowym celem +3%
    albo −2% osuwa się do niego tak, jak traderowi idzie gorszy okres, zamiast
    stać bezczynnie nad sufitem (dawniej „cap overshot" = koniec handlu).
    """
    cel = target_equity(acc)
    if cel is None:
        return None
    return cel if float(acc.balance or acc.initial_balance or 0.0) > cel + MIN_FILL else None


def doom_floor(acc: Account) -> float:
    """Podłoga, w którą ma trafić zjazd — TĄ SAMĄ formułą co silnik reguł.

    `display_metrics` nie mutuje stanu konta i liczy obie podłogi dokładnie tak,
    jak zrobi to potem `rules.evaluate`, więc bot celuje w ten sam próg, na
    którym breach naprawdę padnie. Przepisana formuła rozjechałaby się przy
    pierwszej zmianie reguł.
    """
    m = rules.display_metrics(
        rules.config_from_account(acc),
        balance=float(acc.balance or 0.0), equity=float(acc.equity or 0.0),
        peak_equity=float(acc.peak_equity or 0.0),
        day_start_equity=float(acc.day_start_equity or acc.balance or 0.0),
        trading_days=int(acc.trading_days_count or 0))
    return m["daily_floor"] if _doom_daily(acc) else m["overall_floor"]


def _doom_daily(acc: Account) -> bool:
    return (getattr(acc, "bot_doom_limit", None) or "overall") == "daily"


def _frakcja_dnia_do_konca(now: datetime) -> float:
    """Ile doby serwera jeszcze zostało (0–1). Godzin sesji nie ma (patrz
    `_should_open` pkt 4), więc doba kalendarzowa jest właściwą miarą."""
    srv = _server_now(now)
    minelo = srv.hour * 3600 + srv.minute * 60 + srv.second
    return (DZIEN_SEK - minelo) / DZIEN_SEK


def _doom_days_left(acc: Account, now: datetime) -> float:
    """Ile dni zostało do końca zjazdu. Minimum doba: cała reszta dystansu
    wrzucona w kilka godzin dałaby jeden gigantyczny dzień zamiast osuwania."""
    if not getattr(acc, "bot_doom_deadline", None):
        return 1.0
    zostalo = (_naive(acc.bot_doom_deadline) - _naive(now)).total_seconds() / DZIEN_SEK
    return max(1.0, zostalo)


def _target_days_left(acc: Account, now: datetime) -> float:
    """Lustro `_doom_days_left` dla jazdy w górę: dni kalendarzowe do
    `bot_target_deadline`. Weekend bez handlu sam zagęszcza kolejne dni —
    dystans stoi, dni topnieją, porcja rośnie."""
    if not getattr(acc, "bot_target_deadline", None):
        return 1.0
    zostalo = (_naive(acc.bot_target_deadline) - _naive(now)).total_seconds() / DZIEN_SEK
    return max(1.0, zostalo)


def _doom_day_target(acc: Account, balance: float, now: datetime) -> float:
    """Ujemny cel na dziś: porcja dystansu do podłogi, z rozrzutem.

    `bot_doom_deadline` rozkłada zjazd tylko przy limicie CAŁKOWITYM — przy
    dziennym jest bez znaczenia (patrz niżej).
    """
    # Dystans liczymy od SALDA NA START DNIA, nie od bieżącego. Cel dnia jest
    # wszędzie porównywany ze zrealizowanym P&L dnia (`_today_realized`), który
    # też liczy się od tego punktu — cel liczony od bieżącego salda kurczyłby
    # się z każdą stratą i bramka „dzień zrobiony" w `_should_open` zamykała
    # sesję daleko nad podłogą.
    #
    # +MIN_FILL, bo ostatni krok ma PRZEBIĆ podłogę, nie stanąć na niej —
    # `_close_trade` zaokrągla cenę do ticka i zjada centy, a `rules` porównuje
    # equity z podłogą co do grosza.
    # Ten sam warunek świeżości co w `_today_realized`: na pierwszym ticku
    # nowego dnia baseline jeszcze wisi na wczoraj.
    if acc.day_key == _day_key(now) and acc.day_start_balance:
        start_dnia = float(acc.day_start_balance)
    else:
        start_dnia = balance
    dystans = max(0.0, start_dnia - doom_floor(acc)) + MIN_FILL
    rng = random.Random(f"{acc.bot_seed}:doom:{_day_key(now)}")

    if _doom_daily(acc):
        # Limit DZIENNY zeruje się o północy, więc rozkładanie go na dni nie ma
        # sensu — a wręcz jest niewykonalne: podłoga dnia to `start dnia − 5%`,
        # podłoga całkowita stoi na −10%, więc gdy tylko konto zjedzie poniżej
        # −5%, w dzienną już nie da się trafić przed całkowitą. Zjazd na limit
        # dnia jest z definicji jedną złą sesją. Mnożnik ponad 1.0, bo stanięcie
        # tuż nad podłogą to konto, które nie poległo, a przestało handlować.
        return -dystans * rng.uniform(1.05, 1.25)

    porcja = dystans / _doom_days_left(acc, now) * rng.uniform(0.85, 1.20)
    limit_dnia = (acc.max_daily_loss_pct or 0.0) / 100.0 * (acc.initial_balance or 0.0)
    if limit_dnia > 0:
        porcja = min(porcja, limit_dnia * DOOM_DAILY_SAFE)
    return -porcja


def set_target(session, acc: Account, target_pct: float,
               target_days: float | None = None) -> dict:
    """Zmienia docelowy zysk DZIAŁAJĄCEGO bota. Zwraca nową wartość i sufit.

    Po osiągnięciu celu bot przestaje otwierać pozycje, ale zostaje włączony —
    bez tej funkcji jedynym wyjściem było zatrzymanie go (co resynchronizuje
    saldo do feedu i robi uskok na krzywej) albo pauza, która niczego nie zmienia.
    Podniesienie celu puszcza bota dalej z tego samego miejsca, bez uskoku.

    OBNIŻENIE celu przy otwartej pozycji, której plan przebija nowy sufit, domyka
    ją po BIEŻĄCYM floatingu — tą samą mechaniką co `stop()`: equity sprzed
    zamknięcia staje się saldem po nim, więc krzywa nie dostaje skoku, a
    w historii wygląda to jak ręczne zamknięcie. Samego `plan_pnl` żywej
    transakcji nie ruszamy: `_floating_pnl` skaluje nim szum, więc każda zmiana
    w locie dałaby mikro-skok na wykresie.

    0 znosi limit — bot handluje bez górnej granicy zysku.

    `cap_overshot` mówi, że saldo JUŻ jest ponad nowym sufitem. Cofnąć się nie
    da (saldo tylko rośnie albo spada wynikiem transakcji), więc panel musi to
    powiedzieć wprost zamiast obiecywać wynik, którego nie dowiezie.
    """
    acc.bot_target_pct = round(float(target_pct or 0.0), 2)
    # Termin dojścia do sufitu: dodatni → ustaw, 0 → zdejmij zegar (wolne
    # tempo persony), pominięty → zostaw stary (dzienna porcja i tak liczy się
    # od nowego dystansu), cel zdjęty → zegar też znika.
    if not acc.bot_target_pct:
        acc.bot_target_deadline = None
    elif target_days is not None:
        acc.bot_target_deadline = (
            None if float(target_days) <= 0 else
            datetime.now(timezone.utc) + timedelta(days=max(0.5, float(target_days))))
    cap = cap_equity(acc)
    now = datetime.now(timezone.utc)
    balance = float(acc.balance if acc.balance is not None else acc.initial_balance or 0.0)

    if cap is not None:
        open_tr = _open_trade(session, acc)
        if _plan_w_toku(open_tr) and balance + (open_tr.plan_pnl or 0.0) > cap:
            # Plan na żywych cenach jest niewidoczny i bez floatingu — przycinamy go
            # do nowego sufitu (albo zdejmujemy, gdy nie ma już miejsca na zysk).
            reszta = round(max(0.0, cap - balance), 2)
            if reszta > MIN_FILL:
                open_tr.plan_pnl = reszta
            else:
                session.delete(open_tr)
            open_tr = None
        if open_tr is not None and balance + (open_tr.plan_pnl or 0.0) > cap:
            _close_trade(open_tr, _floating_pnl(open_tr, now, swing_for(acc)), now)
            balance = round(balance + open_tr.pnl, 2)
            acc.balance = balance
            acc.equity = balance
            acc.open_pnl = 0.0

    session.commit()
    return {"target_pct": acc.bot_target_pct, "cap_equity": cap,
            "cap_overshot": cap is not None and balance > cap,
            "target_deadline": (acc.bot_target_deadline.isoformat()
                                if acc.bot_target_deadline else None)}


def _wolne_loty(session, acc: Account) -> float:
    """Ile lotow zostalo z limitu konta po pozycjach z terminala PTF (limit jest wspolny)."""
    terminal = (session.query(Trade.lots)
                .filter(Trade.account_id == acc.id, Trade.status == "open", Trade.source == "terminal")
                .all())
    return float(acc.max_lots or 0.0) - sum(float(x or 0.0) for (x,) in terminal)


def _open_trade(session, acc: Account) -> Trade | None:
    # Tylko pozycje bota: te z terminala PTF prowadzi terminal.py.
    return (session.query(Trade)
            .filter(Trade.account_id == acc.id, Trade.status == "open", Trade.source == "bot")
            .order_by(Trade.id.desc()).first())


# --------------------------------------------------------------------------- #
#  Rdzen — jeden tick pollera                                                  #
# --------------------------------------------------------------------------- #
def tick(session, acc: Account, now: datetime | None = None) -> MarketSnapshot:
    """Prowadzi/otwiera/zamyka pozycje i oddaje snapshot w formacie feedu."""
    now = now or datetime.now(timezone.utc)
    p = persona_for(acc)
    balance = float(acc.balance or acc.initial_balance)
    open_tr = _open_trade(session, acc)

    if open_tr is not None and open_tr.venue == OGON:
        if _prowadz_ogon(open_tr, now):
            balance = round(balance + open_tr.pnl, 2)
            session.flush()
            open_tr = None
    elif _plan_w_toku(open_tr) and _ogon_mozliwy(session, acc, open_tr, now):
        _otworz_ogon(session, acc, open_tr, now)
    elif open_tr is not None:
        if _plan_w_toku(open_tr) and open_tr.plan_close_at is not None and _naive(now) >= _naive(open_tr.plan_close_at):
            # Żywe ceny: transakcja powstaje dopiero teraz — wejście i wyjście
            # z prawdziwego wykresu, wynik z planu. Bez danych/ruchu plan czeka.
            if _zamknij_na_wykresie(session, acc, open_tr, open_tr.plan_pnl, now):
                balance = round(balance + open_tr.pnl, 2)
                session.flush()
                open_tr = None
        elif open_tr.plan_close_at is not None and _naive(now) >= _naive(open_tr.plan_close_at):
            # Balans dopisujemy z `tr.pnl` PO zamknieciu, bo tam siedzi kwota
            # przeliczona z zaokraglonej ceny — inaczej tabela nie zgadzalaby sie
            # o kilka groszy z krzywa balansu.
            _close_trade(open_tr, open_tr.plan_pnl, now)
            balance = round(balance + open_tr.pnl, 2)
            # Sesja ma autoflush=False, a `_should_open` pyta BAZE o ostatnia
            # zamknieta transakcje. Bez tego flusha zamkniecie sprzed chwili jest
            # dla niej niewidoczne, odstep liczy sie od poprzedniej pozycji i co
            # druga otwiera sie natychmiast — dzien wychodzil o polowe gestszy,
            # niz mowi tempo.
            session.flush()
            open_tr = None
        else:
            floating = _floating_pnl(open_tr, now, swing_for(acc))
            open_tr.pnl = round(floating, 2)

    if open_tr is None and _should_open(session, acc, p, balance, now):
        open_tr = _open_new(session, acc, p, balance, now)

    floating = round(_floating_pnl(open_tr, now, swing_for(acc)), 2) if open_tr is not None else 0.0
    # Plan na żywych cenach nie wchodzi do wolumenu reguł: trader go nie widzi, więc
    # nie może przez niego wpaść w limit lotów. Dzień handlowy liczy się normalnie.
    # Końcówkę (wolumen i floating) liczy księga terminala.
    lots = open_tr.lots if open_tr is not None and not _plan_w_toku(open_tr) and open_tr.venue != OGON else 0.0
    return MarketSnapshot(
        balance=round(balance, 2),
        equity=round(balance + floating, 2),
        open_pnl=floating,
        has_open_position=open_tr is not None,
        volume_lots=lots,
        volume_known=True,
    )


def _floating_pnl(tr: Trade, now: datetime, swing: float = SWING_DOMYSLNY) -> float:
    """P&L otwartej pozycji: gladkie dojscie do zaplanowanego wyniku plus szum,
    ktory wygasa do zera na zamknieciu (krzywa nie ma skoku przy realizacji).
    Plan na żywych cenach nie ma floatingu: klient nie widzi pozycji, więc
    equity = saldo, a wynik wchodzi w całości przy zamknięciu."""
    if _plan_w_toku(tr) or tr.venue == OGON:
        return 0.0
    if tr.plan_close_at is None:
        return tr.pnl or 0.0
    span = (_naive(tr.plan_close_at) - _naive(tr.opened_at)).total_seconds()
    if span <= 0:
        return tr.plan_pnl
    t = min(1.0, max(0.0, (_naive(now) - _naive(tr.opened_at)).total_seconds() / span))
    smooth = t * t * (3 - 2 * t)
    ph = (tr.id or 1) * 0.618
    wobble = abs(tr.plan_pnl) * swing * (1 - t) * (
        0.6 * math.sin(9.7 * t + ph) + 0.4 * math.sin(21.3 * t + 2 * ph))
    return tr.plan_pnl * smooth + wobble


def _close_trade(tr: Trade, pnl: float, now: datetime) -> None:
    inst = INSTRUMENTS.get(tr.symbol)
    pv = _point_value(inst, tr.open_price) if inst else 1.0
    sign = 1 if tr.side == "buy" else -1
    move = pnl / (tr.lots * pv) if tr.lots and pv else 0.0
    step = inst.tick if inst else 0.01
    # Ruch OBCINAMY do pelnych tickow, nigdy nie zaokraglajac w gore. Cena
    # zamkniecia jest zrodlem prawdy dla P&L, wiec zaokraglenie do NAJBLIZSZEGO
    # ticka potrafilo dolozyc kilka centow ponad plan — a pod sufitem zysku te
    # centy przepychaly saldo ponad prog fazy i konto zdawalo przez przypadek.
    ticki = math.floor(abs(move) / step + 1e-9)
    tr.close_price = _round_to(tr.open_price + sign * math.copysign(ticki * step, move), step)
    # P&L liczymy z ZAOKRAGLONEJ ceny, zeby tabela zgadzala sie co do centa.
    tr.pnl = round(sign * (tr.close_price - tr.open_price) * tr.lots * pv, 2)
    tr.closed_at = now
    tr.status = "closed"


def _today_realized(session, acc: Account, now: datetime) -> float:
    """Zysk zrealizowany dzisiaj. Liczony z balansu (darmowe), z zabezpieczeniem
    na pierwszy tick, gdy silnik regul nie ustawil jeszcze baseline'u dnia."""
    if not acc.day_start_balance or acc.day_key != _day_key(now):
        return 0.0
    return float(acc.balance or 0.0) - float(acc.day_start_balance)


def _day_target(acc: Account, p: Persona, balance: float, now: datetime) -> float:
    """Cel na dzisiaj. Czasem ujemny — pro trader tez ma stratne dni, a krzywa
    bez ani jednego minusa wyglada jak wyklejona."""
    if is_doom(acc):
        return _doom_day_target(acc, balance, now)
    rng = random.Random(f"{acc.bot_seed}:{_day_key(now)}")
    podloga = descent_floor(acc)
    if podloga is not None:
        # Ujemny cel: spokojna porcja w dół, liczona od startu dnia (jak w
        # doomie — `_today_realized` liczy się od tego samego punktu). Z terminem
        # porcja wynika z dystansu i dni, bez niego — umiarkowane tempo persony.
        if acc.day_key == _day_key(now) and acc.day_start_balance:
            start_dnia = float(acc.day_start_balance)
        else:
            start_dnia = balance
        dystans = max(0.0, start_dnia - podloga)
        if getattr(acc, "bot_target_deadline", None):
            porcja = dystans / _target_days_left(acc, now) * rng.uniform(0.85, 1.20)
            porcja = min(porcja, balance * TARGET_DAILY_MAX / 100.0)
        else:
            if dystans > balance * 0.3 / 100.0 and rng.random() < DESCENT_GREEN_ODDS:
                return balance * rng.uniform(*DESCENT_GREEN_PCT) / 100.0
            porcja = balance * rng.uniform(*DESCENT_DAILY_PCT) / 100.0
        return -min(porcja, dystans)
    cap = cap_equity(acc)
    if cap is not None and getattr(acc, "bot_target_deadline", None):
        # Jazda na termin: porcja dystansu do sufitu, jak w doomie tylko w górę.
        # Czerwone dni zostają dla wiarygodności, ale nie gdy zegar goni —
        # codzienny przelicznik i tak odrobi każdy zjazd następnego dnia.
        days_left = _target_days_left(acc, now)
        if days_left > 2.0 and rng.random() < p.red_day_odds:
            return -balance * rng.uniform(0.10, 0.45) / 100.0
        # Ten sam warunek świeżości co w doomie: cel dnia musi liczyć się od
        # punktu, od którego liczy się `_today_realized`.
        if acc.day_key == _day_key(now) and acc.day_start_balance:
            start_dnia = float(acc.day_start_balance)
        else:
            start_dnia = balance
        # BEZ +MIN_FILL: sufit ma być trafiony co do grosza, nie przebity —
        # przycięcie w `_open_new` i tak ląduje dokładnie na capie.
        dystans = max(0.0, cap - start_dnia)
        porcja = dystans / days_left * rng.uniform(0.85, 1.20)
        return min(porcja, balance * TARGET_DAILY_MAX / 100.0)
    if rng.random() < p.red_day_odds:
        return -balance * rng.uniform(0.10, 0.45) / 100.0
    return balance * p.daily_target_pct / 100.0


def _should_open(session, acc: Account, p: Persona, balance: float, now: datetime) -> bool:
    # 0) pauza — bez nowych wejsc. Otwarta pozycja dochodzi do konca normalnie,
    #    tak jak przy wylaczeniu EA: nie porzuca sie transakcji w polowie.
    if getattr(acc, "bot_paused", False):
        return False
    # 0b) limit lotow konta jest wspolny z terminalem PTF: gdy trader sam go
    #     wykorzystal, bot nie dokłada wejscia ponad limit.
    if acc.max_lots and acc.max_lots > 0 and _wolne_loty(session, acc) < MIN_LOT:
        return False

    # 1) osiagniety docelowy zysk konta -> bot przestaje handlowac. Test jest
    #    KWOTOWY i z marginesem `MIN_FILL`: resztka rzedu centow nie przezyje
    #    zaokraglenia ceny do ticka i wygenerowalaby transakcje z `pnl = 0.00`,
    #    ktora nie rusza salda, wiec bot otwieralby ja w nieskonczonosc.
    #    Saldo NAD celem (nowy, niższy cel albo cel ujemny) = zejście, więc
    #    sufit nie zatrzymuje; zatrzymuje dopiero dojście do celu z góry.
    podloga = descent_floor(acc)
    cap = cap_equity(acc)
    if podloga is None and cap is not None and balance >= cap - MIN_FILL:
        return False
    cel = target_equity(acc)
    if cel is not None and abs(balance - cel) <= MIN_FILL:
        return False

    # 2) dzienny cel zrobiony (w obie strony) -> koniec sesji
    target = _day_target(acc, p, balance, now)
    realized = _today_realized(session, acc, now)
    if (target >= 0 and realized >= target) or (target < 0 and realized <= target):
        return False

    # 3) odstep po ostatniej transakcji
    last = (session.query(Trade)
            .filter(Trade.account_id == acc.id, Trade.status == "closed", Trade.source == "bot")
            .order_by(Trade.id.desc()).first())
    if last is not None and last.closed_at is not None:
        # Przerwa to reszta cyklu po odjeciu czasu, ktory pozycja FAKTYCZNIE
        # przesiedziala w rynku. Dzieki temu dluzsze trzymanie skraca postoj,
        # a dzienna liczba wejsc trzyma sie zadanej niezaleznie od tego, jak
        # potoczyla sie poprzednia transakcja.
        trwanie = max(0.0, (_naive(last.closed_at) - _naive(last.opened_at)).total_seconds())
        rng = random.Random((last.id or 0) * 31 + 7)
        przerwa = max(60.0, _cykl_sek(p) - trwanie) * rng.uniform(0.75, 1.25)
        if (_naive(now) - _naive(last.closed_at)).total_seconds() < przerwa:
            return False

    # 4) rynek zamkniety -> ZERO wejsc, niezaleznie od tempa. To kalendarz gieldy,
    #    a nie styl gry: w weekend broker takiego zlecenia by nie przyjal. Konto
    #    z dodatkiem Weekend Trading handluje dalej, ale samym krypto (_tradable).
    if market_closed_for(acc, now):
        return False
    # 4b) przed weekendem: nic, co trzeba by zamknac szybciej, niz trzyma ten styl
    if not _koszyk(acc, p, now)[0]:
        return False

    # Godzin sesji NIE ma celowo: forex, zloto i indeksy chodza w dzien roboczy
    # praktycznie na okraglo, wiec wejscie o 04:00 jest tak samo prawdziwe jak
    # o 14:00. Jedyna przerwa, ktora naprawde istnieje, to weekend (punkt 4).
    return True


def _open_new(session, acc: Account, p: Persona, balance: float, now: datetime) -> Trade:
    """Wolumen wynika z ryzyka i dystansu stopa; wynik z win-rate persony."""
    n = session.query(Trade).filter(Trade.account_id == acc.id).count()
    rng = random.Random(f"{acc.bot_seed}:{n}")

    weekend = is_weekend(now)
    symbols, weights = _koszyk(acc, p, now)
    if not symbols:                      # wywolanie poza `_should_open` (testy, dogrywka)
        symbols, weights = _tradable(p, weekend)
    symbol = rng.choices(symbols, weights=weights, k=1)[0]
    # Bez tego wagi potrafia wygenerowac cztery wejscia z rzedu w ten sam symbol,
    # a mial byc widoczny KOSZYK instrumentow. Jedno przelosowanie wystarczy.
    if len(symbols) > 1:
        prev = (session.query(Trade.symbol)
                .filter(Trade.account_id == acc.id)
                .order_by(Trade.id.desc()).limit(1).scalar())
        if prev == symbol:
            symbol = rng.choices(symbols, weights=weights, k=1)[0]
    inst = INSTRUMENTS[symbol]
    side = "buy" if rng.random() < 0.5 else "sell"
    sign = 1 if side == "buy" else -1

    open_price = _round_to(inst.price * (1 + rng.gauss(0, 0.004)), inst.tick)
    pv = _point_value(inst, open_price)

    target = _day_target(acc, p, balance, now)
    doom = is_doom(acc)
    podloga = descent_floor(acc)
    zejscie = podloga is not None and target < 0

    if zejscie:
        # Jak w doomie: stawka z porcji dnia rozłożonej na wejścia, które w tym
        # dniu jeszcze zostały — ale ze zwykłym sufitem ryzyka persony, bo konto
        # ma się osuwać spokojnie, nie posypać.
        zrealizowane = _today_realized(session, acc, now)
        zostalo_wejsc = max(1.0, p.trades_per_day * _frakcja_dnia_do_konca(now))
        risk_usd = min(abs(min(0.0, target - zrealizowane)) / zostalo_wejsc * 2.2,
                       balance * p.risk_pct / 100.0)
    elif doom:
        # Sizing idzie z DZIENNEJ PORCJI STRATY, nie z celu persony (ten jest o
        # rzad wielkosci mniejszy) i bez sufitu `risk_pct` — konto ma sie
        # posypac, a nie ostroznie zarzadzac ryzykiem. Limit lotow nizej i tak
        # zostaje, bo jego zlamanie to osobny, zdradzajacy breach.
        #
        # Dzielimy przez wejscia, ktore w tym dniu JESZCZE ZOSTALY, nie przez
        # caly dzienny przydzial: zjazd zlecony po poludniu ma mniej okazji,
        # a wygrane po drodze odrabiaja czesc dystansu — bez tej korekty dzien
        # konczyl sie w polowie drogi do podlogi. Rosnaca pod wieczor pozycja
        # to zreszta dokladnie obraz tradera, ktory goni strate.
        zrealizowane = _today_realized(session, acc, now)
        zostalo_wejsc = max(1.0, p.trades_per_day * _frakcja_dnia_do_konca(now))
        risk_usd = abs(min(0.0, target - zrealizowane)) / zostalo_wejsc
    else:
        # Wielkosc pozycji wynika z dziennego celu rozlozonego na planowana liczbe
        # wejsc — inaczej dwie wygrane realizowalyby caly dzien i historia bylaby
        # pusta. `risk_pct` zostaje juz tylko jako sufit bezpieczenstwa.
        #
        # Przy jezdzie na termin cel dnia bywa kilkukrotnie wiekszy od stawki
        # persony — sizing musi isc za NIM, inaczej dzien nigdy sie nie domyka
        # i deadline przejezdza. Czerwony dzien (target<0) wraca do persony.
        day_goal = target if target > 0 else balance * p.daily_target_pct / 100.0
        edge = max(0.15, p.win_rate * p.avg_r - (1 - p.win_rate) * 0.8)
        risk_usd = min(day_goal / (p.trades_per_day * edge), balance * p.risk_pct / 100.0)
    lots = max(MIN_LOT, round(risk_usd / (inst.stop_move * pv), 2))
    if acc.max_lots and acc.max_lots > 0:
        lots = min(lots, max(MIN_LOT, math.floor(_wolne_loty(session, acc) * 100) / 100))

    if zejscie:
        # Lekko ujemna wartość oczekiwana: wygrane trochę rzadsze i mniejsze niż
        # zwykle, straty zwyczajne. Krzywa schodzi, ale wygląda jak słabszy
        # tydzień tradera, a nie jak konto, które się sypie.
        win = rng.random() < min(DESCENT_WIN_MAX, p.win_rate * DESCENT_WIN_SCALE)
        r = rng.uniform(0.4, 0.9) if win else -rng.uniform(0.8, 1.6)
    elif doom:
        # Male zyski, duze straty — dokladnie tak wyglada konto tradera, ktory
        # sie posypal. Samo obnizenie win rate nie wystarcza: przy `avg_r`
        # persony jedna wygrana odrabiala trzy straty i krzywa stalaby w miejscu.
        win = rng.random() < p.win_rate * DOOM_WIN_SCALE
        r = rng.uniform(0.25, 0.60) if win else -rng.uniform(1.2, 2.4)
    else:
        win = rng.random() < p.win_rate
        r = p.avg_r * rng.uniform(0.7, 1.35) if win else -rng.uniform(0.55, 1.0)
    plan_pnl = lots * inst.stop_move * pv * r

    # Przyciecie do dziennego celu: bot nie „przestrzeliwuje" planu na dzien,
    # dzieki czemu krzywa rosnie rownomiernie zamiast skakac. Symetrycznie
    # w dol, bo w trybie zjazdu cel dnia jest ujemny i tak samo wiazacy.
    realized = _today_realized(session, acc, now)
    if target > 0 and plan_pnl > 0:
        plan_pnl = min(plan_pnl, max(target - realized, target * 0.15))
    elif target < 0 and plan_pnl < 0:
        plan_pnl = max(plan_pnl, min(target - realized, target * 0.15))

    # Twardy sufit konta — PO przycieciu do celu dnia, bo to on jest wiazacy.
    # Cel dnia pilnuje tylko rytmu krzywej; sufit decyduje o tym, czy konto
    # zda faze, wiec ostatnie wejscie musi zatrzymac sie DOKLADNIE na nim.
    cap = cap_equity(acc)
    if cap is not None and podloga is None and plan_pnl > 0:
        plan_pnl = min(plan_pnl, max(0.0, cap - balance))
    # I lustrzanie dla ujemnego celu: ostatnia strata ląduje DOKŁADNIE na nim.
    if podloga is not None and plan_pnl < 0:
        plan_pnl = max(plan_pnl, min(0.0, podloga - balance))

    # Ostatnie wejscie pod sufitem bywa male, a `_close_trade` zaokragla cene
    # zamkniecia do ticka instrumentu. Przy duzym wolumenie jeden tick jest wart
    # wiecej niz cala planowana kwota: cena nie drgnie, `pnl` wychodzi 0.00,
    # saldo stoi i bot probuje w kolko. Schodzimy wiec z WOLUMENU, zeby ruch
    # mial co najmniej kilka tickow — mala pozycja na domkniecie planu jest
    # zreszta dokladnie tym, co zrobilby trader.
    maks_lot = abs(plan_pnl) / (3 * inst.tick * pv)
    if maks_lot < lots:
        lots = max(MIN_LOT, math.floor(maks_lot * 100) / 100)

    hold = _wybierz_trzymanie(p, rng)
    close_at = now + timedelta(seconds=hold)
    zostalo = _do_zamkniecia_tygodnia(acc, symbol, now)
    if not weekend and zostalo is not None and hold > zostalo:
        # Wejscie z piatkowego wieczoru nie moze miec daty zamkniecia „w sobote" —
        # poza krypto (i bez dodatku Weekend Trading) rynku wtedy nie ma.
        close_at = _week_close(now)

    tr = Trade(
        account_id=acc.id, symbol=symbol, side=side, lots=lots,
        open_price=open_price, pnl=0.0, opened_at=now, status="open", source="bot",
        plan_pnl=round(plan_pnl, 2),
        plan_close_at=close_at,
        # Żywe ceny: to dopiero plan (strona i ceny ustalą się przy zamknięciu, z wykresu).
        venue=PLAN if (bot_ceny.wlaczone() and bot_ceny.rynek(symbol)) else None,
    )
    session.add(tr)
    session.flush()   # nadaje tr.id — potrzebne fazie szumu floatingu
    return tr
