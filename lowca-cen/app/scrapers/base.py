"""Common scraping infrastructure shared by all shop modules.

Contract for a shop module: subclass :class:`BaseScraper`, set ``key``,
``name``, ``hosts`` and ``selectors``, then register the class in
``app/scrapers/__init__.py``.  The only method callers use is
``fetch_price(url) -> Decimal | None``.

Extraction order (identical for every shop):

1. JSON-LD (``<script type="application/ld+json">``, schema.org Product/Offer)
2. shop specific CSS selectors (declared in the shop module, overridable in
   config.json under ``selektory``)
3. generic microdata / OpenGraph meta tags (last resort)

Politeness: a real browser User-Agent, a random 2-5 s pause between *any* two
outgoing requests (process wide), a 15 s timeout and one retry.
"""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

import requests
from bs4 import BeautifulSoup

log = logging.getLogger("lowca.scraper")

# A handful of real browser User-Agents; one is picked per process run.
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36",
]

DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "DNT": "1",
}

# Anything outside this range is treated as a mis-parse (e.g. an instalment
# price, a rating or a random number scraped from the wrong element).
MIN_PLAUSIBLE_PRICE = Decimal("1")
MAX_PLAUSIBLE_PRICE = Decimal("500000")

_NUMBER_RE = re.compile(r"\d{1,3}(?:[   .]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?")


class ScrapeError(RuntimeError):
    """Network / HTTP level failure - never fatal for the whole run."""


@dataclass(frozen=True)
class Selector:
    """A CSS selector plus an optional attribute to read instead of the text."""

    css: str
    attr: str | None = None

    @classmethod
    def parse(cls, spec: "str | Selector") -> "Selector":
        """Accept both ``Selector`` objects and the ``"css@attribute"`` syntax."""
        if isinstance(spec, Selector):
            return spec
        css, sep, attr = str(spec).rpartition("@")
        # "@" inside a selector like [data-x@y] is not supported on purpose.
        return cls(css.strip(), attr.strip()) if sep and css.strip() else cls(str(spec).strip(), None)


# --------------------------------------------------------------------------
# Price text parsing
# --------------------------------------------------------------------------
def parse_price(text: Any) -> Decimal | None:
    """Parse a Polish (or plain) price string into a Decimal.

    Handles ``1 299,00 zł``, ``1.299,00``, ``1299.00``, ``4 099`` + ``,00``
    split across sibling spans (already concatenated by the caller), narrow /
    non-breaking spaces and stray currency symbols.
    """
    if text is None:
        return None
    if isinstance(text, (int, float, Decimal)):
        try:
            value = Decimal(str(text))
        except InvalidOperation:
            return None
        return _validate(value)

    raw = str(text)
    raw = raw.replace("&nbsp;", " ").replace(" ", " ").replace(" ", " ").replace(" ", " ")
    # Drop currency words so "zł" cannot be mistaken for digits by later steps.
    raw = re.sub(r"(?i)\b(z[łl]|pln|brutto|netto)\b", " ", raw)
    match = _NUMBER_RE.search(raw)
    if not match:
        return None

    token = match.group(0).strip()
    token = re.sub(r"[   ]", "", token)  # thousands separated by spaces

    if "," in token and "." in token:
        # The right-most separator is the decimal one.
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        head, _, tail = token.rpartition(",")
        token = f"{head}.{tail}" if len(tail) in (1, 2) else token.replace(",", "")
    elif "." in token:
        head, _, tail = token.rpartition(".")
        # "1.299" is a Polish thousands separator, "1299.00" is a decimal point.
        token = token.replace(".", "") if len(tail) == 3 else f"{head}.{tail}"

    try:
        return _validate(Decimal(token))
    except InvalidOperation:
        return None


def _validate(value: Decimal) -> Decimal | None:
    if not (MIN_PLAUSIBLE_PRICE <= value <= MAX_PLAUSIBLE_PRICE):
        return None
    return value.quantize(Decimal("0.01"))


