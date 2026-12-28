#!/data/data/com.termux/files/usr/bin/bash
# One-command install for Termux (Android).
set -euo pipefail

pkg update -y
pkg install -y python git

python -m pip install --upgrade pip
python -m pip install aiohttp numpy sympy langid

DATA_DIR="${ASSISTANT_DATA_DIR:-$HOME/.local/share/non-nn-assistant}"
mkdir -p "$DATA_DIR"

# Keep the daemon alive while the screen is off.
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock
fi

echo "Starting Non-NN Assistant on http://127.0.0.1:8080 (data: $DATA_DIR)"
exec python -m assistant \
  --host 127.0.0.1 \
  --port 8080 \
  --data-dir "$DATA_DIR" \
  --log-file "$DATA_DIR/assistant.log"
