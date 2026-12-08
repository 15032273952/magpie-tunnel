#!/bin/sh
# 重新生成自包含的「Magpie 隧道.app」。
#
# 改完 magpie_tunnel_mac.py / magpie_tunnel_app.py / bin/launcher.c 之后跑一次：
#     sh build_app.sh
#
# 产物是 Contents/Resources 里带着脚本和 cloudflared 的 .app，
# 可以单独拖到 /Applications 或别的目录，双击即用，不再依赖工作区里的同级文件。
set -eu
cd "$(dirname "$0")"

APP="Magpie 隧道.app"
RES="$APP/Contents/Resources"
MACOS="$APP/Contents/MacOS"

if [ ! -f "$APP/Contents/Info.plist" ]; then
  echo "找不到 $APP/Contents/Info.plist，请在工作区根目录运行。" >&2
  exit 1
fi

mkdir -p "$RES/bin" "$MACOS"

echo "==> 1/4 编译 launcher（universal2，Intel + Apple 芯片）"
xcrun clang -O2 -arch x86_64 -arch arm64 -mmacosx-version-min=11.0 \
  -o "$MACOS/launcher" bin/launcher.c
chmod +x "$MACOS/launcher"

echo "==> 2/4 拷脚本进 bundle"
cp magpie_tunnel_mac.py magpie_tunnel_app.py "$RES/"

echo "==> 3/4 拷 cloudflared 进 bundle"
for name in cloudflared cloudflared-arm64; do
  if [ -f "bin/$name" ]; then
    cp "bin/$name" "$RES/bin/$name"
    chmod +x "$RES/bin/$name"
  fi
done

echo "==> 4/4 签名并校验"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo
echo "完成：$APP 现在是自包含的（脚本 + cloudflared 都在 Contents/Resources 里）。"
echo "状态文件会写到 ~/Library/Application Support/magpie/tunnel-state/"
