"""Smoke tests: price parsing, JSON-LD extraction, deal rules, REST API.

Run:  python -m pytest tests/ -q      (or: python tests/test_lowca.py)
No network access is needed - every scraper is fed local HTML fixtures.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Isolate the test run from the real config.json / ceny.db.
_TMP = Path(tempfile.mkdtemp(prefix="lowca-tests-"))
os.environ["LOWCA_CONFIG"] = str(_TMP / "config.json")
os.environ["LOWCA_DB"] = str(_TMP / "ceny.db")
(_TMP / "config.json").write_text(json.dumps({
    "interwal_minut": 15,
    "prog_spadku_procent": 20,
    "prog_ceneo_procent": 85,
    "products": [{
        "nazwa": "Testowy produkt",
        "prog_ceny": 100.0,
        "urls": {"x-kom": "https://www.x-kom.pl/p/1-test.html"},
    }],
}), encoding="utf-8")

from app import config as config_module  # noqa: E402
from app import db, detector, scrapers  # noqa: E402
from app.scrapers.base import parse_price  # noqa: E402
from app.scrapers.ceneo import CeneoScraper  # noqa: E402


# --------------------------------------------------------------- fixtures
JSONLD_PAGE = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Apple iPhone 15 128GB",
 "offers":{"@type":"Offer","price":"3299.00","priceCurrency":"PLN","availability":"InStock"}}
</script>
</head><body><div class="main-price">3 299,00 zł</div></body></html>
"""

GRAPH_PAGE = """
<html><head>
<script type="application/ld+json">
{"@graph":[{"@type":"WebPage"},{"@type":"Product","offers":[
  {"@type":"Offer","price":2599.99,"priceCurrency":"PLN"}]}]}
</script></head><body></body></html>
"""

SELECTOR_PAGE = """
<html><body>
  <div id="product_price_brutto" data-default="1899.00"><span>1 899,00 zł</span></div>
</body></html>
"""

SPLIT_PRICE_PAGE = """
<html><body>
  <div class="main-price is-big price"><span class="whole">4 099</span><span class="cents">,00</span>
  <span class="currency">zł</span></div>
</body></html>
"""

MICRODATA_PAGE = """
<html><body><div itemprop="offers"><meta itemprop="price" content="749.50"></div></body></html>
"""

CENEO_PAGE = """
<html><body>
  <div class="product-offer"><span class="price">1 349,00 zł</span></div>
  <div class="product-offer"><span class="price">1 279,99 zł</span></div>
  <div class="product-offer"><span class="price">1 499,00 zł</span></div>
</body></html>
"""


# ----------------------------------------------------------------- tests
def test_parse_price_variants():
    cases = {
        "3 299,00 zł": Decimal("3299.00"),
        "3 299,00 zł": Decimal("3299.00"),
        "1.299,99": Decimal("1299.99"),
        "1299.00": Decimal("1299.00"),
        "1.299": Decimal("1299.00"),
        "4 099": Decimal("4099.00"),
        "749,5": Decimal("749.50"),
        "cena: 89,99 zł brutto": Decimal("89.99"),
        3299.0: Decimal("3299.00"),
        "": None,
        "brak w magazynie": None,
        "0,50": None,          # below the plausible range
        "9999999,00": None,    # above the plausible range
    }
    for raw, expected in cases.items():
        assert parse_price(raw) == expected, f"{raw!r} -> {parse_price(raw)!r} (oczekiwano {expected!r})"


def test_jsonld_extraction():
    scraper = scrapers.build("x-kom", delay_range=(0, 0))
    assert scraper.extract_price(JSONLD_PAGE) == Decimal("3299.00")
    assert scraper.extract_price(GRAPH_PAGE) == Decimal("2599.99")


def test_css_fallbacks():
    morele = scrapers.build("morele", delay_range=(0, 0))
    assert morele.extract_price(SELECTOR_PAGE) == Decimal("1899.00")

    mediaexpert = scrapers.build("mediaexpert", delay_range=(0, 0))
    assert mediaexpert.extract_price(SPLIT_PRICE_PAGE) == Decimal("4099.00")

    euro = scrapers.build("euro", delay_range=(0, 0))
    assert euro.extract_price(MICRODATA_PAGE) == Decimal("749.50")


def test_config_selector_override():
    scraper = scrapers.build("euro", delay_range=(0, 0), extra_selectors=["#product_price_brutto@data-default"])
    assert scraper.extract_price(SELECTOR_PAGE) == Decimal("1899.00")


def test_ceneo_takes_lowest_offer():
    ceneo = CeneoScraper(delay_range=(0, 0))
    assert ceneo.extract_price(CENEO_PAGE) == Decimal("1279.99")


def test_url_to_shop_resolution():
    assert scrapers.class_for_url("https://www.x-kom.pl/p/1-a.html").key == "x-kom"
    assert scrapers.class_for_url("https://www.morele.net/x-1/").key == "morele"
    assert scrapers.class_for_url("https://www.mediaexpert.pl/a/b").key == "mediaexpert"
    assert scrapers.class_for_url("https://www.euro.com.pl/a.bhtml").key == "euro"
    assert scrapers.class_for_url("https://allegro.pl/oferta/1") is None


