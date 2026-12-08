#!/usr/bin/env python3
"""magpie 隧道的离线回归测试。

全部用「假 cloudflared」（一个 shell 脚本）跑，不联网、不碰真的 cloudflared、
不用真的开公网入口。跑法：

    /usr/bin/python3 -m unittest discover -s tests -v

每个用例都把 HOME 和 MAGPIE_STATE_DIR 指到临时目录，不会动你工作区里的
tunnel-state/，也不会影响已经在跑的隧道。
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "magpie_tunnel_mac.py"

FAKE = """#!/bin/sh
# 假 cloudflared：不联网，按环境变量模拟各种行为
if [ "$1" = "--version" ]; then
  echo "cloudflared version 2099.1.0 (fake)"
  exit 0
fi
echo "2099-01-01T00:00:00Z INF Starting tunnel"
if [ -n "$FAKE_DELAY_URL" ]; then sleep "$FAKE_DELAY_URL"; fi
if [ -n "$FAKE_FAIL_FAST" ]; then
  echo "ERR Failed to request quick Tunnel: simulated failure"
  exit 1
fi
echo "2099-01-01T00:00:01Z INF |  https://fake-test-tunnel.trycloudflare.com  |"
if [ -n "$FAKE_CRASH_AFTER" ]; then
  sleep "$FAKE_CRASH_AFTER"
  echo "panic: simulated crash"
  exit 23
fi
if [ -n "$FAKE_HOLDER_CHILD" ]; then
  sleep 20 &
  echo $! > "$FAKE_PID_FILE"
