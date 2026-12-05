"""Automatyczne płatności USDT (TRC-20) na portfel firmy — bez pośrednika.

Jak to działa:
1. Kasa daje zamówieniu UNIKALNĄ kwotę: cena minus 0,01–0,99 USDT (centy są
   „numerem” zamówienia, klient płaci minimalnie mniej, nigdy więcej).
2. `sprawdz` czyta z TronGrid przelewy USDT na adres portfela (tylko adres
   publiczny — żadnych kluczy prywatnych na serwerze) i dopasowuje kwotę.
3. Dopasowany przelew domyka zamówienie tą samą ścieżką co ręczne „Mark paid”
   w panelu: provisioning zakłada konto i wysyła poświadczenia.

Wołają go: cron `/api/cron/crypto` co minutę i strona statusu płatności (żeby
klient zobaczył potwierdzenie od razu, nie po minucie). Każdy przelew zapisuje
się w `crypto_transfers` raz (klucz = hash), więc ta sama wpłata nie opłaci
dwóch zamówień. Przelew bez pary (zła kwota, spóźniony, nie nasz) czeka w
panelu na ręczne przypisanie albo odrzucenie.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from . import provisioning, telemetry
from .models import AppSetting, CryptoTransfer, Order

KLUCZ = "crypto_pay"
USDT_TRC20 = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
SIEC = "USDT (TRC-20)"
METODA = "usdt_trc20"
API = "https://api.trongrid.io"
#: Tyle minut klient widzi odliczanie na stronie płatności.
ZYWOTNOSC_MIN = 60
#: Tyle godzin czekamy na spóźnioną wpłatę, potem zamówienie idzie w failed.
OKNO_H = 24
#: Strona statusu woła łańcuch najwyżej raz na tyle sekund (cron i tak co minutę).
_ODSTEP_S = 15.0
_OSTATNIO = {"ts": 0.0}
_ADRES_TRON = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def adres_poprawny(adres: str) -> bool:
    """Adres TRON z poprawną sumą kontrolną — literówka w adresie portfela to
    wpłaty wysłane w nicość, więc sam kształt (34 znaki, T…) nie wystarcza."""
    if not _ADRES_TRON.match(adres or ""):
        return False
    n = 0
    for z in adres:
        n = n * 58 + _B58.index(z)
    surowe = n.to_bytes(25, "big")
    tresc, suma = surowe[:21], surowe[21:]
    return tresc[0] == 0x41 and hashlib.sha256(hashlib.sha256(tresc).digest()).digest()[:4] == suma


def _teraz() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ustawienia(session) -> dict:
    row = session.get(AppSetting, KLUCZ)
    try:
        dane = json.loads(row.value) if row and row.value else {}
    except ValueError:
        dane = {}
    return {"on": bool(dane.get("on")), "address": (dane.get("address") or "").strip()}


def zapisz(session, on: bool, address: str | None) -> dict:
    adres = (address or "").strip()
    if adres and not adres_poprawny(adres):
        raise HTTPException(400, "That is not a valid TRON address — check it character by character")
    if on and not adres:
        raise HTTPException(400, "Add the TRON wallet address before switching crypto payments on")
    row = session.get(AppSetting, KLUCZ)
    if row is None:
        row = AppSetting(key=KLUCZ)
        session.add(row)
    row.value = json.dumps({"on": bool(on), "address": adres})
    session.commit()
    return ustawienia(session)


def dostepne(session, regional_info) -> bool:
    """Krypto w kasie: tylko dla kraju z ceną regionalną, włączone i z adresem."""
    ust = ustawienia(session)
    return bool(regional_info) and ust["on"] and bool(ust["address"])


def kwota_unikalna(session, cena: float, pomin_order_id: int | None = None) -> float:
    """Cena minus 0,01–0,99 USDT, niepowtarzalna wśród zamówień krypto z 24 h."""
    od = _teraz() - timedelta(hours=OKNO_H)
    q = (session.query(Order.amount_usd)
         .filter(Order.provider == "crypto", Order.created_at >= od,
                 Order.status.in_(("pending", "paid"))))
    if pomin_order_id:
        q = q.filter(Order.id != pomin_order_id)
    zajete = {round(float(a or 0), 2) for (a,) in q.all()}
    for centy in range(1, 100):
        kandydat = round(float(cena) - centy / 100.0, 2)
        if kandydat > 0 and kandydat not in zajete:
            return kandydat
    raise HTTPException(503, "Too many crypto payments are waiting right now. "
                             "Please pay by card or try again in a few minutes.")


def _naiwny_utc(t: datetime | None) -> datetime:
    """Świeży obiekt (bez odczytu z bazy) trzyma czas ze strefą, odczytany — bez."""
    if t is None:
        return _teraz()
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def dane_platnosci(session, order: Order) -> dict:
    wygasa = _naiwny_utc(order.created_at) + timedelta(minutes=ZYWOTNOSC_MIN)
    return {"order_id": order.id, "status": order.status,
            "address": order.payment_address or ustawienia(session)["address"],
            "network": SIEC, "amount": round(float(order.amount_usd or 0), 2),
            "expires_at": wygasa.isoformat() + "Z",
            "tx": order.crypto_tx}


def przelewy(adres: str, od: datetime, *, stron: int = 5) -> list[dict]:
    """Potwierdzone przelewy USDT (oryginalny kontrakt) NA `adres` od chwili `od`."""
    params = {"only_to": "true", "only_confirmed": "true", "limit": "200",
              "contract_address": USDT_TRC20,
              "min_timestamp": str(int(od.replace(tzinfo=timezone.utc).timestamp() * 1000))}
    url = f"{API}/v1/accounts/{adres}/transactions/trc20?{urllib.parse.urlencode(params)}"
    naglowki = {"Accept": "application/json"}
    if os.getenv("TRONGRID_API_KEY"):
        naglowki["TRON-PRO-API-KEY"] = os.getenv("TRONGRID_API_KEY", "")
    wynik: list[dict] = []
    for _ in range(stron):
        with urllib.request.urlopen(urllib.request.Request(url, headers=naglowki), timeout=10) as r:
            dane = json.load(r)
        for t in dane.get("data") or []:
            # Podrobione tokeny też nazywają się „USDT” — liczy się tylko adres kontraktu.
            if (t.get("token_info") or {}).get("address") != USDT_TRC20 or t.get("to") != adres:
                continue
            if t.get("type") not in (None, "Transfer"):
                continue
            try:
                kwota = int(t["value"]) / 10 ** int((t.get("token_info") or {}).get("decimals", 6))
            except (KeyError, TypeError, ValueError):
                continue
            wynik.append({"tx": t["transaction_id"], "from": t.get("from") or "",
                          "amount": round(kwota, 6),
                          "at": datetime.fromtimestamp(int(t["block_timestamp"]) / 1000,
                                                       timezone.utc).replace(tzinfo=None)})
        url = ((dane.get("meta") or {}).get("links") or {}).get("next")
        if not url:
            break
    return wynik


def oplac(session, order: Order, tx: str | None) -> None:
    """Domknięcie jak ręczne „Mark paid”: provisioning, poświadczenia, czyste flagi."""
    order.crypto_tx = tx or order.crypto_tx
    order.pay_method = METODA
    provisioning.create_account_from_order(session, order)
    if order.flag not in ("bogo_grant_failed", "credits_shortfall"):
        order.flag = None
    order.fail_reason = None
    session.commit()
    telemetry.track("crypto_paid", order.trader_id, order=order.id, amount=order.amount_usd)


def sprawdz(session, *, teraz: datetime | None = None) -> list[int]:
    """Jeden przebieg: dopasuj nowe przelewy, przeterminuj stare. Zwraca opłacone id."""
    teraz = teraz or _teraz()
    adres = ustawienia(session)["address"]
    granica = teraz - timedelta(hours=OKNO_H)
    czekajace = (session.query(Order)
                 .filter(Order.provider == "crypto", Order.status == "pending")
                 .order_by(Order.created_at).all())
    for o in czekajace:
        if o.created_at and o.created_at < granica:
            o.status = "failed"
            o.flag = None
            o.fail_reason = f"No {SIEC} payment received within {OKNO_H} h"
    session.commit()
    zywe = [o for o in czekajace if o.status == "pending"]
    if not adres or not zywe:
        return []
    od = min(o.created_at for o in zywe) - timedelta(minutes=5)
    oplacone: list[int] = []
    for t in przelewy(adres, od):
        if session.get(CryptoTransfer, t["tx"]) is not None:
            continue
        para = next((o for o in zywe if o.status == "pending"
                     and abs(float(o.amount_usd or 0) - t["amount"]) < 0.005
                     and o.created_at - timedelta(minutes=2) <= t["at"]
                     <= o.created_at + timedelta(hours=OKNO_H)), None)
        session.add(CryptoTransfer(tx_id=t["tx"], from_address=t["from"][:64],
                                   amount_usd=t["amount"], block_at=t["at"],
                                   order_id=(para.id if para else None),
                                   status=("matched" if para else "unmatched")))
        try:
            session.flush()
        except IntegrityError:  # drugi przebieg w tej samej chwili już go zapisał
            session.rollback()
            continue
        if para is None:
            session.commit()
            continue
        try:
            oplac(session, para, t["tx"])
        except HTTPException:  # 409: równoległy przebieg już je domknął
            session.rollback()
            continue
        oplacone.append(para.id)
    return oplacone


def sprawdz_z_limitem(session) -> list[int]:
    """Dla strony statusu: najwyżej raz na `_ODSTEP_S`, błąd sieci nie wywraca strony."""
    if time.monotonic() - _OSTATNIO["ts"] < _ODSTEP_S:
        return []
    _OSTATNIO["ts"] = time.monotonic()
    try:
        return sprawdz(session)
    except Exception as e:  # TronGrid chwilowo nie odpowiada — cron spróbuje za minutę
        session.rollback()
        print(f"[crypto] sprawdzenie ze strony statusu nie wyszło: {e}")
        return []


def przypisz(session, tx_id: str, order_id: int) -> Order:
    """Admin łączy nieprzypisany przelew z zamówieniem (zła kwota, spóźnienie)."""
    t = session.get(CryptoTransfer, tx_id)
    if t is None:
        raise HTTPException(404, "Transfer not found")
    if t.status == "matched":
        raise HTTPException(400, "This transfer already paid an order")
    o = session.get(Order, order_id)
    if o is None:
        raise HTTPException(404, "Order not found")
    if o.status == "paid":
        raise HTTPException(400, "This order is already paid")
    t.order_id, t.status = o.id, "matched"
    o.provider = "crypto"
    o.payment_network = o.payment_network or SIEC
    oplac(session, o, t.tx_id)
    return o
