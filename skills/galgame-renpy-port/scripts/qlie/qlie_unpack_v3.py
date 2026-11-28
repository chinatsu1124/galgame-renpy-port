#!/usr/bin/env python3
"""
Minimal QLiE FilePackVer3.0 extractor.

This implements the GARbro/asmodean V3.0 path used by
GameData packs: encrypted names, key.fkey, pack_keyfile, optional 1PC
decompression. It is intentionally narrow; ABMP/.b parsing remains handled by
the existing tools.
"""

from __future__ import annotations

import argparse
import pathlib
import struct


MASK64 = 0xFFFFFFFFFFFFFFFF


def u32(value: int) -> int:
    return value & 0xFFFFFFFF


def p_add_b(a: int, b: int) -> int:
    out = 0
    for shift in range(0, 64, 8):
        out |= (((a >> shift) + (b >> shift)) & 0xFF) << shift
    return out


def p_add_w(a: int, b: int) -> int:
    out = 0
    for shift in range(0, 64, 16):
        out |= (((a >> shift) + (b >> shift)) & 0xFFFF) << shift
    return out


def p_add_d(a: int, b: int) -> int:
    out = 0
    for shift in (0, 32):
        out |= (((a >> shift) + (b >> shift)) & 0xFFFFFFFF) << shift
    return out


def p_sll_d(a: int, bits: int) -> int:
    out = 0
    for shift in (0, 32):
        out |= (((a >> shift) << bits) & 0xFFFFFFFF) << shift
    return out


