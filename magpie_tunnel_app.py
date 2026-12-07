#!/usr/bin/env python3
"""magpie 临时隧道 · macOS 桌面版（免安装，双击即用）

双击工作区里的「Magpie 隧道.app」即可打开。
也可以直接用系统 Python 跑：
    /usr/bin/python3 magpie_tunnel_app.py

只用标准库：tkinter 画界面，subprocess 起 cloudflared。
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
    APP_VERSION,
    URL_RE,
    acquire_lock,
    clear_state,
    find_cloudflared,
    port_is_open,
    read_port_from_settings,
    release_lock,
    save_state,
)

REFRESH_MS = 120          # 界面每 120 毫秒看一次后台消息
BG = "#f4f5f7"
CARD = "#ffffff"
INK = "#1f2328"
MUTED = "#6b7280"
GREEN = "#0f7b4f"
AMBER = "#9a6b00"
RED = "#b3261e"


class TunnelApp:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.q = queue.Queue()
        self.url = None
        self.started_at = None
        self.auto_stopped = False
        self.pending_restart = False
        self.probing = False

        self.port = tk.StringVar(value=str(read_port_from_settings() or 8080))
        self.auto_stop = tk.StringVar(value="0")
        self.status = tk.StringVar(value="● 未运行")
        self.elapsed = tk.StringVar(value="")
        self.url_text = tk.StringVar(value="")
        self.openai_text = tk.StringVar(value="")
        self.anthropic_text = tk.StringVar(value="")

        self.build()
        self.root.after(REFRESH_MS, self.poll)

    # ---------- 界面 ----------
    def build(self):
        self.root.configure(bg=BG)
        wrap = ttk.Frame(self.root, padding=16)
        wrap.pack(fill="both", expand=True)

        head = ttk.Frame(wrap)
        head.pack(fill="x")
        ttk.Label(head, text="magpie · Cloudflare 临时隧道",
                  font=("Helvetica", 15, "bold"), foreground=INK).pack(side="left")
        ttk.Label(head, textvariable=self.elapsed, foreground=MUTED).pack(side="right")

        self.lbl_status = ttk.Label(wrap, textvariable=self.status,
                                    font=("Helvetica", 13), foreground=MUTED)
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
        ttk.Label(opts, text="分钟后（0 = 不自动停）", foreground=MUTED).grid(row=0, column=4, sticky="w")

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
                               bg="#0f1720", fg="#d6e2ee", insertbackground="#d6e2ee",
                               font=("Menlo", 11), relief="flat", padx=8, pady=6)
        scroll = ttk.Scrollbar(logbox, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=scroll.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.txt_log.configure(state="disabled")

        footer = ttk.Frame(wrap)
        footer.pack(fill="x")
        ttk.Label(footer, text="地址是公开的，务必先在 magpie 中开启网关密钥。",
                  foreground=AMBER).pack(side="left")
        ttk.Label(footer, text="v" + APP_VERSION, foreground=MUTED).pack(side="right")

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
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def set_status(self, text, color):
        self.status.set(text)
        self.lbl_status.configure(foreground=color)

    def set_running(self, running):
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.btn_restart.configure(state="normal" if running else "disabled")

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
        if self.proc is not None or self.probing:
            return
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("端口不对", "端口要是 1 到 65535 之间的整数。")
            return

        self.probing = True
        self.btn_start.configure(state="disabled")
        self.set_status("● 正在检查 cloudflared…", AMBER)
        threading.Thread(target=self._probe, args=(port,),
                         daemon=True).start()

    def _probe(self, port):
        """后台找 cloudflared、抢锁，结果通过队列交回界面线程。"""
        explicit = os.environ.get("MAGPIE_CLOUDFLARED") or None
        cf, version = find_cloudflared(explicit)
        if not cf:
            self.q.put(("nofound", None))
            return
        ok, holder = acquire_lock("gui")
        if not ok:
            self.q.put(("busy", holder))
            return
        self.q.put(("ready", (cf, version, port)))

    def _launch(self, cf, version, port):
        if not port_is_open(port):
            self.log("提醒: 本机 127.0.0.1:%d 没有服务在监听，"
                     "隧道地址会返回 502。" % port)

        cmd = [cf, "tunnel", "--url", "http://127.0.0.1:%d" % port,
               "--no-autoupdate"]
        self.url = None
        self.auto_stopped = False
        self.started_at = time.time()
        self.url_text.set("")
        self.openai_text.set("")
        self.anthropic_text.set("")
        self.set_status("● 正在连接 Cloudflare…", AMBER)
        self.log("$ " + " ".join(cmd))
        self.log("cloudflared: " + (version or ""))

        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
        except OSError as exc:
            self.set_status("● 启动失败", RED)
            self.log("启动失败: %s" % exc)
            release_lock()
            return

        self.set_running(True)
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()

    def _reader(self, proc):
        """在后台线程里逐行读 cloudflared 的输出，通过队列交给界面线程。"""
        try:
            for line in proc.stdout:
                self.q.put(("log", line))
        finally:
            code = proc.wait()
            self.q.put(("exit", code))

    def stop(self):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        self.log("正在停止…")
        self.set_status("● 正在停止…", AMBER)
        proc.terminate()
        threading.Thread(target=self._force_kill, args=(proc,), daemon=True).start()

    def _force_kill(self, proc):
        """给 3 秒体面退出；还不走就强杀，免得输出管道一直被占着。"""
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _on_exit(self):
        """进程结束后的收尾。可能被日志线程和 poll 各调一次，所以做成幂等的。"""
        if self.proc is None:
            return
        self.proc = None
        self.started_at = None
        self.elapsed.set("")
        self.set_running(False)
        release_lock()
        clear_state()
        if self.url:
            self.set_status("● 已停止", MUTED)
        else:
            self.set_status("● 启动失败", RED)
        if self.pending_restart:
            self.pending_restart = False
            self.root.after(300, self.start)

    def restart(self):
        if self.proc is None or self.proc.poll() is not None:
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
                if kind == "log":
                    self.log(payload)
                    if self.url is None:
                        match = URL_RE.search(payload)
                        if match:
                            self.url = match.group(0)
                            self.url_text.set(self.url)
                            self.openai_text.set(self.url + "/v1")
                            self.anthropic_text.set(self.url)
                            self.set_status("● 隧道运行中", GREEN)
                            if self.proc is not None:
                                try:
                                    port = int(self.port.get())
                                except ValueError:
                                    port = 0
                                save_state(self.proc.pid, self.url, port,
                                           self.proc.args[0])
                elif kind == "ready":
                    self.probing = False
                    self._launch(*payload)
                elif kind == "nofound":
                    self.probing = False
                    self.btn_start.configure(state="normal")
                    self.set_status("● 未运行", MUTED)
                    messagebox.showerror("找不到 cloudflared",
                                         "先运行一次 --check 看看环境，"
                                         "或者把 cloudflared 放回 bin/ 目录。")
                elif kind == "busy":
                    self.probing = False
                    self.btn_start.configure(state="normal")
                    self.set_status("● 已有隧道在运行", AMBER)
                    messagebox.showwarning("已有隧道在运行",
                                           "另一个进程（PID %s）已经开了隧道，"
                                           "先停掉它再启动。" % payload)
                elif kind == "exit":
                    self._on_exit()
        except queue.Empty:
            pass

        # 兜底：日志管道可能被 cloudflared 的子进程占着而读不到结尾，
        # 所以直接问进程本身"你还在吗"，不依赖日志流关闭。
        if self.proc is not None and self.proc.poll() is not None:
            self._on_exit()

        if self.started_at is not None:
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
                self.stop()

        self.root.after(REFRESH_MS, self.poll)

    def on_close(self):
        if self.proc is not None and self.proc.poll() is None:
            if not messagebox.askokcancel("退出", "隧道还在运行，退出会关闭它。继续？"):
                return
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        clear_state()
        release_lock()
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
