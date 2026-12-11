#!/usr/bin/env bash
# AAI Software Development 1.0 - offline install for Linux servers (enterprise server mode). No root needed.
set -euo pipefail
PKG="$(cd "$(dirname "$0")" && pwd)"
DEST="${1:-$HOME/AAI_Software_Factory}"
# The bundled wheels are built for one Python version (see MANIFEST.json); use that interpreter.
WANT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("python","3.12"))' "$PKG/MANIFEST.json" 2>/dev/null || echo 3.12)"
if [ -z "${PYTHON:-}" ] && command -v "python$WANT" >/dev/null 2>&1; then PY="python$WANT"; else PY="${PYTHON:-python3}"; fi
"$PY" -c "import sys; v='%d.%d' % sys.version_info[:2]; sys.exit(0 if v == '$WANT' else 'This package needs Python $WANT (found ' + v + '). Install python$WANT or set PYTHON=/path/to/python$WANT')"
if grep -q '"target": "win_amd64"' "$PKG/MANIFEST.json"; then
  echo "This installer contains Windows-only wheels. Obtain a Linux-specific offline package before installing." >&2
  exit 1
fi
cd "$PKG" && python3 - <<'PYEOF'
import hashlib, json, pathlib, sys
m = json.load(open("MANIFEST.json"))
bad = [n for n, h in m["files"].items() if n != "MANIFEST.json" and
       (not pathlib.Path(n).exists() or hashlib.sha256(pathlib.Path(n).read_bytes()).hexdigest() != h)]
sys.exit("Integrity check failed: %s" % bad[:5]) if bad else print("Integrity OK (%d files)" % len(m["files"]))
PYEOF
mkdir -p "$DEST"
if [ "$(cd "$DEST" && pwd)" != "$PKG" ]; then cp -r "$PKG"/. "$DEST"/; fi
"$PY" -m venv "$DEST/runtime/venv"
"$DEST/runtime/venv/bin/pip" install --no-index --find-links "$DEST/wheels" aai-software-factory
export AAI_HOME="$DEST/home"
"$DEST/runtime/venv/bin/aai" --home "$AAI_HOME" init
"$DEST/runtime/venv/bin/aai" --home "$AAI_HOME" prereq > "$AAI_HOME/prerequisites.json" || true
if [ -n "${AAI_ADMIN_USER:-}" ] && [ -n "${AAI_ADMIN_PASSWORD:-}" ]; then
  "$DEST/runtime/venv/bin/aai" --home "$AAI_HOME" create-admin --username "$AAI_ADMIN_USER" --password-from-env
else
  echo "Create the first administrator:"
  "$DEST/runtime/venv/bin/aai" --home "$AAI_HOME" create-admin
fi
echo "Installed. Start with: AAI_HOME=$AAI_HOME $DEST/runtime/venv/bin/aai serve"
