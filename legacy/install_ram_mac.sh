#!/bin/bash
# Builds RAM.app in ~/Applications. Run this script in the Terminal where
# the commands `claude` and `agy` work:   bash install_ram_mac.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/RAM.app"
PORT=8765

[ "$(uname)" = "Darwin" ] || { echo "This installer is for macOS."; exit 1; }
PY="$(command -v python3)" || { echo "python3 is not on PATH."; exit 1; }
for c in claude agy; do
  command -v "$c" >/dev/null || echo "Warning: '$c' is not on PATH. RAM cannot call it."
done

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$HERE/ram_app.py" "$APP/Contents/Resources/ram_app.py"

# Icon: PNG -> .icns
SET="$(mktemp -d)/RAM.iconset"
mkdir -p "$SET"
for s in 16 32 128 256 512; do
  sips -z "$s" "$s" "$HERE/RAM_icon.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z "$d" "$d" "$HERE/RAM_icon.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o "$APP/Contents/Resources/RAM.icns"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>RAM</string>
  <key>CFBundleDisplayName</key><string>RAM</string>
  <key>CFBundleIdentifier</key><string>local.ram.app</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>RAM</string>
  <key>CFBundleIconFile</key><string>RAM</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST

# The launcher keeps the PATH and the Python of this Terminal session.
# An app that starts from the Finder does not read the shell profile.
LAUNCHER="$APP/Contents/MacOS/RAM"
{
  echo '#!/bin/bash'
  printf 'export PATH=%q\n' "$PATH"
  printf 'PY=%q\n' "$PY"
  printf 'URL=http://127.0.0.1:%s\n' "$PORT"
  printf 'PORT=%s\n' "$PORT"
  cat <<'RUN'
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
OUT="$HOME/Documents/RAM transcripts"
LOG="$HOME/Library/Logs/RAM.log"

up() { curl -s -o /dev/null --max-time 1 "$URL/"; }

if ! up; then
  mkdir -p "$OUT"
  nohup "$PY" "$RES/ram_app.py" --no-browser --port "$PORT" --outdir "$OUT" >> "$LOG" 2>&1 &
  for _ in $(seq 1 60); do up && break; sleep 0.1; done
fi
if ! up; then
  osascript -e 'display alert "RAM did not start" message "See ~/Library/Logs/RAM.log for the cause."'
  exit 1
fi

# Chrome can show the page in a separate window without browser controls.
if [ -d "/Applications/Google Chrome.app" ]; then
  open -na "Google Chrome" --args --app="$URL"
else
  open "$URL"
fi
RUN
} > "$LAUNCHER"
chmod +x "$LAUNCHER"

touch "$APP"
echo "Installed: $APP"
echo "Open RAM with Spotlight or from the Applications folder in your home folder."
