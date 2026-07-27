#!/usr/bin/env python3
"""Inspect a real product page and report which selectors find the price.

Use it whenever a shop redesigns its pages (or when adding a new shop):

    python tools/inspect_page.py https://www.x-kom.pl/p/...html
    python tools/inspect_page.py --plik zapisana-strona.html --sklep x-kom

It prints:
  * the price found in JSON-LD (schema.org Product/Offer),
  * the result of every configured shop selector,
  * a list of *candidate* elements whose class/id contains "price"/"cena",
    with a ready-to-paste CSS selector for each.

Whatever you pick can be pasted into config.json:

    "selektory": { "x-kom": ["[data-name=\\"productPrice\\"]", "meta[itemprop=price]@content"] }
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bs4 import BeautifulSoup  # noqa: E402

from app import scrapers  # noqa: E402
from app.scrapers.base import Selector, parse_price, price_from_jsonld  # noqa: E402

PRICE_HINT = re.compile(r"price|cena|kwota|amount", re.I)


def css_path(element) -> str:
    if element.get("id"):
        return f"#{element['id']}"
    classes = [c for c in (element.get("class") or []) if c]
    if classes:
        return element.name + "".join(f".{c}" for c in classes[:3])
    return element.name


def main() -> int:
    parser = argparse.ArgumentParser(description="Podgląd selektorów ceny na stronie produktu")
    parser.add_argument("url", nargs="?", help="URL strony produktu")
    parser.add_argument("--plik", help="lokalny plik HTML zamiast pobierania")
    parser.add_argument("--sklep", help="klucz sklepu (np. x-kom) - domyślnie wykrywany z URL")
    parser.add_argument("--zapisz", help="zapisz pobrany HTML do pliku")
    args = parser.parse_args()

    if args.plik:
        html = Path(args.plik).read_text(encoding="utf-8", errors="replace")
        key = args.sklep or "x-kom"
    else:
        if not args.url:
            parser.error("podaj URL albo --plik")
        cls = scrapers.get_scraper_class(args.sklep) if args.sklep else scrapers.class_for_url(args.url)
        if cls is None:
            parser.error("nie rozpoznano sklepu - podaj --sklep")
        key = cls.key
        scraper = scrapers.build(key, delay_range=(0.0, 0.1))
        print(f"Pobieram {args.url} …")
        html = scraper.get(args.url)
        if args.zapisz:
            Path(args.zapisz).write_text(html, encoding="utf-8")
            print(f"HTML zapisany do {args.zapisz}")

    soup = BeautifulSoup(html, "lxml")
    print(f"\nSklep: {key}, rozmiar HTML: {len(html)} znaków")

    print("\n== JSON-LD ==")
    print("cena:", price_from_jsonld(soup) or "nie znaleziono")

    print("\n== Selektory zdefiniowane w module sklepu ==")
    cls = scrapers.get_scraper_class(key)
    for spec in (cls.selectors if cls else ()):
        sel = Selector.parse(spec)
        matches = soup.select(sel.css)
        value = None
        if matches:
            raw = matches[0].get(sel.attr) if sel.attr else matches[0].get_text(" ", strip=True)
            value = parse_price(raw)
        label = f"{sel.css}" + (f"@{sel.attr}" if sel.attr else "")
        print(f"  {label:55s} trafień={len(matches):3d} cena={value}")

    print("\n== Kandydaci (elementy z 'price'/'cena' w class/id) ==")
    seen: set[str] = set()
    for element in soup.find_all(True, limit=4000):
        blob = " ".join([*(element.get("class") or []), element.get("id") or ""])
        if not PRICE_HINT.search(blob):
            continue
        text = element.get_text(" ", strip=True)[:60]
        price = parse_price(text)
        if price is None:
            continue
        selector = css_path(element)
        if selector in seen:
            continue
        seen.add(selector)
        print(f"  {selector:55s} -> {price}   « {text} »")
        if len(seen) >= 25:
            break

    print("\n== Atrybuty data-* z ceną ==")
    for attr, value in sorted({
        (attr, value)
        for element in soup.find_all(True, limit=4000)
        for attr, value in element.attrs.items()
        if attr.startswith("data-") and PRICE_HINT.search(attr) and isinstance(value, str)
    })[:20]:
        print(f"  [{attr}]@{attr} -> {parse_price(value)}   « {value[:40]} »")

    return 0


if __name__ == "__main__":
    sys.exit(main())
