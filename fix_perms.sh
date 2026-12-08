#!/bin/sh
# 修复权限：复制 / 解压 / 网盘同步之后，工作区里的文件常常变成 666（没有执行位），
# 于是「Magpie 隧道.app」双击毫无反应、cloudflared 也跑不起来。跑一次这个脚本就好：
#     sh fix_perms.sh
set -eu
cd "$(dirname "$0")"

APP="Magpie 隧道.app"

echo "==> 去掉全员可写"
chmod -R go-w . 2>/dev/null || true

echo "==> 补回执行位"
[ -f "$APP/Contents/MacOS/launcher" ] && chmod +x "$APP/Contents/MacOS/launcher"
for f in bin/cloudflared bin/cloudflared-arm64 \
         "$APP/Contents/Resources/bin/cloudflared" \
         "$APP/Contents/Resources/bin/cloudflared-arm64"; do
  [ -f "$f" ] && chmod +x "$f"
done
for f in build_app.sh fix_perms.sh; do
  [ -f "$f" ] && chmod +x "$f"
done

echo "==> 签名校验"
if [ -d "$APP" ]; then
  if codesign --verify --deep --strict "$APP" 2>/dev/null; then
    echo "签名 OK"
  else
    echo "签名失效，重新 ad-hoc 签名"
    codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
    codesign --verify --deep --strict "$APP" && echo "签名 OK"
  fi
fi

echo
echo "权限已修好。现在可以双击 ${APP}，或跑 python3 magpie_tunnel_mac.py --check。"
