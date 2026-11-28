#!/usr/bin/env python3
"""Entis GLS ERISA-Archive（.noa）读取 / 解包（按 GARbro ArcFormats/Entis/ArcNOA.cs 移植，2026-11-26）。

    python3 noa.py list <file.noa>
    python3 noa.py extract <file.noa> <out_dir>
加密类型：0 = 原样；0x80000010 = ERISA 压缩（ErisaNemesis，未实现，遇到时报出）；0x40000000 = BSHF（需密码，未实现）。
"""
import collections, os, struct, sys

ENC = {0: "raw", 0x80000010: "erisa", 0x40000000: "bshf", 0x20000000: "simple32", 0xC0000010: "erisacrypt", 0xA0000010: "erisacrypt32"}


def entries(path):
    f = open(path, "rb")
    hdr = f.read(0x40)
    assert hdr[:8] == b"Entis\x1a\0\0" and struct.unpack_from("<I", hdr, 8)[0] == 0x02000400, "not NOA"
    out = []

    def dirent(off, cur):
        f.seek(off)
        assert f.read(8) == b"DirEntry", hex(off)
        size, = struct.unpack("<q", f.read(8))
        buf = f.read(size)
        n, = struct.unpack_from("<i", buf, 0)
        p = 4
        for _ in range(n):
            esize, attr, enc, eoff = struct.unpack_from("<QIIq", buf, p)
            p += 8 + 4 + 4 + 0x10
            xl, = struct.unpack_from("<I", buf, p); p += 4 + xl
            nl, = struct.unpack_from("<I", buf, p); p += 4
            name = buf[p:p + nl].split(b"\0")[0].decode("cp932", "replace"); p += nl
            full = f"{cur}/{name}" if cur else name
            aoff = off + eoff
            if attr == 0x10:
                pos = f.tell(); dirent(aoff + 0x10, full); f.seek(pos)
            elif attr in (0x20, 0x40):
                break
            else:
                out.append((full, esize, attr, enc, aoff))
    dirent(0x40, "")
    return f, out


def read(f, e):
    name, esize, attr, enc, off = e
    f.seek(off + 8)
    size, = struct.unpack("<Q", f.read(8))
    if size <= 4:
        return b""
    if enc != 0:
        raise NotImplementedError(f"{name}: {ENC.get(enc, hex(enc))}")
    return f.read(size)


if __name__ == "__main__":
    cmd, path = sys.argv[1], sys.argv[2]
    f, es = entries(path)
    if cmd == "list":
        c = collections.Counter((ENC.get(e[3], hex(e[3])), os.path.splitext(e[0])[1].lower()) for e in es)
        print(len(es), "entries;", sum(e[1] for e in es) // 2**20, "MiB")
        for k, v in c.most_common(): print("  ", k, v)
        for e in es[:8]: print("  ", e[0], e[1], ENC.get(e[3], hex(e[3])))
    elif cmd == "extract":
        od = sys.argv[3]; bad = collections.Counter()
        for e in es:
            try: data = read(f, e)
            except NotImplementedError as x: bad[str(x).split(": ")[1]] += 1; continue
            p = os.path.join(od, *e[0].split("/")); os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(data)
        print(len(es) - sum(bad.values()), "extracted; skipped", dict(bad))
