"""FastAPI application: REST API + PWA hosting.

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8342
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import config as config_module
from . import db, notify, scheduler, scrapers
from .config import STATIC_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("lowca.api")

TREND_DAYS = 7


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    scheduler.start(run_now=True)
    log.info("Łowca Cen started - config: %s, db: %s", config_module.CONFIG_PATH, config_module.DB_PATH)
    yield
    scheduler.stop()


app = FastAPI(title="Łowca Cen", version="1.0.0", lifespan=lifespan)


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
class ProductIn(BaseModel):
    nazwa: str = Field(min_length=1, max_length=200)
    urls: dict[str, str] = Field(default_factory=dict)
    prog_ceny: float | None = None
    url_ceneo: str | None = None

    @field_validator("urls")
    @classmethod
    def validate_urls(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for shop, url in value.items():
            url = (url or "").strip()
            if not url:
                continue
            if not url.startswith(("http://", "https://")):
                raise ValueError(f"URL sklepu {shop} musi zaczynać się od http(s)://")
            if scrapers.get_scraper_class(shop) is None:
                raise ValueError(f"Nieznany sklep: {shop}")
            cleaned[shop] = url
        if not cleaned:
            raise ValueError("Podaj co najmniej jeden URL sklepu")
        return cleaned

    @field_validator("url_ceneo")
    @classmethod
    def validate_ceneo(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("url_ceneo musi zaczynać się od http(s)://")
        return value


class PushSubscription(BaseModel):
    endpoint: str
    keys: dict[str, str]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _trend(product: str, shop: str, current: float | None) -> dict[str, Any]:
    """7-day trend for one shop: direction + percentage change."""
    if current is None:
        return {"kierunek": "brak", "procent": None}
    reference = db.price_at_or_before(product, shop, db.utc_now() - timedelta(days=TREND_DAYS))
    if reference is None or reference <= 0:
        return {"kierunek": "brak", "procent": None}
    change = (current - reference) / reference * 100.0
    if abs(change) < 0.5:
        direction = "flat"
    else:
        direction = "down" if change < 0 else "up"
    return {"kierunek": direction, "procent": round(change, 1), "cena_odniesienia": reference}


def _product_view(product) -> dict[str, Any]:
    latest = db.latest_prices(product.nazwa)
    shops: list[dict[str, Any]] = []
    for shop_key, url in product.urls.items():
        entry = latest.get(shop_key)
        price = float(entry["price"]) if entry else None
        shops.append(
            {
                "sklep": shop_key,
                "nazwa_sklepu": notify.shop_label(shop_key),
                "url": url,
                "cena": price,
                "timestamp": entry["timestamp"] if entry else None,
                "trend": _trend(product.nazwa, shop_key, price),
                "najnizsza": False,
            }
        )

    priced = [s for s in shops if s["cena"] is not None]
    lowest = min((s["cena"] for s in priced), default=None)
    for shop in priced:
        shop["najnizsza"] = shop["cena"] == lowest

    ceneo = latest.get("ceneo")
    return {
        "nazwa": product.nazwa,
        "prog_ceny": product.prog_ceny,
        "url_ceneo": product.url_ceneo,
        "sklepy": shops,
        "najnizsza_cena": lowest,
        "ceneo_min": float(ceneo["price"]) if ceneo else None,
        "ceneo_timestamp": ceneo["timestamp"] if ceneo else None,
        "trend": _trend(product.nazwa, min(priced, key=lambda s: s["cena"])["sklep"], lowest) if priced
        else {"kierunek": "brak", "procent": None},
        "ponizej_progu": bool(product.prog_ceny and lowest is not None and lowest <= product.prog_ceny),
    }


def _find_index(raw_products: list[dict], nazwa: str) -> int:
    for index, item in enumerate(raw_products):
        if str(item.get("nazwa", "")).strip().lower() == nazwa.strip().lower():
            return index
    return -1


# --------------------------------------------------------------------------
# API - products
# --------------------------------------------------------------------------
@app.get("/api/products")
async def api_products() -> list[dict[str, Any]]:
    cfg = config_module.load()
    return await run_in_threadpool(lambda: [_product_view(p) for p in cfg.products])


@app.post("/api/products", status_code=201)
async def api_create_product(product: ProductIn) -> dict[str, Any]:
    def _create(raw: dict) -> None:
        products = raw.setdefault("products", [])
        if _find_index(products, product.nazwa) >= 0:
            raise HTTPException(status_code=409, detail="Produkt o tej nazwie już istnieje")
        products.append(product.model_dump())

    config_module.mutate(_create)
    return {"status": "ok", "produkt": product.model_dump()}


@app.put("/api/products/{nazwa}")
async def api_update_product(nazwa: str, product: ProductIn) -> dict[str, Any]:
    renamed = {"from": nazwa, "to": product.nazwa}

    def _update(raw: dict) -> None:
        products = raw.setdefault("products", [])
        index = _find_index(products, nazwa)
        if index < 0:
            raise HTTPException(status_code=404, detail="Nie znaleziono produktu")
        if product.nazwa.strip().lower() != nazwa.strip().lower():
            if _find_index(products, product.nazwa) >= 0:
                raise HTTPException(status_code=409, detail="Produkt o nowej nazwie już istnieje")
        products[index] = product.model_dump()

    config_module.mutate(_update)
    if renamed["from"] != renamed["to"]:
        # Keep the collected history attached to the renamed product.
        await run_in_threadpool(db.rename_product, renamed["from"], renamed["to"])
    return {"status": "ok", "produkt": product.model_dump()}


@app.delete("/api/products/{nazwa}")
async def api_delete_product(nazwa: str, usun_historie: bool = Query(False)) -> dict[str, Any]:
    def _delete(raw: dict) -> None:
        products = raw.setdefault("products", [])
        index = _find_index(products, nazwa)
        if index < 0:
            raise HTTPException(status_code=404, detail="Nie znaleziono produktu")
        products.pop(index)

    config_module.mutate(_delete)
    if usun_historie:
        await run_in_threadpool(db.delete_product_data, nazwa)
    return {"status": "ok", "usunieto": nazwa, "historia_usunieta": usun_historie}


# --------------------------------------------------------------------------
# API - history, alerts, status
# --------------------------------------------------------------------------
@app.get("/api/history/{nazwa}")
async def api_history(nazwa: str, dni: int = Query(30, ge=1, le=365), sklep: str | None = None) -> dict[str, Any]:
    rows = await run_in_threadpool(db.history, nazwa, dni, sklep)
    series: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        series.setdefault(row["shop"], []).append(
            {"cena": float(row["price"]), "timestamp": row["timestamp"]}
        )
    return {
        "produkt": nazwa,
        "dni": dni,
        "serie": [
            {"sklep": shop, "nazwa_sklepu": notify.shop_label(shop), "punkty": points}
            for shop, points in sorted(series.items())
        ],
    }


@app.get("/api/alerts")
async def api_alerts(limit: int = Query(50, ge=1, le=500), produkt: str | None = None) -> list[dict[str, Any]]:
    rows = await run_in_threadpool(db.alerts, limit, produkt)
    for row in rows:
        row["nazwa_sklepu"] = notify.shop_label(row["shop"])
    return rows


@app.get("/api/shops")
async def api_shops() -> list[dict[str, Any]]:
    return scrapers.shops_info()


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    cfg = config_module.load()
    return {
        "interwal_minut": cfg.interval_minutes,
        "nastepny_przebieg": scheduler.next_run_time(),
        "przebieg_w_toku": scheduler.is_running(),
        "ostatni_przebieg": scheduler.last_run(),
        "vapid_public_key": cfg.vapid["public_key"],
        "ntfy_topic": cfg.ntfy_topic,
        "prog_spadku_procent": cfg.get("prog_spadku_procent"),
        "prog_ceneo_procent": cfg.get("prog_ceneo_procent"),
        "statystyki": await run_in_threadpool(db.stats),
    }


@app.post("/api/check")
async def api_check() -> dict[str, Any]:
    """Force a scraping run right now (runs in a worker thread)."""
    if scheduler.is_running():
        return JSONResponse(status_code=409, content={"status": "w toku"})
    return await run_in_threadpool(scheduler.run_check, "ręcznie")


# --------------------------------------------------------------------------
# API - push
# --------------------------------------------------------------------------
@app.get("/api/push/key")
async def api_push_key() -> dict[str, str]:
    return {"public_key": config_module.load().vapid["public_key"]}


@app.post("/api/push/subscribe")
async def api_push_subscribe(sub: PushSubscription) -> dict[str, str]:
    await run_in_threadpool(db.save_subscription, sub.endpoint, sub.keys)
    return {"status": "ok"}


@app.post("/api/push/unsubscribe")
async def api_push_unsubscribe(payload: dict = Body(...)) -> dict[str, str]:
    endpoint = (payload or {}).get("endpoint", "")
    if not endpoint:
        raise HTTPException(status_code=400, detail="Brak endpointu")
    await run_in_threadpool(db.delete_subscription, endpoint)
    return {"status": "ok"}


@app.post("/api/notify/test")
async def api_notify_test() -> dict[str, Any]:
    cfg = config_module.load()
    return await run_in_threadpool(notify.send_test, cfg)


# --------------------------------------------------------------------------
# PWA hosting
# --------------------------------------------------------------------------
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _static_file(name: str, media_type: str | None = None) -> FileResponse:
    path: Path = STATIC_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Brak pliku {name}")
    return FileResponse(path, media_type=media_type)


@app.get("/")
async def index() -> FileResponse:
    return _static_file("index.html", "text/html")


@app.get("/service-worker.js")
async def service_worker() -> FileResponse:
    # Served from the root so the worker's scope covers the whole app.
    response = _static_file("service-worker.js", "application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@app.get("/manifest.json")
async def manifest() -> FileResponse:
    return _static_file("manifest.json", "application/manifest+json")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return _static_file("icons/icon-192.png", "image/png")


@app.get("/apple-touch-icon.png")
async def apple_touch_icon() -> FileResponse:
    return _static_file("icons/icon-180.png", "image/png")
