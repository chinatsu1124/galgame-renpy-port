"""Decode KiriKiri 'simple crypt' text (FE FE <mode> FF FE ...) -> UTF-8. usage: krtext.py <in> [<out>] | --tree <dir> <outdir>"""
import os, struct, sys, zlib

def decode(b):
    if b[:2] != b'\xfe\xfe':
        if b[:2] == b'\xff\xfe': return b[2:].decode('utf-16le', 'replace')
        try: return b.decode('utf-8')
        except UnicodeDecodeError: return b.decode('cp932', 'replace')
    mode = b[2]; body = b[5:]
    if mode == 2:
        csz, usz = struct.unpack('<qq', body[:16]); return zlib.decompress(body[16:16+csz]).decode('utf-16le', 'replace')
    cs = struct.unpack('<%dH' % (len(body)//2), body[:len(body)//2*2]); out = []
    for c in cs:
        if mode == 1: c = ((c & 0xaaaa) >> 1) | ((c & 0x5555) << 1)
        elif c >= 0x20: c ^= (((c & 0xfe) << 8) ^ 1)
        out.append(c)
    return struct.pack('<%dH' % len(out), *out).decode('utf-16le', 'replace')

TXT = ('.tjs', '.ks', '.txt', '.csv', '.ini', '.func', '.stand', '.sli', '.asd')
if __name__ == '__main__':
    if sys.argv[1] == '--tree':
        src, dst = sys.argv[2:4]
        for r, _, fs in os.walk(src):
            for f in fs:
                if not f.lower().endswith(TXT): continue
                p = os.path.join(r, f); b = open(p, 'rb').read()
                if b[:8] == b'TJS2100\0': continue
                q = os.path.join(dst, os.path.relpath(p, src)); os.makedirs(os.path.dirname(q), exist_ok=True)
                open(q, 'w', encoding='utf-8').write(decode(b))
    else:
        t = decode(open(sys.argv[1], 'rb').read())
        if len(sys.argv) > 2: open(sys.argv[2], 'w', encoding='utf-8').write(t)
        else: sys.stdout.write(t)
