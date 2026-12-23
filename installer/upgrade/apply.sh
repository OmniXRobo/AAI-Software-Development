#!/usr/bin/env bash
# Linux: ./apply.sh [AAI folder]   (default: ~/AAI_Software_Factory). No root needed.
set -euo pipefail
ROOT="${1:-${AAI_ROOT:-$HOME/AAI_Software_Factory}}"
PY="$ROOT/runtime/venv/bin/python"
[ -x "$PY" ] || { echo "AAI was not found in $ROOT. Run: ./apply.sh /path/to/AAI" >&2; exit 1; }
exec "$PY" -I "$(cd "$(dirname "$0")" && pwd)/patch_tool.py" apply "$ROOT"