fi
sleep 300
"""

URL = "https://fake-test-tunnel.trycloudflare.com"


def free_port(closed=False):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    port = s.getsockname()[1]
    if closed:
        s.close()
        return port
    return port, s          # 留着它 listen，模拟「本机服务在听」


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="magpie-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = self.tmp / "state"
        self.fake = self.tmp / "fake-cloudflared"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.fake.chmod(0o755)
        self.holder_pid_file = self.tmp / "holder.pid"
        self.write_settings(lanKey="test-key")
        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(self.tmp),
            "MAGPIE_STATE_DIR": str(self.state),
            "FAKE_PID_FILE": str(self.holder_pid_file),
        })
        self.listeners = []
        self.addCleanup(self._close_listeners)

    def _close_listeners(self):
        for s in self.listeners:
            try:
                s.close()
            except OSError:
                pass
        if self.holder_pid_file.is_file():
            try:
                pid = int(self.holder_pid_file.read_text().strip())
                os.kill(pid, 9)
            except (OSError, ValueError):
                pass

    def write_settings(self, **data):
        cfg = self.tmp / ".config" / "magpie"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "settings.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def open_port(self):
        port, sock = free_port()
        self.listeners.append(sock)
        return port

    def cli(self, *args, env=None, timeout=60, state_dir=True):
        full = dict(self.env)
        if not state_dir:
            full.pop("MAGPIE_STATE_DIR", None)
        if env:
            full.update(env)
        return subprocess.run(
            [sys.executable, str(SCRIPT)] + list(args),
            capture_output=True, text=True, timeout=timeout, env=full,
            cwd=str(self.tmp),
        )

    def make_bundle(self):
        """把两个脚本放进一个假 .app 的 Resources 里，模拟自包含 bundle。"""
        res = self.tmp / "Fake.app" / "Contents" / "Resources"
        res.mkdir(parents=True)
        shutil.copy2(ROOT / "magpie_tunnel_mac.py", res)
        shutil.copy2(ROOT / "magpie_tunnel_app.py", res)
        return res / "magpie_tunnel_mac.py"

    def prefs(self):
        return self.tmp / "Library" / "Application Support" / "magpie" / "tunnel-prefs.json"

    def spawn(self, *args, env=None):
        full = dict(self.env)
        if env:
            full.update(env)
        return subprocess.Popen(
            [sys.executable, str(SCRIPT)] + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, env=full, cwd=str(self.tmp),
        )

    def wait_for(self, predicate, timeout=15, what="条件"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.1)
        self.fail("等 %s 超时（%s 秒）" % (what, timeout))

    def assert_clean(self):
        self.assertFalse((self.state / "state.json").exists(), "state.json 没清掉")
        self.assertFalse((self.state / "url.txt").exists(), "url.txt 没清掉")


class CheckTests(Base):
    def test_check_reports_cloudflared_and_key(self):
        r = self.cli("--check", "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(str(self.fake), r.stdout)
        self.assertIn("网关密钥   : 已开启", r.stdout)

    def test_check_warns_when_key_missing(self):
        self.write_settings(lanKey="")
        r = self.cli("--check", "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0)
        self.assertIn("未开启", r.stdout)


class RunTests(Base):
    def test_normal_run_then_auto_stop(self):
        port = self.open_port()
        r = self.cli("--port", str(port), "--minutes", "0.03",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(URL, r.stdout)
        self.assertIn("自动停止", r.stdout)
        self.assert_clean()
        self.assertTrue((self.state / "cloudflared.log").is_file())

    def test_pipe_never_reaches_eof(self):
        """cloudflared 的子进程占着管道写端时，也必须能正常收尾。"""
        port = self.open_port()
        started = time.time()
        r = self.cli("--port", str(port), "--minutes", "0.03",
                     "--cloudflared", str(self.fake),
                     env={"FAKE_HOLDER_CHILD": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.time() - started, 30, "收尾卡住了")
        self.assertIn(URL, r.stdout)
        self.assert_clean()

    def test_no_url_exits_4(self):
        port = self.open_port()
        r = self.cli("--port", str(port), "--cloudflared", str(self.fake),
                     env={"FAKE_FAIL_FAST": "1"})
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("没有拿到公网地址", r.stdout)
        self.assert_clean()

    def test_crash_after_url_exits_5(self):
        port = self.open_port()
        r = self.cli("--port", str(port), "--cloudflared", str(self.fake),
                     env={"FAKE_CRASH_AFTER": "0.5"})
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("异常断开", r.stdout)
        self.assertIn("23", r.stdout)
        self.assert_clean()

    def test_port_not_listening_exits_6(self):
        port = free_port(closed=True)
        r = self.cli("--port", str(port), "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("没有服务在监听", r.stderr)

    def test_force_skips_port_check(self):
        port = free_port(closed=True)
        r = self.cli("--port", str(port), "--force", "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(URL, r.stdout)

    def test_key_missing_exits_7(self):
        self.write_settings(lanKey="")
        port = self.open_port()
        r = self.cli("--port", str(port), "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertIn("网关密钥", r.stderr)

    def test_allow_no_key_skips_key_check(self):
        self.write_settings(lanKey="")
        port = self.open_port()
        r = self.cli("--port", str(port), "--allow-no-key", "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_bad_port_exits_2(self):
        r = self.cli("--port", "70000", "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.cli("--port", "8080", "--minutes", "-1",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_no_cloudflared_exits_1(self):
        port = self.open_port()
        r = self.cli("--port", str(port), "--cloudflared",
                     str(self.tmp / "not-there"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        # 手动指定的路径不可用就报错，绝不能悄悄换成 bin/ 里的真 cloudflared
        self.assertNotIn("bin/cloudflared", r.stdout + r.stderr)

    def test_log_rotation(self):
        port = self.open_port()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "cloudflared.log").write_text("x" * (3 * 1024 * 1024))
        r = self.cli("--port", str(port), "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.state / "cloudflared.log.1").is_file())
        self.assertLess((self.state / "cloudflared.log").stat().st_size, 1024 * 1024)

    def test_port_is_remembered_and_reused(self):
        port = self.open_port()
        r = self.cli("--port", str(port), "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(self.prefs().read_text())["port"], port)
        # 第二次不写 --port 也该能起来（settings.json 里没有 port）
        r2 = self.cli("--minutes", "0.02", "--cloudflared", str(self.fake))
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_settings_port_beats_remembered_port(self):
        port = self.open_port()
        other = free_port(closed=True)
        self.prefs().parent.mkdir(parents=True, exist_ok=True)
        self.prefs().write_text(json.dumps({"port": other}))
        self.write_settings(lanKey="test-key", port=port)
        r = self.cli("--minutes", "0.02", "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class BundleTests(Base):
    """自包含 .app：状态和偏好不能写进 bundle 里。"""

    def test_state_dir_moves_out_of_bundle(self):
        script = self.make_bundle()
        port = self.open_port()
        full = dict(self.env)
        full.pop("MAGPIE_STATE_DIR", None)
        check = subprocess.run(
            [sys.executable, str(script), "--check", "--cloudflared", str(self.fake)],
            capture_output=True, text=True, timeout=60, env=full, cwd=str(self.tmp),
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("Library/Application Support/magpie/tunnel-state", check.stdout)

        r = subprocess.run(
            [sys.executable, str(script), "--port", str(port), "--minutes", "0.02",
             "--cloudflared", str(self.fake)],
            capture_output=True, text=True, timeout=60, env=full, cwd=str(self.tmp),
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(URL, r.stdout)
        self.assertFalse((script.parent / "tunnel-state").exists(),
                         "不该往 bundle 里写状态")
        self.assertFalse(self.state.exists(), "没用 MAGPIE_STATE_DIR 就不该有它")
        self.assertTrue(self.prefs().is_file())


class SingleInstanceTests(Base):
    def test_second_instance_blocked_after_url(self):
        port = self.open_port()
        first = self.spawn("--port", str(port), "--cloudflared", str(self.fake))
        self.addCleanup(first.kill)
        self.wait_for(lambda: (self.state / "url.txt").is_file(), what="第一个实例拿到网址")

        second = self.cli("--port", str(port), "--cloudflared", str(self.fake))
        self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
        self.assertIn("已有隧道在运行", second.stderr)

        first.terminate()                      # SIGTERM 也要走收尾
        out, _ = first.communicate(timeout=20)
        self.assertEqual(first.returncode, 0, out)
        self.assertIn("隧道已关闭", out)
        self.assert_clean()

        third = self.cli("--port", str(port), "--minutes", "0.02",
                         "--cloudflared", str(self.fake))
        self.assertEqual(third.returncode, 0, third.stdout + third.stderr)

    def test_lock_held_before_url_arrives(self):
        port = self.open_port()
        first = self.spawn("--port", str(port), "--cloudflared", str(self.fake),
                           env={"FAKE_DELAY_URL": "4"})
        self.addCleanup(first.kill)
        state = self.state / "state.json"
        self.wait_for(lambda: state.is_file(), what="第一个实例写 state.json")
        time.sleep(0.5)
        self.assertIsNone(json.loads(state.read_text())["url"],
                          "还没到出网址的时候不该有 url")

        second = self.cli("--port", str(port), "--cloudflared", str(self.fake))
        self.assertEqual(second.returncode, 3, second.stdout + second.stderr)

        first.terminate()
        out, _ = first.communicate(timeout=20)
        self.assertEqual(first.returncode, 4, out)      # 启动途中被取消
        self.assert_clean()

    def test_orphan_from_previous_run_is_killed(self):
        port = self.open_port()
        orphan = subprocess.Popen(
            [str(self.fake), "tunnel", "--url", "http://127.0.0.1:%d" % port,
             "--no-autoupdate"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(orphan.kill)
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "state.json").write_text(json.dumps({
            "pid": orphan.pid, "port": port, "cloudflared": str(self.fake),
            "url": URL,
        }), encoding="utf-8")
        (self.state / "url.txt").write_text(URL, encoding="utf-8")

        check = self.cli("--check", "--cloudflared", str(self.fake))
        self.assertIn("孤儿", check.stdout)

        r = self.cli("--port", str(port), "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("遗留的隧道进程", r.stdout)
        orphan.wait(timeout=10)
        self.assertIsNotNone(orphan.returncode, "孤儿进程还活着")

    def test_stale_state_of_dead_pid_is_ignored(self):
        port = self.open_port()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "state.json").write_text(json.dumps({
            "pid": 999999, "port": port, "cloudflared": str(self.fake), "url": None,
        }), encoding="utf-8")
        r = self.cli("--port", str(port), "--minutes", "0.02",
                     "--cloudflared", str(self.fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("遗留", r.stdout)


class GuiTests(Base):
    """桌面版：窗口能开、状态能正确流转。不弹任何对话框。"""

    def setUp(self):
        super().setUp()
        self.env_backup = dict(os.environ)
        os.environ.update(self.env)
        try:
            import tkinter as tk
            from tkinter import TclError
        except ImportError:
            self.skipTest("这个 Python 没有 tkinter")
        try:
            self.root = tk.Tk()
        except TclError as exc:
            self.skipTest("起不了窗口：%s" % exc)
        self.addCleanup(self._restore_env)
        self.addCleanup(self.root.destroy)
        sys.path.insert(0, str(ROOT))
        import magpie_tunnel_app
        self.module = magpie_tunnel_app
        # 弹窗在测试里绝不能真弹出来（会卡住）—— 记下来，最后统一断言
        self.dialogs = []
        magpie_tunnel_app.messagebox.showerror = \
            lambda *a, **k: self.dialogs.append(("error", a))
        magpie_tunnel_app.messagebox.askokcancel = \
            lambda *a, **k: (self.dialogs.append(("confirm", a)), True)[1]
        self.app = magpie_tunnel_app.TunnelApp(self.root)

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self.env_backup)

    def scenario(self, steps, timeout=30):
        """用 mainloop + after 驱动界面场景。

        steps 是 [(等待条件或 None, 动作)]，按顺序执行：条件不满足就 50ms 后再看，
        满足了就跑动作。用 mainloop 而不是 update() 循环 —— 后者在无头会话里会卡死。
        """
        errors = []
        index = {"i": 0}

        def fail(exc):
            errors.append(exc)
            self.root.quit()

        def advance():
            while index["i"] < len(steps):
                condition, action = steps[index["i"]]
                if condition is not None and not condition():
                    self.root.after(50, advance)
                    return
                index["i"] += 1
                try:
                    action()
                except BaseException as exc:      # noqa: BLE001
                    fail(exc)
                    return
            self.root.quit()

        self.root.after(50, advance)
        self.root.after(int(timeout * 1000),
                        lambda: fail(AssertionError("界面场景超时")))
        self.root.mainloop()
        if errors:
            raise errors[0]
        self.assertEqual(self.dialogs, [], "不该弹任何对话框")

    def test_start_then_stop(self):
        port = self.open_port()
        self.app.port.set(str(port))
        self.app.auto_stop.set("30")
        os.environ["MAGPIE_CLOUDFLARED"] = str(self.fake)

        def check_running():
            self.assertEqual(self.app.url_text.get(), URL)
            self.assertEqual(self.app.openai_text.get(), URL + "/v1")
            self.assertIn("运行中", self.app.status.get())
            self.assertTrue((self.state / "state.json").is_file())
            prefs = json.loads(self.prefs().read_text())
            self.assertEqual(prefs["port"], port)
            self.assertEqual(prefs["minutes"], 30)

        def check_stopped():
            self.assertIn("已停止", self.app.status.get())
            self.assert_clean()

        self.scenario([
            (None, self.app.start),
            (lambda: self.app.url is not None, check_running),
            (None, self.app.stop),
            (lambda: self.app.tunnel is None, check_stopped),
        ])

    def test_crash_shows_red_status(self):
        port = self.open_port()
        self.app.port.set(str(port))
        os.environ["MAGPIE_CLOUDFLARED"] = str(self.fake)
        os.environ["FAKE_CRASH_AFTER"] = "0.5"
        self.addCleanup(os.environ.pop, "FAKE_CRASH_AFTER", None)

        def check_crashed():
            self.assertIn("异常断开", self.app.status.get())
            self.assertIn("23", self.app.status.get())
            self.assert_clean()

        self.scenario([
            (None, self.app.start),
            (lambda: self.app.tunnel is not None, lambda: None),
            (lambda: self.app.tunnel is None, check_crashed),
        ])

    def test_second_window_instance_is_blocked(self):
        port = self.open_port()
        self.app.port.set(str(port))
        os.environ["MAGPIE_CLOUDFLARED"] = str(self.fake)

        def check_blocked():
            other = self.cli("--port", str(port), "--cloudflared", str(self.fake))
            self.assertEqual(other.returncode, 3, other.stdout + other.stderr)

        self.scenario([
            (None, self.app.start),
            (lambda: self.app.url is not None, check_blocked),
            (None, self.app.stop),
            (lambda: self.app.tunnel is None, lambda: None),
        ])

    def test_restart_after_stop(self):
        port = self.open_port()
        self.app.port.set(str(port))
        os.environ["MAGPIE_CLOUDFLARED"] = str(self.fake)
        seen = {"urls": []}

        def note_url():
            seen["urls"].append(self.app.url)

        self.scenario([
            (None, self.app.start),
            (lambda: self.app.url is not None, note_url),
            (None, self.app.restart),
            (lambda: self.app.tunnel is not None and self.app.url is not None
             and len(seen["urls"]) == 1, note_url),
            (None, self.app.stop),
            (lambda: self.app.tunnel is None, lambda: None),
        ])
        self.assertEqual(len(seen["urls"]), 2)
        self.assert_clean()


if __name__ == "__main__":
    unittest.main(verbosity=2)
