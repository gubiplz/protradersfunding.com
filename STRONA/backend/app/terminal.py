"""Terminal PTF — zlecenia i pozycje z zakładki Trade.

To jest księga konta challenge'u: pozycja otwarta tutaj trafia do tej samej
tabeli `trades` co historia z dashboardu, a zysk i strata zmieniają to samo
saldo, które liczą reguły (daily loss, max drawdown, target). Do terminala
loguje się wyłącznie kontem PTF (ta sama sesja co portal) — danymi MT5 nie.

Rozliczenie idzie po cenach Hyperliquid (patrz `markets.py`):
  - zlecenie rynkowe przechodzi przez księgę zleceń (VWAP), z limitem
    poślizgu i opłatą od wartości;
  - marża jak w MT5: dźwignia jest z góry ustalona dla rynku (trader jej nie
    wybiera), marża jest wspólna dla całego konta, a gdy equity spadnie do
    połowy użytej marży, pozycje zamyka stop-out (bez ceny likwidacji per pozycja);
  - limit, stop, TP i SL rozstrzyga `sync()`: przegląda świece 1m
    od ostatniego przeglądu, więc nic nie ucieka, gdy nikt nie patrzy;
  - konto z hedgingiem, jak w MT5: każde zlecenie otwiera osobną pozycję
    (long i short na jednym rynku stoją obok siebie); zamyka je Close albo
    zlecenie reduce-only (przeciwne pozycje od najstarszej).

Weekend: rynki inne niż krypto stoją (sobota–niedziela czasu serwera), więc
nie przyjmujemy na nie zleceń, nie wyzwalamy TP/SL i wyceniamy je po cenie
z zamknięcia tygodnia. Krypto w weekend tylko z dodatkiem Weekend Trading
(ta sama zasada co u Trade BOT-a).
"""
from __future__ import annotations

import asyncio
import copy
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.orm.exc import StaleDataError

from . import auth, catalog, markets, rules, tradebot
from .config import get_settings
from .db import SessionLocal
from .feed import MarketSnapshot
from .markets import Market
from .models import Account, AppSetting, PoolAccount, TerminalCandle, TerminalLogin, TerminalOrder, Trade, Trader

settings = get_settings()

FEE_PER_LOT_USD = 9         # $9 / lot / side (standardowy lot FX ≈ $100k)
FEE_PCT = 0.00009           # 0,009% wartości przy otwarciu i przy zamknięciu (= $9/lot)
MAX_SLIPPAGE = 0.01         # domyślny limit poślizgu (1%)
STOP_OUT = 0.5              # stop-out: equity ≤ 50% użytej marży (poziom jak u brokerów MT5)
CANDLE_GAP_S = 50           # dłuższa przerwa od przeglądu = przegląd świecami 1m
MAX_WINDOW_MS = 4800 * 60_000   # Hyperliquid oddaje do 5000 świec
EVAL_EVERY_S = 30           # reguły ze snapshotem equity najwyżej co tyle (poza akcjami)
EPS = 1e-9
TRADABLE = ("active", "funded")

router = APIRouter(prefix="/api/terminal")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ms(dt: datetime | None) -> int:
    if dt is None:
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def _dzien_serwera(ms: int) -> str:
    """Doba serwera MT5 dla chwili `ms` — ta sama co `poller.server_day_key`."""
    return (_dt(ms) + timedelta(hours=settings.server_utc_offset_hours)).strftime("%Y-%m-%d")


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


# --------------------------------------------------------------------------- #
#  Godziny rynku                                                               #
# --------------------------------------------------------------------------- #
def market_closed(m: Market, acc: Account, now: datetime | None = None) -> str | None:
    """Powód, dla którego TERAZ nie da się otworzyć pozycji, albo None."""
    if not tradebot.is_weekend(now):
        return None
    if m.cls != "crypto":
        return "Market closed for the weekend. It reopens Monday 00:00 server time."
    if not bool(getattr(acc, "weekend_trading", False)):
        return "Weekend trading needs the Weekend Trading add-on on this account."
    return None


def _swiece_1m(coin: str, start_ms: int, end_ms: int) -> list[dict]:
    """Świece 1m [start, end] takie, jak rysuje je wykres terminala: Hyperliquid, a na rynkach
    z feedem brokera (FX, metale, JP225) świece z `terminal_candles` na ich miejscu, gdzie są
    (sampledOver w terminal-feed.js). Po nich idą SL/TP, zlecenia i cena weekendowa — inaczej
    knot z cienkiej książki Hyperliquida zamykał stop, którego na wykresie nie było."""
    sw = {c["t"]: c for c in markets.candles_1m(coin, start_ms, end_ms)}
    if coin in markets.PROBKOWANE:
        from . import bot_ceny
        try:
            nasze = bot_ceny._zapisane(coin, "1m", start_ms, end_ms)
        except Exception as e:  # pragma: no cover - baza
            print(f"[terminal] zapisane świece {coin}: {e}", flush=True)
            nasze = {}
        sw.update({t: k for t, k in nasze.items() if start_ms <= t <= end_ms})
    return [sw[t] for t in sorted(sw)]


_ZAMROZONE: dict[tuple[str, int], float] = {}
_ZAMROZONE_BLAD: dict[tuple[str, int], float] = {}   # klucz → kiedy (monotonic) ostatnio się nie udało


def _cena_weekendowa(coin: str, now: datetime) -> float | None:
    """Cena z zamknięcia tygodnia — po niej wyceniamy rynki inne niż krypto
    w weekend (Hyperliquid notuje je 24/7, prawdziwy rynek stoi)."""
    koniec = _ms(tradebot._week_close(now))
    if koniec > _ms(now):          # zamknięcie tygodnia jeszcze przed nami
        koniec -= 7 * 86_400_000
    klucz = (coin, koniec)
    if klucz not in _ZAMROZONE:
        # Nieudane pobranie pamiętamy przez minutę: przegląd pyta o tę cenę
        # w każdej minucie okna, a bez tego awaria to tysiące zapytań w jednym requeście.
        if time.monotonic() - _ZAMROZONE_BLAD.get(klucz, -1e9) < 60:
            return None
        try:
            sw = _swiece_1m(coin, koniec - 30 * 60_000, koniec - 1)
        except Exception:
            sw = None
        if not sw:
            _ZAMROZONE_BLAD[klucz] = time.monotonic()
            return None
        _ZAMROZONE[klucz] = sw[-1]["c"]
    return _ZAMROZONE[klucz]


def _zamrozony(m: Market, t_ms: int) -> bool:
    return m.cls != "crypto" and tradebot.is_weekend(_dt(t_ms))


# --------------------------------------------------------------------------- #
#  Wycena i marża                                                              #
# --------------------------------------------------------------------------- #
def stop_out_due(fig: dict) -> bool:
    """Czy konto wpadło w stop-out: equity nie pokrywa już połowy użytej marży."""
    return fig["margin_used"] > 0 and fig["equity"] <= STOP_OUT * fig["margin_used"]


def _open_positions(session, acc: Account) -> list[Trade]:
    return (session.query(Trade)
            .filter(Trade.account_id == acc.id, Trade.status == "open",
                    or_(Trade.source == "terminal", Trade.venue == tradebot.OGON))
            .order_by(Trade.id).all())


def _zamkniete(session, acc: Account):
    """Zamknięte transakcje konta od najnowszej: terminal, Trade BOT (żywe ceny i starsze
    wpisy) — pełny track record, jak w dashboardzie. Plan w toku nigdy nie jest zamknięty,
    więc osobny warunek nie jest potrzebny."""
    return (session.query(Trade)
            .filter(Trade.account_id == acc.id, Trade.status == "closed",
                    or_(Trade.venue.is_(None), Trade.venue != tradebot.PLAN))
            .order_by(Trade.closed_at.desc(), Trade.id.desc()))


def _open_orders(session, acc: Account) -> list[TerminalOrder]:
    return (session.query(TerminalOrder)
            .filter(TerminalOrder.account_id == acc.id, TerminalOrder.status == "open")
            .order_by(TerminalOrder.id).all())


def _inne_otwarte(session, acc: Account) -> tuple[float, float]:
    """(floating, loty) pozycji spoza terminala (Trade BOT): floating siedzi w equity,
    loty w tym samym limicie ekspozycji konta."""
    # Plan Trade BOT-a na żywych cenach (venue='plan') nie jest pozycją — transakcja
    # powstaje przy zamknięciu; jego lotów nie liczymy, klient ich nie widzi.
    rows = (session.query(Trade.pnl, Trade.lots)
            .filter(Trade.account_id == acc.id, Trade.status == "open", Trade.source != "terminal",
                    or_(Trade.venue.is_(None), Trade.venue.notin_(("plan", tradebot.OGON))))
            .all())
    return sum(float(p or 0.0) for p, _ in rows), sum(float(lt or 0.0) for _, lt in rows)


def _inne_otwarte_pnl(session, acc: Account) -> float:
    return _inne_otwarte(session, acc)[0]


def _marks(session, acc: Account, poz: list[Trade], now: datetime) -> dict[str, float]:
    """Cena wyceny per symbol: mid Hyperliquid, w weekend zamrożona dla nie-krypto."""
    if not poz:
        return {}
    syms = {t.symbol for t in poz}
    rynki = [markets.get(s) for s in syms if markets.get(s)]
    try:
        mids = markets.mids({m.hl for m in rynki})
    except Exception:
        mids = {}
    out: dict[str, float] = {}
    for m in rynki:
        px = None
        if _zamrozony(m, _ms(now)):
            px = _cena_weekendowa(m.hl, now)
        if px is None:
            px = mids.get(m.hl)
        if px is not None:
            out[m.sym] = px
    return out


def account_figures(session, acc: Account, poz: list[Trade], marks: dict[str, float]) -> dict:
    floating = 0.0
    margin = 0.0
    lots = 0.0
    for t in poz:
        m = markets.get(t.symbol)
        px = marks.get(t.symbol)
        if m is None:
            continue
        if px is not None:
            t.pnl = round(markets.pnl_usd(m, t.side, t.qty or 0.0, t.open_price, px), 2)
        floating += float(t.pnl or 0.0)
        margin += float(t.margin or 0.0)
        lots += markets.lots(m, t.qty or 0.0)
    inne, inne_loty = _inne_otwarte(session, acc)
    balance = float(acc.balance or acc.initial_balance or 0.0)
    equity = balance + floating + inne
    return {"balance": round(balance, 2), "floating": round(floating, 2), "other_floating": round(inne, 2),
            "equity": round(equity, 2), "margin_used": round(margin, 2),
            "available": round(max(0.0, equity - margin), 2), "open_lots": round(lots, 4),
            "other_lots": round(inne_loty, 4)}


# --------------------------------------------------------------------------- #
#  Wykonanie                                                                   #
# --------------------------------------------------------------------------- #
def _vwap(m: Market, side: str, qty: float, max_slip: float) -> tuple[float, float, float]:
    """Cena wypełnienia z księgi (Hyperliquid albo bid/ask brokera, `markets.book`): (vwap, mid, poślizg)."""
    from . import broker_quotes
    try:
        bids, asks = markets.book(m.hl)
    except broker_quotes.Stale:
        raise HTTPException(503, "Prices for this market are reconnecting. Try again in a few seconds.")
    except Exception:
        raise HTTPException(503, "Price feed unavailable. Try again in a moment.")
    if not bids or not asks:
        raise HTTPException(503, "No price for this market right now.")
    mid = (bids[0][0] + asks[0][0]) / 2
    poziomy = asks if side == "buy" else bids
    zostalo, koszt = qty, 0.0
    for px, sz in poziomy:
        bierz = min(zostalo, sz)
        koszt += bierz * px
        zostalo -= bierz
        if zostalo <= EPS:
            break
    if zostalo > EPS:                       # księga płytsza niż zlecenie: reszta po najgorszym poziomie
        koszt += zostalo * poziomy[-1][0]
    vwap = koszt / qty
    slip = abs(vwap - mid) / mid if mid else 0.0
    if slip > max_slip + 1e-12:
        raise HTTPException(409, f"Price impact {slip * 100:.2f}% is above your max slippage "
                                 f"{max_slip * 100:.2f}%. Lower the size or raise the slippage limit.")
    return vwap, mid, slip


def _close_part(session, acc: Account, pos: Trade, qty: float, px: float, reason: str,
                when: datetime) -> Trade:
    """Zamyka `qty` z pozycji po cenie `px`. Zwraca wiersz z zamkniętą częścią."""
    m = markets.get(pos.symbol)
    qty = min(qty, pos.qty or 0.0)
    brutto = markets.pnl_usd(m, pos.side, qty, pos.open_price, px)
    oplata = markets.notional_usd(m, qty, px) * FEE_PCT
    udzial = qty / pos.qty if pos.qty else 1.0
    acc.balance = round(float(acc.balance or 0.0) + brutto - oplata, 2)
    if udzial >= 1 - 1e-9:
        pos.close_price = px
        pos.closed_at = when
        pos.status = "closed"
        pos.close_reason = reason
        pos.fee = round(float(pos.fee or 0.0) + oplata, 4)
        pos.pnl = round(brutto - pos.fee, 2)
        if pos.venue == tradebot.OGON:
            pos.venue = "hyperliquid"
        session.flush()     # bez autoflush: kolejne zapytania o otwarte pozycje muszą to widzieć
        return pos
    fee_otwarcia = float(pos.fee or 0.0) * udzial
    czesc = Trade(
        account_id=acc.id, symbol=pos.symbol, side=pos.side, lots=markets.lots(m, qty),
        open_price=pos.open_price, close_price=px, opened_at=pos.opened_at, closed_at=when,
        status="closed", source="terminal", venue=pos.venue, qty=qty, leverage=pos.leverage,
        margin=round(float(pos.margin or 0.0) * udzial, 2), tp=pos.tp, sl=pos.sl,
        liq_price=pos.liq_price, fee=round(fee_otwarcia + oplata, 4), slippage=pos.slippage,
        close_reason=reason, pnl=round(brutto - fee_otwarcia - oplata, 2),
    )
    session.add(czesc)
    session.flush()
    pos.qty = (pos.qty or 0.0) - qty
    pos.lots = markets.lots(m, pos.qty)
    pos.margin = round(float(pos.margin or 0.0) * (1 - udzial), 2)
    pos.fee = round(float(pos.fee or 0.0) - fee_otwarcia, 4)
    session.flush()
    return czesc


