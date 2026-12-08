#!/usr/bin/env python3
"""magpie 临时隧道 · macOS 桌面版（免安装，双击即用）

双击工作区里的「Magpie 隧道.app」即可打开。
也可以直接用系统 Python 跑：
    /usr/bin/python3 magpie_tunnel_app.py

只用标准库：tkinter 画界面，subprocess 起 cloudflared。
真正的隧道逻辑在 magpie_tunnel_mac.Tunnel 里，命令行和桌面版共用一份。
"""

import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError:
    # 没有 tkinter 时界面画不出来，只能用系统弹窗告诉用户
    subprocess.run([
        "osascript", "-e",
        'display alert "缺少 tkinter" message "当前 Python 没带 tkinter。'
        '装一个 python.org 版 Python 3 再双击本应用即可。"'
    ])
    raise SystemExit(1)

# .app 启动时工作目录是 "/"，所以先把脚本所在目录塞进模块搜索路径
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from magpie_tunnel_mac import (  # noqa: E402
    Tunnel,
    TunnelError,
    gateway_key_enabled,
    last_minutes,
    last_port,
    port_is_listening,
    read_port_from_settings,
    remember,
    state_dir,
)

REFRESH_MS = 120          # 界面每 120 毫秒看一次后台消息
LOG_MAX_LINES = 2000      # 日志框最多留这么多行，长时间运行不涨内存

PALETTES = {
    "light": {
        "BG": "#f4f5f7", "INK": "#1f2328", "MUTED": "#6b7280",
        "GREEN": "#0f7b4f", "AMBER": "#9a6b00", "RED": "#b3261e",
        "LOG_BG": "#0f1720", "LOG_FG": "#d6e2ee",
    },
    "dark": {
        "BG": "#1e2126", "INK": "#e6edf3", "MUTED": "#9aa4b2",
        "GREEN": "#3fb27f", "AMBER": "#e0a33a", "RED": "#f0766b",
        "LOG_BG": "#0b0f14", "LOG_FG": "#d6e2ee",
    },
}


