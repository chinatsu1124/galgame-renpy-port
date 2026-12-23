#!/usr/bin/env python3
r"""交付 / 投稿前自检：一条命令把能静态查的都查一遍，写出一份给人看的 markdown 报告和一份 json。

    python3 selfcheck.py <工程目录>                              # 只做静态检查（几秒到几分钟）
    python3 selfcheck.py <工程目录> --sdk <Ren'Py SDK> --lint     # 另跑 Ren'Py lint
    python3 selfcheck.py <工程目录> --sdk <Ren'Py SDK> --smoke    # 另跑冒烟：真实启动，能不能进标题
    选项：--out <报告目录>（默认 ./selfcheck-<工程目录名>）  --max N（markdown 里每项最多列 N 条，默认 20）
          --tmp <目录>（lint / 冒烟的临时副本放哪，默认系统临时目录）  --timeout 秒（lint / 冒烟各自的上限）
          --title-screen <screen 名>（标题不在 main_menu 上下文时，用这个 screen 认标题；可写多次）

自动识别三类输入：
  Ren'Py 8.5 / 8.6 工程（含 game/）    全套静态检查；给了 SDK 时可加 --lint / --smoke
  TyranoScript 工程（data/system/Config.tjs）   轻量检查：目录结构、projectID、存档方式、体积、外部网址 / 请求、
                                         可疑脚本入口、素材文件名大小写
  旧版 Ren'Py（7.x、8.0–8.4）           只识别版本，提示先升级到 8.5，不往下查

约定：只用 Python 3.8+ 标准库；Windows / Linux / macOS 都能跑；不联网；**不改工程**——静态检查只读；lint 和冒烟在
  系统临时目录里的副本上跑（.rpy / .rpyc 复制，图片音频视频尽量硬链接，lint 时链接不了就放空文件占位），
  存档目录也指到临时目录，跑完整个删掉。
退出码：0 全部通过（可以有「提示」）；1 有失败项（含 lint / 冒烟失败）；2 用法错误 / 不是工程目录；3 旧版 Ren'Py，先升级。

每项结果只有三种：通过 / 失败 / 没查（写明原因）。「提示」不算失败，但请逐条看一眼。

在 .rpy 里跳过某一处（确认没问题时）：
  `## port-check: padding ok` / `## port-check: bar ok`   写在 button: / bar: 块前 6 行内
  `## port-check: closure ok`                              写在 def / function 的上一行
  `## port-check: asset ok`                                写在引用素材那一行的上一行
  `## port-check: replace ok` / `## port-check: exit ok`   写在 screen 行上方 3 行内或 screen 体内
  `## port-check: web-import ok` / `## port-check: callback ok`   写在 import / 读变量那一行的上一行或行尾
  `## port-check: dev-only`                                文件第一行：开发用文件（冒烟 / 演示），大部分检查跳过它
  `## port-check: ship ok`                                 文件前 3 行：名字像开发文件、其实正片要用
"""
from __future__ import annotations

import argparse
import ast
import datetime
import fnmatch
import hashlib
import io
import json
import os
import pickle
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tokenize
import warnings
import zlib

TOOL_VERSION = "1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".bmp", ".tga", ".svg")
AUD_EXT = (".ogg", ".opus", ".mp3", ".wav", ".flac", ".mp2", ".m4a", ".aac")
VID_EXT = (".webm", ".mp4", ".ogv", ".mkv", ".avi", ".mov", ".m4v", ".mpg", ".mpeg")
MEDIA_EXT = IMG_EXT + AUD_EXT + VID_EXT + (".rpa",)
SECRET_EXT = (".keystore", ".jks", ".p12", ".pfx", ".pem", ".key")
EXEC_EXT = (".exe", ".dll", ".so", ".dylib", ".sh", ".bat", ".cmd", ".ps1", ".command", ".apk", ".vbs", ".jar", ".msi")
LIMITS = {"max_files": 200_000, "max_total": 12 * 1024 ** 3, "max_file": 4 * 1024 ** 3}
BIG_VIDEO = 50 * 1024 ** 2
SKIP_TOP = {".git", "__MACOSX"}
GAME_SKIP = {"cache", "saves", "__pycache__"}
GEN_DIRS = {"scenario", "scenario_import", "scripts", "generated"}

STATUS_ZH = {"pass": "通过", "fail": "失败", "skip": "没查"}
LEVEL_ZH = {"fail": "失败", "warn": "提示"}


# ================================================================================================ 报告结构
class Check:
    def __init__(self, cid, title, source, fix):
        self.id, self.title, self.source, self.fix = cid, title, source, fix
        self.status = "pass"
        self.reason = None
        self.findings = []
        self.ok_n = 0
        self.note = ""

    def _add(self, level, msg, file, line, fix):
        f = {"level": level, "message": msg}
        if file:
            f["file"] = file
        if line:
            f["line"] = line
        f["fix"] = fix or self.fix
        self.findings.append(f)

    def fail(self, msg, file=None, line=None, fix=None):
        self._add("fail", msg, file, line, fix)

    def warn(self, msg, file=None, line=None, fix=None):
        self._add("warn", msg, file, line, fix)

    def ok(self, n=1):
        self.ok_n += n

    def skip(self, reason):
        self.status, self.reason = "skip", reason

    def finish(self):
        if self.status != "skip":
            self.status = "fail" if any(f["level"] == "fail" for f in self.findings) else "pass"

    def counts(self):
        nf = sum(1 for f in self.findings if f["level"] == "fail")
        return nf, len(self.findings) - nf

    def to_json(self, cap=2000):
        nf, nw = self.counts()
        return {"id": self.id, "title": self.title, "source": self.source, "status": self.status,
                "status_zh": STATUS_ZH[self.status], "reason": self.reason, "note": self.note or None,
                "checked": self.ok_n, "fails": nf, "warns": nw, "fix": self.fix,
                "findings": self.findings[:cap], "findings_truncated": max(0, len(self.findings) - cap)}


class Report:
    def __init__(self, root, kind):
        self.root, self.kind = root, kind
        self.checks = []
        self.facts = {}
        self.manual = []
        self.not_covered = []

    def add(self, cid, title, source, fix):
        c = Check(cid, title, source, fix)
        self.checks.append(c)
        return c

    def get(self, cid):
        return next(c for c in self.checks if c.id == cid)

    def exit_code(self):
        if self.kind == "renpy-old":
            return 3
        return 1 if any(c.status == "fail" for c in self.checks) else 0


# ================================================================================================ 文件树
class Tree:
    """一次遍历工程目录：普通文件 → 大小；记下符号链接和特殊文件。.git / __MACOSX 只记有没有，不往下走。"""

    def __init__(self, root):
        self.root = root
        self.files = {}
        self.links = []
        self.special = []
        self.skipped_dirs = []
        self._walk("")

    def _walk(self, rel):
        path = os.path.join(self.root, *rel.split("/")) if rel else self.root
        try:
            it = os.scandir(path)
        except OSError:
            return
        with it:
            entries = list(it)
        for e in entries:
            r = rel + "/" + e.name if rel else e.name
            try:
                if e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                    self.links.append(r)
                elif e.is_dir(follow_symlinks=False):
                    if e.name in SKIP_TOP:
                        self.skipped_dirs.append(r)
                    else:
                        self._walk(r)
                elif e.is_file(follow_symlinks=False):
                    self.files[r] = e.stat(follow_symlinks=False).st_size
                else:
                    self.special.append(r)
            except OSError:
                self.special.append(r)

    def abspath(self, rel):
        return os.path.join(self.root, *rel.split("/"))


def in_game_skip(rel):
    p = rel.split("/")
    return len(p) > 2 and p[0] == "game" and p[1] in GAME_SKIP


class Project:
    def __init__(self, root):
        self.root = root
        self.tree = Tree(root)
        self._text = {}

    def text(self, rel):
        t = self._text.get(rel)
        if t is None:
            try:
                with open(self.tree.abspath(rel), "rb") as f:
                    t = f.read().decode("utf-8-sig", "replace")
            except OSError:
                t = ""
            self._text[rel] = t
        return t

    def lines(self, rel):
        return self.text(rel).splitlines()

    def game(self, exts):
        return sorted(r for r in self.tree.files if r.startswith("game/") and r.lower().endswith(exts) and not in_game_skip(r))

    def exists(self, rel):
        return rel in self.tree.files


def ind(line):
    return len(line) - len(line.lstrip())


def block(lines, i):
    base = ind(lines[i])
    out = []
    for line in lines[i + 1:]:
        if line.strip() and ind(line) <= base:
            break
        out.append(line)
    return out


def above(lines, i, n=1):
    return "\n".join(lines[max(0, i - n):i])


# ================================================================================================ 工程类型
def find_root(path):
    """含 game/ 或 data/system/Config.tjs 的那一层；压缩包解出来多套一层目录时往下找一层。"""
    def kind_of(p):
        if os.path.isdir(os.path.join(p, "game")):
            return "renpy"
        if os.path.isfile(os.path.join(p, "data", "system", "Config.tjs")) or (
                os.path.isdir(os.path.join(p, "tyrano")) and os.path.isfile(os.path.join(p, "index.html"))):
            return "tyrano"
        return None
    k = kind_of(path)
    if k:
        return path, k
    try:
        subs = [d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)) and d not in SKIP_TOP]
    except OSError:
        return None, None
    if len(subs) == 1:
        k = kind_of(os.path.join(path, subs[0]))
        if k:
            return os.path.join(path, subs[0]), k
    return None, None


# ================================================================================================ Ren'Py 版本
MAGIC_FAMILY = [(b"_2026-08-05", "8.6"), (b"_2025-07-06", "8.4-8.5"), (b"", "<=8.3")]
MAGIC_BY_FAMILY = {"8.6": b"_2026-08-05", "8.4-8.5": b"_2025-07-06"}
RENPY_LINE = re.compile(r"^Ren'Py (\d+\.\d+\.\d+)(?:\.\d+)?\s*$", re.M)
SOFT_SOURCES = ("log.txt", "game/log.txt", "traceback.txt", "errors.txt")


def parse_ver(s):
    if s is None:
        return None
    if isinstance(s, (tuple, list)):
        parts = list(s)
    else:
        m = re.fullmatch(r"\s*(\d+)\.(\d+)(?:\.(\d+))?(?:\.\d+)?\s*", str(s))
        if not m:
            return None
        parts = [x for x in m.groups() if x is not None]
    try:
        t = tuple(int(x) for x in parts[:3])
    except (TypeError, ValueError):
        return None
    return t if len(t) >= 2 else None


def fmt(t):
    return ".".join(str(x) for x in t) if t else "?"


def read_head(path, limit=262144):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return None


def rpyc_family(rpyc_path):
    """'8.6' / '8.4-8.5' / '<=8.3' / '8.4+' / None。看 pickle 协议和末尾 md5(源码 + RPYC_MAGIC)。不 unpickle。"""
    try:
        with open(rpyc_path, "rb") as f:
            head = f.read(10)
            if head != b"RENPY RPC2":
                f.seek(0)
                d = zlib.decompressobj().decompress(f.read(4096), 4)
                return "<=8.3" if d[:1] == b"\x80" else None
            proto = None
            for _ in range(64):
                slot, start, length = struct.unpack("<III", f.read(12))
                if slot == 0:
                    break
                if slot == 1:
                    pos = f.tell()
                    f.seek(start)
                    d = zlib.decompressobj().decompress(f.read(min(length, 4096)), 4)
                    proto = d[1] if d[:1] == b"\x80" and len(d) > 1 else None
                    f.seek(pos)
            f.seek(-16, 2)
            digest = f.read(16)
    except (OSError, struct.error, zlib.error, ValueError):
        return None
    if proto is not None and proto < 4:
        return "<=8.3"
    src = None
    try:
        with open(rpyc_path[:-1], "rb") as f:
            src = f.read()
    except OSError:
        pass
    if src is not None:
        for magic, fam in MAGIC_FAMILY:
            if hashlib.md5(src + magic).digest() == digest:
                return fam
    return "8.4+" if proto is not None and proto >= 4 else None


def detect_version(P, max_rpyc=400):
    root = P.root
    ev = []

    def add(src, value, kind="exact"):
        t = parse_ver(value)
        if t and len(t) == 3:
            ev.append({"src": src, "value": fmt(t), "kind": kind})

    t = read_head(os.path.join(root, "renpy", "vc_version.py"))
    if t:
        m = re.search(r"^version\s*=\s*['\"](\d+\.\d+\.\d+)", t, re.M)
        if m:
            add("renpy/vc_version.py", m.group(1))
    if not any(e["src"].startswith("renpy/") for e in ev):
        t = read_head(os.path.join(root, "renpy", "__init__.py"))
        if t:
            m = re.search(r"^version_tuple\s*=\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)", t, re.M)
            if m:
                add("renpy/__init__.py", ".".join(m.groups()))
    t = read_head(os.path.join(root, "update", "version.json"))
    if t:
        try:
            for mod in json.loads(t).values():
                if isinstance(mod, dict) and mod.get("renpy_version"):
                    add("update/version.json", mod["renpy_version"])
                    break
        except (ValueError, AttributeError):
            pass
    for rel in ("log.txt", "game/log.txt"):
        m = RENPY_LINE.search(read_head(os.path.join(root, *rel.split("/"))) or "")
        if m:
            add(rel, m.group(1))
    t = read_head(os.path.join(root, "game", "script_version.txt"), 200)
    if t:
        try:
            v = ast.literal_eval(t.strip())
            if isinstance(v, tuple):
                add("game/script_version.txt", v)
        except (ValueError, SyntaxError):
            pass
    for rel in ("traceback.txt", "errors.txt"):
        m = RENPY_LINE.search(read_head(os.path.join(root, rel)) or "")
        if m:
            add(rel, m.group(1), kind="stale?")
    counts = {}
    for n, rel in enumerate(P.game((".rpyc",))):
        if n >= max_rpyc:
            break
        c = rpyc_family(P.tree.abspath(rel)) or "unknown"
        counts[c] = counts.get(c, 0) + 1
    known = {k: v for k, v in counts.items() if k != "unknown"}
    family = None
    if known:
        family = max(known.items(), key=lambda kv: kv[1])[0]
        if family == "8.4+" and any(k in known for k in ("8.6", "8.4-8.5")):
            family = max(((k, v) for k, v in known.items() if k != "8.4+"), key=lambda kv: kv[1])[0]
    exact = ev[0] if ev else None
    conflicts = []
    if len({e["value"] for e in ev if e["kind"] == "exact"}) > 1:
        conflicts.append("多个版本来源不一致：" + "，".join(f"{e['src']}={e['value']}" for e in ev))
    if exact and family:
        s = parse_ver(exact["value"])[:2]
        fam_ok = {"8.6": s == (8, 6), "8.4-8.5": s in ((8, 4), (8, 5)), "<=8.3": s <= (8, 3), "8.4+": s >= (8, 4)}[family]
        if not fam_ok:
            conflicts.append(f"{exact['src']} 写的是 {exact['value']}，但多数 .rpyc 是 {family} 编译的")
            if exact["src"] in SOFT_SOURCES and family in ("8.6", "8.4-8.5") and s in ((8, 5), (8, 6)):
                exact = None   # log.txt 只是「最后一次运行」的痕迹；以 .rpyc 为准
    return {"version": exact["value"] if exact else None, "source": exact["src"] if exact else None,
            "family": family, "rpyc": counts, "evidence": ev, "conflicts": conflicts}


def sdk_version(sdk):
    t = read_head(os.path.join(sdk, "renpy", "vc_version.py"), 4096)
    m = re.search(r"^version\s*=\s*['\"](\d+\.\d+\.\d+)", t or "", re.M)
    return parse_ver(m.group(1)) if m else None


def sdk_magic(sdk):
    t = read_head(os.path.join(sdk, "renpy", "script.py"), 1 << 20) or ""
    m = re.search(r'^RPYC_MAGIC\s*=\s*b"([^"]*)"', t, re.M)
    return m.group(1).encode() if m else None


def is_old_renpy(det):
    """→ (旧版?, 说明)。"""
    v = parse_ver(det["version"])
    if v and v[:2] < (8, 5):
        return True, f"Ren'Py {fmt(v)}（依据 {det['source']}）"
    if not v and det["family"] == "<=8.3":
        n = det["rpyc"].get("<=8.3", 0)
        return True, f".rpyc 是 Ren'Py 8.3 或更早（含 Ren'Py 7）编译的（{n} 个）"
    return False, ""


# ================================================================================================ build.classify 模拟
_match_cache = {}


def sdk_match(s, pattern):
    """照 Ren'Py 启动器 distribute.rpy 的 match()：** 任意，* 不跨目录（可带一个 /），[...] 字符类；不区分大小写。"""
    rx = _match_cache.get(pattern)
    if rx is None:
        regexp, p = "", pattern
        while p:
            if p.startswith("**"):
                regexp += r".*"
                p = p[2:]
            elif p[0] == "*":
                regexp += r"[^/]*/?"
                p = p[1:]
            elif p[0] == "[":
                regexp += "["
                p = p[1:]
                while p and p[0] != "]":
                    regexp += p[0]
                    p = p[1:]
                p = p[1:]
                regexp += "]"
            else:
                regexp += re.escape(p[0])
                p = p[1:]
        rx = _match_cache[pattern] = re.compile(regexp + "$", re.I)
    return bool(rx.match(s) or rx.match("/" + s))


