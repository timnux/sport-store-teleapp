#!/usr/bin/env bash
# Quick switcher between local Docker (polling) and cloud Railway (webhook).
# Usage: ./switch.sh local | cloud | status
set -euo pipefail
cd "$(dirname "$0")"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
exec "$PY" -m scripts.switch_server "$@"
