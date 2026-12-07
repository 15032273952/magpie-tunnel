#!/usr/bin/env python3
"""magpie 临时隧道 · macOS 版

等价于原来的 Windows 版 magpie-tunnel.exe，但只用 Python 标准库：
启动 cloudflared，把本机 127.0.0.1:<端口> 映射成一个 trycloudflare.com 地址。

自检（不联网、不启动隧道）：
    python3 magpie_tunnel_mac.py --check
启动（会真的开一个公网入口，请先确认网关密钥已开启）：
    python3 magpie_tunnel_mac.py --port 8080
"""

import argparse
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

APP_VERSION = "1.1"
APP_NAME = "Magpie 隧道"

# .app 里脚本会被拷进 Contents/Resources，状态不能写在包内（/Applications
# 由 root 持有时写不进去），统一放到用户目录。
STATE_DIR = Path.home() / "Library" / "Application Support" / "magpie-tunnel"
LOCK_FILE = STATE_DIR / "lock"
SETTINGS = Path.home() / ".config" / "magpie" / "settings.json"
URL_RE = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9-]*\.trycloudflare\.com")


def _system_version():
    """本机 macOS 版本，取前两段，例如 (12, 6)。"""
    parts = platform.mac_ver()[0].split(".")
    try:
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return 0, 0


def _inspect_binary(path):
    """读文件头，返回 (架构, 最低 macOS 版本)；不是 64 位 Mach-O 就返回 (None, None)。

    只读不执行 —— 这样即使二进制跟本机不兼容，也不会让 dyld 崩溃、
    不会在 ~/Library/Logs/DiagnosticReports 里留下一堆崩溃报告。
    """
    try:
        with open(path, "rb") as f:
            data = f.read(65536)
    except OSError:
        return None, None
    if len(data) < 32:
        return None, None
    magic = int.from_bytes(data[:4], "big")
    if magic == 0xCAFEBABE:                 # universal（胖二进制）
        return "universal", None
    if magic != 0xCFFAEDFE:                 # 不是 64 位小端 Mach-O
        return None, None
    cpu = int.from_bytes(data[4:8], "little")
    arch = {0x01000007: "x86_64", 0x0100000C: "arm64"}.get(cpu)
    ncmds = int.from_bytes(data[16:20], "little")
    off = 32
    for _ in range(ncmds):
        if off + 8 > len(data):
            break
        cmd = int.from_bytes(data[off:off + 4], "little")
        size = int.from_bytes(data[off + 4:off + 8], "little")
        if size < 8:
            break
        if cmd == 0x32 and off + 16 <= len(data):        # LC_BUILD_VERSION
            v = int.from_bytes(data[off + 12:off + 16], "little")
            return arch, (v >> 16, (v >> 8) & 0xFF)
        if cmd == 0x24 and off + 12 <= len(data):        # LC_VERSION_MIN_MACOSX
            v = int.from_bytes(data[off + 8:off + 12], "little")
            return arch, (v >> 16, (v >> 8) & 0xFF)
        off += size
    return arch, None


