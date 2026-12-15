#!/usr/bin/env bash
# Builds ~/Desktop/AJANS.app (Start / Stop / Restart / Open Dashboard) from AJANS.applescript.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$HOME/Desktop/AJANS.app}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

rm -rf "$OUT"
osacompile -o "$OUT" "$HERE/AJANS.applescript"

# App icon: rounded gradient tile with "AJ", rendered with Pillow -> iconset -> icns.
python3 - "$WORK/icon.png" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    gd.line([(0, y), (S, y)], fill=(int(56 + (99 - 56) * t), int(189 + (102 - 189) * t), int(248 + (241 - 248) * t), 255))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([64, 64, S - 64, S - 64], radius=200, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
try:
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 400)
except Exception:
    font = ImageFont.load_default()
b = d.textbbox((0, 0), "AJ", font=font)
d.text(((S - (b[2] - b[0])) / 2 - b[0], (S - (b[3] - b[1])) / 2 - b[1] - 20), "AJ", font=font, fill=(255, 255, 255, 255))
d.ellipse([S - 300, S - 300, S - 160, S - 160], fill=(52, 211, 153, 255))
img.save(sys.argv[1])
PY

ICONSET="$WORK/AJANS.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$WORK/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) "$WORK/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$OUT/Contents/Resources/applet.icns"
# Newer macOS prefers Assets.car / CFBundleIconName over applet.icns; drop them so the custom icon wins.
rm -f "$OUT/Contents/Resources/Assets.car"
/usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$OUT/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.ajans.studio.launcher" "$OUT/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string com.ajans.studio.launcher" "$OUT/Contents/Info.plist"
# Bundle changed after osacompile signed it: re-sign ad hoc so Gatekeeper accepts the local app.
codesign --force --deep --sign - "$OUT" >/dev/null 2>&1
touch "$OUT"
echo "✅ Built $OUT"
