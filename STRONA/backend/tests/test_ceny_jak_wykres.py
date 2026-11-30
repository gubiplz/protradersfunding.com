"""Ceny, po których terminal i portal liczą, mają być tymi, które trader widzi.

- SL/TP/zlecenia i cena weekendowa: świece brokera z `terminal_candles` zamiast Hyperliquida
  tam, gdzie są (jak na wykresie) — knot z cienkiej książki HL nie zamyka stopu.
- portal: dzień transakcji w czasie serwera (jak dzienna strata), nie w UTC.
- bot: zamknięcie bez świec stoi przy bieżącym midzie, nie przy cenie z tabeli."""
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import bot_ceny, main, markets, terminal, tradebot
from app.db import SessionLocal, init_db
from app.models import TerminalCandle


def test_swiece_1m_biora_swiece_brokera_tam_gdzie_sa(monkeypatch):
    init_db()
    t0 = datetime(2026, 11, 24, 10, 0)
    ms0 = int(t0.replace(tzinfo=timezone.utc).timestamp() * 1000)
    hl = [{"t": ms0 + i * 60_000, "o": 1.1, "h": 1.1005, "l": 1.0990, "c": 1.1} for i in range(3)]   # knot HL do 1.0990
    monkeypatch.setattr(markets, "candles_1m", lambda coin, a, b: [c for c in hl if a <= c["t"] <= b])
    s = SessionLocal()
    s.query(TerminalCandle).filter(TerminalCandle.coin == "xyz:EUR", TerminalCandle.ts >= t0,
                                   TerminalCandle.ts < t0 + timedelta(minutes=3)).delete()
    s.add(TerminalCandle(coin="xyz:EUR", ts=t0 + timedelta(minutes=1), o=1.1, h=1.1004, l=1.0998, c=1.1001, n=1))
    s.commit(); s.close()
    sw = terminal._swiece_1m("xyz:EUR", ms0, ms0 + 2 * 60_000)
    assert [c["t"] for c in sw] == [ms0, ms0 + 60_000, ms0 + 120_000]
    assert sw[1]["l"] == 1.0998            # broker, nie knot HL
    assert sw[0]["l"] == 1.0990            # minuta bez świecy brokera zostaje z HL
    # rynek bez feedu brokera: same świece Hyperliquida
    assert "BTC" not in markets.PROBKOWANE
    assert terminal._swiece_1m("BTC", ms0, ms0 + 2 * 60_000)[1]["l"] == 1.0990


def test_dzien_portalu_w_czasie_serwera(monkeypatch):
    monkeypatch.setattr(main.settings, "server_utc_offset_hours", 2)
    assert main._dzien_serwera(datetime(2026, 11, 29, 23, 30)) == "2026-11-30"
    assert main._dzien_serwera(datetime(2026, 11, 29, 21, 30)) == "2026-11-29"
    assert main._dzien_serwera(datetime(2026, 11, 29, 23, 30, tzinfo=timezone.utc)) == "2026-11-30"
    assert main._dzien_serwera(None) is None


def test_zamkniecie_bez_swiec_przy_biezacym_midzie(monkeypatch):
    monkeypatch.setattr(bot_ceny, "zamknij", lambda *a, **k: False)
    m = bot_ceny.rynek("XAUUSD")
    monkeypatch.setattr(markets, "mids", lambda coins: {m.hl: 3912.4})
    teraz = datetime(2026, 11, 25, 18, 0)
    tr = SimpleNamespace(id=7, symbol="XAUUSD", side="buy", lots=1.0, open_price=2385.0, close_price=None,
                         opened_at=teraz - timedelta(hours=10), plan_close_at=teraz - timedelta(hours=9),
                         closed_at=None, pnl=0.0, status="open", venue="plan")
    acc = SimpleNamespace(max_lots=None, bot_seed=1, bot_style="scalper", login="x")
    assert tradebot._zamknij_na_wykresie(None, acc, tr, 150.0, teraz)
    assert abs(tr.open_price - 3912.4) < 1 and abs(tr.close_price - 3912.4) < 20
    assert tr.status == "closed" and tr.venue is None
