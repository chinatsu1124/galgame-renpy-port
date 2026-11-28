#!/usr/bin/env python3
"""
QLiE FilePackVer3.1 extractor.

Reversed from an engine exe (FilePackVer3.1 build); evidence in
the original exe (Ghidra):

- FUN_004e9b54  load: EOF-0x1c trailer "FilePackVer3.1\\0\\0" + u32 count + u64 dir pos
- FUN_004e9874  index block: EOF-0x440, [0:32] encrypted magic, [0x24:0x124] key table,
                [0x434] u32 count, [0x438] u64 dir pos
- FUN_004e2578  key = hash(key_table) & 0xfffffff
- FUN_004e10ec  directory name: u16 len, len UTF-16LE chars XORed with a
                per-entry u16 keystream seeded from (key, len)
- FUN_004e182c  data cipher: 8-byte blocks, plaintext-feedback keystream
                keyed by (length + key)
"""

from __future__ import annotations

import argparse
import pathlib
import struct

MAGIC_TRAILER = b"FilePackVer3.1\0\0"
MAGIC_INDEX = "8hr48uky,8ugi8ewra4g8d5vbf5hb5s6"
INDEX_BLOCK_SIZE = 0x440
KEY_TABLE_OFFSET = 0x24
KEY_TABLE_SIZE = 0x100
RECORD_SIZE = 0x1C


def _rol32(value: int, bits: int) -> int:
    return ((value << bits) | (value >> (32 - bits))) & 0xFFFFFFFF


def key_table_hash(table: bytes) -> int:
    """FUN_004e2578: fold the 0x100-byte key table into the pack key."""
    if len(table) < 8:
        return 0
    acc = 0
    counter = 0
    deltas = (0x6C59, 0x5CA9, 0x6C59, 0x5CA9)
    for i in range(0, len(table) & ~7, 8):
        lanes = [((counter >> (16 * j)) - deltas[j]) & 0xFFFF for j in range(4)]
        counter = sum(lane << (16 * j) for j, lane in enumerate(lanes))
        chunk = int.from_bytes(table[i : i + 8], "little") ^ counter
        summed = 0
        for j in range(4):
            lane = (((acc >> (16 * j)) & 0xFFFF) + ((chunk >> (16 * j)) & 0xFFFF)) & 0xFFFF
            summed |= lane << (16 * j)
        acc = (_rol32((summed >> 32) & 0xFFFFFFFF, 3) << 32) | _rol32(summed & 0xFFFFFFFF, 3)

    def s16(x: int) -> int:
        return x - 0x10000 if x & 0x8000 else x

    a = [(acc >> (16 * j)) & 0xFFFF for j in range(4)]
    return (s16(a[0]) * s16(a[2]) + s16(a[1]) * s16(a[3])) & 0xFFFFFFFF


def decrypt_name(raw: bytes, key: int) -> tuple[str, int]:
    """FUN_004e10ec: returns (name, consumed bytes). Names are UTF-16LE."""
    (length,) = struct.unpack_from("<h", raw, 0)
    if length < 0:
        raise ValueError("negative name length")
    seed = (key ^ (key >> 16) ^ length ^ 0x3E13 ^ (length * length)) & 0xFFFF
    k = seed
    out = []
    words = struct.unpack_from(f"<{length}H", raw, 2)
    for i, word in enumerate(words):
        x = (i + k * 8 + seed) & 0xFFFFFFFF
        k = x & 0xFFFF
        out.append(word ^ (x & 0xFFFF))
    return "".join(chr(c) for c in out), 2 + length * 2


def cipher_blocks(data: bytes, key: int) -> bytes:
    """FUN_004e182c: decrypt 8-byte blocks; keystream feeds on plaintext."""
    length = len(data)
    k = 0xA73C5F9DA73C5F9D
    iv = ((length + key) & 0xFFFFFFFF) ^ 0xFEC9753E
    iv |= iv << 32
    out = bytearray()
    for i in range(0, length & ~7, 8):
        lo = (k + 0xCE24F523) & 0xFFFFFFFF
        hi = ((k >> 32) + 0xCE24F523) & 0xFFFFFFFF
        k = ((hi << 32) | lo) ^ iv
        block = int.from_bytes(data[i : i + 8], "little") ^ k
        out += block.to_bytes(8, "little")
        iv = block
    out += data[length & ~7 :]
    return bytes(out)


class PackEntry:
    def __init__(self, name: str, offset: int, size: int, field2: int, code1: int, code2: int, hash_value: int):
        self.name = name
        self.offset = offset
        self.size = size
        self.field2 = field2
        self.code1 = code1
        self.code2 = code2
        self.hash = hash_value


