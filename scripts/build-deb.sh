#!/bin/sh
# Build unsigned local packages, without installing or changing the host.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:-"$ROOT/dist"}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT HUP INT TERM
command -v dpkg-deb >/dev/null
G="$STAGE/gateway"; U="$STAGE/ui"
mkdir -p "$G/DEBIAN" "$G/usr/bin" "$G/usr/lib/labmcp" "$G/usr/share/doc/labmcp"
cp "$ROOT/gateway/debian-control" "$G/DEBIAN/control"
cp -R "$ROOT/gateway/runtime/." "$G/usr/lib/labmcp/"
install -m755 "$ROOT/gateway/labmcp" "$G/usr/bin/labmcp"
for x in LICENSE UPSTREAM.md UPSTREAM_THIRD_PARTY_NOTICES.md README.md; do install -m644 "$ROOT/gateway/$x" "$G/usr/share/doc/labmcp/$x"; done
mkdir -p "$U/DEBIAN" "$U/usr/bin" "$U/usr/lib/labmcp-ui" "$U/usr/share/applications" "$U/usr/share/icons/hicolor/scalable/apps" "$U/usr/share/doc/labmcp-control-panel"
cp "$ROOT/control-panel/debian-control" "$U/DEBIAN/control"
install -m755 "$ROOT/control-panel/labmcp-ui" "$U/usr/bin/labmcp-ui"
install -m644 "$ROOT/control-panel/panel.py" "$U/usr/lib/labmcp-ui/panel.py"
install -m644 "$ROOT/control-panel/labmcp.desktop" "$U/usr/share/applications/labmcp.desktop"
install -m644 "$ROOT/control-panel/labmcp.svg" "$U/usr/share/icons/hicolor/scalable/apps/labmcp.svg"
install -m644 "$ROOT/README.md" "$U/usr/share/doc/labmcp-control-panel/README.md"
install -m644 "$ROOT/gateway/LICENSE" "$U/usr/share/doc/labmcp-control-panel/LICENSE"
install -m644 "$ROOT/gateway/UPSTREAM.md" "$U/usr/share/doc/labmcp-control-panel/UPSTREAM.md"
dpkg-deb --root-owner-group --build "$G" "$OUT/LabMCP_0.5.0_all.deb"
dpkg-deb --root-owner-group --build "$U" "$OUT/LabMCP_Control_Panel_0.5.0_all.deb"
(cd "$OUT"; sha256sum LabMCP_0.5.0_all.deb LabMCP_Control_Panel_0.5.0_all.deb > SHA256SUMS.txt)