# --------------------------------------------------------------------------
# JSON-LD
# --------------------------------------------------------------------------
def _iter_jsonld_objects(node: Any) -> Iterable[dict]:
    """Walk a decoded JSON-LD document yielding every dict (incl. @graph)."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _iter_jsonld_objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_jsonld_objects(item)


def _types_of(obj: dict) -> set[str]:
    raw = obj.get("@type") or obj.get("type") or []
    values = raw if isinstance(raw, list) else [raw]
    return {str(v).split("/")[-1].lower() for v in values}


def price_from_jsonld(soup: BeautifulSoup) -> Decimal | None:
    """Lowest offer price found in any schema.org Product/Offer block."""
    candidates: list[Decimal] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        payload = (script.string or script.get_text() or "").strip()
        if not payload:
            continue
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            # Some shops emit several concatenated JSON documents or trailing
            # commas; try to salvage the first valid object.
            try:
                data = json.JSONDecoder().raw_decode(payload)[0]
            except (json.JSONDecodeError, ValueError):
                continue

        for obj in _iter_jsonld_objects(data):
            types = _types_of(obj)
            if not types & {"offer", "aggregateoffer", "product", "unitpricespecification",
                            "pricespecification"}:
                continue
            for field in ("price", "lowPrice", "lowprice"):
                value = obj.get(field)
                if isinstance(value, dict):  # e.g. priceSpecification object
                    value = value.get("price")
                parsed = parse_price(value)
                if parsed is not None:
                    candidates.append(parsed)
    return min(candidates) if candidates else None


# --------------------------------------------------------------------------
# CSS / microdata
# --------------------------------------------------------------------------
GENERIC_SELECTORS: tuple[Selector, ...] = (
    Selector('meta[itemprop="price"]', "content"),
    Selector('[itemprop="price"]', "content"),
    Selector('[itemprop="price"]'),
    Selector('meta[property="product:price:amount"]', "content"),
    Selector('meta[property="og:price:amount"]', "content"),
)


def price_from_selectors(soup: BeautifulSoup, selectors: Iterable[str | Selector]) -> Decimal | None:
    for spec in selectors:
        sel = Selector.parse(spec)
        try:
            elements = soup.select(sel.css)
        except Exception:  # invalid selector coming from config.json
            log.warning("Invalid CSS selector in configuration: %s", sel.css)
            continue
        for element in elements:
            value = element.get(sel.attr) if sel.attr else element.get_text(" ", strip=True)
            price = parse_price(value)
            if price is not None:
                log.debug("Price %s matched by selector %s", price, sel.css)
                return price
    return None


# --------------------------------------------------------------------------
# Throttling
# --------------------------------------------------------------------------
class _Throttle:
    """Process-wide gate that keeps 2-5 s between any two outgoing requests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self, min_s: float, max_s: float) -> None:
        with self._lock:
            gap = random.uniform(min_s, max_s)
            elapsed = time.monotonic() - self._last
            if self._last and elapsed < gap:
                time.sleep(gap - elapsed)
            self._last = time.monotonic()


_throttle = _Throttle()


# --------------------------------------------------------------------------
# Base scraper
# --------------------------------------------------------------------------
class BaseScraper:
    """Common interface of every shop scraper."""

    key: str = "base"
    name: str = "Base"
    hosts: tuple[str, ...] = ()
    #: Shop specific fallback selectors, tried in order after JSON-LD.
    selectors: tuple[Selector, ...] = ()

    def __init__(
        self,
        timeout: int = 15,
        retry: int = 1,
        delay_range: tuple[float, float] = (2.0, 5.0),
        extra_selectors: Iterable[str | Selector] = (),
    ) -> None:
        self.timeout = timeout
        self.retry = max(0, int(retry))
        self.delay_range = delay_range
        self.extra_selectors = [Selector.parse(s) for s in extra_selectors]
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.session.headers["User-Agent"] = random.choice(USER_AGENTS)

    # -- public API --------------------------------------------------------
    def fetch_price(self, url: str) -> Decimal | None:
        """Download the product page and return its price, or None."""
        html = self.get(url)
        price = self.extract_price(html, url)
        if price is None:
            log.warning("[%s] no price found on %s", self.key, url)
        return price

    def extract_price(self, html: str, url: str = "") -> Decimal | None:
        soup = BeautifulSoup(html, "lxml")
        price = price_from_jsonld(soup)
        if price is not None:
            return price
        price = price_from_selectors(soup, [*self.extra_selectors, *self.selectors])
        if price is not None:
            return price
        return price_from_selectors(soup, GENERIC_SELECTORS)

    # -- HTTP --------------------------------------------------------------
    def get(self, url: str) -> str:
        """GET with polite delay, 15 s timeout and one retry."""
        last_error: Exception | None = None
        for attempt in range(self.retry + 1):
            _throttle.wait(*self.delay_range)
            try:
                response = self.session.get(
                    url,
                    timeout=self.timeout,
                    allow_redirects=True,
                    headers={"Referer": self.referer(url)},
                )
                if response.status_code >= 400:
                    raise ScrapeError(f"HTTP {response.status_code} for {url}")
                response.encoding = response.encoding or "utf-8"
                return response.text
            except (requests.RequestException, ScrapeError) as exc:
                last_error = exc
                log.warning("[%s] attempt %s/%s failed: %s", self.key, attempt + 1, self.retry + 1, exc)
        raise ScrapeError(str(last_error))

    def referer(self, url: str) -> str:
        host = url.split("/")[2] if "://" in url else ""
        return f"https://{host}/" if host else "https://www.google.com/"
