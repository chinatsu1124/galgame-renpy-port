"""Background probe/capture for an original Windows game exe (written for KiriKiri Z; works for most single-window engines; Windows Python only).

Launches the exe, moves every top-level window of the process off-screen as soon as it appears
(no focus steal, no cursor movement), PostMessage input, PrintWindow capture.

    python -I win_bg_probe.py --exe "D:\\games\\xxx\\game.exe" --out D:\\work\\ref\\probe \
        --steps "boot:8000" "t1:1500:click:640,600"

steps: name:wait_ms[:action]  action = none | click:X,Y | rclick:X,Y | key:VK | clicks:N,X,Y
--vsize 1280x720: X,Y are in that virtual space and get scaled to the real client size (window size varies with DPI / config).
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import os
import pathlib
import subprocess
import sys
import time

if os.name != 'nt':
    sys.exit('Windows Python only')
from PIL import Image

user32 = ctypes.WinDLL('user32', use_last_error=True)
# KiriKiri Z is DPI-aware: be per-monitor aware too so client rect / PrintWindow use physical pixels.
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x4, 0x10
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP = 0x200, 0x201, 0x202, 0x204, 0x205
WM_KEYDOWN, WM_KEYUP = 0x100, 0x101
PW_RENDERFULLCONTENT = 2


def text(h, fn):
    b = ctypes.create_unicode_buffer(256); fn(h, b, 256); return b.value


def windows(pid):
    out = []

    def cb(h, _):
        p = wt.DWORD(); user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(h):
            out.append(h)
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def client_size(h):
    r = wt.RECT(); user32.GetClientRect(h, ctypes.byref(r)); return r.right, r.bottom


def grab(h):
    w, hh = client_size(h)
    hdc = user32.GetDC(h); mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, hh); gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(h, mdc, PW_RENDERFULLCONTENT | 1)  # client only
    buf = ctypes.create_string_buffer(w * hh * 4)

    class BIH(ctypes.Structure):
        _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD),
                    ('biBitCount', wt.WORD), ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD),
                    ('biXPelsPerMeter', wt.LONG), ('biYPelsPerMeter', wt.LONG), ('biClrUsed', wt.DWORD),
                    ('biClrImportant', wt.DWORD)]
    bih = BIH(ctypes.sizeof(BIH), w, -hh, 1, 32, 0, 0, 0, 0, 0, 0)
    gdi32.GetDIBits(mdc, bmp, 0, hh, buf, ctypes.byref(bih), 0)
    gdi32.DeleteObject(bmp); gdi32.DeleteDC(mdc); user32.ReleaseDC(h, hdc)
    return Image.frombuffer('RGBA', (w, hh), buf.raw, 'raw', 'BGRA', 0, 1).convert('RGB')


def lp(x, y):
    return (y & 0xFFFF) << 16 | (x & 0xFFFF)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--steps', nargs='*', default=['boot:10000'])
    ap.add_argument('--onscreen', action='store_true')
    ap.add_argument('--vsize', default='')
    ap.add_argument('--keep-alive', action='store_true')
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    exe = pathlib.Path(a.exe)
    proc = subprocess.Popen([str(exe)], cwd=str(exe.parent))
    moved = set(); main_h = 0
    log = open(out / '_log.txt', 'w', encoding='utf-8')

    def tick(ms):
        nonlocal main_h
        end = time.time() + ms / 1000
        while time.time() < end:
            if proc.poll() is not None:
                return False
            for h in windows(proc.pid):
                if h not in moved:
                    moved.add(h)
                    msg = f'window {h:#x} class={text(h, user32.GetClassNameW)!r} title={text(h, user32.GetWindowTextW)!r} client={client_size(h)}'
                    print(msg); log.write(msg + '\n'); log.flush()
                    if not a.onscreen:
                        user32.SetWindowPos(h, 0, -4000, 100, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                cw, ch = client_size(h)
                if cw >= 600 and (not main_h or main_h not in windows(proc.pid)):
                    main_h = h
            time.sleep(0.05)
        return True

    def sc(x, y):
        if a.vsize and main_h:
            vw, vh = map(int, a.vsize.lower().split('x')); cw, ch = client_size(main_h)
            return int(round(x * cw / vw)), int(round(y * ch / vh))
        return x, y

    for st in a.steps:
        parts = st.split(':')
        name, ms = parts[0], int(parts[1]); act = ':'.join(parts[2:]) if len(parts) > 2 else 'none'
        if not main_h:
            tick(300)
        if act.startswith('click:') and main_h:
            x, y = sc(*map(int, act[6:].split(',')))
            user32.PostMessageW(main_h, WM_MOUSEMOVE, 0, lp(x, y)); time.sleep(0.05)
            user32.PostMessageW(main_h, WM_LBUTTONDOWN, 1, lp(x, y)); time.sleep(0.05)
            user32.PostMessageW(main_h, WM_LBUTTONUP, 0, lp(x, y))
        elif act.startswith('rclick:') and main_h:
            x, y = sc(*map(int, act[7:].split(',')))
            user32.PostMessageW(main_h, WM_RBUTTONDOWN, 2, lp(x, y)); time.sleep(0.05)
            user32.PostMessageW(main_h, WM_RBUTTONUP, 0, lp(x, y))
        elif act.startswith('clicks:') and main_h:
            n, x, y = map(int, act[7:].split(',')); x, y = sc(x, y)
            for _ in range(n):
                user32.PostMessageW(main_h, WM_LBUTTONDOWN, 1, lp(x, y)); time.sleep(0.03)
                user32.PostMessageW(main_h, WM_LBUTTONUP, 0, lp(x, y)); time.sleep(0.25)
        elif act.startswith('key:') and main_h:
            vk = int(act[4:], 0)
            user32.PostMessageW(main_h, WM_KEYDOWN, vk, 0); time.sleep(0.05)
            user32.PostMessageW(main_h, WM_KEYUP, vk, 0)
        if not tick(ms):
            print('process exited', proc.returncode); log.write(f'exited {proc.returncode}\n'); break
        if main_h and not name.endswith('-'):
            grab(main_h).save(out / f'{name}.png'); print('shot', name)
    if not a.keep_alive and proc.poll() is None:
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
