# Magpie 隧道（macOS 版）

把本机 `127.0.0.1:<端口>`（一般是 magpie 的网关）通过 Cloudflare quick tunnel
临时映射成一个 `https://*.trycloudflare.com` 地址，给 OpenAI `/v1`、Anthropic 这类客户端用。
源自 Windows 版 `magpie-tunnel.exe` 的等价复刻。只依赖 Python 标准库 + `cloudflared` 二进制，
没有第三方包；`.app` 自包含，可单独拷贝运行。

> ⚠️ **地址是公开的。** 启动前务必确认 magpie 的网关密钥（`settings.json` 里的 `lanKey`）已开启，
> 否则等于把 LLM 额度白送给所有人。程序启动前会自动检查这一点。

## 下载安装

到 [Releases](../../releases) 下载 `magpie-tunnel-1.1.dmg` 或 `.pkg`，按
`packaging/安装说明.txt` 操作。应用为 ad-hoc 签名、未公证，首次打开需右键「打开」，
或执行 `xattr -dr com.apple.quarantine "/Applications/Magpie 隧道.app"`。
也可以直接从源码构建（见下文「构建」）。

## 三种用法

| 方式 | 做法 |
|---|---|
| 桌面版 | 双击 `Magpie 隧道.app`（自包含，可单独拖到 `/Applications`） |
| 命令行 | `python3 magpie_tunnel_mac.py --port 8080` |
| 只体检 | `python3 magpie_tunnel_mac.py --check`（不联网、不开隧道、不改文件） |

命令行常用参数：

```
--port N          本机端口；不给就依次用 settings.json 的 port、上次用过的端口
--minutes M       运行 M 分钟后自动停止（不填一直开到 Ctrl+C）
--check           只体检环境
--cloudflared P   手动指定 cloudflared 路径（指定后不再回退到 bin/ 里的）
--force           本机端口没有服务在监听也照开
--allow-no-key    网关密钥没开也照开（不建议）
```

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 正常结束（Ctrl+C，或 `--minutes` 到时） |
| 1 | 找不到能运行的 cloudflared |
| 2 | 端口没指定或非法 |
| 3 | 已有隧道在运行（单实例锁，命令行和桌面版互斥） |
| 4 | 没拿到公网地址 |
| 5 | 拿到地址后隧道异常断开 |
| 6 | 本机端口没有服务在监听（`--force` 跳过） |
| 7 | magpie 网关密钥没开（`--allow-no-key` 跳过） |

## 目录

```
magpie_tunnel_mac.py     核心：找 cloudflared、加锁、起停、状态文件、Tunnel 类
magpie_tunnel_app.py     桌面版界面（tkinter），逻辑全部复用 Tunnel
bin/launcher.c           .app 的 Mach-O 启动器源码（universal2，LaunchServices 不认 shell 脚本）
bin/cloudflared          x86_64 / Intel 版 cloudflared 2025.4.0（minos 10.13）
bin/cloudflared-arm64    arm64 / Apple 芯片版 cloudflared 2026.12.0（minos 15.0）
bin/AppIcon.icns         应用图标
bin/archive/             留档的旧版二进制，需要回退时从这里拷回 bin/
bin/build_app.sh         1.1 版打包脚本：构建到 dist/，配合下面 DMG/PKG 流程
build_app.sh             新版构建脚本：构建到工作区根目录的 .app
fix_perms.sh             复制/解压后权限丢了（666 无执行位）时修复
packaging/               PKG 分发配置与安装说明
legacy/                  1.0 版源码备份
refs/                    附带的《机房硬件定期检查表》生成脚本（与隧道工具无关）
.workbuddy-ai/memory/    逐日工作记录与排障过程
archive/                 归档区：Windows 版 exe、被 v2 取代的 build_print.py 及移动前备份
Magpie 隧道.app/         自包含应用（脚本 + cloudflared 都在 Contents/Resources 里）
tests/test_tunnel.py     离线回归测试（假 cloudflared，不联网）
```

