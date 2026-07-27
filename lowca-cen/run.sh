#!/bin/bash
# Ręczne uruchomienie serwera (bez launchd).
set -euo pipefail
cd "$(dirname "$0")"

if [ -x "venv/bin/uvicorn" ]; then
  exec venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8342 "$@"
fi

exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8342 "$@"
