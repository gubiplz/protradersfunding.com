"""Trade BOT a limit lotów konta.

1. Zamknięcie planu na świecach przed LIVE_CZEKAJ nie powiększa wolumenu (wcześniej bez
   sufitu: plan 1 lota na spokojnym rynku zamykał się jako ~68 lotów przy limicie 6).
2. Pozycja zarządzana (ogon) nie otwiera się, gdy trader zajął cały limit — 0,01 ponad
   limit oblewało konto regułą wolumenu."""
import asyncio
import random
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import bot_ceny, poller, tradebot
from app.db import SessionLocal
from app.feed import NullFeed
from app.models import Account, Trade
from tests.test_bot_ceny import _konto, _mid, _plan_na_ogon, _tick, _tr, zywe  # noqa: F401


def test_zamkniecie_przed_czekaj_nie_powieksza_wolumenu(monkeypatch):
    t0 = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    ms0 = int(t0.timestamp() * 1000)
    sw = [{"t": ms0 + i * 60000, "o": 1.10000, "h": 1.10030, "l": 1.09980, "c": 1.10000} for i in range(61)]
    monkeypatch.setattr(bot_ceny, "swiece", lambda coin, a, b, teraz_ms=None: ("1m", [c for c in sw if a - 60000 < c["t"] <= b]))
    tr = SimpleNamespace(id=1, symbol="EURUSD", lots=1.0, opened_at=t0, plan_close_at=t0 + timedelta(minutes=60),
                         side="buy", open_price=1.085, close_price=None, closed_at=None, pnl=0, status="open", venue="plan")
    acc = SimpleNamespace(max_lots=None, bot_seed=1, bot_style="scalper", login="x")
    tradebot._zamknij_na_wykresie(None, acc, tr, 2000.0, t0 + timedelta(minutes=61))
    assert tr.lots == 1.0


def test_ogon_nie_otwiera_sie_ponad_limit(zywe):
    _mid(zywe)
    aid, _h, _ = _konto("ogonlim" + uuid.uuid4().hex[:6])
    s = SessionLocal()
    acc = s.get(Account, aid)
    acc.terminal_used = acc.terminal_open = True
    teraz = datetime.now(timezone.utc).replace(tzinfo=None)
    s.add(Trade(account_id=aid, symbol="ETHUSD", side="buy", lots=6.0, qty=60.0, open_price=77_000.0,
                pnl=0.0, status="open", source="terminal", venue="hyperliquid", opened_at=teraz,
                leverage=10, margin=1000.0, fee=0.0))
    s.commit(); s.close()
    tid = _plan_na_ogon(aid, pnl=20.0)
    _tick(aid)
    assert _tr(tid).venue != tradebot.OGON
    s = SessionLocal()
    acc = s.get(Account, aid)
    asyncio.run(poller.process_account(s, acc, NullFeed()))
    s.commit()
    assert acc.status != "failed", acc.breach_reason
    s.close()
