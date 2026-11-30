#!/usr/bin/env python3
"""KBAD100 (.pbd) reader: MessagePack-like, little-endian lengths/ints, UTF-16LE strings.
usage: kbad.py <file.pbd> [--json out.json]"""
import json, struct, sys


class R:
    def __init__(self, d):
        self.d, self.i = d, 0

    def take(self, n):
        b = self.d[self.i:self.i + n]
        self.i += n
        return b

    def u(self, fmt):
        v = struct.unpack_from('<' + fmt, self.d, self.i)[0]
        self.i += struct.calcsize(fmt)
        return v

    def s(self, n):
        return self.take(n * 2).decode('utf-16le')

    def val(self):
        c = self.d[self.i]; self.i += 1
        if c <= 0x7f: return c
        if 0x80 <= c <= 0x8f: return self.map(c & 15)
        if 0x90 <= c <= 0x9f: return [self.val() for _ in range(c & 15)]
        if 0xa0 <= c <= 0xbf: return self.s(c & 31)
        if c >= 0xe0: return c - 256
        if c in (0xc0, 0xc1): return None       # c1 = TJS void
        if c == 0xc2: return False
        if c == 0xc3: return True
        if c == 0xc4: return self.s(self.u('B'))        # 本格式里 c4/c5/c6 是长字符串（字符数）
        if c == 0xc5: return self.s(self.u('H'))
        if c == 0xc6: return self.s(self.u('I'))
        if c == 0xca: return self.u('f')
        if c == 0xcb: return self.u('d')
        if c == 0xcc: return self.u('B')
        if c == 0xcd: return self.u('H')
        if c == 0xce: return self.u('I')
        if c == 0xcf: return self.u('Q')
        if c == 0xd0: return self.u('b')
        if c == 0xd1: return self.u('h')
        if c == 0xd2: return self.u('i')
        if c == 0xd3: return self.u('q')
        if c == 0xd9: return self.s(self.u('B'))
        if c == 0xda: return self.s(self.u('H'))
        if c == 0xdb: return self.s(self.u('I'))
        if c == 0xdc: return [self.val() for _ in range(self.u('H'))]
        if c == 0xdd: return [self.val() for _ in range(self.u('I'))]
        if c == 0xde: return self.map(self.u('H'))
        if c == 0xdf: return self.map(self.u('I'))
        raise ValueError('code %02x at %d' % (c, self.i - 1))

    def map(self, n):
        out = {}
        for _ in range(n):
            k = self.val()
            out[k if isinstance(k, (str, int)) else str(k)] = self.val()
        return out


def load(path):
    d = open(path, 'rb').read()
    assert d[:8] == b'KBAD100\0', d[:8]
    r = R(d)
    r.i = 8
    return r.val()


if __name__ == '__main__':
    o = load(sys.argv[1])
    s = json.dumps(o, ensure_ascii=False, default=lambda b: 'bytes%d' % len(b))
    if '--json' in sys.argv:
        open(sys.argv[sys.argv.index('--json') + 1], 'w', encoding='utf-8').write(s)
    else:
        print(s[:3000])