def test_detector_rules():
    cfg = config_module.load()

    # Rule 1 - price threshold.
    deal = detector.evaluate(
        product="P", shop="x-kom", price=Decimal("99.00"), threshold=100.0,
        history_prices=[], ceneo_price=None, settings=cfg,
    )
    assert deal and "prog_ceny" in deal.rule

    # Rule 2 - 20% below the 14-day median (5+ samples required).
    history = [200.0, 210.0, 205.0, 195.0, 200.0]
    deal = detector.evaluate(
        product="P", shop="x-kom", price=Decimal("150.00"), threshold=None,
        history_prices=history, ceneo_price=None, settings=cfg,
    )
    assert deal and "spadek_mediana" in deal.rule
    # Not enough samples -> no alert.
    assert detector.evaluate(
        product="P", shop="x-kom", price=Decimal("150.00"), threshold=None,
        history_prices=history[:4], ceneo_price=None, settings=cfg,
    ) is None
    # Only a 10% drop -> no alert.
    assert detector.evaluate(
        product="P", shop="x-kom", price=Decimal("180.00"), threshold=None,
        history_prices=history, ceneo_price=None, settings=cfg,
    ) is None

    # Rule 3 - at or below 85% of the lowest Ceneo offer.
    deal = detector.evaluate(
        product="P", shop="x-kom", price=Decimal("840.00"), threshold=None,
        history_prices=[], ceneo_price=1000.0, settings=cfg,
    )
    assert deal and "ceneo" in deal.rule
    assert detector.evaluate(
        product="P", shop="x-kom", price=Decimal("900.00"), threshold=None,
        history_prices=[], ceneo_price=1000.0, settings=cfg,
    ) is None

    # Nothing matches.
    assert detector.evaluate(
        product="P", shop="x-kom", price=Decimal("500.00"), threshold=100.0,
        history_prices=[], ceneo_price=None, settings=cfg,
    ) is None


def test_alert_deduplication():
    db.init_db()
    db.record_alert("Dedup", "x-kom", 99.0, "test")
    assert db.recent_duplicate_alert("Dedup", "x-kom", 99.0, hours=6) is True
    assert db.recent_duplicate_alert("Dedup", "x-kom", 98.0, hours=6) is False
    assert db.recent_duplicate_alert("Dedup", "morele", 99.0, hours=6) is False


def test_history_and_trend():
    from datetime import timedelta

    db.init_db()
    now = db.utc_now()
    db.record_price("Trend", "x-kom", 1000.0, now - timedelta(days=10))
    db.record_price("Trend", "x-kom", 900.0, now - timedelta(days=1))
    assert db.price_at_or_before("Trend", "x-kom", now - timedelta(days=7)) == 1000.0
    assert db.latest_prices("Trend")["x-kom"]["price"] == 900.0
    assert len(db.history("Trend", days=30)) == 2


def test_api_endpoints():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        assert client.get("/api/shops").json()[0]["klucz"] == "mediaexpert"

        products = client.get("/api/products").json()
        assert products[0]["nazwa"] == "Testowy produkt"

        created = client.post("/api/products", json={
            "nazwa": "Nowy", "urls": {"morele": "https://www.morele.net/x-1/"}, "prog_ceny": 50,
        })
        assert created.status_code == 201, created.text
        assert client.post("/api/products", json={
            "nazwa": "Nowy", "urls": {"morele": "https://www.morele.net/x-1/"},
        }).status_code == 409

        # Unknown shop and malformed URL are rejected.
        assert client.post("/api/products", json={
            "nazwa": "Zly", "urls": {"allegro": "https://allegro.pl/x"},
        }).status_code == 422

        renamed = client.put("/api/products/Nowy", json={
            "nazwa": "Nowy2", "urls": {"morele": "https://www.morele.net/x-1/"}, "prog_ceny": 60,
        })
        assert renamed.status_code == 200, renamed.text
        assert any(p["nazwa"] == "Nowy2" for p in client.get("/api/products").json())

        assert client.delete("/api/products/Nowy2?usun_historie=true").status_code == 200
        assert not any(p["nazwa"] == "Nowy2" for p in client.get("/api/products").json())

        assert client.get("/api/history/Testowy%20produkt").status_code == 200
        assert client.get("/api/alerts").status_code == 200
        assert client.get("/api/status").json()["interwal_minut"] == 15

        subscribed = client.post("/api/push/subscribe", json={
            "endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"},
        })
        assert subscribed.status_code == 200
        assert db.subscriptions()[0]["endpoint"] == "https://push.example/abc"

        # PWA assets are served from the root scope.
        assert client.get("/").status_code == 200
        assert client.get("/manifest.json").json()["name"] == "Łowca Cen"
        assert "push" in client.get("/service-worker.js").text
        assert client.get("/apple-touch-icon.png").status_code == 200


def main() -> int:
    tests = [value for name, value in sorted(globals().items())
             if name.startswith("test_") and callable(value)]
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  OK   {test.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  FAIL {test.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} testów przeszło")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