def system_is_dark():
    """系统是不是深色外观。Tk 8.5/8.6 没有外观查询接口，只能问 defaults。"""
    try:
        result = subprocess.run(
            ["defaults", "read", "-g", "AppleInterfaceStyle"],
            capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "Dark" in (result.stdout or "")


def pick_palette():
    return PALETTES["dark" if system_is_dark() else "light"]


class TunnelApp:
    def __init__(self, root):
        self.root = root
        self.tunnel = None          # 正在跑的 Tunnel
        self.pending = None         # 正在准备的 Tunnel（还没拿到锁）
        self.busy = False
        self.closing = False
        self.q = queue.Queue()
        self.url = None
        self.started_at = None
        self.auto_stopped = False
        self.pending_restart = False
        self.colors = pick_palette()

        minutes = last_minutes()
        self.port = tk.StringVar(
            value=str(read_port_from_settings() or last_port() or 8080))
        self.auto_stop = tk.StringVar(
            value=("%g" % minutes) if minutes is not None else "0")
        self.status = tk.StringVar(value="● 未运行")
        self.elapsed = tk.StringVar(value="")
        self.url_text = tk.StringVar(value="")
        self.openai_text = tk.StringVar(value="")
        self.anthropic_text = tk.StringVar(value="")

        self.build()
        self.root.after(REFRESH_MS, self.poll)

    # ---------- 界面 ----------
    def build(self):
        c = self.colors
        self.root.configure(bg=c["BG"])
        # aqua 主题下 ttk 控件默认跟系统走；深色模式要显式把底色和字色统一起来
        style = ttk.Style(self.root)
        style.configure("TFrame", background=c["BG"])
        style.configure("TLabel", background=c["BG"], foreground=c["INK"])
        style.configure("TLabelframe", background=c["BG"])
        style.configure("TLabelframe.Label", background=c["BG"], foreground=c["INK"])

        wrap = ttk.Frame(self.root, padding=16)
        wrap.pack(fill="both", expand=True)

        head = ttk.Frame(wrap)
        head.pack(fill="x")
        ttk.Label(head, text="magpie · Cloudflare 临时隧道",
                  font=("Helvetica", 15, "bold"), foreground=c["INK"]).pack(side="left")
        ttk.Label(head, textvariable=self.elapsed, foreground=c["MUTED"]).pack(side="right")

        self.lbl_status = ttk.Label(wrap, textvariable=self.status,
                                    font=("Helvetica", 13), foreground=c["MUTED"])
        self.lbl_status.pack(anchor="w", pady=(6, 12))

        addr = ttk.LabelFrame(wrap, text=" 连接信息 ", padding=12)
        addr.pack(fill="x")
        self.e_url = self._row(addr, 0, "公网地址", self.url_text, True)
        self.e_openai = self._row(addr, 1, "OpenAI /v1", self.openai_text, False)
        self.e_anthropic = self._row(addr, 2, "Anthropic", self.anthropic_text, False)

        opts = ttk.LabelFrame(wrap, text=" 选项 ", padding=12)
        opts.pack(fill="x", pady=12)
        ttk.Label(opts, text="本地端口").grid(row=0, column=0, sticky="w")
        ttk.Entry(opts, textvariable=self.port, width=8).grid(row=0, column=1, padx=(8, 24))
        ttk.Label(opts, text="自动停止").grid(row=0, column=2, sticky="w")
        ttk.Entry(opts, textvariable=self.auto_stop, width=6).grid(row=0, column=3, padx=8)
        ttk.Label(opts, text="分钟后（0 = 不自动停）",
                  foreground=c["MUTED"]).grid(row=0, column=4, sticky="w")

        btns = ttk.Frame(wrap)
        btns.pack(fill="x")
        self.btn_start = ttk.Button(btns, text="启动隧道", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(btns, text="停止", command=self.stop, state="disabled")
        self.btn_stop.pack(side="left", padx=8)
        self.btn_restart = ttk.Button(btns, text="重启", command=self.restart, state="disabled")
        self.btn_restart.pack(side="left")

        logbox = ttk.LabelFrame(wrap, text=" cloudflared 日志 ", padding=8)
        logbox.pack(fill="both", expand=True, pady=12)
        self.txt_log = tk.Text(logbox, height=12, wrap="none",
                               bg=c["LOG_BG"], fg=c["LOG_FG"],
                               insertbackground=c["LOG_FG"],
                               font=("Menlo", 11), relief="flat", padx=8, pady=6)
        scroll = ttk.Scrollbar(logbox, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=scroll.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.txt_log.configure(state="disabled")

        ttk.Label(wrap, text="地址是公开的，务必先在 magpie 中开启网关密钥。",
                  foreground=c["AMBER"]).pack(anchor="w")

    def _row(self, parent, row, label, var, primary):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        entry = ttk.Entry(parent, textvariable=var, state="readonly", width=42)
        entry.grid(row=row, column=1, sticky="we", padx=8, pady=3)
        parent.columnconfigure(1, weight=1)
        ttk.Button(parent, text="复制", width=6,
                   command=lambda: self.copy(var.get())).grid(row=row, column=2, padx=(0, 6))
        if primary:
            ttk.Button(parent, text="打开", width=6,
                       command=lambda: self.open_url()).grid(row=row, column=3)
        return entry

    # ---------- 状态 ----------
    def log(self, text):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", text.rstrip() + "\n")
        try:
            lines = int(self.txt_log.index("end-1c").split(".")[0])
            if lines > LOG_MAX_LINES:
                self.txt_log.delete("1.0", "%d.0" % (lines - LOG_MAX_LINES // 2))
        except (ValueError, tk.TclError):
            pass
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def set_status(self, text, color):
        self.status.set(text)
        self.lbl_status.configure(foreground=color)

    def set_buttons(self, running=False, preparing=False):
        if preparing:
            self.btn_start.configure(state="disabled")
            self.btn_stop.configure(state="disabled")
            self.btn_restart.configure(state="disabled")
            return
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.btn_restart.configure(state="normal" if running else "disabled")

    def _clear_address(self):
        self.url = None
        self.url_text.set("")
        self.openai_text.set("")
        self.anthropic_text.set("")

    # ---------- 动作 ----------
    def copy(self, text):
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.log("已复制: " + text)

    def open_url(self):
        if self.url:
            webbrowser.open(self.url)

    def start(self):
        if self.busy or self.tunnel is not None:
            return
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("端口不对", "端口要是 1 到 65535 之间的整数。")
            return

        # 这两项检查很快，放界面线程；找 cloudflared 慢，放后台线程
        installed, has_key = gateway_key_enabled()
        if installed and not has_key:
            if not messagebox.askokcancel(
                    "网关密钥没开",
                    "magpie 的网关密钥（lanKey）没有开启。\n"
                    "这样把服务暴露到公网，等于把额度白送给所有人。\n\n"
                    "仍然要启动吗？"):
                return
        if not port_is_listening(port):
            if not messagebox.askokcancel(
                    "端口上没有服务",
                    "本机 127.0.0.1:%d 上没有服务在监听。\n"
                    "隧道开起来访问过去也是 502。\n\n"
                    "仍然要启动吗？" % port):
                return

        self.busy = True
        self.auto_stopped = False
        self.started_at = None
        self._clear_address()
        self.set_buttons(preparing=True)
        self.set_status("● 正在准备…", self.colors["AMBER"])

        try:
            minutes = float(self.auto_stop.get() or 0)
        except ValueError:
            minutes = 0
        remember(port=port, minutes=minutes if minutes > 0 else None)

        tunnel = Tunnel(port,
                        cloudflared=os.environ.get("MAGPIE_CLOUDFLARED") or None,
                        allow_no_key=True, allow_closed_port=True)
        self.pending = tunnel
        threading.Thread(target=self._worker, args=(tunnel,), daemon=True).start()

    def _worker(self, tunnel):
        """后台线程：找 cloudflared、加锁、起进程、读输出，全部不碰界面。"""
        try:
            cmd = tunnel.open()
        except TunnelError as exc:
            self.q.put(("error", str(exc)))
            return
        except Exception as exc:                      # 兜底，别让线程静默死掉
            self.q.put(("error", "%s: %s" % (type(exc).__name__, exc)))
            return
        if self.closing:                              # 准备期间窗口已被关掉
            tunnel.close()
            return
        self.q.put(("ready", cmd))
        for line in tunnel.readout():
            self.q.put(("log", line))
        tunnel.close()
        self.q.put(("exit", tunnel))

    def stop(self):
        if self.tunnel is None:
            return
        self.log("正在停止…")
        self.set_status("● 正在停止…", self.colors["AMBER"])
        self.tunnel.request_stop("stopped")

    def restart(self):
        if self.busy:
            return
        if self.tunnel is None:
            self.start()
            return
        # 等旧进程真的退出后，由 poll() 里收到 exit 消息再拉起新的
        self.pending_restart = True
        self.stop()

    # ---------- 主线程轮询 ----------
    def poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "ready":
                    self._on_ready(payload)
                elif kind == "log":
                    self._on_log(payload)
                elif kind == "error":
                    self._on_error(payload)
                elif kind == "exit":
                    self._on_exit(payload)
        except queue.Empty:
            pass

        if self.started_at is not None and self.tunnel is not None:
            seconds = int(time.time() - self.started_at)
            self.elapsed.set("%02d:%02d:%02d" % (seconds // 3600,
                                                 seconds % 3600 // 60,
                                                 seconds % 60))
            try:
                limit = float(self.auto_stop.get() or 0)
            except ValueError:
                limit = 0
            if limit > 0 and not self.auto_stopped and seconds >= limit * 60:
                self.auto_stopped = True
                self.log("已运行满 %g 分钟，自动停止。" % limit)
                self.tunnel.request_stop("timeout")

        self.root.after(REFRESH_MS, self.poll)

    def _on_ready(self, cmd):
        tunnel, self.pending = self.pending, None
        self.busy = False
        if tunnel is None:
            return
        self.tunnel = tunnel
        self.started_at = time.time()
        for note in tunnel.notes:
            self.log("注意: " + note)
        self.log("$ " + " ".join(cmd))
        self.log("cloudflared: " + (tunnel.version or ""))
        self.set_buttons(running=True)
        self.set_status("● 正在连接 Cloudflare…", self.colors["AMBER"])

    def _on_log(self, line):
        self.log(line)
        tunnel = self.tunnel
        if tunnel is None or self.url is not None or tunnel.url is None:
            return
        self.url = tunnel.url
        self.url_text.set(self.url)
        self.openai_text.set(self.url + "/v1")
        self.anthropic_text.set(self.url)
        self.set_status("● 隧道运行中", self.colors["GREEN"])
        self.log("已写入: %s" % (state_dir() / "url.txt"))

    def _on_error(self, message):
        self.busy = False
        self.pending = None
        self.set_buttons()
        self.set_status("● 启动失败", self.colors["RED"])
        self.log("启动失败: " + message)
        messagebox.showerror("无法启动隧道", message)

    def _on_exit(self, tunnel):
        if tunnel is not self.tunnel:
            return
        self.tunnel = None
        self.started_at = None
        self.elapsed.set("")
        self.set_buttons()
        outcome = tunnel.outcome
        if outcome == "stopped":
            self.set_status("● 已停止", self.colors["MUTED"])
            self.log("隧道已关闭，本机端口不再对外暴露。")
        elif outcome == "timeout":
            self.set_status("● 已到时自动停止", self.colors["MUTED"])
            self.log("已到时自动停止，本机端口不再对外暴露。")
        elif outcome == "crashed":
            self.set_status("● 隧道异常断开（退出码 %s）" % tunnel.returncode, self.colors["RED"])
            self.log("cloudflared 自己退出了（退出码 %s），隧道已断开。" % tunnel.returncode)
        else:
            self.set_status("● 启动失败（退出码 %s）" % tunnel.returncode, self.colors["RED"])
            self.log("没拿到公网地址（退出码 %s）。" % tunnel.returncode)
        if self.pending_restart:
            self.pending_restart = False
            self.root.after(300, self.start)

    def on_close(self):
        if self.busy or (self.tunnel is not None
                         and self.tunnel.proc is not None
                         and self.tunnel.proc.poll() is None):
            if not messagebox.askokcancel("退出", "隧道还在运行，退出会关闭它。继续？"):
                return
        self.closing = True
        tunnel = self.tunnel
        if tunnel is not None:
            tunnel.request_stop("stopped")
            deadline = time.time() + 3
            while time.time() < deadline and tunnel.proc is not None \
                    and tunnel.proc.poll() is None:
                time.sleep(0.1)
            tunnel.close()
        self.root.destroy()


def main():
    self_test = "--self-test" in sys.argv
    root = tk.Tk()
    root.title("magpie 临时隧道")
    root.geometry("620x640")
    root.minsize(560, 600)
    app = TunnelApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)

    # 通过 .app 启动时进程不算"前台应用"，窗口会留在后台。
    # 先置顶抢一次焦点，250 毫秒后取消置顶，回到正常窗口层级。
    root.lift()
    root.focus_force()
    root.attributes("-topmost", True)
    root.after(250, lambda: root.attributes("-topmost", False))

    if self_test:
        root.after(900, root.destroy)
    root.mainloop()
    if self_test:
        print("UI 自检通过：窗口能创建、控件能布局、事件循环能跑。")


if __name__ == "__main__":
    main()