EARLY_PATTERNS = [("**.rpe.py", True), ("old-game/", True), ("tmp/", True), ("game/saves/", True), ("game/bytecode.rpyb", True),
                  ("archived/", True), ("game/cache/bytecode-*.rpyb", True)]
CLS_RE = re.compile(r"""build\.classify\(\s*(?P<q>['"])(?P<pat>.*?)(?P=q)\s*(?:%\s*(?P<var>\w+)\s*)?,\s*(?P<fl>None|['"][^'"]*['"]|\w+)\s*\)""")


def load_classify(P):
    """→ ([(pattern, 是否 None)], [说明])，options.rpy 在前，其余 game/*.rpy 按文件名。"""
    rules, notes = [], []
    files = [r for r in P.game((".rpy",)) if r.count("/") == 1 and r != "game/options.rpy"]
    if P.exists("game/options.rpy"):
        files.insert(0, "game/options.rpy")
    for rel in files:
        text = P.text(rel)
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
                    if fm and ind(lines[j]) < ind(line):
                        try:
                            vals = list(ast.literal_eval(fm.group(1)))
                        except Exception:
                            vals = None
                        break
                if vals is None:
                    pats = [m.group("pat").replace("%s", "*")]
                    notes.append((rel, i + 1, "格式串展开不了，按通配符 * 近似"))
                else:
                    pats = [m.group("pat") % v for v in vals]
            for pat in pats:
                rules.append((pat, m.group("fl") == "None"))
    return rules, notes


def build_excluded(rules, rel):
    parts = rel.split("/")
    cands = ["/".join(parts[:k]) + "/" for k in range(1, len(parts))] + [rel]
    for c in cands:
        for pat, none in EARLY_PATTERNS + rules:
            if sdk_match(c, pat):
                if none:
                    return True, pat
                break
    return False, None


# ================================================================================================ Ren'Py 静态检查
DEV_SURE_RE = re.compile(r"^zz_.*(smoke|probe|accept|crawl|gltest|shot|selfcheck)", re.I)
DEV_MAYBE_PATS = ("*_demo*", "*_spotcheck*", "*_test.rpy*")
EXIT_KEYS = ("game_menu", "K_ESCAPE", "mouseup_3", "mousedown_3", "K_AC_BACK", "K_BACKSPACE")
EXIT_ACT_RE = re.compile(r"\b(Return|Hide|ShowMenu|MainMenu|Jump|Start|ToggleScreen|Call|Quit|Rollback|FileLoad|FileAction)\s*\(")
AUDIO_ACT_RE = re.compile(r"\b(Play|Stop|Queue|PauseAudio)\s*\(|(?i:voice|sysse|sysvo|bgm|music|sound|audio)")
AUDIO_BODY_RE = re.compile(r"renpy\.(music|sound)\.\w+\s*\(|renpy\.play\s*\(|(?<![\w.])voice\s*\(|"
                           r"\b\w*(sysvoice|sysse|sysvo|play_bgm|play_se|play_voice|stop_bgm|stop_voice|play_music|stop_music)\w*\s*\(")
PATH_RE = re.compile(r'["\']([A-Za-z0-9_][^"\'<>{}%\[\]\n]*?\.(?:png|jpg|jpeg|webp|avif|ogg|opus|wav|mp3|flac|ogv|webm|mp4|mkv|ttf|otf|ttc))["\']', re.I)
SDK86_API = re.compile(r"renpy\.register_shader\([^)]*glsl\s*=|start_predict_shader|interface\.prediction_task|astsupport\.hash64|"
                       r"config\.preload_threads|config\.gl_program_cache|persistent\.pending_save")
SDK853_API = re.compile(r"config\.say_menu_text_filters")
SCAN_RULES = [
    ("exec", "执行代码 / 外部程序", r"\b(?:eval|exec|compile|__import__)\s*\(|\bctypes\b|\bsubprocess\b|\bos\.(?:system|popen|exec\w*|spawn\w*)\b|\bwebbrowser\b|\bmarshal\.loads\b|\bpickle\.loads?\b"),
    ("emscripten", "网页里执行 JavaScript", r"\bemscripten\.run_script\w*|\brenpy\.emscripten\b.*run_script"),
    ("file_write", "写 / 删 / 改名文件", r"\bos\.(?:remove|unlink|rmdir|rename|replace|makedirs|chmod)\b|\bshutil\.\w+|\bwrite_(?:text|bytes)\b|\bopen\s*\([^)]*['\"][wax+]b?['\"]"),
    ("network", "联网", r"\burllib\b|\brequests\b|\bhttp\.client\b|\bsocket\b|\bfetch\s*\(|XMLHttpRequest|[Ww]eb[Ss]ocket|\brenpy\.fetch\b"),
    ("savedir", "改存档路径 / 读环境变量 / 改 sys.path", r"\bconfig\.savedir\b|/home/web_user|\bos\.environ\b|\bsys\.path\b"),
    ("open_url", "打开网址", r"\bOpenURL\b"),
    ("perf_cfg", "影响网页内存 / 性能的配置", r"\bimage_cache_size(?:_mb)?\b|\bconfig\.predict_\w+|\bconfig\.preload_\w+|\brenpy\.android\b"),
]
SCAN_RULES = [(c, zh, re.compile(r)) for c, zh, r in SCAN_RULES]
SDK_PD_DEFAULT = [(False, "image", "game/gui/**"), (True, "image", "game/**"), (True, "music", "game/audio/**"), (True, "voice", "game/voice/**")]
VOICE_DIR_RE = re.compile(r"(?i)^(.*?/(?:voice|voices|vo|cv))/")
AUDIO_SKIP_DIRS = {"images", "movie", "movies", "fonts", "cache", "saves", "tl", "__pycache__", "libs"}
WEB_AUDIO_EXT = (".ogg", ".opus", ".mp3", ".wav", ".mp2")
## Ren'Py 8.5 默认 keymap 的事件名（renpy/common/00keymap.rpy）；给了 --sdk 时以 SDK 为准
KEYMAP_85 = (
    "rollback screenshot toggle_afm toggle_fullscreen game_menu hide_windows launch_editor dump_styles reload_game inspector "
    "full_inspector developer quit iconify help choose_renderer progress_screen bubble_editor accessibility self_voicing "
    "clipboard_voicing debug_voicing extra_voicing rollforward dismiss dismiss_unfocused dismiss_hard_pause focus_left "
    "focus_right focus_up focus_down button_ignore button_select button_alternate button_alternate_ignore input_backspace "
    "input_enter input_next_line input_left input_right input_up input_down input_delete input_home input_end input_copy "
    "input_paste input_jump_word_left input_jump_word_right input_delete_word input_delete_full viewport_leftarrow "
    "viewport_rightarrow viewport_uparrow viewport_downarrow viewport_wheelup viewport_wheeldown viewport_drag_start "
    "viewport_drag_end viewport_pageup viewport_pagedown skip stop_skipping toggle_skip fast_skip bar_activate bar_deactivate "
    "bar_left bar_right bar_up bar_down save_delete save_page_prev save_page_next drag_activate drag_deactivate console "
    "console_exit console_older console_newer director toggle_music viewport_up viewport_down performance image_load_log "
    "profile_once memory_profile").split()


def sdk_keymap(sdk):
    t = read_head(os.path.join(sdk, "renpy", "common", "00keymap.rpy"), 1 << 20) if sdk else None
    if not t:
        return None
    i = t.find("config.keymap = dict(")
    j = t.find("\n    )", i)
    return re.findall(r"^\s+(\w+)\s*=", t[i:j], re.M) if i >= 0 else None


def imports_gui7(source):
    statement = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in (tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.NL):
                continue
            if token.type != tokenize.NEWLINE and token.string not in (";", ":"):
                statement.append((token.type, token.string))
                continue
            if statement and statement[0][1] == "$":
                statement.pop(0)
            if statement and statement[0][1] in ("from", "import"):
                try:
                    node = ast.parse(tokenize.untokenize(statement)).body[0]
                except (SyntaxError, IndexError, ValueError):
                    node = None
                if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "gui7" for a in node.names):
                    return True
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "gui7":
                    return True
            statement.clear()
    except (IndentationError, tokenize.TokenError, SyntaxError):
        pass
    return False


class RenpyCtx:
    """各检查共用：文件分类、开发文件集合、build.classify 规则。"""

    def __init__(self, P, args):
        self.P, self.args = P, args
        self.units = None
        self.rpy = P.game((".rpy",))
        self.rpyc = P.game((".rpyc",))
        self.hand, self.gen = [], []
        for rel in self.rpy:
            parts = rel.split("/")
            if parts[1] == "tl":
                continue
            if GEN_DIRS & set(parts[1:-1]) or rel.endswith("_generated.rpy"):
                self.gen.append(rel)
            else:
                self.hand.append(rel)
        self.rules, self.rule_notes = load_classify(P)
        dev_sure, dev_maybe, shipped = set(), set(), set()
        for rel in self.rpy + self.rpyc:
            name = rel.rsplit("/", 1)[1]
            stem = rel[:-1] if rel.endswith(".rpyc") else rel
            parts = rel.split("/")
            if DEV_SURE_RE.match(name):
                dev_sure.add(stem)
            elif any(fnmatch.fnmatch(name, pat) for pat in DEV_MAYBE_PATS) or "dev" in parts[1:-1]:
                dev_maybe.add(stem)
            if rel.endswith(".rpy") and parts[1] != "tl":
                head = P.text(rel)[:400].splitlines()[:3]
                if head and "port-check: dev-only" in head[0]:
                    dev_maybe.add(stem)
                elif name.startswith("zz_") and "os.environ" in P.text(rel):
                    dev_maybe.add(stem)
                if any("port-check: release-file" in h or "port-check: ship ok" in h for h in head):
                    shipped.add(stem)
        dev_maybe -= dev_sure
        self.dev_sure, self.dev_maybe, self.shipped = dev_sure, dev_maybe, shipped
        self.dev_all = (dev_sure | dev_maybe) - shipped

    def dev_only(self, rel):
        lines = self.P.lines(rel)
        return (bool(lines) and "port-check: dev-only" in lines[0]) or rel in self.dev_all


def ck_compiled(ctx, c, magic, magic_src):
    P = ctx.P
    rpy = P.game((".rpy", ".rpym"))
    if not rpy:
        if ctx.rpyc:
            c.skip("工程里只有 .rpyc、没有 .rpy 源码，没有可比的")
        else:
            c.skip("工程里没有 .rpy / .rpyc")
        return
    stale, missing, other = [], [], []
    other_magic = [m for m, _ in MAGIC_FAMILY if m and m != magic]
    for rel in rpy:
        try:
            with open(P.tree.abspath(rel), "rb") as f:
                data = f.read()
        except OSError:
            continue
        if (rel + "c") not in P.tree.files:
            missing.append((rel, len(data)))
            continue
        try:
            with open(P.tree.abspath(rel + "c"), "rb") as f:
                f.seek(-16, 2)
                rec = f.read(16)
        except OSError:
            rec = None
        if rec == hashlib.md5(data + magic).digest():
            c.ok()
        else:
            stale.append((rel, len(data)))
            if any(rec == hashlib.md5(data + m).digest() for m in other_magic):
                other.append(rel)
    c.note = f"按 RPYC_MAGIC {magic.decode()}（{magic_src}）比对 {len(rpy)} 个源文件"
    if stale:
        mb = sum(n for _, n in stale) / 1e6
        heavy = len(stale) >= 50 or mb >= 1
        msg = f"{len(stale)} 个 .rpy（{mb:.1f} MB）的内容与 .rpyc 记录的不一致：下次启动要重新编译；投稿后作为存档兼容基线的语句名也会变"
        if other:
            msg += f"（其中 {len(other)} 个是用另一个 Ren'Py 系列编译的，例如 {other[0]}）"
        fix = "用你要交付的那个 SDK 启动一次工程（或 renpy.py <工程> quit）让它重编；不要用 compile 命令（强制全量重编）"
        (c.fail if heavy else c.warn)(msg, fix=fix)
        for rel, _ in stale[:200]:
            c.warn(".rpyc 不是最新", file=rel, fix=fix)
    if missing:
        c.warn(f"{len(missing)} 个 .rpy 没有 .rpyc（第一次启动才编译）", file=missing[0][0],
               fix="用 SDK 启动一次工程再打包")
    rpy_set = {r for r in P.tree.files if r.endswith((".rpy", ".rpym"))}
    orphans = [r for r in ctx.rpyc + P.game((".rpymc",)) if r[:-1] not in rpy_set and not r.startswith("game/tl/None/common.rpym")]
    for rel in orphans[:200]:
        c.warn("孤立的 .rpyc（对应的 .rpy 已删）：Ren'Py 照样加载它", file=rel, fix="确认不要了就把这个 .rpyc 也删掉")


def ck_version(ctx, c, det, sdk_ver):
    v = parse_ver(det["version"])
    fam = det["family"]
    if v:
        c.note = f"Ren'Py {fmt(v)}（依据 {det['source']}）"
        if v[:2] in ((8, 5), (8, 6)):
            c.ok()
            if v[:2] == (8, 6):
                c.warn("8.6 的网页版需要 WebGL 2.0（iOS 15+ / Safari 15+），发布说明里写明", fix="在发布说明里写明网页版的设备要求")
        else:
            c.warn(f"Ren'Py {fmt(v)} 比 8.6 新：你要投稿的平台不一定已支持", fix="先确认平台支持的 Ren'Py 版本")
    elif fam in ("8.6", "8.4-8.5", "8.4+"):
        c.note = f"包里没有确切版本号，.rpyc 是 {fam} 格式"
        c.ok()
        if fam != "8.6":
            c.warn(".rpyc 的格式在 8.4 和 8.5 之间相同，分不出你用的是不是 8.4（8.4 要先升级）",
                   fix="用 Ren'Py 8.5 / 8.6 启动一次工程，log.txt 会记下版本")
    elif sdk_ver and sdk_ver[:2] in ((8, 5), (8, 6)):
        c.note = f"工程里读不出版本，按 --sdk 的 Ren'Py {fmt(sdk_ver)} 假定"
        c.ok()
        c.warn("工程里没有任何版本痕迹（log.txt / .rpyc）", fix="用 Ren'Py 8.5 / 8.6 启动一次工程再打包")
    else:
        c.skip("工程里读不出 Ren'Py 版本（没有 log.txt、.rpyc、renpy/）：用 Ren'Py 8.5 / 8.6 启动一次再查，或加 --sdk")
        return
    for cf in det["conflicts"]:
        c.warn("版本来源互相矛盾：" + cf, fix="用你要交付的 SDK 重新启动一次工程（会重编 .rpyc、重写 log.txt）")
    if sdk_ver and v and sdk_ver[:2] != v[:2]:
        c.warn(f"--sdk 是 Ren'Py {fmt(sdk_ver)}，工程是 {fmt(v)}：lint / 冒烟结果只代表 {fmt(sdk_ver)}",
               fix="用与工程同系列的 SDK 跑 lint / 冒烟")


def ck_features(ctx, c, det):
    v = parse_ver(det["version"])
    series = v[:2] if v else {"8.6": (8, 6), "8.4-8.5": (8, 5)}.get(det["family"])
    hits86, hits853 = [], []
    for rel in ctx.P.game((".rpy", ".rpym", ".py")):
        for i, line in enumerate(ctx.P.lines(rel)):
            if line.lstrip().startswith("#"):
                continue
            if SDK86_API.search(line):
                hits86.append((rel, i + 1, line.strip()[:80]))
            elif SDK853_API.search(line):
                hits853.append((rel, i + 1, line.strip()[:80]))
    c.ok(1)
    for rel, ln, s in hits86[:20]:
        if series == (8, 5):
            c.fail(f"用到了 Ren'Py 8.6 才有的功能，但工程是 8.5：{s}", rel, ln, fix="用 8.5 就删掉这处；要用 8.6 就整个工程换成 8.6")
        else:
            c.warn(f"用到了 Ren'Py 8.6 才有的功能：{s}", rel, ln, fix="确认用 8.6 SDK 构建")
    if hits853 and v and v[:2] == (8, 5) and v < (8, 5, 3):
        rel, ln, s = hits853[0]
        c.fail(f"用到了 Ren'Py 8.5.3 才有的 config.say_menu_text_filters，但工程是 {fmt(v)}", rel, ln, fix="换成 8.5.3 及以上")


