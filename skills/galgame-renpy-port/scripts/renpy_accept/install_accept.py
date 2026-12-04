r"""把通用验收爬行器的桩装进工程 / 从工程卸掉（Windows python 或 WSL / Linux python3 都能跑，只用标准库）。

    python install_accept.py <工程目录…>              # 装：拷同目录 zz_port_accept.rpy → <工程>/game/
    python install_accept.py --uninstall <工程目录…>  # 卸：删 game/zz_port_accept.rpy 和 .rpyc
    python install_accept.py --check <工程目录…>      # 只检查 build.classify，不拷

<工程目录> = 含 game/ 的 Ren'Py 工程目录。

装之前用 build.classify 模拟（照抄 SDK launcher/game/distribute.rpy 的匹配规则、renpy/common/00build.rpy 的默认规则）核对：
game/zz_port_accept.rpy 和 game/zz_port_accept.rpyc 都必须被 `build.classify(…, None)` 排除出发行包。没排除 → 报错退出（码 2），
**不会**替工程改 options.rpy——请在工程里自己加一行，例如：
    build.classify("game/zz_port_accept.rpy*", None)
（已有 `game/zz_*.rpy*` 这类通配的工程不用加。）模拟只认字面量的 build.classify 调用，以及
`for x in [...]:` 循环里的 `"…%s…" % x`；更复杂的写法请展开成字面量，或用 --check 的结果人工确认。

桩里的实现目录（@IMPL_DIR@）在安装时替换成本文件所在目录（在 WSL 下跑时换成 Windows 路径，因为游戏由 Windows 的 Ren'Py 启动）；
运行时环境变量 PORT_ACCEPT_IMPL 可覆盖。
退出码：0 成功；2 build.classify 没排除；1 其它错误（工程不存在等）。
"""
from __future__ import annotations

import ast
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
STUB = HERE / "zz_port_accept.rpy"
NAME = "zz_port_accept.rpy"


# ---- SDK 的文件分类规则（launcher/game/distribute.rpy compile_match / match）----
_match_cache = {}


def sdk_match(s, pattern):
    rx = _match_cache.get(pattern)
    if rx is None:
        regexp, p = "", pattern
        while p:
            if p.startswith("**"):
                regexp += r".*"; p = p[2:]
            elif p[0] == "*":
                regexp += r"[^/]*/?"; p = p[1:]
            elif p[0] == "[":
                regexp += "["; p = p[1:]
                while p and p[0] != "]":
                    regexp += p[0]; p = p[1:]
                p = p[1:]; regexp += "]"
            else:
                regexp += re.escape(p[0]); p = p[1:]
        rx = _match_cache[pattern] = re.compile(regexp + "$", re.I)
    return bool(rx.match(s) or rx.match("/" + s))


## 00build.rpy early_base_patterns 里与 game/ 下文件有关的几条（其余只匹配工程根的文件，不影响这里的判断）
EARLY_PATTERNS = [("**.rpe.py", True), ("old-game/", True), ("tmp/", True), ("game/saves/", True), ("game/bytecode.rpyb", True),
                  ("archived/", True), ("game/cache/bytecode-*.rpyb", True)]
CLS_RE = re.compile(r"""build\.classify\(\s*(?P<q>['"])(?P<pat>.*?)(?P=q)\s*(?:%\s*(?P<var>\w+)\s*)?,\s*(?P<fl>None|['"][^'"]*['"]|\w+)\s*\)""")


def _ind(line):
    return len(line) - len(line.lstrip())


