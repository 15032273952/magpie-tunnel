/*
 * Magpie 隧道 · 启动器（.app 的主程序）
 *
 * 为什么需要它：macOS 的 LaunchServices 只认 Mach-O 可执行文件当
 * CFBundleExecutable，shell 脚本会被静默拒绝（双击毫无反应）。
 * 所以用这个小程序负责三件事：算出脚本路径、找一台带 tkinter 的
 * Python、把控制权交给它。
 *
 * 编成 universal2，Intel 和 Apple 芯片都能跑。重新编译：
 *   cd bin
 *   clang -O2 -arch x86_64 -arch arm64 -mmacosx-version-min=11.0 \
 *     -o "../Magpie 隧道.app/Contents/MacOS/launcher" launcher.c
 *   chmod +x "../Magpie 隧道.app/Contents/MacOS/launcher"
 *   codesign --force --deep --sign - "../Magpie 隧道.app"
 */

#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

/* 真的跑一次 import tkinter，确认这个 Python 能画界面。
   只看文件在不在是不够的 —— 系统自带的 python3 常常没带 tkinter。 */
static int has_tkinter(const char *py) {
    char cmd[1024];
    snprintf(cmd, sizeof(cmd),
             "\"%s\" -c 'import tkinter' >/dev/null 2>&1", py);
    return system(cmd) == 0;
}

int main(int argc, char **argv) {
    char exe[4096];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) != 0) {
        fprintf(stderr, "cannot locate own path\n");
        return 1;
    }

    char *dir = dirname(exe);
    char script[4096];
    char real[4096];

    /* 自包含布局（build_app.sh 生成）：脚本就在 bundle 里 */
    snprintf(script, sizeof(script), "%s/../Resources/magpie_tunnel_app.py", dir);
    if (realpath(script, real) == NULL) {
        /* 旧布局：.app 和脚本在同一级目录 */
        snprintf(script, sizeof(script), "%s/../../../magpie_tunnel_app.py", dir);
        if (realpath(script, real) == NULL) {
            /* 双击时没有终端，stderr 没人看 —— 必须弹窗，否则又是「毫无反应」 */
            execl("/usr/bin/osascript", "osascript", "-e",
                  "display alert \"找不到 magpie_tunnel_app.py\" "
                  "message \"这个 .app 不完整。请在工作区里运行一次 "
                  "build_app.sh 重新生成，或者把它和 magpie_tunnel_app.py、"
                  "magpie_tunnel_mac.py 放回同一个文件夹再双击。\"",
                  (char *)NULL);
            fprintf(stderr, "找不到 magpie_tunnel_app.py: %s\n", script);
            return 1;
        }
    }

    const char *pys[] = {
        "/usr/local/bin/python3",                 /* python.org 安装版（Intel 机器常见） */
        "/opt/homebrew/bin/python3",              /* Apple 芯片上的 Homebrew */
        "/usr/bin/python3",                       /* 系统自带，需要装过命令行工具 */
        "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
        NULL,
    };
    for (int i = 0; pys[i] != NULL; i++) {
        if (access(pys[i], X_OK) != 0) {
            continue;
        }
        if (!has_tkinter(pys[i])) {
            continue;
        }
        execl(pys[i], pys[i], real, (char *)NULL);
    }

    /* 一个能用的都没找到 —— 双击时看不到终端，只能用系统弹窗说话 */
    execl("/usr/bin/osascript", "osascript", "-e",
          "display alert \"找不到带 tkinter 的 Python 3\" "
          "message \"请先安装 python.org 版 Python 3（安装包自带 tkinter），"
          "装好之后再双击本应用。\"",
          (char *)NULL);
    fprintf(stderr, "找不到带 tkinter 的 Python 3\n");
    return 1;
}
