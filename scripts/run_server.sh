#!/usr/bin/env bash
# Easy server launcher with optional crash & file-change auto-restart (`--reload`).
# Usage:
#   ./scripts/run_server.sh                  # start on 127.0.0.1:8080
#   ./scripts/run_server.sh --reload         # auto-restart on edits in assistant/ or web/
#   ./scripts/run_server.sh --reload --port 8081 --host 0.0.0.0

set -u

HOST="127.0.0.1"
PORT="8080"
RELOAD=0
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reload|-r)
      RELOAD=1
      shift
      ;;
    --host)
      HOST="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR" || exit 1

CHILD_PID=""
cleanup() {
  if [[ -n "$CHILD_PID" ]] && kill -0 "$CHILD_PID" 2>/dev/null; then
    kill "$CHILD_PID" 2>/dev/null || true
    wait "$CHILD_PID" 2>/dev/null || true
  fi
  exit 0
}
trap cleanup INT TERM

dir_sig() {
  find assistant web -type f \( -name '*.py' -o -name '*.js' -o -name '*.css' -o -name '*.html' \) \
    -printf '%T@ %p\n' 2>/dev/null | sort | sha256sum | cut -d' ' -f1
}

if [[ "$RELOAD" -eq 0 ]]; then
  exec python3 -m assistant --host "$HOST" --port "$PORT" "${EXTRA_ARGS[@]}"
fi

echo "[run_server] auto-restart enabled (http://${HOST}:${PORT}, watching assistant/ and web/)"
LAST_SIG="$(dir_sig)"
while true; do
  python3 -m assistant --host "$HOST" --port "$PORT" "${EXTRA_ARGS[@]}" &
  CHILD_PID=$!
  while kill -0 "$CHILD_PID" 2>/dev/null; do
    sleep 1.5
    CUR_SIG="$(dir_sig)"
    if [[ "$CUR_SIG" != "$LAST_SIG" ]]; then
      echo "[run_server] change detected — restarting server..."
      LAST_SIG="$CUR_SIG"
      kill "$CHILD_PID" 2>/dev/null || true
      wait "$CHILD_PID" 2>/dev/null || true
      break
    fi
  done
  if ! kill -0 "$CHILD_PID" 2>/dev/null; then
    CUR_SIG="$(dir_sig)"
    if [[ "$CUR_SIG" == "$LAST_SIG" ]]; then
      echo "[run_server] server exited — restarting in 1s (Ctrl-C to stop)..."
      sleep 1
    else
      LAST_SIG="$CUR_SIG"
    fi
  fi
done
