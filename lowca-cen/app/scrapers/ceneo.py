"""Ceneo (ceneo.pl) - external market reference, not a shop we buy from.

Unlike the shop scrapers this one does not read "the" price of a page: a Ceneo
product page is a *list of offers*, so we collect every plausible price on the
page and return the lowest one.  A schema.org AggregateOffer with ``lowPrice``
is preferred when present.

Selectors can be re-checked / overridden at any time, see
``tools/inspect_page.py`` and the ``selektory`` key in config.json.
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal

from bs4 import BeautifulSoup

from .base import (
    BaseScraper,
    Selector,
    _iter_jsonld_objects,
    _types_of,
    parse_price,
)

log = logging.getLogger("lowca.scraper.ceneo")


class CeneoScraper(BaseScraper):
    key = "ceneo"
    name = "Ceneo"
    hosts = ("ceneo.pl", "www.ceneo.pl")
    selectors = (
        Selector(".product-offer__product__price .price"),
        Selector(".product-offer__product__price .value"),
        Selector(".product-offer .price"),
        Selector("[data-price]", "data-price"),
        Selector(".price-format .value"),
        Selector("span.price"),
    )

    def extract_price(self, html: str, url: str = "") -> Decimal | None:
        """Return the lowest offer price advertised on the listing."""
        soup = BeautifulSoup(html, "lxml")

        low = self._lowest_from_jsonld(soup)
        if low is not None:
            return low

        candidates: list[Decimal] = []
        for spec in [*self.extra_selectors, *self.selectors]:
            sel = Selector.parse(spec)
            try:
                elements = soup.select(sel.css)
            except Exception:
                log.warning("Invalid CSS selector in configuration: %s", sel.css)
                continue
            for element in elements:
                value = element.get(sel.attr) if sel.attr else element.get_text(" ", strip=True)
                price = parse_price(value)
                if price is not None:
                    candidates.append(price)
            if candidates:
                # First selector that produced results wins - mixing selectors
                # would risk comparing prices with delivery-cost badges.
                break

        if not candidates:
            candidates = self._prices_from_data_attributes(html)
        return min(candidates) if candidates else None

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _lowest_from_jsonld(soup: BeautifulSoup) -> Decimal | None:
        candidates: list[Decimal] = []
        for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
            payload = (script.string or script.get_text() or "").strip()
            if not payload:
                continue
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue
            for obj in _iter_jsonld_objects(data):
                if not _types_of(obj) & {"offer", "aggregateoffer"}:
                    continue
                for field in ("lowPrice", "lowprice", "price"):
                    price = parse_price(obj.get(field))
                    if price is not None:
                        candidates.append(price)
        return min(candidates) if candidates else None

    @staticmethod
    def _prices_from_data_attributes(html: str) -> list[Decimal]:
        """Very last resort: Ceneo ships offer prices in data-* attributes."""
        found: list[Decimal] = []
        for raw in re.findall(r'data-(?:price|productmin[a-z]*)="([^"]+)"', html, flags=re.I):
            price = parse_price(raw)
            if price is not None:
                found.append(price)
        return found
