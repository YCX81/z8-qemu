#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/.." && pwd)"

if [[ -x "$REPO/.venv/bin/python3" ]]; then
  PY="$REPO/.venv/bin/python3"
elif [[ -x "$DIR/.venv/bin/python3" ]]; then
  PY="$DIR/.venv/bin/python3"
else
  PY="$(command -v python3)"
fi

if [[ ! -x "$REPO/.build/build/qemu-system-aarch64" && ! -f "$REPO/.local/build-manifest.json" ]]; then
  echo "QEMU 11.1.1 binary missing; running tools/build.py first..."
  "$PY" "$REPO/tools/build.py"
fi

if [[ ! -f "$REPO/.local/input.raw" ]]; then
  "$PY" "$REPO/tools/make_cmos.py" || true
fi

PORT="${Z8_LAB_PORT:-8788}"
if [[ "${Z8_LAB_NO_OPEN:-0}" != "1" ]] && command -v open >/dev/null 2>&1; then
  (sleep 1.2 && open "http://127.0.0.1:${PORT}/") &
fi

exec "$PY" "$DIR/z8_lab.py" --port "$PORT" "$@"
