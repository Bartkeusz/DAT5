"""Scraping run orchestration + APScheduler job living inside the FastAPI process.

One run = for every product, for every configured shop URL: fetch the price,
store it, evaluate the deal rules, deduplicate and notify.  A failure of one
shop only marks that one shop as failed; the run continues.
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from decimal import Decimal
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler

from . import config as config_module
from . import db, notify, scrapers
from .detector import Deal, evaluate

log = logging.getLogger("lowca.scheduler")

JOB_ID = "lowca-check"

_run_lock = threading.Lock()
_scheduler: BackgroundScheduler | None = None
_last_run: dict[str, Any] = {"status": "nigdy", "started": None, "finished": None}


def last_run() -> dict[str, Any]:
    return dict(_last_run)


def is_running() -> bool:
    return _run_lock.locked()


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------
def run_check(trigger: str = "harmonogram") -> dict[str, Any]:
    """Execute a full scraping pass. Returns a summary dict (also used by API)."""
    if not _run_lock.acquire(blocking=False):
        log.info("Check already running - skipping this trigger (%s)", trigger)
        return {"status": "w toku", "trigger": trigger, **last_run()}

    started = db.utc_now()
    summary: dict[str, Any] = {
        "status": "ok",
        "trigger": trigger,
        "started": db.iso(started),
        "pomiary": [],
        "bledy": [],
        "alerty": [],
    }
    try:
        cfg = config_module.load()
        timeout = int(cfg.get("timeout_s", 15))
        retry = int(cfg.get("retry", 1))
        delay = (float(cfg.get("opoznienie_min_s", 2.0)), float(cfg.get("opoznienie_max_s", 5.0)))
        overrides = cfg.get("selektory", {}) or {}
        dedup_hours = int(cfg.get("dedup_godzin", 6))
        window_days = int(cfg.get("okno_mediany_dni", 14))

        for product in cfg.products:
            ceneo_price = _fetch_ceneo(product, cfg, timeout, retry, delay, overrides, summary)

            for shop_key, url in product.urls.items():
                scraper = scrapers.build(
                    shop_key,
                    timeout=timeout,
                    retry=retry,
                    delay_range=delay,
                    extra_selectors=overrides.get(shop_key, []),
                )
                if scraper is None:
                    summary["bledy"].append(
                        {"produkt": product.nazwa, "sklep": shop_key, "blad": "brak scrapera dla sklepu"}
                    )
                    continue

                try:
                    price = scraper.fetch_price(url)
                except Exception as exc:  # noqa: BLE001 - isolate shop failures
                    log.warning("[%s] %s: %s", shop_key, product.nazwa, exc)
                    summary["bledy"].append(
                        {"produkt": product.nazwa, "sklep": shop_key, "blad": str(exc)[:300]}
                    )
                    continue

                if price is None:
                    summary["bledy"].append(
                        {"produkt": product.nazwa, "sklep": shop_key, "blad": "nie znaleziono ceny na stronie"}
                    )
                    continue

                previous_row = db.latest_price(product.nazwa, shop_key)
                previous_price = float(previous_row["price"]) if previous_row else None
                history_prices = db.prices_since(product.nazwa, shop_key, window_days)

                db.record_price(product.nazwa, shop_key, price)
                summary["pomiary"].append(
                    {"produkt": product.nazwa, "sklep": shop_key, "cena": float(price)}
                )

                deal = evaluate(
                    product=product.nazwa,
                    shop=shop_key,
                    price=price,
                    threshold=product.prog_ceny,
                    history_prices=history_prices,
                    ceneo_price=ceneo_price,
                    settings=cfg,
                    previous_price=previous_price,
                    url=url,
                )
                if deal is not None:
                    _handle_deal(deal, cfg, dedup_hours, summary)

    except Exception as exc:  # noqa: BLE001 - a run must never kill the scheduler
        log.exception("Run failed")
        summary["status"] = "błąd"
        summary["bledy"].append({"produkt": "-", "sklep": "-", "blad": str(exc)[:300]})
    finally:
        summary["finished"] = db.iso(db.utc_now())
        summary["czas_s"] = round((db.utc_now() - started).total_seconds(), 1)
        _last_run.clear()
        _last_run.update(summary)
        _run_lock.release()

    log.info(
        "Run finished (%s): %s prices, %s alerts, %s errors",
        trigger, len(summary["pomiary"]), len(summary["alerty"]), len(summary["bledy"]),
    )
    return summary


def _fetch_ceneo(product, cfg, timeout, retry, delay, overrides, summary) -> float | None:
    """Lowest Ceneo offer for the product, or None when not configured."""
    if not product.url_ceneo:
        return None
    scraper = scrapers.build(
        "ceneo", timeout=timeout, retry=retry, delay_range=delay,
        extra_selectors=overrides.get("ceneo", []),
    )
    if scraper is None:
        return None
    try:
        price = scraper.fetch_price(product.url_ceneo)
    except Exception as exc:  # noqa: BLE001
        log.warning("[ceneo] %s: %s", product.nazwa, exc)
        summary["bledy"].append({"produkt": product.nazwa, "sklep": "ceneo", "blad": str(exc)[:300]})
        return None
    if price is None:
        summary["bledy"].append(
            {"produkt": product.nazwa, "sklep": "ceneo", "blad": "nie znaleziono ceny na listingu"}
        )
        return None
    # Ceneo is a reference value, kept in history under the "ceneo" pseudo-shop
    # so the chart can show the market minimum next to the shop prices.
    db.record_price(product.nazwa, "ceneo", price)
    summary["pomiary"].append({"produkt": product.nazwa, "sklep": "ceneo", "cena": float(price)})
    return float(price)


def _handle_deal(deal: Deal, cfg, dedup_hours: int, summary: dict[str, Any]) -> None:
    """Persist + notify, unless the very same alert already fired recently."""
    if db.recent_duplicate_alert(deal.product, deal.shop, float(deal.price), hours=dedup_hours):
        log.info("Duplicate alert suppressed: %s / %s / %s", deal.product, deal.shop, deal.price)
        summary.setdefault("alerty_pominiete", []).append(
            {"produkt": deal.product, "sklep": deal.shop, "cena": float(deal.price)}
        )
        return

    db.record_alert(
        product=deal.product,
        shop=deal.shop,
        price=float(deal.price),
        reason=deal.reason,
        url=deal.url,
        previous_price=deal.previous_price,
    )
    summary["alerty"].append(
        {
            "produkt": deal.product,
            "sklep": deal.shop,
            "cena": float(deal.price),
            "powod": deal.reason,
            "regula": deal.rule,
        }
    )
    try:
        notify.notify_all(deal, cfg)
    except Exception as exc:  # noqa: BLE001
        log.warning("Notification failed: %s", exc)


# --------------------------------------------------------------------------
# APScheduler wiring
# --------------------------------------------------------------------------
def start(run_now: bool = True) -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    cfg = config_module.load()
    minutes = cfg.interval_minutes
    _scheduler = BackgroundScheduler(timezone="Europe/Warsaw")
    _scheduler.add_job(
        run_check,
        trigger="interval",
        minutes=minutes,
        id=JOB_ID,
        kwargs={"trigger": "harmonogram"},
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
        next_run_time=db.utc_now() + timedelta(seconds=20 if run_now else minutes * 60),
    )
    _scheduler.start()
    log.info("Scheduler started, interval = %s min", minutes)
    return _scheduler


def stop() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def reschedule(minutes: int) -> None:
    """Apply a new interval after the user edited it (config or API)."""
    if _scheduler is None:
        return
    _scheduler.reschedule_job(JOB_ID, trigger="interval", minutes=max(1, int(minutes)))
    log.info("Scheduler interval changed to %s min", minutes)


def next_run_time() -> str | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(JOB_ID)
    return job.next_run_time.isoformat() if job and job.next_run_time else None