def find_cloudflared(explicit=None, verbose=False):
    """按优先级找 cloudflared，并真的跑一次 --version 验证它能用。

    先挑和本机架构一致的那个：Apple 芯片优先 arm64 原生版，Intel 优先 x86_64。
    找不到再退回另一个（Apple 芯片装过 Rosetta 也能跑 x86_64，反之不行）。
    返回 (路径, 版本字符串)；都找不到就返回 (None, None)。
    """
    if platform.machine() == "arm64":
        native, fallback = "cloudflared-arm64", "cloudflared"
    else:
        native, fallback = "cloudflared", "cloudflared-arm64"

    # 已安装的 .app 里，二进制在 Contents/Resources/bin；源码目录里在 bin/。
    here = Path(__file__).resolve().parent
    bin_dirs = [here / "bin", here / ".." / "Resources" / "bin"]

    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    for bin_dir in bin_dirs:
        candidates += [bin_dir / native, bin_dir / fallback]
    candidates += [
        Path.home() / ".local" / "bin" / "cloudflared",
        Path("/usr/local/bin/cloudflared"),
        Path("/opt/homebrew/bin/cloudflared"),
    ]
    in_path = shutil.which("cloudflared")
    if in_path:
        candidates.append(Path(in_path))

    seen = set()
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if not path.is_file():
            if verbose:
                print("  跳过（文件不存在）:", path)
            continue
        # 先看文件头，不合格的直接跳过，绝不去执行它
        binary_arch, min_macos = _inspect_binary(path)
        if binary_arch and binary_arch != "universal" \
                and binary_arch != platform.machine():
            if verbose:
                print("  跳过（架构是 %s，本机是 %s）:"
                      % (binary_arch, platform.machine()), path)
            continue
        if min_macos and min_macos > _system_version():
            need = "%d.%d" % min_macos
            have = "%d.%d" % _system_version()
            if verbose:
                print("  跳过（要求 macOS %s，本机只有 %s）:" % (need, have), path)
            continue
        try:
            result = subprocess.run(
                [str(path), "--version"],
                capture_output=True, text=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if verbose:
                print("  跳过（无法执行:", type(exc).__name__, "）:", path)
            continue
        if result.returncode != 0:
            if verbose:
                why = (result.stdout + result.stderr).strip().splitlines()
                print("  跳过（退出码 %d）:" % result.returncode, path,
                      "|", why[0] if why else "")
            continue
        version = (result.stdout + result.stderr).strip().splitlines()[0]
        if verbose:
            print("  可用:", path, "|", version)
        return str(path), version          # 候选已按优劣排序，第一个能用就用
    return None, None


def read_port_from_settings():
    """magpie 的 settings.json 里如果写了 port 就用它，否则返回 None。"""
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    port = data.get("port")
    if isinstance(port, int) and 1 <= port <= 65535:
        return port
    return None


def pid_is_alive(pid):
    """os.kill(pid, 0) 不发送信号，只问『这个进程还在吗』。"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def port_is_open(port, timeout=0.4):
    """本机端口上有没有服务在监听。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def lock_holder():
    """返回占用锁的 (pid, 模式)；锁不存在或已过期返回 (None, None)。"""
    try:
        first = LOCK_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, None
    try:
        pid = int(first[0])
    except (IndexError, ValueError):
        return None, None
    if pid_is_alive(pid):
        mode = first[1] if len(first) > 1 else "?"
        return pid, mode
    return None, None


def acquire_lock(mode):
    """O_CREAT|O_EXCL 建锁，跨进程互斥（GUI 和命令行共用）。

    返回 (是否拿到, 占用者 pid)。发现残留锁会先清掉再抢一次。
    """
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            pid, _mode = lock_holder()
            if pid:
                return False, pid
            LOCK_FILE.unlink(missing_ok=True)      # 过期锁
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("%d\n%s\n" % (os.getpid(), mode))
        return True, None
    return False, None


def release_lock():
    LOCK_FILE.unlink(missing_ok=True)


def save_state(pid, url, port, cloudflared):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "url.txt").write_text(url, encoding="utf-8")
    (STATE_DIR / "state.json").write_text(json.dumps({
        "pid": pid,
        "url": url,
        "port": port,
        "cloudflared": cloudflared,
        "startedAt": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_state():
    for name in ("url.txt", "state.json"):
        (STATE_DIR / name).unlink(missing_ok=True)


def check_only(args):
    """只体检环境：不联网、不启动隧道、不改任何文件。"""
    print("[环境自检]")
    print("  程序版本   :", APP_VERSION)
    print("  本机架构   :", platform.machine(), "| 系统", platform.mac_ver()[0])
    cf, version = find_cloudflared(args.cloudflared, verbose=True)
    print("\n  最终选用   :", cf or "无")
    print("  版本       :", version or "无")
    print("  Python     :", sys.version.split()[0])
    print("  配置端口   :", read_port_from_settings()
          or "settings.json 里没有 port，启动时请用 --port 指定")
    print("  状态目录   :", STATE_DIR)
    pid, mode = lock_holder()
    if pid:
        print("  当前占用   : PID %s（%s 模式）" % (pid, mode))
    else:
        print("  当前占用   : 无")
    state = STATE_DIR / "state.json"
    if state.is_file():
        try:
            old = json.loads(state.read_text(encoding="utf-8"))
            alive = pid_is_alive(old.get("pid"))
            print("  遗留隧道   : PID %s %s" % (old.get("pid"), "仍在运行" if alive else "已结束"))
        except (OSError, ValueError):
            pass
    print("\n自检完成，没有联网，也没有启动隧道。")
    return 0 if cf else 1


def _sigterm(_signum, _frame):
    """SIGTERM 也按 Ctrl+C 处理，保证 finally 里的清理能跑。"""
    raise KeyboardInterrupt


def run(args):
    cf, version = find_cloudflared(args.cloudflared)
    if not cf:
        print("找不到能运行的 cloudflared，先跑一次 --check 看原因。", file=sys.stderr)
        return 1

    port = args.port if args.port is not None else read_port_from_settings()
    if port is None:
        print("请指定端口，例如：python3 magpie_tunnel_mac.py --port 8080",
              file=sys.stderr)
        return 2

    ok, holder = acquire_lock("cli")
    if not ok:
        print("已有隧道在运行（PID %s）。请先停掉它再启动。" % holder,
              file=sys.stderr)
        return 3

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        signal.signal(signal.SIGTERM, _sigterm)
    except (ValueError, OSError):
        pass

    if not port_is_open(port):
        print("提醒        : 本机 127.0.0.1:%d 现在没有服务在监听，"
              "隧道地址会返回 502，等服务起来就好。" % port)

    cmd = [cf, "tunnel", "--url", "http://127.0.0.1:%d" % port,
           "--no-autoupdate"]

    print("cloudflared :", version)
    print("命令        :", " ".join(cmd))
    print("安全提醒    : 地址是公开的！请先在 magpie 里开启网关密钥。")
    print("停止        : 按 Ctrl+C\n")

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
    )

    timer = None
    if args.minutes:
        timer = threading.Timer(args.minutes * 60, proc.terminate)
        timer.daemon = True
        timer.start()

    log_file = STATE_DIR / "cloudflared.log"
    found_url = None
    try:
        with log_file.open("a", encoding="utf-8") as log:
            for line in proc.stdout:
                log.write(line)
                log.flush()
                if found_url is None:
                    match = URL_RE.search(line)
                    if match:
                        found_url = match.group(0)
                        save_state(proc.pid, found_url, port, cf)
                        print("公网地址    :", found_url)
                        print("OpenAI      :", found_url + "/v1")
                        print("Anthropic   :", found_url)
                        print("已写入      :", STATE_DIR / "url.txt", "\n")
                else:
                    sys.stdout.write(line)
    except KeyboardInterrupt:
        print("\n正在停止隧道…")
    finally:
        if timer:
            timer.cancel()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        clear_state()
        release_lock()
        print("隧道已关闭，本机端口不再对外暴露。")
    if found_url is None:
        print("\n没有拿到公网地址（退出码 %s），日志末尾：" % proc.returncode)
        try:
            for line in log_file.read_text(encoding="utf-8").splitlines()[-12:]:
                print("   ", line)
        except OSError:
            pass
        return 4
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="magpie 临时隧道（macOS 版，等价原 Windows exe 的功能）")
    parser.add_argument("--port", type=int, help="本机服务端口，例如 8080")
    parser.add_argument("--minutes", type=float,
                        help="运行多少分钟后自动停止（不填就一直开到 Ctrl+C）")
    parser.add_argument("--cloudflared", help="手动指定 cloudflared 的路径")
    parser.add_argument("--check", action="store_true",
                        help="只检查环境，不联网、不启动隧道")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + APP_VERSION)
    args = parser.parse_args()
    if args.check:
        return check_only(args)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
