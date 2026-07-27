# 🔥 Łowca Cen

Prywatny monitor cen polskich sklepów (Media Expert, x-kom, RTV Euro AGD, Morele)
z Ceneo jako punktem odniesienia. Backend w Pythonie 3.11+ (FastAPI + APScheduler +
SQLite), frontend to PWA działająca w przeglądarce na macOS i jako aplikacja na
ekranie początkowym iPhone'a.

Aplikacja co 15 minut (konfigurowalne) sprawdza ceny podanych URL-i produktów,
zapisuje historię, wykrywa okazje według trzech reguł i wysyła powiadomienia
trzema kanałami: Web Push, powiadomienia macOS i ntfy.

---

## Spis treści

1. [Wymagania](#1-wymagania)
2. [Instalacja](#2-instalacja)
3. [Uruchomienie](#3-uruchomienie)
4. [Autostart na Macu (launchd)](#4-autostart-na-macu-launchd)
5. [Tailscale — dostęp z iPhone'a](#5-tailscale--dostęp-z-iphonea)
6. [Dodanie PWA do ekranu początkowego iOS](#6-dodanie-pwa-do-ekranu-początkowego-ios)
7. [Powiadomienia](#7-powiadomienia)
8. [config.json — opis pól](#8-configjson--opis-pól)
9. [Dodawanie produktów](#9-dodawanie-produktów)
10. [Dodawanie nowego sklepu](#10-dodawanie-nowego-sklepu)
11. [⚠️ Weryfikacja selektorów cen](#11-️-weryfikacja-selektorów-cen)
12. [Wykrywanie okazji](#12-wykrywanie-okazji)
13. [REST API](#13-rest-api)
14. [Baza danych](#14-baza-danych)
15. [Testy](#15-testy)
16. [Rozwiązywanie problemów](#16-rozwiązywanie-problemów)
17. [Struktura projektu](#17-struktura-projektu)

---

## 1. Wymagania

* macOS (host) z Pythonem **3.11 lub nowszym** (`python3 --version`)
* iPhone z **iOS 16.4+** (wymóg Web Push; ntfy działa na starszych)
* Tailscale zainstalowany na Macu i na iPhonie
* Brak Dockera, brak logowania — aplikacja jest przeznaczona wyłącznie do sieci
  prywatnej (Tailscale). **Nie wystawiaj portu 8342 do internetu.**

## 2. Instalacja

```bash
# projekt zakłada katalog ~/lowca-cen
cp -R lowca-cen ~/lowca-cen        # albo: git clone … ~/lowca-cen
cd ~/lowca-cen

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Jeśli instalacja `pywebpush` przerwie się błędem `AttributeError: install_layout`
(konflikt zależności `http-ece` z nowym `setuptools`), zainstaluj ją tak:

```bash
pip install "setuptools<81" wheel
pip install --no-build-isolation pywebpush
```

Web Push jest opcjonalny — bez `pywebpush` aplikacja działa normalnie, po prostu
pomija ten kanał powiadomień (kanały macOS i ntfy działają dalej).

### Klucze VAPID (Web Push)

```bash
python tools/generate_vapid.py            # zapisuje klucze do config.json
python tools/generate_vapid.py --subject "mailto:twoj@email.pl"
python tools/generate_vapid.py --print    # tylko wypisz, nic nie zapisuj
```

Klucze generuje się **raz**. Nadpisanie ich (`--force`) unieważnia wszystkie
istniejące subskrypcje push i trzeba je włączyć ponownie na każdym urządzeniu.

### Ikony PWA

Ikony (180/192/512 px + maskable) są już w `static/icons/`. Aby wygenerować je
ponownie (np. po zmianie kolorów):

```bash
python tools/generate_icons.py
```

## 3. Uruchomienie

```bash
cd ~/lowca-cen
./run.sh
# lub bezpośrednio:
venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8342
```

* na Macu: <http://localhost:8342>
* z iPhone'a przez Tailscale: `http://<nazwa-maca>:8342` (patrz punkt 5)

Pierwszy przebieg scrapowania startuje ~20 sekund po uruchomieniu serwera,
kolejne co `interwal_minut`. Przycisk ⟳ w prawym górnym rogu wymusza przebieg
natychmiast (trwa kilkadziesiąt sekund — między requestami są celowe przerwy
2–5 s).

## 4. Autostart na Macu (launchd)

```bash
cd ~/lowca-cen
bash launchd/install.sh
```

Skrypt podstawia prawdziwą ścieżkę projektu do `launchd/pl.lowcacen.plist`,
kopiuje go do `~/Library/LaunchAgents/pl.lowcacen.plist` i ładuje.

Przydatne polecenia:

```bash
launchctl list | grep pl.lowcacen                       # status
tail -f ~/lowca-cen/logs/lowca-cen.log                  # logi
launchctl unload ~/Library/LaunchAgents/pl.lowcacen.plist   # zatrzymanie
launchctl load -w ~/Library/LaunchAgents/pl.lowcacen.plist  # ponowny start
```

Agent uruchamia się po zalogowaniu użytkownika (`LaunchAgents`, nie
`LaunchDaemons`) — to konieczne, żeby działały powiadomienia macOS przez
`osascript`. Serwer nie działa, gdy Mac jest wyłączony lub uśpiony; po wybudzeniu
APScheduler nadrobi zaległy przebieg (`misfire_grace_time`).

## 5. Tailscale — dostęp z iPhone'a

1. **Na Macu**: zainstaluj Tailscale (App Store lub `brew install --cask tailscale`),
   zaloguj się i włącz. Sprawdź nazwę i adres maszyny:

   ```bash
   tailscale status
   tailscale ip -4          # np. 100.101.102.103
   ```

2. **Na iPhonie**: zainstaluj aplikację Tailscale z App Store i zaloguj się na
   **to samo konto**. Włącz VPN (przełącznik w aplikacji).

3. **Adres do wpisania na iPhonie** — dowolny z dwóch:

   * MagicDNS (zalecane, stabilne): `http://<nazwa-maca>:8342`
     np. `http://macbook-air:8342`. Nazwę zobaczysz w `tailscale status` albo w
     panelu <https://login.tailscale.com/admin/machines>. MagicDNS włączasz w
     panelu: *DNS → MagicDNS → Enable*.
   * Adres IP z sieci Tailscale: `http://100.101.102.103:8342`

4. Zapora macOS: jeśli *Ustawienia systemowe → Sieć → Zapora sieciowa* jest
   włączona, przy pierwszym uruchomieniu zezwól Pythonowi/uvicornowi na
   połączenia przychodzące.

5. **Uwaga o HTTPS i Web Push**: przeglądarki wymagają bezpiecznego kontekstu
   (HTTPS lub `localhost`) do rejestracji service workera i push. Adres
   `http://…:8342` z Tailscale **nie jest** bezpiecznym kontekstem — na iPhonie
   Web Push zadziała dopiero po włączeniu HTTPS. Najprostsze rozwiązanie to
   Tailscale Serve, które nadaje maszynie certyfikat `*.ts.net`:

   ```bash
   # jednorazowo w panelu Tailscale: DNS → HTTPS Certificates → Enable
   tailscale serve --bg 8342
   tailscale serve status        # pokaże adres https://<nazwa-maca>.<tailnet>.ts.net/
   ```

   Ten adres `https://…ts.net` wpisz na iPhonie — działa Web Push i PWA.
   Jeśli nie chcesz konfigurować HTTPS, używaj kanału **ntfy** (punkt 7.3),
   który daje natywne powiadomienia na iOS bez Web Push.

## 6. Dodanie PWA do ekranu początkowego iOS

1. Włącz Tailscale na iPhonie.
2. Otwórz w **Safari** (nie Chrome — tylko Safari potrafi zainstalować PWA):
   `https://<nazwa-maca>.<tailnet>.ts.net` (lub `http://<nazwa-maca>:8342`).
3. Dotknij ikony **Udostępnij** (kwadrat ze strzałką w górę).
4. Wybierz **Dodaj do ekranu początkowego**.
5. Zatwierdź nazwę „Łowca Cen” → **Dodaj**.
6. Uruchom aplikację **z ekranu początkowego** — otworzy się bez paska Safari.
7. Wejdź w zakładkę **Ustawienia** i dotknij **Włącz powiadomienia**, potem
   zezwól w oknie systemowym.

Ważne: żądanie uprawnień do powiadomień na iOS działa **tylko** w aplikacji
uruchomionej z ekranu początkowego i **tylko** przy pierwszym dotknięciu
przycisku (gest użytkownika). Później uprawnienia zmienia się w
*Ustawienia → Powiadomienia → Łowca Cen*.

## 7. Powiadomienia

Treść powiadomienia (wszystkie kanały):

```
🔥 Apple iPhone 15 128GB — x-kom: 2 799,00 zł
było 3 299,00 zł, powód: cena poniżej progu 2 799,00 zł
```

Kliknięcie otwiera stronę oferty.

Test wszystkich kanałów: zakładka **Ustawienia → Wyślij powiadomienie testowe**
(albo `curl -X POST http://localhost:8342/api/notify/test`).

### 7.1 Web Push (VAPID)

* Wymaga wygenerowanych kluczy VAPID (punkt 2) i restartu serwera.
* Frontend rejestruje service workera i wysyła subskrypcję do
  `POST /api/push/subscribe`; backend przechowuje ją w tabeli
  `push_subscriptions` i wysyła push przy każdym alercie (biblioteka `pywebpush`).
* Wygasłe subskrypcje (HTTP 404/410) są automatycznie usuwane z bazy.

**Ograniczenia iOS — przeczytaj:**

* wymagany **iOS 16.4 lub nowszy**,
* PWA **musi** być dodana do ekranu początkowego przez **Safari** — w zwykłej
  karcie Safari Web Push nie działa,
* powiadomienia trzeba **włączyć ręcznie** (przycisk w aplikacji + zgoda
  systemowa; potem *Ustawienia → Powiadomienia → Łowca Cen*),
* strona musi być serwowana po **HTTPS** (patrz punkt 5.5 — Tailscale Serve),
* usunięcie aplikacji z ekranu początkowego kasuje subskrypcję.

### 7.2 macOS

Gdy backend działa na Macu, każdy alert wyświetla banner przez
`osascript display notification` (z dźwiękiem *Glass*). Działa tylko w sesji
zalogowanego użytkownika. Przy pierwszym powiadomieniu macOS może zapytać o
zgodę dla aplikacji „Script Editor”/terminala — trzeba ją potwierdzić w
*Ustawienia systemowe → Powiadomienia*.

### 7.3 ntfy (zalecany fallback na iOS)

Najprostszy sposób na natywne powiadomienia na iPhonie bez zabawy w HTTPS i
Web Push:

1. Zainstaluj aplikację **ntfy** z App Store.
2. Wymyśl trudny do odgadnięcia temat, np. `lowca-cen-k7f3x9q2`
   (temat = hasło; każdy, kto go zna, widzi Twoje powiadomienia).
3. Wpisz go w `config.json`: `"ntfy_topic": "lowca-cen-k7f3x9q2"` i zrestartuj serwer.
4. W aplikacji ntfy: **+ → Subscribe to topic** → ten sam temat.

Backend wysyła `POST https://ntfy.sh/<temat>` z tytułem, ceną i linkiem do
oferty (nagłówek `Click`, akcja „Otwórz ofertę”). Pełna treść z polskimi znakami
i emoji jest w treści wiadomości; nagłówek `Title` jest transliterowany do ASCII,
bo nagłówki HTTP nie przenoszą UTF-8.

## 8. config.json — opis pól

```jsonc
{
  "interwal_minut": 15,          // co ile minut przebieg scrapowania
  "prog_spadku_procent": 20,     // reguła 2: minimalny spadek vs mediana
  "prog_ceneo_procent": 85,      // reguła 3: % najniższej ceny z Ceneo
  "ntfy_topic": "",              // pusty = kanał ntfy wyłączony
  "vapid_keys": {                // uzupełnia tools/generate_vapid.py
    "public_key": "",
    "private_key": "",
    "subject": "mailto:lowca-cen@example.com"
  },

  "opoznienie_min_s": 2.0,       // losowa przerwa między requestami (od)
  "opoznienie_max_s": 5.0,       // …(do)
  "timeout_s": 15,               // timeout pojedynczego requestu
  "retry": 1,                    // liczba ponowień po błędzie
  "dedup_godzin": 6,             // ten sam alert max 1× na 6 h
  "okno_mediany_dni": 14,        // okno mediany dla reguły 2
  "min_pomiarow_mediany": 5,     // min. liczba pomiarów dla reguły 2

  "selektory": {                 // opcjonalne nadpisanie selektorów CSS
    "x-kom": ["[data-name=\"productPrice\"]", "meta[itemprop=price]@content"]
  },

  "products": [
    {
      "nazwa": "Apple iPhone 15 128GB",
      "prog_ceny": 2799.0,                       // opcjonalny, w zł
      "url_ceneo": "https://www.ceneo.pl/121566356",  // opcjonalny
      "urls": {
        "x-kom": "https://www.x-kom.pl/p/…",
        "mediaexpert": "https://www.mediaexpert.pl/…",
        "euro": "https://www.euro.com.pl/…",
        "morele": "https://www.morele.net/…"
      }
    }
  ]
}
```

Klucze sklepów: `mediaexpert`, `x-kom`, `euro`, `morele` (oraz `ceneo` w
`selektory`). Zmiany w `products` można robić przez UI — zapis idzie prosto do
`config.json` (z kopią `.bak`). Zmiany pozostałych pól wymagają restartu serwera.

Dołączony `config.json` zawiera 3 przykładowe produkty (iPhone 15 128GB,
Sony WH-1000XM5, LEGO 42143) — **URL-e i ceny są przykładowe**, podmień je na
własne (sklepy zmieniają adresy produktów).

## 9. Dodawanie produktów

**Przez PWA** (najwygodniej): zakładka **Dodaj** → nazwa, opcjonalny próg
cenowy, opcjonalny URL Ceneo i URL-e w poszczególnych sklepach → **Zapisz**.
Edycja i usuwanie: przyciski na kafelku produktu. Zmiana nazwy zachowuje
dotychczasową historię cen.

**Ręcznie**: dopisz obiekt do `products` w `config.json` i zrestartuj serwer
(albo kliknij ⟳ — konfiguracja czytana jest przy każdym przebiegu).

Wskazówka: wklejaj **czyste URL-e produktów**, bez parametrów śledzących
(`?utm_…`). Aplikacja celowo nie przeszukuje kategorii sklepów — tylko konkretne
adresy produktów.

## 10. Dodawanie nowego sklepu

Jeden plik na sklep, wspólny interfejs `fetch_price(url) -> Decimal | None`.

1. Utwórz `app/scrapers/nowysklep.py`:

   ```python
   from .base import BaseScraper, Selector

   class NowySklepScraper(BaseScraper):
       key = "nowysklep"                 # klucz używany w config.json
       name = "Nowy Sklep"
       hosts = ("nowysklep.pl", "www.nowysklep.pl")
       selectors = (                     # fallback po JSON-LD
           Selector(".product-price"),
           Selector("[data-price]", "data-price"),
       )
   ```

2. Zarejestruj klasę w `app/scrapers/__init__.py` (import + wpis w `SHOP_CLASSES`).
3. Sprawdź selektory na prawdziwej stronie: `python tools/inspect_page.py <URL>`.
4. Restart serwera — nowy sklep pojawi się w formularzu w PWA.

Jeśli sklep publikuje JSON-LD (schema.org Product/Offer), często nie trzeba
żadnych selektorów — klasa bazowa czyta go automatycznie.

## 11. ⚠️ Weryfikacja selektorów cen

Kolejność wyciągania ceny jest zawsze taka sama:

1. **JSON-LD** — `<script type="application/ld+json">`, schema.org Product/Offer
   (`price`, `lowPrice`); to główne i najstabilniejsze źródło,
2. **selektory CSS** zdefiniowane w module sklepu (nadpisywalne w `config.json`),
3. **microdata / OpenGraph** (`meta[itemprop=price]`, `product:price:amount`).

Selektory CSS w modułach sklepów **nie zostały zweryfikowane na żywym HTML** —
środowisko, w którym powstał ten kod, nie miało dostępu sieciowego do
mediaexpert.pl, x-kom.pl, euro.com.pl, morele.net ani ceneo.pl (proxy odrzucało
połączenia). Opierają się na typowej strukturze tych sklepów i pełnią rolę
**fallbacku** — ścieżka JSON-LD jest niezależna od nich i przetestowana.

Po pierwszym uruchomieniu na Macu **sprawdź każdy sklep**:

```bash
source venv/bin/activate
python tools/inspect_page.py "https://www.x-kom.pl/p/…"
python tools/inspect_page.py "https://www.mediaexpert.pl/…" --zapisz me.html
python tools/inspect_page.py --plik me.html --sklep mediaexpert
```

Narzędzie wypisze: cenę znalezioną w JSON-LD, wynik każdego selektora sklepu,
listę kandydatów (elementy z `price`/`cena` w `class`/`id`) i atrybuty `data-*`
z ceną. Działający selektor wklej do `config.json`:

```json
"selektory": {
  "mediaexpert": ["div.main-price", "[data-price]@data-price"]
}
```

Składnia `selektor@atrybut` czyta atrybut zamiast tekstu elementu. Nadpisania z
konfiguracji są sprawdzane **przed** selektorami wbudowanymi, więc nie trzeba
edytować kodu. Ten sam mechanizm ratuje sytuację, gdy sklep przebuduje stronę.

Szybki test bez czekania na przebieg:

```bash
curl -X POST http://localhost:8342/api/check | python3 -m json.tool
# w polu "bledy" zobaczysz sklepy, które nie oddały ceny
```

## 12. Wykrywanie okazji

Alert powstaje, gdy spełniony jest **dowolny** z warunków (sprawdzane są
wszystkie, powód zawiera każdy, który zadziałał):

| # | Reguła | Warunek |
|---|--------|---------|
| 1 | `prog_ceny` | cena ≤ próg cenowy produktu |
| 2 | `spadek_mediana` | cena niższa o ≥ `prog_spadku_procent` % od **mediany z 14 dni** własnej historii tego produktu w tym sklepie (min. `min_pomiarow_mediany` = 5 pomiarów) |
| 3 | `ceneo` | cena ≤ `prog_ceneo_procent` % (85%) najniższej ceny z listingu Ceneo — tylko gdy podano `url_ceneo` |

Powód jest zapisywany w bazie i pokazywany w UI oraz w powiadomieniu, np.:
*„spadek o 23,4% względem mediany 14 dni (2 599,00 zł)”*.

**Deduplikacja**: identyczny alert (produkt + sklep + cena) nie powtórzy się
częściej niż raz na 6 godzin (`dedup_godzin`).

Cena z Ceneo jest zapisywana w historii jako pseudo-sklep `ceneo`, dzięki czemu
widać ją na wykresie obok cen sklepów.

## 13. REST API

| Metoda | Ścieżka | Opis |
|--------|---------|------|
| GET | `/api/products` | produkty z aktualnymi cenami, wyróżnieniem najniższej i trendem 7 dni |
| POST | `/api/products` | dodanie produktu (zapis do `config.json`) |
| PUT | `/api/products/{nazwa}` | edycja (zmiana nazwy przenosi historię) |
| DELETE | `/api/products/{nazwa}?usun_historie=true` | usunięcie produktu |
| GET | `/api/history/{nazwa}?dni=30&sklep=x-kom` | historia cen (serie per sklep) |
| GET | `/api/alerts?limit=50&produkt=…` | ostatnie alerty z powodami i linkami |
| GET | `/api/shops` | lista obsługiwanych sklepów (dla formularza) |
| GET | `/api/status` | interwał, następny przebieg, podsumowanie ostatniego, statystyki |
| POST | `/api/check` | wymuszenie przebiegu teraz (409, jeśli już trwa) |
| GET | `/api/push/key` | publiczny klucz VAPID |
| POST | `/api/push/subscribe` | zapis subskrypcji push |
| POST | `/api/push/unsubscribe` | usunięcie subskrypcji |
| POST | `/api/notify/test` | test wszystkich trzech kanałów powiadomień |

Dokumentacja interaktywna (Swagger): <http://localhost:8342/docs>.

Przykłady:

```bash
curl http://localhost:8342/api/products | python3 -m json.tool
curl -X POST http://localhost:8342/api/products -H 'Content-Type: application/json' -d '{
  "nazwa": "Kindle Paperwhite 11",
  "prog_ceny": 599,
  "urls": {"morele": "https://www.morele.net/…", "x-kom": "https://www.x-kom.pl/p/…"}
}'
```

## 14. Baza danych

SQLite (`ceny.db`, tryb WAL), trzy tabele:

* `price_history(product, shop, price, timestamp)` — każdy udany pomiar
* `alerts(product, shop, price, reason, timestamp, url, previous_price)` — wykryte okazje
* `push_subscriptions(endpoint, keys, created_at)` — subskrypcje Web Push

Czasy zapisywane są w UTC (ISO 8601); frontend przelicza je na czas lokalny.
Kopia zapasowa: wystarczy skopiować `ceny.db` (najlepiej przy zatrzymanym serwerze).

## 15. Testy

```bash
source venv/bin/activate
python tests/test_lowca.py          # bez pytest
python -m pytest tests/ -q          # jeśli masz pytest
```

Testy nie ruszają sieci ani prawdziwego `config.json` / `ceny.db` (używają
katalogu tymczasowego) i sprawdzają: parsowanie cen w polskich formatach,
odczyt JSON-LD, fallbacki CSS, wybór najniższej oferty z Ceneo, trzy reguły
detekcji, deduplikację alertów, trend 7 dni oraz wszystkie endpointy REST.

## 16. Rozwiązywanie problemów

| Objaw | Co zrobić |
|-------|-----------|
| „nie znaleziono ceny na stronie” w `/api/check` | uruchom `python tools/inspect_page.py <URL>` i dopisz działający selektor do `selektory` w `config.json` (punkt 11) |
| HTTP 403 od sklepu | sklep zablokował ruch automatyczny — zwiększ `opoznienie_min_s`/`opoznienie_max_s`, wydłuż `interwal_minut`; nie omijaj zabezpieczeń |
| Brak przycisku „Dodaj do ekranu początkowego” | używasz innej przeglądarki niż Safari |
| „Ta przeglądarka nie obsługuje Web Push” na iPhonie | aplikacja otwarta w karcie Safari zamiast z ekranu początkowego, iOS < 16.4 albo adres bez HTTPS (punkt 5.5) |
| Brak kluczy VAPID | `python tools/generate_vapid.py` i restart serwera |
| `pywebpush` nie instaluje się | patrz obejście w punkcie 2 (`setuptools<81`) |
| Powiadomienia macOS się nie pokazują | serwer musi działać jako LaunchAgent w sesji użytkownika; sprawdź zgody w *Ustawienia systemowe → Powiadomienia* |
| Brak połączenia z iPhone'a | Tailscale włączony po obu stronach? `tailscale status` na Macu, zapora macOS przepuszcza port 8342? |
| Serwer nie wstaje po restarcie | `launchctl list \| grep pl.lowcacen`, logi w `logs/lowca-cen.err.log` |
| Aplikacja pokazuje stare pliki po aktualizacji | PWA cache'uje statyki — podnieś `CACHE` w `static/service-worker.js` (np. `lowca-cen-v2`) i odśwież |

**Etyka scrapowania**: aplikacja pobiera pojedyncze strony produktów co 15 minut
z losowym opóźnieniem 2–5 s między requestami — to obciążenie porównywalne z
przeglądaniem sklepu przez człowieka. Nie skracaj opóźnień i nie skanuj całych
kategorii. Dane służą wyłącznie do prywatnego użytku.

## 17. Struktura projektu

```
~/lowca-cen/
├── app/
│   ├── main.py             # FastAPI: REST API, hosting PWA, endpointy push
│   ├── config.py           # odczyt/zapis config.json (atomowy, z lockiem)
│   ├── db.py               # SQLite: historia, alerty, subskrypcje
│   ├── detector.py         # trzy reguły wykrywania okazji
│   ├── notify.py           # Web Push + macOS + ntfy
│   ├── scheduler.py        # APScheduler + przebieg scrapowania
│   └── scrapers/
│       ├── base.py         # wspólny interfejs, JSON-LD, parsowanie cen, throttling
│       ├── mediaexpert.py  # Media Expert
│       ├── xkom.py         # x-kom
│       ├── euro.py         # RTV Euro AGD
│       ├── morele.py       # Morele
│       ├── ceneo.py        # Ceneo (najniższa oferta z listingu)
│       └── __init__.py     # rejestr sklepów
├── static/                 # PWA: index.html, app.js, style.css,
│                           # manifest.json, service-worker.js, icons/
├── tools/
│   ├── generate_vapid.py   # klucze VAPID
│   ├── generate_icons.py   # ikony PWA (Pillow)
│   └── inspect_page.py     # dobór/weryfikacja selektorów ceny
├── launchd/
│   ├── pl.lowcacen.plist   # autostart macOS
│   └── install.sh          # instalator plista
├── tests/test_lowca.py
├── config.json             # konfiguracja + produkty
├── ceny.db                 # SQLite (tworzona automatycznie)
├── requirements.txt
├── run.sh
└── README.md
```
