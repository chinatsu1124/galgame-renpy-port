"""Minimal PSB / MDF reader (KiriKiri Z .scn / .psb / .pimg) -> Python objects."""
import struct, zlib, sys, json

def unmdf(b):
    if b[:4] == b'mdf\0':
        return zlib.decompress(b[8:])
    return b

class PSB:
    def __init__(self, data):
        self.d = d = unmdf(data)
        assert d[:4] == b'PSB\0', d[:4]
        self.version, self.enc = struct.unpack_from('<HH', d, 4)
        (self.hlen, o_names, o_str, o_strdata, o_coff, o_clen, o_cdata,
         self.o_root) = struct.unpack_from('<8I', d, 8)
        p = o_names
        charset, p = self._arr(p); namedata, p = self._arr(p); nameidx, p = self._arr(p)
        self.names = []
        for idx in nameidx:
            out = []; ch = namedata[idx]
            while ch != 0:
                code = namedata[ch]; out.append(ch - charset[code]); ch = code
            self.names.append(bytes(reversed(out)).decode('utf-8', 'replace'))
        stroffs, _ = self._arr(o_str)
        self.strings = []
        for so in stroffs:
            s = o_strdata + so; e = d.index(b'\0', s)
            self.strings.append(d[s:e].decode('utf-8', 'replace'))
        coffs, _ = self._arr(o_coff); clens, _ = self._arr(o_clen)
        self.chunks = [d[o_cdata + o:o_cdata + o + l] for o, l in zip(coffs, clens)]

    def _arr(self, p):
        d = self.d; t = d[p]; assert 0x0D <= t <= 0x14, hex(t)
        n = t - 0x0C; cnt = int.from_bytes(d[p+1:p+1+n], 'little'); p += 1 + n
        e = d[p] - 0x0C; p += 1
        vals = [int.from_bytes(d[p+i*e:p+(i+1)*e], 'little') for i in range(cnt)]
        return vals, p + cnt * e

    def val(self, p):
        d = self.d; t = d[p]
        if t in (0, 1): return None
        if t == 2: return False
        if t == 3: return True
        if 4 <= t <= 0x0C:
            n = t - 4; return int.from_bytes(d[p+1:p+1+n], 'little', signed=True) if n else 0
        if 0x0D <= t <= 0x14: return self._arr(p)[0]
        if 0x15 <= t <= 0x18:
            return self.strings[int.from_bytes(d[p+1:p+1+t-0x14], 'little')]
        if 0x19 <= t <= 0x1C:
            return {'$chunk': int.from_bytes(d[p+1:p+1+t-0x18], 'little')}
        if t == 0x1D: return 0.0
        if t == 0x1E: return struct.unpack_from('<f', d, p+1)[0]
        if t == 0x1F: return struct.unpack_from('<d', d, p+1)[0]
        if t == 0x20:
            offs, q = self._arr(p+1); return [self.val(q + o) for o in offs]
        if t == 0x21:
            if self.version == 1:
                raise NotImplementedError('psb v1 objects')
            keys, q = self._arr(p+1); offs, q = self._arr(q)
            return {self.names[k]: self.val(q + o) for k, o in zip(keys, offs)}
        if 0x22 <= t <= 0x25:
            return {'$xchunk': int.from_bytes(d[p+1:p+1+t-0x21], 'little')}
        raise ValueError(f'type {t:#x} at {p:#x}')

    def root(self): return self.val(self.o_root)

def load(path):
    return PSB(open(path, 'rb').read()).root()

if __name__ == '__main__':
    print(json.dumps(load(sys.argv[1]), ensure_ascii=False, indent=1, default=str))
