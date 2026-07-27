"""RTV Euro AGD (euro.com.pl).

Euro exposes a schema.org Product block; the CSS fallbacks target the price
template used on the product card ("price-template" widget) and the microdata
attributes around it.

Selectors can be re-checked / overridden at any time, see
``tools/inspect_page.py`` and the ``selektory`` key in config.json.
"""

from __future__ import annotations

from .base import BaseScraper, Selector


class EuroScraper(BaseScraper):
    key = "euro"
    name = "RTV Euro AGD"
    hosts = ("euro.com.pl", "www.euro.com.pl")
    selectors = (
        Selector(".price-template__large--total"),
        Selector(".price-template__large--current"),
        Selector(".selenium-price-normal"),
        Selector("[data-price]", "data-price"),
        Selector(".product-price__price"),
        Selector(".price-normal"),
    )