def ck_save_directory(ctx, c):
    found, override, early, late = [], [], [], []
    for rel in ctx.P.game((".rpy", ".rpym", ".py")):
        if rel.startswith("game/tl/"):
            continue
        top = ""
        for i, line in enumerate(ctx.P.lines(rel)):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if not line[0].isspace():
                top = s
            m = re.search(r"config\.save_directory\s*=\s*(?:_\(\s*)?(None|['\"]([^'\"]*)['\"])", line)
            if m:
                found.append((rel, i + 1, m.group(2)))
                if m.group(2):
                    stage = s if s.startswith("define") else top
                    (early if re.match(r"define\b|python\s+early\b", stage) else late).append(found[-1])
            if re.search(r"\bconfig\.savedir\s*=", line) and not ctx.dev_only(rel):
                override.append((rel, i + 1, s[:80]))
    vals = [x for x in found if x[2]]
    moved = [x for x in late if x[2] not in {e[2] for e in early}]
    if not vals:
        where = found[0] if found else (None, None, None)
        c.fail("没有设 config.save_directory（或设成了 None）：网页版和桌面版存档会落进默认目录，可能和别的作品混在一起",
               where[0], where[1], fix='在 options.rpy 里写 define config.save_directory = "<作品名>-<一串数字>"（全平台唯一）')
    elif not early:
        c.fail("config.save_directory 写在 init 阶段，晚于 Ren'Py 定下存档位置：网页版存档会落在 game/saves，刷新就丢",
               vals[0][0], vals[0][1], fix=f'改成顶格的 define config.save_directory = "{vals[0][2]}"（名字别变）')
    elif moved:
        c.fail(f'init 阶段又把 config.save_directory 改成 "{moved[0][2]}"：这时存档位置已按 "{early[0][2]}" 定下，改了不生效',
               moved[0][0], moved[0][1], fix="删掉这一处，只留顶格的 define；已经发布过的作品保留玩家存档实际所在的那个名字")
    else:
        c.ok()
        c.note = "save_directory = " + ", ".join(sorted({x[2] for x in vals}))
        if len({x[2] for x in vals}) > 1:
            c.warn("save_directory 设了不止一个值：" + ", ".join(sorted({x[2] for x in vals})), vals[1][0], vals[1][1],
                   fix="只留一处；改名会让玩家旧存档全部看不到")
    for rel, ln, s in override:
        c.warn(f"改了 config.savedir：网页版上存档会写到刷新就丢的位置（{s}）", rel, ln,
               fix="网页版不要改 savedir；确实要改就套 if not renpy.emscripten")


def ck_button_padding(ctx, c):
    borders = None
    for rel in ctx.hand:
        for line in ctx.P.lines(rel):
            m = re.match(r"\s*define\s+gui\.button_borders\s*=\s*Borders\((.*)\)", line)
            if m:
                borders = m.group(1)
    if borders is None:
        c.skip("工程没有定义 gui.button_borders（没用 gui 模板，button 没有默认内边距）")
        return
    if re.fullmatch(r"[\s0,]*", borders):
        c.skip("gui.button_borders 是 0")
        return
    for rel in ctx.hand:
        if ctx.dev_only(rel):
            continue
        lines = ctx.P.lines(rel)
        for i, line in enumerate(lines):
            if line.strip() != "button:":
                continue
            body = block(lines, i)
            has_pad = any(re.match(r"\s*(padding|style|style_prefix)\b", b) for b in body)
            has_child = any(re.match(r"\s*(has|add|text|use|image|fixed|hbox|vbox)\b", b) for b in body)
            if has_pad or not has_child or styled_by_prefix(lines, i) or "port-check: padding ok" in above(lines, i, 6):
                c.ok()
            else:
                c.fail(f"button: 里有子元素但没写 padding：gui.button_borders = Borders({borders}) 会把子元素整体挪 (+4, +4)", rel, i + 1,
                       fix="在这个 button: 块里加 padding (0, 0)")


def styled_by_prefix(lines, i):
    limit = ind(lines[i])
    for j in range(i - 1, -1, -1):
        lj = lines[j]
        if not lj.strip():
            continue
        d = ind(lj)
        if d > limit:
            continue
        if re.match(r"\s*style_prefix\b", lj):
            return True
        limit = min(limit, d)
        if d == 0:
            return False
    return False


def ck_bar_default(ctx, c):
    for rel in ctx.hand:
        if ctx.dev_only(rel):
            continue
        lines = ctx.P.lines(rel)
        for i, line in enumerate(lines):
            s = line.strip()
            if not re.match(r"(bar|vbar|hbar):$", s):
                continue
            body = "\n".join(block(lines, i))
            if re.search(r"\b(left_bar|right_bar|top_bar|bottom_bar|base_bar|thumb|style|style_prefix)\b", body) or \
                    "port-check: bar ok" in above(lines, i, 6) or styled_by_prefix(lines, i):
                c.ok()
            else:
                c.fail(f"{s} 用的是 Ren'Py 默认进度条样式（不是原版的图）", rel, i + 1,
                       fix="给 left_bar / right_bar / thumb 原版贴图，透明热区写 Null()；确实要默认样式就加 ## port-check: bar ok")


def ck_closure(ctx, c):
    for rel in ctx.hand + ctx.gen:
        if ctx.dev_only(rel):
            continue
        lines = ctx.P.lines(rel)
        for i, line in enumerate(lines):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if re.match(r"\s*def \w+\(\s*(trans|tr|t)\s*,\s*st\s*,\s*at\s*\)", line):
                nested, cur = False, ind(line)
                for j in range(i - 1, -1, -1):
                    lj = lines[j]
                    if not lj.strip() or lj.strip().startswith("#") or ind(lj) >= cur:
                        continue
                    cur = ind(lj)
                    if lj.lstrip().startswith("def "):
                        nested = True
                        break
                    if cur == 0:
                        break
                if nested and "port-check: closure ok" not in above(lines, i):
                    c.fail(f"嵌套 def 当 ATL function：transform 随存档 pickle，闭包存不了 → 存档时崩溃（{s[:60]}）", rel, i + 1,
                           fix="改成模块级函数或模块级类的实例（参数放在实例属性里）")
                else:
                    c.ok()
            if re.search(r"\bfunction\s*=\s*lambda\b|^function\s+lambda\b", s) and "port-check: closure ok" not in above(lines, i):
                c.warn(f"lambda 当 ATL function：同样不能 pickle（{s[:60]}）", rel, i + 1, fix="改成模块级函数")


def ck_nearest(ctx, c):
    for rel in ctx.hand + ctx.gen:
        if ctx.dev_only(rel):
            continue
        for i, line in enumerate(ctx.P.lines(rel)):
            s = line.strip()
            if s.startswith("#"):
                continue
            if re.search(r"\bnearest\s*(?:=\s*)?False\b", s.split("##")[0]):
                c.fail(f"nearest False：网页版视频套上它整片黑（{s[:60]}）", rel, i + 1,
                       fix="要复位上一个变换的 nearest 用 nearest None")
            elif "nearest" in s:
                c.ok()


def ck_guisupport(ctx, c):
    P = ctx.P
    gs, gsc = "game/guisupport.rpy", "game/guisupport.rpyc"
    if P.exists(gs) and imports_gui7(P.text(gs)):
        ex1, _ = build_excluded(ctx.rules, gs)
        ex2, _ = build_excluded(ctx.rules, gsc)
        if ex1 and ex2:
            c.warn("game/guisupport.rpy 引用 gui7（SDK 模板的开发文件）：已被 build.classify 排除，但留着没用", gs,
                   fix="删掉 guisupport.rpy 和 guisupport.rpyc")
        else:
            c.fail("game/guisupport.rpy 引用 gui7（只有 Ren'Py 启动器里有）：进了发行包启动即崩", gs,
                   fix="删掉 guisupport.rpy 和 guisupport.rpyc（用到 gui.scale(n) 的地方换成 n）")
    elif P.exists(gsc) and not P.exists(gs):
        c.fail("game/guisupport.rpyc 是孤儿（.rpy 已删、.rpyc 还在，Ren'Py 照样加载）", gsc, fix="删掉这个 .rpyc")
    else:
        uses, defines = [], False
        for rel in ctx.rpy:
            t = P.text(rel)
            if re.search(r"^\s*def\s+scale\s*\(|gui\.scale\s*=", t, re.M):
                defines = True
            if not rel.endswith("guisupport.rpy") and "gui.scale(" in t:
                uses.append(rel)
        if uses and not defines:
            c.fail("用了 gui.scale()，但工程里没有定义（它在已删的 guisupport.rpy 里）→ 启动即崩", uses[0],
                   fix="把 gui.scale(n) 换成 n")
        else:
            c.ok()


def ck_dev_files(ctx, c):
    for stem in sorted((ctx.dev_sure | ctx.dev_maybe) - ctx.shipped):
        if "/tl/" in stem:
            continue
        sure = stem in ctx.dev_sure
        bad = [cand.rsplit(".", 1)[1] for cand in (stem, stem + "c") if not build_excluded(ctx.rules, cand)[0]]
        if bad and sure:
            c.fail(f"冒烟 / 探针脚本的 .{' / .'.join(bad)} 没被 build.classify(…, None) 排除：会进发行包", stem,
                   fix=f'在 options.rpy 加 build.classify("{stem}*", None)（.rpy 和 .rpyc 都要排除）')
        elif bad:
            c.warn(f"像开发文件（demo / spotcheck / dev/ / dev-only / 读环境变量的 zz_），.{' / .'.join(bad)} 没被排除出发行包", stem,
                   fix="确认是开发文件就 build.classify(…, None) 排除；正片要用就在文件前 3 行写 ## port-check: ship ok")
        else:
            c.ok()
    for rel, ln, msg in ctx.rule_notes:
        c.warn("build.classify " + msg, rel, ln, fix="把格式串换成字面路径，检查才能准确模拟")


def parse_screens(ctx):
    out = {}
    for rel in ctx.hand:
        lines = ctx.P.lines(rel)
        i = 0
        while i < len(lines):
            m = re.match(r"screen\s+(\w+)\s*(\(.*\))?\s*:", lines[i])
            if not m:
                i += 1
                continue
            j, body = i + 1, []
            while j < len(lines) and (not lines[j].strip() or ind(lines[j]) > 0):
                if lines[j].strip() and (not lines[j].strip().startswith("#") or "port-check" in lines[j]):
                    body.append((j + 1, lines[j]))
                j += 1
            out.setdefault(m.group(1), Scr(m.group(1), rel, i + 1, body, lines[max(0, i - 3):i]))
            i = j
    return out


class Scr:
    def __init__(self, name, rel, lineno, body, abv):
        self.name, self.rel, self.lineno = name, rel, lineno
        txt = [b for _, b in body]
        self.tag_menu = any(b.strip() == "tag menu" for b in txt)
        self.modal = any(re.match(r"\s*modal\s+True\b", b) for b in txt)
        self.uses = [m.group(1) for b in txt for m in [re.match(r"\s*use\s+(\w+)", b)] if m]
        self.ons, self.keys, btn = [], [], []
        k = 0
        while k < len(body):
            ln, b = body[k]
            s = b.strip()
            m = re.match(r'on\s+(["\'])(\w+)\1\s*(.*)$', s)
            km = re.match(r"key\s+(.+?)\s+action\s+(.+)$", s)
            if m:
                act = m.group(3)
                if act.rstrip().endswith(":") or not act:
                    j = k + 1
                    while j < len(body) and (not body[j][1].strip() or ind(body[j][1]) > ind(b)):
                        act += " " + body[j][1].strip()
                        j += 1
                self.ons.append((m.group(2), ln, re.sub(r"^action\s+", "", act.strip())))
            elif km:
                if any(x in km.group(1) for x in EXIT_KEYS):
                    self.keys.append((ln, km.group(1), km.group(2).split("  #")[0].strip()))
            elif not s.startswith(("timer ", "#")):
                btn.append(s)
            k += 1
        self.btn_text = "\n".join(btn)
        self.note = " ".join(abv) + " " + " ".join(b for b in txt if "port-check" in b)


def closure_of(screens, name, depth=4):
    seen, todo = [], [name]
    while todo and depth >= 0:
        nxt = []
        for n in todo:
            if n in screens and n not in seen:
                seen.append(n)
                nxt += screens[n].uses
        todo = nxt
        depth -= 1
    return [screens[n] for n in seen]


def collect_defs(ctx):
    defs = {}
    for rel in ctx.hand:
        lines = ctx.P.lines(rel)
        for i, line in enumerate(lines):
            m = re.match(r"\s{0,8}(?:def|class)\s+(\w+)\s*[(:]", line)
            if not m:
                continue
            body = []
            for l in lines[i + 1:i + 121]:
                if l.strip() and ind(l) <= ind(line):
                    break
                if not l.strip().startswith("#"):
                    body.append(l)
            defs.setdefault(m.group(1), "\n".join(body))
    return defs


