"""离屏 GL 冒烟启动器（Windows Python）：用真实 GL 渲染器跑 Ren'Py 工程，但窗口放在屏幕外、不抢焦点、不碰鼠标、不出声。

    set RENPY_SDK=C:\\path\\to\\renpy-8.x-sdk
    python gl_run.py <工程目录> [KEY=VAL ...]        # KEY=VAL 作为环境变量传给游戏（冒烟脚本里用 os.environ 读）
    python gl_run.py <发行版\\xxx.exe> [KEY=VAL ...]  # 跑打包产物（冒烟脚本手动放进解压后的 game/）
模拟手机：RENPY_VARIANT=touch,small,mobile,android（逗号会换成空格）
从 WSL 调用时，要传给 Windows 进程的环境变量必须写进 WSLENV（例如 WSLENV=RENPY_SDK/p）；写成 KEY=VAL 参数最省事。

无头模式（SDL_VIDEODRIVER=dummy / 软件渲染），GL 专有效果（ImageDissolve/blend/整屏 alpha）
全部降级，A/B 看不到。GL 需要真窗口，这里按「不占用用户桌面」的约定：
  · SDL_VIDEO_WINDOW_POS 放到屏幕外，SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN 不抢焦点；
  · 再起一个看门狗把 Ren'Py 窗口 SetWindowPos 到屏幕外（SWP_NOACTIVATE），防止 Ren'Py
    恢复上次窗口位置把它挪回来；
  · SDL 哑音频驱动：音频系统照常工作（语音等待、淡入淡出的时序不变），只是不送到声卡
    （窗口在屏幕外、用户关不掉，声音会一直放）。要听声音传 GL_AUDIO=1。
超时（PROBE_TIMEOUT，默认 90s）连同子进程树一起杀掉。

返回码（最后一行打印 `GL_RUN_RESULT <码> <原因>`；脚本 / 闸门按它判定，不要只看「有没有截图」）：
    0    正常：进程自己退出且返回 0，期间没有新的 traceback.txt / errors.txt，输出和 log.txt 里没有 SMOKE-FAIL
    124  超时被杀（冒烟本来就该「跑到超时」的，传 GL_TIMEOUT_OK=1，超时不算失败）
    2    运行期间新生成 / 改写了 <工程>/traceback.txt 或 errors.txt
    1    标准输出或本次运行的 log.txt 里出现失败标记（正则 SMOKE[-_]FAIL）
    3    进程返回非 0（崩溃 / renpy.quit(status=N)）
  多个同时成立时按上面的顺序取第一个，其余原因也一并打印。
其它开关（都可写在命令行 KEY=VAL 里）：
    GL_TAIL=<字节>            结束时打印输出的最后多少字节（默认 1500）
    GL_KILL_ON_TRACEBACK=<秒>  出现新 traceback.txt 后再等这么多秒就杀进程（默认不杀：有的爬行冒烟自己接住异常继续跑）
    GL_AUDIO=1                出声
未设置 RENPY_EDIT_PY 时指向同目录 noop_editor.edit.py：脚本解析错误 / 启动期异常时 Ren'Py 会
os.startfile(traceback.txt)（renpy/editor.py SystemEditor），在用户桌面上弹记事本——冒烟不许弹窗。"""
import ctypes, os, re, subprocess, sys, threading, time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
FAIL_RE = re.compile(r"SMOKE[-_]FAIL")


