#!/usr/bin/env bash
# Площадка монтажа для Mac и Linux. Без пароля: всё ставится в папку .montazh текущей папки.
set -e
RAW="${MONTAZH_RAW:-https://raw.githubusercontent.com/rakhmanovdigital/montazh-start/main}"
mkdir -p .montazh

UV_BIN="$(command -v uv 2>/dev/null || true)"
[ -z "$UV_BIN" ] && [ -x "$HOME/.local/bin/uv" ] && UV_BIN="$HOME/.local/bin/uv"
if [ -z "$UV_BIN" ]; then
  echo "• Ставлю uv — помощник, который поставит Python (без пароля)…"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
  UV_BIN="$HOME/.local/bin/uv"
fi
export UV_BIN

HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && [ -f "$HERE/ustanovka.py" ]; then
  cp "$HERE/ustanovka.py" .montazh/ustanovka.py
else
  curl -LsSf "$RAW/ustanovka.py" -o .montazh/ustanovka.py
fi

"$UV_BIN" run --python 3.12 --no-project .montazh/ustanovka.py "$@"
