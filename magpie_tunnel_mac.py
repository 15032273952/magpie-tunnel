#!/usr/bin/env python3
"""magpie 临时隧道 · macOS 版

等价于原来的 Windows 版 magpie-tunnel.exe，但只用 Python 标准库：
启动 cloudflared，把本机 127.0.0.1:<端口> 映射成一个 trycloudflare.com 地址。

自检（不联网、不启动隧道）：
    python3 magpie_tunnel_mac.py --check
启动（会真的开一个公网入口，请先确认网关密钥已开启）：
    python3 magpie_tunnel_mac.py --port 8080

退出码：
    0  正常结束（Ctrl+C 手动停，或 --minutes 到时自动停）
    1  找不到能运行的 cloudflared
    2  端口没指定或非法
    3  已有隧道在运行（单实例锁）
    4  没拿到公网地址（cloudflared 起不来，或启动途中被取消）
    5  拿到地址后隧道异常断开
    6  本机端口没有服务在监听（加 --force 跳过）
    7  magpie 网关密钥没开（加 --allow-no-key 跳过）
"""

import argparse
import fcntl
import json
import os
import platform
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = Path.home() / ".config" / "magpie" / "settings.json"
URL_RE = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9-]*\.trycloudflare\.com")

# 退出码（命令行和桌面版共用，桌面版只看文字）
EXIT_NO_CLOUDFLARED = 1
EXIT_BAD_PORT = 2
EXIT_ALREADY_RUNNING = 3
EXIT_NO_URL = 4
EXIT_CRASHED = 5
EXIT_PORT_CLOSED = 6
EXIT_KEY_MISSING = 7

LOG_LIMIT = 2 * 1024 * 1024      # cloudflared.log 超过 2 MB 就滚成 .1


class TunnelError(Exception):
    """带退出码的启动失败。code 与命令行退出码一致。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _inside_app_bundle():
    """脚本是不是被打包在某个 .app 里（那样就不能往 bundle 里写状态文件）。"""
    for parent in HERE.parents:
        if parent.suffix == ".app":
            return True
    return False


def _writable(path):
    """path 本身或它第一个存在的祖先目录能不能写。"""
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return os.access(str(probe), os.W_OK)


def state_dir(create=False):
    """状态目录。

    - 普通脚本：工作区下的 tunnel-state/
    - 被打进 .app：~/Library/Application Support/magpie/tunnel-state
      （bundle 可能被拖到 /Applications，那里不该、也常常不能写）
    - 都不可写：退到临时目录
    - 环境变量 MAGPIE_STATE_DIR 可以强制指定（测试用）
    """
    override = os.environ.get("MAGPIE_STATE_DIR")
    if override:
        target = Path(override)
        if create:
            target.mkdir(parents=True, exist_ok=True)
        return target
    if _inside_app_bundle():
        primary = (Path.home() / "Library" / "Application Support" / "magpie"
                   / "tunnel-state")
    else:
        primary = HERE / "tunnel-state"
    fallback = Path(tempfile.gettempdir()) / "magpie-tunnel-state"
    target = primary
    if create:
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError:
            target = fallback
            target.mkdir(parents=True, exist_ok=True)
    elif not _writable(target):
        target = fallback
    return target


def _prefs_path():
    return (Path.home() / "Library" / "Application Support" / "magpie"
            / "tunnel-prefs.json")


def read_prefs():
    """上次记下来的端口 / 自动停止分钟数。读不到就当空的。"""
    try:
        data = json.loads(_prefs_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def remember(port=None, minutes=None):
    """把端口和自动停止分钟数记下来，下次不用重填。写失败就算了。"""
    data = read_prefs()
    if port is not None:
        data["port"] = port
    if minutes is not None:
        data["minutes"] = minutes
    path = _prefs_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    except OSError:
        pass


def last_port():
    port = read_prefs().get("port")
    return port if isinstance(port, int) and 1 <= port <= 65535 else None


def last_minutes():
    minutes = read_prefs().get("minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        return None
    return minutes if minutes >= 0 else None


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

    传了 explicit 就只认它 —— 手动指定的路径不可用时报错，
    而不是悄悄换成 bin/ 里那个（否则你以为在用 A，实际开的是 B）。
    """
    if platform.machine() == "arm64":
        native, fallback = "cloudflared-arm64", "cloudflared"
    else:
        native, fallback = "cloudflared", "cloudflared-arm64"

    if explicit:
        candidates = [Path(explicit)]
    else:
        candidates = [
            HERE / "bin" / native,
            HERE / "bin" / fallback,
            Path.home() / ".local" / "bin" / "cloudflared",
            Path("/usr/local/bin/cloudflared"),
            Path("/opt/homebrew/bin/cloudflared"),
        ]
        in_path = shutil.which("cloudflared")
        if in_path:
            candidates.append(Path(in_path))

    seen = set()
    chosen = None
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
            if verbose:
                print("  跳过（要求 macOS %d.%d，本机只有 %d.%d）:"
                      % (min_macos + _system_version()), path)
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
        lines = (result.stdout + result.stderr).strip().splitlines()
        version = lines[0] if lines else "版本未知"
        if verbose:
            print("  可用:", path, "|", version)
        if chosen is None:
            chosen = (str(path), version)
    return chosen or (None, None)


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


