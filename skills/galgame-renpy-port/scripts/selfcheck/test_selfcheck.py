#!/usr/bin/env python3
"""selfcheck.py 的测试（标准库 unittest）。夹具在系统临时目录里现造：一个干净的 Ren'Py 工程、若干「只坏一处」的变体、
TyranoScript 工程和旧版 Ren'Py 工程。

    python3 -m unittest -v test_selfcheck.py            # 在本目录下
    python3 test_selfcheck.py

可选（给了 SDK 才跑，会真的启动 Ren'Py）：
    SELFCHECK_TEST_SDK=<Ren'Py SDK 目录> python3 test_selfcheck.py      # lint：干净的过、坏的不过
    再加 SELFCHECK_TEST_SMOKE=1                                         # 冒烟：干净的能进标题、启动即崩的返回非 0
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SELF = os.path.join(HERE, "selfcheck.py")
sys.path.insert(0, HERE)
import selfcheck  # noqa: E402

MAGIC85 = b"_2025-07-06"


def png(w, h):
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def fake_rpyc(src, magic=MAGIC85, proto=5):
    """结构上像 .rpyc：RENPY RPC2 头 + slot 表 + zlib(pickle 协议头) + 末尾 md5(源码 + magic)。只给静态检查用，Ren'Py 读不了。"""
    payload = zlib.compress(bytes([0x80, proto]) + b"fixture")
    head = b"RENPY RPC2"
    start = len(head) + 24
    return head + struct.pack("<III", 1, start, len(payload)) + struct.pack("<III", 0, 0, 0) + payload + hashlib.md5(src + magic).digest()


OPTIONS = '''define config.name = _("Fixture")
define config.version = "1.0"
define config.save_directory = "selfcheck-fixture-1700000000"
define config.history_length = 250
init python:
    build.classify("game/zz_*.rpy*", None)
'''
GUI = '''define gui.button_borders = Borders(4, 4, 4, 4)
'''
SCREENS = '''screen fixture_menu():
    tag menu
    button:
        padding (0, 0)
        add "gui/btn.png"
        action Return()
    textbutton "Back" action Return()
    key "game_menu" action Return()

transform fade_tf:
    function fade_func

init python:
    def fade_func(trans, st, at):
        return None
'''
SCRIPT = '''label start:
    scene expression "images/bg.png"
    "Hello."
    return
'''
PD = '''- image game/gui/**
+ image game/**
- music game/audio/voice/**
+ voice game/audio/voice/**
+ music game/audio/**
'''


