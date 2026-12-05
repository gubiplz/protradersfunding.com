"""Modele ORM.

Account trzyma konfigurację reguł + bieżący stan runtime (equity, peak, baseline
dnia, liczniki). Dochodzą modele biznesowe prop firmy: Trader (konto klienta),
Product (plan challenge'a), Order (zakup przez Stripe), PayoutRequest (wypłata)."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import event as _sa_event
from sqlalchemy import (BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
#  Trader — konto klienta (onboarding/login)                                  #
# --------------------------------------------------------------------------- #
class Trader(Base):
    __tablename__ = "traders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # Konto założone ZA klienta (ręczne zamówienie, import wypłat): hasło jest
    # losowe i nie zna go nikt, łącznie z nami. Bez tej flagi mail „gotowe,
    # zaloguj się" wysyła człowieka pod drzwi, do których nie ma klucza.
    must_set_password: Mapped[bool] = mapped_column(Boolean, default=False)
    # Czy klient ZNA swoje hasło. False = konto z Google (hasło losowe, nikt
    # go nie zna) — portal pozwala wtedy ustawić hasło bez „obecnego".
    # NULL = konto sprzed tej kolumny: patrz main._haslo_ustawione.
    password_set: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Zmiana adresu e-mail: nowy adres czeka, aż klient wpisze kod wysłany na
    # OBECNY adres. Kod trzymany jako skrót HMAC, nie jawnie.
    pending_email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    email_change_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email_change_expires: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_change_attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    full_name: Mapped[str] = mapped_column(String(120), default="")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)

    # Dane wymagane przez formularz rejestracji konta demo MT5 (zbierane przy płatności).
    first_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # ISO2 kraju wybranego przy numerze. Dopuszczalna długość numeru zależy od
    # kraju, a z samego „+1" nie da się odtworzyć, czy to USA, Kanada, czy
    # któraś z wysp karaibskich — dlatego wybór trzymamy osobno.
    phone_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # Kraj z IP (nagłówek `x-vercel-ip-country`) przy rejestracji i przy
    # ostatnim logowaniu. Dwa osobne, bo odpowiadają na dwa pytania: skąd ten
    # człowiek PRZYSZEDŁ i skąd DZIŚ wchodzi. Konto założone za klienta przez
    # panel nie ma pierwszego — dostaje drugie przy pierwszym wejściu. Sam sygnał,
    # nie werdykt: co z niego wynika, liczy `origin.pochodzenie()`.
    signup_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    last_login_country: Mapped[str | None] = mapped_column(String(2), nullable=True)

    # program afiliacyjny / referral
    referral_code: Mapped[str | None] = mapped_column(String(16), unique=True, index=True, nullable=True)
    # Indeks: /api/auth/me liczy poleconych i prowizje przy KAZDYM wejsciu do
    # portalu, a bez niego oba zapytania skanuja cala tabele traderow.
    referred_by: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)

    # KYC
    kyc_status: Mapped[str] = mapped_column(String(16), default="none")  # none|pending|approved|rejected
    kyc_fullname: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kyc_country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kyc_doc_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kyc_dob: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kyc_address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    kyc_id_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kyc_id_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # nazwy plikow dokumentow w backend/uploads/kyc/{trader_id}/ (podglad tylko admin)
    kyc_doc_front: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kyc_doc_back: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kyc_doc_residence: Mapped[str | None] = mapped_column(String(80), nullable=True)

    # preferencje powiadomien e-mail (Settings -> Notification Preferences)
    notify_updates: Mapped[bool] = mapped_column(Boolean, default=True)     # welcome/creds/kyc
    notify_trading: Mapped[bool] = mapped_column(Boolean, default=True)     # fazy/funded/breach
    notify_payouts: Mapped[bool] = mapped_column(Boolean, default=True)
    # Przypomnienia o porzuconym checkoucie i oferty. Domyślnie wyłączone: tylko po wyraźnej zgodzie
    # (checkbox przy rejestracji albo przełącznik w ustawieniach) — decyzja właściciela 27.11.
    notify_marketing: Mapped[bool] = mapped_column(Boolean, default=False)
    # Wylogowanie: tokeny sesji wydane przed ta chwila przestaja dzialac (na wszystkich urzadzeniach).
    sessions_revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Admin: IP potwierdzone kodem z Telegrama (JSON, ostatnie 10). Z nich logowanie
    # idzie bez kodu; NULL/pusta lista = każde logowanie prosi o kod.
    trusted_ips: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Preferencje UI (JSON jako string, np. {"sort": {...}}) — zapisywane z
    # portalu i panelu admina przez PATCH /api/me, trzymane na koncie.
    # Dla adminów niesie też `admin_push` (wyciszone kategorie web pushy).
    ui_prefs: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    # Parowanie z kontem Telegram (desk): od sparowania przyciski na kanale
    # LEADS podpisują się mailem konta zamiast imieniem z Telegrama. Kod jest
    # jednorazowy — wydaje go panel, konsumuje `/start <kod>` w DM z botem.
    telegram_user_id: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    telegram_link_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # Nick (@username albo imię) złapany przy /start — panel pokazuje po nim,
    # KTÓRE konto Telegram jest podpięte, nie tylko że „jakieś" jest.
    telegram_username: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Weryfikacja adresu e-mail: nowi traderzy dostają 6-cyfrowy kod przy
    # rejestracji; istniejące konta są uznane za zweryfikowane (DEFAULT TRUE).
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verify_code: Mapped[str | None] = mapped_column(String(6), nullable=True)
    # Adres sprowadzony do jednej postaci (Gmail bez kropek i „+tag") — pilnuje,
    # żeby jedna skrzynka nie założyła wielu kont. Ustawia się sam przy każdej
    # zmianie `email` (nasłuch na dole pliku), nikt nie wpisuje go ręcznie.
    email_canon: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # Konto założone w trakcie nalotu rejestracji (main.nalot_trwa): działa
    # normalnie, ale darmowa Trade Case i maile marketingowe czekają, aż admin
    # je zwolni w Clients → Held.
    signup_hold: Mapped[bool] = mapped_column(Boolean, default=False)

    # Portfel do wypłat. Zapisuje się przy pierwszej wypłacie (po akceptacji
    # admina) i jest podpowiadany przy kolejnych. Zmiana zapisanego portfela
    # wymaga 6-cyfrowego kodu z maila — kod jest przypięty do KONKRETNEGO nowego
    # adresu (`payout_wallet_new`), żeby nie dało się podmienić adresu po kodzie.
    payout_network: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payout_address: Mapped[str | None] = mapped_column(String(120), nullable=True)
    payout_wallet_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payout_wallet_new: Mapped[str | None] = mapped_column(String(160), nullable=True)
    payout_wallet_code: Mapped[str | None] = mapped_column(String(6), nullable=True)
    payout_wallet_code_exp: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Moment akceptacji regulaminu i polityki prywatności przy rejestracji
    # (checkbox jest wymagany; konta sprzed wdrożenia mają NULL).
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Stabilny identyfikator Google (claim `sub` z id_tokenu) — konto założone
    # lub podpięte przez „Sign in with Google". E-mail może się u Google
    # zmienić, sub nigdy.
    google_sub: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # Kredyty sklepowe (USD) — nadaje admin, automatycznie odliczane od ceny
    # nastepnego zakupu w checkoucie. Pelna historia w tabeli credit_ledger.
    credits_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # Prośba o weryfikację wysłana z panelu. Otwiera KYC temu traderowi nawet bez
    # konta funded (patrz `main.kyc_dostepne`) — admin świadomie o dokumenty
    # poprosił, więc bramka od zbierania skanów „na zapas" już go nie dotyczy.
    kyc_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Portal wstrzymany do czasu akceptacji dokumentów (`auth.current_trader`).
    # Darmowy challenge dostaje ktoś, kogo jeszcze nie znamy, a prezent ściąga
    # dublerów — więc konto z kanału FREE żyje na MT5, ale portal otwiera się
    # dopiero po weryfikacji. Approve zdejmuje flagę.
    kyc_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    kyc_submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kyc_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Powód odrzucenia KYC — pokazywany traderowi w portalu i w mailu;
    # czyszczony przy approve/reset.
    kyc_reject_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # engagement (portal mobilny): dzienny check-in + mystery reveal
    checkin_streak: Mapped[int] = mapped_column(Integer, default=0)
    checkin_last: Mapped[str | None] = mapped_column(String(10), nullable=True)     # UTC "YYYY-MM-DD"
    bonus_points: Mapped[int] = mapped_column(Integer, default=0)
    # Punkty juz wymienione na kody rabatowe. Saldo do wydania to
    # (wydane na challenge'e + bonus_points) - points_spent. TIER liczy sie z
    # sumy DOZYWOTNIEJ, wiec skorzystanie z nagrody nie cofa nikogo ze statusu.
    points_spent: Mapped[int] = mapped_column(Integer, default=0)
    reveal_last: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reveal_payload: Mapped[str | None] = mapped_column(String(240), nullable=True)  # JSON dzisiejszego wyniku
    streak_freezes: Mapped[int] = mapped_column(Integer, default=1)                 # ratuje serię po 1 dniu przerwy
    # Klucze obserwacji z dwóch ostatnich przeglądów tygodnia, po przecinku,
    # najnowszy pierwszy. Bez tego ten sam wniosek („jeden dzień zrobił tydzień")
    # wracałby w każdy poniedziałek i przestałby cokolwiek znaczyć.
    weekly_rules: Mapped[str | None] = mapped_column(String(40), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    accounts: Mapped[list["Account"]] = relationship(back_populates="trader")
    orders: Mapped[list["Order"]] = relationship(back_populates="trader")


# --------------------------------------------------------------------------- #
#  Product — plan challenge'a sprzedawany w sklepie                           #
# --------------------------------------------------------------------------- #
class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(120))
    account_size: Mapped[float] = mapped_column(Float)
    steps: Mapped[int] = mapped_column(Integer, default=2)          # 1-step / 2-step
    price_usd: Mapped[float] = mapped_column(Float)

    profit_target_p1: Mapped[float] = mapped_column(Float, default=8)
    profit_target_p2: Mapped[float] = mapped_column(Float, default=5)
    max_daily_loss_pct: Mapped[float] = mapped_column(Float, default=5)
    max_overall_loss_pct: Mapped[float] = mapped_column(Float, default=10)
    drawdown_type: Mapped[str] = mapped_column(String(16), default="static")
    min_trading_days: Mapped[int] = mapped_column(Integer, default=4)
    profit_split_pct: Mapped[float] = mapped_column(Float, default=80)
    # Limit lacznego wolumenu otwartych pozycji (w lotach) — anty-„fullport”.
    max_lots: Mapped[float] = mapped_column(Float, default=6.0)
    consistency_pct: Mapped[float] = mapped_column(Float, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# --------------------------------------------------------------------------- #
#  Order — zakup challenge'a (Stripe lub mock)                                #
# --------------------------------------------------------------------------- #
class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    product_key: Mapped[str] = mapped_column(String(48))
    amount_usd: Mapped[float] = mapped_column(Float)
    coupon: Mapped[str | None] = mapped_column(String(48), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")   # pending|paid|failed
    provider: Mapped[str] = mapped_column(String(16), default="mock")    # stripe|mock
    stripe_session_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # BOGO: klucz produktu, za ktory klient zaplacil (gdy admin przyznaje wiekszy tier)
    bogo_paid_key: Mapped[str | None] = mapped_column(String(48), nullable=True)
    # Buy 1 Get 1 Free: po oplaceniu tego zamowienia provisioning dorzuca drugie
    # konto tego samego rozmiaru jako grant. Stemplowane przy TWORZENIU zamowienia
    # (globalna promocja albo decyzja admina per lead), nie przy platnosci — dzieki
    # temu wylaczenie promocji nie zabiera BOGO klientom z linkiem juz w reku.
    bogo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on Weekend Trading ($199): 2 dodatkowe dni handlu w tygodniu.
    weekend_trading: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on Split Boost: +10 pp do profit splitu (tylko Instant Funding).
    addon_split_boost: Mapped[bool] = mapped_column(Boolean, default=False)
    # Dawny Express Payout ($49, kolejka) — wycofany ze sprzedaży; kolumna zostaje
    # dla starych zamówień. Nowy add-on częstotliwości: On-demand Payout.
    addon_express_payout: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on On-demand Payout: bez limitu 14 dni między wnioskami na tym koncie.
    addon_ondemand_payout: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on Copytrading ($299): zgoda na kopiowanie miedzy wlasnymi kontami
    # i na wiele urzadzen. Pociaga za soba REALNY rachunek MT5 — patrz
    # `provisioning.chce_realnego_mt5`. Widoczność w koszyku: AppSetting
    # `copytrading_offered` (panel admina).
    addon_copytrading: Mapped[bool] = mapped_column(Boolean, default=False)
    # Kredyty sklepowe odliczone od ceny tego zamowienia. Saldo tradera schodzi
    # dopiero przy DOMKNIECIU platnosci — porzucony checkout nie pali srodkow.
    credits_used: Mapped[float] = mapped_column(Float, default=0.0)
    # Oferta flash sale, ktora wygrala wycene tego zamowienia. Stemplowana przy
    # TWORZENIU zamowienia (jak `bogo`): oferta wygasla miedzy koszykiem a
    # zaplata honoruje cene z zamowienia, a provisioning wie, co oznaczyc jako
    # zuzyte po domknieciu platnosci.
    flash_offer_id: Mapped[int | None] = mapped_column(ForeignKey("flash_offers.id"), nullable=True)
    # Reczna flaga admina dla nieoplaconych zamowien: NULL | awaiting_crypto
    flag: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Powod recznego oznaczenia jako failed — widoczny w panelu przy statusie.
    fail_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Adres, na ktory klient ma wyslac wplate przy platnosci poza Stripe'em.
    # Wpisywany RECZNIE przy zamowieniu i trzymany PRZY NIM, bo adresy sa
    # rotowane: mail ma pokazac dokladnie ten, ktory admin podal dla tej wplaty,
    # a po miesiacach da sie odtworzyc, gdzie te pieniadze mialy trafic.
    payment_address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    payment_network: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Token linku /pay/<token> — strona platnosci wystawiona recznie z panelu
    # (klient pisze na Telegramie, dostaje jeden link). Nieodgadywalny, bo strona
    # jest publiczna; sesje Stripe'a zaklada dopiero klikniecie, wiec link nie
    # wygasa i `stripe_session_id` dalej pilnuje webhooka.
    pay_token: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    # Marka strony /pay/<token>: NULL/'ptf' = ProTradersFunding, 'fx' = barwy
    # Forex Passing (klienci z tamtego kanalu nie znaja marki PTF).
    brand: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Cena regionalna (PPP), od ktorej liczono zamowienie: "T3-IN" = prog T3,
    # kraj IN. NULL = cena katalogowa. Osobna kolumna, nie `coupon` — kupon
    # czytaja provisioning (kody PF-) i strona /pay (stemple PARTNER/OFFER).
    regional: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Czym faktycznie zaplacono (card / upi / usdt_trc20 …) i kraj tej metody
    # (kraj wydawcy karty; UPI = IN). Best-effort po platnosci — sluzy do flagi
    # „cena regionalna, a karta z innego kraju”, nigdy nie blokuje konta.
    pay_method: Mapped[str | None] = mapped_column(String(24), nullable=True)
    pay_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # Hash transakcji TRON, ktora oplacila zamowienie krypto (automat albo admin).
    crypto_tx: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # TXID wklejony przez klienta w oknie platnosci („I've sent it”). Przelew
    # z tym hashem placi zamowienie takze przy innej kwocie (nadplata, kwota
    # z gieldy), byle nie mniejszej niz nalezna — patrz crypto_pay.sprawdz.
    crypto_tx_claim: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Po oplaceniu konto otwiera sie od razu jako funded (pomija ewaluacje) —
    # oferta imienna z panelu, niezaleznie od liczby krokow planu.
    open_funded: Mapped[bool] = mapped_column(Boolean, default=False)
    # Weekend Trading w prezencie: add-on wchodzi na konto, ale $199 NIE siedzi
    # w kwocie. Bez tego sladu strona /pay liczylaby rabat od kwoty minus 199
    # i przekreslony cennik klamalby procentem.
    weekend_free: Mapped[bool] = mapped_column(Boolean, default=False)
    # Wlasny naglowek strony /pay (np. „Weekend Flash Sale"); NULL = domyslny.
    pay_headline: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Znacznik wyslanego maila „platnosc nie doszla do skutku". Siedzi PRZY
    # ZAMOWIENIU, nie przy traderze, bo tylko to daje jeden mail na jedna
    # porzucona probe — ta sama osoba moze porzucic checkout kilka razy.
    recovery_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Drugi mail porzuconego checkoutu: jednorazowy rabat (FlashOffer) dla tej osoby i tego planu.
    recovery_offer_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Indeks: zamowienia konta czyta sie w petli po kontach (lista kont,
    # ranking, faktury) — bez niego kazdy obrot skanuje cala tabele zamowien.
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    trader: Mapped[Trader] = relationship(back_populates="orders")


# --------------------------------------------------------------------------- #
#  Centrum powiadomień w portalu (dzwonek); subskrypcje push — PushSubscription
#  na końcu pliku                                                             #
# --------------------------------------------------------------------------- #
class Notification(Base):
    """Wpis w centrum powiadomień (dzwonek w portalu). Trzymamy najnowsze 50
    na tradera — starsze kasuje retencja przy insercie."""
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    event: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(400), default="")
    url: Mapped[str] = mapped_column(String(200), default="/portal")
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


# --------------------------------------------------------------------------- #
#  CreditLedger — historia kredytów sklepowych (zasilenia admina i zużycie)   #
# --------------------------------------------------------------------------- #
class CreditLedger(Base):
    __tablename__ = "credit_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    amount: Mapped[float] = mapped_column(Float)     # dodatni = zasilenie, ujemny = zużycie/korekta
    note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


# --------------------------------------------------------------------------- #
#  RewardCode — kod rabatowy KUPIONY za punkty lojalnosciowe                  #
# --------------------------------------------------------------------------- #
class RewardCode(Base):
    """Osobisty kod jednorazowy, wymieniony przez tradera za punkty.

    Osobny byt, bo zadna z istniejacych rzeczy tego nie unosi: `catalog.COUPONS`
    to zaszyty slownik kodow GLOBALNYCH (kazdy zna, kazdy uzyje, bez konca), a
    `Trader.reveal_payload` trzyma JEDEN slot nadpisywany kazdego dnia — kod
    kupiony za punkty zginalby traderowi przy nastepnym losowaniu.

    Jednorazowosc pilnuje `used_at`: kod schodzi dopiero przy DOMKNIECIU
    platnosci (provisioning), tak samo jak kredyty sklepowe, wiec porzucony
    checkout go nie pali.
    """
    __tablename__ = "reward_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    pct: Mapped[float] = mapped_column(Float)              # procent znizki
    points_spent: Mapped[int] = mapped_column(Integer)     # ile punktow kosztowal
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)


# --------------------------------------------------------------------------- #
#  RewardCase — darmowa „Trade Case": jedna skrzynka na tradera               #
# --------------------------------------------------------------------------- #
class RewardCase(Base):
    """Wynik otwarcia darmowej skrzynki (app/trade_case.py).

    UNIQUE na `trader_id` to twarda bramka „jedna skrzynka na tradera": dwa
    równoległe otwarcia (SQLite nie zna FOR UPDATE) przegrywają na INSERT-cie,
    a nie dopiero w aplikacji. Nagroda jest zapisana w wierszu wprost (typ,
    etykieta, wartość), bo konfiguracja puli w panelu może się zmienić po
    otwarciu — trader ma dalej widzieć to, co wygrał.

    `reward_code_id` i `account_id` są zwykłymi liczbami, bez FK: kasowanie
    konta albo kodu z panelu nie może się wywrócić na tej tabeli.
    """
    __tablename__ = "reward_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), unique=True, index=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    card_index: Mapped[int] = mapped_column(Integer, default=0)          # karta kliknięta (0..2)
    prize_key: Mapped[str] = mapped_column(String(40))
    prize_type: Mapped[str] = mapped_column(String(12))                  # code | account | points
    prize_label: Mapped[str] = mapped_column(String(80))
    prize_value: Mapped[float | None] = mapped_column(Float, nullable=True)  # pct albo punkty
    reward_code_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # JSON: product_key, etykiety dwóch pozostałych kart (kosmetyka odsłony)
    payload: Mapped[str] = mapped_column(Text, default="")


# --------------------------------------------------------------------------- #
#  FlashOffer — reczna oferta flash sale (cross-sell)                         #
# --------------------------------------------------------------------------- #
class FlashOffer(Base):
    """Procent znizki na wskazane plany, w oknie czasowym, imiennie albo globalnie.

    Osobny byt, bo nic istniejacego tego nie unosi: `catalog.COUPONS` to zaszyty
    slownik wymagajacy wdrozenia kodu, a `RewardCode` ma obowiazkowe
    `points_spent`, jest twardo per-trader i czytaja go widoki lojalnosciowe —
    oferta wyplynelaby traderowi na liscie „kodow kupionych za punkty".

    Stan (pending/active/expired/used/cancelled) jest WYLICZANY z dat
    (`offers.status`), nie trzymany w kolumnie — nikt nie chodzi tu cronem,
    wiec kolumna statusu rozjechalaby sie z zegarem.
    """
    __tablename__ = "flash_offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    discount_pct: Mapped[float] = mapped_column(Float)
    # NULL = oferta globalna (widzi ja kazdy w portalu i publiczny sklep)
    trader_id: Mapped[int | None] = mapped_column(ForeignKey("traders.id"), nullable=True, index=True)
    # all | 2step | instant | keys — rodziny lapia tez plany dodane do katalogu
    # juz PO wystawieniu oferty; `keys` to jawna lista CSV w `plan_keys`.
    scope: Mapped[str] = mapped_column(String(16), default="all")
    plan_keys: Mapped[str | None] = mapped_column(String(400), nullable=True)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    # Jednorazowosc ma sens tylko imiennie; globalna jednorazowa bylaby wyscigiem
    # „kto pierwszy" — endpoint wymusza False dla globalnych.
    single_use: Mapped[bool] = mapped_column(Boolean, default=False)
    # Grafika maila o ofercie (notify.CAMPAIGN_TEMPLATES); NULL = Flash Sale.
    email_template: Mapped[str | None] = mapped_column(String(40), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


# --------------------------------------------------------------------------- #
#  AchievementReward — nagroda za prog odznak (3/8, 5/8, 8/8)                 #
# --------------------------------------------------------------------------- #
class AchievementReward(Base):
    """Slad odebrania nagrody za prog odznak. Jeden wiersz = jeden odbior.

    Osobna tabela, a nie flaga na traderze, bo jednorazowosc ma pilnowac BAZA:
    `UniqueConstraint(trader_id, tier)` zamyka wyscig dwoch rownoleglych klikniec
    „Claim" mocniej niz jakikolwiek `if` w kodzie. Sama nagroda mieszka tam,
    gdzie jej miejsce — kod rabatowy w `reward_codes`, przyznane konto w
    `accounts` — a tutaj zostaje tylko wskaznik.
    """
    __tablename__ = "achievement_rewards"
    __table_args__ = (UniqueConstraint("trader_id", "tier", name="uq_ach_reward_trader_tier"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    tier: Mapped[int] = mapped_column(Integer)             # ile odznak: 3, 5, 8
    code: Mapped[str | None] = mapped_column(String(24), nullable=True)      # nagroda = kod rabatowy
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)  # nagroda = konto
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


# --------------------------------------------------------------------------- #
#  Account — konto challenge / funded                                         #
# --------------------------------------------------------------------------- #
class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Blokada optymistyczna: każdy zapis ORM dokłada `WHERE row_version = :stara`
    # i podbija licznik. Tick pollera trzyma konto w pamięci przez wywołania
    # sieciowe — bez tego potrafił nadpisać saldo zmienione w tym czasie przez
    # zatwierdzenie wypłaty (zysk wracał i dało się go wypłacić drugi raz).
    # Przegrany dostaje StaleDataError: tick pomija konto do następnego
    # przebiegu, request z panelu dostaje 409 „spróbuj ponownie".
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    __mapper_args__ = {"version_id_col": row_version}
    login: Mapped[str] = mapped_column(String(64), index=True)
    trader_name: Mapped[str] = mapped_column(String(120), default="")
    trader_id: Mapped[int | None] = mapped_column(ForeignKey("traders.id"), nullable=True, index=True)
    metaapi_account_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # poświadczenia platformy MT5 dostarczane traderowi
    platform_login: Mapped[str | None] = mapped_column(String(64), nullable=True)
    platform_password: Mapped[str | None] = mapped_column(String(64), nullable=True)
    platform_server: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Kolumna zostaje dla kont zalozonych wczesniej; NIC juz jej nie zapisuje
    # ani nie pokazuje — hasla inwestora nie generujemy.
    platform_investor_password: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Czy za kontem stoi REALNY rachunek MT5. False = poswiadczenia wygenerowane
    # lokalnie; feed musi takie konto pominac, inaczej probowalby sie logowac do
    # web terminala loginem, ktorego tam nie ma.
    mt5_backed: Mapped[bool] = mapped_column(Boolean, default=True)

    # Skad wzielo sie konto: zakup klienta czy przyznanie przez admina
    # (promocja/BOGO/rekompensata). Trader widzi to w portalu i w mailu.
    source: Mapped[str] = mapped_column(String(16), default="purchase")   # purchase|grant
    grant_note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # BOGO: rozmiar tieru, za ktory klient FAKTYCZNIE zaplacil. Bez tego pola
    # zdanie „you paid for the $25K tier” byloby zmyslone — jest albo prawdziwe,
    # albo mail w ogole go nie zawiera.
    bogo_paid_size: Mapped[float | None] = mapped_column(Float, nullable=True)
    weekend_trading: Mapped[bool] = mapped_column(Boolean, default=False)
    # Dawny Express Payout — wycofany; zostaje dla kont już sprzedanych.
    express_payout: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on On-demand Payout: interval między wnioskami = 0 (pomija bi-weekly).
    ondemand_payout: Mapped[bool] = mapped_column(Boolean, default=False)
    # Add-on Copytrading kupiony przy checkoucie. Dwa skutki: (1) traderowi
    # wolno kopiowac transakcje miedzy swoimi kontami i uzywac wielu urzadzen,
    # wiec panel NIE moze breachowac takiego konta za kopiowanie; (2) tylko
    # takie konto dostaje realny rachunek MT5 i realny odczyt equity.
    # Oferta bywa wyłączona w panelu (`copytrading_offered`); kupione konta
    # zachowują uprawnienie.
    copytrading: Mapped[bool] = mapped_column(Boolean, default=False)

    # --- Terminal PTF (zakładka Trade) ---
    # `terminal_used`: konto handlowało w terminalu, więc jego saldo prowadzi
    # NASZA księga (`trades` z source='terminal') — feed nie może go nadpisać.
    # `terminal_open`: są otwarte pozycje albo zlecenia oczekujące; po tym
    # tick ryzyka wybiera konta do przeliczenia co minutę.
    # `terminal_sync_at`: ostatni przegląd (midy). `terminal_candle_at`: do której
    # chwili przejrzano PEŁNE świece 1m — osobno, bo odświeżanie co kilkanaście
    # sekund przesuwa sync, a knoty między odczytami muszą zostać sprawdzone.
    terminal_used: Mapped[bool] = mapped_column(Boolean, default=False)
    terminal_open: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Admin odciął to konto od terminala: logowanie odmawia, otwarte sesje wygasają.
    terminal_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Zgoda klienta na zarządzanie kontem (daje ją sam w terminalu). Bez niej nie ma żywej końcówki.
    managed_consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    managed_consent_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    managed_consent_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    terminal_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    terminal_candle_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    terminal_eval_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # --- Trade BOT (admin) ---
    # Gdy wlaczony, konto NIE jest czytane z MT5 — snapshoty generuje tradebot.py.
    bot_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Odcięcie od handlu po breachu (zamknięcie pozycji + undeploy) nie udało
    # się — tick ryzyka ponawia je, zamiast zostawić konto grające na MT5.
    enforcement_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    enforcement_attempts: Mapped[int] = mapped_column(Integer, default=0)
    bot_seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bot_style: Mapped[str | None] = mapped_column(String(16), nullable=True)   # scalper|balanced|swing
    bot_pace: Mapped[str | None] = mapped_column(String(16), nullable=True)    # light|steady|busy
    bot_target_pct: Mapped[float] = mapped_column(Float, default=0.0)          # 0 = bez limitu
    # Pauza: bot NIE otwiera nowych pozycji, ale konto zostaje pod jego kontrolą
    # (saldo nie resynchronizuje sie do feedu, jak przy pelnym Stopie).
    bot_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    bot_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Kierunek jazdy: 'profit' = bot idzie w gore do sufitu `bot_target_pct`,
    # 'doom' = zjezdza na podloge drawdownu, zeby konto poleglo z reki silnika
    # regul (Breach o normalnym typie), a nie kliknieciem admina.
    bot_mode: Mapped[str] = mapped_column(String(16), default="profit")
    # Do kiedy ma potrwac zjazd — z tego wychodzi dzienna porcja straty.
    bot_doom_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Ktora podloga ma pasc: 'overall' (max drawdown) albo 'daily' (limit dnia).
    bot_doom_limit: Mapped[str] = mapped_column(String(16), default="overall")
    # Do kiedy bot ma dojsc do sufitu `bot_target_pct` — z tego wychodzi dzienna
    # porcja zysku (lustro `bot_doom_deadline` dla jazdy w gore).
    bot_target_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Recznie nadpisany charakter bota. NULL = wartosc wyliczona z ziarna konta,
    # czyli zachowanie sprzed dolozenia tych kolumn.
    bot_win_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    bot_avg_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    bot_risk_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bot_daily_target_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bot_red_day_odds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Amplituda buja otwartej pozycji wzgledem zaplanowanego wyniku.
    bot_swing: Mapped[float | None] = mapped_column(Float, nullable=True)
    bot_symbols: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # Nieodgadywalny token certyfikatu — publiczny link /certificate/{token}
    # i weryfikacja /verify/{token} działają bez logowania, ale nie da się
    # enumerować kont po kolejnych ID.
    cert_token: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)

    # --- konfiguracja challenge'a (z Product) ---
    product_key: Mapped[str] = mapped_column(String(48), default="2step-100k")
    preset: Mapped[str] = mapped_column(String(32), default="2step-100k")  # back-compat
    initial_balance: Mapped[float] = mapped_column(Float, default=100_000)
    steps: Mapped[int] = mapped_column(Integer, default=2)
    profit_target_p1: Mapped[float] = mapped_column(Float, default=8)
    profit_target_p2: Mapped[float] = mapped_column(Float, default=5)
    max_daily_loss_pct: Mapped[float] = mapped_column(Float, default=5)
    max_overall_loss_pct: Mapped[float] = mapped_column(Float, default=10)
    min_trading_days: Mapped[int] = mapped_column(Integer, default=4)
    drawdown_type: Mapped[str] = mapped_column(String(16), default="static")
    profit_split_pct: Mapped[float] = mapped_column(Float, default=80.0)
    # Recznie ustalona pula do wyplaty (USD). NULL = formula
    # (balance-initial)*split%; wartosc (takze 0) jest wiazaca i zastepuje formule.
    payout_pool_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_lots: Mapped[float] = mapped_column(Float, default=6.0)
    consistency_pct: Mapped[float] = mapped_column(Float, default=0.0)  # 0 = wyłączona; 40 = reguła 40% best-day

    # --- stan runtime ---
    phase: Mapped[str] = mapped_column(String(16), default="eval_1")
    status: Mapped[str] = mapped_column(String(16), default="active")
    balance: Mapped[float] = mapped_column(Float, default=0.0)
    equity: Mapped[float] = mapped_column(Float, default=0.0)
    open_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    peak_equity: Mapped[float] = mapped_column(Float, default=0.0)
    day_key: Mapped[str] = mapped_column(String(16), default="")
    day_start_equity: Mapped[float] = mapped_column(Float, default=0.0)
    day_start_balance: Mapped[float] = mapped_column(Float, default=0.0)
    best_day_profit: Mapped[float] = mapped_column(Float, default=0.0)
    # Strażniki ostrzeżenia „80% limitu": dzień (YYYY-MM-DD), w którym push o
    # zbliżaniu się do limitu już wyszedł — jedno ostrzeżenie na dobę na typ.
    limit_warn_daily_day: Mapped[str] = mapped_column(String(10), default="")
    limit_warn_dd_day: Mapped[str] = mapped_column(String(10), default="")
    # Strażnicy powiadomień o zmianie stanu konta. Daty, a nie flagi, bo przy
    # reklamacji („nikt mnie nie uprzedził") liczy się KIEDY push wyszedł.
    # Każdy zapala się raz na całe życie konta — awans fazy je zeruje.
    target_50_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    target_75_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    min_days_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payout_ready_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trading_days_count: Mapped[int] = mapped_column(Integer, default=0)
    last_counted_trading_day: Mapped[str] = mapped_column(String(16), default="")
    breach_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Ile razy konto poszlo o szczebel w gore planem skalowania. Po skalowaniu
    # rozmiar znow rowna sie rozmiarowi planu z cennika, wiec porownanie
    # `initial_balance > Product.account_size` przestalo odrozniac konto
    # wyskalowane od swiezo kupionego — odznaka potrzebuje wlasnego licznika.
    scale_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Awans fazy zeruje saldo, licznik dni handlowych i best day, a transakcje
    # zostają w jednej tabeli dla całego konta. Bez tych dwóch dat nie da się
    # już powiedzieć, co działo się w fazie, która właśnie się skończyła.
    phase_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    prev_phase_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    trader: Mapped[Trader | None] = relationship(back_populates="accounts")
    snapshots: Mapped[list["EquitySnapshot"]] = relationship(back_populates="account", cascade="all, delete-orphan")
    breaches: Mapped[list["Breach"]] = relationship(back_populates="account", cascade="all, delete-orphan")
    payouts: Mapped[list["Payout"]] = relationship(back_populates="account", cascade="all, delete-orphan")
    payout_requests: Mapped[list["PayoutRequest"]] = relationship(back_populates="account", cascade="all, delete-orphan")


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    balance: Mapped[float] = mapped_column(Float)
    equity: Mapped[float] = mapped_column(Float)
    open_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    day_key: Mapped[str] = mapped_column(String(16), default="")

    account: Mapped[Account] = relationship(back_populates="snapshots")


class Trade(Base):
    """Rejestr pojedynczych transakcji na koncie.

    Dzis wypelnia go wylacznie Trade BOT (`source='bot'`), ale tabela jest
    swiadomie ogolna: gdy kiedys uda sie czytac historie z MT5, trafi w to samo
    miejsce i portal nie bedzie wymagal zmian. Pozycja otwarta ma
    `status='open'` i `closed_at=None` — dzieki temu restart procesu nie gubi
    biezacej pozycji bota.
    """
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(4))            # buy|sell
    lots: Mapped[float] = mapped_column(Float)
    open_price: Mapped[float] = mapped_column(Float)
    close_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    pnl: Mapped[float] = mapped_column(Float, default=0.0)  # dla otwartej = floating
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(8), default="open", index=True)  # open|closed
    source: Mapped[str] = mapped_column(String(8), default="bot")
    # Plan bota dla tej pozycji (docelowy wynik i moment zamkniecia) — trzymany
    # w bazie, zeby restart nie przerywal transakcji w polowie.
    plan_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    plan_close_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # --- Pozycje z terminala PTF (source='terminal') ---
    # Ilość w jednostkach bazowych (BTC, uncje, baryłki); `lots` = qty / kontrakt
    # i to ona idzie do limitu lotów. `pnl` zamkniętej jest NETTO (po opłatach),
    # więc suma `pnl` zgadza się z ruchem salda; `fee` to opłaty z obu stron.
    venue: Mapped[str | None] = mapped_column(String(16), nullable=True)
    qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    leverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    margin: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp: Mapped[float | None] = mapped_column(Float, nullable=True)
    sl: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Trailing stop: odległość od najlepszej ceny (w jednostkach ceny). SL idzie tylko w stronę zysku.
    trail: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Notatka tradera w dzienniku.
    journal: Mapped[str | None] = mapped_column(String(500), nullable=True)
    liq_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    slippage: Mapped[float | None] = mapped_column(Float, nullable=True)   # % od mid przy wejściu
    close_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Od kiedy obowiązują bieżące TP/SL — świece sprzed tej chwili ich nie wyzwalają.
    tpsl_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TerminalOrder(Base):
    """Zlecenie z terminala PTF: rynkowe (od razu wypełnione, zostaje jako
    historia), limit i stop (czekają, aż świeca 1m przetnie cenę) oraz stop-limit:
    po przecięciu `price` staje się limitem po `limit_price` (`triggered_at`)."""
    __tablename__ = "terminal_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(4))                 # buy|sell
    kind: Mapped[str] = mapped_column(String(16))                # market|limit|stop|stop_limit
    qty: Mapped[float] = mapped_column(Float)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)   # limit albo trigger stopu
    leverage: Mapped[float] = mapped_column(Float, default=1.0)
    tp: Mapped[float | None] = mapped_column(Float, nullable=True)
    sl: Mapped[float | None] = mapped_column(Float, nullable=True)
    reduce_only: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open|filled|cancelled|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    trade_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    limit_price: Mapped[float | None] = mapped_column(Float, nullable=True)     # stop_limit: limit po wyzwoleniu
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # NULL = do odwołania (GTC)


class TerminalLogin(Base):
    """Próba logowania do terminala danymi MT5 — udana (to też sesja) albo odrzucona.

    Odpowiada na pytanie admina „kto, skąd i z jakiego urządzenia wchodził na to konto".
    Odrzucone wiersze liczą też limit prób: na serverless licznik w pamięci procesu
    chroniłby tylko jedną instancję."""
    __tablename__ = "terminal_logins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    login: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    trader_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Certificate(Base):
    """Certyfikat osiagniecia — jeden wiersz na KAZDE osiagniecie konta.

    Wczesniej konto mialo jeden `cert_token`, wiec nie dalo sie wystawic osobnego
    dokumentu za zaliczenie etapu 1, etapu 2 i za funded. Tutaj kazdy z nich ma
    wlasny numer, ktory da sie zweryfikowac osobno.
    """
    __tablename__ = "certificates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)   # phase_1|phase_2|funded
    cert_token: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class Breach(Base):
    __tablename__ = "breaches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    type: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(String(255))
    equity_at_breach: Mapped[float] = mapped_column(Float)

    account: Mapped[Account] = relationship(back_populates="breaches")


class Payout(Base):
    __tablename__ = "payouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    profit_amount: Mapped[float] = mapped_column(Float)
    trader_share: Mapped[float] = mapped_column(Float)
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Nieodgadywalny token certyfikatu wyplaty — link mozna udostepniac, ale nie
    # da sie enumerowac cudzych wyplat po ID.
    cert_token: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    # Czy ta wyplata zdjela zysk z konta (saldo wrocilo do startowego). Krzywa
    # equity musi wiedziec, w ktorym miejscu balans spadl — inaczej ostatni punkt
    # wykresu nie zgadzalby sie z realnym saldem konta.
    balance_reset: Mapped[bool] = mapped_column(Boolean, default=True)
    # Czy wpis pokazuje sie na pasie certyfikatow na landingu. Dotyczy WYLACZNIE
    # publikacji: dokument, jego QR i weryfikacja pod /payout/{token} powstaja
    # zawsze. Wczesniej jedynym sposobem zdjecia wyplaty ze strony bylo cofniecie
    # certyfikatu, ktore zabijalo tez publiczny link tradera.
    show_on_lp: Mapped[bool] = mapped_column(Boolean, default=True)
    # Ile z trader_share to zwrot opłaty za challenge (pierwsza wypłata z konta).
    # trader_share to kwota, która RZECZYWIŚCIE poszła do tradera — zwrot w środku.
    fee_refund: Mapped[float] = mapped_column(Float, default=0.0)

    account: Mapped[Account] = relationship(back_populates="payouts")


class PayoutRequest(Base):
    __tablename__ = "payout_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    profit_amount: Mapped[float] = mapped_column(Float)
    trader_share: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(40), default="bank")
    # Dane wypłaty (JSON): usdt -> network+address, bank -> holder+iban+swift(+bank_name),
    # wise -> email. Bez nich admin nie miałby dokąd wysłać pieniędzy.
    details: Mapped[str | None] = mapped_column(String(400), nullable=True)
    # review → unlocked → pending → paid | rejected (main.PAYOUT_OTWARTE); `approved`
    # zostaje tylko w starych wierszach.
    status: Mapped[str] = mapped_column(String(16), default="pending")
    # Powód odrzucenia — trader widzi go przy wniosku, więc pisany do klienta.
    reject_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Zwrot opłaty za challenge przy pierwszej wypłacie z konta — ustalany w kroku 2
    # razem z kwotą. Trader dostaje JEDEN przelew: trader_share + fee_refund.
    fee_refund: Mapped[float] = mapped_column(Float, default=0.0)

    account: Mapped[Account] = relationship(back_populates="payout_requests")


class VusdtTransfer(Base):
    """Testowa wysyłka vUSDT (Polygon) do wniosku o wypłatę — patrz app/vusdt.py.

    Jeden wiersz na wniosek (unikat na payout_request_id), więc powtórzony
    request nie wyśle tokenów drugi raz. `nonce` trzymamy, bo publiczny RPC
    potrafi spóźniać się z licznikiem `pending` — następny nonce to max(łańcuch,
    nasz najwyższy + 1).
    """
    __tablename__ = "vusdt_transfers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payout_request_id: Mapped[int] = mapped_column(ForeignKey("payout_requests.id", ondelete="CASCADE"),
                                                   unique=True, index=True)
    address: Mapped[str] = mapped_column(String(42))          # EIP-55
    amount_units: Mapped[int] = mapped_column(BigInteger)     # 6 miejsc po przecinku
    status: Mapped[str] = mapped_column(String(12), default="queued", index=True)  # queued|sent|confirmed|failed
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    nonce: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requeues: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PoolAccount(Base):
    """Pula gotowych kont MT5, ktore admin wrzuca recznie, do przydzielenia przy zakupie.

    Tak dziala firma fundingowa bez wlasnego serwera MT5: konta powstaja u brokera
    poza systemem, admin wkleja tu ich poswiadczenia, a provisioning tylko je
    przypisuje. Do wpisu potrzebne sa cztery rzeczy: login, haslo, serwer i rozmiar.
    """
    __tablename__ = "pool_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform_login: Mapped[str] = mapped_column(String(64))
    platform_password: Mapped[str] = mapped_column(String(64))
    platform_server: Mapped[str] = mapped_column(String(64))
    account_size: Mapped[float] = mapped_column(Float, index=True)
    # Zostaje dla kont, ktore ktos kiedys zarejestrowal w MetaApi — admin tego
    # NIE wypelnia, pole nie pojawia sie w panelu.
    metaapi_account_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    claimed_by_account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Komu konto trafilo — bez tego nie da sie odpowiedziec na pytanie "czyj jest
    # ten rachunek MT5", a przy realnych pieniadzach to pierwsze pytanie.
    claimed_by_trader_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Powod wycofania rachunku z obiegu (np. konto tradera skasowane). Rachunek
    # raz wydany NIE wraca do puli — ma historie transakcji i zna go poprzedni
    # wlasciciel — a to pole mowi panelowi, dlaczego wpis nie jest wolny.
    retired_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # SYMULOWANY wpis: login/haslo wygenerowane u nas, za rachunkiem nie stoi
    # zaden serwer MT5. Konto, ktore go dostanie, ma miec mt5_backed=False —
    # inaczej realny feed probowalby logowac sie zmyslonymi danymi.
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class ChannelPost(Base):
    """Kolejka postow na kanaly Telegrama: szkic -> zatwierdzony -> zaplanowany.

    Po co kolejka, a nie wrzucanie od reki: tresc ze starych kanalow ma wracac
    RYTMEM, w jakim wpadala wczesniej, a nie jednym zrzutem 47 postow. Termin
    per post zalatwia i migracje, i zwykle planowanie.

    `proof` jest sercem tej tabeli i dlatego jest kolumna, a nie komentarzem.
    Trzyma MASZYNOWO SPRAWDZALNE zrodlo kazdej liczby w tresci:

        ""                      -> tresc ponadczasowa, bez liczb
        "payout:<cert_token>"   -> kwoty musza zgadzac sie z ta wyplata
        "stat:<klucz>:<op>:<v>" -> relacja przeliczana z biezacych danych

    Walidator sprawdza to DWA razy: przy zatwierdzeniu i ponownie tuz przed
    publikacja. Post zatwierdzony w poniedzialek nie moze wyjsc w piatek na
    poniedzialkowych liczbach — a przy kolejce z terminem to nie jest teoria.
    """
    __tablename__ = "channel_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # `mgmt` | `payouts` | `trackrecord` — patrz `contentbot.KANALY`.
    channel: Mapped[str] = mapped_column(String(16), default="mgmt", index=True)
    kind: Mapped[str] = mapped_column(String(8), default="text")   # text | photo
    body: Mapped[str] = mapped_column(Text, default="")
    # Adres strony do zrzutu przez `certshot` albo gotowy obraz. Puste = sam tekst.
    media_url: Mapped[str | None] = mapped_column(String(400), nullable=True)
    proof: Mapped[str] = mapped_column(String(120), default="")
    # draft | approved | scheduled | published | failed
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    post_url: Mapped[str] = mapped_column(String(200), default="")
    last_error: Mapped[str] = mapped_column(String(300), default="")
    # Skad wziete: `panel` albo `archive:<kanal>/<id>` przy przenosinach.
    origin: Mapped[str] = mapped_column(String(64), default="panel")
    created_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class AppSetting(Base):
    """Ustawienia przelaczane z panelu w czasie dzialania (env wymagalby deployu)."""
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    # TEXT, nie VARCHAR(200): pod jednym kluczem siedzi juz lista kanalow
    # Reach BOT-a w JSON-ie i przy trzecim kanale przekraczala limit — Postgres
    # odrzucal zapis, a panel oddawal 500 bez slowa wyjasnienia.
    value: Mapped[str] = mapped_column(Text, default="")


class TgCopy(Base):
    """Jedna kopia posta ze starego kanału na nowy (panel Telegram → mirror).

    Trzy rodzaje wierszy: `backlog` (historia kanału kopiowana rytmem),
    `live` (nowy post na starym kanale, czeka na kopię) i `edit` (zmiana posta,
    który już ma kopię). Wiersz `sent` trzyma `target_msg` i `bot` — bez nich
    edycji na starym kanale nie dałoby się przenieść: wiadomość edytuje tylko
    bot, który ją wysłał, i tylko po jej numerze w NOWYM kanale.
    """
    __tablename__ = "tg_copies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mirror: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="live")      # backlog | live | edit
    source_msg: Mapped[int] = mapped_column(Integer, index=True)
    target_msg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)  # queued | sent | skipped | failed
    bot: Mapped[str] = mapped_column(String(64), default="")
    # Dla `edit`: nowa treść z update'u (tekst + encje albo podpis + media).
    payload: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class JournalEntry(Base):
    """Dziennik tradera — prywatne notatki, opcjonalnie przypiete do konta."""
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    title: Mapped[str] = mapped_column(String(160))
    content: Mapped[str] = mapped_column(Text, default="")


# Alfabet znaku zgłoszenia: bez 0/O i 1/I/L, bo ten kod klient przepisuje
# z maila albo dyktuje. Litera, której nie da się pomylić, jest warta więcej
# niż cztery dodatkowe znaki w puli.
_ZNAKI_BILETU = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def nowy_znak_biletu() -> str:
    """Publiczne oznaczenie zgłoszenia — losowe, nie kolejne.

    Klucz główny szedł wcześniej wprost do tematu maila („your ticket #9"),
    czyli klient widział, ile zgłoszeń ma w sumie cała firma, i mógł policzyć
    przyrost z dwóch maili. To informacja o skali biznesu, nie o jego sprawie.

    31^6 to ~887 mln kombinacji — przy tej liczbie zgłoszeń kolizja jest
    praktycznie niemożliwa, a i tak sprawdzamy ją przy zakładaniu (main.py).
    """
    return "".join(secrets.choice(_ZNAKI_BILETU) for _ in range(6))


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|answered|closed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    # Nullable WYŁĄCZNIE ze względu na wiersze sprzed tej zmiany; `db.py`
    # nadaje im znak przy starcie. Domyślna wartość jest tu po to, żeby żadna
    # inna droga tworzenia zgłoszenia (testy, przyszły import) nie zostawiła
    # pustego pola — wtedy panel musiałby pokazać „#null".
    ref: Mapped[str | None] = mapped_column(String(12), index=True,
                                            default=nowy_znak_biletu)
    # Id ostatniej wiadomości, którą widział zespół / trader (ticki „Seen”,
    # pogrubienie nieprzeczytanych na liście) i chwila zamknięcia (filtr Closed).
    admin_seen_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trader_seen_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    author: Mapped[str] = mapped_column(String(12))  # trader|admin
    body: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class NewsletterSubscriber(Base):
    """Zapis do newslettera ze strony publicznej (popup albo pasek nad stopką).

    Osobno od leadów: to nie jest kolejka sprzedaży, tylko lista do okazjonalnych
    maili o promocjach i nowościach. `token` to link wypisania w każdym mailu."""
    __tablename__ = "newsletter_subscribers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(20), default="footer")   # popup | footer
    # Oferta, pod którą się zapisał: "discount:WELCOME10", "flash:BLACKFRIDAY",
    # "giveaway:<data losowania>", "updates". Przy ponownym zapisie się nie zmienia.
    campaign: Mapped[str | None] = mapped_column(String(60), nullable=True)
    consent: Mapped[bool] = mapped_column(Boolean, default=True)
    token: Mapped[str] = mapped_column(String(32), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PushSubscription(Base):
    """Subskrypcja web push jednego urządzenia (trader może mieć kilka).

    Endpoint jest kluczem naturalnym: przeglądarka po re-instalacji PWA potrafi
    oddać ten sam endpoint dla innego zalogowanego tradera, więc subscribe robi
    upsert po endpointcie zamiast plodzić duplikaty."""
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))    # klucz szyfrowania przegladarki
    auth: Mapped[str] = mapped_column(String(100))      # sekret uwierzytelniajacy push service
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class KycFile(Base):
    """Dokument KYC trzymany w bazie, nie na dysku — Vercel ma read-only
    filesystem, a /tmp jest ulotny między requestami. Przy ≤5 MB × 3 pliki
    na tradera Postgres spokojnie to udźwignie. Jeden wiersz na (trader, kind);
    re-upload nadpisuje. UWAGA: kolumny `data` nie ładować w list-query'ach."""
    __tablename__ = "kyc_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int] = mapped_column(ForeignKey("traders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))       # id_front|id_back|residence
    filename: Mapped[str] = mapped_column(String(120))
    mime: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class PostMedia(Base):
    """Grafika wgrana z panelu do posta na kanale.

    W bazie z tego samego powodu co `KycFile`: Vercel nie ma trwałego dysku.
    Wystawiana pod `/media/posts/{token}.{ext}` — adres kończy się rozszerzeniem
    obrazka, więc `contentbot.opublikuj` wysyła ją tą samą drogą co każdy gotowy
    obraz (Telegram pobiera plik sam) i ścieżka publikacji się nie zmienia.
    Token zamiast id: przed publikacją grafika nie ma być do wyliczenia."""
    __tablename__ = "post_media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    mime: Mapped[str] = mapped_column(String(20))
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class TelemetryEvent(Base):
    """Zdarzenie produktowe (telemetria wewnętrzna, bez zewnętrznych usług).

    Zapisywane głównie server-side w miejscach, gdzie zdarzenie i tak zachodzi
    (login, zamówienie, KYC...); frontend może dorzucić tylko whitelistowane
    nazwy przez POST /api/telemetry. Agregacja w panelu admina."""
    __tablename__ = "telemetry_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(40), index=True)
    props: Mapped[str | None] = mapped_column(String(400), nullable=True)  # JSON
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