def audioish(act, defs, depth=2):
    if AUDIO_ACT_RE.search(act):
        return True

    def body_audio(name, d, seen):
        b = defs.get(name)
        if b is None or name in seen:
            return False
        seen.add(name)
        if AUDIO_BODY_RE.search(b):
            return True
        return d > 0 and any(body_audio(n, d - 1, seen) for n in set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", b)))
    return any(body_audio(n, depth, set()) for n in set(re.findall(r"\b([A-Za-z_]\w*)\b", act)))


def ck_screens(ctx, c_replace, c_touch):
    screens = parse_screens(ctx)
    defs = collect_defs(ctx)
    for name, sc in sorted(screens.items()):
        if ctx.dev_only(sc.rel):
            continue
        group = closure_of(screens, name)
        if sc.tag_menu:
            ons = [(ev, ln, act, g) for g in group for ev, ln, act in g.ons]
            evs = {ev for ev, _, _, _ in ons}
            hit = False
            for a, b in (("show", "replace"), ("hide", "replaced")):
                au = [(ln, act, g) for ev, ln, act, g in ons if ev == a and audioish(act, defs)]
                if au and b not in evs and "port-check: replace ok" not in sc.note:
                    ln, act, g = au[0]
                    c_replace.warn(f'screen {name}（tag menu）on "{a}" 放声音（{act[:50]}），但没有 on "{b}"：从别的菜单界面切过来 / 切走时不触发',
                                   g.rel, ln, fix=f'把同样的动作也写在 on "{b}" 上')
                    hit = True
            if not hit:
                c_replace.ok()
        if (sc.tag_menu or sc.modal) and sc.keys and "port-check: exit ok" not in sc.note:
            btn = "\n".join(g.btn_text for g in group)
            same = any(act and act in btn for _, _, act in sc.keys)
            if EXIT_ACT_RE.search(btn) or same:
                c_touch.ok()
            else:
                ln, k, act = sc.keys[0]
                c_touch.warn(f"screen {name} 只有 key {k} → {act[:40]} 能离开，没有任何按钮带离开动作：手机上（没有右键 / Esc）退不出来",
                             sc.rel, ln, fix="加一个看得见的返回按钮（action Return() 等）")


def ck_call_from(ctx, c):
    gen_count = {}
    for rel in ctx.hand + ctx.gen:
        is_gen = rel in ctx.gen
        if not is_gen and ctx.dev_only(rel):
            continue
        for i, line in enumerate(ctx.P.lines(rel)):
            s = line.strip()
            if not s.startswith("call "):
                continue
            code = s.split("  #")[0].rstrip()
            if not re.match(r"call\s+(?!screen\b)(expression\s+)?[A-Za-z_\"']", code):
                continue
            if re.search(r"\bfrom\s+\w+\s*:?$", code):
                c.ok()
            elif is_gen:
                gen_count[rel] = gen_count.get(rel, 0) + 1
            else:
                c.warn(f"call 没写 from：返回点是自动生成的名字，脚本一改，停在被调 label 里的存档就回不去（{s[:60]}）", rel, i + 1,
                       fix="写成 call xxx from 一个固定名字")
    if gen_count:
        top = sorted(gen_count.items(), key=lambda kv: -kv[1])[:3]
        c.warn(f"生成的剧本里共 {sum(gen_count.values())} 处 call 没写 from（{len(gen_count)} 个文件）", top[0][0],
               fix="让生成器给每个 call 加 from <固定名字>")


def ck_keymap(ctx, c, sdk, det):
    known = sdk_keymap(sdk) if sdk else None
    src = "SDK" if known else "内置 8.5 列表"
    known = set(known or KEYMAP_85)
    is86 = (parse_ver(det["version"]) or (0, 0))[:2] == (8, 6) or det["family"] == "8.6"
    added, uses = set(), []
    for rel in ctx.rpy:
        if rel.split("/")[1] in ("tl",):
            continue
        txt = ctx.P.text(rel)
        added |= set(re.findall(r'config\.keymap\[\s*["\'](\w+)["\']\s*\]\s*=', txt))
        added |= set(re.findall(r'config\.keymap\.setdefault\(\s*["\'](\w+)["\']', txt))
        for m in re.finditer(r'^\s*key\s+"([^"]+)"', txt, re.M):
            uses.append((rel, txt.count("\n", 0, m.start()) + 1, m.group(1)))
        for gm in re.finditer(r'config\.gestures\s*=\s*\{([^}]*)\}', txt):
            for v in re.findall(r':\s*["\']([^"\']+)["\']', gm.group(1)):
                uses.append((rel, txt.count("\n", 0, gm.start()) + 1, v))
    pre = r'(?:(?:alt|meta|shift|noshift|ctrl|osctrl|repeat|keydown|keyup|any|anymod|anyrepeat|norepeat)_)*(?:K_|mouse|joy|pad_|toggle_|input_)'
    bad = [(r, l, n) for r, l, n in uses if not re.match(pre, n) and len(n) > 1 and n not in known and n not in added]
    c.note = f"事件名按{src}"
    for r, l, n in bad[:20]:
        msg = f'key / 手势用了 "{n}"，但 config.keymap 里没有这个事件名 → 第一次输入事件就抛 Invalid key specifier'
        fix = f'补 config.keymap["{n}"] = [...]，或改用已有的事件名'
        if is86 and not sdk:
            c.warn(msg + "（8.6 可能新增了事件名：加 --sdk 用 SDK 的列表复核）", r, l, fix=fix)
        else:
            c.fail(msg, r, l, fix=fix)
    c.ok(len(uses) - len(bad))


def ck_shadow(ctx, c):
    defs, assigns = {}, {}
    for rel in ctx.rpy:
        if rel.split("/")[1] == "tl":
            continue
        txt = ctx.P.text(rel)
        for m in re.finditer(r'^    def (\w+)\s*\(', txt, re.M):
            defs.setdefault(m.group(1), (rel, txt.count("\n", 0, m.start()) + 1))
        if ctx.dev_only(rel):
            continue
        for m in re.finditer(r'^\s*(?:default|define)\s+(\w+)\s*=(?!\s*lambda)|^\s*\$\s*(\w+)\s*=(?!=)(?!\s*lambda)', txt, re.M):
            n = m.group(1) or m.group(2)
            assigns.setdefault(n, (rel, txt.count("\n", 0, m.start()) + 1))
    clash = sorted(set(defs) & set(assigns))
    for n in clash[:20]:
        c.fail(f"函数 {n}() 又在 {assigns[n][0]}:{assigns[n][1]} 被当变量赋值：后执行的覆盖前者，调用时报 'xxx' object is not callable",
               defs[n][0], defs[n][1], fix="给函数或变量改名")
    if not clash:
        c.ok()


def ck_line_split(ctx, c):
    """逐字显示的对白样式（含父样式链）带 outlines 或负 line_spacing，却没接 auto_line_overlap_split → warn。"""
    parents, info, manual, auto_names, widgets = {}, {}, set(), set(), []
    for rel in ctx.rpy:
        if rel.split("/")[1] == "tl" or ctx.dev_only(rel):
            continue
        txt = ctx.P.text(rel)
        lines = txt.split("\n")
        if re.search(r"(?<!def )auto_line_overlap_split\s*\(|auto_line_split_install\s*\(", txt) and not rel.endswith("text_split.rpy"):
            auto_names.update(re.findall(r"""["'](\w+)["']""", txt))
        cur = None
        for i, line in enumerate(lines):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if ind(line) == 0:
                ms = re.match(r"screen\s+(\w+)", s)
                cur = ms.group(1) if ms else None
                mst = re.match(r"style\s+(\w+)(?:\s+is\s+(\w+))?\s*(:)?", s)
                if mst:
                    name, parent, colon = mst.groups()
                    if parent:
                        parents[name] = parent
                    if colon:
                        body = "\n".join(block(lines, i))
                        inf = info.setdefault(name, {"rel": rel, "ln": i + 1, "ol": None, "neg": None})
                        if re.search(r"^\s*line_overlap_split\b", body, re.M):
                            manual.add(name)
                        mo = re.search(r"^\s*outlines\s+(.+)$", body, re.M)
                        if mo and mo.group(1).strip() != "[]":
                            nums = [float(x) for x in re.findall(r"\(\s*([0-9]+(?:\.[0-9]+)?)\s*,", mo.group(1))]
                            inf["ol"] = max(nums) if nums else 1.0
                        ml = re.search(r"^\s*line_spacing\s+(-[0-9]+(?:\.[0-9]+)?)\b", body, re.M)
                        if ml:
                            inf["neg"] = float(ml.group(1))
            if cur in ("say", "nvl_dialogue") and re.match(r"text\s+(?:what|d\.what)\b", s):
                body = " ".join(x.strip() for x in ([s] + block(lines, i) if s.endswith(":") else [s]))
                if "alpha=0.0" in body or 'color "#0000"' in body or "outlines []" in body:
                    continue
                ok = "port-check: line-overlap ok" in (above(lines, i) + " " + body)
                sm = re.search(r'\bstyle\s+["\'](\w+)["\']', body)
                st = sm.group(1) if sm else ("nvl_dialogue" if cur == "nvl_dialogue" else "say_dialogue")
                mo = re.search(r"\boutlines\s+(\[[^\]]*\]|\w+(?:\([^)]*\))?)", body)
                ol = None
                if mo and mo.group(1).strip() != "[]":
                    nums = [float(x) for x in re.findall(r"\(\s*([0-9]+(?:\.[0-9]+)?)\s*,", mo.group(1))]
                    ol = max(nums) if nums else 1.0
                widgets.append((rel, i + 1, st, ol, ok, "line_overlap_split" in body))
    seen, n_checked = set(), 0
    for rel, ln, st, in_ol, ok, inline in widgets:
        n_checked += 1
        sn, visited, auto, ol, neg, man, where = st, set(), False, None, None, False, None
        while sn and sn not in visited:
            visited.add(sn)
            auto = auto or sn in auto_names
            inf = info.get(sn)
            if inf:
                if ol is None and inf["ol"] is not None:
                    ol, where = inf["ol"], where or (inf["rel"], inf["ln"])
                if neg is None and inf["neg"] is not None:
                    neg, where = inf["neg"], where or (inf["rel"], inf["ln"])
            man = man or sn in manual
            sn = parents.get(sn)
        if in_ol is not None:
            ol, where = in_ol, (rel, ln)
        if ok or auto or (ol is None and neg is None):
            continue
        where = where or (rel, ln)
        if where in seen:
            continue
        seen.add(where)
        why = " + ".join(x for x in (f"outlines（≈{ol:g}px）" if ol is not None else "", f"负 line_spacing（{neg:g}）" if neg is not None else "") if x)
        c.warn(f"逐字显示的对白样式 {st} 带 {why}，" + ("手写了 line_overlap_split（换字体 / 字号 / 行距就失效）" if (man or inline) else "没设 line_overlap_split")
               + "，也没接 auto_line_overlap_split", where[0], where[1],
               fix="接 scripts/renpy_text/text_split.rpy：init 999 python: auto_line_split_install([样式名…])；确认无需处理就在样式上方写 `## port-check: line-overlap ok`")
    if not seen:
        if n_checked:
            c.ok(n_checked)
        else:
            c.skip("没有 say / nvl_dialogue 的对白 text what")


def ck_history(ctx, c):
    uses, sets = None, False
    for rel in ctx.rpy:
        if rel.split("/")[1] == "tl":
            continue
        txt = ctx.P.text(rel)
        if uses is None and "_history_list" in txt:
            uses = rel
        if re.search(r'^\s*(?:define\s+config\.history_length\s*=\s*[1-9]|config\.history_length\s*=\s*[1-9])', txt, re.M):
            sets = True
    if uses and not sets:
        c.fail("用了 _history_list，但没有设 config.history_length（默认 None = 不记履历，履历界面永远是空的）", uses,
               fix="define config.history_length = 250")
    else:
        c.ok()


def ck_assets(ctx, c, archive_names):
    P = ctx.P
    game_files = {r[5:] for r in P.tree.files if r.startswith("game/")}
    lower = {r.lower() for r in game_files} | {n.lower() for n in archive_names}
    seen, alts = {}, {}
    logical = set()   # config.font_name_map["fonts/x.ttf"] = …：逻辑名，不是文件
    for rel in ctx.hand:
        logical |= set(re.findall(r"font_name_map\[\s*['\"]([^'\"]+)['\"]\s*\]", P.text(rel)))
    for rel in ctx.hand + ctx.gen:
        if ctx.dev_only(rel):
            continue
        lines = P.lines(rel)
        for i, line in enumerate(lines):
            s = line.strip()
            if not s or s.startswith("#") or "build.classify" in s or "build.archive" in s:
                continue
            if "port-check: asset ok" in (lines[i - 1] if i else ""):
                continue
            for m in PATH_RE.finditer(line):
                seen.setdefault(m.group(1), (rel, i + 1))
            for lm in re.finditer(r"\[([^\[\]]*)\]", line):   # Frame(["a.png", "b.png"]) 这类候选列表：有一个在就行
                grp = [m.group(1) for m in PATH_RE.finditer(lm.group(1))]
                if len(grp) > 1:
                    for g in grp:
                        alts.setdefault(g, set()).update(grp)
    def resolve(p):
        for base in ("", "images/", "audio/", "fonts/"):
            q = posixpath.normpath(base + p)
            if q in game_files or q in archive_names:
                return q
        return None
    for p, (rel, ln) in sorted(seen.items()):
        if p in alts and any(resolve(a) for a in alts[p]):
            c.ok()
            continue
        if p.startswith(("http", "/")) or "*" in p or "\\" in p or p in logical:
            continue
        hit = None
        for base in ("", "images/", "audio/", "fonts/"):
            q = posixpath.normpath(base + p)
            if q in game_files or q in archive_names:
                hit = q
                break
        if hit is None:
            if "/" in p and not any(posixpath.normpath(b + p).lower() in lower for b in ("", "images/", "audio/", "fonts/")):
                c.fail(f"引用的素材不存在：{p}", rel, ln, fix="补上文件或改正路径（只报带目录的写死路径；拼接出来的路径查不了）")
            elif "/" in p:
                c.warn(f"引用的素材只在大小写不同的文件名下存在：{p}", rel, ln, fix="文件名大小写和脚本里写的保持一致（别的工具 / 服务器未必像 Ren'Py 一样不区分大小写）")
            continue
        c.ok()
        if hit in game_files:
            ex, pat = build_excluded(ctx.rules, "game/" + hit)
            if ex:
                c.fail(f"引用的素材 game/{hit} 被 build.classify(\"{pat}\", None) 排除出发行包", rel, ln,
                       fix="改排除规则，或改用会进包的那份文件")
    c.note = f"写死的素材路径 {len(seen)} 处" + ("（含 .rpa 归档里的文件名）" if archive_names else "")


def load_progressive(text):
    rules = []
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        try:
            f_rule, f_type, f_pattern = line.rstrip("\r\n").split(" ", 2)
        except ValueError:
            continue
        if f_rule in "+-" and f_type in ("image", "music", "voice"):
            rules.append((f_rule == "+", f_type, f_pattern))
    return rules


def web_audio_type(rules, name):
    """照 SDK launcher/game/web.rpy：先找 music 规则里第一条命中的，命中 + 就是 music；否则再看 voice。"""
    def fm(t):
        for rule, f_type, pat in rules:
            if f_type == t and sdk_match(name, pat):
                return rule
        return False
    if fm("music"):
        return "music"
    if fm("voice"):
        return "voice"
    return None


def first_rule(rules, name, t):
    for rule, f_type, pat in rules:
        if f_type == t and sdk_match(name, pat):
            return ("+ " if rule else "- ") + t + " " + pat
    return None


def ck_progressive(ctx, c):
    P = ctx.P
    audio = []
    for rel in P.tree.files:
        if not rel.startswith("game/") or not rel.lower().endswith(WEB_AUDIO_EXT):
            continue
        if AUDIO_SKIP_DIRS & set(rel.split("/")[1:-1]):
            continue
        if not build_excluded(ctx.rules, rel)[0]:
            audio.append(rel)
    audio.sort()
    vmap = {}
    for a in audio:
        m = VOICE_DIR_RE.match(a)
        if m:
            vmap[a] = m.group(1)
    if P.exists("progressive_download.txt"):
        rules = load_progressive(P.text("progressive_download.txt"))
    else:
        rules = SDK_PD_DEFAULT
        lvl = c.fail if vmap else c.warn
        lvl("没有 progressive_download.txt：打网页版时 SDK 用默认规则（+ music game/audio/** 会把 game/audio 下的语音也当音乐，下载后永不释放）",
            fix="从 skill 的 templates/progressive_download.txt 拷一份到工程根目录，按你的语音目录改")
    as_music, in_zip = {}, {}
    zip_n = zip_bytes = n_ok = 0
    for a in audio:
        t = web_audio_type(rules, a)
        if t is None:
            zip_n += 1
            zip_bytes += P.tree.files.get(a, 0)
        base = vmap.get(a)
        if base is None:
            continue
        if t == "music":
            as_music.setdefault(base, []).append(a)
        elif t is None:
            in_zip.setdefault(base, []).append(a)
        else:
            n_ok += 1
    for base, lst in sorted(as_music.items()):
        hit = first_rule(rules, lst[0], "music") or "SDK 默认规则"
        c.fail(f"{base}/ 下 {len(lst)} 个语音文件会被网页版当成音乐（下载后永不释放内存；例 {lst[0]}，命中 `{hit}`）",
               "progressive_download.txt" if P.exists("progressive_download.txt") else None,
               fix=f"在 `{hit}` 之前加一行 `- music {base}/**`，再加 `+ voice {base}/**`（只把 voice 规则写在前面不起作用）")
    for base, lst in sorted(in_zip.items()):
        c.warn(f"{base}/ 下 {len(lst)} 个语音文件不走按需下载（留在 game.zip，例 {lst[0]}）",
               "progressive_download.txt" if P.exists("progressive_download.txt") else None, fix="确认是否有意；一般应写 + voice 规则")
    if zip_bytes > 32 * 1024 * 1024:
        c.warn(f"共 {zip_n} 个音频（{zip_bytes / 1048576:.0f} MiB）两类规则都没命中、会打进 game.zip：手机浏览器可能下不完",
               fix="给这些音频写 + music / + voice 规则")
    c.ok(max(n_ok, 1))
    c.note = f"音频 {len(audio)} 个，其中按目录认作语音 {len(vmap)} 个（目录名 voice / voices / vo / cv）"


def png_size(path):
    try:
        with open(path, "rb") as f:
            h = f.read(24)
    except OSError:
        return None
    if len(h) < 24 or h[:8] != b"\x89PNG\r\n\x1a\n" or h[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", h[16:24])


def ck_icons(ctx, c, sdk):
    P = ctx.P
    dflt = {}
    if sdk:
        for rel in ("rapt/templates/android-icon_foreground.png", "rapt/templates/android-icon_background.png",
                    "rapt/templates/renpy-presplash.jpg", "rapt/templates/pygame-presplash.jpg", "web/web-presplash.jpg",
                    "web/web-icon.png", "the_question/android-icon_foreground.png", "launcher/game/images/logo.png",
                    "the_question/icon.ico", "the_question/icon.icns", "tutorial/icon.ico", "tutorial/icon.icns"):
            p = os.path.join(sdk, *rel.split("/"))
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    dflt[hashlib.md5(f.read()).hexdigest()] = rel
    need = [("web", "web-icon.png", True), ("web", ("web-presplash.jpg", "web-presplash.png", "web-presplash.webp"), False),
            ("windows", "icon.ico", False), ("mac", "icon.icns", False),
            ("android", "android-icon_foreground.png", False), ("android", "android-icon_background.png", False),
            ("android", ("android-presplash.jpg", "android-presplash.png"), False)]
    for plat, f, must in need:
        alts = f if isinstance(f, tuple) else (f,)
        hit = [x for x in alts if P.exists(x)]
        if not hit:
            msg = f"{plat}：缺 {' / '.join(alts)}（会用 Ren'Py 默认图）"
            fix = "用作品自己的主视觉做一张放在工程根目录（skill 的 scripts/common/make_icons.py 可以生成）"
            (c.fail if must else c.warn)(msg, fix=fix)
            continue
        with open(P.tree.abspath(hit[0]), "rb") as fh:
            md5 = hashlib.md5(fh.read()).hexdigest()
        if md5 in dflt:
            c.fail(f"{plat}：{hit[0]} 和 Ren'Py 默认的 {dflt[md5]} 一模一样", hit[0], fix="换成作品自己的图")
            continue
        if hit[0] == "web-icon.png":
            sz = png_size(P.tree.abspath(hit[0]))
            if not sz:
                c.fail("web-icon.png 不是 PNG", hit[0], fix="存成 PNG")
                continue
            w, h = sz
            if w != h or w < 512:
                c.fail(f"web-icon.png 是 {w}×{h}：要正方形且边长 ≥ 512，否则网页打包直接失败", hit[0], fix="重做成 ≥512 的正方形 PNG")
                continue
        c.ok()
    if not dflt:
        c.note = "没给 --sdk：只查了有没有、尺寸，没和 Ren'Py 默认图比对"


def ck_archives(ctx, c):
    """.rpa：标准 RPA-3.0 / 2.0 头 → 提示（平台会先解包）；其它头 → 失败。顺便读出文件名表给素材检查用（受限 unpickle，只允许基本类型）。"""
    names = set()
    rpas = [r for r in ctx.P.tree.files if r.startswith("game/") and r.lower().endswith(".rpa") and not in_game_skip(r)]
    if not rpas:
        c.ok()
        c.note = "没有 .rpa"
        return names
    for rel in sorted(rpas):
        try:
            with open(ctx.P.tree.abspath(rel), "rb") as f:
                head = f.readline(80)
                m3 = re.match(rb"^RPA-3\.0 ([0-9a-fA-F]{16}) ([0-9a-fA-F]{8})\r?\n$", head)
                m2 = re.match(rb"^RPA-2\.0 ([0-9a-fA-F]{16})\r?\n$", head)
                if not (m3 or m2):
                    c.fail(f"非标准 .rpa 头（{head[:24]!r}）：自定义加密 / 改过的归档，平台解不开会拒收", rel,
                           fix="上传未封包的工程（不要 build 生成的归档）")
                    continue
                off = int((m3 or m2).group(1), 16)
                f.seek(off)
                raw = f.read(64 * 1024 * 1024 + 1)
            idx = safe_index(zlib.decompress(raw))
            names |= {str(k).replace("\\", "/") for k in idx}
            c.warn(f"标准 .rpa 归档（{len(idx)} 个文件）：平台会先解包再处理；直接交未封包的工程更省事", rel,
                   fix="交付源码工程时不要带 build 生成的 .rpa")
        except Exception as e:  # noqa: BLE001
            c.fail(f".rpa 索引读不出来（{type(e).__name__}: {e}）", rel, fix="重新打包，或上传未封包的工程")
    return names


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if module in ("builtins", "__builtin__") and name in ("bytes", "bytearray", "dict", "list", "tuple", "str", "int", "set"):
            return getattr(__import__("builtins"), name)
        if module == "_codecs" and name == "encode":
            return lambda s, enc="latin1": s.encode(enc) if isinstance(s, str) and str(enc).lower() in ("latin1", "latin-1", "utf-8", "utf8", "ascii") else b""
        raise pickle.UnpicklingError(f"不允许的对象 {module}.{name}")


def safe_index(raw):
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("索引太大")
    d = _RestrictedUnpickler(io.BytesIO(raw), encoding="latin1").load()
    if not isinstance(d, dict):
        raise ValueError("索引不是 dict")
    return d


SAY_RE = re.compile(r'^\s*(?:(?:old|new|[A-Za-z_]\w*)\s+)?"(?:[^"\\]|\\.)*"\s*(?:with\s+\w+\s*)?(?:id\s+\w+\s*)?$')


def ck_code_scan(ctx, c):
    hits = {}
    for rel in ctx.P.game((".rpy", ".rpym", ".py", ".js", ".html")):
        is_rpy = rel.endswith((".rpy", ".rpym"))
        for i, line in enumerate(ctx.P.lines(rel)):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if is_rpy and SAY_RE.match(line) and not s.startswith(("define ", "default ", "$")):
                continue   # 台词 / 翻译字符串里的英文单词（requests、socket…）不是代码
            for cat, zh, rx in SCAN_RULES:
                if rx.search(line):
                    hits.setdefault(cat, []).append((rel, i + 1, s[:120]))
    for cat, zh, _ in SCAN_RULES:
        for rel, ln, s in hits.get(cat, [])[:300]:
            c.warn(f"[{zh}] {s}", rel, ln, fix="平台会逐条人工审查这类代码：用不到就删掉，开发用的放进排除出包的开发文件，留着的在投稿说明里写用途")
    c.ok()
    c.note = "命中：" + ("，".join(f"{zh} {len(hits[cat])}" for cat, zh, _ in SCAN_RULES if hits.get(cat)) or "无")


def ck_hygiene(P, c, kind):
    t = P.tree
    total = sum(t.files.values())
    c.note = f"{len(t.files)} 个文件，共 {total / 1048576:.0f} MiB"
    if t.links:
        for r in t.links[:20]:
            c.fail("符号链接 / 目录联接：平台会拒收（打包时也可能把链接外的东西带进去）", r, fix="换成真实文件")
    for r in t.special[:20]:
        c.fail("特殊文件（设备 / 管道等）", r, fix="删掉")
    secrets = [r for r in t.files if r.lower().endswith(SECRET_EXT) or r.rsplit("/", 1)[-1].lower() in ("android.keystore", "bundle.keystore", ".env")]
    for r in sorted(secrets)[:20]:
        c.fail("密钥 / 证书文件：不要放进交付的工程", r, fix="移出工程目录，另行离线备份")
    if len(t.files) > LIMITS["max_files"]:
        c.fail(f"文件数 {len(t.files)} 超过 {LIMITS['max_files']}", fix="删掉不需要的文件")
    if total > LIMITS["max_total"]:
        c.fail(f"总大小 {total / 1024 ** 3:.1f} GiB 超过 12 GiB", fix="删掉不需要的文件")
    for r, n in t.files.items():
        if n > LIMITS["max_file"]:
            c.fail(f"单个文件 {n / 1024 ** 3:.1f} GiB 超过 4 GiB", r, fix="拆分或压缩")
    exe = sorted(r for r in t.files if r.lower().endswith(EXEC_EXT))
    engine_dirs = ("lib/", "renpy/") if kind == "renpy" else ()
    exe_shown = [r for r in exe if not r.startswith(engine_dirs)]
    for r in exe_shown[:15]:
        c.warn("可执行文件 / 脚本：网页版用不到，平台会人工确认", r, fix="不是游戏必需的就别放进交付包")
    if len(exe_shown) > 15:
        c.warn(f"…另有 {len(exe_shown) - 15} 个可执行文件 / 脚本")
    for r in t.skipped_dirs:
        c.warn(f"{r}/ 目录：交付包里不要带", r, fix="打包时排除")
    for r, n in sorted(t.files.items()):
        if r.lower().endswith(VID_EXT) and n > BIG_VIDEO:
            c.warn(f"大视频 {n / 1048576:.0f} MiB：网页玩家要整段下载，平台会人工确认", r, fix="确认码率；网页版可另备一份小的 H.264 MP4")
    if kind == "renpy":
        for d in ("game/saves", "game/cache"):
            if any(r.startswith(d + "/") for r in t.files):
                c.warn(f"{d}/：交付包里不要带（存档可能含个人数据；cache 平台会重建）", d, fix="打包前删掉或排除")
        for r in ("traceback.txt", "errors.txt"):
            if r in t.files:
                c.warn(f"{r}：上次运行出过错（交付前看一眼内容，修好后删掉）", r, fix="修好问题后删掉这个文件")
        if any(r.startswith("renpy/") for r in t.files) and any(r.startswith("lib/") for r in t.files):
            c.warn("这是打包后的发行版（带 renpy/ 和 lib/）：投稿一般交工程本身（含 .rpy 的 game/）", fix="交工程目录")
    c.ok()


# ================================================================================================ 网页版 Python 检查
## 按 8.5.2 网页运行时的内置扩展和打包的标准库核对：ctypes / ssl / sqlite3 / tkinter / winreg / msvcrt / winsound
## 一 import 就抛 ImportError；subprocess / multiprocessing / socket 导得进但用不了（起不了进程、没有原始套接字）。
WEB_UNAVAILABLE = frozenset(("ctypes", "subprocess", "multiprocessing", "socket", "ssl", "tkinter", "sqlite3",
                             "winreg", "msvcrt", "winsound"))
PY_BLOCK = re.compile(r"\s*(?:(?:init(?:\s+[+-]?\d+)?\s+)?python(?:\s+(?:early|hide|in\s+[\w.]+))*|translate\s+\w+\s+python)"
                      r"\s*:\s*(?:#.*)?$")
TRIPLE_QUOTE = re.compile("\"\"\"|'''")
STORE_DEFAULT = re.compile(r"\s*default\s+(?:[+-]?\d+\s+)?([A-Za-z_]\w*)\s*=")
## 只在游戏开始以后才跑的回调除外：那时 default 一定赋过值了
CALLBACK_SETTING = re.compile(r"(?:renpy\.)?config\.(?!after_|save_json_|say_arguments_|character_|all_character_)"
                              r"(?:\w+_callbacks?|periodic_callback|overlay_functions)$")
TRY_NODES = (ast.Try, getattr(ast, "TryStar", ast.Try))
FUNC_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr
    return ""


def const_str(node):
    v = getattr(node, "value", None)
    return v if isinstance(v, str) else None


def web_truth(node):
    """条件在网页版上的真值；确定不了返回 None。"""
    name = dotted(node)
    if name in ("renpy.emscripten", "renpy.mobile"):
        return True
    if name in ("renpy.windows", "renpy.macintosh", "renpy.linux", "renpy.android", "renpy.ios"):
        return False
    v = getattr(node, "value", None)
    if isinstance(node, ast.Constant) and isinstance(v, bool):
        return v
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = web_truth(node.operand)
        return None if inner is None else not inner
    if isinstance(node, ast.BoolOp):
        values = [web_truth(x) for x in node.values]
        decisive = isinstance(node.op, ast.Or)
        if decisive in values:
            return decisive
        return None if None in values else not decisive
    if isinstance(node, ast.Call) and node.args:
        func, arg = dotted(node.func), const_str(node.args[0])
        if func == "renpy.variant" and arg in ("web", "mobile", "pc", "android", "ios"):
            return arg in ("web", "mobile")
        if func == "sys.platform.startswith" and arg is not None:
            return "emscripten".startswith(arg)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        sides = [node.left, node.comparators[0]]
        for known, value in (("sys.platform", "emscripten"), ("os.name", "posix")):
            if any(dotted(x) == known for x in sides):
                left, right = (value if dotted(x) == known else const_str(x) for x in sides)
                break
        else:
            left, right = (web_truth(x) for x in sides)
        if left is not None and right is not None:
            if isinstance(node.ops[0], (ast.Is, ast.Eq)):
                return left == right
            if isinstance(node.ops[0], (ast.IsNot, ast.NotEq)):
                return left != right
    return None


## 这两项只关心 import、挂回调和 def；大工程有几十万行 $ 调用，不含这些字样的片段不解析
PY_RELEVANT = re.compile(r"\bimport|\bconfig\.|\bdef\s")


def parse_snippet(code):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # 被查工程里的 "\s" 之类告警与本检查无关
            return ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def rpy_python_units(lines):
    """.rpy 里的 python 块、$ 语句、define config.* → (ast 模块（行号是原文件行号）, 这段在网页版上是否走不到)。
    Ren'Py 扩展语法解析不了的片段跳过。"""
    i, branches = 0, {}
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        start = i
        i += 1
        if not s or s.startswith("#"):
            continue
        depth = ind(line)
        previous = branches.get(depth)
        branches = {d: state for d, state in branches.items() if d < depth}
        branch = re.match(r"(if|elif)\s+(.+):\s*(?:#.*)?$", s)
        otherwise = re.match(r"else\s*:\s*(?:#.*)?$", s)
        if branch or otherwise:
            taken = bool(previous and previous[1] and (otherwise or branch.group(1) == "elif"))
            if otherwise:
                truth = True
            else:
                tree = parse_snippet(branch.group(2))
                truth = web_truth(tree.body[0].value) if tree and isinstance(tree.body[0], ast.Expr) else None
            branches[depth] = (taken or truth is False, taken or truth is True)   # (走不到, 前面已有必走的分支)
            continue
        offset = start
        if PY_BLOCK.match(line):
            quote = None   # 三引号字符串里顶格的行不算块结束
            while i < len(lines):
                child = lines[i]
                comment = child.lstrip().startswith("#")
                if not quote and child.strip() and not comment and ind(child) <= depth:
                    break
                if quote or not comment:
                    for q in TRIPLE_QUOTE.findall(child):
                        quote = None if quote == q else quote or q
                i += 1
            body = lines[start + 1:i]
            first = next((x for x in body if x.strip() and not x.lstrip().startswith("#")), "")
            pad = first[:ind(first)]   # 只去掉块缩进；字符串里缩进更浅的行原样保留
            code = "\n".join("" if x.lstrip().startswith("#") else x[len(pad):] if x.startswith(pad) else x for x in body)
            tree, offset = parse_snippet(code) if PY_RELEVANT.search(code) else None, start + 1
        else:
            if s.startswith("$"):
                code = s[1:].lstrip()
            elif re.match(r"define\s+(?:[+-]?\d+\s+)?config\.", s):
                code = re.sub(r"^define\s+(?:[+-]?\d+\s+)?", "", s)
            else:
                continue
            if not PY_RELEVANT.search(code):
                continue
            tree = parse_snippet(code)
            # 跨行的列表 / 调用：把续行接上直到能解析
            while tree is None and i < len(lines) and i - start < 60 and (ind(lines[i]) > depth or lines[i].lstrip()[:1] in "])}"):
                code += "\n" + lines[i]
                i += 1
                tree = parse_snippet(code)
        if tree is not None:
            yield ast.increment_lineno(tree, offset), any(state[0] for state in branches.values())


def python_units(ctx):
    """会进发行包的脚本里、网页版走得到的 python 代码 → [(文件, ast 模块)]，两项检查共用。"""
    if ctx.units is None:
        ctx.units = list(iter_python_units(ctx))
    return ctx.units


def iter_python_units(ctx):
    for rel in ctx.P.game((".rpy", ".rpym", ".py")):
        # 只排除 .rpy、照样发 .rpyc 的工程很常见：看编译产物进不进包
        shipped = rel if rel.endswith(".py") else rel + "c"
        if ctx.dev_only(rel) or build_excluded(ctx.rules, shipped)[0]:
            continue
        if rel.endswith(".py"):
            tree = parse_snippet(ctx.P.text(rel))
            if tree is not None:
                yield rel, tree
        else:
            for tree, unreachable in rpy_python_units(ctx.P.lines(rel)):
                if not unreachable:
                    yield rel, tree


def catches_import_error(types):
    if types is None:
        return True   # 裸 except:
    names = types.elts if isinstance(types, ast.Tuple) else [types]
    return any(dotted(x).split(".")[-1] in ("ImportError", "ModuleNotFoundError", "Exception", "BaseException") for x in names)


def suppresses_import_error(item):
    call = item.context_expr
    return isinstance(call, ast.Call) and dotted(call.func).split(".")[-1] == "suppress" and \
        any(catches_import_error(a) for a in call.args)


def imported_modules(node):
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom):
        return [node.module] if node.module and not node.level else []
    if isinstance(node, ast.Call) and node.args and \
            dotted(node.func) in ("__import__", "importlib.import_module", "renpy.importlib.import_module"):
        return [const_str(node.args[0]) or ""]
    return []


def web_imports(node, out, guarded=False):
    """收集网页版走得到、又没保护的 import → out 里放 (行号, 模块名)。"""
    if not guarded:
        for name in imported_modules(node):
            if name.split(".")[0] in WEB_UNAVAILABLE:
                out.add((node.lineno, name.split(".")[0]))
    if isinstance(node, ast.If):
        truth = web_truth(node.test)
        walk_body(node.body if truth is not False else [], out, guarded)
        walk_body(node.orelse if truth is not True else [], out, guarded)
        return
    if isinstance(node, TRY_NODES):
        walk_body(node.body, out, guarded or any(catches_import_error(h.type) for h in node.handlers))
        for part in (node.handlers, node.orelse, node.finalbody):
            walk_body(part, out, guarded)
        return
    if isinstance(node, ast.With) and any(suppresses_import_error(x) for x in node.items):
        guarded = True
    if isinstance(node, FUNC_NODES):
        guarded = False   # def 外面的 try 接不住以后调用时抛的异常
    for _, value in ast.iter_fields(node):
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            walk_body(value, out, guarded)
        else:
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    web_imports(child, out, guarded)


def walk_body(statements, out, guarded):
    for node in statements:
        web_imports(node, out, guarded)
        if isinstance(node, ast.If):   # if renpy.emscripten: return 之后的语句网页版走不到
            truth = web_truth(node.test)
            taken = node.body if truth is True else node.orelse if truth is False else []
            if taken and isinstance(taken[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                break


def annotated(ctx, rel, line, mark):
    return mark in "\n".join(ctx.P.lines(rel)[max(0, line - 2):line])


def ck_web_imports(ctx, c):
    hits = set()
    for rel, tree in python_units(ctx):
        found = set()
        web_imports(tree, found)
        hits.update((rel, line, name) for line, name in found)
    for rel, line, name in sorted(hits):
        if annotated(ctx, rel, line, "port-check: web-import ok"):
            c.ok()
            continue
        c.warn(f"网页版用不了 {name}，这里的导入没有保护：走到这行网页版会报错（初始化阶段走到就直接起不来）", rel, line,
               fix="套 if not renpy.emscripten:，或 try: … except ImportError: 并给出替代；确认网页版走不到就加 ## port-check: web-import ok")
    c.ok()


def scope_walk(node):
    """遍历一个作用域，不进内层 def / class / lambda 的函数体。"""
    yield node
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, FUNC_NODES + (ast.ClassDef, ast.Lambda)):
            yield from scope_walk(child)


def store_defaults(ctx):
    """剧本层的 default 名字（screen 里的 default 是界面局部变量，不算）。"""
    names = set()
    for rel in ctx.P.game((".rpy", ".rpym")):
        top = ""
        for line in ctx.P.lines(rel):
            s = line.strip()
            if s and not s.startswith("#") and ind(line) == 0:
                top = s
            m = STORE_DEFAULT.match(line)
            if m and not top.startswith("screen "):
                names.add(m.group(1))
    return names


def callback_values(node):
    """config.xxx_callbacks = … / .append(…) 里挂上去的东西。"""
    values = []
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if any(CALLBACK_SETTING.match(dotted(t)) for t in targets) and node.value is not None:
            values = [node.value]
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
            node.func.attr in ("append", "extend", "insert") and CALLBACK_SETTING.match(dotted(node.func.value)):
        values = node.args[-1:]
    return [x for v in values for x in (v.elts if isinstance(v, (ast.List, ast.Tuple, ast.Set)) else [v])]


def callback_default_reads(units, defaults):
    """→ {(文件, 行, 名字)}：回调（及它直接调用的同文件函数）里按名字读 default 变量。"""
    functions, todo = {}, []
    for rel, tree in units:
        for node in ast.walk(tree):
            todo.extend((rel, v) for v in callback_values(node))
        for node in tree.body:
            if isinstance(node, FUNC_NODES):
                functions.setdefault(node.name, []).append((rel, node))
    seen, hits = set(), set()
    while todo:
        rel, node = todo.pop()
        while isinstance(node, ast.Call):   # renpy.curry(f)(x)、functools.partial(f, x)
            inner = node.func
            node = node.args[0] if dotted(inner).split(".")[-1] in ("partial", "curry", "Curry") and node.args else inner
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = re.sub(r"^(?:renpy\.)?store\.", "", dotted(node))
            todo.extend(functions.get(name, ()))
            continue
        if not isinstance(node, FUNC_NODES + (ast.Lambda,)) or node in seen:
            continue
        seen.add(node)
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        nodes = [n for stmt in body if not isinstance(stmt, FUNC_NODES + (ast.ClassDef,)) for n in scope_walk(stmt)]
        local = {a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)}
        local.update(n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
        local.difference_update(x for n in nodes if isinstance(n, ast.Global) for x in n.names)
        for n in nodes:
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id not in local:
                choices = functions.get(n.func.id, ())
                if len(choices) == 1 and choices[0][0] == rel:
                    todo.extend(choices)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local:
                name = n.id
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and dotted(n.value) in ("store", "renpy.store"):
                name = n.attr
            else:
                continue
            if name in defaults:
                hits.add((rel, n.lineno, name))
    return hits


def ck_callback_default(ctx, c):
    defaults = store_defaults(ctx)
    for rel, line, name in sorted(callback_default_reads(python_units(ctx), defaults)):
        if annotated(ctx, rel, line, "port-check: callback ok"):
            c.ok()
            continue
        c.warn(f"回调里直接读 default 变量 {name}：初始化出错时它还没赋值，报错界面上回调会再抛 NameError，盖住真正的错误", rel, line,
               fix=f'改用 getattr(store, "{name}", 默认值)（命名 store 里先 import store）')
    c.ok()


# ================================================================================================ lint / 冒烟
NOOP_EDITOR = '''import renpy


class Editor(renpy.editor.Editor):
    def begin(self, new_window=False, **kwargs):
        pass

    def end(self, **kwargs):
        pass

    def open(self, filename, line=None, **kwargs):
        pass
'''

SMOKE_STUB = r'''## port-check: dev-only
## selfcheck.py 的冒烟桩：只写进系统临时目录里的工程副本，跑完连副本一起删。只在 SELFCHECK_SMOKE=1 时生效。
python early:
    import os as _selfcheck_os
    _selfcheck_on = _selfcheck_os.environ.get("SELFCHECK_SMOKE") == "1"
    if _selfcheck_on:
        _selfcheck_sd = _selfcheck_os.environ["SELFCHECK_SAVEDIR"]
        if not _selfcheck_os.path.isdir(_selfcheck_sd):
            _selfcheck_os.makedirs(_selfcheck_sd)
        renpy.config.savedir = _selfcheck_sd

        def _selfcheck_saveinit(_orig=renpy.savelocation.init, _want=_selfcheck_os.path.normcase(_selfcheck_os.path.abspath(_selfcheck_sd))):
            _orig()
            try:
                _loc = renpy.loadsave.location
                _loc.locations = [l for l in _loc.locations if _selfcheck_os.path.normcase(_selfcheck_os.path.abspath(l.directory)) == _want]
            except Exception:
                pass
        renpy.savelocation.init = _selfcheck_saveinit

init 999 python:
    if _selfcheck_on:
        import time as _selfcheck_time
        import json as _selfcheck_json

        class _SelfcheckSmoke(object):
            def __init__(self):
                self.t0 = _selfcheck_time.time()
                self.stable = None
                self.error = None
                self.finished = False
                self.timeout = float(_selfcheck_os.environ.get("SELFCHECK_TITLE_TIMEOUT", "150"))
                self.out = _selfcheck_os.environ.get("SELFCHECK_OUT")
                self.titles = [x for x in _selfcheck_os.environ.get("SELFCHECK_TITLE_SCREENS", "").split(",") if x]

            def write(self, ok, msg):
                print(("SELFCHECK-SMOKE OK " if ok else "SMOKE-FAIL selfcheck: ") + msg)
                if self.out:
                    with open(self.out, "w", encoding="utf-8") as f:
                        _selfcheck_json.dump({"ok": ok, "message": msg, "seconds": round(_selfcheck_time.time() - self.t0, 1)}, f, ensure_ascii=False)

            def in_main_menu(self):
                try:
                    if renpy.context()._main_menu:
                        return True
                except Exception:
                    pass
                return bool(getattr(renpy.store, "main_menu", False))

            def state(self):
                try:
                    nf = len(renpy.display.focus.focus_list)
                except Exception:
                    nf = -1
                try:
                    shown = ",".join(sorted(renpy.exports.get_showing_tags("screens")))
                except Exception:
                    shown = "?"
                try:
                    where = "%s:%s" % renpy.exports.get_filename_line()
                except Exception:
                    where = "?"
                return "main_menu=%s 可点控件=%d 界面=[%s] 位置=%s" % (self.in_main_menu(), nf, shown, where)

            def at_title(self):
                if any(renpy.get_screen(s) for s in self.titles):
                    return True
                if not (self.in_main_menu() or renpy.get_screen("main_menu")):
                    return False
                try:
                    return len(renpy.display.focus.focus_list) > 0
                except Exception:
                    return True

            def tick(self):
                if self.finished:
                    return
                now = _selfcheck_time.time()
                if self.error:
                    self.finished = True
                    self.write(False, "抛异常：" + self.error)
                    renpy.quit(status=1)
                if self.at_title():
                    if self.stable is None:
                        self.stable = now
                    elif now - self.stable >= 1.5:
                        self.finished = True
                        self.write(True, "进入标题界面（%.1f 秒）" % (now - self.t0))
                        renpy.quit(status=0)
                    return
                self.stable = None
                if now - self.t0 > self.timeout:
                    self.finished = True
                    self.write(False, "%d 秒内没有进入标题界面（main_menu 上下文且有可点的控件；最后状态 %s）" % (self.timeout, self.state()))
                    renpy.quit(status=1)

            def on_exception(self, te):
                try:
                    self.error = ("%s" % (te,))[:300]
                except Exception:
                    self.error = "?"
                return False

        _selfcheck_smoke = _SelfcheckSmoke()
        config.periodic_callbacks.append(_selfcheck_smoke.tick)
        config.exception_handler = _selfcheck_smoke.on_exception
'''


def sdk_python(sdk):
    if os.name == "nt":
        cands = ["lib/py3-windows-x86_64/python.exe"]
    elif sys.platform == "darwin":
        cands = ["lib/py3-mac-universal/python", "lib/py3-mac-x86_64/python", "lib/py3-mac-arm64/python"]
    else:
        cands = ["lib/py3-linux-x86_64/python", "lib/py3-linux-aarch64/python"]
    for c in cands:
        p = os.path.join(sdk, *c.split("/"))
        if os.path.isfile(p):
            return [p, os.path.join(sdk, "renpy.py")]
    sh = os.path.join(sdk, "renpy.sh")
    if os.name != "nt" and os.path.isfile(sh):
        return ["sh", sh]
    return None


def make_copy(P, dest, media):
    """工程的 game/ 拷进 dest/game：脚本和数据复制；图片 / 音频 / 视频 / .rpa 先试硬链接（Ren'Py 不写这些文件），
    不行时 media='placeholder' 放空文件（lint 只看文件在不在），media='copy' 真复制（冒烟要真素材）。→ 统计。"""
    st = {"copied": 0, "linked": 0, "placeholder": 0, "bytes_copied": 0}
    for rel, size in P.tree.files.items():
        if not rel.startswith("game/") or in_game_skip(rel):
            continue
        src = P.tree.abspath(rel)
        dst = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if rel.lower().endswith(MEDIA_EXT):
            try:
                os.link(src, dst)
                st["linked"] += 1
                continue
            except OSError:
                if media == "placeholder":
                    open(dst, "wb").close()
                    st["placeholder"] += 1
                    continue
        shutil.copyfile(src, dst)
        st["copied"] += 1
        st["bytes_copied"] += size
    return st


def rmtree_retry(path):
    for _ in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        time.sleep(1)
    return not os.path.exists(path)


def run_lint(P, c, sdk, tmp_parent, timeout, outdir):
    cmd0 = sdk_python(sdk)
    if not cmd0:
        c.skip(f"在 {sdk} 里找不到本系统能用的 Ren'Py Python（lib/py3-*/python）")
        return
    work = tempfile.mkdtemp(prefix="selfcheck-lint-", dir=tmp_parent)
    try:
        copy = os.path.join(work, "proj")
        st = make_copy(P, copy, "placeholder")
        with open(os.path.join(work, "noop.edit.py"), "w", encoding="utf-8") as f:
            f.write(NOOP_EDITOR)
        lint_txt = os.path.join(work, "lint.txt")
        env = dict(os.environ, SDL_AUDIODRIVER="dummy", RENPY_EDIT_PY=os.path.join(work, "noop.edit.py"))
        cmd = cmd0 + [copy, "lint", lint_txt, "--error-code", "--savedir", os.path.join(work, "saves")]
        t0 = time.time()
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                               timeout=timeout, creationflags=0x08000000 if os.name == "nt" else 0)
            rc, out = r.returncode, r.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            rc, out = 124, ""
        secs = time.time() - t0
        text = ""
        if os.path.isfile(lint_txt):
            with open(lint_txt, encoding="utf-8", errors="replace") as f:
                text = f.read()
            shutil.copyfile(lint_txt, os.path.join(outdir, "lint.txt"))
        c.note = f"Ren'Py lint，返回码 {rc}，{secs:.0f} 秒；副本：复制 {st['copied']} 个、硬链接 {st['linked']} 个、空占位 {st['placeholder']} 个" + \
                 ("（素材是空占位：lint 只查在不在，不读内容）" if st["placeholder"] else "") + "；全文见 lint.txt"
        items = [m for m in re.finditer(r"^(game/[^:\n]+):(\d+) (.+)$", text, re.M)]
        if rc == 124:
            c.fail(f"lint 超时（{timeout} 秒）", fix="加大 --timeout，或单独跑 lint 看卡在哪")
        elif rc not in (0, 1) or (not text and rc != 0):
            c.fail(f"lint 没跑完（返回码 {rc}）：{out.strip()[-400:]}", fix="单独跑 lint 看报错")
        elif rc == 1:
            for m in items[:200]:
                c.fail(m.group(3).strip()[:200], m.group(1), int(m.group(2)), fix="按 lint 的说明改")
            if not items:   # 没带文件:行号的条目（样式引用了不存在的图等）：取报告头到 Statistics 之间的段落
                body = text.split("Statistics:")[0].split("\n", 1)[-1]
                paras, seen_p = [], set()
                for p in re.split(r"\n\s*\n", body):
                    p = " ".join(p.split())
                    if p and p not in seen_p and not p.startswith("It is advised"):
                        seen_p.add(p)
                        paras.append(p)
                for p in paras[:50]:
                    c.fail(p[:200], fix="按 lint 的说明改")
                if not paras:
                    c.fail("lint 报告有错误（见 lint.txt）", fix="按 lint.txt 改")
        else:
            c.ok()
            for m in items[:50]:
                c.warn(m.group(3).strip()[:200], m.group(1), int(m.group(2)), fix="看 lint.txt 的上下文")
    finally:
        if not rmtree_retry(work):
            c.warn(f"临时副本没删干净：{work}", fix="手工删掉这个临时目录")


def run_smoke(P, c, sdk, tmp_parent, timeout, outdir, title_screens):
    work = tempfile.mkdtemp(prefix="selfcheck-smoke-", dir=tmp_parent)
    try:
        copy = os.path.join(work, "proj")
        st = make_copy(P, copy, "copy")
        with open(os.path.join(copy, "game", "zz_selfcheck_smoke.rpy"), "w", encoding="utf-8") as f:
            f.write(SMOKE_STUB)
        with open(os.path.join(work, "noop.edit.py"), "w", encoding="utf-8") as f:
            f.write(NOOP_EDITOR)
        res_json = os.path.join(work, "smoke_result.json")
        kv = {"SELFCHECK_SMOKE": "1", "SELFCHECK_SAVEDIR": os.path.join(work, "saves"), "SELFCHECK_OUT": res_json,
              "SELFCHECK_TITLE_TIMEOUT": str(max(30, min(150, timeout - 30))), "SELFCHECK_TITLE_SCREENS": ",".join(title_screens),
              "RENPY_EDIT_PY": os.path.join(work, "noop.edit.py"), "SDL_AUDIODRIVER": "dummy"}
        gl_run = os.path.join(SCRIPTS, "common", "gl_run.py")
        t0 = time.time()
        parked = None
        if os.name == "nt":
            if not os.path.isfile(gl_run):
                c.skip(f"Windows 上冒烟要用 skill 的 scripts/common/gl_run.py（离屏窗口、不抢焦点），没找到 {gl_run}")
                return
            env = dict(os.environ, RENPY_SDK=sdk)
            cmd = [sys.executable, gl_run, copy, "PROBE_TIMEOUT=%d" % timeout] + ["%s=%s" % kv_ for kv_ in kv.items()]
            try:
                r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=timeout + 120)
                out = r.stdout.decode("utf-8", "replace")
                m = re.search(r"GL_RUN_RESULT (\d+)", out)
                rc = int(m.group(1)) if m else (r.returncode or 3)
                pm = re.search(r"\bparked (\d+)", out)
                parked = int(pm.group(1)) if pm else None
            except subprocess.TimeoutExpired:
                rc, out = 124, ""
            how = "离屏 GL（scripts/common/gl_run.py）"
        else:
            cmd0 = sdk_python(sdk)
            if not cmd0:
                c.skip(f"在 {sdk} 里找不到本系统能用的 Ren'Py Python")
                return
            env = dict(os.environ, **kv)
            env.update({"SDL_VIDEODRIVER": "dummy", "RENPY_RENDERER": "sw"})
            watch = [os.path.join(copy, n) for n in ("traceback.txt", "errors.txt")]
            logf = os.path.join(work, "smoke_stdout.txt")
            with open(logf, "wb") as lf:
                p = subprocess.Popen(cmd0 + [copy, "run"], stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, env=env)
                timed_out, tb_at = False, None
                while p.poll() is None:
                    now = time.time()
                    if now - t0 > timeout:
                        timed_out = True
                    if tb_at is None and any(os.path.exists(w) for w in watch):
                        tb_at = now          # 出错后 Ren'Py 停在错误界面等人点：再等 5 秒就收掉
                    if timed_out or (tb_at is not None and now - tb_at > 5):
                        p.kill()
                        p.wait()
                        break
                    time.sleep(0.2)
            with open(logf, "rb") as lf:
                out = lf.read().decode("utf-8", "replace")
            if any(os.path.exists(w) for w in watch):
                rc = 2
            elif timed_out:
                rc = 124
            elif re.search(r"SMOKE[-_]FAIL", out):
                rc = 1
            elif p.returncode != 0:
                rc = 3
            else:
                rc = 0
            how = "无窗口软件渲染（SDL_VIDEODRIVER=dummy，RENPY_RENDERER=sw；只测流程，不测 GL 效果）"
        secs = time.time() - t0
        res = None
        if os.path.isfile(res_json):
            with open(res_json, encoding="utf-8") as f:
                res = json.load(f)
        for n in ("traceback.txt", "errors.txt", "log.txt"):
            p = os.path.join(copy, n)
            if os.path.isfile(p):
                shutil.copyfile(p, os.path.join(outdir, "smoke_" + n))
        with open(os.path.join(outdir, "smoke_output.txt"), "w", encoding="utf-8") as f:
            f.write(out)
        c.note = f"{how}，返回码 {rc}，{secs:.0f} 秒" + (f"，窗口挪到屏幕外 {parked} 次" if parked is not None else "") + \
                 f"；副本复制 {st['bytes_copied'] / 1048576:.0f} MiB、硬链接 {st['linked']} 个"
        c.rc = rc
        meaning = {124: "超时", 2: "运行中生成了 traceback.txt / errors.txt（见 smoke_traceback.txt）", 1: "冒烟断言失败",
                   3: "进程非 0 退出（崩溃）"}
        if rc == 0 and res and res.get("ok"):
            c.ok()
            c.note += "；" + res.get("message", "")
        else:
            msg = (res or {}).get("message") or meaning.get(rc, f"返回码 {rc}")
            if rc == 0:
                msg = "进程正常退出，但没有写出冒烟结果（可能根本没进到 init 999）"
                rc = c.rc = 1
            c.fail(f"冒烟失败（返回码 {rc}）：{msg}", fix="看 smoke_output.txt / smoke_traceback.txt；标题不在 main_menu 上下文的用 --title-screen 指定")
    finally:
        if not rmtree_retry(work):
            c.warn(f"临时副本没删干净：{work}", fix="手工删掉这个临时目录")


