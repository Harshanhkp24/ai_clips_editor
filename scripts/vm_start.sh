#!/usr/bin/env bash
set -euo pipefail

# Manage Clips AI API & Web in GNU screen sessions on an Ubuntu VM.
# Usage: ./scripts/vm_start.sh {start|stop|status|logs}

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${LOG_DIR:-$ROOT_DIR/logs}"
API_PORT="${API_PORT:-8134}"
WEB_PORT="${WEB_PORT:-4321}"
ACTION="${1:-start}"

mkdir -p "$LOG_DIR"

start_services() {
  if ! screen -list | grep -q "\.clips-api"; then
    screen -dmS clips-api bash -lc "cd '$ROOT_DIR' && PYTHONPATH='$ROOT_DIR' '$ROOT_DIR/.venv/bin/python' -m uvicorn services.api.app.main:app --host 127.0.0.1 --port '$API_PORT' >> '$LOG_DIR/api.log' 2>&1"
    echo "Started clips-api on 127.0.0.1:$API_PORT (log: $LOG_DIR/api.log)"
  else
    echo "clips-api is already running."
  fi

  if ! screen -list | grep -q "\.clips-web"; then
    screen -dmS clips-web bash -lc "cd '$ROOT_DIR/apps/web' && npm run start -- --hostname 127.0.0.1 --port '$WEB_PORT' >> '$LOG_DIR/web.log' 2>&1"
    echo "Started clips-web on 127.0.0.1:$WEB_PORT (log: $LOG_DIR/web.log)"
  else
    echo "clips-web is already running."
  fi
}

stop_services() {
  screen -S clips-api -X quit 2>/dev/null || true
  screen -S clips-web -X quit 2>/dev/null || true
  echo "Stopped Clips AI screen sessions."
}

case "$ACTION" in
  start) start_services ;;
  stop) stop_services ;;
  restart) stop_services; sleep 1; start_services ;;
  status) screen -list | grep "clips-" || echo "No Clips AI sessions running." ;;
  logs) tail -n 60 "$LOG_DIR/api.log" "$LOG_DIR/web.log" ;;
  *) echo "Usage: $0 {start|stop|restart|status|logs}" >&2; exit 2 ;;
esac
