#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
[ "$(id -u)" -ne 0 ] || { echo 'Run tests as a normal user, not root.' >&2; exit 2; }
python3 "$ROOT/gateway/test_gateway.py" "$ROOT/gateway/runtime/gateway.mjs"
xvfb-run -a -s '-screen 0 1600x1000x24' python3 "$ROOT/tests/test_ui.py"