# ================================================================================================ TyranoScript
TY_DEFAULT_ID = "tyranoproject"
TY_DATA_DIRS = ("bgimage", "fgimage", "image", "bgm", "sound", "video", "scenario", "others", "system")
TY_CODE_EXT = (".ks", ".js", ".html", ".htm", ".css", ".tjs", ".json")
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+", re.I)
REQ_RE = re.compile(r"\bfetch\s*\(|XMLHttpRequest|\$\.(?:ajax|get|post|getJSON|getScript)\s*\(|new\s+WebSocket|sendBeacon|EventSource|"
                    r"\bimport\s*\(\s*['\"]https?:", re.I)
NODE_RE = re.compile(r"require\s*\(\s*['\"](fs|child_process|electron|os|net|http|https|path|original-fs)['\"]\s*\)")
DANGER_RE = re.compile(r"serviceWorker\s*\.\s*register|localStorage\s*\.\s*clear\s*\(|indexedDB\s*\.\s*deleteDatabase|caches\s*\.\s*delete")
EVAL_RE = re.compile(r"\beval\s*\(|new\s+Function\s*\(|document\.write\s*\(|document\.cookie")
EXT_TAG_RE = re.compile(r"<(script|link|iframe|img|audio|video|source)\b[^>]*\b(src|href)\s*=\s*['\"]?(https?:)?//", re.I)
TY_ATTR_RE = re.compile(r"\b(storage|graphic|enterimg|leaveimg|clickimg|img|src|bgimage|fgimage)\s*=\s*\"?([^\"\s\]]+)\"?", re.I)


