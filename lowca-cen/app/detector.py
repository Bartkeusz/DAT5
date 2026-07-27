"""Deal detection.

An alert fires when ANY of the three rules matches:

1. price <= the product's own threshold (``prog_ceny``)
2. price dropped by >= ``prog_spadku_procent`` versus the median of the last
   ``okno_mediany_dni`` days of our own history for that product+shop
   (at least ``min_pomiarow_mediany`` measurements required)
3. price <= ``prog_ceneo_procent`` % of the lowest Ceneo offer (when the
   product has ``url_ceneo``)

The matching rule is stored with the alert and shown in the UI / notification.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence


@dataclass
class Deal:
    """A detected deal, ready to be persisted and notified about."""

    product: str
    shop: str
    price: Decimal
    reason: str
    rule: str
    previous_price: float | None = None
    url: str | None = None


def _fmt(value: float | Decimal) -> str:
    """Format money the Polish way: 1 299,00."""
    return f"{float(value):,.2f}".replace(",", " ").replace(".", ",")


def check_threshold(price: Decimal, threshold: float | None) -> str | None:
    if threshold is None:
        return None
    if float(price) <= float(threshold):
        return f"cena poniżej progu {_fmt(threshold)} zł"
    return None


def check_drop(
    price: Decimal,
    history_prices: Sequence[float],
    drop_percent: float,
    min_samples: int,
    window_days: int,
) -> str | None:
    """Rule 2 - drop against the median of our own recent history."""
    if len(history_prices) < min_samples:
        return None
    median = statistics.median(history_prices)
    if median <= 0:
        return None
    drop = (median - float(price)) / median * 100.0
    if drop >= float(drop_percent):
        return (
            f"spadek o {drop:.1f}% względem mediany {window_days} dni "
            f"({_fmt(median)} zł)"
        )
    return None


def check_ceneo(price: Decimal, ceneo_price: float | None, ceneo_percent: float) -> str | None:
    """Rule 3 - cheaper than a share of the lowest market (Ceneo) offer."""
    if not ceneo_price or ceneo_price <= 0:
        return None
    limit = float(ceneo_price) * float(ceneo_percent) / 100.0
    if float(price) <= limit:
        share = float(price) / float(ceneo_price) * 100.0
        return (
            f"{share:.0f}% najniższej ceny z Ceneo ({_fmt(ceneo_price)} zł), "
            f"próg {ceneo_percent:.0f}%"
        )
    return None


def evaluate(
    *,
    product: str,
    shop: str,
    price: Decimal,
    threshold: float | None,
    history_prices: Sequence[float],
    ceneo_price: float | None,
    settings,
    previous_price: float | None = None,
    url: str | None = None,
) -> Deal | None:
    """Run all three rules; the first match wins (they are OR-ed anyway).

    ``settings`` is the :class:`app.config.Config` instance (or anything with a
    compatible ``get``).
    """
    drop_percent = float(settings.get("prog_spadku_procent", 20))
    ceneo_percent = float(settings.get("prog_ceneo_procent", 85))
    window_days = int(settings.get("okno_mediany_dni", 14))
    min_samples = int(settings.get("min_pomiarow_mediany", 5))

    rules = (
        ("prog_ceny", check_threshold(price, threshold)),
        ("spadek_mediana", check_drop(price, history_prices, drop_percent, min_samples, window_days)),
        ("ceneo", check_ceneo(price, ceneo_price, ceneo_percent)),
    )

    matched = [(rule, reason) for rule, reason in rules if reason]
    if not matched:
        return None

    # Report every matching rule, joined - more useful than an arbitrary first.
    rule = "+".join(r for r, _ in matched)
    reason = "; ".join(reason for _, reason in matched)
    return Deal(
        product=product,
        shop=shop,
        price=price,
        reason=reason,
        rule=rule,
        previous_price=previous_price,
        url=url,
    )
