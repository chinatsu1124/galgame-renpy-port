"""Coordinate/state screenshot probe for original games and Ren'Py ports.

Runs a JSON step plan against a game window and saves one PNG per step.
Default mode keeps the window off-screen, uses PostMessage and PrintWindow
(no focus steal, no cursor movement).  If posted mouse input is ignored, try
keyboard navigation first; otherwise stop and let the user schedule a run.
--real-mouse is only for a user-present, explicitly approved session: it
calls SetForegroundWindow and mouse_event, stealing focus and moving the cursor.

Plan format::

    {
      "vsize": "1280x960",
      "startup_ms": 10000,
      "steps": [
        {"name": "title_idle", "wait_ms": 500, "move": [640, 700]},
        {"name": "title_hover", "wait_ms": 900, "move": [640, 513]},
        {"name": "gallery", "wait_ms": 2000, "click": [640, 638]},
        {"name": "gallery_page2", "wait_ms": 1500, "click": [147, 908]},
        {"name": "gallery_back", "wait_ms": 1000, "rightclick": [640, 480]}
      ]
    }

Usage::

    python ui_state_probe.py --exe game.exe --out probe --plan states.json
    python ui_state_probe.py --project <renpy-project> --renpy-sdk <sdk> \
        --out probe --plan states.json --onscreen

Windows only.  Coordinates are in --vsize space and are scaled to the real
client size (DPI/window scaling safe).  Snapshots capture the client area only.
If captures are black (some GL games stop rendering when fully off-screen),
rerun with --onscreen.  --real-mouse is only for a user-present, explicitly
approved session; it steals focus and moves the cursor.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import pathlib
import subprocess
import sys
import time

if os.name != "nt":
    sys.exit("Windows only")
from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x4, 0x10
WM_MOUSEMOVE = 0x200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x201, 0x202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x204, 0x205
WM_KEYDOWN, WM_KEYUP = 0x100, 0x101
PW_RENDERFULLCONTENT = 2
TH32CS_SNAPPROCESS = 0x2


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.Process32First.restype = wt.BOOL
k32.Process32First.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
k32.Process32Next.restype = wt.BOOL
k32.Process32Next.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
k32.CloseHandle.restype = wt.BOOL
k32.CloseHandle.argtypes = [wt.HANDLE]


def process_tree(root: int) -> set[int]:
    """root plus all descendants (launchers often spawn the real game exe)."""
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return {root}
    parents: dict[int, int] = {}
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    if k32.Process32First(snap, ctypes.byref(entry)):
        while True:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            if not k32.Process32Next(snap, ctypes.byref(entry)):
                break
    k32.CloseHandle(snap)

    pids = {root}
    changed = True
    while changed:
        changed = False
        for pid, ppid in parents.items():
            if ppid in pids and pid not in pids:
                pids.add(pid)
                changed = True
    return pids


def windows(pid: int) -> list[int]:
    pids = process_tree(pid)
    out = []

    def cb(h, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value in pids and user32.IsWindowVisible(h):
            r = wt.RECT()
            user32.GetClientRect(h, ctypes.byref(r))
            if r.right >= 600 and r.bottom >= 400:
                out.append(h)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def client_size(h) -> tuple[int, int]:
    r = wt.RECT()
    user32.GetClientRect(h, ctypes.byref(r))
    return r.right, r.bottom


def grab(h) -> Image.Image:
    w, hh = client_size(h)
    hdc = user32.GetDC(h)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, hh)
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(h, mdc, PW_RENDERFULLCONTENT | 1)
    buf = ctypes.create_string_buffer(w * hh * 4)

    class BIH(ctypes.Structure):
        _fields_ = [
            ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
            ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
            ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
            ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
        ]

    bih = BIH(ctypes.sizeof(BIH), w, -hh, 1, 32, 0, 0, 0, 0, 0, 0)
    gdi32.GetDIBits(mdc, bmp, 0, hh, buf, ctypes.byref(bih), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(h, hdc)
    return Image.frombuffer("RGBA", (w, hh), buf.raw, "raw", "BGRA", 0, 1).convert("RGB")


def lp(x: int, y: int) -> int:
    return (y & 0xFFFF) << 16 | (x & 0xFFFF)


def vk(name: str | int) -> int:
    if isinstance(name, int):
        return name
    key = name.lower()
    table = {
        "esc": 0x1B, "escape": 0x1B, "enter": 0x0D, "space": 0x20,
        "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
        "tab": 0x09, "backspace": 0x08,
    }
    if key in table:
        return table[key]
    if len(key) == 1:
        return ord(key.upper())
    raise ValueError("unknown key: %r" % (name,))


class Probe:
    def __init__(self, hwnd: int, out: pathlib.Path, vsize: tuple[int, int],
                 real_mouse: bool, onscreen: bool):
        self.hwnd = hwnd
        self.out = out
        self.vw, self.vh = vsize
        self.real_mouse = real_mouse
        self.onscreen = onscreen
        self.log = open(out / "_log.txt", "w", encoding="utf-8")
        self.old_cursor = None

    def logline(self, text: str):
        print(text)
        self.log.write(text + "\n")
        self.log.flush()

    def scale(self, x: int, y: int) -> tuple[int, int]:
        cw, ch = client_size(self.hwnd)
        return int(round(x * cw / self.vw)), int(round(y * ch / self.vh))

    def _screen_point(self, x: int, y: int) -> wt.POINT:
        p = wt.POINT(0, 0)
        user32.ClientToScreen(self.hwnd, ctypes.byref(p))
        return wt.POINT(p.x + x, p.y + y)

    def _foreground(self):
        user32.ShowWindow(self.hwnd, 9)
        user32.BringWindowToTop(self.hwnd)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetActiveWindow(self.hwnd)
        user32.SetFocus(self.hwnd)
        time.sleep(0.15)

    def move(self, x: int, y: int):
        x, y = self.scale(x, y)
        if self.real_mouse:
            self._foreground()
            if self.old_cursor is None:
                p = wt.POINT(0, 0)
                user32.GetCursorPos(ctypes.byref(p))
                self.old_cursor = (p.x, p.y)
            pt = self._screen_point(x, y)
            user32.SetCursorPos(pt.x, pt.y)
        else:
            user32.PostMessageW(self.hwnd, WM_MOUSEMOVE, 0, lp(x, y))
        time.sleep(0.08)

    def click(self, x: int, y: int, right: bool = False):
        x, y = self.scale(x, y)
        if self.real_mouse:
            self._foreground()
            if self.old_cursor is None:
                p = wt.POINT(0, 0)
                user32.GetCursorPos(ctypes.byref(p))
                self.old_cursor = (p.x, p.y)
            pt = self._screen_point(x, y)
            user32.SetCursorPos(pt.x, pt.y)
            time.sleep(0.12)
            down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
            user32.mouse_event(down, 0, 0, 0, 0)
            time.sleep(0.1)
            user32.mouse_event(up, 0, 0, 0, 0)
        else:
            if right:
                user32.PostMessageW(self.hwnd, WM_RBUTTONDOWN, 2, lp(x, y))
                time.sleep(0.05)
                user32.PostMessageW(self.hwnd, WM_RBUTTONUP, 0, lp(x, y))
            else:
                user32.PostMessageW(self.hwnd, WM_MOUSEMOVE, 0, lp(x, y))
                time.sleep(0.05)
                user32.PostMessageW(self.hwnd, WM_LBUTTONDOWN, 1, lp(x, y))
                time.sleep(0.05)
                user32.PostMessageW(self.hwnd, WM_LBUTTONUP, 0, lp(x, y))
        time.sleep(0.08)

    def key(self, name: str | int):
        code = vk(name)
        user32.PostMessageW(self.hwnd, WM_KEYDOWN, code, 0)
        time.sleep(0.06)
        user32.PostMessageW(self.hwnd, WM_KEYUP, code, 0)
        time.sleep(0.08)

    def snap(self, name: str):
        img = grab(self.hwnd)
        path = self.out / (name + ".png")
        img.save(path)
        self.logline("snap %s %dx%d" % (path, img.width, img.height))

    def close(self):
        if self.old_cursor is not None:
            user32.SetCursorPos(*self.old_cursor)
        self.log.close()


def run_step(p: Probe, step: dict):
    if "move" in step:
        p.move(*step["move"])
    if "click" in step:
        p.click(*step["click"])
    if "rightclick" in step:
        p.click(*step["rightclick"], right=True)
    if "key" in step:
        p.key(step["key"])
    wait_ms = int(step.get("wait_ms", 500))
    if step.get("snap", True):
        time.sleep(wait_ms / 1000)
        p.snap(step.get("name", "step"))
    else:
        time.sleep(wait_ms / 1000)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", help="original game exe")
    ap.add_argument("--project", help="Ren'Py project directory")
    ap.add_argument("--renpy-sdk", default=os.environ.get("RENPY_SDK", ""))
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--vsize", default="", help="override plan vsize, e.g. 1280x960")
    ap.add_argument("--onscreen", action="store_true", help="do not move the window off-screen")
    ap.add_argument("--real-mouse", action="store_true",
                    help="use the real cursor (requires --onscreen); steals focus and moves the cursor, only with the user present and explicitly agreeing")
    ap.add_argument("--keep-alive", action="store_true")
    a = ap.parse_args()
    if a.real_mouse and not a.onscreen:
        ap.error("--real-mouse requires --onscreen")

    plan = json.loads(pathlib.Path(a.plan).read_text(encoding="utf-8"))
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    vs = a.vsize or plan.get("vsize", "1280x960")
    vw, vh = map(int, vs.lower().split("x"))

    if a.exe:
        exe = pathlib.Path(a.exe)
        cmd = [str(exe)]
        cwd = str(exe.parent)
    elif a.project:
        if not a.renpy_sdk:
            ap.error("--renpy-sdk or RENPY_SDK is required with --project")
        sdk = pathlib.Path(a.renpy_sdk)
        cmd = [str(sdk / "renpy.exe"), str(pathlib.Path(a.project))]
        cwd = str(sdk)
    else:
        ap.error("one of --exe / --project is required")

    proc = subprocess.Popen(cmd, cwd=cwd)
    hwnd = 0
    deadline = time.time() + 40
    while time.time() < deadline:
        ws = windows(proc.pid)
        if ws:
            hwnd = max(ws, key=lambda h: client_size(h)[0] * client_size(h)[1])
            break
        if proc.poll() is not None:
            print("process exited early", proc.returncode)
            return 1
        time.sleep(0.1)
    if not hwnd:
        print("no game window")
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return 1

    if not a.onscreen:
        user32.SetWindowPos(hwnd, 0, -4000, 100, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    user32.SetForegroundWindow(hwnd) if a.real_mouse else None

    p = Probe(hwnd, out, (vw, vh), a.real_mouse, a.onscreen)
    p.logline("window=%#x client=%dx%d vsize=%dx%d real_mouse=%s" %
              (hwnd, *client_size(hwnd), vw, vh, a.real_mouse))
    time.sleep(int(plan.get("startup_ms", 10000)) / 1000)
    try:
        p.snap("00_boot")
        for i, step in enumerate(plan.get("steps", []), 1):
            if not step.get("name"):
                step["name"] = "%02d_step" % i
            p.logline("step %02d %s" % (i, step["name"]))
            run_step(p, step)
    finally:
        p.close()
        if not a.keep_alive and proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