def write(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def renpy_project(root, files=None, rpyc=True, log="Ren'Py 8.5.2.26010301\n", icons=True):
    base = {"game/options.rpy": OPTIONS, "game/gui.rpy": GUI, "game/screens.rpy": SCREENS, "game/script.rpy": SCRIPT,
            "game/images/bg.png": png(4, 4), "game/gui/btn.png": png(4, 4), "game/audio/voice/v001.ogg": b"OggS fixture",
            "game/audio/bgm.ogg": b"OggS fixture", "progressive_download.txt": PD}
    if log:
        base["log.txt"] = log
    if icons:
        base.update({"web-icon.png": png(512, 512), "web-presplash.jpg": b"\xff\xd8fixture", "icon.ico": b"ico", "icon.icns": b"icns",
                     "android-icon_foreground.png": png(8, 8), "android-icon_background.png": png(9, 9),
                     "android-presplash.jpg": b"\xff\xd8fixture2"})
    for k, v in (files or {}).items():
        if v is None:
            base.pop(k, None)
        else:
            base[k] = v
    for rel, data in base.items():
        write(root, rel, data)
    if rpyc:
        for rel, data in base.items():
            if rel.endswith(".rpy"):
                write(root, rel + "c", fake_rpyc(data.encode("utf-8") if isinstance(data, str) else data))
    return root


def tyrano_project(root, config=None, files=None):
    cfg = config if config is not None else ";System.title=Fixture\n;projectID=selfcheck_fixture\n;configSave=webstorage\n"
    base = {"index.html": '<html><head><script src="./tyrano/libs/jquery.js"></script></head><body></body></html>',
            "data/system/Config.tjs": "// fixture\n" + cfg,
            "data/scenario/first.ks": '[bg storage="room.jpg" time=100]\nHello[p]\n[jump storage="scene1.ks"]\n',
            "data/scenario/scene1.ks": "World[p]\n",
            "data/bgimage/room.jpg": b"\xff\xd8fixture",
            "tyrano/plugins/kag/kag.js": "tyrano.plugin.kag={version:500,config:{projectID:\"tyranoproject\"}};",
            "tyrano/libs/jquery.js": "/* fixture */"}
    for k, v in (files or {}).items():
        if v is None:
            base.pop(k, None)
        else:
            base[k] = v
    for rel, data in base.items():
        write(root, rel, data)
    return root


def snapshot(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            st = os.stat(p)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns, hashlib.md5(fh.read()).hexdigest())
        out[os.path.relpath(dp, root) + "/"] = None
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="selfcheck-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, proj, *extra, expect=None):
        out = os.path.join(self.tmp, "out-" + os.path.basename(proj))
        r = subprocess.run([sys.executable, SELF, proj, "--out", out, "--quiet"] + list(extra),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
        text = r.stdout.decode("utf-8", "replace")
        if expect is not None:
            self.assertEqual(r.returncode, expect, text)
        js = None
        if os.path.isfile(os.path.join(out, "selfcheck.json")):
            with open(os.path.join(out, "selfcheck.json"), encoding="utf-8") as f:
                js = json.load(f)
        return r.returncode, js, out

    @staticmethod
    def status(js, cid):
        return next(c for c in js["checks"] if c["id"] == cid)

    def assert_only_fail(self, js, cid):
        """该项失败，且失败项只有这一项（「只坏一处」的夹具）。"""
        failed = [c["id"] for c in js["checks"] if c["status"] == "fail"]
        self.assertEqual(failed, [cid], json.dumps([c for c in js["checks"] if c["status"] == "fail"], ensure_ascii=False, indent=1)[:3000])
        c = self.status(js, cid)
        f = next(x for x in c["findings"] if x["level"] == "fail")
        self.assertTrue(f.get("fix"), "失败项要带一句怎么修")
        return c


class TestRenpyClean(Base):
    def test_clean_passes_and_untouched(self):
        proj = renpy_project(os.path.join(self.tmp, "clean"))
        before = snapshot(proj)
        rc, js, out = self.run_check(proj, expect=0)
        self.assertEqual(snapshot(proj), before, "工程被改了")
        self.assertEqual(js["kind"], "renpy")
        self.assertEqual(js["result"], "pass")
        for c in js["checks"]:
            self.assertIn(c["status"], ("pass", "skip"))
            self.assertIn(c["status_zh"], ("通过", "没查"))
        self.assertEqual(self.status(js, "lint")["status"], "skip")
        self.assertEqual(self.status(js, "smoke")["status"], "skip")
        self.assertEqual(self.status(js, "renpy-version")["status"], "pass")
        with open(os.path.join(out, "selfcheck.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("需要你自己对照原版玩一遍确认的事", md)
        self.assertIn("没查", md)
        self.assertTrue(js["manual_checklist"])

    def test_nested_root(self):
        """压缩包解出来多套一层目录也能认。"""
        renpy_project(os.path.join(self.tmp, "wrap", "MyGame-1.0"))
        rc, js, _ = self.run_check(os.path.join(self.tmp, "wrap"), expect=0)
        self.assertTrue(js["project"].endswith("MyGame-1.0"))


class TestRenpyBroken(Base):
    def broken(self, name, files, **kw):
        return renpy_project(os.path.join(self.tmp, name), files, **kw)

    def test_button_padding(self):
        p = self.broken("pad", {"game/screens.rpy": SCREENS.replace("        padding (0, 0)\n", "")})
        rc, js, _ = self.run_check(p, expect=1)
        c = self.assert_only_fail(js, "button-padding")
        f = c["findings"][0]
        self.assertEqual((f["file"], f["line"]), ("game/screens.rpy", 3))

    def test_pickle_closure(self):
        bad = SCRIPT + "\ninit python:\n    def make_fn(speed):\n        def f(trans, st, at):\n            return None\n        return f\n"
        rc, js, _ = self.run_check(self.broken("closure", {"game/script.rpy": bad}), expect=1)
        c = self.assert_only_fail(js, "pickle-closure")
        self.assertEqual(c["findings"][0]["line"], 8)

    def test_web_nearest(self):
        bad = SCRIPT + "\ntransform crisp:\n    nearest False\n"
        rc, js, _ = self.run_check(self.broken("nearest", {"game/script.rpy": bad}), expect=1)
        self.assert_only_fail(js, "web-nearest")

    def test_dev_file_not_excluded(self):
        opt = OPTIONS.replace('    build.classify("game/zz_*.rpy*", None)\n', '    pass\n')
        p = self.broken("dev", {"game/options.rpy": opt, "game/zz_title_smoke.rpy": "init python:\n    import os\n"})
        rc, js, _ = self.run_check(p, expect=1)
        c = self.assert_only_fail(js, "dev-files")
        self.assertEqual(c["findings"][0]["file"], "game/zz_title_smoke.rpy")

    def test_voice_as_music(self):
        pd = "+ image game/**\n+ voice game/audio/voice/**\n+ music game/audio/**\n"
        rc, js, _ = self.run_check(self.broken("pd", {"progressive_download.txt": pd}), expect=1)
        c = self.assert_only_fail(js, "progressive")
        self.assertIn("- music game/audio/voice/**", c["findings"][0]["fix"])

    def test_no_progressive_file_with_voice(self):
        rc, js, _ = self.run_check(self.broken("nopd", {"progressive_download.txt": None}), expect=1)
        self.assert_only_fail(js, "progressive")

    def test_stale_rpyc(self):
        big = SCRIPT + "\n".join('    "line %d"' % i for i in range(60000)) + "\n"
        p = self.broken("stale", {"game/big.rpy": "label big:\n    pass\n"})
        write(p, "game/big.rpy", "label big:\n" + big[len("label start:\n"):])   # 改了源码，.rpyc 还是旧的
        rc, js, _ = self.run_check(p, expect=1)
        c = self.assert_only_fail(js, "compiled")
        self.assertTrue(any(f.get("file") == "game/big.rpy" for f in c["findings"]))

    def test_small_stale_is_warning(self):
        p = self.broken("stale1", {})
        write(p, "game/script.rpy", SCRIPT + "# edited\n")
        rc, js, _ = self.run_check(p, expect=0)
        c = self.status(js, "compiled")
        self.assertEqual(c["status"], "pass")
        self.assertGreaterEqual(c["warns"], 1)

    def test_orphan_rpyc_warns(self):
        p = self.broken("orphan", {})
        write(p, "game/old_scene.rpyc", fake_rpyc(b"label old:\n    return\n"))
        rc, js, _ = self.run_check(p, expect=0)
        self.assertTrue(any("孤立" in f["message"] for f in self.status(js, "compiled")["findings"]))

    def test_missing_asset(self):
        bad = SCRIPT.replace("images/bg.png", "images/missing.png")
        rc, js, _ = self.run_check(self.broken("asset", {"game/script.rpy": bad}), expect=1)
        c = self.assert_only_fail(js, "assets")
        self.assertEqual((c["findings"][0]["file"], c["findings"][0]["line"]), ("game/script.rpy", 2))

    def test_asset_excluded_from_build(self):
        opt = OPTIONS + '    build.classify("game/images/bg.png", None)\n'
        rc, js, _ = self.run_check(self.broken("assetex", {"game/options.rpy": opt}), expect=1)
        self.assert_only_fail(js, "assets")

    def test_no_save_directory(self):
        opt = OPTIONS.replace('define config.save_directory = "selfcheck-fixture-1700000000"\n', "")
        rc, js, _ = self.run_check(self.broken("sd", {"game/options.rpy": opt}), expect=1)
        self.assert_only_fail(js, "save-directory")

    def test_late_save_directory(self):
        line = 'define config.save_directory = "selfcheck-fixture-1700000000"\n'
        late = OPTIONS.replace(line, "") + '\ninit python:\n    config.save_directory = "selfcheck-fixture-1700000000"\n'
        rc, js, _ = self.run_check(self.broken("sdlate", {"game/options.rpy": late}), expect=1)
        self.assert_only_fail(js, "save-directory")

    def test_late_save_directory_override(self):
        late = '\ninit python:\n    config.save_directory = "%s"\n'
        opt = OPTIONS + late % "another-dir-1700000001"
        rc, js, _ = self.run_check(self.broken("sdover", {"game/options.rpy": opt}), expect=1)
        self.assert_only_fail(js, "save-directory")
        same = OPTIONS + late % "selfcheck-fixture-1700000000"
        self.run_check(self.broken("sdsame", {"game/options.rpy": same}), expect=0)

    def test_secret_file(self):
        rc, js, _ = self.run_check(self.broken("key", {"android.keystore": b"\x00secret"}), expect=1)
        c = self.assert_only_fail(js, "hygiene")
        self.assertEqual(c["findings"][0]["file"], "android.keystore")

    @unittest.skipIf(os.name == "nt", "Windows 上建符号链接要权限")
    def test_symlink(self):
        p = self.broken("link", {})
        os.symlink(os.path.join(p, "game", "images", "bg.png"), os.path.join(p, "game", "images", "bg2.png"))
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "hygiene")

    def test_86_api_on_85(self):
        bad = SCRIPT + "\ndefine config.preload_threads = 2\n"
        rc, js, _ = self.run_check(self.broken("api86", {"game/script.rpy": bad}), expect=1)
        self.assert_only_fail(js, "sdk-features")

    def test_web_icon_too_small(self):
        rc, js, _ = self.run_check(self.broken("icon", {"web-icon.png": png(256, 256)}), expect=1)
        self.assert_only_fail(js, "icons")

    def test_missing_web_icon(self):
        rc, js, _ = self.run_check(self.broken("noicon", {}, icons=False), expect=1)
        c = self.assert_only_fail(js, "icons")
        self.assertGreaterEqual(c["warns"], 3)    # 其它平台缺图只是提示

    def test_guisupport(self):
        rc, js, _ = self.run_check(self.broken("gs", {"game/guisupport.rpy": "init -1 python:\n    import gui7\n"}), expect=1)
        self.assert_only_fail(js, "guisupport")

    def test_keymap(self):
        bad = SCREENS.replace('    key "game_menu" action Return()\n', '    key "game_menu" action Return()\n    key "show_historyx" action Return()\n')
        rc, js, _ = self.run_check(self.broken("km", {"game/screens.rpy": bad}), expect=1)
        self.assert_only_fail(js, "keymap")

    def test_shadow(self):
        bad = SCREENS + "\ndefault fade_func = 1\n"
        rc, js, _ = self.run_check(self.broken("shadow", {"game/screens.rpy": bad}), expect=1)
        self.assert_only_fail(js, "shadow")

    def test_line_split_warns_and_auto_passes(self):
        say = ("screen say(who, what):\n    window:\n        text what id \"what\"\n\n"
               "style say_dialogue:\n    outlines [(1, \"#fff\", 0, 0)]\n    line_spacing -8\n    line_overlap_split 10\n")
        rc, js, _ = self.run_check(self.broken("lsp", {"game/screens.rpy": SCREENS + "\n" + say}), expect=0)
        c = self.status(js, "line-split")
        self.assertEqual(c["warns"], 1, c)
        wired = say + "\ninit 999 python:\n    auto_line_split_install([\"say_dialogue\"])\n"
        rc, js, _ = self.run_check(self.broken("lsp2", {"game/screens.rpy": SCREENS + "\n" + wired}), expect=0)
        self.assertEqual(self.status(js, "line-split")["warns"], 0)

    def test_history_length(self):
        opt = OPTIONS.replace("define config.history_length = 250\n", "")
        scr = SCREENS + "\nscreen history():\n    for h in _history_list:\n        text h.what\n"
        rc, js, _ = self.run_check(self.broken("hist", {"game/options.rpy": opt, "game/screens.rpy": scr}), expect=1)
        self.assert_only_fail(js, "history")

    def test_nonstandard_rpa(self):
        rc, js, _ = self.run_check(self.broken("rpa", {"game/archive.rpa": b"ALT-1.0 deadbeef\n" + b"\x00" * 64}), expect=1)
        self.assert_only_fail(js, "archives")

    def test_standard_rpa_feeds_assets(self):
        import pickle
        index = {"images/packed.png": [(51, 4, b"")]}
        body = b"RPA-3.0 %016x %08x\n" % (0, 0)
        data = body + b"\x00" * (51 - len(body)) + b"PNG!"
        idx = zlib.compress(pickle.dumps(index, protocol=2))
        data = (b"RPA-3.0 %016x %08x\n" % (len(data), 0)) + data[len(body):] + idx
        bad = SCRIPT.replace("images/bg.png", "images/packed.png")
        rc, js, _ = self.run_check(self.broken("rpa3", {"game/archive.rpa": data, "game/script.rpy": bad}), expect=0)
        self.assertEqual(self.status(js, "assets")["status"], "pass")
        self.assertEqual(self.status(js, "archives")["warns"], 1)

    def test_asset_guards(self):
        """Frame([...]) 候选列表有一个在就行；font_name_map 的键是逻辑名；台词里的英文词不算代码。"""
        scr = SCREENS + '\nstyle confirm_frame:\n    background Frame([ "gui/confirm_frame.png", "gui/btn.png"], 4, 4)\n'
        opt = OPTIONS + '    config.font_name_map["fonts/legacy.ttf"] = "DejaVuSans.ttf"\n'
        scr += '\nstyle say_dialogue:\n    font "fonts/legacy.ttf"\n'
        scp = SCRIPT.replace('    "Hello."\n', '    "Hello."\n    "I can hear your requests over the socket."\n')
        rc, js, _ = self.run_check(self.broken("guards", {"game/screens.rpy": scr, "game/options.rpy": opt, "game/script.rpy": scp}), expect=0)
        self.assertEqual(self.status(js, "code-scan")["warns"], 0)

    def test_touch_exit_warns(self):
        scr = SCREENS.replace('    textbutton "Back" action Return()\n', "").replace("        action Return()\n", "        action NullAction()\n")
        rc, js, _ = self.run_check(self.broken("touch", {"game/screens.rpy": scr}), expect=0)
        self.assertEqual(self.status(js, "touch-exit")["warns"], 1)

    def test_annotations(self):
        scr = SCREENS.replace("    button:\n        padding (0, 0)\n", "    ## port-check: padding ok\n    button:\n")
        rc, js, _ = self.run_check(self.broken("anno", {"game/screens.rpy": scr}), expect=0)
        self.assertEqual(self.status(js, "button-padding")["status"], "pass")


class TestWebPython(Base):
    """两项都只给提示，不让自检失败。"""

    def warns(self, name, files, cid, **kw):
        proj = renpy_project(os.path.join(self.tmp, name), files, **kw)
        _, js, _ = self.run_check(proj, expect=0)
        c = self.status(js, cid)
        self.assertEqual(c["status"], "pass")
        return [(f["file"], f["line"], f["message"], f["fix"]) for f in c["findings"]]

    def test_unguarded_import(self):
        bad = SCRIPT + "\ninit python:\n    import ctypes\n\nlabel other:\n    $ import os, sqlite3\n    return\n"
        got = self.warns("imp", {"game/script.rpy": bad, "game/helper.py": "from subprocess import run\n"}, "web-imports")
        self.assertEqual([(f, ln) for f, ln, _, _ in got], [("game/helper.py", 1), ("game/script.rpy", 7), ("game/script.rpy", 10)])
        self.assertIn("ctypes", got[1][2])
        self.assertIn("renpy.emscripten", got[1][3])

    def test_guarded_imports(self):
        code = SCRIPT + """
init python:
    try:
        import ctypes
    except ImportError:
        ctypes = None
    try:
        import ssl
    except (OSError, Exception):
        pass
    if not renpy.emscripten:
        import subprocess
    if renpy.windows and not renpy.emscripten:
        import winreg
    if renpy.emscripten:
        pass
    else:
        import socket
    if renpy.variant("pc"):
        import tkinter
    if sys.platform.startswith("win"):
        import msvcrt
    def f():
        if renpy.mobile:
            return
        import multiprocessing
    with contextlib.suppress(ImportError):
        import sqlite3
    ## port-check: web-import ok
    import winsound

if not renpy.emscripten:
    $ import ctypes

init python:
    import os
"""
        self.assertEqual(self.warns("guard", {"game/script.rpy": code}, "web-imports"), [])

    def test_guards_that_do_not_protect(self):
        code = SCRIPT + """
init python:
    if renpy.emscripten:
        import ctypes
    try:
        def f():
            import socket
    except ImportError:
        pass
    try:
        import ssl
    except OSError:
        pass
"""
        got = self.warns("noguard", {"game/script.rpy": code}, "web-imports")
        self.assertEqual([ln for _, ln, _, _ in got], [8, 11, 15])

    def test_flush_left_string_in_block(self):
        code = SCRIPT + 'init python:\n    shader = """\nvoid main() {\n}\n"""\n    # 注释里的 """ 不算\n    import ctypes\n'
        got = self.warns("tq", {"game/script.rpy": code}, "web-imports")
        self.assertEqual([ln for _, ln, _, _ in got], [11])

    def test_dev_and_excluded_files_skipped(self):
        files = {"game/zz_title_smoke.rpy": "init python:\n    import subprocess\n",
                 "game/tools_local.py": "import ctypes\n",
                 "game/options.rpy": OPTIONS + '    build.classify("game/tools_local.py", None)\n'}
        self.assertEqual(self.warns("dev-imp", files, "web-imports"), [])

    def test_source_excluded_but_compiled_shipped(self):
        files = {"game/options.rpy": OPTIONS + '    build.classify("game/**.rpy", None)\n',
                 "game/extra.rpy": "init python:\n    import ctypes\n"}
        proj = renpy_project(os.path.join(self.tmp, "srcex"), files)
        _, js, _ = self.run_check(proj)
        self.assertEqual([f["file"] for f in self.status(js, "web-imports")["findings"]], ["game/extra.rpy"])

    def test_callback_reads_default(self):
        code = SCRIPT + """
default voice_on = True
default seen_count = 0
default -5 mode = "a"

init python:
    def helper():
        return seen_count
    def on_tick():
        if voice_on:
            helper()
    config.periodic_callbacks.append(on_tick)
    config.interact_callbacks.append(lambda: store.mode)

define config.start_interact_callbacks = [
    on_tick,
]
"""
        got = self.warns("cb", {"game/script.rpy": code}, "callback-default")
        self.assertEqual([ln for _, ln, _, _ in got], [12, 14, 17])
        self.assertIn('getattr(store, "seen_count", 默认值)', got[0][3])

    def test_callback_safe_reads(self):
        code = SCRIPT + """
default voice_on = True

screen s():
    default hovered = False

init python:
    hovered = 1
    def on_tick(voice_on=False):
        return voice_on, hovered
    def on_label(name, abnormal):
        return getattr(store, "voice_on", True)
    def not_a_callback():
        return voice_on
    def annotated():
        return voice_on   ## port-check: callback ok
    config.periodic_callbacks.append(on_tick)
    config.label_callbacks = [on_label, annotated]
    config.after_load_callbacks.append(not_a_callback)
    config.after_replay_callback = not_a_callback
"""
        self.assertEqual(self.warns("cbok", {"game/script.rpy": code}, "callback-default"), [])


class TestVersions(Base):
    def test_old_renpy(self):
        p = renpy_project(os.path.join(self.tmp, "old"), log="Ren'Py 7.4.11.2266\n", rpyc=False)
        for rel in ("game/script.rpy", "game/options.rpy"):
            with open(os.path.join(p, *rel.split("/")), "rb") as f:
                src = f.read()
            write(p, rel + "c", fake_rpyc(src, magic=b"", proto=2))
        rc, js, out = self.run_check(p, expect=3)
        self.assertEqual(js["kind"], "renpy-old")
        self.assertEqual([c["id"] for c in js["checks"]], ["renpy-version"])
        with open(os.path.join(out, "selfcheck.md"), encoding="utf-8") as f:
            self.assertIn("先升级", f.read())

    def test_old_by_rpyc_only(self):
        p = renpy_project(os.path.join(self.tmp, "old2"), log=None, rpyc=False)
        with open(os.path.join(p, "game", "script.rpy"), "rb") as f:
            write(p, "game/script.rpyc", fake_rpyc(f.read(), magic=b"", proto=2))
        self.run_check(p, expect=3)

    def test_84_is_old(self):
        p = renpy_project(os.path.join(self.tmp, "v84"), log="Ren'Py 8.4.1.25072401\n")
        self.run_check(p, expect=3)

    def test_86(self):
        p = renpy_project(os.path.join(self.tmp, "v86"), log="Ren'Py 8.6.2.26090101\n", rpyc=False)
        for dp, dn, fn in os.walk(os.path.join(p, "game")):
            for f in fn:
                if f.endswith(".rpy"):
                    with open(os.path.join(dp, f), "rb") as fh:
                        src = fh.read()
                    with open(os.path.join(dp, f + "c"), "wb") as fh:
                        fh.write(fake_rpyc(src, magic=b"_2026-08-05"))
        rc, js, _ = self.run_check(p, expect=0)
        self.assertEqual(js["facts"]["renpy_detect"]["family"], "8.6")
        self.assertEqual(self.status(js, "compiled")["warns"], 0)

    def test_unknown_version_is_skip(self):
        p = renpy_project(os.path.join(self.tmp, "nover"), log=None, rpyc=False)
        rc, js, _ = self.run_check(p)
        self.assertEqual(self.status(js, "renpy-version")["status"], "skip")


class TestTyrano(Base):
    def test_clean(self):
        p = tyrano_project(os.path.join(self.tmp, "ty"))
        before = snapshot(p)
        rc, js, _ = self.run_check(p, expect=0)
        self.assertEqual(snapshot(p), before)
        self.assertEqual(js["kind"], "tyrano")
        self.assertTrue(js["manual_checklist"])

    def test_default_project_id(self):
        p = tyrano_project(os.path.join(self.tmp, "ty1"), config=";projectID=tyranoproject\n;configSave=webstorage\n")
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "t-project-id")

    def test_missing_project_id(self):
        p = tyrano_project(os.path.join(self.tmp, "ty1b"), config=";configSave=webstorage\n")
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "t-project-id")

    def test_file_save(self):
        p = tyrano_project(os.path.join(self.tmp, "ty2"), config=";projectID=abc\n;configSave=file\n")
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "t-save-mode")

    def test_external_script(self):
        html = '<html><head><script src="https://cdn.example.com/lib.js"></script></head></html>'
        p = tyrano_project(os.path.join(self.tmp, "ty3"), files={"index.html": html})
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "t-external")

    def test_external_request(self):
        js_ = "function ping(){ fetch('https://stats.example.com/hit'); }\n"
        p = tyrano_project(os.path.join(self.tmp, "ty4"), files={"data/others/plugin/stat/main.js": js_})
        rc, js, _ = self.run_check(p, expect=1)
        self.assert_only_fail(js, "t-external")

    def test_node_and_sw(self):
        js_ = "var cp = require('child_process');\nnavigator.serviceWorker.register('sw.js');\n"
        p = tyrano_project(os.path.join(self.tmp, "ty5"), files={"data/others/plugin/x/main.js": js_})
        rc, js, _ = self.run_check(p, expect=1)
        c = self.assert_only_fail(js, "t-entries")
        self.assertEqual(c["fails"], 2)

    def test_case_mismatch(self):
        p = tyrano_project(os.path.join(self.tmp, "ty6"), files={"data/scenario/first.ks": '[bg storage="Room.jpg" time=100]\n'})
        rc, js, _ = self.run_check(p, expect=1)
        c = self.assert_only_fail(js, "t-assets")
        self.assertEqual((c["findings"][0]["file"], c["findings"][0]["line"]), ("data/scenario/first.ks", 1))

    def test_electron_leftovers_warn(self):
        p = tyrano_project(os.path.join(self.tmp, "ty7"), files={"main.js": "require('electron')\n", "package.json": '{"main":"main.js"}',
                                                                 "start.bat": "@echo off\n"})
        rc, js, _ = self.run_check(p, expect=0)
        self.assertGreaterEqual(self.status(js, "t-entries")["warns"], 2)


