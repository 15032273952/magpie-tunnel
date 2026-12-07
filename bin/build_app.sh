#!/bin/bash
# .app 构建脚本：把源码、二进制都收进 bundle，使应用可以单独拷到任何地方。
set -e

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/Magpie 隧道.app"
CONTENTS="$APP/Contents"
ICON_SRC="$ROOT/bin/AppIcon.icns"

rm -rf "$APP"
mkdir -p "$CONTENTS/MacOS" "$CONTENTS/Resources/bin"

cat > "$CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleName</key>
	<string>Magpie 隧道</string>
	<key>CFBundleDisplayName</key>
	<string>Magpie 隧道</string>
	<key>CFBundleIdentifier</key>
	<string>local.magpie.tunnel</string>
	<key>CFBundleVersion</key>
	<string>1.1</string>
	<key>CFBundleShortVersionString</key>
	<string>1.1</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleSignature</key>
	<string>????</string>
	<key>CFBundleExecutable</key>
	<string>launcher</string>
	<key>CFBundleIconFile</key>
	<string>AppIcon</string>
	<key>LSMinimumSystemVersion</key>
	<string>11.0</string>
	<key>NSHighResolutionCapable</key>
	<true/>
	<key>LSApplicationCategoryType</key>
	<string>public.app-category.developer-tools</string>
</dict>
</plist>
PLIST

cp "$ROOT/magpie_tunnel_app.py" "$ROOT/magpie_tunnel_mac.py" "$CONTENTS/Resources/"
rm -rf "$CONTENTS/Resources/__pycache__"
cp "$ROOT/bin/cloudflared" "$ROOT/bin/cloudflared-arm64" "$CONTENTS/Resources/bin/"
chmod +x "$CONTENTS/Resources/bin/"*
[ -f "$ICON_SRC" ] && cp "$ICON_SRC" "$CONTENTS/Resources/"

clang -O2 -arch x86_64 -arch arm64 -mmacosx-version-min=11.0 \
    -o "$CONTENTS/MacOS/launcher" "$ROOT/bin/launcher.c"

codesign --force --deep --sign - "$APP"
echo "built: $APP"
