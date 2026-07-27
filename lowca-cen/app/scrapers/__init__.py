"""Scraper registry - one module per shop, add a line here to support a new one.

A shop module only has to expose a :class:`~app.scrapers.base.BaseScraper`
subclass with a unique ``key``.  The key is what config.json uses inside
``urls``.
"""

from __future__ import annotations

from typing import Iterable
from urllib.parse import urlparse

from .base import BaseScraper, ScrapeError, Selector, parse_price
from .ceneo import CeneoScraper
from .euro import EuroScraper
from .mediaexpert import MediaExpertScraper
from .morele import MoreleScraper
from .xkom import XKomScraper

# Shops the user can attach product URLs to.
SHOP_CLASSES: tuple[type[BaseScraper], ...] = (
    MediaExpertScraper,
    XKomScraper,
    EuroScraper,
    MoreleScraper,
)

# Ceneo is a price-comparison reference, not a shop - kept out of SHOP_CLASSES
# so it never shows up as a place to buy from.
ALL_CLASSES: tuple[type[BaseScraper], ...] = (*SHOP_CLASSES, CeneoScraper)

REGISTRY: dict[str, type[BaseScraper]] = {cls.key: cls for cls in ALL_CLASSES}


def shop_keys() -> list[str]:
    return [cls.key for cls in SHOP_CLASSES]


def shops_info() -> list[dict[str, object]]:
    """Metadata used by the PWA form (shop picker)."""
    return [{"klucz": cls.key, "nazwa": cls.name, "domeny": list(cls.hosts)} for cls in SHOP_CLASSES]


def get_scraper_class(key: str) -> type[BaseScraper] | None:
    return REGISTRY.get(key.strip().lower())


def class_for_url(url: str) -> type[BaseScraper] | None:
    """Resolve a scraper from the URL host (used to validate user input)."""
    host = (urlparse(url).hostname or "").lower()
    for cls in ALL_CLASSES:
        if any(host == h or host.endswith("." + h.removeprefix("www.")) for h in cls.hosts):
            return cls
    return None


def build(
    key: str,
    timeout: int = 15,
    retry: int = 1,
    delay_range: tuple[float, float] = (2.0, 5.0),
    extra_selectors: Iterable[str | Selector] = (),
) -> BaseScraper | None:
    """Instantiate the scraper for ``key`` with runtime settings from config."""
    cls = get_scraper_class(key)
    if cls is None:
        return None
    return cls(timeout=timeout, retry=retry, delay_range=delay_range, extra_selectors=extra_selectors)


__all__ = [
    "BaseScraper",
    "ScrapeError",
    "Selector",
    "parse_price",
    "REGISTRY",
    "SHOP_CLASSES",
    "ALL_CLASSES",
    "shop_keys",
    "shops_info",
    "get_scraper_class",
    "class_for_url",
    "build",
]