class TestCli(Base):
    def test_not_a_project(self):
        os.makedirs(os.path.join(self.tmp, "empty"))
        rc, js, _ = self.run_check(os.path.join(self.tmp, "empty"), expect=2)
        self.assertIsNone(js)

    def test_lint_needs_sdk(self):
        p = renpy_project(os.path.join(self.tmp, "c"))
        env = dict(os.environ)
        env.pop("RENPY_SDK", None)
        r = subprocess.run([sys.executable, SELF, p, "--lint", "--out", os.path.join(self.tmp, "o")], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(r.returncode, 2)

    def test_out_inside_project_refused(self):
        p = renpy_project(os.path.join(self.tmp, "c2"))
        r = subprocess.run([sys.executable, SELF, p, "--out", os.path.join(p, "report")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(p, "report")))

    def test_default_out_not_inside_project(self):
        p = renpy_project(os.path.join(self.tmp, "c3"))
        r = subprocess.run([sys.executable, SELF, p, "--quiet"], cwd=p, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertFalse(os.path.exists(os.path.join(p, "selfcheck-c3")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "selfcheck-c3", "selfcheck.json")))


class TestUnits(unittest.TestCase):
    def test_sdk_match(self):
        m = selfcheck.sdk_match
        self.assertTrue(m("game/audio/voice/a.ogg", "game/audio/**"))
        self.assertTrue(m("game/zz_x.rpy", "game/zz_*.rpy*"))
        self.assertTrue(m("game/zz_x.rpyc", "game/zz_*.rpy*"))
        self.assertFalse(m("game/sub/zz_x.rpy", "game/zz_*.rpy"))
        self.assertTrue(m("GAME/A.PNG", "game/*.png"))

    def test_web_audio_type_order(self):
        """SDK 先看 music 规则：只把 + voice 写在前面不起作用。"""
        rules = selfcheck.load_progressive("+ voice game/audio/voice/**\n+ music game/audio/**\n")
        self.assertEqual(selfcheck.web_audio_type(rules, "game/audio/voice/a.ogg"), "music")
        rules = selfcheck.load_progressive("- music game/audio/voice/**\n+ voice game/audio/voice/**\n+ music game/audio/**\n")
        self.assertEqual(selfcheck.web_audio_type(rules, "game/audio/voice/a.ogg"), "voice")
        self.assertEqual(selfcheck.web_audio_type(rules, "game/audio/bgm.ogg"), "music")

    def test_web_truth(self):
        import ast

        def t(expr):
            return selfcheck.web_truth(ast.parse(expr, mode="eval").body)
        for expr in ("renpy.emscripten", "renpy.mobile", "not renpy.windows", 'renpy.variant("web")',
                     'sys.platform == "emscripten"', 'os.name != "nt"', "renpy.emscripten or x"):
            self.assertIs(t(expr), True, expr)
        for expr in ("not renpy.emscripten", "renpy.android", 'renpy.variant("pc")', 'os.name == "nt"',
                     'sys.platform.startswith("win")', "x and renpy.windows"):
            self.assertIs(t(expr), False, expr)
        for expr in ("x", "renpy.emscripten and x", 'renpy.variant("touch")'):
            self.assertIsNone(t(expr), expr)

    def test_parse_ver(self):
        self.assertEqual(selfcheck.parse_ver("8.5.2.26010301"), (8, 5, 2))
        self.assertEqual(selfcheck.parse_ver((7, 4, 11)), (7, 4, 11))
        self.assertIsNone(selfcheck.parse_ver("abc"))

    def test_restricted_unpickler(self):
        import pickle

        class Evil(object):
            def __reduce__(self):
                return (os.system, ("echo pwned",))
        with self.assertRaises(Exception):
            selfcheck.safe_index(pickle.dumps({"a": Evil()}))


SDK = os.environ.get("SELFCHECK_TEST_SDK")


@unittest.skipUnless(SDK, "设置 SELFCHECK_TEST_SDK=<Ren'Py SDK> 才跑（会启动 Ren'Py）")
class TestWithSdk(Base):
    def real_project(self, name, script=SCRIPT):
        # 真 Ren'Py 要能跑：不放假 .rpyc，让 SDK 自己编译（在临时副本里）
        menu = 'screen main_menu():\n    tag menu\n    textbutton "Start" action Start() align (0.5, 0.5)\n'
        return renpy_project(os.path.join(self.tmp, name), {"game/script.rpy": script, "game/screens.rpy": menu, "game/gui.rpy": None},
                             rpyc=False, log=None)

    def test_lint_clean(self):
        p = self.real_project("lintok")
        before = snapshot(p)
        rc, js, out = self.run_check(p, "--sdk", SDK, "--lint", "--timeout", "600")
        self.assertEqual(self.status(js, "lint")["status"], "pass", json.dumps(self.status(js, "lint"), ensure_ascii=False))
        self.assertTrue(os.path.isfile(os.path.join(out, "lint.txt")))
        self.assertEqual(snapshot(p), before, "lint 改了工程")

    def test_lint_broken(self):
        p = self.real_project("lintbad", SCRIPT.replace('    "Hello."\n', '    "Hello."\n    jump nowhere_label\n'))
        rc, js, _ = self.run_check(p, "--sdk", SDK, "--lint", "--timeout", "600", expect=1)
        c = self.status(js, "lint")
        self.assertEqual(c["status"], "fail")
        self.assertTrue(any(f.get("file") == "game/script.rpy" for f in c["findings"]), json.dumps(c, ensure_ascii=False))

    def sample(self, name):
        """SDK 自带的示例工程 the_question 的副本（有完整的标题界面）。"""
        dst = os.path.join(self.tmp, name)
        shutil.copytree(os.path.join(SDK, "the_question"), dst, ignore=shutil.ignore_patterns("saves", "cache", "*.rpyc", "log.txt", "traceback.txt", "errors.txt"))
        return dst

    @unittest.skipUnless(os.environ.get("SELFCHECK_TEST_SMOKE") == "1", "设置 SELFCHECK_TEST_SMOKE=1 才跑冒烟")
    def test_smoke_clean(self):
        p = self.sample("smokeok")
        before = snapshot(p)
        rc, js, _ = self.run_check(p, "--sdk", SDK, "--smoke", "--timeout", "300")
        c = self.status(js, "smoke")
        self.assertEqual(c["status"], "pass", json.dumps(c, ensure_ascii=False))
        self.assertEqual(js.get("smoke_rc"), 0)
        self.assertEqual(snapshot(p), before, "冒烟改了工程")

    @unittest.skipUnless(os.environ.get("SELFCHECK_TEST_SMOKE") == "1", "设置 SELFCHECK_TEST_SMOKE=1 才跑冒烟")
    def test_smoke_crash(self):
        p = self.sample("smokebad")
        write(p, "game/crash.rpy", "init python:\n    raise Exception('selfcheck fixture crash')\n")
        rc, js, _ = self.run_check(p, "--sdk", SDK, "--smoke", "--timeout", "120", expect=1)
        c = self.status(js, "smoke")
        self.assertEqual(c["status"], "fail")
        self.assertNotEqual(js.get("smoke_rc"), 0)

    @unittest.skipUnless(os.environ.get("SELFCHECK_TEST_SMOKE") == "1", "设置 SELFCHECK_TEST_SMOKE=1 才跑冒烟")
    def test_smoke_no_title(self):
        """启动后直接进正文、永远不到标题：冒烟必须失败，不能「跑完就算过」。"""
        p = self.sample("smokenotitle")
        write(p, "game/zz_skip_menu.rpy", "label main_menu:\n    return\n")
        rc, js, _ = self.run_check(p, "--sdk", SDK, "--smoke", "--timeout", "90", expect=1)
        self.assertEqual(self.status(js, "smoke")["status"], "fail")
        self.assertNotEqual(js.get("smoke_rc"), 0)

if __name__ == "__main__":
    unittest.main()
