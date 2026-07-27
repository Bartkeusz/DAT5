"""Media Expert (mediaexpert.pl).

Media Expert renders a schema.org Product block with an Offer, so JSON-LD is
the primary source.  The CSS fallbacks below target the price widget, which
splits the amount into a "whole" and a "cents" span - selecting the wrapper and
taking its full text gives "4 099,00" which parse_price() understands.

Selectors can be re-checked / overridden at any time, see
``tools/inspect_page.py`` and the ``selektory`` key in config.json.
"""

from __future__ import annotations

from .base import BaseScraper, Selector


class MediaExpertScraper(BaseScraper):
    key = "mediaexpert"
    name = "Media Expert"
    hosts = ("mediaexpert.pl", "www.mediaexpert.pl")
    selectors = (
        Selector("[data-price]", "data-price"),
        Selector(".main-price"),
        Selector(".is-big.price"),
        Selector(".price-box .price"),
        Selector(".offer-price__number"),
        Selector(".product-price"),
    )
