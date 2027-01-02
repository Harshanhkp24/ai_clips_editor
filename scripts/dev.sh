#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_PORT="${API_PORT:-8134}"
WEB_PORT="${WEB_PORT:-4321}"

if [[ -f "$ROOT_DIR/services/api/app/main.py" ]]; then
  (cd "$ROOT_DIR" && PYTHONPATH="$ROOT_DIR" python -m uvicorn services.api.app.main:app --reload --host 127.0.0.1 --port "$API_PORT") &
fi
if [[ -d "$ROOT_DIR/apps/web" && -f "$ROOT_DIR/apps/web/package.json" ]]; then
  (cd "$ROOT_DIR/apps/web" && npm run dev -- --port "$WEB_PORT") &
fi
wait