def _fill(session, acc: Account, m: Market, side: str, qty: float, px: float, lev: float,
          tp: float | None, sl: float | None, reduce_only: bool, when: datetime,
          slip: float = 0.0) -> Trade | None:
    """Wypełnia zlecenie po `px` na koncie z hedgingiem (jak konto hedging w MT5).

    Zwykłe zlecenie zawsze otwiera NOWĄ pozycję z własną ceną wejścia i własnym
    TP/SL — nie dokłada do istniejącej i nie zamyka przeciwnej (long i short na
    tym samym rynku stoją obok siebie). Reduce-only zamyka pozycje w przeciwną
    stronę, od najstarszej. Zwraca pozycję otwartą po wypełnieniu (albo None)."""
    if reduce_only:
        przeciwne = _przeciwne(session, acc, m, side)
        if not przeciwne:
            raise HTTPException(409, "Reduce-only order has no opposite position to close.")
        zostalo, ostatnia = qty, None
        for pos in przeciwne:
            if zostalo <= EPS:
                break
            zamknij = min(zostalo, pos.qty or 0.0)
            _close_part(session, acc, pos, zamknij, px, "reduce" if zamknij < (pos.qty or 0) - EPS else "close", when)
            zostalo -= zamknij
            if pos.status == "open":
                ostatnia = pos
        return ostatnia
    wartosc = markets.notional_usd(m, qty, px)
    oplata = wartosc * FEE_PCT
    acc.balance = round(float(acc.balance or 0.0) - oplata, 2)
    pos = Trade(
        account_id=acc.id, symbol=m.sym, side=side, lots=markets.lots(m, qty),
        open_price=px, pnl=0.0, opened_at=when, status="open", source="terminal",
        venue="hyperliquid", qty=qty, leverage=lev, margin=round(wartosc / lev, 2),
        tp=tp, sl=sl, liq_price=None, fee=round(oplata, 4),
        slippage=round(slip * 100, 4), tpsl_at=when if (tp or sl) else None,
    )
    session.add(pos)
    session.flush()     # sesja bez autoflush: następne wypełnienie musi tę pozycję zobaczyć
    return pos


def _przeciwne(session, acc: Account, m: Market, side: str) -> list[Trade]:
    """Otwarte pozycje terminala na tym rynku w stronę przeciwną do `side`, od najstarszej."""
    return sorted((t for t in _open_positions(session, acc)
                   if t.symbol == m.sym and t.side != side and t.venue != tradebot.OGON),
                  key=lambda t: (t.opened_at, t.id))


def _check_open(session, acc: Account, m: Market, side: str, qty: float, px: float, lev: float) -> None:
    """Czy konto udźwignie nową pozycję: marża i limit lotów. Przy hedgingu każda
    pozycja ma własną marżę i liczy się do limitu — long i short na jednym rynku też."""
    poz = _open_positions(session, acc)
    przyrost = qty
    marks = _marks(session, acc, poz, _now())
    fig = account_figures(session, acc, poz, marks)
    wolne, loty = fig["available"], fig["open_lots"] + fig["other_lots"]   # limit wspólny z Trade BOT-em
    potrzeba = markets.notional_usd(m, przyrost, px) / lev * (1 + FEE_PCT * lev)
    if potrzeba > wolne + 0.01:
        raise HTTPException(409, f"Not enough available margin: this order needs ${potrzeba:,.2f}, "
                                 f"you have ${max(0.0, wolne):,.2f}.")
    limit = float(acc.max_lots or catalog.max_lots_for(acc.initial_balance or 0.0))
    if limit > 0 and loty + markets.lots(m, przyrost) > limit + 1e-9:
        raise HTTPException(409, f"Exposure cap: {limit:g} lots open in total on this account "
                                 f"(you have {loty:.2f}).")


MIN_LOTS = 0.01            # najmniejsze zlecenie i krok wolumenu, jak w MT5


def _wolumen_ok(m: Market, qty: float, pozostaje: float | None = None) -> None:
    """Zlecenie co najmniej 0,01 lota, w krokach co 0,01 lota. `pozostaje` = ile lotów
    zostanie z pozycji po częściowym zamknięciu (też co najmniej 0,01 albo zero)."""
    loty = markets.lots(m, qty)
    if loty < MIN_LOTS - 1e-9:
        raise HTTPException(400, f"Minimum size is {MIN_LOTS:g} lots ({MIN_LOTS * m.contract:g} {m.base}).")
    if abs(loty / MIN_LOTS - round(loty / MIN_LOTS)) > 1e-6:
        raise HTTPException(400, f"Size goes in steps of {MIN_LOTS:g} lots.")
    if pozostaje is not None and 1e-9 < pozostaje < MIN_LOTS - 1e-9:
        raise HTTPException(400, f"At least {MIN_LOTS:g} lots must stay open — close the whole position instead.")


def _tp_sl_ok(side: str, ref: float, tp: float | None, sl: float | None) -> None:
    if tp is not None and tp > 0 and ((side == "buy" and tp <= ref) or (side == "sell" and tp >= ref)):
        raise HTTPException(400, "Take profit must be above the entry for a long and below it for a short.")
    if sl is not None and sl > 0 and ((side == "buy" and sl >= ref) or (side == "sell" and sl <= ref)):
        raise HTTPException(400, "Stop loss must be below the entry for a long and above it for a short.")


# --------------------------------------------------------------------------- #
#  Przegląd: limity, stopy, TP/SL, likwidacje                                  #
# --------------------------------------------------------------------------- #
def _zdarzenia_pozycji(pos: Trade, m: Market, c: dict) -> tuple[float, str] | None:
    """Czy świeca `c` zamyka pozycję — najpierw scenariusz niekorzystny."""
    o, h, low = c["o"], c["h"], c["l"]
    if pos.side == "buy":
        if pos.sl and low <= pos.sl:
            return min(pos.sl, o), "sl"
        if pos.liq_price and low <= pos.liq_price:
            return pos.liq_price, "liquidation"
        if pos.tp and h >= pos.tp:
            return max(pos.tp, o), "tp"
    else:
        if pos.sl and h >= pos.sl:
            return max(pos.sl, o), "sl"
        if pos.liq_price and h >= pos.liq_price:
            return pos.liq_price, "liquidation"
        if pos.tp and low <= pos.tp:
            return min(pos.tp, o), "tp"
    return None


def _podciagnij_sl(pos: Trade, c: dict) -> None:
    """Trailing stop: po sprawdzeniu świecy SL idzie za najlepszą ceną, nigdy wstecz.
    Dopiero po sprawdzeniu, bo w świecy nie wiemy, czy szczyt był przed dołkiem."""
    if not pos.trail:
        return
    if pos.side == "buy":
        nowy = c["h"] - pos.trail
        if not pos.sl or nowy > pos.sl:
            pos.sl = nowy
    else:
        nowy = c["l"] + pos.trail
        if not pos.sl or nowy < pos.sl:
            pos.sl = nowy


def _wyzwolenie_zlecenia(z: TerminalOrder, c: dict, kiedy: datetime | None = None) -> float | None:
    o, h, low = c["o"], c["h"], c["l"]
    kind, cena = z.kind, z.price
    if kind == "stop_limit":
        if z.triggered_at is None:
            # Stop przecięty: zlecenie staje się limitem po `limit_price`. Cena przecięcia
            # (albo luka na otwarciu) mieści się w limicie = wypełnienie od razu; inaczej
            # limit czeka na kolejne świece (w tej nie wiemy, co było po przecięciu).
            if z.side == "buy" and h >= z.price:
                px = max(z.price, o)
            elif z.side == "sell" and low <= z.price:
                px = min(z.price, o)
            else:
                return None
            z.triggered_at = kiedy or _now()
            if (z.side == "buy" and px <= z.limit_price) or (z.side == "sell" and px >= z.limit_price):
                return px
            return None
        kind, cena = "limit", z.limit_price
    if kind == "limit":
        if z.side == "buy" and low <= cena:
            return min(cena, o)
        if z.side == "sell" and h >= cena:
            return max(cena, o)
    elif kind == "stop":
        if z.side == "buy" and h >= cena:
            return max(cena, o)
        if z.side == "sell" and low <= cena:
            return min(cena, o)
    return None


def _wygas(z: TerminalOrder, kiedy: datetime) -> None:
    z.status, z.done_at, z.note = "expired", z.expires_at or kiedy, "Expired"


def _wygasle(z: TerminalOrder, t_ms: int) -> bool:
    return z.status == "open" and z.expires_at is not None and _ms(z.expires_at) <= t_ms


def _wypelnij_oczekujace(session, acc: Account, z: TerminalOrder, px: float, when: datetime) -> None:
    m = markets.get(z.symbol)
    try:
        if not z.reduce_only:
            _check_open(session, acc, m, z.side, z.qty, px, z.leverage or 1.0)
        pos = _fill(session, acc, m, z.side, z.qty, px, z.leverage or 1.0, z.tp, z.sl, z.reduce_only, when)
    except HTTPException as e:
        z.status, z.done_at, z.note = "rejected", when, str(e.detail)[:160]
        return
    z.status, z.done_at, z.fill_price = "filled", when, px
    z.trade_id = pos.id if pos is not None else None


def sync(session, acc: Account, now: datetime | None = None,
         dokladnie: bool = False) -> tuple[list[Trade], dict[str, float], dict[str, dict]]:
    """Rozstrzyga wszystko, co wydarzyło się od ostatniego przeglądu.

    Zwraca (otwarte pozycje, ceny wyceny, doby okna). Doba serwera → najniższe
    equity (`low`), saldo na końcu (`end_bal`), czy była otwarta pozycja (`pos`)
    i — gdy doba zaczęła się w oknie — equity i saldo z północy (`start_eq`,
    `start_bal`). Najniższe equity liczymy z ekstremów świec po stronie
    niekorzystnej — reguły sprawdzają je osobno, bo dzienna strata liczy się
    w każdej minucie, a nie tylko w chwili, w której ktoś akurat otworzył stronę.

    Świece 1m idą od `terminal_candle_at` (ostatni PEŁNY przegląd świecami), nie
    od ostatniego midu: przy odświeżaniu co kilkanaście sekund knot między
    odczytami inaczej nigdy nie trafiłby na SL, limit ani dołek equity. Znacznik
    rusza się tylko wtedy, gdy świece wszystkich rynków przyszły — awaria
    Hyperliquid nie gubi okna, następny przegląd je powtórzy. `dokladnie`
    (akcje tradera) pobiera świece zawsze: zanim ktoś przesunie SL albo zamknie
    pozycję, sprawdzamy, czy rynek już jej nie zamknął.
    """
    now = now or _now()
    poz = _open_positions(session, acc)
    zlec = _open_orders(session, acc)
    if not poz and not zlec:
        acc.terminal_open = False
        acc.terminal_sync_at = acc.terminal_candle_at = now
        return [], {}, {}
    teraz_ms = _ms(now)
    pocz = acc.terminal_sync_at or min([t.opened_at for t in poz] + [z.created_at for z in zlec])
    od_swiec = min(_ms(acc.terminal_candle_at or pocz), _ms(pocz))
    start_ms = max(od_swiec - 60_000, teraz_ms - MAX_WINDOW_MS)
    coins = {markets.get(s).hl for s in {t.symbol for t in poz} | {z.symbol for z in zlec} if markets.get(s)}

    swiece: dict[str, dict[int, dict]] = {}
    swiece_ok = dokladnie or teraz_ms - od_swiec > CANDLE_GAP_S * 1000
    if swiece_ok:
        for coin in coins:
            try:
                swiece[coin] = {c["t"]: c for c in _swiece_1m(coin, start_ms, teraz_ms)}
            except Exception as e:  # pragma: no cover - siec
                swiece_ok = False
                print(f"[terminal] świece {coin}: {e}", flush=True)
    try:
        mids = markets.mids(coins)
    except Exception:
        mids = {}
    # Bieżąca chwila jako ostatnia „świeca" z samym midem — łapie to, co stało
    # się od ostatniej pełnej minuty.
    for coin, px in mids.items():
        swiece.setdefault(coin, {})[teraz_ms - 1] = {"t": teraz_ms - 1, "o": px, "h": px, "l": px, "c": px}

    # Cena startowa każdego rynku: otwarcie pierwszej świecy okna. Bez niej
    # pozycja na rynku, który akurat nie miał świecy w danej minucie, wypadałaby
    # z equity — i dołek wychodził niższy (albo wyższy), niż był naprawdę.
    ostatnia: dict[str, float] = {coin: sw[min(sw)]["o"] for coin, sw in swiece.items() if sw}
    inne = _inne_otwarte_pnl(session, acc)
    weekend_bez_dodatku = not bool(getattr(acc, "weekend_trading", False))

    def _equity(t: int, przy_otwarciu: bool) -> tuple[float, bool]:
        """Equity w minucie `t`: na otwarciu albo na najgorszym ekstremum.
        Drugi element mówi, czy w tej minucie była jakaś otwarta pozycja."""
        ruch, byla = 0.0, False
        for pos in poz:
            m = markets.get(pos.symbol)
            # Pozycja otwarta w tej minucie albo później: ekstremum mogło być
            # przed wejściem, więc nie liczymy go jako jej straty.
            if t != teraz_ms - 1 and _ms(pos.opened_at) >= t:
                continue
            byla = True
            c = swiece.get(m.hl, {}).get(t) if m else None
            if m is None or (c is None and m.hl not in ostatnia):
                ruch += float(pos.pnl or 0.0)     # brak ceny z okna: ostatnia znana wycena
                continue
            if _zamrozony(m, t):
                px = _cena_weekendowa(m.hl, now) or ostatnia.get(m.hl)
            elif c is not None:
                px = c["o"] if przy_otwarciu else (c["l"] if pos.side == "buy" else c["h"])
            else:
                px = ostatnia[m.hl]
            if px:
                ruch += markets.pnl_usd(m, pos.side, pos.qty or 0.0, pos.open_price, px)
        return float(acc.balance or 0.0) + ruch + inne, byla

    # Okno osobno dla każdej doby serwera: dzienna strata liczy się od equity
    # z jej początku, więc dołek sprzed północy nie może trafić do nowej doby.
    dni: dict[str, dict] = {}
    poprzedni_dzien: str | None = None
    # Listy w pamięci: zapytanie do bazy tylko po zdarzeniu (okno ma do 4800 minut).
    zl_lista = zlec
    for t in sorted({t for sw in swiece.values() for t in sw}):
        kiedy = min(_dt(t + 59_999), now) if t != teraz_ms - 1 else now
        dzien = _dzien_serwera(t)
        if poprzedni_dzien is not None and dzien != poprzedni_dzien:
            # Doba zaczęła się w tym oknie: jej baseline to equity z otwarcia
            # pierwszej minuty (jak u brokera o północy), a nie z chwili, w której
            # ktoś następnym razem otworzy stronę.
            dni[dzien] = {"start_eq": _equity(t, True)[0], "start_bal": float(acc.balance or 0.0)}
        poprzedni_dzien = dzien
        zmiana = False
        for coin, sw in swiece.items():
            c = sw.get(t)
            if c is None:
                continue
            m = markets.BY_COIN.get(coin)
            if m is None:
                continue
            ostatnia[coin] = c["c"]
            if _zamrozony(m, t):
                continue
            # Krypto w weekend tylko z dodatkiem: oczekujące zlecenie, które coś
            # otwiera, czeka do poniedziałku (tak jak przy składaniu zlecenia).
            tylko_redukcja = m.cls == "crypto" and weekend_bez_dodatku and tradebot.is_weekend(_dt(t))
            for z in zl_lista:
                if z.status == "open" and z.symbol == m.sym and _ms(z.created_at) < t:
                    if tylko_redukcja and not z.reduce_only:
                        continue
                    if _wygasle(z, t):
                        _wygas(z, kiedy)
                        zmiana = True
                        continue
                    px = _wyzwolenie_zlecenia(z, c, kiedy)
                    if px is not None:
                        _wypelnij_oczekujace(session, acc, z, px, kiedy)
                        zmiana = True
                        poz = _open_positions(session, acc)
            for pos in poz:
                if pos.status != "open" or pos.symbol != m.sym or _ms(pos.opened_at) >= t:
                    continue
                zd = _zdarzenia_pozycji(pos, m, c)
                ustawione_wczesniej = _ms(pos.tpsl_at or pos.opened_at) < t
                if zd is None:
                    if ustawione_wczesniej:
                        _podciagnij_sl(pos, c)
                    continue
                cena, powod = zd
                if powod in ("tp", "sl") and not ustawione_wczesniej:
                    continue
                _close_part(session, acc, pos, pos.qty or 0.0, cena, powod, kiedy)
                zmiana = True
        if zmiana:
            session.flush()
            poz = _open_positions(session, acc)
        # equity na najgorszym ekstremum tej minuty
        eq, byla = _equity(t, False)
        d = dni.setdefault(dzien, {})
        d["low"] = min(d.get("low", eq), eq)
        d["end_bal"] = float(acc.balance or 0.0)
        d["pos"] = d.get("pos", False) or byla

    # Wygasłe, a nie sprawdzone w pętli (rynek zamknięty, brak świec): też koniec.
    for z in zl_lista:
        if _wygasle(z, teraz_ms):
            _wygas(z, now)
    session.flush()
    poz = _open_positions(session, acc)
    acc.terminal_open = bool(poz or _open_orders(session, acc))
    acc.terminal_sync_at = now
    if swiece_ok:
        acc.terminal_candle_at = now
    marks = _marks(session, acc, poz, now)
    if poz and stop_out_due(account_figures(session, acc, poz, marks)):
        # Marża wspólna dla konta: zamykamy wszystko po bieżących cenach (MT5
        # zamyka po kolei od najbardziej stratnej — przy jednym progu to samo).
        flatten(session, acc, "stop_out", cancel_orders=False)
        poz, marks = [], {}
    # Doby okna zostają przy obiekcie do końca requestu: reguły (`snapshot_for`)
    # robią własny przegląd, który widzi już tylko ostatnie sekundy — bez tego
    # dołek z pierwszego przeglądu by przepadł.
    zebrane = acc.__dict__.setdefault("_terminal_dni", {})
    for dzien, d in dni.items():
        s = zebrane.setdefault(dzien, {})
        for k in ("start_eq", "start_bal"):       # początek doby: z wcześniejszego przeglądu
            if k in d:
                s.setdefault(k, d[k])
        if "low" in d:
            s["low"] = min(s.get("low", d["low"]), d["low"])
            s["end_bal"] = d["end_bal"]
            s["pos"] = s.get("pos", False) or d["pos"]
    return poz, marks, dni


