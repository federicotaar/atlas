#!/usr/bin/env bash
# Build del sidecar backend per Tauri (PyInstaller onefile).
# Uso: backend/scripts/build_sidecar.sh  (dalla root del repo)
# Produce: desktop/bin/atlas-backend-<target-triple>[.exe]
set -euo pipefail
cd "$(dirname "$0")/.."
pip install -e ".[dev]" pyinstaller >/dev/null
if command -v rustc >/dev/null 2>&1; then
  TARGET="$(rustc -vV | sed -n 's/^host: //p')"
else
  case "$(uname -sm)" in
    "Linux x86_64") TARGET="x86_64-unknown-linux-gnu";;
    "Linux aarch64") TARGET="aarch64-unknown-linux-gnu";;
    "Darwin arm64") TARGET="aarch64-apple-darwin";;
    "Darwin x86_64") TARGET="x86_64-apple-darwin";;
    *) echo "rustc assente e piattaforma non mappata: installa Rust" >&2; exit 1;;
  esac
fi
# --add-data porta config/providers.yaml nel bundle: l'agente desktop
# (montato a /agent) lo cerca in _MEIPASS/config al primo avvio.
# La dashboard (frontend/dist) viene inclusa nel sidecar: il backend la serve su
# http://127.0.0.1:<porta>/ e il launcher la apre nel browser (nessuna finestra).
UI_ARGS=()
if [ -d "../frontend/dist" ]; then
  UI_ARGS=(--add-data "../frontend/dist:frontend_dist")
else
  echo "ATTENZIONE: frontend/dist assente, il sidecar non servira' la dashboard" >&2
fi
pyinstaller --onefile --name "atlas-backend-${TARGET}" \
  --paths . \
  --hidden-import sqlite_vec \
  --collect-all sqlite_vec \
  --collect-data tzdata \
  --hidden-import tzdata \
  --collect-submodules app \
  --add-data "../config/providers.yaml:config" \
  "${UI_ARGS[@]}" \
  desktop_main.py
mkdir -p ../desktop/bin
mv "dist/atlas-backend-${TARGET}"* ../desktop/bin/
echo "Sidecar in desktop/bin/atlas-backend-${TARGET}"
