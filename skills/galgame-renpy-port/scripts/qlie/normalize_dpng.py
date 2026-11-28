"""把解包目录里伪装成 .png 的 QLiE DPNG 分块容器原地转成标准 PNG。

    python3 normalize_dpng.py <unpack_dir> [--check]

转完后所有下游工具（资源映射、生成器、UI 构建、Ren'Py）都只看到普通 PNG。幂等：已是 PNG 的跳过。
"""
import pathlib
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dpng  # noqa: E402


def one(p: str) -> str:
    path = pathlib.Path(p)
    data = path.read_bytes()
    if not dpng.is_dpng(data):
        return "skip"
    try:
        png = dpng.to_png_bytes(data)
    except Exception as e:  # noqa: BLE001
        return f"ERR {p}: {e}"
    tmp = path.with_suffix(".png.tmp")
    tmp.write_bytes(png)
    tmp.replace(path)
    return "ok"


def main() -> int:
    root = pathlib.Path(sys.argv[1])
    files = [str(p) for p in root.rglob("*.png")]
    res = {"ok": 0, "skip": 0}
    errs = []
    with ProcessPoolExecutor(max_workers=6) as ex:
        for r in ex.map(one, files, chunksize=16):
            if r in res:
                res[r] += 1
            else:
                errs.append(r)
    print(res, f"errors={len(errs)}")
    for e in errs[:10]:
        print(e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