def snapshot_for(session, acc: Account, bot_snap: MarketSnapshot | None) -> tuple[MarketSnapshot, dict | None]:
    """Snapshot equity dla pollera: księga terminala (+ bot, jeśli konto go ma).

    Drugi element to doby okna (patrz `sync`) do `evaluate_window`."""
    przed = float(acc.balance or 0.0)
    poz, marks, _ = sync(session, acc)
    dni = acc.__dict__.pop("_terminal_dni", None) or None
    dzis = dni.get(_dzien_serwera(_ms(_now()))) if dni else None
    fig = account_figures(session, acc, poz, marks)
    lots = fig["open_lots"]
    # Pozycja zamknięta przez TP/SL pod nieobecność też robi z tej doby dzień handlowy.
    byla = bool(poz) or bool(dzis and dzis.get("pos"))
    if bot_snap is not None:
        # Bot policzył saldo z `acc.balance` sprzed przeglądu (plus swoje
        # zamknięcie); dokładamy to, co terminal zrealizował w tym przeglądzie,
        # i floating terminala.
        saldo = round(bot_snap.balance + float(acc.balance or 0.0) - przed, 2)
        if dzis and "low" in dzis:
            # Dołek liczył floating bota z jego wiersza (już po ticku bota),
            # brakuje mu tylko zamknięcia bota, którego nie ma jeszcze w saldzie.
            dzis["low"] += saldo - float(acc.balance or 0.0)
        snap = MarketSnapshot(
            balance=saldo, equity=round(saldo + bot_snap.open_pnl + fig["floating"], 2),
            open_pnl=round(bot_snap.open_pnl + fig["floating"], 2),
            has_open_position=bot_snap.has_open_position or byla,
            volume_lots=round(bot_snap.volume_lots + lots, 4), volume_known=True)
    else:
        snap = MarketSnapshot(balance=fig["balance"], equity=fig["equity"], open_pnl=fig["floating"],
                              has_open_position=byla, volume_lots=lots, volume_known=True)
    return snap, dni


def _cena_z_wyceny(pos: Trade) -> float:
    """Cena, przy której pozycja miała ostatnio zapisany P&L (odwrotność `markets.pnl_usd`)."""
    m = markets.get(pos.symbol)
    q, e, pnl = float(pos.qty or 0.0), float(pos.open_price or 0.0), float(pos.pnl or 0.0)
    if m is None or q <= 0 or not e:
        return e
    if m.quote_inverse:
        mian = q - pnl if pos.side == "buy" else q + pnl
        return q * e / mian if mian > 0 else e
    return e + pnl / q if pos.side == "buy" else e - pnl / q


def flatten(session, acc: Account, reason: str, cancel_orders: bool = True) -> int:
    """Zamyka wszystko po bieżących cenach; przy breachu anuluje też zlecenia
    (stop-out ich nie rusza — konto dalej handluje)."""
    now = _now()
    poz = _open_positions(session, acc)
    marks = _marks(session, acc, poz, now)
    n = 0
    for pos in poz:
        px = marks.get(pos.symbol)
        if px is None:
            # Bez ceny z rynku zamykamy po ostatniej wycenie pozycji: na koncie
            # po breachu nikt już jej nie zamknie, a otwarta dalej ruszałaby saldo.
            px = _cena_z_wyceny(pos)
        _close_part(session, acc, pos, pos.qty or 0.0, px, reason, now)
        n += 1
    if cancel_orders:
        for z in _open_orders(session, acc):
            z.status, z.done_at, z.note = "cancelled", now, "Account closed"
    session.flush()
    acc.terminal_open = bool(_open_positions(session, acc) or _open_orders(session, acc))
    return n


def evaluate_window(cfg, rt, tick, dni: dict | None):
    """Reguły na przebiegu okna świec — doba po dobie serwera.

    Okno może przejść przez północ (nikt nie patrzył na konto): wtedy minione
    doby dostają SWÓJ dołek i SWÓJ baseline, a nowa — baseline z equity
    o północy, nie z chwili przeglądu. Minione doby idą na prawdziwym stanie
    (to już historia: ich saldo, best-day, dzień handlowy), bieżąca na KOPII —
    dołek bez breachu nie może podbić szczytu ani ruszyć baseline'u. Zwraca
    (wynik, stan), gdy któraś doba rozstrzyga konto (breach, zaliczenie fazy),
    inaczej None i zwykła ocena bieżącego ticku."""
    if not dni:
        return None
    for dzien in sorted(dni):
        if dzien > tick.day_key or (rt.day_key and dzien < rt.day_key):
            continue
        d = dni[dzien]
        if dzien != rt.day_key:
            if "start_eq" in d:
                rules.start_day(rt, dzien, d["start_bal"], d["start_eq"])
            else:
                # Północ wypadła przed oknem: najbliższy znany stan sprzed doby.
                rules.start_day(rt, dzien, rt.balance or tick.balance, rt.equity or tick.equity)
        if "low" not in d:
            continue
        if dzien < tick.day_key:
            dol = copy.copy(tick)
            dol.day_key = dzien
            dol.balance = round(d["end_bal"], 2)
            dol.equity = round(d["low"], 2)
            dol.open_pnl = round(d["low"] - d["end_bal"], 2)
            dol.has_open_position = bool(d.get("pos"))
            res = rules.evaluate(cfg, rt, dol)
            if res.failed or res.passed_phase:
                return res, rt
        elif d["low"] < tick.equity - 0.005:
            kopia = copy.deepcopy(rt)
            dol = copy.copy(tick)
            dol.equity = round(d["low"], 2)
            dol.open_pnl = round(d["low"] - tick.balance, 2)
            res = rules.evaluate(cfg, kopia, dol)
            if res.failed:
                return res, kopia
    return None


# --------------------------------------------------------------------------- #
#  Dostęp: dane MT5 konta dają sesję tego jednego konta                        #
# --------------------------------------------------------------------------- #
class Who:
    def __init__(self, trader_id: int, account_id: int, imp: bool = False):
        self.trader_id = trader_id
        self.account_id = account_id
        self.imp = imp


SESJA_ODSWIEZ_S = 60


def who(request: Request, authorization: str | None = Header(default=None)) -> Who:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Connect your MT5 account")
    dane = auth.parse_terminal_token(authorization.split(" ", 1)[1].strip())
    if dane is None:
        raise HTTPException(401, "Session expired. Connect again.")
    session = SessionLocal()
    try:
        acc = session.get(Account, int(dane["aid"]))
        if acc is None or acc.trader_id is None or acc.terminal_blocked \
                or dane.get("pwf") != auth.terminal_pw_fp(acc.platform_password):
            raise HTTPException(401, "Session expired. Connect again.")
        sid = dane.get("sid")
        if sid:
            wpis = session.get(TerminalLogin, int(sid))
            if wpis is None or wpis.revoked_at is not None:
                raise HTTPException(401, "Session expired. Connect again.")
            widziany = wpis.last_seen_at
            if widziany is not None and widziany.tzinfo is None:
                widziany = widziany.replace(tzinfo=timezone.utc)
            if widziany is None or _now() - widziany > timedelta(seconds=SESJA_ODSWIEZ_S):
                wpis.last_seen_at = _now()
                session.commit()
        elif not dane.get("imp"):
            raise HTTPException(401, "Session expired. Connect again.")
        return Who(acc.trader_id, acc.id, bool(dane.get("imp")))
    finally:
        session.close()


_TEMPO: dict[int, list[float]] = {}
_TEMPO_OFF = os.getenv("RATE_LIMIT_OFF", "false").lower() == "true"
TEMPO_LIMIT, TEMPO_OKNO_S = 20, 10


def who_trade(request: Request, authorization: str | None = Header(default=None)) -> Who:
    """Jak `who`, ale dla zleceń i zamknięć: nie w podglądzie admina „jako klient"
    (tam handel byłby na cudzym koncie) i z limitem tempa na tradera — każde
    zlecenie to zapytanie do Hyperliquid i pełna ocena reguł."""
    w = who(request, authorization)
    if w.imp:
        raise HTTPException(403, "Trading is off while viewing the account as admin.")
    if not _TEMPO_OFF:
        teraz = time.monotonic()
        ost = [t for t in _TEMPO.get(w.trader_id, []) if teraz - t < TEMPO_OKNO_S]
        if len(ost) >= TEMPO_LIMIT:
            raise HTTPException(429, "Too many requests. Wait a few seconds and try again.")
        ost.append(teraz)
        _TEMPO[w.trader_id] = ost
    return w


def _konto(session, w: Who, account_id: int | None) -> Account:
    if not account_id:
        raise HTTPException(400, "Choose an account")
    acc = session.get(Account, int(account_id))
    if acc is None or acc.id != w.account_id:
        raise HTTPException(404, "Account not found")
    return acc


def _blokada_handlu(acc: Account) -> str | None:
    if acc.status not in TRADABLE:
        if acc.status == "failed" and acc.breach_reason:
            # Trader ma wiedzieć, która reguła zamknęła konto, a nie tylko że jest zamknięte.
            return f"This account is closed for trading. {acc.breach_reason.rstrip('.')}."
        return "This account is closed for trading."
    if acc.metaapi_account_id:
        return "This account is tracked live from MT5. Place trades in MT5."
    return None


# --------------------------------------------------------------------------- #
#  Widoki                                                                      #
# --------------------------------------------------------------------------- #
def _pos_dict(t: Trade, marks: dict[str, float]) -> dict:
    m = markets.get(t.symbol)
    px = marks.get(t.symbol)
    wart = markets.notional_usd(m, t.qty or 0.0, px or t.open_price) if m else 0.0
    return {
        "id": t.id, "symbol": t.symbol, "side": t.side, "qty": t.qty, "lots": round(t.lots or 0.0, 4),
        "entry": t.open_price, "mark": px, "value": round(wart, 2), "pnl": round(t.pnl or 0.0, 2),
        "roe": round((t.pnl or 0.0) / t.margin * 100, 2) if t.margin else None,
        "leverage": t.leverage, "margin": t.margin, "liq": t.liq_price, "tp": t.tp, "sl": t.sl, "trail": t.trail,
        "managed": t.venue == tradebot.OGON,
        "fee": round(t.fee or 0.0, 2), "slippage": t.slippage, "opened_at": _iso(t.opened_at),
    }


def _closed_dict(t: Trade, managed: bool = False) -> dict:
    d = {"id": t.id, "symbol": t.symbol, "side": t.side, "qty": t.qty, "entry": t.open_price,
         "close": t.close_price, "pnl": round(t.pnl or 0.0, 2), "fee": round(t.fee or 0.0, 2),
         "reason": t.close_reason, "leverage": t.leverage, "opened_at": _iso(t.opened_at),
         "closed_at": _iso(t.closed_at), "lots": round(t.lots or 0.0, 4), "note": t.journal,
         "managed": managed and t.source == "bot",
         # Po surowej cenie tylko własne transakcje z terminala. Bot liczył ceny na świecach,
         # które później nadpisuje feed brokera, a każdy interwał wykresu ma inne źródło —
         # jego znaczniki wykres przykleja do świecy, którą akurat rysuje (2026-11-26).
         "on_chart": t.source == "terminal"}
    if t.source == "bot" and not t.qty:     # końcówka ma prawdziwą ilość, opłatę i powód
        # W historii zwykła zamknięta transakcja (decyzja właściciela, 2026-11-01): lot
        # w mierze konta (jak w portalu i MT5), ilość z wartości punktu, powód „Closed".
        inst = tradebot.INSTRUMENTS.get(t.symbol)
        d["qty"] = round((t.lots or 0.0) * inst.point_value, 6) if inst else None
        d["reason"] = "close"
        # Opłata i dźwignia jak przy transakcji z terminala (0,03% przy wejściu i wyjściu,
        # dźwignia rynku) — zero w kolumnie Fee odróżniałoby ją od reszty historii.
        # P&L zostaje z planu: traktujemy go jako wynik po opłatach.
        m = markets.get(t.symbol)
        if m and d["qty"]:
            d["fee"] = round((markets.notional_usd(m, d["qty"], t.open_price or 0.0)
                              + markets.notional_usd(m, d["qty"], t.close_price or 0.0)) * FEE_PCT, 2)
            d["leverage"] = float(m.max_lev)
    return d