class ConsentRecord(Base):
    """Proof of a declaration: who accepted which document version, when, from where.

    One row per acceptance (sign-up, Google sign-up, each purchase, each pay
    link, newsletter). Separate from telemetry, which is best-effort analytics
    and is deleted with the customer's events; these rows are the evidence and
    survive account anonymisation. `email` is filled only when there is no
    trader to point at (newsletter)."""
    __tablename__ = "consent_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trader_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)   # signup | signup_google | checkout | pay_link | newsletter | marketing
    doc_version: Mapped[str] = mapped_column(String(40))
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


class Lead(Base):
    """Zgłoszenie z landingu, zanim stanie się (albo nie stanie się) klientem.

    Wpada tu POST-em z zewnętrznego landingu przez /api/leads/ingest — landing
    nie ma dostępu do tej bazy i nie wie o niej nic poza adresem endpointu.

    Jeden wiersz na osobę: `email` jest unikalny, a ponowne zgłoszenie nadpisuje
    dane i podbija `applications`. Wcześniej leady szły do arkusza przez append,
    więc ta sama osoba robiła dwa wiersze i status trzeba było oznaczać dwa razy.

    Kolumny dzielą się na dwie grupy i to jest tu istotne rozróżnienie:
    wszystko do `payload_json` włącznie **przychodzi z landingu** i jest
    nadpisywane przy każdym zgłoszeniu; `status`, `note` i `contacted_at` to
    **praca działu** i nigdy nie są ruszane przez ingest. Statusu „kupił" tu
    nie ma celowo — to wynika z `traders`/`orders` po mailu i liczy się przy
    odczycie, żeby nie dało się mieć wiersza mówiącego coś innego niż kasa.
    """
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone_iso: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # Kraj z IP zgłoszenia (`cf-ipcountry` z landingu). Osobno od `phone_iso`
    # (prefiks numeru) i `country` (co człowiek wpisał): trzy źródła, które
    # potrafią się kłócić, i właśnie ta kłótnia jest informacją — VPN wygląda
    # jak IP z jednego kraju i numer z drugiego.
    ip_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    telegram: Mapped[str | None] = mapped_column(String(60), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)

    source: Mapped[str] = mapped_column(String(40), default="")   # skąd formularz
    ref: Mapped[str | None] = mapped_column(String(40), nullable=True)  # slug partnera
    # „Imię · mail" właściciela `ref`, z bazy partnera przy zgłoszeniu. Kopia, bo
    # stoi w każdym powiadomieniu o tym leadzie, a pytanie tamtej bazy przy
    # każdym kliknięciu na kanale byłoby siecią w środku callbacku.
    ref_partner: Mapped[str | None] = mapped_column(String(160), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), default="qualified")
    tier: Mapped[str | None] = mapped_column(String(8), nullable=True)  # high|warm|cold
    score: Mapped[int] = mapped_column(Integer, default=0)
    # Całe zgłoszenie jako JSON: odpowiedzi z ankiety, uzasadnienie oceny, UA.
    # Text, nie String(n) — ankieta ma do 30 par pytanie/odpowiedź i przycięcie
    # w połowie zamieniłoby to w nieparsowalny śmieć.
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(16), default="new", index=True)
    # Dlaczego przegraliśmy. Zamknięta lista, nie wolny tekst: „za drogo",
    # „za drogie", „cena" i „$$$" to cztery wiersze w raporcie i jedna
    # odpowiedź, której nikt nie policzy — a to jedyne pole, które ma mówić
    # „dlaczego", nie „ilu".
    # Ustawia się TYLKO przy `rejected`/`burned` i zeruje, gdy lead wraca do
    # gry: inaczej raport liczyłby jako przegranego kogoś, do kogo dział
    # właśnie znowu pisze.
    lost_reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Ręczne „kupił" z panelu — dla zakupów poza sklepem (przelew, ustalenia na
    # Telegramie). Zapłacone zamówienie na ten sam mail liczy się AUTOMATYCZNIE
    # i osobno (paid_usd w serializerze); checkbox tego nie dubluje, tylko
    # łata przypadki, których sklep nie widzi.
    bought: Mapped[bool] = mapped_column(Boolean, default=False)
    # Kto z działu wziął tego człowieka na siebie. Kanał moderuje kilka osób,
    # a posty na kanale są anonimowe — bez tego dwie osoby dzwoniły do tej samej
    # osoby tego samego dnia. Imię z Telegrama, nie klucz obcy, z tego samego
    # powodu co `LeadEvent.actor`: klikający nie musi mieć konta w panelu.
    owner: Mapped[str | None] = mapped_column(String(60), nullable=True)
    owner_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # `message_id` alertu na kanale. Odpowiedź na tę wiadomość zapisuje się jako
    # notatka i to jedyne, po czym da się ją powiązać z leadem — w `reply` nie ma
    # niczego poza id wiadomości, na którą odpowiedziano.
    tg_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # Czat, w którym ta karta wisi (free ma swój). `message_id` jest unikalne
    # w obrębie czatu, nie bota, więc bez tego edycja i kasowanie strzelałyby
    # na oślep. Wyliczanie czatu z `source` nie wystarczy: ponowne zgłoszenie
    # nadpisuje `tg_message_id`, więc lead z free, który wypełni płatny
    # formularz, ma kartę w drugim czacie. NULL = wiersz sprzed tej kolumny.
    tg_chat_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Kiedy status pierwszy raz ruszył z „new". Da się to wyliczyć z `lead_events`,
    # ale kolumna zostaje: lista leadów pokazuje tę datę w każdym wierszu, a
    # dokładanie do niej podzapytania po historii kosztowałoby więcej niż jedno
    # pole, które i tak zapisuje się raz w życiu wiersza.
    contacted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    applications: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