def stamp(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def main(argv):
    env = dict(os.environ)
    for k in ("RENPY_RENDERER", "SDL_VIDEODRIVER"):
        env.pop(k, None)
    env.update({"SDL_VIDEO_WINDOW_POS": "-4000,-4000",
                "SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN": "1"})
    ## 不出声（见文件头）
    if os.environ.get("GL_AUDIO") != "1" and "GL_AUDIO=1" not in argv:
        env["SDL_AUDIODRIVER"] = "dummy"
    for kv in argv[2:]:
        k, v = kv.split("=", 1)
        if k == "RENPY_VARIANT":   # Ren'Py 按空白切分；命令行里用逗号写（cmd 传空格引号不可靠）
            v = v.replace(",", " ")
        env[k] = v
    noop = os.path.join(HERE, "noop_editor.edit.py")
    if "RENPY_EDIT_PY" not in env and os.path.exists(noop):
        env["RENPY_EDIT_PY"] = noop
    if argv[1].lower().endswith(".exe"):
        ## 已打包的发行版（验证打包产物）：直接跑 exe；冒烟脚本手动放进解压后的 game/ 即可（启动时编译）
        proj = os.path.dirname(os.path.abspath(argv[1]))
        cmd, cwd = [os.path.abspath(argv[1])], proj
    else:
        sdk = env.get("RENPY_SDK") or sys.exit("先设置 RENPY_SDK=<Ren'Py SDK 目录>（环境变量或 KEY=VAL 参数）")
        proj = os.path.abspath(argv[1])
        cmd, cwd = [os.path.join(sdk, "renpy.exe"), proj, "run"], proj
    watch = [os.path.join(proj, n) for n in ("traceback.txt", "errors.txt")]
    logfn = os.path.join(proj, "log.txt")
    before = {w: stamp(w) for w in watch}
    log_before = stamp(logfn)

    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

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

    chunks = []

    def _pump():
        for b in iter(lambda: p.stdout.read(4096), b""):
            chunks.append(b)

    threading.Thread(target=_park, daemon=True).start()
    pump = threading.Thread(target=_pump, daemon=True)
    pump.start()

    timeout = float(env.get("PROBE_TIMEOUT", "90"))
    kill_tb = float(env.get("GL_KILL_ON_TRACEBACK", "0") or 0)
    t0 = time.time()
    tb_seen = None
    timed_out = killed_tb = False
    while p.poll() is None:
        now = time.time()
        if now - t0 > timeout:
            timed_out = True
        elif kill_tb:
            if tb_seen is None and any(stamp(w) != before[w] and stamp(w) is not None for w in watch):
                tb_seen = now
            if tb_seen is not None and now - tb_seen > kill_tb:
                killed_tb = True
        if timed_out or killed_tb:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                pass
            break
        time.sleep(0.2)
    pump.join(5)
    out = b"".join(chunks).decode("utf-8", "replace")

    reasons = []   # (码, 说明)
    if timed_out:
        if env.get("GL_TIMEOUT_OK") == "1":
            print("TIMEOUT（GL_TIMEOUT_OK=1：不算失败）")
        else:
            reasons.append((124, "超时 %.0fs 被杀（PROBE_TIMEOUT）" % timeout))
    for w in watch:
        s = stamp(w)
        if s is not None and s != before[w]:
            reasons.append((2, "运行期间新生成 / 改写了 %s" % w))
    marks = [l.strip() for l in out.splitlines() if FAIL_RE.search(l)]
    if not marks and stamp(logfn) is not None and stamp(logfn) != log_before:
        try:
            with open(logfn, "r", encoding="utf-8", errors="replace") as f:
                marks = [l.strip() for l in f if FAIL_RE.search(l)]
        except OSError:
            pass
    if marks:
        reasons.append((1, "失败标记：%s%s" % (marks[0][:200], "（共 %d 行）" % len(marks) if len(marks) > 1 else "")))
    rc = p.returncode
    if not timed_out and not killed_tb and rc not in (0, None):
        reasons.append((3, "进程返回 %s（0x%X）" % (rc, rc & 0xFFFFFFFF)))

    if timed_out:
        print("TIMEOUT")   # 与旧版输出兼容
    print("rc", rc, "parked", len(set(moved)))
    sys.stdout.flush()
    tail = int(env.get("GL_TAIL", "1500"))
    sys.stdout.buffer.write(out[-tail:].encode(sys.stdout.encoding or "utf-8", "replace") + b"\n")
    code = reasons[0][0] if reasons else 0
    for c, m in reasons:
        print("GL_RUN_FAIL [%d] %s" % (c, m))
    print("GL_RUN_RESULT %d %s" % (code, "FAIL" if code else "OK"))
    sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