def _seed_expand(seed: int, constant: int, words: int = 0x40) -> list[int]:
    """FUN_004e8e28 / FUN_004e90fc: multiply-fold keystream table expansion."""
    table = []
    for _ in range(words):
        t = ((seed ^ constant) * constant) & 0xFFFFFFFFFFFFFFFF
        seed = ((t & 0xFFFFFFFF) + (t >> 32)) & 0xFFFFFFFF
        table.append(seed)
    return table


def _codec_seed(name: str, data_len: int, aux: int, c1: int, c2: int, c3: int, len_mul: int, final_mul: int) -> int:
    """FUN_004e8e64 / FUN_004e9138: seed from wide name, data length and pack key."""
    s = c1
    x = c2
    for i, ch in enumerate(name):
        s = (s + (ord(ch) << (i & 7))) & 0xFFFFFFFF
        x ^= s
    inner = ((data_len ^ c3 ^ s) + s + data_len + (data_len & 0xFFFFFF) * len_mul) & 0xFFFFFFFFFFFFFFFF
    inner = (inner ^ aux) & 0xFFFFFFFF
    return (((x + inner) & 0xFFFFFF) * final_mul) & 0xFFFFFFFF


def _lane_add16(a: int, b: int) -> int:
    out = 0
    for shift in range(0, 64, 16):
        out |= ((((a >> shift) & 0xFFFF) + ((b >> shift) & 0xFFFF)) & 0xFFFF) << shift
    return out


def _byte_add(a: int, b: int) -> int:
    out = 0
    for shift in range(0, 64, 8):
        out |= ((((a >> shift) & 0xFF) + ((b >> shift) & 0xFF)) & 0xFF) << shift
    return out


def _codec_crypt(data: bytes, table: list[int], keyfile: bytes | None, decrypt: bool) -> bytes:
    """FUN_004e8f28/FUN_004e8fe4 (codec1) and FUN_004e91f4/FUN_004e92dc (codec2)."""
    tbl = b"".join(w.to_bytes(4, "little") for w in table)
    state = int.from_bytes(tbl[0x18:0x20], "little")
    if keyfile is None:
        u = (int.from_bytes(tbl[0x34:0x38], "little") & 0xF) * 8
    else:
        u = (int.from_bytes(tbl[0x20:0x24], "little") & 0xD) * 8
    out = bytearray()
    for i in range(0, len(data) & ~7, 8):
        if keyfile is None:
            t = int.from_bytes(tbl[u : u + 8], "little")
        else:
            t = int.from_bytes(tbl[(u & 0xF) * 8 : (u & 0xF) * 8 + 8], "little") ^ int.from_bytes(
                keyfile[u * 8 : u * 8 + 8], "little"
            )
        k_lo = (((state ^ t) & 0xFFFFFFFF) + (t & 0xFFFFFFFF)) & 0xFFFFFFFF
        k_hi = ((((state ^ t) >> 32) & 0xFFFFFFFF) + (t >> 32)) & 0xFFFFFFFF
        k = (k_hi << 32) | k_lo
        block_in = int.from_bytes(data[i : i + 8], "little")
        block_out = block_in ^ k
        out += block_out.to_bytes(8, "little")
        feedback = block_out if decrypt else block_in
        m = _byte_add(k, feedback) ^ feedback
        m = (((m >> 32) << 1) & 0xFFFFFFFF) << 32 | ((m & 0xFFFFFFFF) << 1) & 0xFFFFFFFF
        state = _lane_add16(m, feedback)
        u = (u + (8 if keyfile is None else 1)) & 0x7F
    out += data[len(data) & ~7 :]
    return bytes(out)


def decrypt_entry_data(data: bytes, entry: "PackEntry", pack_key: int, keyfile: bytes | None) -> bytes:
    """Apply the entry's encryption codec (record field code2 @ +0x14)."""
    if entry.code2 == 0:
        return data
    if entry.code2 == 1:
        seed = _codec_seed(entry.name, entry.size, pack_key, 0x85F532, 0x33F641, 0x8F32DC, 7, 9)
        table = _seed_expand(seed, 0x8DF21431)
        return _codec_crypt(data, table, None, decrypt=True)
    if entry.code2 == 2:
        seed = _codec_seed(entry.name, entry.size, pack_key, 0x86F7E2, 0x4437F1, 0x56E213, 0xD, 0xD)
        table = _seed_expand(seed, 0x8A77F473)
        return _codec_crypt(data, table, keyfile, decrypt=True)
    raise ValueError(f"unsupported code function {entry.code2}")


