"""TLG5 -> PIL Image via native/libtlg5.so (build: gcc -O2 -shared -fPIC -o native/libtlg5.so native/tlg5.c)."""
import ctypes
import os

from PIL import Image

_lib = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'native', 'libtlg5.so'))
_lib.tlg5_decode.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]


def load(path_or_bytes):
    d = path_or_bytes if isinstance(path_or_bytes, bytes) else open(path_or_bytes, 'rb').read()
    w, h = ctypes.c_int(), ctypes.c_int()
    if _lib.tlg5_decode(d, len(d), None, ctypes.byref(w), ctypes.byref(h)):
        raise ValueError('not TLG5')
    buf = ctypes.create_string_buffer(w.value * h.value * 4)
    rc = _lib.tlg5_decode(d, len(d), buf, ctypes.byref(w), ctypes.byref(h))
    if rc:
        raise ValueError(f'tlg5 decode error {rc}')
    return Image.frombuffer('RGBA', (w.value, h.value), buf.raw, 'raw', 'RGBA', 0, 1)
