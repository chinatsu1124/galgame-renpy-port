#!/usr/bin/env python3
"""安卓「小 APK + 游戏内下载素材包」的打包端。

APK 不支持 ZIP64、上限 4 GB；大作品把图片 / 音频 / 视频从安卓 staging 里移出，打成若干个 RPA-3.0 素材包，
玩家首次启动时由 game/android_dl.rpy 下载到 $ANDROID_PUBLIC/game/（Ren'Py 安卓会自动把这个目录加进
searchpath 并挂载其中的 .rpa，见 SDK renpy.py predefined_searchpath / loader.scandirfiles_from_filesystem）。

用法：
  android_packs.py --game <安卓 staging 的 game 目录> --config <项目根/android_packs.json> \
                   --out <输出目录> [--remove] [--dry-run]

android_packs.json：
  {
    "max_pack_mb": 480,
    "keep": ["images/dl/**"],                       # 留在 APK 里的（下载页自己要用的），glob，相对 game/
    "exclude": ["movies/**.ogv"],                   # 可选：发行包本来就不带的（options.rpy 里 build.classify(..., None)），
                                                    #   不进素材包、原地不动（随后打 APK 时被 classify 丢掉）
    "groups": [                                     # 按顺序，第一条匹配的组生效；都不匹配的文件留在 APK
      {"name": "movie-cn", "match": ["movie/cn_*"], "optional": true, "lang": "cn"},
      {"name": "images",   "match": ["images/**"]}
    ],
    "mirrors": ["https://cdn-a.example.com/packs/<game>/{file}", "https://cdn-b.example.com/packs/<game>/{file}"]
  }

输出：<out>/<组名>-<序号>.<sha256 前 12 位>.rpa；清单写进 <game>/android_packs.json（随 APK）。
包内容是确定的（路径排序、固定 key、pickle 协议 4、无时间戳）：素材不变则包名不变，APK 升级后玩家不用重下。
"""
import argparse, fnmatch, hashlib, json, os, pickle, re, shutil, sys, zlib

KEY = 0x42424242
HEADER_LEN = 34   # b"RPA-3.0 %016x %08x\n"
PAD = b"Made with Ren'Py."


def glob_match(rel, pats):
    for p in pats:
        # ** 跨目录；* 不跨目录
        rx = "^" + re.escape(p).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*").replace(r"\?", "[^/]") + "$"
        if re.match(rx, rel):
            return True
    return False


def scan(game):
    out = []
    for dp, dns, fns in os.walk(game):
        dns[:] = sorted(d for d in dns if not d.startswith("."))
        for fn in fns:
            if fn.startswith("."):
                continue
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, game).replace(os.sep, "/")
            out.append((rel, os.path.getsize(p)))
    out.sort()
    return out


def write_rpa(path, game, names):
    index = {}
    with open(path, "wb") as f:
        f.write(b"RPA-3.0 XXXXXXXXXXXXXXXX XXXXXXXX\n")
        for name in names:
            f.write(PAD)
            off = f.tell()
            with open(os.path.join(game, name), "rb") as src:
                shutil.copyfileobj(src, f, 1 << 20)
            dlen = f.tell() - off
            index[name] = [(off ^ KEY, dlen ^ KEY, b"")]
        idx = f.tell()
        f.write(zlib.compress(pickle.dumps(index, 4), 9))
        f.seek(0)
        f.write(b"RPA-3.0 %016x %08x\n" % (idx, KEY))
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest(), os.path.getsize(path)


def verify_rpa(path, game, names):
    """按 Ren'Py loader 的 RPAv3 读法回读索引，抽查首尾条目内容。"""
    with open(path, "rb") as f:
        l = f.read(40)
        off, key = int(l[8:24], 16), int(l[25:33], 16)
        f.seek(off)
        index = pickle.loads(zlib.decompress(f.read()))
        if sorted(index) != sorted(names):
            sys.exit(f"{path}: 索引与文件列表不一致")
        for name in names:                       # 逐条按索引回读、与源文件逐字节比对
            o, n, start = index[name][0]
            o ^= key; n ^= key
            f.seek(o)
            with open(os.path.join(game, name), "rb") as src:
                left = n
                while left:
                    a = f.read(min(left, 1 << 20))
                    if not a or a != src.read(len(a)):
                        sys.exit(f"{path}: {name} 回读不一致")
                    left -= len(a)
                if src.read(1) or start != b"":
                    sys.exit(f"{path}: {name} 长度不一致")


