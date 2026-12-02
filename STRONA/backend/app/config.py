"""Konfiguracja aplikacji — wszystko sterowane zmiennymi środowiskowymi (.env).

Domyślnie system startuje w trybie 0 zł, ale z REALNYMI kontami MT5:
  - DATABASE_URL  -> lokalny SQLite (zero setupu)
  - FEED          -> "metaquotes_web": konta demo zakładane na MetaQuotes-Demo
                     przez web terminal (wymaga: playwright install chromium)
  - STRIPE        -> brak kluczy => MOCK checkout (płatność symulowana, 0 zł)
  - SMTP          -> brak => maile lecą na konsolę (+ opcjonalny webhook Make)

FEED=sim wyłącza kontakt z MetaQuotes — konta dostają wtedy placeholder
`PropFunding-SIM`, którego NIE MA w MT5ze (tryb tylko do dem/testów).

Produkcja: klucze Stripe, SMTP, DATABASE_URL (Supabase), AUTO_SEED=false.
"""
from __future__ import annotations

import os
from functools import lru_cache

try:  # wczytanie .env jest opcjonalne (gdy python-dotenv zainstalowane)
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass


class Settings:
    # --- Baza danych ---
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./prop.db")

    # --- Źródło danych equity ---
    # "local" (domyślnie) = NullFeed: nic nie jest czytane z zewnątrz, konta stoją
    # na ostatnim saldzie i ruszają dopiero pod Trade BOT-em.
    # "metaquotes_web"/"metaapi" = realne konta MT5; "sim" = losowy spacer equity.
    feed: str = os.getenv("FEED", "local").lower()   # local | metaquotes_web | metaapi | sim
    poll_interval_sec: float = float(os.getenv("POLL_INTERVAL_SEC", "3"))
    # Pętla pollera. Wyłączana w testach: startowała razem z aplikacją i w tle
    # przestawiała salda kont, przez co asercje o konkretnych kwotach potrafiły
    # paść zależnie od czasu wykonania.
    poller_enabled: bool = os.getenv("POLLER_ENABLED", "true").lower() == "true"

    # --- Zakładanie kont MT5 ---
    # Wyłączone: konto challenge dostaje wygenerowane lokalnie poświadczenia od razu
    # przy zakupie, bez ani jednego strzału do MetaQuotes. Ustaw true, żeby wrócić
    # do realnego provisioningu (cała ścieżka MetaQuotes/MetaApi zostaje w kodzie).
    mt5_provisioning: bool = os.getenv("MT5_PROVISIONING", "false").lower() == "true"
    # Skad brac poswiadczenia, gdy MT5_PROVISIONING=true:
    #   "pool" (domyslnie) — WYLACZNIE z puli, ktora admin uzupelnia recznie,
    #   "auto"             — najpierw probuj zalozyc konto demo (web terminal
    #                        MetaQuotes / MetaApi), a pula dopiero awaryjnie.
    # Pula jest domyslna, bo brokerzy blokuja programowe zakladanie dem i to
    # admin wie, ktore rachunki naprawde istnieja.
    provisioning_source: str = os.getenv("PROVISIONING_SOURCE", "pool").strip().lower()

    # --- MetaApi (tylko gdy FEED=metaapi) ---
    metaapi_token: str = os.getenv("METAAPI_TOKEN", "")
    # Provisioning profile (MT5 demo) z panelu MetaApi — gdy ustawione, system
    # tworzy realne konta MT5 demo i odcina handel przy breachu.
    metaapi_provisioning_profile_id: str = os.getenv("METAAPI_PROVISIONING_PROFILE_ID", "")
    metaapi_account_type: str = os.getenv("METAAPI_ACCOUNT_TYPE", "standard")
    metaapi_region: str = os.getenv("METAAPI_REGION", "new-york")
    # --- Historia świec M1 dla cienkich rynków terminala (EUR/GBP/JPY/XPT) ---
    # Id konta MT5 w MetaApi (dowolne konto demo brokera z tymi symbolami); puste =
    # terminal pokazuje tylko świece próbkowane od wdrożenia. Działa z METAAPI_TOKEN.
    metaapi_candles_account_id: str = os.getenv("METAAPI_CANDLES_ACCOUNT_ID", "").strip()
    # Bez MetaApi: klucz Twelve Data (plan darmowy: 8 zapytań/min, 800/dzień, FX i metale).
    twelvedata_api_key: str = os.getenv("TWELVEDATA_API_KEY", "").strip()
    # Feed spot FX dla wykresu (co kilkanaście sekund z crona): Finnhub, klucz z planu
    # darmowego (60 zapytań/min). Bez klucza cienkie rynki zostają na próbkowanym mid.
    finnhub_api_key: str = os.getenv("FINNHUB_API_KEY", "").strip()
    # cTrader Open API (app/ctrader_feed.py): darmowa aplikacja na openapi.ctrader.com
    # + konto brokera z cTraderem. Ticki FX z 5 miejscami słuchane w cronie świec.
    ctrader_client_id: str = os.getenv("CTRADER_CLIENT_ID", "").strip()
    ctrader_client_secret: str = os.getenv("CTRADER_CLIENT_SECRET", "").strip()
    ctrader_access_token: str = os.getenv("CTRADER_ACCESS_TOKEN", "").strip()
    ctrader_refresh_token: str = os.getenv("CTRADER_REFRESH_TOKEN", "").strip()
    # Które konto z tokenu daje kwotowania: fragment nazwy brokera (tak jak pokazuje ją
    # cTrader) albo numer konta. Puste = pierwsze konto demo. Host (demo/live) wynika
    # z wybranego konta; CTRADER_ACCOUNT_ID + CTRADER_HOST wymuszają konto na sztywno.
    ctrader_broker: str = os.getenv("CTRADER_BROKER", "").strip()
    ctrader_login: str = os.getenv("CTRADER_LOGIN", "").strip()
    ctrader_account_id: str = os.getenv("CTRADER_ACCOUNT_ID", "").strip()
    ctrader_host: str = os.getenv("CTRADER_HOST", "demo").strip()
    candles_history_days: int = int(os.getenv("CANDLES_HISTORY_DAYS", "30"))
    # Nazwy symboli u źródła, gdy inne niż domyślne, np. "xyz:JP225=JPN225,xyz:PLATINUM=XPTUSD".
    candles_history_symbols: str = os.getenv("CANDLES_HISTORY_SYMBOLS", "")
    # Auto-tworzenie kont przez MetaApi (działa tylko u brokerów zezwalających na dema).
    # Gdy true — to jest ŚCIEŻKA GŁÓWNA, a pula (PoolAccount) służy jako awaryjna.
    metaapi_auto_create: bool = os.getenv("METAAPI_AUTO_CREATE", "false").lower() == "true"

    # --- Zakładanie kont demo MT5 (gdy METAAPI_AUTO_CREATE=true) ---
    # Nazwa serwera demo brokera, np. "ICMarketsSC-Demo". Puste => szukanie po keywords.
    metaapi_demo_server_name: str = os.getenv("METAAPI_DEMO_SERVER_NAME", "")
    # Nazwy brokera do wyszukania serwera, po przecinku, np. "ICMarkets,IC Markets".
    metaapi_demo_keywords: str = os.getenv("METAAPI_DEMO_KEYWORDS", "")
    metaapi_demo_leverage: int = int(os.getenv("METAAPI_DEMO_LEVERAGE", "100"))
    # Broker wymaga telefonu w formacie międzynarodowym; Trader go nie zbiera.
    metaapi_demo_phone: str = os.getenv("METAAPI_DEMO_PHONE", "+10000000000")
    # Brokerzy rate-limitują rejestrację dem — minimalny odstęp między żądaniami.
    metaapi_demo_min_interval_sec: float = float(os.getenv("METAAPI_DEMO_MIN_INTERVAL_SEC", "2"))
    metaapi_demo_max_attempts: int = int(os.getenv("METAAPI_DEMO_MAX_ATTEMPTS", "5"))

    # --- Konta demo MT5 z web terminala MetaQuotes (kanał darmowy) ---
    # Zakłada realne konta na serwerze MetaQuotes-Demo, sterując formularzem
    # „Open Demo account" danymi klienta zebranymi przy płatności.
    # Domyślnie WŁĄCZONE — bez tego konta dostają placeholder PropFunding-SIM,
    # który nie istnieje w MT5ze (świeży klon repo nie ma pliku .env).
    metaquotes_web_enabled: bool = os.getenv("METAQUOTES_WEB_ENABLED", "true").lower() == "true"
    metaquotes_web_url: str = os.getenv("METAQUOTES_WEB_URL", "https://web.metatrader.app/terminal?mode=demo")
    metaquotes_web_headless: bool = os.getenv("METAQUOTES_WEB_HEADLESS", "true").lower() == "true"
    metaquotes_web_account_type: str = os.getenv("METAQUOTES_WEB_ACCOUNT_TYPE", "Forex Hedged USD")
    metaquotes_web_leverage: int = int(os.getenv("METAQUOTES_WEB_LEVERAGE", "100"))
    # MetaQuotes limituje rejestracje po IP — odstęp między kolejnymi kontami.
    metaquotes_web_min_interval_sec: float = float(os.getenv("METAQUOTES_WEB_MIN_INTERVAL_SEC", "20"))
    metaquotes_web_timeout_sec: int = int(os.getenv("METAQUOTES_WEB_TIMEOUT_SEC", "45"))
    metaquotes_web_screenshot_dir: str = os.getenv("METAQUOTES_WEB_SCREENSHOT_DIR", "")
    # Formularz wymaga telefonu — używane, gdy klient go nie poda.
    metaquotes_web_default_phone: str = os.getenv("METAQUOTES_WEB_DEFAULT_PHONE", "+10000000000")
    # Adres ZDALNEJ przeglądarki (Chrome DevTools Protocol), np. usługa typu
    # Browserless/Browserbase albo własny Chrome z --remote-debugging-port.
    # Ustawiony => Playwright podłącza się do niej zamiast uruchamiać Chromium
    # u siebie. To jedyny sposób, żeby kanał MetaQuotes działał na hostingu
    # bezserwerowym, gdzie przeglądarki wgrać się nie da.
    browser_cdp_url: str = os.getenv("BROWSER_CDP_URL", "")
    # Co ile odswiezac equity konta (logowanie do terminala trwa ~20 s).
    # To jest zarazem OPOZNIENIE wykrycia breachu.
    metaquotes_web_poll_sec: float = float(os.getenv("METAQUOTES_WEB_POLL_SEC", "120"))
    # Ile przegladarek naraz (kazda to osobna sesja terminala).
    metaquotes_web_concurrency: int = int(os.getenv("METAQUOTES_WEB_CONCURRENCY", "2"))

    # --- Dzień handlowy (reset daily loss) ---
    server_utc_offset_hours: int = int(os.getenv("SERVER_UTC_OFFSET_HOURS", "2"))

    # --- Demo seed ---
    # Na Vercelu domyslnie WYLACZONY — dane demo i konto admina ze znanym
    # haslem nie maja prawa pojawic sie na produkcji przez brak jednej zmiennej.
    auto_seed: bool = os.getenv("AUTO_SEED", "false" if os.getenv("VERCEL") else "true").lower() == "true"

    # --- Marka / strona publiczna ---
    site_name: str = os.getenv("SITE_NAME", "Pro Traders Funding")
    support_email: str = os.getenv("SUPPORT_EMAIL", "support@protradersfunding.com")

    # --- Operator (legal entity) ---
    # EMPTY by default on purpose: the legal pages, the footer and the invoice
    # print each line only when it is set, so nothing made-up is ever published.
    # Fill these in once the company is registered.
    legal_entity_name: str = os.getenv("LEGAL_ENTITY_NAME", "").strip()
    legal_reg_no: str = os.getenv("LEGAL_REG_NO", "").strip()          # e.g. "KRS 0000000000"
    legal_tax_id: str = os.getenv("LEGAL_TAX_ID", "").strip()          # e.g. "NIP 0000000000"
    legal_address: str = os.getenv("LEGAL_ADDRESS", "").strip()
    legal_governing_law: str = os.getenv("LEGAL_GOVERNING_LAW", "").strip()   # e.g. "Poland"
    legal_courts: str = os.getenv("LEGAL_COURTS", "").strip()          # e.g. "the courts of Poland"
    legal_adr_body: str = os.getenv("LEGAL_ADR_BODY", "").strip()      # consumer ADR body, with its URL
    legal_supervisory_authority: str = os.getenv("LEGAL_SUPERVISORY_AUTHORITY", "").strip()
    privacy_email: str = os.getenv("PRIVACY_EMAIL", "").strip()        # empty = support_email
    # Countries we do not serve, ISO2 comma-separated. The default is the set of
    # comprehensively sanctioned countries every benchmark firm excludes; add
    # more here (the list is printed on /restricted-countries).
    restricted_countries: str = os.getenv("RESTRICTED_COUNTRIES", "KP,IR,SY,CU")
    # E-mails of customers who get the Trustpilot review reminder in the portal,
    # comma-separated. Kept out of the source code: it is personal data.
    review_nudge_emails: str = os.getenv("REVIEW_NUDGE_EMAILS", "")
    # Google Analytics 4 (Measurement ID typu G-XXXXXXX). Puste = brak snippetu
    # gtag na stronach — zero requestów do Google.
    #
    # Domyślnie włączone TYLKO na produkcyjnym deployu Vercela. Measurement ID
    # nie jest sekretem (i tak jedzie w HTML-u do każdego odwiedzającego), więc
    # trzymanie go w kodzie oszczędza zmienną, o której łatwo zapomnieć. Ale
    # gdyby wchodził wszędzie, localhost, testy i podglądy z gałęzi lądowałyby
    # w tej samej usłudze co realny ruch i statystyki przestałyby cokolwiek
    # znaczyć. GA_MEASUREMENT_ID nadal nadpisuje — również pustą wartością.
    ga_measurement_id: str = os.getenv(
        "GA_MEASUREMENT_ID",
        "G-GPXYJPLH1G" if os.getenv("VERCEL_ENV") == "production" else "")

    # Microsoft Clarity — nagrania sesji i heatmapy. Ta sama zasada co przy GA4:
    # tylko produkcja, bo nagrania z localhosta i podglądów gałęzi zaśmiecają
    # panel tak samo jak fałszywy ruch. CLARITY_PROJECT_ID nadpisuje, również
    # pustą wartością (czyli da się wyłączyć bez ruszania kodu).
    clarity_project_id: str = os.getenv(
        "CLARITY_PROJECT_ID",
        "xxneptaebw" if os.getenv("VERCEL_ENV") == "production" else "")

    # --- „Sign in with Google" (Google Identity Services) ---
    # OAuth Client ID typu Web z Google Cloud Console. Puste = przycisk w ogóle
    # się nie renderuje, a endpoint /api/auth/google zwraca 404. Client secret
    # NIE jest potrzebny: GIS oddaje podpisany id_token, który weryfikujemy
    # przez oficjalny endpoint tokeninfo.
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()

    @property
    def google_login_enabled(self) -> bool:
        return bool(self.google_client_id)

    # --- Promocja „Upgrade Your Size" ---
    # Klient wpisuje kod promocyjny i zakup provisionuje NASTĘPNY plan w górę
    # (2M, największy tier, bez upgrade'u). Płaci cenę wybranego planu. Bez kodu
    # zakup działa klasycznie — promocja wymaga świadomej aktywacji.
    # Ta jedna flaga rządzi WSZYSTKIM: paskiem na stronie, walidacją kodu i samą
    # mechaniką w checkoucie — inaczej dałoby się reklamować coś, czego kasa nie
    # realizuje (albo odwrotnie: rozdawać upgrade'y po zakończeniu promocji).
    promo_upgrade: bool = os.getenv("PROMO_UPGRADE", "true").lower() == "true"
    # Data ostatniego dnia promocji (YYYY-MM-DD, UTC, włącznie). Puste = bez końca.
    promo_upgrade_ends: str = os.getenv("PROMO_UPGRADE_ENDS", "").strip()
    # Kod aktywujący promocję (case-insensitive; to marketing go rozdaje).
    promo_upgrade_code: str = os.getenv("PROMO_UPGRADE_CODE", "UPGRADE").strip()

    # --- Aplikacja / bezpieczeństwo ---
    app_base_url: str = os.getenv("APP_BASE_URL", "http://localhost:8000")
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me")
    # Nagłówek X-Admin-Token. Puste = wejście tokenem WYŁĄCZONE (zostają konta
    # z is_admin). Domyślne było kiedyś "admin" — z publicznym repo deployowym
    # to gotowy backdoor na każdej instalacji bez ustawionego env.
    admin_token: str = os.getenv("ADMIN_TOKEN", "")
    # Kod na Telegramie przy logowaniu admina z nowego IP. "false" tylko awaryjnie,
    # np. gdy bot nie działa — wtedy panel chroni samo hasło.
    admin_2fa: bool = os.getenv("ADMIN_2FA", "true").lower() != "false"
    # Konta administratorów zakładane przy deployu, bez sięgania do bazy z
    # zewnątrz: "email:haslo:Imię Nazwisko" rozdzielane średnikami. Env jest
    # źródłem prawdy — zmiana hasła tutaj + redeploy nadpisuje hasło w bazie.
    admin_bootstrap: str = os.getenv("ADMIN_BOOTSTRAP", "").strip()
    # Sekret dla crona wyzwalającego POST/GET /api/tick. Puste = endpoint
    # przyjmuje wyłącznie token admina. Vercel Cron sam wysyła ten sekret
    # w nagłówku `Authorization: Bearer …`, gdy CRON_SECRET jest ustawiony.
    cron_secret: str = os.getenv("CRON_SECRET", "")
    # Ile sekund może mieć najświeższy odczyt, zanim wejście na dashboard samo
    # dogoni silnik. 0 = wyłączone (tak jest lokalnie, gdzie kręci się poller).
    # Na hostingu bezserwerowym to JEDYNY sposób, żeby konta żyły — cron Vercela
    # na koncie Hobby chodzi raz na dobę.
    lazy_tick_sec: int = int(os.getenv("LAZY_TICK_SEC", "0"))

    # --- Stripe (brak kluczy => tryb MOCK) ---
    stripe_secret_key: str = os.getenv("STRIPE_SECRET_KEY", "")
    stripe_webhook_secret: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    currency: str = os.getenv("CURRENCY", "usd")
    # Najmniejsza kwota, jaką Stripe przyjmie — w walucie OBCIĄŻENIA (`currency`).
    # Uwaga: Stripe pilnuje minimum w walucie ROZLICZENIA konta, nie obciążenia.
    # To konto rozlicza się w PLN, więc próg to 200 groszy, a nie „$0.50" z
    # dokumentacji dla USD; przy kursie ~3,7 PLN/USD wychodzi ok. $0.54 i zmienia
    # się z kursem. Stąd domyślne $1.00 — zapas, żeby wahania FX nie wywracały
    # checkoutu 500-tką (dokładnie to zdarzyło się na produkcji: amount_too_small).
    stripe_min_charge: float = float(os.getenv("STRIPE_MIN_CHARGE", "1.00"))

    @property
    def stripe_enabled(self) -> bool:
        return bool(self.stripe_secret_key)

    # --- Płatność poza Stripe'em (crypto/przelew), wystawiana ręcznie z panelu ---
    # ZAPASOWY adres: normalnie admin wpisuje go przy zamówieniu (adresy są
    # rotowane) i tamten wygrywa. Wartości domyślnej tu być nie może i nigdy nie
    # będzie — zmyślony adres w mailu to pieniądze klienta wysłane w nicość. Gdy
    # jedno i drugie puste, mail „czekamy na wpłatę" wychodzi bez bloku z adresem
    # (zapowiada, że dane przyjdą osobno), a panel mówi adminowi, że tego brakuje.
    crypto_wallet: str = os.getenv("CRYPTO_WALLET", "")
    crypto_network: str = os.getenv("CRYPTO_NETWORK", "")   # np. "USDT · TRC20"
    crypto_memo: str = os.getenv("CRYPTO_MEMO", "")         # tag/memo, gdy sieć wymaga

    # --- E-mail (SMTP). Brak hosta => maile na konsolę ---
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_pass: str = os.getenv("SMTP_PASS", "")
    mail_from: str = os.getenv("MAIL_FROM", "no-reply@propfunding.local")
    # Budżet maili REJESTRACYJNYCH (kod weryfikacyjny + powitanie). Brevo Free
    # wysyła 300 maili na dobę i nadmiar wypuszcza następnego dnia — farma kont
    # z 01.12.2026 (855 maili w 2 h) zablokowała tak resety hasła i zakupy na
    # dwa dni. Rejestracje biorą najwyżej tyle, reszta limitu zostaje dla maili,
    # bez których klient nie odzyska konta ani nie dostanie zakupu.
    signup_mail_hourly_cap: int = int(os.getenv("SIGNUP_MAIL_HOURLY_CAP", "30"))
    signup_mail_daily_cap: int = int(os.getenv("SIGNUP_MAIL_DAILY_CAP", "150"))
    # Nalot rejestracji: tyle nowych kont w kwadrans / godzinę włącza wstrzymanie
    # (main.nalot_trwa). Zwykły dzień to 1–3 rejestracje, 01.12.2026 było ok. 100
    # na kwadrans — każda z innego IP i w większości przez prawdziwe konto Google,
    # więc captcha i limit na IP tego nie widziały. 0 wyłącza dany próg.
    signup_surge_15min: int = int(os.getenv("SIGNUP_SURGE_15MIN", "10"))
    signup_surge_hour: int = int(os.getenv("SIGNUP_SURGE_HOUR", "20"))
    signup_surge_hold_hours: int = int(os.getenv("SIGNUP_SURGE_HOLD_HOURS", "6"))

    # --- Webhook powiadomień (np. Make/Telegram) — opcjonalny ---
    notify_webhook_url: str = os.getenv("NOTIFY_WEBHOOK_URL", "")

    # --- Kanał Telegram z wypłatami. Brak tokenu albo kanału => kanał wyłączony ---
    # Bot musi być ADMINISTRATOREM kanału z prawem publikowania. Post i tak wychodzi
    # z nazwą kanału, nie bota. Token TYLKO w zmiennych hostingu — repozytorium,
    # z którego deployuje Vercel, jest publiczne (scripts/sync-vercel-repo.sh).
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")     # @kanal albo -100...

    # --- Leady z landingu ---
    # Osobny czat, i to nie jest kosmetyka: TELEGRAM_CHAT_ID to PUBLICZNY kanał
    # z certyfikatami wypłat, a alert o leadzie niesie imię, mail i telefon.
    # Puste = alerty o leadach nie wychodzą wcale (lead i tak jest w bazie).
    telegram_leads_chat_id: str = os.getenv("TELEGRAM_LEADS_CHAT_ID", "")
    # Darmowy challenge to inny koszt i inni ludzie przy telefonie niż zakup,
    # więc te leady mają własny czat. Puste = wpadają do czatu wyżej, razem
    # z płatnymi — tak było, zanim ten podział powstał.
    telegram_free_leads_chat_id: str = os.getenv("TELEGRAM_FREE_LEADS_CHAT_ID", "")
    # ...i własnego BOTA. Zamrożenie konta Telegrama we wrześniu 2026 odebrało
    # jednemu botowi uprawnienia we wszystkich kanałach naraz, bo wszystkim
    # zajmował się ten sam. Osobny token dla darmowego czatu sprawia, że
    # następna taka awaria zabiera jeden kanał, a nie komplet.
    # Puste = ten czat obsługuje bot główny, czyli zachowanie sprzed podziału.
    telegram_free_leads_bot_token: str = os.getenv("TELEGRAM_FREE_LEADS_BOT_TOKEN", "")
    # Własny sekret webhooka tego bota. Osobny, a nie wspólny, bo każdy bot ma
    # w Telegramie własne `setWebhook` — współdzielenie sekretu znaczyłoby, że
    # jego rotacja wymaga jednoczesnego dostępu do obu tokenów.
    telegram_free_leads_webhook_secret: str = os.getenv(
        "TELEGRAM_FREE_LEADS_WEBHOOK_SECRET", "")
    # To samo dla czatu z leadami płatnymi. Docelowy podział to trzy boty:
    # ten czat, czat darmowy i kanały treści (wypłaty, account management,
    # track record) — każdy osobno, żeby zamrożenie konta zabierało jedną
    # trzecią. Puste = czat obsługuje bot główny, czyli stan sprzed podziału.
    telegram_leads_bot_token: str = os.getenv("TELEGRAM_LEADS_BOT_TOKEN", "")
    telegram_leads_webhook_secret: str = os.getenv("TELEGRAM_LEADS_WEBHOOK_SECRET", "")

    # --- Pozostałe kanały treści ---
    # Kanał z wypłatami siedzi wyżej jako TELEGRAM_CHAT_ID (publikuje na niego
    # Payout BOT). Te dwa obsługuje kolejka treści i panel; domyślne wartości to
    # publiczne adresy, więc bez env i tak celują tam, gdzie trzeba.
    telegram_mgmt_chat_id: str = os.getenv("TELEGRAM_MGMT_CHAT_ID", "@forex_passing")
    telegram_trackrecord_chat_id: str = os.getenv(
        "TELEGRAM_TRACKRECORD_CHAT_ID", "@forex_passing_track_record")
    # Adres workflow odswiezajacego plakaty track record. W ZMIENNEJ, nie w
    # kodzie: to repozytorium jest publiczne, a adres zdradza partnera —
    # pilnuje tego test `test_domena_partnera_nie_siedzi_w_kodzie`.
    # Puste = panel pokazuje instrukcje zamiast przycisku.
    trackrecord_workflow_url: str = os.getenv("TRACKRECORD_WORKFLOW_URL", "")
    # Deploy hook, ktorym panel odswieza track record RECZNIE. Caly lancuch
    # wisi na jednym zdarzeniu: deploy produkcyjny przelicza serie na stronie
    # (pierwszy krok builda), a udany deploy budzi workflow, ktory zrzuca te
    # strone na plakaty, podmienia je w czterech istniejacych postach i pisze
    # opis kanalu. Deploy hook to jedyny sposob, zeby ten lancuch ruszyc bez
    # PAT-a do GitHuba — a PAT wygasa i jest kolejna rzecza do pilnowania.
    # Sam URL jest sekretem (kto go ma, ten deployuje), wiec siedzi w zmiennej.
    # Puste = panel mowi, czego brakuje, zamiast pokazywac martwy przycisk.
    trackrecord_deploy_hook: str = os.getenv("TRACKRECORD_DEPLOY_HOOK", "")
    # Sekret, którym landing autoryzuje POST /api/leads/ingest. Osobny od
    # ADMIN_TOKEN: landing stoi na cudzym hostingu i wycieka mu najwyżej prawo
    # dopisania leada, nigdy panel. Puste = endpoint odmawia wszystkiego.
    lead_ingest_token: str = os.getenv("LEAD_INGEST_TOKEN", "")
    # Sekret, który Telegram odsyła w nagłówku X-Telegram-Bot-Api-Secret-Token
    # przy każdym update. Bez niego /api/telegram/webhook przyjmowałby zmianę
    # statusu od kogokolwiek, kto zna adres. Puste = webhook odmawia.
    telegram_webhook_secret: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")

    # --- SMS (Twilio) ---
    # Wyjście awaryjne do leada, któremu nie działa Telegram. Komplet trzech
    # zmiennych albo nic: brak choćby jednej = panel nie proponuje wysyłki,
    # zamiast dawać przycisk, który zawsze odmawia. `TWILIO_FROM` to numer
    # nadawcy ALBO identyfikator Messaging Service (`MG…`) — patrz sms.py.
    twilio_sid: str = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    twilio_token: str = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    twilio_from: str = os.getenv("TWILIO_FROM", "").strip()
    # Dokąd SMS ma zaprowadzić człowieka. Cały sens tej wysyłki to wrócić do
    # Telegrama, gdzie dział pracuje — SMS jest mostem, nie kanałem rozmowy.
    # Adres w zmiennej, nie w kodzie: to handle marki partnerskiej, a repo jest
    # publiczne. Puste = SMS-y nie wychodzą (most donikąd jest gorszy niż brak).
    sms_telegram_url: str = os.getenv("SMS_TELEGRAM_URL", "").strip()
    # Desk DARMOWEGO lejka (/freeaccount) — inne konto niż płatny desk, bo
    # obsługują je inni ludzie i inny bot. Lead z `source=free*` dostaje ten
    # link w SMS-ie, w automacie mailowym i w szablonie „Free account is
    # ready"; puste = spada na `SMS_TELEGRAM_URL`, żeby brak zmiennej nie
    # zostawił darmowego leada bez żadnego adresu.
    free_telegram_url: str = os.getenv("FREE_TELEGRAM_URL", "").strip()

    def telegram_url_desku(self, free: bool) -> str:
        """Link do desku właściwego dla lejka — jedno miejsce tej decyzji."""
        return (self.free_telegram_url or self.sms_telegram_url) if free else self.sms_telegram_url

    # --- Mail do leada ---
    # Trzeci kanał, po Telegramie i SMS-ie, i jedyny, który ZAWSZE ma dokąd
    # pójść: adres jest polem wymaganym formularza, a handle'a i numeru bywa
    # brak. Stąd nie jest kanałem masowym — jest dnem drabiny kontaktu.
    #
    # Nadawcą MUSI być adres marki, przez którą człowiek się zgłosił, a nie
    # `MAIL_FROM`. Lead nie zna tej firmy; mail z jej domeny jest dla niego
    # mailem od obcego i tak zostanie potraktowany. Puste = panel nie proponuje
    # wysyłki, zamiast dawać przycisk, który wysyła spod złego szyldu.
    # Klucz API Resend dla maili spod marki landingu. Ustawiony = `lead_mail`
    # wysyła przez HTTPS Resenda zamiast SMTP; pusty = SMTP jak dotąd. Osobny
    # dostawca, bo domena tej marki jest zweryfikowana TAM, nie u dostawcy
    # SMTP platformy — mail spod niej przez cudzy SMTP dostaje etykietę
    # „via" albo ląduje w spamie.
    resend_api_key: str = os.getenv("RESEND_API_KEY", "").strip()
    # Opcjonalny drugi klucz Resenda — tylko do CZYTANIA maili przychodzących
    # na domenę platformy, gdy ta domena siedzi na innym koncie Resenda niż
    # domena landingu (`app/inbox.py`). Pusty = wszystko z `RESEND_API_KEY`.
    resend_api_key_ptf: str = os.getenv("RESEND_API_KEY_PTF", "").strip()
    # Kopia każdego ODEBRANEGO maila (webhook Resenda `email.received`) na
    # te adresy, po przecinku (`app/mail_forward.py`). Pusty = bez kopii,
    # maile są tylko w panelu. Adres prywatny — w env, nie w kodzie.
    mail_forward_to: str = os.getenv("MAIL_FORWARD_TO", "").strip()
    # Nadawca spod marki landingu. Przy ustawionym kluczu Resend WYGRYWA
    # `RESEND_FROM`: domena nadawcy musi być zweryfikowana u Resenda, a stary
    # `LEAD_MAIL_FROM` był dobierany pod SMTP i może wskazywać skrzynkę, której
    # Resend nie podpisze. Bez klucza zostaje `LEAD_MAIL_FROM`, a `RESEND_FROM`
    # jest tylko zapasem — jedna zmienna wystarcza w obu konfiguracjach.
    lead_mail_from: str = (
        (os.getenv("RESEND_FROM", "").strip() if os.getenv("RESEND_API_KEY", "").strip() else "")
        or os.getenv("LEAD_MAIL_FROM", "").strip()
        or os.getenv("RESEND_FROM", "").strip())
    # Logo do nagłówka tego maila. MUSI stać na domenie marki z landingu:
    # obrazek zaciągany z domeny tej firmy zdradza w kliencie pocztowym
    # dokładnie to, czego pilnuje `lead_mail_from`. W zmiennej z tego samego
    # powodu co `SMS_TELEGRAM_URL` — repo jest publiczne. Puste = nagłówek
    # pisany tekstem, mail wychodzi normalnie.
    lead_mail_logo_url: str = os.getenv("LEAD_MAIL_LOGO_URL", "").strip()
    # Adres do PISANIA pod marką landingu (stopka maila i Reply-To). Nadawca
    # bywa skrzynką „noreply@", na którą odpowiedź leada przepada, a landing
    # od zawsze podaje „contact@". Puste = „contact@" z domeny nadawcy — domeny
    # marki w kodzie być nie może (repo jest publiczne).
    lead_mail_contact: str = os.getenv("LEAD_MAIL_CONTACT", "").strip()
    # Dokąd idzie ODRZUCONY. Kanał do subskrypcji, nie adres do pisania — i to
    # jest CAŁA różnica wobec `SMS_TELEGRAM_URL`: tam się pisze, tu się dołącza.
    # Pomylenie tych dwóch adresów kosztuje najwięcej po cichu: zakwalifikowany
    # wysłany na kanał nie ma gdzie napisać, a odrzucony wysłany do działu
    # zajmuje czas rozmowy, której ten mail mu nie obiecuje. W zmiennej z tego
    # samego powodu co reszta — repo jest publiczne, a to handle marki
    # partnerskiej. Puste = mail do leada nie wychodzi wcale (patrz
    # `lead_mail.czego_brakuje`), bo połowa jego treści prowadziłaby donikąd.
    lead_telegram_channel_url: str = os.getenv("LEAD_TELEGRAM_CHANNEL_URL", "").strip()
    # Sekret w ADRESIE webhooka od dostawcy poczty — nie w nagłówku, bo Brevo
    # nie podpisuje wywołań i nie pozwala dodać własnego nagłówka; adres z
    # tokenem w query to jedyna kontrola, jaka tam jest. Puste = webhook
    # odmawia, czyli historia leada po prostu nie wie o doręczeniach.
    brevo_webhook_secret: str = os.getenv("BREVO_WEBHOOK_SECRET", "").strip()

    # --- Strona partnerska ---
    # Firma partnerska prowadzi własny landing i chce, żeby jej klient płacił
    # nie opuszczając jej domeny. Jej serwer czyta zamówienie przez
    # GET /api/pay/<token>, więc potrzebuje własnego sekretu — znowu osobnego
    # od ADMIN_TOKEN, bo stoi na cudzym hostingu. Puste = odczyt zamknięty.
    partner_api_token: str = os.getenv("PARTNER_API_TOKEN", "")
    # Adres, pod którym partner wystawia swoją stronę płatności; panel dokleja
    # do niego `/pay/<token>`. Hosta partnera NIE MA w kodzie — oba repozytoria
    # są publiczne, więc adres żyje wyłącznie tutaj, w zmiennej środowiskowej.
    # Puste = panel oferuje tylko link na własnej domenie, czyli stan sprzed
    # tej zmiany.
    partner_pay_base_url: str = os.getenv("PARTNER_PAY_BASE_URL", "").rstrip("/")
    # Czy z NASZEGO ruchu dorzucać uderzeń budzikowi partnera. Ten sam
    # adres co wyżej, inne zastosowanie: u partnera licznik miejsc
    # odświeża się ruchem, bo cron Hobby ma dwa sloty i oba zajmuje ten
    # panel. Wyłącznik jest, bo to uprzejmość wobec cudzego systemu,
    # a nie nasza funkcja — ma dać się zgasić bez zmiany kodu.
    # Czy kolejka treści publikuje z ruchu strony. Bez tego chodzi wyłącznie
    # z crona, a ten na Hobby budzi się raz na dobę — wtedy rozrzucone pory
    # publikacji są dekoracją, bo wszystko i tak wychodzi o godzinie crona.
    content_on_traffic: bool = (
        os.getenv("CONTENT_ON_TRAFFIC", "true").strip().lower()
        not in ("0", "false", "no"))
    partner_ping_on_traffic: bool = (
        os.getenv("PARTNER_PING_ON_TRAFFIC", "true").strip().lower()
        not in ("0", "false", "no"))
    # Reach BOT: skan publicznego podglądu kanałów z ruchu strony (co 10 min).
    # Zapas na posty, których webhook Telegrama nie zgłosił.
    reach_scan_on_traffic: bool = (
        os.getenv("REACH_SCAN_ON_TRAFFIC", "true").strip().lower()
        not in ("0", "false", "no"))
    # Rabat należny klientowi, którego przyprowadził partner. To warunek umowy,
    # więc — tak samo jak adres wyżej — nie ma go w kodzie: repozytorium jest
    # publiczne, a stawka potrafi się zmienić szybciej niż deploy. 0 = okno
    # zamówienia w ogóle nie proponuje ceny partnerskiej.
    partner_discount_pct: float = float(os.getenv("PARTNER_DISCOUNT_PCT", "0") or 0)
    # Program poleceń partnera: jego baza dostaje od nas dwa fakty o każdym
    # poleconym — zgłoszenie z `ref` i pierwszą prawdziwą wypłatę — żeby
    # polecenie dopisało się i potwierdziło samo (app/polecenia.py). Pełny adres
    # funkcji i sekretny klucz jej bazy żyją wyłącznie tutaj, z tego samego
    # powodu co adres wyżej. Puste którekolwiek = nic nie wychodzi.
    referral_sync_url: str = os.getenv("REFERRAL_SYNC_URL", "").strip()
    referral_sync_key: str = os.getenv("REFERRAL_SYNC_KEY", "").strip()

    # Payout BOT łapie swój dzienny slot także na ruchu strony (middleware w
    # main.py). To wyłącznik awaryjny tej ścieżki — cron /api/tick zostaje wtedy
    # jedynym wyzwalaczem. Testy ustawiają false, żeby zwykłe odczyty dashboardu
    # nie tworzyły wypłat przy okazji.
    payoutbot_on_traffic: bool = os.getenv("PAYOUTBOT_ON_TRAFFIC", "true").lower() == "true"

    # Dzienny recap wychodzi z ruchu strony od 06:00 czasu polskiego (ten sam
    # middleware); cron /api/tick o 15:00 UTC tylko dosyła w dni bez wejść.
    # Wyłącznik awaryjny jak wyżej — testy ustawiają false, żeby zwykłe odczyty
    # nie zużywały dziennego guardu recapu.
    recap_on_traffic: bool = os.getenv("RECAP_ON_TRAFFIC", "true").lower() == "true"

    # Follow-upy leadów jeżdżą na tym samym ruchu (guard w app_settings ogranicza
    # przebieg do raz na ~10 minut) — cron Hobby chodzi raz na dobę, a „nikt nie
    # wziął leada od 30 minut" o 15:00 następnego dnia nikogo już nie ratuje.
    # Wyłącznik awaryjny jak wyżej; testy ustawiają false z tego samego powodu.
    leads_on_traffic: bool = os.getenv("LEADS_ON_TRAFFIC", "true").lower() == "true"

    # --- Reach BOT: dokupowanie zasięgu pod postami kanału ---
    # Adres i klucz dostawcy TYLKO w zmiennych hostingu: to repozytorium jest
    # publiczne. Reszta konfiguracji (usługi, ilości, próg salda) siedzi
    # w app_settings, bo zmienia się z panelu, nie deployem.
    reach_api_url: str = os.getenv("REACH_API_URL", "")
    reach_api_key: str = os.getenv("REACH_API_KEY", "")

    @property
    def telegram_on(self) -> bool:
        # TELEGRAM_ENABLED=false to awaryjny wylacznik na CAŁEGO bota —
        # normalnie o wszystkim decyduje obecnosc tokenu i kanalu (tak samo
        # jak przy push). Czytany w jednym miejscu, bo każdy kanał ma własny
        # warunek i tylko ten wyłącznik jest wspólny.
        return os.getenv("TELEGRAM_ENABLED", "true").lower() == "true"

    @property
    def telegram_enabled(self) -> bool:
        return self.telegram_on and bool(self.telegram_bot_token and self.telegram_chat_id)

    # --- Zrzut certyfikatu do obrazka (zewnętrzna przeglądarka po HTTP) ---
    # Serwer nie ma czym zrobić rastra: JPG w portalu powstaje w przeglądarce
    # klienta, a Chromium (~150 MB) nie wejdzie w bundel funkcji. Dlatego zrzut
    # robi usługa zewnętrzna — hostowana albo `browserless/chrome` na własnym VPS.
    shot_api_url: str = os.getenv("SHOT_API_URL", "")
    shot_api_token: str = os.getenv("SHOT_API_TOKEN", "")

    # --- Web push (PWA). Brak kluczy => push wyłączony ---
    # Klucze VAPID (base64url): wygeneruj raz przez
    #   python -m app.push  (wypisze parę do wklejenia w env)
    # i NIE zmieniaj na produkcji — nowe klucze unieważniają wszystkie subskrypcje.
    vapid_private_key: str = os.getenv("VAPID_PRIVATE_KEY", "")
    vapid_public_key: str = os.getenv("VAPID_PUBLIC_KEY", "")
    vapid_sub: str = os.getenv("VAPID_SUB", "")   # kontakt dla push service, np. mailto:...

    # --- Częstotliwość wypłat (domyślnie bi-weekly) ---
    # Ile dni musi minąć od ostatniego wniosku (nieodrzuconego) albo wypłaty na
    # koncie, zanim trader złoży następny. 0 = on demand (bez limitu).
    # Konta z add-onem On-demand Payout omijają ten limit (patrz Account.ondemand_payout).
    payout_interval_days: int = int(os.getenv("PAYOUT_INTERVAL_DAYS", "14"))

    # --- Testowe wypłaty w vUSDT (Polygon Mainnet) ---
    # vUSDT to token TESTOWY bez wartości (kontrakt z ~/vusdt-faucet). Tryb
    # włącza flaga VUSDT_TEST_PAYOUTS + komplet kluczy (sender, token, Turnstile)
    # — także na produkcji, gdy env jest ustawiony.
    vusdt_test_payouts: bool = os.getenv("VUSDT_TEST_PAYOUTS", "false").lower() == "true"
    vusdt_sender_private_key: str = os.getenv("VUSDT_SENDER_PRIVATE_KEY", "")
    vusdt_token_address: str = os.getenv("VUSDT_TOKEN_ADDRESS",
                                         "0x384D011E3775a2Da92A04fB84862cfaB3566CEb2")
    # Pierwszy z listy jest główny, reszta to zapas (publiczne RPC padają bez ostrzeżenia).
    polygon_rpc_urls: str = os.getenv(
        "POLYGON_RPC_URLS",
        "https://polygon-bor-rpc.publicnode.com,https://polygon.drpc.org,"
        "https://1rpc.io/matic,https://polygon.gateway.tenderly.co")
    vusdt_max_fee_gwei: float = float(os.getenv("VUSDT_MAX_FEE_GWEI", "500"))
    vusdt_min_pol: float = float(os.getenv("VUSDT_MIN_POL", "0.05"))
    turnstile_site_key: str = os.getenv("TURNSTILE_SITE_KEY", "")
    turnstile_secret_key: str = os.getenv("TURNSTILE_SECRET_KEY", "")

    @property
    def signup_captcha_enabled(self) -> bool:
        return bool(self.turnstile_site_key and self.turnstile_secret_key)

    @property
    def vusdt_payouts_enabled(self) -> bool:
        return self.vusdt_test_payouts and bool(
            self.vusdt_sender_private_key and self.vusdt_token_address
            and self.turnstile_site_key and self.turnstile_secret_key)

    @property
    def push_enabled(self) -> bool:
        # PUSH_ENABLED=false to awaryjny wylacznik (testy, incydent) — normalnie
        # o wszystkim decyduje obecnosc kluczy.
        if os.getenv("PUSH_ENABLED", "true").lower() != "true":
            return False
        return bool(self.vapid_private_key and self.vapid_public_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
