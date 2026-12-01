"""Autoryzacja traderów — onboarding/login.

Lekko, bez ciężkich zależności:
  - hasła: pbkdf2_hmac (stdlib),
  - tokeny: itsdangerous (podpisany, z czasem ważności) w nagłówku Bearer.
Admin rozpoznawany przez flagę is_admin LUB nagłówek X-Admin-Token (panel admina).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time

from fastapi import Depends, Header, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .config import get_settings
from .db import SessionLocal
from .models import Trader

settings = get_settings()
_serializer = URLSafeTimedSerializer(settings.secret_key, salt="trader-auth")
TOKEN_MAX_AGE = 60 * 60 * 24 * 14  # 14 dni


# --- hasła ---
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"pbkdf2$200000${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, h = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iters))
        return secrets.compare_digest(dk.hex(), h)
    except Exception:
        return False


# --- tokeny ---
def _pw_fp(password_hash: str) -> str:
    """Odcisk aktualnego hasha hasła wszywany do tokenów.

    Zmiana/reset hasła zmienia odcisk, więc: (a) stare tokeny sesji przestają
    działać, (b) link resetu jest de facto jednorazowy — po użyciu hash się
    zmienia i ten sam link ma już nieaktualny odcisk. Tokeny bez pola "pwf"
    (sprzed wdrożenia) są honorowane do naturalnego wygaśnięcia.
    """
    return hashlib.sha256((password_hash or "").encode()).hexdigest()[:12]


def make_token(trader_id: int, password_hash: str | None = None, mfa: bool = False) -> str:
    payload: dict = {"tid": trader_id}
    if password_hash:
        payload["pwf"] = _pw_fp(password_hash)
    if mfa:
        payload["mfa"] = 1
    return _serializer.dumps(payload)


# --- drugi krok logowania admina (TOTP, RFC 6238) ---
# Hasło (albo Google) admina daje tylko ten bilet; sesję wydaje dopiero kod z aplikacji.
_mfa_serializer = URLSafeTimedSerializer(settings.secret_key, salt="admin-2fa")
MFA_MAX_AGE = 60 * 10


def wymaga_2fa(trader) -> bool:
    return bool(settings.admin_2fa and trader.is_admin)


def make_mfa_ticket(trader_id: int, password_hash: str | None) -> str:
    return _mfa_serializer.dumps({"tid": trader_id, "pwf": _pw_fp(password_hash or "")})


def parse_mfa_ticket(ticket: str) -> tuple[int, str] | None:
    try:
        data = _mfa_serializer.loads(ticket, max_age=MFA_MAX_AGE)
        return int(data["tid"]), str(data["pwf"])
    except (BadSignature, Exception):
        return None


def totp_new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp_ok(secret: str, code: str, now: float | None = None) -> bool:
    """Kod z aplikacji; ±1 krok (30 s) na rozjazd zegara telefonu."""
    code = (code or "").replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return False
    try:
        klucz = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    except Exception:
        return False
    krok = int((time.time() if now is None else now) // 30)
    ok = False
    for k in (krok - 1, krok, krok + 1):
        h = hmac.new(klucz, struct.pack(">Q", k), hashlib.sha1).digest()
        o = h[-1] & 0x0F
        kod = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000
        ok |= secrets.compare_digest(f"{kod:06d}", code)
    return ok


# Impersonacja z panelu („zobacz portal oczami klienta"): pełnoprawna sesja
# tradera wystawiana adminowi bez znajomości hasła (w bazie leżą tylko skróty).
# Krótka smycz zamiast 14 dni — to cudzy pęk kluczy w karcie przeglądarki
# admina; flaga "imp" pozwala odróżnić taki ruch, żeby dziennik klienta nie
# liczył podglądu jako jego aktywności.
IMP_MAX_AGE = 60 * 60 * 2  # 2 godziny


def make_impersonation_token(trader_id: int, password_hash: str | None = None) -> str:
    payload: dict = {"tid": trader_id, "imp": 1}
    if password_hash:
        payload["pwf"] = _pw_fp(password_hash)
    return _serializer.dumps(payload)


def _parse_session(token: str) -> dict | None:
    try:
        data, wydany = _serializer.loads(token, max_age=TOKEN_MAX_AGE, return_timestamp=True)
        data["_iat"] = wydany
        if data.get("imp"):
            _serializer.loads(token, max_age=IMP_MAX_AGE)
        int(data["tid"])
        return data
    except (BadSignature, Exception):
        return None


def _odwolany(trader, data: dict) -> bool:
    """Token wydany przed wylogowaniem (`sessions_revoked_at`) już nie działa."""
    kiedy = getattr(trader, "sessions_revoked_at", None)
    wydany = data.get("_iat")
    if not kiedy or wydany is None:
        return False
    # Czas tokenu jest w pełnych sekundach, `kiedy` też: odrzucamy także token z sekundy wylogowania
    # (skopiowany tuż przed nim); nowe logowanie działa od następnej sekundy.
    return wydany.replace(tzinfo=None) <= kiedy.replace(tzinfo=None)


def parse_token(token: str) -> int | None:
    data = _parse_session(token)
    return int(data["tid"]) if data else None


# Sesja terminala: jedno konto MT5, nie trader. Osobna sól, żeby nie działała w portalu
# (i odwrotnie), a odcisk hasła MT5 wylogowuje po jego zmianie.
_terminal_serializer = URLSafeTimedSerializer(settings.secret_key, salt="terminal-session")
TERMINAL_MAX_AGE = 60 * 60 * 24 * 14  # 14 dni


def make_terminal_token(account_id: int, password: str, sid: int | None = None, imp: bool = False) -> str:
    payload: dict = {"aid": account_id, "pwf": _pw_fp(password)}
    if sid:
        payload["sid"] = sid
    if imp:
        payload["imp"] = 1
    return _terminal_serializer.dumps(payload)


def parse_terminal_token(token: str) -> dict | None:
    try:
        data = _terminal_serializer.loads(token, max_age=TERMINAL_MAX_AGE)
        if data.get("imp"):
            _terminal_serializer.loads(token, max_age=IMP_MAX_AGE)
        int(data["aid"])
        return data
    except (BadSignature, Exception):
        return None


def terminal_pw_fp(password: str | None) -> str:
    return _pw_fp(password or "")


# Osobna sol: token resetu nie moze dzialac jako token sesji (i odwrotnie).
_reset_serializer = URLSafeTimedSerializer(settings.secret_key, salt="pw-reset")
RESET_MAX_AGE = 60 * 60  # godzina


# Link „wypisz z przypomnień i ofert" w mailach: bez daty ważności (mail bywa czytany po tygodniach),
# własna sól, więc nie da się go użyć jako sesji ani resetu hasła.
_unsub_serializer = URLSafeTimedSerializer(settings.secret_key, salt="marketing-unsub")


def make_unsub_token(trader_id: int) -> str:
    return _unsub_serializer.dumps({"tid": trader_id})


def parse_unsub_token(token: str) -> int | None:
    try:
        return int(_unsub_serializer.loads(token)["tid"])
    except Exception:
        return None


def make_reset_token(trader_id: int, password_hash: str | None = None) -> str:
    payload: dict = {"tid": trader_id}
    if password_hash:
        payload["pwf"] = _pw_fp(password_hash)
    return _reset_serializer.dumps(payload)


def parse_reset_token(token: str) -> tuple[int, str | None] | None:
    """Zwraca (trader_id, odcisk_hasla_z_tokenu|None) albo None gdy nieważny."""
    try:
        data = _reset_serializer.loads(token, max_age=RESET_MAX_AGE)
        return int(data["tid"]), data.get("pwf")
    except (BadSignature, Exception):
        return None


# Zaproszenie do konta założonego ZA klienta (must_set_password): mechanika jak
# przy resecie (odcisk hasła w tokenie = jednorazowość), ale ważność 7 dni.
# Godzinny link umierał, zanim klient doczytał mail z poświadczeniami, i cała
# furtka kończyła się na „forgot password". Ryzyko bez zmian: konto nie ma
# hasła znanego komukolwiek, więc link wart jest dokładnie tyle, co dostęp do
# skrzynki — jak każdy reset. Osobna sól, żeby godzinnego resetu i zaproszenia
# nie dało się użyć zamiennie.
_setup_serializer = URLSafeTimedSerializer(settings.secret_key, salt="pw-setup")
SETUP_MAX_AGE = 60 * 60 * 24 * 7  # 7 dni


def make_setup_token(trader_id: int, password_hash: str | None = None) -> str:
    payload: dict = {"tid": trader_id}
    if password_hash:
        payload["pwf"] = _pw_fp(password_hash)
    return _setup_serializer.dumps(payload)


def parse_setup_token(token: str) -> tuple[int, str | None] | None:
    try:
        data = _setup_serializer.loads(token, max_age=SETUP_MAX_AGE)
        return int(data["tid"]), data.get("pwf")
    except (BadSignature, Exception):
        return None


_verify_serializer = URLSafeTimedSerializer(settings.secret_key, salt="email-verify")
VERIFY_MAX_AGE = 60 * 60 * 24


def make_verify_token(trader_id: int) -> str:
    return _verify_serializer.dumps({"tid": trader_id})


def parse_verify_token(token: str) -> int | None:
    try:
        return int(_verify_serializer.loads(token, max_age=VERIFY_MAX_AGE)["tid"])
    except (BadSignature, Exception):
        return None


# Portal wstrzymany do czasu weryfikacji (`Trader.kyc_locked`) przepuszcza tylko
# to, bez czego klient nie odblokuje się sam: własny profil, formularz KYC
# z plikami, potwierdzenie adresu e-mail, support i wylogowanie. Lista jest
# z definicji WĄSKA — endpoint dopisany za pół roku ma być domyślnie zamknięty,
# bo bramka zapomniana przy nowej funkcji to bramka, której nie ma.
# `/api/telemetry` jest tu mimo tej reguły: to jedyny ślad, że klient w ogóle
# wszedł w zakładkę weryfikacji, a właśnie o to pyta support („czy on to
# widział?"). Nic nie zmienia po stronie konta.
BEZ_BLOKADY = ("/api/auth/me", "/api/auth/logout", "/api/me/kyc",
               "/api/me/tickets", "/api/me/verify-email", "/api/telemetry")
KYC_BLOKADA = ("Your portal access is paused until we verify your identity. "
               "Upload your documents in the Verification tab — we e-mail you once "
               "they are reviewed. Your trading account keeps running.")


def portal_wstrzymany(trader: Trader, sciezka: str) -> bool:
    """Czy to żądanie ma się odbić o wstrzymany portal."""
    if not trader.kyc_locked or trader.kyc_status == "approved":
        return False
    return not any(sciezka == p or sciezka.startswith(p + "/") for p in BEZ_BLOKADY)


# --- FastAPI dependencies ---
def current_trader(request: Request,
                   authorization: str | None = Header(default=None)) -> Trader:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing token (sign in)")
    data = _parse_session(authorization.split(" ", 1)[1].strip())
    if data is None:
        raise HTTPException(401, "Invalid or expired token")
    request.state.impersonated = bool(data.get("imp"))
    session = SessionLocal()
    try:
        trader = session.get(Trader, int(data["tid"]))
        # Konto usunięte (Danger Zone) jest zanonimizowane, ale wiersz zostaje —
        # stary token nie może dalej działać.
        if not trader or trader.email.endswith("@removed.invalid"):
            raise HTTPException(401, "Trader not found")
        # Token z odciskiem hasła: reset/zmiana hasła uniewaznia stare sesje.
        pwf = data.get("pwf")
        if pwf and pwf != _pw_fp(trader.password_hash):
            raise HTTPException(401, "Invalid or expired token")
        if _odwolany(trader, data):
            raise HTTPException(401, "Signed out. Please sign in again.")
        # Sesja admina sprzed 2FA (albo wydana obok niego) nie działa nigdzie:
        # inaczej zmiana hasła wymieniłaby ją na pełną sesję z mfa.
        if wymaga_2fa(trader) and not data.get("mfa"):
            raise HTTPException(401, "Please sign in again.")
        if portal_wstrzymany(trader, request.url.path):
            raise HTTPException(403, KYC_BLOKADA)
        session.expunge(trader)
        return trader
    finally:
        session.close()


def admin_z_tokenu(token: str) -> Trader | None:
    """Konto administratora z tokenu sesji albo None.

    Te same bramki co `current_trader`: odcisk hasla (zmiana/reset hasla
    wylogowuje takze z panelu) i konto nieusuniete. Do tego token podgladu
    „oczami klienta" (flaga imp) NIGDY nie daje praw admina — to wejsciowka
    do cudzego portalu, nie do panelu.
    """
    data = _parse_session(token)
    if data is None or data.get("imp"):
        return None
    session = SessionLocal()
    try:
        tr = session.get(Trader, int(data["tid"]))
        if not tr or not tr.is_admin or tr.email.endswith("@removed.invalid"):
            return None
        if wymaga_2fa(tr) and not data.get("mfa"):
            return None
        pwf = data.get("pwf")
        if pwf and pwf != _pw_fp(tr.password_hash):
            return None
        if _odwolany(tr, data):
            return None
        session.expunge(tr)
        return tr
    finally:
        session.close()


def require_admin(
    x_admin_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Admin przez stały token (panel) ALBO przez konto z is_admin."""
    # Pusty ADMIN_TOKEN = tor tokenowy wyłączony; bez tego pierwszego warunku
    # instalacja bez env porównywałaby z pustym stringiem / dawnym "admin".
    if settings.admin_token and x_admin_token \
            and secrets.compare_digest(x_admin_token, settings.admin_token):
        return
    if authorization and authorization.lower().startswith("bearer "):
        if admin_z_tokenu(authorization.split(" ", 1)[1].strip()) is not None:
            return
    raise HTTPException(403, "Administrator rights required")
