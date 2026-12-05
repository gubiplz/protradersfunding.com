"""FastAPI: REST API + dashboardy.

Strony:
  /         -> landing sprzedażowy (hero, cennik z /api/products, zasady, FAQ)
  /admin    -> panel admina (konta, payouty, KYC, zamówienia)
  /portal   -> portal tradera (rejestracja/logowanie, sklep, moje konta, KYC, wypłaty)
  /docs     -> API docs

Uruchomienie:  uvicorn app.main:app --reload  (z katalogu backend/)
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import math
import os
import urllib.request
import random
import re
import asyncio
import anyio
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from time import monotonic
from typing import Literal

from fastapi import (BackgroundTasks, Body, Depends, FastAPI, File, Header, HTTPException,
                     Request, Response, UploadFile)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exception_handlers import http_exception_handler
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError

from . import (achievements, auth, billing, catalog, certshot, contentbot, countries,
               fields, inbox, insights, loyalty,
               lead_mail, mail_templates, metaquotes_web, notify, offers, origin,
               payout_import, payoutbot, polecenia, reach, statements,
               poller, provisioning, push, rules, sms, telegram, telemetry, tradebot, zamki)
from . import crypto_pay, regional
from . import trade_case
from . import vusdt
from . import tgpanel
from . import helpdesk
from . import markets, terminal
from . import academy
from . import legal
from .config import get_settings
from .db import SessionLocal, engine, init_db, mark_schema_current, schema_fingerprint, zamek_migracji
from .models import (LEAD_LOST_STATUSES, LEAD_STATUSES, LOST_REASONS,
                     Account, AchievementReward, AppSetting, Breach, Certificate,
                     ChannelPost, ConsentRecord, CryptoTransfer,
                     CreditLedger, EquitySnapshot, FlashOffer, JournalEntry, KycFile,
                     AdminInboxMark, Lead, LeadEvent,
                     LeadMailTemplate, LeadReminder, MailLog, NewsletterSubscriber, Notification,
                     Order, Payout, PayoutRequest, PoolAccount, PostMedia, Product,
                     PushSubscription,
                     RewardCase, RewardCode, SupportTicket, TelemetryEvent, TicketMessage, Trade, Trader,
                     VusdtTransfer,
                     nowy_znak_biletu)

settings = get_settings()
helpdesk.ustaw_strone(settings.site_name, settings.support_email, settings.app_base_url)
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
STATIC = Path(__file__).resolve().parent.parent / "static"
UPLOADS = Path(__file__).resolve().parent.parent / "uploads"


# --------------------------------------------------------------------------- #
#  Oferta (zawsze) + seed demo (admin, traderzy, konta — tylko z AUTO_SEED)    #
# --------------------------------------------------------------------------- #
def sync_catalog() -> None:
    """Wgrywa ofertę z `catalog._CATALOG` do bazy przy KAŻDYM starcie.

    Świadomie POZA flagą `auto_seed`: ta flaga wyłącza dane DEMO (konto admina,
    testowi traderzy), a nie cennik. Produkcja chodzi z AUTO_SEED=false — gdyby
    katalog dalej siedział pod tą flagą, sklep sprzedawałby po cenach z dnia
    założenia bazy i żadna zmiana w kodzie (podwyżka, wycofanie rozmiaru) nigdy
    by tam nie dotarła.
    """
    session = SessionLocal()
    try:
        catalog.seed_products(session)
    finally:
        session.close()


def seed_demo() -> None:
    session = SessionLocal()
    try:
        # Na Vercelu (produkcja i preview) NIGDY konta ze znanym haslem — admini
        # ida z ADMIN_BOOTSTRAP. Lokalnie zostaje wygoda „od zera z adminem".
        if not os.environ.get("VERCEL") and \
                not session.query(Trader).filter(Trader.is_admin == True).first():  # noqa: E712
            admin = Trader(email="admin@local", password_hash=auth.hash_password("admin123"),
                           full_name="Administrator", is_admin=True,
                           referral_code="ADMIN", kyc_status="approved")
            session.add(admin)
            session.commit()
            print("[seed] admin: admin@local / admin123  (token panelu: 'admin')")

        # Konta demo tylko w trybie sim (w metaapi konta tworzy realny provisioning)
        if settings.feed == "sim" and session.query(Account).count() == 0:
            demo = [
                ("john@demo.test", "John Carter", "2step-100k", "static"),
                ("anna@demo.test", "Anna Novak", "2step-100k", "trailing"),
                ("peter@demo.test", "Peter Wagner", "2step-25k", "static"),
                ("maria@demo.test", "Maria Lopez", "2step-100k", "static"),
                ("thomas@demo.test", "Thomas Green", "instant-100k", "static"),
            ]
            now = datetime.now(timezone.utc)
            login_seq = 100001
            for email, name, pkey, dd in demo:
                tr = session.query(Trader).filter(Trader.email == email).first()
                if not tr:
                    tr = Trader(email=email, password_hash=auth.hash_password("demo1234"),
                                full_name=name, referral_code=_gen_ref_code(),
                                kyc_status="approved")
                    session.add(tr)
                    session.flush()
                prod = session.query(Product).filter(Product.key == pkey).first()
                session.add(Account(
                    login=str(login_seq), trader_name=name, trader_id=tr.id,
                    platform_login=str(login_seq), platform_password="Demo1234xy",
                    platform_server=provisioning.SIM_SERVER,
                    product_key=pkey, preset=pkey, initial_balance=prod.account_size,
                    steps=prod.steps, profit_target_p1=prod.profit_target_p1,
                    profit_target_p2=prod.profit_target_p2, max_daily_loss_pct=prod.max_daily_loss_pct,
                    max_overall_loss_pct=prod.max_overall_loss_pct, min_trading_days=prod.min_trading_days,
                    drawdown_type=dd, profit_split_pct=prod.profit_split_pct,
                    phase="eval_1", status="active",
                    balance=prod.account_size, equity=prod.account_size,
                    peak_equity=prod.account_size, day_start_equity=prod.account_size,
                    day_start_balance=prod.account_size, day_key=now.strftime("%Y-%m-%d"),
                    created_at=now, started_at=now,
                ))
                login_seq += 1
            session.commit()
            print("[seed] utworzono 5 traderów demo + 5 kont (hasło: demo1234)")
    finally:
        session.close()


def _gen_ref_code() -> str:
    return secrets.token_hex(3).upper()


#: Konto założone kiedyś przez migrację startową (usuniętą w PR #34) ze znanym
#: hasłem „admin". W publicznym repo to gotowe dane logowania do panelu.
_ZNANE_KONTO_ADMINA = ("admin@admin", "admin")


def _usun_znane_konto_admina() -> None:
    """Usuwa (anonimizuje) konto admin@admin, jeśli nadal ma hasło „admin".

    Ta sama anonimizacja co „Delete account" w portalu: wiersz zostaje (FK:
    zamówienia, telemetria, dziennik), znika adres, prawa admina i hasło — nowy
    hash ubija też wszystkie otwarte sesje tego konta. Warunki bezpieczeństwa:
    hasło nadal „admin" (ktoś, kto je zmienił, świadomie tego konta używa) i
    istnieje INNY aktywny admin, żeby nikt nie został odcięty od panelu.
    Po usunięciu to jeden SELECT na zimny start, który nic nie znajduje.
    """
    email, haslo = _ZNANE_KONTO_ADMINA
    session = SessionLocal()
    try:
        tr = session.query(Trader).filter(func.lower(Trader.email) == email).first()
        if tr is None or not auth.verify_password(haslo, tr.password_hash):
            return
        inny_admin = (session.query(Trader.id)
                      .filter(Trader.is_admin == True, Trader.id != tr.id,  # noqa: E712
                              ~Trader.email.like("%@removed.invalid")).first())
        if inny_admin is None:
            print("[bezpieczenstwo] admin@admin ma haslo 'admin', ale to JEDYNY admin — "
                  "zostawiam; dodaj admina przez ADMIN_BOOTSTRAP", flush=True)
            return
        tr.email = f"deleted-{tr.id}@removed.invalid"
        tr.full_name = "Deleted User"
        tr.is_admin = False
        tr.password_hash = auth.hash_password(secrets.token_hex(24))
        tr.google_sub = None
        tr.telegram_user_id = None
        tr.telegram_link_code = None
        session.commit()
        print(f"[bezpieczenstwo] konto admin@admin (id {tr.id}) usuniete — "
              f"mialo znane haslo 'admin'", flush=True)
    except Exception as e:  # pragma: no cover - start aplikacji ważniejszy
        session.rollback()
        print(f"[bezpieczenstwo] usuniecie admin@admin nieudane: {e}", flush=True)
    finally:
        session.close()


def _bootstrap_adminow() -> None:
    """Konta administratorów z env `ADMIN_BOOTSTRAP` — bez dostępu do bazy z zewnątrz.

    Format: `email:haslo:Imię Nazwisko` rozdzielane średnikami (imię opcjonalne;
    hasło nie może zawierać dwukropka). Wołane przy każdym starcie procesu, ale
    CELOWO poza bramką fingerprinta schematu: env dodany albo zmieniony między
    deployami działa od następnego zimnego startu, bez redeployu. Koszt trzyma
    w ryzach własny znacznik — bez env return za darmo, z envem jeden SELECT.
    Env jest źródłem prawdy: zmiana hasła nadpisuje hasło w bazie. Hash jest
    przepisywany TYLKO gdy hasło faktycznie się zmieniło — nowy hash to nowa
    sól, a odcisk hasła w tokenach (pwf) wylogowałby wszystkie sesje konta.
    """
    if not settings.admin_bootstrap:
        return
    odcisk = hashlib.sha256(settings.admin_bootstrap.encode()).hexdigest()[:16]
    session = SessionLocal()
    try:
        znacznik = session.get(AppSetting, "admin_bootstrap_fp")
        if znacznik is not None and znacznik.value == odcisk:
            return
        for wpis in settings.admin_bootstrap.split(";"):
            wpis = wpis.strip()
            if not wpis:
                continue
            czesci = wpis.split(":", 2)
            if len(czesci) < 2 or not czesci[0].strip() or not czesci[1]:
                print(f"[bootstrap] pomijam niepoprawny wpis ADMIN_BOOTSTRAP: {wpis[:24]!r}…")
                continue
            email = czesci[0].strip().lower()
            haslo = czesci[1]
            imie = czesci[2].strip() if len(czesci) > 2 and czesci[2].strip() else "Administrator"
            tr = session.query(Trader).filter(Trader.email == email).first()
            if tr is None:
                # referral_code ma UNIQUE, a prefiks bierzemy z e-maila — dwaj
                # admini "bartek@…" nie mogą dostać tego samego kodu.
                kod = f"ADM{email[:4].upper()}"
                while session.query(Trader).filter(Trader.referral_code == kod).first():
                    kod = "ADM" + secrets.token_hex(2).upper()
                session.add(Trader(email=email, password_hash=auth.hash_password(haslo),
                                   full_name=imie, referral_code=kod,
                                   is_admin=True, kyc_status="approved"))
                # flush: sesja nie ma autoflusha, a SELECT unikalnosci kodu w
                # nastepnym obiegu musi widziec ten wiersz (dwaj "bartek@…").
                session.flush()
                print(f"[bootstrap] admin utworzony: {email}")
            else:
                if not auth.verify_password(haslo, tr.password_hash):
                    tr.password_hash = auth.hash_password(haslo)
                    print(f"[bootstrap] admin {email}: nowe haslo z env")
                tr.is_admin = True
                if not tr.full_name:
                    tr.full_name = imie
        if znacznik is None:
            session.add(AppSetting(key="admin_bootstrap_fp", value=odcisk))
        else:
            znacznik.value = odcisk
        session.commit()
    except Exception as e:  # pragma: no cover
        # Np. wyscig dwoch rownoleglych zimnych startow o UNIQUE(email) —
        # przegrany przebieg odpuszcza (zwyciezca juz zalozyl konta); start
        # procesu nie moze sie wywrocic przez bootstrap.
        session.rollback()
        print(f"[bootstrap] blad: {e}")
    finally:
        session.close()


_DOMYSLNE_SEKRETY = {"", "dev-secret-change-me", "change-me", "secret", "admin"}


def ostrzezenia_bezpieczenstwa() -> list[str]:
    """Slabe sekrety w env — bez ujawniania ich wartosci.

    Celowo tylko ostrzezenie, a nie odmowa startu: produkcja z kluczem
    skopiowanym z .env.example leglaby przy deployu, a zmiana klucza i tak
    wylogowuje wszystkich — to decyzja wlasciciela, nie deployu.
    """
    out = []
    if settings.secret_key.strip().lower() in _DOMYSLNE_SEKRETY or len(settings.secret_key) < 24:
        out.append("SECRET_KEY is a default or short value — anyone who knows it can forge "
                   "logins. Set a long random SECRET_KEY in Vercel (everyone will be logged out once).")
    tok = (settings.admin_token or "").strip()
    if tok and (tok.lower() in _DOMYSLNE_SEKRETY or len(tok) < 16):
        out.append("ADMIN_TOKEN is weak — the X-Admin-Token header gives full admin access. "
                   "Set a long random value or leave it empty.")
    return out


def _warn_if_placeholder_provisioning() -> None:
    """Log startowy: w którym trybie stoi provisioning i skąd biorą się poświadczenia."""
    if provisioning.real_provisioning_enabled(settings):
        channel = "web terminal MetaQuotes" if settings.metaquotes_web_enabled else "MetaApi"
        print(f"[start] provisioning: REALNE konta MT5 przez {channel}")
        if settings.metaquotes_web_enabled:
            from . import metaquotes_web
            if not metaquotes_web.chromium_available():
                print("[start] BLAD KONFIGURACJI: brak przegladarki Playwrighta — konta utkna w "
                      "statusie 'provisioning'.\n"
                      "        Napraw jednorazowo:  playwright install chromium")
    else:
        print(f"[start] provisioning: LOKALNY — konta dostają wygenerowane poświadczenia "
              f"(serwer '{provisioning.SIM_SERVER}') i są aktywne od razu, bez zakładania "
              f"konta demo.\n"
              f"        Realne konta MT5: MT5_PROVISIONING=true + METAQUOTES_WEB_ENABLED=true w .env")
    if settings.feed == "local":
        print("[start] feed: LOCAL — equity nie jest czytane z zewnątrz; ruch daje Trade BOT.")


def _przygotuj_baze() -> None:
    """Migracje schematu i cennik: raz na deploy, nie przy każdym zimnym starcie.

    Na serverless proces wstaje od nowa co kilka minut, a ta ścieżka to 33
    round-tripy do bazy (reflekcja schematu, ALTER-y, upsert oferty). Przy
    Postgresie po drugiej stronie łącza doklejają się w całości do PIERWSZEGO
    żądania użytkownika. Wynik zależy wyłącznie od wersji kodu, więc odkładamy
    odcisk deployu w bazie i kolejne starty tej samej wersji sprawdzają go
    jednym SELECT-em.

    Bez `VERCEL_GIT_COMMIT_SHA` (lokalnie, testy) odcisk jest pusty i pełna
    ścieżka idzie zawsze — tam modele zmieniają się między restartami bez
    żadnego commita, a baza jest tuż obok i nic to nie kosztuje.
    """
    odcisk = os.environ.get("VERCEL_GIT_COMMIT_SHA", "")
    if odcisk and schema_fingerprint() == odcisk:
        return
    # Równoległe zimne starty po deployu: jedna instancja migruje, reszta
    # czeka na zamku i po nim widzi już aktualny odcisk.
    with zamek_migracji():
        if odcisk and schema_fingerprint() == odcisk:
            return
        init_db()
        sync_catalog()    # oferta i cennik z kodu — niezależnie od trybu
        _przenies_payoutbota_na_warszawe()
        _ustaw_granice_kredytu_instant()
        if settings.auto_seed:
            seed_demo()   # admin zawsze; konta demo tylko w trybie sim
        if odcisk:
            mark_schema_current(odcisk)


def _przenies_payoutbota_na_warszawe() -> None:
    """Jednorazowe przeliczenie okna Payout BOT-a z ET na czas warszawski.

    Best-effort: błąd tutaj nie może zablokować startu aplikacji — w najgorszym
    razie okno zostaje w starych liczbach i admin poprawia je w panelu."""
    session = SessionLocal()
    try:
        zmiany = payoutbot.przenies_okno_na_warszawe(session)
        if zmiany:
            print(f"[payoutbot] okno przeliczone z ET na Warsaw: {zmiany}")
    except Exception as e:  # pragma: no cover - start ma wstać mimo wszystko
        session.rollback()
        print(f"[payoutbot] przeliczenie okna na Warsaw nieudane: {e}")
    finally:
        session.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _przygotuj_baze()
    # Poza _przygotuj_baze, bo tamta ścieżka biegnie raz na DEPLOY — a env
    # ADMIN_BOOTSTRAP dodany między deployami ma działać od następnego zimnego
    # startu. Funkcja sama pilnuje kosztu własnym znacznikiem w bazie.
    _bootstrap_adminow()
    _usun_znane_konto_admina()
    _warn_if_placeholder_provisioning()
    for o in ostrzezenia_bezpieczenstwa():
        print(f"[start] BEZPIECZENSTWO: {o}", flush=True)
    # Na Vercelu klucz z .env.example (albo pusty) to podrabialne sesje admina: lepiej nie wstać.
    if os.getenv("VERCEL") and settings.secret_key.strip().lower() in _DOMYSLNE_SEKRETY:
        raise RuntimeError("SECRET_KEY is a default value on Vercel; set a long random SECRET_KEY")
    if settings.poller_enabled:
        poller.start()
    yield
    await poller.stop()


# Swagger/OpenAPI schowane za bramka admina (routy nizej) — publiczne /docs
# wystawialoby cala mape API kazdemu.
app = FastAPI(title=f"{settings.site_name} API", version="0.7.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)
# Terminal PTF (zakładka Trade): zlecenia, pozycje, login danymi MT5.
app.include_router(terminal.router)
app.include_router(terminal.admin_router)


@app.exception_handler(StaleDataError)
async def _konflikt_zapisu(request: Request, exc: StaleDataError):
    """Konto zmieniło się między odczytem a zapisem (np. tick pollera właśnie
    przeliczył saldo). Nic nie zostało zapisane — wystarczy powtórzyć."""
    return JSONResponse(status_code=409, content={
        "detail": "This account was updated a moment ago. Please try again."})


@app.exception_handler(RequestValidationError)
async def _ludzkie_422(request: Request, exc: RequestValidationError):
    """Pydantic oddaje listę słowników, a portal pokazuje `detail` wprost —
    klient widział «[object Object]». Składamy z pierwszego błędu jedno zdanie:
    etykietę pola (bez technicznego «body»/«query») plus komunikat walidatora."""
    err = (exc.errors() or [{}])[0]
    loc = [str(czlon) for czlon in err.get("loc", ())
           if czlon not in ("body", "query", "path")]
    pole = loc[-1].replace("_", " ").capitalize() if loc else ""
    msg = err.get("msg") or "Invalid value"
    return JSONResponse(status_code=422,
                        content={"detail": f"{pole}: {msg}" if pole else msg})


@app.exception_handler(StarletteHTTPException)
async def _strona_404(request: Request, exc: StarletteHTTPException):
    """Nieznany adres w przeglądarce dostaje stronę 404 serwisu zamiast surowego JSON-a.
    API, pliki statyczne i pozostałe kody idą domyślną drogą FastAPI."""
    sciezka = request.url.path
    if (exc.status_code == 404 and request.method == "GET" and "text/html" in request.headers.get("accept", "")
            and not sciezka.startswith(("/api/", "/static/", "/media/"))):
        try:
            odp = _page(request, "404.html")
            odp.status_code = 404
            return odp
        except Exception:                      # strona błędu nie może sama wywrócić odpowiedzi
            pass
    return await http_exception_handler(request, exc)


class _CachedStatic(StaticFiles):
    """StaticFiles z sensownym Cache-Control.

    Domyślnie Vercel odsyła assety z `max-age=0, must-revalidate`, więc
    przeglądarka pyta o KAŻDY plik przy każdej nawigacji (zmierzone: 14 zapytań
    na wejście, ~0,5 s zmarnowane), a CDN nic nie trzyma — fonty i obrazki
    generuje funkcja Pythona po drugiej stronie Atlantyku.

    Linki do CSS/JS z szablonów mają `?v=<sha deployu>`, więc pod tym samym
    adresem treść nigdy się nie zmienia — mogą wisieć rok jako `immutable`.
    Reszta idzie po ryzyku podmiany: fonty i biblioteki nie zmieniają się nigdy,
    obrazki potrafią (podmiana logo ma zejść na dół w ciągu doby, nie miesiąca).
    """

    def _cache_control(self, path: str, query: bytes) -> str:
        # `s-maxage` jest konieczne osobno: edge Vercela ignoruje samo `max-age`
        # przy odpowiedziach z funkcji, więc bez niego każdy asset schodzi z
        # lambdy (zmierzone: 18 kB ScrollTriggera potrafiło iść 2,8 s).
        if b"v=" in query:
            return "public, max-age=31536000, s-maxage=31536000, immutable"
        if path.startswith(("fonts/", "lib/")):
            return "public, max-age=2592000, s-maxage=2592000"
        return "public, max-age=86400, s-maxage=86400"

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code in (200, 304):
            resp.headers["Cache-Control"] = self._cache_control(
                path, scope.get("query_string", b""))
        return resp


app.mount("/static", _CachedStatic(directory=str(STATIC)), name="static")


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return FileResponse(str(STATIC / "robots.txt"), media_type="text/plain")


@app.get("/.well-known/security.txt", include_in_schema=False)
def security_txt(request: Request):
    """RFC 9116: gdzie zgłosić lukę. Adres z ustawień, ważność rok do przodu."""
    from datetime import datetime, timedelta, timezone
    kontakt = settings.support_email or ""
    wazne = (datetime.now(timezone.utc) + timedelta(days=365)).strftime("%Y-%m-%dT00:00:00Z")
    baza = str(request.base_url).rstrip("/").replace("http://", "https://", 1)
    linie = ([f"Contact: mailto:{kontakt}"] if kontakt else []) + [
        f"Expires: {wazne}", "Preferred-Languages: en, pl",
        f"Canonical: {baza}/.well-known/security.txt"]
    return PlainTextResponse("\n".join(linie) + "\n")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap(request: Request):
    base = _public_base(request)
    paths = ["/", "/objectives", "/trade", "/faq", "/contact", "/academy", "/affiliate", "/affiliate-terms",
             "/install", "/verify",
             "/terms", "/privacy", "/risk-disclosure", "/refund-policy",
             "/withdrawal", "/complaints", "/restricted-countries",
             "/promotions-terms"] \
        + [f"/academy/{x.slug}" for x in academy.LESSONS]
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in paths)
    return Response('<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f"{urls}</urlset>",
                    media_type="application/xml",
                    headers={"Cache-Control": "public, max-age=86400, s-maxage=86400"})


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(str(STATIC / "img" / "favicon.png"), media_type="image/png")


@app.get("/countries.js", include_in_schema=False)
def countries_js():
    """Spis krajów osobnym plikiem, nie wklejony w stronę.

    Kierunkowe i strefy czasowe to 31 kB, a HTML musi lecieć `no-cache` — szły
    więc po łączu przy KAŻDYM wejściu na portal. Treść zmienia się wyłącznie
    z deployem, więc pod adresem z `?v=<sha>` może wisieć w cache rok.

    Zwykły `<script>`, nie `fetch`: skrypty klasyczne wykonują się w kolejności
    dokumentu, więc dane są na miejscu, zanim ruszy kod portalu — flaga przy
    numerze kierunkowym rysuje się od razu, bez doczytywania.
    """
    return Response(f"window.PF_GEO={json.dumps(countries.payload(), separators=(',', ':'))};",
                    media_type="application/javascript",
                    headers={"Cache-Control": "public, max-age=31536000, s-maxage=31536000, immutable"})


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # Serwowany z korzenia (nie /static/), bo scope service workera nie może
    # wychodzić ponad katalog, z którego jest zarejestrowany. no-cache: nowa
    # wersja SW ma się instalować od razu, nie po wygaśnięciu cache.
    return FileResponse(str(STATIC / "sw.js"), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


# --------------------------------------------------------------------------- #
#  Serializery                                                                 #
# --------------------------------------------------------------------------- #
def _metrics_for(acc: Account) -> dict:
    cfg = rules.config_from_account(acc)
    return rules.display_metrics(
        cfg, balance=acc.balance, equity=acc.equity,
        peak_equity=acc.peak_equity, day_start_equity=acc.day_start_equity,
        trading_days=acc.trading_days_count,
    )


def _bot_outcome(acc: Account) -> dict:
    """Czy konto zda fazę i czego mu do tego brakuje. TYLKO dla admina.

    Panel ma powiedzieć wynik JEDNYM zdaniem, zanim admin kliknie „start", więc
    całą arytmetykę robi serwer: sufit bota i próg fazy to dwie różne formuły
    w dwóch modułach, a porównanie ich w JS-ie rozjechałoby się przy pierwszej
    zmianie reguł. Dni handlowe są tu, bo sam sufit ponad progiem NIE wystarcza
    — `rules` wymaga jeszcze `min_trading_days`, a bez tej liczby panel milczy
    i konto „nie zdaje bez powodu".
    """
    cfg = rules.config_from_account(acc)
    cap = tradebot.cap_equity(acc)
    cel = rules.profit_target_equity(cfg) if cfg.profit_target_pct > 0 else None
    balance = round(float(acc.balance or 0.0), 2)
    dni = int(acc.trading_days_count or 0)
    brak_dni = max(0, int(cfg.min_trading_days or 0) - dni)
    doom = tradebot.is_doom(acc)
    return {
        "mode": "doom" if doom else "profit",
        "doom_deadline": (acc.bot_doom_deadline.isoformat()
                          if doom and acc.bot_doom_deadline else None),
        "doom_limit": acc.bot_doom_limit if doom else None,
        "doom_floor": round(tradebot.doom_floor(acc), 2) if doom else None,
        "cap_pct": round(float(acc.bot_target_pct or 0.0), 2),
        # Ujemny cel, do którego bot schodzi (None = nie schodzi), i najniższy
        # dozwolony cel — pół punktu nad podłogą całkowitą (`_waliduj_tryb`).
        "descent_equity": tradebot.descent_floor(acc),
        "min_target_pct": -(float(acc.max_overall_loss_pct or 10.0) - 0.5),
        "cap_equity": cap,
        "cap_overshot": cap is not None and balance > cap,
        "target_deadline": (acc.bot_target_deadline.isoformat()
                            if not doom and cap is not None
                            and getattr(acc, "bot_target_deadline", None) else None),
        "phase_target_pct": cfg.profit_target_pct,
        "phase_target_equity": cel,
        # Sufit minus próg fazy w punktach procentowych: to jest ta liczba,
        # o którą właściciel prosi („ma zabraknąć 0,03 pp").
        "gap_pp": (round(float(acc.bot_target_pct or 0.0) - cfg.profit_target_pct, 2)
                   if cap is not None and cel is not None else None),
        "will_pass": (cap >= cel) if (cap is not None and cel is not None) else None,
        "trading_days": dni,
        "min_trading_days": int(cfg.min_trading_days or 0),
        "days_missing": brak_dni,
    }


def _payout_available(acc: Account) -> float:
    """Ile trader może wypłacić — jedno źródło prawdy.

    Pula ustawiona ręcznie (nawet 0.0) ZASTĘPUJE formułę zysk×split, bo
    właściciel chce sterować wypłatami niezależnie od tego, co bot namalował
    na wykresie. NULL = stare zachowanie, więc istniejące konta nie drgną.
    """
    pool = getattr(acc, "payout_pool_usd", None)
    if pool is not None:
        return round(max(0.0, float(pool)), 2)
    profit = max(0.0, float(acc.balance or 0.0) - float(acc.initial_balance or 0.0))
    return round(profit * float(acc.profit_split_pct or 80) / 100.0, 2)


def _next_day_reset() -> str:
    """Kiedy dzienny limit straty wróci do pełna, w UTC.

    Liczy to serwer, bo dzień handlowy zmienia się o północy czasu SERWERA MT5
    (`server_utc_offset_hours`), a nie w strefie przeglądarki. Trader w Dubaju
    i trader w Bogocie mają ten sam moment resetu i portal musi pokazać obu tę
    samą godzinę — odliczanie liczone lokalnie kłamałoby jednemu z nich.
    """
    srv = poller.server_now()
    nast = (srv + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (nast - timedelta(hours=settings.server_utc_offset_hours)).isoformat()


def _account_dict(acc: Account, with_metrics: bool = True, with_credentials: bool = False,
                  admin_view: bool = False) -> dict:
    """`with_credentials` MUSI zostać False na endpointach bez autoryzacji.

    Hasło do MT5 daje pełną kontrolę nad rachunkiem tradera, więc wychodzi
    wyłącznie do właściciela konta (`/api/me/accounts`) i do admina.

    `admin_view` odsłania pola Trade BOT-a. Trader ich NIE dostaje — jego
    dashboard ma wyglądać jak dashboard tradera, a nie panel diagnostyczny.
    """
    d = {
        "id": acc.id, "login": acc.login, "trader_name": acc.trader_name,
        "trader_id": acc.trader_id, "product_key": acc.product_key,
        "initial_balance": acc.initial_balance, "steps": acc.steps,
        "drawdown_type": acc.drawdown_type, "profit_split_pct": acc.profit_split_pct,
        "weekend_trading": bool(getattr(acc, "weekend_trading", False)),
        # Portal rysuje z tego plakietke „Copytrading" i — co wazniejsze —
        # odswieza liczby tylko na kontach, za ktorymi stoi realny rachunek.
        "copytrading": bool(getattr(acc, "copytrading", False)),
        # On-demand Payout: bez limitu 14 dni między wnioskami na tym koncie.
        "ondemand_payout": bool(getattr(acc, "ondemand_payout", False)),
        "mt5_backed": bool(getattr(acc, "mt5_backed", False)),
        "max_lots": getattr(acc, "max_lots", 0.0) or 0.0,
        "phase": acc.phase, "status": acc.status,
        "balance": round(acc.balance, 2), "equity": round(acc.equity, 2),
        "open_pnl": round(acc.open_pnl, 2), "breach_reason": acc.breach_reason,
        "platform_login": acc.platform_login,
        "platform_server": acc.platform_server,
        "cert_token": acc.cert_token,
        "source": acc.source, "grant_note": acc.grant_note,
        "bogo_paid_size": getattr(acc, "bogo_paid_size", None),
        "created_at": acc.created_at.isoformat() if acc.created_at else None,
        # Rozmiar następnego planu ALBO None (konto poniżej progu albo już na
        # szczycie drabiny). Portal rysuje z tego wybór „wypłata czy wyższy
        # plan", więc liczy to jedno miejsce w kodzie.
        "scale_up_to": poller.scale_offer(acc),
        "scale_trigger_pct": poller.SCALE_TRIGGER_PCT,
        "scale_count": int(getattr(acc, "scale_count", 0) or 0),
        "payout_available": _payout_available(acc),
        "payout_days_left": poller.payout_days_left(acc),
        "day_reset_at": _next_day_reset(),
        # Fazy konta do wyboru w Analytics (Phase 1 / Phase 2 / Funded) —
        # każda liczona osobno, bo awans zaczyna konto od zera.
        "phase_started_at": acc.phase_started_at.isoformat() if acc.phase_started_at else None,
        "phases": [{"phase": o["phase"], "label": o["label"], "current": o["current"],
                    "from": o["from"].isoformat() if o["from"] else None,
                    "to": o["to"].isoformat() if o["to"] else None}
                   for o in _phase_windows(acc)],
    }
    if admin_view:
        d["payout_pool_usd"] = getattr(acc, "payout_pool_usd", None)
        d["mt5_backed"] = bool(getattr(acc, "mt5_backed", True))
        d["bot_enabled"] = bool(getattr(acc, "bot_enabled", False))
        d["bot_paused"] = bool(getattr(acc, "bot_paused", False))
        d["bot_style"] = getattr(acc, "bot_style", None)
        # Przez `normalize_pace`, bo konta włączone przed przejściem na tempa
        # liczone w transakcjach na dzień mają w bazie starą nazwę.
        d["bot_pace"] = (tradebot.normalize_pace(acc.bot_pace)
                         if getattr(acc, "bot_pace", None) else None)
        d["bot_target_pct"] = getattr(acc, "bot_target_pct", 0.0) or 0.0
        d["bot_outcome"] = _bot_outcome(acc)
        # Weekend liczony w czasie serwera MT5, a nie w przeglądarce admina —
        # inaczej panel pokazywałby inny stan rynku niż ten, którym kieruje się bot.
        d["market_closed"] = tradebot.market_closed_for(acc)
    if with_credentials:
        d["platform_password"] = acc.platform_password
    if with_metrics:
        d["metrics"] = _metrics_for(acc)
    return d


def _cert_eligible(acc: Account) -> bool:
    return not (acc.phase == "eval_1" and acc.status != "funded")


def _ensure_cert_token(session, acc: Account) -> str | None:
    if not _cert_eligible(acc):
        return None
    if not acc.cert_token:
        acc.cert_token = secrets.token_urlsafe(16)[:32]
        session.commit()
    return acc.cert_token


def _mask_name(full_name: str) -> str:
    """Publiczny ranking nie może ujawniać pełnych nazwisk klientów."""
    parts = [p for p in (full_name or "").split() if p]
    if not parts:
        return "Anonymous Trader"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0]}."


PHASE_LABEL = {"eval_1": "Phase 1", "eval_2": "Phase 2", "funded": "Funded"}


def _bez_strefy(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _phase_windows(acc: Account) -> list[dict]:
    """Okna faz konta, od najstarszej: faza, etykieta, [od, do), czy bieżąca.

    Awans zostawia to samo konto i ten sam login, a transakcje i snapshoty nie
    niosą fazy — granice odtwarzamy z dat na koncie: `phase_started_at` to start
    fazy bieżącej, `prev_phase_started_at` start poprzedniej. Pierwsza faza nie
    ma dolnej granicy (wszystko sprzed pierwszego awansu to Phase 1), więc konto
    bez awansu wygląda dokładnie jak dawniej. Gdy daty brak (np. admin wyczyścił
    historię), okna się nie dzieli — lepiej całość niż zmyślony podział.
    """
    kolej = ["eval_1", "eval_2", "funded"] if (acc.steps or 1) >= 2 else ["eval_1", "funded"]
    teraz = acc.phase if acc.phase in kolej else None
    start = _bez_strefy(acc.phase_started_at)
    prev = _bez_strefy(acc.prev_phase_started_at)
    okna: list[tuple[str, datetime | None, datetime | None]]
    if teraz is None or kolej.index(teraz) == 0 or start is None:
        okna = [(acc.phase, None, None)]
    elif teraz == "funded" and (acc.scale_count or 0) > 0:
        # Po skalowaniu konto to nowy rachunek od zera — historia sprzed
        # skalowania nie jest żadną z faz tego konta, więc jej nie pokazujemy.
        okna = [(teraz, start, None)]
    elif kolej.index(teraz) == 1:
        okna = [(kolej[0], None, start), (teraz, start, None)]
    elif prev is not None and prev < start:
        okna = [(kolej[0], None, prev), (kolej[1], prev, start), (teraz, start, None)]
    else:
        okna = [(kolej[1], None, start), (teraz, start, None)]
    return [{"phase": f, "label": PHASE_LABEL.get(f, f), "from": od, "to": do,
             "current": do is None} for f, od, do in okna]


def _phase_window(acc: Account, phase: str | None) -> tuple[datetime | None, datetime | None]:
    """[od, do) wybranej fazy; bez parametru albo z nieznaną fazą — bieżąca.

    Domyślnie bieżąca faza: po awansie konto startuje „od zera", więc widok
    konta i Analytics liczą tylko jej transakcje, a poprzednia faza zostaje
    do obejrzenia z wyboru w Analytics."""
    okna = _phase_windows(acc)
    for o in okna:
        if phase and o["phase"] == phase:
            return o["from"], o["to"]
    return okna[-1]["from"], okna[-1]["to"]


def _w_oknie(ts: datetime | None, od: datetime | None, do: datetime | None) -> bool:
    ts = _bez_strefy(ts)
    if ts is None:
        return od is None
    return (od is None or ts >= od) and (do is None or ts < do)


CURVE_POINTS = 300


def _curve_from_snapshots(session, acc: Account, od=None, do=None) -> list[dict]:
    """Awaryjna krzywa dla kont bez ani jednej transakcji (np. sam feed sim).

    Próbkuje CAŁĄ historię fazy, a nie ostatnie 300 tyknięć pollera — przy
    stojącym koncie te ostatnie mają identyczne equity i dawały płaską kreskę
    zamiast wykresu.
    """
    q = session.query(EquitySnapshot).filter(EquitySnapshot.account_id == acc.id)
    if od is not None:
        q = q.filter(EquitySnapshot.ts >= od)
    if do is not None:
        q = q.filter(EquitySnapshot.ts < do)
    total = q.count()
    if total <= CURVE_POINTS:
        snaps = q.order_by(EquitySnapshot.ts).all()
    else:
        step = total // CURVE_POINTS + 1
        snaps = q.filter(EquitySnapshot.id % step == 0).order_by(EquitySnapshot.ts).all()
        last = q.order_by(EquitySnapshot.ts.desc()).first()
        if last is not None and (not snaps or snaps[-1].id != last.id):
            snaps.append(last)
    return [{"i": i, "ts": s.ts.isoformat(), "equity": round(s.equity, 2),
             "balance": round(s.balance, 2), "kind": "tick"} for i, s in enumerate(snaps)]


def _equity_curve(session, acc: Account, phase: str | None = None) -> list[dict]:
    """Krzywa equity indeksowana LICZBĄ TRANSAKCJI — jak na dashboardach propów.

    Punkt 0 to kapitał startowy, każdy kolejny — stan konta po n-tej zamkniętej
    transakcji (`i` = numer transakcji na osi poziomej). Wypłaty wchodzą
    chronologicznie jako krok w dół przy tym samym `i` (nie są transakcją), więc
    ostatni punkt zgadza się co do centa z saldem konta. Otwarta pozycja dokłada
    punkt z bieżącym equity — tam i tylko tam `equity` różni się od `balance`.

    Tylko jedna faza (domyślnie bieżąca): awans zeruje saldo, więc krzywa
    Phase 2 startuje od kapitału startowego, a nie od końca Phase 1.
    """
    od, do = _phase_window(acc, phase)
    trades = [t for t in (session.query(Trade)
                          .filter(Trade.account_id == acc.id, Trade.status == "closed")
                          .order_by(Trade.closed_at, Trade.id).all())
              if _w_oknie(t.closed_at or t.opened_at, od, do)]
    if not trades:
        return _curve_from_snapshots(session, acc, od, do)

    payouts = [p for p in (session.query(Payout)
                           .filter(Payout.account_id == acc.id, Payout.balance_reset.is_(True),
                                   Payout.profit_amount > 0)
                           .order_by(Payout.ts).all())
               if _w_oknie(p.ts, od, do)]
    running = acc.initial_balance
    first_ts = trades[0].opened_at or trades[0].closed_at
    out = [{"i": 0, "ts": first_ts.isoformat(), "equity": round(running, 2),
            "balance": round(running, 2), "kind": "start"}]

    def _drain_payouts(until, at_index: int) -> None:
        nonlocal running
        while payouts and (until is None or (payouts[0].ts and payouts[0].ts <= until)):
            p = payouts.pop(0)
            running -= p.profit_amount
            out.append({"i": at_index, "ts": p.ts.isoformat(), "equity": round(running, 2),
                        "balance": round(running, 2), "kind": "payout",
                        "payout": round(p.profit_amount, 2)})

    for n, t in enumerate(trades, start=1):
        closed = t.closed_at or t.opened_at
        _drain_payouts(closed, n - 1)
        running += t.pnl
        out.append({"i": n, "ts": closed.isoformat(), "equity": round(running, 2),
                    "balance": round(running, 2), "kind": "trade", "symbol": t.symbol,
                    "side": t.side, "lots": t.lots, "pnl": round(t.pnl, 2)})
    _drain_payouts(None, len(trades))

    floating = 0.0 if do is not None else sum(
        t.pnl for t in session.query(Trade)
        .filter(Trade.account_id == acc.id, Trade.status == "open").all())
    if floating:
        out.append({"i": len(trades) + 1, "ts": datetime.now(timezone.utc).isoformat(),
                    "equity": round(running + floating, 2), "balance": round(running, 2),
                    "kind": "open", "pnl": round(floating, 2)})
    return out


def _account_detail(session, acc: Account, admin_view: bool = False) -> dict:
    """Pełny widok konta: metryki + krzywa equity + breachy + wypłaty."""
    breaches = (session.query(Breach).filter(Breach.account_id == acc.id)
                .order_by(Breach.ts.desc()).all())
    payouts = session.query(Payout).filter(Payout.account_id == acc.id).all()
    preqs = session.query(PayoutRequest).filter(PayoutRequest.account_id == acc.id).all()
    d = _account_dict(acc, with_credentials=True, admin_view=admin_view)
    if admin_view and acc.trader_id:
        tr = session.get(Trader, acc.trader_id)
        d["trader_email"] = tr.email if tr else None
        # Slide-over pokazuje akcje zaproszenia do portalu tylko klientom,
        # których konto założono ZA nich i hasło wciąż nie istnieje.
        d["trader_must_set_password"] = bool(tr.must_set_password) if tr else False
    d["equity_curve"] = _equity_curve(session, acc)
    d["breaches"] = [{"ts": b.ts.isoformat(), "type": b.type, "detail": b.detail} for b in breaches]
    d["payouts"] = [{"ts": p.ts.isoformat(), "profit_amount": p.profit_amount,
                     "trader_share": p.trader_share, "paid": p.paid} for p in payouts]
    d["payout_requests"] = [{"id": r.id, "profit_amount": r.profit_amount,
                             "trader_share": r.trader_share, "status": r.status} for r in preqs]
    return d


def _product_dict(p: Product) -> dict:
    return {"key": p.key, "label": p.label, "account_size": p.account_size, "steps": p.steps,
            "popular": p.account_size == catalog.POPULAR_SIZE,
            "price_usd": p.price_usd, "profit_target_p1": p.profit_target_p1,
            "profit_target_p2": p.profit_target_p2, "max_daily_loss_pct": p.max_daily_loss_pct,
            "max_overall_loss_pct": p.max_overall_loss_pct, "drawdown_type": p.drawdown_type,
            "min_trading_days": p.min_trading_days, "profit_split_pct": p.profit_split_pct,
            "max_lots": getattr(p, "max_lots", 0.0) or 0.0}


def _maile_traderow(session, trader_ids) -> dict[int, str]:
    """Maile wielu traderów jednym zapytaniem — listy w panelu pokazują je przy
    każdym wierszu, a `session.get` w pętli to tyle round-tripów, ile wierszy."""
    ids = {i for i in trader_ids if i}
    if not ids:
        return {}
    return dict(session.query(Trader.id, Trader.email).filter(Trader.id.in_(ids)).all())


def _konta_po_id(session, account_ids) -> dict[int, Account]:
    ids = {i for i in account_ids if i}
    if not ids:
        return {}
    return {a.id: a for a in session.query(Account).filter(Account.id.in_(ids)).all()}


# --- wiersze techniczne z importu ewidencji ---------------------------------
# Za adresem `…@imported.local` nie stoi klient, tylko wiersz z CSV-ki wypłat
# (`payout_import._email_techniczny`). W księdze pieniędzy są niezbędne, ale na
# listach, po których admin szuka LUDZI, tonią prawdziwe wiersze. Filtr jest po
# stronie serwera, bo to nazwiska prawdziwych osób — nie ma powodu wysyłać ich
# do przeglądarki tylko po to, żeby JS je schował.

def _nie_import():
    return ~Trader.email.like(f"%{payout_import.TECHNICZNA_DOMENA}")


def _konto_nie_import(session):
    """To samo dla zapytań po `Account` — z jawną gałęzią na NULL.

    `Account.trader_id` jest nullowalny (konta z puli nie mają właściciela), a
    `NOT IN (…)` daje w SQL-u dla NULL-a wynik NULL, czyli „nie przechodzi".
    Bez `is_(None)` obok, włączenie filtru po cichu zabierałoby z listy całą
    pulę — awaria, która wygląda jak działający filtr.
    """
    techniczni = session.query(Trader.id).filter(
        Trader.email.like(f"%{payout_import.TECHNICZNA_DOMENA}"))
    return or_(Account.trader_id.is_(None), ~Account.trader_id.in_(techniczni))


def _placacy_id(session):
    """Traderzy, którzy ZAPŁACILI — kryterium podziału „klient vs. free signup".

    Płacący = ma opłacone zamówienie za >$0, które nie jest grantem. Grant
    (provider="grant", $0) to konto wręczone za darmo — BOGO, prezent od
    admina, import archiwalnej wypłaty — więc sam w sobie nie robi z nikogo
    klienta. Rejestracja też nie: lead, który założył konto portalowe i nigdy
    nie kupił, ma nie zaśmiecać list i statystyk, po których patrzy się na
    BIZNES. Kanał płatności (stripe/mock/manual) jest celowo bez znaczenia.
    """
    return session.query(Order.trader_id).filter(
        Order.status == "paid", Order.provider != "grant", Order.amount_usd > 0)


def _konto_wreczone():
    """Konto, które NAPRAWDĘ komuś wydaliśmy — bez wierszy archiwalnych.

    Import ewidencji i Payout BOT zakładają konto pod wypłatę, która wydarzyła
    się kiedyś indziej (`payout_import.zapisz`): `source="grant"`, więc dla
    każdego guardu pytającego „czy ten człowiek już coś ode mnie dostał"
    wygląda jak wręczony challenge. Adres tam bywa PRAWDZIWY (techniczny jest
    tylko fallbackiem dla wierszy bez maila), więc filtr po `@imported.local`
    tych wierszy nie łapie.

    Skutek bez tego wyjątku: ktoś, komu kiedyś wypłaciliśmy pieniądze — czyli
    najlepszy możliwy kandydat — jako jedyny nie mógł dostać darmowego
    challenge'a, a panel twierdził, że konto już ma.

    Gałąź na NULL jest konieczna: `!=` daje w SQL-u dla NULL-a wynik NULL, więc
    bez niej wypadłyby wszystkie konta bez notatki, czyli kupione.
    """
    return or_(Account.grant_note.is_(None),
               Account.grant_note != payout_import.IMPORT_NOTE)


# --------------------------------------------------------------------------- #
#  AUTH / onboarding                                                          #
# --------------------------------------------------------------------------- #
class SignupIn(BaseModel):
    # Limity jak kolumny w bazie: za długie pole to czytelne 422, nie 500 z Postgresa.
    email: str = Field(max_length=180)
    password: str = Field(max_length=128)
    full_name: str = Field(default="", max_length=120)
    referral: str | None = Field(default=None, max_length=64)
    terms_accepted: bool = False
    # Osobna, dobrowolna zgoda na maile marketingowe (przypomnienia o koszyku, oferty). Domyślnie NIE.
    marketing_opt_in: bool = False
    # Token z widgetu Cloudflare Turnstile; wymagany tylko, gdy klucze są ustawione.
    turnstile_token: str | None = Field(default=None, max_length=2048)


class LoginIn(BaseModel):
    email: str = Field(max_length=180)
    password: str = Field(max_length=128)


SESSION_COOKIE = "pf_session"

# Rate-limit endpointów auth (credential stuffing, mail-bombing przez /forgot,
# masowe zakładanie kont). Liczniki w bazie, bo na Vercelu każda instancja ma
# własną pamięć; pamięć zostaje tylko jako zapas, gdy baza nie odpowiada.
_RL_HITS: dict[str, list[float]] = {}
_RL_DISABLED = os.getenv("RATE_LIMIT_OFF", "false").lower() == "true"
# Wzorzec mieszka teraz w `fields`, zeby serwer i formularze mialy jedna regule.
_EMAIL_RX = fields.EMAIL_RX


def _client_ip(request: Request) -> str:
    return (request.headers.get("x-forwarded-for")
            or (request.client.host if request.client else "")).split(",")[0].strip()


def _rate_limit(request: Request, bucket: str, limit: int, window: int = 60,
                klucz: str | None = None) -> None:
    """Najwyżej `limit` prób na `window` s; domyślnie per IP, `klucz` zamiast IP (np. konto)."""
    if _RL_DISABLED:
        return
    key = f"{bucket}:{klucz or _client_ip(request) or '?'}"[:160]
    now = time.time()
    try:
        n = _rl_policz_w_bazie(key, int(now // window * window))
    except Exception as e:  # pragma: no cover - logowanie ważniejsze niż licznik
        print(f"[rate-limit] baza nie odpowiada, licznik w pamięci: {e}")
        n = _rl_policz_w_pamieci(key, now, window)
    if n > limit:
        raise HTTPException(429, "Too many attempts. Try again in a minute.")


def _rl_policz_w_bazie(key: str, okno: int) -> int:
    from sqlalchemy import text
    with engine.begin() as conn:
        n = conn.execute(text(
            "INSERT INTO rate_limits (key, window_start, hits) VALUES (:k, :w, 1) "
            "ON CONFLICT (key, window_start) DO UPDATE SET hits = rate_limits.hits + 1 "
            "RETURNING hits"), {"k": key, "w": okno}).scalar_one()
        if random.random() < 0.01:
            conn.execute(text("DELETE FROM rate_limits WHERE window_start < :t"),
                         {"t": int(time.time()) - 86_400})
    return n


def _rl_policz_w_pamieci(key: str, now: float, window: int) -> int:
    hits = [t for t in _RL_HITS.get(key, []) if now - t < window] + [now]
    _RL_HITS[key] = hits
    if len(_RL_HITS) > 10_000:                      # GC starych wpisow
        for k in [k for k, v in _RL_HITS.items() if now - v[-1] > 600]:
            _RL_HITS.pop(k, None)
    return len(hits)


# Limit wyżej trzyma liczniki w pamięci jednej instancji, a na Vercelu każda ma
# własne, więc 01.12.2026 ktoś założył ~100 kont w 5 minut. Ten liczy z bazy
# (zgody z rejestracji mają IP i czas), czyli działa na wszystkich instancjach.
SIGNUPS_PER_IP_PER_HOUR = 3


def _limit_rejestracji_ip(session, request: Request) -> None:
    if _RL_DISABLED:
        return
    ip = _client_ip(request)
    if not ip:
        return
    od = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    n = (session.query(func.count(ConsentRecord.id))
         .filter(ConsentRecord.kind.in_(("signup", "signup_google")),
                 ConsentRecord.ip == ip, ConsentRecord.created_at >= od).scalar() or 0)
    if n >= SIGNUPS_PER_IP_PER_HOUR:
        raise HTTPException(429, "Too many accounts were created from this network. "
                                 "Try again in an hour, or contact support.")


# Limit wyżej liczy konta z JEDNEGO adresu. 01.12.2026 przyszło 529 rejestracji
# z 280 adresów, w większości przez prawdziwe konta Google — żaden limit na IP
# ani captcha tego nie widzi, widać to dopiero w sumie. Gdy rejestracji jest
# nienaturalnie dużo, nowe konta dalej powstają (prawdziwy klient nie może
# odbić się od ściany), ale dostają `signup_hold`: bez darmowej Trade Case,
# powitania i maili marketingowych, dopóki admin ich nie zwolni.
SIGNUP_SURGE_KLUCZ = "signup_surge"
_RODZAJE_REJESTRACJI = ("signup", "signup_google")


def _nalot_stan(session) -> dict:
    wpis = session.get(AppSetting, SIGNUP_SURGE_KLUCZ)
    try:
        stan = json.loads(wpis.value) if wpis and wpis.value else {}
    except ValueError:
        stan = {}
    return stan if isinstance(stan, dict) else {}


def _nalot_chwila(stan: dict, pole: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stan[pole])
    except (KeyError, TypeError, ValueError):
        return None


def _nalot_liczby(session, teraz: datetime) -> tuple[int, int]:
    def ile(minut):
        return (session.query(func.count(ConsentRecord.id))
                .filter(ConsentRecord.kind.in_(_RODZAJE_REJESTRACJI),
                        ConsentRecord.created_at >= teraz - timedelta(minutes=minut)).scalar() or 0)
    return ile(15), ile(60)


def nalot_trwa() -> bool:
    """Czy konto zakładane w tej chwili ma dostać `signup_hold`.

    Własna sesja i własny commit: wynik musi przetrwać także wtedy, gdy
    rejestracja, która go wywołała, skończy się błędem — inaczej alert szedłby
    przy każdej kolejnej próbie. Awaria nie blokuje rejestracji.
    """
    p15, p60 = settings.signup_surge_15min, settings.signup_surge_hour
    if p15 <= 0 and p60 <= 0:
        return False
    teraz = datetime.now(timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        stan = _nalot_stan(session)
        wyciszony = _nalot_chwila(stan, "off_until")
        if wyciszony and wyciszony > teraz:      # admin kliknął „End surge now”
            return False
        do = _nalot_chwila(stan, "until")
        trwal = bool(do and do > teraz)
        n15, n60 = _nalot_liczby(session, teraz)
        przekroczony = (p15 > 0 and n15 >= p15) or (p60 > 0 and n60 >= p60)
        if not przekroczony:
            return trwal
        wpis = session.get(AppSetting, SIGNUP_SURGE_KLUCZ)
        if wpis is None:
            wpis = AppSetting(key=SIGNUP_SURGE_KLUCZ, value="")
            session.add(wpis)
        wpis.value = json.dumps({
            "until": (teraz + timedelta(hours=settings.signup_surge_hold_hours)).isoformat(),
            "since": stan.get("since") if trwal else teraz.isoformat()})
        if not trwal:
            # Konta, które próg wywołały, powstały tuż PRZED wykryciem.
            wczesniejsze = [i for (i,) in session.query(ConsentRecord.trader_id).filter(
                ConsentRecord.kind.in_(_RODZAJE_REJESTRACJI), ConsentRecord.trader_id.isnot(None),
                ConsentRecord.created_at >= teraz - timedelta(minutes=60 if p15 <= 0 else 15)).all()]
            if wczesniejsze:
                (session.query(Trader)
                 .filter(Trader.id.in_(wczesniejsze), Trader.is_admin.isnot(True))
                 .update({Trader.signup_hold: True}, synchronize_session=False))
        session.commit()
        if not trwal:
            _alert_o_nalocie(n15, n60)
        return True
    except Exception as e:  # pragma: no cover - rejestracja ważniejsza niż licznik
        print(f"[signup-surge] {e}")
        return False
    finally:
        session.close()


def _alert_o_nalocie(n15: int, n60: int) -> None:
    """Raz na nalot: dzwonek i push w panelu oraz DM na Telegramie do adminów."""
    tytul = "Signup surge: new accounts are on hold"
    tresc = (f"{n15} sign-ups in the last 15 min, {n60} in the last hour. New accounts still work, "
             "but their free Trade Case and marketing mail wait for you: Clients → Held.")
    notify.notify_admins("admin_signup_surge", tytul, tresc, url="/admin#clients:held",
                         tag="signup_surge")

    def _dm():
        try:
            session = SessionLocal()
            try:
                admini = [u for (u,) in session.query(Trader.telegram_user_id).filter(
                    Trader.is_admin.is_(True), Trader.telegram_user_id.isnot(None)).all()]
            finally:
                session.close()
            for u in admini:
                telegram.send_dm(u, f"⚠️ {tytul}\n{tresc}\n{settings.app_base_url}/admin")
        except Exception as e:  # pragma: no cover
            print(f"[signup-surge] telegram: {e}")
    notify.w_tle(_dm)


def _kraj_z_ip(request: Request) -> str | None:
    """ISO2 kraju z nagłówka, który Vercel dokleja do każdego requestu.

    Bez geoip i bez zewnętrznych wywołań: `x-vercel-ip-country` jest darmowy
    i zawsze obecny na produkcji, a lokalnie i w testach go nie ma — wtedy
    wynik to None i nic się nie psuje. „XX" (nieznany) i śmieci też dają None,
    żeby kolumna trzymała wyłącznie kody, które `countries` rozpozna.
    """
    kod = (request.headers.get("x-vercel-ip-country") or "").strip().upper()
    return kod if len(kod) == 2 and kod.isalpha() and kod != "XX" else None


def _kraj_do_ceny(request: Request, trader: Trader | None = None,
                  imp: bool | None = None) -> str | None:
    """Kraj do ceny regionalnej. Zwykle IP przegladajacego, ale admin wchodzacy
    „oczami klienta" (token imp) ma polskie IP i widzial pelne ceny u klienta
    z Indii. Przy podgladzie bierzemy wiec kraj, z ktorego loguje sie KLIENT
    (KYC i tak dochodzi w regional.region). Podglad = kasa: to samo idzie
    do checkout/preview i checkout."""
    if imp is None:
        imp = bool(getattr(request.state, "impersonated", False))
    if imp and trader is not None:
        return trader.last_login_country or trader.signup_country
    return _kraj_z_ip(request)


def _ustaw_ciasteczko_sesji(response: Response, token: str) -> None:
    """Zapisuje sesje w ciasteczku, zeby SERWER mogl bramkowac strone /admin.

    API dalej uwierzytelnia sie naglowkiem Authorization — ciasteczko sluzy
    wylacznie do decyzji „czy w ogole wydac te strone", wiec nie otwiera drogi
    do CSRF. HttpOnly, bo JavaScript i tak trzyma swoj token osobno.
    """
    response.set_cookie(SESSION_COOKIE, token, max_age=auth.TOKEN_MAX_AGE,
                        httponly=True, samesite="lax",
                        secure=settings.app_base_url.startswith("https"))


def _zaufane_ip(tr: Trader) -> list[str]:
    try:
        return [str(i) for i in json.loads(tr.trusted_ips or "[]")]
    except ValueError:
        return []


def _wyslij_kod_admina(tr: Trader, kod: str, ip: str, kraj: str | None) -> bool:
    """DM z kodem do admina; bez podpiętego Telegrama (albo gdy DM nie dojdzie)
    do pozostałych adminów z Telegramem — wtedy to oni przekazują kod."""
    tekst = (f"🔐 Admin sign-in from a new network\n"
             f"Account: {tr.email}\nIP: {ip or '?'} ({kraj or '?'})\n\n"
             f"Code: {kod}  (valid 10 min)\n\n"
             f"Not you? Do not share the code and change this account's password.")
    session = SessionLocal()
    try:
        inni = [u for (u,) in session.query(Trader.telegram_user_id).filter(
            Trader.is_admin.is_(True), Trader.telegram_user_id.isnot(None),
            Trader.id != tr.id).all()]
    finally:
        session.close()
    for adresaci in ([tr.telegram_user_id] if tr.telegram_user_id else [], inni):
        if any([telegram.send_dm(u, tekst)[0] for u in adresaci]):
            return True
    return False


def _sesja_albo_2fa(request: Request, response: Response, tr: Trader) -> dict:
    """Wynik udanego logowania: sesja, a dla admina z nowego IP najpierw kod z Telegrama.

    Jedyne miejsce wydające sesję po haśle/Google/resecie — nowa ścieżka
    logowania z pominięciem tej funkcji ominęłaby 2FA admina.
    """
    mfa = auth.wymaga_2fa(tr)
    ip = _client_ip(request)
    if mfa and ip not in _zaufane_ip(tr):
        bilet, kod = auth.make_mfa_ticket(tr.id, tr.password_hash, ip)
        if not _wyslij_kod_admina(tr, kod, ip, _kraj_z_ip(request)):
            raise HTTPException(503, "We could not send your sign-in code to Telegram. "
                                     "Try again in a minute.")
        return {"mfa_required": True, "mfa_ticket": bilet}
    token = auth.make_token(tr.id, tr.password_hash, mfa=mfa)
    _ustaw_ciasteczko_sesji(response, token)
    return {"token": token}


class MfaIn(BaseModel):
    ticket: str = Field(max_length=600)
    code: str = Field(max_length=12)


@app.post("/api/auth/2fa")
def admin_2fa(payload: MfaIn, request: Request, response: Response):
    """Drugi krok logowania admina: kod z Telegrama wymienia bilet na sesję,
    a IP trafia na listę zaufanych (następne logowanie z niego idzie bez kodu).

    Limit także per konto: kod ma tylko 10^6 wartości, a IP da się zmieniać.
    """
    _rate_limit(request, "admin_2fa", 5)
    bilet = auth.parse_mfa_ticket(payload.ticket)
    if bilet is None:
        raise HTTPException(401, "This sign-in has expired. Log in again")
    tid = int(bilet["tid"])
    _rate_limit(request, "admin_2fa_konto", 10, 3600, klucz=str(tid))
    ip = _client_ip(request)
    if bilet.get("ip") != ip:
        raise HTTPException(401, "Your network changed during sign-in. Log in again")
    session = SessionLocal()
    try:
        tr = session.get(Trader, tid)
        if not tr or not tr.is_admin or bilet.get("pwf") != auth._pw_fp(tr.password_hash):
            raise HTTPException(401, "This sign-in has expired. Log in again")
        if not auth.mfa_code_ok(bilet, payload.code):
            raise HTTPException(401, "Wrong code. Check the latest message from the bot")
        tr.trusted_ips = json.dumps(([i for i in _zaufane_ip(tr) if i != ip] + [ip])[-10:])
        session.commit()
        token = auth.make_token(tr.id, tr.password_hash, mfa=True)
        _ustaw_ciasteczko_sesji(response, token)
        return {"token": token, "trader": {"id": tr.id, "email": tr.email,
                "full_name": tr.full_name, "is_admin": True,
                "referral_code": tr.referral_code}}
    finally:
        session.close()


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, authorization: str | None = Header(default=None)):
    """Wylogowanie unieważnia sesje po stronie serwera: skopiowany token przestaje działać.
    Token z nagłówka (portal) albo z cookie (panel); podgląd „oczami klienta" niczego nie odwołuje."""
    token = (authorization.split(" ", 1)[1].strip() if authorization and authorization.lower().startswith("bearer ")
             else request.cookies.get(SESSION_COOKIE))
    dane = auth._parse_session(token) if token else None
    if dane and not dane.get("imp"):
        session = SessionLocal()
        try:
            tr = session.get(Trader, int(dane["tid"]))
            if tr:
                tr.sessions_revoked_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)   # token ma czas w sekundach
                session.commit()
        finally:
            session.close()
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


class ForgotIn(BaseModel):
    email: str = Field(max_length=180)


class ResetIn(BaseModel):
    token: str
    password: str


RESET_MAILE_NA_GODZINE = 3


def _w_newsletterze(session, email: str) -> bool:
    """Adres zapisany (i niewypisany) do newslettera, czyli z udzieloną zgodą na maile marketingowe."""
    return session.query(NewsletterSubscriber).filter(
        func.lower(NewsletterSubscriber.email) == email.lower(),
        NewsletterSubscriber.unsubscribed_at.is_(None)).first() is not None


@app.post("/api/auth/forgot")
def forgot_password(payload: ForgotIn, request: Request):
    """Zawsze 200 — odpowiedź nie może zdradzać, czy e-mail istnieje w bazie.

    Dopasowanie przez `lower()` po OBU stronach: adresy z importu wypłat i z
    Google bywają w bazie z wielkiej litery, a porównanie 1:1 kończyło się dla
    nich cichym „wysłaliśmy" bez maila. To akurat ci klienci, którzy hasła
    nigdy nie ustawiali, więc reset jest ich jedyną drogą do portalu.
    """
    _rate_limit(request, "forgot", 5)
    session = SessionLocal()
    try:
        tr = (session.query(Trader)
              .filter(func.lower(Trader.email) == payload.email.strip().lower()).first())
        # Limit IP siedzi w pamięci jednej instancji; ten liczy z dziennika maili, więc
        # wiele adresów IP nie zasypie jednej skrzynki. Odpowiedź zostaje ta sama.
        if tr and (session.query(func.count(MailLog.id))
                   .filter(MailLog.event == "password_reset", MailLog.to_email == tr.email,
                           MailLog.ts >= datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)).scalar() or 0) >= RESET_MAILE_NA_GODZINE:
            tr = None
        if tr:
            # Odcisk hasła w tokenie = link jednorazowy (po resecie hash sie
            # zmienia i ten sam link juz nie przejdzie walidacji).
            token = auth.make_reset_token(tr.id, tr.password_hash)
            reset_url = f"{_public_base(request)}/portal?reset={token}"
            notify.send("password_reset", tr.email,
                        {"name": tr.full_name or tr.email, "reset_url": reset_url})
        return {"ok": True, "message": "If that e-mail exists, a reset link is on its way."}
    finally:
        session.close()


@app.post("/api/auth/reset")
def reset_password(payload: ResetIn, request: Request, response: Response):
    # Dwa rodzaje linków kończą się na tym samym ekranie: godzinny reset
    # („forgot password") i 7-dniowe zaproszenie do konta założonego za
    # klienta. Różnią się tylko solą i oknem ważności — walidacja odcisku
    # hasła niżej jest wspólna, więc oba są jednorazowe.
    parsed = auth.parse_reset_token(payload.token) or auth.parse_setup_token(payload.token)
    if parsed is None:
        raise HTTPException(400, "This reset link is invalid or has expired. Request a new one")
    tid, pwf = parsed
    if len(payload.password) < 8:
        raise HTTPException(400, "The password must be at least 8 characters long")
    session = SessionLocal()
    try:
        tr = session.get(Trader, tid)
        if not tr:
            raise HTTPException(400, "This reset link is invalid or has expired. Request a new one")
        if pwf and pwf != auth._pw_fp(tr.password_hash):
            # Hash już inny niż przy wysyłce linku — link zużyty albo hasło
            # zmienione w międzyczasie. (Tokeny bez pwf: krotkie okno przejsciowe.)
            # W KAŻDYM z tych przypadków hasło już istnieje, więc „poproś o nowy
            # link" to zła rada — klient z dwoma mailami (zakup + BOGO) klikał
            # drugi link i szedł w reset, mając świeżo ustawione hasło. Fraza
            # "already set" jest markerem dla portalu (przełącza na logowanie).
            raise HTTPException(400, "Your password is already set — this link was "
                                     "used or replaced by a newer one. Log in with "
                                     "your password, or request a new link if you "
                                     "don't remember it")
        # PRZED zapisem, bo za chwilę flaga znika: to jedyne miejsce, w którym
        # widać różnicę między „klient odebrał konto z zaproszenia" (dziennik
        # w panelu żyje z tego rozróżnienia) a zwykłym „zapomniałem hasła".
        odebral_konto = bool(tr.must_set_password)
        tr.password_hash = auth.hash_password(payload.password)
        tr.password_set = True
        # Hasło właśnie zaczęło istnieć — konto przestaje być „założone za kogoś".
        tr.must_set_password = False
        session.commit()
        telemetry.track("account_claimed" if odebral_konto else "password_reset", tr.id)
        # Auto-login po udanym resecie — nowy token jest zwiazany z nowym haslem,
        # wszystkie starsze sesje wlasnie umarly.
        return {"ok": True, **_sesja_albo_2fa(request, response, tr),
                "trader": {"id": tr.id, "email": tr.email, "full_name": tr.full_name,
                           "is_admin": tr.is_admin, "referral_code": tr.referral_code}}
    finally:
        session.close()


def _budzet_maili_rejestracji(nowe_konto: bool = False) -> None:
    """429, gdy rejestracje zużyły swoją część dziennego limitu SMTP.

    Sprawdzane PRZED założeniem konta albo zmianą kodu: człowiek dostaje jasne
    „spróbuj za godzinę”, zamiast konta, do którego kod nigdy nie przyjdzie.
    Przy zakładaniu konta jest jeszcze druga droga: Google ręczy za adres,
    więc taka rejestracja nie potrzebuje maila z kodem.
    """
    if notify.budzet_rejestracji_wyczerpany():
        if nowe_konto and settings.google_client_id:
            raise HTTPException(429, "We can't send confirmation e-mails right now. Sign up with "
                                     "“Continue with Google” instead, or try again in about an hour")
        raise HTTPException(429, "We're receiving an unusual number of sign-ups right now. "
                                 "Please try again in about an hour")


def _wyslij_mail_weryfikacyjny(request: Request, tr: Trader) -> None:
    verify_url = f"{_public_base(request)}/portal?verify={auth.make_verify_token(tr.id)}"
    notify.send("verify_email", tr.email,
                {"name": tr.full_name or tr.email, "code": tr.email_verify_code,
                 "verify_url": verify_url})


def _potwierdz_email(session, tr: Trader) -> None:
    if tr.email_verified:
        return
    tr.email_verified = True
    tr.email_verify_code = None
    session.commit()
    # Konto z nalotu: 01.12.2026 powitania to 396 z 855 maili, które zjadły limit.
    if not tr.signup_hold:
        notify.send("welcome", tr.email, {"name": tr.full_name or tr.email})


class VerifyTokenIn(BaseModel):
    token: str


@app.post("/api/auth/verify-email")
def verify_email(payload: VerifyTokenIn):
    """Weryfikacja linkiem z maila — działa również bez zalogowania."""
    tid = auth.parse_verify_token(payload.token)
    session = SessionLocal()
    try:
        tr = session.get(Trader, tid) if tid else None
        if not tr:
            raise HTTPException(400, "This verification link is invalid or has expired. Request a new one")
        _potwierdz_email(session, tr)
        return {"ok": True}
    finally:
        session.close()


class VerifyCodeIn(BaseModel):
    code: str


@app.post("/api/me/verify-email")
def verify_email_code(payload: VerifyCodeIn, request: Request,
                      trader: Trader = Depends(auth.current_trader)):
    # 6-cyfrowy kod bez limitu prób dałoby się brute-force'ować (1M kombinacji).
    _rate_limit(request, "verify_code", 5)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if not tr.email_verified:
            if not tr.email_verify_code or payload.code.strip() != tr.email_verify_code:
                raise HTTPException(400, "Wrong code. Check the e-mail we sent you")
            _potwierdz_email(session, tr)
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/me/verify-email/resend")
def resend_verify_email(request: Request, trader: Trader = Depends(auth.current_trader)):
    # Bez limitu = mail-bombing wpisanego adresu i palenie kwoty SMTP.
    _rate_limit(request, "verify_resend", 3)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if not tr.email_verified:
            _budzet_maili_rejestracji()
            tr.email_verify_code = f"{secrets.randbelow(1_000_000):06d}"
            session.commit()
            _wyslij_mail_weryfikacyjny(request, tr)
        return {"ok": True}
    finally:
        session.close()


class ChangeEmailIn(BaseModel):
    email: str


@app.post("/api/me/verify-email/change-address")
def change_unverified_email(payload: ChangeEmailIn, request: Request,
                            trader: Trader = Depends(auth.current_trader)):
    """Poprawka literówki w adresie PRZED weryfikacją. Po potwierdzeniu adres
    jest tożsamością konta (login, faktury, poświadczenia MT5) — zmienia go
    już tylko support."""
    _rate_limit(request, "verify_change", 5)
    email = payload.email.strip().lower()
    if not _EMAIL_RX.fullmatch(email):
        raise HTTPException(400, "Enter a valid e-mail address")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if tr.email_verified:
            raise HTTPException(400, "Your e-mail is already verified. Contact support to change it")
        if email == tr.email:
            raise HTTPException(400, "This is already the address on your account")
        klopot = fields.signup_email_problem(email)
        if klopot:
            raise HTTPException(400, klopot)
        if (session.query(Trader).filter(Trader.id != tr.id, or_(
                Trader.email == email, Trader.email_canon == fields.email_canon(email))).first()):
            raise HTTPException(409, "An account with this e-mail already exists")
        _budzet_maili_rejestracji()
        tr.email = email
        tr.email_verify_code = f"{secrets.randbelow(1_000_000):06d}"
        session.commit()
        _wyslij_mail_weryfikacyjny(request, tr)
        return {"ok": True, "email": tr.email}
    finally:
        session.close()


@app.post("/api/auth/signup")
def signup(payload: SignupIn, request: Request, response: Response):
    _rate_limit(request, "signup", 5)
    email = payload.email.strip().lower()
    if not _EMAIL_RX.fullmatch(email):
        raise HTTPException(400, "Enter a valid e-mail address")
    # Login/zmiana hasla wymagaja >=8 — signup nie moze byc jedyna furtka
    # do zalozenia konta ze slabszym haslem.
    if len(payload.password) < 8:
        raise HTTPException(400, "The password must be at least 8 characters long")
    if not payload.terms_accepted:
        raise HTTPException(400, "You must accept the Terms of Service and Privacy Policy")
    if legal.is_restricted(_kraj_z_ip(request)):
        raise HTTPException(403, legal.RESTRICTED_MESSAGE)
    # Literówka w domenie albo skrzynka jednorazowa: kod i tak by nie doszedł,
    # a mail zszedłby z dziennego limitu.
    klopot = fields.signup_email_problem(email)
    if klopot:
        raise HTTPException(400, klopot)
    # Captcha przy rejestracji e-mailem (Google sam odsiewa boty).
    if settings.signup_captcha_enabled and not vusdt.verify_turnstile(
            payload.turnstile_token, _client_ip(request)):
        raise HTTPException(400, "Captcha verification failed. Complete the check and try again")
    # Pole bywa ukryte (rejestracja przez Google), wiec puste zostaje dozwolone —
    # ale jesli cos wpisano, ma to byc imie i nazwisko, a nie „Dawid53".
    nazwa = (payload.full_name or "").strip()
    if nazwa:
        try:
            nazwa = fields.person_name(nazwa, "Full name")
        except ValueError as e:
            raise HTTPException(400, str(e))
    session = SessionLocal()
    try:
        _limit_rejestracji_ip(session, request)
        # Ten sam adres w innym zapisie (Gmail: kropki, „+tag”) to to samo konto.
        istnieje = (session.query(Trader).filter(Trader.email == email).first()
                    or session.query(Trader)
                    .filter(Trader.email_canon == fields.email_canon(email)).first())
        if not istnieje:
            _budzet_maili_rejestracji(nowe_konto=True)
        if istnieje:
            # Samo „konto już istnieje" brzmi jak pomyłka serwera, gdy człowiek
            # zakładał je przez Google (wtedy hasła NIE MA i logowanie hasłem
            # nigdy nie zadziała) albo urwał rejestrację na kodzie z maila.
            # Odpowiedź mówi, którędy wejść — bez tego jedyną drogą jest support.
            if istnieje.google_sub:
                raise HTTPException(400, "This e-mail is already signed up with Google — "
                                         "use the “Continue with Google” button below")
            if not istnieje.email_verified:
                raise HTTPException(400, "This e-mail is already registered but not confirmed yet. "
                                         "Log in and we will send you a new confirmation code")
            raise HTTPException(400, "An account with this e-mail already exists. "
                                     "Log in instead, or use “Forgot password?”")
        # Kod polecajacy tylko istniejacy — literowka nie moze cicho przypisac
        # prowizji do nikogo (ani zostac w bazie jako smiec).
        referred_by = None
        if payload.referral:
            ref = payload.referral.strip().upper()
            if session.query(Trader).filter(Trader.referral_code == ref).first():
                referred_by = ref
        # token_hex(3) to 16.7 mln kombinacji — kolizja rzadka, ale UNIQUE
        # na kolumnie zamienialby ja w 500; kilka prob zamyka temat.
        for _ in range(5):
            code = _gen_ref_code()
            if not session.query(Trader).filter(Trader.referral_code == code).first():
                break
        tr = Trader(
            email=email, password_hash=auth.hash_password(payload.password),
            full_name=nazwa, referral_code=code,
            referred_by=referred_by,
            email_verified=False, email_verify_code=f"{secrets.randbelow(1_000_000):06d}",
            signup_hold=nalot_trwa(),
            password_set=True,
            terms_accepted_at=datetime.now(timezone.utc),
            signup_country=_kraj_z_ip(request), last_login_country=_kraj_z_ip(request),
            # Zgoda z checkboxa albo wcześniejszy zapis do newslettera (ta sama zgoda na maile marketingowe).
            notify_marketing=bool(payload.marketing_opt_in) or _w_newsletterze(session, email),
        )
        session.add(tr)
        session.flush()
        legal.record_consent(session, kind="signup", request=request, trader_id=tr.id,
                             detail="Terms of Service + Privacy Policy, checkbox")
        if payload.marketing_opt_in:
            legal.record_consent(session, kind="marketing", request=request, trader_id=tr.id,
                                 detail="Marketing emails (checkout reminders, offers), optional checkbox at signup")
        elif tr.notify_marketing:
            legal.record_consent(session, kind="marketing", request=request, trader_id=tr.id, email=email,
                                 detail="Marketing emails: consent given earlier on the newsletter form")
        session.commit()
        # welcome idzie dopiero po potwierdzeniu adresu — najpierw sam kod
        _wyslij_mail_weryfikacyjny(request, tr)
        telemetry.track("signup", tr.id, referred=bool(referred_by))
        token = auth.make_token(tr.id, tr.password_hash)
        _ustaw_ciasteczko_sesji(response, token)
        return {"token": token, "trader": {"id": tr.id, "email": tr.email,
                "full_name": tr.full_name, "referral_code": tr.referral_code}}
    finally:
        session.close()


@app.post("/api/auth/login")
def login(payload: LoginIn, request: Request, response: Response):
    _rate_limit(request, "login", 10)
    session = SessionLocal()
    try:
        tr = session.query(Trader).filter(Trader.email == payload.email.strip().lower()).first()
        if not tr or not auth.verify_password(payload.password, tr.password_hash):
            # Konto założone przez Google nie ma hasła, które klient zna — sam
            # „wrong password" kończył się mailem do supportu. Rejestracja i tak
            # zdradza, że adres jest z Google, więc nic tu nie wycieka.
            if tr and tr.google_sub and not _haslo_ustawione(tr):
                raise HTTPException(401, "This account was created with Google. Use “Continue "
                                         "with Google”, or set a password with “Forgot password?”")
            raise HTTPException(401, "Wrong e-mail or password")
        # Kraj z IP przy KAŻDYM logowaniu: konto założone za klienta przez
        # panel nie ma `signup_country` i to jest jego pierwszy sygnał geo.
        kraj = _kraj_z_ip(request)
        if kraj:
            tr.last_login_country = kraj
            session.commit()
        telemetry.track("login", tr.id)
        return {**_sesja_albo_2fa(request, response, tr), "trader": {"id": tr.id, "email": tr.email,
                "full_name": tr.full_name, "is_admin": tr.is_admin, "referral_code": tr.referral_code}}
    finally:
        session.close()


def _google_tokeninfo(credential: str) -> dict:
    """Weryfikacja id_tokenu Google przez oficjalny endpoint tokeninfo.

    Stdlib zamiast biblioteki JWT: wolumen logowań jest mały, a tokeninfo
    sprawdza podpis i wygaśnięcie po stronie Google (błędny/wygasły token
    to odpowiedź 4xx -> ValueError). Funkcja modułowa, żeby testy mogły ją
    podmienić bez sieci.
    """
    import urllib.parse
    import urllib.request
    url = "https://oauth2.googleapis.com/tokeninfo?" + urllib.parse.urlencode(
        {"id_token": credential})
    try:
        with urllib.request.urlopen(url, timeout=6) as r:  # noqa: S310
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:  # HTTPError/URLError/timeout/JSON — jedna ścieżka: odmowa
        raise ValueError(f"tokeninfo failed: {e}")


class GoogleAuthIn(BaseModel):
    credential: str                 # id_token z przycisku GIS
    referral: str | None = None     # kod polecający z ?ref= (jak w signup)
    # Turnstile tylko przy zakładaniu konta; logowanie istniejących go nie wymaga.
    turnstile_token: str | None = Field(default=None, max_length=2048)


@app.post("/api/auth/google")
def google_login(payload: GoogleAuthIn, request: Request, response: Response):
    """„Sign in with Google": jedno wejście dla logowania i rejestracji.

    Konto dobierane po `sub`, potem po e-mailu (podpięcie istniejącego);
    brak konta = rejestracja z nieużywalnym hasłem (reset e-mailem działa)
    i adresem uznanym za zweryfikowany — potwierdził go Google.
    """
    if not settings.google_login_enabled:
        # Wzorzec jak /admin: niewłączona funkcja nie istnieje.
        raise HTTPException(404, "Not Found")
    _rate_limit(request, "google", 10)
    try:
        claims = _google_tokeninfo(payload.credential)
    except ValueError:
        raise HTTPException(401, "Google sign-in failed. Please try again")
    if (claims.get("aud") != settings.google_client_id
            or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or claims.get("email_verified") not in (True, "true")
            or not claims.get("email")):
        raise HTTPException(401, "Google sign-in failed. Please try again")
    email = str(claims["email"]).strip().lower()
    sub = str(claims.get("sub") or "")[:64]
    session = SessionLocal()
    try:
        tr = session.query(Trader).filter(Trader.google_sub == sub).first() if sub else None
        if tr is None:
            tr = session.query(Trader).filter(Trader.email == email).first()
            if tr is not None and sub and not tr.google_sub:
                tr.google_sub = sub                       # podpięcie istniejącego konta
                # Konto z NIEPOTWIERDZONYM adresem mógł założyć ktokolwiek —
                # także ktoś, kto podszył się pod ten e-mail i zna swoje hasło.
                # Google właśnie udowodnił, kto jest właścicielem adresu, więc
                # hasło ustawione przez nieznaną osobę przestaje działać (a nowy
                # hash zmienia odcisk, czyli ubija jej otwarte sesje).
                if tr.email_verified is False:
                    tr.password_hash = auth.hash_password(secrets.token_urlsafe(24))
                    tr.password_set = False
        nowy = tr is None
        # Konto założone ZA klienta czeka na odbiór. Google ręczy za adres tak
        # samo jak klik w link zaproszenia, więc pierwsze wejście przez Google
        # to claim — bez tego klient normalnie korzystał z portalu, a panel do
        # końca świata pokazywał „Awaiting Claim".
        odebral_konto = not nowy and bool(tr.must_set_password)
        if odebral_konto:
            tr.must_set_password = False
        if nowy:
            # Only a NEW registration is refused: an existing customer must still
            # be able to sign in (and reach support) while travelling.
            if legal.is_restricted(_kraj_z_ip(request)):
                raise HTTPException(403, legal.RESTRICTED_MESSAGE)
            # 428 = portal pokazuje widget i ponawia ten sam credential z tokenem.
            if settings.signup_captcha_enabled:
                if not payload.turnstile_token:
                    raise HTTPException(428, "Complete the security check to finish signing up")
                if not vusdt.verify_turnstile(payload.turnstile_token, _client_ip(request)):
                    raise HTTPException(400, "Captcha verification failed. Complete the check and try again")
            _limit_rejestracji_ip(session, request)
            referred_by = None
            if payload.referral:
                ref = payload.referral.strip().upper()
                if session.query(Trader).filter(Trader.referral_code == ref).first():
                    referred_by = ref
            for _ in range(5):
                code = _gen_ref_code()
                if not session.query(Trader).filter(Trader.referral_code == code).first():
                    break
            tr = Trader(
                email=email,
                # Konto Google nie ma hasła — losowy, nieużywalny hash blokuje
                # logowanie hasłem, a "forgot password" pozwala je nadać.
                password_hash=auth.hash_password(secrets.token_urlsafe(24)),
                full_name=str(claims.get("name") or "").strip()[:120],
                referral_code=code, referred_by=referred_by,
                google_sub=sub or None,
                password_set=False,        # hasło losowe — klient go nie zna
                # False tylko na moment: _potwierdz_email niżej przestawia flagę
                # i wysyła welcome — tą samą ścieżką co klik w link z maila.
                email_verified=False,
                signup_hold=nalot_trwa(),
                # Klauzula pod przyciskiem: kontynuacja przez Google = zgoda.
                terms_accepted_at=datetime.now(timezone.utc),
                signup_country=_kraj_z_ip(request),
            )
            session.add(tr)
            session.flush()
            legal.record_consent(session, kind="signup_google", request=request, trader_id=tr.id,
                                 detail="Terms of Service + Privacy Policy, notice under the Google button")
        kraj = _kraj_z_ip(request)
        if kraj:
            tr.last_login_country = kraj
        # Google ręczy za adres — potwierdzenie + mail powitalny idą wspólną
        # ścieżką weryfikacji (idempotentne: zweryfikowani nic nie dostają,
        # więc zwykłe logowanie Google nie spamuje welcome'em).
        _potwierdz_email(session, tr)
        session.commit()   # domyka linkowanie google_sub u już zweryfikowanych
        telemetry.track("account_claimed" if odebral_konto
                        else ("signup" if nowy else "login"), tr.id, google=True)
        return {**_sesja_albo_2fa(request, response, tr), "trader": {"id": tr.id, "email": tr.email,
                "full_name": tr.full_name, "is_admin": tr.is_admin,
                "referral_code": tr.referral_code}}
    finally:
        session.close()


def _ui_prefs_dict(trader: Trader) -> dict:
    """ui_prefs to string JSON w bazie — do klienta zawsze idzie obiekt."""
    try:
        return json.loads(trader.ui_prefs or "{}") or {}
    except ValueError:
        return {}


def _notify_dict(tr: Trader) -> dict:
    """Przełączniki kategorii powiadomień tradera. `support` (odpowiedzi zespołu
    w czacie) siedzi w ui_prefs, bo nie ma własnej kolumny — brak wpisu = włączone."""
    return {"updates": bool(tr.notify_updates), "trading": bool(tr.notify_trading),
            "payouts": bool(tr.notify_payouts), "marketing": bool(tr.notify_marketing),
            "support": _ui_prefs_dict(tr).get("notify_support") is not False}


def _affiliate_earned(session, trader: Trader) -> float:
    """Prowizja naliczona ŁĄCZNIE z opłaconych zamówień poleconych traderów."""
    # Granty (BOGO) niosą amount_usd opłaconego tieru dla faktury, ale to
    # NIE jest druga płatność — bez tego filtra prowizja liczyłaby się 2×.
    paid_orders = (session.query(Order)
                   .join(Trader, Trader.id == Order.trader_id)
                   .filter(Trader.referred_by == trader.referral_code, Order.status == "paid",
                           Order.provider != "grant").all())
    return round(sum(o.amount_usd for o in paid_orders) * catalog.AFFILIATE_COMMISSION_PCT / 100.0, 2)


def _affiliate_claimed(session, trader_id: int) -> float:
    """Prowizja już claimnięta (store credit lub vUSDT).

    Store credit: nota `affiliate:claim`. vUSDT: `affiliate:claim:vusdt`."""
    suma = (session.query(func.coalesce(func.sum(CreditLedger.amount), 0.0))
            .filter(CreditLedger.trader_id == trader_id,
                    CreditLedger.note.like("affiliate:claim%")).scalar())
    return round(float(suma or 0), 2)


# Konta z kampanii "free challenge" (założone ZA klienta): tym osobom portal
# przypomina co kilka dni popupem o opinii na Trustpilot. Lista w kodzie, nie
# w publicznym JS — inaczej wyciekłyby adresy klientów. Zmiana listy = deploy.
#
# The addresses are personal data, so they live in the REVIEW_NUDGE_EMAILS
# environment variable (comma-separated), not in the repository.
_TRUSTPILOT_NUDGE = frozenset(
    a.strip().lower() for a in settings.review_nudge_emails.split(",") if a.strip())


@app.get("/api/auth/me")
def me(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        referred = session.query(Trader).filter(Trader.referred_by == trader.referral_code).count()
        commission = _affiliate_earned(session, trader)
        claimed = _affiliate_claimed(session, trader.id)
        return {"id": trader.id, "email": trader.email, "full_name": trader.full_name,
                "is_admin": trader.is_admin, "kyc_status": trader.kyc_status,
                "review_nudge": (trader.email or "").lower() in _TRUSTPILOT_NUDGE,
                # Czy weryfikacja jest w ogóle otwarta (patrz `kyc_dostepne`) —
                # portal ma pokazać powód zamiast formularza, który i tak dostanie 403.
                "kyc_available": kyc_dostepne(session, trader.id),
                # Portal wstrzymany do czasu akceptacji dokumentów: reszta API
                # odpowie 403 (`auth.portal_wstrzymany`), więc portal ma pokazać
                # ścianę z formularzem KYC zamiast pustego panelu z błędami.
                "kyc_locked": bool(trader.kyc_locked),
                "email_verified": trader.email_verified is not False,
                "password_set": _haslo_ustawione(trader),
                "google": bool(trader.google_sub),
                # potrzebne, żeby formularz KYC podświetlił zapisany kraj na liście
                "kyc_country": trader.kyc_country,
                "kyc_reject_reason": trader.kyc_reject_reason,
                "ui_prefs": _ui_prefs_dict(trader),
                # Panel: czy konto jest sparowane z Telegramem (podpis akcji na
                # kanale LEADS). Dla zwyklych traderow zawsze False i nieuzywane.
                "telegram_linked": bool(trader.telegram_user_id),
                "telegram_username": trader.telegram_username,
                "first_name": trader.first_name, "last_name": trader.last_name, "phone": trader.phone,
                "phone_country": trader.phone_country,
                "referral_code": trader.referral_code,
                "credits_usd": round(float(trader.credits_usd or 0), 2),
                # engagement: streak i punkty bonusowe dla portalu mobilnego
                "bonus_points": trader.bonus_points or 0,
                "checkin_streak": trader.checkin_streak or 0,
                "checkin_last": trader.checkin_last,
                "reveal_last": trader.reveal_last,
                "streak_freezes": trader.streak_freezes or 0,
                "notify": _notify_dict(trader),
                "affiliate": {"referred": referred, "commission_pct": catalog.AFFILIATE_COMMISSION_PCT,
                              "commission_earned": commission,
                              "commission_claimed": claimed,
                              "commission_unclaimed": round(max(0.0, commission - claimed), 2)}}
    finally:
        session.close()


AFFILIATE_CLAIM_MIN_USD = 10.0


class AffiliateClaimIn(BaseModel):
    method: str = "store_credit"  # store_credit | vusdt


@app.post("/api/me/affiliate/claim")
def affiliate_claim(payload: AffiliateClaimIn = Body(default_factory=AffiliateClaimIn),
                    trader: Trader = Depends(auth.current_trader)):
    """Claim prowizji afiliacyjnej: store credit albo vUSDT (bez cash / support).

    unclaimed = naliczone − suma wpisów `affiliate:claim%`. Blokada wiersza
    tradera zamyka wyścig dwóch równoległych claimów."""
    method = (payload.method or "store_credit").strip().lower()
    if method not in ("store_credit", "vusdt"):
        raise HTTPException(400, "Claim method must be store_credit or vusdt")
    session = SessionLocal()
    try:
        tr = (session.query(Trader).filter(Trader.id == trader.id)
              .with_for_update().first())
        earned = _affiliate_earned(session, tr)
        claimed = _affiliate_claimed(session, tr.id)
        kwota = round(max(0.0, earned - claimed), 2)
        if kwota < AFFILIATE_CLAIM_MIN_USD:
            raise HTTPException(400, "No claimable commission yet")
        if method == "store_credit":
            tr.credits_usd = round(float(tr.credits_usd or 0) + kwota, 2)
            session.add(CreditLedger(trader_id=tr.id, amount=kwota, note="affiliate:claim"))
            session.commit()
            telemetry.track("affiliate_claim", tr.id, amount=kwota, method="store_credit")
            return {"claimed_usd": kwota, "method": "store_credit",
                    "credits_usd": tr.credits_usd,
                    "commission_claimed": round(claimed + kwota, 2),
                    "commission_unclaimed": 0.0}
        portfel = _zapisany_portfel(tr)
        if not portfel or not portfel.get("address"):
            raise HTTPException(
                400, "Save a Polygon wallet in Payouts before claiming as vUSDT")
        # Ledger zdejmuje unclaimed; nota trzyma adres do wysyłki vUSDT.
        # Nie tworzymy PayoutRequest na koncie tradingowym — to nie jest nagroda funded.
        addr = str(portfel.get("address") or "")[:42]
        session.add(CreditLedger(
            trader_id=tr.id, amount=kwota,
            note=f"affiliate:claim:vusdt:{addr}"))
        session.commit()
        telemetry.track("affiliate_claim", tr.id, amount=kwota, method="vusdt",
                        wallet=addr)
        return {"claimed_usd": kwota, "method": "vusdt", "status": "queued",
                "wallet": addr,
                "credits_usd": round(float(tr.credits_usd or 0), 2),
                "commission_claimed": round(claimed + kwota, 2),
                "commission_unclaimed": 0.0}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  SKLEP / checkout (Stripe + mock)                                           #
# --------------------------------------------------------------------------- #
class CheckoutIn(BaseModel):
    product_key: str
    coupon: str | None = None
    promo_code: str | None = None      # kod „Upgrade Your Size" (nie kupon rabatowy)
    weekend_trading: bool = False
    split_boost: bool = False          # +10 pp splitu (tylko Instant; pilnuje billing)
    ondemand_payout: bool = False      # bez limitu 14 dni między wnioskami
    copytrading: bool = False          # kopiowanie miedzy wlasnymi kontami + wiele urzadzen
    use_credits: bool = True           # False = zostaw kredyty sklepowe na później
    # Dane potrzebne do założenia konta demo MT5 na nazwisko klienta.
    # Zbierane w kroku płatności; zapisywane na profilu tradera.
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    phone_country: str | None = None   # ISO2 z listy krajów; dlugosc numeru zalezy od kraju
    # Obowiązkowa deklaracja z panelu „Before you purchase" (jeden checkbox).
    # consent_risk / consent_immediate: stare pola, przyjmowane i ignorowane
    # (strony partnerów i JS z cache wciąż je wysyłają).
    consent_terms: bool = False
    consent_risk: bool = False
    consent_immediate: bool = False
    consent_version: str | None = None
    # "card" (Stripe) albo "crypto" (USDT TRC-20 — tylko z cena regionalna).
    pay_method: str = "card"


def _trader_id_z_authorization(authorization: str | None) -> int | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    dane = auth._parse_session(authorization.split(" ", 1)[1].strip())
    return int(dane["tid"]) if dane else None


@app.get("/api/coupon/{code}")
def coupon_preview(code: str, authorization: str | None = Header(default=None)):
    """Podgląd rabatu dla LP / portalu — te same reguły co checkout dla kodów osobistych.

    Globalne kupony (WELCOME10…) działają anonimowo. LUCKY* i PF-* wymagają
    sesji i aktywnego prawa użycia: inaczej kreator obiecywałby rabat, a modal
    zakupu dopiero wywalał „personal and no longer active".
    """
    kod = code.strip().upper()
    tid = _trader_id_z_authorization(authorization)

    if kod in catalog.LUCKY_CODES:
        if tid is None:
            raise HTTPException(401, "Sign in to use this personal coupon")
        session = SessionLocal()
        try:
            tr = session.get(Trader, tid)
            if not tr or not billing._lucky_active(tr, kod):
                raise HTTPException(400, "This coupon is personal and no longer active")
            return {"code": kod, "pct": catalog.COUPONS[kod]}
        finally:
            session.close()

    if kod.startswith(loyalty.CODE_PREFIX):
        if tid is None:
            raise HTTPException(401, "Sign in to use this personal coupon")
        session = SessionLocal()
        try:
            tr = session.get(Trader, tid)
            if not tr:
                raise HTTPException(401, "Sign in to use this personal coupon")
            k = loyalty.find_usable(session, tr, kod)
            if k is None:
                raise HTTPException(400, billing._powod_odmowy(session, tr, kod))
            return {"code": kod, "pct": k.pct}
        finally:
            session.close()

    pct = catalog.COUPONS.get(kod)
    if not pct:
        raise HTTPException(404, "Unknown coupon code")
    return {"code": kod, "pct": pct}


@app.get("/api/promo")
def promo_check(code: str = ""):
    """Walidacja kodu „Upgrade Your Size" dla belki na landingu i portalu.

    Celowo bez 404: belka rozróżnia zły kod od wygasłej promocji jednym polem
    `valid`, a treść komunikatu zostaje po stronie frontu.
    """
    # `code` jest jawne, póki promocja trwa — landing i tak drukuje je każdemu
    # w pasku promo; baner upsellu w portalu aplikuje je jednym klikiem.
    return {"valid": bool(catalog.promo_active() and catalog.promo_code_ok(code)),
            "name": catalog.PROMO_NAME, "upgrade": "next size up",
            "code": settings.promo_upgrade_code if catalog.promo_active() else None}


def _products_payload(session, trader_id: int | None = None,
                      kraj: str | None = None) -> list[dict]:
    """Katalog planów w kształcie /api/products — używany też do wstrzyknięcia
    danych w HTML landingu, żeby konfigurator nie czekał na fetch.

    `trader_id=None` = kontekst anonimowy: dochodzą wyłącznie oferty GLOBALNE.
    Cena po ofercie liczona tą samą `offers.price_after`, którą woła
    `billing.compute_price` — kafelek nigdy nie obieca innej kwoty niż kasa.
    """
    prods = session.query(Product).filter(Product.active == True).order_by(Product.steps, Product.account_size).all()  # noqa: E712
    # Cena regionalna (PPP) dla kraju z IP (+ KYC zalogowanego): `price_usd`
    # to JUŻ cena tego kupującego, więc site.js, hero i portal liczą kupon od
    # niej tak samo jak billing.compute_price. Katalogowa jedzie obok.
    trader = session.get(Trader, trader_id) if trader_id else None
    reg = regional.region(session, kraj, trader)
    krypto = crypto_pay.dostepne(session, reg)
    # Cel promocji dołączony do każdego planu: landing i portal pokazują
    # DOKŁADNIE to, co zrobi checkout (jedno źródło prawdy).
    upgrades = catalog.upgrade_map(prods)
    zywe = offers.live_for(session, trader_id)
    oferowany_copytrading = catalog.copytrading_offered(session)
    oferowany_split_boost = catalog.split_boost_offered(session)
    out = []
    for p in prods:
        d = _product_dict(p)
        baza = regional.cena(p.price_usd, reg)
        # Bez `regional` i `list_price_usd` w odpowiedzi: cena regionalna ma byc
        # po prostu „cena". Klient (ani DevTools) nie widzi, ze to rabat z kraju,
        # wiec nikt z drozszego kraju nie szuka obejscia przez VPN/inne konto.
        d["price_usd"] = baza
        d["weekend_fee_usd"] = regional.cena(catalog.WEEKEND_ADDON_USD, reg)
        d["ondemand_fee_usd"] = regional.cena(catalog.ondemand_payout_fee_usd(p), reg)
        d["crypto_available"] = krypto
        cel = upgrades.get(p.key)
        d["promo_upgrade_size"] = cel.account_size if cel else None
        d["promo_upgrade_label"] = cel.label if cel else None
        oferta = max((o for o in zywe if offers.covers(o, p) and o.discount_pct > 0),
                     key=lambda o: o.discount_pct, default=None)
        d["offer_pct"] = oferta.discount_pct if oferta else None
        d["offer_price_usd"] = offers.price_after(p, oferta, baza) if oferta else None
        d["offer_ends_at"] = (oferta.ends_at.isoformat() if oferta else None)
        # Flagi globalne jadą przy każdym planie — UI koszyka/karty czyta ten
        # sam słownik (steps + offered) bez ekstra round-tripu.
        d["copytrading_offered"] = oferowany_copytrading
        d["copytrading_fee_usd"] = regional.cena(catalog.COPYTRADING_ADDON_USD, reg)
        d["split_boost_offered"] = oferowany_split_boost
        d["split_boost_fee_usd"] = regional.cena(catalog.SPLIT_BOOST_ADDON_USD, reg)
        d["split_boost_pp"] = catalog.SPLIT_BOOST_PP
        out.append(d)
    return out


@app.get("/api/products")
def list_products(request: Request, authorization: str | None = Header(default=None)):
    # Katalog jest publiczny, ale ZALOGOWANY dostaje w kafelkach takze swoje
    # oferty imienne — token czytamy best-effort, bez 401 dla anonima.
    tid = None
    imp = False
    if authorization and authorization.lower().startswith("bearer "):
        dane = auth._parse_session(authorization.split(" ", 1)[1].strip())
        if dane:
            tid = int(dane["tid"])
            imp = bool(dane.get("imp"))
    session = SessionLocal()
    try:
        kraj = (_kraj_do_ceny(request, session.get(Trader, tid), imp=True)
                if imp and tid else _kraj_z_ip(request))
        return _products_payload(session, tid, kraj)
    finally:
        session.close()


@app.get("/api/me/offers")
def my_offers(trader: Trader = Depends(auth.current_trader)):
    """Żywe oferty flash zalogowanego (globalne + imienne) — na baner w portalu."""
    session = SessionLocal()
    try:
        return {"offers": [offers.offer_dict(o) for o in offers.live_for(session, trader.id)]}
    finally:
        session.close()


def _dane_klienta(payload: CheckoutIn, trader: Trader) -> tuple[str, str, str, str]:
    """Sprawdza dane do rejestracji konta MT5 i zwraca je w formie do zapisu.

    Pusty formularz oznacza „zostaw to, co juz jest na profilu" — ale tylko gdy
    profil ma komplet. Bez tego warunku walidacje omijaloby sie, wysylajac
    zadanie bez tych pol.
    """
    puste = not any([(payload.first_name or "").strip(), (payload.last_name or "").strip(),
                     (payload.phone or "").strip()])
    komplet = all([(trader.first_name or "").strip(), (trader.last_name or "").strip(),
                   (trader.phone or "").strip()])
    if puste and komplet:
        return trader.first_name, trader.last_name, trader.phone, trader.phone_country or ""
    try:
        imie = fields.person_name(payload.first_name, "First name")
        nazwisko = fields.person_name(payload.last_name, "Last name")
        tel, kraj = fields.phone(payload.phone_country, payload.phone)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return imie, nazwisko, tel, kraj


@app.post("/api/checkout")
def checkout(payload: CheckoutIn, request: Request,
             trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        if not payload.consent_terms:
            raise HTTPException(
                400, "Please accept the purchase declaration before continuing")
        if legal.is_restricted(_kraj_z_ip(request)) or legal.is_restricted(payload.phone_country):
            raise HTTPException(403, legal.RESTRICTED_MESSAGE)
        # Te trzy pola ida prosto do formularza rejestracji konta demo u brokera,
        # wiec smiec = nieudany provisioning po pobraniu platnosci. Walidujemy
        # PRZED zapisem i przed utworzeniem zamowienia.
        imie, nazwisko, tel, kraj = _dane_klienta(payload, trader)
        billing.save_customer_details(
            session, trader,
            first_name=imie, last_name=nazwisko, phone=tel, phone_country=kraj,
        )
        telemetry.track(
            "checkout_consent", trader.id,
            version=(payload.consent_version or legal.DOCS_VERSION),
            terms=True, risk=True, immediate=True,
        )
        wynik = billing.create_checkout(session, trader, payload.product_key, payload.coupon,
                                        promo_code=payload.promo_code,
                                        weekend_trading=payload.weekend_trading,
                                        split_boost=payload.split_boost,
                                        ondemand_payout=payload.ondemand_payout,
                                        copytrading=payload.copytrading,
                                        use_credits=payload.use_credits,
                                        kraj_ip=_kraj_do_ceny(request, trader),
                                        pay_method=payload.pay_method)
        # The proof of the purchase declaration sits next to the ORDER it belongs
        # to (version of the documents, time, IP) — telemetry above is analytics
        # only and is deleted with the customer's events.
        legal.record_consent(session, kind="checkout", request=request, trader_id=trader.id,
                             order_id=wynik.get("order_id"),
                             detail="terms+refund+risk")
        session.commit()
        if wynik.get("crypto"):
            # Klient może zamknąć okno płatności — adres i dokładna kwota zostają w mailu.
            o = session.get(Order, wynik["order_id"])
            if o is not None:
                try:
                    _mail_oczekujemy_na_platnosc(session, o)
                except Exception as e:  # noqa: BLE001 — mail nie blokuje zamówienia
                    print(f"[crypto] mail z danymi wpłaty nie wyszedł: {e}")
        return wynik
    finally:
        session.close()


@app.get("/api/checkout/preview")
def checkout_preview(product_key: str, request: Request, coupon: str | None = None,
                     promo_code: str | None = None,
                     weekend: bool = False, split_boost: bool = False, ondemand: bool = False,
                     copytrading: bool = False,
                     use_credits: bool = True,
                     trader: Trader = Depends(auth.current_trader)):
    """Podgląd rozbicia ceny dla modala zakupu — dokładnie ta sama matematyka
    co realny checkout (billing.compute_price), tylko bez tworzenia zamówienia.
    Serwer i tak liczy wszystko ponownie przy POST /api/checkout."""
    session = SessionLocal()
    try:
        q = billing.compute_price(session, trader, product_key, coupon,
                                  promo_code=promo_code, weekend_trading=weekend,
                                  split_boost=split_boost, ondemand_payout=ondemand,
                                  copytrading=copytrading,
                                  use_credits=use_credits,
                                  kraj_ip=_kraj_do_ceny(request, trader))
        # Bez `regional`/`list_price_usd` — patrz _products_payload.
        return {"plan_price_usd": q["plan_price_usd"],
                "crypto_available": crypto_pay.dostepne(session, q["regional"]),
                "discount_pct": q["discount_pct"],
                "discount_usd": q["discount_usd"], "weekend_fee_usd": q["weekend_fee_usd"],
                "split_boost_fee_usd": q["split_boost_fee_usd"],
                "ondemand_payout_fee_usd": q["ondemand_payout_fee_usd"],
                "copytrading_fee_usd": q["copytrading_fee_usd"],
                "credits_used": q["credits_used"], "total_due_usd": q["total_due_usd"],
                "discount_source": q["discount_source"], "offer_title": q["offer_title"],
                "credits_balance": round(float(trader.credits_usd or 0), 2)}
    finally:
        session.close()


@app.get("/api/checkout/crypto/{order_id}")
async def checkout_crypto_status(order_id: int, trader: Trader = Depends(auth.current_trader)):
    """Status wpłaty USDT dla okna płatności. Przy okazji sprawdza łańcuch
    (najwyżej raz na 15 s), więc klient widzi potwierdzenie od razu, a nie po
    minucie crona."""
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if o is None or o.trader_id != trader.id or o.provider != "crypto":
            raise HTTPException(404, "Order not found")
        oplacone = []
        if o.status == "pending":
            oplacone = await asyncio.to_thread(crypto_pay.sprawdz_z_limitem, session)
            session.refresh(o)
            crypto_pay.pelne_dolary(session, o)
        dane = crypto_pay.dane_platnosci(session, o)
    finally:
        session.close()
    if oplacone:
        await _kopnij_provisioning("crypto-status")
    return dane


class CryptoTxIn(BaseModel):
    tx: str = Field(..., max_length=80)


@app.post("/api/checkout/crypto/{order_id}/tx")
async def checkout_crypto_tx(order_id: int, payload: CryptoTxIn,
                             trader: Trader = Depends(auth.current_trader)):
    """Klient wkleja TXID i klika „I've sent it”: zapisujemy hash i od razu
    sprawdzamy lancuch (limit 5 s zamiast 15, bo to swiadome klikniecie)."""
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if o is None or o.trader_id != trader.id or o.provider != "crypto":
            raise HTTPException(404, "Order not found")
        crypto_pay.zglos_tx(session, o, payload.tx)
        oplacone = []
        if o.status == "pending":
            oplacone = await asyncio.to_thread(crypto_pay.sprawdz_z_limitem, session, 5.0)
            session.refresh(o)
        dane = crypto_pay.dane_platnosci(session, o)
    finally:
        session.close()
    if oplacone or dane["status"] == "paid":
        await _kopnij_provisioning("crypto-tx")
    return dane


async def _kopnij_provisioning(skad: str) -> None:
    """Jak po ręcznym „Mark paid”: realne MT5 dostaje konto od razu, nie na ticku."""
    try:
        await poller.provision_kickoff()
    except Exception as e:  # najbliższy tick i tak dokończy
        print(f"[{skad}] natychmiastowy provisioning nie wyszedł: {e}")


@app.post("/api/checkout/{order_id}/mock-complete")
def mock_complete(order_id: int, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        return billing.mock_complete(session, order_id, trader.id)
    finally:
        session.close()


@app.post("/api/stripe/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    session = SessionLocal()
    try:
        wynik = billing.handle_webhook(session, payload, sig)
    finally:
        session.close()
    # Jak przy mark-paid: opłacone konto ma dostać rachunek z puli od ręki,
    # a nie przy najbliższym dziennym cronie.
    try:
        await poller.provision_kickoff()
    except Exception as e:  # najbliższy tick i tak dokończy
        print(f"[webhook] natychmiastowy provisioning nie wyszedł: {e}")
    return wynik


@app.get("/api/orders")
def my_orders(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        orders = session.query(Order).filter(Order.trader_id == trader.id).order_by(Order.id.desc()).all()
        produkty = {p.key: p for p in session.query(Product).all()}
        konta = _konta_po_id(session, (o.account_id for o in orders))
        out = []
        for o in orders:
            prod = produkty.get(o.product_key)
            oplacony = produkty.get(getattr(o, "bogo_paid_key", None) or "")
            row = {"id": o.id, "product_key": o.product_key, "amount_usd": o.amount_usd,
                   "status": o.status, "provider": o.provider, "account_id": o.account_id,
                   "coupon": o.coupon, "created_at": o.created_at.isoformat(),
                   # Na fakturze pokazujemy pozycje z CENNIKA, a nie samo `amount_usd`,
                   # ktore przy grancie wynosi 0 i wygladalo jak darmowy produkt.
                   "product_label": prod.label if prod else o.product_key,
                   "list_price": prod.price_usd if prod else None,
                   "account_size": prod.account_size if prod else None,
                   "weekend_trading": bool(getattr(o, "weekend_trading", False)),
                   "credits_used": round(float(getattr(o, "credits_used", 0) or 0), 2),
                   "bogo_paid_key": getattr(o, "bogo_paid_key", None),
                   "bogo_paid_label": oplacony.label if oplacony else None,
                   "bogo_paid_price": oplacony.price_usd if oplacony else None,
                   "bogo_paid_size": oplacony.account_size if oplacony else None}
            # Poświadczenia MT5 kupionego konta — trader widzi je też przy zamówieniu.
            acc = konta.get(o.account_id) if o.account_id else None
            if acc and acc.trader_id == trader.id:
                row["account"] = {
                    "status": acc.status,
                    "platform_server": acc.platform_server,
                    "platform_login": acc.platform_login,
                    "platform_password": acc.platform_password,
                }
            out.append(row)
        return out
    finally:
        session.close()


@app.get("/api/me/credits")
def my_credits(trader: Trader = Depends(auth.current_trader)):
    """Saldo kredytów sklepowych + historia (nadania admina i zużycie w zakupach).

    UWAGA: `note` z modala „Add credits" jest tu widoczne dla tradera — admin
    ma pisać notatki „na zewnątrz" (np. "Contest prize").
    """
    session = SessionLocal()
    try:
        rows = (session.query(CreditLedger)
                .filter(CreditLedger.trader_id == trader.id)
                .order_by(CreditLedger.id.desc()).limit(100).all())
        return {"balance_usd": round(float(trader.credits_usd or 0), 2),
                "ledger": [{"ts": r.created_at.isoformat(), "amount": round(float(r.amount), 2),
                            "note": r.note, "order_id": r.order_id} for r in rows]}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  PORTAL TRADERA — moje konta, KYC, wypłaty                                  #
# --------------------------------------------------------------------------- #
class KycIn(BaseModel):
    full_name: str = Field(max_length=120)
    country: str = Field(max_length=64)
    doc_ref: str = Field(default="", max_length=120)
    dob: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=200)
    id_type: str | None = Field(default=None, max_length=40)      # Passport | National ID | Driver's License
    id_number: str | None = Field(default=None, max_length=64)


class PayoutReqIn(BaseModel):
    method: str = "bank"
    # allow_inf_nan=False: JSON przepuszcza literał NaN, a NaN przechodzi przez
    # KAŻDE porównanie z saldem (share > available == False).
    amount: float | None = Field(default=None, allow_inf_nan=False)  # None = cała dostępna działka
    details: dict | None = None      # dane wypłaty zależne od metody
    # Tryb testowy vUSDT: token z widgetu Cloudflare Turnstile w modalu.
    turnstile_token: str | None = Field(default=None, max_length=2048)

    @field_validator("amount", mode="before")
    @classmethod
    def _przecinek_dziesietny(cls, v):
        # Europejska klawiatura numeryczna na telefonie podpowiada przecinek —
        # "123,45" ma przejść jako 123.45, nie wywalić się na float_parsing.
        if isinstance(v, str):
            return v.strip().replace(",", ".")
        return v


# Pola WYMAGANE per metoda — bez nich admin nie ma jak wykonać przelewu.
_PAYOUT_FIELDS = {
    "usdt": ("network", "address"),
    "bank": ("holder", "iban", "swift"),
    "wise": ("email",),
}
_USDT_NETWORKS = {"TRC20", "BEP20", "POLYGON"}


def _payout_details_json(method: str, details: dict) -> str:
    """Waliduje dane wypłaty i zwraca je jako JSON do zapisania przy wniosku."""
    if method not in _PAYOUT_FIELDS:
        raise HTTPException(400, "Unknown payout method. Use usdt, bank or wise")
    clean: dict[str, str] = {}
    for f in _PAYOUT_FIELDS[method]:
        v = str((details or {}).get(f) or "").strip()
        if not v:
            labels = {"network": "USDT network", "address": "wallet address",
                      "holder": "account holder", "iban": "IBAN / account number",
                      "swift": "SWIFT / BIC", "email": "Wise email"}
            raise HTTPException(400, f"Missing payout detail: {labels.get(f, f)}")
        clean[f] = v[:120]
    if method == "usdt":
        clean["network"] = clean["network"].upper().replace("-", "")
        if clean["network"] not in _USDT_NETWORKS:
            raise HTTPException(400, "Unsupported USDT network. Use TRC-20, BEP-20 or Polygon")
        if len(clean["address"]) < 15:
            raise HTTPException(400, "The wallet address looks too short")
    if method == "bank":
        v = str((details or {}).get("bank_name") or "").strip()
        if v:
            clean["bank_name"] = v[:120]
    if method == "wise" and "@" not in clean["email"]:
        raise HTTPException(400, "The Wise email does not look like an email address")
    return json.dumps(clean)


@app.get("/api/me/accounts")
def my_accounts(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        accs = session.query(Account).filter(Account.trader_id == trader.id).order_by(Account.id).all()
        paid: dict[int, float] = {}
        for p in (session.query(Payout).filter(Payout.account_id.in_([a.id for a in accs])).all()
                  if accs else []):
            paid[p.account_id] = paid.get(p.account_id, 0.0) + p.trader_share
        # Otwarty wniosek per konto — portal zamiast „Request payout" pokazuje
        # „w przeglądzie" albo, po odblokowaniu, formularz kwoty i portfela.
        otwarte = {r.account_id: {"id": r.id, "status": r.status,
                                  "amount": round(r.trader_share or 0, 2)} for r in (
            session.query(PayoutRequest)
            .filter(PayoutRequest.account_id.in_([a.id for a in accs]),
                    PayoutRequest.status.in_(PAYOUT_OTWARTE)).all() if accs else [])}
        out = []
        for a in accs:
            _ensure_cert_token(session, a)
            d = _account_dict(a, with_credentials=True)
            d["paid_out"] = round(paid.get(a.id, 0.0), 2)
            d["payout_open"] = otwarte.get(a.id)
            # Zwrot opłaty, który wejdzie w NASTĘPNĄ wypłatę (tylko pierwsza z konta) —
            # modal kwoty pokazuje od razu jedną sumę do przelewu.
            d["payout_fee_refund"] = _zwrot_oplaty(session, a) if a.status == "funded" else 0.0
            nastepna = payout_next_at(session, a) if a.status == "funded" else None
            d["payout_next_at"] = nastepna.isoformat() + "Z" if nastepna else None
            out.append(d)
        return out
    finally:
        session.close()


@app.get("/api/me/accounts/{account_id}")
def my_account_detail(account_id: int, trader: Trader = Depends(auth.current_trader)):
    """Szczegóły WŁASNEGO konta (krzywa equity, breachy, wypłaty).

    Portal nie może używać admin-only GET /api/accounts/{id} — trader dostawał 403.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc or acc.trader_id != trader.id:
            raise HTTPException(404, "Account not found")
        _ensure_cert_token(session, acc)
        return _account_detail(session, acc)
    finally:
        session.close()


@app.get("/api/me/accounts/{account_id}/positions")
def my_account_positions(account_id: int, trader: Trader = Depends(auth.current_trader)):
    """Otwarte pozycje konta — tabela "Open trades" w portalu.

    Wiersze istnieją tylko tam, gdzie ktoś je zapisuje (dziś: trade bot).
    Realny feed MT5 zwraca wyłącznie zagregowany open_pnl, więc dla kont
    bez wierszy portal pokazuje pojedynczą kartę z floating P&L — ŻADNEGO
    fabrykowania ticketów po stronie API.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc or acc.trader_id != trader.id:
            raise HTTPException(404, "Account not found")
        rows = (session.query(Trade)
                .filter(Trade.account_id == acc.id, Trade.status == "open",
                        # Plan Trade BOT-a na żywych cenach: transakcja powstaje przy
                        # zamknięciu (ceny z wykresu), do tego czasu klient jej nie widzi.
                        or_(Trade.venue.is_(None), Trade.venue != tradebot.PLAN))
                .order_by(Trade.opened_at.desc()).limit(50).all())
        return [{
            "ticket": t.id,
            "symbol": t.symbol,
            "side": t.side,
            "lots": t.lots,
            "open_price": t.open_price,
            "pnl": t.pnl,
            "opened_at": t.opened_at.isoformat() if t.opened_at else None,
            "managed": t.venue == tradebot.OGON,
        } for t in rows]
    finally:
        session.close()


# Komunikat w JEDNYM miejscu — wychodzi z formularza i z wysyłki plików, a dwa
# różne brzmienia tej samej odmowy czytałyby się jak dwa różne powody.
KYC_WYMAGA_FUNDED = ("Verification opens once one of your accounts is funded. "
                     "Pass an evaluation first — we only collect identity documents "
                     "from traders who have a payout to claim. If you need to verify "
                     "sooner, write to support and we will open it for you.")


def kyc_dostepne(session, trader_id: int) -> bool:
    """Czy weryfikacja jest dla tego tradera otwarta.

    Dwie drogi. Pierwsza to przejście ewaluacji — sprawdzamy FAZĘ, nie status.
    Konto, które zdobyło funded, a potem złamało regułę, ma `phase="funded"`
    i `status="breached"`, a taki trader wciąż może mieć nierozliczoną wypłatę;
    odcięcie go od KYC zablokowałoby mu pieniądze, które już zarobił.

    Druga to prośba wysłana z panelu (`admin_request_kyc`). Domyślna bramka
    istnieje po to, żeby nie zbierać skanów tożsamości od kogoś, kto nie ma po co
    ich podawać — ale kiedy admin sam o dokumenty poprosił, ten argument znika,
    a jego decyzja musi być silniejsza niż reguła, która ma go tylko wyręczać.
    Dlatego chętny klient bez funded dostaje weryfikację po jednym kliknięciu
    w panelu, zamiast czekać, aż przejdzie ewaluację.
    """
    if session.get(Trader, trader_id).kyc_requested_at:
        return True
    return (session.query(Account.id)
            .filter(Account.trader_id == trader_id,
                    Account.phase == "funded").first()) is not None


@app.post("/api/me/kyc")
def submit_kyc(payload: KycIn, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if not kyc_dostepne(session, trader.id):
            raise HTTPException(403, KYC_WYMAGA_FUNDED)
        try:
            nazwa = fields.person_name(payload.full_name, "Full name")
            kraj = fields.country_name(payload.country)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if legal.is_restricted_name(kraj):
            raise HTTPException(403, legal.RESTRICTED_MESSAGE)
        # The service is 18+ (Terms): a date of birth that parses and gives an age
        # under 18 is refused here instead of being left for a manual reviewer to spot.
        if legal.adult(payload.dob) is False:
            raise HTTPException(400, "You must be at least 18 years old to use this service")
        # Poprawka zgłoszenia, którego admin jeszcze nie tknął, jest w porządku:
        # rozmazane zdjęcie dowodu trzeba dać wymienić, zanim ktoś je odrzuci.
        # Ale to JEST to samo zgłoszenie, więc nie robimy z niego nowego:
        # bez tego admin dostaje drugi dzwonek o tym samym człowieku, a wpis
        # „odmładza się" w kolejce i wypada z kolejności czekania.
        poprawka = tr.kyc_status == "pending"
        tr.kyc_status = "pending"
        tr.kyc_fullname = nazwa
        tr.kyc_country = kraj
        tr.kyc_dob = payload.dob
        tr.kyc_address = payload.address
        tr.kyc_id_type = payload.id_type
        tr.kyc_id_number = payload.id_number
        tr.kyc_doc_ref = payload.doc_ref or payload.id_number or ""
        if not (poprawka and tr.kyc_submitted_at):
            tr.kyc_submitted_at = datetime.now(timezone.utc)
        session.commit()
        telemetry.track("kyc_resubmitted" if poprawka else "kyc_submitted", trader.id)
        if not poprawka:
            notify.notify_admins("admin_kyc", "New KYC submission",
                                 tr.kyc_fullname or tr.email)
        return {"kyc_status": tr.kyc_status, "updated": poprawka}
    finally:
        session.close()


#: Minimalna wypłata z wniosku tradera: stała kwota ORAZ procent wielkości
#: konta — liczy się wyższa. $500 chroni małe konta przed wypłatami groszy,
#: 2% skaluje próg z kontem (konto $1M → minimum $20,000).
PAYOUT_MIN_USD = 500.0
PAYOUT_MIN_PCT = 2.0


def account_payout_interval_days(acc: Account) -> int:
    """Interwał między wnioskami dla konta: 0 = on demand (add-on), inaczej bi-weekly."""
    if getattr(acc, "ondemand_payout", False):
        return 0
    return max(0, int(settings.payout_interval_days))


def payout_next_at(session, acc: Account) -> datetime | None:
    """Kiedy konto może złożyć następny wniosek, albo None gdy już może.

    Liczy się ostatni NIEODRZUCONY wniosek i ostatnia wypłata — odrzucenie
    niczego nie wypłaciło, więc nie zabiera traderowi okna. Add-on On-demand
    (acc.ondemand_payout) omija globalny PAYOUT_INTERVAL_DAYS."""
    dni = account_payout_interval_days(acc)
    if dni <= 0:
        return None
    ostatnie = [
        session.query(func.max(PayoutRequest.ts))
        .filter(PayoutRequest.account_id == acc.id, PayoutRequest.status != "rejected").scalar(),
        session.query(func.max(Payout.ts)).filter(Payout.account_id == acc.id).scalar(),
    ]
    ostatnie = [t.replace(tzinfo=None) if t.tzinfo else t for t in ostatnie if t]
    if not ostatnie:
        return None
    nastepny = max(ostatnie) + timedelta(days=dni)
    return nastepny if nastepny > datetime.now(timezone.utc).replace(tzinfo=None) else None


def payout_minimum(acc: Account) -> float:
    return round(max(PAYOUT_MIN_USD, float(acc.initial_balance or 0) * PAYOUT_MIN_PCT / 100), 2)


#: Wniosek idzie w dwóch krokach: trader prosi o wypłatę (`review`) → admin
#: ogląda konto i ją odblokowuje (`unlocked`) → trader wybiera kwotę i podaje
#: portfel (`pending`). Dalej zależy od metody: zwykły USDT kończy admin
#: („Mark as paid"), testowy vUSDT wychodzi sam z łańcucha. Każdy z tych
#: trzech stanów to OTWARTY wniosek — drugi na to samo konto nie przejdzie.
#: Własna nazwa `unlocked` zamiast `approved`, bo stare wiersze mogą mieć
#: `approved` z dawnego przepływu i nie mogą nagle otworzyć traderowi formularza.
PAYOUT_OTWARTE = ("review", "unlocked", "pending")


def _zysk_do_wyplaty(acc: Account) -> float:
    profit = round(acc.balance - acc.initial_balance, 2)
    # Pula ustawiona ręcznie jest wiążąca nawet przy zerowym zysku na
    # wykresie — bramka „brak zysku" pilnuje tylko trybu formuły.
    if getattr(acc, "payout_pool_usd", None) is None and profit <= 0:
        raise HTTPException(400, "No profit available to pay out")
    return profit


def _kwota_wyplaty(acc: Account, amount: float | None) -> float:
    """Kwota, o którą prosi trader (część lub całość dostępnej działki), po progach.

    Same dolary — bez centów (731, nie 731,20). Pełna działka też idzie w dół
    do pełnego dolara, żeby nie dało się wypłacić ułamka „całością".
    """
    available = _payout_available(acc)
    if amount is None:
        share = float(math.floor(available))
    else:
        raw = round(float(amount), 2)
        if raw != math.floor(raw):
            raise HTTPException(400, "Enter a whole amount (no decimals)")
        share = float(math.floor(raw))
    if share <= 0:
        raise HTTPException(400, "The payout amount must be greater than zero")
    if share > available:
        raise HTTPException(400, f"The amount exceeds your available share ({available:,.2f} vUSDT)")
    if share < PAYOUT_MIN_USD:
        raise HTTPException(400, f"The minimum payout is {PAYOUT_MIN_USD:,.0f} vUSDT")
    minimum = payout_minimum(acc)
    if share < minimum:
        raise HTTPException(400, f"The minimum payout is {PAYOUT_MIN_PCT:g}% of your account size "
                                 f"— {minimum:,.2f} vUSDT on this ${float(acc.initial_balance):,.0f} account")
    return share


@app.post("/api/accounts/{account_id}/payout-request")
def request_payout(account_id: int, trader: Trader = Depends(auth.current_trader),
                   payload: PayoutReqIn | None = None):  # body opcjonalny — bez kwoty = cała działka
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc or acc.trader_id != trader.id:
            raise HTTPException(404, "Account not found")
        if acc.status != "funded":
            raise HTTPException(400, "Payouts are available on funded accounts only")
        # Bramka dni handlu leci PRZED KYC: „zrób KYC, a potem i tak poczekaj"
        # to najgorsza kolejność, jaką można pokazać człowiekowi z zyskiem.
        # Ręcznie ustawiona pula tej bramki nie otwiera — pula rządzi KWOTĄ,
        # dni rządzą TERMINEM. Właściciel, który chce wypłacić wcześniej, ma na
        # to „Issue payout" w panelu, poza ścieżką wniosku.
        brak_dni = poller.payout_days_left(acc)
        if brak_dni:
            raise HTTPException(400, f"This plan pays out after {int(acc.min_trading_days)} "
                                     f"trading days — {int(acc.trading_days_count or 0)} done, "
                                     f"{brak_dni} to go")
        nastepna = payout_next_at(session, acc)
        if nastepna:
            dni = account_payout_interval_days(acc)
            raise HTTPException(400, f"Payouts are available every {dni} days "
                                     f"on this account — the next one opens on "
                                     f"{nastepna:%b %-d, %Y at %H:%M} UTC")
        tr = session.get(Trader, trader.id)
        if tr.kyc_status != "approved":
            raise HTTPException(403, "Complete KYC verification first")
        # Wypłaty on-demand: JEDEN otwarty wniosek na konto. Drugi „pending" to
        # niemal zawsze dubel z niecierpliwości — dubel tylko rozjeżdża
        # księgowanie (dwa wnioski na ten sam zysk).
        otwarty = (session.query(PayoutRequest)
                   .filter(PayoutRequest.account_id == acc.id,
                           PayoutRequest.status.in_(PAYOUT_OTWARTE)).first())
        if otwarty:
            raise HTTPException(400, "A payout request for this account is already under review")
        profit = _zysk_do_wyplaty(acc)
        # Krok 1 z 2 — dla USDT i dla testowego vUSDT: trader podaje samą KWOTĘ
        # (bez kwoty = cała działka). Admin ogląda konto, historię i KYC; portfel
        # trader poda (albo potwierdzi zapisany) dopiero po akceptacji
        # (POST /api/me/payout-requests/{id}/details). Progi minimum sprawdzamy
        # już teraz — wniosek, z którego i tak nie da się wypłacić, nie powinien
        # czekać na przegląd.
        share = _kwota_wyplaty(acc, payload.amount if payload else None)
        # Metoda zostaje PUSTA do kroku 2. Wcześniej wpisywaliśmy tu „vusdt"
        # z flagi środowiska, więc trader widział vUSDT na wniosku, zanim podał
        # jakikolwiek adres — a odrzucony na przeglądzie wniosek zostawał z tym
        # napisem na zawsze. Kolumna jest NOT NULL, stąd "" zamiast None.
        pr = PayoutRequest(account_id=acc.id, trader_id=tr.id, profit_amount=profit,
                           trader_share=share, method="", details=None,
                           status="review")
        session.add(pr)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(400, "A payout request for this account is already under review")
        notify.send("payout_requested", tr.email, {"name": tr.full_name or tr.email,
                    "login": acc.login, "review": True, "amount": f"${share:,.0f}"})
        notify.notify_admins("admin_payout",
                             f"Payout request ${share:,.0f} to review ({acc.login})", tr.email)
        return {"id": pr.id, "profit_amount": profit, "available": share, "amount": share,
                "status": "review"}
    finally:
        session.close()


class PayoutDetailsIn(BaseModel):
    # Kwotę trader podał w kroku 1 i ją zatwierdzono. Tu może ją najwyżej
    # zmniejszyć; brak kwoty = zatwierdzona (przycięta do salda na teraz).
    amount: float | None = Field(default=None, allow_inf_nan=False)
    network: str = Field(default="", max_length=20)
    address: str = Field(default="", max_length=120)
    # True = wyślij na zapisany portfel (podpowiadany od drugiej wypłaty).
    use_saved: bool = False
    # Kod z maila — wymagany, gdy podany portfel różni się od zapisanego.
    code: str = Field(default="", max_length=6)
    # Tryb testowy vUSDT: token z widgetu Cloudflare Turnstile w modalu kroku 2.
    turnstile_token: str | None = Field(default=None, max_length=2048)

    @field_validator("amount", mode="before")
    @classmethod
    def _przecinek_dziesietny(cls, v):
        if isinstance(v, str):
            return v.strip().replace(",", ".")
        return v


def _teraz_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _portfel_czysty(network: str, address: str, testowy: bool) -> dict:
    """Waliduje portfel w trybie wypłat, który działa TERAZ, i zwraca
    {network, address} w postaci do zapisu (sieć wielkimi literami, adres
    vUSDT z sumą kontrolną)."""
    if testowy:
        try:
            d = json.loads(vusdt.details_json({"network": network, "address": address}))
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        d = json.loads(_payout_details_json("usdt", {"network": network, "address": address}))
    return {"network": d["network"], "address": d["address"]}


def _ten_sam_portfel(a: dict | None, b: dict | None) -> bool:
    if not a or not b or (a.get("network") or "").upper() != (b.get("network") or "").upper():
        return False
    x, y = str(a.get("address") or ""), str(b.get("address") or "")
    # Adresy 0x nie rozróżniają wielkości liter (suma kontrolna to tylko zapis),
    # base58 (TRC-20) już tak.
    return x.lower() == y.lower() if x.lower().startswith("0x") else x == y


def _zapisany_portfel(tr: Trader) -> dict | None:
    if not tr.payout_address:
        return None
    return {"network": tr.payout_network or "", "address": tr.payout_address}


def _kod_portfela_ok(tr: Trader, nowy: dict, code: str) -> None:
    """Zmiana zapisanego portfela: kod z maila, ważny 15 min, przypięty do
    TEGO adresu, o który trader prosił — inny adres z tym kodem nie przejdzie."""
    try:
        czekajacy = json.loads(tr.payout_wallet_new or "null")
    except ValueError:
        czekajacy = None
    wygasa = tr.payout_wallet_code_exp
    if wygasa is not None and wygasa.tzinfo:
        wygasa = wygasa.replace(tzinfo=None)
    if not (code and tr.payout_wallet_code
            and secrets.compare_digest(code.strip(), tr.payout_wallet_code)
            and wygasa and wygasa > _teraz_naive()
            and _ten_sam_portfel(czekajacy, nowy)):
        raise HTTPException(400, "This wallet is different from your saved one. Confirm the "
                                 "change with the 6-digit code we e-mail you.")


def _zapisz_portfel(tr: Trader, portfel: dict) -> None:
    tr.payout_network = portfel["network"]
    tr.payout_address = portfel["address"]
    tr.payout_wallet_at = _teraz_naive()
    tr.payout_wallet_new = tr.payout_wallet_code = tr.payout_wallet_code_exp = None


def _portfel_widok(tr: Trader) -> dict:
    z = _zapisany_portfel(tr)
    return {"saved": bool(z), "network": z["network"] if z else None,
            "address": z["address"] if z else None,
            "updated_at": tr.payout_wallet_at.isoformat() if z and tr.payout_wallet_at else None,
            # Token, w którym wyjdzie NASTĘPNA wypłata — portal pisze z tego etykiety.
            "token": "vUSDT" if vusdt.enabled() else "USDT"}


def _siec_wniosku(r: PayoutRequest) -> str | None:
    try:
        return (json.loads(r.details) or {}).get("network") if r.details else None
    except ValueError:
        return None


def _nowe_portfele(session, rows) -> set[int]:
    """Wnioski, których portfel różni się od portfela z poprzedniego wniosku
    tego samego tradera — sygnał ryzyka dla admina („New wallet")."""
    traderzy = {r.trader_id for r in rows if r.details}
    if not traderzy:
        return set()
    historia: dict[int, list[tuple[int, dict]]] = {}
    for r in (session.query(PayoutRequest)
              .filter(PayoutRequest.trader_id.in_(traderzy), PayoutRequest.details.isnot(None))
              .order_by(PayoutRequest.id).all()):
        try:
            d = json.loads(r.details) or {}
        except ValueError:
            continue
        historia.setdefault(r.trader_id, []).append((r.id, d))
    out = set()
    for wpisy in historia.values():
        for (_, poprzedni), (rid, biezacy) in zip(wpisy, wpisy[1:]):
            if not _ten_sam_portfel(poprzedni, biezacy):
                out.add(rid)
    return out


@app.post("/api/me/payout-requests/{req_id}/details")
def submit_payout_details(req_id: int, payload: PayoutDetailsIn, request: Request,
                          trader: Trader = Depends(auth.current_trader)):
    """Krok 2 z 2: po akceptacji admina trader podaje dane płatnicze — pierwszy
    raz nowy portfel (zapisujemy go), przy kolejnych potwierdza zapisany albo
    zmienia go kodem z maila. Kwota to ta zatwierdzona, przycięta do salda NA
    TERAZ — trader mógł w międzyczasie handlować. Przy vUSDT (flaga testowa)
    podpisujemy transfer od razu; przy zwykłym USDT wniosek czeka na
    „Mark as paid" admina."""
    session = SessionLocal()
    try:
        pr = session.get(PayoutRequest, req_id)
        if not pr or pr.trader_id != trader.id:
            raise HTTPException(404, "Payout request not found")
        if pr.status == "review":
            raise HTTPException(400, "Your request is still being reviewed. You can add your "
                                     "payment details once it is approved.")
        if pr.status != "unlocked":
            raise HTTPException(400, "This payout request is no longer waiting for details")
        acc = session.get(Account, pr.account_id)
        if not acc or acc.status != "funded":
            raise HTTPException(400, "Payouts are available on funded accounts only")
        tr = session.get(Trader, trader.id)
        if tr.kyc_status != "approved":
            raise HTTPException(403, "Complete KYC verification first")
        profit = _zysk_do_wyplaty(acc)
        zatwierdzona = float(math.floor(pr.trader_share or 0))
        if payload.amount is None:
            share = _kwota_wyplaty(acc, min(zatwierdzona, math.floor(_payout_available(acc))))
        else:
            share = _kwota_wyplaty(acc, payload.amount)
            if share > zatwierdzona:
                raise HTTPException(400, f"The amount exceeds the approved payout "
                                         f"(${zatwierdzona:,.0f})")
        testowy = vusdt.enabled()
        zapisany = _zapisany_portfel(tr)
        if payload.use_saved:
            if not zapisany:
                raise HTTPException(400, "There is no saved wallet yet. Enter your wallet address.")
            portfel = _portfel_czysty(zapisany["network"], zapisany["address"], testowy)
        else:
            portfel = _portfel_czysty(payload.network, payload.address, testowy)
            if zapisany and not _ten_sam_portfel(portfel, zapisany):
                if payload.code:
                    _rate_limit(request, "payout_wallet_try", 10, 600)
                _kod_portfela_ok(tr, portfel, payload.code)
        if testowy:
            if not vusdt.verify_turnstile(payload.turnstile_token, _client_ip(request)):
                raise HTTPException(400, "Captcha verification failed. Complete the check again.")
            details_json = vusdt.details_json(portfel)
            method = "vusdt"
        else:
            details_json = json.dumps(portfel)
            method = "usdt"
        # Zwrot opłaty przy pierwszej wypłacie jest częścią kwoty wypłaty — ustalamy
        # go tu, razem z kwotą, żeby trader i admin widzieli jedną sumę do przelewu.
        zwrot = _zwrot_oplaty(session, acc)
        # Warunkowy UPDATE: dwa równoległe wysłania formularza nie nadpiszą
        # sobie kwoty i adresu — drugie dostaje 400.
        zajete = (session.query(PayoutRequest)
                  .filter(PayoutRequest.id == pr.id, PayoutRequest.status == "unlocked")
                  .update({"status": "pending", "trader_share": share, "profit_amount": profit,
                           "fee_refund": zwrot, "method": method, "details": details_json,
                           "ts": datetime.now(timezone.utc)},
                          synchronize_session=False))
        if not zajete:
            raise HTTPException(400, "This payout request is no longer waiting for details")
        # Pierwsza wypłata zapisuje portfel, zmiana (już po kodzie) go podmienia —
        # kolejna wypłata dostanie go podpowiedziany.
        if not _ten_sam_portfel(portfel, zapisany):
            _zapisz_portfel(tr, portfel)
        if testowy:
            # Zwrot jedzie w tym samym transferze — wniosek rozlicza się sam po
            # potwierdzeniu na łańcuchu.
            session.add(VusdtTransfer(payout_request_id=pr.id,
                                      address=portfel["address"],
                                      amount_units=vusdt.to_units(share + zwrot)))
        session.commit()
        total = round(share + zwrot, 2)
        out = {"id": pr.id, "profit_amount": profit, "trader_share": share,
               "fee_refund": zwrot, "total": total, "method": method, "status": "pending"}
        if testowy:
            vusdt.process_queue(session)
            t = _transfer_vusdt(session, pr.id)
            out["vusdt"] = vusdt.view(t)
            out["fee_refund"] = round(int(t.amount_units) / 10 ** vusdt.DECIMALS - share, 2)
            notify.notify_admins("admin_payout",
                                 f"Payout ${total:,.2f} vUSDT sending ({acc.login})", tr.email)
        else:
            notify.notify_admins("admin_payout",
                                 f"Payout ${total:,.2f} USDT to send ({acc.login})", tr.email)
        return out
    finally:
        session.close()


class PortfelIn(BaseModel):
    network: str = Field(default="", max_length=20)
    address: str = Field(default="", max_length=120)
    code: str = Field(default="", max_length=6)


@app.get("/api/me/payout-wallet")
def my_payout_wallet(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        return _portfel_widok(session.get(Trader, trader.id))
    finally:
        session.close()


@app.post("/api/me/payout-wallet/code")
def payout_wallet_code(payload: PortfelIn, request: Request,
                       trader: Trader = Depends(auth.current_trader)):
    """Kod do zmiany zapisanego portfela. Portfel zapisuje się przy pierwszej
    wypłacie — dodać go wcześniej się nie da, bo nie ma do czego go przypiąć."""
    _rate_limit(request, "payout_wallet_code", 5, 600)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        zapisany = _zapisany_portfel(tr)
        if not zapisany:
            raise HTTPException(400, "Your wallet is saved with your first approved payout — "
                                     "there is nothing to change yet.")
        nowy = _portfel_czysty(payload.network, payload.address, vusdt.enabled())
        if _ten_sam_portfel(nowy, zapisany):
            raise HTTPException(400, "This is already your saved wallet.")
        kod = f"{secrets.randbelow(1_000_000):06d}"
        tr.payout_wallet_new = json.dumps(nowy)
        tr.payout_wallet_code = kod
        tr.payout_wallet_code_exp = _teraz_naive() + timedelta(minutes=15)
        session.commit()
        notify.send("payout_wallet_code", tr.email, {
            "name": tr.full_name or tr.email, "code": kod,
            "network": nowy["network"], "address": nowy["address"]})
        return {"sent": True}
    finally:
        session.close()


@app.post("/api/me/payout-wallet")
def change_payout_wallet(payload: PortfelIn, request: Request,
                         trader: Trader = Depends(auth.current_trader)):
    """Zmiana zapisanego portfela z ustawień — ten sam kod co w kroku 2 wypłaty."""
    _rate_limit(request, "payout_wallet_try", 10, 600)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if not _zapisany_portfel(tr):
            raise HTTPException(400, "Your wallet is saved with your first approved payout — "
                                     "there is nothing to change yet.")
        nowy = _portfel_czysty(payload.network, payload.address, vusdt.enabled())
        _kod_portfela_ok(tr, nowy, payload.code)
        _zapisz_portfel(tr, nowy)
        session.commit()
        notify.notify_admins("admin_payout", "Payout wallet changed", tr.email)
        return _portfel_widok(tr)
    finally:
        session.close()


@app.get("/api/me/payout-requests/{req_id}/vusdt")
def my_payout_vusdt(req_id: int, trader: Trader = Depends(auth.current_trader)):
    """Status testowej wysyłki vUSDT — modal odpytuje go do potwierdzenia.
    Polling napędza też kolejkę: zaległy transfer próbuje wyjść przy każdym odczycie."""
    session = SessionLocal()
    try:
        pr = session.get(PayoutRequest, req_id)
        if not pr or pr.trader_id != trader.id:
            raise HTTPException(404, "Payout request not found")
        t = session.query(VusdtTransfer).filter(VusdtTransfer.payout_request_id == pr.id).first()
        if not t:
            raise HTTPException(404, "This payout has no vUSDT transfer")
        if vusdt.enabled():
            t = vusdt.refresh(session, t)
            _vusdt_rozlicz(session, t)
            session.refresh(pr)
        return {**vusdt.view(t), "request_status": pr.status}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  PANEL KLIENTA — activity, journal, tickety, payouts, achievements, settings #
# --------------------------------------------------------------------------- #
def _own_account(session, trader: Trader, account_id: int) -> Account:
    acc = session.get(Account, account_id)
    if not acc or acc.trader_id != trader.id:
        raise HTTPException(404, "Account not found")
    return acc


@app.post("/api/accounts/{account_id}/scale-up")
def scale_up_account(account_id: int, trader: Trader = Depends(auth.current_trader)):
    """Trader wybiera WYŻSZY PLAN zamiast wypłaty.

    Wcześniej skalowanie odpalał poller sam z siebie i trader nie miał tu nic do
    powiedzenia. Teraz to jego decyzja, bo obie ścieżki wykluczają się nawzajem:
    ten sam zysk albo idzie na wypłatę, albo zamienia się w większy rachunek.

    Konto wychodzi stąd w stanie `provisioning` — dostaje NOWY rachunek MT5 o
    rozmiarze wyższego planu (patrz `poller.apply_scale_up`), a poświadczenia
    dowozi `provisioning.provision_pending` razem z mailem.
    """
    session = SessionLocal()
    try:
        acc = _own_account(session, trader, account_id)
        if acc.status != "funded":
            raise HTTPException(400, "Scaling is available on funded accounts only")
        if poller.scale_offer(acc) is None:
            # Dwa różne powody odmowy, dwa różne komunikaty: „nie masz jeszcze
            # progu" i „jesteś na największym planie" to nie to samo.
            if catalog.next_size_up(acc.steps, acc.initial_balance) is None:
                raise HTTPException(400, "This is already the largest account size we offer")
            raise HTTPException(
                400, f"Scaling unlocks once the account is up {poller.SCALE_TRIGGER_PCT:.0f}%")
        # Otwarta pozycja przeżyłaby reset salda jako czysty prezent albo strata:
        # jej PnL rozliczyłby się już wobec NOWEGO rozmiaru.
        if abs(acc.open_pnl or 0.0) > 0.005:
            raise HTTPException(400, "Close your open positions before scaling the account up")
        poprzedni = acc.initial_balance
        nowy = poller.apply_scale_up(session, acc)
        session.commit()
        try:
            notify.send("account_scaled", trader.email,
                        {"name": trader.full_name or trader.email, "login": acc.login,
                         "previous_size": poprzedni, "new_size": nowy})
            push.send_to_trader(trader.id, "Moving up to a bigger account",
                                f"Your new ${nowy:,.0f} account is being set up.",
                                url="/portal?view=accounts", tag="account_scaled")
        except Exception as e:  # pragma: no cover
            print(f"[scale-up] powiadomienie nie poszlo: {e}")
        return {"account_id": acc.id, "previous_size": poprzedni, "new_size": nowy,
                "balance": acc.balance, "status": acc.status, "product_key": acc.product_key}
    finally:
        session.close()


LEDGER_MAX = 300


@app.get("/api/me/accounts/{account_id}/activity")
def account_activity(account_id: int, phase: str | None = None,
                     trader: Trader = Depends(auth.current_trader)):
    """Kalendarz dzienny + księga operacji na koncie (transakcje i wypłaty).

    Saldo przy każdym wierszu bierzemy ze SNAPSHOTU z chwili zdarzenia, a nie
    z odliczania wstecz od bieżącego salda. Odliczanie wstecz kłamało po każdej
    wypłacie i po awansie fazy — jedno i drugie resetuje saldo konta, więc cała
    historia przesuwała się o wypłaconą kwotę.

    Dzienny wynik liczymy z TRANSAKCJI, nie z różnicy sald. Inaczej dzień, w
    którym trader zarobił i od razu dostał wypłatę, pokazywał zero.

    Jedna faza na raz (`phase`, domyślnie bieżąca) — po awansie konto startuje
    od zera, a poprzednia faza zostaje do obejrzenia osobno.
    """
    session = SessionLocal()
    try:
        acc = _own_account(session, trader, account_id)
        od, do = _phase_window(acc, phase)
        q = session.query(EquitySnapshot).filter(EquitySnapshot.account_id == account_id)
        if od is not None:
            q = q.filter(EquitySnapshot.ts >= od)
        if do is not None:
            q = q.filter(EquitySnapshot.ts < do)
        snaps = q.order_by(EquitySnapshot.ts).limit(20000).all()
        trades = [t for t in (session.query(Trade)
                              .filter(Trade.account_id == account_id, Trade.status == "closed")
                              .order_by(Trade.closed_at).all())
                  if _w_oknie(t.closed_at or t.opened_at, od, do)]
        payouts = [p for p in (session.query(Payout).filter(Payout.account_id == account_id)
                               .order_by(Payout.ts).all())
                   if _w_oknie(p.ts, od, do)]

        def _naive(dt):
            return dt.replace(tzinfo=None) if dt and dt.tzinfo else dt

        czasy = [_naive(s.ts) for s in snaps]

        def saldo_po(ts):
            """Saldo zapisane w pierwszym snapshocie NIE WCZEŚNIEJSZYM niż zdarzenie."""
            if not snaps or ts is None:
                return None
            import bisect
            i = bisect.bisect_left(czasy, _naive(ts))
            return snaps[min(i, len(snaps) - 1)].balance

        # --- księga: transakcje + wypłaty, malejąco po czasie ---
        ledger = []
        for t in trades:
            ledger.append({"kind": "trade", "ts": _naive(t.closed_at or t.opened_at),
                           "day": _dzien_serwera(t.closed_at or t.opened_at),
                           "symbol": t.symbol, "side": t.side, "lots": round(t.lots, 4),
                           "pnl": round(t.pnl, 2), "balance": saldo_po(t.closed_at)})
        for p in payouts:
            # Z konta znika CAŁY zysk; trader dostaje z niego swój udział. W kolumnie
            # P&L musi stać kwota zdjęta z konta, inaczej saldo obok się nie zgadza.
            ledger.append({"kind": "payout", "ts": _naive(p.ts),
                           "day": _dzien_serwera(p.ts),
                           "symbol": "Payout", "side": None, "lots": None,
                           "pnl": -round(p.profit_amount, 2),
                           "trader_share": round(p.trader_share, 2),
                           "balance": saldo_po(p.ts)})
        ledger.sort(key=lambda r: (r["ts"] is None, r["ts"]), reverse=True)

        # --- kalendarz ---
        days: dict[str, float] = {}
        if trades:
            for t in trades:
                d = _dzien_serwera(t.closed_at or t.opened_at)
                days[d] = round(days.get(d, 0.0) + t.pnl, 2)
        else:
            # Konto bez zapisanych transakcji: zostaje różnica sald ze snapshotów,
            # ale bez wypłat — te nie są wynikiem handlu.
            byday: dict[str, list] = {}
            for s in snaps:
                d = byday.setdefault(s.day_key, [s.balance, s.balance])
                d[1] = s.balance
            wyplaty_dnia: dict[str, float] = {}
            for p in payouts:
                if p.ts:
                    k = _dzien_serwera(p.ts)
                    wyplaty_dnia[k] = wyplaty_dnia.get(k, 0.0) + p.profit_amount
            for d, (first, last) in byday.items():
                days[d] = round(last - first + wyplaty_dnia.get(d, 0.0), 2)

        return {
            "days": [{"day": d, "pnl": v} for d, v in sorted(days.items())],
            # Sufit historii oddawanej portalowi. Dopoki lista w widoku konta
            # byla nieskonczona, limit 100 byl niewidoczny — przy stronicowaniu
            # staje sie realnym koncem historii, wiec idzie w gore. Wyzej niz
            # tutaj nie ma sensu bez stronicowania po stronie serwera: caly
            # ledger jedzie w jednej odpowiedzi razem z krzywa kapitalu.
            "ledger": [{k: v for k, v in r.items() if k != "ts"} for r in ledger[:LEDGER_MAX]],
            "ledger_total": len(ledger),     # portal mówi, że lista to tylko najnowsze wpisy
        }
    finally:
        session.close()


@app.get("/api/me/accounts/{account_id}/stats")
def account_stats(account_id: int, phase: str | None = None,
                  trader: Trader = Depends(auth.current_trader)):
    """Statystyki WSZYSTKICH zamkniętych transakcji konta — bez sufitu LEDGER_MAX.

    Księga w /activity jest przycięta, więc liczenie w przeglądarce kłamałoby
    na kontach z dłuższą historią. Tu liczy serwer, z pełnej tabeli.
    Kubełki godzinowe są w czasie serwera (UTC) — konto nie zna strefy tradera.
    """
    session = SessionLocal()
    try:
        acc = _own_account(session, trader, account_id)
        od, do = _phase_window(acc, phase)
        trades = [t for t in (session.query(Trade)
                              .filter(Trade.account_id == account_id, Trade.status == "closed")
                              .order_by(Trade.closed_at).all())
                  if _w_oknie(t.closed_at or t.opened_at, od, do)]
        n = len(trades)
        if n == 0:
            return {"trades": 0}

        def _naive(dt):
            return dt.replace(tzinfo=None) if dt and dt.tzinfo else dt

        pnls = [t.pnl for t in trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        gross_profit = sum(wins)
        gross_loss = sum(losses)  # ujemna
        net = sum(pnls)
        durations = [(_naive(t.closed_at) - _naive(t.opened_at)).total_seconds()
                     for t in trades if t.closed_at and t.opened_at]
        best = max(trades, key=lambda t: t.pnl)
        worst = min(trades, key=lambda t: t.pnl)

        # Seria z końca historii: +n = n zysków z rzędu, -n = n strat; 0 przerywa.
        streak = 0
        for t in reversed(trades):
            if t.pnl > 0 and streak >= 0:
                streak += 1
            elif t.pnl < 0 and streak <= 0:
                streak -= 1
            else:
                break

        def _bucket():
            return {"trades": 0, "wins": 0, "pnl": 0.0}

        by_symbol: dict[str, dict] = {}
        by_weekday = [_bucket() for _ in range(7)]   # 0 = poniedziałek
        by_hour = [_bucket() for _ in range(24)]
        sides = {"long": _bucket(), "short": _bucket()}
        for t in trades:
            ts = _naive(t.closed_at or t.opened_at)
            grupy = [by_symbol.setdefault(t.symbol, _bucket()),
                     sides["long" if t.side == "buy" else "short"]]
            if ts:
                grupy += [by_weekday[ts.weekday()], by_hour[ts.hour]]
            for g in grupy:
                g["trades"] += 1
                g["wins"] += 1 if t.pnl > 0 else 0
                g["pnl"] = round(g["pnl"] + t.pnl, 2)
        symbols = [{"symbol": s, **v, "win_rate": round(v["wins"] * 100.0 / v["trades"], 1)}
                   for s, v in by_symbol.items()]
        symbols.sort(key=lambda r: -r["pnl"])

        return {
            "trades": n, "wins": len(wins), "losses": len(losses),
            "win_rate": round(len(wins) * 100.0 / n, 1),
            "net_pnl": round(net, 2),
            "gross_profit": round(gross_profit, 2),
            "gross_loss": round(gross_loss, 2),
            "profit_factor": round(gross_profit / -gross_loss, 2) if gross_loss < 0 else None,
            "avg_win": round(gross_profit / len(wins), 2) if wins else None,
            "avg_loss": round(gross_loss / len(losses), 2) if losses else None,
            "expectancy": round(net / n, 2),
            "avg_duration_sec": round(sum(durations) / len(durations)) if durations else None,
            "best_trade": {"symbol": best.symbol, "pnl": round(best.pnl, 2)},
            "worst_trade": {"symbol": worst.symbol, "pnl": round(worst.pnl, 2)},
            "long": sides["long"], "short": sides["short"],
            "streak": streak,
            "by_symbol": symbols,
            "by_weekday": by_weekday,
            "by_hour": by_hour,
        }
    finally:
        session.close()


def _dzien_serwera(dt: datetime | None) -> str | None:
    """Dzień transakcji w czasie serwera (UTC + SERVER_UTC_OFFSET_HOURS), jak w regułach:
    dzień handlowy i reset dziennej straty liczą się w tym czasie, więc kalendarz i księga
    też — inaczej transakcja z 23:30 UTC stała w kalendarzu dzień wcześniej niż w limicie."""
    if dt is None:
        return None
    return (_naive_utc(dt) + timedelta(hours=settings.server_utc_offset_hours)).strftime("%Y-%m-%d")


def _naive_utc(dt: datetime | None) -> datetime | None:
    """Data bez strefy, w UTC. Kolumny DateTime są naiwne, ale kod zapisuje do
    nich i `datetime.now(timezone.utc)`, i wartości odczytane z bazy — porównanie
    jednego z drugim rzuca TypeError."""
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _recap_window(acc: Account) -> tuple[str, str, datetime, datetime] | None:
    """(wynik, faza, od, do) dla podsumowania fazy — albo None, gdy nie ma czego.

    Podsumowanie należy się fazie, która SIĘ SKOŃCZYŁA: oblanej (konto stoi) albo
    zdanej (konto gra dalej, ale od zera). Okno bierzemy z dat awansu, bo liczniki
    na koncie opisują już nową fazę — awans zeruje saldo, best day i dni handlowe.
    """
    start = acc.phase_started_at or acc.started_at
    if acc.status in ("failed", "breached"):
        return ("failed", acc.phase, start, acc.closed_at or datetime.now(timezone.utc))
    if acc.prev_phase_started_at and acc.phase_started_at:
        zdana = "eval_1" if acc.phase == "eval_2" or acc.steps < 2 else "eval_2"
        return ("passed", zdana, acc.prev_phase_started_at, acc.phase_started_at)
    return None


def _recap_days(session, account_id: int, od: datetime, do: datetime,
                trades: list[Trade]) -> dict[str, float]:
    """Wynik dzień po dniu w oknie fazy — z transakcji, a gdy ich nie ma, ze snapshotów.

    Konta czytane z MT5 nie mają wierszy w `trades` (feed oddaje samo equity),
    więc bez tego zapasu podsumowanie takiego konta byłoby puste.
    """
    if trades:
        days: dict[str, float] = {}
        for t in trades:
            d = _dzien_serwera(t.closed_at or t.opened_at)
            days[d] = round(days.get(d, 0.0) + t.pnl, 2)
        return days
    snaps = (session.query(EquitySnapshot)
             .filter(EquitySnapshot.account_id == account_id)
             .order_by(EquitySnapshot.ts).limit(20000).all())
    byday: dict[str, list] = {}
    for s in snaps:
        ts = _naive_utc(s.ts)
        if ts is None or not (od <= ts < do):
            continue
        d = byday.setdefault(s.day_key, [s.balance, s.balance])
        d[1] = s.balance
    return {d: round(last - first, 2) for d, (first, last) in byday.items()}


def _x(w: float) -> str:
    """Krotność w formacie „1.5x" — pełne wielokrotności bez zbędnego „.0"."""
    return f"{w:.0f}x" if abs(w - round(w)) < 0.05 else f"{w:.1f}x"


def _recap_diagnosis(acc: Account, trades: list[Trade], days: dict[str, float],
                     best: tuple[str, float] | None,
                     worst: tuple[str, float] | None) -> dict | None:
    """JEDNA obserwacja z liczb tej fazy. Pierwsza pasująca reguła wygrywa.

    Jedna, bo dwie czyta się jak wykład, a nie jak podsumowanie. Zdania są
    w czasie przeszłym i opisują to, co się stało — nie ma tu „prawie się udało"
    ani niczego, co wskazuje na następną transakcję.
    """
    n = len(trades)
    dni = len(days)
    netto = sum(days.values())
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [t.pnl for t in trades if t.pnl < 0]
    wr = round(len(wins) * 100.0 / n) if n else 0
    zyski = sum(v for v in days.values() if v > 0)

    if best and worst and best[1] > 0 and abs(worst[1]) >= best[1] * 1.3:
        oddane = sum(1 for v in days.values() if v > 0 and v <= abs(worst[1]))
        return {"kind": "worst_vs_best",
                "text": (f"Your worst day was {_x(abs(worst[1]) / best[1])} your best day."
                         + (f" {oddane} days of gains went back in one session."
                            if oddane >= 2 else ""))}
    if best and zyski > 0 and best[1] / zyski >= 0.5 and dni >= 3:
        reszta = (zyski - best[1]) / max(1, dni - 1)
        return {"kind": "concentration",
                "text": (f"Over half your profit came from a single day. "
                         f"The rest of the {dni} trading days averaged ${reszta:,.0f}.")}
    if wr >= 55 and netto < 0 and wins and losses:
        r = abs(sum(losses) / len(losses)) / (sum(wins) / len(wins))
        return {"kind": "asymmetry",
                "text": (f"You won {wr}% of trades and still finished down — "
                         f"the losers were {_x(r)} the size of the winners.")}
    # Tylko gdy faza faktycznie zeszła na minus — inaczej zdanie opisywałoby
    # obsunięcie, którego nie było.
    if dni and netto < 0 and n / dni >= 15:
        return {"kind": "volume",
                "text": (f"{round(n / dni)} trades a day on average. The drawdown came "
                         f"from volume, not from one bad call.")}
    limit = acc.initial_balance * (acc.max_daily_loss_pct or 0) / 100.0
    if days and limit > 0:
        ostatni = max(days)
        if days[ostatni] <= -0.5 * limit and dni >= 3:
            return {"kind": "last_day",
                    "text": (f"The account held inside the floors for {dni - 1} trading days, "
                             f"then took {round(abs(days[ostatni]) / limit * 100)}% of the daily "
                             f"loss allowance on the final day.")}
    if n:
        return {"kind": "summary",
                "text": (f"{dni} trading day{'s' if dni != 1 else ''}, {n} trade"
                         f"{'s' if n != 1 else ''}, {wr}% win rate. "
                         f"The full day-by-day breakdown is in Analytics.")}
    return None


@app.get("/api/me/accounts/{account_id}/recap")
def account_recap(account_id: int, trader: Trader = Depends(auth.current_trader)):
    """Podsumowanie zakończonej fazy — także (a nawet zwłaszcza) tej oblanej.

    Dziś konto po złamaniu reguły dostaje jednego maila i ciszę. To jest dokładnie
    ten moment, w którym trader albo rozumie, co się stało, albo znika; liczby ma
    w księdze, ale nikt mu ich nie zestawia.
    """
    session = SessionLocal()
    try:
        acc = _own_account(session, trader, account_id)
        okno = _recap_window(acc)
        if okno is None:
            return {"available": False}
        wynik, faza, od, do = okno
        od, do = _naive_utc(od), _naive_utc(do)
        trades = [t for t in session.query(Trade)
                  .filter(Trade.account_id == acc.id, Trade.status == "closed")
                  .order_by(Trade.closed_at, Trade.id).all()
                  if od <= _naive_utc(t.closed_at or t.opened_at) < do]
        days = _recap_days(session, acc.id, od, do, trades)
        best = max(days.items(), key=lambda kv: kv[1]) if days else None
        worst = min(days.items(), key=lambda kv: kv[1]) if days else None

        wins = [t.pnl for t in trades if t.pnl > 0]
        cel = (acc.profit_target_p1 if faza == "eval_1"
               else acc.profit_target_p2 if faza == "eval_2" else None)
        netto = round(sum(days.values()), 2)

        breach = None
        if wynik == "failed":
            b = (session.query(Breach).filter(Breach.account_id == acc.id)
                 .order_by(Breach.ts.desc()).first())
            if b:
                breach = {"type": b.type, "detail": b.detail,
                          "ts": b.ts.isoformat() if b.ts else None,
                          "equity": round(b.equity_at_breach, 2)}
            elif acc.breach_reason:
                breach = {"type": "rule", "detail": acc.breach_reason, "ts": None,
                          "equity": round(acc.equity, 2)}

        return {
            "available": True, "outcome": wynik, "phase": faza,
            "login": acc.login, "product_key": acc.product_key,
            "size": round(acc.initial_balance, 2),
            "from": od.isoformat(), "to": do.isoformat(),
            # Dni kalendarzowe liczone po datach, a nie po różnicy godzin:
            # faza od 6 do 11 września trwała sześć dni, nie cztery i pół.
            "days_active": max(1, (do.date() - od.date()).days + 1),
            # Silnik ryzyka liczy dzień handlowy od OTWARTEJ pozycji, a okno fazy
            # zna tylko dni z zamkniętymi transakcjami — te liczby potrafią się
            # rozejść. Przy oblanym koncie oddajemy tę, według której zapadła
            # decyzja; po awansie licznik jest już wyzerowany i zostaje okno.
            "trading_days": (acc.trading_days_count if wynik == "failed"
                             and acc.trading_days_count else len(days)),
            "min_trading_days": acc.min_trading_days,
            "green_days": sum(1 for v in days.values() if v > 0),
            "red_days": sum(1 for v in days.values() if v < 0),
            "net_pnl": netto,
            "net_pct": round(netto / acc.initial_balance * 100.0, 2) if acc.initial_balance else 0.0,
            "target_pct": cel,
            "target_balance": round(acc.initial_balance * (1 + cel / 100.0), 2) if cel else None,
            "trades": len(trades),
            "win_rate": round(len(wins) * 100.0 / len(trades), 1) if trades else None,
            "best_day": {"day": best[0], "pnl": best[1]} if best else None,
            "worst_day": {"day": worst[0], "pnl": worst[1]} if worst else None,
            "breach": breach,
            "diagnosis": _recap_diagnosis(acc, trades, days, best, worst),
        }
    finally:
        session.close()


@app.get("/api/me/weekly")
def my_weekly_review(trader: Trader = Depends(auth.current_trader)):
    """Przegląd ostatniego ZAMKNIĘTEGO tygodnia — cel poniedziałkowego pusha.

    Zawsze ten sam tydzień niezależnie od dnia wejścia: kto otworzy powiadomienie
    w czwartek, ma przed sobą to samo, co w poniedziałek rano. Liczby i obserwacje
    liczy `push`, żeby ekran i powiadomienie nie mogły się rozejść.
    """
    session = SessionLocal()
    try:
        start, koniec = push.week_window(datetime.now(timezone.utc))
        s = push.weekly_stats(session, trader.id, start, koniec)
        poprzedni = push.weekly_stats(session, trader.id, start - timedelta(days=7), start)
        s["prev_trades"] = poprzedni["trades"]
        s["prev_net_pnl"] = poprzedni["net_pnl"]
        s["observations"] = [t for _, t in
                             push.weekly_observations(s, poprzedni)[:3]] if s["trades"] else []
        return s
    finally:
        session.close()


def _achievements_payload(session, trader: Trader) -> dict:
    odznaki = achievements.badges(session, trader)
    ile = sum(1 for b in odznaki if b["unlocked"])
    return {"badges": odznaki, "unlocked": ile, "total": len(odznaki),
            "rewards": achievements.state(session, trader, ile)}


@app.get("/api/me/achievements")
def my_achievements(trader: Trader = Depends(auth.current_trader)):
    """Odznaki liczone z REALNYCH zdarzeń na platformie — zero generowania,
    plus stan trzech nagród za progi 3/8, 5/8 i 8/8."""
    session = SessionLocal()
    try:
        return _achievements_payload(session, session.get(Trader, trader.id))
    finally:
        session.close()


class ClaimIn(BaseModel):
    tier: int


@app.post("/api/me/achievements/claim")
def my_achievements_claim(payload: ClaimIn, trader: Trader = Depends(auth.current_trader)):
    """Odbiera nagrodę za próg odznak: kod rabatowy (3/8, 5/8) albo konto (8/8).

    Liczba odznak liczona jest TUTAJ, na serwerze — przeglądarka podaje wyłącznie
    próg, o który prosi. Inaczej wystarczyłoby jedno żądanie z `tier: 8`, żeby
    dostać darmowe konto bez ani jednej odznaki.
    """
    session = SessionLocal()
    try:
        # FOR UPDATE jak przy wymianie punktów: dwa równoległe kliknięcia
        # „Claim" nie mogą odebrać tej samej nagrody dwa razy.
        tr = session.query(Trader).filter(Trader.id == trader.id).with_for_update().one()
        ile = sum(1 for b in achievements.badges(session, tr) if b["unlocked"])
        try:
            nagroda, konto = achievements.claim(session, tr, payload.tier, ile)
        except ValueError:
            raise HTTPException(404, "Unknown reward tier")
        except LookupError as brakuje:
            raise HTTPException(400, f"You need {brakuje} more achievement(s) for this reward")
        except RuntimeError:
            raise HTTPException(409, "This reward has already been claimed")
        session.commit()
        telemetry.track("achievement_reward", trader.id, tier=payload.tier)
        # Bez maila: nie ma szablonu na przyznane konto, a wysylanie nieznanego
        # zdarzenia znikneloby po cichu. Portal pokazuje wynik od razu, a konto
        # pojawia sie na liscie challenge'ow.
        return {"claimed": payload.tier, "code": nagroda.code, "account": konto,
                **_achievements_payload(session, tr)}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  Centrum powiadomień (dzwonek w portalu); endpointy push — sekcja
#  „Web push (PWA)" niżej                                                     #
# --------------------------------------------------------------------------- #
# Zakładki dzwonka w portalu. Kategoria idzie za przełącznikiem z Settings
# (`notify._PREF_BY_EVENT`), z jednym wyjątkiem: recap i przegląd tygodnia
# są pod „marketingiem" tylko dlatego, że da się je wyłączyć razem z ofertami
# — treścią to rozmowa o własnym handlu, więc w dzwonku stoją pod Trading.
_KATEGORIA_Z_PREFERENCJI = {"notify_trading": "trading", "notify_payouts": "payouts",
                            "notify_updates": "updates", "notify_marketing": "updates"}
_KATEGORIA_WYJATKI = {"daily_recap": "trading", "weekly_review": "trading",
                      "upsell_scale": "trading"}


def _kategoria_powiadomienia(event: str) -> str:
    if event in _KATEGORIA_WYJATKI:
        return _KATEGORIA_WYJATKI[event]
    return _KATEGORIA_Z_PREFERENCJI.get(notify._PREF_BY_EVENT.get(event, ""), "updates")


def _moje_powiadomienia(session, trader_id: int):
    """Wiersze dzwonka TRADERA. Alerty działu (url `/admin…`) leżą w tej samej
    tabeli pod kontem admina — w portalu nie mają czego szukać. Odpowiedzi
    supportu też nie: mają własną plakietkę na dymku czatu (stare wpisy znikają)."""
    return session.query(Notification).filter(
        Notification.trader_id == trader_id,
        Notification.event != "ticket_reply",
        or_(Notification.url.is_(None), ~Notification.url.like("/admin%")))


@app.get("/api/me/notifications")
def my_notifications(limit: int = 20, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        limit = max(1, min(50, limit))
        rows = _moje_powiadomienia(session, trader.id).order_by(Notification.id.desc()).limit(limit).all()
        unread = _moje_powiadomienia(session, trader.id).filter(Notification.read_at.is_(None)).count()
        return {"unread": unread,
                "items": [{"id": n.id, "event": n.event, "cat": _kategoria_powiadomienia(n.event),
                           "title": n.title, "body": n.body,
                           "url": n.url, "read": n.read_at is not None,
                           "created_at": n.created_at.isoformat() if n.created_at else None}
                          for n in rows]}
    finally:
        session.close()


class NotificationIdsIn(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=200)
    read: bool = True


@app.post("/api/me/notifications/mark")
def notifications_mark(payload: NotificationIdsIn, trader: Trader = Depends(auth.current_trader)):
    """Przeczytane / nieprzeczytane dla wybranych pozycji (wiersz, zaznaczenie w Edit)."""
    if not payload.ids:
        return {"ok": True, "changed": 0}
    session = SessionLocal()
    try:
        kiedy = datetime.now(timezone.utc).replace(tzinfo=None) if payload.read else None
        ile = (_moje_powiadomienia(session, trader.id)
               .filter(Notification.id.in_(payload.ids))
               .update({Notification.read_at: kiedy}, synchronize_session=False))
        session.commit()
        return {"ok": True, "changed": ile}
    finally:
        session.close()


@app.post("/api/me/notifications/delete")
def notifications_delete(payload: NotificationIdsIn, trader: Trader = Depends(auth.current_trader)):
    """Usunięcie pozycji z dzwonka. Panel wysyła to dopiero po 5 s okna „Undo",
    więc cofnięcie nie musi niczego odtwarzać. Tylko własne wiersze tradera."""
    if not payload.ids:
        return {"ok": True, "deleted": 0}
    session = SessionLocal()
    try:
        ile = (_moje_powiadomienia(session, trader.id)
               .filter(Notification.id.in_(payload.ids))
               .delete(synchronize_session=False))
        session.commit()
        return {"ok": True, "deleted": ile}
    finally:
        session.close()


@app.post("/api/me/notifications/read")
def notifications_read(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        (session.query(Notification)
         .filter(Notification.trader_id == trader.id, Notification.read_at.is_(None))
         .update({Notification.read_at: datetime.now(timezone.utc).replace(tzinfo=None)},
                 synchronize_session=False))
        session.commit()
        return {"ok": True}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  Certyfikaty tradera — jego wlasne dokumenty                                 #
# --------------------------------------------------------------------------- #
@app.get("/api/me/certificates")
def my_certificates(trader: Trader = Depends(auth.current_trader)):
    """Wszystkie dokumenty tradera: osiagniecia per konto + certyfikaty wyplat."""
    session = SessionLocal()
    try:
        accs = (session.query(Account).filter(Account.trader_id == trader.id)
                .order_by(Account.id.desc()).all())
        acc_ids = [a.id for a in accs]
        wydane: dict[tuple[int, str], Certificate] = {}
        if acc_ids:
            for c in session.query(Certificate).filter(Certificate.account_id.in_(acc_ids)).all():
                wydane[(c.account_id, c.kind)] = c
        produkty = {p.key: p for p in session.query(Product).all()}

        konta = []
        for a in accs:
            prod = produkty.get(a.product_key)
            konta.append({
                "account_id": a.id, "login": a.login,
                "product": prod.label if prod else a.product_key,
                "size": a.initial_balance, "status": a.status, "phase": a.phase,
                "items": [{
                    "kind": k, "label": CERT_KINDS[k][0],
                    "available": _cert_kind_available(a, k),
                    "url": (f"/certificate/{wydane[(a.id, k)].cert_token}"
                            if (a.id, k) in wydane else None),
                } for k in CERT_KINDS],
            })

        logins = {a.id: a.login for a in accs}
        wyplaty = []
        if acc_ids:
            for pay in (session.query(Payout).filter(Payout.account_id.in_(acc_ids))
                        .order_by(Payout.id.desc()).all()):
                wyplaty.append({"id": pay.id, "ts": pay.ts.isoformat() if pay.ts else None,
                                "amount": round(pay.trader_share, 2),
                                "account": logins.get(pay.account_id, "—"),
                                "url": f"/payout/{pay.cert_token}" if pay.cert_token else None})
        return {"accounts": konta, "payouts": wyplaty}
    finally:
        session.close()


class MyCertIn(BaseModel):
    account_id: int
    kind: str


@app.post("/api/me/certificates")
def my_certificate_issue(payload: MyCertIn, trader: Trader = Depends(auth.current_trader)):
    """Trader sam wystawia sobie certyfikat za etap, ktory OSIAGNAL.

    Bez tego zakladka byla martwa do czasu, az admin recznie wyda dokument. Warunek
    zostaje ten sam co po stronie admina — certyfikat jest publicznie weryfikowalny,
    wiec nie moze twierdzic czegos, czego nie ma w bazie.
    """
    if payload.kind not in CERT_KINDS:
        raise HTTPException(400, "Unknown certificate type")
    session = SessionLocal()
    try:
        acc = _own_account(session, trader, payload.account_id)
        if not _cert_kind_available(acc, payload.kind):
            raise HTTPException(400, "This stage has not been reached on this account yet")
        cert = (session.query(Certificate)
                .filter(Certificate.account_id == acc.id, Certificate.kind == payload.kind).first())
        if cert is None:
            cert = Certificate(account_id=acc.id, kind=payload.kind,
                               cert_token=secrets.token_urlsafe(16)[:32])
            session.add(cert)
            session.commit()
        return {"kind": cert.kind, "url": f"/certificate/{cert.cert_token}"}
    finally:
        session.close()


@app.post("/api/me/payouts/{payout_id}/certificate")
def my_payout_certificate(payout_id: int, trader: Trader = Depends(auth.current_trader)):
    """Dorobienie certyfikatu do WLASNEJ wyplaty (starsze wyplaty nie maja tokenu).

    Certyfikat wystawiony samoobsługowo NIE trafia na pas na landingu: o tym,
    co jest na stronie, decyduje admin (panel → Payouts). Trader dostaje pełny
    dokument z QR i weryfikacją, więc niczego mu to nie odbiera.
    """
    session = SessionLocal()
    try:
        pay = session.get(Payout, payout_id)
        if not pay:
            raise HTTPException(404, "Payout not found")
        _own_account(session, trader, pay.account_id)   # rzuca 404 gdy nie jego
        if not pay.cert_token:
            pay.cert_token = secrets.token_urlsafe(16)[:32]
            pay.show_on_lp = False
            session.commit()
        return {"url": f"/payout/{pay.cert_token}"}
    finally:
        session.close()


@app.get("/api/me/payouts")
def my_payouts(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        _vusdt_sweep(session)
        accs = session.query(Account).filter(Account.trader_id == trader.id).all()
        by_id = {a.id: a for a in accs}
        acc_ids = list(by_id)
        reqs = (session.query(PayoutRequest).filter(PayoutRequest.account_id.in_(acc_ids))
                .order_by(PayoutRequest.id.desc()).all()) if acc_ids else []
        pays = (session.query(Payout).filter(Payout.account_id.in_(acc_ids)).all()) if acc_ids else []
        available = sum(_payout_available(a) for a in accs if a.status == "funded")
        vusdt_tx = {t.payout_request_id: t for t in session.query(VusdtTransfer).filter(
            VusdtTransfer.payout_request_id.in_([r.id for r in reqs])).all()} if reqs else {}
        return {
            "summary": {
                "total_paid": round(sum(p.trader_share for p in pays), 2),
                "pending": sum(1 for r in reqs if r.status in PAYOUT_OTWARTE),
                "available": round(available, 2),
                # Domyślny interwał oferty (bi-weekly). Konta z On-demand mają 0
                # lokalnie — portal czyta też flagę na wniosku/koncie.
                "interval_days": settings.payout_interval_days,
            },
            # Zapisany portfel — krok 2 podpowiada go od drugiej wypłaty.
            "wallet": _portfel_widok(session.get(Trader, trader.id)),
            "requests": [{"id": r.id, "ts": r.ts.isoformat(),
                          "account": by_id[r.account_id].login if r.account_id in by_id else "?",
                          "profit_amount": r.profit_amount, "trader_share": r.trader_share,
                          **_zwrot_wniosku(session, r, by_id.get(r.account_id)),
                          # Metoda istnieje dopiero z danymi płatniczymi (krok 2) —
                          # wcześniej portal pokazuje „—", a nie zgadnięty token.
                          "method": r.method if r.details else "",
                          "network": _siec_wniosku(r), "status": r.status,
                          "ondemand": bool(getattr(by_id[r.account_id], "ondemand_payout", False))
                          if r.account_id in by_id else False,
                          "reject_reason": r.reject_reason,
                          "vusdt": vusdt.view(vusdt_tx[r.id]) if r.id in vusdt_tx else None}
                         for r in reqs],
            # Zrealizowane wyplaty — wniosek to dopiero prosba, a trader chce
            # widziec, co faktycznie do niego trafilo i miec do tego certyfikat.
            "history": [{"id": p.id, "ts": p.ts.isoformat(),
                         "account": by_id[p.account_id].login if p.account_id in by_id else "?",
                         "profit_amount": p.profit_amount, "trader_share": p.trader_share,
                         "fee_refund": round(p.fee_refund or 0.0, 2),
                         "method": p.method, "paid": bool(p.paid),
                         "cert_token": p.cert_token}
                        for p in sorted(pays, key=lambda x: x.ts, reverse=True)],
        }
    finally:
        session.close()


class JournalIn(BaseModel):
    title: str
    content: str = ""
    account_id: int | None = None


@app.get("/api/me/journal")
def journal_list(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        rows = (session.query(JournalEntry).filter(JournalEntry.trader_id == trader.id)
                .order_by(JournalEntry.id.desc()).limit(200).all())
        logins = {a.id: a.login for a in
                  session.query(Account).filter(Account.trader_id == trader.id).all()}
        return [{"id": e.id, "ts": e.ts.isoformat(), "title": e.title, "content": e.content,
                 "account_id": e.account_id, "account": logins.get(e.account_id)} for e in rows]
    finally:
        session.close()


@app.post("/api/me/journal")
def journal_create(payload: JournalIn, trader: Trader = Depends(auth.current_trader)):
    title = payload.title.strip()
    if not title:
        raise HTTPException(400, "An entry title is required")
    session = SessionLocal()
    try:
        if payload.account_id is not None:
            _own_account(session, trader, payload.account_id)
        e = JournalEntry(trader_id=trader.id, account_id=payload.account_id,
                         title=title[:160], content=(payload.content or "")[:20000])
        session.add(e)
        session.commit()
        return {"id": e.id}
    finally:
        session.close()


@app.delete("/api/me/journal/{entry_id}")
def journal_delete(entry_id: int, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        e = session.get(JournalEntry, entry_id)
        if not e or e.trader_id != trader.id:
            raise HTTPException(404, "Entry not found")
        session.delete(e)
        session.commit()
        return {"deleted": entry_id}
    finally:
        session.close()


# --- Support: tickety -------------------------------------------------------
class TicketIn(BaseModel):
    subject: str = Field(max_length=200)
    message: str = Field(max_length=5000)


class TicketReplyIn(BaseModel):
    message: str


class AdminTicketReplyIn(BaseModel):
    message: str = ""
    close: bool = False


def _wiadomosci_biletow(session, ticket_ids) -> dict[int, list[TicketMessage]]:
    """Wiadomości wielu biletów jednym zapytaniem — do list, nie do pojedynczego wątku."""
    if not ticket_ids:
        return {}
    out: dict[int, list[TicketMessage]] = {i: [] for i in ticket_ids}
    for m in (session.query(TicketMessage).filter(TicketMessage.ticket_id.in_(ticket_ids))
              .order_by(TicketMessage.id).all()):
        out[m.ticket_id].append(m)
    return out


def _wolny_znak_biletu(session) -> str:
    """Znak, którego nie ma jeszcze żadne zgłoszenie.

    Pula ma ~887 mln kombinacji, więc pierwsze losowanie trafia praktycznie
    zawsze; pętla jest po to, żeby przy kolizji klient nie dostał kodu, który
    prowadzi do CUDZEJ sprawy. Limit obrotów zamiast `while True`: gdyby kiedyś
    zabrakło puli, ma polecieć błąd, a nie zawiesić się żądanie.
    """
    for _ in range(12):
        znak = nowy_znak_biletu()
        if not session.query(SupportTicket.id).filter(SupportTicket.ref == znak).first():
            return znak
    raise HTTPException(500, "Could not allocate a ticket reference")


def _ticket_dict(session, t: SupportTicket, with_thread: bool = False, msgs=None,
                 for_trader: bool = False) -> dict:
    if msgs is None:
        msgs = (session.query(TicketMessage).filter(TicketMessage.ticket_id == t.id)
                .order_by(TicketMessage.id).all())
    if for_trader:
        # Streszczenie asystenta dla zespołu (`ai_note`) to notatka wewnętrzna.
        msgs = [m for m in msgs if m.author != "ai_note"]
    d = {"id": t.id, "ref": t.ref, "subject": t.subject, "status": t.status,
         "created_at": t.created_at.isoformat(),
         "last_ts": msgs[-1].ts.isoformat() if msgs else t.created_at.isoformat(),
         "messages": len(msgs)}
    if with_thread:
        d["thread"] = [{"id": m.id, "author": m.author, "body": m.body, "ts": m.ts.isoformat()} for m in msgs]
    return d


@app.post("/api/me/tickets")
def ticket_create(payload: TicketIn, trader: Trader = Depends(auth.current_trader)):
    subject, message = payload.subject.strip(), payload.message.strip()
    if not subject or not message:
        raise HTTPException(400, "Subject and message are required")
    session = SessionLocal()
    try:
        t = SupportTicket(trader_id=trader.id, subject=subject[:200],
                          ref=_wolny_znak_biletu(session))
        session.add(t)
        session.flush()
        session.add(TicketMessage(ticket_id=t.id, author="trader", body=message[:20000]))
        session.commit()
        notify.notify_admins("admin_ticket", f"New ticket: {subject[:80]}", trader.email,
                             url=f"/admin?chat={t.id}", tag=f"chat-{t.id}")
        return {"id": t.id, "ref": t.ref, "status": t.status}
    finally:
        session.close()


@app.get("/api/me/tickets")
def ticket_list(trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        rows = (session.query(SupportTicket).filter(SupportTicket.trader_id == trader.id)
                .order_by(SupportTicket.id.desc()).all())
        wiadomosci = _wiadomosci_biletow(session, [t.id for t in rows])
        return [_ticket_dict(session, t, msgs=wiadomosci[t.id]) for t in rows]
    finally:
        session.close()


@app.get("/api/me/tickets/{ticket_id}")
def ticket_view(ticket_id: int, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        t = session.get(SupportTicket, ticket_id)
        if not t or t.trader_id != trader.id:
            raise HTTPException(404, "Ticket not found")
        return _ticket_dict(session, t, with_thread=True, for_trader=True)
    finally:
        session.close()


@app.post("/api/me/tickets/{ticket_id}/reply")
def ticket_reply(ticket_id: int, payload: TicketReplyIn, trader: Trader = Depends(auth.current_trader)):
    body = payload.message.strip()
    if not body:
        raise HTTPException(400, "A reply message is required")
    session = SessionLocal()
    try:
        t = session.get(SupportTicket, ticket_id)
        if not t or t.trader_id != trader.id:
            raise HTTPException(404, "Ticket not found")
        if t.status == "closed":
            raise HTTPException(400, "This ticket is closed")
        session.add(TicketMessage(ticket_id=t.id, author="trader", body=body[:20000]))
        t.status = "open"
        session.commit()
        notify.notify_admins("admin_ticket", f"Ticket reply: {t.subject[:80]}", trader.email,
                             url=f"/admin?chat={t.id}", tag=f"chat-{t.id}")
        return _ticket_dict(session, t, with_thread=True, for_trader=True)
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  Czat pomocy (dymek w portalu) — asystent AI na FAQ, potem człowiek         #
# --------------------------------------------------------------------------- #
class ChatIn(BaseModel):
    message: str = Field(max_length=2000)
    chat_id: int | None = None


# Ile wiadomości do ASYSTENTA na godzinę (każda to wywołanie modelu). Po limicie
# rozmowa idzie do człowieka, a nie zostaje bez odpowiedzi.
CHAT_AI_LIMIT_H = int(os.getenv("HELPDESK_AI_PER_HOUR", "20"))
# Podpis konsultanta w okienku czatu, gdy rozmowę przejmie zespół.
SUPPORT_AGENT_NAME = os.getenv("SUPPORT_AGENT_NAME", "Mark")
# „Online" = ktoś z zespołu miał otwarty panel w tym oknie czasu.
ZESPOL_ONLINE_S = 5 * 60
_KLUCZ_ZESPOL = "support_last_seen"


def _zespol_widziany(session) -> None:
    """Znacznik „zespół jest w panelu" — zapis najwyżej raz na minutę, bo dzwonek
    panelu odpytuje serwer co kilkanaście sekund."""
    teraz = int(time.time())
    wpis = session.get(AppSetting, _KLUCZ_ZESPOL)
    if wpis and wpis.value.isdigit() and teraz - int(wpis.value) < 60:
        return
    if wpis is None:
        session.add(AppSetting(key=_KLUCZ_ZESPOL, value=str(teraz)))
    else:
        wpis.value = str(teraz)
    session.commit()


def _zespol_online(session) -> bool:
    wpis = session.get(AppSetting, _KLUCZ_ZESPOL)
    return bool(wpis and wpis.value.isdigit() and time.time() - int(wpis.value) < ZESPOL_ONLINE_S)


PISZE_S = 6   # „Mark is typing…" gaśnie po tylu sekundach bez sygnału z panelu


def _klucz_pisze(ticket_id: int) -> str:
    return f"chat_typing:{ticket_id}"


def _klucz_pisze_tr(ticket_id: int) -> str:
    """„Trader is typing…" w panelu admina — lustro sygnału konsultanta."""
    return f"chat_typing_tr:{ticket_id}"


def _ost_wiadomosc_id(session, ticket_id: int) -> int:
    """Id ostatniej widocznej wiadomości w rozmowie (bez notatek dla zespołu)."""
    return session.query(func.max(TicketMessage.id)).filter(
        TicketMessage.ticket_id == ticket_id, TicketMessage.author != "ai_note").scalar() or 0


def _czat_pisanie(session, ids, klucz=None) -> dict[int, int]:
    """Ostatni sygnał „konsultant pisze" per rozmowa (unix s). Istnienie wpisu
    znaczy też, że konsultant przejął rozmowę — zaczął w niej pisać w panelu.
    `klucz=_klucz_pisze_tr` czyta ten sam sygnał od strony tradera."""
    klucze = {(klucz or _klucz_pisze)(i): i for i in ids}
    if not klucze:
        return {}
    return {klucze[w.key]: int(w.value) for w in
            session.query(AppSetting).filter(AppSetting.key.in_(list(klucze))).all() if w.value.isdigit()}


def _czat_tytul(t: SupportTicket) -> str:
    """Tytuł rozmowy na liście: temat od asystenta albo pierwsza wiadomość."""
    s = t.subject or ""
    return s[6:].strip() if s.startswith("Chat: ") else s


def _czat_tradera(session, trader_id: int, chat_id: int) -> SupportTicket:
    t = session.get(SupportTicket, chat_id)
    if not t or t.trader_id != trader_id:
        raise HTTPException(404, "Conversation not found")
    return t


def _czat_meta(session) -> dict:
    return {"assistant": helpdesk.dostawca() is not None,
            "agent": {"name": SUPPORT_AGENT_NAME, "team": f"{settings.site_name} Support",
                      "online": _zespol_online(session)}}


def _czat_dict(session, t: SupportTicket) -> dict:
    d = _ticket_dict(session, t, with_thread=True, for_trader=True)
    d["title"] = _czat_tytul(t)
    d["mode"] = "assistant" if t.status == "bot" else "team"
    # Konsultant „przejął" rozmowę, gdy zaczął w niej pisać w panelu albo odpisał.
    # Samo przekazanie to jeszcze kolejka — wtedy trader widzi zespół, nie osobę.
    pisze = _czat_pisanie(session, [t.id]).get(t.id)
    d["taken_over"] = pisze is not None or any(m["author"] == "admin" for m in d["thread"])
    d["agent_typing"] = pisze is not None and time.time() - pisze < PISZE_S and t.status != "closed"
    d["offer_human"] = _czat_proponuj_czlowieka(t, d["thread"])
    # „Seen" pod ostatnią wiadomością tradera: zespół otworzył wątek po niej.
    d["team_seen_id"] = t.admin_seen_id or 0
    return {"chat": d, **_czat_meta(session)}


CHAT_CZLOWIEK_PO_WIAD = 3        # „Talk to a person" po tylu wiadomościach tradera…
CHAT_CZLOWIEK_PO_S = 2 * 60      # …albo po tylu sekundach od początku rozmowy


def _czat_sensowne(thread: list[dict]) -> int:
    """Wiadomości tradera, na które asystent faktycznie próbował odpowiedzieć —
    bez bełkotu, powtórek i wiadomości ponad limit."""
    n = 0
    for i, m in enumerate(thread):
        if m["author"] != "trader":
            continue
        nast = next((x["body"] for x in thread[i + 1:] if x["author"] == "ai"), "")
        if not helpdesk.pomijana(nast):
            n += 1
    return n


def _czat_proponuj_czlowieka(t: SupportTicket, thread: list[dict]) -> bool:
    """Przycisk „Talk to a person" nie wisi od pierwszej sekundy: asystent ma
    najpierw spróbować. Pokazujemy go, gdy asystent nie znalazł odpowiedzi,
    po kilku sensownych wiadomościach tradera albo po chwili rozmowy. Bełkot
    i powtórki się nie liczą — spamem nie da się „wyklikać" przycisku."""
    if t.status != "bot":
        return False
    sensowne = _czat_sensowne(thread)
    ost_ai = next((m["body"] for m in reversed(thread) if m["author"] == "ai"), "")
    if ost_ai.startswith((helpdesk.NIE_WIEM, helpdesk.LIMIT_AI)):
        return True
    if not sensowne:
        return False
    if sensowne >= CHAT_CZLOWIEK_PO_WIAD:
        return True
    # Świeżo utworzony ticket ma strefę (UTC), odczytany z bazy — już nie.
    start = t.created_at.replace(tzinfo=None) if t.created_at.tzinfo else t.created_at
    return (datetime.now(timezone.utc).replace(tzinfo=None) - start).total_seconds() >= CHAT_CZLOWIEK_PO_S


def _czat_prompt(session) -> str:
    produkty = session.query(Product).all()
    return helpdesk.prompt_systemowy(settings.site_name, settings.support_email, str(TEMPLATES / "faq.html"),
                                     helpdesk.zasady_planow(produkty), helpdesk.fakty(produkty))


def _czat_baza(session, produkty=None):
    """Baza silnika FAQ: FAQ poprawione faktami z kodu + przewodnik po portalu."""
    produkty = produkty if produkty is not None else session.query(Product).all()
    return helpdesk.baza(settings.site_name, settings.support_email, str(TEMPLATES / "faq.html"),
                         helpdesk.fakty(produkty))


# ---- Newsletter (strona publiczna → lista w panelu Mail) ----
NEWSLETTER_CODE = "WELCOME10"      # domyślny kupon z catalog.COUPONS — nagroda za zapis

# Popup newslettera: wariant, wyłącznik i opóźnienie ustawia admin (Mail →
# Newsletter → Popup). Wariant decyduje też, co dostaje zapis z paska nad
# stopką — wyłącznik chowa tylko sam popup. Puste title/body/cta = tekst
# domyślny wariantu; {pct}, {prize}, {draw_date} podstawiamy przy renderze.
NL_POPUP_KEY = "newsletter_popup"
NL_WARIANTY = ("discount", "flash", "giveaway", "updates")
NL_TEKSTY = {
    "discount": ("Get {pct}% off your first challenge.",
                 "Occasional emails about new tiers, promos and platform updates. "
                 "Your welcome email carries the code.",
                 "Subscribe + Get {pct}% off"),
    "flash": ("Flash sale: {pct}% off every challenge.",
              "Subscribe and your welcome email carries the code. The offer ends when the "
              "timer runs out.",
              "Get the {pct}% code"),
    "giveaway": ("Win a free {prize} challenge.",
                 "Subscribe to enter. One winner is drawn on {draw_date}. No purchase necessary.",
                 "Enter the giveaway"),
    "updates": ("Stay in the loop.",
                "Occasional emails about new challenge tiers, promotions and platform updates.",
                "Subscribe"),
}
NL_DOMYSLNE = {"on": True, "variant": "discount", "delay_s": 180, "code": NEWSLETTER_CODE,
               "ends_at": "", "prize": "$50K", "draw_date": "", "title": "", "body": "", "cta": ""}
_NL_CACHE: dict = {"ts": 0.0, "val": None}


def _nl_czysc(raw: dict) -> dict:
    cfg = dict(NL_DOMYSLNE)
    for k, v in (raw or {}).items():
        if k in cfg:
            cfg[k] = v
    cfg["on"] = bool(cfg["on"])
    cfg["variant"] = cfg["variant"] if cfg["variant"] in NL_WARIANTY else "discount"
    try:
        cfg["delay_s"] = min(1200, max(60, int(cfg["delay_s"])))
    except (TypeError, ValueError):
        cfg["delay_s"] = NL_DOMYSLNE["delay_s"]
    cfg["code"] = str(cfg["code"] or "").strip().upper()
    if cfg["code"] not in catalog.COUPONS:
        cfg["code"] = NEWSLETTER_CODE
    for k, n in (("ends_at", 40), ("prize", 30), ("draw_date", 10),
                 ("title", 120), ("body", 400), ("cta", 40)):
        cfg[k] = str(cfg[k] or "").strip()[:n]
    return cfg


def _nl_konfig(odswiez: bool = False) -> dict:
    teraz = time.time()
    if odswiez or _NL_CACHE["val"] is None or teraz - _NL_CACHE["ts"] > 60:
        s = SessionLocal()
        try:
            row = s.get(AppSetting, NL_POPUP_KEY)
            try:
                raw = json.loads(row.value) if row and row.value else {}
            except ValueError:
                raw = {}
        finally:
            s.close()
        _NL_CACHE.update(ts=teraz, val=_nl_czysc(raw))
    return dict(_NL_CACHE["val"])


def _nl_koniec(cfg: dict) -> datetime | None:
    try:
        t = datetime.fromisoformat(cfg["ends_at"].replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _nl_oferta(cfg: dict | None = None) -> dict:
    """Oferta, którą dostaje NOWY zapis teraz, z tekstami popupu.

    Flash po terminie i giveaway po dacie losowania spadają do „updates" —
    nikt nie zapisze się pod ofertę, która już nie obowiązuje."""
    cfg = cfg or _nl_konfig()
    wariant = cfg["variant"]
    koniec = _nl_koniec(cfg) if wariant == "flash" else None
    if wariant == "flash" and (not koniec or koniec <= datetime.now(timezone.utc)):
        wariant = "updates"
    losowanie = None
    if wariant == "giveaway":
        try:
            losowanie = date.fromisoformat(cfg["draw_date"])
        except ValueError:
            losowanie = None
        if not losowanie or losowanie < datetime.now(timezone.utc).date():
            wariant = "updates"
    pct = catalog.COUPONS.get(cfg["code"], 10.0)
    pola = {"pct": f"{pct:g}", "prize": cfg["prize"] or "$50K",
            "draw_date": f"{losowanie:%B} {losowanie.day}" if losowanie else ""}
    domyslne = NL_TEKSTY[wariant]
    # Własne teksty admina tylko dla wariantu, który je dostał — po spadku do
    # „updates" nie zostaje stary nagłówek o zniżce.
    wlasne = wariant == cfg["variant"]
    title, body, cta = ((cfg["title"] if wlasne and cfg["title"] else domyslne[0]),
                        (cfg["body"] if wlasne and cfg["body"] else domyslne[1]),
                        (cfg["cta"] if wlasne and cfg["cta"] else domyslne[2]))
    try:
        title, body, cta = (t.format(**pola) for t in (title, body, cta))
    except (KeyError, IndexError, ValueError):
        title, body, cta = (t.format(**pola) for t in domyslne)
    out = {"variant": wariant, "title": title, "body": body, "cta": cta,
           "delay_s": cfg["delay_s"], "on": cfg["on"]}
    if wariant in ("discount", "flash"):
        out.update(code=cfg["code"], pct=pct, campaign=f"{wariant}:{cfg['code']}")
    elif wariant == "giveaway":
        out.update(prize=pola["prize"], draw_date=pola["draw_date"],
                   campaign=f"giveaway:{losowanie.isoformat()}")
    else:
        out["campaign"] = "updates"
    if wariant == "flash":
        out["ends_at"] = koniec.isoformat()
    return out


def _nl_popup_ctx() -> dict | None:
    """Popup w szablonie: None = admin go wyłączył."""
    oferta = _nl_oferta()
    return oferta if oferta["on"] else None


class NewsletterIn(BaseModel):
    email: str = Field(max_length=200)
    # False by default: marketing consent has to be SENT by the form (a ticked
    # box), never assumed by the server when the field is missing.
    consent: bool = False
    source: str = Field(default="footer", max_length=20)


def _newsletter_unsub_url(request: Request, token: str) -> str:
    return f"{_public_base(request)}/newsletter/unsubscribe/{token}"


@app.post("/api/newsletter/subscribe")
def newsletter_subscribe(payload: NewsletterIn, request: Request):
    """Zapis z popupu albo paska nad stopką. Kod rabatowy wraca od razu i idzie
    mailem powitalnym. Duplikat dostaje to samo 200 — formularz na stronie nie
    ma zdradzać, kto już jest na liście. Bez Telegramu i „New lead": to nie jest
    lead sprzedażowy, tylko lista marketingowa."""
    _rate_limit(request, "newsletter", 6, 600)
    email = (payload.email or "").strip().lower()
    if not _EMAIL_RX.match(email):
        raise HTTPException(400, "Enter a valid email address")
    if not payload.consent:
        raise HTTPException(400, "Tick the consent box to subscribe")
    oferta = _nl_oferta()
    session = SessionLocal()
    try:
        sub = session.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == email).first()
        nowy = sub is None
        if nowy:
            sub = NewsletterSubscriber(email=email, consent=True,
                                       source=payload.source if payload.source in ("popup", "footer") else "footer",
                                       campaign=oferta["campaign"],
                                       token=secrets.token_urlsafe(24)[:32])
            session.add(sub)
        elif sub.unsubscribed_at:
            sub.unsubscribed_at = None      # wrócił: zapis liczy się od nowa
            sub.campaign = oferta["campaign"]
            nowy = True
        if nowy:
            legal.record_consent(session, kind="newsletter", request=request, email=email,
                                 detail=f"marketing e-mail, {sub.source} form")
        # Ta sama zgoda („send me marketing emails”) włącza oferty i przypomnienia na koncie z tym adresem.
        tr = session.query(Trader).filter(func.lower(Trader.email) == email).first()
        if tr and not tr.notify_marketing:
            tr.notify_marketing = True
            legal.record_consent(session, kind="marketing", request=request, trader_id=tr.id, email=email,
                                 detail=f"marketing e-mail, newsletter {sub.source} form")
        session.commit()
        if nowy:
            notify.send("newsletter_welcome", email,
                        {**{k: oferta[k] for k in ("variant", "code", "pct", "prize", "draw_date",
                                                   "ends_at") if k in oferta},
                         "unsubscribe_url": _newsletter_unsub_url(request, sub.token)})
        return {"ok": True, **{k: oferta[k] for k in ("variant", "code", "pct", "prize", "draw_date")
                               if k in oferta}}
    finally:
        session.close()


@app.api_route("/newsletter/unsubscribe/{token}", methods=["GET", "POST"], include_in_schema=False)
def newsletter_unsubscribe(token: str, request: Request):
    session = SessionLocal()
    try:
        sub = session.query(NewsletterSubscriber).filter(NewsletterSubscriber.token == token).first()
        if sub and not sub.unsubscribed_at:
            sub.unsubscribed_at = datetime.now(timezone.utc)
            session.commit()
        return _page(request, "newsletter_bye.html", found=bool(sub))
    finally:
        session.close()


@app.api_route("/email/unsubscribe/{token}", methods=["GET", "POST"], include_in_schema=False)
def marketing_unsubscribe(token: str, request: Request):
    """Link z maili o porzuconym checkoucie i ofertach: wyłącza `notify_marketing` jednym kliknięciem."""
    tid = auth.parse_unsub_token(token)
    session = SessionLocal()
    try:
        tr = session.get(Trader, tid) if tid else None
        if tr and tr.notify_marketing:
            tr.notify_marketing = False
            session.commit()
        return _page(request, "marketing_bye.html", found=bool(tr))
    finally:
        session.close()


# Kategorie strony preferencji: pole Tradera, nazwa, opis. Maile o logowaniu, haśle, płatności
# i dane dostępowe nie mają przełącznika (idą zawsze), co strona mówi wprost.
PREF_KATEGORIE = [
    ("notify_marketing", "Offers & reminders", "Personal offers and reminders about an unfinished checkout."),
    ("notify_trading", "Trading", "Phase passes, funding, targets, limit warnings, daily recap and weekly review."),
    ("notify_payouts", "Payouts", "Payout requested, approved and sent."),
    ("notify_updates", "Account", "Verification results and store credit."),
]


@app.api_route("/email/preferences/{token}", methods=["GET", "POST"], include_in_schema=False)
async def email_preferences(token: str, request: Request):
    """Preferencje maili bez logowania (link w stopce każdego maila), jak centrum subskrypcji."""
    tid = auth.parse_unsub_token(token)
    session = SessionLocal()
    try:
        tr = session.get(Trader, tid) if tid else None
        zapisane = False
        if tr and request.method == "POST":
            form = await request.form()
            wszystko = form.get("all_off") == "1"
            for pole, _, _ in PREF_KATEGORIE:
                setattr(tr, pole, False if wszystko else form.get(pole) == "on")
            session.commit()
            zapisane = True
        kategorie = [{"field": p, "label": n, "desc": d, "on": bool(getattr(tr, p, False))}
                     for p, n, d in PREF_KATEGORIE] if tr else []
        return _page(request, "email_prefs.html", found=bool(tr), saved=zapisane, kategorie=kategorie,
                     masked=(_maskuj_email(tr.email) if tr else ""))
    finally:
        session.close()


def _maskuj_email(email: str) -> str:
    login, _, domena = email.partition("@")
    return f"{login[:3]}{'*' * max(3, len(login) - 3)}@{domena}"


def _unsub_url(trader_id: int) -> str:
    return f"{settings.app_base_url}/email/unsubscribe/{auth.make_unsub_token(trader_id)}"


@app.get("/api/me/newsletter")
def my_newsletter(trader: Trader = Depends(auth.current_trader)):
    """Czy zalogowanemu pokazywać popup newslettera. Popup sam pamięta zapis
    tylko w tej przeglądarce — ktoś zapisany na telefonie, wypisany, klient,
    który już kupił, albo ktoś z wyłączonymi ofertami w portalu dostawał go
    na innym urządzeniu jeszcze raz."""
    session = SessionLocal()
    try:
        sub = (session.query(NewsletterSubscriber)
               .filter(NewsletterSubscriber.email == (trader.email or "").strip().lower()).first())
        klient = session.query(Order.id).filter(Order.trader_id == trader.id,
                                                Order.status == "paid").first() is not None
        return {"subscribed": bool(sub and not sub.unsubscribed_at),
                "unsubscribed": bool(sub and sub.unsubscribed_at),
                "customer": klient, "marketing": bool(getattr(trader, "notify_marketing", True))}
    finally:
        session.close()


def _newsletter_dict(s: NewsletterSubscriber) -> dict:
    return {"id": s.id, "email": s.email, "source": s.source, "campaign": s.campaign,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "unsubscribed_at": s.unsubscribed_at.isoformat() if s.unsubscribed_at else None}


@app.get("/api/admin/newsletter", dependencies=[Depends(auth.require_admin)])
def admin_newsletter():
    session = SessionLocal()
    try:
        rows = session.query(NewsletterSubscriber).order_by(NewsletterSubscriber.id.desc()).all()
        aktywni = sum(1 for s in rows if not s.unsubscribed_at)
        return {"subscribers": [_newsletter_dict(s) for s in rows], "active": aktywni,
                "total": len(rows), "code": _nl_konfig()["code"],
                "campaigns": sorted({s.campaign for s in rows if s.campaign})}
    finally:
        session.close()


@app.get("/api/admin/newsletter.csv", dependencies=[Depends(auth.require_admin)])
def admin_newsletter_csv(campaign: str | None = None):
    """Eksport listy; `campaign` zawęża do jednej kampanii (np. losowanie giveaway)."""
    session = SessionLocal()
    try:
        q = session.query(NewsletterSubscriber)
        if campaign:
            q = q.filter(NewsletterSubscriber.campaign == campaign)
        rows = q.order_by(NewsletterSubscriber.id).all()
        linie = ["email,source,campaign,subscribed_at,unsubscribed_at"]
        for s in rows:
            linie.append(",".join([s.email, s.source or "", s.campaign or "",
                                   s.created_at.isoformat() if s.created_at else "",
                                   s.unsubscribed_at.isoformat() if s.unsubscribed_at else ""]))
        return Response("\n".join(linie) + "\n", media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=newsletter.csv"})
    finally:
        session.close()


class NewsletterPopupIn(BaseModel):
    on: bool = True
    variant: Literal["discount", "flash", "giveaway", "updates"] = "discount"
    delay_s: int = Field(default=180, ge=60, le=1200)
    code: str = Field(default=NEWSLETTER_CODE, max_length=40)
    ends_at: str = Field(default="", max_length=40)
    prize: str = Field(default="", max_length=30)
    draw_date: str = Field(default="", max_length=10)
    title: str = Field(default="", max_length=120)
    body: str = Field(default="", max_length=400)
    cta: str = Field(default="", max_length=40)


def _nl_popup_admin() -> dict:
    cfg = _nl_konfig(odswiez=True)
    return {"config": cfg, "live": _nl_oferta(cfg),
            "coupons": [{"code": k, "pct": v} for k, v in sorted(catalog.COUPONS.items())],
            "defaults": {k: {"title": t, "body": b, "cta": c} for k, (t, b, c) in NL_TEKSTY.items()}}


@app.get("/api/admin/newsletter/popup", dependencies=[Depends(auth.require_admin)])
def admin_newsletter_popup():
    return _nl_popup_admin()


@app.post("/api/admin/newsletter/popup", dependencies=[Depends(auth.require_admin)])
def admin_newsletter_popup_save(payload: NewsletterPopupIn):
    """Zapis ustawień popupu. Kod musi być z catalog.COUPONS (koszyk liczy
    tylko te), flash wymaga przyszłego końca, giveaway przyszłej daty losowania."""
    cfg = payload.model_dump()
    cfg["code"] = cfg["code"].strip().upper()
    if cfg["variant"] in ("discount", "flash") and cfg["code"] not in catalog.COUPONS:
        raise HTTPException(400, "Pick a coupon code that exists at checkout")
    if cfg["variant"] == "flash":
        koniec = _nl_koniec(cfg)
        if not koniec or koniec <= datetime.now(timezone.utc):
            raise HTTPException(400, "Set a flash sale end time in the future")
        cfg["ends_at"] = koniec.isoformat()
    if cfg["variant"] == "giveaway":
        try:
            losowanie = date.fromisoformat(cfg["draw_date"])
        except ValueError:
            raise HTTPException(400, "Set the draw date (YYYY-MM-DD)")
        if losowanie < datetime.now(timezone.utc).date():
            raise HTTPException(400, "The draw date has already passed")
        if not cfg["prize"].strip():
            raise HTTPException(400, "Describe the prize, e.g. $50K")
    for k in ("title", "body", "cta"):
        try:
            cfg[k].format(pct="", prize="", draw_date="")
        except (KeyError, IndexError, ValueError):
            raise HTTPException(400, "Placeholders allowed in the texts: {pct}, {prize}, {draw_date}")
    session = SessionLocal()
    try:
        row = session.get(AppSetting, NL_POPUP_KEY) or AppSetting(key=NL_POPUP_KEY)
        row.value = json.dumps(_nl_czysc(cfg))
        session.add(row)
        session.commit()
    finally:
        session.close()
    return _nl_popup_admin()


class NewsletterSendIn(BaseModel):
    subject: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=20000)
    test_to: str | None = Field(default=None, max_length=200)   # próbny mail na jeden adres


NEWSLETTER_SEND_MAX = 500


@app.post("/api/admin/newsletter/send", dependencies=[Depends(auth.require_admin)])
def admin_newsletter_send(payload: NewsletterSendIn, request: Request):
    """Wysyłka do wszystkich aktywnych (albo próbna na jeden adres). Każdy mail
    ma własny link wypisania. Limit na wywołanie chroni funkcję Vercela przed
    `maxDuration`; panel mówi, ile poszło."""
    session = SessionLocal()
    try:
        if payload.test_to:
            adres = payload.test_to.strip().lower()
            if not _EMAIL_RX.match(adres):
                raise HTTPException(400, "Enter a valid test address")
            blad = notify.send_now("newsletter_blast", adres,
                                   {"subject": payload.subject, "body": payload.body,
                                    "unsubscribe_url": f"{_public_base(request)}/newsletter/unsubscribe/test"})
            if blad:
                raise HTTPException(502, f"Test email failed: {blad}")
            return {"sent": 1, "test": True}
        rows = (session.query(NewsletterSubscriber).filter(NewsletterSubscriber.unsubscribed_at.is_(None))
                .order_by(NewsletterSubscriber.id).all())
        # Kto już dostał ten mail, jest pomijany (notify: bez dubli), więc kolejne „Send” dosyła
        # następną partię zamiast tej samej pierwszej pięćsetki.
        wyslane, bledy, pominiete = 0, 0, 0
        for s in rows:
            if wyslane + bledy >= NEWSLETTER_SEND_MAX:
                break
            blad = notify.send_now("newsletter_blast", s.email,
                                   {"subject": payload.subject, "body": payload.body,
                                    "unsubscribe_url": _newsletter_unsub_url(request, s.token)})
            if blad == notify.DUPLIKAT:
                pominiete += 1
            elif blad:
                bledy += 1
            else:
                wyslane += 1
        zostalo = len(rows) - wyslane - bledy - pominiete
        return {"sent": wyslane, "failed": bledy, "already_sent": pominiete, "total": len(rows),
                "remaining": max(0, zostalo)}
    finally:
        session.close()


@app.get("/email/countdown.gif", include_in_schema=False)
def email_countdown(request: Request, end: int):
    """Odliczanie w mailach kampanii: GIF liczony przy każdym otwarciu (bez cache)."""
    _rate_limit(request, "countdown", 120, 60)
    from . import countdown          # leniwie: brak Pillow nie może wywrócić startu aplikacji
    koniec = datetime.fromtimestamp(max(0, min(end, 4102444800)), tz=timezone.utc)
    return Response(countdown.gif(koniec), media_type="image/gif",
                    headers={"Cache-Control": "no-store, max-age=0"})


class CampaignIn(BaseModel):
    template: str = Field(max_length=40)
    subject: str = Field(min_length=1, max_length=160)
    offer: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=4000)
    cta_label: str = Field(default="Claim the offer", max_length=40)
    cta_url: str = Field(default="", max_length=300)
    ends_at: datetime | None = None
    fine_print: str = Field(default="", max_length=600)
    test_to: str | None = Field(default=None, max_length=200)


def _kampania_ctx(p: CampaignIn) -> dict:
    url = p.cta_url.strip() or f"{settings.app_base_url}/portal?view=store"
    if not url.startswith(("https://", "http://localhost")):
        raise HTTPException(400, "The button link must start with https://")
    konc = p.ends_at
    if konc is not None and konc.tzinfo is None:
        konc = konc.replace(tzinfo=timezone.utc)
    return {"template": p.template, "subject": p.subject, "offer": p.offer.strip(), "body": p.body.strip(),
            "cta_label": p.cta_label.strip() or "Claim the offer", "cta_url": url,
            "ends_ts": int(konc.timestamp()) if konc else None, "fine_print": p.fine_print.strip()}


def _kampania_odbiorcy(session, request: Request) -> list[tuple[str, str, str]]:
    """(adres, link wypisania, powód) — traderzy ze zgodą na oferty i newsletter, każdy adres raz.
    Konto wygrywa z newsletterem: link wypisania z konta wyłącza oferty tam, gdzie żyją."""
    out: dict[str, tuple[str, str, str]] = {}
    for sub in session.query(NewsletterSubscriber).filter(NewsletterSubscriber.unsubscribed_at.is_(None)):
        out[sub.email.lower()] = (sub.email, _newsletter_unsub_url(request, sub.token),
                                  f"You're receiving this because you subscribed to {settings.site_name} updates.")
    for tr in (session.query(Trader).filter(Trader.notify_marketing.is_(True), Trader.is_admin.is_(False))):
        if tr.email and not tr.email.lower().endswith(("@imported.local", "@removed.invalid")):
            out[tr.email.lower()] = (tr.email, _unsub_url(tr.id), None)
    return sorted(out.values(), key=lambda x: x[0].lower())


@app.get("/api/admin/campaign", dependencies=[Depends(auth.require_admin)])
def admin_campaign_info(request: Request):
    session = SessionLocal()
    try:
        return {"templates": [{"key": k, "label": v, "image": f"/static/img/campaigns/{k}.jpg"}
                              for k, v in notify.CAMPAIGN_TEMPLATES.items()],
                "audience": len(_kampania_odbiorcy(session, request))}
    finally:
        session.close()


@app.post("/api/admin/campaign/send", dependencies=[Depends(auth.require_admin)])
def admin_campaign_send(payload: CampaignIn, request: Request):
    """Kampania z grafiką i odliczaniem: próbka na jeden adres albo wysyłka partiami po
    NEWSLETTER_SEND_MAX. Kto już ją dostał (ten sam temat), jest pomijany, więc kolejne
    „Send” dosyła resztę zamiast powtarzać pierwszą partię."""
    if payload.template not in notify.CAMPAIGN_TEMPLATES:
        raise HTTPException(400, "Unknown template")
    ctx = _kampania_ctx(payload)
    if payload.test_to:
        adres = payload.test_to.strip().lower()
        if not _EMAIL_RX.match(adres):
            raise HTTPException(400, "Enter a valid test address")
        with notify.bez_dubli_off():
            blad = notify.send_now("campaign", adres, {**ctx, "unsubscribe_url": f"{settings.app_base_url}/email/unsubscribe/test"})
        if blad:
            raise HTTPException(502, f"Test email failed: {blad}")
        return {"sent": 1, "test": True}
    session = SessionLocal()
    try:
        odbiorcy = _kampania_odbiorcy(session, request)
    finally:
        session.close()
    wyslane = bledy = juz = 0
    for adres, wypisz, powod in odbiorcy:
        if wyslane + bledy >= NEWSLETTER_SEND_MAX:
            break
        blad = notify.send_now("campaign", adres, {**ctx, "unsubscribe_url": wypisz,
                                                   **({"unsubscribe_why": powod} if powod else {})})
        if blad == notify.DUPLIKAT:
            juz += 1
        elif blad:
            bledy += 1
        else:
            wyslane += 1
    return {"sent": wyslane, "failed": bledy, "already_sent": juz, "total": len(odbiorcy),
            "remaining": max(0, len(odbiorcy) - wyslane - bledy - juz)}


class MailTestIn(BaseModel):
    to: str = Field(max_length=200)


@app.post("/api/admin/mail-test", dependencies=[Depends(auth.require_admin)])
def admin_mail_test(payload: MailTestIn):
    """Próbka maili marketingowych (przypomnienie, oferta 15%, flash, newsletter) na jeden adres —
    do sprawdzenia wyglądu i stopek. Przykładowe dane; link wypisania prowadzi do strony „link wygasł”."""
    adres = payload.to.strip().lower()
    if not _EMAIL_RX.match(adres):
        raise HTTPException(400, "Enter a valid address")
    wypisz = f"{settings.app_base_url}/email/unsubscribe/test"
    probki = [
        ("checkout_recovery", {"name": "there", "product_label": "2-Step 25K", "amount": 299.0, "credits_used": 0,
                               "unsubscribe_url": wypisz}),
        ("checkout_recovery_offer", {"name": "there", "product_label": "2-Step 25K", "product_key": "2step-25k",
                                     "pct": RECOVERY_RABAT_PCT, "amount": 299.0, "price": 254.15,
                                     "ends": "in 48 hours (sample)", "unsubscribe_url": wypisz,
                                     "ends_ts": int(time.time()) + 48 * 3600}),
        ("flash_offer", {"name": "there", "title": "Flash sale (sample)", "pct": 20, "plans": "all 2-Step plans",
                         "ends": "in 12 hours (sample)", "url": f"{settings.app_base_url}/portal?view=store",
                         "unsubscribe_url": wypisz, "template": "flash-sale", "ends_ts": int(time.time()) + 12 * 3600}),
        ("newsletter_welcome", {"variant": "discount", "code": "WELCOME10", "pct": 10,
                                "unsubscribe_url": f"{settings.app_base_url}/newsletter/unsubscribe/test"}),
        ("newsletter_blast", {"subject": "Newsletter (sample)", "body": "Hi,\n\nthis is a sample newsletter.",
                              "unsubscribe_url": f"{settings.app_base_url}/newsletter/unsubscribe/test"}),
    ]
    # Próbki pomijają blokadę dubli: właściciel może wysłać je sobie kilka razy.
    wynik = {}
    with notify.bez_dubli_off():
        for event, ctx in probki:
            wynik[event] = notify.send_now(event, adres, ctx) or "sent"
    return {"to": adres, "result": wynik}


@app.get("/api/help/articles")
def help_articles(response: Response):
    """Artykuły okienka pomocy (zakładki Home/Help) — publiczne, także dla
    niezalogowanych na stronie głównej. Źródłem jest strona /faq."""
    session = SessionLocal()
    try:
        produkty = session.query(Product).all()
        lista = helpdesk.artykuly(str(TEMPLATES / "faq.html"), settings.site_name,
                                  settings.support_email, helpdesk.fakty(produkty))
    finally:
        session.close()
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"articles": list(lista), "support_email": settings.support_email}


def _czat_wiedza(session):
    """Baza silnika FAQ i aktualne plany z katalogu."""
    produkty = session.query(Product).all()
    return _czat_baza(session, produkty), produkty


CHAT_NA_MINUTE = 8   # limit tempa wiadomości tradera (wszystkie rozmowy razem)


def _czat_przekaz(session, t: SupportTicket, trader: Trader, subject: str, summary: str,
                  category: str, powod: str) -> None:
    """Rozmowa trafia do zespołu: status `open`, notatka dla admina, powiadomienie.
    Notatka to krótki brief (Issue / Tried / Needs): ze streszczenia modelu, a bez
    niego złożony z rozmowy — admin ma od razu wiedzieć, co zrobić."""
    t.status = "open"
    if subject and t.subject.startswith("Chat"):
        t.subject = subject[:200]
    thread = _ticket_dict(session, t, with_thread=True, for_trader=True)["thread"]
    notatka = [f"Handed over by the AI assistant ({powod}). Category: {category}.",
               helpdesk.brief(thread, powod, category, summary)]
    session.add(TicketMessage(ticket_id=t.id, author="ai_note", body="\n".join(notatka)))
    session.commit()
    notify.notify_admins("admin_ticket", f"New chat ticket: {t.subject[:80]}", trader.email,
                         url=f"/admin?chat={t.id}", tag=f"chat-{t.id}")


@app.get("/api/me/chats")
def chat_list(trader: Trader = Depends(auth.current_trader)):
    """Lista rozmów jak w komunikatorze: najświeższa aktywność na górze."""
    session = SessionLocal()
    try:
        rows = (session.query(SupportTicket).filter(SupportTicket.trader_id == trader.id)
                .order_by(SupportTicket.id.desc()).limit(50).all())
        wiadomosci = _wiadomosci_biletow(session, [t.id for t in rows])
        pisanie = _czat_pisanie(session, [t.id for t in rows])
        out = []
        for t in rows:
            msgs = [m for m in wiadomosci[t.id] if m.author != "ai_note"]
            ost = msgs[-1] if msgs else None
            out.append({
                "id": t.id, "ref": t.ref, "title": _czat_tytul(t), "status": t.status,
                "mode": "assistant" if t.status == "bot" else "team",
                "taken_over": t.id in pisanie or any(m.author == "admin" for m in msgs),
                "last": {"author": ost.author, "body": ost.body[:140], "ts": ost.ts.isoformat()} if ost else None,
                "last_ts": (ost.ts if ost else t.created_at).isoformat(),
            })
        out.sort(key=lambda c: c["last_ts"], reverse=True)
        return {"chats": out, **_czat_meta(session)}
    finally:
        session.close()


@app.get("/api/me/chat/{chat_id}")
def chat_view(chat_id: int, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        t = _czat_tradera(session, trader.id, chat_id)
        # Rozmowa otwarta w dymku = trader przeczytał (admin widzi „Seen").
        ost = _ost_wiadomosc_id(session, t.id)
        if ost and (t.trader_seen_id or 0) < ost:
            t.trader_seen_id = ost
            session.commit()
        return _czat_dict(session, t)
    finally:
        session.close()


@app.post("/api/me/chat/{chat_id}/typing")
def chat_typing(chat_id: int, trader: Trader = Depends(auth.current_trader)):
    """Trader pisze w rozmowie u zespołu — panel pokazuje „typing…". Dymek wysyła
    to najwyżej co 3 s i tylko w trybie zespołu, więc zapis jest tani."""
    session = SessionLocal()
    try:
        t = _czat_tradera(session, trader.id, chat_id)
        if t.status in ("bot", "closed"):
            return {"ok": False}
        klucz, teraz = _klucz_pisze_tr(t.id), str(int(time.time()))
        wpis = session.get(AppSetting, klucz)
        if wpis is None:
            session.add(AppSetting(key=klucz, value=teraz))
        else:
            wpis.value = teraz
        session.commit()
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/me/chat")
def chat_send(payload: ChatIn, trader: Trader = Depends(auth.current_trader)):
    """Wiadomość w rozmowie `chat_id` albo — bez niego — początek nowej rozmowy."""
    body = payload.message.strip()
    if not body:
        raise HTTPException(400, "A message is required")
    session = SessionLocal()
    try:
        teraz = datetime.now(timezone.utc).replace(tzinfo=None)

        def wiadomosci_od(od):
            return (session.query(TicketMessage).join(SupportTicket, SupportTicket.id == TicketMessage.ticket_id)
                    .filter(SupportTicket.trader_id == trader.id, TicketMessage.author == "trader",
                            TicketMessage.ts >= od).count())

        # Limit tempa: zalew wiadomości nie trafia ani do asystenta, ani do zespołu.
        if wiadomosci_od(teraz - timedelta(minutes=1)) >= CHAT_NA_MINUTE:
            raise HTTPException(429, "You're sending messages too fast. Please wait a moment.")
        slownik = _czat_baza(session).slownik
        if payload.chat_id:
            t = _czat_tradera(session, trader.id, payload.chat_id)
            if t.status == "closed":
                raise HTTPException(400, "This conversation is closed. Start a new one.")
        else:
            # Bełkot nie zakłada nowej rozmowy (nie zaśmieca listy ani panelu).
            if helpdesk.bez_sensu(body, slownik):
                raise HTTPException(400, "Please type your question in a few words.")
            t = SupportTicket(trader_id=trader.id, subject=f"Chat: {body[:70]}", status="bot",
                              ref=_wolny_znak_biletu(session))
            session.add(t)
            session.flush()
        poprzednia = (session.query(TicketMessage.body)
                      .filter(TicketMessage.ticket_id == t.id, TicketMessage.author == "trader")
                      .order_by(TicketMessage.id.desc()).first())
        powtorka = bool(poprzednia and helpdesk.ta_sama(poprzednia[0], body))
        smiec = helpdesk.bez_sensu(body, slownik)
        session.add(TicketMessage(ticket_id=t.id, author="trader", body=body[:4000]))
        session.commit()

        if t.status != "bot":
            # Rozmowa jest już u zespołu — wiadomość idzie do admina jak odpowiedź
            # w bilecie. Bełkot i powtórki zostają w rozmowie, ale bez powiadomienia.
            # Ostatnie słowo ma jednak trader („??", „hello?"), więc rozmowa wraca do
            # Needs reply — wcześniej zostawała w Answered i nikt jej nie widział.
            if smiec or powtorka:
                if t.status == "answered":
                    t.status = "open"
                    session.commit()
                return _czat_dict(session, t)
            t.status = "open"
            session.commit()
            notify.notify_admins("admin_ticket", f"Ticket reply: {t.subject[:80]}", trader.email,
                                 url=f"/admin?chat={t.id}", tag=f"chat-{t.id}")
            return _czat_dict(session, t)

        if powtorka:
            session.add(TicketMessage(ticket_id=t.id, author="ai", body=helpdesk.DUPLIKAT))
            session.commit()
            return _czat_dict(session, t)
        if smiec:
            session.add(TicketMessage(ticket_id=t.id, author="ai", body=helpdesk.NIE_ROZUMIEM + (
                " Could you ask your question in a few words? For example: \"How do I log in to MT5?\"")))
            session.commit()
            return _czat_dict(session, t)
        if helpdesk.do_czlowieka(body):
            # Pieniądze, wynik konta, reklamacja, prośba o człowieka — bez pytania
            # asystenta, prosto do zespołu.
            # Bez treści sprawy („Can I talk to a human?") odpowiedź od razu prosi o szczegóły.
            thread = _ticket_dict(session, t, with_thread=True, for_trader=True)["thread"]
            session.add(TicketMessage(ticket_id=t.id, author="ai", body=helpdesk.tekst_przekazania(thread)))
            _czat_przekaz(session, t, trader, f"Chat: {body[:70]}", "", helpdesk.kategoria_tematu(body),
                          "topic reserved for the team")
            return _czat_dict(session, t)
        if wiadomosci_od(teraz - timedelta(hours=1)) > CHAT_AI_LIMIT_H:
            # Limit asystenta: przerwa zamiast przerzucania spamu na zespół —
            # trader ma przycisk „Talk to a person", jeśli sprawa jest prawdziwa.
            session.add(TicketMessage(ticket_id=t.id, author="ai", body=helpdesk.LIMIT_AI))
            session.commit()
            return _czat_dict(session, t)

        thread = _ticket_dict(session, t, with_thread=True, for_trader=True)["thread"]
        wynik = helpdesk.odpowiedz(thread, lambda: _czat_prompt(session), lambda: _czat_wiedza(session))
        session.add(TicketMessage(ticket_id=t.id, author="ai", body=wynik["reply"]))
        # Pierwsza odpowiedź asystenta nadaje rozmowie tytuł na liście („MT5 login on mobile").
        if t.subject.startswith("Chat: ") and wynik["subject"]:
            t.subject = wynik["subject"][:200]
        session.commit()
        if wynik["escalate"]:
            _czat_przekaz(session, t, trader, wynik["subject"], wynik["summary"], wynik["category"],
                          "could not resolve")
        return _czat_dict(session, t)
    finally:
        session.close()


@app.post("/api/admin/tickets/{ticket_id}/typing", dependencies=[Depends(auth.require_admin)])
def admin_ticket_typing(ticket_id: int):
    """Panel: konsultant pisze w tej rozmowie. Trader widzi „Mark is typing…",
    a rozmowa od tej chwili jest przejęta przez osobę. Panel wysyła to najwyżej
    co 3 s, więc zapis jest tani."""
    session = SessionLocal()
    try:
        if not session.get(SupportTicket, ticket_id):
            raise HTTPException(404, "Ticket not found")
        klucz, teraz = _klucz_pisze(ticket_id), str(int(time.time()))
        wpis = session.get(AppSetting, klucz)
        if wpis is None:
            session.add(AppSetting(key=klucz, value=teraz))
        else:
            wpis.value = teraz
        _zespol_widziany(session)
        session.commit()
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/me/chat/{chat_id}/human")
def chat_human(chat_id: int, trader: Trader = Depends(auth.current_trader)):
    """Przycisk „Talk to a person": rozmowa z asystentem idzie do zespołu."""
    session = SessionLocal()
    try:
        t = _czat_tradera(session, trader.id, chat_id)
        if t.status == "bot":
            thread = _ticket_dict(session, t, with_thread=True, for_trader=True)["thread"]
            session.add(TicketMessage(ticket_id=t.id, author="ai", body=helpdesk.tekst_przekazania(thread)))
            kategoria = next((helpdesk.kategoria_tematu(m["body"]) for m in reversed(thread)
                              if m["author"] == "trader" and helpdesk.kategoria_tematu(m["body"]) != "other"), "other")
            _czat_przekaz(session, t, trader, "", "", kategoria, "trader asked for a person")
        return _czat_dict(session, t)
    finally:
        session.close()


def _pochodzenia_po_id(session, idki) -> dict:
    """`origin.mapa_pochodzenia` dla zbioru id traderów (bez None)."""
    idki = {i for i in idki if i}
    if not idki:
        return {}
    traderzy = session.query(Trader).filter(Trader.id.in_(idki)).all()
    return origin.mapa_pochodzenia(session, traderzy)


@app.get("/api/admin/tickets", dependencies=[Depends(auth.require_admin)])
def admin_tickets():
    session = SessionLocal()
    try:
        # Rozmowy, które prowadzi jeszcze asystent czatu (`bot`), nie są sprawą dla zespołu.
        rows = (session.query(SupportTicket).filter(SupportTicket.status != "bot")
                .order_by(SupportTicket.id.desc()).limit(200).all())
        # Maile i wiadomosci hurtem: osobne zapytanie na kazdy bilet to bylo 400
        # round-tripow do bazy, a baza stoi za oceanem.
        wiadomosci = _wiadomosci_biletow(session, [t.id for t in rows])
        maile = _maile_traderow(session, {t.trader_id for t in rows})
        # Pochodzenie (free lejek / grant / Afryka + kraj) pod checkbox „Free"
        # i filtr kraju — to samo `origin`, co w Clients, raz dla całej listy.
        pochodzenia = _pochodzenia_po_id(session, {t.trader_id for t in rows})
        out = []
        for t in rows:
            d = _ticket_dict(session, t, msgs=wiadomosci[t.id])
            d["trader_email"] = maile.get(t.trader_id)
            p = pochodzenia.get(t.trader_id)
            d["origin"] = p.json() if p else None
            d["desk"] = p.desk if p else None
            out.append(d)
        return out
    finally:
        session.close()


@app.get("/api/admin/support/chats", dependencies=[Depends(auth.require_admin)])
def admin_support_chats():
    """Dymek supportu w panelu: rozmowy u zespołu jak lista w komunikatorze.

    `waiting` (plakietka na dymku) = rozmowy, w których ostatnie słowo ma trader
    i nikt z zespołu jeszcze nie odpisał (status `open`). Wspólne dla całego
    działu — odpowiedź jednego admina gasi plakietkę u wszystkich. `last_id`
    pozwala panelowi wykryć NOWĄ wiadomość tradera i pokazać jej podgląd.
    Rozmowy prowadzone jeszcze przez asystenta (`bot`) nie są sprawą zespołu."""
    session = SessionLocal()
    try:
        _zespol_widziany(session)   # dymek odpytywany cyklicznie = ktoś siedzi w panelu
        # Closed: z ostatnich 14 dni liczonych od ZAMKNIĘCIA (auto-zamknięta rozmowa ma
        # zawsze ≥ 7 dni, więc `created_at` chował ją z filtra od razu). Stare wiersze
        # bez `closed_at` — po dacie założenia, jak dotąd.
        dwa_tyg = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=14)
        rows = (session.query(SupportTicket)
                .filter(SupportTicket.status != "bot",
                        or_(SupportTicket.status != "closed",
                            SupportTicket.closed_at >= dwa_tyg,
                            and_(SupportTicket.closed_at.is_(None), SupportTicket.created_at >= dwa_tyg)))
                .order_by(SupportTicket.id.desc()).limit(200).all())
        pisze_tr = _czat_pisanie(session, [t.id for t in rows], _klucz_pisze_tr)
        wiadomosci = _wiadomosci_biletow(session, [t.id for t in rows])
        traderzy = {tr.id: tr for tr in session.query(Trader)
                    .filter(Trader.id.in_({t.trader_id for t in rows})).all()} if rows else {}
        # Filtr „Free" w dymku: ta sama reguła co w całym panelu (`origin.free`) —
        # darmowe konto (grant poza BOGO i importem), darmowy lejek albo tani kraj.
        darmowi = {tid for tid, p in origin.mapa_pochodzenia(
            session, list(traderzy.values())).items() if p.free}
        out, last_id = [], 0
        for t in rows:
            msgs = [m for m in wiadomosci[t.id] if m.author != "ai_note"]
            ost = msgs[-1] if msgs else None
            od_tradera = [m for m in msgs if m.author == "trader"]
            if od_tradera:
                last_id = max(last_id, od_tradera[-1].id)
            tr = traderzy.get(t.trader_id)
            # Od kiedy czeka: pierwsza wiadomość tradera po ostatniej odpowiedzi zespołu.
            czeka_od = None
            for m in reversed(msgs):
                if m.author == "admin":
                    break
                if m.author == "trader":
                    czeka_od = m.ts
            ost_tr_id = od_tradera[-1].id if od_tradera else 0
            pisze = pisze_tr.get(t.id)
            out.append({
                "id": t.id, "ref": t.ref, "subject": t.subject, "status": t.status,
                "waiting": t.status == "open",
                # Stare rozmowy (sprzed kolumny) bez znacznika: nieprzeczytana = czeka na odpowiedź.
                "unread": (ost_tr_id > t.admin_seen_id) if t.admin_seen_id is not None else t.status == "open",
                "last_author": ost.author if ost else None,
                "wait_since": czeka_od.isoformat() if (czeka_od and t.status == "open") else None,
                "trader_typing": bool(pisze and time.time() - pisze < PISZE_S and t.status != "closed"),
                "trader_seen_id": t.trader_seen_id or 0,
                "trader_email": tr.email if tr else None,
                "trader_name": (tr.full_name or "") if tr else "",
                "free": t.trader_id in darmowi,
                "last": {"author": ost.author, "body": ost.body[:140], "ts": ost.ts.isoformat(),
                         "id": ost.id} if ost else None,
                # Podgląd przy dymku pokazuje słowa TRADERA — ostatnia w wątku bywa
                # automatyczną odpowiedzią asystenta („przekazałem zespołowi").
                "trader_last": {"id": od_tradera[-1].id, "body": od_tradera[-1].body[:140],
                                "ts": od_tradera[-1].ts.isoformat()}
                if od_tradera else None,
                "last_ts": (ost.ts if ost else t.created_at).isoformat(),
            })
        # Czekające na górze w kolejności FIFO: najdłużej czekający pierwszy (jak kolejka
        # w helpdesku), potem reszta od najnowszej. Free i płatni są w tej samej kolejce —
        # panel dzieli je segmentem Paid/Free; plakietka na dymku liczy płatnych,
        # a `waiting_free` idzie obok jako szara liczba.
        czeka = sorted([c for c in out if c["waiting"]],
                       key=lambda c: c["wait_since"] or (c["trader_last"] or {}).get("ts") or c["last_ts"])
        reszta = sorted([c for c in out if not c["waiting"]], key=lambda c: c["last_ts"], reverse=True)
        czeka_platni = [c for c in czeka if not c["free"]]
        last_platny = 0
        for c in out:
            if c["free"] or not c.get("trader_last"):
                continue
            last_platny = max(last_platny, int(c["trader_last"]["id"]))
        return {"chats": czeka + reszta, "waiting": len(czeka_platni),
                "waiting_free": len(czeka) - len(czeka_platni), "last_id": last_platny}
    finally:
        session.close()


#: Po tylu dniach bez wiadomości z żadnej strony rozmowa zamyka się sama.
TICKET_AUTOCLOSE_DAYS = 7


def _ticket_autoclose(session=None, teraz: datetime | None = None) -> dict:
    """Zamyka rozmowy, w których od tygodnia nikt nic nie napisał — ani trader,
    ani zespół, ani asystent. Bez maila: nie ma na co odpowiadać. Notka `ai_note`
    w wątku mówi zespołowi, że to automat, a trader widzi zwykłe „Closed" i może
    zacząć nową rozmowę. Z crona /api/tick, raz na dobę."""
    wlasna = session is None
    session = session or SessionLocal()
    try:
        teraz = teraz or datetime.now(timezone.utc).replace(tzinfo=None)
        granica = teraz - timedelta(days=TICKET_AUTOCLOSE_DAYS)
        otwarte = (session.query(SupportTicket).filter(SupportTicket.status != "closed",
                                                        SupportTicket.created_at <= granica).all())
        wiadomosci = _wiadomosci_biletow(session, [t.id for t in otwarte])
        zamkniete = 0
        for t in otwarte:
            rozmowa = [m for m in wiadomosci[t.id] if m.author != "ai_note"]
            ostatnia = rozmowa[-1].ts if rozmowa else t.created_at
            if (ostatnia.replace(tzinfo=None) if ostatnia.tzinfo else ostatnia) > granica:
                continue
            t.status = "closed"
            t.closed_at = teraz
            session.add(TicketMessage(ticket_id=t.id, author="ai_note",
                                      body=f"Closed automatically after {TICKET_AUTOCLOSE_DAYS} days "
                                           "without a message from either side."))
            zamkniete += 1
        if zamkniete:
            session.commit()
        return {"closed": zamkniete}
    finally:
        if wlasna:
            session.close()


@app.get("/api/admin/tickets/{ticket_id}", dependencies=[Depends(auth.require_admin)])
def admin_ticket_view(ticket_id: int):
    session = SessionLocal()
    try:
        t = session.get(SupportTicket, ticket_id)
        if not t:
            raise HTTPException(404, "Ticket not found")
        tr = session.get(Trader, t.trader_id)
        # Otwarcie wątku w panelu = zespół przeczytał (trader widzi „Seen").
        ost = _ost_wiadomosc_id(session, t.id)
        if ost and (t.admin_seen_id or 0) < ost:
            t.admin_seen_id = ost
            session.commit()
        d = _ticket_dict(session, t, with_thread=True)
        d["trader_email"] = tr.email if tr else None
        d["trader_seen_id"] = t.trader_seen_id or 0
        pisze = _czat_pisanie(session, [t.id], _klucz_pisze_tr).get(t.id)
        d["trader_typing"] = bool(pisze and time.time() - pisze < PISZE_S and t.status != "closed")
        return d
    finally:
        session.close()


@app.post("/api/admin/tickets/{ticket_id}/reply", dependencies=[Depends(auth.require_admin)])
def admin_ticket_reply(ticket_id: int, payload: AdminTicketReplyIn):
    session = SessionLocal()
    try:
        _zespol_widziany(session)
        t = session.get(SupportTicket, ticket_id)
        if not t:
            raise HTTPException(404, "Ticket not found")
        tr = session.get(Trader, t.trader_id)
        if payload.message.strip():
            session.add(TicketMessage(ticket_id=t.id, author="admin", body=payload.message.strip()[:20000]))
        t.status = "closed" if payload.close else "answered"
        t.closed_at = datetime.now(timezone.utc).replace(tzinfo=None) if payload.close else None
        session.flush()
        t.admin_seen_id = _ost_wiadomosc_id(session, t.id)
        session.commit()
        if payload.message.strip() and tr and _notify_dict(tr)["support"]:
            # Mail + push na telefon (klik otwiera tę rozmowę w dymku). Do dzwonka
            # nie trafia — w portalu odpowiedź pokazuje plakietka na dymku czatu.
            notify.send("ticket_reply", tr.email, {"name": tr.full_name or tr.email,
                        "subject": t.subject, "ticket_ref": t.ref, "chat_id": t.id})
        return _ticket_dict(session, t, with_thread=True)
    finally:
        session.close()


class AdminChatSeenIn(BaseModel):
    seen: bool = True


@app.post("/api/admin/support/chats/{ticket_id}/seen", dependencies=[Depends(auth.require_admin)])
def admin_chat_seen(ticket_id: int, payload: AdminChatSeenIn):
    """Swipe w dymku: oznacz rozmowę jako przeczytaną albo z powrotem jako
    nieprzeczytaną (jak „Mark as unread" w komunikatorach). Nieprzeczytana =
    zespół „nie widział" ostatniej wiadomości tradera; status rozmowy się nie zmienia."""
    session = SessionLocal()
    try:
        t = session.get(SupportTicket, ticket_id)
        if not t:
            raise HTTPException(404, "Ticket not found")
        if payload.seen:
            t.admin_seen_id = _ost_wiadomosc_id(session, t.id)
        else:
            ost_tr = session.query(func.max(TicketMessage.id)).filter(
                TicketMessage.ticket_id == t.id, TicketMessage.author == "trader").scalar() or 0
            t.admin_seen_id = max(ost_tr - 1, 0)
        session.commit()
        return {"ok": True, "unread": not payload.seen}
    finally:
        session.close()


@app.delete("/api/admin/tickets/{ticket_id}", dependencies=[Depends(auth.require_admin)])
def admin_ticket_delete(ticket_id: int):
    """Kasuje zgłoszenie razem z całą rozmową. Nieodwracalne.

    Zamknięcie ticketu zostawiało go w „History" na zawsze — a trafiają tam też
    wpisy testowe i spam, których nie ma po co trzymać. Zamknięty i skasowany to
    dwie różne decyzje: pierwsza kończy sprawę, druga usuwa ślad.

    Wiadomości lecą PRZED zgłoszeniem, bo `ticket_messages.ticket_id` wskazuje na
    `support_tickets.id` i Postgres tego pilnuje (SQLite lokalnie też — patrz
    `db.py`). Odwrotna kolejność to 500 wyłącznie na produkcji. Ta sama sekwencja
    co w `admin_delete_trader`.
    """
    session = SessionLocal()
    try:
        t = session.get(SupportTicket, ticket_id)
        if not t:
            raise HTTPException(404, "Ticket not found")
        ile = (session.query(TicketMessage)
               .filter(TicketMessage.ticket_id == ticket_id)
               .delete(synchronize_session=False))
        session.delete(t)
        session.commit()
        return {"deleted": ticket_id, "messages_removed": ile}
    finally:
        session.close()


# --- Settings ---------------------------------------------------------------
class MePatch(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    notify_updates: bool | None = None
    notify_trading: bool | None = None
    notify_payouts: bool | None = None
    notify_marketing: bool | None = None
    # Odpowiedzi zespołu w czacie pomocy (mail + push). Zapis w ui_prefs.notify_support.
    notify_support: bool | None = None
    # Preferencje UI (np. sortowanie tabel) — mały JSON, nadpisywany w całości.
    ui_prefs: dict | None = None


@app.patch("/api/me")
def me_patch(payload: MePatch, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if payload.full_name is not None:
            try:
                tr.full_name = fields.person_name(payload.full_name, "Full name")
            except ValueError as e:
                raise HTTPException(400, str(e))
        for field in ("notify_updates", "notify_trading", "notify_payouts", "notify_marketing"):
            v = getattr(payload, field)
            if v is not None:
                setattr(tr, field, bool(v))
        if payload.ui_prefs is not None:
            blob = json.dumps(payload.ui_prefs, separators=(",", ":"))
            if len(blob) > 2000:
                raise HTTPException(400, "UI preferences too large")
            tr.ui_prefs = blob
        if payload.notify_support is not None:
            # Po ui_prefs: blob z panelu nie zgubi świeżo zmienionego przełącznika.
            prefs = _ui_prefs_dict(tr)
            if payload.notify_support:
                prefs.pop("notify_support", None)
            else:
                prefs["notify_support"] = False
            tr.ui_prefs = json.dumps(prefs, separators=(",", ":"))
        session.commit()
        return {"ok": True, "full_name": tr.full_name, "ui_prefs": _ui_prefs_dict(tr),
                "notify": _notify_dict(tr)}
    finally:
        session.close()


class PasswordIn(BaseModel):
    current_password: str = ""
    new_password: str


def _haslo_ustawione(tr: Trader) -> bool:
    """Czy klient zna swoje hasło do portalu.

    Konto założone przez „Continue with Google" dostaje losowe hasło, którego
    nikt nie zna. Kolumna `password_set` mówi to wprost od chwili jej dodania;
    dla starszych kont (NULL) przyjmujemy: jest Google = hasła nie zna.
    """
    if tr.password_set is not None:
        return bool(tr.password_set)
    return not tr.google_sub


@app.post("/api/me/password")
def me_password(payload: PasswordIn, trader: Trader = Depends(auth.current_trader)):
    if len(payload.new_password) < 8:
        raise HTTPException(400, "The new password must be at least 8 characters")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        # Konto z Google nie ma hasła, które klient mógłby podać — pierwsze
        # ustawienie idzie bez „obecnego". Sesja i tak jest uwierzytelniona.
        ustawia_pierwsze = not _haslo_ustawione(tr)
        if not ustawia_pierwsze and not auth.verify_password(payload.current_password, tr.password_hash):
            raise HTTPException(400, "Your current password is wrong")
        tr.password_hash = auth.hash_password(payload.new_password)
        tr.password_set = True
        session.commit()
        telemetry.track("password_set" if ustawia_pierwsze else "password_changed", tr.id)
        # Zmiana hasla uniewaznia wszystkie starsze sesje (odcisk hasla w
        # tokenie) — swiezy token pozwala TEJ sesji dzialac dalej bez wylogowania.
        # Sesja admina dotarła tu z mfa (auth.current_trader odbija inne), więc nowa też je ma.
        return {"ok": True, "token": auth.make_token(tr.id, tr.password_hash, mfa=tr.is_admin)}
    finally:
        session.close()


class EmailChangeIn(BaseModel):
    new_email: str
    password: str = ""


class EmailCodeIn(BaseModel):
    code: str


#: Ile ważny jest kod zmiany e-maila i ile prób wpisania dopuszczamy.
EMAIL_CHANGE_MIN = 30
EMAIL_CHANGE_PROBY = 5


def _skrot_kodu(trader_id: int, kod: str) -> str:
    """HMAC kodu — w bazie nie leży nic, co dałoby się wpisać w portalu."""
    import hmac
    return hmac.new(settings.secret_key.encode(), f"{trader_id}:{kod}".encode(),
                    hashlib.sha256).hexdigest()


def _email_zajety(session, email: str, poza_id: int) -> bool:
    return session.query(Trader.id).filter(func.lower(Trader.email) == email,
                                           Trader.id != poza_id).first() is not None


@app.post("/api/me/email/start")
def me_email_start(payload: EmailChangeIn, request: Request,
                   trader: Trader = Depends(auth.current_trader)):
    """Krok 1 zmiany adresu: kod na OBECNY e-mail.

    Kod idzie na stary adres, bo to on dowodzi, że zmianę robi właściciel
    konta — a nie ktoś z przejętą sesją albo telefonem zostawionym na biurku.
    Do tego obecne hasło; konto z Google musi je najpierw ustawić."""
    if getattr(request.state, "impersonated", False):
        raise HTTPException(403, "E-mail can't be changed while viewing the portal as a client")
    _rate_limit(request, "email_change", 5)
    try:
        nowy = fields.email(payload.new_email)
    except ValueError as e:
        raise HTTPException(400, str(e))
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if nowy == (tr.email or "").lower():
            raise HTTPException(400, "That's already your e-mail address")
        # Konto z Google najpierw ustawia hasło w PTF. Po zmianie adresu logowanie
        # przez Google może już nie pasować do nowego maila, a bez hasła klient
        # zostałby bez żadnej drogi do konta z nowego adresu.
        if not _haslo_ustawione(tr):
            raise HTTPException(400, "Set a password first (Settings → Set a Password), "
                                     "then you can change your e-mail")
        if not auth.verify_password(payload.password, tr.password_hash):
            raise HTTPException(400, "Your password is wrong")
        if _email_zajety(session, nowy, tr.id):
            raise HTTPException(400, "This e-mail is already used by another account")
        kod = f"{secrets.randbelow(1_000_000):06d}"
        tr.pending_email = nowy
        tr.email_change_hash = _skrot_kodu(tr.id, kod)
        tr.email_change_expires = datetime.now(timezone.utc) + timedelta(minutes=EMAIL_CHANGE_MIN)
        tr.email_change_attempts = 0
        session.commit()
        notify.send("email_change_code", tr.email,
                    {"name": tr.full_name or tr.email, "code": kod, "new_email": nowy,
                     "minutes": EMAIL_CHANGE_MIN})
        telemetry.track("email_change_requested", tr.id)
        return {"ok": True, "sent_to": tr.email, "new_email": nowy, "minutes": EMAIL_CHANGE_MIN}
    finally:
        session.close()


@app.post("/api/me/email/confirm")
def me_email_confirm(payload: EmailCodeIn, request: Request,
                     trader: Trader = Depends(auth.current_trader)):
    """Krok 2: kod ze starej skrzynki → adres zmieniony, oba adresy powiadomione."""
    if getattr(request.state, "impersonated", False):
        raise HTTPException(403, "E-mail can't be changed while viewing the portal as a client")
    _rate_limit(request, "email_change_code", 10)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        wygasa = _utc(tr.email_change_expires) if tr.email_change_expires else None
        if not tr.pending_email or not tr.email_change_hash or not wygasa \
                or wygasa < datetime.now(timezone.utc):
            raise HTTPException(400, "This code has expired. Start the e-mail change again")
        proby = int(tr.email_change_attempts or 0) + 1
        kod = "".join(ch for ch in (payload.code or "") if ch.isdigit())
        if not secrets.compare_digest(_skrot_kodu(tr.id, kod), tr.email_change_hash):
            tr.email_change_attempts = proby
            if proby >= EMAIL_CHANGE_PROBY:
                tr.pending_email = tr.email_change_hash = tr.email_change_expires = None
                session.commit()
                raise HTTPException(400, "Too many wrong codes. Start the e-mail change again")
            session.commit()
            raise HTTPException(400, f"Wrong code. {EMAIL_CHANGE_PROBY - proby} attempt(s) left")
        nowy = tr.pending_email
        if _email_zajety(session, nowy, tr.id):
            tr.pending_email = tr.email_change_hash = tr.email_change_expires = None
            session.commit()
            raise HTTPException(400, "This e-mail is already used by another account")
        stary = tr.email
        tr.email = nowy
        tr.pending_email = tr.email_change_hash = tr.email_change_expires = None
        tr.email_change_attempts = None
        try:
            session.commit()
        except IntegrityError:            # ktoś w tej sekundzie założył konto na ten adres
            session.rollback()
            raise HTTPException(400, "This e-mail is already used by another account")
        imie = tr.full_name or nowy
        # Stary adres dowiaduje się ZAWSZE — jeśli to nie właściciel zmienił
        # adres, to jedyny moment, w którym może zareagować.
        notify.send("email_changed_old", stary, {"name": imie, "new_email": nowy})
        notify.send("email_changed_new", nowy, {"name": imie, "old_email": stary})
        telemetry.track("email_changed", tr.id)
        return {"ok": True, "email": nowy}
    finally:
        session.close()


class DeleteIn(BaseModel):
    # Kod z e-maila (`/api/me/delete/code`) albo — dla kont z hasłem — samo hasło.
    code: str | None = Field(default=None, max_length=12)
    password: str | None = None


#: Kod usunięcia konta żyje jedno okno i jeszcze poprzednie: 10–20 minut.
DELETE_CODE_WINDOW_S = 600


def _kod_usuniecia(tr: Trader, okno: int) -> str:
    """Sześć cyfr bez zapisu w bazie: HMAC z sekretu aplikacji, id, e-maila i okna
    czasu. Zmiana e-maila albo usunięcie konta unieważnia kod same z siebie."""
    import hmac
    wiad = f"delete:{tr.id}:{tr.email}:{okno}".encode()
    skrot = hmac.new(settings.secret_key.encode(), wiad, hashlib.sha256).digest()
    return f"{int.from_bytes(skrot[:4], 'big') % 1_000_000:06d}"


def _kod_usuniecia_ok(tr: Trader, kod: str | None) -> bool:
    import hmac
    kod = (kod or "").strip().replace(" ", "")
    if len(kod) != 6 or not kod.isdigit():
        return False
    okno = int(time.time() // DELETE_CODE_WINDOW_S)
    return any(hmac.compare_digest(_kod_usuniecia(tr, o), kod) for o in (okno, okno - 1))


@app.post("/api/me/delete/code")
def me_delete_code(request: Request, trader: Trader = Depends(auth.current_trader)):
    """Krok 1 usuwania konta: kod na e-mail klienta. Hasło nie wchodzi w grę, bo konto
    z „Continue with Google" żadnego nie zna — e-mail ma każdy."""
    _rate_limit(request, "delete_code", 3, 600)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        if tr.is_admin:
            raise HTTPException(400, "An administrator account cannot be deleted from the portal")
        okno = int(time.time() // DELETE_CODE_WINDOW_S)
        notify.send("account_delete_code", tr.email,
                    {"name": tr.first_name or tr.full_name or "there", "code": _kod_usuniecia(tr, okno),
                     "minutes": DELETE_CODE_WINDOW_S // 60})
        telemetry.track("delete_code_sent", tr.id)
        return {"sent": True, "email": _maskuj_email(tr.email)}
    finally:
        session.close()


def _maskuj_email(adres: str) -> str:
    nazwa, _, domena = (adres or "").partition("@")
    return f"{nazwa[:2]}{'•' * max(2, len(nazwa) - 2)}@{domena}" if domena else adres


@app.post("/api/me/delete")
def me_delete(payload: DeleteIn, request: Request, trader: Trader = Depends(auth.current_trader)):
    """Danger zone: anonimizacja konta klienta. Konta tradingowe i zamówienia
    zostają w bazie (księgowość/AML), ale profil traci dane osobowe i dostęp.
    Potwierdzenie: kod z e-maila (każde konto) albo hasło (konto, które je zna)."""
    _rate_limit(request, "delete", 6, DELETE_CODE_WINDOW_S)
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        haslem = bool(payload.password) and _haslo_ustawione(tr) \
            and auth.verify_password(payload.password, tr.password_hash)
        if not haslem and not _kod_usuniecia_ok(tr, payload.code):
            raise HTTPException(400, "Wrong or expired code" if payload.code or not payload.password else "Wrong password")
        if tr.is_admin:
            raise HTTPException(400, "An administrator account cannot be deleted from the portal")
        tr.email = f"deleted-{tr.id}@removed.invalid"
        tr.full_name = "Deleted User"
        tr.first_name = tr.last_name = tr.phone = None
        tr.kyc_fullname = tr.kyc_country = tr.kyc_doc_ref = None
        tr.kyc_dob = tr.kyc_address = tr.kyc_id_type = tr.kyc_id_number = None
        tr.kyc_doc_front = tr.kyc_doc_back = tr.kyc_doc_residence = None
        tr.kyc_status = "none"
        # The identity scans themselves live in `kyc_files`, not on the profile:
        # clearing the fields above left the documents in the database.
        session.query(KycFile).filter(KycFile.trader_id == tr.id).delete(synchronize_session=False)
        # Everything else that still pointed at the person: reward wallet, Google
        # account link, Telegram handle, countries from IP, push subscriptions.
        tr.payout_network = tr.payout_address = tr.payout_wallet_at = None
        tr.payout_wallet_new = tr.payout_wallet_code = tr.payout_wallet_code_exp = None
        tr.google_sub = tr.telegram_username = None
        tr.signup_country = tr.last_login_country = tr.phone_country = None
        tr.pending_email = None
        session.query(PushSubscription).filter(
            PushSubscription.trader_id == tr.id).delete(synchronize_session=False)
        tr.password_hash = auth.hash_password(secrets.token_hex(24))
        tr.notify_updates = tr.notify_trading = tr.notify_payouts = tr.notify_marketing = False
        session.commit()
        return {"deleted": True}
    finally:
        session.close()


# --- Engagement: dzienny check-in + mystery reveal ---------------------------
# Bonusy za kamienie milowe serii (nieregularne odstepy sa celowe).
_CHECKIN_BONUS = {3: 25, 7: 50, 12: 75, 18: 100, 25: 150, 40: 250, 60: 400}


@app.post("/api/me/checkin")
def me_checkin(trader: Trader = Depends(auth.current_trader)):
    """Seria liczona po datach UTC; nagrody nadaje serwer, nie klient."""
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    day_before = (now - timedelta(days=2)).strftime("%Y-%m-%d")
    session = SessionLocal()
    try:
        # FOR UPDATE: dwa rownolegle requesty nie moga podbic serii/bonusu podwojnie
        # (SQLite ignoruje lock, ale i tak serializuje zapisy).
        tr = session.query(Trader).filter(Trader.id == trader.id).with_for_update().one()
        if tr.checkin_last == today:
            return {"streak": tr.checkin_streak or 0, "already": True, "reward": None,
                    "freeze_used": False, "freezes": tr.streak_freezes or 0}
        freeze_used = False
        if tr.checkin_last == yesterday:
            tr.checkin_streak = (tr.checkin_streak or 0) + 1
        elif tr.checkin_last == day_before and (tr.streak_freezes or 0) > 0:
            # 1 dzien przerwy uratowany freezem — seria idzie dalej
            tr.streak_freezes = (tr.streak_freezes or 0) - 1
            tr.checkin_streak = (tr.checkin_streak or 0) + 1
            freeze_used = True
        else:
            tr.checkin_streak = 1
        tr.checkin_last = today
        reward = None
        bonus = _CHECKIN_BONUS.get(tr.checkin_streak)
        if bonus:
            tr.bonus_points = (tr.bonus_points or 0) + bonus
            reward = {"type": "points", "amount": bonus}
        session.commit()
        telemetry.track("checkin", trader.id, streak=tr.checkin_streak)
        return {"streak": tr.checkin_streak, "already": False, "reward": reward,
                "freeze_used": freeze_used, "freezes": tr.streak_freezes or 0}
    finally:
        session.close()


@app.post("/api/me/daily-reveal")
def me_daily_reveal(trader: Trader = Depends(auth.current_trader)):
    """Raz dziennie losowa karta; wynik trzymany w bazie, wiec refresh nie przelosowuje.

    Kupony LUCKY sa osobiste: waznosc pilnowana po `expires_at` w payloadzie
    (billing sprawdza go przy checkoucie), wiec kod wyciekniety na Discorda
    nie dziala u nikogo, kto go nie wylosowal."""
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    session = SessionLocal()
    try:
        tr = session.query(Trader).filter(Trader.id == trader.id).with_for_update().one()
        if tr.reveal_last == today and tr.reveal_payload:
            return {**json.loads(tr.reveal_payload), "already": True}
        los = random.random()
        if los < 0.62:
            wynik = {"type": "tip", "index": random.randint(0, 23)}
        elif los < 0.82:
            wynik = {"type": "points", "amount": random.randint(5, 25)}
            tr.bonus_points = (tr.bonus_points or 0) + wynik["amount"]
        elif los < 0.90:
            if (tr.streak_freezes or 0) >= 3:
                # zapas pelny — freeze zamienia sie w punkty, zeby nagroda nie byla pusta
                wynik = {"type": "points", "amount": random.randint(5, 25)}
                tr.bonus_points = (tr.bonus_points or 0) + wynik["amount"]
            else:
                wynik = {"type": "freeze"}
                tr.streak_freezes = (tr.streak_freezes or 0) + 1
        elif los < 0.98:
            wynik = {"type": "coupon", "code": "LUCKY10", "pct": 10,
                     "expires_at": (now + timedelta(hours=48)).isoformat()}
        else:
            wynik = {"type": "coupon", "code": "LUCKY15", "pct": 15,
                     "expires_at": (now + timedelta(hours=48)).isoformat()}
        tr.reveal_last = today
        tr.reveal_payload = json.dumps(wynik)
        session.commit()
        telemetry.track("reveal", trader.id, kind=wynik.get("type"))
        return {**wynik, "already": False}
    finally:
        session.close()


# --- Program lojalnościowy: punkty -> własny kod rabatowy --------------------
class RedeemIn(BaseModel):
    reward: str      # klucz nagrody z loyalty.REWARDS


def _loyalty_payload(session, trader: Trader) -> dict:
    stan = loyalty.balance(session, trader)
    kody = (session.query(RewardCode)
            .filter(RewardCode.trader_id == trader.id)
            .order_by(RewardCode.id.desc()).limit(30).all())
    return {
        **stan,
        "tiers": [{"name": n, "min": p} for n, p in loyalty.TIERS],
        "rewards": [{**r, "affordable": stan["points_available"] >= r["cost"]}
                    for r in loyalty.REWARDS],
        "code_ttl_days": loyalty.CODE_TTL_DAYS,
        "codes": [loyalty.code_dict(k) for k in kody],
    }


@app.get("/api/me/loyalty")
def me_loyalty(trader: Trader = Depends(auth.current_trader)):
    """Stan programu: punkty, status, sklepik nagród i wydane kody.

    Punkty liczy SERWER. Wcześniej sumowała je przeglądarka z listy zamówień —
    do wyświetlenia to wystarczało, ale przy wymianie oznaczałoby, że trader
    sam sobie ustala, na co go stać.
    """
    session = SessionLocal()
    try:
        return _loyalty_payload(session, session.get(Trader, trader.id))
    finally:
        session.close()


@app.post("/api/me/loyalty/redeem")
def me_loyalty_redeem(payload: RedeemIn, trader: Trader = Depends(auth.current_trader)):
    """Wymienia punkty na własny kod jednorazowy i od razu je odejmuje."""
    session = SessionLocal()
    try:
        # FOR UPDATE jak przy check-inie: dwa równoległe kliknięcia nie mogą
        # kupić dwóch kodów za te same punkty.
        tr = session.query(Trader).filter(Trader.id == trader.id).with_for_update().one()
        try:
            kod = loyalty.redeem(session, tr, payload.reward)
        except ValueError:
            raise HTTPException(404, "Unknown reward")
        except LookupError as brakuje:
            raise HTTPException(400, f"You need {brakuje} more points for this reward")
        session.commit()
        telemetry.track("loyalty_redeem", trader.id, reward=payload.reward, pct=kod.pct)
        return {"code": loyalty.code_dict(kod), **_loyalty_payload(session, tr)}
    finally:
        session.close()


# --- Free Trade Case: jedna skrzynka na tradera (logika w app/trade_case.py) ---
class CaseOpenIn(BaseModel):
    card: int = Field(default=0, ge=0, le=trade_case.KARTY - 1)   # kosmetyka: wynik losuje serwer


_CASE_ODMOWY = {
    "disabled": (409, "The Trade Case is not available right now"),
    "empty": (409, "The Trade Case is not available right now"),
    "admin": (403, "Administrator accounts cannot open the Trade Case"),
    "verify_email": (403, "Confirm your e-mail first, then open your case"),
    "review": (403, "Your Trade Case is being prepared. It will unlock soon"),
}


@app.get("/api/me/case")
def me_case(trader: Trader = Depends(auth.current_trader)):
    """Stan skrzynki: czy można ją otworzyć, wynik (jeśli już otwarta) i szanse."""
    session = SessionLocal()
    try:
        return trade_case.stan(session, session.get(Trader, trader.id))
    finally:
        session.close()


@app.post("/api/me/case/open")
def me_case_open(payload: CaseOpenIn, request: Request, trader: Trader = Depends(auth.current_trader)):
    """Otwiera skrzynkę raz na tradera. Drugie wywołanie oddaje ten sam wynik
    z `already: true` — odświeżenie strony nie losuje od nowa."""
    # Podgląd admina „oczami klienta" nie może spalić klientowi jedynej skrzynki.
    if getattr(request.state, "impersonated", False):
        raise HTTPException(403, "The case can't be opened while viewing the portal as a client")
    session = SessionLocal()
    try:
        try:
            return trade_case.otworz(session, trader.id, payload.card)
        except trade_case.Niedostepna as e:
            kod, tekst = _CASE_ODMOWY.get(e.args[0], (409, "The Trade Case is not available"))
            raise HTTPException(kod, tekst)
    finally:
        session.close()


class TradeCaseIn(BaseModel):
    on: bool = True
    prizes: list[dict] = Field(default_factory=list)   # treść waliduje trade_case.waliduj


def _trade_case_admin(session) -> dict:
    cfg = trade_case.konfig(odswiez=True)
    produkty = (session.query(Product).filter(Product.active == True)              # noqa: E712
                .order_by(Product.steps.desc(), Product.account_size).all())
    return {"config": cfg, "odds": trade_case.szanse(trade_case.pula(session, cfg)),
            "code_days": trade_case.KOD_DNI, "max_prizes": trade_case.MAX_NAGROD,
            "products": [{"key": p.key, "label": p.label, "price_usd": p.price_usd} for p in produkty],
            "stats": trade_case.statystyki(session, cfg)}


@app.get("/api/admin/trade-case", dependencies=[Depends(auth.require_admin)])
def admin_trade_case():
    session = SessionLocal()
    try:
        return _trade_case_admin(session)
    finally:
        session.close()


@app.post("/api/admin/trade-case", dependencies=[Depends(auth.require_admin)])
def admin_trade_case_save(payload: TradeCaseIn):
    """Zapis puli: wagi > 0, rabat 1–90%, plan konta istnieje i jest w sprzedaży."""
    session = SessionLocal()
    try:
        try:
            cfg = trade_case.waliduj(session, payload.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e))
        trade_case.zapisz(session, cfg)
        return _trade_case_admin(session)
    finally:
        session.close()


# --- Web push (PWA) ---------------------------------------------------------
class PushSubscribeIn(BaseModel):
    endpoint: str
    keys: dict   # {p256dh, auth} — dokładnie to, co oddaje pushManager.subscribe()


class PushUnsubscribeIn(BaseModel):
    endpoint: str


@app.get("/api/push/public-key")
def push_public_key():
    """Klucz publiczny VAPID dla przeglądarki (applicationServerKey)."""
    return {"enabled": push.is_enabled(),
            "key": settings.vapid_public_key or None}


def _push_endpoint_ok(endpoint: str) -> bool:
    """Serwer POST-uje na ten adres przy każdym pushu — nie może to być
    localhost ani sieć wewnętrzna (blind SSRF). Celowo BEZ listy dozwolonych
    hostów: usługa push przeglądarki może się zmienić, a wtedy klient po cichu
    przestałby dostawać powiadomienia."""
    import ipaddress
    from urllib.parse import urlsplit
    try:
        u = urlsplit(endpoint.strip())
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or "." not in host:
        return False
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True          # nazwa domenowa — ok
    return ip.is_global


@app.post("/api/me/push/subscribe")
def push_subscribe(payload: PushSubscribeIn, trader: Trader = Depends(auth.current_trader)):
    if not push.is_enabled():
        raise HTTPException(503, "Push notifications are not configured")
    p256dh = (payload.keys or {}).get("p256dh")
    auth_key = (payload.keys or {}).get("auth")
    if not payload.endpoint or not p256dh or not auth_key:
        raise HTTPException(400, "Invalid push subscription")
    if not _push_endpoint_ok(payload.endpoint):
        raise HTTPException(400, "Invalid push subscription")
    session = SessionLocal()
    try:
        sub = (session.query(PushSubscription)
               .filter(PushSubscription.endpoint == payload.endpoint).first())
        if sub:
            # ten sam endpoint może wrócić po re-instalacji PWA / zmianie konta
            sub.trader_id, sub.p256dh, sub.auth = trader.id, p256dh, auth_key
        else:
            session.add(PushSubscription(trader_id=trader.id, endpoint=payload.endpoint,
                                         p256dh=p256dh, auth=auth_key))
        session.commit()
        telemetry.track("push_subscribed", trader.id)
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/me/push/unsubscribe")
def push_unsubscribe(payload: PushUnsubscribeIn, trader: Trader = Depends(auth.current_trader)):
    session = SessionLocal()
    try:
        (session.query(PushSubscription)
         .filter(PushSubscription.endpoint == payload.endpoint,
                 PushSubscription.trader_id == trader.id)
         .delete(synchronize_session=False))
        session.commit()
        return {"ok": True}
    finally:
        session.close()


@app.get("/api/me/telegram-link")
def telegram_link_status(trader: Trader = Depends(auth.current_trader)):
    """Stan parowania — panel odpytuje to po wydaniu kodu, żeby pokazać
    „Connected" w chwili, gdy `/start` dojdzie, bez przeładowania strony."""
    if not trader.is_admin:
        raise HTTPException(404, "Not Found")
    return {"linked": bool(trader.telegram_user_id),
            "username": trader.telegram_username}


@app.post("/api/me/telegram-link")
def telegram_link_code(trader: Trader = Depends(auth.current_trader)):
    """Kod parowania konta admina z Telegramem (Settings → Notifications).

    Wyłącznie dla adminów — parowanie służy podpisywaniu akcji na kanale LEADS
    mailem konta. 404 (nie 403) dla zwykłego tradera z tego samego powodu,
    dla którego /admin oddaje 404: endpoint dla nich nie istnieje.
    Nowy kod unieważnia poprzedni; sparowanie kodu nie kasuje."""
    if not trader.is_admin:
        raise HTTPException(404, "Not Found")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        kod = secrets.token_hex(5).upper()   # 10 znaków: kod żyje do użycia, a /start nie ma limitu prób
        tr.telegram_link_code = kod
        session.commit()
        # Nazwa bota robi z instrukcji klikalny link t.me/<bot> — bez niej
        # „napisz do bota działu" wymaga wiedzy, który to bot.
        return {"code": kod, "linked": bool(tr.telegram_user_id),
                "bot": telegram.bot_username(token=tgpanel.token_dm() or None)}
    finally:
        session.close()


@app.post("/api/me/telegram-link/test")
def telegram_link_test(trader: Trader = Depends(auth.current_trader)):
    """Testowy DM na sparowane konto — dowód, że połączenie bot→admin działa
    (a nie tylko, że kod został skonsumowany)."""
    if not trader.is_admin:
        raise HTTPException(404, "Not Found")
    if not trader.telegram_user_id:
        raise HTTPException(400, "Telegram is not linked yet")
    # W prywatnym czacie chat_id == id użytkownika, więc uid wystarcza.
    ok, powod = telegram.send_dm(
        trader.telegram_user_id,
        f"Test from the panel — this connection works. "
        f"On the LEADS channel you show as {trader.telegram_username or trader.email}.")
    if not ok:
        # „chat not found" nie znaczy, że parowanie jest zepsute — znaczy, że to
        # konto Telegram nigdy nie odezwało się do BIEŻĄCEGO bota (np. token
        # panelu zmieniono po sparowaniu). Surowy komunikat Telegrama nie mówi,
        # co z tym zrobić, więc zamieniamy go na instrukcję.
        if "chat not found" in (powod or "").lower():
            bot = telegram.bot_username(token=tgpanel.token_dm() or None)
            raise HTTPException(502, (
                f"Open {('@' + bot) if bot else 'the panel bot'} in Telegram and press "
                "Start, then send the test again — this account has never written to "
                "that bot, so it has no chat to receive the message."))
        raise HTTPException(502, f"Telegram refused: {powod or 'unknown'}")
    return {"ok": True}


# --- Telemetria -------------------------------------------------------------
class TelemetryIn(BaseModel):
    name: str
    props: dict | None = None


# Whitelist zdarzeń klienckich: endpoint wymaga logowania, ale i tak nie
# pozwalamy klientowi wstrzykiwać dowolnych nazw do statystyk admina.
# Ruch marketingowy (strona publiczna) łapie GA4 — tu tylko produkt.
_TELEMETRY_CLIENT_EVENTS = {"view_open", "pwa_install", "js_error"}


@app.post("/api/telemetry")
def telemetry_ingest(payload: TelemetryIn, request: Request,
                     trader: Trader = Depends(auth.current_trader)):
    # view_open leci przy każdej nawigacji, więc limit jest hojny — ale bez
    # niego skrypt z ważnym tokenem zalałby telemetry_events bez ograniczeń.
    _rate_limit(request, "telemetry", 120)
    if payload.name not in _TELEMETRY_CLIENT_EVENTS:
        raise HTTPException(400, "Unknown event")
    # Podgląd z panelu (impersonacja) to nie aktywność klienta — dziennik
    # pokazywałby „wejścia do portalu", których klient nigdy nie zrobił.
    if getattr(request.state, "impersonated", False):
        return {"ok": True}
    props = {str(k)[:32]: str(v)[:80] for k, v in (payload.props or {}).items()}
    telemetry.track(payload.name, trader.id, **props)
    return {"ok": True}


@app.get("/api/admin/telemetry", dependencies=[Depends(auth.require_admin)])
def admin_telemetry():
    """Agregacja per dzień × zdarzenie z ostatnich 14 dni (UTC)."""
    session = SessionLocal()
    try:
        od = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=14)
        dzien = func.date(TelemetryEvent.created_at)
        rows = (session.query(dzien, TelemetryEvent.name,
                              func.count(TelemetryEvent.id),
                              func.count(func.distinct(TelemetryEvent.trader_id)))
                .filter(TelemetryEvent.created_at >= od)
                .group_by(dzien, TelemetryEvent.name)
                .order_by(dzien.desc(), TelemetryEvent.name).all())
        return {"items": [{"day": str(d), "name": n, "count": c, "traders": t}
                          for d, n, c, t in rows]}
    finally:
        session.close()


@app.get("/api/admin/telemetry/events", dependencies=[Depends(auth.require_admin)])
def admin_telemetry_events(name: str | None = None, day: str | None = None,
                           trader_id: int | None = None):
    """Drill-down agregatów: pojedyncze zdarzenia, filtr po nazwie/dniu/traderze."""
    session = SessionLocal()
    try:
        q = (session.query(TelemetryEvent, Trader.email)
             .outerjoin(Trader, Trader.id == TelemetryEvent.trader_id))
        if name:
            q = q.filter(TelemetryEvent.name == name)
        if day:
            # Doba jako PRZEDZIAŁ na kolumnie, nie `date(created_at) == '2026-08-04'`.
            # Tamto przechodziło na SQLite, a Postgres odbijał całe okno błędem
            # `operator does not exist: date = character varying` — psycopg wysyła
            # napis jako `text`, a takiego porównania z `date` Postgres nie zna.
            # Przy okazji przedział wchodzi na indeks, którego `date(...)` nie tyka.
            try:
                od_dnia = datetime.strptime(day, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(400, "day must be YYYY-MM-DD")
            q = q.filter(TelemetryEvent.created_at >= od_dnia,
                         TelemetryEvent.created_at < od_dnia + timedelta(days=1))
        if trader_id is not None:
            q = q.filter(TelemetryEvent.trader_id == trader_id)
        rows = q.order_by(TelemetryEvent.id.desc()).limit(300).all()
        return {"items": [{"id": e.id, "ts": e.created_at.isoformat(), "name": e.name,
                           "props": e.props, "trader_id": e.trader_id, "email": em}
                          for e, em in rows]}
    finally:
        session.close()


# --- KYC: dokumenty ---------------------------------------------------------
_KYC_KINDS = {"id_front": "kyc_doc_front", "id_back": "kyc_doc_back", "residence": "kyc_doc_residence"}
_KYC_MIME = {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}
_KYC_MAX_BYTES = 4 * 1024 * 1024   # Vercel tnie ciało żądania >4,5 MB, więc większy limit był nieosiągalny


def _kyc_zgodny_typ(mime: str, data: bytes) -> bool:
    """Czy zawartość pliku to naprawdę deklarowany typ.

    Content-type ustawia klient — bez tego do panelu dało się wgrać HTML
    podpisany jako image/png. JPEG/PNG mają stałe pierwsze bajty; PDF może
    mieć przed nagłówkiem śmieci (spec dopuszcza do 1024 B)."""
    if mime == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if mime == "image/png":
        return data[:4] == b"\x89PNG"
    if mime == "application/pdf":
        return b"%PDF-" in data[:1024]
    return False


@app.post("/api/me/kyc/docs")
async def kyc_upload_docs(trader: Trader = Depends(auth.current_trader),
                          id_front: UploadFile | None = File(default=None),
                          id_back: UploadFile | None = File(default=None),
                          residence: UploadFile | None = File(default=None)):
    files = {"id_front": id_front, "id_back": id_back, "residence": residence}
    if not any(files.values()):
        raise HTTPException(400, "No file was uploaded")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader.id)
        # Ta sama bramka co na formularzu. Bez niej dokumenty tożsamości dałoby się
        # wgrać z pominięciem `POST /api/me/kyc` — a to właśnie ich zbieranie
        # bramka ma ograniczyć.
        if not kyc_dostepne(session, trader.id):
            raise HTTPException(403, KYC_WYMAGA_FUNDED)
        saved = []
        for kind, up in files.items():
            if up is None:
                continue
            ext = _KYC_MIME.get(up.content_type)
            if not ext:
                raise HTTPException(
                    400, f"{kind}: allowed formats are JPG, PNG and PDF "
                         f"(got {up.content_type or 'unknown'})")
            # +1 bajt: wystarczy, żeby stwierdzić „za duży", bez czytania całości
            data = await up.read(_KYC_MAX_BYTES + 1)
            if len(data) > _KYC_MAX_BYTES:
                raise HTTPException(400, f"{kind}: the file is larger than 4 MB")
            if not _kyc_zgodny_typ(up.content_type, data):
                raise HTTPException(400, f"{kind}: the file doesn't look like a real "
                                         f"JPG, PNG or PDF. Please upload the original file")
            # Plik do bazy, nie na dysk — na Vercelu filesystem jest read-only.
            fname = f"{kind}-{secrets.token_hex(6)}{ext}"
            (session.query(KycFile)
             .filter(KycFile.trader_id == tr.id, KycFile.kind == kind)
             .delete(synchronize_session=False))
            session.add(KycFile(trader_id=tr.id, kind=kind, filename=fname,
                                mime=up.content_type, data=data))
            setattr(tr, _KYC_KINDS[kind], fname)
            saved.append(kind)
        session.commit()
        return {"uploaded": saved}
    finally:
        session.close()


@app.get("/api/admin/kyc/{trader_id}/doc/{kind}", dependencies=[Depends(auth.require_admin)])
def admin_kyc_doc(trader_id: int, kind: str):
    if kind not in _KYC_KINDS:
        raise HTTPException(404, "Unknown document type")
    session = SessionLocal()
    try:
        row = (session.query(KycFile)
               .filter(KycFile.trader_id == trader_id, KycFile.kind == kind)
               .first())
        if row:
            return Response(content=row.data, media_type=row.mime,
                            headers={"Content-Disposition": f'inline; filename="{row.filename}"',
                                     "X-Content-Type-Options": "nosniff"})
        # Stare uploady sprzed przejścia na bazę (tylko dev z zapisem na dysku)
        tr = session.get(Trader, trader_id)
        fname = getattr(tr, _KYC_KINDS[kind], None) if tr else None
        if not fname:
            raise HTTPException(404, "No document uploaded")
        path = UPLOADS / "kyc" / str(trader_id) / fname
        if not path.exists():
            raise HTTPException(404, "File not found")
        return FileResponse(str(path))
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  PANEL ADMINA — zatwierdzanie wypłat / KYC, zamówienia                      #
# --------------------------------------------------------------------------- #
@app.get("/api/admin/payout-requests", dependencies=[Depends(auth.require_admin)])
def admin_payout_requests():
    session = SessionLocal()
    try:
        _vusdt_sweep(session)
        # Tylko OTWARTE wnioski: jedyny konsument tej listy (licznik pendingów
        # na Overview) zamkniętych nie ogląda, a te mają swoje wiersze w widoku
        # Payouts (/api/admin/payouts). Bez filtra każde wejście na Overview
        # ciągnęło całą tabelę, która rośnie z każdym miesiącem.
        rows = (session.query(PayoutRequest).filter(PayoutRequest.status.in_(PAYOUT_OTWARTE))
                .order_by(PayoutRequest.id.desc()).all())
        # Konta i maile hurtem: dwa `session.get` na wniosek to bylo 600 round-tripow
        # przy 300 wnioskach.
        konta = _konta_po_id(session, (r.account_id for r in rows))
        maile = _maile_traderow(session, (r.trader_id for r in rows))
        nowe = _nowe_portfele(session, rows)
        out = []
        for r in rows:
            acc = konta.get(r.account_id)
            tr_email = maile.get(r.trader_id)
            try:
                details = json.loads(r.details) if r.details else {}
            except ValueError:
                details = {}
            out.append({"id": r.id, "account_login": acc.login if acc else None,
                        "trader_email": tr_email, "profit_amount": r.profit_amount,
                        "trader_share": r.trader_share, **_zwrot_wniosku(session, r, acc),
                        "method": r.method, "details": details,
                        "wallet_new": r.id in nowe,
                        "status": r.status, "reject_reason": r.reject_reason,
                        "ondemand": bool(getattr(acc, "ondemand_payout", False)) if acc else False,
                        "ts": r.ts.isoformat()})
        return out
    finally:
        session.close()


class PayoutImportIn(BaseModel):
    csv: str = ""
    commit: bool = False


@app.post("/api/admin/payouts/import", dependencies=[Depends(auth.require_admin)])
def admin_import_payouts(payload: PayoutImportIn):
    """Wgrywa historyczne wypłaty z CSV (ewidencja sprzed panelu).

    Bez `commit` zwraca sam podgląd — baza zostaje nietknięta. Wypłaty powstają
    jako rekordy wewnętrzne, BEZ publicznych certyfikatów; certyfikat wystawia
    się osobno, pod potwierdzoną wypłatę. Szczegóły: app/payout_import.py.
    """
    session = SessionLocal()
    try:
        return payout_import.uruchom(session, payload.csv, commit=payload.commit)
    finally:
        session.close()


@app.get("/api/admin/payouts", dependencies=[Depends(auth.require_admin)])
def admin_payouts_all():
    """Pełna lista wypłat do widoku Payouts: zaksięgowane wypłaty + otwarte wnioski.

    Widok pokazywał wyłącznie wnioski traderów, więc wypłaty wystawione ręcznie
    przez admina (POST /api/admin/accounts/{id}/payout) nie pojawiały się nigdzie
    poza kartą konta — lista w panelu nie zgadzała się z tym, ile realnie wyszło
    pieniędzy. Tutaj źródłem prawdy jest tabela `payouts`, a wnioski dokładamy
    tylko te, które nie stały się jeszcze wypłatą (pending/rejected); wniosek ze
    statusem `paid` ma już swój wiersz w `payouts` i dublowałby kwotę.

    `kind` rozdziela jedno od drugiego: "payout" ma certyfikat i można go wycofać,
    "request" ma przyciski Approve/Reject.

    Wiersze `…@imported.local` zostają — inaczej niż na listach ludzi. To księga
    pieniędzy: za każdym stoi wypłata, która naprawdę wyszła, a ten widok jest
    jedyną drogą do wystawienia jej certyfikatu. Ukrycie ich zabiłoby sens
    importu ewidencji.
    """
    session = SessionLocal()
    try:
        _vusdt_sweep(session)
        out = []
        rows = (session.query(Payout, Account, Trader)
                .join(Account, Payout.account_id == Account.id)
                .outerjoin(Trader, Account.trader_id == Trader.id)
                .order_by(Payout.ts.desc()).all())
        for p, acc, tr in rows:
            out.append({
                "kind": "payout", "id": p.id,
                "ts": p.ts.isoformat() if p.ts else None,
                "account_id": p.account_id,
                "account_login": acc.login if acc else None,
                "trader_email": tr.email if tr else None,
                "profit_amount": round(p.profit_amount, 2),
                "trader_share": round(p.trader_share, 2),
                "fee_refund": round(p.fee_refund or 0.0, 2),
                "total": round(p.trader_share, 2),
                "method": p.method or "bank", "details": {},
                "status": "paid" if p.paid else "pending",
                "reject_reason": None, "note": p.note, "ondemand": False,
                "cert_url": f"/payout/{p.cert_token}" if p.cert_token else None,
                "show_on_lp": bool(getattr(p, "show_on_lp", True)),
            })

        reqs = (session.query(PayoutRequest)
                .filter(PayoutRequest.status != "paid")
                .order_by(PayoutRequest.id.desc()).all())
        konta = _konta_po_id(session, (r.account_id for r in reqs))
        maile = _maile_traderow(session, (r.trader_id for r in reqs))
        nowe = _nowe_portfele(session, reqs)
        for r in reqs:
            acc = konta.get(r.account_id)
            tr_email = maile.get(r.trader_id)
            try:
                details = json.loads(r.details) if r.details else {}
            except ValueError:
                details = {}
            out.append({
                "kind": "request", "id": r.id,
                "ts": r.ts.isoformat() if r.ts else None,
                "account_id": acc.id if acc else None,
                "account_login": acc.login if acc else None,
                "trader_email": tr_email,
                "profit_amount": r.profit_amount, "trader_share": r.trader_share,
                **_zwrot_wniosku(session, r, acc),
                "method": r.method, "details": details,
                "wallet_new": r.id in nowe,
                "status": r.status, "reject_reason": r.reject_reason,
                "note": None, "cert_url": None,
                "ondemand": bool(getattr(acc, "ondemand_payout", False)) if acc else False,
            })

        # Pochodzenie (free lejek / grant / Afryka) dla checkboxa „Free" — to
        # samo `origin`, co w Clients i Activity, liczone raz dla wszystkich
        # traderów z tej listy. Wiersz bez tradera (import ewidencji) nie ma go.
        idki = {acc.trader_id for _p, acc, _tr in rows if acc and acc.trader_id} | \
               {r.trader_id for r in reqs if r.trader_id}
        traderzy = session.query(Trader).filter(Trader.id.in_(idki)).all() if idki else []
        pochodzenia = origin.mapa_pochodzenia(session, traderzy)
        po_mailu = {(t.email or "").lower(): t.id for t in traderzy}
        for w in out:
            tid = po_mailu.get((w.get("trader_email") or "").lower())
            p = pochodzenia.get(tid) if tid else None
            w["origin"] = p.json() if p else None
            w["desk"] = p.desk if p else None

        # Konto kupione po cenie regionalnej, a KYC/karta z droższego kraju → flaga.
        akc = [w["account_id"] for w in out if w.get("kind") == "request" and w.get("account_id")]
        zam = ({o.account_id: o for o in session.query(Order)
                .filter(Order.account_id.in_(akc), Order.regional.isnot(None)).all()} if akc else {})
        po_id = {t.id: t for t in traderzy}
        for w in out:
            o = zam.get(w.get("account_id")) if w.get("kind") == "request" else None
            if o is not None:
                tr = po_id.get(po_mailu.get((w.get("trader_email") or "").lower()))
                w["regional_warning"] = regional.ostrzezenie(session, o, tr.kyc_country if tr else None)

        out.sort(key=lambda r: r["ts"] or "", reverse=True)
        return out
    finally:
        session.close()


INSTANT_KREDYT_KLUCZ = "instant_fee_credit_cutoff"   # AppSetting: chwila (UTC, ISO), od której Instant nie ma kredytu


def _ustaw_granice_kredytu_instant() -> None:
    """Kredyt opłaty przy pierwszej wypłacie dotyczy już tylko 2-Step. Konta Instant
    kupione wcześniej kupowały przy obietnicy kredytu na każdym planie, więc go zachowują:
    granicą jest pierwszy start tej wersji NA PRODUKCJI (podglądy PR chodzą na tej samej
    bazie i nie mogą jej ustawić, zanim strona zacznie mówić klientom o zmianie)."""
    if os.environ.get("VERCEL_ENV") != "production":
        return
    session = SessionLocal()
    try:
        if session.get(AppSetting, INSTANT_KREDYT_KLUCZ) is None:
            session.add(AppSetting(key=INSTANT_KREDYT_KLUCZ,
                                   value=datetime.now(timezone.utc).replace(tzinfo=None).isoformat()))
            session.commit()
    except Exception as e:      # start aplikacji ważniejszy; bez granicy Instant dalej dostaje kredyt
        session.rollback()
        print(f"[start] instant fee-credit cutoff not set: {type(e).__name__}", flush=True)
    finally:
        session.close()


def _granica_kredytu_instant(session) -> datetime | None:
    w = session.get(AppSetting, INSTANT_KREDYT_KLUCZ)
    try:
        return datetime.fromisoformat(w.value).replace(tzinfo=None) if w and w.value else None
    except ValueError:
        return None


def _zwrot_oplaty(session, acc: Account) -> float:
    """Kredyt opłaty za challenge przy PIERWSZEJ wypłacie — tylko plany z ewaluacją (2-Step).
    Instant Funding (steps == 0) go nie dostaje, chyba że konto kupiono przed granicą
    `_ustaw_granice_kredytu_instant` (wtedy obowiązywał kredyt na każdym planie).
    Granty odpadają: zamówienie grantowe BOGO nosi cenę OPŁACONEGO tieru
    (dla faktury, patrz billing.grant_challenge) — zwrot z niego oddawałby
    tę samą opłatę drugi raz, bo konto kupione zwraca ją u siebie."""
    if session.query(Payout).filter(Payout.account_id == acc.id).count():
        return 0.0
    order = (session.query(Order).filter(Order.account_id == acc.id, Order.status == "paid",
                                         Order.provider != "grant")
             .order_by(Order.id).first())
    if not order:
        return 0.0
    if (acc.steps if acc.steps is not None else 2) == 0:
        granica = _granica_kredytu_instant(session)
        kupione = order.created_at.replace(tzinfo=None) if order.created_at else None
        if granica is not None and (kupione is None or kupione >= granica):
            return 0.0
    return round(order.amount_usd, 2)


def _zwrot_wniosku(session, r: PayoutRequest, acc: Account | None) -> dict:
    """Zwrot opłaty i suma do przelewu dla wiersza wniosku. Po kroku 2 zwrot
    jest zapisany na wniosku; przed nim pokazujemy, ile WEJDZIE w pierwszą
    wypłatę, żeby admin i trader od początku widzieli tę samą kwotę."""
    if r.status == "pending" or r.status == "paid":
        zwrot = float(r.fee_refund or 0.0)
    elif r.status in PAYOUT_OTWARTE and acc is not None:
        zwrot = _zwrot_oplaty(session, acc)
    else:
        zwrot = 0.0
    return {"fee_refund": round(zwrot, 2), "total": round(float(r.trader_share or 0) + zwrot, 2)}


def _rozlicz_wyplate(session, r: PayoutRequest, fee_refund: float | None = None,
                     sprawdz_pokrycie: bool = True) -> dict:
    """Księguje wniosek jako wypłacony: Payout, zdjęcie zysku z konta, zwrot opłaty,
    mail. Wspólne dla „Approve" admina i automatu vUSDT (transfer potwierdzony
    na łańcuchu). `fee_refund=None` = policz zwrot teraz; automat podaje kwotę,
    która RZECZYWIŚCIE poszła w transferze."""
    acc = session.get(Account, r.account_id)
    tr = session.get(Trader, r.trader_id)

    # Kwota wniosku jest zamrożona z chwili złożenia, a przegląd trwa do
    # 24 h — trader mógł w tym czasie zjechać zyskiem poniżej wnioskowanej
    # działki. Bez tej kontroli brakującą różnicę po cichu dopłacałaby
    # firma, bo clamp do salda startowego niżej maskuje brak pokrycia.
    # Automat jej nie robi: tokeny już wyszły, księga musi to odnotować.
    split = acc.profit_split_pct / 100.0 if acc.profit_split_pct else 1.0
    pool = getattr(acc, "payout_pool_usd", None)
    if sprawdz_pokrycie:
        available = _payout_available(acc)
        if r.trader_share > available:
            raise HTTPException(400, f"The account no longer covers this payout "
                                     f"(available share: ${available:,.2f}). Reject the "
                                     f"request and ask the trader to submit a new one.")

    # Przejęcie wniosku warunkowym UPDATE-em (ten sam wzorzec co przejęcie
    # zamówienia w provisioning) — z dwóch równoległych approve zaksięguje
    # tylko jedno, drugie dostaje 404 zamiast dublować wypłatę, mail
    # i zwrot opłaty.
    zajete = (session.query(PayoutRequest)
              .filter(PayoutRequest.id == r.id, PayoutRequest.status == "pending")
              .update({"status": "paid"}, synchronize_session=False))
    if not zajete:
        raise HTTPException(404, "The request does not exist or was already handled")

    if fee_refund is None:
        # Liczony od nowa, nie z wniosku: gdyby między krokiem 2 a przelewem
        # zaksięgowano inną wypłatę z konta, zwrot nie może pójść drugi raz.
        fee_refund = _zwrot_oplaty(session, acc)
    r.fee_refund = fee_refund

    session.add(Payout(account_id=acc.id, profit_amount=r.profit_amount,
                       trader_share=round(r.trader_share + fee_refund, 2), paid=True,
                       fee_refund=fee_refund, balance_reset=(pool is None), method=r.method))
    if pool is not None:
        # Tryb puli: anty-podwójnej-wypłacie jest dekrement puli, a saldo
        # maluje bot — reset by z nim walczył. Zwrot opłaty NIE schodzi
        # z puli, to bonus firmy jak w trybie formuły.
        acc.payout_pool_usd = max(0.0, round(float(pool) - r.trader_share, 2))
    else:
        # Trader mógł poprosić o CZĘŚĆ dostępnej działki — z salda schodzi profit
        # proporcjonalny do wypłaconej kwoty (kwota / split). Pełna kwota sprowadza
        # konto dokładnie do salda startowego, jak dotychczasowy reset.
        consumed = round(r.trader_share / split, 2)
        new_balance = max(acc.initial_balance, round(acc.balance - consumed, 2))
        acc.balance = new_balance
        acc.equity = new_balance
        acc.peak_equity = new_balance
        acc.day_start_equity = new_balance
        acc.day_start_balance = new_balance
        acc.best_day_profit = 0.0
    session.commit()
    notify.send("payout_approved", tr.email, {"name": tr.full_name or tr.email,
                "login": acc.login, "trader_share": round(r.trader_share + fee_refund, 2),
                "fee_refund": bool(fee_refund)})
    _polecenie_po_wyplacie(session, tr.email)
    return {"approved": r.id, "fee_refund": fee_refund,
            "total_paid": round(r.trader_share + fee_refund, 2)}


def _transfer_vusdt(session, req_id: int) -> VusdtTransfer | None:
    return session.query(VusdtTransfer).filter(VusdtTransfer.payout_request_id == req_id).first()


def _vusdt_rozlicz(session, t: VusdtTransfer) -> None:
    """Wniosek z transferem vUSDT rozlicza ŁAŃCUCH, nie admin: potwierdzony
    transfer = wypłacony (to samo księgowanie co Approve), nieudany = odrzucony
    z powodem dla tradera."""
    pr = session.get(PayoutRequest, t.payout_request_id)
    if not pr or pr.status != "pending":
        return
    if t.status == "confirmed":
        wyslano = round(int(t.amount_units) / 10 ** vusdt.DECIMALS, 2)
        try:
            _rozlicz_wyplate(session, pr, fee_refund=max(0.0, round(wyslano - pr.trader_share, 2)),
                             sprawdz_pokrycie=False)
        except HTTPException:      # równoległy request rozliczył go pierwszy
            session.rollback()
    elif t.status == "failed":
        n = (session.query(PayoutRequest)
             .filter(PayoutRequest.id == pr.id, PayoutRequest.status == "pending")
             .update({"status": "rejected",
                      "reject_reason": "The vUSDT transfer failed on-chain. Submit a new request."},
                     synchronize_session=False))
        session.commit()
        if n:
            print(f"[vusdt] wniosek {pr.id} odrzucony: transfer {t.id} nie przeszedł")


#: Ile otwartych transferów najwyżej odświeżamy naraz (każdy to 1–2 strzały RPC).
VUSDT_SWEEP_MAX = 10


def _vusdt_sweep(session=None) -> None:
    """Dociąga statusy z łańcucha i rozlicza wnioski — z ruchu, z listy wypłat
    i z panelu admina, więc wniosek domyka się sam także po zamknięciu modala."""
    if not vusdt.enabled():
        return
    wlasna = session is None
    session = session or SessionLocal()
    try:
        otwarte = (session.query(VusdtTransfer)
                   .join(PayoutRequest, PayoutRequest.id == VusdtTransfer.payout_request_id)
                   .filter(PayoutRequest.status == "pending")
                   .order_by(VusdtTransfer.id).limit(VUSDT_SWEEP_MAX).all())
        for t in otwarte:
            if t.status in ("queued", "sent"):
                t = vusdt.refresh(session, t)
            _vusdt_rozlicz(session, t)
    except Exception as e:  # pragma: no cover - sweep nie może wywrócić requestu
        session.rollback()
        print(f"[vusdt] sweep: {e}")
    finally:
        if wlasna:
            session.close()


@app.post("/api/admin/payout-requests/{req_id}/approve", dependencies=[Depends(auth.require_admin)])
def admin_approve_payout(req_id: int):
    session = SessionLocal()
    try:
        r = session.get(PayoutRequest, req_id)
        if not r or r.status not in PAYOUT_OTWARTE:
            raise HTTPException(404, "The request does not exist or was already handled")
        if r.status == "review":
            return _odblokuj_wyplate(session, r)
        if r.status == "unlocked":
            raise HTTPException(400, "Waiting for the trader to choose the amount and "
                                     "wallet — there is nothing to pay yet.")
        if _transfer_vusdt(session, req_id):
            raise HTTPException(400, "This payout is settled automatically from the Polygon "
                                     "transfer — there is nothing to approve.")
        return _rozlicz_wyplate(session, r)
    finally:
        session.close()


def _odblokuj_wyplate(session, r: PayoutRequest) -> dict:
    """Krok 1 → 2: admin przejrzał konto, trader może podać kwotę i portfel."""
    acc = session.get(Account, r.account_id)
    if not acc or acc.status != "funded":
        raise HTTPException(400, "The account is no longer funded — reject this request instead.")
    zajete = (session.query(PayoutRequest)
              .filter(PayoutRequest.id == r.id, PayoutRequest.status == "review")
              .update({"status": "unlocked"}, synchronize_session=False))
    if not zajete:
        raise HTTPException(404, "The request does not exist or was already handled")
    session.commit()
    tr = session.get(Trader, r.trader_id)
    if tr:
        notify.send("payout_unlocked", tr.email, {"name": tr.full_name or tr.email,
                    "login": acc.login, "amount": f"${float(r.trader_share or 0):,.0f}",
                    "token": "vUSDT" if vusdt.enabled() else "USDT",
                    "saved_wallet": bool(_zapisany_portfel(tr))})
    return {"unlocked": r.id}


class PayoutRejectIn(BaseModel):
    reason: str = ""
    # „Reject & breach account": oprócz odrzucenia wniosku zamyka konto jako
    # failed z TYM SAMYM powodem (jak przycisk Breach w karcie konta).
    breach: bool = False


@app.post("/api/admin/payout-requests/{req_id}/reject", dependencies=[Depends(auth.require_admin)])
def admin_reject_payout(req_id: int, payload: PayoutRejectIn):
    """Odrzuca wniosek z powodem, który trader zobaczy przy swoim wniosku.

    Saldo konta nie zmienia się — odrzucenie niczego nie wypłaca, a trader może
    złożyć nowy wniosek od razu (np. z poprawionymi danymi przelewu).

    Z `breach=true` konto wniosku jest dodatkowo zamykane za breach z tym samym
    powodem. Wszystkie bramki breachu (konto istnieje, nie jest już zamknięte,
    powód nie gryzie się z Copytradingiem) idą PRZED jakąkolwiek zmianą, a samo
    odrzucenie i breach wchodzą jednym commitem — nie ma stanu „odrzucone, ale
    konto dalej otwarte" po błędzie w połowie."""
    session = SessionLocal()
    try:
        r = session.get(PayoutRequest, req_id)
        if not r or r.status not in PAYOUT_OTWARTE:
            raise HTTPException(404, "The request does not exist or was already handled")
        reason = (payload.reason or "").strip()[:200] or None
        # The Terms promise the trader the reason for a refused reward, so a
        # rejection without one cannot be sent.
        if not reason:
            raise HTTPException(400, "Give the reason for the rejection — the trader sees it")
        acc = session.get(Account, r.account_id)
        if payload.breach:
            if not acc:
                raise HTTPException(404, "The account of this request no longer exists")
            if acc.status == "failed":
                raise HTTPException(400, "This account is already closed — use Reject")
            _sprawdz_powod_breachu(acc, reason)
        t = _transfer_vusdt(session, req_id)
        if t:
            # Tokeny, które już wyszły, nie wrócą przez „Reject". Transfer jeszcze
            # w kolejce anulujemy pod tym samym zamkiem co nadawca, żeby nie
            # wyszedł w chwili odrzucania.
            with vusdt.jeden_nadawca(session):
                session.refresh(t)
                if t.status != "queued":
                    raise HTTPException(400, "The vUSDT transfer has already been sent — this "
                                             "payout settles automatically from the chain.")
                t.status, t.error = "failed", "Cancelled by admin"
                session.commit()
        # Warunkowy UPDATE jak przy approve — równoległy approve i reject tego
        # samego wniosku nie mogą przejść oba (wypłata + „odrzucono" naraz).
        zajete = (session.query(PayoutRequest)
                  .filter(PayoutRequest.id == req_id, PayoutRequest.status.in_(PAYOUT_OTWARTE))
                  .update({"status": "rejected", "reject_reason": reason},
                          synchronize_session=False))
        if not zajete:
            raise HTTPException(404, "The request does not exist or was already handled")
        if payload.breach:
            _zamknij_za_breach(session, acc, reason)
        tr = session.get(Trader, r.trader_id)
        session.commit()
        zamkniete = 0
        if payload.breach:
            # Po commicie, jak w admin_breach_account: breach zostaje w bazie
            # także wtedy, gdy broker milczy. Endpoint jest synchroniczny
            # (działa w wątku), więc korutynę puszczamy przez pętlę serwera.
            zamkniete = anyio.from_thread.run(poller.odetnij_od_handlu, acc)
        if tr:
            notify.send("payout_rejected", tr.email, {
                "name": tr.full_name or tr.email, "login": acc.login if acc else "",
                "trader_share": r.trader_share,
                "reason": reason})
            if payload.breach:
                notify.send("breached", tr.email,
                            {"name": tr.full_name or tr.email,
                             "login": acc.login, "reason": reason})
        return {"rejected": req_id, "reason": reason, "breached": payload.breach,
                "positions_closed": zamkniete}
    finally:
        session.close()


class IssuePayoutIn(BaseModel):
    amount: float | None = Field(default=None, allow_inf_nan=False)  # None = pełny udział z zysku
    method: str = "bank"
    note: str | None = None
    reset_balance: bool = True        # jak przy zatwierdzeniu wniosku: zysk wypłacony
    # Czy wpis pokazuje się na pasie na landingu. Dokument, QR i weryfikacja
    # powstają NIEZALEŻNIE od tego — to decyzja o publikacji, nie o certyfikacie.
    show_on_lp: bool = True


class CertLpIn(BaseModel):
    show_on_lp: bool = True
    # Numer certyfikatu do ODTWORZENIA. Normalnie losujemy nowy, ale po pomyłkowym
    # wycofaniu trzeba wrócić DOKŁADNIE ten sam: stary numer siedzi w kodzie QR na
    # wydrukach i we wpisach, które już poszły w świat, więc nowy zostawiłby te
    # odwołania martwe.
    token: str | None = None


_TOKEN_RX = re.compile(r"^[A-Za-z0-9_-]{8,32}$")


class LpVisibilityIn(BaseModel):
    show: bool


def _payout_dict(p: Payout, acc: Account | None = None) -> dict:
    return {"id": p.id, "ts": p.ts.isoformat() if p.ts else None,
            "profit_amount": round(p.profit_amount, 2),
            "trader_share": round(p.trader_share, 2), "paid": p.paid,
            "fee_refund": round(p.fee_refund or 0.0, 2),
            "method": p.method, "note": p.note, "cert_token": p.cert_token,
            "cert_url": f"/payout/{p.cert_token}" if p.cert_token else None,
            "show_on_lp": bool(getattr(p, "show_on_lp", True)),
            "account": acc.login if acc else None}


@app.post("/api/admin/accounts/{account_id}/payout", dependencies=[Depends(auth.require_admin)])
def admin_issue_payout(request: Request, account_id: int, payload: IssuePayoutIn):
    """Wystawia wypłatę i od razu certyfikat — bez czekania na wniosek tradera.

    Idzie tą samą ścieżką księgową co zatwierdzenie wniosku: powstaje wiersz
    `Payout`, a konto wraca do salda startowego (zysk został wypłacony).
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")

        if acc.status != "funded":
            raise HTTPException(400, "A payout can only be issued on a funded account — "
                                     f"this account's status is '{acc.status}'")
        profit = round(max(0.0, acc.balance - acc.initial_balance), 2)
        pool = getattr(acc, "payout_pool_usd", None)
        share = payload.amount if payload.amount is not None else _payout_available(acc)
        share = round(float(share), 2)
        if share <= 0:
            raise HTTPException(400, "The payout amount must be greater than zero "
                                     f"(zysk na koncie: ${profit:,.2f})")

        # W trybie puli saldo maluje bot i reset by z nim walczył —
        # anty-podwójnej-wypłacie jest dekrement puli.
        reset = bool(payload.reset_balance and profit > 0 and pool is None)
        # Pierwsza wypłata z konta niesie zwrot opłaty za challenge — w tej samej
        # kwocie, jak przy wniosku tradera. Pula i saldo schodzą o samą działkę.
        zwrot = _zwrot_oplaty(session, acc)
        p = Payout(account_id=acc.id, profit_amount=profit,
                   trader_share=round(share + zwrot, 2), fee_refund=zwrot, paid=True,
                   method=payload.method, note=(payload.note or None),
                   cert_token=secrets.token_urlsafe(16)[:32],
                   show_on_lp=bool(payload.show_on_lp),
                   balance_reset=reset)
        session.add(p)
        if pool is not None:
            acc.payout_pool_usd = max(0.0, round(float(pool) - share, 2))

        # Wypłacony zysk znika z konta — inaczej ten sam zysk dałoby się wypłacić
        # w kółko, a krzywa equity kłamałaby o dostępnym kapitale.
        if reset:
            acc.balance = acc.initial_balance
            acc.equity = acc.initial_balance
            acc.peak_equity = acc.initial_balance
            acc.day_start_equity = acc.initial_balance
            acc.day_start_balance = acc.initial_balance
            acc.best_day_profit = 0.0
        session.commit()

        trader = session.get(Trader, acc.trader_id) if acc.trader_id else None
        if trader:
            notify.send("payout_approved", trader.email,
                        {"name": trader.full_name or trader.email, "login": acc.login,
                         "trader_share": round(share + zwrot, 2), "fee_refund": bool(zwrot),
                         "cert_url": f"{_public_base(request)}/payout/{p.cert_token}"})
            _polecenie_po_wyplacie(session, trader.email)
        return _payout_dict(p, acc)
    finally:
        session.close()


@app.get("/api/admin/accounts/{account_id}/payouts", dependencies=[Depends(auth.require_admin)])
def admin_account_payouts(account_id: int):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        rows = (session.query(Payout).filter(Payout.account_id == acc.id)
                .order_by(Payout.id.desc()).all())
        return {"account": acc.login, "status": acc.status,
                "profit": round(max(0.0, acc.balance - acc.initial_balance), 2),
                "split_pct": acc.profit_split_pct,
                "suggested_share": _payout_available(acc),
                # Pierwsza wypłata z konta: tyle zwrotu opłaty dojdzie do kwoty.
                "fee_refund": _zwrot_oplaty(session, acc),
                "payout_pool_usd": getattr(acc, "payout_pool_usd", None),
                "payout_days_left": poller.payout_days_left(acc),
                "min_trading_days": int(acc.min_trading_days or 0),
                "trading_days": int(acc.trading_days_count or 0),
                "payouts": [_payout_dict(p, acc) for p in rows]}
    finally:
        session.close()


class PayoutPoolIn(BaseModel):
    amount: float | None = Field(default=None, allow_inf_nan=False)


@app.post("/api/admin/accounts/{account_id}/payout-pool", dependencies=[Depends(auth.require_admin)])
def admin_set_payout_pool(account_id: int, payload: PayoutPoolIn):
    """Ustawia ręczną pulę do wypłaty (None = powrót do formuły zysk×split).

    Dozwolone też na koncie przed fundingiem — bramki `funded` na wnioskach
    i tak pilnują, a właściciel chce móc przygotować pulę przed awansem.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if payload.amount is not None and float(payload.amount) < 0:
            raise HTTPException(400, "The pool cannot be negative")
        acc.payout_pool_usd = (None if payload.amount is None
                               else round(float(payload.amount), 2))
        session.commit()
        return {"payout_pool_usd": acc.payout_pool_usd,
                "payout_available": _payout_available(acc)}
    finally:
        session.close()


@app.post("/api/admin/payouts/{payout_id}/certificate", dependencies=[Depends(auth.require_admin)])
def admin_payout_certificate(payout_id: int, payload: CertLpIn | None = None):
    """Dorabia certyfikat do wypłaty, która powstała wcześniej (np. z wniosku).

    `show_on_lp` decyduje WYŁĄCZNIE o pasie na landingu. Dokument, jego QR i
    weryfikacja pod /payout/{token} powstają zawsze — trader dostaje ten sam
    certyfikat niezależnie od tego, czy zgodził się na publikację.
    """
    session = SessionLocal()
    try:
        p = session.get(Payout, payout_id)
        if not p:
            raise HTTPException(404, "Payout not found")
        widoczny = True if payload is None else bool(payload.show_on_lp)
        zadany = (payload.token or "").strip() if payload else ""
        if zadany:
            # Odtworzenie numeru po pomyłkowym wycofaniu. Nadpisujemy nawet gdy
            # certyfikat już jest — inaczej po wystawieniu nowego nie dałoby się
            # wrócić do numeru, który klient ma na wydruku i w kodzie QR.
            if not _TOKEN_RX.match(zadany):
                raise HTTPException(400, "A certificate number is 8-32 characters: "
                                         "letters, digits, '-' and '_'")
            zajety = (session.query(Payout)
                      .filter(Payout.cert_token == zadany, Payout.id != p.id).first())
            if zajety:
                raise HTTPException(409, "That certificate number belongs to another payout")
            p.cert_token = zadany
        elif not p.cert_token:
            p.cert_token = secrets.token_urlsafe(16)[:32]
        p.show_on_lp = widoczny
        session.commit()
        # Pas na landingu ma minutowy cache — bez tego świeży certyfikat
        # pojawiłby się dopiero przy następnym odświeżeniu.
        _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return _payout_dict(p, session.get(Account, p.account_id))
    finally:
        session.close()


@app.post("/api/admin/payouts/{payout_id}/lp", dependencies=[Depends(auth.require_admin)])
def admin_payout_lp_visibility(payout_id: int, payload: LpVisibilityIn):
    """Wpuszcza wypłatę na pas na landingu albo ją z niego zdejmuje.

    Do tej pory jedynym sposobem zdjęcia wpisu ze strony było wycofanie
    certyfikatu, które zabijało też publiczny link tradera — czyli za decyzję
    „nie chcę tego na stronie" płacił dokumentem.
    """
    session = SessionLocal()
    try:
        p = session.get(Payout, payout_id)
        if not p:
            raise HTTPException(404, "Payout not found")
        if not p.cert_token and payload.show:
            raise HTTPException(400, "Issue the certificate first")
        p.show_on_lp = bool(payload.show)
        session.commit()
        _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return _payout_dict(p, session.get(Account, p.account_id))
    finally:
        session.close()


@app.delete("/api/admin/payouts/{payout_id}/certificate", dependencies=[Depends(auth.require_admin)])
def admin_payout_certificate_revoke(payout_id: int):
    """Wycofuje certyfikat wypłaty: kasuje token i zdejmuje wpis z landingu.

    Potrzebne, bo do tej pory wystawienie certyfikatu było nieodwracalne —
    a na pas potrafiły trafić dane testowe albo wypłata wystawiona pomyłkowo.
    Po wycofaniu publiczny link /payout/{token} przestaje istnieć, wpis znika z
    /api/public/certificates/recent, a sama WYPŁATA zostaje w bazie (rekord
    księgowy się nie zmienia — znika tylko dokument).
    """
    session = SessionLocal()
    try:
        p = session.get(Payout, payout_id)
        if not p:
            raise HTTPException(404, "Payout not found")
        if p.cert_token:
            p.cert_token = None
            session.commit()
            _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return _payout_dict(p, session.get(Account, p.account_id))
    finally:
        session.close()


@app.post("/api/admin/payouts/{payout_id}/undo", dependencies=[Depends(auth.require_admin)])
def admin_payout_undo(payout_id: int):
    """Cofa TESTOWĄ wypłatę vUSDT w całości: wpis wypłaty i wniosek znikają,
    a zdjęty zysk wraca na konto (w trybie puli — do puli). Tokeny na łańcuchu
    zostają, to token testowy. Zwykłe „Delete payout" zostawia saldo, więc
    test wypłaty bez tego trwale zjadałby zysk konta.

    Tylko metoda vusdt: cofanie prawdziwych wypłat to inna rozmowa (pieniądze
    już wyszły), a reset salda na żywym koncie musi zostać decyzją ręczną.
    """
    session = SessionLocal()
    try:
        p = session.get(Payout, payout_id)
        if not p:
            raise HTTPException(404, "Payout not found")
        if p.method != "vusdt":
            raise HTTPException(400, "Only vUSDT test payouts can be undone")
        acc = session.get(Account, p.account_id)
        # Wniosek, z którego powstała: rozliczony vUSDT na tym koncie, którego
        # transfer (działka + ewentualny zwrot opłaty) równa się kwocie wypłaty.
        r = None
        for kand, t in (session.query(PayoutRequest, VusdtTransfer)
                        .join(VusdtTransfer, VusdtTransfer.payout_request_id == PayoutRequest.id)
                        .filter(PayoutRequest.account_id == acc.id, PayoutRequest.status == "paid",
                                PayoutRequest.method == "vusdt")
                        .order_by(PayoutRequest.id.desc()).all()):
            if abs(int(t.amount_units) / 10 ** vusdt.DECIMALS - p.trader_share) < 0.005:
                r = kand
                break
        share = r.trader_share if r else round(p.trader_share - (p.fee_refund or 0.0), 2)
        przywrocono = 0.0
        if p.balance_reset:
            split = acc.profit_split_pct / 100.0 if acc.profit_split_pct else 1.0
            przywrocono = round(share / split, 2)
            acc.balance = round(acc.balance + przywrocono, 2)
            acc.equity = round(acc.equity + przywrocono, 2)
            acc.peak_equity = max(acc.peak_equity or 0.0, acc.balance)
            acc.day_start_equity = round((acc.day_start_equity or 0.0) + przywrocono, 2)
            acc.day_start_balance = round((acc.day_start_balance or 0.0) + przywrocono, 2)
        elif getattr(acc, "payout_pool_usd", None) is not None:
            acc.payout_pool_usd = round(float(acc.payout_pool_usd) + share, 2)
        mial_certyfikat = bool(p.cert_token)
        if r:
            session.query(VusdtTransfer).filter(VusdtTransfer.payout_request_id == r.id).delete()
            session.delete(r)
        session.delete(p)
        session.commit()
        if mial_certyfikat:
            _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return {"undone": payout_id, "request_removed": bool(r),
                "balance_restored": przywrocono, "balance": acc.balance}
    finally:
        session.close()


@app.delete("/api/admin/payouts/{payout_id}", dependencies=[Depends(auth.require_admin)])
def admin_payout_delete(payout_id: int):
    """Kasuje wiersz wypłaty z ewidencji — pomyłkowy wpis albo cofnięcie importu.

    Znika sam zapis; SALDO KONTA zostaje takie, jakie jest. Wypłata wystawiona
    z `reset_balance` zdjęła kiedyś zysk z konta i nie odkręcamy tego
    automatycznie: przy żywym koncie nadpisalibyśmy bieżący stan equity danymi
    sprzed wielu dni. Wpisy z importu mają `balance_reset=False`, więc tam nie
    ma czego przywracać.
    """
    session = SessionLocal()
    try:
        p = session.get(Payout, payout_id)
        if not p:
            raise HTTPException(404, "Payout not found")
        mial_certyfikat = bool(p.cert_token)
        session.delete(p)
        session.commit()
        if mial_certyfikat:
            _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return {"deleted": payout_id, "had_certificate": mial_certyfikat}
    finally:
        session.close()


@app.delete("/api/admin/payout-requests/{req_id}", dependencies=[Depends(auth.require_admin)])
def admin_payout_request_delete(req_id: int):
    """Kasuje wniosek o wypłatę, którego nie ma po co trzymać (spam, duplikat).

    Wniosku CZEKAJĄCEGO nie da się skasować — najpierw decyzja (approve/reject),
    żeby cicha kasacja nie zastąpiła odpowiedzi dla tradera.
    """
    session = SessionLocal()
    try:
        r = session.get(PayoutRequest, req_id)
        if not r:
            raise HTTPException(404, "Payout request not found")
        if r.status in PAYOUT_OTWARTE:
            raise HTTPException(400, "Approve or reject this request first — a trader is "
                                     "waiting for an answer, deleting it in silence is not one")
        session.delete(r)
        session.commit()
        return {"deleted": req_id}
    finally:
        session.close()


@app.get("/api/admin/traders", dependencies=[Depends(auth.require_admin)])
def admin_traders(q: str | None = None, imported: int = 0):
    """Lista klientów (do wyszukiwarki przy przyznawaniu challenge'u).

    Bez `q` zwraca wszystkich, do których da się cokolwiek wysłać — panel buduje
    z tego listę wyboru, a cichy limit ukrywałby starszych klientów i
    uniemożliwiał przyznanie im czegokolwiek.

    Pomijani są dokładnie ci, dla których ta lista i tak jest ślepą uliczką:
    zanonimizowani (`@removed.invalid`) i wiersze z ewidencji wypłat bez maila
    (`@imported.local` — adres wymyślony przez nas, mail poleciałby w próżnię).
    Ci drudzy wracają przy `?imported=1` — tym samym przełącznikiem przy
    liczniku, co na pozostałych listach panelu (zakładka Clients).
    """
    session = SessionLocal()
    try:
        query = session.query(Trader).filter(Trader.is_admin == False)  # noqa: E712
        # Konta zanonimizowane przez /api/me/delete odpadają: logowanie mają
        # zablokowane (auth.current_trader), powiadomienia wyłączone, a mail na
        # @removed.invalid się odbija. Przyznanie im czegokolwiek to ślepa uliczka.
        query = query.filter(Trader.email.notlike("%@removed.invalid"))
        if not imported:
            query = query.filter(_nie_import())
        if q:
            like = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(Trader.email).like(like) |
                                 func.lower(Trader.full_name).like(like))
        rows = query.order_by(Trader.id.desc()).all()
        counts = dict(session.query(Account.trader_id, func.count(Account.id))
                      .group_by(Account.trader_id).all())
        # Ilu traderów przyszło z czyjego polecenia — jedno GROUP BY zamiast
        # COUNT-a na wiersz (lista bez limitu, jak konta wyżej).
        poleceni = dict(session.query(Trader.referred_by, func.count(Trader.id))
                        .filter(Trader.referred_by.isnot(None))
                        .group_by(Trader.referred_by).all())
        # Z jakiego lejka przyszedł ten człowiek. Trader sam tego nie pamięta,
        # więc odpowiedź daje lead dopasowany po mailu — jedno zapytanie po
        # wszystkich, jak liczniki wyżej. Kto zapisał się z portalu sam, nie ma
        # żadnego leada i zostaje bez desku; to poprawna odpowiedź, nie brak
        # danych.
        # `desk` zostaje jak dotąd (lejek), a obok idzie `origin` — werdykt
        # z WSZYSTKICH sygnałów (grant, kraj z IP/numeru/KYC). Reguła i jej
        # powody siedzą w `origin.py`; tu tylko trzy zapytania na całą listę.
        leady = origin.leady_po_mailu(session, rows)
        pochodzenia = origin.mapa_pochodzenia(session, rows, leady=leady)
        # Suma OPŁACONYCH zamówień per klient — filtr „Bought" w Clients.
        # Granty ($0) nie są zakupem, więc nie liczą się do sumy.
        zaplacone = dict(session.query(Order.trader_id, func.sum(Order.amount_usd))
                         .filter(Order.status == "paid", Order.provider != "grant",
                                 Order.amount_usd > 0)
                         .group_by(Order.trader_id).all())
        return [{"id": t.id, "email": t.email, "full_name": t.full_name,
                 "paid_usd": round(float(zaplacone.get(t.id) or 0), 2),
                 "desk": pochodzenia[t.id].desk,
                 "origin": pochodzenia[t.id].json(),
                 # Uchwyt Telegrama zna tylko lead (z ankiety) — trader go nie
                 # ma. Panel otwiera z nim czat z gotowym tekstem („Telegram"
                 # w wierszu klienta); bez uchwytu okno prosi o wpisanie.
                 "lead_id": leady[t.id].id if t.id in leady else None,
                 "telegram": (leady[t.id].telegram or None) if t.id in leady else None,
                 # Numer do czatu po telefonie, gdy uchwyt z ankiety nie istnieje.
                 # Najpierw z leada (ankieta), potem z konta tradera.
                 "phone": ((leady[t.id].phone if t.id in leady else None) or t.phone or None),
                 "kyc_status": t.kyc_status, "accounts": counts.get(t.id, 0),
                 "credits_usd": round(float(t.credits_usd or 0), 2),
                 "referred_count": poleceni.get(t.referral_code, 0),
                 # Zaproszenie do portalu ma sens tylko dla nieodebranego konta
                 # (endpoint odmawia komuś z żywym hasłem) — bez tej flagi lista
                 # oferowałaby przycisk kończący się u większości błędem.
                 "awaiting_claim": bool(t.must_set_password),
                 "signup_hold": bool(t.signup_hold),
                 "created_at": t.created_at.isoformat() if t.created_at else None} for t in rows]
    finally:
        session.close()


class TraderIdsIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=5000)   # None = wszystkie wstrzymane


def _wstrzymani(session, ids: list[int] | None):
    q = session.query(Trader).filter(Trader.signup_hold.is_(True), Trader.is_admin.isnot(True))
    return q.filter(Trader.id.in_(ids)) if ids is not None else q


@app.get("/api/admin/signup-surge", dependencies=[Depends(auth.require_admin)])
def admin_signup_surge():
    """Stan nalotu rejestracji do banera w Clients."""
    teraz = datetime.now(timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        stan = _nalot_stan(session)
        do, wyciszony = _nalot_chwila(stan, "until"), _nalot_chwila(stan, "off_until")
        n15, n60 = _nalot_liczby(session, teraz)
        return {"active": bool(do and do > teraz and not (wyciszony and wyciszony > teraz)),
                "until": do.isoformat() + "Z" if do else None,
                "since": stan.get("since"),
                "held": _wstrzymani(session, None).count(),
                "last_15min": n15, "last_hour": n60,
                "threshold_15min": settings.signup_surge_15min,
                "threshold_hour": settings.signup_surge_hour}
    finally:
        session.close()


@app.post("/api/admin/signup-surge/end", dependencies=[Depends(auth.require_admin)])
def admin_signup_surge_end():
    """Kończy nalot teraz. Liczniki z ostatniej godziny dalej są ponad progiem,
    więc wykrywanie milczy przez godzinę — inaczej następna rejestracja
    włączyłaby wstrzymanie z powrotem. Konta już wstrzymane zostają wstrzymane."""
    teraz = datetime.now(timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        wpis = session.get(AppSetting, SIGNUP_SURGE_KLUCZ)
        if wpis is None:
            wpis = AppSetting(key=SIGNUP_SURGE_KLUCZ, value="")
            session.add(wpis)
        wpis.value = json.dumps({"until": teraz.isoformat(),
                                 "off_until": (teraz + timedelta(hours=1)).isoformat()})
        session.commit()
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/admin/signup-hold/release", dependencies=[Depends(auth.require_admin)])
def admin_signup_hold_release(payload: TraderIdsIn):
    """Zwalnia wstrzymane konta: Trade Case i maile wracają do zwykłego trybu."""
    session = SessionLocal()
    try:
        n = _wstrzymani(session, payload.ids).update({Trader.signup_hold: False},
                                                     synchronize_session=False)
        session.commit()
        return {"released": n}
    finally:
        session.close()


@app.post("/api/admin/signup-hold/delete", dependencies=[Depends(auth.require_admin)])
def admin_signup_hold_delete(payload: TraderIdsIn):
    """Usuwa wstrzymane konta hurtem — tą samą ścieżką co „Delete client & all data”.

    Tylko konta z `signup_hold` i bez opłaconego zamówienia: masowe kasowanie
    nie może sięgnąć klienta, który zapłacił, nawet jeśli przyszedł w trakcie nalotu.
    """
    session = SessionLocal()
    try:
        kandydaci = [t.id for t in _wstrzymani(session, payload.ids).all()]
        platni = {i for (i,) in session.query(Order.trader_id).filter(
            Order.trader_id.in_(kandydaci), Order.status == "paid",
            Order.amount_usd > 0).all()} if kandydaci else set()
    finally:
        session.close()
    usuniete = 0
    for tid in kandydaci:
        if tid in platni:
            continue
        try:
            admin_delete_trader(tid)
            usuniete += 1
        except HTTPException:
            pass
    return {"deleted": usuniete, "kept_paying": len(platni)}


# Nazwy zdarzeń telemetrii → opis w dzienniku klienta. Zdarzenie spoza mapy
# dostaje surową nazwę zamiast zniknąć: dziennik ma mówić „coś się działo",
# nawet gdy zapomnimy dopisać etykietę nowemu trackowi.
_DZIENNIK_OPISY = {
    "signup": "Signed up",
    "login": "Signed in",
    "account_claimed": "Claimed the account — password set from the invite link",
    "password_reset": "Reset the password (forgot password)",
    "password_changed": "Changed the password in the portal",
    "portal_invite": "Portal invite generated",
    "pay_link_opened": "Opened the payment link",
    "kyc_submitted": "Submitted KYC documents",
    "kyc_requested": "Asked for identity verification (e-mail from the panel)",
    "affiliate_claim": "Claimed affiliate commission",
    "achievement_reward": "Claimed an achievement reward",
    "checkin": "Daily check-in",
    "loyalty_redeem": "Redeemed loyalty points",
    "push_subscribed": "Enabled push notifications",
    "pwa_install": "Installed the portal app (PWA)",
    "js_error": "Hit an error in the portal",
}
_DZIENNIK_LOGOWANIA = ("login", "signup", "account_claimed")
_WARSZAWA = ZoneInfo("Europe/Warsaw")


def _dzis_po_warszawsku() -> datetime:
    """Początek dzisiejszego dnia W WARSZAWIE, jako naiwny UTC (format bazy).

    Dział czyta panel w polskim czasie — granica „logged in today" po północy
    UTC kłamałaby jeszcze przez dwie godziny polskiej nocy."""
    polnoc = datetime.now(_WARSZAWA).replace(hour=0, minute=0,
                                             second=0, microsecond=0)
    return polnoc.astimezone(timezone.utc).replace(tzinfo=None)


def _dzien_po_warszawsku(ts: datetime) -> str:
    return (ts.replace(tzinfo=timezone.utc)
            .astimezone(_WARSZAWA).strftime("%Y-%m-%d"))


@app.get("/api/admin/traders/{trader_id}/journal",
         dependencies=[Depends(auth.require_admin)])
def admin_trader_journal(trader_id: int):
    """Dziennik klienta: jedna oś czasu z odpowiedzią na „co on właściwie robił?".

    Trzy pytania, na które panel dotąd nie odpowiadał wprost: czy klient
    z kontem założonym za niego ODEBRAŁ je z linku, czy w ogóle się loguje
    (i czy dziś), i co po kolei działo się na jego kontach. Składane
    z istniejących wierszy (telemetria, zamówienia, wypłaty, konta, tickety) —
    bez nowej tabeli, więc działa też wstecz dla wszystkiego, co już w bazie
    siedzi. Otwarcia portalu (view_open) zwijane per dzień: godzinowa lista
    stu wejść zagrzebałaby zdarzenia, o które naprawdę chodzi.
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        teraz = datetime.now(timezone.utc).replace(tzinfo=None)

        # Podsumowanie liczone osobnymi zapytaniami, nie z uciętej listy niżej:
        # limit osi czasu nie ma prawa przekłamać „ostatniego logowania".
        ostatni_login = (session.query(func.max(TelemetryEvent.created_at))
                         .filter(TelemetryEvent.trader_id == trader_id,
                                 TelemetryEvent.name.in_(_DZIENNIK_LOGOWANIA))
                         .scalar())
        logins_7d = (session.query(TelemetryEvent)
                     .filter(TelemetryEvent.trader_id == trader_id,
                             TelemetryEvent.name.in_(_DZIENNIK_LOGOWANIA),
                             TelemetryEvent.created_at >= teraz - timedelta(days=7))
                     .count())
        ostatnio_widziany = (session.query(func.max(TelemetryEvent.created_at))
                             .filter(TelemetryEvent.trader_id == trader_id)
                             .scalar())
        zaproszenie = (session.query(func.max(TelemetryEvent.created_at))
                       .filter(TelemetryEvent.trader_id == trader_id,
                               TelemetryEvent.name == "portal_invite").scalar())
        odebranie = (session.query(func.max(TelemetryEvent.created_at))
                     .filter(TelemetryEvent.trader_id == trader_id,
                             TelemetryEvent.name == "account_claimed").scalar())
        dzis = _dzis_po_warszawsku()

        items: list[dict] = []

        def add(ts, kind, label):
            if ts:
                items.append({"ts": ts.isoformat(), "kind": kind, "label": label})

        add(tr.created_at, "account", "Portal account created")
        # view_open osobnym zapytaniem: leci przy każdej nawigacji, więc we
        # wspólnym oknie z limitem wypchnąłby po paru tygodniach loginy i claim.
        zdarzenia = (session.query(TelemetryEvent)
                     .filter(TelemetryEvent.trader_id == trader_id,
                             TelemetryEvent.name != "view_open")
                     .order_by(TelemetryEvent.created_at.desc()).limit(500).all())
        wejscia = (session.query(TelemetryEvent)
                   .filter(TelemetryEvent.trader_id == trader_id,
                           TelemetryEvent.name == "view_open")
                   .order_by(TelemetryEvent.created_at.desc()).limit(1000).all())
        otwarcia: dict[str, list] = {}
        for e in wejscia:
            otwarcia.setdefault(_dzien_po_warszawsku(e.created_at), []).append(e)
        for e in zdarzenia:
            opis = _DZIENNIK_OPISY.get(e.name, e.name)
            try:
                props = json.loads(e.props) if e.props else {}
            except ValueError:
                props = {}
            if e.name in ("login", "signup") and props.get("google"):
                opis += " (Google)"
            if e.name == "account_claimed" and props.get("google"):
                opis = "Claimed the account — signed in with Google"
            if e.name == "account_claimed" and props.get("inferred"):
                # Wiersz odtworzony przez _uzupelnij_zgubione_claimy() — nie
                # wiemy, KTÓRĄ ścieżką klient odebrał konto, więc etykieta nie
                # może twierdzić, że ustawił hasło z linku.
                opis = "Claimed the account — recovered from portal activity"
            if e.name == "portal_invite" and props.get("sent") is False:
                opis = "Portal invite link copied (sent by hand)"
            if e.name == "pay_link_opened" and props.get("order"):
                opis += f" (order #{props['order']})"
            if e.name == "js_error" and props.get("m"):
                opis += f": {str(props['m'])[:80]}"
            add(e.created_at, "telemetry" if e.name not in _DZIENNIK_LOGOWANIA
                else "login", opis)
        for dzien, lista in otwarcia.items():
            ile = len(lista)
            opis = f"Opened the portal ({ile}×)" if ile > 1 else "Opened the portal"
            # Nazwy widoków z propsów — stare zdarzenia (tylko start appki) ich
            # nie mają, więc dopisek pojawia się dopiero tam, gdzie są dane.
            widoki: dict[str, int] = {}
            for z in lista:
                try:
                    w = (json.loads(z.props) if z.props else {}).get("view")
                except ValueError:
                    w = None
                if w:
                    widoki[w] = widoki.get(w, 0) + 1
            if widoki:
                opis += " — " + ", ".join(
                    f"{w} ×{n}" if n > 1 else w
                    for w, n in sorted(widoki.items(), key=lambda p: (-p[1], p[0])))
            add(max(z.created_at for z in lista), "view", opis)

        for o in (session.query(Order)
                  .filter(Order.trader_id == trader_id).all()):
            add(o.created_at, "order",
                f"Order #{o.id}: {o.product_key}, ${o.amount_usd:,.2f} ({o.status})")
            add(o.paid_at, "payment",
                f"Order #{o.id} paid: ${o.amount_usd:,.2f} via {o.provider}")
        konta = session.query(Account).filter(Account.trader_id == trader_id).all()
        for a in konta:
            add(a.created_at, "account", f"Account {a.platform_login or a.id} created "
                                         f"({a.product_key})")
            if a.closed_at:
                add(a.closed_at, "account",
                    f"Account {a.platform_login or a.id} closed ({a.status})")
        ids_kont = [a.id for a in konta]
        if ids_kont:
            for b in (session.query(Breach)
                      .filter(Breach.account_id.in_(ids_kont)).all()):
                add(b.ts, "breach", f"Breach: {b.type} — {b.detail}")
            for pr in (session.query(PayoutRequest)
                       .filter(PayoutRequest.account_id.in_(ids_kont)).all()):
                add(pr.ts, "payout", f"Payout requested: ${pr.trader_share:,.2f} "
                                     f"({pr.status})")
        for t in (session.query(SupportTicket)
                  .filter(SupportTicket.trader_id == trader_id).all()):
            add(t.created_at, "ticket", f"Support ticket #{t.id}: {t.subject} "
                                        f"({t.status})")

        items.sort(key=lambda i: i["ts"], reverse=True)
        return {
            "trader": {"id": tr.id, "email": tr.email, "full_name": tr.full_name,
                       "created_at": tr.created_at.isoformat() if tr.created_at else None,
                       "kyc_status": tr.kyc_status,
                       # Data prośby z panelu — panel pisze z niej „KYC asked ...”
                       # i zmienia napis na przycisku na „...again”.
                       "kyc_requested_at": (tr.kyc_requested_at.isoformat()
                                            if tr.kyc_requested_at else None),
                       # Wstrzymany portal jest niewidoczny z zewnątrz, a to
                       # pierwsza rzecz, o którą klient zapyta na supporcie —
                       # dział musi ją mieć na karcie, nie w bazie.
                       "kyc_locked": bool(tr.kyc_locked),
                       "awaiting_claim": bool(tr.must_set_password),
                       "invited_at": zaproszenie.isoformat() if zaproszenie else None,
                       "claimed_at": odebranie.isoformat() if odebranie else None,
                       "last_login_at": ostatni_login.isoformat() if ostatni_login else None,
                       "logged_in_today": bool(ostatni_login and ostatni_login >= dzis),
                       "logins_7d": logins_7d,
                       "last_seen_at": (ostatnio_widziany.isoformat()
                                        if ostatnio_widziany else None)},
            "items": items[:400],
        }
    finally:
        session.close()


@app.get("/api/admin/journal", dependencies=[Depends(auth.require_admin)])
def admin_journal_overview(imported: int = 0):
    """Aktywność wszystkich klientów naraz — wejście do dziennika per trader.

    Dziennik pojedynczego klienta odpowiada „co ON robił", ale pytanie działu
    brzmi zwykle odwrotnie: „KTÓRZY klienci czekają z nieodebranym kontem,
    którzy nigdy się nie zalogowali, kto był dziś?". Na to musi odpowiadać
    lista z filtrami, nie klikanie po kolei w sto kont.

    Agregaty liczone zapytaniami z GROUP BY po całej telemetrii, nie pętlą
    per trader — przy stu klientach pętla to czterysta zapytań na odświeżenie.
    """
    session = SessionLocal()
    try:
        teraz = datetime.now(timezone.utc).replace(tzinfo=None)
        dzis = _dzis_po_warszawsku()

        def _mapa(nazwy=None, od=None, licz=False):
            q = session.query(TelemetryEvent.trader_id,
                              func.count(TelemetryEvent.id) if licz
                              else func.max(TelemetryEvent.created_at))
            if nazwy is not None:
                q = q.filter(TelemetryEvent.name.in_(nazwy))
            if od is not None:
                q = q.filter(TelemetryEvent.created_at >= od)
            return dict(q.filter(TelemetryEvent.trader_id.isnot(None))
                        .group_by(TelemetryEvent.trader_id).all())

        logowania = _mapa(nazwy=_DZIENNIK_LOGOWANIA)
        logins7 = _mapa(nazwy=_DZIENNIK_LOGOWANIA,
                        od=teraz - timedelta(days=7), licz=True)
        widziani = _mapa()
        # Ruch to KAŻDE otwarcie portalu (zapamiętana sesja nie loguje się na
        # nowo), więc „aktywny" liczy się po dowolnym zdarzeniu, nie po
        # logowaniu. Dni z aktywnością w ostatnim tygodniu, nie liczba zdarzeń:
        # jedno wejście z dziesięcioma podglądami to jeden dzień, nie dziesięć.
        dni7 = dict(session.query(TelemetryEvent.trader_id,
                                  func.count(func.distinct(func.date(TelemetryEvent.created_at))))
                    .filter(TelemetryEvent.trader_id.isnot(None),
                            TelemetryEvent.created_at >= teraz - timedelta(days=7))
                    .group_by(TelemetryEvent.trader_id).all())
        zaproszenia = _mapa(nazwy=("portal_invite",))
        odebrania = _mapa(nazwy=("account_claimed",))
        konta = dict(session.query(Account.trader_id, func.count(Account.id))
                     .filter(Account.trader_id.isnot(None))
                     .group_by(Account.trader_id).all())

        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        wiersze = []
        # Bez kont administratorów: to lista KLIENTÓW, a wiersz admina z setką
        # „logowań dziś" zaśmiecałby każdy filtr aktywności. Wiersze z importu
        # ewidencji odpadają tutaj i tylko tutaj — słowniki agregatów wyżej są
        # kluczowane po `trader_id`, więc wpisów pominiętych nikt nie odczyta.
        klienci = session.query(Trader).filter(Trader.is_admin.is_(False))
        if not imported:
            klienci = klienci.filter(_nie_import())
        lista = klienci.all()
        # To samo `origin` co w Clients — checkbox „Free" w obu zakładkach
        # ma chować tych samych ludzi z tego samego powodu.
        pochodzenia = origin.mapa_pochodzenia(session, lista)
        for tr in lista:
            login = logowania.get(tr.id)
            wiersze.append({
                "id": tr.id, "email": tr.email, "full_name": tr.full_name,
                "desk": pochodzenia[tr.id].desk,
                "origin": pochodzenia[tr.id].json(),
                "created_at": iso(tr.created_at),
                "kyc_status": tr.kyc_status,
                "awaiting_claim": bool(tr.must_set_password),
                "invited_at": iso(zaproszenia.get(tr.id)),
                "claimed_at": iso(odebrania.get(tr.id)),
                "last_login_at": iso(login),
                "logged_in_today": bool(login and login >= dzis),
                "logins_7d": int(logins7.get(tr.id) or 0),
                "last_seen_at": iso(widziani.get(tr.id)),
                "seen_today": bool(widziani.get(tr.id) and widziani.get(tr.id) >= dzis),
                "active_days_7d": int(dni7.get(tr.id) or 0),
                "accounts": int(konta.get(tr.id) or 0),
            })
        wiersze.sort(key=lambda w: w["last_seen_at"] or w["created_at"] or "",
                     reverse=True)
        return {"items": wiersze}
    finally:
        session.close()


class CreditsIn(BaseModel):
    amount: float = Field(allow_inf_nan=False)  # dodatni = zasilenie, ujemny = korekta
    note: str | None = None


@app.post("/api/admin/traders/{trader_id}/credits", dependencies=[Depends(auth.require_admin)])
def admin_add_credits(trader_id: int, payload: CreditsIn):
    """Kredyty sklepowe: saldo USD odliczane automatycznie przy nastepnym
    zakupie challenge'a. Kazda zmiana zostawia slad w credit_ledger."""
    kwota = round(float(payload.amount), 2)
    if not kwota:
        raise HTTPException(400, "Amount must be non-zero")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        nowe = round(float(tr.credits_usd or 0) + kwota, 2)
        if nowe < 0:
            raise HTTPException(400, "Balance cannot go below zero")
        tr.credits_usd = nowe
        session.add(CreditLedger(trader_id=tr.id, amount=kwota,
                                 note=(payload.note or "").strip()[:160] or None))
        session.commit()
        email, imie = tr.email, (tr.full_name or tr.email)
        session.close()
        # Po committcie i poza sesją: mail + push + wpis w dzwonku jedną bramką.
        # Korekty w dół (kwota ujemna) po cichu — nie chwalimy się zabieraniem.
        if kwota > 0:
            notify.send("credits_granted", email,
                        {"name": imie, "amount": kwota, "balance": nowe})
        return {"trader_id": trader_id, "email": email, "credits_usd": nowe}
    finally:
        session.close()


@app.post("/api/admin/traders/{trader_id}/impersonate",
          dependencies=[Depends(auth.require_admin)])
def admin_impersonate(trader_id: int):
    """Wejściówka „zobacz portal oczami klienta" — bez znajomości hasła,
    którego i tak nie da się odzyskać (w bazie leżą jednostronne skróty).
    Token krótszy niż sesyjny i z flagą imp: patrz auth.make_impersonation_token."""
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr or tr.email.endswith("@removed.invalid"):
            raise HTTPException(404, "Trader not found")
        # Podglad innego admina = jego sesja bez hasla. Panel nie ma rol,
        # wiec to bylaby furtka do dzialania pod cudzym nazwiskiem.
        if tr.is_admin:
            raise HTTPException(400, "Administrator accounts can't be viewed as a client")
        return {"token": auth.make_impersonation_token(tr.id, tr.password_hash),
                "email": tr.email}
    finally:
        session.close()


class GrantIn(BaseModel):
    trader_id: int
    product_key: str
    note: str | None = None            # np. "BOGO promotion", "Compensation"
    bogo_paid_key: str | None = None   # tier, za który klient FAKTYCZNIE zapłacił
    funded: bool = False               # pomiń ewaluację — konto od razu funded


@app.post("/api/admin/grant", dependencies=[Depends(auth.require_admin)])
def admin_grant(payload: GrantIn):
    """Przyznanie challenge'u bez płatności — konto powstaje tak samo jak kupione."""
    session = SessionLocal()
    try:
        trader = session.get(Trader, payload.trader_id)
        if not trader or trader.is_admin:
            raise HTTPException(404, "Trader not found")
        res = billing.grant_challenge(session, trader, payload.product_key, payload.note,
                                      payload.bogo_paid_key)
        if payload.funded and res.get("account_id"):
            # Ominięcie ewaluacji: konto startuje jako funded z pełnym kapitałem.
            acc = session.get(Account, res["account_id"])
            if acc:
                _ustaw_faze(session, acc, "funded")
                res["status"], res["phase"] = acc.status, acc.phase
        return {"granted": True, "trader_email": trader.email, **res}
    finally:
        session.close()


def _ustaw_faze(session, acc: Account, faza: str) -> None:
    """Ręczne przestawienie fazy konta (admin). Resetuje metryki tak samo jak
    automatyczny awans w pollerze — inaczej konto weszłoby w nową fazę z cudzym
    dorobkiem, licznikiem dni i szczytem equity."""
    if getattr(acc, "terminal_used", False):
        # Jak w pollerze: pozycje i zlecenia z terminala nie przechodzą do nowej fazy.
        terminal.flatten(session, acc, "phase")
    acc.phase = faza
    acc.status = "funded" if faza == "funded" else "active"
    acc.balance = acc.initial_balance
    acc.equity = acc.initial_balance
    acc.open_pnl = 0.0
    acc.peak_equity = acc.initial_balance
    acc.day_start_equity = acc.initial_balance
    acc.day_start_balance = acc.initial_balance
    acc.best_day_profit = 0.0
    acc.trading_days_count = 0
    acc.last_counted_trading_day = ""
    acc.breach_reason = None
    acc.closed_at = None
    acc.target_50_at = acc.target_75_at = acc.min_days_at = None   # progi nowej fazy liczą się od nowa
    acc.prev_phase_started_at = acc.phase_started_at or acc.started_at
    acc.phase_started_at = datetime.now(timezone.utc)
    # Termin bota z poprzedniej fazy żądałby całego nowego targetu w resztce
    # dni — nowa faza zaczyna bez zegara, admin nastawi go od nowa.
    acc.bot_target_deadline = None
    session.commit()


CERT_KINDS = {
    "phase_1": ("Phase 1 passed", "Phase 1"),
    "phase_2": ("Phase 2 passed", "Phase 2"),
    "funded":  ("Funded trader", "Funded"),
}


def _cert_kind_available(acc: Account, kind: str) -> bool:
    """Czy konto FAKTYCZNIE ma to osiagniecie.

    Certyfikat jest publicznie weryfikowalny, wiec nie moze twierdzic czegos,
    czego w bazie nie ma. Gdy admin chce wystawic go wczesniej, najpierw
    przestawia faze konta — wtedy dokument znow mowi prawde.
    """
    passed_1 = acc.phase in ("eval_2", "funded") or acc.status in ("passed", "funded")
    if kind == "phase_1":
        return passed_1
    if kind == "phase_2":
        return acc.steps >= 2 and (acc.phase == "funded" or acc.status == "funded")
    if kind == "funded":
        return acc.status == "funded" or acc.phase == "funded"
    return False


class CertIn(BaseModel):
    kind: str      # phase_1 | phase_2 | funded


@app.get("/api/admin/accounts/{account_id}/certificates", dependencies=[Depends(auth.require_admin)])
def admin_certificates(account_id: int):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        wydane = {c.kind: c for c in session.query(Certificate)
                  .filter(Certificate.account_id == account_id).all()}
        return [{"kind": k, "label": CERT_KINDS[k][0],
                 "available": _cert_kind_available(acc, k),
                 "token": wydane[k].cert_token if k in wydane else None,
                 "url": f"/certificate/{wydane[k].cert_token}" if k in wydane else None}
                for k in CERT_KINDS]
    finally:
        session.close()


@app.post("/api/admin/accounts/{account_id}/certificate", dependencies=[Depends(auth.require_admin)])
def admin_issue_certificate(account_id: int, payload: CertIn):
    if payload.kind not in CERT_KINDS:
        raise HTTPException(400, "Unknown certificate type")
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if not _cert_kind_available(acc, payload.kind):
            etap = CERT_KINDS[payload.kind][0]
            raise HTTPException(400, f"This account has not reached the {etap} stage. "
                                     f"Switch the account's phase first.")
        istnieje = (session.query(Certificate)
                    .filter(Certificate.account_id == account_id,
                            Certificate.kind == payload.kind).first())
        if istnieje is None:
            istnieje = Certificate(account_id=account_id, kind=payload.kind,
                                   cert_token=secrets.token_urlsafe(16)[:32])
            session.add(istnieje)
            session.commit()
        return {"kind": istnieje.kind, "token": istnieje.cert_token,
                "url": f"/certificate/{istnieje.cert_token}"}
    finally:
        session.close()


class PhaseIn(BaseModel):
    phase: str      # eval_1 | eval_2 | funded


@app.post("/api/admin/accounts/{account_id}/phase", dependencies=[Depends(auth.require_admin)])
def admin_set_phase(account_id: int, payload: PhaseIn):
    """Awans/cofnięcie fazy ręcznie. Automatyczny awans robi silnik reguł, ale
    przy odciętym feedzie (FEED=local) nikt kont nie tyka — wtedy to jedyna droga."""
    if payload.phase not in ("eval_1", "eval_2", "funded"):
        raise HTTPException(400, "Unknown phase")
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if payload.phase == "eval_2" and acc.steps < 2:
            raise HTTPException(400, "This plan has no second stage")
        if acc.metaapi_account_id:
            # Saldo konta MT5 trzyma broker: następny odczyt cofnąłby reset z bazy.
            raise HTTPException(400, "This account is tracked live from MT5. Reset its balance at the broker "
                                     "first, then change the phase.")
        _ustaw_faze(session, acc, payload.phase)
        trader = session.get(Trader, acc.trader_id) if acc.trader_id else None
        if trader and payload.phase == "funded":
            notify.send("account_funded", trader.email,
                        {"name": trader.full_name or trader.email, "login": acc.login,
                         "split": acc.profit_split_pct})
        return {"phase": acc.phase, "status": acc.status, "login": acc.login}
    finally:
        session.close()


class BreachIn(BaseModel):
    reason: str | None = None


#: Powody breachu, ktorych NIE wolno uzyc wobec konta z add-onem Copytrading —
#: bo za te wlasnie rzeczy trader nam zaplacil. Dopasowanie po fragmencie, nie
#: po calym napisie: panel podpowiada gotowe zdanie, ale pole jest wolnego
#: tekstu i „copy trading on 2 devices" ma odbic sie tak samo.
_POWODY_SPRZECZNE_Z_COPYTRADINGIEM = ("copy trading", "copytrading", "account sharing",
                                      "multiple devices", "more than one device",
                                      "expert advisor", "automated")
#: Od 2026-11-21 add-on nazywa sie dla klienta „EA Allowed" i obejmuje EA. Krotkie
#: slowa po granicy wyrazu — „bot" jako fragment trafilby w „both", „EA" w „each".
_EA_RX = re.compile(r"\b(eas?|bots?|robots?)\b")


def _sprawdz_powod_breachu(acc: Account, powod: str) -> None:
    """400, gdy powód jest sprzeczny z add-onem EA Allowed (copytrading) na tym koncie."""
    if getattr(acc, "copytrading", False):
        # Sama nazwa dodatku („…despite the EA Allowed add-on") nie jest powodem o EA.
        maly = re.sub(r"\bea allowed\b", " ", powod.lower())
        if (any(fragment in maly for fragment in _POWODY_SPRZECZNE_Z_COPYTRADINGIEM)
                or _EA_RX.search(maly)):
            raise HTTPException(
                400,
                "This account holds the EA Allowed add-on: EAs and other automated "
                "trading, copying between the trader's own accounts and using more "
                "than one device are allowed on it. Sharing credentials with someone "
                "else still is not — say that explicitly if that is what happened.")


def _zamknij_za_breach(session, acc: Account, powod: str) -> None:
    """Zmiany w bazie przy ręcznym breachu, BEZ commita i bez brokera.

    Wspólne dla „Breach account" i „Reject & breach" przy wniosku o wypłatę,
    żeby obie drogi zostawiały ten sam ślad (wpis `manual` w historii, bot
    zatrzymany). Odcięcie u brokera i mail robi wołający po commicie."""
    if getattr(acc, "bot_enabled", False):
        tradebot.stop(session, acc)
    acc.status = "failed"
    acc.breach_reason = powod
    acc.closed_at = datetime.now(timezone.utc)
    session.add(Breach(account_id=acc.id, type="manual", detail=powod,
                       equity_at_breach=round(acc.equity or 0.0, 2)))


@app.post("/api/admin/accounts/{account_id}/breach", dependencies=[Depends(auth.require_admin)])
async def admin_breach_account(account_id: int, payload: BreachIn):
    """Ręczne zamknięcie konta za złamanie zasad.

    Zapisuje wpis w historii breachy (typ `manual`), żeby powód został na stałe
    przy koncie — inaczej zostałby tylko w jednym polu i zniknął po pierwszej
    zmianie fazy. Trade BOT jest zatrzymywany: konto jest zamknięte, więc nie ma
    czego dalej rozgrywać.

    Dwie rzeczy, których ta ścieżka wcześniej nie robiła:

    1. **Egzekwuje.** Do tej pory ustawiała status u nas i wysyłała maila, ale
       nie zamykała pozycji ani nie odcinała konta u brokera. Przy zmyślonych
       poświadczeniach nie miało to znaczenia; przy realnym rachunku znaczyło,
       że konto „zamknięte" dalej gra. Teraz idzie tą samą drogą co silnik.
    2. **Nie pozwala zbreachować kogoś za to, co nam sprzedaliśmy.** Konto
       z add-onem Copytrading ma na piśmie zgodę na kopiowanie między własnymi
       kontami i na wiele urządzeń — a panel miał „Copy trading between accounts"
       na liście gotowych powodów (do 26.11; pole jest wolnym tekstem). Jedno kliknięcie z rozpędu i klient ma
       rację, a my zwrot $299 plus zgłoszenie. Taki powód odbija się z 400.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if acc.status == "failed":
            raise HTTPException(400, "This account is already closed")

        powod = (payload.reason or "").strip() or "Closed by the risk desk"
        _sprawdz_powod_breachu(acc, powod)
        _zamknij_za_breach(session, acc, powod)
        session.commit()

        # Po commicie: stan w bazie ma byc zapisany takze wtedy, gdy broker
        # milczy. Odwrotna kolejnosc znaczylaby, ze awaria sieci cofa breach.
        zamkniete = await poller.odetnij_od_handlu(acc)

        trader = session.get(Trader, acc.trader_id) if acc.trader_id else None
        if trader:
            notify.send("breached", trader.email,
                        {"name": trader.full_name or trader.email,
                         "login": acc.login, "reason": powod})
        return {"status": acc.status, "reason": acc.breach_reason, "login": acc.login,
                "positions_closed": zamkniete}
    finally:
        session.close()


class BotIn(BaseModel):
    style: str = "balanced"      # scalper | balanced | swing
    pace: str = "steady"         # zostaje dla zgodności; liczbę transakcji wyznacza teraz styl (tradebot.STYLE_PLAN)
    target_pct: float = 0.0      # 0 = bez limitu; ujemny = spokojne zejście do tego poziomu
    mode: Literal["profit", "doom"] = "profit"
    doom_days: float | None = None      # w ilu dniach ma zjechać na podłogę
    doom_limit: Literal["overall", "daily"] = "overall"


def _waliduj_tryb(mode: str, target_pct: float | None, acc: Account) -> None:
    """Wspólne bramki dla POST i PATCH bota."""
    if target_pct and target_pct < 0:
        # Ujemny cel to kontrolowane zejście, nie złamanie limitu: musi stać
        # nad podłogą całkowitą z zapasem. Na złamanie jest tryb zjazdu (doom).
        dno = float(acc.max_overall_loss_pct or 10.0)
        if target_pct <= -(dno - 0.5):
            raise HTTPException(400, f"A negative target must stay above −{dno - 0.5:g}% — "
                                     f"the max drawdown is {dno:g}%. Use the drawdown ride "
                                     f"to fail the account")
    if mode == "doom":
        if target_pct:
            raise HTTPException(400, "A profit target and the drawdown ride are mutually "
                                     "exclusive — pick one")
        if acc.status not in ("active", "funded"):
            raise HTTPException(400, f"Account status is '{acc.status}' — there is nothing "
                                     f"left to fail")


@app.post("/api/admin/accounts/{account_id}/bot", dependencies=[Depends(auth.require_admin)])
def admin_bot_start(account_id: int, payload: BotIn):
    """Odpala Trade BOT-a na koncie.

    Od tej chwili konto NIE jest czytane z MT5 — snapshoty generuje tradebot,
    a przechodzą przez ten sam silnik reguł co dane z realnego feedu.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if acc.status not in ("active", "funded"):
            raise HTTPException(400, f"Account status is '{acc.status}'. The bot only runs "
                                     f"on active and funded accounts")
        _waliduj_tryb(payload.mode, payload.target_pct, acc)
        tradebot.start(session, acc, style=payload.style, pace=payload.pace,
                       target_pct=payload.target_pct, mode=payload.mode,
                       doom_days=payload.doom_days, doom_limit=payload.doom_limit)
        return {"bot_enabled": True, "login": acc.login, "style": acc.bot_style,
                "pace": acc.bot_pace, "target_pct": acc.bot_target_pct,
                "bot_outcome": _bot_outcome(acc)}
    finally:
        session.close()


class BotPauseIn(BaseModel):
    """Zmiana ustawień DZIAŁAJĄCEGO bota — wszystkie pola opcjonalne, ale co najmniej jedno."""
    paused: bool | None = None
    target_pct: float | None = None
    target_days: float | None = None
    mode: Literal["profit", "doom"] | None = None
    doom_days: float | None = None
    doom_limit: Literal["overall", "daily"] = "overall"


@app.patch("/api/admin/accounts/{account_id}/bot", dependencies=[Depends(auth.require_admin)])
def admin_bot_pause(account_id: int, payload: BotPauseIn):
    """Pauza/wznowienie, zmiana docelowego zysku oraz przełączenie na zjazd.

    W odróżnieniu od Stop konto zostaje pod kontrolą bota, więc saldo nie wraca
    do feedu — ani po wznowieniu, ani po podniesieniu celu krzywa nie dostaje
    uskoku. Podniesienie celu to jedyny sposób, żeby ruszyć bota, który dobił do
    swojego `bot_target_pct` i przestał otwierać pozycje.

    Odpowiedź niesie pełny `bot_outcome`, żeby panel nie musiał po każdej
    zmianie robić drugiego GET-a po konto.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if not acc.bot_enabled:
            raise HTTPException(400, "Trade BOT is not running on this account")
        if payload.paused is None and payload.target_pct is None and payload.mode is None:
            raise HTTPException(400, "Provide 'paused', 'target_pct' or 'mode'")
        if payload.mode is not None:
            _waliduj_tryb(payload.mode, payload.target_pct, acc)
            tradebot.set_mode(session, acc, payload.mode, doom_days=payload.doom_days,
                              doom_limit=payload.doom_limit)
        if payload.target_pct is not None:
            # 0 = jawne „bez terminu"; ujemne dni to zawsze pomyłka klienta.
            if payload.target_days is not None and payload.target_days < 0:
                raise HTTPException(400, "The number of days cannot be negative")
            _waliduj_tryb(acc.bot_mode, payload.target_pct, acc)
            tradebot.set_target(session, acc, payload.target_pct,
                                target_days=payload.target_days)
        if payload.paused is not None:
            tradebot.set_paused(session, acc, payload.paused)
        return {"bot_enabled": True, "bot_paused": acc.bot_paused,
                "bot_target_pct": acc.bot_target_pct, "login": acc.login,
                "bot_outcome": _bot_outcome(acc)}
    finally:
        session.close()


@app.delete("/api/admin/accounts/{account_id}/bot", dependencies=[Depends(auth.require_admin)])
def admin_bot_stop(account_id: int):
    """Zatrzymuje bota. Otwarta pozycja jest domykana po bieżącym floatingu."""
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        tradebot.stop(session, acc)
        return {"bot_enabled": False, "login": acc.login, "balance": round(acc.balance, 2)}
    finally:
        session.close()


class BotTuningIn(BaseModel):
    """Ręczne nadpisanie charakteru bota na JEDNYM koncie.

    Formularz panelu przychodzi w całości, więc puste pole znaczy „wyczyść
    nadpisanie", a nie „zostaw jak było" — inaczej nie dałoby się wrócić do
    wartości z ziarna konta.
    """
    win_rate: float | None = None
    avg_r: float | None = None
    risk_pct: float | None = None
    daily_target_pct: float | None = None
    red_day_odds: float | None = None
    swing: float | None = None
    symbols: str | None = None


_TUNING_POLA = ("win_rate", "avg_r", "risk_pct", "daily_target_pct", "red_day_odds", "swing")


def _bot_tuning(acc: Account) -> dict:
    """Co panel musi wiedzieć: wartość z ziarna (auto) obok tej nadpisanej."""
    auto = tradebot.auto_persona(acc)
    return {
        "auto": {"win_rate": round(auto.win_rate, 3), "avg_r": round(auto.avg_r, 2),
                 "risk_pct": round(auto.risk_pct, 3),
                 "daily_target_pct": round(auto.daily_target_pct, 2),
                 "red_day_odds": round(auto.red_day_odds, 3),
                 "swing": tradebot.SWING_DOMYSLNY,
                 "symbols": list(auto.symbols),
                 "trades_per_day": auto.trades_per_day},
        "override": {"win_rate": acc.bot_win_rate, "avg_r": acc.bot_avg_r,
                     "risk_pct": acc.bot_risk_pct,
                     "daily_target_pct": acc.bot_daily_target_pct,
                     "red_day_odds": acc.bot_red_day_odds, "swing": acc.bot_swing,
                     "symbols": acc.bot_symbols or ""},
        "limits": {k: list(v) for k, v in tradebot.OVERRIDE_LIMITS.items()},
        "instruments": sorted(tradebot.INSTRUMENTS),
    }


@app.get("/api/admin/accounts/{account_id}/bot/tuning",
         dependencies=[Depends(auth.require_admin)])
def admin_bot_tuning_get(account_id: int):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        return _bot_tuning(acc)
    finally:
        session.close()


@app.post("/api/admin/accounts/{account_id}/bot/tuning",
          dependencies=[Depends(auth.require_admin)])
def admin_bot_tuning_set(account_id: int, payload: BotTuningIn):
    """Zapisuje nadpisania. Działa też przy wyłączonym bocie — admin ustawia
    charakter konta, zanim je odpali."""
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        for pole in _TUNING_POLA:
            wartosc = getattr(payload, pole)
            if wartosc is not None:
                lo, hi = tradebot.OVERRIDE_LIMITS[pole]
                if not lo <= wartosc <= hi:
                    raise HTTPException(400, f"'{pole}' must be between {lo} and {hi}")
            setattr(acc, f"bot_{pole}", wartosc)
        wybrane = tradebot.parse_symbols(payload.symbols)
        if payload.symbols and payload.symbols.strip() and not wybrane:
            raise HTTPException(400, "None of those instruments exist — pick from the list below")
        acc.bot_symbols = ",".join(wybrane) or None
        session.commit()
        return _bot_tuning(acc)
    finally:
        session.close()


class BackfillIn(BaseModel):
    days: int = 14
    # Zmniejszane bez deployu, gdy porcja 3 dni symulacji nie mieści się
    # w limicie czasu funkcji serverless na produkcyjnej bazie.
    chunk_days: float = 3.0


@app.post("/api/admin/accounts/{account_id}/bot/backfill",
          dependencies=[Depends(auth.require_admin)])
def admin_bot_backfill(account_id: int, payload: BackfillIn):
    """Dogrywa botowi historię wstecz, jakby handlował od `days` dni.

    Świeżo włączony bot potrzebuje tygodni realnego czasu, żeby krzywa equity
    i miejsce w rankingu wyglądały na dojrzałe — a pusta tablica wyników nie
    może tygodniami czekać na kosmetykę. Odtwarzanie idzie tym samym silnikiem
    co żywy przebieg (szczegóły w `poller.backfill_bot`).

    Wyłącznie konta FIRMOWE — bez właściciela i bez rachunku MT5 za plecami.
    Klientowi historii się nie dopisuje: jego wykres to zapis faktów, nie
    scenografia. `done=false` w odpowiedzi znaczy „wołaj dalej".
    """
    if not 1 <= payload.days <= 45:
        raise HTTPException(400, "days must be between 1 and 45")
    if not 0.25 <= payload.chunk_days <= 5:
        raise HTTPException(400, "chunk_days must be between 0.25 and 5")
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        if acc.trader_id is not None or acc.mt5_backed:
            raise HTTPException(400, "History can only be backfilled on house accounts "
                                     "(no owner, no real MT5 behind them)")
        if not acc.bot_enabled:
            raise HTTPException(400, "Start the Trade BOT first")
        return poller.backfill_bot(session, acc, payload.days,
                                   chunk_days=payload.chunk_days)
    finally:
        session.close()


@app.post("/api/admin/accounts/{account_id}/clear-history",
          dependencies=[Depends(auth.require_admin)])
def admin_clear_history(account_id: int):
    """Zdejmuje z konta caly dorobek: transakcje, krzywa equity, breache.

    Jedyna droga odwrotu po odpaleniu Trade BOT-a na zlym koncie. `Stop` tego
    NIE odkreca: domyka pozycje po floatingu i zostawia obnizone saldo oraz
    pelna historie, ktora trader widzi u siebie w portalu. Tutaj konto wraca
    na kapital startowy biezacej fazy, jakby nikt na nim nie handlowal.

    Bot gasnie razem z ustawieniami (styl, tempo, cel), zeby ponowny start byl
    swiadomym wyborem — inaczej wyczyszczone konto zaczeloby zapelniac sie od
    nowa na pierwszym ticku, tym samym botem, ktorego wlasnie odkrecamy. Dotyczy
    to takze historii dogranej wstecz (`.../bot/backfill`) — ta znika tu razem
    z reszta, bo lezy w tych samych tabelach.

    Czego NIE ruszamy: fazy, certyfikatow i wyplat. Zaliczona faza to fakt
    handlowy, a nie slad aktywnosci, i cofa sie ja osobno (`POST .../phase`);
    certyfikat i wyplata to dokumenty, ktore mogly juz wyjsc do klienta.
    """
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")

        usunieto = {
            "trades": (session.query(Trade).filter(Trade.account_id == acc.id)
                       .delete(synchronize_session=False)),
            "snapshots": (session.query(EquitySnapshot)
                          .filter(EquitySnapshot.account_id == acc.id)
                          .delete(synchronize_session=False)),
            "breaches": (session.query(Breach).filter(Breach.account_id == acc.id)
                         .delete(synchronize_session=False)),
        }

        # Bot gasi sie TU, a nie przez `tradebot.stop`: stop domyka otwarta
        # pozycje i dopisuje jej floating do salda, ktore linijke nizej i tak
        # cofamy do startowego. `bot_seed` schodzi razem z resztą, zeby kolejny
        # start dobral persone od nowa.
        acc.bot_enabled = False
        acc.bot_paused = False
        acc.bot_seed = None
        acc.bot_style = None
        acc.bot_pace = None
        acc.bot_target_pct = 0.0
        acc.bot_started_at = None
        acc.bot_mode = "profit"
        acc.bot_doom_deadline = None
        acc.bot_target_deadline = None

        # Ten sam reset metryk co przy awansie fazy (`_ustaw_faze`), tylko bez
        # zmiany fazy. `day_key` MUSI zejsc do pustego: zostawiony wskazuje dzien,
        # ktorego baseline'u juz nie ma, a wtedy pierwszy tick porownalby equity
        # z progiem dziennej straty policzonym dla skasowanej krzywej.
        acc.balance = acc.initial_balance
        acc.equity = acc.initial_balance
        acc.open_pnl = 0.0
        acc.peak_equity = acc.initial_balance
        acc.day_key = ""
        acc.day_start_equity = acc.initial_balance
        acc.day_start_balance = acc.initial_balance
        acc.best_day_profit = 0.0
        acc.trading_days_count = 0
        acc.last_counted_trading_day = ""
        acc.limit_warn_daily_day = ""
        acc.limit_warn_dd_day = ""
        acc.breach_reason = None
        acc.closed_at = None
        # Historia znika, więc podsumowanie fazy nie ma już z czego powstać —
        # zostawiona data kazałaby mu liczyć z pustego okna.
        acc.phase_started_at = datetime.now(timezone.utc)
        acc.prev_phase_started_at = None
        # Konto zamkniete na zlamaniu reguly wraca do gry: powod breachu wlasnie
        # zniknal razem z krzywa, a `failed` bez powodu to stan, ktorego panel
        # nie umie wytlumaczyc. Konta w `provisioning` nie dotykamy — tam czeka
        # sie na rachunek z puli, a nie na wynik handlu.
        if acc.status == "failed":
            acc.status = "funded" if acc.phase == "funded" else "active"

        session.commit()
        return {"cleared": account_id, "login": acc.login, "status": acc.status,
                "balance": round(acc.balance, 2), **usunieto}
    finally:
        session.close()


def _kyc_dict(t: Trader) -> dict:
    return {"trader_id": t.id, "email": t.email, "full_name": t.kyc_fullname,
            "country": t.kyc_country, "doc_ref": t.kyc_doc_ref,
            "dob": t.kyc_dob, "address": t.kyc_address,
            "id_type": t.kyc_id_type, "id_number": t.kyc_id_number,
            "docs": [k for k, col in _KYC_KINDS.items() if getattr(t, col, None)],
            "status": t.kyc_status,
            "submitted_at": t.kyc_submitted_at.isoformat() if t.kyc_submitted_at else None,
            "reviewed_at": t.kyc_reviewed_at.isoformat() if t.kyc_reviewed_at else None}


@app.get("/api/admin/kyc", dependencies=[Depends(auth.require_admin)])
def admin_kyc(imported: int = 0):
    """Oczekujące wnioski + historia decyzji (approved/rejected) do przeglądania."""
    session = SessionLocal()
    try:
        pending = session.query(Trader).filter(Trader.kyc_status == "pending")
        history = (session.query(Trader)
                   .filter(Trader.kyc_status.in_(("approved", "rejected"))))
        if not imported:
            pending = pending.filter(_nie_import())
            history = history.filter(_nie_import())
        pending = pending.all()
        history = (history
                   .order_by(Trader.kyc_reviewed_at.desc().nullslast(), Trader.id.desc())
                   .limit(200).all())
        # Checkbox „Free" i filtr kraju jak w Clients: `origin` raz dla obu list.
        pochodzenia = origin.mapa_pochodzenia(session, [*pending, *history])

        def wiersz(t):
            d, p = _kyc_dict(t), pochodzenia.get(t.id)
            d["origin"] = p.json() if p else None
            d["desk"] = p.desk if p else None
            return d
        return {"pending": [wiersz(t) for t in pending],
                "history": [wiersz(t) for t in history]}
    finally:
        session.close()


# Ile próśb wychodzi z jednego kliknięcia. Maile lecą w tle TEGO wywołania
# funkcji (`_powiadomienia_po_odpowiedzi`), a jeden SMTP to ~0,7 s — cała lista
# w jednym strzale przekroczyłaby limit czasu funkcji i część maili przepadłaby
# bez śladu. Panel woła endpoint w pętli, aż `left` spadnie do zera.
KYC_PACZKA = 20


def _kanal_free(session):
    """Traderzy, którzy dostali darmowy challenge z kanału FREE.

    Rozpoznajemy po notatce, którą wystawia przycisk „Free account"
    (`notify.FREE_PROGRAM_NOTE`), a nie po samym `source="grant"`: tą samą
    drogą powstaje drugie konto z promocji BOGO i wiersz archiwalny z ewidencji
    wypłat, a to są klienci, którzy nam zapłacili.
    """
    return (session.query(Trader)
            .join(Account, Account.trader_id == Trader.id)
            .filter(Account.source == "grant",
                    func.lower(func.coalesce(Account.grant_note, ""))
                    == notify.FREE_PROGRAM_NOTE,
                    _nie_import())
            .order_by(Trader.id).distinct())


def _czeka_na_prosbe(tr: Trader) -> bool:
    """Czy tego tradera hurtowa wysyłka ma jeszcze dotknąć.

    `kyc_requested_at` jest jednocześnie znacznikiem wysłanej prośby, więc
    powtórne kliknięcie nie wyśle drugiego maila — a to jedyne zabezpieczenie,
    jakie ta operacja może mieć: raz wysłanego maila nie da się cofnąć.
    """
    return (tr.kyc_status not in ("approved", "pending")
            and not tr.kyc_requested_at)


def _kanal_free_wiersz(tr: Trader) -> dict:
    return {"id": tr.id, "email": tr.email, "name": tr.full_name or tr.email,
            "kyc_status": tr.kyc_status, "kyc_locked": bool(tr.kyc_locked),
            "kyc_requested_at": (tr.kyc_requested_at.isoformat()
                                 if tr.kyc_requested_at else None)}


# Obie trasy MUSZĄ stać przed `/api/admin/kyc/{trader_id}/…`: FastAPI dopasowuje
# w kolejności rejestracji, więc niżej „free-channel" wpadałoby w `{trader_id}`
# i kończyło się 422 (nie da się sparsować jako int).
@app.get("/api/admin/kyc/free-channel", dependencies=[Depends(auth.require_admin)])
def admin_free_channel_kyc():
    """Podgląd przed wysyłką: kto z kanału FREE dostanie prośbę o weryfikację.

    Hurtowa wysyłka maili jest nieodwracalna, więc panel pokazuje imienną listę
    ZANIM cokolwiek wyjdzie. `done` jest równie ważne co `waiting`: bez niego
    nie widać, że poprzednie kliknięcie zadziałało, i ta sama akcja odpalałaby
    się drugi raz „na wszelki wypadek".
    """
    session = SessionLocal()
    try:
        wszyscy = _kanal_free(session).all()
        czekaja = [t for t in wszyscy if _czeka_na_prosbe(t)]
        return {"waiting": [_kanal_free_wiersz(t) for t in czekaja],
                "done": [_kanal_free_wiersz(t) for t in wszyscy
                         if not _czeka_na_prosbe(t)],
                "batch": KYC_PACZKA}
    finally:
        session.close()


@app.post("/api/admin/kyc/free-channel/request",
          dependencies=[Depends(auth.require_admin)])
def admin_free_channel_kyc_request(limit: int = KYC_PACZKA):
    """Prośba o weryfikację do całego kanału FREE — paczkami, idempotentnie.

    Darmowy challenge dostaje ktoś, kogo jeszcze nie znamy, a prezent ściąga
    dublerów: jedna osoba na trzech adresach. Dlatego prośba idzie w komplecie
    ze wstrzymaniem portalu (`kyc_locked`) — konto na MT5 pracuje dalej, ale
    panel otwiera się dopiero po akceptacji dokumentów.

    Ktoś, kto ma już `pending` albo `approved`, wypada z listy: zrobił swoje.
    Kto dostał prośbę wcześniej, też — znacznik `kyc_requested_at` jest po to,
    żeby drugie kliknięcie nie wysłało drugiego maila.
    """
    limit = max(1, min(int(limit or KYC_PACZKA), KYC_PACZKA))
    session = SessionLocal()
    try:
        czekaja = [t for t in _kanal_free(session).all() if _czeka_na_prosbe(t)]
        paczka = czekaja[:limit]
        for tr in paczka:
            _popros_o_kyc(session, tr, wstrzymaj_portal=True)
        return {"sent": [t.email for t in paczka],
                "count": len(paczka), "left": len(czekaja) - len(paczka)}
    finally:
        session.close()


@app.delete("/api/admin/kyc/{trader_id}", dependencies=[Depends(auth.require_admin)])
def admin_kyc_delete(trader_id: int):
    """Kasuje weryfikację: dane KYC i WGRANE DOKUMENTY znikają z dysku.

    Wiersz wypada z historii, bo lista pokazuje traderów ze statusem
    approved/rejected — po wyczyszczeniu status wraca do "none" i trader może
    złożyć KYC od nowa. To także jedyny sposób usunięcia skanu dowodu z serwera,
    więc kasujemy pliki, a nie tylko odnośniki do nich.

    Nie mylić z Revert (POST .../revert), który tylko cofa decyzję do kolejki i
    zostawia komplet danych.
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        katalog = UPLOADS / "kyc" / str(trader_id)
        usuniete = 0
        for nazwa in (tr.kyc_doc_front, tr.kyc_doc_back, tr.kyc_doc_residence):
            if not nazwa:
                continue
            plik = katalog / nazwa
            try:
                if plik.is_file():
                    plik.unlink()
                    usuniete += 1
            except OSError:                       # brak pliku nie blokuje czyszczenia bazy
                pass
        tr.kyc_fullname = tr.kyc_country = tr.kyc_doc_ref = None
        tr.kyc_dob = tr.kyc_address = tr.kyc_id_type = tr.kyc_id_number = None
        tr.kyc_doc_front = tr.kyc_doc_back = tr.kyc_doc_residence = None
        tr.kyc_status = "none"
        tr.kyc_submitted_at = tr.kyc_reviewed_at = None
        tr.kyc_reject_reason = None
        session.commit()
        return {"deleted": trader_id, "files_removed": usuniete}
    finally:
        session.close()


@app.post("/api/admin/kyc/{trader_id}/approve", dependencies=[Depends(auth.require_admin)])
def admin_approve_kyc(trader_id: int):
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        tr.kyc_status = "approved"
        tr.kyc_reviewed_at = datetime.now(timezone.utc)
        tr.kyc_reject_reason = None
        # Akceptacja to jedyne wyjście ze wstrzymanego portalu
        # (`auth.portal_wstrzymany`) — musi je zdjąć to samo kliknięcie, którym
        # admin zatwierdza dokumenty, bo osobnego przycisku „odblokuj" nie ma.
        tr.kyc_locked = False
        session.commit()
        notify.send("kyc_approved", tr.email, {"name": tr.full_name or tr.email})
        return {"approved": trader_id}
    finally:
        session.close()


class KycRejectIn(BaseModel):
    reason: str | None = None          # pokazywany traderowi (portal + mail)


@app.post("/api/admin/kyc/{trader_id}/reject", dependencies=[Depends(auth.require_admin)])
def admin_reject_kyc(trader_id: int, payload: KycRejectIn | None = None):
    """Odrzuca weryfikację — trader może poprawić dane i wysłać KYC ponownie."""
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        powod = ((payload.reason if payload else None) or "").strip()[:200] or None
        tr.kyc_status = "rejected"
        tr.kyc_reviewed_at = datetime.now(timezone.utc)
        tr.kyc_reject_reason = powod
        session.commit()
        notify.send("kyc_rejected", tr.email,
                    {"name": tr.full_name or tr.email, "reason": powod})
        return {"rejected": trader_id, "reason": powod}
    finally:
        session.close()


def _popros_o_kyc(session, tr: Trader, *, wstrzymaj_portal: bool) -> None:
    """Środek prośby o weryfikację: otwarcie KYC, mail, ślad w historii leada.

    Wspólny dla prośby z ręki, wysyłki hurtowej do kanału FREE i przyznania
    darmowego konta — trzy wejścia, jedna treść i jeden komplet skutków.
    Rozjazd między nimi znaczyłby, że klient dostaje inny mail w zależności od
    tego, którym przyciskiem admin go dotknął.

    `wstrzymaj_portal` zamyka panel do czasu akceptacji (`kyc_locked`). Włączamy
    go tam, gdzie konto powstało jako prezent — tożsamości takiego klienta nikt
    nie sprawdzał, a darmowy challenge ściąga dublerów.
    """
    tr.kyc_requested_at = datetime.now(timezone.utc)
    if wstrzymaj_portal:
        tr.kyc_locked = True
    session.commit()
    base = get_settings().app_base_url
    notify.send("kyc_requested", tr.email,
                {"name": tr.full_name or tr.email,
                 "again": tr.kyc_status == "rejected",
                 "locked": bool(tr.kyc_locked),
                 "portal_url": f"{base}/portal"})
    telemetry.track("kyc_requested", tr.id)
    # Ślad w historii leada, jak przy portal invite — „czy myśmy go o to
    # prosili?" pada tydzień później i musi mieć odpowiedź.
    lead = (session.query(Lead)
            .filter(func.lower(Lead.email) == tr.email.lower()).one_or_none())
    if lead:
        _zdarzenie(session, lead.id, "email", "KYC verification requested",
                   actor="panel")
        session.commit()


@app.post("/api/admin/kyc/{trader_id}/request", dependencies=[Depends(auth.require_admin)])
def admin_request_kyc(trader_id: int):
    """Prośba o weryfikację wysłana Z RĘKI — dla klienta, który nie złożył KYC.

    Sam z siebie panel o KYC nie przypomina: trader dostaje maila dopiero po
    decyzji (approve/reject), więc ktoś, kto przeszedł ewaluację i nigdy nie
    wszedł w zakładkę weryfikacji, siedzi cicho w nieskończoność — a bez KYC nie
    wypłacimy mu pieniędzy. Zwykle wychodzi to dopiero przy wniosku o wypłatę,
    którym trzeba wtedy odmówić.

    Prośba OTWIERA weryfikację (`kyc_requested_at` → `kyc_dostepne`), więc działa
    też dla klienta bez konta funded — a to najczęstszy przypadek, w którym ktoś
    sam prosi o weryfikację i odbija się od domyślnej bramki. Bez tego mail
    zapraszałby na ekran, który odpowie 403 (`KYC_WYMAGA_FUNDED`).

    `pending` i `approved` odpadają, bo nie ma o co prosić — dokumenty już są.
    Przy `rejected` prośba jest dozwolona: to ponaglenie do poprawki.
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        if tr.kyc_status == "approved":
            raise HTTPException(400, "This client is already verified")
        if tr.kyc_status == "pending":
            raise HTTPException(400, "Documents are already in — the application "
                                     "is waiting for review")
        _popros_o_kyc(session, tr, wstrzymaj_portal=False)
        return {"ok": True, "email": tr.email, "kyc_status": tr.kyc_status}
    finally:
        session.close()


@app.post("/api/admin/kyc/{trader_id}/reset", dependencies=[Depends(auth.require_admin)])
def admin_reset_kyc(trader_id: int):
    """Cofa decyzję approve/reject — wniosek wraca do kolejki pending.

    Celowo bez maila/pusha do tradera: to korekta po stronie admina, nie nowa
    decyzja; trader zobaczy status "pending" w portalu."""
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        if tr.kyc_status not in ("approved", "rejected"):
            raise HTTPException(400, "There is no KYC decision to revert")
        tr.kyc_status = "pending"
        tr.kyc_reviewed_at = None
        tr.kyc_reject_reason = None
        session.commit()
        return {"reset": trader_id}
    finally:
        session.close()


@app.get("/api/admin/orders", dependencies=[Depends(auth.require_admin)])
def admin_orders():
    session = SessionLocal()
    try:
        rows = session.query(Order).order_by(Order.id.desc()).limit(100).all()
        # Maile jednym zapytaniem zamiast osobnego na kazde zamowienie: przy 100
        # pozycjach to bylo 101 round-tripow do bazy, a baza stoi za oceanem.
        maile = _maile_traderow(session, (o.trader_id for o in rows))
        # Pochodzenie tradera (free lejek / grant / kraj) przy zamówieniu — USA
        # to high ticket, free/Afryka low; checkbox Free i filtr kraju w Orders
        # dzielą listę po tym samym `origin`, co Clients, Activity i Payouts.
        idki = {o.trader_id for o in rows if o.trader_id}
        traderzy = session.query(Trader).filter(Trader.id.in_(idki)).all() if idki else []
        pochodzenia = origin.mapa_pochodzenia(session, traderzy)
        out = []
        for o in rows:
            p = pochodzenia.get(o.trader_id)
            out.append({"id": o.id, "trader_email": maile.get(o.trader_id),
                        "origin": p.json() if p else None, "desk": p.desk if p else None,
                        "product_key": o.product_key, "amount_usd": o.amount_usd,
                        "status": o.status, "provider": o.provider, "coupon": o.coupon,
                        "bogo": bool(getattr(o, "bogo", False)),
                        "brand": getattr(o, "brand", None),
                        "open_funded": bool(getattr(o, "open_funded", False)),
                        "weekend_trading": bool(getattr(o, "weekend_trading", False)),
                        "copytrading": bool(getattr(o, "addon_copytrading", False)),
                        "flag": o.flag, "fail_reason": o.fail_reason,
                        "payment_address": o.payment_address,
                        "payment_network": o.payment_network,
                        "regional": getattr(o, "regional", None),
                        "pay_method": getattr(o, "pay_method", None),
                        "pay_country": getattr(o, "pay_country", None),
                        "crypto_tx": getattr(o, "crypto_tx", None),
                        "paid_at": o.paid_at.isoformat() if o.paid_at else None,
                        "account_id": o.account_id, "created_at": o.created_at.isoformat()})
        return out
    finally:
        session.close()


@app.delete("/api/admin/orders/{order_id}", dependencies=[Depends(auth.require_admin)])
def admin_order_delete(order_id: int):
    """Kasuje zamówienie z listy — porzucony koszyk, test, duplikat.

    Konto założone z tego zamówienia ZOSTAJE: żyje własnym życiem (trader na nim
    handluje) i kasowanie go razem z paragonem byłoby niespodzianką. Zamówienie
    opłacone znika też z przychodu w Overview, bo ten liczy się z tej listy.
    """
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        # Kod za punkty i wpis w księdze kredytów wskazują na zamówienie (FK na
        # orders.id) i zostają — odpinamy je zamiast kasować. Kod ma dalej być
        # zużyty: `used_at` trzyma jednorazowość, a skasowanie paragonu nie może
        # go palić drugi raz. Kredyt to pieniądze klienta, nie paragon.
        for model in (RewardCode, CreditLedger):
            (session.query(model).filter(model.order_id == o.id)
             .update({model.order_id: None}, synchronize_session=False))
        session.delete(o)
        session.commit()
        return {"deleted": order_id}
    finally:
        session.close()


class ManualOrderIn(BaseModel):
    # Właściciel zamówienia przychodzi na jeden z dwóch sposobów: `trader_id` z
    # listy klientów albo sam `email` — z karty leada, gdzie konta jeszcze nie
    # ma i nie będzie, dopóki ktoś nie zapłaci.
    trader_id: int | None = None
    email: str | None = None
    product_key: str
    amount_usd: float | None = Field(default=None, allow_inf_nan=False)
    flag: str = "awaiting_crypto"
    notify_trader: bool = True
    payment_address: str | None = None
    payment_network: str | None = None
    # Czy to sprzedaż po cenie partnerskiej. Kwotę liczy panel (widać ją, zanim
    # admin kliknie), tu zapada tylko decyzja, czy zamówienie ma nieść ślad umowy.
    partner_discount: bool = False
    # Buy 1 Get 1 Free per zamówienie: po opłaceniu provisioning dorzuci drugie
    # konto tego samego rozmiaru. Checkbox w panelu (pre-fill z globalnego
    # przełącznika) — tu przychodzi już ostateczna decyzja admina dla tego leada.
    bogo: bool = False
    # Add-on Copytrading: zgoda na kopiowanie miedzy wlasnymi kontami klienta
    # i na wiele urzadzen. Tu, a nie tylko w checkoucie, bo sprzedaz poza
    # Stripe'em (crypto, przelew) idzie WYLACZNIE ta droga — bez tego dodatku
    # nie dalo sie sprzedac nikomu, kto nie placi karta.
    copytrading: bool = False
    # Marka strony /pay: 'ptf' (domyślna) albo 'fx' — barwy Forex Passing dla
    # klientów z tamtego kanału, którzy marki PTF nie znają.
    brand: str = "ptf"
    # Konto po opłaceniu otwiera się od razu jako funded (pomija ewaluację).
    open_funded: bool = False
    # Add-on Weekend Trading ($199) — jak w checkoucie: dolicza się POZA
    # rabatem (rabat dotyczy planu), a provisioning przenosi go na konto.
    weekend_trading: bool = False
    # Weekend w prezencie: add-on wchodzi na konto, ale opłata NIE wchodzi
    # do kwoty — argument sprzedażowy „gratis", nie druga cena.
    weekend_free: bool = False
    # Własny nagłówek strony /pay (np. „Weekend Flash Sale"); pusty = domyślny.
    headline: str | None = None
    # Rabat obiecany klientowi w rozmowie. Jak przy cenie partnerskiej: kwotę
    # liczy panel, tu zapada tylko STEMPEL (`OFFER{pct}` w coupon) — bez niego
    # niższa kwota to po prostu inna cena i strona płatności nie ma prawa
    # rysować przekreślonego cennika (patrz `_rabat_zamowienia`).
    discount_pct: float | None = None


def _zapisz_adres_wplaty(o: Order, adres: str | None, siec: str | None) -> None:
    """Adres wpłaty podany przez admina. Pusty NIE kasuje zapisanego — klient
    dostał go już mailem i musi zostać w zamówieniu jako ślad, dokąd te
    pieniądze miały pójść."""
    if adres and adres.strip():
        o.payment_address = adres.strip()[:200]
    if siec and siec.strip():
        o.payment_network = siec.strip()[:40]


def _mail_oczekujemy_na_platnosc(session, o: Order) -> bool:
    """Mail „czekamy na Twoją wpłatę" — wspólny dla ręcznego zamówienia i flagi.

    Adres bierzemy z ZAMÓWIENIA (admin wpisuje go ręcznie, bo adresy są
    rotowane); gdy go tam nie ma, szablon sięga po stały z konfiguracji."""
    tr = session.get(Trader, o.trader_id)
    if tr is None or not tr.email:
        return False
    produkt = session.query(Product).filter(Product.key == o.product_key).first()
    notify.send("order_awaiting_payment", tr.email, {
        "name": tr.first_name or tr.full_name or "trader",
        "product_label": ((produkt.label if produkt else o.product_key)
                          + (" + Weekend Trading"
                             if getattr(o, "weekend_trading", False) else "")),
        "amount": o.amount_usd,
        # Numer zamówienia w formie, którą klient wkleja w odpowiedzi — przelew
        # krypto nie niesie tytułu, więc to jedyne, co go łączy z zamówieniem.
        "reference": f"PTF-{o.id}",
        "wallet": o.payment_address or "",
        "network": o.payment_network or "",
        "bogo": bool(getattr(o, "bogo", False)),
        # Zamówienie z kasy USDT: łańcuch sprawdza serwer, klient nie odpisuje z hashem.
        "auto": o.provider == "crypto",
    })
    return True


def _trader_po_mailu(session, email: str) -> tuple[Trader, bool]:
    """Trader o tym mailu; nie ma takiego — powstaje. Zwraca `(trader, świeżo założony)`.

    Istnieje dla leada bez konta. Sprzedaż dogaduje się na Telegramie i nikt
    nie zakłada konta po to, żeby dostać link do zapłaty albo darmowy
    challenge — a bez konta nie ma na czym powiesić ani zamówienia, ani
    grantu. Konto powstaje więc tutaj, dokładnie tak jak przy imporcie wypłat
    (`payout_import.zapisz`): hasła nie znamy i nie wymyślamy. Stąd
    `must_set_password` — dzięki niemu mail z poświadczeniami MT5 daje
    klientowi link do ustawienia hasła zamiast kazać mu „zalogować się" na
    konto, o którym pierwszy raz słyszy.

    To jest zarazem jedyna droga, żeby panel leadów kiedykolwiek pokazał
    „Bought". Ta kolumna nie jest zapisywana, tylko liczona przy odczycie —
    lead → trader po mailu → suma zapłaconych zamówień. Bez konta pieniądze nie
    miałyby jak wrócić na kartę leada, choćby wpłynęły.
    """
    email = (email or "").strip().lower()
    if not _EMAIL_RX.fullmatch(email):
        raise HTTPException(400, "Enter a valid e-mail address")
    # Po `lower()`, bo maile w bazie bywają z wielkiej litery (import, Google) i
    # dopasowanie 1:1 założyłoby drugie konto na ten sam adres.
    trader = session.query(Trader).filter(func.lower(Trader.email) == email).first()
    if trader:
        if trader.is_admin:
            raise HTTPException(404, "Trader not found")
        return trader, False

    # Nazwisko z leada, a nie puste: idzie stąd na konto MT5 i na certyfikaty.
    lead = session.query(Lead).filter(func.lower(Lead.email) == email).first()
    for _ in range(5):
        code = _gen_ref_code()
        if not session.query(Trader).filter(Trader.referral_code == code).first():
            break
    trader = Trader(email=email,
                    password_hash=auth.hash_password(secrets.token_urlsafe(24)),
                    must_set_password=True,
                    full_name=((lead.name if lead else "") or "")[:120],
                    referral_code=code)
    session.add(trader)
    session.flush()
    return trader, True


def _wlasciciel_zamowienia(session, payload: ManualOrderIn) -> tuple[Trader, bool]:
    """Trader, na którego idzie ręczne zamówienie. Zwraca `(trader, świeżo założony)`."""
    if payload.trader_id is not None:
        trader = session.get(Trader, payload.trader_id)
        if not trader or trader.is_admin:
            raise HTTPException(404, "Trader not found")
        return trader, False
    return _trader_po_mailu(session, payload.email or "")


@app.post("/api/admin/orders", dependencies=[Depends(auth.require_admin)])
def admin_order_create(payload: ManualOrderIn):
    """Ręcznie wystawione zamówienie — klient płaci poza Stripe'em (crypto, przelew).

    Zamówienie startuje jako `pending`: konto powstaje dopiero z Mark paid, tą
    samą drogą co po webhooku Stripe'a. Kwota to DOKŁADNIE ta podana (domyślnie
    cena z cennika) — kuponów i kredytów sklepowych tu nie liczymy, bo robi to
    checkout; przy ręcznym zamówieniu cenę ustala admin i nic nie schodzi
    z salda klienta przed wpłatą.

    Klienta wskazuje `trader_id` albo `email` — patrz `_wlasciciel_zamowienia`.
    """
    if payload.flag not in ("", "awaiting_crypto"):
        raise HTTPException(400, "Unknown flag")
    if payload.brand not in ("ptf", "fx"):
        raise HTTPException(400, "Unknown brand")
    session = SessionLocal()
    try:
        trader, nowy_trader = _wlasciciel_zamowienia(session, payload)
        produkt = (session.query(Product)
                   .filter(Product.key == payload.product_key, Product.active == True)  # noqa: E712
                   .first())
        if not produkt:
            raise HTTPException(404, "Product not found")
        if payload.discount_pct is not None:
            if payload.partner_discount:
                raise HTTPException(400, "Partner price and a custom discount do not stack")
            if not (0 < payload.discount_pct <= 90):
                raise HTTPException(400, "Discount must be between 1 and 90 percent")
        if payload.amount_usd is None and payload.discount_pct:
            kwota = round(float(produkt.price_usd) * (1 - payload.discount_pct / 100.0), 2)
        else:
            kwota = round(float(produkt.price_usd if payload.amount_usd is None
                                else payload.amount_usd), 2)
        # Weekend doliczamy tylko do kwoty liczonej PRZEZ NAS — kwota wpisana
        # ręcznie jest dokładnie tym, co admin obiecał, i nic jej nie dotyka.
        # Poza rabatem, bo tak samo liczy go checkout (kupon dotyczy planu).
        # Weekend w prezencie opłaty nie ma z definicji.
        if (payload.weekend_trading and not payload.weekend_free
                and payload.amount_usd is None):
            kwota = round(kwota + catalog.WEEKEND_ADDON_USD, 2)
        # Ten sam warunek co wyzej: kwota wpisana recznie jest dokladnie tym,
        # co admin obiecal, wiec nic jej nie dolicza.
        if payload.copytrading and payload.amount_usd is None:
            kwota = round(kwota + catalog.COPYTRADING_ADDON_USD, 2)
        if kwota < 0:
            raise HTTPException(400, "Amount cannot be negative")
        # Cena partnerska zostaje na zamówieniu jako STEMPEL, nie jako przelicznik:
        # kwotę i tak ustala admin (całe to zamówienie jest ręczne), a bez śladu
        # w bazie rabat rozpływa się w kwocie i po miesiącu nikt nie policzy, ile
        # kosztowała współpraca. Odmawiamy stempla bez umowy, żeby w raporcie nie
        # pojawiła się zniżka, której nikomu nie obiecano.
        znacznik = None
        if payload.partner_discount:
            if not settings.partner_discount_pct:
                raise HTTPException(400, "No partner discount is configured")
            znacznik = f"PARTNER{int(settings.partner_discount_pct)}"
        elif payload.discount_pct:
            # Ten sam mechanizm co PARTNER: ślad obietnicy przy zamówieniu.
            # Z niego strona /pay rysuje przekreślony cennik i „−X%".
            znacznik = f"OFFER{int(round(payload.discount_pct))}"
        o = Order(trader_id=trader.id, product_key=produkt.key, amount_usd=kwota,
                  status="pending", provider="manual", flag=payload.flag or None,
                  credits_used=0.0, coupon=znacznik, bogo=bool(payload.bogo),
                  brand=(payload.brand if payload.brand != "ptf" else None),
                  open_funded=bool(payload.open_funded),
                  weekend_trading=bool(payload.weekend_trading),
                  weekend_free=bool(payload.weekend_trading and payload.weekend_free),
                  addon_copytrading=bool(payload.copytrading),
                  pay_headline=((payload.headline or "").strip()[:80] or None),
                  created_at=datetime.now(timezone.utc).replace(tzinfo=None))
        _zapisz_adres_wplaty(o, payload.payment_address, payload.payment_network)
        session.add(o)
        session.commit()
        # Marka fx = klient z kanału Forex Passing, który PTF nie zna — mail
        # „czekamy na wpłatę" wychodzi na papierze PTF, więc dla fx NIE wychodzi
        # wcale, niezależnie od checkboxa. Link idzie ręcznie (Telegram).
        wyslany = (_mail_oczekujemy_na_platnosc(session, o)
                   if payload.notify_trader and payload.brand != "fx" else False)
        return {"id": o.id, "trader_email": trader.email, "product_key": o.product_key,
                "amount_usd": o.amount_usd, "status": o.status, "flag": o.flag,
                "bogo": bool(o.bogo), "emailed": wyslany,
                # Panel mówi wprost, że przy okazji powstało konto — inaczej
                # nikt nie wie, że lead ma się logować przez „forgot password".
                "trader_created": nowy_trader,
                # Panel ma powiedzieć adminowi, że mail poszedł BEZ adresu portfela,
                # zamiast zostawiać go w przekonaniu, że klient wie, gdzie zapłacić.
                "payment_details": bool(o.payment_address or settings.crypto_wallet)}
    finally:
        session.close()


class BogoPromoIn(BaseModel):
    enabled: bool


class CopytradingOfferIn(BaseModel):
    enabled: bool


class SplitBoostOfferIn(BaseModel):
    enabled: bool


@app.get("/api/admin/copytrading-offer", dependencies=[Depends(auth.require_admin)])
def admin_copytrading_offer_state():
    session = SessionLocal()
    try:
        return {"enabled": catalog.copytrading_offered(session),
                "price_usd": catalog.COPYTRADING_ADDON_USD,
                "real_mt5": provisioning.copytrading_real_enabled(session)}
    finally:
        session.close()


@app.post("/api/admin/copytrading-offer", dependencies=[Depends(auth.require_admin)])
def admin_copytrading_offer_set(payload: CopytradingOfferIn):
    """Czy dodatek Copytrading widać w koszyku.

    Wyłączenie chowa checkbox i ODRZUCA gołe POST-y z tą flagą (billing) —
    schowany element formularza nie jest zabezpieczeniem. Kont już kupionych
    nie dotyczy: zgoda na kopiowanie została im udzielona i zostaje.
    """
    session = SessionLocal()
    try:
        row = session.get(AppSetting, catalog.COPYTRADING_OFFERED_KEY)
        if row is None:
            row = AppSetting(key=catalog.COPYTRADING_OFFERED_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        return {"enabled": payload.enabled}
    finally:
        session.close()


@app.get("/api/admin/split-boost-offer", dependencies=[Depends(auth.require_admin)])
def admin_split_boost_offer_state():
    session = SessionLocal()
    try:
        return {"enabled": catalog.split_boost_offered(session),
                "price_usd": catalog.SPLIT_BOOST_ADDON_USD,
                "boost_pp": catalog.SPLIT_BOOST_PP}
    finally:
        session.close()


@app.post("/api/admin/split-boost-offer", dependencies=[Depends(auth.require_admin)])
def admin_split_boost_offer_set(payload: SplitBoostOfferIn):
    """Czy Split Boost (+10 pp, tylko Instant) widać przy planach Instant.

    Wyłączenie chowa switch na LP/portalu i odrzuca gołe POST-y. Konta już
    kupione z boostem zachowują podniesiony split.
    """
    session = SessionLocal()
    try:
        row = session.get(AppSetting, catalog.SPLIT_BOOST_OFFERED_KEY)
        if row is None:
            row = AppSetting(key=catalog.SPLIT_BOOST_OFFERED_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        return {"enabled": payload.enabled}
    finally:
        session.close()


@app.get("/api/admin/upgrade-promo", dependencies=[Depends(auth.require_admin)])
def admin_upgrade_promo_state():
    """Stan promocji „Upgrade your size" dla karty w Settings.

    `enabled` = włącznik z panelu, `active` = czy promocja naprawdę działa
    teraz (włącznik + env + data końcowa) — panel pokazuje, CZEMU jest wyłączona."""
    return {"enabled": catalog.promo_switch_on(), "active": catalog.promo_active(),
            "env_on": settings.promo_upgrade, "ends": settings.promo_upgrade_ends or None,
            "code": settings.promo_upgrade_code}


@app.post("/api/admin/upgrade-promo", dependencies=[Depends(auth.require_admin)])
def admin_upgrade_promo_set(payload: BogoPromoIn):
    """Włącz/wyłącz promocję „Upgrade your size" z panelu, bez zmiany env.

    Gasi razem pasek na stronie, pole kodu i mechanikę w checkoucie — wszystkie
    pytają `catalog.promo_active()`. Zamówień już opłaconych nie rusza."""
    session = SessionLocal()
    try:
        row = session.get(AppSetting, catalog.PROMO_UPGRADE_KEY)
        if row is None:
            row = AppSetting(key=catalog.PROMO_UPGRADE_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
    finally:
        session.close()
    catalog._PROMO_SWITCH["ts"] = 0.0
    return admin_upgrade_promo_state()


class RegionalPricingIn(BaseModel):
    enabled: bool
    pct: dict[str, int] | None = None


@app.get("/api/admin/regional-pricing", dependencies=[Depends(auth.require_admin)])
def admin_regional_pricing_state():
    """Ceny regionalne (PPP): wyłącznik, % progów i lista krajów w progach."""
    from . import ppp_data
    session = SessionLocal()
    try:
        ust = regional.ustawienia(session)
    finally:
        session.close()
    progi: dict[str, list[str]] = {t: [] for t in regional.PROGI}
    for iso in sorted(countries.BY_ISO):
        t = regional.prog_kraju(iso)
        if t in progi:
            progi[t].append(iso)
    return {"enabled": ust["on"], "pct": ust["pct"], "tiers": progi,
            "source": ppp_data.SOURCE, "data_date": ppp_data.GENERATED}


@app.post("/api/admin/regional-pricing", dependencies=[Depends(auth.require_admin)])
def admin_regional_pricing_set(payload: RegionalPricingIn):
    session = SessionLocal()
    try:
        regional.zapisz(session, payload.enabled, payload.pct)
    finally:
        session.close()
    return admin_regional_pricing_state()


class CryptoPayIn(BaseModel):
    enabled: bool
    address: str | None = None


@app.get("/api/admin/crypto-pay", dependencies=[Depends(auth.require_admin)])
def admin_crypto_pay_state():
    session = SessionLocal()
    try:
        ust = crypto_pay.ustawienia(session)
        nieprzypisane = (session.query(CryptoTransfer)
                         .filter(CryptoTransfer.status == "unmatched")
                         .order_by(CryptoTransfer.block_at.desc()).limit(50).all())
        return {"enabled": ust["on"], "address": ust["address"], "network": crypto_pay.SIEC,
                "unmatched": [{"tx": t.tx_id, "from": t.from_address, "amount": t.amount_usd,
                               "at": t.block_at.isoformat() + "Z"} for t in nieprzypisane]}
    finally:
        session.close()


@app.post("/api/admin/crypto-pay", dependencies=[Depends(auth.require_admin)])
def admin_crypto_pay_set(payload: CryptoPayIn):
    """Płatności USDT (TRC-20) w kasie: wyłącznik + adres portfela (tylko publiczny)."""
    session = SessionLocal()
    try:
        crypto_pay.zapisz(session, payload.enabled, payload.address)
    finally:
        session.close()
    return admin_crypto_pay_state()


class CryptoAssignIn(BaseModel):
    order_id: int


@app.post("/api/admin/crypto-transfers/{tx_id}/assign", dependencies=[Depends(auth.require_admin)])
async def admin_crypto_assign(tx_id: str, payload: CryptoAssignIn):
    """Nieprzypisana wpłata (zła kwota, spóźniona) → zamówienie; zakłada konto."""
    session = SessionLocal()
    try:
        o = crypto_pay.przypisz(session, tx_id, payload.order_id)
        wynik = {"paid": o.id}
    finally:
        session.close()
    await _kopnij_provisioning("crypto-assign")
    return wynik


@app.post("/api/admin/crypto-transfers/{tx_id}/dismiss", dependencies=[Depends(auth.require_admin)])
def admin_crypto_dismiss(tx_id: str):
    """Wpłata nie od klienta (np. własny przelew) — znika z listy, zostaje w bazie."""
    session = SessionLocal()
    try:
        t = session.get(CryptoTransfer, tx_id)
        if t is None:
            raise HTTPException(404, "Transfer not found")
        if t.status == "unmatched":
            t.status = "dismissed"
            session.commit()
        return {"tx": tx_id, "status": t.status}
    finally:
        session.close()


@app.get("/api/admin/bogo-promo", dependencies=[Depends(auth.require_admin)])
def admin_bogo_promo_state():
    session = SessionLocal()
    try:
        return {"enabled": billing.bogo_active(session)}
    finally:
        session.close()


@app.post("/api/admin/bogo-promo", dependencies=[Depends(auth.require_admin)])
def admin_bogo_promo_set(payload: BogoPromoIn):
    """Globalny włącznik Buy 1 Get 1 Free — przycisk w ustawieniach panelu.

    Działa od TERAZ w przód: stempluje nowe checkouty (`Order.bogo`), pokazuje
    pasek na stronach publicznych. Zamówień już wystawionych nie rusza w żadną
    stronę — klient z linkiem w ręku zachowuje to, co mu obiecano, a wyłączenie
    promocji niczego mu nie zabiera (patrz komentarz przy `Order.bogo`).
    """
    session = SessionLocal()
    try:
        row = session.get(AppSetting, billing.BOGO_KEY)
        if row is None:
            row = AppSetting(key=billing.BOGO_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        _BOGO_BAR_CACHE["ts"] = 0.0
        return {"enabled": payload.enabled}
    finally:
        session.close()


class FlashOfferIn(BaseModel):
    discount_pct: float
    scope: str = "all"                    # all | 2step | instant | keys
    plan_keys: list[str] | None = None    # tylko dla scope="keys"
    trader_id: int | None = None
    trader_email: str | None = None       # wygodniejsze w panelu niz id
    starts_at: str | None = None          # ISO; brak = od teraz
    ends_at: str = ""                     # ISO, wymagane, > now
    title: str | None = None
    single_use: bool = False
    send_email: bool = False
    send_push: bool = False
    email_template: str | None = None     # grafika maila (notify.CAMPAIGN_TEMPLATES)


class FlashOfferNotifyIn(BaseModel):
    send_email: bool = True
    send_push: bool = False


def _offer_plans_label(session, o: FlashOffer) -> str:
    """Ludzki opis zasięgu oferty — do maila, pusha i listy w panelu."""
    if o.scope == "2step":
        return "all 2-Step challenges"
    if o.scope == "instant":
        return "all Instant Funding challenges"
    if o.scope == "keys":
        keys = [k.strip() for k in (o.plan_keys or "").split(",") if k.strip()]
        prods = session.query(Product).filter(Product.key.in_(keys)).all()
        etykiety = {p.key: p.label for p in prods}
        return ", ".join(etykiety.get(k, k) for k in keys) or "selected challenges"
    return "all challenges"


def _offer_buy_url(o: FlashOffer) -> str:
    keys = [k.strip() for k in (o.plan_keys or "").split(",") if k.strip()]
    if o.scope == "keys" and len(keys) == 1:
        # `store()` czyta `?buy=` i otwiera modal zakupu od razu
        return f"/portal?view=store&buy={keys[0]}"
    return "/portal?view=store"


def _offer_blast(offer_id: int, email: bool, push_too: bool) -> dict:
    """Mail + push o ofercie. Wolane inline (imienna) albo z BackgroundTasks
    (globalna — wysylka do calej bazy nie moze trzymac requestu)."""
    session = SessionLocal()
    try:
        o = session.get(FlashOffer, offer_id)
        if o is None or offers.status(o) not in ("pending", "active"):
            return {"emailed": 0, "pushed": 0, "skipped_optout": 0}
        plans = _offer_plans_label(session, o)
        url = _offer_buy_url(o)
        ends = offers._aware(o.ends_at).strftime("%b %d, %H:%M UTC")
        title = o.title or f"Flash sale: {o.discount_pct:g}% off"
        body = f"{o.discount_pct:g}% off {plans} — ends {ends}."
        if o.trader_id is not None:
            traders = [session.get(Trader, o.trader_id)]
        else:
            # Konta wstrzymane po nalocie rejestracji nie dostają oferty do całej
            # bazy: jedno kliknięcie wysłałoby wtedy setki maili na adresy farmy.
            traders = (session.query(Trader)
                       .filter(Trader.is_admin == False,                     # noqa: E712
                               Trader.signup_hold.isnot(True)).all())
        emailed = pushed = skipped = 0
        for tr in traders:
            if tr is None or not tr.email:
                continue
            if push_too or email:
                push._center_row(session, tr.id, "flash_offer", title, body, url)
                session.commit()
            if push_too:
                push.send_to_trader(tr.id, title, body, url=url, tag=f"flash_{o.id}")
                pushed += 1
            if email:
                # Bramke opt-out sprawdzamy TUTAJ, zeby zwrocic prawdziwe liczby —
                # notify.send tez by ja zastosowal, ale po cichu.
                if (tr.email.lower().endswith("@imported.local")
                        or not notify._email_allowed("flash_offer", tr.email)):
                    skipped += 1
                    continue
                notify.send("flash_offer", tr.email, {
                    "name": tr.first_name or tr.full_name or "trader",
                    "title": o.title, "pct": o.discount_pct,
                    "plans": plans, "ends": ends,
                    "url": f"{settings.app_base_url}{url}",
                    "unsubscribe_url": _unsub_url(tr.id),
                    "template": o.email_template or "flash-sale",
                    "ends_ts": int(offers._aware(o.ends_at).timestamp()),
                })
                emailed += 1
        return {"emailed": emailed, "pushed": pushed, "skipped_optout": skipped}
    finally:
        session.close()


def _offer_admin_dict(session, o: FlashOffer, statystyki: dict | None = None) -> dict:
    d = offers.offer_dict(o)
    d["plans_label"] = _offer_plans_label(session, o)
    if o.trader_id is not None:
        tr = session.get(Trader, o.trader_id)
        d["trader_email"] = tr.email if tr else None
    else:
        d["trader_email"] = None
    kupione = (statystyki or {}).get(o.id, (0, 0.0))
    d["bought"], d["revenue_usd"] = kupione[0], round(kupione[1], 2)
    return d


@app.get("/api/admin/offers", dependencies=[Depends(auth.require_admin)])
def admin_offers_list():
    session = SessionLocal()
    try:
        rows = session.query(FlashOffer).order_by(FlashOffer.id.desc()).all()
        statystyki = {oid: (int(n), float(suma or 0)) for oid, n, suma in
                      (session.query(Order.flash_offer_id, func.count(Order.id),
                                     func.sum(Order.amount_usd))
                       .filter(Order.flash_offer_id != None,                 # noqa: E711
                               Order.status == "paid")
                       .group_by(Order.flash_offer_id).all())}
        return {"offers": [_offer_admin_dict(session, o, statystyki) for o in rows]}
    finally:
        session.close()


@app.post("/api/admin/offers", dependencies=[Depends(auth.require_admin)])
def admin_offer_create(payload: FlashOfferIn, background: BackgroundTasks):
    session = SessionLocal()
    try:
        if not (0 < payload.discount_pct <= 90):
            raise HTTPException(400, "Discount must be between 0 and 90 percent")
        if payload.scope not in ("all", "2step", "instant", "keys"):
            raise HTTPException(400, "Unknown scope")
        keys_csv = None
        if payload.scope == "keys":
            keys = [k.strip() for k in (payload.plan_keys or []) if k.strip()]
            if not keys:
                raise HTTPException(400, "Pick at least one plan for this offer")
            znane = {p.key for p in session.query(Product).filter(Product.key.in_(keys)).all()}
            obce = [k for k in keys if k not in znane]
            if obce:
                raise HTTPException(400, f"Unknown plan keys: {', '.join(obce)}")
            keys_csv = ",".join(keys)
        trader = None
        if payload.trader_email and payload.trader_id is None:
            trader = (session.query(Trader)
                      .filter(Trader.email == payload.trader_email.strip().lower()).first())
            if trader is None:
                raise HTTPException(404, "No trader with that e-mail")
        elif payload.trader_id is not None:
            trader = session.get(Trader, payload.trader_id)
            if trader is None:
                raise HTTPException(404, "Trader not found")
        try:
            ends = datetime.fromisoformat((payload.ends_at or "").replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(400, "Invalid end date")
        if ends.tzinfo is None:
            ends = ends.replace(tzinfo=timezone.utc)
        if ends <= datetime.now(timezone.utc):
            raise HTTPException(400, "The offer would already be over — pick a future end date")
        starts = None
        if payload.starts_at:
            try:
                starts = datetime.fromisoformat(payload.starts_at.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(400, "Invalid start date")
            if starts.tzinfo is None:
                starts = starts.replace(tzinfo=timezone.utc)
            if starts >= ends:
                raise HTTPException(400, "The offer must start before it ends")
        # Globalna jednorazowa to wyscig „kto pierwszy" — wymuszamy False.
        single_use = bool(payload.single_use) and trader is not None
        o = FlashOffer(discount_pct=round(float(payload.discount_pct), 2),
                       trader_id=(trader.id if trader else None),
                       scope=payload.scope, plan_keys=keys_csv,
                       title=(payload.title or "").strip()[:120] or None,
                       starts_at=(starts.replace(tzinfo=None) if starts else None),
                       ends_at=ends.replace(tzinfo=None),
                       single_use=single_use,
                       email_template=(payload.email_template if payload.email_template in notify.CAMPAIGN_TEMPLATES
                                       else None))
        session.add(o)
        session.commit()
        wynik = {"emailed": 0, "pushed": 0, "skipped_optout": 0}
        if payload.send_email or payload.send_push:
            if trader is not None:
                wynik = _offer_blast(o.id, payload.send_email, payload.send_push)
            else:
                # globalna: kilka tysiecy traderow — wysylka w tle, po odpowiedzi
                background.add_task(_offer_blast, o.id, payload.send_email, payload.send_push)
                wynik = {"queued": True}
        return {**_offer_admin_dict(session, o), **wynik}
    finally:
        session.close()


@app.post("/api/admin/offers/{offer_id}/cancel", dependencies=[Depends(auth.require_admin)])
def admin_offer_cancel(offer_id: int):
    session = SessionLocal()
    try:
        o = session.get(FlashOffer, offer_id)
        if o is None:
            raise HTTPException(404, "Offer not found")
        if o.cancelled_at is None:
            o.cancelled_at = datetime.now(timezone.utc).replace(tzinfo=None)
            session.commit()
        return _offer_admin_dict(session, o)
    finally:
        session.close()


@app.post("/api/admin/offers/{offer_id}/notify", dependencies=[Depends(auth.require_admin)])
def admin_offer_notify(offer_id: int, payload: FlashOfferNotifyIn, background: BackgroundTasks):
    """Dosyłka powiadomień o już wystawionej ofercie (np. mail poszedł bez pusha)."""
    session = SessionLocal()
    try:
        o = session.get(FlashOffer, offer_id)
        if o is None:
            raise HTTPException(404, "Offer not found")
        if offers.status(o) not in ("pending", "active"):
            raise HTTPException(400, "This offer is no longer live")
        if o.trader_id is not None:
            return _offer_blast(o.id, payload.send_email, payload.send_push)
        background.add_task(_offer_blast, o.id, payload.send_email, payload.send_push)
        return {"queued": True}
    finally:
        session.close()


class OrderBogoIn(BaseModel):
    bogo: bool


@app.post("/api/admin/orders/{order_id}/bogo", dependencies=[Depends(auth.require_admin)])
def admin_order_bogo(order_id: int, payload: OrderBogoIn):
    """Decyzja per zamówienie: czy po opłaceniu dorzucamy drugie konto (BOGO).

    Tylko na nieopłaconych — opłacone przeszło już przez provisioning i ten
    przełącznik niczego by nie zrobił, a w panelu wyglądałby, jakby robił.
    """
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        if o.status == "paid":
            raise HTTPException(400, "Order is already paid — grant the second account manually")
        o.bogo = payload.bogo
        session.commit()
        return {"id": o.id, "bogo": bool(o.bogo)}
    finally:
        session.close()


@app.get("/api/admin/partner-terms", dependencies=[Depends(auth.require_admin)])
def admin_partner_terms():
    """Procent rabatu z umowy partnerskiej — jedyna rzecz, której panel nie wie.

    Kwotę liczy sobie potem sam, żeby admin zobaczył cenę ZANIM kliknie „utwórz";
    cena, która zmienia się po fakcie, to przy pieniądzach zła niespodzianka.
    Zero znaczy „nie ma umowy" i okno zamówienia nie proponuje wtedy tej opcji.
    """
    return {"discount_pct": settings.partner_discount_pct}


@app.post("/api/admin/orders/{order_id}/pay-link", dependencies=[Depends(auth.require_admin)])
def admin_order_pay_link(order_id: int, request: Request):
    """Link do zapłaty kartą za konkretne zamówienie — do wysłania na Telegramie.

    Prowadzi na NASZĄ stronę (/pay/<token>), nie na goły adres Stripe'a: sesja
    kasy powstaje dopiero po kliknięciu, więc link nie wygasa po 24 h, klient
    widzi markę i kwotę przed zapłatą, a `stripe_session_id` przy zamówieniu
    dalej pilnuje webhooka. Token jest stały — ten sam przycisk daje ten sam
    adres, więc wysłanie go drugi raz niczego nie unieważnia.

    Gdy ustawione jest `PARTNER_PAY_BASE_URL`, wraca DODATKOWO ten sam token na
    domenie partnera — panel każe wtedy wybrać, którą stroną klient ma iść.
    Wyboru nie robimy za admina: to on wie, skąd ten człowiek przyszedł, a
    wysłanie klientowi partnera linku z naszą marką jest właśnie tym błędem,
    przed którym ten wybór ma chronić.
    """
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        if o.status == "paid":
            raise HTTPException(400, "This order is already paid")
        if not o.pay_token:
            o.pay_token = secrets.token_urlsafe(16)[:32]
            session.commit()
        odp = {"id": o.id, "url": f"{_public_base(request)}/pay/{o.pay_token}"}
        if baza := settings.partner_pay_base_url:
            odp["partner_url"] = f"{baza}/pay/{o.pay_token}"
        return odp
    finally:
        session.close()


class OrderFlagIn(BaseModel):
    flag: str = ""
    payment_address: str | None = None
    payment_network: str | None = None


@app.post("/api/admin/orders/{order_id}/flag", dependencies=[Depends(auth.require_admin)])
def admin_flag_order(order_id: int, payload: OrderFlagIn):
    """Ręczna flaga płatności — np. „czekam na przelew crypto"."""
    if payload.flag not in ("", "awaiting_crypto"):
        raise HTTPException(400, "Unknown flag")
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        poprzednia = o.flag
        o.flag = payload.flag or None
        _zapisz_adres_wplaty(o, payload.payment_address, payload.payment_network)
        session.commit()
        # Instrukcja wpłaty leci przy WEJŚCIU we flagę, nie przy każdym zapisie:
        # drugie kliknięcie tego samego przycisku nie ma wysyłać klientowi
        # drugiego maila o tej samej należności. Opłaconego zamówienia to nie
        # dotyczy — tam nie ma na co czekać.
        mail = bool(o.flag == "awaiting_crypto" and poprzednia != "awaiting_crypto"
                    and o.status == "pending"
                    and _mail_oczekujemy_na_platnosc(session, o))
        return {"id": o.id, "flag": o.flag, "emailed": mail,
                "payment_details": bool(o.payment_address or settings.crypto_wallet)}
    finally:
        session.close()


@app.post("/api/admin/orders/{order_id}/mark-paid", dependencies=[Depends(auth.require_admin)])
async def admin_mark_order_paid(order_id: int):
    """Ręczne domknięcie płatności (crypto/przelew poza Stripe).

    Ta sama ścieżka co webhook Stripe i mock — provisioning tworzy konto,
    ustawia status/paid_at, zdejmuje kredyty i wysyła traderowi poświadczenia."""
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        if o.status == "paid":
            return {"already": True, "account_id": o.account_id}
        acc = provisioning.create_account_from_order(session, o, notify_admin=False)
        # Provisioning mógł właśnie oflagować zamówienie (BOGO grant nie wyszedł,
        # kredyty bez pokrycia) — tych flag nie wolno tu zetrzeć, to jedyny
        # trwały ślad dla admina.
        grant_failed = o.flag == "bogo_grant_failed"
        if o.flag not in ("bogo_grant_failed", "credits_shortfall"):
            o.flag = None
        o.fail_reason = None      # recovery: płatność jednak doszła
        session.commit()
        wynik = {"paid": o.id, "account_id": acc.id,
                 "bogo": bool(getattr(o, "bogo", False)),
                 "bogo_grant_ok": bool(getattr(o, "bogo", False)) and not grant_failed}
    finally:
        session.close()
    # Przy realnym MT5 konto wychodzi stąd w 'provisioning', a mail z poświadczeniami
    # dopiero przy przydziale rachunku — bez tego kopnięcia klient czekałby na dzienny
    # cron i admin słusznie zgłaszał „oznaczyłem paid i nie przyszedł mail".
    try:
        await poller.provision_kickoff()
    except Exception as e:  # najbliższy tick i tak dokończy
        print(f"[mark-paid] natychmiastowy provisioning nie wyszedł: {e}")
    return wynik


class OrderFailIn(BaseModel):
    reason: str | None = None


@app.post("/api/admin/orders/{order_id}/mark-failed", dependencies=[Depends(auth.require_admin)])
def admin_mark_order_failed(order_id: int, payload: OrderFailIn):
    """Ręczne ubicie nieopłaconego zamówienia (przelew nie doszedł, duplikat…).

    Zapłaconych nie ruszamy — mają już konto; odwrót w drugą stronę robi
    Mark paid, które czyści powód. Powód zostaje w panelu przy statusie,
    trader nie dostaje maila."""
    session = SessionLocal()
    try:
        o = session.get(Order, order_id)
        if not o:
            raise HTTPException(404, "Order not found")
        if o.status == "paid":
            raise HTTPException(400, "Paid orders cannot be marked as failed")
        o.status = "failed"
        o.fail_reason = (payload.reason or "").strip()[:200] or None
        o.flag = None
        session.commit()
        return {"id": o.id, "status": o.status, "fail_reason": o.fail_reason}
    finally:
        session.close()


def _admin_id(authorization: str | None) -> int:
    """Kto patrzy na dzwonek: id konta admina albo 0 dla panelu na stałym tokenie.

    `auth.require_admin` tylko wpuszcza — nie mówi, kto wszedł — a stan
    dzwonka (przeczytane, usunięte) jest per człowiek."""
    if authorization and authorization.lower().startswith("bearer "):
        return auth.parse_token(authorization.split(" ", 1)[1].strip()) or 0
    return 0


def _naiwny_utc(dt: datetime) -> datetime:
    """Porównywalna data: część kolumn wraca z bazy ze strefą, część bez."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


INBOX_MARKI_LIMIT = 3000
# Rodzaje zdarzeń leada, które są wiadomością WYSŁANĄ przez dział.
INBOX_WYSLANE = ("email", "sms", "telegram")


class InboxMarkIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=500)
    read: bool | None = None
    hidden: bool | None = None


@app.post("/api/admin/inbox/mark", dependencies=[Depends(auth.require_admin)])
def admin_inbox_mark(payload: InboxMarkIn,
                     authorization: str | None = Header(default=None)):
    """Przeczytane / nieprzeczytane / usunięte / przywrócone — dla listy pozycji.

    Jedno wywołanie na całą paczkę, bo panel oznacza hurtem („Mark all read",
    zaznaczenie w trybie Edit, cały stos zdarzeń jednego leada)."""
    kto = _admin_id(authorization)
    ids = sorted({i.strip()[:40] for i in payload.ids if i and i.strip() and i.strip() != "*"})
    if not ids or (payload.read is None and payload.hidden is None):
        return {"ok": True, "changed": 0}
    session = SessionLocal()
    try:
        teraz = datetime.now(timezone.utc)
        istniejace = {m.item_id: m for m in session.query(AdminInboxMark)
                      .filter(AdminInboxMark.admin_id == kto,
                              AdminInboxMark.item_id.in_(ids)).all()}
        for item_id in ids:
            m = istniejace.get(item_id)
            if m is None:
                m = AdminInboxMark(admin_id=kto, item_id=item_id, hidden=False)
                session.add(m)
            if payload.read is not None:
                m.read = payload.read
            if payload.hidden is not None:
                m.hidden = payload.hidden
            m.updated_at = teraz
        session.commit()
        # Pozycje dzwonka żyją tygodniami, nie latami: najstarsze oznaczenia
        # dotyczą rzeczy, które dawno wypadły z listy, więc je przycinamy.
        nadmiar = (session.query(AdminInboxMark.id)
                   .filter(AdminInboxMark.admin_id == kto, AdminInboxMark.item_id != "*",
                           ~AdminInboxMark.item_id.like("clear:%"))
                   .order_by(AdminInboxMark.updated_at.desc())
                   .offset(INBOX_MARKI_LIMIT).all())
        if nadmiar:
            session.query(AdminInboxMark).filter(
                AdminInboxMark.id.in_([n.id for n in nadmiar])).delete(synchronize_session=False)
            session.commit()
        return {"ok": True, "changed": len(ids)}
    finally:
        session.close()


INBOX_KATEGORIE = ("all", "leads", "free", "prop")


def _kat_inbox(i: dict) -> str:
    """Ta sama kategoria co zakładka dzwonka w panelu (`npCat`)."""
    if i["type"] != "lead":
        return "prop"
    return "free" if i.get("desk") == "free" else "leads"


class InboxClearIn(BaseModel):
    cat: Literal["all", "leads", "free", "prop"]
    before: str | None = Field(default=None, max_length=40)


@app.post("/api/admin/inbox/clear", dependencies=[Depends(auth.require_admin)])
def admin_inbox_clear(payload: InboxClearIn,
                      authorization: str | None = Header(default=None)):
    """„Delete all" w zakładce dzwonka: granica czasu zamiast listy id.

    Samo ukrycie widocznych id nie czyściło dzwonka — na ich miejsce wjeżdżały
    starsze pozycje, które dotąd wypadały poza limit, i wyglądało to jak powrót
    usuniętych. Znacznik `clear:<kategoria>` ukrywa wszystko w kategorii do
    `before` (najnowsza pozycja, którą admin widział — nie „teraz", bo to, co
    przyszło w 5 s okna Undo, jeszcze go nie widziało). Granica nigdy się nie
    cofa."""
    kto = _admin_id(authorization)
    granica = _naiwny_utc(datetime.now(timezone.utc))
    if payload.before:
        try:
            granica = min(granica, _naiwny_utc(datetime.fromisoformat(payload.before.replace("Z", "+00:00"))))
        except ValueError:
            pass
    klucz = f"clear:{payload.cat}"
    session = SessionLocal()
    try:
        m = (session.query(AdminInboxMark)
             .filter(AdminInboxMark.admin_id == kto, AdminInboxMark.item_id == klucz).first())
        if m is None:
            session.add(AdminInboxMark(admin_id=kto, item_id=klucz, hidden=True, updated_at=granica))
        elif _naiwny_utc(m.updated_at) < granica:
            m.updated_at = granica
        session.commit()
        return {"ok": True, "cat": payload.cat, "before": granica.isoformat()}
    finally:
        session.close()


@app.get("/api/admin/inbox", dependencies=[Depends(auth.require_admin)])
def admin_inbox(authorization: str | None = Header(default=None)):
    """Dzwonek w panelu: ostatnie „coś przyszło" ze wszystkich kolejek.

    Agregacja z istniejących tabel (bez osobnej tabeli powiadomień admina).
    Każda pozycja ma stabilne `id`, `kind` (rodzaj zdarzenia — panel dobiera
    po nim ikonę), `ref` (id obiektu, który otwiera klik: bilet, wniosek,
    zamówienie, trader z KYC) i `read`. Przeczytane i usunięte trzyma `admin_inbox_marks`,
    per admin — usunięta pozycja nie wraca przy następnym odświeżeniu."""
    kto = _admin_id(authorization)
    session = SessionLocal()
    try:
        _zespol_widziany(session)   # dzwonek odpytywany cyklicznie = ktoś siedzi w panelu
        marki = {m.item_id: m for m in session.query(AdminInboxMark)
                 .filter(AdminInboxMark.admin_id == kto).all()}
        # Usunięte wypadają JUŻ w zapytaniu: dawniej limit (25/10/60) liczył
        # się razem z nimi, więc usuwanie opróżniało dzwonek, a starsze
        # pozycje dosuwały się dopiero po odświeżeniu.
        ukryte: dict[str, list[int]] = {}
        for k, m in marki.items():
            pre, _, num = k.partition(":")
            if m.hidden and num.isdigit():
                ukryte.setdefault(pre, []).append(int(num))

        def bez_ukrytych(q, kol, pre):
            return q.filter(~kol.in_(ukryte[pre])) if ukryte.get(pre) else q

        zamowienia = bez_ukrytych(session.query(Order), Order.id, "order") \
            .order_by(Order.id.desc()).limit(25).all()
        kyc = (session.query(Trader).filter(Trader.kyc_status == "pending")
               .order_by(Trader.kyc_submitted_at.desc().nullslast()).limit(10).all())
        wnioski = (bez_ukrytych(session.query(PayoutRequest), PayoutRequest.id, "payout")
                   .filter(PayoutRequest.status.in_(("review", "pending")))
                   .order_by(PayoutRequest.id.desc()).limit(10).all())
        # Wiadomości supportu NIE idą do dzwonka: mają własny dymek czatu w panelu
        # (plakietka z liczbą rozmów czekających, /api/admin/support/chats).
        # Dzwonek odpytuje panel cyklicznie, wiec maile bierzemy jednym zapytaniem
        # po wszystkich kolejkach naraz zamiast dokladac round-trip na wiersz.
        maile = _maile_traderow(session, [o.trader_id for o in zamowienia]
                                + [r.trader_id for r in wnioski])

        def email_of(tid: int) -> str:
            return maile.get(tid) or "?"

        items = []
        for o in zamowienia:
            items.append({"id": f"order:{o.id}", "kind": "order", "ref": o.id,
                          "type": "order", "ts": (o.paid_at or o.created_at).isoformat(),
                          "title": f"Order #{o.id} · {o.product_key} · {o.status}",
                          "body": email_of(o.trader_id), "view": "orders"})
        for t in kyc:
            if t.kyc_submitted_at:
                items.append({"id": f"kyc:{t.id}:{int(t.kyc_submitted_at.timestamp())}",
                              "kind": "kyc", "ref": t.id,
                              "type": "kyc", "ts": t.kyc_submitted_at.isoformat(),
                              "title": f"KYC pending · {t.kyc_fullname or t.email}",
                              "body": t.email, "view": "kyc"})
        for pr in wnioski:
            # Ten sam wniosek wraca do admina dwa razy (przegląd, potem wysyłka),
            # więc krok 1 ma własne id — przeczytany przegląd nie gasi wysyłki.
            przeglad = pr.status == "review"
            items.append({"id": f"payout:{pr.id}" + (":review" if przeglad else ""),
                          "kind": "payout", "ref": pr.id,
                          "type": "payout", "ts": pr.ts.isoformat(),
                          "title": ("Payout request to review" if przeglad
                                    else f"Payout request ${pr.trader_share:,.2f}"),
                          "body": email_of(pr.trader_id), "view": "payouts"})
        # Leady tą samą listą co reszta kolejek: historia zdarzeń już istnieje
        # (lead_events), więc dzwonek tylko ją czyta. `lead_id` pozwala frontowi
        # otworzyć od razu kartę leada zamiast gołej zakładki.
        # Wiadomości WYSŁANE przez dział (mail, SMS, Telegram z panelu) to
        # własna akcja admina, nie nowina — domyślnie nie trafiają do dzwonka
        # i nie zjadają budżetu 30 pozycji. Włącznik: Settings dzwonka →
        # „Messages you sent" (ui_prefs.inbox.sent).
        pokaz_wyslane = False
        if kto:
            ja = session.get(Trader, kto)
            try:
                pokaz_wyslane = (json.loads((ja.ui_prefs if ja else None) or "{}")
                                 .get("inbox") or {}).get("sent") is True
            except ValueError:
                pokaz_wyslane = False
        q_zd = session.query(LeadEvent, Lead).join(Lead, Lead.id == LeadEvent.lead_id)
        if not pokaz_wyslane:
            q_zd = q_zd.filter(~LeadEvent.kind.in_(INBOX_WYSLANE))
        q_zd = bez_ukrytych(q_zd, LeadEvent.id, "lead")
        zdarzenia_leadow = q_zd.order_by(LeadEvent.id.desc()).limit(60).all()
        for z, l in zdarzenia_leadow:
            kto_lead = l.name or l.email
            tytul = {
                "applied": f"New lead: {kto_lead}",
                "claim": f"Lead {kto_lead}",
                "status": f"Lead {kto_lead}",
                "tier": f"Lead {kto_lead}",
                "bought": f"Lead {kto_lead}",
                "reminder": f"Follow-up: {kto_lead}",
            }.get(z.kind, f"Lead {kto_lead}")
            items.append({"id": f"lead:{z.id}", "kind": z.kind, "who": kto_lead,
                          "actor": z.actor or "",
                          "type": "lead", "ts": z.created_at.isoformat(),
                          "title": tytul,
                          "body": (z.detail or z.kind)[:120], "view": "leads",
                          "lead_id": l.id,
                          # Kategoria dzwonka = reguła free z całego panelu (lejek albo
                          # tani kraj z IP/telefonu zgłoszenia), nie sam lejek.
                          "desk": "free" if origin.pochodzenie_leada(l).free else "leads"})
        items.sort(key=lambda i: i["ts"], reverse=True)

        znak = marki.get("*")
        if znak is None:
            # Pierwsze otwarcie: to, co już leży w kolejkach, nie jest „nowe".
            znak = AdminInboxMark(admin_id=kto, item_id="*", read=True, hidden=False,
                                  updated_at=datetime.now(timezone.utc))
            session.add(znak)
            session.commit()
        granica = _naiwny_utc(znak.updated_at)
        wyczyszczone = {k[6:]: _naiwny_utc(m.updated_at) for k, m in marki.items()
                        if k.startswith("clear:")}
        widoczne = []
        for i in items:
            m = marki.get(i["id"])
            if m is not None and m.hidden:
                continue
            g = [wyczyszczone[k] for k in ("all", _kat_inbox(i)) if k in wyczyszczone]
            if g and _naiwny_utc(datetime.fromisoformat(i["ts"])) <= max(g):
                continue
            if m is not None and m.read is not None:
                i["read"] = bool(m.read)
            else:
                i["read"] = _naiwny_utc(datetime.fromisoformat(i["ts"])) <= granica
            widoczne.append(i)
        items = widoczne
        # Budżet PER DESK, nie jeden na całość. Wspólne obcięcie po czasie
        # znaczyło, że seria zdarzeń o leadach wypychała z dzwonka wszystkie
        # zamówienia — i że liczba przy każdym polu mówiła o obcięciu, a nie
        # o tym, ile naprawdę przyszło.
        budzet: dict[str, int] = {}
        wynik = []
        for i in items:
            k = i.get("desk") if i["type"] == "lead" else "prop"
            budzet[k] = budzet.get(k, 0) + 1
            if budzet[k] <= 30:
                wynik.append(i)
        return {"items": wynik}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  PULA kont MT5 (pre-provisioning) — zasilana przez admina                   #
# --------------------------------------------------------------------------- #
class NewPoolAccount(BaseModel):
    """Wpis do puli — dokładnie to, co admin ma pod ręką z panelu brokera."""
    platform_login: str
    platform_password: str
    platform_server: str
    account_size: float


@app.get("/api/admin/pool", dependencies=[Depends(auth.require_admin)])
def admin_pool_list():
    """Stan puli + zamówienia, które na nią czekają.

    Do każdego przydzielonego rachunku dokładamy tradera i datę — panel ma
    odpowiadać na pytanie „czyj jest ten rachunek MT5" bez grzebania w bazie.
    `waiting` to konta w statusie `provisioning`, czyli opłacone zamówienia, dla
    których w puli zabrakło rachunku danego rozmiaru.
    """
    session = SessionLocal()
    try:
        rows = session.query(PoolAccount).order_by(PoolAccount.id.desc()).all()
        traderzy = {t.id: t for t in session.query(Trader).all()}
        konta = {a.id: a for a in session.query(Account).all()}
        pula = []
        for p in rows:
            tr = traderzy.get(p.claimed_by_trader_id)
            acc = konta.get(p.claimed_by_account_id)
            pula.append({
                "id": p.id, "platform_login": p.platform_login,
                # Hasło jest potrzebne w panelu: wygenerowanych (simulated) nikt
                # nigdy nie widział, a to admin przekazuje je dalej. Panel i tak
                # jest za logowaniem administratora.
                "platform_password": p.platform_password,
                "platform_server": p.platform_server, "account_size": p.account_size,
                "claimed": p.claimed, "claimed_by_account_id": p.claimed_by_account_id,
                "claimed_at": p.claimed_at.isoformat() if p.claimed_at else None,
                "retired_reason": p.retired_reason, "simulated": bool(p.simulated),
                "trader_email": tr.email if tr else None,
                "trader_name": (tr.full_name if tr else None),
                "account_status": acc.status if acc else None,
                "account_phase": acc.phase if acc else None,
            })

        czekajace = []
        for a in (session.query(Account).filter(Account.status == "provisioning")
                  .order_by(Account.id).all()):
            tr = traderzy.get(a.trader_id)
            czekajace.append({
                "account_id": a.id, "account_size": a.initial_balance,
                "product_key": a.product_key,
                "trader_email": tr.email if tr else None,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            })
        mozna, powod = _generator_status()
        # Rozmiary bierzemy z katalogu, a nie z listy w kodzie panelu — inaczej po
        # dodaniu nowego planu admin mogłby wrzucić do puli rachunek wielkości,
        # której nikt nie kupi, i taki wpis nigdy by się nie przydzielił.
        rozmiary = sorted({p.account_size for p in
                           session.query(Product).filter(Product.active == True).all()})  # noqa: E712
        return {"pool": pula, "waiting": czekajace, "sizes": rozmiary,
                "can_generate": mozna, "generate_hint": powod,
                "sim_fallback": provisioning.sim_fallback_enabled(session),
                "real_fallback": provisioning.real_fallback_enabled(session),
                "copytrading_real": provisioning.copytrading_real_enabled(session),
                # Bez tokenu przelacznik wyzej jest atrapa: konto dostanie
                # rachunek z puli, ale NIKT go nie podepnie pod MetaApi, wiec
                # silnik nie zobaczy z niego ani jednej liczby. Panel ma o tym
                # powiedziec wprost, zamiast pozwolic wlaczyc cos, co milczy.
                "metaapi_ready": bool(settings.metaapi_token),
                # Ile kont z dodatkiem czeka na podpiecie mimo dzialajacych
                # poswiadczen — to sa te, na ktorych silnik jest slepy.
                "copytrading_bez_metaapi": session.query(Account).filter(
                    Account.status.in_(["active", "funded"]),
                    Account.copytrading == True,                   # noqa: E712
                    Account.metaapi_account_id.is_(None)).count(),
                # Ile oplaconych kont czeka na realny rachunek. Zero przy
                # wlaczonym przelaczniku znaczy „nic nie wisi"; liczba wieksza
                # od zera to kolejka, ktora sama sie nie rozejdzie.
                "copytrading_waiting": session.query(Account).filter(
                    Account.status == "provisioning",
                    Account.copytrading == True).count()}
    finally:
        session.close()


class SimGenerateIn(BaseModel):
    """Ile SYMULOWANYCH wpisów dodać do puli i jakiego rozmiaru."""
    account_size: float
    count: int = 1


@app.post("/api/admin/pool/generate-simulated", dependencies=[Depends(auth.require_admin)])
async def admin_pool_generate_simulated(payload: SimGenerateIn):
    """Dodaje do puli wpisy z wygenerowanymi u nas poświadczeniami w formacie
    MetaQuotes-Demo. Za takim wpisem nie stoi żaden serwer — konto, które go
    dostanie, ma mt5_backed=False i ruch generuje mu Trade BOT, nie realny feed."""
    if payload.account_size <= 0:
        raise HTTPException(400, "Enter an account size")
    if not 1 <= payload.count <= 50:
        raise HTTPException(400, "Count must be between 1 and 50")
    session = SessionLocal()
    try:
        created = []
        for _ in range(payload.count):
            p = PoolAccount(platform_login=provisioning._gen_login(),
                            platform_password=provisioning._gen_password(),
                            platform_server=provisioning.SIM_SERVER,
                            account_size=payload.account_size, simulated=True)
            session.add(p)
            session.flush()
            created.append({"id": p.id, "platform_login": p.platform_login})
        session.commit()
    finally:
        session.close()
    # Jak przy ręcznym dosypaniu puli: czekające konta mają dostać poświadczenia
    # od razu, nie przy najbliższym cronie.
    try:
        await poller.provision_kickoff()
    except Exception as e:  # najbliższy tick i tak dokończy
        print(f"[pool] natychmiastowy provisioning nie wyszedł: {e}")
    return {"created": created}


class PayoutEngineIn(BaseModel):
    """Ustawienia Payout BOT-a. Wszystkie pola opcjonalne — panel zapisuje kartę
    w całości, ale przełącznik on/off woła ten sam endpoint z samym `enabled`."""
    enabled: bool | None = None
    win_from: int | None = None      # okno publikacji w godzinach US Eastern
    win_to: int | None = None
    lp_pct: float | None = None
    sizes: list[float] | None = None
    gross_min_pct: float | None = None
    gross_max_pct: float | None = None


@app.get("/api/admin/payout-engine", dependencies=[Depends(auth.require_admin)])
def admin_payout_engine():
    session = SessionLocal()
    try:
        cfg = payoutbot.ustawienia(session)
        czy, powod = payoutbot.nalezy_odpalic(session)
        wynik_row = session.get(AppSetting, payoutbot.KLUCZ_WYNIK)
        return {**cfg, "due": czy, "blocked_by": powod,
                # Wylosowana na dziś minuta publikacji — admin ma widzieć, na
                # którą godzinę silnik jest „uzbrojony", zamiast zgadywać.
                "today_slot": payoutbot.slot_dnia(cfg).strftime("%H:%M"),
                "timezone": payoutbot.NAZWA_STREFY,
                # Panel ma pokazać wprost, czego brakuje do publikacji — inaczej
                # admin włącza silnik i przez dobę nie wie, czemu kanał milczy.
                "telegram_ready": telegram.is_enabled(),
                "renderer_ready": certshot.is_enabled(),
                # Wynik OSTATNIEGO posta: "last run" bez tego mówi tylko, że
                # wypłata powstała — cicha porażka Telegrama wyglądała jak
                # „bot nie zadziałał" (kanał milczy, data się zgadza).
                "last_result": wynik_row.value if wynik_row else None}
    finally:
        session.close()


@app.post("/api/admin/payout-engine", dependencies=[Depends(auth.require_admin)])
def admin_payout_engine_save(payload: PayoutEngineIn):
    session = SessionLocal()
    try:
        try:
            return payoutbot.zapisz_ustawienia(session, **payload.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        session.close()


@app.post("/api/admin/payout-engine/run", dependencies=[Depends(auth.require_admin)])
def admin_payout_engine_run(request: Request):
    """Odpala silnik NATYCHMIAST, z pominięciem guardu godziny i dnia.

    Bez tego sprawdzenie konfiguracji (token bota, usługa zrzutu, wygląd posta)
    trwałoby dobę. Guard dnia i tak zostaje przestawiony, więc ręczny przebieg
    zastępuje dzisiejszy automatyczny, a nie dokłada się do niego.
    """
    session = SessionLocal()
    try:
        wynik = payoutbot.uruchom(session, force=True, base_url=_public_base(request))
        # Świeży certyfikat ma się pojawić na pasie od razu, a nie po minucie.
        _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return wynik
    finally:
        session.close()


class ReachIn(BaseModel):
    enabled: bool | None = None
    svc_reactions: int | None = None
    qty_reactions: int | None = None
    svc_views: int | None = None
    qty_views: int | None = None
    # „fixed" = stała ilość, „range" = losowo z [qty_x, qty_x_max] pod każdym postem
    qty_mode: Literal["fixed", "range"] | None = None
    qty_reactions_max: int | None = None
    qty_views_max: int | None = None
    min_balance: float | None = None


class ReachBoostIn(BaseModel):
    link: str
    # Ilości tylko na TEN jeden strzał; puste = jak dla kanału z linku.
    qty_reactions: int | None = None
    qty_views: int | None = None


class ReachChannelIn(BaseModel):
    username: str
    label: str | None = None
    on: bool = True
    # None = „jak globalnie". Zero jest osobną, legalną wartością.
    qty_reactions: int | None = None
    qty_views: int | None = None
    # Przełącznik przy kanale: stała liczba albo zakres [qty_x, qty_x_max].
    qty_mode: Literal["fixed", "range"] = "fixed"
    qty_reactions_max: int | None = None
    qty_views_max: int | None = None


class ReachChannelsIn(BaseModel):
    channels: list[ReachChannelIn]


class ChannelPostIn(BaseModel):
    channel: str = "mgmt"
    kind: str = "text"
    body: str = ""
    media_url: str | None = None
    proof: str = ""
    scheduled_for: datetime | None = None

    @field_validator("media_url")
    @classmethod
    def _tylko_http(cls, v):
        # Adres trafia do <img>/<iframe> w podgladzie panelu — `javascript:`
        # albo `data:` wykonalby kod w originie admina. Dozwolone: http(s)
        # i sciezka z tej samej domeny.
        v = (v or "").strip()
        if not v:
            return None
        if v.lower().startswith(("http://", "https://")) or (v.startswith("/") and not v.startswith("//")):
            return v
        raise ValueError("Media URL must start with https://")


class ScheduleIn(BaseModel):
    scheduled_for: datetime


def _post_dict(p: ChannelPost) -> dict:
    return {"id": p.id, "channel": p.channel, "kind": p.kind, "body": p.body,
            "media_url": p.media_url or "", "proof": p.proof or "",
            "status": p.status, "origin": p.origin or "panel",
            "scheduled_for": p.scheduled_for.isoformat() if p.scheduled_for else None,
            "published_at": p.published_at.isoformat() if p.published_at else None,
            "message_id": p.message_id, "post_url": p.post_url or "",
            "last_error": p.last_error or "", "created_by": p.created_by or "",
            "created_at": p.created_at.isoformat() if p.created_at else None,
            # Zapasowy adres wezwań dla podglądu (`tgLinkuj`), gdy post
            # nie wymienia admina — ten sam, którego użyje wysyłka.
            "cta_fallback": settings.sms_telegram_url or ""}


@app.get("/api/admin/channel-posts", dependencies=[Depends(auth.require_admin)])
def admin_channel_posts(channel: str | None = None, status: str | None = None):
    session = SessionLocal()
    try:
        q = session.query(ChannelPost)
        if channel:
            q = q.filter(ChannelPost.channel == channel)
        if status:
            q = q.filter(ChannelPost.status == status)
        # Zaplanowane najpierw i po terminie — kolejka ma się czytać jak plan,
        # a nie jak log. Reszta po dacie utworzenia, najnowsze u góry.
        wiersze = q.order_by(ChannelPost.status != "scheduled",
                             ChannelPost.scheduled_for.is_(None),
                             ChannelPost.scheduled_for,
                             ChannelPost.id.desc()).limit(300).all()
        return [_post_dict(p) for p in wiersze]
    finally:
        session.close()


@app.post("/api/admin/channel-posts", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_create(payload: ChannelPostIn):
    """Nowy post zawsze powstaje jako SZKIC.

    Nie da się utworzyć od razu zatwierdzonego: zatwierdzenie jest momentem,
    w którym człowiek bierze odpowiedzialność za treść, i musi być osobnym
    kliknięciem, a nie polem w formularzu.
    """
    if payload.channel not in contentbot.KANALY:
        raise HTTPException(400, f"Unknown channel: {payload.channel}")
    if payload.kind not in ("text", "photo", "video"):
        raise HTTPException(400, "kind must be text or photo")
    session = SessionLocal()
    try:
        p = ChannelPost(channel=payload.channel, kind=payload.kind,
                        body=payload.body or "", media_url=payload.media_url or None,
                        proof=(payload.proof or "").strip(), status="draft",
                        scheduled_for=payload.scheduled_for, origin="panel")
        session.add(p)
        session.commit()
        return _post_dict(p)
    finally:
        session.close()


@app.patch("/api/admin/channel-posts/{post_id}", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_edit(post_id: int, payload: ChannelPostIn):
    """Edycja cofa post do szkicu — zmieniona treść nie jest już tą zatwierdzoną.

    Post OPUBLIKOWANY to inny przypadek: nie ma czego cofać do szkicu, bo
    wiadomość już wisi na kanale. Edycja idzie wtedy PROSTO na Telegram
    (`editMessageText` / `editMessageCaption`) i dopiero po jego zgodzie do
    bazy — inaczej panel pokazywałby treść, której na kanale nie ma. Zmiana
    kanału, rodzaju czy grafiki opublikowanego posta to 409 z powodem: tego
    Telegram tą drogą nie robi, a udawanie, że zrobił, byłoby gorsze.
    """
    session = SessionLocal()
    try:
        p = session.get(ChannelPost, post_id)
        if not p:
            raise HTTPException(404, "Post not found")
        if p.status == "published":
            if payload.channel != p.channel or payload.kind != p.kind \
                    or (payload.media_url or None) != (p.media_url or None):
                raise HTTPException(409, "A published post can only have its text "
                                         "edited — channel, kind and graphic stay")
            tekst = payload.body or ""
            if tekst.strip() != (p.body or "").strip():
                if not p.message_id:
                    raise HTTPException(409, "This post has no Telegram message id "
                                             "— it cannot be edited from here")
                ok, powod = telegram.edit_content(contentbot.chat_id(p.channel),
                                                  p.message_id,
                                                  contentbot.dolinkuj(tekst),
                                                  kind=p.kind,
                                                  photo_url=p.media_url)
                if not ok:
                    raise HTTPException(502, f"Telegram refused the edit: {powod}")
                # Kopia na nowym kanale dostaje tę samą poprawkę (panel Telegram → lustra).
                tgpanel.edycja_po_publikacji(session, {"id": contentbot.chat_id(p.channel)},
                                             p.message_id, contentbot.dolinkuj(tekst),
                                             podpis=p.kind != "text")
                p.body = tekst
                p.updated_at = datetime.now(timezone.utc)
                session.commit()
            return _post_dict(p)
        p.channel, p.kind = payload.channel, payload.kind
        p.body = payload.body or ""
        p.media_url = payload.media_url or None
        nowy_dowod = (payload.proof or "").strip()
        # Dowód `archive:` mówi „to przyszło wprost z archiwum i nikt tego nie
        # ruszał". Po zmianie treści przestaje być prawdziwy, więc znika — a post
        # wraca pod zwykłą regułę: liczba w tekście wymaga wskazanego źródła.
        if nowy_dowod.startswith("archive:") and (payload.body or "").strip() != (p.body or "").strip():
            nowy_dowod = ""
        p.proof = nowy_dowod
        p.scheduled_for = payload.scheduled_for
        p.status, p.last_error = "draft", ""
        p.updated_at = datetime.now(timezone.utc)
        session.commit()
        return _post_dict(p)
    finally:
        session.close()


@app.delete("/api/admin/channel-posts/{post_id}", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_delete(post_id: int, force: int = 0):
    """Kasuje post z kolejki — a OPUBLIKOWANY także z kanału.

    Do 2026-09 usunięcie opublikowanego posta znikało z panelu, a wiadomość
    wisiała na kanale dalej: panel kłamał, że jej nie ma. Teraz najpierw
    `deleteMessage`, potem wiersz. Odmowa Telegrama zostawia wiersz i wraca
    jako 502 z powodem; `?force=1` kasuje sam wiersz mimo odmowy — dla posta,
    który z kanału zniknął już inną drogą (ręcznie, z telefonu).
    """
    session = SessionLocal()
    try:
        p = session.get(ChannelPost, post_id)
        if not p:
            raise HTTPException(404, "Post not found")
        z_kanalu = False
        if p.status == "published" and p.message_id and not force:
            ok, powod = telegram.delete_content(contentbot.chat_id(p.channel), p.message_id)
            if not ok:
                raise HTTPException(502, f"Telegram refused to delete the post: {powod}. "
                                         "Remove it on Telegram first, or delete only the queue entry.")
            z_kanalu = True
        session.delete(p)
        session.commit()
        return {"ok": True, "id": post_id, "removed_from_channel": z_kanalu}
    finally:
        session.close()


@app.post("/api/admin/channel-posts/{post_id}/approve", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_approve(post_id: int):
    """Zatwierdzenie = człowiek potwierdza treść, a walidator jej twierdzenia.

    Odmowa wraca jako 400 z PEŁNYM zdaniem walidatora („statystyka wynosi dziś
    X, a post zakłada Y"), bo to informacja dla piszącego, a nie błąd
    techniczny do odnotowania w logu.
    """
    session = SessionLocal()
    try:
        p = session.get(ChannelPost, post_id)
        if not p:
            raise HTTPException(404, "Post not found")
        if p.status == "published":
            # Zatwierdzenie opublikowanego cofałoby go do „scheduled" i cron
            # wysłałby go DRUGI raz.
            raise HTTPException(409, "This post is already published")
        try:
            contentbot.waliduj(session, p)
        except contentbot.NieprawdziwyPost as e:
            raise HTTPException(400, str(e))
        # Post, ktory MA JUZ TERMIN, zatwierdzenie od razu uzbraja. Inaczej
        # zostawal w stanie „approved z data", ktory dla crona nie znaczy nic
        # (`wyslij_zaplanowane` bierze wylacznie `scheduled`), a w panelu
        # wyglada jak gotowy do wyjscia — termin widoczny, status zielony.
        # Dokladnie tak przepadly wszystkie posty odtworzone z archiwum:
        # przyszly z importu z data, czlowiek klikal Approve i nic sie nie
        # dzialo, bo drugi klik w Schedule nie wygladal na potrzebny.
        p.status = "scheduled" if p.scheduled_for else "approved"
        p.last_error = ""
        p.updated_at = datetime.now(timezone.utc)
        session.commit()
        return _post_dict(p)
    finally:
        session.close()


@app.post("/api/admin/channel-posts/{post_id}/schedule", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_schedule(post_id: int, payload: ScheduleIn):
    session = SessionLocal()
    try:
        p = session.get(ChannelPost, post_id)
        if not p:
            raise HTTPException(404, "Post not found")
        if p.status not in ("approved", "scheduled"):
            raise HTTPException(409, "Approve the post before scheduling it")
        p.status = "scheduled"
        p.scheduled_for = payload.scheduled_for
        p.updated_at = datetime.now(timezone.utc)
        session.commit()
        return _post_dict(p)
    finally:
        session.close()


@app.post("/api/admin/channel-posts/{post_id}/publish", dependencies=[Depends(auth.require_admin)])
def admin_channel_post_publish(post_id: int):
    """Publikacja natychmiastowa. Waliduje PONOWNIE, mimo zatwierdzenia."""
    session = SessionLocal()
    try:
        p = session.get(ChannelPost, post_id)
        if not p:
            raise HTTPException(404, "Post not found")
        if p.status == "published":
            raise HTTPException(409, "This post is already published")
        if p.status not in ("approved", "scheduled"):
            raise HTTPException(409, "Approve the post before publishing it")
        wynik = contentbot.opublikuj(session, p)
        if not wynik.get("posted"):
            raise HTTPException(502, wynik.get("reason") or "Telegram refused the post")
        return _post_dict(p)
    finally:
        session.close()


# Limit i rozpoznawanie formatu siedzą w `contentbot`, bo tej samej bramki
# używa import archiwum, kopiując zdjęcia starego kanału do bazy.
POST_MEDIA_MAX = contentbot.POST_MEDIA_MAX
wymiary_obrazka = contentbot.wymiary_obrazka


@app.post("/api/admin/post-media", dependencies=[Depends(auth.require_admin)])
async def admin_post_media_upload(file: UploadFile = File(...)):
    """Wgrywa grafikę do posta i oddaje jej publiczny adres.

    Nie przypina jej do żadnego posta — adres wraca do edytora, a zapisuje go
    zwykła edycja posta. Dzięki temu podmiana grafiki przechodzi przez tę samą
    bramkę co zmiana treści: post wraca do szkicu i trzeba go zatwierdzić.
    """
    dane = await file.read(POST_MEDIA_MAX + 1)
    if len(dane) > POST_MEDIA_MAX:
        raise HTTPException(413, "The image is over 5 MB — Telegram refuses photos "
                                 "sent by URL above that. Export it smaller.")
    info = wymiary_obrazka(dane)
    if not info:
        raise HTTPException(400, "Upload a PNG or JPG — other formats may reach "
                                 "the channel as a file instead of a photo.")
    mime, szer, wys = info
    # Limity Telegrama dla zdjęć: suma boków do 10 000 px, proporcje do 1:20.
    if not contentbot.zdjecie_ok(szer, wys):
        raise HTTPException(400, f"Telegram will not take a {szer}×{wys} photo "
                                 "(sides may add up to 10,000 px, ratio at most 1:20).")
    session = SessionLocal()
    try:
        m = PostMedia(token=secrets.token_urlsafe(18), mime=mime,
                      width=szer, height=wys, data=dane)
        session.add(m)
        session.commit()
        rozszerzenie = "png" if mime == "image/png" else "jpg"
        baza = (settings.app_base_url or "").rstrip("/")
        return {"url": f"{baza}/media/posts/{m.token}.{rozszerzenie}",
                "width": szer, "height": wys, "bytes": len(dane)}
    finally:
        session.close()


@app.get("/media/posts/{nazwa}")
def post_media(nazwa: str):
    """Publiczny plik grafiki posta — pobiera go Telegram przy publikacji."""
    token = nazwa.rsplit(".", 1)[0]
    session = SessionLocal()
    try:
        m = session.query(PostMedia).filter(PostMedia.token == token).one_or_none()
        if not m:
            raise HTTPException(404, "Not found")
        # Treść pod danym tokenem nigdy się nie zmienia — nowa grafika to nowy
        # token — więc cache może trzymać ją bez końca.
        return Response(content=m.data, media_type=m.mime,
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})
    finally:
        session.close()


class ArchiveImportIn(BaseModel):
    """Zawartość pliku `messages.json` z archiwum starego kanału.

    Plik wgrywa się z panelu, a NIE leży w tym repozytorium — jest publiczne,
    a to są treści partnera.
    """
    posts: list[dict]
    # Domyślnie co 24 h, bo tyle wynosił rytm starego kanału: 18 postów
    # w 18,5 dnia. Zakres 1–168 h, żeby dało się zagęścić albo rozrzedzić,
    # ale nie ustawić czegoś, co wysypie kanał w minutę.
    every_hours: int = 24
    start: datetime | None = None
    dry_run: bool = False


@app.post("/api/admin/archive/import", dependencies=[Depends(auth.require_admin)])
def admin_archive_import(payload: ArchiveImportIn):
    """Wrzuca archiwalne posty do kolejki, rozłożone w czasie.

    `dry_run` liczy, co by wpadło, i niczego nie zapisuje — panel pokazuje to
    przed potwierdzeniem, żeby nikt nie zaplanował osiemnastu postów w ciemno.

    Idempotentne: ponowne wgranie tego samego pliku nie zdubluje tego, co już
    wisi w kolejce (rozpoznaje po `origin`).
    """
    if not 1 <= payload.every_hours <= 168:
        raise HTTPException(400, "every_hours must be between 1 and 168")
    if not payload.posts:
        raise HTTPException(400, "The file has no posts")
    if payload.dry_run:
        return contentbot.podglad_archiwum(payload.posts)
    session = SessionLocal()
    try:
        return contentbot.importuj_archiwum(
            session, payload.posts, co_ile_godzin=payload.every_hours,
            start=payload.start)
    finally:
        session.close()


class TgPanelZmianaIn(BaseModel):
    action: str = Field(max_length=32)
    data: dict = Field(default_factory=dict)


class TgPanelKursorIn(BaseModel):
    next_id: int = Field(ge=1, le=10_000_000)


def _tgpanel_kto(authorization: str | None) -> str:
    """Podpis w historii zmian: mail konta admina albo „token" dla stałego tokenu."""
    aid = _admin_id(authorization)
    if not aid:
        return "admin token"
    session = SessionLocal()
    try:
        tr = session.get(Trader, aid)
        return (tr.email if tr else "") or f"admin #{aid}"
    finally:
        session.close()


@app.get("/api/admin/tg-panel", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel():
    """Boty, kanały, lustra, zmiany do zatwierdzenia i ostatnia weryfikacja."""
    session = SessionLocal()
    try:
        return {**tgpanel.widok(session), "webhook_url": _nasz_webhook()}
    finally:
        session.close()


@app.post("/api/admin/tg-panel/check", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_check():
    """Weryfikacja na żywo: getMe, webhook i uprawnienia każdego bota w każdym kanale."""
    session = SessionLocal()
    try:
        return tgpanel.sprawdz(session, _nasz_webhook())
    finally:
        session.close()


@app.post("/api/admin/tg-panel/changes", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_propose(payload: TgPanelZmianaIn, authorization: str | None = Header(default=None)):
    """Szkic zmiany — nic nie zmienia, dopóki ktoś go nie zatwierdzi."""
    session = SessionLocal()
    try:
        return tgpanel.zaproponuj(session, payload.action, payload.data,
                                  _tgpanel_kto(authorization))
    except tgpanel.ZlaZmiana as e:
        raise HTTPException(400, str(e))
    finally:
        session.close()


@app.post("/api/admin/tg-panel/changes/{zid}/{decyzja}", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_decide(zid: str, decyzja: Literal["approve", "reject"],
                         authorization: str | None = Header(default=None)):
    session = SessionLocal()
    try:
        return tgpanel.rozstrzygnij(session, zid, decyzja == "approve",
                                    _tgpanel_kto(authorization), _nasz_webhook())
    except tgpanel.ZlaZmiana as e:
        raise HTTPException(400, str(e))
    finally:
        session.close()


@app.post("/api/admin/tg-panel/channels/{klucz}/make-me-admin",
          dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_make_me_admin(klucz: str, authorization: str | None = Header(default=None)):
    """Prawa admina kanału dla zalogowanego admina — przez bota, który je ma.
    Konto Telegram bierzemy z parowania (Settings → Notifications), nie z formularza."""
    aid = _admin_id(authorization)
    session = SessionLocal()
    try:
        tr = session.get(Trader, aid) if aid else None
        if not (tr and tr.telegram_user_id):
            raise HTTPException(400, "Link your Telegram account first (Settings → Notifications → Telegram identity)")
        return tgpanel.zrob_adminem(session, klucz, tr.telegram_user_id)
    except tgpanel.ZlaZmiana as e:
        raise HTTPException(400, str(e))
    finally:
        session.close()


class TgAwansIn(BaseModel):
    user: str = Field(min_length=1, max_length=64)


@app.post("/api/admin/tg-panel/channels/{klucz}/promote",
          dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_promote(klucz: str, payload: TgAwansIn):
    """Admin kanału dla wskazanej osoby: numeryczne ID Telegrama albo @nick.

    Bot API nie zamienia cudzego @nicka na ID, więc nick musi należeć do konta
    sparowanego z panelem (Settings → Notifications). Kogo nie ma w kanale,
    ten dostaje jednorazowy link — awans po jego dołączeniu, drugim kliknięciem."""
    kto = payload.user.strip().replace("https://t.me/", "").replace("t.me/", "")
    session = SessionLocal()
    try:
        if kto.lstrip("-").isdigit():
            uid = kto
        else:
            nick = "@" + kto.lstrip("@")
            tr = (session.query(Trader)
                  .filter(func.lower(Trader.telegram_username) == nick.lower(),
                          Trader.telegram_user_id.isnot(None)).first())
            if not tr:
                raise HTTPException(400, (
                    f"{nick} is not linked to any panel account, and Telegram does not let bots "
                    "look up a user by @username. Ask them for their numeric ID "
                    "(e.g. from @userinfobot) and paste the number instead."))
            uid = tr.telegram_user_id
        return {**tgpanel.zrob_adminem(session, klucz, uid), "user_id": uid}
    except tgpanel.ZlaZmiana as e:
        raise HTTPException(400, str(e))
    finally:
        session.close()


@app.post("/api/admin/tg-panel/bots/{klucz}/webhook", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_webhook(klucz: str):
    """Kieruje webhook bota do nas — z jego sekretem i pełną listą update'ów."""
    session = SessionLocal()
    try:
        ok, powod = tgpanel.napraw_webhook(session, klucz, _nasz_webhook())
    finally:
        session.close()
    if not ok:
        raise HTTPException(400, powod or "Telegram refused")
    return {"ok": True}


@app.get("/api/admin/tg-panel/last-post", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_last_post(chat: str = ""):
    """Numer ostatniego posta publicznego kanału — podpowiedź zakresu historii."""
    return {"last": tgpanel.ostatni_post(chat[:80])}


@app.post("/api/admin/tg-panel/copies/{cid}/skip", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_skip(cid: int):
    session = SessionLocal()
    try:
        if not tgpanel.pomin_kopie(session, cid):
            raise HTTPException(404, "Not in the queue")
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/admin/tg-panel/mirrors/{mid}/cursor", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_cursor(mid: str, payload: TgPanelKursorIn):
    """Przestawia, od którego posta historia leci dalej (np. przeskok dziury)."""
    session = SessionLocal()
    try:
        if not tgpanel.przesun_historie(session, mid, payload.next_id):
            raise HTTPException(404, "Unknown mirror")
        return {"ok": True}
    finally:
        session.close()


@app.post("/api/admin/tg-panel/tick", dependencies=[Depends(auth.require_admin)])
def admin_tgpanel_tick():
    """Jeden przebieg luster na żądanie — rytm i blokada działają jak zawsze."""
    return _tgpanel_tick()


@app.get("/api/admin/telegram/handle", dependencies=[Depends(auth.require_admin)])
def admin_telegram_handle(h: str = ""):
    """Czy uchwyt prowadzi do konta — okno wiadomości pyta o to przy otwarciu,
    żeby „Open in Telegram" nie kończyło się w Telegramie na „użytkownik nie
    istnieje". Szczegóły w `telegram.sprawdz_uchwyt`."""
    uchwyt = h.strip().replace("https://t.me/", "").lstrip("@").split("?")[0]
    return {"handle": uchwyt, **telegram.sprawdz_uchwyt(uchwyt)}


@app.get("/api/admin/telegram/overview", dependencies=[Depends(auth.require_admin)])
def admin_telegram_overview():
    """Stan czatów, na które pisze SAMA aplikacja — po jednym wierszu na czat.

    Powstało po zamrożeniu konta we wrześniu 2026, którego objawem była cisza:
    bot stracił uprawnienia we wszystkich kanałach naraz, nic nie zgłosiło
    błędu, a posty po prostu przestały wychodzić.

    Pytamy `getChatMember` (przez `jest_adminem`), nie `getChat`. `getChat` na
    kanale PUBLICZNYM udaje się każdemu botowi, także takiemu bez żadnych
    uprawnień — odpowiedziałby „w porządku" na dokładnie tę awarię, którą ma
    wykrywać.

    Każdy czat sprawdzany jest TYM botem, który go obsługuje: darmowy czat ma
    własny token, więc pytanie botem głównym dotyczyłoby cudzych uprawnień.

    Nigdy nie rzuca — sprawdzenie zdrowia, które samo się wywraca, zabiera ze
    sobą całą zakładkę.
    """
    czaty = [
        ("payouts", "Payouts", settings.telegram_chat_id, "TELEGRAM_CHAT_ID",
         "Payout BOT publishes payout certificates here"),
        ("leads", "LEADS", settings.telegram_leads_chat_id, "TELEGRAM_LEADS_CHAT_ID",
         "Lead cards from the paid funnel"),
        ("free_leads", "LEADS — free funnel", settings.telegram_free_leads_chat_id,
         "TELEGRAM_FREE_LEADS_CHAT_ID", "Lead cards from the /freeaccount page"),
        # Te dwa czaty brakowalo tu od poczatku, a to wlasnie na nich cisza jest
        # najdrozsza: na mgmt wychodzi kolejka tresci, a track record edytuje
        # workflow spoza tej aplikacji. Bez wiersza w przegladzie panel nie mial
        # jak powiedziec, ze bot stracil tam uprawnienia.
        ("mgmt", "Account Management", settings.telegram_mgmt_chat_id,
         "TELEGRAM_MGMT_CHAT_ID", "The posting queue publishes here"),
        ("trackrecord", "Track Record", settings.telegram_trackrecord_chat_id,
         "TELEGRAM_TRACKRECORD_CHAT_ID", "Four posters refreshed in place"),
    ]
    def sprawdz_czat(klucz, czat):
        token = telegram.bot_token_czatu(czat) if czat else ""
        # Każdy czat w osobnym `try`: jeden padnięty odczyt nie ma prawa zabrać
        # całej listy.
        try:
            opis = telegram.chat_info(czat, token=token) if czat else {}
            admin = telegram.jest_adminem(czat, token=token) if czat else None
            nazwa_bota = telegram.bot_username(token=token) if token else ""
        except Exception as e:  # pragma: no cover - sieć
            print(f"[telegram] przeglad {klucz}: {e}")
            opis, admin, nazwa_bota = {}, None, ""
        return token, opis, admin, nazwa_bota

    # Równolegle: pięć czatów po dwa-trzy zapytania do Telegrama szło po kolei
    # i z Vercela potrafiło trwać ponad 20 s — dłużej, niż panel czeka, więc
    # karta Track Record znikała z zakładki co któreś wejście.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(czaty)) as pula:
        stany = list(pula.map(lambda c: sprawdz_czat(c[0], c[2]), czaty))

    out = []
    for (klucz, tytul, czat, zmienna, po_co), (token, opis, admin, nazwa_bota) in zip(czaty, stany):
        out.append({
            "key": klucz, "title": tytul, "purpose": po_co,
            "env": zmienna, "chat_id": czat,
            "configured": bool(token and czat),
            "bot_username": nazwa_bota,
            "bot_admin": admin,
            "chat_title": opis.get("title") or "",
            "handle": ("@" + opis["username"]) if opis.get("username") else "",
            # Czy ten czat obsługuje bot INNY niż główny — po tym widać, że
            # podział na boty faktycznie działa, a nie tylko jest ustawiony.
            "own_bot": bool(token and token != settings.telegram_bot_token),
            # Tylko dla track recordu — plakaty odswieza workflow poza ta aplikacja.
            "workflow_url": (settings.trackrecord_workflow_url
                             if klucz == "trackrecord" else ""),
            # Czy panel ma czym pociagnac za sznurek odswiezenia.
            "refresh_ready": bool(klucz == "trackrecord"
                                  and settings.trackrecord_deploy_hook),
        })
    return out


@app.get("/api/admin/reach", dependencies=[Depends(auth.require_admin)])
def admin_reach():
    """Konfiguracja Reach BOT-a plus saldo u dostawcy.

    Saldo jest odpytywane na żywo, bo to jedyna liczba, której admin nie ma
    skąd wziąć — a od niej zależy, czy jutrzejszy post w ogóle dostanie zasięg.
    """
    session = SessionLocal()
    try:
        cfg = reach.ustawienia(session)
        # Cennik dostawcy ma ~1,5 MB, więc normalnie odświeża go dobowy tick.
        # Tutaj ciągniemy go RAZ, dopóki stawek nie ma — inaczej panel do
        # pierwszego ticku pokazywałby zgadywany koszt posta.
        # Nazwa usługi jest tu równie ważna co stawka: po niej widać, czy
        # zamawiamy wariant "Positive", więc brak nazwy też wymusza pobranie.
        if reach.is_enabled() and (cfg.get("cost_from") != "provider"
                                   or not cfg.get("name_reactions")):
            try:
                reach.odswiez_cennik(session)
                cfg = reach.ustawienia(session)
            except Exception as e:  # pragma: no cover - sieć
                print(f"[reach] cennik nie odświeżony: {e}")
        stan = reach.saldo_z_ustawien(session) if reach.is_enabled() else {"error": "not configured"}
        # Status per kanał: bez uprawnień admina Telegram nie przysyła postów,
        # więc automat po cichu nic nie robi — panel ma to powiedzieć wprost.
        lista = []
        for k in reach.kanaly(session):
            lista.append({**k, "bot_admin": telegram.jest_adminem("@" + k["username"])})
        return {**cfg, "provider_ready": reach.is_enabled(), "balance": stan,
                "channels": lista, "bot_username": telegram.bot_username(),
                "webhook": _reach_webhook_stan(), "scan_every_min": reach.SKAN_CO_MIN}
    finally:
        session.close()


@app.post("/api/admin/reach", dependencies=[Depends(auth.require_admin)])
def admin_reach_save(payload: ReachIn):
    session = SessionLocal()
    try:
        try:
            return reach.zapisz_ustawienia(session, **payload.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        session.close()


WEBHOOK_SCIEZKA = "/api/telegram/webhook"


def _bez_www(url: str) -> str:
    """`https://www.x.com/a/` → `x.com/a` — do porównania adresów webhooka."""
    s = (url or "").strip().lower().split("://", 1)[-1].rstrip("/")
    return s[4:] if s.startswith("www.") else s


def _nasz_webhook() -> str:
    """Adres webhooka BEZ „www.": Vercel odsyła www.protradersfunding.com 307
    na domenę główną, a Telegram przekierowań nie śledzi — webhook na www
    wygląda na ustawiony, a żaden update nie dochodzi do funkcji."""
    baza = settings.app_base_url.rstrip("/").replace("://www.", "://", 1)
    return baza + WEBHOOK_SCIEZKA


def _reach_webhook_stan(info: dict | None = None) -> dict:
    """Czy Telegram wysyła posty z kanałów bota głównego do NAS.

    Bot jest adminem kanału (chip „auto ready"), a post i tak nie dochodzi,
    gdy webhook wskazuje gdzie indziej albo `allowed_updates` pomija
    `channel_post`. 2026-09-23 tak właśnie przepadł post na @forex_passing:
    panel mówił „auto ready", a Telegram do nas nie zapukał.
    """
    nasz = _nasz_webhook()
    naprawialny = bool(settings.telegram_webhook_secret and nasz.startswith("https://"))
    if not settings.telegram_bot_token:
        return {"state": "no_bot", "fixable": False}
    info = info if info is not None else telegram.webhook_info()
    if info.get("error"):
        return {"state": "unknown", "error": info["error"], "fixable": False}
    url = info.get("url") or ""
    dozwolone = info.get("allowed_updates") or []
    if not url:
        stan = "off"
    elif _bez_www(url) != _bez_www(nasz):
        stan = "elsewhere"
    elif url.rstrip("/").lower() != nasz.lower():
        # Ta sama strona, ale inny zapis (www, http) — przekierowanie po
        # drodze i Telegram odbija się od niego przy każdym poście.
        stan = "redirect"
    elif dozwolone and "channel_post" not in dozwolone:
        stan = "no_channel_posts"
    else:
        stan = "ok"
    host = url.split("://", 1)[-1].split("/", 1)[0] if url else ""
    blad_ts = info.get("last_error_date")
    return {"state": stan, "host": host, "url": url.split("://", 1)[-1] if url else "",
            "pending": info.get("pending_update_count") or 0,
            "allowed": dozwolone or None,
            "last_error": info.get("last_error_message") or None,
            "last_error_at": (datetime.fromtimestamp(blad_ts, timezone.utc).isoformat()
                              if blad_ts else None),
            "fixable": naprawialny}


class ReachWebhookIn(BaseModel):
    force: bool = False


@app.post("/api/admin/reach/webhook", dependencies=[Depends(auth.require_admin)])
def admin_reach_webhook(payload: ReachWebhookIn):
    """Kieruje update'y bota głównego na nasz webhook, z `channel_post`.

    Adres spoza naszej domeny nadpisujemy tylko po `force` — ten sam bot może
    obsługiwać cudzy system, a przejęcie go po cichu wyłączyłoby tamten.
    """
    nasz = _nasz_webhook()
    if not settings.telegram_webhook_secret:
        raise HTTPException(400, "TELEGRAM_WEBHOOK_SECRET is not set on the server")
    if not nasz.startswith("https://"):
        raise HTTPException(400, "APP_BASE_URL must be the public https address")
    info = telegram.webhook_info()
    if info.get("error"):
        raise HTTPException(502, f"Telegram: {info['error']}")
    obecny = info.get("url") or ""
    if obecny and _bez_www(obecny) != _bez_www(nasz) and not payload.force:
        raise HTTPException(409, f"The bot's updates go to {obecny.split('://', 1)[-1].split('/', 1)[0]}")
    # Bez `allowed_updates` Telegram zostawia poprzednią listę — więc podajemy
    # ją tylko wtedy, gdy trzeba do niej DOPISAĆ channel_post.
    dozwolone = info.get("allowed_updates") or []
    nowe = (sorted(set(dozwolone) | {"channel_post", "message", "callback_query"})
            if dozwolone and "channel_post" not in dozwolone else None)
    ok, powod = telegram.ustaw_webhook(nasz, settings.telegram_webhook_secret, nowe)
    if not ok:
        raise HTTPException(502, f"Telegram refused: {powod}")
    return {"ok": True, "webhook": _reach_webhook_stan()}


@app.post("/api/admin/reach/channels", dependencies=[Depends(auth.require_admin)])
def admin_reach_channels(payload: ReachChannelsIn):
    """Które kanały Reach BOT obsługuje. Kanał wypłat wraca na listę sam."""
    session = SessionLocal()
    try:
        try:
            lista = reach.zapisz_kanaly(session, [k.model_dump() for k in payload.channels])
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"channels": [{**k, "bot_admin": telegram.jest_adminem("@" + k["username"])}
                             for k in lista]}
    finally:
        session.close()


@app.post("/api/admin/reach/boost", dependencies=[Depends(auth.require_admin)])
def admin_reach_boost(payload: ReachBoostIn):
    """Ręczne zamówienie pod wklejonym linkiem — dla postów spoza Payout BOT-a."""
    session = SessionLocal()
    try:
        try:
            wynik = reach.zamow(session, payload.link.strip(), powod="panel",
                                wymagaj_wlaczenia=False,
                                qty_reactions=payload.qty_reactions,
                                qty_views=payload.qty_views)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if wynik.get("skipped"):
            raise HTTPException(400, wynik["skipped"])
        return wynik
    finally:
        session.close()


class TrackRefreshIn(BaseModel):
    # Stary kanał przez pipeline strony (deploy → workflow → plakaty).
    site: bool = True
    # Lustra kanału Track Record, których kopie też odświeżyć (panel Telegram).
    copies: list[str] = Field(default_factory=list, max_length=20)
    # Którym botem odświeżyć kopie; pusty = ten, który je wysłał.
    bot: str = Field(default="", max_length=80)


# Ile czekać z kopiami, gdy jednocześnie rusza pipeline strony: deploy plus
# workflow z trzema przebiegami przeglądarki to kilka minut, a odświeżenie
# kopii przed nim przepisałoby je na STARE plakaty.
TRACK_KOPIE_PO_MIN = 12


@app.post("/api/admin/trackrecord/refresh", dependencies=[Depends(auth.require_admin)])
def admin_trackrecord_refresh(payload: TrackRefreshIn | None = Body(default=None)):
    """Reczne odswiezenie track recordu: liczby na stronie -> plakaty -> kanal.

    Nie robi tego ta aplikacja i robic nie moze: plakaty powstaja ze ZRZUTU
    zywej strony partnera, a posty edytuje bot, ktorego token trzyma tamto
    repozytorium. Panel robi wiec jedno — pociaga za sznurek, ktory uruchamia
    caly lancuch: deploy przelicza serie na stronie, a udany deploy budzi
    workflow zrzucajacy ja na cztery plakaty, podmieniajacy je w istniejacych
    postach (zostaja przy swoich wyswietleniach) i piszacy opis kanalu.

    Zwraca 202: zadanie jest przyjete, a nie wykonane — przebieg trwa kilka
    minut i panel nie ma jak na niego poczekac.
    """
    import urllib.request

    payload = payload or TrackRefreshIn()
    kopie = {}
    if payload.copies:
        session = SessionLocal()
        try:
            znane = {m["id"] for m in tgpanel.cfg(session)["mirrors"]}
            for mid in payload.copies:
                if mid not in znane:
                    raise HTTPException(400, "Unknown mirror")
                if payload.site:
                    tgpanel.zaplanuj_odswiezenie(session, mid, TRACK_KOPIE_PO_MIN, payload.bot)
                    kopie[mid] = {"scheduled_in_min": TRACK_KOPIE_PO_MIN}
                else:
                    kopie[mid] = tgpanel.odswiez_kopie(session, mid, payload.bot)
        finally:
            session.close()
    if not payload.site:
        return {"queued": False, "copies": kopie,
                "detail": "Copies refreshed from the current posts on the old channel."}

    adres = settings.trackrecord_deploy_hook
    if not adres:
        raise HTTPException(400,
            "Set TRACKRECORD_DEPLOY_HOOK to the site's Vercel deploy hook first")
    try:
        req = urllib.request.Request(adres, data=b"{}",
                                     headers={"Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            tresc = r.read()[:400].decode("utf-8", "replace")
            kod = r.status
    except Exception as e:
        # Adres hooka jest sekretem, wiec do panelu idzie sam powod, nigdy URL.
        print(f"[trackrecord] deploy hook nie odpowiedzial: {e}")
        raise HTTPException(502, f"The deploy hook did not answer: {type(e).__name__}")
    if kod >= 300:
        raise HTTPException(502, f"The deploy hook answered HTTP {kod}")
    return JSONResponse(status_code=202, content={
        "queued": True,
        "copies": kopie,
        "detail": ("Deploy started. The site recalculates the series, then the refresh "
                   "workflow redraws the four posters, swaps them into the existing "
                   "posts and rewrites the channel description. It takes a few minutes."
                   + (f" The copies on the new channel follow in {TRACK_KOPIE_PO_MIN} minutes."
                      if kopie else "")),
        "response": tresc})


class ReachSubsIn(BaseModel):
    channel: str
    quantity: int
    service: int


@app.get("/api/admin/reach/member-services", dependencies=[Depends(auth.require_admin)])
def admin_reach_member_services():
    """Usługi „Telegram members" z cennika dostawcy, od najtańszej.

    Osobny endpoint, bo cennik waży ~1,5 MB i nie ma po co jechać przy każdym
    wejściu w panel — admin ciągnie go, dopiero gdy zamierza kupić subskrypcje.
    """
    if not reach.is_enabled():
        raise HTTPException(400, "Reach provider is not configured")
    try:
        return {"services": reach.uslugi_subskrypcji()}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/admin/reach/subscribers", dependencies=[Depends(auth.require_admin)])
def admin_reach_subscribers(payload: ReachSubsIn):
    """Zakup subskrybentów na kanał. Kosztuje realne pieniądze, więc odmowa
    wraca do panelu zdaniem, a nie cichym `skipped`."""
    session = SessionLocal()
    try:
        try:
            return reach.zamow_subskrypcje(session, payload.channel,
                                           payload.quantity, payload.service)
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        session.close()


class SimFallbackIn(BaseModel):
    enabled: bool


@app.post("/api/admin/pool/sim-fallback", dependencies=[Depends(auth.require_admin)])
def admin_pool_sim_fallback(payload: SimFallbackIn):
    """Przełącznik: gdy pula nie ma wolnego rachunku, provisioning sam generuje
    symulowane poświadczenia zamiast trzymać opłacone konto w kolejce."""
    session = SessionLocal()
    try:
        row = session.get(AppSetting, provisioning.SIM_FALLBACK_KEY)
        if row is None:
            row = AppSetting(key=provisioning.SIM_FALLBACK_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        return {"sim_fallback": payload.enabled}
    finally:
        session.close()


@app.post("/api/admin/pool/reconnect", dependencies=[Depends(auth.require_admin)])
async def admin_pool_reconnect():
    """Podepnij pod MetaApi konta, ktorym tego brakuje — TERAZ, bez czekania.

    Normalnie robi to dogrywka w ticku ryzyka, co minute. Ale MetaApi waliduje
    polaczenie asynchronicznie i swiezo zalozone konto potrafi najpierw odbic
    „sprobuj za 60 sekund" — a wtedy admin patrzy na konto, ktore ma
    poswiadczenia i nie ma odczytu, bez zadnego sposobu, zeby to popchnac.
    Przycisk w zakladce Built-in Terminal wola to wprost.
    """
    # `wymus`: admin wlasnie kliknal, wiec pomijamy przerwe po wczesniejszych
    # porazkach. Ona jest po to, zeby automat nie dobijal sie do MetaApi co
    # minute — nie po to, zeby kazac czlowiekowi czekac, gdy juz usunal przyczyne.
    wynik = await provisioning.dopnij_brakujace_rejestracje(SessionLocal, wymus=True)
    session = SessionLocal()
    try:
        zostalo = session.query(Account).filter(
            Account.status.in_(["active", "funded"]),
            Account.copytrading == True,                       # noqa: E712
            Account.metaapi_account_id.is_(None)).count()
    finally:
        session.close()
    return {"connected": wynik["connected"], "still_missing": zostalo,
            "problems": wynik["problems"]}


class CopytradingRealIn(BaseModel):
    enabled: bool


@app.post("/api/admin/pool/copytrading-real", dependencies=[Depends(auth.require_admin)])
def admin_pool_copytrading_real(payload: CopytradingRealIn):
    """Przełącznik: konta z add-onem Copytrading dostają REALNY rachunek MT5.

    Osobny od widoczności dodatku w koszyku (Settings), bo to dwie różne
    decyzje. Sprzedaż można włączyć od razu — dodatek jest przede wszystkim
    zgodą regulaminową. Realny rachunek kosztuje nas u dostawcy co miesiąc,
    więc włącza się go dopiero, gdy kanał jest sprawdzony; do tego czasu konto
    z dodatkiem idzie na poświadczenia lokalne, jak cała reszta produkcji.

    Wyłączenie NIE zabiera realnego rachunku kontom, które już go mają —
    dotyczy tego, co dopiero powstanie.
    """
    session = SessionLocal()
    try:
        row = session.get(AppSetting, provisioning.COPYTRADING_REAL_KEY)
        if row is None:
            row = AppSetting(key=provisioning.COPYTRADING_REAL_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        return {"copytrading_real": payload.enabled}
    finally:
        session.close()


class RealFallbackIn(BaseModel):
    enabled: bool


@app.post("/api/admin/pool/real-fallback", dependencies=[Depends(auth.require_admin)])
def admin_pool_real_fallback(payload: RealFallbackIn):
    """Przełącznik: gdy pula nie ma wolnego rachunku, provisioning zakłada realne
    demo MT5 przez web.metatrader.app (przed ewentualnym fallbackiem symulowanym)."""
    session = SessionLocal()
    try:
        row = session.get(AppSetting, provisioning.REAL_FALLBACK_KEY)
        if row is None:
            row = AppSetting(key=provisioning.REAL_FALLBACK_KEY)
            session.add(row)
        row.value = "1" if payload.enabled else "0"
        session.commit()
        return {"real_fallback": payload.enabled}
    finally:
        session.close()


@app.post("/api/admin/pool", dependencies=[Depends(auth.require_admin)])
async def admin_pool_add(payload: NewPoolAccount):
    session = SessionLocal()
    try:
        p = PoolAccount(
            platform_login=payload.platform_login.strip(),
            platform_password=payload.platform_password.strip(),
            platform_server=payload.platform_server.strip(),
            account_size=payload.account_size,
        )
        session.add(p)
        session.commit()
        wynik = {"id": p.id, "account_size": p.account_size}
    finally:
        session.close()
    # Admin dosypuje pulę zwykle DLA konta, które już czeka — rachunek i mail
    # z poświadczeniami mają pójść teraz, nie przy najbliższym cronie.
    try:
        await poller.provision_kickoff()
    except Exception as e:  # najbliższy tick i tak dokończy
        print(f"[pool] natychmiastowy provisioning nie wyszedł: {e}")
    return wynik


def _generator_status() -> tuple[bool, str]:
    """Czy da się TU zakładać konta demo na MetaQuotes-Demo, a jeśli nie — dlaczego.

    Kanał steruje Playwrightem na `web.metatrader.app`, więc potrzebuje procesu
    z przeglądarką. Na hostingu bezserwerowym (Vercel) Chromium (~150 MB) nie ma
    prawa się znaleźć, dlatego panel musi umieć powiedzieć to wprost, zamiast
    dawać przycisk, który zawsze kończy się błędem.
    """
    # Komunikaty po angielsku — trafiają wprost do panelu admina, który jest EN.
    if not settings.metaquotes_web_enabled:
        return False, ("The MetaQuotes channel is off. Set METAQUOTES_WEB_ENABLED=true "
                       "on a host that has a browser.")
    if not metaquotes_web.chromium_available():
        return False, ("No browser available here. Serverless hosting cannot run Chromium, so "
                       "either point BROWSER_CDP_URL at a hosted browser (Browserless, "
                       "Browserbase, or your own Chrome started with --remote-debugging-port), "
                       "or generate accounts from your own machine: "
                       "python scripts/pool_generate.py --size 50000 --count 5 "
                       "--api <panel-url> --admin-token <token>")
    return True, ""


class PoolGenerateIn(BaseModel):
    """Ile kont demo MT5 zalozyc i jakiego rozmiaru."""
    account_size: float
    count: int = 1
    first_name: str = "Pro"
    last_name: str = "Trader"


@app.post("/api/admin/pool/generate", dependencies=[Depends(auth.require_admin)])
async def admin_pool_generate(payload: PoolGenerateIn):
    """Zakłada konta demo na MetaQuotes-Demo i wrzuca je do puli.

    Ta sama ścieżka, którą wcześniej szedł provisioning: formularz „Open Demo
    account" na web.metatrader.app sterowany Playwrightem. Różnica polega na tym,
    że konta lądują w puli ZAWCZASU, zamiast powstawać w chwili zakupu — trader
    nie czeka, aż przeglądarka przeklika formularz.
    """
    mozna, powod = _generator_status()
    if not mozna:
        raise HTTPException(400, powod)
    if payload.account_size <= 0:
        raise HTTPException(400, "Account size must be greater than zero")
    if not 1 <= payload.count <= 10:
        raise HTTPException(400, "You can open between 1 and 10 accounts at a time")

    opener = metaquotes_web.make_opener(settings)
    if opener is None:
        raise HTTPException(400, "The MetaQuotes channel is off")

    utworzone, bledy = [], []
    for _ in range(payload.count):
        spec = metaquotes_web.WebDemoSpec(
            first_name=payload.first_name, last_name=payload.last_name,
            email=settings.mail_from, phone=settings.metaquotes_web_default_phone,
            deposit=payload.account_size, leverage=settings.metaquotes_web_leverage,
            account_type=settings.metaquotes_web_account_type,
        )
        try:
            creds = await opener.open_demo_account(spec)
        except Exception as e:                      # kanał bywa kapryśny — resztę i tak zapisujemy
            bledy.append(str(e)[:200])
            continue
        session = SessionLocal()
        try:
            p = PoolAccount(platform_login=str(creds.login), platform_password=creds.password,
                            platform_server=creds.server, account_size=payload.account_size)
            session.add(p)
            session.commit()
            utworzone.append({"id": p.id, "platform_login": p.platform_login,
                              "platform_server": p.platform_server})
        finally:
            session.close()

    if not utworzone:
        raise HTTPException(502, "Could not open any account: " + "; ".join(bledy))
    return {"created": utworzone, "errors": bledy}


@app.post("/api/admin/accounts/{account_id}/provision-real",
          dependencies=[Depends(auth.require_admin)])
async def admin_account_provision_real(account_id: int):
    """Zakłada realne demo MT5 (web.metatrader.app) NA DANE tradera i przypina
    poświadczenia do konkretnego konta — omija pulę. Do dogenerowania rachunku
    dla czekającego zamówienia albo wymiany placeholderów."""
    mozna, powod = _generator_status()
    if not mozna:
        raise HTTPException(400, powod)

    opener = metaquotes_web.make_opener(settings)
    if opener is None:
        raise HTTPException(400, "The MetaQuotes channel is off")

    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        trader = session.get(Trader, acc.trader_id) if acc.trader_id else None
        if not trader:
            raise HTTPException(400, "Account has no trader — cannot open a demo in their name")

        spec = metaquotes_web.WebDemoSpec.from_trader(trader, acc, settings)
        try:
            creds = await opener.open_demo_account(spec)
        except Exception as e:
            raise HTTPException(502, f"Could not open demo account: {str(e)[:200]}") from e

        provisioning._apply_credentials(acc, {
            "login": creds.login,
            "password": creds.password,
            "server": creds.server,
        })
        if acc.status == "provisioning":
            acc.status = "funded" if acc.phase == "funded" else "active"
        session.commit()
        notify.send(provisioning._creds_event(acc), trader.email,
                    provisioning._creds_ctx(trader, acc))
        return {
            "account_id": acc.id,
            "platform_login": acc.platform_login,
            "platform_server": acc.platform_server,
            "status": acc.status,
            "mt5_backed": bool(acc.mt5_backed),
        }
    finally:
        session.close()


class PoolPatchIn(BaseModel):
    """Korekta wpisu w puli — wszystkie pola opcjonalne."""
    platform_login: str | None = None
    platform_password: str | None = None
    platform_server: str | None = None
    account_size: float | None = None


@app.patch("/api/admin/pool/{pool_id}", dependencies=[Depends(auth.require_admin)])
def admin_pool_edit(pool_id: int, payload: PoolPatchIn):
    """Poprawia dane rachunku w puli.

    Gdy rachunek jest już przydzielony, zmiana poświadczeń przechodzi TAKŻE na
    konto tradera — inaczej po zmianie hasła u brokera portal pokazywałby stare
    dane i trader nie zalogowałby się do terminala. Rozmiaru przydzielonego
    rachunku nie ruszamy: konto challenge ma już od niego policzone limity.
    """
    session = SessionLocal()
    try:
        p = session.get(PoolAccount, pool_id)
        if not p:
            raise HTTPException(404, "No such entry in the pool")
        if payload.account_size is not None:
            if p.claimed:
                raise HTTPException(400, "This account is assigned, so its size cannot be changed")
            if payload.account_size <= 0:
                raise HTTPException(400, "Account size must be greater than zero")
            p.account_size = payload.account_size
        for pole in ("platform_login", "platform_password", "platform_server"):
            wartosc = getattr(payload, pole)
            if wartosc is not None:
                nowa = wartosc.strip()
                if not nowa:
                    raise HTTPException(400, f"Field {pole} cannot be empty")
                setattr(p, pole, nowa)

        acc = session.get(Account, p.claimed_by_account_id) if p.claimed_by_account_id else None
        if acc is not None:
            acc.platform_login = p.platform_login
            acc.platform_password = p.platform_password
            acc.platform_server = p.platform_server
            acc.login = p.platform_login
        session.commit()
        return {"id": p.id, "platform_login": p.platform_login,
                "platform_server": p.platform_server, "account_size": p.account_size,
                "propagated_to_account": acc.id if acc else None}
    finally:
        session.close()


@app.delete("/api/admin/pool/{pool_id}", dependencies=[Depends(auth.require_admin)])
def admin_pool_delete(pool_id: int):
    """Usuwa wpis WOLNY albo WYCOFANY. Blokujemy tylko rachunek w żywym użyciu.

    Blokada obejmowała wcześniej wszystko, co `claimed` — a to zamykało panel na
    wpisy wycofane (`retired_reason`), czyli takie, których konto tradera już nie
    istnieje. Zostawały w tabeli na zawsze, bez żadnego przycisku.

    Wycofany wpis nie trzyma niczego przy życiu: na `pool_accounts.id` nie wskazuje
    ŻADEN klucz obcy, a powiązanie idzie w drugą stronę (`claimed_by_account_id`).
    Traci się jedną rzecz i panel mówi o tym wprost w pytaniu: ślad, że ten login
    u brokera był już komuś wydany, więc nie wolno go wpisać do puli ponownie.
    """
    session = SessionLocal()
    try:
        p = session.get(PoolAccount, pool_id)
        if not p:
            raise HTTPException(404, "No such entry in the pool")
        if p.claimed and not p.retired_reason:
            raise HTTPException(400, "This account is assigned to a trader and cannot be removed")
        session.delete(p)
        session.commit()
        return {"deleted": pool_id, "was_retired": bool(p.retired_reason)}
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  Publiczne: konta (admin read), leaderboard, certyfikat                      #
# --------------------------------------------------------------------------- #
@app.get("/api/accounts", dependencies=[Depends(auth.require_admin)])
def list_accounts(imported: int = 0, free: int = 0):
    session = SessionLocal()
    try:
        # Data płatności do kolumny "Paid" — jedno zapytanie zamiast N per konto.
        zaplacone = dict(session.query(Order.account_id, func.max(Order.paid_at))
                         .filter(Order.account_id.isnot(None), Order.paid_at.isnot(None))
                         .group_by(Order.account_id).all())
        emaile = dict(session.query(Trader.id, Trader.email).all())
        # Pochodzenie właściciela (free lejek / grant / kraj) na każdym koncie —
        # checkbox Free i filtr kraju w Accounts dzielą listę po tym samym
        # `origin`, co Clients, Activity, Payouts i Orders. Konto z puli
        # (bez tradera) nie ma go. Liczone raz dla wszystkich właścicieli.
        traderzy = session.query(Trader).filter(Trader.is_admin == False).all()  # noqa: E712
        pochodzenia = origin.mapa_pochodzenia(session, traderzy)
        out = []
        # Najnowsze konto na górze: panel czyta tę listę jak oś czasu,
        # a świeżo otwarte konto to zwykle to, po które admin przyszedł.
        konta = session.query(Account)
        if free:
            # Zakładka „Free signups": konta ludzi bez żadnej płatności.
            # Konta z puli (trader_id NULL) to magazyn, nie signup — zostają
            # w widoku głównym, żeby kolejka provisioningu nie znikała.
            konta = konta.filter(Account.trader_id.isnot(None),
                                 ~Account.trader_id.in_(_placacy_id(session)))
        elif not imported:
            # Widok domyślny: płacący + pula. Jawna gałąź na NULL z tego
            # samego powodu co w `_konto_nie_import` — `IN (…)` odrzuciłoby
            # NULL-e po cichu. `?imported=1` dalej znaczy „pokaż WSZYSTKO".
            konta = konta.filter(or_(Account.trader_id.is_(None),
                                     Account.trader_id.in_(_placacy_id(session))))
        if not imported:
            konta = konta.filter(_konto_nie_import(session))
        for a in konta.order_by(Account.created_at.desc(), Account.id.desc()).all():
            d = _account_dict(a, with_credentials=True, admin_view=True)
            p = zaplacone.get(a.id)
            d["paid_at"] = p.isoformat() if p else None
            d["trader_email"] = emaile.get(a.trader_id)
            p = pochodzenia.get(a.trader_id) if a.trader_id else None
            d["origin"] = p.json() if p else None
            d["desk"] = p.desk if p else None
            out.append(d)
        return out
    finally:
        session.close()


@app.get("/api/accounts/{account_id}/history", dependencies=[Depends(auth.require_admin)])
def account_history(account_id: int):
    """Timeline konta składany z istniejących wierszy (zamówienie, płatność,
    start, breach, payouty) — bez osobnej tabeli event-logu."""
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        items: list[dict] = []

        def add(ts, label, kind):
            if ts:
                items.append({"ts": ts.isoformat(), "label": label, "kind": kind})

        add(acc.created_at, "Account created", "account")
        if acc.started_at and acc.started_at != acc.created_at:
            add(acc.started_at, "Trading started", "account")
        for o in session.query(Order).filter(Order.account_id == acc.id).all():
            add(o.created_at,
                f"Order #{o.id} created: {o.product_key}, ${o.amount_usd:,.2f} ({o.status})",
                "order")
            add(o.paid_at, f"Order #{o.id} paid: ${o.amount_usd:,.2f} via {o.provider}",
                "payment")
        for b in session.query(Breach).filter(Breach.account_id == acc.id).all():
            add(b.ts, f"Breach: {b.type} — {b.detail}", "breach")
        for pr in (session.query(PayoutRequest)
                   .filter(PayoutRequest.account_id == acc.id).all()):
            add(pr.ts, f"Payout request ${pr.trader_share:,.2f} ({pr.status})", "payout")
        for p in session.query(Payout).filter(Payout.account_id == acc.id).all():
            add(p.ts, f"Payout ${p.trader_share:,.2f}" + (" — paid" if p.paid else ""),
                "payout")
        if acc.closed_at:
            add(acc.closed_at, f"Account closed ({acc.status})", "account")
        items.sort(key=lambda i: i["ts"], reverse=True)
        return {"items": items}
    finally:
        session.close()


@app.get("/api/accounts/{account_id}", dependencies=[Depends(auth.require_admin)])
def get_account(account_id: int):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")
        _ensure_cert_token(session, acc)
        return _account_detail(session, acc, admin_view=True)
    finally:
        session.close()


class NewAccount(BaseModel):
    """Challenge zakładany w całości ręcznie — z rachunku spoza puli.

    Poświadczenia MT5 wpisuje admin, więc nic nie jest brane z puli i nie rusza
    to jej stanu. Typ drawdownu bierze się z wybranego planu, a nie z osobnego
    pola: to plan go definiuje i dwa źródła prawdy tylko by się rozjeżdżały.
    """
    login: str
    platform_password: str | None = None
    platform_server: str | None = None
    trader_name: str = ""
    trader_email: str | None = None
    product_key: str = "2step-100k"
    note: str | None = None            # promocja / powód, jak przy Grant
    bogo_paid_key: str | None = None   # tier, za który klient faktycznie zapłacił


@app.post("/api/accounts", dependencies=[Depends(auth.require_admin)])
def create_account(payload: NewAccount):
    session = SessionLocal()
    try:
        prod = session.query(Product).filter(Product.key == payload.product_key).first()
        if not prod:
            raise HTTPException(404, "Product not found")

        # E-mail wiąże konto z zarejestrowanym traderem, żeby zobaczył je w portalu.
        # Gdy takiego konta nie ma, challenge i tak powstaje — tylko bez właściciela,
        # a panel to zgłasza, zamiast po cichu tworzyć osierocone konto.
        trader = None
        email = (payload.trader_email or "").strip().lower()
        if email:
            trader = session.query(Trader).filter(Trader.email == email).first()

        oplacony = None
        if payload.bogo_paid_key:
            p2 = session.query(Product).filter(Product.key == payload.bogo_paid_key).first()
            oplacony = p2.account_size if p2 else None

        bal = prod.account_size
        now = datetime.now(timezone.utc)
        acc = Account(
            login=payload.login, trader_name=(payload.trader_name or (trader.full_name if trader else "")),
            trader_id=(trader.id if trader else None),
            platform_login=payload.login,
            platform_password=(payload.platform_password or None),
            platform_server=(payload.platform_server or None),
            # Poświadczenia są prawdziwe (admin wziął je z terminala), więc feed
            # może się takim kontem zajmować — inaczej niż przy generowanych lokalnie.
            mt5_backed=bool(payload.platform_password and payload.platform_server),
            product_key=prod.key, preset=prod.key,
            initial_balance=bal, steps=prod.steps, profit_target_p1=prod.profit_target_p1,
            profit_target_p2=prod.profit_target_p2, max_daily_loss_pct=prod.max_daily_loss_pct,
            max_overall_loss_pct=prod.max_overall_loss_pct, min_trading_days=prod.min_trading_days,
            drawdown_type=prod.drawdown_type, profit_split_pct=prod.profit_split_pct,
            max_lots=getattr(prod, "max_lots", 0.0) or 0.0,
            source=("grant" if payload.note else "manual"),
            grant_note=(payload.note or None), bogo_paid_size=oplacony,
            phase=("funded" if prod.steps == 0 else "eval_1"),
            status=("funded" if prod.steps == 0 else "active"),
            balance=bal, equity=bal, peak_equity=bal, day_start_equity=bal, day_start_balance=bal,
            day_key=now.strftime("%Y-%m-%d"), created_at=now, started_at=now,
        )
        session.add(acc)
        session.commit()

        if trader and acc.platform_password:
            notify.send(provisioning._creds_event(acc), trader.email,
                        provisioning._creds_ctx(trader, acc))

        d = _account_dict(acc, with_credentials=True, admin_view=True)
        d["linked_trader"] = trader.email if trader else None
        d["email_unknown"] = bool(email and trader is None)
        return d
    finally:
        session.close()


@app.delete("/api/accounts/{account_id}", dependencies=[Depends(auth.require_admin)])
def delete_account(account_id: int):
    session = SessionLocal()
    try:
        acc = session.get(Account, account_id)
        if not acc:
            raise HTTPException(404, "Account not found")

        # Zamówienie to dokument płatności — przeżywa konto. Odpinamy je zamiast
        # kasować, inaczej Postgres blokuje usunięcie (orders.account_id ma FK).
        (session.query(Order).filter(Order.account_id == acc.id)
         .update({Order.account_id: None}, synchronize_session=False))
        # Ślad odebrania nagrody za odznaki też przeżywa konto — i ma przeżyć:
        # gdyby znikał razem z nim, trader odebrałby ten sam próg drugi raz.
        # Zostaje wpis bez wskaźnika (achievement_rewards.account_id ma FK).
        (session.query(AchievementReward).filter(AchievementReward.account_id == acc.id)
         .update({AchievementReward.account_id: None}, synchronize_session=False))
        # Transakcje, snapshoty, breachy, certyfikaty i wypłaty bez konta nie
        # znaczą nic — lecą razem z nim. Każda z tych tabel ma FK na accounts.id,
        # więc pozostawiona choć jedna blokuje DELETE (ForeignKeyViolation → 500).
        for model in (Trade, EquitySnapshot, Breach, Certificate, Payout, PayoutRequest):
            session.query(model).filter(model.account_id == acc.id).delete(synchronize_session=False)
        # Rachunek MT5 z puli NIE wraca do obiegu. Był już w rękach tradera: ma
        # historię transakcji, saldo dawno nie startowe, a poświadczenia zna
        # poprzedni właściciel. Przydzielenie go komuś innemu pokazałoby nowemu
        # klientowi cudze transakcje i dałoby staremu dostęp do jego konta.
        # Zostaje `claimed` i dostaje powód wycofania — panel ma to pokazać.
        (session.query(PoolAccount).filter(PoolAccount.claimed_by_account_id == acc.id)
         .update({PoolAccount.retired_reason: "account deleted"}, synchronize_session=False))

        session.delete(acc)
        session.commit()
        return {"deleted": account_id}
    finally:
        session.close()


@app.delete("/api/admin/traders/{trader_id}", dependencies=[Depends(auth.require_admin)])
def admin_delete_trader(trader_id: int):
    """Twarde usunięcie klienta z bazy — wszystko znika, e-mail wraca do puli
    i klient może zarejestrować się od nowa. Nieodwracalne."""
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        if tr.is_admin:
            raise HTTPException(400, "Administrator accounts cannot be deleted here")

        acc_ids = [a.id for a in session.query(Account.id)
                   .filter(Account.trader_id == trader_id).all()]
        if acc_ids:
            for model in (Trade, EquitySnapshot, Breach, Certificate, Payout, PayoutRequest):
                (session.query(model).filter(model.account_id.in_(acc_ids))
                 .delete(synchronize_session=False))
            # Rachunki MT5 z puli nie wracają do obiegu — patrz delete_account.
            (session.query(PoolAccount)
             .filter(PoolAccount.claimed_by_account_id.in_(acc_ids))
             .update({PoolAccount.retired_reason: "account deleted"}, synchronize_session=False))

        # KOLEJNOŚĆ JEST WARUNKIEM, nie stylem — Postgres pilnuje kluczy obcych
        # (SQLite lokalnie też, patrz db.py). Co na co wskazuje:
        #   reward_codes.order_id, credit_ledger.order_id -> orders.id
        #   achievement_rewards.account_id, orders.account_id -> accounts.id
        # Stąd: kody i księga przed zamówieniami, zamówienia i nagrody przed
        # kontami (te lecą na końcu). Dołożenie tabeli w złym miejscu tej listy
        # to 500 na „Delete client & all data" — i tylko na produkcji.
        for model in (RewardCase, RewardCode, CreditLedger, AchievementReward, Order, Notification,
                      PayoutRequest, JournalEntry, PushSubscription, KycFile, TelemetryEvent):
            (session.query(model).filter(model.trader_id == trader_id)
             .delete(synchronize_session=False))
        ticket_ids = [t.id for t in session.query(SupportTicket.id)
                      .filter(SupportTicket.trader_id == trader_id).all()]
        if ticket_ids:
            (session.query(TicketMessage).filter(TicketMessage.ticket_id.in_(ticket_ids))
             .delete(synchronize_session=False))
            (session.query(SupportTicket).filter(SupportTicket.id.in_(ticket_ids))
             .delete(synchronize_session=False))
        if acc_ids:
            (session.query(Account).filter(Account.id.in_(acc_ids))
             .delete(synchronize_session=False))

        email = tr.email
        session.delete(tr)
        session.commit()
        return {"deleted": trader_id, "email": email,
                "accounts_removed": len(acc_ids)}
    finally:
        session.close()


def _leaderboard_rows():
    """Pełna lista rankingu — realne konta, ale nazwiska MASKOWANE (RODO/prywatność).

    Ranking liczony WPROST z bieżącego equity (balance) kont FUNDED — bez
    doliczania wypłaconych zysków i bez kont w ewaluacji. Po wypłacie trader
    świadomie schodzi w rankingu: pokazujemy stan konta, nie życiorys.

    Wchodzą wyłącznie konta z zyskiem OSTRO powyżej zera. Ranking ma pokazywać
    tych, którzy zarabiają — konto na zerze albo pod kreską nie jest wynikiem,
    a przy pustej tablicy wypełniało listę zerami. Próg liczony na wartości
    zaokrąglonej, więc nic, co wyświetlałoby się jako „0.00%", nie przechodzi.

    Limit miejsc nakłada dopiero endpoint — testy obecności „czy konto W OGÓLE
    wchodzi do rankingu" korzystają z tej funkcji, żeby nie zależeć od sąsiadów
    z innych plików testowych.
    """
    session = SessionLocal()
    try:
        accs = session.query(Account).filter(Account.status == "funded").all()
        # Nazwisko bierzemy z tradera — ale JEDNYM zapytaniem po wszystkich
        # naraz. Osobny `session.get` na konto oznaczal tyle round-tripow, ile jest
        # kont funded (zmierzone: 1998 zapytan i 181 ms przy 2000 kont).
        # Kraju NIE podajemy wcale: nazwisko jest maskowane, a para
        # „inicjaly + kraj" potrafi zawezic osobe na tyle, ze maska przestaje
        # cokolwiek chronic. Publiczny ranking pokazuje stan konta, nie osobe.
        tr_ids = {a.trader_id for a in accs if a.trader_id}
        traderzy = {t.id: t for t in session.query(Trader)
                    .filter(Trader.id.in_(tr_ids)).all()} if tr_ids else {}
        rows = []
        for a in accs:
            equity_now = round(a.balance, 2)
            profit_pct = round((equity_now - a.initial_balance) / a.initial_balance * 100, 2)
            if profit_pct <= 0:
                continue
            tr = traderzy.get(a.trader_id)
            # Bez pola equity: wlasciciel nie chce pokazywac biezacego stanu
            # konta przy userach — publikujemy zysk (%, $) i rozmiar konta.
            rows.append({"trader": _mask_name(a.trader_name or (tr.full_name if tr else "")),
                         "phase": a.phase, "status": a.status,
                         "profit_pct": profit_pct,
                         "profit_usd": round(equity_now - a.initial_balance, 2),
                         "account_size": a.initial_balance})
        rows.sort(key=lambda r: r["profit_pct"], reverse=True)
        return rows
    finally:
        session.close()


# Decyzja wlasciciela: publiczny ranking pokazuje NARAZ najwyzej 10 osob.
LEADERBOARD_LIMIT = 10


@app.get("/api/leaderboard")
def leaderboard():
    """Publiczny ranking — czubek pelnej listy z `_leaderboard_rows`."""
    return _leaderboard_rows()[:LEADERBOARD_LIMIT]


# Ponizej dziesieciu dni handlowych „dyscyplina" to jeszcze nie dyscyplina, tylko
# krotka seria — konto z trzema spokojnymi dniami stawaloby na czele listy.
DISCIPLINE_MIN_DAYS = 10
_DISCIPLINE_CACHE: dict = {"ts": 0.0, "data": None}


def _discipline_rows():
    """Ranking RYZYKA, nie zysku — liczony z dni, nie z salda.

    Ranking zysku nagradza jedno duze zagranie: konto, ktore raz strzelilo +9%,
    stoi wyzej niz takie, ktore przez miesiac nie zlamalo zadnej reguly. Ta lista
    mowi to drugie, wiec wchodza na nia takze konta w ewaluacji — dyscyplina jest
    tym, co WSZYSTKICH obowiazuje, a nie przywilejem funded.

    Sto punktow w trzech czesciach, kazda z innego zrodla ryzyka:
      * do 40 — ile dzienny budzet straty zostawal nietkniety,
      * do 30 — ile zostalo z calkowitego drawdownu,
      * do 30 — na ile wynik NIE wisi na jednym dniu.

    Nazwiska maskowane tak samo jak w rankingu zysku i bez kraju — z tego samego
    powodu (patrz `_leaderboard_rows`).
    """
    session = SessionLocal()
    try:
        accs = (session.query(Account)
                .filter(Account.status.in_(("active", "funded"))).all())
        if not accs:
            return []
        # Jedno zapytanie na CALA tabele zamiast jednego na konto: przy dwoch
        # tysiacach kont wersja per-konto to dwa tysiace round-tripow. Wiersze
        # kont spoza listy odsiewamy w Pythonie — to tansze niz IN z 2000 id.
        dzien_kol = func.date(func.coalesce(Trade.closed_at, Trade.opened_at))
        per_day: dict[int, dict[str, float]] = {}
        for aid, dzien, pnl in (session.query(Trade.account_id, dzien_kol, func.sum(Trade.pnl))
                                .filter(Trade.status == "closed")
                                .group_by(Trade.account_id, dzien_kol).all()):
            if dzien:
                per_day.setdefault(aid, {})[str(dzien)] = round(float(pnl or 0), 2)

        tr_ids = {a.trader_id for a in accs if a.trader_id}
        traderzy = {t.id: t for t in session.query(Trader)
                    .filter(Trader.id.in_(tr_ids)).all()} if tr_ids else {}

        rows = []
        for a in accs:
            dni = per_day.get(a.id)
            if dni is None:
                # Konta czytane z MT5 nie maja wierszy w `trades` — dzien po dniu
                # odtwarzamy ze snapshotow. Tylko dla nich, bo to zapytanie na konto.
                dni = _recap_days(session, a.id, datetime.min, datetime.max, [])
            if len(dni) < DISCIPLINE_MIN_DAYS:
                continue

            budzet = (a.max_daily_loss_pct or 0) / 100.0 * a.initial_balance
            czyste = (sum(1 for v in dni.values() if v > -0.5 * budzet)
                      if budzet > 0 else len(dni))
            # UDZIAL czystych dni, nie ich LICZBA: przy liczbie te 40 punktow
            # mierzy staz, a nie zachowanie — konto bez jednego potkniecia przez
            # dwanascie dni nigdy nie doszloby wyzej niz 12/40 i przegrywaloby
            # z niechlujnym kontem, ktore po prostu handluje dluzej. Dlugosc
            # historii pilnuje DISCIPLINE_MIN_DAYS i rozstrzyga remisy.
            #
            # Ocena dnia jest STOPNIOWA, a nie zero-jedynkowa: strata zjadajaca
            # 36% dziennego budzetu i strata zjadajaca 4% to nie to samo
            # zachowanie, a przy progu binarnym oba dni wygladaja identycznie.
            # Polowa budzetu to punkt, w ktorym dzien przestaje sie liczyc.
            if budzet > 0:
                oceny = [1.0 - min(1.0, max(0.0, -v) / budzet / 0.5) for v in dni.values()]
                clean_pts = round(40 * sum(oceny) / len(oceny))
            else:
                clean_pts = 40

            cfg = rules.config_from_account(a)
            m = rules.display_metrics(cfg, balance=a.balance, equity=a.equity,
                                      peak_equity=a.peak_equity,
                                      day_start_equity=a.day_start_equity,
                                      trading_days=len(dni))
            zapas = max(0.0, min(1.0, 1 - (m["overall_dd_used_pct"] or 0) / 100.0))
            buffer_pts = round(30 * zapas)

            # Udzial najlepszego dnia liczymy w sumie dni ZYSKOWNYCH, nie w wyniku
            # netto: netto bywa zerem albo minusem i ulamek traci sens.
            zysk = sum(v for v in dni.values() if v > 0)
            najlepszy = max(dni.values())
            udzial = najlepszy / zysk if zysk > 0 and najlepszy > 0 else None
            consist_pts = max(0, min(30, round(30 * (1 - udzial)))) if udzial is not None else 0

            tr = traderzy.get(a.trader_id)
            rows.append({"account_id": a.id, "trader_id": a.trader_id,
                         "trader": _mask_name(a.trader_name or (tr.full_name if tr else "")),
                         "status": a.status, "account_size": a.initial_balance,
                         "score": int(clean_pts + buffer_pts + consist_pts),
                         "clean_days": czyste, "trading_days": len(dni),
                         "buffer_pct": round(zapas * 100),
                         "top_day_share": round(udzial * 100) if udzial is not None else None,
                         "clean_pts": int(clean_pts), "buffer_pts": int(buffer_pts),
                         "consist_pts": int(consist_pts)})
        # Remis rozstrzyga liczba dni: dluzej utrzymana dyscyplina znaczy wiecej.
        rows.sort(key=lambda r: (r["score"], r["trading_days"]), reverse=True)
        return rows
    finally:
        session.close()


def _discipline_cached() -> list[dict]:
    """CALA lista z 60-sekundowym cache.

    Drozsza od rankingu zysku (dni po dniach, nie samo saldo), a zmienia sie
    najwyzej raz na dobe — nie ma powodu liczyc jej co wejscie. Cache trzyma
    komplet, a nie czubek, bo `/api/me/discipline` potrzebuje miejsca tradera
    takze wtedy, gdy stoi poza pierwsza dziesiatka.
    """
    now = monotonic()
    if _DISCIPLINE_CACHE["data"] is None or now - _DISCIPLINE_CACHE["ts"] >= 60:
        _DISCIPLINE_CACHE.update(ts=now, data=_discipline_rows())
    return _DISCIPLINE_CACHE["data"]


@app.get("/api/discipline")
def discipline_board():
    """Czubek rankingu dyscypliny — publicznie, bez identyfikatorow.

    `account_id`/`trader_id` sluza wylacznie do odnalezienia wlasnego wiersza
    w `/api/me/discipline`. Na zewnatrz nie wychodza: zestawione z rankingiem
    zysku rozmaskowalyby, kto jest kim.
    """
    return [{k: v for k, v in r.items() if k not in ("account_id", "trader_id")}
            for r in _discipline_cached()[:LEADERBOARD_LIMIT]]


@app.get("/api/me/discipline")
def my_discipline(trader: Trader = Depends(auth.current_trader)):
    """Miejsce tradera na liscie — jego wlasne, wiec bez maskowania.

    Bez tego ekran nie umie powiedziec nic pewnego: lista jest maskowana (wiec
    trader sie na niej nie rozpozna) i uciecia do dziesieciu (wiec nieobecnosc
    nie znaczy „nie zakwalifikowales sie"). Licznik `trading_days_count` tez
    tu nie wystarczy — potrafi pokazywac dni, ktorych nie ma w `trades`.
    """
    pelna = _discipline_cached()
    moje = [(i + 1, r) for i, r in enumerate(pelna) if r["trader_id"] == trader.id]
    if not moje:
        return {"ranked": False, "min_days": DISCIPLINE_MIN_DAYS}
    miejsce, r = min(moje, key=lambda x: x[0])
    return {"ranked": True, "min_days": DISCIPLINE_MIN_DAYS, "rank": miejsce,
            "of": len(pelna), "score": r["score"], "clean_days": r["clean_days"],
            "trading_days": r["trading_days"]}


def _qr_svg(url: str) -> str:
    """Kod QR do weryfikacji — inline SVG, żeby dokument był samowystarczalny
    (żadnego zewnętrznego generatora, który kiedyś padnie i zostawi puste pole).

    Ciemne moduły; białe tło i margines ciszy daje CSS. Odwrotny układ (jasne
    moduły na ciemnym) skanuje się znacznie gorzej.
    """
    try:
        import io
        import segno
        buf = io.BytesIO()
        segno.make(url, error="q").save(buf, kind="svg", border=0, dark="#050914",
                                        light=None, xmldecl=False, svgns=True, omitsize=True)
        return buf.getvalue().decode()
    except Exception as e:  # pragma: no cover - brak segno nie może wywalić certyfikatu
        print(f"[cert] nie udało się zbudować QR: {e}")
        return ""


def _public_base(request: Request) -> str:
    """Adres, pod którym dokument JEST serwowany — stąd bierze się link w QR.

    Świadomie NIE z APP_BASE_URL: gdyby ktoś zapomniał go przestawić po wdrożeniu
    na domenę, kod QR na wydanych certyfikatach prowadziłby na localhost. Host
    z żądania zawsze zgadza się z tym, co widzi odbiorca. Za proxy (Caddy/nginx)
    wartość bierze się z nagłówków X-Forwarded-*, które uvicorn honoruje przy
    `--proxy-headers`.
    """
    try:
        base = str(request.base_url).rstrip("/")
        if base:
            return base
    except Exception:  # pragma: no cover
        pass
    return settings.app_base_url.rstrip("/")


# Znaczniki pochodzenia wiersza — wyłącznie do ewidencji w panelu. Certyfikat
# jest dokumentem dla klienta i żaden z nich nie ma prawa się na nim wydrukować.
_NOTATKI_WEWNETRZNE = {payout_import.IMPORT_NOTE, payoutbot.NOTATKA}


def _cert_ctx(request, *, headline_plain, eyebrow, trader_name, amount_label, amount,
              blurb, meta, cert_token, seal, note=None, variant="pass", bare=False,
              amount_icon=None) -> dict:
    """Wspólny kontekst obu certyfikatów — jeden szablon, dwa warianty.

    Świadomie BEZ numeru rachunku MT5: dokument idzie na zewnątrz, a numer konta
    nikomu tam nie służy. Weryfikację zapewnia ID certyfikatu i kod QR.

    `bare` zdejmuje ze strony wszystko poza samą kartą (przyciski, stopkę, marginesy
    na całą wysokość okna). Dzięki temu ZWYKŁY zrzut całej strony jest już gotową
    grafiką certyfikatu i nie zależy od tego, czy zewnętrzna przeglądarka umie
    kadrować po selektorze — patrz `certshot.py`.
    """
    weryfikacja = f"{_public_base(request)}/verify/{cert_token}"
    return {
        "site_name": settings.site_name,
        "ga_id": settings.ga_measurement_id,
        "clarity_id": settings.clarity_project_id,
        "headline_plain": headline_plain,
        "eyebrow": eyebrow,
        "trader_name": trader_name or "—",
        "amount_label": amount_label, "amount": amount, "blurb": blurb,
        "meta": meta, "note": note, "bare": bool(bare),
        "cert_token": cert_token, "seal": seal, "variant": variant,
        "verify_url": f"/verify/{cert_token}",
        "verify_full_url": weryfikacja,
        "qr_svg": _qr_svg(weryfikacja),
        "amount_icon": amount_icon,
    }


VUSDT_COIN = "/static/img/vusdt.svg"


def _cert_kwota(p: Payout) -> tuple[str, str]:
    """Kwota wypłaty na dokument i ikona waluty przed nią.

    Decyzja właściciela: KAŻDA wypłata jest prezentowana w vUSDT — zamiast „$"
    stoi moneta tokena. Rozmiar konta zostaje w „$" (to denominacja konta, nie
    wypłaty). Pojedynczy rekord i tak weryfikuje /verify po ID, które pokazuje
    realną metodę.
    """
    return payoutbot.kwota_txt(p.trader_share).removeprefix("$"), VUSDT_COIN


@app.middleware("http")
async def _html_no_cache(request: Request, call_next):
    """Strony HTML zawsze swieze: assety maja ?v=, ale sam HTML nie — przegladarka
    potrafila trzymac stara strone z linkami do starych wersji."""
    resp = await call_next(request)
    if resp.headers.get("content-type", "").startswith("text/html"):
        # Strony z danymi konta nie trafiają do pamięci podręcznej: po wylogowaniu „Wstecz” ich nie pokaże.
        prywatna = request.url.path.startswith(("/portal", "/admin", "/trade", "/dashboard"))
        resp.headers["Cache-Control"] = "no-store" if prywatna else "no-cache"
    return resp


# CSP bez script-src/style-src: strony mają skrypty inline i zewnętrzne (Stripe,
# Google, analityka), a ścisła lista bez pełnego audytu wyłączyłaby checkout.
# Te dyrektywy niczego nie blokują: osadzanie w cudzej ramce (clickjacking na
# wypłatach), podmianę <base> i wtyczki.
_NAGLOWKI_BEZPIECZENSTWA = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), usb=(), interest-cohort=()",
    "Content-Security-Policy": "frame-ancestors 'self'; base-uri 'self'; object-src 'none'",
}


@app.middleware("http")
async def _naglowki_bezpieczenstwa(request: Request, call_next):
    resp = await call_next(request)
    for k, v in _NAGLOWKI_BEZPIECZENSTWA.items():
        resp.headers.setdefault(k, v)
    return resp


@app.get("/api/verify/{cert_token}")
def verify_api(request: Request, cert_token: str):
    """Dane certyfikatu dla podgladu na landingu.

    Token JEST przepustka do dokumentu (tak samo otwiera /certificate/{t}),
    wiec zwracamy dokladnie to, co widac na samym certyfikacie."""
    session = SessionLocal()
    try:
        cert = session.query(Certificate).filter(Certificate.cert_token == cert_token).first()
        if cert:
            acc = session.get(Account, cert.account_id)
            kind, when = cert.kind, cert.issued_at
        else:
            acc = session.query(Account).filter(Account.cert_token == cert_token).first()
            kind = when = None
            if acc and _cert_eligible(acc):
                kind = "funded" if acc.status == "funded" else "phase_1"
                when = acc.closed_at or acc.created_at
            else:
                acc = None
        weryfikacja = f"{_public_base(request)}/verify/{cert_token}"
        if acc:
            eyebrow, _seal = CERT_KINDS.get(kind, ("Evaluation passed", "Passed"))
            data = (when or datetime.now(timezone.utc)).strftime("%d %b %Y")
            return {"found": True, "variant": "pass", "eyebrow": eyebrow,
                    "amount_label": "Account size", "amount": f"${acc.initial_balance:,.0f}",
                    "trader_name": acc.trader_name or "—",
                    "meta": [{"value": data, "label": "Date"},
                             {"value": f"{acc.steps}-Step" if acc.steps else "Instant funding",
                              "label": "Program"}],
                    "cert_token": cert_token, "qr_svg": _qr_svg(weryfikacja),
                    "open_url": f"/certificate/{cert_token}"}
        payout = session.query(Payout).filter(Payout.cert_token == cert_token).first()
        if payout:
            pacc = session.get(Account, payout.account_id)
            kwota, ikona = _cert_kwota(payout)
            data = (payout.ts or datetime.now(timezone.utc)).strftime("%d %b %Y")
            return {"found": True, "variant": "payout", "eyebrow": "Payout",
                    "amount_label": "For the amount of", "amount": kwota, "amount_icon": ikona,
                    "trader_name": (pacc.trader_name if pacc else None) or "—",
                    "meta": [{"value": data, "label": "Date"},
                             {"value": f"${(pacc.initial_balance if pacc else 0):,.0f}",
                              "label": "Account size"}],
                    "cert_token": cert_token, "qr_svg": _qr_svg(weryfikacja),
                    "open_url": f"/payout/{cert_token}"}
        raise HTTPException(404, "Certificate not found")
    finally:
        session.close()


@app.get("/certificate/{cert_token}", response_class=HTMLResponse)
def certificate(request: Request, cert_token: str):
    """Certyfikat po NIEODGADYWALNYM tokenie — link można udostępniać publicznie,
    ale nie da się enumerować cudzych certyfikatów po ID.

    Najpierw szukamy w tabeli `certificates` (osobny dokument za każdy etap),
    a dopiero potem w starym `Account.cert_token` — inaczej linki wydane
    wcześniej przestałyby działać.
    """
    session = SessionLocal()
    try:
        cert = session.query(Certificate).filter(Certificate.cert_token == cert_token).first()
        if cert:
            acc = session.get(Account, cert.account_id)
            kind, when = cert.kind, cert.issued_at
        else:
            acc = session.query(Account).filter(Account.cert_token == cert_token).first()
            if not acc or not _cert_eligible(acc):
                raise HTTPException(404, "Certificate not found")
            kind = "funded" if acc.status == "funded" else "phase_1"
            when = acc.closed_at or acc.created_at
        if not acc:
            raise HTTPException(404, "Certificate not found")

        data = (when or datetime.now(timezone.utc)).strftime("%d %b %Y")
        eyebrow, seal = CERT_KINDS.get(kind, ("Evaluation passed", "Passed"))
        blurb = {
            "phase_1": "This trader has passed Phase 1 of the evaluation, reaching the profit "
                       "objective while staying inside the daily loss and drawdown limits.",
            "phase_2": "This trader has passed Phase 2 of the evaluation, confirming the "
                       "consistency required before trading a funded account.",
            "funded":  "This trader has been granted a funded account after meeting every "
                       "objective of the evaluation, demonstrating consistency and disciplined "
                       "risk management.",
        }.get(kind, "This trader has passed the evaluation.")
        ctx = _cert_ctx(
            request, headline_plain="Certificate", eyebrow=eyebrow,
            trader_name=acc.trader_name,
            amount_label="Account size", amount=f"${acc.initial_balance:,.0f}",
            blurb=blurb,
            meta=[("Date", data),
                  ("Program", f"{acc.steps}-Step" if acc.steps else "Instant funding")],
            cert_token=cert_token, seal=seal,
        )
        return jinja.TemplateResponse(request, "certificate.html", ctx)
    finally:
        session.close()


@app.get("/payout/{cert_token}", response_class=HTMLResponse)
def payout_certificate(request: Request, cert_token: str, bare: int = 0):
    """Certyfikat wypłaty — publiczny link po nieodgadywalnym tokenie.

    Bez rozbicia na zysk/split/metodę: to są dane wewnętrzne rachunku, a dokument
    ma potwierdzać JEDNO — że wypłata w tej kwocie została zrealizowana.

    `?bare=1` zwraca samą kartę, bez przycisków i stopki — to jest widok, który
    zrzuca `certshot.py` przed wysłaniem grafiki na Telegrama.
    """
    session = SessionLocal()
    try:
        p = session.query(Payout).filter(Payout.cert_token == cert_token).first()
        if not p:
            raise HTTPException(404, "Certificate not found")
        acc = session.get(Account, p.account_id)
        when = (p.ts or datetime.now(timezone.utc)).strftime("%d %b %Y")
        # Kwota bez groszy, gdy okrągła — „$9,070" czyta się lepiej niż „$9,070.00",
        # ale przy 1 049,78 nie wolno zgubić reszty. Ta sama funkcja składa podpis
        # posta na Telegramie: rozjazd między dokumentem a podpisem byłby widoczny.
        kwota, ikona = _cert_kwota(p)
        ctx = _cert_ctx(
            request,
            headline_plain="Payout certificate",
            eyebrow="Payout",
            trader_name=(acc.trader_name if acc else None),
            amount_label="For the amount of", amount=kwota, amount_icon=ikona,
            blurb=("This trader has earned a payout, reflecting the discipline and risk "
                   "management required to trade a funded account. Their profit share has been "
                   "released in full."),
            meta=[("Date", when),
                  ("Account size", f"${(acc.initial_balance if acc else 0):,.0f}")],
            # Notatka księgowa jest dla nas, nie dla klienta — znaczniki pochodzenia
            # („imported from records", „payout bot") nie mają prawa wyjść na dokument.
            note=(None if (p.note or "").strip().lower() in _NOTATKI_WEWNETRZNE
                  else p.note),
            cert_token=cert_token, seal="Paid", variant="payout", bare=bool(bare),
        )
        return jinja.TemplateResponse(request, "certificate.html", ctx)
    finally:
        session.close()


# Odczyty, przy ktorych warto dogonic silnik: lista kont tradera (portal),
# lista kont admina i ranking. Reszta API zostaje szybka.
_LAZY_TICK_PATHS = {"/api/me/accounts", "/api/accounts", "/api/leaderboard"}
# Payout BOT dostaje do tego ANONIMOWY ruch z landingu: strona publiczna pobiera
# /api/public/stats przy kazdym wejsciu (site.js), a /api/leaderboard woła juz
# tylko zalogowany portal. Ciezki lazy-tick equity zostaje na starym zbiorze —
# guard payoutu to dwa male odczyty app_settings, wiec moze jechac szerzej.
_PAYOUT_TICK_PATHS = _LAZY_TICK_PATHS | {"/api/public/stats"}


# Puls do partnera: kiedy ostatnio poszedł i jak rzadko wolno. Pięć minut,
# bo licznik po tamtej stronie zmienia się kilka razy dziennie, a nie co
# minutę — częściej byłoby pukaniem bez powodu.
_OSTATNI_PING_PARTNERA = 0.0
_PING_PARTNERA_SEK = 300


def _ping_partnera() -> None:
    """Dorzuca uderzenie budzikowi partnera, jeśli minęło dość czasu.

    Partner ma ten sam problem co my — konto Hobby, dwa sloty crona zajęte
    przez ten panel — więc jego licznik miejsc odświeża się RUCHEM. Ruch na
    jego stronie chodzi falami razem z kampaniami, a panel odzywa się przez
    cały dzień, więc stąd dokładamy mu pulsu.

    Adres wyłącznie ze zmiennej środowiskowej: oba repozytoria są publiczne,
    a nazwy partnera w kodzie być nie może (`test_domena_partnera_nie_siedzi_w_kodzie`).

    Nic tu nie może wywrócić requestu ani go opóźnić: cudzy endpoint to cudza
    dostępność. Krótki timeout i połknięty wyjątek są tu cechą, nie
    niedbalstwem.
    """
    global _OSTATNI_PING_PARTNERA
    baza = settings.partner_pay_base_url
    if not baza:
        return
    teraz = time.time()
    if teraz - _OSTATNI_PING_PARTNERA < _PING_PARTNERA_SEK:
        return
    _OSTATNI_PING_PARTNERA = teraz
    try:
        # Znacznik w adresie, zeby w logach partnera dalo sie odroznic puls
        # STAD od pulsu z jego wlasnego ruchu. Bez tego nie da sie
        # odpowiedziec na pytanie "czy ta droga w ogole dziala".
        # Nagłówek przeglądarki NIE jest ozdobą. Strona partnera stoi za
        # Cloudflare, który goły request z Pythona odrzuca jako bota —
        # `urllib` bez tego dostaje 403 (kod 1010) i puls nie dociera wcale.
        # Ta sama pułapka wywróciła kiedyś `spots-sync` i objawiała się tak
        # samo: wszystko po naszej stronie wygląda na sprawne.
        zadanie = urllib.request.Request(
            baza + "/api/spots-ping?src=panel",
            headers={"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                                    "Chrome/125.0 Safari/537.36")})
        odp = urllib.request.urlopen(zadanie, timeout=4).read(200)
        # Log takze przy POWODZENIU. Cisza przy sukcesie znaczy, ze nie da sie
        # odroznic "puls poszedl" od "adresu nie ma w srodowisku, wiec funkcja
        # wyszla na samym poczatku" — a to dwa zupelnie rozne stany.
        print(f"[partner-ping] poszedl, odpowiedz: {odp[:80]!r}")
    except Exception as e:  # pragma: no cover - cudza dostepnosc to nie nasz blad
        print(f"[partner-ping] nie odpowiedzial: {e}")


async def _lazy_tick() -> None:
    """Dogania silnik przy wejściu na dashboard — dla hostingu bezserwerowego.

    Poller nie ma tam procesu, w którym mógłby się kręcić, a cron Vercela na
    koncie Hobby chodzi raz na dobę. Bez tego konta stoją w miejscu. Zamiast
    trzymać stan w pamięci (instancja i tak ginie po requeście) pytamy bazę
    o najświeższy snapshot: jeśli jest starszy niż `LAZY_TICK_SEC`, robimy jeden
    przebieg. Efekt: konta żyją dokładnie wtedy, gdy ktoś na nie patrzy.
    """
    okno = settings.lazy_tick_sec
    if okno <= 0:
        return
    session = SessionLocal()
    try:
        ostatni = session.query(func.max(EquitySnapshot.ts)).scalar()
    finally:
        session.close()
    if ostatni is not None:
        teraz = datetime.now(timezone.utc)
        # Postgres oddaje TIMESTAMP bez strefy — porównujemy w tej samej skali.
        if ostatni.tzinfo is None:
            teraz = teraz.replace(tzinfo=None)
        if (teraz - ostatni).total_seconds() < okno:
            return
    try:
        await poller.tick_once()
    except Exception as e:  # pragma: no cover - nie wywalamy odczytu przez tick
        print(f"[lazy-tick] błąd przebiegu: {e}")


#: Zadania z ruchu strony (recap, leady, treści, Reach, partner) — najwyżej raz
#: na tyle sekund na instancję. 0 = przy każdym requeście (testy).
SWEEP_RUCHU_CO_S = float(os.getenv("TRAFFIC_SWEEP_SEC", "30"))
_OSTATNI_SWEEP_RUCHU = -1e9


@app.middleware("http")
async def _lazy_tick_middleware(request: Request, call_next):
    if request.url.path in _PAYOUT_TICK_PATHS:
        if settings.lazy_tick_sec > 0 and request.url.path in _LAZY_TICK_PATHS:
            await _lazy_tick()
        # Payout BOT łapie swój dzienny slot na ruchu strony — landing pobiera
        # /api/public/stats przy każdym wejściu, więc ruch z reklam publikuje
        # o WYLOSOWANEJ minucie, a nie o godzinie crona. Guard to dwa małe
        # odczyty app_settings; realny przebieg zdarza się raz na dobę. Celowo
        # NIEZALEŻNIE od LAZY_TICK_SEC: post nie może wisieć na włączeniu
        # doganiania silnika ryzyka. `PAYOUTBOT_ON_TRAFFIC=false` to wyłącznik
        # awaryjny (i furtka dla testów, które biją w te ścieżki bez intencji
        # tworzenia wypłat).
        if settings.payoutbot_on_traffic:
            await run_in_threadpool(_payout_bot_tick, _public_base(request))
        # Reszta zadań z ruchu najwyżej raz na SWEEP_RUCHU_CO_S na instancję.
        # Każde ma własny strażnik w bazie, ale sam odczyt strażników przy
        # KAŻDYM wejściu na landing to kilkanaście zapytań przed odpowiedzią.
        # Opóźnienie ≤ 30 s nie ma znaczenia dla żadnego z nich.
        global _OSTATNI_SWEEP_RUCHU
        teraz_m = time.monotonic()
        if teraz_m - _OSTATNI_SWEEP_RUCHU < SWEEP_RUCHU_CO_S:
            return await call_next(request)
        _OSTATNI_SWEEP_RUCHU = teraz_m
        # Dzienny recap analogicznie z ruchu: pierwszy request po 06:00 czasu
        # polskiego go wysyła (godziny i guardu raz-na-dobę pilnuje
        # push.daily_recap), cron /api/tick o 15:00 UTC tylko dosyła w dni bez
        # wejść. Przed 06:00 to czysty test zegara — zero zapytań do bazy.
        if settings.recap_on_traffic:
            await run_in_threadpool(push.daily_recap)
            # Przegląd tygodnia na tym samym ruchu i z tą samą logiką: sam
            # sprawdza, czy jest poniedziałek po 06:00, i ma własny guard
            # raz-na-tydzień. W pozostałe dni to jeden test zegara.
            await run_in_threadpool(push.weekly_review)
        # Follow-upy leadów na tym samym ruchu: przypomnienia z terminem i nudge
        # „nikt nie wziął od 30 minut" liczą się w minutach, a cron Hobby chodzi
        # raz na dobę. Guard raz-na-LEADS_SWEEP_MIN siedzi w _lead_sweep_z_ruchu.
        if settings.leads_on_traffic:
            await run_in_threadpool(_lead_sweep_z_ruchu)
        # Kolejka tresci na tym samym ruchu. Bez tego posty wychodza wylacznie
        # o godzinie crona, a wylosowane pory publikacji sa dekoracja.
        if settings.content_on_traffic:
            await run_in_threadpool(_content_sweep_z_ruchu)
            # Lustra kanałów z panelu Telegram: ten sam ruch, ten sam wyłącznik.
            # Rytm (N postów na dobę) i blokadę między instancjami trzyma `tgpanel`.
            await run_in_threadpool(_tgpanel_tick_z_ruchu)
        # Reach BOT: posty wrzucone na kanał ręcznie dochodzą webhookiem, a gdy
        # ten milczy — tym skanem. Throttle raz na 10 min siedzi w `reach`.
        if settings.reach_scan_on_traffic:
            await run_in_threadpool(_reach_skan)
        # Uprzejmosc wobec partnera: jego licznik miejsc tez budzi sie ruchem,
        # a nasz panel chodzi rowniej niz jego kampanie. Wlasny throttle
        # w srodku, wiec to najczesciej jeden test zegara.
        if settings.partner_ping_on_traffic:
            await run_in_threadpool(_ping_partnera)
        # Testowe wypłaty vUSDT domykają się z łańcucha także bez otwartego portalu.
        if vusdt.enabled():
            await run_in_threadpool(_vusdt_sweep)
    return await call_next(request)


@app.middleware("http")
async def _powiadomienia_po_odpowiedzi(request: Request, call_next):
    """Maile i powiadomienia lecą PO odesłaniu odpowiedzi, nie w jej trakcie.

    SMTP to kilkanaście round-tripów do Brevo, a `notify.send` siedzi w środku
    POST-a, na który ktoś patrzy — sama rejestracja czekała przez to 706 ms.
    Runtime Pythona na Vercelu strumieniuje odpowiedź, a wywołanie funkcji żyje
    aż BackgroundTask się skończy: klient dostaje odpowiedź od razu, a mail i
    tak wychodzi w tym samym wywołaniu, więc nic nie przepada.

    Gdy handler rzuci wyjątkiem, zadania giną razem z nim — i o to chodzi:
    powiadomienie o operacji, która się nie udała, nie ma prawa wyjść.
    """
    with notify.kolejkuj() as zadania:
        response = await call_next(request)
    if zadania:
        wczesniejsze = response.background
        async def _wyslij() -> None:
            if wczesniejsze is not None:
                await wczesniejsze()
            for fn, args in zadania:
                await run_in_threadpool(fn, *args)
        response.background = BackgroundTask(_wyslij)
    return response


def _require_cron(x_admin_token: str | None = Header(default=None),
                  authorization: str | None = Header(default=None)) -> None:
    """Wpuszcza crona (Bearer CRON_SECRET) albo admina (X-Admin-Token).

    Osobno od `auth.require_admin`, bo tam nagłówek Bearer jest interpretowany
    jako token tradera — cron ma własny sekret i nie ma konta w systemie.
    """
    if settings.admin_token and x_admin_token \
            and secrets.compare_digest(x_admin_token, settings.admin_token):
        return
    sekret = settings.cron_secret
    if sekret and authorization and authorization.lower().startswith("bearer "):
        if secrets.compare_digest(authorization.split(" ", 1)[1].strip(), sekret):
            return
    raise HTTPException(401, "Not allowed to trigger the risk engine")


@app.api_route("/api/cron/risk", methods=["GET", "POST"], include_in_schema=False, dependencies=[Depends(_require_cron)])
async def api_cron_risk():
    """Silnik ryzyka co minute: realne rachunki MT5, terminal PTF, Trade BOT.

    Wola go cron Vercela (`vercel.json`, plan Pro: `* * * * *`) z naglowkiem
    `Authorization: Bearer <CRON_SECRET>`, ktory Vercel dolacza sam. Konto,
    za ktore trader zaplacil, nie moze czekac na limit dziennej straty do
    jutra, a plany Trade BOT-a maja zamykac sie o czasie, nie przy dobowym
    ticku. GET jest obsluzony, bo wiekszosc schedulerow puka wlasnie GET-em.

    NIE jest to `/api/tick` z wieksza czestotliwoscia. Tamten przy okazji
    odpala payout bota, powiadomienia push, dzienne i tygodniowe podsumowania,
    odzyskiwanie porzuconych koszykow, follow-upy leadow i PUBLIKACJE TRESCI
    na kanale. Puszczenie tego 1440 razy dziennie zamiast raz nie byloby
    optymalizacja, tylko awaria.

    Bledy pojedynczych kont sa wyciszane w `tick_ryzyka` (kazde ma wlasny
    `try`), ale awaria bazy czy feedu przechodzi tu na wierzch jako 500 —
    celowo. Alert od schedulera jest jedynym monitoringiem, jaki mamy; ciche
    200 przy martwym silniku byloby gorsze niz jego brak.
    """
    return await poller.tick_ryzyka()


@app.api_route("/api/cron/crypto", methods=["GET", "POST"], include_in_schema=False,
               dependencies=[Depends(_require_cron)])
async def api_cron_crypto():
    """Wpłaty USDT (TRC-20) co minutę: dopasuj przelewy na portfel do zamówień
    krypto, przeterminuj te bez wpłaty po 24 h. Bez żywych zamówień krypto nie
    pyta TronGrid wcale."""
    session = SessionLocal()
    try:
        oplacone = await asyncio.to_thread(crypto_pay.sprawdz, session)
    finally:
        session.close()
    if oplacone:
        await _kopnij_provisioning("cron/crypto")
    return {"paid": oplacone}


#: Ile sekund z `maxDuration` (60 s, vercel.json) wolno zużyć zadaniom crona
#: po przebiegu kont — zapas na odpowiedź i na wolniejszy ostatni krok.
TICK_BUDZET_S = 48.0
#: Próbkowanie świec: tyle sekund co minutę, reszta minuty to zapas na zapis.
CANDLES_BUDZET_S = 55.0


@app.api_route("/api/cron/candles", methods=["GET", "POST"], include_in_schema=False, dependencies=[Depends(_require_cron)])
async def api_cron_candles():
    """Świece M1 z mid dla cienkich rynków (`markets.PROBKOWANE`): cron Vercela co minutę,
    przez ~52 s próbka co sekundę, jeden zapis na końcu. Gdy skonfigurowano konto MetaApi
    (`METAAPI_CANDLES_ACCOUNT_ID`), pierwsze sekundy przebiegu dociągają historię 1m
    sprzed wdrożenia i łatają dziury. Wątek, bo próbkowanie śpi."""
    return await asyncio.to_thread(terminal.cron_swiece, CANDLES_BUDZET_S)


@app.api_route("/api/tick", methods=["GET", "POST"], include_in_schema=False, dependencies=[Depends(_require_cron)])
async def api_tick(request: Request):
    """Jeden przebieg silnika ryzyka — dla hostingu bez procesu w tle.

    Na zwykłym serwerze poller kręci się sam co `POLL_INTERVAL_SEC` i ten
    endpoint jest tylko awaryjnym „szturchnięciem". Na hostingu bezserwerowym
    (Vercel) proces nie żyje między requestami, więc to cron trzyma silnik przy
    życiu — wtedy ustaw POLLER_ENABLED=false i wal tu cronem. GET jest
    obsłużony, bo Vercel Cron uderza właśnie metodą GET.
    """
    # Payout BOT idzie PIERWSZY: poller przy wielu kontach potrafi zjeść cały
    # `maxDuration` funkcji i post nigdy by nie wyszedł. Dla payoutów cron jest
    # BACKSTOPEM (raz na dobę, po Hobby potrafi się spóźnić do godziny) —
    # publikuje od początku okna; wylosowany slot łapią ticki z ruchu strony.
    # Adres certyfikatu bierzemy z APP_BASE_URL, a NIE z hosta żądania — i tylko
    # tutaj. Ten link nie wraca do nikogo, kto ogląda odpowiedź: idzie do usługi
    # robiącej zrzut i stamtąd na publiczny kanał. Vercel woła crona pod adresem
    # wdrożenia (`*.vercel.app`), a ten jest za ochroną deploymentu — cron ma
    # własny sekret i wchodzi, ale przeglądarka usługi już nie i sfotografowała
    # ekran logowania Vercela. Taki „certyfikat" wyszedł na kanał 2026-08-08.
    start = time.monotonic()
    baza = settings.app_base_url.rstrip("/")
    payout = _payout_bot_tick(baza if baza.startswith("https://") else _public_base(request),
                              backstop=True)
    wynik = await poller.tick_once()
    # Każde dalsze zadanie w osłonie: wyjątek w jednym (np. recap) wywracał
    # CAŁY cron do 500 i reszta doby przepadała. Do tego budżet czasu — cron
    # chodzi raz na dobę, a Vercel ubija funkcję po `maxDuration` (60 s);
    # lepiej świadomie pominąć ogon z wpisem w logu niż stracić wszystko.
    def zadanie(nazwa, fn, domyslnie):
        zostalo = TICK_BUDZET_S - (time.monotonic() - start)
        if zostalo <= 0:
            print(f"[tick] {nazwa}: pominięte — koniec budżetu czasu", flush=True)
            return domyslnie
        try:
            return fn()
        except Exception as e:  # pragma: no cover - jedno zadanie nie wywraca crona
            print(f"[tick] {nazwa}: błąd {e}", flush=True)
            return domyslnie

    # Dzienny recap normalnie wychodzi z ruchu strony od 06:00 czasu polskiego
    # (middleware wyżej) — tu jest tylko zapasem na dzień bez wejść;
    # push.daily_recap() sam pilnuje godziny, guardu raz-na-dobę i ciszy bez
    # transakcji.
    recap = zadanie("daily_recap", push.daily_recap, {"sent": 0})
    # Przegląd tygodnia tym samym trybem — zapas na poniedziałek bez wejść.
    weekly = zadanie("weekly_review", push.weekly_review, {"sent": 0})
    zadanie("terminal_logins", terminal.wyczysc_logowania, {"deleted": 0})
    # Baza partnerów (darmowy Supabase) usypia po tygodniu ciszy — dobowe szturchnięcie.
    zadanie("referral_keepalive", polecenia.podtrzymaj, {"alive": False})
    # „Scale your progress" raz w tygodniu (poniedzialek) — na tym samym cronie
    # z tego samego powodu co recap. Wlasny odstep 21 dni w `_upsell_nudge`
    # sprawia, ze recznie odpalony endpoint i ten przebieg sie nie dubluja.
    nudge = (zadanie("upsell_nudge", _upsell_nudge, {"sent": 0})
             if datetime.now(timezone.utc).weekday() == 0 else {"sent": 0})
    # Porzucone koszyki — tu samo zamowienie niesie znacznik `recovery_sent_at`,
    # wiec deduplikacja nie zalezy od tego, jak czesto ten cron chodzi.
    recovery = zadanie("checkout_recovery", _checkout_recovery, {"sent": 0})
    # Przypomnienia o leadach — na czat dzialu, nie do klienta. Wlasna
    # deduplikacja po historii leada, wiec czestotliwosc crona nie ma znaczenia.
    leady = zadanie("lead_followups", _lead_followups, {"sent": 0})
    # Saldo dostawcy zasięgu. Raz na dobę wystarczy: alert ma ostrzec ZANIM
    # konto zejdzie do zera, a nie dopiero przy odrzuconym zamówieniu.
    zasieg = zadanie("reach_saldo", _reach_saldo_tick, None)
    zadanie("reach_skan", _reach_skan, None)
    # Kolejka treści: JEDEN zaległy post na przebieg. Przy przenosinach archiwum
    # to jest cały sens — treść ma wracać rytmem, nie zrzutem 47 postów naraz.
    tresc = zadanie("channel_posts", _content_tick, {"sent": 0})
    zadanie("tg_mirrors", _tgpanel_tick, {"sent": 0})
    # Rozmowy supportu bez ruchu od tygodnia zamykają się same — porządek
    # w skrzynce zespołu i w liście rozmów tradera.
    bilety = zadanie("ticket_autoclose", _ticket_autoclose, {"closed": 0})

    # Retencja snapshotów equity NA KOŃCU i tylko z resztką budżetu — to
    # sprzątanie, nie może zjadać czasu zadaniom, które coś komuś wysyłają.
    # Tylko z crona (raz na dobę wystarcza), nigdy z lazy-ticku.
    def sprzatanie():
        sesja_prune = SessionLocal()
        try:
            zostalo = TICK_BUDZET_S - (time.monotonic() - start)
            return poller.prune_equity_snapshots(sesja_prune, budzet_s=max(0.0, min(10.0, zostalo)))
        finally:
            sesja_prune.close()
    pruned = zadanie("prune_snapshots", sprzatanie, 0)
    if isinstance(wynik, dict):
        return {**wynik, "daily_recap": recap, "weekly_review": weekly.get("sent", 0),
                "upsell_nudge": nudge.get("sent", 0),
                "checkout_recovery": recovery.get("sent", 0), "payout_bot": payout,
                "lead_followups": leady.get("sent", 0), "snapshots_pruned": pruned,
                "reach": zasieg, "channel_posts": tresc.get("sent", 0),
                "tickets_closed": bilety.get("closed", 0)}
    return {"tick": wynik, "daily_recap": recap, "weekly_review": weekly.get("sent", 0),
            "upsell_nudge": nudge.get("sent", 0),
            "checkout_recovery": recovery.get("sent", 0), "payout_bot": payout,
            "lead_followups": leady.get("sent", 0), "snapshots_pruned": pruned,
            "reach": zasieg, "channel_posts": tresc.get("sent", 0),
            "tickets_closed": bilety.get("closed", 0)}


def _content_tick() -> dict:
    """Zaplanowane posty na kanały. Nigdy nie wywraca ticka."""
    session = SessionLocal()
    try:
        return contentbot.wyslij_zaplanowane(session)
    except Exception as e:  # pragma: no cover - sieć/baza
        print(f"[content] tick blad: {e}")
        return {"sent": 0}
    finally:
        session.close()


def _reach_skan() -> dict:
    """Skan kanałów Reach BOT-a — zapas dla webhooka. NIGDY nie rzuca."""
    session = SessionLocal()
    try:
        return reach.skanuj_kanaly(session)
    except Exception as e:  # pragma: no cover - sieć/baza
        print(f"[reach] skan kanałów nieudany: {e}")
        return {"error": str(e)}
    finally:
        session.close()


def _reach_saldo_tick() -> dict:
    """Dobowe sprawdzenie salda dostawcy zasięgu. Nigdy nie wywraca ticka."""
    session = SessionLocal()
    try:
        return reach.sprawdz_saldo(session)
    except Exception as e:  # pragma: no cover - sieć/baza
        print(f"[reach] sprawdzenie salda nieudane: {e}")
        return {"error": str(e)}
    finally:
        session.close()


def _payout_bot_tick(base_url: str | None = None, *,
                     backstop: bool = False) -> dict:
    """Przebieg Payout BOT-a — z crona (`backstop=True`) i z ruchu strony.
    NIGDY nie wywraca wywołującego — silnik ryzyka i odpowiedź dla klienta są
    ważniejsze niż post na kanale."""
    session = SessionLocal()
    try:
        wynik = payoutbot.uruchom(session, backstop=backstop, base_url=base_url)
        if wynik.get("created"):
            _PUBLIC_CERTS_CACHE.update(ts=0.0, data=None)
        return wynik
    except Exception as e:  # pragma: no cover
        print(f"[payoutbot] przebieg nieudany: {e}")
        return {"created": 0, "error": str(e)}
    finally:
        session.close()


@app.api_route("/api/cron/streak-reminder", methods=["GET", "POST"], include_in_schema=False,
               dependencies=[Depends(_require_cron)])
def cron_streak_reminder():
    """Push „Twoja seria wygaśnie" — odpalany raz dziennie po południu UTC.

    Cel: seria >= 3 (jest czego bronić), check-in wczoraj, dziś jeszcze brak.
    Cron chodzi raz na dobę, więc nie potrzeba deduplikacji. To ta sama pętla
    dopaminowa co Duolingo: przypominamy o DYSCYPLINIE (wejściu do appki),
    nigdy o wynikach tradingu."""
    if not push.is_enabled():
        return {"sent": 0, "push": "disabled"}
    now = datetime.now(timezone.utc)
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    session = SessionLocal()
    try:
        traders = (session.query(Trader)
                   .join(PushSubscription, PushSubscription.trader_id == Trader.id)
                   .filter(Trader.checkin_streak >= 3,
                           Trader.checkin_last == yesterday,
                           Trader.notify_updates != False)  # noqa: E712
                   .distinct().all())
        sent = 0
        for tr in traders:
            n = tr.checkin_streak or 0
            sent += push.send_to_trader(
                tr.id, f"Your {n}-day streak is on the line",
                "Check in before midnight UTC to keep it alive.", tag="streak")
        return {"sent": sent, "eligible": len(traders)}
    finally:
        session.close()


@app.api_route("/api/cron/checkout-recovery", methods=["GET", "POST"], include_in_schema=False,
               dependencies=[Depends(_require_cron)])
def cron_checkout_recovery(min_minutes: int = 60, max_hours: int = 72):
    """Recznie/cronem — cala robota siedzi w `_checkout_recovery`."""
    return _checkout_recovery(min_minutes, max_hours)


def _checkout_recovery(min_minutes: int = 60, max_hours: int = 72) -> dict:
    """Mail do ludzi, ktorym platnosc NIE doszla do skutku.

    Jedno sito na wszystkie warianty porzuconego zakupu, bo kazdy zostawia
    dokladnie ten sam slad — zamowienie `pending`, ktore nigdy nie stalo sie
    `paid`: karta odrzucona, zamknieta strona Stripe'a, wreszcie blad przy
    zakladaniu sesji (od poprawki w `billing` zamowienie zostaje wtedy w bazie
    wlasnie po to).

    Dolne okno `min_minutes` chroni przed mailem do kogos, kto wlasnie wpisuje
    numer karty. Gorne `max_hours` — przed odkopaniem przy pierwszym przebiegu
    na produkcji zamowien sprzed tygodni; tam takich rekordow leza setki i
    poszedlby z tego jeden wielki spam.
    """
    now = datetime.now(timezone.utc)
    session = SessionLocal()
    try:
        kandydaci = (session.query(Order)
                     # Stripe sam ustawia `failed` po wygaśnięciu sesji (~24 h): to nadal porzucony
                     # koszyk, a bez tego warunku cron co godzinę nie zdążał z mailem.
                     .filter(or_(Order.status == "pending",
                                 and_(Order.status == "failed",
                                      Order.fail_reason.like(f"{STRIPE_WYGASLA}%"))),
                             Order.recovery_sent_at.is_(None),
                             Order.created_at <= now - timedelta(minutes=min_minutes),
                             Order.created_at >= now - timedelta(hours=max_hours),
                             # Zamowienie czekajace na przelew krypto nie jest
                             # porzucone — klient placi, tylko poza Stripe'em.
                             Order.flag.is_(None),
                             # Zamowieniem wystawionym recznie zarzadza admin.
                             # Mail o porzuconym koszyku mowi „karta mogla zostac
                             # odrzucona" — o platnosci, ktorej klient nigdy nie
                             # zaczynal. To nieprawda i brzmi jak pomylka.
                             Order.provider != "manual")
                     .all())
        etykiety = {p.key: p.label for p in session.query(Product).all()}
        sent = 0
        wyslane_do = []
        for zam in kandydaci:
            zam.recovery_sent_at = now
            # Kupil pozniej cokolwiek innego — sprawa sama sie rozwiazala
            # i przypominanie o starym koszyku wyszloby glupio.
            if (session.query(Order)
                    .filter(Order.trader_id == zam.trader_id, Order.status == "paid",
                            Order.created_at >= zam.created_at).first()):
                continue
            tr = session.get(Trader, zam.trader_id)
            if tr is None or not tr.email or tr.signup_hold:
                continue
            notify.send("checkout_recovery", tr.email, {
                "name": tr.first_name or tr.full_name or "trader",
                "product_label": etykiety.get(zam.product_key, zam.product_key),
                "amount": zam.amount_usd,
                "credits_used": zam.credits_used or 0,
                "unsubscribe_url": _unsub_url(tr.id),
            })
            wyslane_do.append((tr.id, zam.id))
            sent += 1
        session.commit()
        # Telemetria otwiera własną sesję: dopiero po commicie (patrz komentarz w billing.create_checkout).
        for tid, oid in wyslane_do:
            telemetry.track("checkout_recovery_sent", trader_id=tid, order_id=oid)
        oferty = _checkout_recovery_offer(session, now)
        return {"sent": sent, "candidates": len(kandydaci), "offers": oferty}
    finally:
        session.close()


STRIPE_WYGASLA = "Stripe checkout expired"
RECOVERY_RABAT_PCT = 15.0          # decyzja właściciela 27.11: 15% na 48 h, tylko porzucony plan
RECOVERY_OFERTA_PO = timedelta(hours=24)
RECOVERY_OFERTA_WAZNA = timedelta(hours=48)


def _checkout_recovery_offer(session, now: datetime) -> int:
    """Krok 2: doba po przypomnieniu, wciąż bez zakupu → jednorazowy rabat na porzucony plan.

    Oferta to zwykły FlashOffer (jednorazowy, tylko ta osoba i ten plan), więc checkout
    nalicza go sam, bez kodu. Kto wyłączył przypomnienia i oferty, nie dostaje ani maila,
    ani oferty. Okno 72 h od pierwszego maila chroni przed odkopaniem starych zamówień."""
    teraz = now.replace(tzinfo=None)
    kandydaci = (session.query(Order)
                 .filter(Order.recovery_sent_at.isnot(None), Order.recovery_offer_at.is_(None),
                         Order.recovery_sent_at <= teraz - RECOVERY_OFERTA_PO,
                         Order.recovery_sent_at >= teraz - timedelta(hours=72),
                         Order.status != "paid", Order.flag.is_(None), Order.provider != "manual")
                 .all())
    wyslane, zdarzenia = 0, []
    for zam in kandydaci:
        zam.recovery_offer_at = teraz
        if (session.query(Order)
                .filter(Order.trader_id == zam.trader_id, Order.status == "paid",
                        Order.created_at >= zam.created_at).first()):
            continue
        tr = session.get(Trader, zam.trader_id)
        produkt = session.query(Product).filter(Product.key == zam.product_key, Product.active == True).first()  # noqa: E712
        if tr is None or not tr.email or not tr.notify_marketing or produkt is None:
            continue
        oferta = FlashOffer(discount_pct=RECOVERY_RABAT_PCT, trader_id=tr.id, scope="keys",
                            plan_keys=produkt.key, title="Your challenge offer",
                            ends_at=teraz + RECOVERY_OFERTA_WAZNA, single_use=True)
        session.add(oferta)
        session.flush()
        notify.send("checkout_recovery_offer", tr.email, {
            "name": tr.first_name or tr.full_name or "trader",
            "product_label": produkt.label, "product_key": produkt.key,
            "pct": RECOVERY_RABAT_PCT, "amount": produkt.price_usd,
            "price": offers.price_after(produkt, oferta),
            "ends": oferta.ends_at.strftime("%d %b %Y, %H:%M UTC"),
            "ends_ts": int(oferta.ends_at.replace(tzinfo=timezone.utc).timestamp()),
            "unsubscribe_url": _unsub_url(tr.id),
        })
        zdarzenia.append((tr.id, zam.id))
        wyslane += 1
    session.commit()
    for tid, oid in zdarzenia:
        telemetry.track("checkout_recovery_offer_sent", trader_id=tid, order_id=oid)
    return wyslane


@app.api_route("/api/cron/upsell-nudge", methods=["GET", "POST"], include_in_schema=False,
               dependencies=[Depends(_require_cron)])
def cron_upsell_nudge(min_days: int = 21):
    """Recznie/cronem — cala robota siedzi w `_upsell_nudge`."""
    return _upsell_nudge(min_days)


def _upsell_nudge(min_days: int = 21) -> dict:
    """Cykliczne „Scale your progress" — dzwonek + push z PRAWDZIWA matematyka.

    Ta sama regula co panel w portalu: bierzemy najlepsze zywe konto z dodatnim
    wynikiem i pokazujemy, ile ten sam procent dalby na najwiekszym rozmiarze w
    tej rodzinie. Zero obietnic — to przeliczenie wlasnego wyniku tradera.

    Bramki: zgoda marketingowa (notify_marketing, „Offers & reminders”) oraz odstep
    min_days od poprzedniego takiego powiadomienia — to promocja, wiec nie moze
    wracac co dobe. Klikniecie prowadzi do zakladki Challenges z parametrem
    `upsell=1`, ktory przewija do panelu i go podswietla.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=min_days)
    session = SessionLocal()
    try:
        prods = session.query(Product).filter(Product.active == True).all()  # noqa: E712
        traders = (session.query(Trader)
                   .filter(Trader.is_admin == False,                          # noqa: E712
                           Trader.notify_marketing != False)                  # noqa: E712
                   .all())
        sent = 0
        for tr in traders:
            last = (session.query(Notification)
                    .filter(Notification.trader_id == tr.id,
                            Notification.event == "upsell_scale")
                    .order_by(Notification.id.desc()).first())
            if last is not None and last.created_at is not None:
                widziane = last.created_at
                if widziane.tzinfo is None:
                    widziane = widziane.replace(tzinfo=timezone.utc)
                if widziane > cutoff:
                    continue
            best, best_pct = None, 0.0
            for a in session.query(Account).filter(Account.trader_id == tr.id).all():
                if a.status in ("breached", "failed") or not a.initial_balance:
                    continue
                pct = float(_metrics_for(a).get("profit_pct") or 0)
                if pct > best_pct:
                    best, best_pct = a, pct
            if best is None:
                continue
            wieksze = [p for p in prods
                       if p.steps == best.steps and p.account_size > best.initial_balance]
            if not wieksze:
                continue
            top = max(wieksze, key=lambda p: p.account_size)
            zysk = top.account_size * best_pct / 100
            title = f"You'd have earned ${zysk:,.0f} on a {_size_label(top.account_size)} account"
            body = (f"Your +{best_pct:.2f}% on {best.login}. See what a larger "
                    f"account would have paid.")
            url = "/portal?view=accounts&upsell=1"
            push._center_row(session, tr.id, "upsell_scale", title, body, url)
            session.commit()
            push.send_to_trader(tr.id, title, body, url=url, tag="upsell_scale")
            sent += 1
        return {"sent": sent, "eligible": len(traders), "min_days": min_days}
    finally:
        session.close()


@app.get("/api/admin/mail-log", dependencies=[Depends(auth.require_admin)])
def admin_mail_log():
    """Dziennik prób wysyłki maili — ostatnie wpisy plus licznik porażek.

    SMTP pada po cichu (notify łapie wyjątek, żeby nie wywrócić requestu),
    więc to jedyne miejsce, w którym „mail nie wyszedł" jest widoczne,
    zanim zgłosi to klient.
    """
    session = SessionLocal()
    try:
        ma_tresc = or_(MailLog.body_html.isnot(None), MailLog.body_text.isnot(None))
        wpisy = (session.query(MailLog.id, MailLog.ts, MailLog.event, MailLog.to_email,
                               MailLog.subject, MailLog.ok, MailLog.error, ma_tresc)
                 .order_by(MailLog.ts.desc()).limit(200).all())
        tydzien = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=7)
        porazki = (session.query(MailLog)
                   .filter(MailLog.ok == False,                              # noqa: E712
                           MailLog.ts >= tydzien).count())
        return {"failed_7d": porazki,
                "entries": [{"id": m.id,
                             "ts": m.ts.isoformat() if m.ts else None,
                             "event": m.event, "to": m.to_email,
                             "subject": m.subject, "ok": bool(m.ok),
                             "error": m.error,
                             "has_body": bool(m[7]),
                             "can_resend": m.event in _MAILE_DO_PONOWIENIA}
                            for m in wpisy]}
    finally:
        session.close()


@app.get("/api/admin/mail-log/{entry_id}", dependencies=[Depends(auth.require_admin)])
def admin_mail_log_one(entry_id: int):
    """Pełna treść jednego maila z dziennika SMTP — do podglądu w panelu.

    Treść trzymamy `notify.TRESC_DNI` dni; wpisy sprzed wdrożenia podglądu
    i starsze niż okno retencji mają tylko adres, temat i wynik.
    """
    session = SessionLocal()
    try:
        m = session.get(MailLog, entry_id)
        if not m:
            raise HTTPException(404, "Entry not found")
        if not (m.body_html or m.body_text):
            raise HTTPException(404, "The content of this e-mail was not stored "
                                     f"(only mails from the last {notify.TRESC_DNI} days "
                                     "sent after the preview was added are kept)")
        osoba = (session.query(Trader)
                 .filter(func.lower(Trader.email) == (m.to_email or "").lower()).first())
        lead = (session.query(Lead)
                .filter(func.lower(Lead.email) == (m.to_email or "").lower()).first())
        return {"id": m.id, "subject": m.subject, "from": get_settings().mail_from,
                "to": [m.to_email], "created_at": (m.ts.isoformat() + ("" if m.ts.tzinfo else "Z")) if m.ts else None,
                "brand": "ptf", "html": m.body_html, "text": m.body_text,
                "ok": bool(m.ok), "error": m.error, "event": m.event,
                "person_email": m.to_email,
                "trader_id": osoba.id if osoba else None,
                "lead_id": lead.id if lead else None}
    finally:
        session.close()


# Maile, które da się ZŁOŻYĆ OD NOWA z tego, co siedzi w bazie. Dziennik trzyma
# tylko adres, temat i wynik — nie treść — więc ponowienie nie jest kopią, tylko
# ponownym wygenerowaniem tego samego zdarzenia. Zdarzenia spoza tej listy niosą
# dane chwili, których już nie ma (kod weryfikacyjny, kwota z wniosku sprzed
# zmiany, oferta, która wygasła) i wolimy odmówić, niż wysłać klientowi mail
# mówiący coś innego niż za pierwszym razem.
_MAILE_DO_PONOWIENIA = ("credentials", "challenge_granted", "portal_invite",
                        "password_reset", "welcome")


def _konto_z_tematu(session, tr: Trader, temat: str | None) -> Account | None:
    """Konto, którego dotyczył mail z poświadczeniami — po loginie w temacie.

    Temat brzmi „Your challenge account 555000111 is ready", więc login jest
    w nim wprost i pasuje nawet klientowi z sześcioma kontami. Gdy nie pasuje
    (tak wychodzą maile o kontach z grantu) rozstrzyga jedyne konto klienta,
    a przy kilku — nic: mail z cudzym hasłem MT5 jest gorszy niż odmowa.
    """
    konta = (session.query(Account).filter(Account.trader_id == tr.id)
             .order_by(Account.id.desc()).all())
    for a in konta:
        if a.platform_login and a.platform_login in (temat or ""):
            return a
    return konta[0] if len(konta) == 1 else None


@app.post("/api/admin/mail-log/{entry_id}/resend",
          dependencies=[Depends(auth.require_admin)])
def admin_mail_resend(entry_id: int):
    """Wyślij ten sam mail jeszcze raz — ze świeżymi linkami.

    Nie jest to kopia archiwalnej wiadomości, tylko powtórzenie zdarzenia:
    tokeny w linkach są jednorazowe i wygasają, więc kopia z zeszłego tygodnia
    zaprowadziłaby klienta na martwy adres. Stąd bramka `_MAILE_DO_PONOWIENIA`:
    ponawiamy to, co umiemy zbudować od nowa, resztę admin pisze z ręki.
    """
    session = SessionLocal()
    try:
        wpis = session.get(MailLog, entry_id)
        if not wpis:
            raise HTTPException(404, "Entry not found")
        if wpis.event not in _MAILE_DO_PONOWIENIA:
            raise HTTPException(400, f"“{(wpis.event or '').replace('_', ' ')}” "
                                     f"carries details from the moment it was sent "
                                     f"— write this one by hand instead")
        tr = (session.query(Trader)
              .filter(func.lower(Trader.email) == (wpis.to_email or "").lower())
              .first())
        if not tr:
            raise HTTPException(400, "No client with that address any more")

        base = get_settings().app_base_url
        event, ctx = wpis.event, {"name": tr.full_name or tr.email}
        if event in ("credentials", "challenge_granted"):
            acc = _konto_z_tematu(session, tr, wpis.subject)
            if acc is None:
                raise HTTPException(400, "Cannot tell which account this was about "
                                         "— send the credentials from the account card")
            event, ctx = (provisioning._creds_event(acc),
                          provisioning._creds_ctx(tr, acc))
        elif event == "portal_invite":
            if not tr.must_set_password:
                raise HTTPException(400, "This client has set a password since "
                                         "— send a password reset instead")
            ctx["setup_url"] = (f"{base}/portal"
                                f"?reset={auth.make_setup_token(tr.id, tr.password_hash)}")
            ctx["portal_url"] = f"{base}/portal"
        elif event == "password_reset":
            ctx["reset_url"] = (f"{base}/portal"
                                f"?reset={auth.make_reset_token(tr.id, tr.password_hash)}")

        blad = notify.send_now(event, tr.email, ctx)
        if blad:
            raise HTTPException(400, blad)
        telemetry.track("mail_resend", tr.id, event=event)
        _slad_w_historii(session, tr, "email", f"resent: {wpis.subject or event}")
        session.commit()
        return {"ok": True, "event": event, "email": tr.email}
    finally:
        session.close()


def _przychod_calkowity(session) -> dict:
    """Suma i liczba opłaconych zamówień (bez grantów BOGO za $0)."""
    suma, ile = (session.query(func.coalesce(func.sum(Order.amount_usd), 0.0), func.count(Order.id))
                 .filter(Order.status == "paid", Order.provider != "grant").one())
    return {"revenue_usd": round(float(suma or 0), 2), "paid_orders": int(ile or 0)}


@app.get("/api/stats", dependencies=[Depends(auth.require_admin)])
def stats():
    """Statystyki OPERACYJNE (feed, tryb Stripe, pula) — tylko admin.

    Publiczna strona używa /api/public/stats, który nie ujawnia internali.
    """
    session = SessionLocal()
    try:
        # GROUP BY zamiast ciągnięcia wszystkich kont do Pythona: kafelki
        # potrzebują tylko liczników per status, a tabela rośnie bez końca.
        # Liczniki BIZNESOWE widzą tylko konta płacących (plus pulę bez
        # właściciela) — darmowe signupy zawyżały je, nie wnosząc ani centa.
        placacy = _placacy_id(session)
        by_status: dict[str, int] = dict(
            session.query(Account.status, func.count(Account.id))
            .filter(or_(Account.trader_id.is_(None), Account.trader_id.in_(placacy)))
            .group_by(Account.status).all())
        # Licznik traderów brał WSZYSTKIE nieadministracyjne wiersze, a każda
        # wypłata z Payout BOT-a i z importu CSV zakłada własnego tradera —
        # przy jednej wypłacie dziennie ten kafelek rósł sam z siebie i nie
        # odpowiadał już na pytanie „ilu mam klientów". Rekordy techniczne mają
        # adres `…@imported.local` (patrz `payout_import._email_techniczny`),
        # więc rozdzielenie jest jednoznaczne, a nie zgadywane. Od podziału
        # płacący/free „klient" znaczy dosłownie: ktoś, kto zapłacił.
        klienci = (session.query(Trader)
                   .filter(Trader.is_admin == False,                       # noqa: E712
                           Trader.id.in_(placacy)).count())
        darmowi = (session.query(Trader)
                   .filter(Trader.is_admin == False,                       # noqa: E712
                           Trader.id.notin_(placacy),
                           ~Trader.email.like(f"%{payout_import.TECHNICZNA_DOMENA}")).count())
        wewnetrzni = (session.query(Trader)
                      .filter(Trader.is_admin == False,                    # noqa: E712
                              Trader.email.like(f"%{payout_import.TECHNICZNA_DOMENA}")).count())
        return {"total": sum(by_status.values()), "by_status": by_status,
                "funded": by_status.get("funded", 0), "active": by_status.get("active", 0),
                "failed": by_status.get("failed", 0), "feed": settings.feed,
                "stripe": "live" if settings.stripe_enabled else "mock",
                "security_warnings": ostrzezenia_bezpieczenstwa(),
                # Przychód z CAŁEJ tabeli (tylko odczyt). Kafelek Overview liczył
                # go z /api/admin/orders, które oddaje 100 ostatnich zamówień —
                # podpis „all paid orders" kłamał od setnego zamówienia.
                **_przychod_calkowity(session),
                # Oba kanały do leada chowają swój przycisk, gdy nie mają czym
                # wysłać — i to jest jedyne miejsce, w którym widać, DLACZEGO.
                # Bez tego brak konfiguracji wygląda dokładnie tak samo jak
                # zepsuta funkcja.
                "lead_sms_missing": sms.czego_brakuje(),
                "lead_mail_missing": lead_mail.czego_brakuje(),
                # Nadawca „Forex Passing" w oknie maila: potrzebuje mniej niż
                # automat (bez URL-i Telegrama), więc ma własny wskaźnik — bez
                # niego panel gasiłby opcję z powodu zmiennej, której nie użyje.
                "fx_sender_ready": lead_mail.nadawca_gotowy(),
                "fx_sender_missing": lead_mail.czego_brakuje_nadawcy(),
                # Kanał do klienta (poświadczenia MT5, reset hasła, wypłaty) nie
                # ma przycisku, który mógłby się schować — bez tej listy jego brak
                # nie objawia się NICZYM aż do zgłoszenia „nie dostałem maila".
                "notify_mail_missing": notify.czego_brakuje(),
                "traders": klienci, "traders_internal": wewnetrzni,
                "traders_free": darmowi,
                # Granty ($0, provider="grant") to nie sprzedaż — liczone tutaj
                # zawyżałyby "paid orders" o darmowe konta z promocji BOGO.
                "orders_paid": (session.query(Order)
                                .filter(Order.status == "paid", Order.provider != "grant").count()),
                "pool_free": session.query(PoolAccount).filter(PoolAccount.claimed == False).count(),  # noqa: E712
                # Provisioning to kolejka OPERACYJNA, nie statystyka — konto
                # free signupa czekające na login MT5 też trzeba obsłużyć,
                # więc licznik celowo omija filtr płacących z `by_status`.
                "provisioning": (session.query(Account)
                                 .filter(Account.status == "provisioning").count()),
                # Kafelek na Overview pokazuje się tylko przy porażkach —
                # cicha awaria SMTP ma być widoczna bez wchodzenia w Mail.
                "mail_failed_7d": (session.query(MailLog)
                                   .filter(MailLog.ok == False,              # noqa: E712
                                           MailLog.ts >= datetime.now(timezone.utc).replace(tzinfo=None)
                                           - timedelta(days=7))
                                   .count())}
    finally:
        session.close()


_PUBLIC_STATS_CACHE: dict = {"ts": 0.0, "data": None}


@app.get("/api/public/stats")
def public_stats():
    """Wyselekcjonowane, PRAWDZIWE liczby dla strony publicznej.

    Zero internali (feed/stripe/pula). Landing ukrywa metryki zerowe, więc
    świeża instalacja nie świeci "0 payouts" — po prostu nie pokazuje kafelka.
    Sumy wypłat tu nie ma (decyzja właściciela): walidator treści czyta je wprost z `contentbot`.
    """
    now = monotonic()
    if _PUBLIC_STATS_CACHE["data"] is not None and now - _PUBLIC_STATS_CACHE["ts"] < 60:
        return _PUBLIC_STATS_CACHE["data"]
    session = SessionLocal()
    try:
        # Liczenie siedzi w `contentbot`, bo czyta je też walidator kolejki
        # treści: post twierdzący „$186,000 wypłat" musi być sprawdzany DOKŁADNIE
        # tą samą definicją, którą pokazuje strona. Dwie implementacje tych
        # samych liczb rozjechałyby się przy pierwszej zmianie definicji.
        data = {k: v for k, v in contentbot.statystyki_publiczne(session).items()
                if k not in ("payouts_total_usd", "payouts_count", "largest_payout_usd")}
        _PUBLIC_STATS_CACHE.update(ts=now, data=data)
        return data
    finally:
        session.close()


_PUBLIC_CERTS_CACHE: dict = {"ts": 0.0, "data": None}


@app.get("/api/public/certificates/recent")
def public_recent_certificates():
    """Pas "Recently issued" na landingu: PRAWDZIWE certyfikaty WYPŁAT.

    Wyłącznie wypłaty — certyfikaty za zaliczony etap 1/2 i za funded na pas nie
    idą. Zaliczony etap mówi, że ktoś przeszedł ewaluację; realnym dowodem, po
    który ludzie tu przychodzą, jest przelew, a mieszanie jednego z drugim
    rozwadnia pas i podbija licznik osiągnięciami, które nikogo nie przekonują.

    Nazwiska maskowane jak w rankingu, ZERO tokenów i ID — publikacja linku do
    cudzego certyfikatu to decyzja właściciela, nie nasza. Pusta baza -> [].
    """
    now = monotonic()
    if _PUBLIC_CERTS_CACHE["data"] is not None and now - _PUBLIC_CERTS_CACHE["ts"] < 60:
        return _PUBLIC_CERTS_CACHE["data"]
    session = SessionLocal()
    try:
        out = []
        pays = (session.query(Payout, Account, Trader)
                .join(Account, Payout.account_id == Account.id)
                .join(Trader, Account.trader_id == Trader.id)
                .filter(Payout.cert_token != None, Payout.paid == True,   # noqa: E711,E712
                        Payout.show_on_lp == True)                        # noqa: E712
                .order_by(Payout.ts.desc()).limit(24).all())
        for pay, acc, tr in pays:
            out.append({
                "kind": "payout",
                "kind_label": "Payout certificate",
                "account_size": acc.initial_balance,
                "amount_usd": int(round(pay.trader_share)),
                # Wypłata w vUSDT: pas pokazuje monetę tokena zamiast „$", jak sam
                # dokument. Reszta (stare wypłaty w dolarach) zostaje przy „$".
                "coin": VUSDT_COIN if pay.method == "vusdt" else None,
                "trader": _mask_name(tr.full_name),
                "issued_at": pay.ts.isoformat() if pay.ts else None,
            })
        out.sort(key=lambda r: r["issued_at"] or "", reverse=True)
        data = out[:24]
        _PUBLIC_CERTS_CACHE.update(ts=now, data=data)
        return data
    finally:
        session.close()


# --------------------------------------------------------------------------- #
#  Leady z landingu                                                            #
# --------------------------------------------------------------------------- #
# Landing zbierający zgłoszenia stoi na osobnym hostingu i osobnej domenie.
# Wysyła tu leada POST-em i to cała integracja — nie ma dostępu do bazy, nie
# loguje się do panelu, nie wie o niczym poza adresem tego endpointu i swoim
# tokenem. Odwrotnie też: nic tutaj nie oddzwania na landing.
#
# Status „czy kupił" nie jest kolumną w `leads`, tylko wynikiem złączenia po
# mailu z `traders`/`orders` przy odczycie. Kolumna dawałaby się rozjechać
# z prawdą (ktoś kupuje w nocy, nikt nie odklika), a tak rozjechać się nie ma czym.


def _lead_wymaga_tokenu(podany: str | None) -> None:
    """Sekret landingu, celowo inny niż token admina.

    Landing jest publiczną stroną na cudzym hostingu; gdy wycieknie mu ten
    token, ktoś obcy może najwyżej dopisać leada. Gdyby to był ADMIN_TOKEN,
    ten sam wyciek oddawałby panel z kontami i wypłatami.
    """
    oczekiwany = settings.lead_ingest_token
    if not oczekiwany or not podany or not secrets.compare_digest(podany, oczekiwany):
        # Głośno, bo to jedyny ślad. Odmowa leci PRZED otwarciem sesji, więc po
        # tej stronie nie zostaje ani wiersz, ani zdarzenie — a rozjazd sekretów
        # z landingiem kasuje 100% leadów i z zewnątrz wygląda dokładnie tak samo
        # jak wyłączona kampania.
        print("[leads] ingest 401 — token "
              + ("nieustawiony po tej stronie" if not oczekiwany
                 else "nieprzysłany" if not podany else "niezgodny"))
        raise HTTPException(401, "Unauthorized")


class LeadIn(BaseModel):
    # `extra="allow"`, bo landing przysyła więcej pól, niż wystawiamy w kolumnach
    # (odpowiedzi z ankiety, uzasadnienie oceny, UA), a całość ląduje w
    # `payload_json`. Zawężenie modelu po cichu obcięłoby to, co dział czyta.
    model_config = {"extra": "allow"}

    email: str
    name: str = ""
    phone: str | None = None
    phoneIso: str | None = None
    telegram: str | None = None
    country: str | None = None
    # Kraj z IP zgłoszenia (`cf-ipcountry` na landingu). Osobno od `phoneIso`,
    # bo tamto jest zgadywane ze strefy czasowej urządzenia, a to z adresu.
    ipCountry: str | None = None
    source: str = ""
    ref: str | None = None
    outcome: str = "qualified"
    quality: dict | None = None


# Etykiety statusów biorą się z opisów przycisków, żeby wiadomość mówiła
# dokładnie to, co przed chwilą kliknięto. Dwa niezależne słowniki rozjeżdżały
# się przy pierwszej zmianie tekstu na guziku.
_ETYKIETY_STATUSU = {stan: opis for opis, stan in telegram.LEAD_BUTTONS}

# To samo dla powodu przegranej. Kody są wspólne z `models.LOST_REASONS`
# (pilnuje tego test) — tutaj chodzi wyłącznie o polski opis na kartę i w dymek.
_ETYKIETY_POWODU = {kod: opis for opis, kod in telegram.LOST_REASON_BUTTONS}


# Ten sam kształt, który waliduje landing i panel (`leadTgLink`
# w admin-panel.js). Nick spoza niego zostaje zwykłym tekstem: martwy link
# t.me wygląda jak kontakt, a nim nie jest — dział ma zobaczyć literówkę,
# a nie gonić za nią.
_TG_HANDLE_RX = re.compile(r"@?[A-Za-z][A-Za-z0-9_]{4,31}")


def _link_telegram(nick: str | None) -> str:
    """Nick jako klikalny profil. Zwraca HTML, więc escape'uje sam.

    Zawsze jako @nick, także gdy człowiek wpisał go w formularzu bez małpy albo
    wkleił link t.me — na kanale ma się dać kliknąć i od razu pisać. Pole
    w bazie zostaje takie, jak przyszło.
    """
    uchwyt = re.sub(r"^(https?://)?(www\.)?t\.me/", "", (nick or "").strip(),
                    flags=re.I).lstrip("@")
    if not uchwyt:
        return ""
    if not _TG_HANDLE_RX.fullmatch(uchwyt):
        return html.escape(nick or "")
    return f'<a href="https://t.me/{uchwyt}">@{uchwyt}</a>'


def _linia_polecenia(lead: Lead) -> str:
    """Wspólna linijka „z czyjego linku" do każdej wiadomości o leadzie (HTML)."""
    return f"🤝 <b>Polecenie</b> — partner: {html.escape(polecenia.opis(lead))}"


def _tekst_alertu(lead: Lead, dane: dict) -> str:
    """Treść wiadomości na Telegram. WSZYSTKO od użytkownika przez html.escape:
    imię z formularza trafia do wiadomości z `parse_mode=HTML`, więc jeden
    nawias kątowy w nazwisku potrafiłby rozsypać cały alert. Jedyny wyjątek to
    nick Telegrama — `_link_telegram` robi z niego link i escape'uje po swojemu.

    Ta sama funkcja składa wiadomość przy zgłoszeniu i po każdym kliknięciu —
    post na kanale jest kartą leada, a nie powiadomieniem sprzed tygodnia.
    Dlatego niesie też to, co dopisała moderacja: kto go wziął, na czym stanęło
    i co ostatnio powiedział.

    Układ jest ten sam, którym landing publikował własne alerty. Do niedawna
    kanał dostawał o jednym człowieku dwie wiadomości: czytelną kartę bez
    przycisków stamtąd i tę, z przyciskami. Landing przestał pisać, a jego układ
    został tutaj — bo to jego dział czytał.

    Nagłówek, ocena i hashtag biorą się z `quality` przysłanego w zgłoszeniu, a
    nie z drugiej takiej mapy po tej stronie: skala mieszka na landingu i jej
    kopia rozjechałaby się przy pierwszej zmianie progów.
    """
    e = html.escape
    ocena = dane.get("quality") or {}
    odrzucony = lead.outcome == "not_qualified"

    if odrzucony:
        linie = ["🔴 <b>Not qualified</b>"]
    else:
        emoji = ocena.get("emoji") or {"high": "🔥", "warm": "🟡", "cold": "⚪️"}.get(lead.tier or "", "•")
        etykieta = ocena.get("label") or (lead.tier or "lead").upper()
        # Skala z landingu, gdy przyszła („8/9"). Bez niej sam wynik, bo goła
        # liczba bez maksimum i tak mówi więcej niż nic.
        maks = ocena.get("max")
        punkty = (f" · {lead.score}/{maks}" if isinstance(maks, int)
                  else f" · {lead.score}" if lead.score else "")
        linie = [f"{e(str(emoji))} <b>{e(str(etykieta))}</b>{punkty}", "🟢 Qualified"]

    # Stan moderacji zaraz pod nagłówkiem, NAD danymi kontaktowymi: przy
    # przewijaniu kanału to jedyne, czego się szuka („czy ktoś to już wziął"),
    # a ankieta jest kontekstem do przeczytania dopiero wtedy, gdy się bierze.
    # Po polsku, w odróżnieniu od reszty — to nie są dane od człowieka z
    # formularza, tylko dopiski działu, i mają się od nich odcinać.
    stan = []
    if lead.owner:
        stan.append(f"👤 Zajmuje się: <b>{e(_podpis_tg(lead.owner))}</b>")
    if lead.status != "new":
        powod = _ETYKIETY_POWODU.get(lead.lost_reason or "")
        # Powód dopisuje się do statusu, a nie do własnej linijki: „odpada"
        # i „za drogo" to jedno zdanie, a każda kolejna linia na karcie
        # spycha dane kontaktowe poza pierwszy ekran telefonu.
        stan.append(f"📌 {_ETYKIETY_STATUSU.get(lead.status, lead.status)}"
                    + (f" — {powod}" if powod else ""))
    if lead.applications > 1:
        stan.append(f"↻ Zgłasza się {lead.applications}. raz")
    if lead.note:
        # Ostatnia notatka, nie wszystkie: wiadomość ma limit 4096 znaków, a
        # notatki dopisują się jedna pod drugą przez cały czas życia leada.
        ostatnia = lead.note.strip().split("\n")[-1]
        stan.append(f"📝 {e(ostatnia[:300])}")
    # Polecenie na samej górze stanu: od niego zależy, komu należy się konto
    # przy zakupie, więc ma być widać bez czytania ankiety.
    if lead.ref:
        stan.insert(0, _linia_polecenia(lead))
    if stan:
        linie += ["", *stan]

    kraj = f" ({lead.phone_iso})" if lead.phone and lead.phone_iso else ""
    # Wartości wchodzą tu JUŻ jako HTML, bo nick jest linkiem — każda inna
    # przechodzi przez `e()` w tym samym miejscu, w którym powstaje.
    wiersze = (("Name", e(lead.name or "")), ("Email", e(lead.email or "")),
               ("Telegram", _link_telegram(lead.telegram)),
               ("Phone", e(f"{lead.phone}{kraj}") if lead.phone else ""),
               ("Source", e(lead.source or "")))
    linie += ["", *(f"<b>{k}:</b> {v}" for k, v in wiersze if v)]

    # Uzasadnienie oceny. Bez tego przy nazwisku stoi goła liczba, której nie ma
    # jak sprawdzić — a to ona decyduje, do kogo pisze się pierwszego.
    def _powody(klucz: str) -> str:
        wartosc = ocena.get(klucz)
        if not isinstance(wartosc, list) or not wartosc:
            return ""
        return " · ".join(str(x) for x in wartosc)[:300]

    jakosc = []
    if plusy := _powody("reasons"):
        jakosc.append(f"<b>Why:</b> {e(plusy)}")
    if braki := _powody("gaps"):
        jakosc.append(f"<b>Gaps:</b> {e(braki)}")
    if flagi := _powody("penalties"):
        # Własna linijka i ostrzeżenie, bo to jedyne miejsce mówiące, że formularz
        # coś przyjął, ale nikt nie powinien brać tego za dobrą monetę. Decyduje,
        # czy pod ten numer w ogóle warto pisać.
        jakosc.append(f"⚠️ <b>Check:</b> {e(flagi)}")
    if jakosc:
        linie += ["", *jakosc]

    odpowiedzi = dane.get("answers") or {}
    if isinstance(odpowiedzi, dict) and odpowiedzi:
        # Cała ankieta, nie pierwsze cztery pytania: dział czyta kanał zamiast
        # panelu, a odpowiedź ucięta w połowie zestawu to ta, o którą pyta się
        # drugi raz. Dziesięć z zapasem starcza na ankietę mającą ich osiem.
        linie += ["", "<b>Answers</b>"]
        for pytanie, odp in list(odpowiedzi.items())[:10]:
            linie.append(f"• {e(str(pytanie)[:80])}\n   → <b>{e(str(odp)[:60])}</b>")

    # Klikalny w Telegramie: wyszukuje w kanale wszystko z tą samą oceną i to
    # najtańszy sposób, żeby wyciągnąć same gorące leady bez CRM-a.
    if tag := ("#lead_out" if odrzucony else ocena.get("tag")):
        linie += ["", e(str(tag))]
    return "\n".join(linie)


def _answers_z_payloadu(surowy: str | None) -> dict:
    """Odpowiedzi z ankiety wyjęte z JSON-a zgłoszenia. Zły JSON to pusty słownik,
    a nie 500 — panel ma pokazać resztę leada nawet gdy jedno pole jest śmieciem."""
    try:
        dane = json.loads(surowy or "{}")
    except ValueError:
        return {}
    odp = dane.get("answers")
    return odp if isinstance(odp, dict) else {}


# Pola kampanii, które landing parkuje przy wejściu i dokłada do zgłoszenia.
# Lista jest zamknięta, bo `payload_json` to surowe ciało POST-a: bez niej panel
# wyświetlałby dowolny klucz, który ktoś wstrzyknie w `attribution`.
_POLA_KAMPANII = ("utm_source", "utm_medium", "utm_campaign", "utm_content",
                  "fbclid", "gclid", "ttclid")


def _kampania_z_payloadu(surowy: str | None) -> dict:
    """Z której reklamy przyszedł ten człowiek.

    Wydobywane przy odczycie, a nie zapisywane w osobnej kolumnie: to pytanie
    zadawane raz na jakiś czas, przy dzieleniu budżetu, a nie coś, po czym
    filtruje się listę. Bez tego odpowiedź zostaje w JSON-ie, którego panel
    nigdzie nie pokazuje — czyli praktycznie tylko w bazie.
    """
    try:
        dane = json.loads(surowy or "{}")
    except ValueError:
        return {}
    pola = dane.get("attribution") if isinstance(dane, dict) else None
    if not isinstance(pola, dict):
        return {}
    return {k: str(pola[k])[:120] for k in _POLA_KAMPANII
            if isinstance(pola.get(k), str) and pola[k].strip()}


def _tresc_z_payloadu(surowy: str | None) -> str:
    """Treść wysłanej wiadomości z JSON-a zdarzenia. Zły JSON to pusty string,
    a nie 500 — historia leada ma się otworzyć nawet, gdy jeden wpis jest
    śmieciem."""
    try:
        dane = json.loads(surowy or "{}")
    except ValueError:
        return ""
    return str(dane.get("body") or "") if isinstance(dane, dict) else ""


def _lead_json(lead: Lead, trader_id: int | None, paid_usd: float,
               next_due: datetime | None = None, accounts: int = 0,
               pochodzenie: origin.Pochodzenie | None = None) -> dict:
    """Lead dla panelu. Wspólne dla listy i karty szczegółów, żeby karta nie
    zaczęła nazywać pól inaczej niż tabela, z której się ją otwiera."""
    zakwalifikowany = lead.outcome != "not_qualified"
    mail_temat, mail_tekst = lead_mail.tresc(lead.name,
                                             zakwalifikowany=zakwalifikowany,
                                             free=_desk_leada(lead.source) == "free")
    # Bez tradera pod ręką liczymy z samego leada (prefiks numeru, IP
    # zgłoszenia) — lista i karta podają tradera, gdy go znają.
    if pochodzenie is None:
        pochodzenie = origin.pochodzenie(None, lead)
    return {
        "id": lead.id, "email": lead.email, "name": lead.name,
        "phone": lead.phone, "phone_iso": lead.phone_iso, "telegram": lead.telegram,
        "ip_country": lead.ip_country,
        "desk": pochodzenie.desk, "origin": pochodzenie.json(),
        "country": lead.country, "source": lead.source, "ref": lead.ref,
        "ref_partner": lead.ref_partner,
        "outcome": lead.outcome, "tier": lead.tier, "score": lead.score,
        "status": lead.status, "note": lead.note, "owner": lead.owner,
        "lost_reason": lead.lost_reason,
        "bought": bool(lead.bought),
        "next_due": next_due.isoformat() if next_due else None,
        "applications": lead.applications,
        "answers": _answers_z_payloadu(lead.payload_json),
        "campaign": _kampania_z_payloadu(lead.payload_json),
        "contacted_at": lead.contacted_at.isoformat() if lead.contacted_at else None,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        # Wyliczane, nie przechowywane — patrz komentarz nad sekcją.
        "trader_id": trader_id,
        "paid_usd": round(float(paid_usd or 0), 2),
        # Ile kont ten człowiek już ma. Panel wyłącza po tym „darmowe konto":
        # przycisk zakłada PRAWDZIWY challenge, więc drugie kliknięcie to drugi
        # koszt. Serwer i tak sprawdza to jeszcze raz — panel ma tylko nie
        # zapraszać do pomyłki.
        "accounts": int(accounts or 0),
        # Czy SMS ma do kogo pójść. Liczone tutaj, bo panel nie zna ani
        # konfiguracji Twilio, ani tego, że numer bez kierunkowego jest
        # bezużyteczny — a przycisk, który zawsze odmawia, uczy go nie klikać.
        "sms_ready": bool(sms.is_enabled() and sms.numer_e164(lead.phone)),
        # Dokładnie ten tekst, który wyjdzie po kliknięciu — panel go POKAZUJE,
        # a nie składa. Wysyłka jest płatna i nieodwracalna, więc admin ma prawo
        # zobaczyć treść, zanim kliknie; gdyby panel składał ją u siebie, prędzej
        # czy później pokazywałby co innego, niż faktycznie idzie w świat.
        "sms_text": sms.tresc(lead.name, zakwalifikowany=zakwalifikowany,
                              free=_desk_leada(lead.source) == "free"),
        # Mail idzie tam, gdzie Telegram i SMS nie mają dokąd. Adres jest polem
        # wymaganym formularza, więc „ready" prawie zawsze jest prawdą — prawie,
        # bo część leadów dopisano z ręki i tam trafia się „brak".
        "mail_ready": bool(lead_mail.is_enabled() and lead_mail.adres(lead.email)),
        "mail_subject": mail_temat,
        "mail_text": mail_tekst,
    }


def _zdarzenie(session, lead_id: int, kind: str, detail: str = "",
               actor: str = "", payload: str | None = None) -> None:
    """Dopisek do historii leada — bez commita.

    Zdarzenie wchodzi tą samą transakcją co zmiana, którą opisuje, więc nie da
    się mieć w historii czegoś, co się nie stało (ani odwrotnie).
    """
    session.add(LeadEvent(lead_id=lead_id, kind=kind, detail=(detail or "")[:200],
                          actor=(actor or "")[:60], payload_json=payload))


def _zapisz_status(session, lead: Lead, status: str, actor: str) -> None:
    """Jedno miejsce zmiany statusu — woła to i panel, i przycisk z Telegrama.

    `contacted_at` ustawia się raz, przy pierwszym ruszeniu z „new": to moment
    pierwszego kontaktu, a nie ostatniego, więc kolejne kliknięcia go nie ruszają.

    Ustawienie tego samego statusu drugi raz nie zapisuje niczego — w Telegramie
    przycisk zostaje pod wiadomością i klika się go odruchowo, a historia ma
    pokazywać zmiany, nie kliknięcia.
    """
    if status not in LEAD_STATUSES:
        raise HTTPException(400, f"Unknown status: {status}")
    if status == lead.status:
        return
    poprzedni = lead.status
    if status != "new" and lead.contacted_at is None:
        lead.contacted_at = datetime.now(timezone.utc)
    lead.status = status
    # Lead wrócił do gry — powód przegranej przestał być prawdą i musi zniknąć,
    # bo inaczej raport policzy jako straconego kogoś, do kogo dział właśnie
    # znowu pisze. Ruch `rejected` ↔ `burned` powodu NIE rusza: to dwa odcienie
    # tej samej decyzji, a nie nowa.
    if status not in LEAD_LOST_STATUSES:
        lead.lost_reason = None
    lead.updated_at = datetime.now(timezone.utc)
    _zdarzenie(session, lead.id, "status", f"{poprzedni} → {status}", actor)
    if status == "burned":
        # Spalony lead ląduje w koszu — cron nie ma prawa szturchać działu
        # o człowieka, z którym świadomie skończyliśmy.
        (session.query(LeadReminder)
         .filter(LeadReminder.lead_id == lead.id, LeadReminder.active.is_(True))
         .update({"active": False}))


def _pierwszy_kontakt(session, lead: Lead, actor: str) -> bool:
    """Przycisk „Message" w Leads: status rusza TYLKO przy pierwszym kontakcie.

    Lead `new`, którego nikt nie wziął, po pierwszej wiadomości przechodzi na
    `messaged` (i panel wysyła o tym powiadomienie). Każda następna wiadomość
    — do leada już przejętego albo już ruszonego — zostaje wyłącznie w
    historii: to rozmowa, nie zmiana etapu, a przestawianie statusu za
    każdym razem nadpisywało to, co ustawił właściciel leada.
    """
    if lead.status != "new" or lead.owner:
        return False
    _zapisz_status(session, lead, "messaged", actor=actor)
    return True


def _sms_do_leada(session, lead: Lead, actor: str, *,
                  wymuszaj: bool = False) -> tuple[bool, str]:
    """Wyślij leadowi SMS-a i zapisz to w jego historii. `(czy poszło, powód)`.

    Wysyłka kosztuje i jest nieodwracalna, więc domyślnie leci RAZ na leada.
    Status potrafi chodzić tam i z powrotem („messaged" → „new" → „messaged"),
    a każde takie odbicie bez tej blokady byłoby kolejnym SMS-em do tego samego
    człowieka — z jego strony wyglądałoby to jak natręctwo, z naszej jak rachunek
    bez powodu. `wymuszaj` to świadome kliknięcie admina, który wie, że pierwszy
    nie doszedł.

    Zdarzenie dopisujemy TYLKO po udanej wysyłce i tą samą transakcją co resztę
    zmiany: historia leada ma mówić, co się stało, a nie co próbowaliśmy zrobić.
    """
    if not wymuszaj and session.query(LeadEvent).filter(
            LeadEvent.lead_id == lead.id, LeadEvent.kind == "sms").first():
        return False, "SMS already went out to this lead"
    tresc = sms.tresc(lead.name, zakwalifikowany=lead.outcome != "not_qualified",
                      free=_desk_leada(lead.source) == "free")
    poszlo, powod = sms.wyslij(lead.phone, tresc)
    if poszlo:
        _zdarzenie(session, lead.id, "sms", tresc, actor)
    return poszlo, powod


def _mail_do_leada(session, lead: Lead, actor: str, *,
                   wymuszaj: bool = False) -> tuple[bool, str]:
    """Wyślij leadowi maila i zapisz w historii, CO poszło. `(czy poszło, powód)`.

    Blokada „raz na leada" jest tu z innego powodu niż przy SMS-ie. Mail nie
    kosztuje, więc nie chroni rachunku — chroni jedyną rzecz, którą ten mail ma
    do sprzedania. Ten sam tekst drugi raz w tej samej skrzynce czyta się jak
    automat i unieważnia zdanie o tym, że aplikację czytał człowiek.

    W historii ląduje temat ORAZ pełna treść. `detail` jest ucięty do 200 znaków
    i mail się w nim nie mieści, a dział po tygodniu musi móc odtworzyć, co
    dokładnie ten człowiek przeczytał — inaczej odpowiedź „tak, jak pisaliście"
    nie ma do czego się odnieść.
    """
    if not wymuszaj and session.query(LeadEvent).filter(
            LeadEvent.lead_id == lead.id, LeadEvent.kind == "email").first():
        return False, "E-mail already went out to this lead"
    temat, tekst = lead_mail.tresc(
        lead.name, zakwalifikowany=lead.outcome != "not_qualified",
        free=_desk_leada(lead.source) == "free")
    poszlo, powod = lead_mail.wyslij(lead.email, temat, tekst)
    if poszlo:
        _zdarzenie(session, lead.id, "email", temat, actor,
                   payload=json.dumps({"body": tekst}, ensure_ascii=False))
    return poszlo, powod


def _kontakt_zastepczy(session, lead: Lead, actor: str) -> str:
    """Lead bez handle'a: SMS, a gdy nie ma czym — mail. Zwraca dopisek do dymka.

    Kolejność wynika z tego, co realnie dowozi: SMS czyta się w minutę, mail
    bywa otwarty wieczorem albo wcale. Ale mail ma dokąd pójść ZAWSZE — adres
    jest polem wymaganym formularza, numer i handle nie są — więc to on stoi
    między leadem a statusem „napisaliśmy", pod którym nikt nie napisał.

    Cisza, gdy żaden kanał nie jest skonfigurowany: klikający nie ma wtedy
    czego naprawić, a komunikat o brakującym kluczu przy każdym kliknięciu
    uczy tylko tego, żeby przestać czytać dymki.

    Numer, którego nie da się użyć, i tak przechodzi przez `_sms_do_leada` —
    Twilio nie zobaczy go, bo `sms.wyslij` odrzuca go u siebie, a powód („brak
    formy +…") wraca do klikającego. Pominięcie tej próby po cichu zabrałoby
    jedyne miejsce, w którym ktokolwiek dowie się, że numer w bazie jest zepsuty.
    """
    powody = []
    if sms.is_enabled() and (lead.phone or "").strip():
        poszlo, powod = _sms_do_leada(session, lead, actor)
        if poszlo:
            return "SMS poszedł"
        powody.append(powod)
    if lead_mail.is_enabled():
        poszlo, powod = _mail_do_leada(session, lead, actor)
        if poszlo:
            return "mail poszedł"
        powody.append(powod)
    return " · ".join(powody)


def _desk_leada(source: str | None) -> str:
    """„free" albo „leads" — ten sam podział co czaty na Telegramie.

    Reguła mieszka w `telegram.lead_chat_id`; tutaj jest jej nazwa, bo panel
    i preferencje pushu potrzebują etykiety, a nie identyfikatora czatu.

    Desk nazywa się od LEJKA, nie od kanału. Kanał nosi dziś tytuł
    „LEADS NIGERIA", ale warunkiem jest `source` zaczynający się od „free" —
    gdyby doszedł drugi kraj albo kanał zmienił nazwę, `desk == "nigeria"`
    czytałoby się jak nieprawda. Ta sama nazwa siedzi już w
    `TELEGRAM_FREE_LEADS_CHAT_ID` i w kluczu `free_leads`.
    """
    return "free" if (source or "").strip().lower().startswith("free") else "leads"


def _lead_push(lead_id: int, title: str, body: str = "", *,
               event: str = "lead_action") -> None:
    """Web push + dzwonek panelu do wszystkich adminów o TYM leadzie.

    `event` to kategoria preferencji (lead_new / lead_action / lead_reminder) —
    każdy admin wycisza kategorie w Settings → Notifications; wpis w dzwonku
    zostaje zawsze. Deep-link prowadzi prosto w kartę leada (panel czyta
    `?lead=` przy starcie), a tag skleja serię zdarzeń jednego leada w jedno
    powiadomienie na ekranie telefonu. notify_admins nigdy nie rzuca, a w
    trakcie requestu odkłada wysyłkę na po odpowiedzi — wolno to wołać zewsząd."""
    # Desk czytamy TUTAJ, a nie w wywołaniach: jest ich pięć, rozsianych po
    # pliku, i połowa nie ma już obiektu leada pod ręką. Jedno zapytanie o
    # kolumnę przy zdarzeniu, które i tak zaraz pójdzie w świat przez push.
    session = SessionLocal()
    try:
        source, ref, ref_partner = (session.query(Lead.source, Lead.ref, Lead.ref_partner)
                                    .filter(Lead.id == lead_id).one_or_none()
                                    or (None, None, None))
    finally:
        session.close()
    # Polecenie w KAŻDYM pushu o leadzie, tym samym jednym zapytaniem: na
    # ekranie blokady nie ma karty, a to, czyj to lead, zmienia rozmowę.
    if ref:
        kto_polecil = (ref_partner or "").split(" · ")[0] or ref
        body = f"{body} · 🤝 ref: {kto_polecil}" if body else f"🤝 ref: {kto_polecil}"
    if _desk_leada(source) == "free":
        # Osobne klucze preferencji, żeby wyciszenie jednego desku nie gasiło
        # drugiego: lead_new -> free_new, lead_action -> free_action itd.
        event = event.replace("lead_", "free_", 1)
    notify.notify_admins(event, title, body,
                         url=f"/admin?lead={lead_id}", tag=f"lead-{lead_id}")


def _ustaw_telefon(lead: Lead, telefon: str, iso_landing: str | None) -> None:
    """Telefon w E.164 bez spacji, a ISO uzupełnione/poprawione z prefiksu.

    Landing przysyła „+48 601 234 567" i osobno ISO zgadnięte ze strefy czasowej
    urządzenia — gdy się kłócą, prawdę mówi prefiks, bo to jego ktoś wybierze
    numerem. Numer bez prefiksu zostaje jak przyszedł: nie zgadujemy kraju,
    którego numer sam nie deklaruje.
    """
    telefon = (telefon or "").strip()
    cyfry = "".join(c for c in telefon if c.isdigit())
    if telefon.startswith("+") or cyfry.startswith("00"):
        lead.phone = ("+" + (cyfry[2:] if cyfry.startswith("00") else cyfry))[:40]
    else:
        lead.phone = telefon[:40] or None
    lead.phone_iso = countries.iso_from_e164(telefon) or (
        (iso_landing or "").strip().upper()[:2] or None)


@app.post("/api/leads/ingest")
def leads_ingest(payload: LeadIn,
                 x_lead_token: str | None = Header(default=None)):
    """Przyjmuje zgłoszenie z landingu. Jeden wiersz na maila.

    Ponowne zgłoszenie NADPISUJE dane kontaktowe i podbija licznik, ale nie
    dotyka `status`, `note` ani `contacted_at` — to praca działu i formularz
    wypełniony drugi raz nie ma prawa jej skasować.
    """
    _lead_wymaga_tokenu(x_lead_token)

    dane = payload.model_dump()
    email = (payload.email or "").strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Invalid email")
    ocena = payload.quality or {}
    # Kto polecił — PRZED sesją, bo to zapytanie do bazy partnera, a sesja nie
    # ma czekać na sieć. Tylko przy linku partnera, więc zwykły lead nic nie płaci.
    slug = polecenia.czysty_slug(payload.ref)
    wlasciciel = polecenia.wlasciciel(slug) if slug else None

    session = SessionLocal()
    try:
        def wpisz(lead: Lead) -> None:
            lead.name = (payload.name or "")[:120]
            _ustaw_telefon(lead, payload.phone or "", payload.phoneIso)
            lead.telegram = (payload.telegram or None)
            lead.country = (payload.country or None)
            kod_ip = (payload.ipCountry or "").strip().upper()[:2]
            lead.ip_country = kod_ip if kod_ip.isalpha() and kod_ip != "XX" else None
            lead.source = (payload.source or "")[:40]
            # Pierwszy partner zostaje. Drugie zgłoszenie bez linku (wejście
            # wprost, inna karta) kasowało `ref` i polecenie przepadało, zanim
            # ktokolwiek zdążył je potwierdzić. Nie-slug nie wchodzi wcale —
            # kolumna ma 40 znaków, a Postgres na dłuższym by się wywrócił.
            lead.ref = lead.ref or slug
            if wlasciciel and lead.ref == slug:
                lead.ref_partner = wlasciciel
            lead.outcome = "not_qualified" if payload.outcome == "not_qualified" else "qualified"
            lead.tier = ocena.get("tier") or None
            lead.score = int(ocena.get("score") or 0)
            lead.payload_json = json.dumps(dane, ensure_ascii=False)[:20000]
            lead.updated_at = datetime.now(timezone.utc)

        lead = session.query(Lead).filter(Lead.email == email).one_or_none()
        nowy = lead is None
        if nowy:
            lead = Lead(email=email)
            session.add(lead)
        else:
            lead.applications = (lead.applications or 1) + 1
        wpisz(lead)

        # flush, bo nowy lead dostaje `id` dopiero z bazy, a zdarzenie musi je znać.
        try:
            session.flush()
        except IntegrityError:
            # Wyścig o UNIQUE(email): ten sam mail wjechał równolegle drugim
            # requestem, oba odczyty zobaczyły pustkę i oba próbują INSERT.
            # Przegrany dostawał 500, a landing przekazuje leada bez ponowienia,
            # więc zgłoszenie przepadało. To jest po prostu drugie zgłoszenie
            # tego człowieka i ma się zachować jak każde ponowne.
            session.rollback()
            lead = session.query(Lead).filter(Lead.email == email).one()
            nowy = False
            lead.applications = (lead.applications or 1) + 1
            wpisz(lead)
            session.flush()
        # Migawka TEGO zgłoszenia. `lead.payload_json` za chwilę nadpisze kolejne
        # i bez tej kopii nie dałoby się porównać, co człowiek odpowiadał wtedy,
        # a co teraz — a to jest cała treść tego, że zgłosił się drugi raz.
        # Opis po angielsku, bo `detail` idzie wprost na ekran panelu, a panel
        # jest po angielsku. Pozostałe rodzaje zdarzeń niosą klucze („new →
        # called", „bought") i to panel tłumaczy je na słowa.
        _zdarzenie(session, lead.id, "applied",
                   f"application #{lead.applications} — {lead.outcome}"
                   + (f", {lead.tier} {lead.score}" if lead.tier else ""),
                   actor="landing", payload=lead.payload_json)

        session.commit()
        lead_id, tekst = lead.id, _tekst_alertu(lead, dane)
        polecony = (lead.ref, lead.email, str(dane.get("accountSize") or "")[:40] or None)
        czat = telegram.lead_chat_id(lead.source)
        # Atrybuty do pusha czytane PRZED close(): potem instancja jest odpięta.
        kto = lead.name or lead.email
        if lead.outcome == "not_qualified":
            opis = "safe page lead — warm up" if lead.source == "safe" \
                else "failed the questionnaire"
        else:
            opis = f"{lead.tier or '—'} {lead.score or 0}/9 · {lead.source or '—'}"
        if lead.applications and lead.applications > 1:
            opis += f" · applied {lead.applications}×"
    finally:
        session.close()

    # Po commicie i best-effort: lead jest już zapisany, więc padnięty Telegram
    # nie ma prawa zwrócić landingowi błędu i kazać człowiekowi klikać drugi raz.
    # Push do adminów tak samo — telefon działu ma zabrzęczeć, ale landing nie
    # może czekać na push service ani oglądać jego błędów.
    _lead_push(lead_id, f"New lead: {kto}", opis, event="lead_new")
    _, powod, message_id = telegram.send_lead_alert(lead_id, tekst, chat_id=czat)
    _zapamietaj_wysylke(lead_id, message_id, czat or None, powod)
    # Polecony z linku partnera ląduje od razu na jego liście jako „pending".
    polecenia.zglos(*polecony)
    return {"ok": True, "id": lead_id, "new": nowy}


def _zapamietaj_wysylke(lead_id: int, message_id: int | None,
                        chat_id: str | None, powod: str = "") -> None:
    """Osobny, króciutki zapis po wysyłce karty. Także wtedy, gdy nie poszła.

    Sukcesu nie da się zapisać w tamtej transakcji, bo id wiadomości powstaje
    dopiero w Telegramie — a bez niego odpowiedź na alert nie ma jak trafić do
    tego leada.

    Porażka jest tu z innego powodu. `send_lead_alert` zwraca powód odmowy
    wprost od Telegrama („chat not found", „bot is not a member of the group
    chat") i dotąd był on wyrzucany. Bez niego „karty nie wychodzą" wygląda
    w bazie identycznie jak „leadów nie ma" — a to dwie różne awarie i dwa
    różne telefony do wykonania. Pusty `tg_message_id` jest przy okazji
    kolejką dosyłek, którą przegląda `_lead_followups`.

    Wyłączony Telegram to nie awaria: bez `lead_alerts_on` każdy lead dostawałby
    zdarzenie o nieudanej karcie, choć nikt żadnej nie zamawiał.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            return
        if message_id:
            lead.tg_message_id = message_id
            lead.tg_chat_id = chat_id
        elif telegram.lead_alerts_on(chat_id):
            _zdarzenie(session, lead_id, "delivery",
                       f"telegram card failed: {powod or 'unknown'}", actor="system")
        session.commit()
    finally:
        session.close()


@app.get("/api/admin/leads", dependencies=[Depends(auth.require_admin)])
def admin_leads(status: str | None = None, q: str | None = None):
    """Lista leadów z doliczonym „czy kupił".

    Zapytania zbiorcze zamiast jednego na lead: leady, pasujący traderzy po
    mailu, suma zapłaconych zamówień, liczba kont. Przy setce leadów pętla
    z osobnym SELECT-em na każdego byłaby niezauważalna, przy tysiącu już nie.
    """
    session = SessionLocal()
    try:
        query = session.query(Lead)
        if status:
            query = query.filter(Lead.status == status)
        if q:
            like = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(Lead.email).like(like) |
                                 func.lower(Lead.name).like(like))
        leady = query.order_by(Lead.created_at.desc()).all()

        maile = [l.email for l in leady]
        traderzy: dict[str, int] = {}
        zaplacone: dict[int, float] = {}
        konta: dict[int, int] = {}
        if maile:
            traderzy = {e.lower(): i for i, e in
                        session.query(Trader.id, Trader.email)
                        .filter(func.lower(Trader.email).in_(maile)).all()}
            if traderzy:
                idki = list(traderzy.values())
                zaplacone = dict(session.query(Order.trader_id, func.sum(Order.amount_usd))
                                 .filter(Order.trader_id.in_(idki),
                                         Order.status == "paid")
                                 .group_by(Order.trader_id).all())
                # Tylko konta WRĘCZONE: panel gasi na tym przycisk „Free
                # account", a wiersz z ewidencji wypłat nie jest niczym, co ten
                # człowiek od nas dostał — jest tym, co my zapłaciliśmy jemu.
                konta = dict(session.query(Account.trader_id, func.count(Account.id))
                             .filter(Account.trader_id.in_(idki), _konto_wreczone())
                             .group_by(Account.trader_id).all())

        # Najbliższy otwarty termin per lead. Wiersz musi krzyczeć „na dziś",
        # bo inaczej przypomnienie widać dopiero po otwarciu karty — czyli
        # wtedy, gdy i tak się o nim pamiętało.
        terminy: dict[int, datetime] = {}
        for lid, kiedy in (session.query(LeadReminder.lead_id, LeadReminder.due_at)
                           .filter(LeadReminder.active.is_(True)).all()):
            if lid not in terminy or kiedy < terminy[lid]:
                terminy[lid] = kiedy

        # Pochodzenie z sygnałów tradera (kraj z KYC/IP/logowania), gdy lead
        # już się zarejestrował; bez tradera liczy się z samego leada.
        obiekty: dict[int, Trader] = {}
        granty: set[int] = set()
        if traderzy:
            idki = list(traderzy.values())
            obiekty = {t.id: t for t in
                       session.query(Trader).filter(Trader.id.in_(idki)).all()}
            granty = origin.darmowe_konta(session, idki)

        wynik = []
        for l in leady:
            trader_id = traderzy.get(l.email)
            wynik.append(_lead_json(l, trader_id, zaplacone.get(trader_id, 0) or 0,
                                    terminy.get(l.id), konta.get(trader_id, 0),
                                    origin.pochodzenie(obiekty.get(trader_id), l,
                                                       free_grant=trader_id in granty)))
        return wynik
    finally:
        session.close()


def _komorka_csv(wartosc) -> str:
    """Jedna komórka, bezpieczna do otwarcia w arkuszu.

    Wartość zaczynająca się od `=`, `+`, `-` albo `@` nie jest dla Excela ani
    Arkuszy tekstem, tylko formułą. Notatka „=1+1" policzyłaby się zamiast
    pokazać, a `=HYPERLINK(...)` to już coś, co klika cudza ręka na cudzym
    komputerze. Apostrof z przodu zdejmuje im to znaczenie i sam w komórce nie
    widać. Płaci za to numer telefonu (`+48…`), który dostaje go bez potrzeby —
    tańsze niż lista wyjątków przy polu wpisywanym z ulicy.
    """
    tekst = "" if wartosc is None else str(wartosc)
    return "'" + tekst if tekst[:1] in ("=", "+", "-", "@") else tekst


def _data_csv(iso: str | None) -> str:
    """Data po warszawsku. W bazie zostaje UTC, ale plik czyta człowiek, który
    zestawia go z godziną rozmowy na Telegramie."""
    if not iso:
        return ""
    return (_utc(datetime.fromisoformat(iso)).astimezone(_WARSZAWA)
            .strftime("%Y-%m-%d %H:%M"))


# Nagłówek i wartość w jednej parze, więc kolumna nie ma jak rozjechać się
# z opisem przy dokładaniu następnej. Czytane z `_lead_json`, nie z modelu —
# ten sam słownik karmi listę w panelu, a plik ma mówić dokładnie to, co ekran.
_KOLUMNY_CSV = (
    ("created", lambda l: _data_csv(l["created_at"])),
    ("name", lambda l: l["name"]),
    ("email", lambda l: l["email"]),
    ("phone", lambda l: l["phone"]),
    ("telegram", lambda l: l["telegram"]),
    ("country", lambda l: l["country"]),
    ("source", lambda l: l["source"]),
    ("ref", lambda l: l["ref"]),
    ("utm_source", lambda l: l["campaign"].get("utm_source")),
    ("utm_medium", lambda l: l["campaign"].get("utm_medium")),
    ("utm_campaign", lambda l: l["campaign"].get("utm_campaign")),
    ("utm_content", lambda l: l["campaign"].get("utm_content")),
    # Jedna kolumna na trzy sieci: lead przychodzi z jednej reklamy, więc dwa
    # identyfikatory naraz się nie zdarzają, a trzy puste kolumny w każdym
    # wierszu spychałyby notatkę poza ekran.
    ("click_id", lambda l: next((v for k, v in l["campaign"].items()
                                 if k.endswith("clid")), "")),
    ("status", lambda l: l["status"]),
    ("lost_reason", lambda l: l["lost_reason"]),
    ("owner", lambda l: l["owner"]),
    ("tier", lambda l: l["tier"]),
    ("score", lambda l: l["score"]),
    ("outcome", lambda l: l["outcome"]),
    ("applications", lambda l: l["applications"]),
    ("paid_usd", lambda l: l["paid_usd"]),
    ("contacted", lambda l: _data_csv(l["contacted_at"])),
    ("note", lambda l: l["note"]),
)


@app.get("/api/admin/statements.xlsx", dependencies=[Depends(auth.require_admin)])
def admin_statements_xlsx():
    """Wyciąg ze wszystkich prowadzonych rachunków — jeden skoroszyt.

    Broker daje klientowi statement per rachunek; tutaj jedno kliknięcie daje
    wszystkie naraz, bo pytanie nad tym plikiem brzmi zwykle „jak nam idzie".
    Rachunki DARMOWE i importowane są pominięte — nie prowadzimy ich tak jak
    płatnych, więc ich historia nie opowiada o usłudze.

    Plik powstaje w pamięci przy każdym żądaniu, bez pliku tymczasowego:
    funkcja bezserwerowa nie ma dysku, który przeżyłby odpowiedź.
    """
    session = SessionLocal()
    try:
        konta = statements.konta_do_wyciagu(
            session, placacy_id=_placacy_id(session),
            filtr_nie_import=_konto_nie_import(session))
        try:
            dane = statements.zbuduj(session, konta)
        except ImportError:
            # Brak openpyxl na hostingu to problem WDROŻENIA, nie danych —
            # ogólne 500 kazałoby szukać błędu w liczbach.
            raise HTTPException(503, "The spreadsheet library is missing on the server "
                                     "(openpyxl) — redeploy with it in requirements.txt")
        nazwa = statements.nazwa_pliku()
        return Response(
            content=dane,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{nazwa}"',
                     "X-Accounts-Exported": str(len(konta))})
    finally:
        session.close()


@app.get("/api/admin/leads.csv", dependencies=[Depends(auth.require_admin)])
def admin_leads_csv():
    """Wszystkie leady do arkusza, razem z koszem.

    Bez filtrów, choć panel je ma: jego chipy i szukajka pracują na już
    pobranej liście i sięgają dalej niż `status`/`q` po stronie serwera, więc
    przepisanie ich tutaj dałoby plik węższy albo szerszy niż ekran, z którego
    się go pobiera. Arkusz filtruje lepiej niż panel — a raport „dlaczego
    przegrywamy" potrzebuje właśnie tych wierszy, które w panelu leżą w koszu.
    """
    leady = admin_leads()
    bufor = io.StringIO()
    zapis = csv.writer(bufor)
    zapis.writerow([nazwa for nazwa, _ in _KOLUMNY_CSV])
    for l in leady:
        zapis.writerow([_komorka_csv(f(l)) for _, f in _KOLUMNY_CSV])
    dzis = datetime.now(_WARSZAWA).strftime("%Y-%m-%d")
    # utf-8-sig, nie utf-8: Excel bez znacznika BOM czyta plik po windowsowemu
    # i „Zieliński" otwiera się jako „ZieliÅ„ski". Reszta świata BOM ignoruje.
    return Response(content=bufor.getvalue().encode("utf-8-sig"),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             f'attachment; filename="leads-{dzis}.csv"'})


@app.get("/api/admin/leads/{lead_id}", dependencies=[Depends(auth.require_admin)])
def admin_lead_detail(lead_id: int):
    """Jeden lead z całą historią — to, czego lista pokazać nie może.

    Lista mówi, jak jest teraz. Tutaj widać, jak do tego doszło: kolejne
    zgłoszenia z odpowiedziami z tamtej chwili, zmiany statusu z podpisem, kto
    je klikał, notatki i przypomnienia wysłane działowi.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")

        trader = (session.query(Trader)
                  .filter(func.lower(Trader.email) == lead.email.lower()).one_or_none())
        zamowienia = []
        zaplacone = 0.0
        konta = 0
        if trader:
            konta = (session.query(func.count(Account.id))
                     .filter(Account.trader_id == trader.id).scalar() or 0)
            for o in (session.query(Order).filter(Order.trader_id == trader.id)
                      .order_by(Order.created_at.desc()).all()):
                if o.status == "paid":
                    zaplacone += float(o.amount_usd or 0)
                zamowienia.append({
                    "id": o.id, "product_key": o.product_key,
                    "amount_usd": round(float(o.amount_usd or 0), 2), "status": o.status,
                    "bogo": bool(getattr(o, "bogo", False)),
                    "created_at": o.created_at.isoformat() if o.created_at else None,
                    "paid_at": o.paid_at.isoformat() if o.paid_at else None,
                })

        zdarzenia = (session.query(LeadEvent).filter(LeadEvent.lead_id == lead.id)
                     .order_by(LeadEvent.created_at.desc(), LeadEvent.id.desc()).all())

        przypomnienia = (session.query(LeadReminder)
                         .filter(LeadReminder.lead_id == lead.id)
                         .order_by(LeadReminder.active.desc(), LeadReminder.due_at).all())
        otwarte = [r.due_at for r in przypomnienia if r.active]

        grant_free = bool(trader) and trader.id in origin.darmowe_konta(session, [trader.id])
        dane = _lead_json(lead, trader.id if trader else None, zaplacone,
                          min(otwarte) if otwarte else None, konta,
                          origin.pochodzenie(trader, lead, free_grant=grant_free))
        # Tylko w szczegółach (jak orders/events): szuflada pokazuje przycisk
        # „wyślij zaproszenie do portalu" wyłącznie tam, gdzie ma to sens —
        # konto założone ZA klienta, który hasła jeszcze nie ustawił.
        dane["must_set_password"] = bool(trader.must_set_password) if trader else False
        # Przy pozostałych stanach przycisku nie ma i dział nie wiedział dlaczego
        # („czemu nie mogę mu wysłać zaproszenia?"). Stan mówi to wprost.
        dane["portal_state"] = ("none" if not trader
                                else "awaiting" if trader.must_set_password
                                else "google" if trader.google_sub
                                else "password")
        dane["reminders"] = [{
            "id": r.id, "text": r.text, "kind": r.kind, "active": r.active,
            "repeat_days": r.repeat_days, "sent_count": r.sent_count,
            "due_at": r.due_at.isoformat() if r.due_at else None,
            "last_sent_at": r.last_sent_at.isoformat() if r.last_sent_at else None,
            "created_by": r.created_by,
        } for r in przypomnienia]
        dane["orders"] = zamowienia
        dane["events"] = [{
            "id": z.id, "kind": z.kind, "detail": z.detail, "actor": z.actor,
            # Migawka zgłoszenia jest w bazie jednym stringiem; panel dostaje
            # gotowe pary pytanie/odpowiedź, bo tylko to z niej czyta.
            "answers": _answers_z_payloadu(z.payload_json),
            # Pełna treść wysłanego maila. `detail` niesie sam temat, bo jest
            # ucięty do 200 znaków — a pytanie „co dokładnie do niego poszło"
            # pada tydzień później i musi mieć odpowiedź.
            "body": _tresc_z_payloadu(z.payload_json),
            "created_at": z.created_at.isoformat() if z.created_at else None,
        } for z in zdarzenia]
        return dane
    finally:
        session.close()


class LeadManualIn(BaseModel):
    email: str
    name: str = ""
    phone: str | None = None
    telegram: str | None = None
    country: str | None = None
    note: str | None = None


@app.post("/api/admin/leads", dependencies=[Depends(auth.require_admin)])
def admin_lead_create(payload: LeadManualIn):
    """Lead wpisany z ręki — ktoś napisał na Telegramie prosto z reklamy.

    Bez tego taki człowiek nie istniał nigdzie w panelu: zamówienie dało się
    wystawić klientowi z listy kont albo leadowi z jego karty, a on nie był ani
    jednym, ani drugim.

    `source` to „manual" i to nie jest kosmetyka: gdyby ci ludzie mieli źródło
    puste albo takie samo jak formularz, konwersja landingu zaczęłaby liczyć
    zgłoszenia, których landing nigdy nie widział.

    Ankiety nie ma, więc nie ma też oceny — `tier` i `score` zostają puste
    zamiast dostać zmyśloną wartość. Karta na Telegramie idzie tak samo jak
    przy zgłoszeniu z landingu: dział pracuje na kanale i lead bez karty byłby
    jedynym, którego nie da się tam obsłużyć.
    """
    email = (payload.email or "").strip().lower()
    if not _EMAIL_RX.fullmatch(email):
        raise HTTPException(400, "Enter a valid e-mail address")

    session = SessionLocal()
    try:
        # `leads.email` jest UNIQUE, więc druga próba i tak skończyłaby się
        # błędem bazy. Zamiast tego oddajemy istniejącego leada — panel otworzy
        # jego kartę. Nic tu nie nadpisujemy: wpisujący nie wie, co dział zdążył
        # już ustalić, a jego trzy pola z formularza nie mają prawa zetrzeć
        # notatki i statusu.
        stary = session.query(Lead).filter(Lead.email == email).one_or_none()
        if stary:
            return {"id": stary.id, "existing": True, "owner": stary.owner,
                    "status": stary.status, "name": stary.name}

        lead = Lead(email=email, name=(payload.name or "")[:120],
                    source="manual", outcome="qualified",
                    note=(payload.note or "").strip()[:4000] or None)
        _ustaw_telefon(lead, payload.phone or "", None)
        lead.telegram = (payload.telegram or "").strip() or None
        lead.country = (payload.country or "").strip() or None
        session.add(lead)
        session.flush()
        _zdarzenie(session, lead.id, "applied", "added by hand", actor="panel")
        session.commit()
        lead_id, kto = lead.id, (lead.name or lead.email)
        tekst = _tekst_alertu(lead, {})
        czat = telegram.lead_chat_id(lead.source)
    finally:
        session.close()

    # Best-effort po commicie, dokładnie jak przy ingeście: padnięty Telegram
    # nie może cofnąć zapisanego leada ani kazać wpisywać go drugi raz.
    _lead_push(lead_id, f"New lead: {kto}", "added by hand", event="lead_new")
    _, powod, message_id = telegram.send_lead_alert(lead_id, tekst, chat_id=czat)
    _zapamietaj_wysylke(lead_id, message_id, czat or None, powod)
    return {"id": lead_id, "existing": False}


class LeadStatusIn(BaseModel):
    status: str | None = None
    note: str | None = None
    # Pusty string = zdejmij właściciela. `None` = nie ruszaj — inaczej zapis
    # samej notatki kasowałby to, kto się leadem zajmuje.
    owner: str | None = None
    tier: str | None = None
    # Powód przegranej. Pusty string = zdejmij, `None` = nie ruszaj — ta sama
    # umowa co przy `owner`. Serwer NIE wymaga powodu przy odrzuceniu, choć
    # panel wymaga: ten sam status ustawia jednym kliknięciem przycisk na
    # kanale, a wymuszanie tam drugiego kliknięcia kosztowałoby zapisany status
    # za każdym razem, gdy ktoś odejdzie od telefonu w połowie.
    lost_reason: str | None = None
    # Ręczne „kupił" (checkbox w tabeli) — zakupy zawarte poza sklepem.
    bought: bool | None = None


@app.post("/api/admin/leads/{lead_id}", dependencies=[Depends(auth.require_admin)])
def admin_lead_update(lead_id: int, payload: LeadStatusIn):
    """Zmiana statusu, notatki, właściciela i/lub oceny. Pominięte pole zostaje
    bez zmian — zapis notatki nie ma prawa cofnąć statusu ustawionego z telefonu."""
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        # Push idzie tylko o statusie i właścicielu — to jest „co robimy z tym
        # leadem". Notatka i ocena zmieniają się przy pisaniu na bieżąco i jako
        # push byłyby szumem, który uczy ignorować powiadomienia.
        zmiany: list[str] = []
        if payload.status is not None:
            przed = lead.status
            # actor „panel", bez nazwiska: do panelu wchodzi się stałym tokenem
            # (auth.require_admin), więc nie ma tu tożsamości do zapisania.
            _zapisz_status(session, lead, payload.status, actor="panel")
            if lead.status != przed:
                zmiany.append(f"marked {lead.status}")
        if payload.note is not None:
            nowa = payload.note[:4000] or None
            if nowa != lead.note:
                lead.note = nowa
                lead.updated_at = datetime.now(timezone.utc)
                _zdarzenie(session, lead.id, "note", nowa or "(skasowano)", actor="panel")
        if payload.owner is not None:
            nowy = payload.owner.strip()[:60] or None
            if nowy != lead.owner:
                lead.owner = nowy
                lead.owner_at = datetime.now(timezone.utc) if nowy else None
                lead.updated_at = datetime.now(timezone.utc)
                _zdarzenie(session, lead.id, "claim",
                           f"taken by {nowy}" if nowy else "released", actor="panel")
                zmiany.append(f"taken by {nowy}" if nowy else "released")
        if payload.tier is not None:
            if payload.tier not in ("high", "warm", "cold"):
                raise HTTPException(400, f"Unknown tier: {payload.tier}")
            if payload.tier != lead.tier:
                _zdarzenie(session, lead.id, "tier",
                           f"{lead.tier or '—'} → {payload.tier}", actor="panel")
                lead.tier = payload.tier
                lead.updated_at = datetime.now(timezone.utc)
        # Po `_zapisz_status`, i to jest tu istotne: tamten czyści powód przy
        # powrocie leada do gry, więc odwrotna kolejność kasowałaby powód
        # przysłany w tym samym żądaniu co odrzucenie.
        if payload.lost_reason is not None:
            powod = payload.lost_reason.strip().lower() or None
            if powod and powod not in LOST_REASONS:
                raise HTTPException(400, f"Unknown lost reason: {powod}")
            if powod and lead.status not in LEAD_LOST_STATUSES:
                raise HTTPException(
                    400, "A lost reason only belongs to a rejected or burned lead")
            if powod != lead.lost_reason:
                lead.lost_reason = powod
                lead.updated_at = datetime.now(timezone.utc)
                _zdarzenie(session, lead.id, "status",
                           f"lost: {powod}" if powod else "lost reason cleared",
                           actor="panel")
        if payload.bought is not None and bool(payload.bought) != bool(lead.bought):
            lead.bought = bool(payload.bought)
            lead.updated_at = datetime.now(timezone.utc)
            _zdarzenie(session, lead.id, "bought",
                       "marked bought" if lead.bought else "unmarked bought",
                       actor="panel")
            zmiany.append("marked bought" if lead.bought else "unmarked bought")
        session.commit()
        kto = lead.name or lead.email
        wynik = {"id": lead.id, "status": lead.status, "note": lead.note,
                 "owner": lead.owner, "tier": lead.tier, "bought": bool(lead.bought),
                 "lost_reason": lead.lost_reason,
                 "contacted_at": lead.contacted_at.isoformat() if lead.contacted_at else None}
    finally:
        session.close()
    if zmiany:
        _lead_push(lead_id, f"Panel: {', '.join(zmiany)}", kto)
    return wynik


@app.delete("/api/admin/leads/{lead_id}", dependencies=[Depends(auth.require_admin)])
def admin_lead_delete(lead_id: int):
    """Skasowanie leada razem z jego historią i przypomnieniami.

    Kasujemy naprawdę, bez kolumny „ukryty". Powód jest ten sam, dla którego ta
    funkcja w ogóle powstała: w tabeli siedzą zgłoszenia testowe i pomyłki, a
    ukryty wiersz dalej blokowałby mail — `leads.email` jest unikalny, więc
    człowiek, którego adresem ktoś testował formularz, nie mógłby się zapisać.

    Zamówienia i konto zostają nietknięte. To są osobne tabele powiązane mailem,
    nie kluczem, i tak ma być: kasujemy notatkę działu o człowieku, a nie jego
    historię płatności.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        mail, karta_mid, karta_czat = lead.email, lead.tg_message_id, lead.tg_chat_id
        # Dzieci najpierw — `lead_events.lead_id` i `lead_reminders.lead_id` to
        # klucze obce, więc Postgres odrzuciłby skasowanie rodzica.
        session.query(LeadReminder).filter(LeadReminder.lead_id == lead_id).delete()
        session.query(LeadEvent).filter(LeadEvent.lead_id == lead_id).delete()
        session.delete(lead)
        session.commit()
    finally:
        session.close()
    # Karta z kanału schodzi razem z leadem — best-effort PO commicie: wpis
    # testowy znikał z bazy, a jego karta wisiała na czacie jak sierota i dalej
    # dawała się klikać (w lead, którego już nie było). Padnięty Telegram nie
    # cofa kasowania.
    if karta_mid:
        telegram.delete_lead_card(karta_mid, chat_id=karta_czat)
    print(f"[leads] usunieto lead #{lead_id} ({mail})")
    return {"ok": True, "id": lead_id}


# Tyle obiecuje landing na /freeaccount i tylko to wolno stąd przyznać.
# Produkt NIE jest parametrem: ten przycisk jest po to, żeby dział nie musiał
# niczego wybierać, a pole w żądaniu prędzej czy później rozdałoby stutysięczne
# konta za darmo.
FREE_CHALLENGE_KEY = "2step-25k"


def _darmowe_konto_od_reki(session, acc: Account, trader: Trader) -> None:
    """Darmowe konto jest gotowe od kliknięcia — nie czeka na rachunek z puli.

    Przy `MT5_PROVISIONING=true` konto z zakupu ląduje w statusie `provisioning`
    i wisi tam, aż poller weźmie dla niego rachunek z puli MT5; dopiero wtedy
    wychodzi mail z poświadczeniami (`provisioning.py`, gałęzie 2-4). Dla
    darmowego challenge'a to była cisza w obie strony: lead nie dostawał nic,
    a pusta pula zatrzymywała go tam na zawsze. Za to konto nikt nie zapłacił,
    więc rachunek z puli mu się nie należy — dostaje poświadczenia wygenerowane
    u nas i maila od razu, w tym samym kliknięciu.

    Bot rusza WYŁĄCZNIE tutaj. Darmowe konto jest prezentem dla kogoś, kto nas
    jeszcze nie zna: ma na nim być ruch od pierwszej minuty, a nie pusty wykres.
    Konta kupione zostają przy decyzji właściciela.
    """
    if acc.status == "provisioning":
        provisioning._apply_local_credentials(acc)
        acc.status = "funded" if acc.phase == "funded" else "active"
        session.commit()
        notify.send(provisioning._creds_event(acc), trader.email,
                    provisioning._creds_ctx(trader, acc))
    tradebot.start(session, acc)


@app.post("/api/admin/leads/{lead_id}/free-account",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_free_account(lead_id: int):
    """Darmowy challenge dla leada z /freeaccount — jednym kliknięciem z panelu.

    Konto idzie tą samą ścieżką co zakup (`billing.grant_challenge` →
    `provisioning.create_account_from_order`), a `_darmowe_konto_od_reki`
    dokłada to, czym darmowy challenge różni się od kupionego: poświadczenia
    od ręki zamiast kolejki po rachunek z puli, mail `challenge_granted`
    z linkiem do ustawienia hasła i włączony bot. Trader zakłada się po drodze,
    jeśli leada jeszcze nie ma w bazie klientów.

    Drugie kliknięcie odmawia (409). Panel wprawdzie chowa przycisk, gdy konto
    już jest, ale dwa kliknięcia w tę samą sekundę widzą jeszcze stary stan —
    a to jest koszt, nie literówka. Konta archiwalne z ewidencji wypłat guard
    pomija (`_konto_wreczone`) — one nie są niczym, co ten człowiek dostał.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        trader, nowy = _trader_po_mailu(session, lead.email)
        istniejace = (session.query(Account)
                      .filter(Account.trader_id == trader.id,
                              Account.source == "grant", _konto_wreczone()).first())
        if istniejace:
            raise HTTPException(409, f"Already granted — account {istniejace.login}")
        res = billing.grant_challenge(session, trader, FREE_CHALLENGE_KEY,
                                      notify.FREE_PROGRAM_NOTE)
        # Login czytamy z konta, nie z `res`: uzbrojenie nadaje świeży numer
        # rachunku, więc numer sprzed niego trafiłby i do dziennika, i do panelu.
        acc = session.get(Account, res["account_id"])
        _darmowe_konto_od_reki(session, acc, trader)
        _zdarzenie(session, lead.id, "granted",
                   f"{FREE_CHALLENGE_KEY} — login {acc.login}", actor="panel")
        session.commit()
        # Weryfikacja idzie w tym samym kliknięciu, co prezent: portal zostaje
        # wstrzymany do akceptacji dokumentów. Inaczej ta sama zaległość rosłaby
        # od nowa i za miesiąc znów trzeba by ją nadrabiać hurtem.
        if _czeka_na_prosbe(trader):
            _popros_o_kyc(session, trader, wstrzymaj_portal=True)
        return {"granted": True, "trader_created": nowy,
                "login": acc.login, "account_id": acc.id}
    finally:
        session.close()


@app.post("/api/admin/leads/{lead_id}/sms", dependencies=[Depends(auth.require_admin)])
def admin_lead_sms(lead_id: int, force: bool = False):
    """SMS do leada, z ręki — dla tych, do których Telegram nie dochodzi.

    Treści nie przyjmujemy z panelu, choć byłoby wygodniej: ta sama wiadomość
    wychodzi też automatem po kliknięciu statusu na kanale, a dwie kopie tekstu
    rozjeżdżają się przy pierwszej poprawce. Wersję dla przyjętego i odrzutu
    wybiera serwer z `outcome` — panel nie ma prawa się co do tego pomylić.

    Odmowa wraca jako 400 z powodem wprost od Twilio. To jedyne miejsce, gdzie
    admin dowie się, że numer jest bez kierunkowego albo że konto nie ma środków.

    Wysłany SMS to kontakt, więc lead przestaje być „new" TĄ SAMĄ transakcją —
    nie osobnym strzałem z przeglądarki, który może nie dojść. Lead bez śladu
    kontaktu to lead, do którego za tydzień ktoś napisze drugi raz. Dalsze
    statusy zostają nietknięte: cofanie „replied" do „napisano" byłoby cofaniem
    prawdy o rozmowie, która już się odbyła.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        poszlo, powod = _sms_do_leada(session, lead, "panel", wymuszaj=force)
        if not poszlo:
            raise HTTPException(400, powod)
        if lead.status == "new":
            _zapisz_status(session, lead, "messaged", actor="panel")
        session.commit()
        return {"ok": True, "id": lead_id, "status": lead.status}
    finally:
        session.close()


@app.post("/api/admin/leads/{lead_id}/email", dependencies=[Depends(auth.require_admin)])
def admin_lead_email(lead_id: int, force: bool = False):
    """Mail do leada, z ręki — dla tych, do których nie ma ani Telegrama, ani numeru.

    Treści, tak jak przy SMS-ie, nie przyjmujemy z panelu: ta sama wiadomość
    wychodzi automatem po kliknięciu statusu na kanale, a dwie kopie tekstu
    rozjeżdżają się przy pierwszej poprawce. Wersję dla przyjętego i dla odrzutu
    wybiera serwer z `outcome`.

    Wysłany mail to kontakt, więc lead przestaje być „new" TĄ SAMĄ transakcją,
    dokładnie jak przy SMS-ie. Dalsze statusy zostają nietknięte — cofanie
    „replied" byłoby cofaniem prawdy o rozmowie, która już się odbyła.
    """
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        poszlo, powod = _mail_do_leada(session, lead, "panel", wymuszaj=force)
        if not poszlo:
            raise HTTPException(400, powod)
        if lead.status == "new":
            _zapisz_status(session, lead, "messaged", actor="panel")
        session.commit()
        return {"ok": True, "id": lead_id, "status": lead.status}
    finally:
        session.close()


NADAWCY_MAILA = ("ptf", "fx")
# Miejsce do uzupełnienia w szablonie: „[current balance / phase / days traded]".
# Cztery znaki minimum, żeby przypis „[1]" albo „[x]" w zwykłym tekście
# nie blokował wysyłki.
_RUSZTOWANIE_RX = re.compile(r"\[[^\[\]\n]{4,}\]")


def _nadawca_z_pola(sender: str | None, domyslny: str) -> str:
    """„ptf" (adres platformy) albo „fx" (marka landingu); inne wartości → 400."""
    wybor = (sender or domyslny).strip().lower()
    if wybor not in NADAWCY_MAILA:
        raise HTTPException(400, "sender must be 'ptf' or 'fx'")
    return wybor


def _wyslij_z_panelu(session, *, sender: str, email: str, temat: str, tekst: str,
                     trader: Trader | None = None, lead: Lead | None = None,
                     oznacz: str = "new", watek: dict | None = None) -> bool:
    """Jedna wysyłka maila pisanego z ręki — dla klienta, leada i gołego adresu.

    Dwa okna w panelu (Clients, Leads) i przycisk w zakładce Mail otwierają to
    samo pole tekstowe, więc i wysyłka jest jedna; różni się tylko nadawca:

    * `ptf` — `notify.send_now("admin_message")`: adres platformy, złota
      papeteria, wpis w `MailLog`, push do portalu, jak dotąd dla klienta.
    * `fx`  — `lead_mail.wyslij(..., tylko_nadawca=True)`: marka landingu,
      zielona papeteria, Resend (gdy jest klucz) albo SMTP; wpis w `MailLog`
      dopisujemy TU pod zdarzeniem `admin_message_fx`, bo `lead_mail` nie zna
      dziennika, a zakładka Mail ma pokazywać obu nadawców obok siebie.

    Ślady: trader → telemetria + historia leada o tym samym mailu (jeśli jest);
    lead → zdarzenie `email` z pełną treścią i nadawcą, `new` → `messaged`.
    Wysyłka jest synchroniczna: człowiek przy przycisku ma zobaczyć porażkę
    od razu. Rzuca HTTPException(400) z powodem, gdy nie poszło.
    """
    # `{name}` podmienia panel przed podglądem, ale przy mailu na wpisany adres
    # nie zna imienia — serwer zna klienta i leada dopasowanych po mailu, więc
    # domyka to tutaj. „there" tylko wtedy, gdy nikt imienia nie ma.
    imie_calosc = ((trader.full_name if trader else "") or (lead.name if lead else "") or "").strip()
    imie = imie_calosc.split()[0] if imie_calosc else "there"
    temat = temat.replace("{name}", imie)
    tekst = tekst.replace("{name}", imie)
    # Szablony mają miejsca do uzupełnienia w nawiasach kwadratowych
    # („[current balance / phase / days traded]"). Mail z takim nawiasem to
    # mail z widocznym rusztowaniem — odmowa, zanim ktoś go zobaczy.
    rusztowanie = _RUSZTOWANIE_RX.search(tekst) or _RUSZTOWANIE_RX.search(temat)
    if rusztowanie:
        raise HTTPException(400, f"Fill in the bracketed part first: {rusztowanie.group(0)[:80]}")
    if sender == "fx":
        if not lead_mail.nadawca_gotowy():
            raise HTTPException(400, "Sender not configured: set "
                                + " and ".join(lead_mail.czego_brakuje_nadawcy()))
        poszlo, powod = lead_mail.wyslij(email, temat, tekst, tylko_nadawca=True,
                                         naglowki=watek)
        notify._zapisz_w_dzienniku("admin_message_fx", email, temat,
                                   None if poszlo else (powod or "not sent")[:500])
        if not poszlo:
            raise HTTPException(400, powod)
    else:
        imie = (trader.full_name if trader else None) or (lead.name if lead else None) or email
        blad = notify.send_now("admin_message", email,
                               {"name": imie, "subject": temat, "body": tekst,
                                **({"thread_headers": watek} if watek else {})})
        if blad:
            raise HTTPException(400, blad)
    if trader is not None:
        telemetry.track("admin_email", trader.id, subject=temat[:120], sender=sender)
        if lead is None:
            _slad_w_historii(session, trader, "email", temat)
    if lead is not None:
        _zdarzenie(session, lead.id, "email", temat, "panel",
                   payload=json.dumps({"body": tekst, "sender": sender},
                                      ensure_ascii=False))
        # `oznacz="first"` = przycisk „Message" w Leads (`_pierwszy_kontakt`);
        # domyślnie jak dotąd: każdy `new` po mailu przechodzi na `messaged`.
        if oznacz == "first":
            return _pierwszy_kontakt(session, lead, "panel")
        if lead.status == "new":
            _zapisz_status(session, lead, "messaged", actor="panel")
            return True
    return False


class _WatekIn(BaseModel):
    """Odpowiedź na odebrany mail: Message-ID oryginału i jego References,
    żeby klient zobaczył odpowiedź w TYM SAMYM wątku, a nie jako nowy list."""
    in_reply_to: str | None = None
    references: str | None = None


_MSGID_RX = re.compile(r"<[^<>\s]{3,250}>")


def _naglowki_watku(dane: "_WatekIn") -> dict[str, str]:
    """`In-Reply-To` i `References` z pól okna — tylko poprawne Message-ID.

    Wartość idzie do nagłówka maila, więc filtr jest ścisły (żadnych spacji,
    nowych linii ani nawiasów w środku). References: ostatnie 10 identyfikatorów
    oryginału + jego własny, jak robią klienty poczty."""
    rid = (dane.in_reply_to or "").strip()
    if not _MSGID_RX.fullmatch(rid):
        return {}
    refs = [r for r in _MSGID_RX.findall(dane.references or "") if r != rid][-10:]
    return {"In-Reply-To": rid, "References": " ".join(refs + [rid])}


class LeadMailIn(_WatekIn):
    subject: str
    body: str
    sender: str | None = None     # domyślnie "fx" — lead zna markę landingu
    # "first" = przycisk „Message" w Leads: status tylko przy pierwszym
    # kontakcie z niczyim leadem (`_pierwszy_kontakt`). Brak = jak dotąd.
    mark: str | None = None


@app.post("/api/admin/leads/{lead_id}/email-custom",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_email_custom(lead_id: int, dane: LeadMailIn):
    """Mail do leada z treścią wpisaną w panelu — temat i tekst od człowieka.

    Osobny endpoint, a nie parametr przy `/email`, bo tamta droga ma odwrotny
    kontrakt: treść składa serwer z `outcome` i panel nie ma prawa jej podmienić.
    Tu jest na odwrót — treść JEST wolą klikającego, serwer tylko ubiera ją
    w papier firmowy wybranego nadawcy i pilnuje, żeby w historii leada został
    dokładnie ten tekst, który wyszedł.

    Bez blokady „raz na leada": tamta chroni przed DRUGĄ KOPIĄ tego samego
    automatu, a tu każdy mail admin pisze (i widzi w podglądzie) sam — powtórka
    jest jego świadomą decyzją, nie odbiciem statusu.

    Temat trafia do `detail` zdarzenia, więc webhook Brevo dopasuje doręczenie
    i odbicie tak samo jak przy automacie — po temacie zapisanym przy wysyłce.
    """
    temat = " ".join(dane.subject.split())
    tekst = dane.body.strip()
    if not temat or not tekst:
        raise HTTPException(400, "Subject and message are both required")
    nadawca = _nadawca_z_pola(dane.sender, "fx")
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        trader = (session.query(Trader)
                  .filter(func.lower(Trader.email) == (lead.email or "").lower())
                  .first())
        oznaczony = _wyslij_z_panelu(session, sender=nadawca, email=lead.email, temat=temat,
                                     tekst=tekst, trader=trader, lead=lead,
                                     oznacz="first" if dane.mark == "first" else "new",
                                     watek=_naglowki_watku(dane))
        session.commit()
        wynik = {"ok": True, "id": lead_id, "status": lead.status, "sender": nadawca,
                 "marked": oznaczony}
        kto = lead.name or lead.email
    finally:
        session.close()
    if oznaczony and dane.mark == "first":
        _lead_push(lead_id, "Panel: marked messaged", kto)
    return wynik


class MailTemplateIn(BaseModel):
    name: str
    subject: str
    body: str
    sender: str | None = None     # "ptf" | "fx" | None (przy obu nadawcach)


def _szablon_json(t: LeadMailTemplate) -> dict:
    return {"id": t.id, "name": t.name, "subject": t.subject, "body": t.body,
            "sender": t.sender, "builtin": False,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None}


@app.get("/api/admin/email-templates", dependencies=[Depends(auth.require_admin)])
def admin_email_templates():
    """Wbudowane (z kodu, `mail_templates.py`) przed zapisanymi (z bazy).

    Jedna lista, bo panel ma jeden selektor; `builtin` i `id` w formie
    „b:<klucz>" odróżniają te, których nie da się skasować ani nadpisać —
    „Save template" na nich robi kopię pod własną nazwą.
    """
    session = SessionLocal()
    try:
        return mail_templates.lista() + [
            _szablon_json(t) for t in
            session.query(LeadMailTemplate).order_by(LeadMailTemplate.name)]
    finally:
        session.close()


@app.post("/api/admin/email-templates", dependencies=[Depends(auth.require_admin)])
def admin_email_template_save(dane: MailTemplateIn):
    """Zapis szablonu; istniejąca nazwa nadpisuje.

    Nadpisanie zamiast błędu „already exists": jedyny scenariusz, w którym ktoś
    zapisuje pod starą nazwą, to poprawka treści — i ma wtedy dostać poprawiony
    szablon, a nie listę z dwoma wpisami „follow-up" różniącymi się literówką.
    """
    nazwa = " ".join(dane.name.split())[:80]
    temat = " ".join(dane.subject.split())[:200]
    tekst = dane.body.strip()
    if not nazwa or not temat or not tekst:
        raise HTTPException(400, "Name, subject and message are all required")
    session = SessionLocal()
    try:
        t = (session.query(LeadMailTemplate)
             .filter(LeadMailTemplate.name == nazwa).one_or_none())
        if t is None:
            t = LeadMailTemplate(name=nazwa)
            session.add(t)
        t.subject, t.body = temat, tekst
        # Pusty nadawca to świadome „przy obu", nie brak danych — dlatego None,
        # a nie domyślne „ptf". Śmieć w polu → 400, jak przy wysyłce.
        # „tg" to szablon wiadomości na Telegram (okno w Clients) — nie jest
        # nadawcą maila, więc `_nadawca_z_pola` go nie zna; tu jest legalny.
        wybor = (dane.sender or "").strip().lower()
        t.sender = "tg" if wybor == "tg" else (_nadawca_z_pola(wybor, "ptf") if wybor else None)
        t.updated_at = datetime.now(timezone.utc)
        session.commit()
        return _szablon_json(t)
    finally:
        session.close()


@app.delete("/api/admin/email-templates/{tpl_id}",
            dependencies=[Depends(auth.require_admin)])
def admin_email_template_delete(tpl_id: int):
    session = SessionLocal()
    try:
        t = session.get(LeadMailTemplate, tpl_id)
        if not t:
            raise HTTPException(404, "Template not found")
        session.delete(t)
        session.commit()
        return {"ok": True, "id": tpl_id}
    finally:
        session.close()


@app.post("/api/admin/traders/{trader_id}/portal-invite",
          dependencies=[Depends(auth.require_admin)])
def admin_trader_portal_invite(trader_id: int, send: bool = True):
    """Zaproszenie do portalu — dla konta założonego ZA klienta.

    Pierwszy link do ustawienia hasła jedzie w mailu z poświadczeniami MT5, ale
    bywa, że klient odezwie się po tygodniu, gdy link już wygasł. Tu powstaje
    świeży 7-dniowy token; poprzedni i tak jest jednorazowy (odcisk hasła),
    więc nic nie trzeba unieważniać.

    Per trader, nie per lead: konto zakładają też granty i import wypłat,
    a taki klient wiersza leada nie ma wcale. `send=false` zwraca sam link
    BEZ maila — maile bywają w spamie albo giną (SMTP pada u nas po cichu),
    a wtedy jedyną drogą jest wkleić link klientowi na Telegramie z ręki.

    Celowo tylko dla `must_set_password`: klientowi, który już ustawił hasło,
    nie mamy prawa fundować „ustaw hasło od nowa" z panelu — od tego jest
    zwykły „forgot password" po jego stronie. Ta sama bramka broni linku:
    panel nigdy nie wygeneruje wejściówki na konto z żyjącym hasłem.
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        if not tr.must_set_password:
            raise HTTPException(400, "Client already set a password — "
                                     "point them to “Forgot password”")
        base = get_settings().app_base_url
        setup_url = (f"{base}/portal"
                     f"?reset={auth.make_setup_token(tr.id, tr.password_hash)}")
        if send:
            notify.send("portal_invite", tr.email,
                        {"name": tr.full_name or tr.email,
                         "setup_url": setup_url, "portal_url": f"{base}/portal"})
        telemetry.track("portal_invite", tr.id, sent=bool(send))
        # Ślad w historii leada, o ile lead istnieje — „czy myśmy mu to
        # wysłali?" pada tydzień później i musi mieć odpowiedź. Kopiowanie
        # też się liczy: link poszedł innym kanałem, ale poszedł.
        lead = (session.query(Lead)
                .filter(func.lower(Lead.email) == tr.email.lower()).one_or_none())
        if lead:
            _zdarzenie(session, lead.id,
                       "email" if send else "note",
                       "portal invite (set password)" if send
                       else "portal invite link copied",
                       actor="panel")
            session.commit()
        return {"ok": True, "email": tr.email, "setup_url": setup_url}
    finally:
        session.close()


class TraderMailIn(_WatekIn):
    subject: str
    body: str
    sender: str | None = None     # domyślnie "ptf" — klient zna platformę


class MailSendIn(_WatekIn):
    to: str
    subject: str
    body: str
    sender: str | None = None


def _nadawcy_odebranych(session, maile: set[str]) -> tuple[dict, dict]:
    """Kto z naszych napisał: klient (po mailu konta) i lead (po mailu zgłoszenia)."""
    maile = {m for m in maile if m}
    if not maile:
        return {}, {}
    traderzy = {t.email.lower(): t for t in session.query(Trader)
                .filter(func.lower(Trader.email).in_(maile)).all()}
    leady = {}
    for lead in (session.query(Lead).filter(func.lower(Lead.email).in_(maile))
                 .order_by(Lead.id.desc()).all()):
        leady.setdefault(lead.email.lower(), lead)
    return traderzy, leady


def _dopisz_nadawce(wiersz: dict, traderzy: dict, leady: dict) -> dict:
    """Dopasowanie po `person_email`: nadawca odebranego, odbiorca wysłanego."""
    klucz = wiersz.get("person_email") or wiersz.get("from_email")
    t, lead = traderzy.get(klucz), leady.get(klucz)
    wiersz["trader_id"] = t.id if t else None
    wiersz["trader_name"] = (t.full_name or t.email) if t else None
    wiersz["lead_id"] = lead.id if lead else None
    wiersz["lead_name"] = lead.name if lead else None
    return wiersz


@app.get("/api/admin/mail/inbox", dependencies=[Depends(auth.require_admin)])
def admin_mail_inbox(brand: str = "all"):
    """Maile ODEBRANE (Resend Receiving), z podziałem na platformę i landing.

    Czytane na żądanie z API Resenda (`app/inbox.py`); nadawca dopasowany do
    klienta i leada po mailu, żeby z listy dało się przejść do karty i odpisać
    spod właściwej marki.
    """
    from . import mail_forward
    if brand not in ("all", *inbox.MARKI):
        raise HTTPException(400, "brand must be all, ptf or fx")
    return {**_z_ludzmi(inbox.lista(brand)), "forward": mail_forward.ustawienia()}


class MailForwardIn(BaseModel):
    on: bool
    to: str = Field("", max_length=600)


@app.post("/api/admin/mail/forward", dependencies=[Depends(auth.require_admin)])
def admin_mail_forward(payload: MailForwardIn):
    """Włącznik kopii odebranych maili i adresy, na które idzie (po przecinku)."""
    from . import mail_forward
    lista = mail_forward.adresy(payload.to)
    if payload.to.strip() and not lista:
        raise HTTPException(400, "Enter a valid e-mail address.")
    if len(lista) > mail_forward.MAX_ADRESOW:
        raise HTTPException(400, f"Up to {mail_forward.MAX_ADRESOW} addresses.")
    if payload.on and not lista:
        raise HTTPException(400, "Add an address to forward to before turning forwarding on.")
    return mail_forward.zapisz_ustawienia(payload.on, payload.to)


def _z_ludzmi(dane: dict) -> dict:
    session = SessionLocal()
    try:
        traderzy, leady = _nadawcy_odebranych(session, {w["person_email"] for w in dane["items"]})
        dane["items"] = [_dopisz_nadawce(w, traderzy, leady) for w in dane["items"]]
        return dane
    finally:
        session.close()


def _jeden_z_resenda(email_id: str, k: int, *, wyslany: bool) -> dict:
    try:
        m = inbox.jeden(email_id, k, wyslany=wyslany)
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from None
    session = SessionLocal()
    try:
        traderzy, leady = _nadawcy_odebranych(session, {m["person_email"]})
        return _dopisz_nadawce(m, traderzy, leady)
    finally:
        session.close()


@app.get("/api/admin/mail/inbox/{email_id}", dependencies=[Depends(auth.require_admin)])
def admin_mail_inbox_one(email_id: str, k: int = 0):
    return _jeden_z_resenda(email_id, k, wyslany=False)


@app.get("/api/admin/mail/sent", dependencies=[Depends(auth.require_admin)])
def admin_mail_sent(brand: str = "all"):
    """Maile WYSŁANE przez Resenda (spod Forex Passing: ręczne z panelu i
    automaty do leadów) ze statusem doręczenia. Maile platformy idą przez
    SMTP i są w `/api/admin/mail-log` — panel skleja obie listy."""
    if brand not in ("all", *inbox.MARKI):
        raise HTTPException(400, "brand must be all, ptf or fx")
    return _z_ludzmi(inbox.wyslane(brand))


@app.get("/api/admin/mail/sent/{email_id}", dependencies=[Depends(auth.require_admin)])
def admin_mail_sent_one(email_id: str, k: int = 0):
    return _jeden_z_resenda(email_id, k, wyslany=True)


@app.get("/api/admin/mail/senders", dependencies=[Depends(auth.require_admin)])
def admin_mail_senders():
    """Którymi nadawcami da się dziś wysłać — dla selektora w oknie maila.

    Osobno od `/api/stats`, bo okno otwiera się dziesiątki razy dziennie, a
    tamten endpoint liczy pół panelu. `missing` nazywa zmienne po imieniu, żeby
    wyszarzona opcja mówiła, CO ustawić, a nie tylko że nie można.
    """
    return {"ptf": {"label": settings.site_name, "ready": not notify.czego_brakuje(),
                    "missing": notify.czego_brakuje()},
            "fx": {"label": lead_mail.MARKA, "ready": lead_mail.nadawca_gotowy(),
                   "missing": lead_mail.czego_brakuje_nadawcy()}}


@app.post("/api/admin/mail/send", dependencies=[Depends(auth.require_admin)])
def admin_mail_send(dane: MailSendIn):
    """Mail z zakładki Mail na DOWOLNY adres — ta sama wysyłka co przy kliencie
    i leadzie, tylko odbiorca wpisany z ręki.

    Adres jest dopasowywany do klienta i leada po e-mailu, żeby historia się nie
    gubiła: mail do „abdu@…" wpisany ręcznie ma zostawić ten sam ślad, co mail
    wysłany z karty tego samego człowieka. Bez dopasowania zostaje sam wpis w
    dzienniku wysyłek — to wystarczy dla adresu, którego w bazie nie ma.
    """
    email = (dane.to or "").strip().lower()
    if not _EMAIL_RX.fullmatch(email):
        raise HTTPException(400, "Enter a valid e-mail address")
    temat = " ".join(dane.subject.split())
    tekst = dane.body.strip()
    if not temat or not tekst:
        raise HTTPException(400, "Subject and message are both required")
    nadawca = _nadawca_z_pola(dane.sender, "ptf")
    session = SessionLocal()
    try:
        trader = session.query(Trader).filter(func.lower(Trader.email) == email).first()
        lead = session.query(Lead).filter(func.lower(Lead.email) == email).first()
        _wyslij_z_panelu(session, sender=nadawca, email=email, temat=temat,
                         tekst=tekst, trader=trader, lead=lead,
                         watek=_naglowki_watku(dane))
        session.commit()
        return {"ok": True, "email": email, "sender": nadawca,
                "trader_id": trader.id if trader else None,
                "lead_id": lead.id if lead else None}
    finally:
        session.close()


def _slad_w_historii(session, tr: Trader, rodzaj: str, opis: str) -> None:
    """Dopisz zdarzenie do historii leada, o ile ten klient jakiegoś leada ma.

    Klient z własnej rejestracji leada nie ma wcale i mieć nie musi — ślad po
    mailu zostaje wtedy w dzienniku wysyłek i w telemetrii. Wiersz leada to
    tylko drugie, wygodniejsze miejsce dla tych, którzy przyszli z formularza.
    """
    lead = (session.query(Lead)
            .filter(func.lower(Lead.email) == tr.email.lower()).one_or_none())
    if lead:
        _zdarzenie(session, lead.id, rodzaj, opis, actor="panel")


@app.post("/api/admin/traders/{trader_id}/email",
          dependencies=[Depends(auth.require_admin)])
def admin_trader_email(trader_id: int, dane: TraderMailIn):
    """Mail do KLIENTA z treścią napisaną w panelu, z adresu platformy.

    Odpowiednik `/api/admin/leads/{id}/email-custom`, ale dla drugiej strony
    domu: tamten idzie do leada pod marką landingu, ten do zarejestrowanego
    klienta pod marką portalu — tą samą, która wysłała mu poświadczenia
    i link do hasła. Do dziś jedyną drogą do klienta z panelu były automaty,
    więc „nie mogę znaleźć linku" kończyło się prywatną skrzynką właściciela,
    czyli poza wszelkim dziennikiem.

    Wysyłka idzie SYNCHRONICZNIE (`send_now`), nie w tle jak automaty: człowiek
    przy przycisku ma zobaczyć porażkę SMTP od razu, a nie dowiedzieć się o niej
    z dziennika dwa dni później.
    """
    temat = " ".join(dane.subject.split())
    tekst = dane.body.strip()
    if not temat or not tekst:
        raise HTTPException(400, "Subject and message are both required")
    nadawca = _nadawca_z_pola(dane.sender, "ptf")
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        _wyslij_z_panelu(session, sender=nadawca, email=tr.email, temat=temat,
                         tekst=tekst, trader=tr, watek=_naglowki_watku(dane))
        session.commit()
        return {"ok": True, "email": tr.email, "subject": temat, "sender": nadawca}
    finally:
        session.close()


@app.get("/api/admin/traders/{trader_id}/insights",
         dependencies=[Depends(auth.require_admin)])
def admin_trader_insights(trader_id: int):
    """Update o kontach klienta z prawdziwych liczb — pod wiadomość na Telegram.

    Układ jak „Weekly update" z maila (Where it stands / What we did / What's
    next), ale liczby wstawia serwer z metryk reguł, księgi transakcji i wypłat,
    zamiast zostawiać nawiasy do ręcznego uzupełnienia. `variants` to wszystkie
    ujęcia tej samej treści — panel losuje jedno i ma „Another wording".
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        # Link do desku właściwego dla lejka (free ma swój) — pod wersję mailową.
        lead = origin.leady_po_mailu(session, [tr]).get(tr.id)
        free = bool(lead) and _desk_leada(lead.source) == "free"
        return insights.dla_tradera(session, tr.id, tr.full_name,
                                    settings.telegram_url_desku(free)).json()
    finally:
        session.close()


class TelegramNoteIn(BaseModel):
    text: str
    handle: str | None = None


@app.post("/api/admin/traders/{trader_id}/telegram-note",
          dependencies=[Depends(auth.require_admin)])
def admin_trader_telegram_note(trader_id: int, dane: TelegramNoteIn):
    """Ślad po wiadomości na Telegramie wysłanej Z RĘKI z konta admina.

    Panel nie wysyła nic sam — otwiera czat z gotowym tekstem, a „wyślij"
    naciska człowiek w swojej aplikacji, z konta, na którym jest zalogowany.
    Automat piszący z konta użytkownika to dokładnie to, za co Telegram
    zamraża konta (i za co padło poprzednie). Ten endpoint tylko zapisuje,
    CO poszło i DO KOGO: zdarzenie `telegram` w historii leada (gdy lead
    jest), telemetria klienta, a lead `new` przechodzi na `messaged`.
    """
    tekst = " ".join(dane.text.split())
    if not tekst:
        raise HTTPException(400, "Message is empty")
    uchwyt = (dane.handle or "").strip().lstrip("@")[:60]
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        lead = (session.query(Lead)
                .filter(func.lower(Lead.email) == (tr.email or "").lower()).first())
        telemetry.track("admin_telegram", tr.id, handle=uchwyt, chars=len(tekst))
        if lead is not None:
            _zdarzenie(session, lead.id, "telegram",
                       f"@{uchwyt}: {tekst}"[:200] if uchwyt else tekst[:200], "panel",
                       payload=json.dumps({"body": tekst, "handle": uchwyt}, ensure_ascii=False))
            if uchwyt and not lead.telegram:
                lead.telegram = uchwyt
            if lead.status == "new":
                _zapisz_status(session, lead, "messaged", actor="panel")
        session.commit()
        return {"ok": True, "lead_id": lead.id if lead else None, "handle": uchwyt}
    finally:
        session.close()


@app.post("/api/admin/leads/{lead_id}/telegram-note",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_telegram_note(lead_id: int, dane: TelegramNoteIn):
    """Ślad po wiadomości na Telegramie z przycisku „Message" w Leads.

    Jak przy kliencie: panel nic nie wysyła sam, tylko zapisuje, co poszło
    i do kogo. Status — tylko przy pierwszym kontakcie z niczyim leadem
    (`_pierwszy_kontakt`), i tylko wtedy idzie powiadomienie „messaged".
    """
    tekst = " ".join(dane.text.split())
    if not tekst:
        raise HTTPException(400, "Message is empty")
    uchwyt = (dane.handle or "").strip().lstrip("@")[:60]
    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        _zdarzenie(session, lead.id, "telegram",
                   f"@{uchwyt}: {tekst}"[:200] if uchwyt else tekst[:200], "panel",
                   payload=json.dumps({"body": tekst, "handle": uchwyt}, ensure_ascii=False))
        if uchwyt and not lead.telegram:
            lead.telegram = uchwyt
        oznaczony = _pierwszy_kontakt(session, lead, "panel")
        session.commit()
        wynik = {"ok": True, "id": lead.id, "status": lead.status, "marked": oznaczony,
                 "handle": uchwyt}
        kto = lead.name or lead.email
    finally:
        session.close()
    if oznaczony:
        _lead_push(lead_id, "Panel: marked messaged", kto)
    return wynik


@app.post("/api/admin/traders/{trader_id}/password-reset",
          dependencies=[Depends(auth.require_admin)])
def admin_trader_password_reset(trader_id: int):
    """Ten sam mail, który klient dostaje po kliknięciu „Forgot password".

    Konto z nieodebranym hasłem obsługuje `portal-invite` (link na 7 dni) —
    tu chodzi o kogoś, kto hasło KIEDYŚ ustawił i dziś go nie ma. Panel nadal
    nie generuje wejściówki do ręki: godzinny link leci wyłącznie na adres
    klienta, więc admin zyskuje tyle, że ma czym odblokować rozmowę, a nie
    dostęp do cudzego konta.
    """
    session = SessionLocal()
    try:
        tr = session.get(Trader, trader_id)
        if not tr:
            raise HTTPException(404, "Trader not found")
        if tr.must_set_password:
            raise HTTPException(400, "This client never set a password — "
                                     "send the portal invite instead")
        base = get_settings().app_base_url
        reset_url = (f"{base}/portal"
                     f"?reset={auth.make_reset_token(tr.id, tr.password_hash)}")
        blad = notify.send_now("password_reset", tr.email,
                               {"name": tr.full_name or tr.email,
                                "reset_url": reset_url})
        if blad:
            raise HTTPException(400, blad)
        telemetry.track("password_reset_sent", tr.id, actor="panel")
        _slad_w_historii(session, tr, "email", "password reset link")
        session.commit()
        return {"ok": True, "email": tr.email}
    finally:
        session.close()


class LeadReminderIn(BaseModel):
    text: str
    # Termin idzie albo w dniach od teraz (tak działają szablony w panelu),
    # albo datą z kalendarza. Dni wygrywają, bo to jedyna droga z jednym klikiem.
    due_in_days: int | None = None
    due_at: str | None = None
    repeat_days: int | None = None


@app.post("/api/admin/leads/{lead_id}/reminders",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_reminder_create(lead_id: int, payload: LeadReminderIn):
    """Zaplanowanie kontaktu: „odezwij się do tego człowieka wtedy i o tym".

    Wiadomość poleci na czat DZIAŁU, nie do leada — landing, przez który
    przyszedł, jest osobną marką i mail stąd powiedziałby mu, że to jedna firma.
    """
    tresc = (payload.text or "").strip()
    if not tresc:
        raise HTTPException(400, "Reminder text is required")
    if payload.due_in_days is None and not payload.due_at:
        raise HTTPException(400, "Reminder needs a date")
    if payload.repeat_days is not None and payload.repeat_days < 1:
        raise HTTPException(400, "repeat_days must be at least 1")

    if payload.due_in_days is not None:
        kiedy = datetime.now(timezone.utc) + timedelta(days=max(0, payload.due_in_days))
    else:
        try:
            kiedy = datetime.fromisoformat(payload.due_at.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(400, "Invalid date")
        if kiedy.tzinfo is None:
            kiedy = kiedy.replace(tzinfo=timezone.utc)

    session = SessionLocal()
    try:
        lead = session.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404, "Lead not found")
        r = LeadReminder(lead_id=lead.id, text=tresc[:500], due_at=kiedy,
                         repeat_days=payload.repeat_days, kind="manual",
                         created_by="panel")
        session.add(r)
        session.commit()
        return {"id": r.id, "due_at": r.due_at.isoformat(), "text": r.text,
                "repeat_days": r.repeat_days, "active": r.active, "sent_count": 0,
                "kind": r.kind, "created_by": r.created_by, "last_sent_at": None}
    finally:
        session.close()


@app.post("/api/admin/leads/{lead_id}/reminders/{reminder_id}/cancel",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_reminder_cancel(lead_id: int, reminder_id: int):
    """Wyłączenie przypomnienia. Wiersz ZOSTAJE — przy cyklicznym widać potem,
    ile razy poszło, zanim ktoś go zamknął."""
    session = SessionLocal()
    try:
        r = session.get(LeadReminder, reminder_id)
        if not r or r.lead_id != lead_id:
            raise HTTPException(404, "Reminder not found")
        r.active = False
        session.commit()
        return {"id": r.id, "active": False}
    finally:
        session.close()


@app.post("/api/admin/leads/{lead_id}/reminders/{reminder_id}/reactivate",
          dependencies=[Depends(auth.require_admin)])
def admin_lead_reminder_reactivate(lead_id: int, reminder_id: int):
    """Odwrotność cancel — pod Undo w panelu. Cancel niczego nie kasuje, więc
    wraca TEN SAM wiersz, z licznikiem wysyłek i terminem."""
    session = SessionLocal()
    try:
        r = session.get(LeadReminder, reminder_id)
        if not r or r.lead_id != lead_id:
            raise HTTPException(404, "Reminder not found")
        r.active = True
        session.commit()
        return {"id": r.id, "active": True}
    finally:
        session.close()


# Co z tego, co przysyła dostawca poczty, w ogóle zmienia wiedzę działu.
# Otwarcia i kliknięcia świadomie POMINIĘTE: piksel śledzący kłamie w obie
# strony (klient pocztowy pobiera go bez człowieka, a wyłączone obrazki chowają
# tego, kto przeczytał), więc „otwarł" nie jest faktem, na którym można oprzeć
# rozmowę. Tu ma być tylko to, co twarde: doszło albo nie doszło.
_BREVO_ZDARZENIA = {
    "delivered": "delivered",
    "soft_bounce": "soft bounce",
    "hard_bounce": "hard bounce",
    "blocked": "blocked",
    "invalid_email": "invalid address",
    "spam": "marked as spam",
    "error": "provider error",
}


@app.post("/api/mail/inbound")
async def mail_inbound_webhook(request: Request):
    """Webhook Resenda `email.received` → kopia maila na `MAIL_FORWARD_TO`.

    Bez sekretu: z ciała bierzemy tylko ID, treść `mail_forward` pobiera
    własnym kluczem, a powtórkę blokuje dziennik. 502 tylko przy błędzie,
    który warto ponowić — Resend wtedy spróbuje jeszcze raz.
    """
    from . import mail_forward
    try:
        dane = await request.json() or {}
    except Exception:  # noqa: BLE001 — śmieci w ciele: nie ma czego ponawiać
        return {"ok": True}
    if dane.get("type") != "email.received":
        return {"ok": True}
    d = dane.get("data") or {}
    ok, opis = await run_in_threadpool(
        mail_forward.przekaz, str(d.get("email_id") or d.get("id") or ""))
    if not ok:
        return JSONResponse({"ok": False, "error": opis}, status_code=502)
    return {"ok": True, "status": opis}


@app.post("/api/brevo/webhook")
async def brevo_webhook(request: Request, token: str = ""):
    """Co dostawca poczty zrobił z mailem do leada — prosto do jego historii.

    Bez tego panel pokazuje „E-mail sent" w chwili oddania listu do Brevo i nic
    poza tym: mail odbity od nieistniejącej skrzynki wygląda w historii tak samo
    jak doręczony, a dział czeka na odpowiedź, która nie ma prawa przyjść.

    Sekret siedzi w ADRESIE, nie w nagłówku. To nie jest wygoda — Brevo nie
    podpisuje wywołań (żadnego HMAC-a) i nie pozwala dopiąć własnego nagłówka,
    więc nieodgadywalny adres jest jedyną kontrolą, jaka istnieje. Wchodzi za to
    do logów dostępowych hostingu; przy rotacji sekretów traktować jak jawny.

    Zawsze 200, tak jak przy Telegramie: na błąd Brevo ponawia, a zdarzenia,
    którego nie umiemy przypiąć, nie umiemy przypiąć też za piątym razem.
    """
    sekret = settings.brevo_webhook_secret
    if not sekret or not secrets.compare_digest(token, sekret):
        raise HTTPException(401, "Unauthorized")

    dane = await request.json() or {}
    opis = _BREVO_ZDARZENIA.get(str(dane.get("event") or ""))
    if not opis:
        return {"ok": True}
    powod = str(dane.get("reason") or "").strip()
    # Ucięcie TU, a nie dopiero w `_zdarzenie`: niżej ten sam tekst służy za
    # klucz deduplikacji, więc musi być dokładnie tym, co trafia do bazy.
    opis = (f"{opis}: {powod}" if powod else opis)[:200]
    adres = str(dane.get("email") or "").strip().lower()
    temat = str(dane.get("subject") or "").strip()

    session = SessionLocal()
    try:
        lead = session.query(Lead).filter(Lead.email == adres).one_or_none()
        if lead is None:
            return {"ok": True}
        # Dopasowanie po TEMACIE, nie po samym adresie. Tym samym kontem Brevo
        # wychodzą maile do traderów z `notify.py`, a jeden człowiek bywa
        # jednocześnie leadem i traderem — bez tego warunku potwierdzenie
        # zamówienia zapisałoby się jako doręczenie maila do leada. Temat
        # porównujemy z tym, co ZAPISALIŚMY przy wysyłce, więc przepisanie
        # treści maila niczego tu nie psuje; lista jest z definicji krótka,
        # bo mail do leada idzie raz.
        nasze = {z.detail for z in session.query(LeadEvent).filter(
            LeadEvent.lead_id == lead.id, LeadEvent.kind == "email").all()}
        if temat not in nasze:
            return {"ok": True}
        # Brevo ponawia wywołania i potrafi przysłać ten sam wynik kilka razy.
        # Dedup po treści wpisu, ALE tylko od ostatniej wysyłki: panel wysyła
        # do leada kolejne maile, a „delivered: sent" brzmi za każdym razem
        # identycznie — dedup po samej treści połykał wynik każdego maila poza
        # pierwszym i historia wyglądała, jakby Brevo zamilkło. Retry Brevo
        # zawsze przychodzi PO naszym wpisie z wysyłki, więc granica „nowszy
        # niż ostatni kind=email" odsiewa retry, nie kolejne maile.
        ostatnia_wysylka = (session.query(func.max(LeadEvent.created_at))
                            .filter(LeadEvent.lead_id == lead.id,
                                    LeadEvent.kind == "email").scalar())
        if session.query(LeadEvent).filter(
                LeadEvent.lead_id == lead.id, LeadEvent.kind == "delivery",
                LeadEvent.detail == opis,
                LeadEvent.created_at >= ostatnia_wysylka).first():
            return {"ok": True}
        _zdarzenie(session, lead.id, "delivery", opis, actor="brevo")
        session.commit()
    finally:
        session.close()
    return {"ok": True}


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request,
                           x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    """Kliknięcie przycisku pod alertem o leadzie.

    Adres webhooka zna każdy, kto podejrzy ruch bota, więc jedyną kontrolą jest
    sekret, który Telegram odsyła w nagłówku przy każdym update (parametr
    `secret_token` w setWebhook). Bez ustawionego sekretu endpoint nie działa
    wcale — otwarty przyjmowałby zmiany statusów od kogokolwiek.

    Zawsze odpowiada 200: przy błędzie Telegram ponawia update'y i zapętliłby
    się na wiadomości, której i tak nie umiemy obsłużyć.
    """
    # Każdy bot ma w Telegramie własne `setWebhook`, więc i własny sekret.
    # Przyjmujemy każdy ze skonfigurowanych: adres jest jeden, a rozróżnienie,
    # KTÓRYM botem odpowiedzieć, i tak bierze się z czatu w treści update'u,
    # nie z sekretu. `compare_digest` na każdym z osobna, żeby porównanie
    # zostało stałoczasowe.
    # Sekret mówi nie tylko „wpuścić", ale też KTÓRY bot to przysłał — a to
    # jedyne, po czym da się rozpoznać nadawcę prywatnej wiadomości. Przy karcie
    # na kanale wystarczy czat z treści update'u, ale `/start` przychodzi z DM-u,
    # gdzie czat to id człowieka, identyczne u każdego bota.
    boty = [(settings.telegram_webhook_secret, settings.telegram_bot_token),
            (settings.telegram_free_leads_webhook_secret,
             settings.telegram_free_leads_bot_token),
            (settings.telegram_leads_webhook_secret,
             settings.telegram_leads_bot_token)] + tgpanel.boty_webhooka()
    podany = x_telegram_bot_api_secret_token or ""
    token_bota = next((tok for sek, tok in boty
                       if sek and secrets.compare_digest(podany, sek)), None)
    if token_bota is None:
        raise HTTPException(401, "Unauthorized")

    update = await request.json()
    if (update or {}).get("callback_query"):
        return _telegram_przycisk(update["callback_query"])
    # Lustra kanałów (panel Telegram): nowy post i edycja na kanale źródłowym
    # idą do kolejki kopii ZANIM cokolwiek innego przechwyci update — post
    # będący odpowiedzią poszedłby niżej do notatek i lustro by go zgubiło.
    if (update or {}).get("edited_channel_post"):
        _tgpanel_z_kanalu(update["edited_channel_post"], token_bota, edycja=True)
        return {"ok": True}
    if (update or {}).get("channel_post"):
        _tgpanel_z_kanalu(update["channel_post"], token_bota)
    # Kanał oddaje posty jako `channel_post`, prywatny czat jako `message`.
    # Z prywatnego czatu interesuje nas parowanie konta (`/start <kod>`),
    # z obu — odpowiedź na alert, czyli notatka z rozmowy.
    wiadomosc = (update or {}).get("channel_post") or (update or {}).get("message") or {}
    if ((wiadomosc.get("chat") or {}).get("type") == "private"
            and str(wiadomosc.get("text") or "").startswith("/start")):
        return _telegram_start(wiadomosc, token_bota)
    if wiadomosc.get("reply_to_message"):
        return _telegram_notatka(wiadomosc)
    # Nowy post na obserwowanym kanale — Reach BOT dokupuje pod nim zasięg.
    # Telegram przysyła te update'y tylko z kanałów, w których bot jest
    # administratorem; reszta i tak odpada na liście kanałów.
    if (update or {}).get("channel_post"):
        return {"ok": True, "reach": _reach_z_kanalu(update["channel_post"])}
    return {"ok": True}


def _tgpanel_z_kanalu(post: dict, token_bota: str, *, edycja: bool = False) -> None:
    """Best-effort jak Reach: webhook MUSI oddać 2xx, inaczej Telegram ponawia."""
    session = SessionLocal()
    try:
        if edycja:
            tgpanel.edycja_z_kanalu(session, post, token_bota)
        else:
            tgpanel.z_kanalu(session, post)
    except Exception as e:  # pragma: no cover - baza
        session.rollback()
        print(f"[tgpanel] post z kanału nieobsłużony: {e}")
    finally:
        session.close()


def _tgpanel_tick(skok: int = tgpanel.SKOK_MAX) -> dict:
    session = SessionLocal()
    try:
        return tgpanel.tick(session, skok=skok)
    finally:
        session.close()


def _tgpanel_tick_z_ruchu() -> dict:
    """Z ruchu strony mniej prób na przebieg: to dzieje się przed odpowiedzią
    landingowi, a dziury w numeracji i tak dogoni następny przebieg albo cron."""
    return _tgpanel_tick(skok=4)


def _reach_z_kanalu(post: dict) -> dict:
    """Best-effort: webhook MUSI oddać 2xx, inaczej Telegram ponawia w kółko."""
    session = SessionLocal()
    try:
        return reach.z_kanalu(session, post)
    except Exception as e:  # pragma: no cover - sieć/baza
        print(f"[reach] post z kanału nieobsłużony: {e}")
        return {"error": str(e)}
    finally:
        session.close()


def _telegram_start(wiadomosc: dict, token_bota: str | None = None) -> dict:
    """`/start <kod>` w DM z botem — sparowanie konta admina z Telegramem.

    Kod wydaje panel (POST /api/me/telegram-link). Od sparowania kliknięcia
    przycisków na kanale LEADS podpisują się mailem konta („bartek@s")
    zamiast imieniem z Telegrama, które bywa niejednoznaczne (dwóch Bartków).
    Jedno konto Telegram wskazuje najwyżej jednego admina — ponowne parowanie
    przepina, nie dokleja."""
    czat = str((wiadomosc.get("chat") or {}).get("id") or "")
    uid = str((wiadomosc.get("from") or {}).get("id") or "")
    czesci = str(wiadomosc.get("text") or "").split(maxsplit=1)
    kod = czesci[1].strip().upper() if len(czesci) > 1 else ""
    if not (czat and uid and kod):
        if czat:
            telegram.send_dm(czat, "Send /start <code> — you will find the code "
                                   "in the admin panel, under Settings → Notifications.",
                             token=token_bota)
        return {"ok": True}
    session = SessionLocal()
    try:
        tr = (session.query(Trader)
              .filter(Trader.telegram_link_code == kod, Trader.is_admin.is_(True))
              .one_or_none())
        if not tr:
            session.close()
            telegram.send_dm(czat, "Unknown or already used code. "
                                   "Generate a fresh one in the panel and try again.",
                             token=token_bota)
            return {"ok": True}
        for inny in session.query(Trader).filter(Trader.telegram_user_id == uid).all():
            inny.telegram_user_id = None
            inny.telegram_username = None
        tr.telegram_user_id = uid
        # Nick do panelu: po nim widać, KTÓRE konto Telegram się podpięło.
        nadawca = wiadomosc.get("from") or {}
        tr.telegram_username = (("@" + nadawca["username"]) if nadawca.get("username")
                                else (nadawca.get("first_name") or ""))[:40] or None
        tr.telegram_link_code = None
        session.commit()
        email = tr.email
        nick = tr.telegram_username or email
    finally:
        session.close()
    _PODPISY_TG["t"] = 0.0      # nowy nick widoczny na kartach od razu
    telegram.send_dm(czat, f"Linked to the panel account {email}. On the LEADS channels "
                           f"your clicks show as {nick}.", token=token_bota)
    return {"ok": True}


def _wykonaj_akcje(session, lead: Lead, akcja: str, kto: str) -> tuple[str, bool]:
    """Kliknięcie w przycisk. Zwraca `(tekst dymka, czy coś się zmieniło)`.

    Dymek to jedyna informacja zwrotna klikającego, więc wraca stąd ZAWSZE —
    także przy odmowie. Bez niego Telegram kręci kółkiem przez minutę i człowiek
    klika drugi raz, bo nie wie, czy pierwszy raz się liczył.
    """
    teraz = datetime.now(timezone.utc)

    if akcja == "claim":
        if lead.owner == kto:
            return "Już to masz", False
        # Przejęcie przechodzi zawsze, także spod kogoś. Kanał czyta wyłącznie
        # zespół, więc nie ma tu przed kim bronić leada — a blokada kosztowała
        # dokładnie tyle, ile trwało czekanie, aż nieobecny właściciel kliknie
        # „oddaję". Kto go miał, zostaje w historii, więc przejęcie nie jest
        # ciche, tylko po prostu nie wymaga niczyjej zgody.
        poprzedni = lead.owner
        lead.owner, lead.owner_at, lead.updated_at = kto, teraz, teraz
        _zdarzenie(session, lead.id, "claim",
                   f"taken by {kto}" + (f" from {poprzedni}" if poprzedni else ""),
                   actor=f"telegram:{kto}")
        return (f"Przejęte od {_podpis_tg(poprzedni)}" if poprzedni else "Twój — pisz"), True

    if akcja == "release":
        if not lead.owner:
            return "Nikt tego nie ma", False
        if lead.owner != kto:
            return f"To lead, którego wziął {_podpis_tg(lead.owner)}", False
        lead.owner, lead.owner_at, lead.updated_at = None, None, teraz
        _zdarzenie(session, lead.id, "claim", f"released by {kto}", actor=f"telegram:{kto}")
        return "Oddane — wraca do puli", True

    if akcja.startswith("tier_"):
        nowa = akcja[len("tier_"):]
        if nowa not in ("high", "warm", "cold"):
            return "Nieznana ocena", False
        if lead.tier == nowa:
            return f"Ocena już stoi na {nowa}", False
        # Ocena z ankiety zostaje w historii jako „high → cold": punktowała
        # deklaracje sprzed telefonu i to, że się rozjechała, jest informacją
        # o formularzu, nie tylko o tym leadzie.
        poprzednia = lead.tier or "—"
        lead.tier, lead.updated_at = nowa, teraz
        _zdarzenie(session, lead.id, "tier", f"{poprzednia} → {nowa}", actor=f"telegram:{kto}")
        return f"Ocena: {nowa}", True

    if akcja.startswith("why_"):
        kod = akcja[len("why_"):]
        if kod not in LOST_REASONS:
            return "Nieznany powód", False
        # Powód bez przegranej to wpis, którego raport nie ma gdzie policzyć.
        # Zdarza się realnie: ktoś klika stary alert, na którym lead stał na
        # „odpada", a w międzyczasie odpisał i wrócił do gry.
        if lead.status not in LEAD_LOST_STATUSES:
            return "Ten lead nie jest odrzucony", False
        if lead.lost_reason == kod:
            return "Ten powód już stoi", False
        lead.lost_reason, lead.updated_at = kod, teraz
        _zdarzenie(session, lead.id, "status", f"lost: {kod}",
                   actor=f"telegram:{kto}")
        return f"Powód: {_ETYKIETY_POWODU.get(kod, kod)}", True

    if akcja in LEAD_STATUSES:
        # Kto klika status na niczyim leadzie, ten go bierze. Alerty sprzed tej
        # zmiany mają pod sobą stare przyciski i bez tego zostawałyby na zawsze
        # bez właściciela.
        wzieto = False
        if not lead.owner:
            lead.owner, lead.owner_at = kto, teraz
            _zdarzenie(session, lead.id, "claim", f"taken by {kto}", actor=f"telegram:{kto}")
            wzieto = True
        poprzedni = lead.status
        _zapisz_status(session, lead, akcja, actor=f"telegram:{kto}")
        # „Napisaliśmy" do kogoś, kto nie podał handle'a, jest deklaracją bez
        # pokrycia: nie ma dokąd napisać. Wtedy — i tylko wtedy — idzie SMS
        # z linkiem z powrotem do Telegrama. Kto handle podał, dostaje
        # wiadomość tam, a SMS zostaje pod ręcznym przyciskiem w panelu.
        # Warunek brzmi „status WŁAŚNIE się zmienił", a nie „stoi na messaged",
        # i to jest tu istotne: wywołujący commituje tylko przy zmianie, więc
        # ponowny klik w ten sam przycisk wysłałby SMS-a, którego zapis o wysyłce
        # nie miałby czym trafić do bazy — i tak w kółko, na koszt konta Twilio.
        # Powód odmowy ląduje w DYMKU, nie w logu: klikający ma się dowiedzieć,
        # że do tego człowieka nic nie poszło. Inaczej zostaje w przekonaniu,
        # że kontakt nastąpił, i lead cicho umiera w „messaged".
        dopisek = ""
        if (akcja == "messaged" and poprzedni != "messaged"
                and lead.status == "messaged" and not lead.telegram):
            dopisek = _kontakt_zastepczy(session, lead, f"telegram:{kto}")
        etykieta = _ETYKIETY_STATUSU.get(akcja, akcja)
        return (f"Zapisano: {etykieta}" + (f" · {dopisek}" if dopisek else ""),
                wzieto or lead.status != poprzedni)

    return "Nieznany przycisk", False


def _czat_callbacku(cb: dict) -> str:
    """Czat, w którym wisi klikana karta — stąd wiadomo, który bot ma odpowiedzieć.

    `callback_query_id` jest ważny wyłącznie dla bota, który dostał kliknięcie,
    więc odpowiedź cudzym tokenem zostawia klikającemu kręcące się kółko.
    """
    return str(((cb.get("message") or {}).get("chat") or {}).get("id") or "")


_PODPISY_TG: dict = {"t": 0.0, "mapa": {}}


def _podpis_tg(kto: str | None) -> str:
    """Jak pokazać człowieka NA KANALE: nick Telegrama admina zamiast maila konta.

    `lead.owner` zostaje mailem konta, bo po nim panel rozpoznaje „moje" leady
    i przejęcia. Na karcie w Telegramie dział zna się jednak po nickach —
    sparowany admin (`telegram_username`) wychodzi tam jako swój @nick, a cała
    reszta (niesparowani, stare wpisy) tak, jak jest zapisana. Mapa z bazy
    trzymana minutę: karta przepisuje się przy każdym kliknięciu."""
    kto = kto or ""
    if "@" not in kto or kto.startswith("@"):
        return kto
    if time.monotonic() - _PODPISY_TG["t"] > 60:
        session = SessionLocal()
        try:
            _PODPISY_TG["mapa"] = {
                (email or "").lower(): nick for email, nick in
                session.query(Trader.email, Trader.telegram_username)
                .filter(Trader.is_admin.is_(True), Trader.telegram_username.isnot(None)).all()
                if nick}
        except Exception as e:  # pragma: no cover - baza
            print(f"[telegram] podpisy adminów nieczytelne: {e}")
        finally:
            session.close()
        _PODPISY_TG["t"] = time.monotonic()
    return _PODPISY_TG["mapa"].get(kto.lower()) or kto


def _telegram_przycisk(cb: dict) -> dict:
    czesci = str(cb.get("data") or "").split(":")
    if len(czesci) != 3 or czesci[0] != "lead":
        return {"ok": True}
    _, surowe_id, akcja = czesci
    dane_od = cb.get("from") or {}
    # Niesparowany klikający podpisuje się @nickiem z Telegrama, a dopiero bez
    # nicka imieniem — imię bywa niejednoznaczne (dwóch Bartków).
    kto = (("@" + dane_od["username"]) if dane_od.get("username")
           else (dane_od.get("first_name") or "?"))[:60]

    session = SessionLocal()
    try:
        # Sparowane konto podpisuje się mailem admina; niesparowane zostaje
        # przy imieniu z Telegrama (fallback, nie błąd — parowanie jest opt-in).
        uid = str(dane_od.get("id") or "")
        if uid:
            sparowany = (session.query(Trader.email)
                         .filter(Trader.telegram_user_id == uid).first())
            if sparowany:
                kto = sparowany[0][:60]
        lead = session.get(Lead, int(surowe_id)) if surowe_id.isdigit() else None
        if not lead:
            telegram.answer_callback(cb.get("id", ""), "Nie znaleziono leada",
                                     chat_id=_czat_callbacku(cb))
            return {"ok": True}
        dymek, zmiana = _wykonaj_akcje(session, lead, akcja, kto)
        # Karta sprzed kolumny `tg_chat_id` dopisuje sobie czat przy pierwszym
        # kliknięciu. Tylko tutaj: callback niesie id leada, więc czat, w którym
        # wisi jego karta, jest pewny — przy notatce byłby zgadywany po numerze
        # wiadomości, a ten potrafi się powtórzyć między czatami.
        czat_karty = str(((cb.get("message") or {}).get("chat") or {}).get("id") or "")
        uzupelniono = bool(czat_karty) and not lead.tg_chat_id
        if uzupelniono:
            lead.tg_chat_id = czat_karty
        # `zmiana` zostaje nietknięta: mówi, czy klikający coś zmienił, i to ona
        # decyduje o przepisaniu karty i pushu do reszty. Dopisany czat nie jest
        # niczyim kliknięciem i nie ma prawa wysłać powiadomienia.
        if zmiana or uzupelniono:
            session.commit()
        tekst, klawiatura = _stan_wiadomosci(lead)
        lead_id, kogo = lead.id, (lead.name or lead.email)
    finally:
        session.close()

    telegram.answer_callback(cb.get("id", ""), dymek, chat_id=_czat_callbacku(cb))
    if not zmiana:
        return {"ok": True}          # odmowa albo kliknięcie w to samo drugi raz
    wiadomosc = cb.get("message") or {}
    czat = str((wiadomosc.get("chat") or {}).get("id") or "")
    if czat and wiadomosc.get("message_id"):
        telegram.edit_lead_message(czat, wiadomosc["message_id"], tekst, keyboard=klawiatura)
    # Reszta zespołu dowiaduje się z telefonu, kto co zrobił z leadem. Klikający
    # też to dostanie (imię z Telegrama nie mapuje się na konto w panelu, więc
    # nie ma go jak wykluczyć) — tag `lead-<id>` skleja to w jedno powiadomienie.
    opisy = {"claim": "took the lead", "release": "released the lead"}
    if akcja.startswith("tier_"):
        opis = f"grade → {akcja[len('tier_'):]}"
    elif akcja.startswith("why_"):
        opis = f"lost: {akcja[len('why_'):]}"
    else:
        opis = opisy.get(akcja) or f"marked {akcja}"
    _lead_push(lead_id, f"{kto}: {opis}", kogo)
    return {"ok": True}


def _stan_wiadomosci(lead: Lead) -> tuple[str, dict]:
    """Wiadomość i klawiatura odpowiadające temu, co jest teraz w bazie.
    Jedno miejsce, bo przepisuje ją i przycisk, i notatka z odpowiedzi."""
    try:
        dane = json.loads(lead.payload_json or "{}")
    except ValueError:
        dane = {}
    return _tekst_alertu(lead, dane), telegram.lead_keyboard(
        lead.id, owner=lead.owner, status=lead.status, tier=lead.tier,
        lost_reason=lead.lost_reason)


def _telegram_notatka(wiadomosc: dict) -> dict:
    """Odpowiedź na alert = notatka z rozmowy.

    Jedyny sposób pisania notatek, który ma szansę być używany: dział siedzi na
    kanale, nie w panelu. Powiązanie idzie po `message_id` wiadomości, na którą
    odpowiedziano, bo `reply` nie niesie niczego innego — stąd `tg_message_id`
    na leadzie.

    O AUTORZE: posty na kanale są anonimowe, dopóki właściciel nie włączy „Sign
    messages". Dopiero wtedy przychodzi `author_signature`. Bez podpisów notatka
    zapisze się jako „kanał" i nie da się powiedzieć, kto ją napisał — kanał
    moderuje kilka osób, więc to trzeba włączyć.
    """
    odpowiedz_na = (wiadomosc.get("reply_to_message") or {}).get("message_id")
    tresc = (wiadomosc.get("text") or wiadomosc.get("caption") or "").strip()
    if not odpowiedz_na or not tresc:
        return {"ok": True}
    autor = (wiadomosc.get("author_signature")
             or (wiadomosc.get("from") or {}).get("first_name") or "kanał")[:60]
    czat = str((wiadomosc.get("chat") or {}).get("id") or "")

    session = SessionLocal()
    try:
        # Numer wiadomości jest unikalny w czacie, nie u bota, więc karta z
        # czatu free i karta z czatu działu potrafią mieć ten sam. Stąd filtr
        # po czacie, a `first()` zamiast `one_or_none()`: kolizja rzuciłaby 500,
        # a Telegram ponawia nieodebrany update w kółko.
        # Furtka dla kart wysłanych, zanim `tg_chat_id` istniało — te wiszą
        # w czacie działu i innego nie miały.
        baza = session.query(Lead).filter(Lead.tg_message_id == odpowiedz_na)
        lead = (baza.filter(Lead.tg_chat_id == czat).first()
                or baza.filter(Lead.tg_chat_id.is_(None)).first())
        if not lead:
            return {"ok": True}      # odpowiedź na coś, co nie jest alertem o leadzie
        # Notatki DOPISUJĄ się, nie nadpisują: na kanale odpowiada kilka osób
        # i druga uwaga nie ma prawa skasować pierwszej. Przy przepełnieniu
        # wypadają całe najstarsze linie, a nie połowa zdania.
        linie = [x for x in (lead.note or "").split("\n") if x] + [f"{autor}: {tresc}"]
        while len("\n".join(linie)) > 4000 and len(linie) > 1:
            linie.pop(0)
        lead.note = "\n".join(linie)
        lead.updated_at = datetime.now(timezone.utc)
        _zdarzenie(session, lead.id, "note", tresc, actor=f"telegram:{autor}")
        session.commit()
        tekst, klawiatura = _stan_wiadomosci(lead)
        mid = lead.tg_message_id
    finally:
        session.close()

    if czat and mid:
        telegram.edit_lead_message(czat, mid, tekst, keyboard=klawiatura)
    return {"ok": True}


# --------------------------------------------------------------------------- #
#  Przypomnienia o leadach (cron)                                             #
# --------------------------------------------------------------------------- #
# Wszystkie trzy idą DO DZIAŁU, na czat z leadami — żadne nie jest wiadomością
# do klienta. Lead zgłosił się przez landing, który zna pod inną marką; mail
# „przypominamy o rozmowie" wysłany stąd powiedziałby mu, że to jedna firma.
# Do człowieka odzywa się człowiek i tym kanałem, którym ten człowiek przyszedł.
#
# Deduplikacja przez BRAK zdarzenia `reminder` z danym powodem — bez nowych
# kolumn-znaczników i przy okazji widoczna w historii leada („przypomniano").

LEAD_REMINDERS = ("no_contact", "bought", "stalled", "unclaimed")

# Co ile dni dopominać się o kontakt z kimś, kto już kupił challenge. Cykl,
# nie jednorazówka: człowiek z opłaconym kontem jest w połowie drogi do drugiego
# zakupu i o niego trzeba zahaczać co tydzień, a nie raz pogratulować.
BOUGHT_UPDATE_DAYS = 7

# Sufit serii: po ilu wysyłkach cykl gaśnie sam. `None` znaczy „nigdy" i tak
# jest dziś ustawione. Sufit był odpowiedzią na wpisy, które biły w kółko o
# ludziach dawno nieaktualnych — ale prawdziwą przyczyną tamtego szumu nie była
# długość serii, tylko to, że nikt nie sprawdzał, czy wpis wciąż ma sens.
# Sprawdza to teraz `_nadal_klient` przed KAŻDĄ wysyłką cyklu „bought", więc
# cykl kończy się w chwili, gdy lead przestaje być klientem — a dopóki nim
# jest, zahaczanie o niego co tydzień jest dokładnie tym, po co ten cykl
# powstał. Mechanizm sufitu zostaje na miejscu: wpisanie tu liczby przywraca
# skończoną serię razem z komunikatem o jej końcu.
POWTORZEN_MAX: int | None = None

# Osobny sufit dla desku DARMOWEGO lejka (czat „LEADS NIGERIA"). Tam cykl
# „bought" (klient = dostał darmowe konto) mielił „(5. raz)" o tych samych
# ludziach, a dział nie miał gdzie tego wyłączyć. Trzy wysyłki i koniec:
# darmowy klient nie kupi drugiego konta co tydzień, więc cotygodniowe
# zahaczanie nie ma tam sensu, jaki ma przy płacących. Płatny desk zostaje
# bez sufitu (`POWTORZEN_MAX`).
POWTORZEN_MAX_FREE: int | None = 3


def _sufit_serii(lead: Lead) -> int | None:
    return POWTORZEN_MAX_FREE if _desk_leada(lead.source) == "free" else POWTORZEN_MAX

# Po ilu minutach ciszy mail do leada wychodzi SAM. Dłużej niż nudge „nikt nie
# wziął" (30 min) i to jest cały sens tej wartości: pierwszy strzał należy do
# człowieka, automat jest dopiero zabezpieczeniem na to, że nikt nie usiadł.
# Skrócenie tego do minut zamieniłoby mail w autoresponder, a on sprzedaje
# dokładnie jedno zdanie — że aplikację czytał ktoś żywy.
LEAD_AUTO_MAIL_MIN = 60

# Jak długo po zgłoszeniu wolno jeszcze dosłać kartę, która nie wyszła. Doba,
# bo to ratunek po awarii Telegrama, a nie archiwum: karta sprzed tygodnia
# przeczytałaby się na kanale jak świeże zgłoszenie. Okno chroni też przed
# wierszami sprzed kolumny `tg_message_id`, gdzie NULL nic nie znaczy.
LEAD_CARD_RETRY_H = 24

# Do kiedy lead BEZ karty ma się jeszcze upomnieć — jednym zdaniem, zamiast
# kolejnej próby wysłania. Po `LEAD_CARD_RETRY_H` dosyłka słusznie odpuszcza,
# ale wtedy taki człowiek staje się dla działu niewidzialny: kanał czyta się
# zamiast panelu, a nieudana wysyłka zostawia tylko wpis w historii, którego
# nikt nie ogląda. Dokładnie tak przepadł tydzień, gdy bota nie było w grupie.
# Górna granica pasma jest tu warunkiem, nie ozdobą: wiersze sprzed kolumny
# `tg_message_id` mają w niej NULL, które nic nie znaczy, i bez niej pierwszy
# przebieg po wdrożeniu wywołałby na czat całe archiwum.
LEAD_CARD_DEAD_H = 48

# Po ilu godzinach bez ANI JEDNEGO leada dział dostaje ostrzeżenie. Nie chodzi
# o słabą kampanię, tylko o zerwany łańcuch landing→ingest→czat: cisza z tego
# powodu wygląda dokładnie tak samo jak cisza z braku ruchu i raz kosztowała
# już tydzień. Doba, bo tyle wynosi najgorszy odstęp między przebiegami.
LEADS_SILENCE_H = 24


def _utc(d: datetime | None) -> datetime | None:
    """SQLite oddaje daty bez strefy, Postgres ze strefą. Porównanie jednego
    z drugim wywraca się na TypeError, więc wszystko schodzi do UTC."""
    if d is None:
        return None
    return d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)


def _tekst_martwej_karty(lead: Lead, wiek_min: float) -> str:
    """Lead, którego kanał nigdy nie zobaczył.

    Jedyna wiadomość, jaką dział dostanie o tym człowieku — więc niesie komplet
    do odezwania się i link do panelu. Bez linku byłaby informacją, z którą na
    telefonie nie da się nic zrobić, a to na telefonie się ją czyta.
    """
    e = html.escape
    linie = [f"🚨 <b>Karta nie wyszła</b> — {e(lead.name or lead.email)}",
             f"✉️ {e(lead.email)}"]
    if lead.ref:
        linie.append(_linia_polecenia(lead))
    if lead.telegram:
        linie.append(f"💬 {_link_telegram(lead.telegram)}")
    if lead.phone:
        linie.append(f"📞 {e(lead.phone)}")
    linie.append(f"Zgłosił się {int(wiek_min // 60)} h temu i nie ma go na kanale. "
                 f"Weź go z panelu: /admin?lead={lead.id}")
    return "\n".join(linie)


def _tekst_przypomnienia(lead: Lead, powod: str, paid: float, dni: int) -> str:
    e = html.escape
    kto = f"<b>{e(lead.name or lead.email)}</b>"
    naglowek = {
        # Ręczne „bought" z panelu nie niesie kwoty — sklep tego zakupu nie widział.
        "bought": f"💸 {kto} KUPIŁ — ${paid:,.0f}" if paid > 0 else f"💸 {kto} KUPIŁ",
        "no_contact": f"⏰ {kto} czeka bez kontaktu",
        "stalled": f"🕐 {kto} — rozmowa bez ciągu dalszego",
    }.get(powod, kto)
    stopka = {
        "bought": ("Zapłacone zamówienie na ten mail. Przestań traktować jak leada."
                   if paid > 0 else
                   "Oznaczone ręcznie jako kupione. Przestań traktować jak leada."),
        "no_contact": f"Zgłosił się {dni} dni temu i nikt nie ruszył statusu.",
        "stalled": f"Pierwszy kontakt {dni} dni temu, od tego czasu nic.",
    }.get(powod, "")

    # Telegram nad telefonem, bo tamtędy idzie kontakt — numer jest tu zapasem
    # na wypadek, gdyby ktoś nie zostawił handle'a.
    linie = [naglowek, f"✉️ {e(lead.email)}"]
    if lead.ref:
        linie.append(_linia_polecenia(lead))
    if lead.telegram:
        linie.append(f"💬 {_link_telegram(lead.telegram)}")
    if lead.phone:
        linie.append(f"📞 {e(lead.phone)}")
    if lead.note:
        linie.append(f"📝 {e(lead.note)[:200]}")
    if stopka:
        linie.append(stopka)
    return "\n".join(linie)


def _tekst_zakupu_polecenia(lead: Lead, plan: tuple[str, int] | None) -> str:
    """Polecony kupił: co i jakie konto należy się partnerowi.

    Zasada programu: ten sam plan i rozmiar. 2-Step od razu; Instant dopiero
    po pierwszej wypłacie poleconego (osobna wiadomość, gdy ta przyjdzie).
    """
    e = html.escape
    linie = [f"🤝💸 <b>Polecony kupił konto</b> — {e(lead.name or lead.email)}",
             f"✉️ {e(lead.email)}", _linia_polecenia(lead)]
    if plan is None:
        linie += ["🛒 Plan nieznany — oznaczone ręcznie jako kupione, sklep zamówienia nie widział.",
                  "🎁 Sprawdź, co kupił: partnerowi należy się ten sam plan i rozmiar "
                  "(Instant dopiero po jego pierwszej wypłacie)."]
    elif plan[1] == 0:
        linie += [f"🛒 Kupił: <b>{e(plan[0])}</b>",
                  f"🎁 Partnerowi należy się <b>{e(plan[0])}</b>, ale dopiero po PIERWSZEJ "
                  "wypłacie poleconego. Dam znać, kiedy przyjdzie."]
    else:
        linie += [f"🛒 Kupił: <b>{e(plan[0])}</b>",
                  f"🎁 Partnerowi należy się teraz <b>{e(plan[0])}</b> — wydaj mu konto."]
    return "\n".join(linie)


def _polecenie_po_wyplacie(session, trader_email: str | None) -> None:
    """Wypłata poszła: potwierdź polecenie (siatka bezpieczeństwa, gdyby cron
    przegapił zakup) i — przy Instant — powiedz, że teraz należy się konto partnerowi.

    Wołane po commicie wypłaty. Dedup zdarzeniem na leadzie, więc liczy się
    tylko pierwsza wypłata, a kolejne nie wracają z tym samym alarmem.
    """
    polecenia.po_wyplacie(session, trader_email)
    email = (trader_email or "").strip().lower()
    lead = session.query(Lead).filter(Lead.email == email).one_or_none() if email else None
    if not (lead and lead.ref and lead.ref_partner):
        return
    plan = polecenia.plan_leada(session, email)
    if not plan or plan[1] != 0:
        return
    if (session.query(LeadEvent.id).filter(LeadEvent.lead_id == lead.id,
                                           LeadEvent.kind == "reminder",
                                           LeadEvent.detail == "ref_payout").first()):
        return
    _zdarzenie(session, lead.id, "reminder", "ref_payout", actor="payout")
    session.commit()
    e = html.escape
    tekst = "\n".join([
        f"🤝💵 <b>Pierwsza wypłata poleconego</b> — {e(lead.name or lead.email)}",
        f"✉️ {e(lead.email)}", _linia_polecenia(lead),
        f"🎁 Teraz wydaj partnerowi <b>{e(plan[0])}</b> (ten sam plan co polecony)."])
    czat = telegram.lead_chat_id(lead.source)
    lead_id, kto = lead.id, lead.name or lead.email
    notify.w_tle(lambda: telegram.send_lead_message(tekst, chat_id=czat))
    _lead_push(lead_id, f"Referral's 1st payout: {kto}", f"issue {plan[0]} to the partner now")


def _tekst_zaplanowanego(lead: Lead, r: LeadReminder, ostatni: bool = False) -> str:
    """Przypomnienie ustawione ręcznie w panelu albo cykl założony po zakupie.

    Treść pisze człowiek, więc idzie przez `html.escape` tak samo jak dane
    z formularza — panel jest po drugiej stronie tego samego `parse_mode=HTML`.

    `ostatni` dokłada zdanie o wygaśnięciu serii — dziś pada tylko wtedy, gdy
    ktoś świadomie ustawi sufit w `POWTORZEN_MAX`. Ciche urwanie się serii
    byłoby gorsze niż brak limitu: dział zostałby z przekonaniem, że automat
    dalej pilnuje tematu, i przestałby go pilnować sam.
    """
    e = html.escape
    # Licznik jest już podniesiony przez wywołującego — numer tej wysyłki to
    # `sent_count`, nie `sent_count + 1`. Kolejność musi być taka, bo z tej
    # samej liczby wyliczany jest sufit serii.
    ile = f" ({r.sent_count}. raz)" if r.repeat_days else ""
    linie = [f"🔔 <b>{e(lead.name or lead.email)}</b>{ile}", f"✉️ {e(lead.email)}"]
    if lead.ref:
        linie.append(_linia_polecenia(lead))
    if lead.phone:
        linie.append(f"📞 {e(lead.phone)}")
    if lead.telegram:
        linie.append(f"💬 {_link_telegram(lead.telegram)}")
    if lead.owner:
        linie.append(f"👤 {e(_podpis_tg(lead.owner))}")
    linie.append(f"➡️ {e(r.text)}")
    if ostatni:
        linie.append("⏹ Ostatnie z serii — dalej już nie przypomnę. "
                     f"Jeśli temat żyje, uzbrój go w panelu: /admin?lead={lead.id}")
    return "\n".join(linie)


@app.api_route("/api/cron/lead-followups", methods=["GET", "POST"], include_in_schema=False,
               dependencies=[Depends(_require_cron)])
def cron_lead_followups(no_contact_days: int = 3, stalled_days: int = 7):
    """Ręcznie/cronem — cała robota siedzi w `_lead_followups`."""
    return _lead_followups(no_contact_days, stalled_days)


def _nadal_klient(session, lead: Lead) -> bool:
    """Czy lead DALEJ spełnia warunek, na którym założono cykl po zakupie.

    Warunek (`paid > 0 or bought`) sprawdzany był tylko w chwili zakładania
    cyklu, a wpis żyje tygodniami — więc zwrot zamówienia albo ręczne odznaczenie
    zostawiało bijący cykl o kliencie, który klientem już nie jest. Kwerenda idzie
    tylko dla WYMAGALNYCH cykli, czyli kilku wierszy na przebieg.

    E-mail porównywany małymi literami po obu stronach: adres z formularza
    bywa zapisany inaczej niż ten, którym trader zakładał konto.
    """
    if lead.bought:
        return True
    trader = (session.query(Trader.id)
              .filter(func.lower(Trader.email) == (lead.email or "").strip().lower())
              .first())
    if not trader:
        return False
    suma = (session.query(func.sum(Order.amount_usd))
            .filter(Order.trader_id == trader[0], Order.status == "paid").scalar())
    return float(suma or 0) > 0


def _wyslij_zaplanowane(session, now: datetime
                        ) -> tuple[list[tuple[str, str]], list[tuple[int, str, str]]]:
    """Przypomnienia z terminem, który już minął: ustawione ręcznie w panelu
    i cykle założone po zakupie.

    Cykliczne przesuwają termin o `repeat_days` bez ograniczenia liczby wysyłek;
    gdy `POWTORZEN_MAX` dostanie liczbę, seria kończy się po tylu wiadomościach
    i mówi o tym w ostatniej. Jednorazowe zamykają się po pierwszej wysyłce.

    Cykl założony po zakupie dostaje przed każdą wysyłką PONOWNE sprawdzenie
    warunku: wpis powstały na stanie, który już nie obowiązuje, gaśnie po cichu
    zamiast dalej wołać o kliencie, który nim nie jest.

    Zwraca dwie listy: wiadomości `(czat, tekst)` — czat, bo leady free mają
    własny i przypomnienie ma trafić tam, gdzie wisi karta — oraz pushe
    `(lead_id, tytuł, treść)` na telefony adminów; push jest czystym tekstem,
    bo HTML z Telegrama wyświetliłby się w notyfikacji dosłownie, ze znacznikami.

    Filtr terminu jest po stronie Pythona, a nie w zapytaniu: SQLite oddaje daty
    bez strefy, więc porównanie kolumny z `now` ze strefą potrafi w tej samej
    bazie zwrócić coś innego niż w Postgresie.
    """
    teksty: list[tuple[str, str]] = []
    pushy: list[tuple[int, str, str]] = []
    for r in session.query(LeadReminder).filter(LeadReminder.active.is_(True)).all():
        if (_utc(r.due_at) or now) > now:
            continue
        lead = session.get(Lead, r.lead_id)
        if not lead:
            r.active = False
            continue
        # Cykl po zakupie: warunek sprawdzany PRZED wysyłką, nie tylko przy
        # zakładaniu. Gaśnie bez wiadomości — dział nie musi wiedzieć, że coś,
        # co nie powinno było powstać, przestało istnieć.
        if r.kind == "bought" and not _nadal_klient(session, lead):
            r.active = False
            _zdarzenie(session, lead.id, "reminder",
                       "cykl po zakupie wygaszony: lead nie jest już klientem",
                       actor="cron")
            continue

        r.sent_count = (r.sent_count or 0) + 1
        r.last_sent_at = now
        sufit = _sufit_serii(lead)
        ostatni = (bool(r.repeat_days) and sufit is not None
                   and r.sent_count >= sufit)
        teksty.append((telegram.lead_chat_id(lead.source),
                       _tekst_zaplanowanego(lead, r, ostatni)))
        pushy.append((lead.id, f"Reminder: {r.text[:80]}", lead.name or lead.email))
        _zdarzenie(session, lead.id, "reminder", f"planned: {r.text}"[:200], actor="cron")
        if r.repeat_days and not ostatni:
            r.due_at = now + timedelta(days=r.repeat_days)
        else:
            r.active = False
    return teksty, pushy


def _lead_followups(no_contact_days: int = 3, stalled_days: int = 7) -> dict:
    """Przypomnienia dla działu o leadach, o których zrobiło się cicho.

    Dwa źródła. Pierwsze to terminy ustawione ręcznie („oddzwonić za tydzień")
    i cykle po zakupie — te wiedzą, kiedy mają zadzwonić, bo ktoś to wpisał.
    Drugie to trzy reguły poniżej, które łapią leady, o których NIKT nie
    pomyślał; pierwsza pasująca wygrywa, bo o jednym człowieku ma przyjść jedna
    wiadomość, a nie trzy:

    * `bought`   — na maila leada jest zapłacone zamówienie. To jedyny powód
                   ważniejszy od statusu w panelu: dział ma przestać dzwonić do
                   kogoś, kto już zapłacił, a status przy takim leadzie potrafi
                   miesiącami stać na „new", bo nikt go nie odklikał.
    * `no_contact` — wisi na „new" dłużej niż `no_contact_days`.
    * `stalled`  — odebrał telefon, minęło `stalled_days` i nic z tego nie ma.
    """
    now = datetime.now(timezone.utc)
    session = SessionLocal()
    try:
        do_wyslania, pushy = _wyslij_zaplanowane(session, now)
        do_maila: list[int] = []
        do_polecen: list[tuple[str, str, str | None]] = []
        # Leady, o których zakupie dział dostał już wiadomość „polecony kupił".
        # Ogólne „KUPIŁ" z łańcucha niżej byłoby drugą wiadomością o tym samym.
        kupil_z_polecenia: set[int] = set()
        do_kart: list[tuple[int, str, str, dict]] = []
        # Własny licznik, a nie długość `do_wyslania`: tamta lista wchodzi tu już
        # z zaplanowanymi przypomnieniami i przy dziesięciu terminach na dziś
        # limit zjadłby wszystkie alerty o brakujących kartach.
        martwych = 0
        leady = session.query(Lead).all()

        maile = [l.email for l in leady]
        traderzy: dict[str, int] = {}
        if maile:
            traderzy = {e.lower(): i for i, e in
                        session.query(Trader.id, Trader.email)
                        .filter(func.lower(Trader.email).in_(maile)).all()}
        zaplacone: dict[int, float] = {}
        if traderzy:
            zaplacone = dict(session.query(Order.trader_id, func.sum(Order.amount_usd))
                             .filter(Order.trader_id.in_(list(traderzy.values())),
                                     Order.status == "paid")
                             .group_by(Order.trader_id).all())
        juz = {(i, d) for i, d in session.query(LeadEvent.lead_id, LeadEvent.detail)
               .filter(LeadEvent.kind == "reminder").all()}

        for l in leady:
            paid = float(zaplacone.get(traderzy.get(l.email), 0) or 0)
            wiek = (now - (_utc(l.created_at) or now)).days
            od_kontaktu = (now - (_utc(l.contacted_at) or now)).days
            # Nudge „nikt nie wziął" — OSOBNO od łańcucha powodów niżej, bo
            # tamten myśli w dniach i wybiera jeden powód, a ten w minutach
            # i ma prawo zbiec się z każdym z nich. Sam push, bez wpisu na
            # czacie: karta leada i tak wisi na kanale, brzęczeć ma telefon.
            # Dedup tym samym zdarzeniem `reminder`, więc raz na lead.
            niczyj = (l.owner is None and l.status == "new" and paid == 0
                      and not l.bought and l.outcome != "not_qualified")
            wiek_min = (now - (_utc(l.created_at) or now)).total_seconds() / 60
            if niczyj and wiek_min >= 30 and (l.id, "unclaimed") not in juz:
                _zdarzenie(session, l.id, "reminder", "unclaimed", actor="cron")
                pushy.append((l.id, "Unclaimed lead (30 min+)", l.name or l.email))
            # Polecony z linku partnera kupił konto: polecenie przechodzi na
            # „confirmed", a dział dostaje, JAKIE konto należy się partnerowi.
            # Osobno od łańcucha powodów niżej, bo tam „bought" mogło wygrać
            # już wcześniej i przez `juz` więcej się nie odezwie. Własny dedup.
            if l.ref and (paid > 0 or l.bought) and (l.id, "ref_bought") not in juz:
                # Bez `ref_partner`: lead sprzed tej kolumny albo baza partnera
                # padła przy zgłoszeniu — pytamy teraz. None = nie wiadomo, bez
                # wpisu, następny przebieg spróbuje znowu.
                kto_polecil = l.ref_partner or polecenia.wlasciciel(l.ref)
                if kto_polecil is not None:
                    l.ref_partner = kto_polecil or None
                    _zdarzenie(session, l.id, "reminder", "ref_bought", actor="cron")
                    # Slug bez właściciela (link sprzed programu, literówka) nie
                    # ma komu wydać konta — sam wpis w historii, bez alarmu.
                    if l.ref_partner:
                        kupil_z_polecenia.add(l.id)
                        plan = polecenia.plan_leada(session, l.email)
                        do_polecen.append((l.ref, l.email, plan[0] if plan else None))
                        do_wyslania.append((telegram.lead_chat_id(l.source),
                                            _tekst_zakupu_polecenia(l, plan)))
                        nazwa = plan[0] if plan else "account"
                        po_wyplacie = " after their 1st payout" if plan and plan[1] == 0 else " now"
                        pushy.append((l.id, f"Referral bought: {l.name or l.email}",
                                      f"{nazwa} → partner gets {nazwa}{po_wyplacie}"))
            # Karta, która nie wyszła. Wysyłka przy zgłoszeniu jest po commicie
            # i best-effort, więc minutowa awaria Telegrama zostawiała leada
            # w bazie i nic na kanale — do tej pory bezterminowo. Pusty
            # `tg_message_id` jest tu jednocześnie warunkiem i kolejką: udana
            # dosyłka wypełnia pole i wiersz sam wypada z następnego przebiegu.
            # Bez dedupu przez `juz`, bo ten liczy raz na życie leada, a nieudana
            # wysyłka ma prawo powtórzyć się tyle razy, ile trwa awaria.
            czat_karty = telegram.lead_chat_id(l.source)
            if (l.tg_message_id is None and wiek_min <= LEAD_CARD_RETRY_H * 60
                    and l.outcome == "qualified" and len(do_kart) < 20
                    # Przy wyłączonych alertach każdy lead ma puste pole i cała
                    # baza wchodzi do kolejki, która nigdy się nie opróżni.
                    and telegram.lead_alerts_on(czat_karty)):
                tekst_karty, klawiatura = _stan_wiadomosci(l)
                do_kart.append((l.id, czat_karty, tekst_karty, klawiatura))
            # Okno dosyłek minęło, karty nadal nie ma. Dalsze próby nie mają
            # sensu, ale milczenie tym bardziej: to jedyny moment, w którym
            # ktokolwiek dowie się, że ten człowiek nigdy nie trafił na kanał.
            # `elif`, bo lead jest albo w kolejce, albo poza nią — nigdy w obu.
            # Dedup przez `juz` (raz na życie wiersza) i limit na przebieg, żeby
            # dzień awarii nie zszedł na czat jedną ścianą tekstu.
            elif (l.tg_message_id is None and l.outcome == "qualified"
                    and wiek_min <= LEAD_CARD_DEAD_H * 60
                    and (l.id, "card_dead") not in juz
                    and martwych < 10
                    and telegram.lead_alerts_on(czat_karty)):
                _zdarzenie(session, l.id, "reminder", "card_dead", actor="cron")
                do_wyslania.append((czat_karty, _tekst_martwej_karty(l, wiek_min)))
                martwych += 1
            # Ten sam stan godzinę później: skoro nikt nie usiadł, niech
            # przynajmniej lead przestanie czekać w ciszy. Tylko do kogoś BEZ
            # handle'a — kto go zostawił, ma dostać wiadomość tam, gdzie na nią
            # czeka, i to zostaje robotą człowieka; ten sam podział pilnuje
            # `_kontakt_zastepczy`. SMS-a automat nie rusza: kosztuje i jest
            # zgodą, której nikt świadomie nie wydał, a mail nie kosztuje nic.
            if (niczyj and wiek_min >= LEAD_AUTO_MAIL_MIN
                    and not (l.telegram or "").strip() and lead_mail.is_enabled()):
                do_maila.append(l.id)
            if paid > 0 or l.bought:
                # Ręczny checkbox „bought" liczy się jak zapłacone zamówienie:
                # przestań dzwonić jak do leada, zacznij pilnować jak klienta.
                powod, dni = "bought", wiek
            elif l.status == "new" and wiek >= no_contact_days:
                powod, dni = "no_contact", wiek
            # Oba stany rozmowy w toku: „napisaliśmy i cisza" tak samo jak
            # „odpisał i utknęło". `no_reply` i `rejected` są zamknięte — tam
            # przypominanie byłoby nagabywaniem, nie pilnowaniem tematu.
            elif l.status in ("messaged", "replied") and l.contacted_at and od_kontaktu >= stalled_days:
                powod, dni = "stalled", od_kontaktu
            else:
                continue
            if (l.id, powod) in juz:
                continue
            _zdarzenie(session, l.id, "reminder", powod, actor="cron")
            if l.id not in kupil_z_polecenia:
                do_wyslania.append((telegram.lead_chat_id(l.source),
                                    _tekst_przypomnienia(l, powod, paid, dni)))
                tytul = {
                    "bought": f"{l.name or l.email} bought — ${paid:,.0f}",
                    "no_contact": f"No contact yet: {l.name or l.email} ({dni}d)",
                    "stalled": f"Stalled: {l.name or l.email} ({dni}d quiet)",
                }[powod]
                pushy.append((l.id, tytul, l.email))
            if powod == "bought":
                # Jednorazowe „ten człowiek kupił" załatwia moment, w którym
                # trzeba przestać dzwonić jak do leada. Ale klient z opłaconym
                # kontem potrzebuje kontaktu W KÓŁKO, więc ta sama chwila zakłada
                # cykl. Bez tego dopisek o zakupie przychodził raz i temat gasł.
                # Cykl chodzi bez sufitu (`POWTORZEN_MAX`) — kończy go dopiero
                # utrata statusu klienta, sprawdzana przed każdą wysyłką.
                session.add(LeadReminder(
                    lead_id=l.id, kind="bought", repeat_days=BOUGHT_UPDATE_DAYS,
                    due_at=now + timedelta(days=BOUGHT_UPDATE_DAYS), created_by="cron",
                    text="Update konta: jak idzie challenge, czy zasady są jasne, "
                         "jak blisko limitu straty."))
        # Cisza całkowita. Każda reguła wyżej mówi o leadzie, który JEST w bazie,
        # więc przy zerze zgłoszeń wszystkie milczą — a to jest dokładnie ta
        # awaria, która raz kosztowała tydzień. Znacznik w `app_settings`, a nie
        # zdarzenie na leadzie, bo tu z definicji nie ma leada, przy którym
        # dałoby się to zapisać; bez niego ostrzeżenie wracałoby co przebieg.
        ostatni = max((_utc(l.created_at) for l in leady if l.created_at), default=None)
        cisza = (now - ostatni).total_seconds() if ostatni else 0
        if ostatni and cisza >= LEADS_SILENCE_H * 3600:
            wpis = session.get(AppSetting, "leadbot_cisza_alert")
            poprzednio = None
            if wpis and wpis.value:
                try:
                    poprzednio = _utc(datetime.fromisoformat(wpis.value))
                except ValueError:
                    pass
            if poprzednio is None or (now - poprzednio).total_seconds() >= LEADS_SILENCE_H * 3600:
                if wpis is None:
                    wpis = AppSetting(key="leadbot_cisza_alert", value="")
                    session.add(wpis)
                wpis.value = now.isoformat()
                do_wyslania.append((
                    telegram.lead_chat_id(""),
                    f"⚠️ Zero nowych leadów od {int(cisza // 3600)} h. "
                    "Sprawdź łańcuch: formularz → LEAD_WEBHOOK → /api/leads/ingest → czat."))

        # Commit PRZED wysyłką, jak przy porzuconych koszykach: jak Telegram
        # padnie, przypomnienie przepada. Gdyby zapis szedł po wysyłce, padnięta
        # wysyłka wracałaby przy każdym przebiegu crona i dział dostałby to samo
        # przypomnienie dziesięć razy — a to jest gorsze niż jedno utracone.
        session.commit()
        # Maile POJEDYNCZO i każdy z własnym commitem — odwrotnie niż wpisy
        # wyżej. Tam commit chronił dział przed powtórką na czacie; tu jedyną
        # blokadą przed drugą kopią W SKRZYNCE człowieka jest wpis w historii,
        # który `_mail_do_leada` sprawdza. Jeden commit na końcu rundy znaczyłby,
        # że przerwany przebieg powtórzy WSZYSTKIE maile z tej rundy, a nie ten
        # jeden, przy którym się wywrócił.
        wyslane_maile = 0
        for slug, email, plan in do_polecen:
            polecenia.wyslij(slug, email, plan, True)
        for lead_id in do_maila:
            lead = session.get(Lead, lead_id)
            if lead and _mail_do_leada(session, lead, "cron:unclaimed")[0]:
                session.commit()
                wyslane_maile += 1
    finally:
        session.close()

    for czat, tekst in do_wyslania:
        telegram.send_lead_message(tekst, chat_id=czat)
    # Dosyłka kart osobno od przypomnień, bo idzie `send_lead_alert` — karta ma
    # mieć pod sobą przyciski, inaczej dział zobaczy leada, którego nie da się
    # wziąć z czatu. Zapis wyniku tą samą funkcją co przy zgłoszeniu: sukces
    # zdejmuje wiersz z kolejki, porażka dopisuje powód do historii.
    doslane = 0
    for lead_id, czat, tekst, klawiatura in do_kart:
        _, powod, message_id = telegram.send_lead_alert(
            lead_id, tekst, keyboard=klawiatura, chat_id=czat)
        _zapamietaj_wysylke(lead_id, message_id, czat or None, powod)
        doslane += 1 if message_id else 0
    # Po commicie, jak wysyłka na czat: padnięty push service nie cofnie zapisu,
    # a dedup wyżej gwarantuje, że kolejny przebieg nie wyśle tego drugi raz.
    for lead_id, tytul, tresc in pushy:
        _lead_push(lead_id, tytul, tresc, event="lead_reminder")
    return {"sent": len(do_wyslania), "checked": len(leady), "pushed": len(pushy),
            "mailed": wyslane_maile, "cards": doslane}


# Ruch strony przebiega follow-upy najwyżej co tyle minut. Wartość z sufitu
# świadomie: częściej = szybszy nudge „nikt nie wziął", ale każdy przebieg to
# pełny przegląd tabeli leadów.
LEADS_SWEEP_MIN = 10


# Jak często wolno zajrzeć do kolejki treści przy ruchu. Dziesięć minut to
# kompromis: post wychodzi blisko swojej wylosowanej minuty, a gdyby zaległo
# się ich kilka (np. po przerwie), kanał dostaje je w rytmie, a nie ścianą.
CONTENT_SWEEP_MIN = 10


def _content_sweep_z_ruchu() -> None:
    """Publikacja zaległego posta z ruchu strony.

    `_content_tick` był wołany tylko z `/api/tick`, a cron na Hobby chodzi raz
    na dobę — więc wylosowane pory publikacji nie miały znaczenia i wszystko
    wychodziło o godzinie crona. Budzikiem jest teraz ruch, dokładnie jak przy
    payout bocie i follow-upach leadów.

    Strażnik w `app_settings`, nie w pamięci: instancji jest wiele i każda
    miałaby własny licznik, czyli limit przestałby cokolwiek ograniczać.
    Znacznik commitowany PRZED robotą, żeby dwa równoległe requesty nie
    wysłały dwóch postów. NIGDY nie rzuca — odpowiedź dla klienta jest
    ważniejsza niż post na kanale.
    """
    try:
        now = datetime.now(timezone.utc)
        session = SessionLocal()
        try:
            def pora(stara):
                if not stara:
                    return True
                try:
                    ostatni = _utc(datetime.fromisoformat(stara))
                except ValueError:
                    return True
                return not ostatni or (now - ostatni).total_seconds() >= CONTENT_SWEEP_MIN * 60
            # Atomowo (zamki.zajmij_ustawienie): dwie instancje obsługujące ruch
            # w tej samej sekundzie przechodziły obie i robota szła podwójnie.
            if not zamki.zajmij_ustawienie(session, "contentbot_last_sweep", now.isoformat(), pora):
                return
        finally:
            session.close()
        _content_tick()
    except Exception as e:  # pragma: no cover - post nie moze wywrocic requestu
        print(f"[contentbot] przebieg z ruchu nie wyszedl: {e}")


def _lead_sweep_z_ruchu() -> None:
    """Przebieg follow-upów z ruchu strony — cron Hobby chodzi raz na dobę,
    a przypomnienie ustawione „za 2 dni o czasie" i nudge liczony w minutach
    potrzebują czegoś częstszego niż doba.

    Guard jak w payout bocie: jeden odczyt app_settings na request, realny
    przebieg kilka razy dziennie. Znacznik commitowany PRZED robotą, żeby dwa
    równoległe requesty nie zrobiły dwóch przebiegów. NIGDY nie rzuca —
    odpowiedź dla klienta jest ważniejsza niż przypomnienie."""
    try:
        now = datetime.now(timezone.utc)
        session = SessionLocal()
        try:
            def pora(stara):
                if not stara:
                    return True
                try:
                    ostatni = _utc(datetime.fromisoformat(stara))
                except ValueError:
                    return True
                return not ostatni or (now - ostatni).total_seconds() >= LEADS_SWEEP_MIN * 60
            # Atomowo (zamki.zajmij_ustawienie): dwie instancje obsługujące ruch
            # w tej samej sekundzie przechodziły obie i robota szła podwójnie.
            if not zamki.zajmij_ustawienie(session, "leadbot_last_sweep", now.isoformat(), pora):
                return
        finally:
            session.close()
        _lead_followups()
    except Exception as e:  # pragma: no cover
        print(f"[leadbot] sweep z ruchu: {e}")


# --------------------------------------------------------------------------- #
#  Strony                                                                      #
# --------------------------------------------------------------------------- #
# Strony publiczne renderuje Jinja (wspólny base.html: nav + footer + disclaimery).
# Portal i admin zostają jako samodzielne SPA serwowane z pliku.
jinja = Jinja2Templates(directory=str(TEMPLATES))


# Wersja assetów w linkach ?v= — bez tego przeglądarka potrafi trzymać stary
# CSS/JS po deployu i "naprawione" style nigdy nie docierają do użytkownika.
# Na Vercelu SHA commita jest stały per deploy; lokalnie wystarczy czas startu.
ASSET_V = os.environ.get("VERCEL_GIT_COMMIT_SHA", "")[:10] or str(int(time.time()))


def _promo_ctx() -> dict | None:
    """Kontekst promocji dla stron publicznych albo None, gdy nie obowiązuje.

    Ta sama bramka (`catalog.promo_active`) rządzi mechaniką w checkoucie, więc
    pasek nie może obiecywać czegoś, czego kasa nie zrobi.
    """
    if not catalog.promo_active():
        return None
    do_kiedy = None
    if settings.promo_upgrade_ends:
        try:
            do_kiedy = date.fromisoformat(settings.promo_upgrade_ends).strftime("%d %b")
        except ValueError:
            do_kiedy = None
    # Kod jedzie do szablonu, bo belka pre-fill'uje nim input — „Apply promo"
    # aplikuje promocje JEDNYM klikiem (kod nie jest sekretem, to marketing).
    return {"name": catalog.PROMO_NAME, "ends": do_kiedy,
            "code": settings.promo_upgrade_code}


# Stan przełącznika BOGO dla stron publicznych. Krótki TTL zamiast zapytania
# przy KAŻDYM renderze — baza stoi za oceanem. POST /api/admin/bogo-promo
# zeruje ts, więc instancja obsługująca panel pokazuje zmianę od razu;
# pozostałe dociągają ją najpóźniej po minucie.
_BOGO_BAR_CACHE: dict = {"ts": 0.0, "val": False}


def _bogo_promo_active() -> bool:
    now = time.time()
    if now - _BOGO_BAR_CACHE["ts"] > 60:
        s = SessionLocal()
        try:
            _BOGO_BAR_CACHE.update(ts=now, val=billing.bogo_active(s))
        finally:
            s.close()
    return _BOGO_BAR_CACHE["val"]


def _page(request: Request, template: str, **extra):
    ctx = {"site_name": settings.site_name, "support_email": settings.support_email,
           "base_url": _public_base(request), "asset_v": ASSET_V,
           "ga_id": settings.ga_measurement_id,
           "clarity_id": settings.clarity_project_id, "promo": _promo_ctx(),
           "bogo_promo": _bogo_promo_active(),
           "google_client_id": settings.google_client_id,
           "signup_captcha_key": settings.turnstile_site_key if settings.signup_captcha_enabled else "",
           # Operator details, documents version, restricted countries (app/legal.py).
           "legal": legal.context(),
           "vusdt_test": vusdt.public_config(),
           # Wiersz „Reward frequency" w tabelach zasad: 0 = on demand.
           "payout_days": settings.payout_interval_days,
           # Wiersz „Leverage": maksimum i rozbicie na klasy rynków — z listy terminala.
           "leverage_max": markets.MAX_LEVERAGE, "leverage_text": markets.leverage_text(),
           # Liczba instrumentów w Built-in Terminal (markets.MARKETS) — SSR bez „20+".
           "terminal_markets": len(markets.MARKETS),
           # Popup newslettera z panelu (None = wyłączony) i oferta paska nad stopką.
           "nl_popup": _nl_popup_ctx(), "nl_offer": _nl_oferta(), **extra}
    return jinja.TemplateResponse(request, template, ctx)


def _size_label(v: float) -> str:
    """Odbicie sizeLabel z site.js — serwerowy render musi dawać ten sam tekst."""
    return f"${v / 1e6:g}M" if v >= 1_000_000 else f"${round(v / 1000)}K"


# Plakietki przy rozmiarach w kreatorze hero. Etykiety opisowe, nie statystyka
# sprzedaży (patrz catalog.POPULAR_SIZE); lustro CFG_BADGES w site.js.
# „Best value” idzie za polem `popular` z katalogu, jak w sklepie.
_HERO_BADGES = {
    300_000: {"txt": "Sweet spot", "cls": "b-steel"},
    1_000_000: {"txt": "7-figure account", "cls": "b-obsidian"},
}


def _cfg_ctx(prods: list[dict]) -> dict | None:
    """Domyślny stan konfiguratora hero renderowany SERWEROWO.

    Inline'owe dane (#pf-products) zdjęły czekanie na API, ale render dalej
    robił site.js ładowany po gsap na końcu body — pierwszy paint łapał puste
    "—". Serwer maluje panel od razu; site.js po starcie robi idempotentny
    re-render (identyczne wartości), więc nic nie mruga. Logika wyboru 1:1
    z renderConfigurator(): rodzina 2-step, rozmiar 100k albo największy.
    """
    g2 = sorted((p for p in prods if p["steps"] == 2 and p["price_usd"] > 0),
                key=lambda p: p["account_size"])
    gi = sorted((p for p in prods if p["steps"] == 0 and p["price_usd"] > 0),
                key=lambda p: p["account_size"])
    items = g2 or gi
    if not items:
        return None
    sel = next((p for p in items if p["account_size"] == 100_000), items[-1])
    tabs = []
    for grupa, gid, nazwa in ((g2, "2step", "2-Step Evaluation"), (gi, "instant", "Instant Funding")):
        if grupa:
            tabs.append({"id": gid, "name": nazwa, "on": grupa is items,
                         "from_usd": f"{min(p['price_usd'] for p in grupa):,.0f}"})
    instant = sel["steps"] == 0
    n = len(items)
    sel_idx = items.index(sel)
    pct = lambda i: round(i / (n - 1) * 100, 4) if n > 1 else 0
    tgt1 = round(sel["account_size"] * sel["profit_target_p1"] / 100)
    tgt2 = round(sel["account_size"] * (sel.get("profit_target_p2") or 0) / 100)
    split = f"{sel['profit_split_pct']:g}"
    # Lustro renderCfgPath() z site.js — oś czasu z faktów planu: licznik dni
    # handlu zeruje się przy awansie fazy (rules.py), więc każda faza 2-Step ma
    # własne minimum, a funded czeka min_trading_days do 1. wypłaty
    # (poller.payout_days_left); potem interwał PAYOUT_INTERVAL_DAYS.
    md = int(sel["min_trading_days"] or 0)
    if instant:
        path = [{"n": "&#10003;", "cap": "Funded · day one", "val": f'<span id="cfg-split">{split}%</span> split',
                 "days": max(md, 1), "note": f"{md} days to payout", "gold": True}]
    else:
        path = [
            {"n": "1", "cap": "Phase 1", "val": f"+{sel['profit_target_p1']:g}% · ${tgt1:,}", "days": max(md, 1), "note": f"{md} days"},
            {"n": "2", "cap": "Phase 2", "val": f"+{sel.get('profit_target_p2') or 0:g}% · ${tgt2:,}", "days": max(md, 1), "note": f"{md} days"},
            {"n": "&#10003;", "cap": "Funded", "val": f'<span id="cfg-split">{split}%</span> split', "days": max(md, 1), "note": f"{md} days", "gold": True},
        ]
    first_days = md * len(path)
    rules = (f"Daily loss {sel['max_daily_loss_pct']:g}% · Max loss {sel['max_overall_loss_pct']:g}% · "
             "Static drawdown · News trading allowed")
    return {
        "tabs": tabs,
        "sizes": [{"key": p["key"], "label": _size_label(p["account_size"]),
                   "short": _size_label(p["account_size"]).lstrip("$"), "pct": pct(i),
                   "on": p["key"] == sel["key"]} for i, p in enumerate(items)],
        "sel_idx": sel_idx, "sel_pct": pct(sel_idx),
        "size_full": f"${round(sel['account_size']):,}",
        "badge": ({"txt": "Best value", "cls": "b-gold"} if sel.get("popular")
                  else _HERO_BADGES.get(round(sel["account_size"]))),
        "path": path, "rules": rules, "first_days": first_days,
        "payout_every": max(0, int(settings.payout_interval_days)),
        "fee": f"{round(sel['price_usd']):,}", "fee_raw": round(sel["price_usd"]),
        "instant": instant,
        "target_pct": f"{sel['profit_target_p1']:g}",
        "target_usd": f"{round(sel['account_size'] * sel['profit_target_p1'] / 100):,}",
        "target_usd_raw": round(sel["account_size"] * sel["profit_target_p1"] / 100),
        "split": f"{sel['profit_split_pct']:g}",
        "cta_key": sel["key"],
        "cta_label": f"Start {_size_label(sel['account_size'])} challenge",
        "promo_any": any(p["promo_upgrade_size"] for p in prods),
    }


@app.get("/")
def home(request: Request):
    """Publiczna strona sprzedażowa (cennik/objectives z /api/products)."""
    # QR w podglądzie certyfikatu prowadzi na REALNĄ stronę weryfikacji —
    # atrapa kodu na landingu byłaby obietnicą bez pokrycia.
    # Katalog wstrzyknięty w HTML + konfigurator hero renderowany serwerowo:
    # panel jest kompletny w pierwszym paincie, bez błysku pustych "—".
    session = SessionLocal()
    try:
        prods = _products_payload(session, None, _kraj_z_ip(request))
    finally:
        session.close()
    # Rendery kroków: para jasny/ciemny (static/img/steps/step-N-light|dark[@2x].webp),
    # tło renderu = tło kafla danego motywu. Bez pliku karta pokazuje ikonę SVG.
    kroki = {n: f"/static/img/steps/step-{n}" for n in (1, 2, 3, 4)
             if (STATIC / "img" / "steps" / f"step-{n}-light.webp").exists()}
    return _page(request, "home.html",
                 sample_qr=_qr_svg(f"{_public_base(request)}/verify"),
                 products=prods, cfg=_cfg_ctx(prods), step_images=kroki,
                 fee_per_lot=terminal.FEE_PER_LOT_USD, ceny=_ceny_ctx(request))


def _ceny_ctx(request: Request) -> dict:
    """Kwoty wpisane w tekst stron (FAQ, opisy add-onów) — po cenie regionalnej
    kraju z IP, ta sama `regional.cena` co kasa. Helpdesk czyta faq.html z pliku
    i podstawia pod te zmienne ceny katalogowe (`helpdesk.ceny_katalogowe`)."""
    session = SessionLocal()
    try:
        reg = regional.region(session, _kraj_z_ip(request))
    finally:
        session.close()
    return helpdesk.ceny_katalogowe(lambda v: regional.cena(v, reg))


@app.get("/faq")
def faq_page(request: Request):
    return _page(request, "faq.html", ceny=_ceny_ctx(request))


@app.get("/trade")
@app.get("/trade/{symbol}")
def trade_page(request: Request, symbol: str = "BTCUSD"):
    """Terminal PTF. Symbol spoza listy (np. AUDUSD z landingu) otwiera BTCUSD
    z informacją, że ten rynek jest na razie tylko w MT5."""
    m = markets.get(symbol)
    # `</` w JSON-ie zamknąłby <script> — nazwy rynków go nie mają, ale bez ryzyka.
    lista = json.dumps(markets.public_list()).replace("</", "<\\/")
    return _page(request, "trade.html", symbol=m.sym if m else "BTCUSD",
                 missing_symbol=None if m else symbol.upper()[:16],
                 market_name=m.name if m else "Bitcoin", markets_json=lista)


@app.get("/contact")
def contact_page(request: Request):
    """Kontakt jak u dużych firm prop: najpierw FAQ, potem czat. Popularne
    pytania to te same artykuły, które widzi okienko pomocy."""
    session = SessionLocal()
    try:
        produkty = session.query(Product).all()
        arts = helpdesk.artykuly(str(TEMPLATES / "faq.html"), settings.site_name,
                                 settings.support_email, helpdesk.fakty(produkty))
    finally:
        session.close()
    kategorie = []
    for a in arts:
        if a["category"] not in kategorie:
            kategorie.append(a["category"])
    popularne_klucze = ["how do i start", "when do i get my mt5", "how do payouts work", "when is my challenge fee",
                        "how is the daily loss", "what if i fail"]
    popularne = [next((a for a in arts if a["title"].lower().startswith(k)), None) for k in popularne_klucze]
    return _page(request, "contact.html", kategorie=kategorie,
                 popularne=[a for a in popularne if a], slug=helpdesk._slug)


@app.get("/academy")
def academy_page(request: Request):
    mods = academy.modules()
    return _page(request, "academy.html", modules=mods, lessons=academy.LESSONS, cover=academy.cover_svg,
                 total_minutes=sum(m["minutes"] for m in mods))


@app.get("/academy/{slug}")
def academy_lesson_page(request: Request, slug: str):
    """Lekcja Academy: treść, spis lekcji modułu, poprzednia/następna."""
    les = academy.BY_SLUG.get(slug)
    if les is None:
        raise HTTPException(404, "Lesson not found")
    prev, nxt = academy.neighbours(les)
    body = les.body.replace("{{ site_name }}", html.escape(settings.site_name))
    return _page(request, "academy_lesson.html", lesson=les, body=body, module=academy.module_of(les),
                 modules=academy.modules(), prev=prev, next=nxt, cover=academy.cover_svg)


@app.get("/affiliate")
def affiliate_page(request: Request):
    return _page(request, "affiliate.html")


@app.get("/affiliate-terms")
def affiliate_terms_page(request: Request):
    return _page(request, "legal/affiliate-terms.html")


@app.get("/install")
def install_page(request: Request):
    """Instrukcja instalacji PWA (iOS: Dodaj do ekranu, Android: beforeinstallprompt)."""
    return _page(request, "install.html")


@app.get("/objectives")
def objectives_page(request: Request):
    """Tabela zasad, wcześniej sekcja na landingu.

    Katalog wstrzyknięty w HTML tak samo jak na `/`: tabelę wypełnia
    `renderObjectives()` z site.js, więc liczby nie mogą rozjechać się z tym,
    co sprzedaje sklep.
    """
    session = SessionLocal()
    try:
        return _page(request, "objectives.html",
                     products=_products_payload(session, None, _kraj_z_ip(request)))
    finally:
        session.close()


@app.get("/terms")
def terms_page(request: Request):
    return _page(request, "legal/terms.html")


@app.get("/privacy")
def privacy_page(request: Request):
    return _page(request, "legal/privacy.html")


@app.get("/risk-disclosure")
def risk_page(request: Request):
    return _page(request, "legal/risk-disclosure.html")


@app.get("/refund-policy")
def refund_page(request: Request):
    return _page(request, "legal/refund-policy.html")


@app.get("/withdrawal")
def withdrawal_page(request: Request):
    return _page(request, "legal/withdrawal.html")


@app.get("/complaints")
def complaints_page(request: Request):
    return _page(request, "legal/complaints.html")


@app.get("/restricted-countries")
def restricted_countries_page(request: Request):
    return _page(request, "legal/restricted-countries.html")


@app.get("/promotions-terms")
def promotions_terms_page(request: Request):
    return _page(request, "legal/promotions-terms.html")


def _zamowienie_po_tokenie(session, token: str) -> Order:
    o = (session.query(Order).filter(Order.pay_token == token).first()
         if token else None)
    if not o:
        raise HTTPException(404, "Payment link not found")
    return o


def _pozycja_zamowienia(session, o: Order) -> str:
    """Nazwa pozycji na paragonie Stripe'a i na stronie płatności."""
    produkt = session.query(Product).filter(Product.key == o.product_key).first()
    return f"{produkt.label if produkt else o.product_key} challenge"


@app.get("/pay/{token}")
def pay_page(request: Request, token: str):
    """Strona płatności za konkretne zamówienie, wystawiona ręcznie z panelu.

    Trafia tu klient, który dogadał zakup poza sklepem (np. na Telegramie).
    ZERO danych osobowych na stronie — link bywa przeklejany, a jedyne, co ma
    pokazywać, to za co i ile. Kasę Stripe'a otwiera dopiero przycisk, więc
    strona nie wygasa i można ją wysłać raz na zawsze.
    """
    session = SessionLocal()
    try:
        o = (session.query(Order).filter(Order.pay_token == token).first()
             if token else None)
        if not o:
            # Strona, nie goły JSON: pod tym adresem stoi KLIENT, a zamówienie
            # mogło zostać skasowane w panelu po wysłaniu mu linku.
            odp = _page(request, "pay.html", status="missing", promo=None,
                        item="", amount="", reference="", pay_token=token,
                        fx=False, brand_name=settings.site_name,
                        brand_logo="/static/img/logo.png",
                        rabat_list=None, rabat_usd=None, rabat_pct=None,
                        bogo=False, weekend=False, weekend_fee=None,
                        weekend_gratis=False, headline=None,
                        crypto_address=None, crypto_network=None)
            odp.status_code = 404
            return odp
        # Otwarcie linku to jedyny sygnał między „wysłałem mu linka" a wpłatą —
        # w dzienniku klienta odpowiada na „widział w ogóle tę stronę?".
        if o.trader_id:
            telemetry.track("pay_link_opened", o.trader_id, order=o.id)
        # Rabat partnera widać na stronie partnera (JSON niżej), a na NASZEJ
        # stronie płatności tego samego zamówienia nie było go wcale — klient
        # z tym samym linkiem widział inną obietnicę zależnie od domeny.
        rabat = _rabat_zamowienia(session, o)
        fx = (getattr(o, "brand", None) == "fx")
        return _page(request, "pay.html",
                     item=_pozycja_zamowienia(session, o),
                     amount=f"{o.amount_usd:,.2f}".removesuffix(".00"),
                     # Numer zamówienia nie ma prawa zdradzić marki, której
                     # klient z kanału FX nie zna — prefiks idzie za marką.
                     reference=(f"FX-{o.id}" if fx else f"PTF-{o.id}"),
                     status=o.status, pay_token=token,
                     bogo=bool(getattr(o, "bogo", False)),
                     # Weekend jako OSOBNY wiersz z kwotą (wzór: szczegóły
                     # zamówienia w portalu) — dzięki temu rachunek na stronie
                     # zamyka się co do centa: cennik − rabat + add-on = kwota.
                     weekend=bool(getattr(o, "weekend_trading", False)),
                     weekend_fee=f"{catalog.WEEKEND_ADDON_USD:,.2f}".removesuffix(".00"),
                     weekend_gratis=bool(getattr(o, "weekend_free", False)),
                     headline=getattr(o, "pay_headline", None),
                     rabat_list=(f"{rabat['list_amount_usd']:,.2f}".removesuffix(".00")
                                 if rabat else None),
                     rabat_usd=(f"{rabat['discount_usd']:,.2f}".removesuffix(".00")
                                if rabat else None),
                     rabat_pct=rabat.get("discount_pct"),
                     fx=fx,
                     brand_name=("Forex Passing" if fx else settings.site_name),
                     # Logo FX to to samo, co na papierze firmowym lead-maili;
                     # bez env-a zostaje sam napis (jak w lead_mail._papier).
                     brand_logo=((settings.lead_mail_logo_url or None) if fx
                                 else "/static/img/logo.png"),
                     crypto_address=(o.payment_address if o.status == "pending" else None),
                     crypto_network=o.payment_network,
                     # Belka „kup challenge, dostaniesz rozmiar wyżej" obiecuje
                     # mechanikę checkoutu, której to zamówienie NIE dostanie —
                     # kwota jest ustalona ręcznie. Na tej stronie jej nie ma.
                     promo=None)
    finally:
        session.close()


def _rabat_zamowienia(session, o: Order) -> dict:
    """Cena z cennika i to, co z niej zeszło — tylko dla zamówień ze STEMPLEM
    rabatu (`PARTNER…` z umowy partnerskiej albo `OFFER…` z ręcznego zamówienia).

    Rabat liczymy z LICZB tego zamówienia (cennik minus kwota), a nie z aktualnego
    `PARTNER_DISCOUNT_PCT`. Procent w env zmienia się szybciej, niż żyją zamówienia,
    a pokazanie dzisiejszej stawki na wczorajszym linku byłoby nieprawdą na stronie,
    gdzie ktoś zaraz wpisze numer karty.

    Sama kwota niższa od cennika to NIE rabat — admin mógł po prostu ustalić inną
    cenę i nikt niczego nie przekreślał. Pusty słownik też wtedy, gdy nie ma czego
    pokazać: kwota może wyjść równa cennikowi albo wyższa (dopłaty) — a przekreślona
    cena NIŻSZA od płaconej to najgorszy możliwy komunikat na stronie płatności.
    """
    stempel = (o.coupon or "").strip().upper()
    if not (stempel.startswith("PARTNER") or stempel.startswith("OFFER")):
        return {}
    prod = session.query(Product).filter(Product.key == o.product_key).first()
    if not prod:
        return {}
    katalog = round(float(prod.price_usd or 0), 2)
    kwota = round(float(o.amount_usd or 0), 2)
    # Add-on Weekend Trading siedzi w kwocie POZA rabatem (tak dolicza go i
    # checkout, i ręczne zamówienie) — na czas porównania z cennikiem PLANU
    # schodzi, inaczej rabat rozpuszcza się w dopłacie: procent kłamie, a przy
    # dopłacie większej od rabatu przekreślona cena znika w ogóle. Weekend
    # w prezencie w kwocie nie siedzi, więc nie ma czego zdejmować.
    if getattr(o, "weekend_trading", False) and not getattr(o, "weekend_free", False):
        kwota = round(kwota - catalog.WEEKEND_ADDON_USD, 2)
    if katalog <= kwota:
        return {}
    wynik = {"list_amount_usd": katalog, "discount_usd": round(katalog - kwota, 2)}
    pct = round((katalog - kwota) / katalog * 100)
    # Rabat drobniejszy niż pół procenta zaokrągla się do zera, a „−0%" przy
    # kwocie wygląda jak błąd — wtedy zostaje sama kwota, procent pomijamy.
    if pct >= 1:
        wynik["discount_pct"] = pct
    return wynik


@app.get("/api/pay/{token}")
def pay_order_public(request: Request, token: str,
                     x_partner_token: str | None = Header(default=None)):
    """To samo, co pokazuje `/pay/<token>`, tyle że w JSON — dla strony partnera.

    Partner sprzedaje pod własną marką i jego klient nie ma powodu lądować na
    naszej domenie w połowie zakupu. Jego serwer pyta tu o pozycję i kwotę,
    rysuje to u siebie, a przycisk woła zwykły `/api/pay/<token>/start`.

    Wychodzi dokładnie tyle, co ze strony płatności: pozycja, kwota, numer
    i status. ŻADNYCH danych osobowych — po drugiej stronie stoi cudzy serwer,
    a zamówienie zna mail i nazwisko kupującego.

    Sekret w nagłówku, mimo że sam token już jest wstępem do strony: to jest
    wejście dla jednej maszyny, nie dla przeglądarki. Bez nagłówka wyciekniony
    link stawałby się od razu API, po którym da się skryptować. CORS-a nie ma
    w całej aplikacji, więc przeglądarka i tak tu nie wejdzie.
    """
    oczekiwany = settings.partner_api_token
    if not oczekiwany or not x_partner_token or not secrets.compare_digest(
            x_partner_token, oczekiwany):
        raise HTTPException(401, "Unauthorized")
    # Limit na nieistniejące tokeny też przechodzi tędy — inaczej ktoś z ważnym
    # sekretem mógłby przez nas przelecieć listę zgadywanych linków.
    _rate_limit(request, "partner_pay", 60)

    session = SessionLocal()
    try:
        o = _zamowienie_po_tokenie(session, token)
        return {"item": _pozycja_zamowienia(session, o),
                "amount_usd": round(float(o.amount_usd or 0), 2),
                "currency": "USD",
                "reference": f"PTF-{o.id}",
                "status": o.status,
                # Jak z rabatem niżej: obiecane drugie konto, którego nie widać
                # na stronie płatności, istnieje tylko w rozmowie na Telegramie.
                "bogo": bool(getattr(o, "bogo", False)),
                "weekend_trading": bool(getattr(o, "weekend_trading", False)),
                # Bez flagi „gratis" i stawki partner nie odróżni weekendu
                # doliczonego do kwoty od podarowanego — i albo przemilczy
                # add-on, albo pokaże dopłatę, której w kwocie nie ma.
                "weekend_free": bool(getattr(o, "weekend_free", False)),
                "weekend_fee_usd": catalog.WEEKEND_ADDON_USD,
                "headline": getattr(o, "pay_headline", None),
                # Klient partnera dostał cenę niższą od cennikowej i ma prawo to
                # ZOBACZYĆ. Bez tego rabat istnieje wyłącznie w rozmowie na
                # Telegramie i w naszym raporcie — czyli dla kupującego wcale.
                **_rabat_zamowienia(session, o)}
    finally:
        session.close()


class PayStartIn(BaseModel):
    # The same declaration as the portal checkout (legal.DECLARATIONS);
    # consent_risk / consent_immediate are legacy fields, accepted and ignored.
    consent_terms: bool = False
    consent_risk: bool = False
    consent_immediate: bool = False


@app.post("/api/pay/{token}/start")
def pay_start(request: Request, token: str, payload: PayStartIn | None = None,
              x_partner_token: str | None = Header(default=None)):
    """Otwiera kasę dla linku /pay/<token>. Bez logowania — token JEST wstępem.

    Zamówienie ma już właściciela (admin wystawił je konkretnemu traderowi),
    więc płatność i tak wyląduje na jego koncie; wymaganie tu sesji zamieniłoby
    jeden klik w „najpierw się zaloguj" i psuło cały sens linku.

    Nagłówek z sekretem partnera jest OPCJONALNY i nie decyduje o dostępie —
    mówi tylko, KTO kliknął: nasza strona płatności czy strona partnera. Od tego
    zależy jedno, adres powrotu ze Stripe'a. Bez tego klient partnera po zapłacie
    ląduje na naszej domenie, pod marką, o której nikt mu nie mówił. Adresu nie
    bierzemy z żądania, tylko z własnej konfiguracji — inaczej ten nagłówek
    byłby otwartym przekierowaniem z kasy.
    """
    # Publiczny POST bez logowania: bez limitu każdy z linkiem (albo zgadujący
    # tokeny) mógłby taśmowo otwierać sesje Stripe. 10/min starcza człowiekowi
    # z nawiązką, a spamera zatrzymuje.
    _rate_limit(request, "pay_start", 10)
    session = SessionLocal()
    try:
        o = _zamowienie_po_tokenie(session, token)
        if o.status == "paid":
            raise HTTPException(400, "This order has already been paid.")
        if o.status != "pending":
            raise HTTPException(400, "This payment link is no longer active.")
        sekret = settings.partner_api_token
        od_partnera = bool(sekret and x_partner_token
                           and secrets.compare_digest(x_partner_token, sekret))
        powrot = (f"{settings.partner_pay_base_url}/pay/{o.pay_token}"
                  if od_partnera and settings.partner_pay_base_url else None)
        # Every page that opens this checkout must send the declaration: our own
        # /pay and a partner's page alike (Forex Passing forwards its checkbox
        # since 2026-12-04). Without it there is no proof with the order, so the
        # checkout does not open — the partner token does not waive it.
        if not (payload and payload.consent_terms):
            raise HTTPException(
                400, "Please accept the purchase declaration before continuing")
        if legal.is_restricted(_kraj_z_ip(request)):
            raise HTTPException(403, legal.RESTRICTED_MESSAGE)
        legal.record_consent(session, kind="pay_link", request=request,
                             trader_id=o.trader_id, order_id=o.id,
                             detail="terms+refund+risk"
                                    + ("; partner page" if od_partnera else ""))
        session.commit()
        if not settings.stripe_enabled:
            # Dev/mock: domknięcie robi portal (wymaga zalogowania), tak samo
            # jak przy zwykłym checkoucie bez kluczy Stripe'a.
            return {"checkout_url": f"{settings.app_base_url}/portal?mock_order={o.id}"}
        # Na paragonie Stripe'a add-on idzie w nazwie pozycji — dokładnie tak,
        # jak nazywa go zwykły checkout (billing.create_checkout).
        return {"checkout_url": billing.open_stripe_session(
            session, o,
            _pozycja_zamowienia(session, o)
            + (" + Weekend Trading" if getattr(o, "weekend_trading", False) else ""),
            powrot=powrot)}
    finally:
        session.close()


def _cert_preview(request, cert_token: str, trader_masked: str, acc: Account | None, *,
                  eyebrow: str, when, payout: Payout | None = None) -> dict:
    """Dane repliki dokumentu pokazywanej obok formularza weryfikacji.

    Dokładnie to, co widnieje na samym certyfikacie, z JEDNYM wyjątkiem:
    nazwisko jest maskowane. Certyfikat ma `noindex`, a /verify jest publicznie
    indeksowalne — pełne nazwisko zostaje na dokumencie.
    """
    data = (when or datetime.now(timezone.utc)).strftime("%d %b %Y")
    rozmiar = f"${(acc.initial_balance if acc else 0):,.0f}"
    if payout is not None:
        kwota, ikona = _cert_kwota(payout)
        return {"variant": "payout", "eyebrow": eyebrow, "amount_label": "For the amount of",
                "amount": kwota, "amount_icon": ikona, "person": trader_masked,
                "meta": [{"value": data, "label": "Date"},
                         {"value": rozmiar, "label": "Account size"}],
                "token": cert_token,
                "qr_svg": _qr_svg(f"{_public_base(request)}/verify/{cert_token}")}
    return {"variant": "pass", "eyebrow": eyebrow, "amount_label": "Account size",
            "amount": rozmiar, "person": trader_masked,
            "meta": [{"value": data, "label": "Date"},
                     {"value": f"{acc.steps}-Step" if acc and acc.steps else "Instant funding",
                      "label": "Program"}],
            "token": cert_token,
            "qr_svg": _qr_svg(f"{_public_base(request)}/verify/{cert_token}")}


@app.get("/verify")
@app.get("/verify/{cert_token}")
def verify_page(request: Request, cert_token: str | None = None):
    """Weryfikacja certyfikatu po ID — sygnał wiarygodności (wzorzec FTMO/OTF),
    u nas na PRAWDZIWEJ bazie. Nazwisko maskowane; pełne jest na samym certyfikacie.

    Sprawdzamy OBA rodzaje dokumentów: certyfikat konta (zaliczenie/funded) i
    certyfikat wypłaty. Numer z certyfikatu wypłaty też musi się tu weryfikować —
    inaczej odbiorca, który go dostał, słyszy „nie znaleziono".
    """
    result = None
    podglad = None   # replika dokumentu obok formularza (te same klasy co certyfikat)
    if cert_token:
        session = SessionLocal()

        def etykieta(a: Account | None) -> str:
            """Nazwa planu, nie klucz z bazy — „2-Step 100K", nie „2step-100k"."""
            if not a:
                return "—"
            prod = session.query(Product).filter(Product.key == a.product_key).first()
            return prod.label if prod else a.product_key

        try:
            cert = session.query(Certificate).filter(Certificate.cert_token == cert_token).first()
            acc = (session.get(Account, cert.account_id) if cert
                   else session.query(Account).filter(Account.cert_token == cert_token).first())
            payout = (session.query(Payout).filter(Payout.cert_token == cert_token).first()
                      if not acc else None)
            if cert and acc:
                result = {"found": True, "kind": "account", "open_url": f"/certificate/{cert_token}",
                          "trader": _mask_name(acc.trader_name),
                          "size": acc.initial_balance, "product": etykieta(acc),
                          "status": CERT_KINDS.get(cert.kind, ("Evaluation passed",))[0],
                          "token": cert_token}
                podglad = _cert_preview(request, cert_token, result["trader"], acc,
                                        eyebrow=CERT_KINDS.get(cert.kind, ("Evaluation passed",))[0],
                                        when=cert.issued_at)
            elif acc and _cert_eligible(acc):
                rodzaj = "funded" if acc.status == "funded" else "phase_1"
                result = {"found": True, "kind": "account", "open_url": f"/certificate/{cert_token}",
                          "trader": _mask_name(acc.trader_name),
                          "size": acc.initial_balance, "product": etykieta(acc),
                          "status": "Funded Trader" if acc.status == "funded" else "Evaluation Passed",
                          "token": cert_token}
                podglad = _cert_preview(request, cert_token, result["trader"], acc,
                                        eyebrow=CERT_KINDS[rodzaj][0],
                                        when=acc.closed_at or acc.created_at)
            elif payout:
                pacc = session.get(Account, payout.account_id)
                result = {"found": True, "kind": "payout", "open_url": f"/payout/{cert_token}",
                          "trader": _mask_name(pacc.trader_name if pacc else ""),
                          "size": (pacc.initial_balance if pacc else 0.0),
                          "product": etykieta(pacc),
                          "status": "Payout paid",
                          "amount": round(payout.trader_share, 2),
                          "coin": _cert_kwota(payout)[1],
                          "issued": payout.ts.strftime("%d %b %Y") if payout.ts else None,
                          "token": cert_token}
                podglad = _cert_preview(request, cert_token, result["trader"], pacc,
                                        eyebrow="Payout", when=payout.ts, payout=payout)
            else:
                result = {"found": False}
        finally:
            session.close()
    return _page(request, "verify.html", result=result, preview=podglad,
                 token=cert_token or "",
                 sample_qr=_qr_svg(f"{_public_base(request)}/verify"))


def _admin_z_ciasteczka(request: Request) -> Trader | None:
    """Trader-administrator z ciasteczka sesji albo None.

    Ciasteczko slozy WYLACZNIE do wpuszczania na strone panelu — API dalej
    uwierzytelnia sie naglowkiem Authorization. Dzieki temu samo istnienie
    ciasteczka nie otwiera drogi do zadan CSRF: cudza strona moze je dolaczyc
    do requestu, ale nie do naglowka.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return auth.admin_z_tokenu(token)


@app.get("/admin")
def dashboard(request: Request):
    """Panel admina — dla kogokolwiek innego ta strona po prostu nie istnieje.

    Zwracamy 404, a nie 401/403 i nie przekierowanie: odpowiedz „brak dostepu"
    potwierdzalaby, ze pod tym adresem cos jest. Przy 404 osoba bez sesji
    administratora nie dowie sie nawet, ze panel istnieje, ani jak wyglada jego
    nawigacja.

    Wyjatek `?pwa=1`: zainstalowana na telefonie PWA admina startuje z
    `/admin?pwa=1` (manifest-admin.json), a na iOS instalacja ma WLASNY,
    pusty slojik ciasteczek — zimny start bez tej furtki to martwy ekran 404
    bez paska adresu. Furtka oddaje wylacznie goly szkielet: renderuje sie
    niewidoczny (`visibility:hidden`) i admin-panel.js bez waznego tokenu
    natychmiast odbija na /portal?next=/admin. Struktura panelu i tak jest
    jawna w /static/js/admin-panel.js, wiec 404 chroni fakt istnienia adresu,
    nie tresc — a adres z `?pwa=1` zna tylko ten, kto zna panel.
    """
    if _admin_z_ciasteczka(request) is None \
            and request.query_params.get("pwa") != "1":
        raise HTTPException(404, "Not Found")
    # Render przez Jinja (nie FileResponse), żeby nazwa marki szła z SITE_NAME
    # zamiast być wpisana na sztywno w dwóch dodatkowych miejscach.
    return _page(request, "dashboard.html")


@app.get("/docs", include_in_schema=False)
def api_docs(request: Request):
    """Swagger tylko dla admina — ta sama bramka i ten sam 404 co /admin.

    Publiczne /docs to darmowa mapa całego API (łącznie z endpointami
    administracyjnymi) dla każdego ciekawskiego.
    """
    if _admin_z_ciasteczka(request) is None:
        raise HTTPException(404, "Not Found")
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(openapi_url="/openapi.json",
                               title=f"{settings.site_name} API")


@app.get("/openapi.json", include_in_schema=False)
def api_openapi(request: Request):
    if _admin_z_ciasteczka(request) is None:
        raise HTTPException(404, "Not Found")
    return app.openapi()


@app.get("/portal")
def portal(request: Request):
    # Konto administratora ma WYLACZNIE panel admina — portal tradera dla niego
    # nie istnieje, wiec zalogowany admin jest odsylany od progu. Bez sesji
    # admina strona dziala normalnie: to tu jest jedyny ekran logowania,
    # takze dla administratorow.
    # Wyjatek ?impersonate=: swiadome wejscie admina „oczami klienta" (przycisk
    # w panelu). Bez furtki odbicie ucina impersonacje dokladnie na tej
    # maszynie, ktora JEST zalogowana jako admin — czyli jedynej, gdzie
    # przycisk w ogole wystepuje. Sam parametr nic nie otwiera: bez waznego
    # tokenu w srodku portal pokazuje zwykly ekran logowania.
    if _admin_z_ciasteczka(request) is not None \
            and "impersonate" not in request.query_params:
        return RedirectResponse("/admin", status_code=302)
    return _page(request, "portal.html")