def _bot_orders(d: dict) -> list[dict]:
    """Zlecenia Order History dla transakcji Trade BOT-a: market na wejściu i market
    reduce-only na wyjściu, jak przy pozycji otwartej i zamkniętej w terminalu.
    Bez nich historia pozycji miałaby transakcje, których nie poprzedziło żadne zlecenie."""
    wspolne = {"symbol": d["symbol"], "kind": "market", "qty": d["qty"], "price": None, "tp": None,
               "sl": None, "leverage": d.get("leverage"), "status": "filled", "note": ""}
    return [
        {**wspolne, "id": f"b{d['id']}c", "side": "sell" if d["side"] == "buy" else "buy", "reduce_only": True,
         "fill_price": d["close"], "created_at": d["closed_at"], "done_at": d["closed_at"]},
        {**wspolne, "id": f"b{d['id']}o", "side": d["side"], "reduce_only": False,
         "fill_price": d["entry"], "created_at": d["opened_at"], "done_at": d["opened_at"]},
    ]


def _order_dict(z: TerminalOrder) -> dict:
    return {"id": z.id, "symbol": z.symbol, "side": z.side, "kind": z.kind, "qty": z.qty, "price": z.price,
            "tp": z.tp, "sl": z.sl, "reduce_only": bool(z.reduce_only), "leverage": z.leverage,
            "status": z.status, "fill_price": z.fill_price, "note": z.note,
            "limit_price": z.limit_price, "triggered": z.triggered_at is not None,
            "expires_at": _iso(z.expires_at),
            "created_at": _iso(z.created_at), "done_at": _iso(z.done_at)}


def _konto_dict(acc: Account) -> dict:
    return {"id": acc.id, "login": acc.platform_login or acc.login, "server": acc.platform_server,
            "size": acc.initial_balance, "phase": acc.phase, "status": acc.status,
            "balance": round(float(acc.balance or 0.0), 2), "equity": round(float(acc.equity or 0.0), 2),
            "tradable": _blokada_handlu(acc) is None, "reason": _blokada_handlu(acc),
            "weekend_trading": bool(acc.weekend_trading),
            "managed_offer": bool(acc.bot_enabled and acc.bot_mode == "profit"),
            "managed_consent": _iso(acc.managed_consent_at)}


def state_dict(session, acc: Account, poz: list[Trade], marks: dict[str, float]) -> dict:
    fig = account_figures(session, acc, poz, marks)
    cfg = rules.config_from_account(acc)
    met = rules.display_metrics(cfg, balance=fig["balance"], equity=fig["equity"],
                                peak_equity=float(acc.peak_equity or acc.initial_balance or 0.0),
                                day_start_equity=float(acc.day_start_equity or acc.initial_balance or 0.0),
                                trading_days=int(acc.trading_days_count or 0))
    # Historia: cały track record konta (decyzja właściciela, 2026-11-06) — transakcje z
    # terminala, Trade BOT-a na żywych cenach i starsze wpisy bota z importu/portalu, czyli
    # to samo, co dashboard. Wejście i wyjście starszych transakcji nie muszą leżeć na
    # świecach Hyperliquida. Poza historią zostaje tylko plan w toku (venue='plan').
    zamk = _zamkniete(session, acc).limit(100).all()
    hist_z = (session.query(TerminalOrder)
              .filter(TerminalOrder.account_id == acc.id, TerminalOrder.status != "open")
              .order_by(TerminalOrder.id.desc()).limit(100).all())
    historia = [_closed_dict(t, bool(acc.managed_consent_at)) for t in zamk]
    zlecenia = [_order_dict(z) for z in hist_z]
    zlecenia += [o for t, d in zip(zamk, historia) if t.source == "bot" for o in _bot_orders(d)]
    zlecenia.sort(key=lambda o: o["done_at"] or o["created_at"] or "", reverse=True)
    return {
        "account": {**_konto_dict(acc), **fig, "metrics": met,
                    "max_lots": float(acc.max_lots or catalog.max_lots_for(acc.initial_balance or 0.0)),
                    "day_start_equity": round(float(acc.day_start_equity or 0.0), 2)},
        "positions": [_pos_dict(t, marks) for t in poz],
        "orders": [_order_dict(z) for z in _open_orders(session, acc)],
        "history": historia,
        "order_history": zlecenia[:100],
        "fee_pct": round(FEE_PCT * 100, 3), "server_time": _iso(_now()),
    }


def _najwyzsza_podloga(acc: Account) -> float:
    """Wyższa z dwóch podłóg equity (dzienna strata, max drawdown)."""
    cfg = rules.config_from_account(acc)
    met = rules.display_metrics(cfg, balance=float(acc.balance or 0.0), equity=float(acc.equity or 0.0),
                                peak_equity=float(acc.peak_equity or acc.initial_balance or 0.0),
                                day_start_equity=float(acc.day_start_equity or acc.initial_balance or 0.0),
                                trading_days=0)
    return max(met["daily_floor"], met["overall_floor"])


def _ocen(session, acc: Account) -> None:
    """Reguły po zmianie w księdze (wypełnienie, zamknięcie) albo co EVAL_EVERY_S."""
    from . import poller
    from .feed import NullFeed
    acc.terminal_eval_at = _now()
    asyncio.run(poller.process_account(session, acc, NullFeed()))
    acc.__dict__["_terminal_ocenione"] = True


def _stan_ksiegi(session, acc: Account) -> tuple:
    return (round(float(acc.balance or 0.0), 2), len(_open_positions(session, acc)),
            len(_open_orders(session, acc)))


def _okno_rozstrzyga(acc: Account, dni: dict) -> bool:
    """Przegląd sięgnął innej doby serwera niż ostatnia ocena albo dołek dotknął
    podłogi — reguły muszą to zobaczyć w tym samym requeście, bo doby okna
    żyją tylko do jego końca."""
    if not dni:
        return False
    if any(dzien != (acc.day_key or "") for dzien in dni):
        return True
    dolek = min((d["low"] for d in dni.values() if "low" in d), default=None)
    return dolek is not None and dolek <= _najwyzsza_podloga(acc)


def _przeglad_przed_akcja(session, acc: Account) -> None:
    """Przegląd świecami przed akcją tradera — i ocena reguł, gdy coś rozstrzygnął.

    Akcja nie może wyprzedzić tego, co rynek już zrobił: zlecenie złożone po
    breachu, którego nikt jeszcze nie policzył, wypełniłoby się i zaraz zamknęło
    z breachem (z opłatami), a po trafionym celu poszłoby jeszcze do starej fazy.
    Anulowanie czy zmiana TP/SL nie mają własnej oceny, więc bez tego dołek
    z okna przepadłby razem z requestem."""
    przed = _stan_ksiegi(session, acc)
    _, _, dni = sync(session, acc, dokladnie=True)
    if acc.terminal_used and (_stan_ksiegi(session, acc) != przed or _okno_rozstrzyga(acc, dni)):
        session.flush()
        _ocen(session, acc)
    if acc.status not in TRADABLE:
        session.commit()
        raise HTTPException(409, _blokada_handlu(acc))


def _zapisz_i_odmow(session, acc: Account, kod: int, tekst: str):
    """Przegląd przed akcją coś rozstrzygnął (SL, wypełnienie), więc akcja nie ma
    już sensu — ale wynik przeglądu zapisujemy i oceniamy, zamiast cofać go wyjątkiem."""
    session.flush()
    if acc.terminal_used and not acc.__dict__.get("_terminal_ocenione"):
        _ocen(session, acc)
    session.commit()
    raise HTTPException(kod, tekst)


def _z_ponowieniem(fn):
    """Blokada optymistyczna konta: przy kolizji jedna powtórka na świeżych danych."""
    for proba in (1, 2):
        session = SessionLocal()
        try:
            return fn(session)
        except StaleDataError:
            session.rollback()
            if proba == 2:
                raise HTTPException(409, "The account changed in the meantime. Try again.")
        finally:
            session.close()


# --------------------------------------------------------------------------- #
#  Endpointy                                                                   #
# --------------------------------------------------------------------------- #
# --- świece M1 z próbkowanego mid dla cienkich rynków ------------------------
PROBKA_S = 1.0                  # co tyle sekund próbka mid
SWIECE_KLUCZ = "candles_tick_at"
SWIECE_ODSTEP_S = 45.0          # drugi przebieg w tej samej minucie czeka
_SWIECE_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
              "1h": 3_600_000, "4h": 14_400_000}


def _zajmij_przebieg(session, klucz: str, min_odstep_s: float) -> bool:
    """Jeden przebieg naraz na hostingu bezserwerowym: warunkowy UPDATE w bazie,
    jak `poller._zajmij_tick_ryzyka`. True = można liczyć."""
    from sqlalchemy import update
    from sqlalchemy.exc import IntegrityError
    teraz = time.time()
    row = session.get(AppSetting, klucz)
    if row is None:
        try:
            session.add(AppSetting(key=klucz, value=str(teraz)))
            session.commit()
            return True
        except IntegrityError:
            session.rollback()
            return False
    poprzedni = row.value
    try:
        if teraz - float(poprzedni) < min_odstep_s:
            return False
    except (TypeError, ValueError):
        pass
    wynik = session.execute(update(AppSetting).where(AppSetting.key == klucz, AppSetting.value == poprzedni)
                            .values(value=str(teraz)))
    session.commit()
    return wynik.rowcount == 1


def _zapisz_swiece(swiece: dict) -> int:
    """Scala próbki z wierszami w bazie: otwarcie zostaje, H/L rozszerzają się, zamknięcie
    i liczba próbek idą dalej. Zwraca liczbę dotkniętych wierszy."""
    if not swiece:
        return 0
    session = SessionLocal()
    try:
        n = 0
        for (coin, minuta), (o, h, l, c, k) in sorted(swiece.items(), key=lambda x: (x[0][0], x[0][1])):
            row = session.query(TerminalCandle).filter(TerminalCandle.coin == coin, TerminalCandle.ts == minuta).first()
            if row is None:
                session.add(TerminalCandle(coin=coin, ts=minuta, o=o, h=h, l=l, c=c, n=k))
            elif (row.n or 0) < 0:
                continue        # minuta z feedu spot (n=-1) jest ostateczna — próbki mid jej nie ruszają
            else:
                row.h, row.l, row.c, row.n = max(row.h, h), min(row.l, l), c, (row.n or 0) + k
            n += 1
        session.commit()
        return n
    finally:
        session.close()


# --- feed spot dla FX i platyny ------------------------------------------------
# Hyperliquid kwotuje EUR/GBP/JPY z czterema miejscami i rusza mid kilka razy na minutę,
# więc próbkowanie dawało schodki. Z kluczem Finnhub (`FINNHUB_API_KEY`, plan darmowy:
# 60 zapytań/min) cron co FEED_CO_S sekund dopisuje ostatnie minuty świec 1m spotu (OANDA,
# 5 miejsc, bieżąca minuta włącznie) i nadpisuje nimi próbki (n = FEED_N). Przeglądarka
# dociąga ostatnie świece co kilka sekund. Bez klucza zostaje próbkowanie mid.
# Wypełnienia zleceń dalej idą po cenach Hyperliquida — wykres to cena referencyjna spotu.
FINNHUB_SYMBOLE = {"xyz:EUR": "OANDA:EUR_USD", "xyz:GBP": "OANDA:GBP_USD", "xyz:JPY": "OANDA:USD_JPY",
                   "xyz:PLATINUM": "OANDA:XPT_USD"}
FEED_N = -1                     # znacznik wiersza z feedu spot
FEED_CO_S = 12.0                # odstęp odświeżania feedu w przebiegu crona
FEED_OKNO_S = 900               # ile sekund wstecz pobierać przy odświeżaniu
FEED_LIMIT = 500                # maksimum świec feedu na rynek z jednego przebiegu
_FEED_PAUZA = {"do": 0.0}       # po 429 feed czeka do tej chwili (w obrębie procesu)


def _zrodlo_feedu() -> str | None:
    return "finnhub" if get_settings().finnhub_api_key else None


def _http_get_json(url: str, params: dict, headers: dict | None = None) -> tuple[int, object]:
    """GET z kluczem w NAGŁÓWKU: httpx loguje pełny URL, więc klucz w parametrze trafiałby do logów."""
    import httpx
    r = httpx.get(url, params=params, timeout=8.0, headers={"Accept": "application/json", **(headers or {})})
    try:
        body = r.json()
    except Exception:
        body = None
    return r.status_code, body