状态与偏好文件：

- 普通脚本运行：`./tunnel-state/`（`state.json` / `url.txt` / `cloudflared.log`，停止时清理）
- 从 `.app` 运行：`~/Library/Application Support/magpie/tunnel-state/`
- 上次的端口与自动停止分钟数：`~/Library/Application Support/magpie/tunnel-prefs.json`

## 构建

```bash
sh build_app.sh      # 重新编译 launcher、拷脚本和 cloudflared 进 bundle、重签（工作区根目录）
sh fix_perms.sh      # 权限丢了或签名失效时
```

打包（在 `dist/` 内，配合 `bin/build_app.sh`）：

```bash
# DMG
mkdir -p dmg-stage && cp -R "Magpie 隧道.app" ../packaging/安装说明.txt dmg-stage/
ln -s /Applications dmg-stage/Applications
hdiutil create -volname "Magpie 隧道" -srcfolder dmg-stage -ov -format UDZO magpie-tunnel-1.1.dmg

# PKG
mkdir -p pkg-stage && cp -R "Magpie 隧道.app" pkg-stage/
pkgbuild --root pkg-stage --identifier local.magpie.tunnel --version 1.1 \
  --install-location /Applications --scripts ../packaging component.pkg
productbuild --distribution ../packaging/distribution.xml --package-path . magpie-tunnel-1.1.pkg
```

## 测试

```
/usr/bin/python3 -m unittest discover -s tests -v
```

全部用假 cloudflared 脚本跑，`HOME` 和 `MAGPIE_STATE_DIR` 都指向临时目录：
不联网、不开真隧道、不碰工作区。3.9 与 3.14 都应全绿。

## 兼容性与已知限制

- **x86_64 版锁在 2025.4.0**：那台 macOS 12.6.1 的 iMac 上，新版会
  `dyld: unknown imports format`（minos 15.0 + chained fixups，老 dyld 不认）。
- **arm64 版已升到 2026.12.0**，要求 **macOS 15+**。系统更低的 Apple 芯片机器会被
  `_inspect_binary()` 自动跳过，回退到 x86_64 版（需要装 Rosetta）。
- arm64 版 2026.12.0 的来源记录：
  `cloudflared-darwin-arm64.tgz`，sha256 `898c3fbb9660b56c1badc03e9cb978e9c503c206dc9ce611126da681de726d60`，
  代码签名 `Developer ID Application: Cloudflare Inc. (68WVV388M8)`，`codesign --verify --strict` 通过。
- 桌面版外观在启动时检测一次，系统切换深浅色后需要重开窗口。
- 只有一个隧道实例：命令行和桌面版共用同一把锁，不会同时开两个公网入口。


## 协作与拉取

```bash
git clone https://github.com/15032273952/magpie-tunnel.git
cd magpie-tunnel
python3 magpie_tunnel_mac.py --check     # 只体检环境，不联网、不开隧道
```

- 主分支 `main`；CLI 与桌面版共用同一个 `Tunnel` 类，改核心逻辑只动 `magpie_tunnel_mac.py`。
- 改完 Python 或 `bin/launcher.c` 后跑 `sh build_app.sh` 重建 `.app`，再跑 `sh fix_perms.sh` 校验权限与签名。
- 提交前跑一遍 `python3 -m unittest discover -s tests`（24 个离线用例，不联网）。
- 两个 cloudflared 二进制随仓库分发：`cloudflared` 是 x86_64/2025.4.0（兼容 macOS 12），`cloudflared-arm64` 是 arm64/2026.12.0（要求 macOS 15+）。别混用架构。
- 欢迎提 issue / PR；涉及公钥地址、密钥、凭据的内容请勿提交。

## 许可

[MIT](LICENSE)。内置的 `cloudflared` 二进制版权归 Cloudflare, Inc. 所有，按其许可证分发。