def ty_config(P):
    cfg = {}
    for line in P.lines("data/system/Config.tjs"):
        s = line.strip()
        if s.startswith(";") and "=" in s:
            k, v = s[1:].split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def check_tyrano(P, R, args):
    t = P.tree
    c = R.add("t-layout", "目录结构", "TyranoScript 工程的标准布局", "补齐缺的文件（从 TyranoScript 发行包里拿同版本的）")
    for need, what in (("index.html", "入口页"), ("data/system/Config.tjs", "设置文件"), ("data/scenario/first.ks", "第一个剧本")):
        if need in t.files:
            c.ok()
        else:
            c.fail(f"缺 {need}（{what}）", need)
    eng = next((r for r in ("tyrano/plugins/kag/kag.js", "tyrano/tyrano.js") if r in t.files), None)
    if eng:
        c.ok()
        m = re.search(r"\bversion\s*:\s*(\d+)", P.text("tyrano/plugins/kag/kag.js")[:20000]) if "tyrano/plugins/kag/kag.js" in t.files else None
        R.facts["engine"] = "TyranoScript" + (f"（kag version {m.group(1)}）" if m else "")
    else:
        c.fail("缺引擎目录 tyrano/（plugins/kag/kag.js）", "tyrano/")
    ks = [r for r in t.files if r.startswith("data/scenario/") and r.endswith(".ks")]
    c.note = f"剧本 {len(ks)} 个"
    c.finish()

    cfg = ty_config(P) if "data/system/Config.tjs" in t.files else {}
    R.facts["title"] = cfg.get("System.title")
    c = R.add("t-project-id", "projectID 不是默认值", "Config.tjs；浏览器存档按 projectID 区分",
              "在 data/system/Config.tjs 里写 ;projectID=<作品专属的英文名>（全平台唯一，以后别改）")
    if "data/system/Config.tjs" not in t.files:
        c.skip("没有 Config.tjs")
    else:
        pid = cfg.get("projectID")
        ln = next((i + 1 for i, l in enumerate(P.lines("data/system/Config.tjs")) if l.strip().startswith(";projectID")), None)
        if not pid:
            c.fail(f"没写 projectID：引擎默认 {TY_DEFAULT_ID}，网页存档会和所有没改名的作品混在一起", "data/system/Config.tjs", ln)
        elif pid == TY_DEFAULT_ID:
            c.fail(f"projectID 还是默认的 {TY_DEFAULT_ID}：网页存档会和所有没改名的作品混在一起", "data/system/Config.tjs", ln)
        else:
            c.ok()
            c.note = "projectID = " + pid
    c.finish()

    c = R.add("t-save-mode", "存档方式是浏览器存储", "Config.tjs 的 configSave", "改成 ;configSave=webstorage")
    if "data/system/Config.tjs" not in t.files:
        c.skip("没有 Config.tjs")
    else:
        mode = cfg.get("configSave")
        ln = next((i + 1 for i, l in enumerate(P.lines("data/system/Config.tjs")) if l.strip().startswith(";configSave")), None)
        if mode in (None, ""):
            c.ok()
            c.note = "没写 configSave：引擎默认 webstorage"
        elif mode.startswith("webstorage"):
            c.ok()
            c.note = "configSave = " + mode
        elif mode == "file":
            c.fail("configSave=file：存档写本地文件（只有桌面版外壳能用），浏览器里存不了档", "data/system/Config.tjs", ln)
        else:
            c.warn(f"configSave={mode}：不认识的存档方式", "data/system/Config.tjs", ln)
    c.finish()

    c = R.add("t-size", "体积", "平台对投稿包的上限 + 网页加载体验", "删掉网页版用不到的文件，压缩过大的素材")
    total = sum(t.files.values())
    c.note = f"{len(t.files)} 个文件，共 {total / 1048576:.0f} MiB"
    nm = sum(n for r, n in t.files.items() if r.startswith("node_modules/"))
    if nm:
        c.warn(f"node_modules/ {nm / 1048576:.0f} MiB：桌面版外壳的依赖，网页版用不到", "node_modules/", fix="交付网页版时删掉")
    if total > LIMITS["max_total"]:
        c.fail(f"总大小 {total / 1024 ** 3:.1f} GiB 超过 12 GiB")
    elif total - nm > 1024 ** 3:
        c.warn(f"去掉 node_modules 后仍有 {(total - nm) / 1024 ** 3:.1f} GiB：网页玩家要下载的东西很多", fix="检查有没有没用到的素材、过大的视频")
    for r, n in sorted(t.files.items(), key=lambda kv: -kv[1]):
        if n <= 100 * 1048576:
            break
        (c.fail if n > LIMITS["max_file"] else c.warn)(f"单个文件 {n / 1048576:.0f} MiB", r, fix="压缩或拆分（视频可降码率）")
    c.ok()
    c.finish()

    code = [r for r in t.files if r.lower().endswith(TY_CODE_EXT) and (r.startswith("data/") or "/" not in r)]
    c = R.add("t-external", "外部网址 / 外部请求", "静态扫描 data/ 和根目录的 .ks / .js / .html / .css（引擎目录 tyrano/ 不扫）",
              "网页版不要依赖外部服务器：外部脚本 / 字体 / 图片放进工程用相对路径；统计、广告、联网功能先和平台确认")
    for rel in sorted(code):
        lines = P.lines(rel)
        for i, line in enumerate(lines):
            s = line.strip()
            if not s or s.startswith(("//", ";")):
                continue
            if EXT_TAG_RE.search(line):
                c.fail(f"页面从外部地址加载资源：{s[:120]}", rel, i + 1, fix="把这个文件下载进工程，改成相对路径")
            elif REQ_RE.search(line):
                if URL_RE.search(line):
                    c.fail(f"向外部地址发请求：{s[:120]}", rel, i + 1, fix="删掉，或先和平台确认")
                else:
                    c.warn(f"发请求的代码（目标不是写死的网址，平台会人工审查）：{s[:120]}", rel, i + 1, fix="确认只读工程内的文件")
            else:
                for u in URL_RE.findall(line)[:2]:
                    c.warn(f"外部网址：{u}", rel, i + 1, fix="网页版玩家点开会离开游戏页；不需要就删掉")
        c.ok()
    c.finish()

    c = R.add("t-entries", "可疑脚本入口", "桌面版外壳残留、Node API、可执行文件、会影响同站其它作品的 API",
              "网页版只需要 index.html + data/ + tyrano/：其余删掉")
    if "main.js" in t.files or "package.json" in t.files:
        c.warn("main.js / package.json：桌面版外壳（Electron / NW.js）的入口，网页版用不到", "package.json" if "package.json" in t.files else "main.js")
    for r in sorted(x for x in t.files if "/" not in x and x.lower().endswith((".html", ".htm")) and x.lower() not in ("index.html",))[:10]:
        c.warn("根目录还有别的 HTML 入口页", r, fix="确认用途，用不到就删掉")
    for r in sorted(x for x in t.files if x.lower().endswith(EXEC_EXT + (".py",)) and not x.startswith("node_modules/"))[:15]:
        c.warn("可执行文件 / 脚本：网页版用不到", r, fix="删掉")
    loaded = [r for r in code if r.startswith("data/") or r.lower() == "index.html"]   # 网页里真正会加载的
    for rel in sorted(loaded):
        for i, line in enumerate(P.lines(rel)):
            s = line.strip()
            if not s or s.startswith(("//", ";")):
                continue
            m = NODE_RE.search(line)
            if m:
                c.fail(f"调用 Node 的 {m.group(1)} 模块（浏览器里没有，桌面外壳里能读写本机文件）：{s[:100]}", rel, i + 1,
                       fix="网页版删掉这段，或包在「只有桌面外壳才执行」的判断里")
            if DANGER_RE.search(line):
                c.fail(f"会影响同一网站其它内容的 API（注册 Service Worker / 清空 localStorage / 删数据库）：{s[:100]}", rel, i + 1,
                       fix="删掉；只清自己 projectID 下的键")
            elif EVAL_RE.search(line):
                c.warn(f"动态执行代码 / 写 cookie（平台会人工审查）：{s[:100]}", rel, i + 1, fix="确认用途")
    c.ok()
    c.finish()

    c = R.add("t-assets", "素材引用与文件名大小写", "扫描 .ks 里 storage= / graphic= 等属性，对照 data/ 下的文件",
              "脚本里写的文件名和实际文件名大小写一致（网页服务器区分大小写，Windows 上不区分所以本机看不出来）")
    data_files = {r for r in t.files if r.startswith("data/")}
    lower = {}
    for r in data_files:
        lower.setdefault(r.lower(), r)
    n_ref = n_case = 0
    missing = {}
    for rel in sorted(r for r in t.files if r.startswith("data/") and r.endswith(".ks")):
        for i, line in enumerate(P.lines(rel)):
            if line.lstrip().startswith(";"):
                continue
            for v in (x for m in TY_ATTR_RE.finditer(line) for x in m.group(2).split(",")):   # 自定义标签常写成 "a.jpg,b.jpg"
                v = v.strip().strip("'\"")
                if not v or any(x in v for x in "&%[]{}()$") or v.lower() in ("none", "null", "true", "false") or "://" in v:
                    continue
                if not re.search(r"\.[A-Za-z0-9]{2,5}$", v):
                    continue
                n_ref += 1
                cands = [posixpath.normpath(posixpath.join("data", d, v)) for d in TY_DATA_DIRS] + [posixpath.normpath(v.lstrip("./"))]
                if any(x in data_files or x in t.files for x in cands):
                    c.ok()
                    continue
                case = next((lower[x.lower()] for x in cands if x.lower() in lower), None)
                if case:
                    n_case += 1
                    c.fail(f"写的是 {v}，实际文件是 {case}（只差大小写：网页服务器上找不到）", rel, i + 1)
                else:
                    missing.setdefault(v, (rel, i + 1))
    for v, (rel, ln) in list(missing.items())[:30]:
        c.warn(f"在 data/ 下找不到 {v}", rel, ln, fix="补上文件或改正路径（用了变量 / 宏拼接的路径查不了，可忽略）")
    if len(missing) > 30:
        c.warn(f"…另有 {len(missing) - 30} 个找不到的引用")
    c.note = f"素材引用 {n_ref} 处，只差大小写 {n_case} 处，找不到 {len(missing)} 个"
    c.finish()

    c = R.add("hygiene", "包卫生", "平台收包时的拒收 / 人工确认条件", "按每条说明处理")
    ck_hygiene(P, c, "tyrano")
    c.finish()
    R.not_covered = [
        "引擎目录 tyrano/ 没扫（按原样的引擎文件处理；改过引擎的请自己说明改了什么）",
        "剧本逻辑（跳转、宏、变量拼出来的素材路径）没有执行，只做了文本扫描",
        "没在浏览器里实际打开（第一次点击后才有声音、存读档、刷新后存档还在，都要自己点一遍）",
    ]
    R.manual = MANUAL_TYRANO


