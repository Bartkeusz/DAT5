#!/bin/bash
# Instalacja autostartu Łowcy Cen przez launchd (macOS).
# Uruchom z katalogu projektu:  bash launchd/install.sh
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST_SRC="$PROJECT_DIR/launchd/pl.lowcacen.plist"
PLIST_DST="$HOME/Library/LaunchAgents/pl.lowcacen.plist"

if [ ! -x "$PROJECT_DIR/venv/bin/uvicorn" ]; then
  echo "Brak $PROJECT_DIR/venv/bin/uvicorn - najpierw utwórz venv i zainstaluj zależności." >&2
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$PROJECT_DIR/logs"

# Podstaw prawdziwą ścieżkę projektu w miejsce /Users/TWOJUZYTKOWNIK/lowca-cen.
sed "s#/Users/TWOJUZYTKOWNIK/lowca-cen#$PROJECT_DIR#g" "$PLIST_SRC" > "$PLIST_DST"

launchctl unload "$PLIST_DST" 2>/dev/null || true
launchctl load -w "$PLIST_DST"

echo "Zainstalowano: $PLIST_DST"
echo "Status:  launchctl list | grep pl.lowcacen"
echo "Logi:    tail -f $PROJECT_DIR/logs/lowca-cen.log"
echo "Stop:    launchctl unload $PLIST_DST"
