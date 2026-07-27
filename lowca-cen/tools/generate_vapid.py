#!/usr/bin/env python3
"""Generate a VAPID key pair and write it into config.json.

    python tools/generate_vapid.py            # writes into config.json
    python tools/generate_vapid.py --print    # only prints the keys

The public key is the base64url encoded uncompressed EC point that the browser
expects in ``applicationServerKey``; the private key is the base64url encoded
raw scalar that pywebpush accepts as ``vapid_private_key``.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def generate() -> tuple[str, str]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_raw = private_key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    return b64(public_raw), b64(private_raw)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generuje klucze VAPID dla Web Push")
    parser.add_argument("--print", dest="only_print", action="store_true",
                        help="tylko wypisz klucze, nie zapisuj do config.json")
    parser.add_argument("--subject", default=None,
                        help="adres kontaktowy VAPID, np. mailto:ja@example.com")
    parser.add_argument("--force", action="store_true",
                        help="nadpisz istniejące klucze w config.json")
    args = parser.parse_args()

    public_key, private_key = generate()
    print("VAPID public key :", public_key)
    print("VAPID private key:", private_key)

    if args.only_print:
        return 0

    if not CONFIG_PATH.exists():
        print(f"Nie znaleziono {CONFIG_PATH} - skopiuj klucze ręcznie.", file=sys.stderr)
        return 1

    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    keys = config.setdefault("vapid_keys", {})
    if keys.get("private_key") and not args.force:
        print("\nconfig.json zawiera już klucze VAPID - użyj --force, aby je nadpisać.")
        print("Uwaga: nadpisanie kluczy unieważnia istniejące subskrypcje push.")
        return 1

    keys["public_key"] = public_key
    keys["private_key"] = private_key
    if args.subject:
        keys["subject"] = args.subject
    keys.setdefault("subject", "mailto:lowca-cen@example.com")

    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nZapisano klucze do {CONFIG_PATH}. Zrestartuj serwer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