# Krótka lista celowo: status ma odpowiadać na jedno pytanie — na czym stoi
# kontakt z tą osobą. Czy kupiła, wynika z zamówień, więc nie ma tu „won".
#
# Piszemy na Telegramie, nie dzwonimy, i stąd rozdział na „napisaliśmy" i
# „odpisał". Przy telefonie jedna próba rozstrzygała od razu — odebrał albo nie.
# Wiadomość zostaje bez odpowiedzi godzinami, nie znacząc jeszcze niczego, więc
# `messaged` to stan oczekiwania i to jego pilnują przypomnienia.
# "burned" = kosz: lead spalony znika z listy roboczej, ale wiersz zostaje —
# skasowanie na stałe to osobna, świadoma decyzja (Delete w szufladzie).
LEAD_STATUSES = ("new", "messaged", "replied", "no_reply", "rejected", "burned")

# Statusy, które znaczą „skończyliśmy" — i tylko przy nich `lost_reason` ma sens.
# `no_reply` tu NIE jest: to stan oczekiwania, dział jeszcze pisze i przypomnienia
# dalej chodzą. Zapytanie o powód w tamtym miejscu kazałoby zamykać sprawę, która
# jeszcze się toczy.
LEAD_LOST_STATUSES = ("rejected", "burned")