# ================================================================================================ 人工清单（取自 references/acceptance.md）
MANUAL_RENPY = [
    ("A 启动与标题", ["走真实启动流程（logo / 注意事项 → 标题），标题 BGM 在放",
                     "标题上每个按钮都用真实输入点一次：都有反应，打开的界面都能回到标题",
                     "「开始」能进正文；「继续 / 读档」在没有存档和有存档两种情况下都正常",
                     "打出来的包（桌面 / 网页）真的启动一次"]),
    ("B 每一个界面（标题进入、游戏中进入各一次）", ["每个控件点一遍、页签全部切一遍：有反应、不报错",
                                       "用界面自己的返回控件能退出；触屏（不用右键 / Esc / 键盘）也能退出",
                                       "悬停 / 选中 / 禁用三种状态的图都对；原版有的悬停 / 点击音效、系统语音、弹出动画都在",
                                       "文字在框里居中、不出框（最长的存档摘录、曲名、三行台词也一样）",
                                       "各语言各看一遍：没有漏翻的字符串、没有缺字方框"]),
    ("C 正文", ["从头推进一段：对话框、名牌、打字机效果、等待光标、已读颜色正常",
               "存档 → 读档往返：画面、BGM、对话框与存档时一致（覆盖立绘、CG、持续效果）",
               "快速存读、自动存档、选项前存档、回滚、履历跳回",
               "快进（已读 / 全部）、自动模式、隐藏对话框；快进时演出被正确跳过",
               "每个选项真实点击都能走下去；全剧本爬行无异常"]),
    ("D 鉴赏与声音", ["全解锁后每个 CG 点到最后一张差分；回想进出各一次；音乐逐首试听",
                     "离开音乐鉴赏 / 回想结束后 BGM 是该放的那首（不叠放、不静音）",
                     "语音、BGM、音效、系统音的音量滑条各自有效",
                     "测完把解锁状态、偏好、存档还原"]),
    ("E 原版功能对照", ["按原版的功能清单逐项标「已还原 / 暂缺 / 不做（原因）」：设置页每一项、快捷键、右键 / 滚轮、"
                       "打字机和自动速度、系统语音、界面动画、章节名 / 曲名提示、片头片尾、鉴赏的解锁规则和差分顺序"]),
    ("F 网页版", ["能进标题；game.zip 大小正常；走一段剧情，图片不是每张都先糊后清",
                 "手机尺寸 + 触屏把 B 走一遍；8.6 的网页版要 WebGL 2.0（iOS 15+）"]),
]
MANUAL_TYRANO = [
    ("启动与标题", ["用 http 服务器（不是双击 index.html）打开：能进标题，第一次点击后有 BGM",
                  "标题上每个按钮都点一次：都有反应，打开的界面都能回到标题"]),
    ("界面", ["存档 / 读档 / 设置 / 履历 / 鉴赏每个控件点一遍，都能退出；手机尺寸 + 触屏也能退出",
             "文字不出框；没有缺字方框"]),
    ("正文与存档", ["从头推进一段；存档 → 读档往返画面和 BGM 一致",
                  "刷新页面 / 关掉浏览器再开：存档还在；换一个作品的页面不会看到这部的存档",
                  "快进、自动、回想、选项都真实点一遍"]),
    ("鉴赏与声音", ["CG / 回想 / 音乐鉴赏点到底；离开后 BGM 正确", "各类音量设置有效"]),
    ("原版功能对照", ["和原版（桌面版）逐项对照功能与表现"]),
]