class QlieMT:
    """QLiE's modified 64-word Mersenne Twister."""

    N = 64
    M = 39
    MATRIX_A = 0x9908B0DF
    UPPER_MASK = 0x80000000
    LOWER_MASK = 0x7FFFFFFF

    def __init__(self, seed: int) -> None:
        self.mt = [0] * self.N
        self.mti = self.N + 1
        self.init_genrand(seed)

    def init_genrand(self, seed: int) -> None:
        self.mt[0] = u32(seed)
        self.mti = 1
        while self.mti < self.N:
            prev = self.mt[self.mti - 1]
            self.mt[self.mti] = u32(1712438297 * (prev ^ (prev >> 30)) + self.mti)
            self.mti += 1

    def xor_state(self, data: bytes) -> None:
        words = min(len(data) // 4, self.N)
        for index in range(words):
            self.mt[index] = u32(self.mt[index] ^ struct.unpack_from("<I", data, index * 4)[0])

    def rand(self) -> int:
        mag01 = (0, self.MATRIX_A)
        if self.mti >= self.N:
            for kk in range(self.N - self.M):
                y = (self.mt[kk] & self.UPPER_MASK) | ((self.mt[kk + 1] & self.LOWER_MASK) >> 1)
                self.mt[kk] = u32(self.mt[kk + self.M] ^ y ^ mag01[self.mt[kk + 1] & 1])
            for kk in range(self.N - self.M, self.N - 1):
                y = (self.mt[kk] & self.UPPER_MASK) | ((self.mt[kk + 1] & self.LOWER_MASK) >> 1)
                self.mt[kk] = u32(self.mt[kk + (self.M - self.N)] ^ y ^ mag01[self.mt[kk + 1] & 1])
            y = (self.mt[self.N - 1] & self.UPPER_MASK) | ((self.mt[0] & self.LOWER_MASK) >> 1)
            # GARbro preserves QLiE's non-standard final tap: mt[kk-1].
            self.mt[self.N - 1] = u32(self.mt[self.M - 1] ^ y ^ mag01[self.mt[self.N - 2] & 1])
            self.mti = 0

        y = self.mt[self.mti]
        self.mti += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9C4F88E3
        y ^= (y << 15) & 0xE7F70000
        y ^= y >> 18
        return u32(y)

    def rand64(self) -> int:
        low = self.rand()
        high = self.rand()
        return low | (high << 32)


def qlie_hash_v3(data: bytes) -> int:
    acc = 0
    key = 0
    for offset in range(0, len(data) // 8 * 8, 8):
        word = struct.unpack_from("<Q", data, offset)[0]
        acc = p_add_w(acc, 0x0307030703070307)
        key = p_add_w(key, word ^ acc)
    return (key ^ (key >> 32)) & 0xFFFFFFFF


def decrypt_name_bytes(raw: bytes, name_key: int) -> bytes:
    data = bytearray(raw)
    key = len(data) + (name_key ^ 0x3E)
    for index in range(len(data)):
        data[index] ^= (((index + 1) ^ key) + index + 1) & 0xFF
    return bytes(data)


def decrypt_name(raw: bytes, name_key: int) -> str:
    return decrypt_name_bytes(raw, name_key).decode("cp932")


def decrypt_v3_entry(
    data: bytes,
    raw_name: bytes,
    length: int,
    arc_key: int,
    key_file: bytes | None,
    game_key: bytes | None = None,
) -> bytes:
    if not key_file or length < 8:
        return decrypt_v2_entry(data, length, arc_key)

    out = bytearray(data)
    hash_value = 0x85F532
    seed = 0x33F641
    for index, value in enumerate(raw_name):
        hash_value = u32(hash_value + ((index & 0xFF) * value))
        seed = u32(seed ^ hash_value)

    seed = u32(
        seed
        + (
            arc_key
            ^ (
                7 * (length & 0xFFFFFF)
                + length
                + hash_value
                + (hash_value ^ length ^ 0x8F32DC)
            )
        )
    )
    seed = u32(9 * (seed & 0xFFFFFF))
    if game_key is not None:
        seed ^= 0x453A

    mt = QlieMT(seed)
    mt.xor_state(key_file)
    if game_key is not None:
        mt.xor_state(game_key)
    table = [mt.rand64() for _ in range(16)]
    for _ in range(9):
        mt.rand()
    hash64 = mt.rand64()
    table_index = mt.rand() & 0xF

    qwords = length // 8
    for index in range(qwords):
        table_value = table[table_index]
        hash64 = p_add_d(hash64 ^ table_value, table_value)
        current = struct.unpack_from("<Q", out, index * 8)[0]
        decoded = current ^ hash64
        struct.pack_into("<Q", out, index * 8, decoded)
        hash64 = p_add_w(p_sll_d(p_add_b(hash64, decoded) ^ decoded, 1), decoded)
        table_index = (table_index + 1) & 0xF
    return bytes(out)


def decrypt_v2_entry(data: bytes, length: int, arc_key: int) -> bytes:
    out = bytearray(data)
    hash64 = 0xA73C5F9DA73C5F9D
    xor_value = ((length + arc_key) ^ 0xFEC9753E) & 0xFFFFFFFF
    xor64 = xor_value | (xor_value << 32)
    for index in range(length // 8):
        hash64 = p_add_d(hash64, 0xCE24F523CE24F523) ^ xor64
        current = struct.unpack_from("<Q", out, index * 8)[0]
        xor64 = current ^ hash64
        struct.pack_into("<Q", out, index * 8, xor64)
    return bytes(out)


def decompress_1pc(data: bytes) -> bytes | None:
    if len(data) < 12 or data[:4] != b"1PC\xff":
        return None
    short_length = bool(data[4] & 1)
    out_len = struct.unpack_from("<I", data, 8)[0]
    out = bytearray(out_len)
    node_left = list(range(256))
    node_right = [0] * 256
    stack: list[int] = []
    src = 12
    dst = 0

    while src < len(data):
        node_left = list(range(256))
        index = 0
        while index < 256:
            count = data[src]
            src += 1
            if count > 127:
                index += count - 127
                count = 0
            if index > 255:
                break
            count += 1
            for _ in range(count):
                node_left[index] = data[src]
                src += 1
                if node_left[index] != index:
                    node_right[index] = data[src]
                    src += 1
                index += 1
                if index >= 256:
                    break

        if short_length:
            block_len = struct.unpack_from("<H", data, src)[0]
            src += 2
        else:
            block_len = struct.unpack_from("<I", data, src)[0]
            src += 4

        while block_len or stack:
            if stack:
                value = stack.pop()
            else:
                value = data[src]
                src += 1
                block_len -= 1
            if node_left[value] == value:
                out[dst] = value
                dst += 1
            else:
                stack.append(node_right[value])
                stack.append(node_left[value])

    if dst != out_len:
        raise ValueError(f"1PC decompression length mismatch: {dst} != {out_len}")
    return bytes(out)


def parse_entries(pack: bytes) -> tuple[int, list[dict[str, object]]]:
    trailer_offset = len(pack) - 0x1C
    if pack[trailer_offset : trailer_offset + 14] != b"FilePackVer3.0":
        raise ValueError("only FilePackVer3.0 is supported")
    count = struct.unpack_from("<I", pack, trailer_offset + 0x10)[0]
    index_offset = struct.unpack_from("<Q", pack, trailer_offset + 0x14)[0]
    key_data = pack[len(pack) - 0x41C : len(pack) - 0x31C]
    arc_key = qlie_hash_v3(key_data) & 0x0FFFFFFF

    cursor = index_offset
    entries: list[dict[str, object]] = []
    for _ in range(count):
        name_len = struct.unpack_from("<H", pack, cursor)[0]
        cursor += 2
        encrypted_name = pack[cursor : cursor + name_len]
        cursor += name_len
        raw_name = decrypt_name_bytes(encrypted_name, arc_key)
        name = raw_name.decode("cp932")
        offset, size, unpacked, packed, encrypted, hash_value = struct.unpack_from("<QIIIII", pack, cursor)
        cursor += 28
        entries.append(
            {
                "name": name,
                "raw_name": raw_name,
                "offset": offset,
                "size": size,
                "unpacked": unpacked,
                "packed": packed,
                "encrypted": encrypted,
                "hash": hash_value,
            }
        )
    return arc_key, entries


def find_game_key(exe_path: pathlib.Path | None) -> bytes | None:
    if exe_path is None:
        return None
    data = exe_path.read_bytes()
    marker = b"\x05TIcon"
    offset = data.rfind(marker)
    if offset < 0 or offset + 6 + 0x100 > len(data):
        return None
    return data[offset + 6 : offset + 6 + 0x100]


def extract_pack(
    pack_path: pathlib.Path,
    key_path: pathlib.Path | None,
    output_dir: pathlib.Path,
    exe_path: pathlib.Path | None = None,
    only_prefix: str | None = None,
) -> None:
    pack = pack_path.read_bytes()
    key_file = key_path.read_bytes() if key_path else None
    game_key = find_game_key(exe_path)
    arc_key, entries = parse_entries(pack)
    output_dir.mkdir(parents=True, exist_ok=True)

    for entry in entries:
        offset = int(entry["offset"])
        size = int(entry["size"])
        unpacked = int(entry["unpacked"])
        encrypted = int(entry["encrypted"])
        name = str(entry["name"]).replace("\\", "/")
        raw_name = bytes(entry["raw_name"])
        data = pack[offset : offset + size]

        if encrypted:
            data = decrypt_v3_entry(data, raw_name, size, arc_key, key_file, game_key)
        if int(entry["packed"]):
            decompressed = decompress_1pc(data)
            if decompressed is not None:
                data = decompressed
        if unpacked and len(data) != unpacked:
            raise ValueError(f"{name}: unpacked size mismatch {len(data)} != {unpacked}")

        if "pack_keyfile" in name:
            key_file = data

        ## `--only-prefix movie/` 只落这一棵子树（3.5GB 全解没必要）
        if only_prefix and not name.lower().startswith(only_prefix.lower()):
            continue
        target = output_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract QLiE FilePackVer3.0 archives.")
    parser.add_argument("pack", type=pathlib.Path)
    parser.add_argument("output_dir", type=pathlib.Path)
    parser.add_argument("--key", type=pathlib.Path, default=None, help="Path to key.fkey")
    parser.add_argument("--exe", type=pathlib.Path, default=None, help="Optional game exe for embedded key data")
    parser.add_argument("--only-prefix", default=None, help="只解出这个前缀的条目，例如 movie/")
    args = parser.parse_args()
    extract_pack(args.pack, args.key, args.output_dir, args.exe, args.only_prefix)


if __name__ == "__main__":
    main()

