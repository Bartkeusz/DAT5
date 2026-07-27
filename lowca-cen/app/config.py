"""Configuration loading and saving (config.json).

The whole application is driven by a single JSON file so that the user can edit
it either by hand or through the REST API / PWA form.  Writes are atomic
(tmp file + os.replace) and guarded by a lock, because the API and the
scheduler run in different threads.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("LOWCA_CONFIG", BASE_DIR / "config.json"))
DB_PATH = Path(os.environ.get("LOWCA_DB", BASE_DIR / "ceny.db"))
STATIC_DIR = BASE_DIR / "static"

_lock = threading.RLock()

DEFAULTS: dict[str, Any] = {
    "interwal_minut": 15,
    "prog_spadku_procent": 20,
    "prog_ceneo_procent": 85,
    "ntfy_topic": "",
    "vapid_keys": {"public_key": "", "private_key": "", "subject": "mailto:lowca-cen@example.com"},
    # Polite scraping knobs.
    "opoznienie_min_s": 2.0,
    "opoznienie_max_s": 5.0,
    "timeout_s": 15,
    "retry": 1,
    # Deal detection knobs.
    "dedup_godzin": 6,
    "okno_mediany_dni": 14,
    "min_pomiarow_mediany": 5,
    # Optional per-shop CSS selector overrides, e.g.
    #   {"x-kom": ["[data-name=\"productPrice\"]", "meta[itemprop=price]@content"]}
    # Entries use the "css@attribute" syntax; without "@" the text content is used.
    "selektory": {},
    "products": [],
}


@dataclass
class Product:
    """A single monitored product as declared in config.json."""

    nazwa: str
    urls: dict[str, str] = field(default_factory=dict)
    prog_ceny: float | None = None
    url_ceneo: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Product":
        prog = raw.get("prog_ceny")
        return cls(
            nazwa=str(raw["nazwa"]).strip(),
            urls={str(k): str(v) for k, v in (raw.get("urls") or {}).items() if v},
            prog_ceny=float(prog) if prog not in (None, "") else None,
            url_ceneo=(raw.get("url_ceneo") or None),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "nazwa": self.nazwa,
            "prog_ceny": self.prog_ceny,
            "url_ceneo": self.url_ceneo,
            "urls": self.urls,
        }


@dataclass
class Config:
    raw: dict[str, Any]

    @property
    def products(self) -> list[Product]:
        return [Product.from_dict(p) for p in self.raw.get("products", [])]

    def get(self, key: str, default: Any = None) -> Any:
        value = self.raw.get(key, DEFAULTS.get(key, default))
        return DEFAULTS.get(key, default) if value is None else value

    @property
    def interval_minutes(self) -> int:
        try:
            return max(1, int(self.get("interwal_minut", 15)))
        except (TypeError, ValueError):
            return 15

    @property
    def vapid(self) -> dict[str, str]:
        keys = self.raw.get("vapid_keys") or {}
        return {
            "public_key": keys.get("public_key", "") or "",
            "private_key": keys.get("private_key", "") or "",
            "subject": keys.get("subject") or "mailto:lowca-cen@example.com",
        }

    @property
    def ntfy_topic(self) -> str:
        return (self.raw.get("ntfy_topic") or "").strip()


def _merge_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    merged = json.loads(json.dumps(DEFAULTS))  # deep copy
    for key, value in raw.items():
        if key == "vapid_keys" and isinstance(value, dict):
            merged["vapid_keys"].update({k: v for k, v in value.items() if v is not None})
        else:
            merged[key] = value
    return merged


def load(path: Path | None = None) -> Config:
    """Read config.json, filling in defaults for missing keys."""
    path = path or CONFIG_PATH
    with _lock:
        if not path.exists():
            return Config(_merge_defaults({}))
        with path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("config.json must contain a JSON object")
    return Config(_merge_defaults(raw))


def save(cfg: Config | dict[str, Any], path: Path | None = None) -> None:
    """Persist the configuration atomically, keeping a .bak copy."""
    path = path or CONFIG_PATH
    data = cfg.raw if isinstance(cfg, Config) else cfg
    tmp = path.with_suffix(path.suffix + ".tmp")
    with _lock:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        if path.exists():
            shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        os.replace(tmp, path)


def mutate(fn) -> Config:
    """Run ``fn(raw_config_dict)`` under the config lock and save the result."""
    with _lock:
        cfg = load()
        fn(cfg.raw)
        save(cfg)
        return cfg
