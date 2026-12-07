/*
 * Magpie 隧道 · 启动器（.app 的主程序）
 *
 * 为什么需要它：macOS 的 LaunchServices 只认 Mach-O 可执行文件当
 * CFBundleExecutable，shell 脚本会被静默拒绝（双击毫无反应）。
 * 所以用这个小程序负责三件事：算出脚本路径、找一台带 tkinter 的
 * Python、把控制权交给它。
 *
 * 脚本放在 Contents/Resources 里，.app 可以单独拷走；旧的
 * 「脚本和 .app 并排」布局也保留为回退。
 *
 * 编成 universal2，Intel 和 Apple 芯片都能跑。重新编译：
 *   cd bin
 *   clang -O2 -arch x86_64 -arch arm64 -mmacosx-version-min=11.0 \
 *     -o "../Magpie 隧道.app/Contents/MacOS/launcher" launcher.c
 *   codesign --force --deep --sign - "../Magpie 隧道.app"
 */

#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MAX_ARG 64

/* 真的跑一次 import tkinter，确认这个 Python 能画界面。
   只看文件在不在是不够的 —— 系统自带的 python3 常常没带 tkinter。 */
static int has_tkinter(const char *py) {
    char cmd[1024];
    snprintf(cmd, sizeof(cmd),
             "\"%s\" -c 'import tkinter' >/dev/null 2>&1", py);
    return system(cmd) == 0;
}

static void run_python(const char *py, const char *script,
                       int argc, char **argv) {
    char *args[MAX_ARG];
    int n = 0;
    args[n++] = (char *)py;
    args[n++] = (char *)script;
    for (int i = 1; i < argc && n < MAX_ARG - 1; i++) {
        args[n++] = argv[i];
    }
    args[n] = NULL;
    execv(py, args);
}

int main(int argc, char **argv) {
    char exe[4096];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) != 0) {
        fprintf(stderr, "cannot locate own path\n");
        return 1;
    }

    char exe_real[4096];
    if (realpath(exe, exe_real) == NULL) {
        fprintf(stderr, "cannot resolve own path\n");
        return 1;
    }

    char macos_dir[4096];
    snprintf(macos_dir, sizeof(macos_dir), "%s", exe_real);
    char *dir = dirname(macos_dir);

    /* 优先新布局 Contents/Resources，回退到旧的并排布局 */
    char script_buf[4096];
    char script[4096];
    int found = 0;
    snprintf(script_buf, sizeof(script_buf),
             "%s/../Resources/magpie_tunnel_app.py", dir);
    if (realpath(script_buf, script) != NULL) {
        found = 1;
    } else {
        snprintf(script_buf, sizeof(script_buf),
                 "%s/../../../magpie_tunnel_app.py", dir);
        if (realpath(script_buf, script) != NULL) {
            found = 1;
        }
    }
    if (!found) {
        execl("/usr/bin/osascript", "osascript", "-e",
              "display alert \"应用不完整\" message "
              "\"找不到 magpie_tunnel_app.py，请重新安装本应用。\"",
              (char *)NULL);
        return 1;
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
        run_python(pys[i], script, argc, argv);
    }

    /* 再在 PATH 里找一遍，补上用户自己的 pyenv / conda 环境 */
    const char *path = getenv("PATH");
    if (path != NULL) {
        char *copy = strdup(path);
        char *save = NULL;
        for (char *part = strtok_r(copy, ":", &save); part != NULL;
             part = strtok_r(NULL, ":", &save)) {
            char candidate[1024];
            snprintf(candidate, sizeof(candidate), "%s/python3", part);
            if (access(candidate, X_OK) != 0) {
                continue;
            }
            if (!has_tkinter(candidate)) {
                continue;
            }
            free(copy);
            run_python(candidate, script, argc, argv);
        }
        free(copy);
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