# ================================================================================================ 主流程
def check_renpy(P, R, args):
    sdk = args.sdk
    sdk_ver = sdk_version(sdk) if sdk else None
    det = detect_version(P)
    R.facts["renpy_detect"] = det
    if sdk:
        R.facts["sdk"] = {"path": sdk, "version": fmt(sdk_ver) if sdk_ver else None}
    for line_rel in ("game/options.rpy",):
        if P.exists(line_rel):
            m = re.search(r"config\.name\s*=\s*_?\(?\s*['\"]([^'\"]*)['\"]", P.text(line_rel))
            if m:
                R.facts["name"] = m.group(1)
            m = re.search(r"config\.version\s*=\s*['\"]([^'\"]*)['\"]", P.text(line_rel))
            if m:
                R.facts["version"] = m.group(1)
    old, why = is_old_renpy(det)
    c = R.add("renpy-version", "Ren'Py 版本是 8.5 / 8.6", "版本识别：renpy/vc_version.py、log.txt、.rpyc 格式等",
              "用 Ren'Py 8.5 或 8.6 打开工程运行一次（会重编 .rpyc、写 log.txt）")
    if old:
        R.kind = "renpy-old"
        c.fail(f"这是旧版工程：{why}。先把工程升级到 Ren'Py 8.5（或 8.6），在新版本里运行一次确认无误后再跑本检查",
               fix="下载 Ren'Py 8.5 SDK，用它打开工程运行一次；旧版 API / 语法按 Ren'Py 的更新说明改")
        c.finish()
        R.not_covered = ["其余检查都没做：旧版工程先升级到 Ren'Py 8.5 / 8.6 再查"]
        R.manual = MANUAL_RENPY
        return
    ck_version(None, c, det, sdk_ver)
    c.finish()

    ctx = RenpyCtx(P, args)
    if not ctx.rpy and not ctx.rpyc:
        c = R.add("layout", "工程结构", "game/ 下要有脚本", "确认给的是工程目录（含 game/*.rpy）")
        c.fail("game/ 下没有任何 .rpy / .rpyc")
        c.finish()
    magic, msrc = None, ""
    if sdk:
        magic, msrc = sdk_magic(sdk), "SDK"
    if not magic:
        fam = det["family"] if det["family"] in MAGIC_BY_FAMILY else None
        v = parse_ver(det["version"])
        if v and v[:2] == (8, 6):
            fam = "8.6"
        magic, msrc = MAGIC_BY_FAMILY.get(fam or "8.4-8.5"), (f".rpyc 多数是 {fam}" if fam else "默认 8.5")

    steps = [
        ("sdk-features", "代码用到的功能与版本相符", "投稿处理的版本判定（8.6 专有 API）", "按版本删改，或换 SDK", lambda c: ck_features(ctx, c, det)),
        ("compiled", ".rpy 与 .rpyc 一致", "Ren'Py 按 md5(源码 + RPYC_MAGIC) 判断是否重编", "用 SDK 启动一次工程让它重编",
         lambda c: ck_compiled(ctx, c, magic, msrc)),
        ("save-directory", "存档目录名", "options.rpy 的 config.save_directory；网页版存档隔离", "设一个作品专属的 save_directory",
         lambda c: ck_save_directory(ctx, c)),
        ("button-padding", "按钮内边距", "references/renpy-pitfalls.md：button: 默认内边距让子元素偏 (+4,+4)", "button: 块里写 padding (0, 0)",
         lambda c: ck_button_padding(ctx, c)),
        ("bar-default", "进度条不是默认样式", "references/ui.md：滑条用原版贴图", "给 bar 原版贴图或写 Null() 热区",
         lambda c: ck_bar_default(ctx, c)),
        ("pickle-closure", "ATL function 能进存档", "SKILL.md 红线 3：闭包 / lambda 不能 pickle", "改成模块级函数或类实例",
         lambda c: ck_closure(ctx, c)),
        ("web-nearest", "网页视频采样", "references/packaging-web.md：nearest False 让网页视频全黑", "用 nearest None",
         lambda c: ck_nearest(ctx, c)),
        ("web-imports", "网页版不可用的模块", "references/packaging-web.md：网页版没有的 Python 模块",
         "套 if not renpy.emscripten 或 try / except ImportError", lambda c: ck_web_imports(ctx, c)),
        ("callback-default", "回调里读 default 变量", "references/renpy-pitfalls.md：网页版 import 失败时回调连带报错",
         "改用 getattr(store, 名字, 默认值)", lambda c: ck_callback_default(ctx, c)),
        ("guisupport", "SDK 模板开发文件 guisupport", "gui7 只在启动器里有，进发行包即崩", "删掉 guisupport.rpy / .rpyc",
         lambda c: ck_guisupport(ctx, c)),
        ("dev-files", "开发文件不进发行包", "按 SDK 的 build.classify 规则模拟", "build.classify(…, None) 排除 .rpy 和 .rpyc",
         lambda c: ck_dev_files(ctx, c)),
        ("keymap", "按键 / 手势事件名有效", "config.keymap 里没有的名字第一次输入就抛异常", "补 config.keymap 或改名",
         lambda c: ck_keymap(ctx, c, sdk, det)),
        ("shadow", "函数名没被变量覆盖", "init python 的 def 又被 default / define / $ 赋值", "改名",
         lambda c: ck_shadow(ctx, c)),
        ("history", "履历长度已设置", "用 _history_list 却没设 config.history_length", "define config.history_length = 250",
         lambda c: ck_history(ctx, c)),
        ("line-split", "逐字显示切线自动计算", "references/renpy-pitfalls.md：逐字显示时两行之间的错位",
         "接 scripts/renpy_text/text_split.rpy 的 auto_line_split_install", lambda c: ck_line_split(ctx, c)),
    ]
    for cid, title, src, fix, fn in steps:
        c = R.add(cid, title, src, fix)
        fn(c)
        c.finish()
    c1 = R.add("menu-replace", "菜单界面切换时的声音", "tag menu 界面从别的菜单切过来触发的是 replace 不是 show", "on show / hide 的声音也写到 on replace / replaced")
    c2 = R.add("touch-exit", "触屏能退出界面", "references/acceptance.md B：触屏下不能靠右键 / Esc", "加看得见的返回按钮")
    ck_screens(ctx, c1, c2)
    c1.finish()
    c2.finish()
    c = R.add("call-from", "call 带 from", "references/renpy-pitfalls.md：存档谱系", "call xxx from 固定名字")
    ck_call_from(ctx, c)
    c.finish()
    c = R.add("archives", ".rpa 归档", "投稿处理只认标准 RPA-3.0 / 2.0", "交未封包的工程")
    names = ck_archives(ctx, c)
    c.finish()
    c = R.add("assets", "写死的素材路径存在且会进包", "脚本里的 \"xxx/yyy.png\" 等路径 + build.classify", "补文件或改路径")
    ck_assets(ctx, c, names)
    c.finish()
    c = R.add("progressive", "网页按需下载规则", "references/packaging-web.md：语音不能被归成 music", "按 templates/progressive_download.txt 写规则")
    ck_progressive(ctx, c)
    c.finish()
    c = R.add("icons", "各平台图标", "references/acceptance.md F：不是 Ren'Py 默认图；web-icon ≥512 正方形", "用作品自己的图")
    ck_icons(ctx, c, sdk)
    c.finish()
    c = R.add("code-scan", "需要人工审查的代码", "投稿处理的静态扫描（执行 / 写文件 / 联网 / 存档路径 / 网页性能配置）", "用不到就删，留着的写明用途")
    ck_code_scan(ctx, c)
    c.finish()
    c = R.add("hygiene", "包卫生", "投稿处理的拒收 / 人工确认条件（链接、密钥、体积、可执行文件、残留）", "按每条说明处理")
    ck_hygiene(P, c, "renpy")
    c.finish()

    tmp_parent = args.tmp or None
    c = R.add("lint", "Ren'Py lint", "SDK 自带的 lint（在临时副本上跑）", "按 lint 的说明改")
    if not args.lint:
        c.skip("没加 --lint")
    elif not sdk:
        c.skip("没给 --sdk")
    else:
        run_lint(P, c, sdk, tmp_parent, args.timeout, args.out)
    c.finish()
    c = R.add("smoke", "冒烟：真实启动能进标题", "临时副本里注入冒烟桩；Windows 走离屏 GL（scripts/common/gl_run.py）",
              "看 smoke_output.txt / smoke_traceback.txt")
    if not args.smoke:
        c.skip("没加 --smoke")
    elif not sdk:
        c.skip("没给 --sdk")
    else:
        run_smoke(P, c, sdk, tmp_parent, args.timeout, args.out, args.title_screen or [])
    c.finish()
    R.not_covered = [
        "拼接出来的素材路径（\"bg_%s.png\" % x 这类）和图片里的字没有查",
        "画面、字体、对齐、动画、声音时序：只能运行起来看（冒烟只验证能进标题）",
        "每个按钮能不能点、能不能退出：用 scripts/renpy_accept/ 的验收爬行器（桌面 + 触屏，真实输入）",
        "更新投稿时的存档兼容（旧存档的语句名还在不在）：要拿上一版的 .rpyc 对比",
        "网页版视频编码（需要 ffprobe）、game.zip 实际大小（要真打一次网页包）",
    ]
    R.manual = MANUAL_RENPY


# ================================================================================================ 输出
def render_md(R, args, maxn):
    nfail = sum(1 for c in R.checks if c.status == "fail")
    nskip = sum(1 for c in R.checks if c.status == "skip")
    nwarn = sum(c.counts()[1] for c in R.checks)
    if R.kind == "renpy-old":
        verdict = "**先升级 Ren'Py**：这是旧版工程，没有往下查"
    elif nfail:
        verdict = f"**不通过**：{nfail} 项失败"
    else:
        verdict = "**通过**（静态检查）"
    kind = {"renpy": "Ren'Py 工程", "renpy-old": "旧版 Ren'Py 工程", "tyrano": "TyranoScript 工程"}[R.kind]
    title = os.path.basename(R.root.rstrip("/\\")) or R.root
    L = [f"# 自检报告：{title}", "",
         f"- 结论：{verdict}；没查 {nskip} 项；提示 {nwarn} 条",
         f"- 工程：`{R.root}`（{kind}）"]
    det = R.facts.get("renpy_detect")
    if det:
        L.append(f"- Ren'Py 版本：{det['version'] or '读不出'}" + (f"（{det['source']}）" if det["source"] else "") +
                 (f"；.rpyc 格式 {det['family']}" if det["family"] else ""))
    for k, zh in (("name", "作品名"), ("version", "工程版本"), ("engine", "引擎"), ("title", "标题")):
        if R.facts.get(k):
            L.append(f"- {zh}：{R.facts[k]}")
    if R.facts.get("sdk"):
        L.append(f"- SDK：`{R.facts['sdk']['path']}`（{R.facts['sdk']['version'] or '版本读不出'}）")
    L += [f"- 生成：{R.facts['time']}，selfcheck {TOOL_VERSION}，{R.facts['platform']}", "",
          "## 检查项", "", "| 结果 | 检查项 | 失败 | 提示 | 说明 |", "|---|---|---:|---:|---|"]
    for c in R.checks:
        nf, nw = c.counts()
        desc = c.reason if c.status == "skip" else (c.note or (f"检查 {c.ok_n} 处" if c.ok_n else ""))
        L.append(f"| {STATUS_ZH[c.status]} | `{c.id}` {c.title} | {nf or ''} | {nw or ''} | {(desc or '').replace('|', '/')} |")
    L += ["", "## 失败项与提示", ""]
    any_f = False
    for c in sorted(R.checks, key=lambda c: (c.status != "fail", c.id)):
        if not c.findings:
            continue
        any_f = True
        nf, nw = c.counts()
        L += [f"### `{c.id}` {c.title}：{STATUS_ZH[c.status]}（失败 {nf}，提示 {nw}）", "", f"来源：{c.source}", ""]
        shown = sorted(c.findings, key=lambda f: f["level"] != "fail")
        last_fix = None
        for f in shown[:maxn]:
            loc = f.get("file", "")
            if loc and f.get("line"):
                loc += f":{f['line']}"
            fix = f.get("fix")
            L.append(f"- [{LEVEL_ZH[f['level']]}] " + (f"`{loc}` " if loc else "") + f["message"] +
                     (f"  \n  怎么修：{fix}" if fix and fix != last_fix else ""))
            last_fix = fix
        if len(shown) > maxn:
            L.append(f"- …另有 {len(shown) - maxn} 条（见 selfcheck.json）")
        L.append("")
    if not any_f:
        L += ["无。", ""]
    L += ["## 这条命令没有检查的", ""] + [f"- {x}" for x in R.not_covered] + [""]
    L += ["## 这条命令没有检查、需要你自己对照原版玩一遍确认的事", "",
          "（取自 skill 的 references/acceptance.md。每项只有三种结果：通过（附截图 / 日志）、不通过、没验证（写原因）。）", ""]
    for sec, items in R.manual:
        L.append(f"**{sec}**")
        L += [f"- [ ] {x}" for x in items]
        L.append("")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="selfcheck.py", description="交付 / 投稿前自检（说明见文件头）")
    ap.add_argument("project")
    ap.add_argument("--sdk", default=os.environ.get("RENPY_SDK"))
    ap.add_argument("--lint", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--tmp")
    ap.add_argument("--timeout", type=int, default=2400)
    ap.add_argument("--max", type=int, default=20)
    ap.add_argument("--title-screen", action="append")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    path = os.path.abspath(args.project)
    if not os.path.isdir(path):
        print(f"selfcheck: 不是目录：{path}")
        return 2
    root, kind = find_root(path)
    if not root:
        print(f"selfcheck: {path} 既不是 Ren'Py 工程（含 game/），也不是 TyranoScript 工程（含 data/system/Config.tjs）")
        return 2
    if args.sdk:
        args.sdk = os.path.abspath(args.sdk)
        if not os.path.isfile(os.path.join(args.sdk, "renpy.py")):
            print(f"selfcheck: --sdk {args.sdk} 不是 Ren'Py SDK（没有 renpy.py）")
            return 2
    if (args.lint or args.smoke) and not args.sdk:
        print("selfcheck: --lint / --smoke 需要 --sdk <Ren'Py SDK 目录>（或环境变量 RENPY_SDK）")
        return 2
    name = os.path.basename(root.rstrip("/\\")) or "project"
    out = os.path.abspath(args.out) if args.out else os.path.abspath("selfcheck-" + name)
    rr = os.path.normcase(os.path.realpath(root)) + os.sep
    if (os.path.normcase(os.path.realpath(out)) + os.sep).startswith(rr):
        if args.out:
            print(f"selfcheck: 报告目录 {out} 在工程里面；本命令不往工程里写东西，换一个目录")
            return 2
        out = os.path.join(os.path.dirname(root.rstrip("/\\")), "selfcheck-" + name)
    os.makedirs(out, exist_ok=True)
    args.out = out
    if args.tmp:
        args.tmp = os.path.abspath(args.tmp)
        if (os.path.normcase(os.path.realpath(args.tmp)) + os.sep).startswith(rr):
            print("selfcheck: --tmp 不能在工程里面")
            return 2

    t0 = time.time()
    P = Project(root)
    R = Report(root, kind)
    R.facts["time"] = datetime.datetime.now().isoformat(timespec="seconds")
    R.facts["platform"] = f"{sys.platform} / Python {sys.version.split()[0]}"
    if kind == "renpy":
        check_renpy(P, R, args)
    else:
        check_tyrano(P, R, args)
    R.facts["seconds"] = round(time.time() - t0, 1)
    code = R.exit_code()
    md = render_md(R, args, args.max)
    js = {"tool": "selfcheck", "tool_version": TOOL_VERSION, "project": root, "kind": R.kind,
          "result": {0: "pass", 1: "fail", 3: "upgrade-renpy"}[code], "exit_code": code, "facts": R.facts,
          "summary": {s: sum(1 for c in R.checks if c.status == s) for s in ("pass", "fail", "skip")},
          "checks": [c.to_json() for c in R.checks], "not_covered": R.not_covered,
          "manual_checklist": [{"section": s, "items": it} for s, it in R.manual]}
    smoke = next((c for c in R.checks if c.id == "smoke"), None)
    if smoke is not None and getattr(smoke, "rc", None) is not None:
        js["smoke_rc"] = smoke.rc
    with open(os.path.join(out, "selfcheck.md"), "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(out, "selfcheck.json"), "w", encoding="utf-8") as f:
        json.dump(js, f, ensure_ascii=False, indent=1)
    if not args.quiet:
        print(f"selfcheck {TOOL_VERSION}：{root}（{R.kind}）用时 {R.facts['seconds']} 秒")
        for c in R.checks:
            nf, nw = c.counts()
            extra = f"  {c.reason}" if c.status == "skip" else (f"  失败 {nf}" if nf else "") + (f"  提示 {nw}" if nw else "")
            print(f"  {STATUS_ZH[c.status]}  {c.id:<15}{extra}")
        print(f"报告：{os.path.join(out, 'selfcheck.md')}")
        print(f"      {os.path.join(out, 'selfcheck.json')}")
        if "smoke_rc" in js:
            print(f"SELFCHECK_SMOKE_RC {js['smoke_rc']}")
        print(f"SELFCHECK_RESULT {code} {js['result']}")
    return code


if __name__ == "__main__":
    sys.exit(main())
