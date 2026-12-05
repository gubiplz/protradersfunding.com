"""Ceny regionalne (PPP): cena katalogowa przeliczona na siłę nabywczą kraju.

Kraj trafia do progu T0–T3 według danych Banku Światowego (`ppp_data`):
- T0 = pełna cena: każda gospodarka „high income” (UE z Polską, US, Zatoka,
  Singapur, Korea…) — sam poziom cen dałby rabat bogatym krajom z tanimi
  usługami, a dochód kupującego jest tam wysoki;
- reszta według poziomu cen względem USA: ≥ 0,65 T0, ≥ 0,45 T1, ≥ 0,33 T2,
  niżej T3. Procent rabatu każdego progu ustawia admin (domyślnie 20/35/50).

Cena regionalna ZASTĘPUJE katalogową dla tego kupującego: kupon, oferta flash,
kod PF-, BOGO i Upgrade liczą się od niej tak samo jak od katalogowej. Dzięki
temu landing (site.js mnoży `price_usd` przez kupon) i kasa dają tę samą kwotę,
a klient z progiem nigdy nie zapłaci więcej niż przy cenie katalogowej.

Próg kupującego to NAJMNIEJ korzystny próg z IP i kraju KYC — VPN do Indii nic
nie da, gdy KYC mówi „Poland”. Telefonu z formularza kasy celowo nie bierzemy:
podgląd ceny go nie zna, więc modal pokazałby inną kwotę niż Stripe.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass

from . import countries, ppp_data
from .models import AppSetting

KLUCZ = "regional_pricing"
PROGI = ("T1", "T2", "T3")
DOMYSLNE_PCT = {"T1": 20, "T2": 35, "T3": 50}
# Dolne granice poziomu cen (US = 1.0) dla krajów spoza „high income”.
GRANICE = (("T0", 0.65), ("T1", 0.45), ("T2", 0.33))
# Poziom spoza tego zakresu to artefakt kursu oficjalnego (Liberia 0,0 przy
# dolaryzacji, Iran 2,2 przy kursie urzędowym) — traktujemy jak brak danych.
_WIARYGODNY = (0.05, 1.5)
_KOLEJNOSC = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}

_CACHE: dict = {"ts": 0.0, "val": None}
_TTL_S = 30.0


@dataclass(frozen=True)
class Region:
    tier: str       # "T1".."T3"
    country: str    # ISO2, z którego wziął się próg
    pct: int        # rabat w procentach

    def as_dict(self) -> dict:
        return {"tier": self.tier, "country": self.country, "pct": self.pct,
                "country_name": (countries.BY_ISO.get(self.country) or (None, self.country))[1]}

    @property
    def stamp(self) -> str:
        return f"{self.tier}-{self.country}"


def prog_kraju(iso: str | None) -> str:
    """Próg danego kraju z danych; nieznany kraj = T0 (pełna cena)."""
    iso = (iso or "").strip().upper()
    if len(iso) != 2:
        return "T0"
    if iso in ppp_data.HIGH_INCOME:
        return "T0"
    v = (ppp_data.PRICE_LEVEL.get(iso) or (None, 0))[0]
    if v is None or not (_WIARYGODNY[0] < v < _WIARYGODNY[1]):
        return "T3" if countries.is_low_tier(iso) else "T0"
    prog = next((t for t, granica in GRANICE if v >= granica), "T3")
    # Kraj low-tier (Afryka, Azja Płd.) nigdy nie ląduje wyżej niż T2.
    if countries.is_low_tier(iso) and _KOLEJNOSC[prog] < 2:
        prog = "T2"
    return prog


def ustawienia(session) -> dict:
    """{"on": bool, "pct": {"T1": 20, "T2": 35, "T3": 50}} — z krótkim cache."""
    teraz = time.monotonic()
    if _CACHE["val"] is not None and teraz - _CACHE["ts"] < _TTL_S:
        return _CACHE["val"]
    row = session.get(AppSetting, KLUCZ)
    try:
        dane = json.loads(row.value) if row and row.value else {}
    except ValueError:
        dane = {}
    pct = dict(DOMYSLNE_PCT)
    for t in PROGI:
        try:
            pct[t] = max(0, min(90, int((dane.get("pct") or {}).get(t, pct[t]))))
        except (TypeError, ValueError):
            pass
    val = {"on": bool(dane.get("on")), "pct": pct}
    _CACHE.update(ts=teraz, val=val)
    return val


def zapisz(session, on: bool, pct: dict | None = None) -> dict:
    biezace = ustawienia(session)
    nowe_pct = dict(biezace["pct"])
    for t in PROGI:
        if pct and t in pct:
            nowe_pct[t] = max(0, min(90, int(pct[t])))
    row = session.get(AppSetting, KLUCZ)
    if row is None:
        row = AppSetting(key=KLUCZ)
        session.add(row)
    row.value = json.dumps({"on": bool(on), "pct": nowe_pct})
    session.commit()
    wyczysc_cache()
    return ustawienia(session)


def wyczysc_cache() -> None:
    _CACHE.update(ts=0.0, val=None)


def region(session, ip_iso: str | None, trader=None) -> Region | None:
    """Próg kupującego albo None (pełna cena / wyłącznik OFF)."""
    ust = ustawienia(session)
    if not ust["on"]:
        return None
    sygnaly = [(ip_iso or "").strip().upper() or None]
    if trader is not None and getattr(trader, "kyc_country", None):
        sygnaly.append(countries.iso_from_name(trader.kyc_country) or "??")
    sygnaly = [s for s in sygnaly if s]
    if not sygnaly:
        return None
    # Najmniej korzystny próg wygrywa; nierozpoznany kraj KYC ("??") = T0.
    prog, kraj = min(((prog_kraju(s), s) for s in sygnaly), key=lambda p: _KOLEJNOSC[p[0]])
    if prog == "T0":
        return None
    pct = ust["pct"][prog]
    if pct <= 0:
        return None
    return Region(tier=prog, country=kraj, pct=pct)


def ostrzezenie(session, order, kyc_country: str | None) -> str | None:
    """Flaga dla admina przy wypłacie: konto kupione po cenie regionalnej, a KYC
    (albo kraj karty) wskazuje kraj z droższego progu. Regulamin pozwala wtedy
    potrącić różnicę z pierwszej wypłaty — decyzję podejmuje admin."""
    if order is None or not getattr(order, "regional", None):
        return None
    tier_kupna = order.regional.split("-")[0]
    if tier_kupna not in _KOLEJNOSC:
        return None
    powody = []
    iso = countries.iso_from_name(kyc_country) if kyc_country else None
    if iso and _KOLEJNOSC[prog_kraju(iso)] < _KOLEJNOSC[tier_kupna]:
        powody.append(f"KYC country {iso} is {prog_kraju(iso)}")
    karta = (getattr(order, "pay_country", None) or "").upper()
    if karta and _KOLEJNOSC[prog_kraju(karta)] < _KOLEJNOSC[tier_kupna]:
        powody.append(f"paid with a {karta} {order.pay_method or 'card'}")
    if not powody:
        return None
    from .models import Product
    produkt = session.query(Product).filter(Product.key == order.product_key).first()
    roznica = max(0.0, round((produkt.price_usd if produkt else 0) - float(order.amount_usd or 0), 2))
    return (f"Bought at regional price {order.regional}, but " + " and ".join(powody)
            + (f". Price difference ≈ ${roznica:,.0f} (Terms allow deducting it)." if roznica else "."))


def cena(usd: float, reg: Region | None) -> float:
    """Cena po rabacie regionalnym, w dół do pełnego dolara z końcówką 9."""
    if reg is None or not usd:
        return float(usd)
    x = float(usd) * (1 - reg.pct / 100.0)
    n = math.floor(x + 1e-9)
    if n >= 10:
        n -= (n + 1) % 10
    return float(max(n, 1))
