"""Notifications: Web Push (VAPID), macOS banners and ntfy.

All three channels are attempted for every alert and every failure is
swallowed after logging - a broken notification must never abort a run.

Message format (identical everywhere):
    🔥 [product] — [shop]: [price] zł (było [previous], powód: [reason])
Clicking the notification opens the offer URL.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import unicodedata
from typing import Any

import requests

from . import db
from .detector import Deal, _fmt

log = logging.getLogger("lowca.notify")

NTFY_URL = "https://ntfy.sh"
SHOP_LABELS = {
    "mediaexpert": "Media Expert",
    "x-kom": "x-kom",
    "euro": "RTV Euro AGD",
    "morele": "Morele",
    "ceneo": "Ceneo",
}


def shop_label(key: str) -> str:
    return SHOP_LABELS.get(key, key)


def build_message(deal: Deal) -> tuple[str, str]:
    """Return (title, body) for the notification."""
    previous = f"{_fmt(deal.previous_price)} zł" if deal.previous_price else "brak danych"
    title = f"🔥 {deal.product} — {shop_label(deal.shop)}: {_fmt(deal.price)} zł"
    body = f"było {previous}, powód: {deal.reason}"
    return title, body


def notify_all(deal: Deal, settings) -> dict[str, Any]:
    """Fan the alert out to every configured channel. Never raises."""
    title, body = build_message(deal)
    results: dict[str, Any] = {}
    results["web_push"] = send_web_push(title, body, deal, settings)
    results["macos"] = send_macos(title, body, deal)
    results["ntfy"] = send_ntfy(title, body, deal, settings)
    log.info("Notification dispatched: %s | %s -> %s", title, body, results)
    return results


# --------------------------------------------------------------------------
# 1. Web Push (VAPID)
# --------------------------------------------------------------------------
def send_web_push(title: str, body: str, deal: Deal, settings) -> str:
    vapid = settings.vapid if hasattr(settings, "vapid") else settings.get("vapid_keys", {})
    private_key = vapid.get("private_key") or ""
    if not private_key:
        return "pominięte (brak kluczy VAPID)"

    try:
        from pywebpush import WebPushException, webpush
    except ImportError:  # pragma: no cover - optional dependency
        log.warning("pywebpush is not installed - Web Push disabled")
        return "pominięte (brak pywebpush)"

    subs = db.subscriptions()
    if not subs:
        return "pominięte (brak subskrypcji)"

    payload = json.dumps(
        {
            "title": title,
            "body": body,
            "url": deal.url or "/",
            "product": deal.product,
            "shop": shop_label(deal.shop),
            "price": float(deal.price),
            "reason": deal.reason,
            "tag": f"{deal.product}:{deal.shop}",
        },
        ensure_ascii=False,
    )

    sent, failed = 0, 0
    for sub in subs:
        try:
            webpush(
                subscription_info={"endpoint": sub["endpoint"], "keys": sub["keys"]},
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": vapid.get("subject") or "mailto:lowca-cen@example.com"},
                ttl=3600,
            )
            sent += 1
        except WebPushException as exc:  # expired / revoked endpoints
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                db.delete_subscription(sub["endpoint"])
                log.info("Removed expired push subscription (%s)", status)
            else:
                log.warning("Web Push failed: %s", exc)
            failed += 1
        except Exception as exc:  # noqa: BLE001 - never break the run
            log.warning("Web Push error: %s", exc)
            failed += 1
    return f"wysłane: {sent}, błędy: {failed}"


# --------------------------------------------------------------------------
# 2. macOS notification centre
# --------------------------------------------------------------------------
def _osa_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def send_macos(title: str, body: str, deal: Deal) -> str:
    if sys.platform != "darwin":
        return "pominięte (nie macOS)"
    osascript = shutil.which("osascript")
    if not osascript:
        return "pominięte (brak osascript)"
    script = (
        f'display notification "{_osa_escape(body)}" '
        f'with title "{_osa_escape("Łowca Cen")}" '
        f'subtitle "{_osa_escape(title)}" sound name "Glass"'
    )
    try:
        subprocess.run([osascript, "-e", script], check=True, timeout=10,
                       capture_output=True)
        return "ok"
    except Exception as exc:  # noqa: BLE001
        log.warning("osascript notification failed: %s", exc)
        return f"błąd: {exc}"


# --------------------------------------------------------------------------
# 3. ntfy (optional fallback, gives native iOS push through the ntfy app)
# --------------------------------------------------------------------------
def _ascii_header(text: str) -> str:
    """HTTP headers must be latin-1 clean; keep the full text in the body."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(folded.split()) or "Lowca Cen"


def send_ntfy(title: str, body: str, deal: Deal, settings) -> str:
    topic = settings.ntfy_topic if hasattr(settings, "ntfy_topic") else (settings.get("ntfy_topic") or "")
    topic = (topic or "").strip().strip("/")
    if not topic:
        return "pominięte (brak ntfy_topic)"

    # The message body carries the full UTF-8 text (emoji, Polish characters);
    # the Title header is ASCII-folded because headers are latin-1 only.
    message = f"{title}\n{body}"
    if deal.url:
        message += f"\n{deal.url}"
    headers = {
        "Title": _ascii_header(f"Lowca Cen: {deal.product}"),
        "Priority": "high",
        "Tags": "fire",
        "Markdown": "no",
    }
    if deal.url:
        headers["Click"] = deal.url
        headers["Actions"] = f"view, Otwórz ofertę, {deal.url}".encode("utf-8").decode("latin-1", "ignore")
    try:
        response = requests.post(
            f"{NTFY_URL}/{topic}",
            data=message.encode("utf-8"),
            headers=headers,
            timeout=10,
        )
        if response.status_code >= 400:
            log.warning("ntfy responded %s: %s", response.status_code, response.text[:200])
            return f"błąd HTTP {response.status_code}"
        return "ok"
    except requests.RequestException as exc:
        log.warning("ntfy request failed: %s", exc)
        return f"błąd: {exc}"


def send_test(settings, message: str = "Test powiadomień z Łowcy Cen") -> dict[str, Any]:
    """Used by /api/notify/test so the user can verify all three channels."""
    deal = Deal(
        product="Test",
        shop="mediaexpert",
        price=1.0,  # type: ignore[arg-type]
        reason=message,
        rule="test",
        previous_price=None,
        url="/",
    )
    title, body = build_message(deal)
    return {
        "web_push": send_web_push(title, body, deal, settings),
        "macos": send_macos(title, body, deal),
        "ntfy": send_ntfy(title, body, deal, settings),
    }
