#!/usr/bin/env python3
"""QLiE FilePackVer1.0 / 2.0 extractor (also used by some fan-translation patch packs).

Ported from GARbro ArcFormats/Qlie (ArcQLIE.cs / Encryption.cs). PackVer1.0 is ambiguous — it may use
  V1 index (no hash) + V1 encryption, V1 index + V2 encryption, or V2 index (with hash) + V2 encryption;
all share the 'FilePackVer1.0' signature → try each, keep the first that parses sanely.
Decompression (1PC\\xFF) reuses qlie_unpack_v3.decompress_1pc.

usage: python3 tools/qlie_unpack_v1.py <pack> <out_dir>
"""
import pathlib, struct, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from qlie_unpack_v3 import decompress_1pc, p_add_d  # noqa: E402

NAME_KEY = 0xC4


def name_v1(raw: bytes) -> bytes:
    key = NAME_KEY ^ 0x3E
    return bytes(b ^ ((((k + 1) ^ key) + k + 1) & 0xFF) for k, b in enumerate(raw))


def name_v2(raw: bytes) -> bytes:
    key = len(raw) + (NAME_KEY ^ 0x3E)
    return bytes(b ^ ((((k + 1) ^ key) + k + 1) & 0xFF) for k, b in enumerate(raw))


def decrypt(data: bytes, v2: bool) -> bytes:
    n = len(data)
    x = ((n if v2 else 0) ^ 0xFEC9753E) & 0xFFFFFFFF
    xor = x | (x << 32)
    h = 0xA73C5F9DA73C5F9D
    out = bytearray(data)
    for i in range(n // 8):
        h = p_add_d(h, 0xCE24F523CE24F523) ^ xor
        (enc,) = struct.unpack_from("<Q", data, i * 8)
        xor = enc ^ h
        struct.pack_into("<Q", out, i * 8, xor)
    return bytes(out)


SCHEMES = (("v1idx+v1enc", False, False), ("v1idx+v2enc", False, True), ("v2idx+v2enc", True, True))


def parse(pack: bytes):
    tail = len(pack) - 0x1C
    if not pack[tail:tail + 11] == b"FilePackVer":
        raise ValueError("not a QLiE pack")
    count, index_off = struct.unpack_from("<iq", pack, tail + 0x10)
    for label, with_hash, v2 in SCHEMES:
        pos, ents, ok = index_off, [], True
        try:
            for _ in range(count):
                (nl,) = struct.unpack_from("<H", pack, pos); pos += 2
                if nl > 0x100:
                    ok = False; break
                raw = pack[pos:pos + nl]; pos += nl
                name = (name_v2 if v2 else name_v1)(raw).decode("cp932")
                off, size, usize, packed, method = struct.unpack_from("<qIIii", pack, pos); pos += 24
                if with_hash:
                    pos += 4
                if off < 0 or off + size > len(pack) or not name.isprintable():
                    ok = False; break
                ents.append((name, off, size, usize, packed, method))
        except (struct.error, UnicodeDecodeError):
            ok = False
        if ok:
            return label, v2, ents
    raise ValueError("no scheme matched")


def main():
    src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    pack = src.read_bytes()
    label, v2, ents = parse(pack)
    print(f"{src.name}: {len(ents)} entries, scheme {label}")
    for name, off, size, usize, packed, method in ents:
        data = pack[off:off + size]
        if method:
            data = decrypt(data, v2)
        if packed:
            data = decompress_1pc(data) or data
        dst = out / name.replace("\\", "/")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)


if __name__ == "__main__":
    main()