# Powód przegranej. Kod idzie do bazy i do raportu; opis żyje osobno w panelu
# (angielski) i w telegram.py (polski) — tak samo jak przy statusach.
#
# „ghosted" i status `no_reply` to nie to samo i to rozróżnienie jest tu całym
# sensem: `no_reply` znaczy „czekamy", ghosted — „przestaliśmy czekać".
# „not_qualified" dotyczy człowieka, którego dział odsiał po rozmowie; kolumna
# `outcome` niesie werdykt samej ankiety i tamtej to nie zastępuje.
LOST_REASONS = ("price", "competitor", "not_qualified", "ghosted", "spam", "other")


class LeadEvent(Base):
    """Jedno zdarzenie w życiu leada. Dopisywane, nigdy nie zmieniane.

    `leads` trzyma stan BIEŻĄCY: ostatnie odpowiedzi z ankiety, dzisiejszy
    status, aktualną notatkę. Wcześniejsze wersje ginęły — ponowne zgłoszenie
    nadpisuje `payload_json`, a po `applications = 2` nie dało się powiedzieć,
    czy człowiek zmienił zdanie co do terminu zakupu, czy tylko kliknął dwa razy.
    Tu leży to, czego tamta tabela z definicji nie pamięta.

    `payload_json` wypełnia się TYLKO przy `applied` — to migawka zgłoszenia z
    tamtej chwili. Przy zmianie statusu byłaby kopią wiersza obok.

    `actor` mówi, KTO to zrobił, i dlatego jest tekstem, a nie kluczem obcym:
    autorem bywa landing, przycisk w Telegramie albo cron, nie tylko człowiek
    z kontem w panelu.
    """
    __tablename__ = "lead_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    detail: Mapped[str] = mapped_column(String(200), default="")
    actor: Mapped[str] = mapped_column(String(60), default="")
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


