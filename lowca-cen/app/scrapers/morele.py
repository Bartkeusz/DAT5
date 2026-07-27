"""Morele (morele.net).

Morele keeps the gross price both in a JSON-LD Offer and in the
``#product_price_brutto`` element, whose ``data-default`` attribute holds a
clean decimal value - that is the most reliable fallback.

Selectors can be re-checked / overridden at any time, see
``tools/inspect_page.py`` and the ``selektory`` key in config.json.
"""

from __future__ import annotations

from .base import BaseScraper, Selector


class MoreleScraper(BaseScraper):
    key = "morele"
    name = "Morele"
    hosts = ("morele.net", "www.morele.net")
    selectors = (
        Selector("#product_price_brutto", "data-default"),
        Selector("#product_price_brutto", "content"),
        Selector("#product_price_brutto"),
        Selector(".product-price"),
        Selector(".price-new"),
        Selector('meta[itemprop="price"]', "content"),
    )