def gateway_key_enabled():
    """magpie 的网关密钥开没开。返回 (是否装了 magpie, lanKey 是否有值)。

    没有网关密钥就把 magpie 暴露到公网，等于把 LLM 额度白送给所有人。
    """
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, False
    key = data.get("lanKey")
    return True, isinstance(key, str) and key.strip() != ""


def port_is_listening(port):
    """本机 127.0.0.1:<port> 上有没有服务在听。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def pid_is_alive(pid):
    """os.kill(pid, 0) 不发送信号，只问『这个进程还在吗』。"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True            # 进程在，只是别人的
    except OSError:
        return False


def process_matches(pid, pattern):
    """PID 还在，且命令行里含 pattern。查不到就当它不在 —— 宁可漏杀，绝不乱杀。"""
    if not pid_is_alive(pid):
        return False
    try:
        result = subprocess.run(
            ["pgrep", "-f", re.escape(pattern)],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is not None and result.returncode == 0:
        pids = set()
        for token in result.stdout.split():
            if token.isdigit():
                pids.add(int(token))
        return pid in pids
    try:
        result = subprocess.run(
            ["ps", "-o", "command=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and pattern in result.stdout


def kill_process(pid, grace=3.0):
    """先 SIGTERM 给体面退出，3 秒还不走再 SIGKILL。"""
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.time() + grace
    while time.time() < deadline:
        if not pid_is_alive(pid):
            return
        time.sleep(0.2)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def rotate_log(path):
    """cloudflared.log 太大就滚成 cloudflared.log.1，只留一份。"""
    try:
        if path.is_file() and path.stat().st_size > LOG_LIMIT:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


def build_command(cloudflared, port):
    return [cloudflared, "tunnel", "--url", "http://127.0.0.1:%d" % port,
            "--no-autoupdate"]


class Tunnel:
    """一条隧道的一生：加锁 → 体检 → 起 cloudflared → 读输出 → 收尾。

    命令行和桌面版共用这一份，行为不会再两边走样。
    """

    def __init__(self, port, cloudflared=None, minutes=None,
                 allow_no_key=False, allow_closed_port=False, log_to_file=True):
        self.port = port
        self.cloudflared_arg = cloudflared
        self.minutes = minutes
        self.allow_no_key = allow_no_key
        self.allow_closed_port = allow_closed_port
        self.log_to_file = log_to_file

        self.proc = None
        self.cloudflared = None
        self.version = None
        self.url = None
        self.outcome = None        # stopped / timeout / aborted / failed / crashed
        self.returncode = None
        self.notes = []            # 启动过程中值得告诉用户的事

        self._lock_fd = None
        self._q = queue.Queue()
        self._reader = None
        self._timer = None
        self._stop_reason = None
        self._close_lock = threading.Lock()
        self._closed = False
        self._log_file = None
        self._log_path = None

    # ---------- 启动 ----------
    def open(self):
        """做完所有前置检查并拉起 cloudflared。失败抛 TunnelError（带退出码）。"""
        cf, version = find_cloudflared(self.cloudflared_arg)
        if not cf:
            raise TunnelError(EXIT_NO_CLOUDFLARED,
                              "找不到能运行的 cloudflared，先跑一次 --check 看原因。")
        self.cloudflared, self.version = cf, version

        directory = state_dir(create=True)
        self._lock_fd = os.open(str(directory / "lock"),
                                os.O_RDWR | os.O_CREAT, 0o644)
        try:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise TunnelError(EXIT_ALREADY_RUNNING,
                                  "已有隧道在运行（可能是另一个窗口或命令行）。"
                                  "请先停掉它再启动。")
            self._clean_stale(directory)
            self._check_gateway_key()
            self._check_port()
            cmd = build_command(cf, self.port)
            try:
                self.proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1,
                )
            except OSError as exc:
                raise TunnelError(EXIT_NO_CLOUDFLARED,
                                  "启动 cloudflared 失败：%s" % exc)
        except BaseException:
            self._release_lock()
            raise

        self._write_state()
        if self.log_to_file:
            self._log_path = directory / "cloudflared.log"
            rotate_log(self._log_path)
            try:
                self._log_file = self._log_path.open("a", encoding="utf-8")
            except OSError:
                self._log_file = None
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()
        if self.minutes:
            self._timer = threading.Timer(self.minutes * 60,
                                          self.request_stop, args=("timeout",))
            self._timer.daemon = True
            self._timer.start()
        return cmd

    def _check_gateway_key(self):
        installed, has_key = gateway_key_enabled()
        if installed and not has_key and not self.allow_no_key:
            raise TunnelError(
                EXIT_KEY_MISSING,
                "magpie 的网关密钥（lanKey）没有开启，"
                "这样暴露到公网等于把额度白送。\n"
                "请先在 magpie 里开启网关密钥；"
                "确实要裸奔就加 --allow-no-key。")

    def _check_port(self):
        if not self.allow_closed_port and not port_is_listening(self.port):
            raise TunnelError(
                EXIT_PORT_CLOSED,
                "本机 127.0.0.1:%d 上没有服务在监听，隧道开起来也是 502。\n"
                "请先启动 magpie（或改用正确的 --port）；"
                "确实要开就加 --force。" % self.port)

    def _clean_stale(self, directory):
        """拿到锁说明没有别的实例活着，上次留下的 state.json 一定是死的。"""
        state = directory / "state.json"
        try:
            old = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        child = old.get("pid")
        cf = old.get("cloudflared")
        port = old.get("port")
        if isinstance(child, int) and cf and port:
            pattern = "%s tunnel --url http://127.0.0.1:%s" % (cf, port)
            if process_matches(child, pattern):
                kill_process(child)
                self.notes.append(
                    "发现上次遗留的隧道进程 PID %d（端口 %s），已终止。" % (child, port))
        for name in ("state.json", "url.txt"):
            (directory / name).unlink(missing_ok=True)

    def _write_state(self):
        directory = state_dir()
        data = {
            "pid": self.proc.pid,
            "ownerPid": os.getpid(),
            "url": self.url,
            "port": self.port,
            "cloudflared": self.cloudflared,
            "startedAt": datetime.now().isoformat(timespec="seconds"),
        }
        try:
            (directory / "state.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            if self.url:
                (directory / "url.txt").write_text(self.url, encoding="utf-8")
        except OSError:
            pass

    # ---------- 运行 ----------
    def _pump(self):
        try:
            for line in self.proc.stdout:
                self._q.put(line)
        except (ValueError, OSError):
            pass                      # 管道被收尾关掉了，正常
        finally:
            self._q.put(None)

    def readout(self):
        """逐行产出 cloudflared 输出；进程一退出就结束，不等管道 EOF。

        （cloudflared 的子进程可能一直占着管道写端，等 EOF 会永远卡住。）
        """
        ended = False
        while True:
            if not ended and self.proc.poll() is not None:
                ended = True
                self._reader.join(timeout=1.0)
            try:
                line = self._q.get_nowait() if ended else self._q.get(timeout=0.2)
            except queue.Empty:
                if ended:
                    return
                continue
            if line is None:
                if ended:
                    return
                continue
            self._record(line)
            yield line

    def _record(self, line):
        if self._log_file is not None:
            try:
                self._log_file.write(line)
                self._log_file.flush()
            except (OSError, ValueError):
                pass
        if self.url is None:
            match = URL_RE.search(line)
            if match:
                self.url = match.group(0)
                self._write_state()

    def request_stop(self, reason="stopped"):
        """可以在任意线程调用。reason: stopped（手动）/ timeout（到时）。"""
        if self._stop_reason is None:
            self._stop_reason = reason
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    # ---------- 收尾 ----------
    def close(self):
        """停掉 cloudflared、清状态、放锁。可重复调用。返回 outcome。"""
        with self._close_lock:
            if self._closed:
                return self.outcome
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
            proc = self.proc
            if proc is not None:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                    except OSError:
                        pass
                self.returncode = proc.poll()
                if self._reader is not None:
                    self._reader.join(timeout=0.5)
                    # 读线程还卡在管道上（子进程占着写端）就先别关，免得它炸
                    if not self._reader.is_alive() and proc.stdout is not None:
                        try:
                            proc.stdout.close()
                        except OSError:
                            pass
            if self._log_file is not None:
                try:
                    self._log_file.close()
                except OSError:
                    pass
                self._log_file = None
            self.outcome = self._classify()
            directory = state_dir()
            for name in ("url.txt", "state.json"):
                (directory / name).unlink(missing_ok=True)
            self._release_lock()
            return self.outcome

    def _classify(self):
        reason = self._stop_reason
        if reason == "timeout":
            return "timeout" if self.url else "failed"
        if reason == "stopped":
            return "stopped" if self.url else "aborted"
        return "crashed" if self.url else "failed"

    def _release_lock(self):
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None


def check_only(args):
    """只体检环境：不联网、不启动隧道、不改任何文件。"""
    print("[环境自检]")
    print("  本机架构   :", platform.machine(), "| 系统", platform.mac_ver()[0])
    cf, version = find_cloudflared(args.cloudflared, verbose=True)
    print("\n  最终选用   :", cf or "无")
    print("  版本       :", version or "无")
    print("  Python     :", sys.version.split()[0])
    print("  配置端口   :", read_port_from_settings()
          or last_port()
          or "settings.json 和上次记录里都没有 port，启动时请用 --port 指定")
    installed, has_key = gateway_key_enabled()
    if not installed:
        print("  网关密钥   : 没找到 magpie 的 settings.json")
    else:
        print("  网关密钥   :", "已开启" if has_key else "未开启（别裸奔到公网）")
    directory = state_dir()
    print("  状态目录   :", directory)
    state = directory / "state.json"
    if state.is_file():
        try:
            old = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        pid = old.get("pid")
        if pid_is_alive(pid):
            pattern = "%s tunnel --url http://127.0.0.1:%s" % (
                old.get("cloudflared"), old.get("port"))
            if process_matches(pid, pattern):
                print("  遗留隧道   : PID %s 仍在运行（孤儿，下次启动会自动清掉）" % pid)
            else:
                print("  遗留隧道   : PID %s 被别的进程占用了，状态文件是旧的" % pid)
        else:
            print("  遗留隧道   : PID %s 已结束" % pid)
    print("\n自检完成，没有联网，也没有启动隧道。")
    return 0 if cf else 1


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def run(args):
    # 端口回退链：命令行 → magpie 的 settings.json → 上次用过的端口
    port = args.port
    if port is None:
        port = read_port_from_settings()
    if port is None:
        port = last_port()
    if not isinstance(port, int) or not 1 <= port <= 65535:
        print("请指定 1–65535 之间的端口，例如："
              "python3 magpie_tunnel_mac.py --port 8080", file=sys.stderr)
        return EXIT_BAD_PORT
    if args.minutes is not None and args.minutes <= 0:
        print("--minutes 要大于 0（不填就是一直开到 Ctrl+C）。", file=sys.stderr)
        return EXIT_BAD_PORT

    # kill / 终端被关掉时也要走收尾，别把公网入口和状态文件留在外面
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            signal.signal(sig, _raise_interrupt)
        except (ValueError, OSError):
            pass

    tunnel = Tunnel(port, cloudflared=args.cloudflared, minutes=args.minutes,
                    allow_no_key=args.allow_no_key,
                    allow_closed_port=args.force)
    try:
        cmd = tunnel.open()
    except TunnelError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code

    remember(port=port, minutes=args.minutes)
    for note in tunnel.notes:
        print("注意        :", note)
    print("cloudflared :", tunnel.version)
    print("命令        :", " ".join(cmd))
    print("安全提醒    : 地址是公开的！请先在 magpie 里开启网关密钥。")
    print("停止        : 按 Ctrl+C\n")

    try:
        for line in tunnel.readout():
            if tunnel.url is None:
                if URL_RE.search(line):
                    print("公网地址    :", tunnel.url)
                    print("OpenAI      :", tunnel.url + "/v1")
                    print("Anthropic   :", tunnel.url)
                    print("已写入      :", state_dir() / "url.txt", "\n")
            else:
                sys.stdout.write(line)
    except KeyboardInterrupt:
        print("\n正在停止隧道…")
        tunnel.request_stop("stopped")
    finally:
        outcome = tunnel.close()

    if outcome == "crashed":
        print("\n隧道异常断开（cloudflared 退出码 %s），本机端口已不再对外暴露。"
              % tunnel.returncode)
        return EXIT_CRASHED
    if outcome in ("failed", "aborted"):
        print("\n没有拿到公网地址（退出码 %s），日志末尾：" % tunnel.returncode)
        log_path = state_dir() / "cloudflared.log"
        try:
            for line in log_path.read_text(encoding="utf-8").splitlines()[-12:]:
                print("   ", line)
        except OSError:
            pass
        return EXIT_NO_URL
    if outcome == "timeout":
        print("已运行满 %g 分钟，自动停止。" % args.minutes)
    print("隧道已关闭，本机端口不再对外暴露。")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="magpie 临时隧道（macOS 版，等价原 Windows exe 的功能）")
    parser.add_argument("--port", type=int, help="本机服务端口，例如 8080")
    parser.add_argument("--minutes", type=float,
                        help="运行多少分钟后自动停止（不填就一直开到 Ctrl+C）")
    parser.add_argument("--cloudflared", help="手动指定 cloudflared 的路径")
    parser.add_argument("--allow-no-key", action="store_true",
                        help="网关密钥没开也照样启动（不建议）")
    parser.add_argument("--force", action="store_true",
                        help="本机端口没有服务在监听也照样启动")
    parser.add_argument("--check", action="store_true",
                        help="只检查环境，不联网、不启动隧道")
    args = parser.parse_args()
    if args.check:
        return check_only(args)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
