# Magpie 隧道（macOS 版）

把本机 `127.0.0.1:<端口>` 临时映射成 `https://*.trycloudflare.com` 公网地址的
小工具，源自 Windows 版 `magpie-tunnel.exe` 的等价复刻。1.1 版起应用自包含，
可单独拷贝运行。

## 下载安装

到 [Releases](../../releases) 下载 `magpie-tunnel-1.1.dmg` 或 `.pkg`，按
`packaging/安装说明.txt` 操作。应用为 ad-hoc 签名、未公证，首次打开需右键
「打开」，或执行 `xattr -dr com.apple.quarantine "/Applications/Magpie 隧道.app"`。

## 目录

| 路径 | 说明 |
| --- | --- |
| `magpie_tunnel_mac.py` | 命令行版（探测、锁、状态、停止） |
| `magpie_tunnel_app.py` | tkinter 图形界面 |
| `bin/launcher.c` | `.app` 启动器源码（universal2） |
| `bin/cloudflared`、`bin/cloudflared-arm64` | 内置 cloudflared 2025.4.0（Intel / Apple 芯片） |
| `bin/build_app.sh` | 重新构建 `dist/Magpie 隧道.app` |
| `packaging/` | PKG 分发配置与安装说明 |
| `legacy/` | 1.0 版源码备份 |
| `refs/` | 附带的《机房硬件定期检查表》生成脚本（与隧道工具无关） |
| `.workbuddy-ai/memory/` | 逐日工作记录与排障过程 |
| `dist/` | 本地构建产物（不入库，见 Releases） |

## 构建

```bash
bash bin/build_app.sh          # 只构建 .app 到 dist/
```

打包（在 `dist/` 内）：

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

## 运行与测试

```bash
python3 magpie_tunnel_mac.py --check          # 只体检，不联网
python3 magpie_tunnel_mac.py --port 8080      # 启动隧道
python3 magpie_tunnel_app.py --self-test      # 界面自检
```

兼容性注意：

- 本机 Intel / macOS 12.6 用 `bin/cloudflared`（2025.4.0，要求 macOS 10.13）。
- `bin/cloudflared-arm64` 要求 macOS 13；低于 13 的 Apple 芯片机需要先装
  Rosetta 2 走 x86_64 版。
- `find_cloudflared()` 会先读 Mach-O 头判断架构与最低系统，再决定是否执行，
  避免不兼容的二进制在 `~/Library/Logs/DiagnosticReports` 里刷崩溃报告。
- 状态、锁、日志在 `~/Library/Application Support/magpie-tunnel/`；GUI 与命令
  行共用一把 `O_EXCL` 锁，残留锁按 PID 自动回收。

## 1.1 变更

- `.app` 自包含（脚本与二进制进 `Contents/Resources`），启动器不再依赖同目录
  脚本；状态目录移出应用包，装到 `/Applications` 也不会无写权限。
- 探测 cloudflared 不再阻塞界面线程，选中首个可用即返回。
- GUI / 命令行互斥；支持 SIGTERM 优雅停止；启动前提示端口无服务；新增
  `--version`；最低系统 11.0，启动器 universal2 并带 PATH 回退。

1.0 源码见 `legacy/`。

## 许可

[MIT](LICENSE)。内置的 `cloudflared` 二进制版权归 Cloudflare, Inc. 所有，
按其许可证分发。
