"""x-kom (x-kom.pl).

x-kom is a React shop with hashed CSS class names, so the fallbacks rely on
stable ``data-name`` / microdata attributes instead of class names.  The
JSON-LD Product block is normally present and is used first.

Selectors can be re-checked / overridden at any time, see
``tools/inspect_page.py`` and the ``selektory`` key in config.json.
"""

from __future__ import annotations

from .base import BaseScraper, Selector


class XKomScraper(BaseScraper):
    key = "x-kom"
    name = "x-kom"
    hosts = ("x-kom.pl", "www.x-kom.pl")
    selectors = (
        Selector('[data-name="productPrice"]'),
        Selector('[data-price]', "data-price"),
        Selector('meta[itemprop="price"]', "content"),
        Selector('[itemprop="offers"] [itemprop="price"]', "content"),
        Selector(".product-price"),
    )
