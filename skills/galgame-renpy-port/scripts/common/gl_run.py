"""离屏 GL 冒烟启动器（Windows Python）：用真实 GL 渲染器跑 Ren'Py 工程，但窗口放在屏幕外、不抢焦点、不碰鼠标。

    set RENPY_SDK=C:\\path\\to\\renpy-8.x-sdk
    python gl_run.py <工程目录> [KEY=VAL ...]        # KEY=VAL 作为环境变量传给游戏（冒烟脚本里用 os.environ 读）
    python gl_run.py <发行版\\xxx.exe> [KEY=VAL ...]  # 跑打包产物
模拟手机：RENPY_VARIANT=touch,small,mobile,android
从 WSL 调用时，要传给 Windows 进程的环境变量必须写进 WSLENV（例如 WSLENV=PROBE_TIMEOUT）。

无头模式（SDL_VIDEODRIVER=dummy / 软件渲染），GL 专有效果（ImageDissolve/blend/整屏 alpha）
全部降级，A/B 看不到。GL 需要真窗口，这里按「不占用用户桌面」的约定：
  · SDL_VIDEO_WINDOW_POS 放到屏幕外，SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN 不抢焦点；
  · 再起一个看门狗把 Ren'Py 窗口 SetWindowPos 到屏幕外（SWP_NOACTIVATE），防止 Ren'Py
    恢复上次窗口位置把它挪回来。
超时（PROBE_TIMEOUT，默认 90s）连同子进程树一起杀掉。"""
import ctypes, os, subprocess, sys, threading, time
from ctypes import wintypes

env = dict(os.environ)
for k in ("RENPY_RENDERER", "SDL_VIDEODRIVER"):
    env.pop(k, None)
env.update({"SDL_VIDEO_WINDOW_POS": "-4000,-4000",
            "SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN": "1"})
for kv in sys.argv[2:]:
    k, v = kv.split("=", 1)
    if k == "RENPY_VARIANT":   # Ren'Py 按空白切分；命令行里用逗号写（cmd 传空格引号不可靠）
        v = v.replace(",", " ")
    env[k] = v
if sys.argv[1].lower().endswith(".exe"):
    ## 已打包的发行版（验证打包产物）：直接跑 exe；冒烟脚本手动放进解压后的 game/ 即可（启动时编译）
    _cmd, _cwd = [os.path.abspath(sys.argv[1])], os.path.dirname(os.path.abspath(sys.argv[1]))
else:
    _sdk = os.environ.get("RENPY_SDK") or sys.exit("先设置 RENPY_SDK=<Ren'Py SDK 目录>")
    _proj = os.path.abspath(sys.argv[1])
    _cmd, _cwd = [os.path.join(_sdk, "renpy.exe"), _proj, "run"], _proj
p = subprocess.Popen(_cmd,
                     cwd=_cwd, env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

user32 = ctypes.windll.user32
SWP = 0x0001 | 0x0004 | 0x0010   # NOSIZE | NOZORDER | NOACTIVATE
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
moved = []

def _park():
    pids = set()
    while p.poll() is None:
        try:
            out = subprocess.run(["wmic", "process", "where", f"ParentProcessId={p.pid}", "get", "ProcessId"],
                                 capture_output=True, text=True).stdout
            pids = {p.pid} | {int(x) for x in out.split() if x.isdigit()}
        except OSError:
            pids = {p.pid}
        def cb(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd):
                r = wintypes.RECT(); user32.GetWindowRect(hwnd, ctypes.byref(r))
                if r.left > -3000:
                    user32.SetWindowPos(hwnd, 0, -4000, -4000, 0, 0, SWP)
                    moved.append(hwnd)
            return True
        user32.EnumWindows(EnumProc(cb), 0)
        time.sleep(0.05)

threading.Thread(target=_park, daemon=True).start()
try:
    out, _ = p.communicate(timeout=float(env.get("PROBE_TIMEOUT", "90")))
    print("rc", p.returncode, "parked", len(set(moved)))
    print(out.decode("utf-8", "replace")[-1500:])
except subprocess.TimeoutExpired:
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    print("TIMEOUT")