def _finnhub_swiece(coin: str, od_s: int, do_s: int, transport=None) -> list[dict] | None:
    """Świece 1m z Finnhub (OANDA) w oknie [od_s, do_s] (sekundy UTC); None = błąd."""
    sym = FINNHUB_SYMBOLE.get(coin)
    if not sym:
        return None
    url = "https://finnhub.io/api/v1/forex/candle"
    params = {"symbol": sym, "resolution": "1", "from": int(od_s), "to": int(do_s)}
    try:
        status, body = (transport or _http_get_json)(url, params, {"X-Finnhub-Token": get_settings().finnhub_api_key})
    except Exception as e:
        print(f"[candles] finnhub {sym}: {e}", flush=True)
        return None
    if status == 429:
        _FEED_PAUZA["do"] = time.monotonic() + 60      # limit minutowy: reszta przebiegu bez feedu
    elif status in (401, 403):
        _FEED_PAUZA["do"] = time.monotonic() + 3600    # plan bez dostępu: nie pytamy co 12 s
    if status != 200 or not isinstance(body, dict) or body.get("s") not in ("ok", "no_data"):
        print(f"[candles] finnhub {sym} -> {status}: {str(body)[:160]}", flush=True)
        return None
    out: dict[datetime, dict] = {}
    for t, o, h, l, c in zip(body.get("t") or [], body.get("o") or [], body.get("h") or [], body.get("l") or [], body.get("c") or []):
        if None in (o, h, l, c):
            continue
        minuta = datetime.fromtimestamp(int(t) // 60 * 60, tz=timezone.utc).replace(tzinfo=None)
        out[minuta] = {"ts": minuta, "o": round(float(o), 6), "h": round(float(h), 6), "l": round(float(l), 6), "c": round(float(c), 6)}
    return [out[k] for k in sorted(out)]


def _feed_swiece(coin: str, od_s: int | None = None, do_s: int | None = None, transport=None) -> list[dict] | None:
    if not _zrodlo_feedu():
        return None
    do_s = int(do_s or time.time())
    od_s = int(od_s or do_s - FEED_OKNO_S)
    return _finnhub_swiece(coin, od_s, do_s, transport)


def _nadpisz_feed(session, coin: str, swiece: list[dict]) -> int:
    """Świece feedu zastępują próbki i historię tej samej minuty (n = FEED_N)."""
    if not swiece:
        return 0
    od, do = min(k["ts"] for k in swiece), max(k["ts"] for k in swiece)
    mamy = {r.ts: r for r in session.query(TerminalCandle)
            .filter(TerminalCandle.coin == coin, TerminalCandle.ts >= od, TerminalCandle.ts <= do).all()}
    n = 0
    for k in swiece:
        row = mamy.get(k["ts"])
        if row is None:
            session.add(TerminalCandle(coin=coin, ts=k["ts"], o=k["o"], h=k["h"], l=k["l"], c=k["c"], n=FEED_N))
        elif (row.o, row.h, row.l, row.c) != (k["o"], k["h"], k["l"], k["c"]) or (row.n or 0) != FEED_N:
            row.o, row.h, row.l, row.c, row.n = k["o"], k["h"], k["l"], k["c"], FEED_N
        else:
            continue
        n += 1
    return n


def odswiez_feed(transport=None) -> dict:
    """Jedno odświeżenie feedu spot: ostatnie FEED_OKNO_S sekund każdego rynku z FINNHUB_SYMBOLE."""
    wynik = {}
    if not _zrodlo_feedu():
        return {"skipped": True, "reason": "FINNHUB_API_KEY not set"}
    if time.monotonic() < _FEED_PAUZA["do"]:
        return {"paused": True}
    session = SessionLocal()
    try:
        for coin in sorted(FINNHUB_SYMBOLE):
            if coin not in markets.SAMPLED or time.monotonic() < _FEED_PAUZA["do"]:
                continue
            sw = _feed_swiece(coin, transport=transport)
            if sw is None:
                wynik[coin] = None
                continue
            wynik[coin] = _nadpisz_feed(session, coin, sw[-FEED_LIMIT:])
            session.commit()
        return wynik
    finally:
        session.close()


def probkuj_swiece(budzet_s: float, zajmij: bool = True, feed: bool = True) -> dict:
    """Przez `budzet_s` sekund co `PROBKA_S` bierze mid rynków `markets.PROBKOWANE` i składa
    z tego świece M1; równolegle co FEED_CO_S odświeża feed spot (`feed=False` w testach
    próbkowania). Zapis próbek raz, na końcu; drugi przebieg w tej samej minucie odpada
    (`zajmij=False`, gdy zamek wziął już `cron_swiece`)."""
    if zajmij:
        session = SessionLocal()
        try:
            if not _zajmij_przebieg(session, SWIECE_KLUCZ, SWIECE_ODSTEP_S):
                return {"skipped": True, "reason": "inny przebieg w toku"}
        finally:
            session.close()
    coins = sorted(markets.PROBKOWANE)
    start = time.monotonic()
    swiece: dict[tuple[str, datetime], list] = {}
    proby = 0
    feed_at, feed_runs = -1e9, 0
    while True:
        # Feed spot co FEED_CO_S: zapis od razu, żeby przerwana funkcja niczego nie zgubiła.
        if feed and _zrodlo_feedu() and time.monotonic() - feed_at >= FEED_CO_S:
            feed_at = time.monotonic()
            try:
                if not odswiez_feed().get("skipped"):
                    feed_runs += 1
            except Exception as e:
                print(f"[candles] feed: {e}", flush=True)
        try:
            ceny = markets.mids(coins)
        except Exception:
            ceny = {}
        minuta = _now().replace(second=0, microsecond=0, tzinfo=None)
        weekend = tradebot.is_weekend(minuta)
        for coin, px in ceny.items():
            # Rynek zamknięty w weekend nie ma świec: mid stoi na piątkowym zamknięciu
            # (albo skacze przy zmianie źródła), a płaska kreska psuła wykres.
            if weekend and not markets.otwarty_w_weekend(coin):
                continue
            s = swiece.get((coin, minuta))
            if s is None:
                swiece[(coin, minuta)] = [px, px, px, px, 1]
            else:
                s[1], s[2], s[3], s[4] = max(s[1], px), min(s[2], px), px, s[4] + 1
        proby += 1
        if time.monotonic() - start >= budzet_s:
            break
        time.sleep(PROBKA_S)
    return {"coins": len(coins), "samples": proby, "rows": _zapisz_swiece(swiece), "feed_runs": feed_runs}


# --- historia 1m z zewnętrznego źródła dla tych samych rynków -------------------
# Próbkowanie zaczyna się w dniu wdrożenia, więc wykres EURUSD miał za sobą tylko
# schodkową historię giełdy. Źródło historii: konto demo MT5 pod MetaApi
# (`METAAPI_CANDLES_ACCOUNT_ID`, prawdziwe świece brokerskie) albo Twelve Data
# (`TWELVEDATA_API_KEY`, plan darmowy wystarcza). Cron dociąga historię wstecz (porcja na
# przebieg i rynek, do `CANDLES_HISTORY_DAYS`) i łata dziury po przerwach crona. Wiersze
# z historii mają `n=0` — próbkowana świeca tej samej minuty ma pierwszeństwo.
HIST_SYMBOLE = {
    "metaapi": {"xyz:EUR": "EURUSD", "xyz:GBP": "GBPUSD", "xyz:JPY": "USDJPY",
                "xyz:PLATINUM": "XPTUSD", "xyz:JP225": "JP225"},
    "twelvedata": {"xyz:EUR": "EUR/USD", "xyz:GBP": "GBP/USD", "xyz:JPY": "USD/JPY",
                   "xyz:PLATINUM": "XPT/USD"},      # indeksy są poza planem darmowym
}
HIST_PORCJA = {"metaapi": 1000, "twelvedata": 5000, "finnhub": 10080}   # maksimum świec na zapytanie (Finnhub: okno 7 dni)
HIST_BUDZET_S = 8.0             # tyle sekund przebiegu crona na dociąganie, reszta na próbki
HIST_ZAPYTAN = 4                # zapytań na przebieg (Twelve Data free: 8/min, 800/dzień)
HIST_DZIURA_MIN = 3             # luka w ostatniej dobie, którą warto załatać
HIST_KONIEC_KLUCZ = "candles_hist_end:"   # AppSetting: źródło nie ma już starszych świec
# Zgodność z nazwami sprzed zmiany (testy/skrypty).
METAAPI_BUDZET_S, METAAPI_PORCJA, METAAPI_DZIURA_MIN = HIST_BUDZET_S, 1000, HIST_DZIURA_MIN


def _zrodlo_historii() -> str | None:
    s = get_settings()
    if s.metaapi_token and s.metaapi_candles_account_id:
        return "metaapi"
    if s.twelvedata_api_key:
        return "twelvedata"
    if s.finnhub_api_key:
        return "finnhub"
    return None


def _hist_symbole(zrodlo: str) -> dict[str, str]:
    out = dict(HIST_SYMBOLE.get(zrodlo, {}) if zrodlo != "finnhub" else FINNHUB_SYMBOLE)
    for para in (get_settings().candles_history_symbols or "").split(","):
        if "=" in para:
            coin, sym = para.split("=", 1)
            out[coin.strip()] = sym.strip()
    return out


def _hist_transport(url: str, params: dict, headers: dict) -> tuple[int, object]:
    import httpx
    r = httpx.get(url, params=params, headers=headers, timeout=20.0)
    try:
        body = r.json()
    except Exception:
        body = None
    return r.status_code, body


def _hist_swiece(coin: str, start: datetime | None, limit: int, transport=None) -> list[dict] | None:
    """Świece 1m ze źródła historii do `start` włącznie (wstecz, UTC); None = błąd lub
    brak konfiguracji/symbolu."""
    s = get_settings()
    zrodlo = _zrodlo_historii()
    sym = _hist_symbole(zrodlo).get(coin) if zrodlo else None
    if not sym:
        return None
    limit = min(int(limit), HIST_PORCJA[zrodlo])
    if zrodlo == "finnhub":
        do_s = int((start.replace(tzinfo=timezone.utc).timestamp()) if start else time.time())
        return _finnhub_swiece(coin, do_s - limit * 60, do_s, transport=transport)
    if zrodlo == "metaapi":
        url = (f"https://mt-market-data-client-api-v1.{s.metaapi_region or 'new-york'}.agiliumtrade.ai"
               f"/users/current/accounts/{s.metaapi_candles_account_id}/historical-market-data"
               f"/symbols/{sym}/timeframes/1m/candles")
        params: dict = {"limit": limit}
        if start is not None:
            params["startTime"] = start.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        headers = {"auth-token": s.metaapi_token}
    else:
        url = "https://api.twelvedata.com/time_series"
        params = {"symbol": sym, "interval": "1min", "outputsize": limit, "timezone": "UTC", "order": "desc"}
        if start is not None:
            params["end_date"] = start.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        headers = {"Authorization": f"apikey {s.twelvedata_api_key}"}     # klucz w nagłówku, nie w logowanym URL
    try:
        status, body = (transport or _hist_transport)(url, params, headers)
    except Exception as e:
        print(f"[candles] {zrodlo} {sym}: {e}", flush=True)
        return None
    if zrodlo == "twelvedata":
        if status == 200 and isinstance(body, dict) and body.get("status") == "ok":
            body = [{"time": v.get("datetime", "").replace(" ", "T"), **v} for v in body.get("values", [])]
        elif status == 404 or (isinstance(body, dict) and body.get("code") in (400, 404)):
            # Symbolu nie ma w tym planie (np. XPT/USD): pusta odpowiedź = koniec historii tego rynku,
            # zamiast pytać co minutę.
            print(f"[candles] twelvedata {sym}: not available ({status}) — skipping this market", flush=True)
            return []
        else:
            body = None
    if status != 200 or not isinstance(body, list):
        print(f"[candles] {zrodlo} {sym} -> {status}: {str(body)[:160]}", flush=True)
        return None
    out = []
    for k in body:
        try:
            t = datetime.strptime(str(k["time"])[:19].ljust(19, "0").replace(" ", "T"), "%Y-%m-%dT%H:%M:%S")
            out.append({"ts": t.replace(second=0, microsecond=0), "o": float(k["open"]), "h": float(k["high"]),
                        "l": float(k["low"]), "c": float(k["close"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


_metaapi_swiece = _hist_swiece


def _dopisz_brakujace(session, coin: str, swiece: list[dict]) -> int:
    """Wstawia tylko minuty, których nie ma (próbkowane zostają). Zwraca liczbę nowych."""
    if not swiece:
        return 0
    od, do = min(k["ts"] for k in swiece), max(k["ts"] for k in swiece)
    mamy = {r[0] for r in session.query(TerminalCandle.ts)
            .filter(TerminalCandle.coin == coin, TerminalCandle.ts >= od, TerminalCandle.ts <= do).all()}
    n = 0
    for k in swiece:
        if k["ts"] in mamy:
            continue
        session.add(TerminalCandle(coin=coin, ts=k["ts"], o=k["o"], h=k["h"], l=k["l"], c=k["c"], n=0))
        mamy.add(k["ts"])
        n += 1
    return n


def _dziury(session, coin: str, od: datetime, do: datetime) -> list[tuple[datetime, int]]:
    """Luki ≥ METAAPI_DZIURA_MIN minut między wierszami w oknie, poza weekendem:
    (koniec luki, liczba brakujących minut)."""
    ts = [r[0] for r in session.query(TerminalCandle.ts)
          .filter(TerminalCandle.coin == coin, TerminalCandle.ts >= od, TerminalCandle.ts <= do)
          .order_by(TerminalCandle.ts).all()]
    out = []
    for a, b in zip(ts, ts[1:]):
        brak = int((b - a).total_seconds() // 60) - 1
        if brak >= HIST_DZIURA_MIN and not tradebot.is_weekend(a.replace(tzinfo=timezone.utc) + timedelta(minutes=1)):
            out.append((b - timedelta(minutes=1), brak))
    return out


def uzupelnij_historie(budzet_s: float, transport=None, teraz: datetime | None = None) -> dict:
    """Jeden krok dociągania: dla każdego rynku najpierw łata dziury z ostatniej doby, potem
    bierze porcję historii sprzed najstarszego wiersza, aż do `CANDLES_HISTORY_DAYS` wstecz
    lub pustej odpowiedzi źródła. Kończy po budżecie czasu albo `HIST_ZAPYTAN` zapytaniach."""
    s = get_settings()
    zrodlo = _zrodlo_historii()
    if not zrodlo or not _hist_symbole(zrodlo):
        return {"skipped": True, "reason": "no history source"}
    teraz = (teraz or _now()).replace(second=0, microsecond=0, tzinfo=None)
    start = time.monotonic()
    podloga = teraz - timedelta(days=max(1, int(s.candles_history_days)))
    symbole = _hist_symbole(zrodlo)
    porcja = HIST_PORCJA[zrodlo]
    zapytania = 0
    wynik: dict[str, dict] = {}

    def koniec() -> bool:
        return time.monotonic() - start >= budzet_s or zapytania >= HIST_ZAPYTAN

    session = SessionLocal()
    try:
        for coin in sorted(markets.SAMPLED):
            if coin not in symbole:
                continue
            st = wynik[coin] = {"gaps": 0, "rows": 0, "done": False}
            # 1) dziury z ostatniej doby (przerwa crona, zimny start)
            for dziura_koniec, brak in _dziury(session, coin, teraz - timedelta(days=1), teraz):
                if koniec():
                    break
                zapytania += 1
                sw = _hist_swiece(coin, dziura_koniec, min(brak, porcja), transport)
                if sw:
                    st["rows"] += _dopisz_brakujace(session, coin, sw)
                    st["gaps"] += 1
                    session.commit()
            if koniec():
                break
            # 2) historia wstecz od najstarszego wiersza
            klucz = HIST_KONIEC_KLUCZ + coin
            if session.get(AppSetting, klucz) is not None:
                st["done"] = True
                continue
            najstarszy = (session.query(func.min(TerminalCandle.ts))
                          .filter(TerminalCandle.coin == coin).scalar())
            if najstarszy is not None and najstarszy <= podloga:
                st["done"] = True
                continue
            zapytania += 1
            sw = _hist_swiece(coin, (najstarszy - timedelta(minutes=1)) if najstarszy else teraz, porcja, transport)
            if sw is None:
                continue
            nowe = [k for k in sw if k["ts"] >= podloga and (najstarszy is None or k["ts"] < najstarszy)]
            if not nowe:
                # Źródło nie ma starszych świec: zapamiętaj, żeby nie pytać co minutę.
                session.add(AppSetting(key=klucz, value=teraz.isoformat()))
                st["done"] = True
            else:
                st["rows"] += _dopisz_brakujace(session, coin, nowe)
            session.commit()
            if koniec():
                break
        return {"source": zrodlo, "markets": wynik, "requests": zapytania,
                "seconds": round(time.monotonic() - start, 1)}
    finally:
        session.close()


uzupelnij_z_metaapi = uzupelnij_historie


def cron_swiece(budzet_s: float) -> dict:
    """Przebieg crona: zamek, dociąganie historii (gdy skonfigurowane, do HIST_BUDZET_S),
    reszta budżetu na próbkowanie mid."""
    session = SessionLocal()
    try:
        if not _zajmij_przebieg(session, SWIECE_KLUCZ, SWIECE_ODSTEP_S):
            return {"skipped": True, "reason": "inny przebieg w toku"}
    finally:
        session.close()
    start = time.monotonic()
    # cTrader (gdy skonfigurowany) słucha ticków FX w osobnym wątku przez cały przebieg;
    # jego wiersze są ostateczne, więc próbki mid tych rynków ich nie nadpiszą.
    from . import ctrader_feed
    ct: dict = {}
    watek = None
    if ctrader_feed.skonfigurowany():
        import threading

        def _ct():
            try:
                ct.update(asyncio.run(ctrader_feed.sluchaj(max(5.0, budzet_s - 1.0))))
            except Exception as e:
                ct["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        watek = threading.Thread(target=_ct, daemon=True)
        watek.start()
    # Stare transakcje bota przenoszone na świece wykresu (jednorazowo, partiami).
    try:
        dopasowane = tradebot.dopasuj_historie()
    except Exception as e:  # pragma: no cover - baza
        dopasowane = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    hist = uzupelnij_historie(min(HIST_BUDZET_S, budzet_s / 2))
    out = probkuj_swiece(max(5.0, budzet_s - (time.monotonic() - start)), zajmij=False, feed=not watek)
    if watek:
        watek.join(timeout=5.0)
        out["ctrader"] = ct
    out["history"] = hist
    out["bot_trades"] = dopasowane
    return out


@router.get("/candles")
def api_candles(response: Response, symbol: str, interval: str = "1m", end: int | None = None, limit: int = 500):
    """Świece z próbkowanego mid dla rynku z `markets.PROBKOWANE`, złożone do żądanego
    interwału; inne rynki i interwały dzienne dostają pustą listę."""
    m = markets.get(symbol)
    krok = _SWIECE_MS.get(interval)
    if m is None or m.hl not in markets.PROBKOWANE or krok is None:
        return {"candles": []}
    if end is None:
        # Ogon wykresu odpytywany co 2 s przez każdą otwartą kartę: CDN Vercela oddaje
        # jedną odpowiedź na sekundę wszystkim, zamiast budzić funkcję na każde zapytanie.
        response.headers["Cache-Control"] = "public, max-age=0, s-maxage=1, stale-while-revalidate=1"
    limit = max(1, min(int(limit), 5000))
    koniec = int(end) if end else _ms(_now())
    od = datetime.fromtimestamp((koniec - krok * limit) / 1000, tz=timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        rows = (session.query(TerminalCandle)
                .filter(TerminalCandle.coin == m.hl, TerminalCandle.ts >= od,
                        TerminalCandle.ts <= datetime.fromtimestamp(koniec / 1000, tz=timezone.utc).replace(tzinfo=None))
                .order_by(TerminalCandle.ts).all())
    finally:
        session.close()
    out: list[dict] = []
    zamkniety_w_weekend = not markets.otwarty_w_weekend(m.hl)
    for r in rows:
        if zamkniety_w_weekend and tradebot.is_weekend(r.ts):
            continue
        t = (int(r.ts.replace(tzinfo=timezone.utc).timestamp() * 1000) // krok) * krok
        if out and out[-1]["timestamp"] == t:
            k = out[-1]
            k["high"], k["low"], k["close"] = max(k["high"], r.h), min(k["low"], r.l), r.c
        else:
            out.append({"timestamp": t, "open": r.o, "high": r.h, "low": r.l, "close": r.c, "volume": 0.0})
    wynik: dict = {"candles": out}
    if end is None:
        # Bid/ask brokera, po którym idą wypełnienia: terminal pokazuje z niego spread,
        # cenę w tickecie i mark, żeby ekran zgadzał się z wypełnieniem.
        from . import broker_quotes
        q = broker_quotes.kwoty([m.hl]).get(m.hl)
        if q is not None:
            wynik["quote"] = {"bid": q[0], "ask": q[1], "age": round(q[2], 1),
                              "live": q[2] <= broker_quotes.FILL_MAX_S}
    return wynik


@router.get("/quotes")
def api_quotes(response: Response):
    """Bid/ask brokera wszystkich rynków, które go mają (FX, metale, JPN225): pasek
    tickerów, wyszukiwarka i PnL na żywo w terminalu liczą z tego samego co wypełnienia."""
    from . import broker_quotes
    response.headers["Cache-Control"] = "public, max-age=0, s-maxage=1, stale-while-revalidate=1"
    coins = [m.hl for m in markets.MARKETS]
    return {"quotes": {c: {"bid": b, "ask": a, "live": wiek <= broker_quotes.FILL_MAX_S}
                       for c, (b, a, wiek) in broker_quotes.kwoty(coins).items() if wiek <= broker_quotes.MARK_MAX_S}}


@router.get("/weekend-close")
def api_weekend_close(symbol: str, response: Response):
    """Cena z zamknięcia tygodnia dla rynku zamkniętego w weekend — ta, po której
    serwer wycenia pozycje (`_cena_weekendowa`). Terminal pokazuje ją zamiast żywej
    ceny Hyperliquid, który notuje złoto czy indeksy 24/7: bez tego wykres stał na
    piątku, a cena obok szła dalej i wyglądało to na zepsuty feed."""
    m = markets.get(symbol)
    if not m:
        raise HTTPException(404, "Unknown market")
    teraz = _now()
    if m.cls == "crypto" or not tradebot.is_weekend(teraz):
        return {"symbol": m.sym, "closed": False, "price": None}
    cena = _cena_weekendowa(m.hl, teraz)
    if cena is not None:
        response.headers["Cache-Control"] = "public, max-age=60, s-maxage=300"
    return {"symbol": m.sym, "closed": True, "price": cena}


@router.get("/markets")
def api_markets():
    return {"markets": markets.public_list(), "fee_pct": round(FEE_PCT * 100, 3),
            "max_slippage_pct": MAX_SLIPPAGE * 100, "weekend": tradebot.is_weekend(),
            "server_utc_offset_h": settings.server_utc_offset_hours}


# --- logowanie danymi MT5 -----------------------------------------------------
PROBY_LOGIN, PROBY_IP, PROBY_OKNO_MIN = 8, 40, 15
LOGOWANIA_DNI = 365


class LoginIn(BaseModel):
    login: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=64)
    server: str = Field(min_length=1, max_length=64)
    device: str | None = Field(default=None, max_length=32)


def _ip(request: Request) -> str | None:
    """Adres klienta. Na Vercelu `x-real-ip`/`x-vercel-forwarded-for` ustawia platforma;
    lewy wpis `x-forwarded-for` klient mógłby sobie dopisać sam."""
    h = request.headers
    ip = h.get("x-real-ip") or h.get("x-vercel-forwarded-for") or h.get("x-forwarded-for") \
        or (request.client.host if request.client else "")
    return ip.split(",")[0].strip()[:64] or None


def _geo(request: Request) -> dict:
    h = request.headers
    kraj = (h.get("x-vercel-ip-country") or "").strip().upper()
    return {"country": kraj if len(kraj) == 2 and kraj.isalpha() and kraj != "XX" else None,
            "region": unquote(h.get("x-vercel-ip-country-region") or "")[:64] or None,
            "city": unquote(h.get("x-vercel-ip-city") or "")[:80] or None}


def _zapisz_probe(session, request: Request, login: str, device: str | None, acc: Account | None) -> TerminalLogin:
    wpis = TerminalLogin(login=login[:64], account_id=acc.id if acc else None,
                         trader_id=acc.trader_id if acc else None, ok=acc is not None, ip=_ip(request),
                         user_agent=(request.headers.get("user-agent") or "")[:255] or None,
                         device_id=device, last_seen_at=_now() if acc else None, **_geo(request))
    session.add(wpis)
    session.commit()
    return wpis


def _limit_prob(session, login: str, ip: str | None) -> None:
    if _TEMPO_OFF:
        return
    od = _now() - timedelta(minutes=PROBY_OKNO_MIN)
    baza = session.query(TerminalLogin).filter(TerminalLogin.ok.is_(False), TerminalLogin.created_at >= od)
    if baza.filter(TerminalLogin.login == login).count() >= PROBY_LOGIN \
            or (ip and baza.filter(TerminalLogin.ip == ip).count() >= PROBY_IP):
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")


@router.post("/login")
def api_login(payload: LoginIn, request: Request):
    """Logowanie danymi MT5 z maila po zakupie. Konto PTF nie jest tu potrzebne,
    a hasło do dashboardu tu nie działa."""
    login = payload.login.strip()
    device = "".join(z for z in (payload.device or "") if z.isalnum())[:32] or None
    session = SessionLocal()
    try:
        _limit_prob(session, login, _ip(request))
        # Login nie ma constraintu unique, więc para login + hasło rozstrzyga o koncie.
        trafione = [a for a in session.query(Account).filter(Account.platform_login == login).all()
                    if a.trader_id and a.platform_password
                    and (a.platform_server or "").strip().lower() == payload.server.strip().lower()
                    and secrets.compare_digest(a.platform_password.encode(), payload.password.encode())]
        trafione.sort(key=lambda a: _blokada_handlu(a) is not None)
        acc = trafione[0] if trafione else None
        if acc is None:
            _zapisz_probe(session, request, login, device, None)
            raise HTTPException(401, "Wrong login, password or server")
        if acc.terminal_blocked:
            raise HTTPException(403, "Terminal access for this account is paused. Contact support.")
        wpis = _zapisz_probe(session, request, login, device, acc)
        return {"token": auth.make_terminal_token(acc.id, acc.platform_password, sid=wpis.id),
                "account": _konto_dict(acc)}
    finally:
        session.close()


@router.post("/logout")
def api_logout(authorization: str | None = Header(default=None)):
    dane = auth.parse_terminal_token((authorization or "").split(" ", 1)[-1].strip())
    if dane and dane.get("sid"):
        session = SessionLocal()
        try:
            wpis = session.get(TerminalLogin, int(dane["sid"]))
            if wpis is not None and wpis.revoked_at is None:
                wpis.revoked_at = _now()
                session.commit()
        finally:
            session.close()
    return {"ok": True}


@router.get("/accounts")
def api_accounts(w: Who = Depends(who)):
    session = SessionLocal()
    try:
        return {"accounts": [_konto_dict(session.get(Account, w.account_id))]}
    finally:
        session.close()


@router.get("/state")
def api_state(account_id: int | None = None, w: Who = Depends(who)):
    def run(session):
        acc = _konto(session, w, account_id)
        if acc.terminal_open:
            przed = _stan_ksiegi(session, acc)
            poz, marks, dni = sync(session, acc)
            po = _stan_ksiegi(session, acc)
            ostatnia = acc.terminal_eval_at
            if ostatnia is not None and ostatnia.tzinfo is None:
                ostatnia = ostatnia.replace(tzinfo=timezone.utc)
            ocenic = (po != przed or ostatnia is None
                      or _now() - ostatnia > timedelta(seconds=EVAL_EVERY_S)
                      or _okno_rozstrzyga(acc, dni))
            session.flush()
            if ocenic and acc.terminal_used:
                _ocen(session, acc)
            session.commit()
        elif acc.bot_enabled:
            # Konto Trade BOT-a bez pozycji z terminala: nikt inny nie pcha go do przodu,
            # gdy trader wchodzi tylko danymi MT5 (portal i jego odczyty nie są potrzebne).
            ostatnia = acc.terminal_eval_at
            if ostatnia is not None and ostatnia.tzinfo is None:
                ostatnia = ostatnia.replace(tzinfo=timezone.utc)
            if ostatnia is None or _now() - ostatnia > timedelta(seconds=EVAL_EVERY_S):
                _ocen(session, acc)
                session.commit()
        poz = _open_positions(session, acc)
        marks = _marks(session, acc, poz, _now())
        return state_dict(session, acc, poz, marks)
    return _z_ponowieniem(run)


# Liczby z JSON-a: bez Infinity/NaN (json.loads je przepuszcza, a NaN w saldzie
# psuje każdy kolejny /state) i z rozsądnym sufitem.
_LICZBA = dict(allow_inf_nan=False, lt=1e12)


class OrderIn(BaseModel):
    account_id: int | None = None
    symbol: str
    side: str = Field(pattern="^(buy|sell)$")
    kind: str = Field(default="market", pattern="^(market|limit|stop|stop_limit)$")
    qty: float = Field(gt=0, **_LICZBA)
    price: float | None = Field(default=None, gt=0, **_LICZBA)
    limit_price: float | None = Field(default=None, gt=0, **_LICZBA)   # stop_limit
    expires_at: datetime | None = None       # oczekujące: NULL = do odwołania
    leverage: float | None = None      # ignorowane: dźwignia jest z góry ustalona dla rynku
    tp: float | None = Field(default=None, ge=0, **_LICZBA)
    sl: float | None = Field(default=None, ge=0, **_LICZBA)
    reduce_only: bool = False
    max_slippage_pct: float = Field(default=MAX_SLIPPAGE * 100, gt=0, le=10, allow_inf_nan=False)


MAX_WAZNOSC = timedelta(days=90)


def _termin_wygasniecia(kiedy: datetime | None, teraz: datetime) -> datetime | None:
    """Data wygaśnięcia z klienta (bez strefy = UTC). Przeszłość i ponad 90 dni = 400."""
    if kiedy is None:
        return None
    kiedy = kiedy.astimezone(timezone.utc) if kiedy.tzinfo else kiedy.replace(tzinfo=timezone.utc)
    if kiedy <= teraz + timedelta(seconds=30):
        raise HTTPException(400, "Expiry must be in the future.")
    if kiedy > teraz + MAX_WAZNOSC:
        raise HTTPException(400, "Expiry can be at most 90 days ahead.")
    return kiedy


@router.post("/orders")
def api_order(payload: OrderIn, w: Who = Depends(who_trade)):
    if _zlecenia_wstrzymane() and not payload.reduce_only:
        raise HTTPException(503, "New orders are paused for maintenance. You can still manage open positions.")
    m = markets.get(payload.symbol)
    if m is None:
        raise HTTPException(404, "Unknown market")
    lev = float(m.max_lev)      # trader nie wybiera dźwigni — ta z klienta nie ma znaczenia
    tp = payload.tp or None
    sl = payload.sl or None

    def run(session):
        acc = _konto(session, w, payload.account_id)
        powod = _blokada_handlu(acc)
        if powod:
            raise HTTPException(409, powod)
        bylo_otwarte = bool(acc.terminal_open)
        if bylo_otwarte:
            _przeglad_przed_akcja(session, acc)
        teraz = _now()
        if payload.kind == "market" and _zamrozony(m, _ms(teraz)):
            # W weekend pozycję na tym rynku zamyka tylko „Close" — po cenie z piątku.
            # Zlecenie rynkowe wypełniłoby się po żywej księdze Hyperliquid.
            raise HTTPException(409, "Market closed for the weekend. Close the position from the Positions tab.")
        if any(t.symbol == m.sym and t.venue == tradebot.OGON for t in _open_positions(session, acc)):
            raise HTTPException(409, "This market has an open managed position. Close it first.")
        if not payload.reduce_only:
            zamk = market_closed(m, acc, teraz)
            if zamk:
                raise HTTPException(409, zamk)
        qty = round(payload.qty, m.qty_dec + 3)
        if payload.reduce_only:
            przeciwne = _przeciwne(session, acc, m, payload.side)
            if not przeciwne:
                raise HTTPException(409, "Reduce-only order has no opposite position to close.")
            razem = sum(t.qty or 0.0 for t in przeciwne)
            qty = min(qty, razem)       # poślizg liczony na tym, co naprawdę się zamknie
            # Zamknięcie wszystkiego przechodzi zawsze (resztki sprzed limitu). Inaczej
            # sprawdzamy krok i resztę pozycji, którą zlecenie zamknie tylko częściowo.
            if abs(qty - razem) > EPS:
                zostaje, reszta = None, qty
                for t in przeciwne:
                    if reszta < (t.qty or 0.0) - EPS:
                        zostaje = markets.lots(m, (t.qty or 0.0) - reszta)
                        break
                    reszta -= t.qty or 0.0
                _wolumen_ok(m, qty, zostaje)
        else:
            _wolumen_ok(m, qty)
        if payload.kind == "market":
            vwap, mid, slip = _vwap(m, payload.side, qty, payload.max_slippage_pct / 100)
            _tp_sl_ok(payload.side, vwap, tp, sl)
            if not payload.reduce_only:
                _check_open(session, acc, m, payload.side, qty, vwap, lev)
            z = TerminalOrder(account_id=acc.id, symbol=m.sym, side=payload.side, kind="market", qty=qty,
                              leverage=lev, tp=tp, sl=sl, reduce_only=payload.reduce_only,
                              created_at=teraz)
            session.add(z)
            p = _fill(session, acc, m, payload.side, qty, vwap, lev, tp, sl,
                      payload.reduce_only, teraz, slip)
            session.flush()
            z.status, z.done_at, z.fill_price = "filled", teraz, vwap
            z.trade_id = p.id if p is not None else None
        else:
            if not payload.price:
                raise HTTPException(400, "Set a price for this order.")
            try:
                mid = markets.mids({m.hl}).get(m.hl)
            except Exception:
                mid = None
            if mid is None:
                raise HTTPException(503, "No price for this market right now.")
            if payload.kind in ("stop", "stop_limit") and ((payload.side == "buy" and payload.price <= mid)
                                                         or (payload.side == "sell" and payload.price >= mid)):
                raise HTTPException(400, "Stop price is already crossed. Use a market order.")
            limit_px = None
            if payload.kind == "stop_limit":
                limit_px = payload.limit_price
                if not limit_px:
                    raise HTTPException(400, "Set a limit price for the stop-limit order.")
            wygasa = _termin_wygasniecia(payload.expires_at, teraz)
            if payload.kind == "limit" and ((payload.side == "buy" and payload.price >= mid)
                                            or (payload.side == "sell" and payload.price <= mid)):
                raise HTTPException(400, "Limit price is at or through the market. Use a market order.")
            wejscie = limit_px or payload.price
            _tp_sl_ok(payload.side, wejscie, tp, sl)
            if not payload.reduce_only:
                _check_open(session, acc, m, payload.side, qty, wejscie, lev)
            session.add(TerminalOrder(account_id=acc.id, symbol=m.sym, side=payload.side, kind=payload.kind,
                                      qty=qty, price=payload.price, limit_price=limit_px, leverage=lev, tp=tp, sl=sl,
                                      reduce_only=payload.reduce_only, created_at=teraz, expires_at=wygasa))
        acc.terminal_used = True
        acc.terminal_open = True
        if not bylo_otwarte:
            # Nic nie było otwarte, więc nie ma czego przeglądać wstecz. Stary
            # znacznik kazałby przeglądowi wycenić nową pozycję na świecach sprzed jej otwarcia.
            acc.terminal_sync_at = acc.terminal_candle_at = teraz
        session.flush()
        _ocen(session, acc)
        session.commit()
        session.refresh(acc)
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


@router.delete("/orders/{order_id}")
def api_cancel(order_id: int, account_id: int | None = None, w: Who = Depends(who_trade)):
    def run(session):
        acc = _konto(session, w, account_id)
        # Najpierw przegląd: zlecenie, które rynek już przeciął, jest wypełnione,
        # a nie do anulowania. Przegląd zapisuje też konto (row_version), więc
        # równoległe wypełnienie i anulowanie nie nadpiszą się po cichu.
        if acc.terminal_open:
            _przeglad_przed_akcja(session, acc)
        z = session.get(TerminalOrder, order_id)
        if z is None or z.account_id != acc.id:
            raise HTTPException(404, "Order not found")
        if z.status != "open":
            _zapisz_i_odmow(session, acc, 409, "This order is no longer open (it was filled or cancelled).")
        z.status, z.done_at, z.note = "cancelled", _now(), "Cancelled by you"
        acc.terminal_open = bool(_open_positions(session, acc) or
                                 [o for o in _open_orders(session, acc) if o.id != z.id])
        session.commit()
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


class CloseIn(BaseModel):
    account_id: int | None = None
    qty: float | None = Field(default=None, gt=0, **_LICZBA)
    max_slippage_pct: float = Field(default=MAX_SLIPPAGE * 100, gt=0, le=10, allow_inf_nan=False)


def _zamknij_rynkowo(session, acc: Account, pos: Trade, qty: float, max_slip: float) -> None:
    m = markets.get(pos.symbol)
    strona = "sell" if pos.side == "buy" else "buy"
    teraz = _now()
    if _zamrozony(m, _ms(teraz)):
        px = _cena_weekendowa(m.hl, teraz)
        if px is None:
            raise HTTPException(503, "No price for this market right now.")
    else:
        px, _, _ = _vwap(m, strona, qty, max_slip)
    session.add(TerminalOrder(account_id=acc.id, symbol=m.sym, side=strona, kind="market", qty=qty,
                              leverage=pos.leverage or 1.0, reduce_only=True, status="filled",
                              created_at=teraz, done_at=teraz, fill_price=px, trade_id=pos.id))
    _close_part(session, acc, pos, qty, px, "close" if qty >= (pos.qty or 0) - EPS else "reduce", teraz)


@router.post("/positions/{trade_id}/close")
def api_close(trade_id: int, payload: CloseIn, w: Who = Depends(who_trade)):
    def run(session):
        acc = _konto(session, w, payload.account_id)
        if acc.status not in TRADABLE:
            raise HTTPException(409, "This account is closed for trading.")
        _przeglad_przed_akcja(session, acc)
        pos = session.get(Trade, trade_id)
        if pos is None or pos.account_id != acc.id or (pos.source != "terminal" and pos.venue != tradebot.OGON):
            raise HTTPException(404, "Position not found")
        if pos.status != "open":
            _zapisz_i_odmow(session, acc, 409, "Position already closed")
        qty = min(payload.qty or pos.qty or 0.0, pos.qty or 0.0)
        if pos.venue == tradebot.OGON and qty < (pos.qty or 0.0) - EPS:
            raise HTTPException(400, "A managed position closes in full.")
        mp = markets.get(pos.symbol)
        if mp is not None and qty < (pos.qty or 0.0) - EPS:
            _wolumen_ok(mp, qty, markets.lots(mp, (pos.qty or 0.0) - qty))
        _zamknij_rynkowo(session, acc, pos, qty, payload.max_slippage_pct / 100)
        acc.terminal_open = bool(_open_positions(session, acc) or _open_orders(session, acc))
        session.flush()
        _ocen(session, acc)
        session.commit()
        session.refresh(acc)
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


class AllIn(BaseModel):
    account_id: int | None = None


@router.post("/close-all")
def api_close_all(payload: AllIn, w: Who = Depends(who_trade)):
    def run(session):
        acc = _konto(session, w, payload.account_id)
        if acc.status not in TRADABLE:
            raise HTTPException(409, "This account is closed for trading.")
        _przeglad_przed_akcja(session, acc)
        for pos in _open_positions(session, acc):
            _zamknij_rynkowo(session, acc, pos, pos.qty or 0.0, 0.05)
        acc.terminal_open = bool(_open_orders(session, acc))
        session.flush()
        _ocen(session, acc)
        session.commit()
        session.refresh(acc)
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


@router.post("/cancel-all")
def api_cancel_all(payload: AllIn, w: Who = Depends(who_trade)):
    def run(session):
        acc = _konto(session, w, payload.account_id)
        if acc.terminal_open:
            _przeglad_przed_akcja(session, acc)
        teraz = _now()
        for z in _open_orders(session, acc):
            z.status, z.done_at, z.note = "cancelled", teraz, "Cancelled by you"
        acc.terminal_open = bool(_open_positions(session, acc))
        session.commit()
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


class TpSlIn(BaseModel):
    account_id: int | None = None
    tp: float | None = Field(default=None, ge=0, **_LICZBA)
    sl: float | None = Field(default=None, ge=0, **_LICZBA)
    trail: float | None = Field(default=None, ge=0, **_LICZBA)


@router.post("/positions/{trade_id}/break-even")
def api_break_even(trade_id: int, payload: AllIn, w: Who = Depends(who_trade)):
    """SL na cenę wejścia. Tylko na zysku: inaczej stop od razu leżałby po złej stronie ceny."""
    def run(session):
        acc = _konto(session, w, payload.account_id)
        if acc.terminal_open:
            _przeglad_przed_akcja(session, acc)
        pos = session.get(Trade, trade_id)
        if pos is None or pos.account_id != acc.id or (pos.source != "terminal" and pos.venue != tradebot.OGON):
            raise HTTPException(404, "Position not found")
        if pos.status != "open":
            _zapisz_i_odmow(session, acc, 409, "Position already closed")
        m = markets.get(pos.symbol)
        mid = markets.mids({m.hl}).get(m.hl)
        if not mid or (pos.side == "buy" and mid <= pos.open_price) or (pos.side == "sell" and mid >= pos.open_price):
            raise HTTPException(400, "The position must be in profit to move the stop to break-even.")
        pos.sl, pos.tpsl_at = pos.open_price, _now()
        session.commit()
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


class OrderMoveIn(BaseModel):
    account_id: int | None = None
    price: float = Field(gt=0, **_LICZBA)


@router.patch("/orders/{order_id}")
def api_move_order(order_id: int, payload: OrderMoveIn, w: Who = Depends(who_trade)):
    """Nowa cena oczekującego zlecenia (przeciągnięcie linii na wykresie)."""
    def run(session):
        acc = _konto(session, w, payload.account_id)
        if acc.terminal_open:
            _przeglad_przed_akcja(session, acc)
        z = session.get(TerminalOrder, order_id)
        if z is None or z.account_id != acc.id:
            raise HTTPException(404, "Order not found")
        if z.status != "open":
            _zapisz_i_odmow(session, acc, 409, "This order is no longer open.")
        m = markets.get(z.symbol)
        mid = markets.mids({m.hl}).get(m.hl)
        if not mid:
            raise HTTPException(503, "No price for this market right now.")
        # Stop-limit przed wyzwoleniem przesuwa się jak stop (limit jedzie z nim o tyle samo),
        # po wyzwoleniu jak limit.
        jak = "limit" if z.kind == "limit" or (z.kind == "stop_limit" and z.triggered_at) else "stop"
        if jak == "stop" and ((z.side == "buy" and payload.price <= mid) or (z.side == "sell" and payload.price >= mid)):
            raise HTTPException(400, "Stop price is already crossed. Use a market order.")
        if jak == "limit" and ((z.side == "buy" and payload.price >= mid) or (z.side == "sell" and payload.price <= mid)):
            raise HTTPException(400, "Limit price is at or through the market. Use a market order.")
        if z.kind == "stop_limit":
            nowy_limit = payload.price if z.triggered_at else z.limit_price + payload.price - z.price
            if nowy_limit <= 0:
                raise HTTPException(400, "Limit price must be above zero.")
        wejscie = nowy_limit if z.kind == "stop_limit" else payload.price
        _tp_sl_ok(z.side, wejscie, z.tp, z.sl)
        if not z.reduce_only:
            _check_open(session, acc, m, z.side, z.qty, wejscie, float(z.leverage or m.max_lev))
        # Czas złożenia = teraz: starsze świece nie mogą wypełnić zlecenia po nowej cenie.
        if z.kind == "stop_limit":
            z.limit_price = nowy_limit
            if not z.triggered_at:
                z.price = payload.price
        else:
            z.price = payload.price
        z.created_at = _now()
        session.commit()
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


ZGODA_WERSJA = "2026-11"


class ManagedIn(BaseModel):
    account_id: int | None = None
    accept: bool


@router.post("/managed-consent")
def api_managed_consent(payload: ManagedIn, request: Request, w: Who = Depends(who_trade)):
    """Zgodę daje i cofa sam klient, w swojej sesji (podgląd admina odpada w `who_trade`).
    Po cofnięciu otwarta końcówka dochodzi do końca, nowa już nie startuje."""
    session = SessionLocal()
    try:
        acc = _konto(session, w, payload.account_id)
        acc.managed_consent_at = _now() if payload.accept else None
        acc.managed_consent_ip = _ip(request) if payload.accept else None
        acc.managed_consent_version = ZGODA_WERSJA if payload.accept else None
        session.commit()
        return {"ok": True, "managed_consent": _iso(acc.managed_consent_at)}
    finally:
        session.close()


@router.get("/history")
def api_history(account_id: int | None = None, limit: int = 2000, w: Who = Depends(who)):
    """Pełna historia do raportu konta i eksportu (state oddaje tylko ostatnie 100)."""
    session = SessionLocal()
    try:
        acc = _konto(session, w, account_id)
        zamk = _zamkniete(session, acc).limit(min(limit, 5000)).all()
        return {"history": [_closed_dict(t, bool(acc.managed_consent_at)) for t in zamk], "initial_balance": acc.initial_balance}
    finally:
        session.close()


class NoteIn(BaseModel):
    account_id: int | None = None
    note: str = Field(default="", max_length=500)


@router.put("/trades/{trade_id}/note")
def api_note(trade_id: int, payload: NoteIn, w: Who = Depends(who_trade)):
    session = SessionLocal()
    try:
        acc = _konto(session, w, payload.account_id)
        t = session.get(Trade, trade_id)
        if t is None or t.account_id != acc.id:
            raise HTTPException(404, "Trade not found")
        t.journal = payload.note.strip() or None
        session.commit()
        return {"ok": True, "note": t.journal}
    finally:
        session.close()


@router.patch("/positions/{trade_id}")
def api_tpsl(trade_id: int, payload: TpSlIn, w: Who = Depends(who_trade)):
    def run(session):
        acc = _konto(session, w, payload.account_id)
        # Najpierw przegląd świecami: SL, który rynek już trafił, zamyka pozycję —
        # nie da się go przesunąć po fakcie, patrząc na knot na wykresie.
        if acc.terminal_open:
            _przeglad_przed_akcja(session, acc)
        pos = session.get(Trade, trade_id)
        if pos is None or pos.account_id != acc.id or (pos.source != "terminal" and pos.venue != tradebot.OGON):
            raise HTTPException(404, "Position not found")
        if pos.status != "open":
            _zapisz_i_odmow(session, acc, 409, "Position already closed")
        m = markets.get(pos.symbol)
        try:
            mid = markets.mids({m.hl}).get(m.hl) or pos.open_price
        except Exception:
            mid = pos.open_price
        tp = payload.tp or None
        sl = payload.sl or None
        if "trail" in payload.model_fields_set:
            pos.trail = payload.trail or None
            if pos.trail:
                start = mid - pos.trail if pos.side == "buy" else mid + pos.trail
                lepszy = sl and ((pos.side == "buy" and sl > start) or (pos.side == "sell" and sl < start))
                sl = sl if lepszy else start
        elif sl is None:
            pos.trail = None        # bez SL nie ma czego podciągać
        _tp_sl_ok(pos.side, mid, tp, sl)
        pos.tp, pos.sl, pos.tpsl_at = tp, sl, _now()
        session.commit()
        poz = _open_positions(session, acc)
        return state_dict(session, acc, poz, _marks(session, acc, poz, _now()))
    return _z_ponowieniem(run)


# --------------------------------------------------------------------------- #
#  Panel admina: zakładka Built-in Terminal                                    #
# --------------------------------------------------------------------------- #
admin_router = APIRouter(prefix="/api/admin/terminal", dependencies=[Depends(auth.require_admin)])
KLUCZ_WSTRZYMANE = "terminal_orders_paused"
OKNO_FLAG_DNI = 30
MAX_URZADZEN = 2


def _zlecenia_wstrzymane() -> bool:
    session = SessionLocal()
    try:
        wpis = session.get(AppSetting, KLUCZ_WSTRZYMANE)
        return bool(wpis and wpis.value == "1")
    finally:
        session.close()


def _urzadzenie(ua: str | None) -> str:
    ua = ua or ""
    przegl = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                                  ("Safari/", "Safari")) if k in ua), "Browser")
    sys_ = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS", "macOS"),
                                ("Windows", "Windows"), ("Linux", "Linux")) if k in ua), "unknown OS")
    return f"{przegl} on {sys_}"


def _login_dict(w: TerminalLogin) -> dict:
    return {"id": w.id, "login": w.login, "account_id": w.account_id, "ok": bool(w.ok), "ip": w.ip,
            "country": w.country, "region": w.region, "city": w.city, "device": _urzadzenie(w.user_agent),
            "device_id": (w.device_id or "")[:6] or None, "at": _iso(w.created_at), "last_seen": _iso(w.last_seen_at),
            "revoked": w.revoked_at is not None}


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t


def _flagi(acc: Account, tr: Trader | None, wpisy: list[TerminalLogin], ip_traderow: dict[str, set[int]]) -> list[dict]:
    """Sygnały dla admina. Niczego nie blokują: VPN albo wyjazd wyglądają tak samo."""
    flagi = []
    od = _now() - timedelta(days=OKNO_FLAG_DNI)
    nowe = [w for w in wpisy if _utc(w.created_at) >= od]
    kraje = {w.country for w in nowe if w.country}
    znane = {k for k in ((tr.signup_country, tr.last_login_country) if tr else ()) if k}
    if znane and kraje - znane:
        flagi.append({"key": "country", "label": "Country differs from portal",
                      "detail": f"Terminal {', '.join(sorted(kraje))}, portal {', '.join(sorted(znane))}"})
    if len(kraje) > 1:
        flagi.append({"key": "countries", "label": f"{len(kraje)} countries in {OKNO_FLAG_DNI} days",
                      "detail": ", ".join(sorted(kraje))})
    urzadzenia = {w.device_id for w in nowe if w.device_id}
    # Dodatek Copytrading wprost pozwala na wiele urządzeń (regulamin, sekcja 6).
    if len(urzadzenia) > MAX_URZADZEN and not acc.copytrading:
        flagi.append({"key": "devices", "label": f"{len(urzadzenia)} devices in {OKNO_FLAG_DNI} days", "detail": ""})
    inni = set().union(*(ip_traderow.get(w.ip, set()) for w in nowe if w.ip), set()) - {acc.trader_id}
    if inni:
        flagi.append({"key": "shared_ip", "label": "IP shared with another trader",
                      "detail": "Trader ID " + ", ".join(map(str, sorted(inni)))})
    return flagi


@admin_router.get("/overview")
def admin_overview():
    session = SessionLocal()
    try:
        wpisy = (session.query(TerminalLogin)
                 .filter(TerminalLogin.ok.is_(True), TerminalLogin.created_at >= _now() - timedelta(days=OKNO_FLAG_DNI))
                 .order_by(TerminalLogin.id.desc()).all())
        po_koncie: dict[int, list[TerminalLogin]] = {}
        ip_traderow: dict[str, set[int]] = {}
        for w in wpisy:
            po_koncie.setdefault(w.account_id, []).append(w)
            if w.ip:
                ip_traderow.setdefault(w.ip, set()).add(w.trader_id)
        konta = (session.query(Account).filter(Account.platform_login.isnot(None), Account.trader_id.isnot(None))
                 .order_by(Account.id.desc()).limit(1000).all())
        traderzy = {t.id: t for t in session.query(Trader).filter(Trader.id.in_({a.trader_id for a in konta})).all()}
        pula = {p.claimed_by_account_id: p for p in session.query(PoolAccount)
                .filter(PoolAccount.claimed_by_account_id.isnot(None)).all()}
        otwarte: dict[int, int] = {}
        for (aid,) in session.query(Trade.account_id).filter(Trade.status == "open", or_(Trade.source == "terminal", Trade.venue == tradebot.OGON)).all():
            otwarte[aid] = otwarte.get(aid, 0) + 1
        ostatnie = dict(session.query(TerminalLogin.account_id, func.max(TerminalLogin.id))
                        .filter(TerminalLogin.ok.is_(True)).group_by(TerminalLogin.account_id).all())
        ost_wpisy = {w.account_id: w for w in session.query(TerminalLogin)
                     .filter(TerminalLogin.id.in_(ostatnie.values())).all()} if ostatnie else {}
        wiersze = []
        for a in konta:
            tr, moje, ost, p = traderzy.get(a.trader_id), po_koncie.get(a.id, []), ost_wpisy.get(a.id), pula.get(a.id)
            wiersze.append({
                "id": a.id, "login": a.platform_login, "server": a.platform_server, "size": a.initial_balance,
                # Hasła MT5 dla admina (właściciel, 2026-11-06): to samo, co w puli i w portalu klienta.
                "password": a.platform_password, "investor_password": a.platform_investor_password,
                "phase": a.phase, "status": a.status, "balance": round(float(a.balance or 0.0), 2),
                "equity": round(float(a.equity or 0.0), 2), "open_positions": otwarte.get(a.id, 0),
                "blocked": bool(a.terminal_blocked), "bot": bool(a.bot_enabled), "managed_consent": _iso(a.managed_consent_at), "used": bool(a.terminal_used),
                "trader": {"id": a.trader_id, "name": tr.full_name if tr else None, "email": tr.email if tr else None,
                           "signup_country": tr.signup_country if tr else None,
                           "portal_country": tr.last_login_country if tr else None},
                "pool": {"id": p.id, "simulated": bool(p.simulated)} if p else None,
                "pool_mismatch": bool(p and (p.claimed_by_trader_id != a.trader_id
                                             or p.platform_login != a.platform_login)),
                "last_login": _login_dict(ost) if ost else None, "logins_30d": len(moje),
                "flags": _flagi(a, tr, moje, ip_traderow),
            })
        wiersze.sort(key=lambda r: (not r["flags"], not r["last_login"], -r["id"]))
        doba = _now() - timedelta(days=1)
        logi = session.query(TerminalLogin).filter(TerminalLogin.created_at >= doba)
        return {"accounts": wiersze, "orders_paused": _zlecenia_wstrzymane(), "stats": {
            "accounts": len(wiersze), "signed_in": sum(1 for r in wiersze if r["last_login"]),
            "flagged": sum(1 for r in wiersze if r["flags"]), "blocked": sum(1 for r in wiersze if r["blocked"]),
            "open_positions": sum(otwarte.values()),
            "logins_24h": logi.filter(TerminalLogin.ok.is_(True)).count(),
            "failed_24h": logi.filter(TerminalLogin.ok.is_(False)).count()}}
    finally:
        session.close()


@admin_router.get("/logins")
def admin_logins(account_id: int | None = None, failed: bool = False, limit: int = 200):
    session = SessionLocal()
    try:
        q = session.query(TerminalLogin)
        if account_id:
            q = q.filter(TerminalLogin.account_id == account_id)
        if failed:
            q = q.filter(TerminalLogin.ok.is_(False))
        return {"logins": [_login_dict(w) for w in q.order_by(TerminalLogin.id.desc()).limit(min(limit, 500)).all()]}
    finally:
        session.close()


def zrodlo_transakcji(t: Trade) -> str:
    """Kto otworzył pozycję: trader w terminalu, Trade BOT (ukryty plan, transakcja na
    wykresie albo syntetyczna) czy końcówka planu pokazana klientowi jako Managed."""
    if t.venue == tradebot.OGON:
        return "managed"
    if t.source == "terminal":
        return "terminal"
    if t.venue == tradebot.PLAN:
        return "bot_plan"
    return "bot"


@admin_router.get("/trades")
def admin_trades(account_id: int | None = None, source: str | None = None, status: str | None = None,
                 limit: int = 300):
    """Transakcje i pozycje z kont terminala z ich źródłem — do sprawdzenia, czy pozycję
    otworzył trader, bot, czy to końcówka Managed. Otwarte najpierw, potem najnowsze."""
    session = SessionLocal()
    try:
        q = session.query(Trade, Account.login).join(Account, Account.id == Trade.account_id)
        if account_id:
            q = q.filter(Trade.account_id == account_id)
        if status in ("open", "closed"):
            q = q.filter(Trade.status == status)
        if source == "terminal":
            q = q.filter(Trade.source == "terminal", or_(Trade.venue.is_(None), Trade.venue != tradebot.OGON))
        elif source == "managed":
            q = q.filter(Trade.venue == tradebot.OGON)
        elif source == "bot":
            q = q.filter(Trade.source != "terminal", or_(Trade.venue.is_(None), Trade.venue != tradebot.OGON))
        rows = (q.order_by((Trade.status == "open").desc(), Trade.id.desc()).limit(min(max(limit, 1), 1000)).all())
        out = []
        for t, login in rows:
            m = markets.get(t.symbol)
            out.append({"id": t.id, "account_id": t.account_id, "login": login, "symbol": t.symbol, "side": t.side,
                        "lots": round(float(t.lots or 0.0), 4), "status": t.status, "source": zrodlo_transakcji(t),
                        "entry": t.open_price, "close": t.close_price, "pnl": round(float(t.pnl or 0.0), 2),
                        "plan_pnl": t.plan_pnl if t.venue == tradebot.PLAN else None,
                        "opened_at": _iso(t.opened_at), "closed_at": _iso(t.closed_at),
                        "plan_close_at": _iso(t.plan_close_at), "reason": t.close_reason,
                        "px_dec": m.px_dec if m else 5})
        return {"trades": out}
    finally:
        session.close()


class AdminBlockIn(BaseModel):
    blocked: bool


class AdminPauseIn(BaseModel):
    paused: bool


def _cofnij_sesje(session, account_id: int) -> int:
    return (session.query(TerminalLogin)
            .filter(TerminalLogin.account_id == account_id, TerminalLogin.ok.is_(True),
                    TerminalLogin.revoked_at.is_(None))
            .update({TerminalLogin.revoked_at: _now()}, synchronize_session=False))


@admin_router.post("/accounts/{account_id}/block")
def admin_block(account_id: int, payload: AdminBlockIn):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if acc is None:
            raise HTTPException(404, "Account not found")
        acc.terminal_blocked = payload.blocked
        if payload.blocked:
            _cofnij_sesje(session, account_id)
        session.commit()
        return {"ok": True, "blocked": payload.blocked}
    finally:
        session.close()


@admin_router.post("/accounts/{account_id}/sign-out")
def admin_sign_out(account_id: int):
    session = SessionLocal()
    try:
        n = _cofnij_sesje(session, account_id)
        session.commit()
        return {"ok": True, "signed_out": n}
    finally:
        session.close()


@admin_router.post("/accounts/{account_id}/view")
def admin_view(account_id: int):
    """Podgląd konta oczami klienta: bez handlu, 2 godziny, nie zapisuje się w logowaniach."""
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if acc is None or not acc.platform_password:
            raise HTTPException(404, "Account has no MT5 credentials")
        return {"token": auth.make_terminal_token(acc.id, acc.platform_password, imp=True)}
    finally:
        session.close()


@admin_router.post("/accounts/{account_id}/close-all")
def admin_close_all(account_id: int):
    """Zamyka każdą pozycję terminala po bieżącej cenie i anuluje zlecenia — narzędzie
    ryzyka admina (spór, podejrzenie manipulacji, awaria feedu). Powód `admin` widać
    w historii klienta; saldo i reguły idą tą samą drogą co przy zamknięciu z ticketu."""
    def run(session):
        acc = session.get(Account, account_id)
        if acc is None:
            raise HTTPException(404, "Account not found")
        n = flatten(session, acc, "admin")
        if n:
            _ocen(session, acc)
        session.commit()
        return {"ok": True, "closed": n}
    return _z_ponowieniem(run)


@admin_router.post("/orders-paused")
def admin_orders_paused(payload: AdminPauseIn):
    session = SessionLocal()
    try:
        wpis = session.get(AppSetting, KLUCZ_WSTRZYMANE)
        if wpis is None:
            session.add(AppSetting(key=KLUCZ_WSTRZYMANE, value="1" if payload.paused else "0"))
        else:
            wpis.value = "1" if payload.paused else "0"
        session.commit()
        return {"ok": True, "orders_paused": payload.paused}
    finally:
        session.close()


def wyczysc_logowania() -> dict:
    """Retencja z polityki prywatności: logowania starsze niż LOGOWANIA_DNI znikają."""
    session = SessionLocal()
    try:
        n = (session.query(TerminalLogin)
             .filter(TerminalLogin.created_at < _now() - timedelta(days=LOGOWANIA_DNI))
             .delete(synchronize_session=False))
        session.commit()
        return {"deleted": n}
    finally:
        session.close()