def check_names(files, plan):
    """包与包、包与 APK 之间不能有同名（忽略大小写、NFC）。"""
    import unicodedata
    seen = {}
    packed = set()
    for _, tag, n, names in plan:
        for x in names:
            k = unicodedata.normalize("NFC", x).lower()
            if k in seen:
                sys.exit(f"重名：{x}（{seen[k]} / {tag}-{n}）")
            seen[k] = f"{tag}-{n}"
            packed.add(x)
    for rel, _ in files:
        if rel not in packed and unicodedata.normalize("NFC", rel).lower() in seen:
            sys.exit(f"APK 与素材包重名：{rel}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--remove", action="store_true", help="打包后从 --game 里删掉已入包的文件（只对安卓专用 staging 用）")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    hard = int(cfg.get("max_pack_mb", 480)) << 20
    limit = hard - (4 << 20)                    # 留给包头和压缩索引
    keep = cfg.get("keep", [])
    exclude = cfg.get("exclude", [])
    groups = cfg["groups"]

    files = scan(a.game)
    buckets = {g["name"]: [] for g in groups}
    kept = excluded = 0
    for rel, size in files:
        if rel == "android_packs.json" or glob_match(rel, keep):
            kept += size
            continue
        if glob_match(rel, exclude):
            excluded += size
            continue
        for g in groups:
            if glob_match(rel, g["match"]):
                buckets[g["name"]].append((rel, size))
                break
        else:
            kept += size

    ## 组内再按子目录分桶（组的 "split_depth"，默认 2 = images/pimg、images/bg …），桶内按路径顺序装箱：
    ## 改动某个子目录的文件只影响该子目录的包，不会让后面所有包的边界都移位（审查意见，2026-11-29）。
    plan = []
    for g in groups:
        depth = int(g.get("split_depth", 2))
        subs = {}
        for rel, size in buckets[g["name"]]:
            parts = rel.split("/")
            key = "/".join(parts[:min(depth, len(parts) - 1)])
            subs.setdefault(key, []).append((rel, size))
        for key in sorted(subs):
            tag = g["name"] + ("-" + key.split("/")[-1] if len(subs) > 1 and key else "")
            cur, cur_size, n = [], 0, 1
            for rel, size in subs[key]:
                if size + len(PAD) > limit:
                    sys.exit(f"单个文件超过包上限：{rel} {size}")
                if cur and cur_size + len(PAD) + size > limit:
                    plan.append((g, tag, n, cur)); n += 1; cur, cur_size = [], 0
                cur.append(rel); cur_size += len(PAD) + size
            if cur:
                plan.append((g, tag, n, cur))

    check_names(files, plan)
    total = sum(s for b in buckets.values() for _, s in b)
    print(f"APK 内保留 {kept / 2**20:.0f} MB；入包 {total / 2**20:.0f} MB，{len(plan)} 个包"
          + (f"；发行包不带、跳过 {excluded / 2**20:.0f} MB" if exclude else ""))
    for g, tag, n, names in plan:
        sz = sum(os.path.getsize(os.path.join(a.game, x)) for x in names)
        print(f"  {tag}-{n}: {len(names)} 个文件 {sz / 2**20:.0f} MB{'（可选）' if g.get('optional') else ''}")
    if a.dry_run:
        return

    os.makedirs(a.out, exist_ok=True)
    packs = []
    for g, tag, n, names in plan:
        tmp = os.path.join(a.out, f".{tag}-{n}.tmp")
        sha, size = write_rpa(tmp, a.game, names)
        verify_rpa(tmp, a.game, names)
        if size > hard:
            sys.exit(f"{tmp}: {size} 字节，超过上限 {hard}")
        fn = f"{tag}-{n}.{sha[:12]}.rpa"
        os.replace(tmp, os.path.join(a.out, fn))
        packs.append({"file": fn, "size": size, "sha256": sha, "group": g["name"],
                      "optional": bool(g.get("optional")), "lang": g.get("lang"), "count": len(names)})
        print(f"  → {fn} {size / 2**20:.0f} MB")

    manifest = {"version": 1, "mirrors": cfg["mirrors"], "packs": packs}
    with open(os.path.join(a.out, "android_packs.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.game, "android_packs.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    if a.remove:
        for _, _, _, names in plan:
            for x in names:
                os.remove(os.path.join(a.game, x))
        for dp, dns, fns in os.walk(a.game, topdown=False):
            if dp != a.game and not os.listdir(dp):
                os.rmdir(dp)


if __name__ == "__main__":
    main()