LEAD_EVENTS = ("applied", "status", "note", "reminder", "claim", "tier", "bought",
               "sms", "email", "granted", "delivery",
               # Wiadomość na Telegramie wysłana Z RĘKI z konta admina (panel
               # otworzył czat z gotowym tekstem, człowiek nacisnął „wyślij").
               "telegram")


class LeadReminder(Base):
    """Zaplanowane szturchnięcie DZIAŁU: „odezwij się do tego człowieka wtedy".

    Osobna tabela, a nie kolejny rodzaj zdarzenia, bo ten wiersz ŻYJE: termin
    się przesuwa, tekst da się poprawić, przypomnienie da się odwołać.
    `lead_events` jest dopisywalne i ma takie zostać — plan na przyszłość i
    zapis tego, co się wydarzyło, to dwie różne rzeczy.

    `repeat_days` robi z jednorazówki cykl i po to głównie powstało: klient,
    który kupił challenge, potrzebuje kontaktu co tydzień aż do końca, a nie
    jednego telefonu z gratulacjami. Puste = odezwij się raz i zamknij temat.

    Wiadomość leci na czat działu, nigdy do leada — landing, przez który
    przyszedł, jest osobną marką.
    """
    __tablename__ = "lead_reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    text: Mapped[str] = mapped_column(String(500), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    repeat_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # KTO to zaplanował: „manual" — człowiek w panelu, „bought" — cykl założony
    # przez crona po zapłaconym zamówieniu. Bez tego cron zakładałby ten sam
    # cykl przy każdym przebiegu, bo nie miałby po czym poznać swojego wpisu.
    kind: Mapped[str] = mapped_column(String(16), default="manual", index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class LeadMailTemplate(Base):
    """Szablon maila pisanego z ręki w panelu — temat i treść do wielokrotnego użytku.

    Osobno od `tresc()` w `lead_mail.py` i celowo NIE zamiast niej: tamten tekst
    to automat przypięty do wyniku ankiety i ma jedną, kontrolowaną wersję.
    Szablony są narzędziem działu — treść pisze człowiek, panel ją tylko
    przechowuje, a wysyłka i tak przechodzi przez ten sam `lead_mail.wyslij`
    (papier firmowy marki, wersja tekstowa jako źródło prawdy).

    `name` jest kluczem podmiany: zapis pod istniejącą nazwą nadpisuje szablon,
    bo „poprawiłem literówkę" nie ma prawa mnożyć wpisów na liście.
    """
    __tablename__ = "lead_mail_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    # Pod którym nadawcą ten szablon ma sens: "ptf" (adres platformy) albo "fx"
    # (marka landingu). NULL = szablon sprzed podziału nadawców, pokazywany
    # przy obu. Sam tekst NIE mówi, spod czyjego szyldu ma wyjść — „Your free
    # account is ready" podpisane platformą to inna wiadomość niż podpisane
    # marką, przez którą człowiek się zgłosił.
    sender: Mapped[str | None] = mapped_column(String(8), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class MailLog(Base):
    """Dziennik prób wysyłki maili — dowód doręczenia albo ślad awarii.

    SMTP pada u nas po cichu: `notify` łapie wyjątek, żeby nie wywrócić
    requestu, przez co „mail nie doszedł" wyglądał identycznie jak „mail
    nigdy nie wyszedł". Ten dziennik rozstrzyga to jedno pytanie; panel
    pokazuje stąd błędy, zanim zgłosi je klient.
    """
    __tablename__ = "mail_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    event: Mapped[str] = mapped_column(String(40), default="")
    to_email: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(200), default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Pełna treść wysłanego maila (podgląd w panelu). Czyszczona po
    # `notify.TRESC_DNI` dniach — adres, temat i wynik zostają.
    body_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)


class AdminInboxMark(Base):
    """Stan jednej pozycji z dzwonka admina: przeczytana / usunięta.

    Dzwonek nie ma własnej tabeli powiadomień — składa się z zamówień, KYC,
    wniosków, biletów i `lead_events` (patrz `admin_inbox`). Tu leży tylko to,
    co admin z pozycją ZROBIŁ, kluczem jest więc stabilne id pozycji
    (`order:12`, `lead:345`…), a nie klucz obcy do którejkolwiek z tych tabel.

    Stan jest per admin, bo dwóch ludzi na dyżurze czyta dzwonek osobno.
    `admin_id = 0` to panel wpuszczony stałym tokenem (bez konta).

    Wiersz `item_id = "*"` to znak wodny: wszystko starsze niż `updated_at` jest
    przeczytane, chyba że admin świadomie oznaczył to jako nieprzeczytane
    (`read = False`). Zakłada go pierwsze otwarcie dzwonka, żeby wdrożenie nie
    zapaliło setki starych pozycji jako nowych.
    """
    __tablename__ = "admin_inbox_marks"
    __table_args__ = (UniqueConstraint("admin_id", "item_id", name="uq_admin_inbox_mark"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_id: Mapped[int] = mapped_column(Integer, index=True)
    item_id: Mapped[str] = mapped_column(String(40))
    read: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class TerminalCandle(Base):
    """Minutowa świeca z mid Hyperliquida dla cienkich rynków (FX, JPN225, XPT).

    Świece giełdy powstają z transakcji, a na tych rynkach drukuje się ich kilka na
    minutę, przy 4 miejscach po przecinku: wykres M1 stał w miejscu i skakał. Cron
    próbkuje mid co sekundę (`terminal.probkuj_swiece`) i składa z tego prawdziwe
    O/H/L/C; terminal nakłada je na historię z giełdy, wolumen zostaje giełdowy."""
    __tablename__ = "terminal_candles"
    __table_args__ = (UniqueConstraint("coin", "ts", name="uq_terminal_candles_coin_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    coin: Mapped[str] = mapped_column(String(32), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)   # początek minuty, UTC
    o: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    l: Mapped[float] = mapped_column(Float)
    c: Mapped[float] = mapped_column(Float)
    n: Mapped[int] = mapped_column(Integer, default=0)            # liczba próbek


class RateLimitHit(Base):
    """Licznik prób w oknie czasu, wspólny dla wszystkich instancji (main._rate_limit)."""
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)    # "bucket:ip"
    window_start: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # epoch s
    hits: Mapped[int] = mapped_column(Integer, default=0)


@_sa_event.listens_for(Trader.email, "set")
def _trader_email_canon(target, value, _old, _initiator):
    from .fields import email_canon
    target.email_canon = email_canon(value)


class CryptoTransfer(Base):
    """Przelew USDT (TRC-20) na portfel firmy, zobaczony przez `crypto_pay`.

    Kazdy przelew trafia tu raz (klucz = hash transakcji), wiec ta sama wplata
    nie oplaci dwoch zamowien, nawet gdy cron i strona statusu sprawdza
    lancuch w tej samej sekundzie. Bez `order_id` = nieprzypisany: zla kwota,
    spozniony albo nie nasz — admin przypisuje go recznie albo odrzuca."""
    __tablename__ = "crypto_transfers"

    tx_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    from_address: Mapped[str] = mapped_column(String(64), default="")
    amount_usd: Mapped[float] = mapped_column(Float)
    block_at: Mapped[datetime] = mapped_column(DateTime)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)
    # matched | unmatched | dismissed
    status: Mapped[str] = mapped_column(String(16), default="unmatched", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