def parse_pack(pack: bytes, base: int = 0) -> tuple[int, list[PackEntry]]:
    """Returns (pack key, entries). `base` is the archive offset inside a bigger file."""
    if pack[len(pack) - 0x1C : len(pack) - 0x1C + 16] != MAGIC_TRAILER:
        raise ValueError("not a FilePackVer3.1 archive")
    block = pack[len(pack) - INDEX_BLOCK_SIZE :]
    key = key_table_hash(block[KEY_TABLE_OFFSET : KEY_TABLE_OFFSET + KEY_TABLE_SIZE]) & 0xFFFFFFF
    if cipher_blocks(block[:32], key).decode("ascii", "replace") != MAGIC_INDEX:
        raise ValueError("index magic mismatch (key derivation or cipher is off)")
    count = struct.unpack_from("<I", block, 0x434)[0]
    dir_pos = struct.unpack_from("<Q", block, 0x438)[0]

    entries = []
    pos = base + dir_pos
    for _ in range(count):
        name, used = decrypt_name(pack[pos:], key)
        rec = pack[pos + used : pos + used + RECORD_SIZE]
        offset, size, field2, code1, code2, hash_value = struct.unpack("<QIIII I".replace(" ", ""), rec)
        entries.append(PackEntry(name, offset, size, field2, code1, code2, hash_value))
        pos += used + RECORD_SIZE
    return key, entries


def build_keybuffer(keyfile_plain: bytes) -> bytes:
    """FUN_004e9ecc: 0x400-byte codec2 key buffer. Deterministic table XOR-mixed
    with bytes of the decrypted pack_keyfile entry via a walking index."""
    buf = bytearray(0x400)
    for i in range(0x100):
        v = (i + 3) * (i + 7)
        if i % 3 != 0:
            v = -v
        buf[i * 4 : i * 4 + 4] = (v & 0xFFFFFFFF).to_bytes(4, "little")
    n = len(keyfile_plain)
    if n > 0x7F:
        walk = keyfile_plain[0x31] % 0x49 + 0x80
        step = keyfile_plain[0x4F]
        for j in range(0x400):
            walk = (walk + step % 7 + 7) % n
            buf[j] ^= keyfile_plain[walk]
    return bytes(buf)


def extract_entry(pack: bytes, entry: PackEntry, pack_key: int, keybuffer: bytes | None) -> bytes:
    """Full read path of FUN_004e966c: raw slice -> codec (code2) -> 1PC (code1)."""
    from qlie_unpack_v3 import decompress_1pc

    data = pack[entry.offset : entry.offset + entry.size]
    if key_table_hash(data) != entry.hash:
        raise ValueError(f"{entry.name}: stored-data hash mismatch")
    if entry.code2:
        data = decrypt_entry_data(data, entry, pack_key, keybuffer)
    if entry.code1:
        out = decompress_1pc(data)
        if out is None:
            raise ValueError(f"{entry.name}: not a 1PC stream")
        data = out
        if len(data) != entry.field2:
            raise ValueError(f"{entry.name}: unpacked size mismatch {len(data)} != {entry.field2:#x}")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract QLiE FilePackVer3.1 archives.")
    parser.add_argument("pack", type=pathlib.Path)
    parser.add_argument("output_dir", type=pathlib.Path, nargs="?", default=None)
    parser.add_argument("--list", action="store_true", help="List entries only")
    parser.add_argument("--only-prefix", default=None,
                        help="只解出这个前缀的条目，例如 画像\\\\movie\\\\（3.5GB 全解没必要）")
    args = parser.parse_args()

    pack = args.pack.read_bytes()
    key, entries = parse_pack(pack)
    print(f"key={key:#x} entries={len(entries)}")
    if args.list or args.output_dir is None:
        for entry in entries:
            print(
                f"{entry.name}\toffset={entry.offset:#x}\tsize={entry.size:#x}"
                f"\tunpacked={entry.field2:#x}\tcode=({entry.code1},{entry.code2})\thash={entry.hash:#x}"
            )
        return

    keybuffer = None
    for entry in entries:
        if entry.name.lower().startswith("pack_keyfile"):
            keybuffer = build_keybuffer(extract_entry(pack, entry, key, None))
            break

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        if args.only_prefix and not entry.name.lower().startswith(args.only_prefix.lower()):
            continue
        data = extract_entry(pack, entry, key, keybuffer)
        target = args.output_dir / entry.name.replace("\\", "/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(entry.name)


if __name__ == "__main__":
    main()

