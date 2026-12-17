#!/usr/bin/env bash
# Launch the VPA DB Library web catalog.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT" || exit 1

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "error: $PYTHON not found; install Python 3 or set PYTHON" >&2
    exit 1
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8766}"
URL="http://$HOST:$PORT/"

echo "VPA DB Library: $URL"

# Open a browser in the background when a graphical session is available.
if command -v xdg-open >/dev/null 2>&1 && [ -n "${DISPLAY:-}" ]; then
    ( sleep 1; xdg-open "$URL" >/dev/null 2>&1 || true ) &
elif [ "$(uname -s)" = "Darwin" ] && command -v open >/dev/null 2>&1; then
    ( sleep 1; open "$URL" >/dev/null 2>&1 || true ) &
fi

exec "$PYTHON" web/server.py --host "$HOST" --port "$PORT" "$@"
