#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

python3 scripts/workspace.py linux

BUNDLE="$ROOT/.cache/flutter-build/linux/x64/release/bundle"
DIST="$ROOT/dist"
STAGE="$DIST/zero-data-linux-x64"

rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -a "$BUNDLE"/. "$STAGE/"

mkdir -p "$STAGE/backend"
cp -a "$ROOT/src/zero_data" "$STAGE/backend/"
cp "$ROOT/apps/zero_data/linux/local.zerodata.zero_data.desktop" "$STAGE/"
cp "$ROOT/apps/zero_data/linux/zero_data.svg" "$STAGE/"

tar -C "$DIST" -czf "$DIST/zero-data-linux-x64.tar.gz" "zero-data-linux-x64"
echo "Packaged Linux bundle: $DIST/zero-data-linux-x64.tar.gz"

if command -v appimagetool >/dev/null 2>&1; then
  APPDIR="$DIST/ZeroData.AppDir"
  rm -rf "$APPDIR"
  mkdir -p "$APPDIR/usr/bin"
  cp -a "$STAGE"/. "$APPDIR/usr/bin/"
  cp "$ROOT/apps/zero_data/linux/local.zerodata.zero_data.desktop" "$APPDIR/zero_data.desktop"
  cp "$ROOT/apps/zero_data/linux/zero_data.svg" "$APPDIR/zero_data.svg"
  cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "$0")" && pwd)"
export ZDG_PYTHONPATH="$HERE/usr/bin/backend"
exec "$HERE/usr/bin/zero_data" "$@"
EOF
  chmod +x "$APPDIR/AppRun"
  appimagetool "$APPDIR" "$DIST/Zero-Data-x86_64.AppImage"
  echo "Packaged AppImage: $DIST/Zero-Data-x86_64.AppImage"
fi