def load_classify(game: pathlib.Path):
    """→ ([(pattern, 是否 None)], [说明])，按 Ren'Py 的加载顺序近似（options.rpy 在前，其余按文件名）。"""
    rules, notes = [], []
    files = [p for p in sorted(game.glob("*.rpy")) if p.name != "options.rpy"]
    if (game / "options.rpy").exists():
        files.insert(0, game / "options.rpy")
    for p in files:
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if "build.classify" not in text:
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if line.strip().startswith("#"):
                continue
            m = CLS_RE.search(line.split("  #")[0])
            if not m:
                continue
            pats = [m.group("pat")]
            var = m.group("var")
            if var:
                vals = None
                for j in range(i - 1, max(-1, i - 12), -1):
                    fm = re.match(r"\s*for\s+%s\s+in\s+(.+):\s*(#.*)?$" % re.escape(var), lines[j])
                    if fm and _ind(lines[j]) < _ind(line):
                        try:
                            vals = list(ast.literal_eval(fm.group(1)))
                        except Exception:
                            vals = None
                        break
                if vals is None:
                    pats = [m.group("pat").replace("%s", "*")]
                    notes.append(f"{p.name}:{i + 1} 格式串展开不了，按通配符 * 近似")
                else:
                    pats = [m.group("pat") % v for v in vals]
            for pat in pats:
                rules.append((pat, m.group("fl") == "None"))
    return rules, notes


def build_excluded(rules, rel):
    """rel = 'game/xxx.rpy'。按 SDK 的顺序（early → 工程 build.classify → `**` 归 all）找第一条命中；目录先于文件。"""
    parts = rel.split("/")
    cands = ["/".join(parts[:k]) + "/" for k in range(1, len(parts))] + [rel]
    for c in cands:
        for pat, none in EARLY_PATTERNS + rules:
            if sdk_match(c, pat):
                if none:
                    return True, pat
                break
    return False, None


def win_path(p: pathlib.Path) -> str:
    """WSL 的 /mnt/c/x/y → C:\\x\\y；Windows 上原样；其它系统原样。"""
    s = str(p)
    if os.name == "nt":
        return s
    parts = s.split("/")
    if len(parts) > 3 and parts[1] == "mnt" and len(parts[2]) == 1:
        return parts[2].upper() + ":\\" + "\\".join(parts[3:])
    return s


def resolve(arg: str) -> pathlib.Path | None:
    p = pathlib.Path(arg)
    try:
        if (p / "game").is_dir():
            return p
    except OSError:
        pass
    return None


def check_classify(proj: pathlib.Path):
    """→ [(rel, 是否排除, 命中的规则)]"""
    rules, _notes = load_classify(proj / "game")
    out = []
    for rel in ("game/" + NAME, "game/" + NAME + "c"):
        ex, pat = build_excluded(rules, rel)
        out.append((rel, ex, pat))
    return out


def install(proj: pathlib.Path) -> bool:
    text = STUB.read_text(encoding="utf-8").replace("@IMPL_DIR@", win_path(HERE))
    dst = proj / "game" / NAME
    old = dst.read_text(encoding="utf-8") if dst.exists() else None
    if old != text:
        dst.write_text(text, encoding="utf-8", newline="\n")
        return True
    return False


def uninstall(proj: pathlib.Path) -> list:
    gone = []
    for n in (NAME, NAME + "c"):
        p = proj / "game" / n
        if p.exists():
            p.unlink()
            gone.append(n)
    return gone


def main(argv):
    mode = "install"
    names = []
    for a in argv:
        if a == "--uninstall":
            mode = "uninstall"
        elif a == "--check":
            mode = "check"
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            names.append(a)
    if not names:
        print(__doc__)
        return 1
    rc = 0
    for a in names:
        proj = resolve(a)
        if proj is None:
            print(f"!! {a}: 不是 Ren'Py 工程目录（下面没有 game/）")
            rc = max(rc, 1)
            continue
        if mode == "uninstall":
            gone = uninstall(proj)
            print(f"uninstall {proj}: 删除 {', '.join(gone) or '（本来就没有）'}")
            continue
        bad = [(rel, pat) for rel, ex, pat in check_classify(proj) if not ex]
        if bad:
            print(f"!! {proj}: build.classify 没有把爬行器排除出发行包：{', '.join(r for r, _ in bad)}")
            print(f"   请在工程（{proj / 'game' / 'options.rpy'}）的 build.classify 里加一行（本工具不替工程改）：")
            print('       build.classify("game/zz_port_accept.rpy*", None)')
            rc = 2
            continue
        if mode == "check":
            print(f"check {proj}: OK（.rpy / .rpyc 都被 build.classify 排除）")
            continue
        changed = install(proj)
        print(f"install {proj / 'game' / NAME} {'已写入' if changed else '已是最新'}（实现目录 {win_path(HERE)}）")
    return rc


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
