"""在独立的 Windows 私有桌面上跑 scripts\\common\\gl_run.py（用法与参数完全同 gl_run.py，参数透传）。

为什么：窗口比用户的屏幕大的工程（如 1280x960 的窗口）在默认桌面上，Ren'Py 会把窗口缩小并居中、
忽略 SDL_VIDEO_WINDOW_POS，普通 gl_run 必然在桌面上闪一下。这里用 CreateDesktop 建一个私有桌面，
把 gl_run.py 起在它上面（不切换桌面），用户屏幕上看不到任何窗口。

做法：父进程建桌面 -> 用 lpDesktop 在该桌面起子进程（本脚本的 --child 模式，用 runpy 跑 gl_run.py，
输出写到临时日志，父进程结束后原样打印）-> 运行期间父进程在默认桌面上 EnumWindows，
统计「子进程树里的 SDL_app 窗口出现在默认桌面」的次数，打印 `PRIVATE-DESKTOP default-desktop-windows N`
（应为 0；非 0 立刻视为失败，返回码 9）-> 结束后关桌面。只按 PID 结束进程（异常 / Ctrl-C 时结束子进程树，不用名字匹配）。
返回码同 gl_run.py（0/124/2/1/3），另加 9 = 默认桌面上出现了子进程树的窗口。
用法：python scripts\\common\\gl_run_private.py <作品目录或绝对路径> [KEY=VAL ...]
"""
import contextlib
import ctypes as C
from ctypes import wintypes as W
import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
GL_RUN = HERE / "gl_run.py"


class StartupInfo(C.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
        ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
        ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
        ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
        ("lpReserved2", C.c_void_p), ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
        ("hStdError", W.HANDLE),
    ]


class ProcessInfo(C.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


class ProcEntry(C.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", C.c_long), ("dwFlags", W.DWORD),
                ("szExeFile", C.c_wchar * 260)]


user = C.WinDLL("user32", use_last_error=True)
kernel = C.WinDLL("kernel32", use_last_error=True)
kernel.CreateToolhelp32Snapshot.restype = W.HANDLE
kernel.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
kernel.Process32FirstW.argtypes = [W.HANDLE, C.POINTER(ProcEntry)]
kernel.Process32NextW.argtypes = [W.HANDLE, C.POINTER(ProcEntry)]
kernel.CloseHandle.argtypes = [W.HANDLE]
kernel.OpenProcess.restype = W.HANDLE
kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]


def desktop_label():
    user.GetThreadDesktop.argtypes = [W.DWORD]
    user.GetThreadDesktop.restype = W.HANDLE
    user.GetUserObjectInformationW.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
    label = C.create_unicode_buffer(256)
    need = W.DWORD()
    h = user.GetThreadDesktop(kernel.GetCurrentThreadId())
    if not user.GetUserObjectInformationW(h, 2, label, C.sizeof(label), C.byref(need)):
        raise C.WinError(C.get_last_error())
    return label.value


def tree(root):
    """root 及其全部后代的 PID 集合。"""
    snap = kernel.CreateToolhelp32Snapshot(2, 0)
    kids, e = {}, ProcEntry()
    e.dwSize = C.sizeof(e)
    ok = kernel.Process32FirstW(snap, C.byref(e))
    while ok:
        kids.setdefault(e.th32ParentProcessID, []).append(e.th32ProcessID)
        ok = kernel.Process32NextW(snap, C.byref(e))
    kernel.CloseHandle(snap)
    out, todo = {root}, [root]
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in out:
                out.add(k)
                todo.append(k)
    return out


def kill_tree(root):
    for pid in tree(root):
        h = kernel.OpenProcess(1, False, pid)  # PROCESS_TERMINATE，按 PID 结束
        if h:
            kernel.TerminateProcess(h, 1)
            kernel.CloseHandle(h)


def default_desktop_windows(pids):
    """默认桌面上属于 pids 的、类名含 SDL_app 的窗口数（可见与否都算：私有桌面之外出现就是泄漏）。"""
    found = []
    cb_t = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    cls = C.create_unicode_buffer(128)

    def cb(hwnd, _):
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        if pid.value in pids:
            user.GetClassNameW(hwnd, cls, 128)
            if cls.value.startswith("SDL_app"):
                found.append(hwnd)
        return True

    user.EnumWindows(cb_t(cb), 0)
    return len(found)


def launch(argv):
    user.CreateDesktopW.argtypes = [W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p]
    user.CreateDesktopW.restype = W.HANDLE
    user.CloseDesktop.argtypes = [W.HANDLE]
    kernel.CreateProcessW.argtypes = [W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL, W.DWORD,
                                      C.c_void_p, W.LPCWSTR, C.POINTER(StartupInfo), C.POINTER(ProcessInfo)]
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
    name = f"GLPrivate_{os.getpid()}"
    desktop = user.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    if not desktop:
        raise C.WinError(C.get_last_error())
    fd, log = tempfile.mkstemp(prefix="glpriv_", suffix=".log")
    os.close(fd)
    leaked, code, pi = 0, 1, ProcessInfo()
    try:
        si = StartupInfo()
        si.cb = C.sizeof(si)
        si.lpDesktop = f"WinSta0\\{name}"
        cmd = C.create_unicode_buffer(subprocess.list2cmdline(
            [sys.executable, "-X", "utf8", __file__, "--child", log, *argv]))
        if not kernel.CreateProcessW(sys.executable, cmd, None, None, False, subprocess.CREATE_NO_WINDOW,
                                     None, None, C.byref(si), C.byref(pi)):
            raise C.WinError(C.get_last_error())
        try:
            while kernel.WaitForSingleObject(pi.hProcess, 300) == 0x102:  # WAIT_TIMEOUT
                n = default_desktop_windows(tree(pi.dwProcessId))
                if n:
                    leaked += n
                    kill_tree(pi.dwProcessId)
            c = W.DWORD()
            kernel.GetExitCodeProcess(pi.hProcess, C.byref(c))
            code = c.value
        except BaseException:
            kill_tree(pi.dwProcessId)
            raise
        finally:
            kernel.CloseHandle(pi.hThread)
            kernel.CloseHandle(pi.hProcess)
    finally:
        user.CloseDesktop(desktop)
        try:
            print(open(log, encoding="utf-8", errors="replace").read())
            os.unlink(log)
        except OSError:
            pass
    print(f"PRIVATE-DESKTOP default-desktop-windows {leaked}")
    return 9 if leaked else code


if sys.argv[1:2] == ["--child"]:
    log, *args = sys.argv[2:]
    sys.argv = [str(GL_RUN), *args]
    sys.path.insert(0, str(GL_RUN.parent))
    with open(log, "w", encoding="utf-8", buffering=1) as stream:
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            label = desktop_label()
            print(f"desktop: {label}")
            if not label.startswith("GLPrivate_"):
                raise RuntimeError("not on the private desktop")
            try:
                runpy.run_path(str(GL_RUN), run_name="__main__")
            except SystemExit as e:
                stream.flush()
                os._exit(e.code if isinstance(e.code, int) else (0 if e.code is None else 1))
    os._exit(0)
else:
    raise SystemExit(launch(sys.argv[1:]))
