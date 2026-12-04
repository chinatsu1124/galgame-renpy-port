# -*- coding: utf-8 -*-
"""通用验收爬行器的实现（被 game/zz_port_accept.rpy 在 PORT_ACCEPT=1 时 import；本文件不进任何工程、不进发行包）。

回答的问题：**这个成品能不能从头点一遍**——不需要了解具体作品。
全程只用真实输入（Ren'Py 8.5 测试框架的输入层 renpy.test.testmouse：往 pygame 事件队列投鼠标移动 / 按下 / 抬起，
坐标按虚拟分辨率、不动真实光标），不 jump、不 call_screen。少数不是真实输入的步骤（API 存读档往返、清单里声明的
extra_screens、找不到界面入口时的兜底）在报告里都标 `api:` / `recover:`。

流程：真实启动 → 等标题（main_menu 上下文 + 出现可聚焦控件；超时 FAIL「没有标题界面」）
      → 标题上每个控件点一遍：打开的界面截图 → 里面的控件点一遍（同形状的只抽几个）→ 找回上一层的出路
      → 进游戏：真实点击推进 N 句 → API 存读档往返（比较语句名）→ 游戏内菜单（存档 / 读档 / 设置 / 履历）开关
      → 界面存读档往返（尽力）→ 回标题 → 标题 BGM 是否还是原来那首。
触屏变体（RENPY_VARIANT 含 touch）：点击 = 一次轻触（不先悬停），不发右键 / Esc；任何界面找不到出路 → FAIL「触屏无法退出 <screen>」。

隔离：存档目录指到临时目录（python early 里改 config.savedir，并把 game/saves 从存档位置里去掉）→ persistent / 偏好 /
存档都是全新的「第一次启动的玩家」，用户自己的存档一个字节不碰（结束时核对两处目录的文件清单）。
安全网：renpy.quit / 打开网页 / os.startfile / 全屏 都换成只记录不执行；Quit、FileDelete、MainMenu、OpenURL 等按动作类型跳过。

环境变量：PORT_ACCEPT=1 触发；PORT_ACCEPT_OUT 输出目录；PORT_ACCEPT_BUDGET 总秒数（默认 420）；
          PORT_ACCEPT_MANIFEST 清单路径（缺省 game/port_accept.json）；
          PORT_ACCEPT_TITLE_TIMEOUT 等标题的秒数（默认 150）；PORT_ACCEPT_ADVANCE 进游戏后推进句数（默认 5）。
每作清单（可选）game/port_accept.json，格式见同目录 README.md。
输出：<OUT>/accept_report.json + <OUT>/shots/NNN_*.png；任何 FAIL → 打印 `SMOKE-FAIL …` 并 renpy.quit(status=1)。
"""
import copy
import hashlib
import json
import os
import re
import sys
import time
import traceback

import renpy
import renpy.pygame as pygame
import renpy.test.testmouse as tm

ENV = os.environ
ACTIVE = ENV.get("PORT_ACCEPT") == "1"
NOISE = {"notify", "skip_indicator", "ctc", "say", "nvl", "choice", "quick_menu", "bubble", "multiple_say"}
RE_EXIT = re.compile(r"(?i)返回|戻る|もどる|back|return|close|关闭|閉じる|とじる|取消|キャンセル|cancel|×|✕|title|タイトル|标题|結束|结束鉴赏")
RE_NO = re.compile(r"(?i)^\s*(no|いいえ|否|不|取消|キャンセル|cancel)\s*$")
RE_YES = re.compile(r"(?i)^\s*(yes|ok|はい|是|确定|確定|確認|确认|同意|進む|enter)\s*$")
RE_START = re.compile(r"(?i)start|new\s*game|はじめ|始め|スタート|开始|開始|从头|從頭|最初から|初めから")
RE_TITLE_RETURN = re.compile(r"(?i)(?:返回|回到|回|回归|返回至)\s*(?:标题|標題|主菜单)|タイトル(?:画面)?(?:へ|に|に戻る)|return\s+to\s+(?:main menu|title)|back\s+to\s+(?:main menu|title)")
CATS = [
    ("save", re.compile(r"(?i)(?<![a-z])save(?![a-z])|セーブ|存档|存檔|保存")),
    ("load", re.compile(r"(?i)(?<![a-z])load(?![a-z])|ロード|读档|讀檔|读取|載入")),
    ("prefs", re.compile(r"(?i)pref|config|option|setting|設定|设置|设定|コンフィグ|オプション|环境")),
    ("history", re.compile(r"(?i)history|backlog|(?<![a-z])log(?![a-z])|履歴|履历|バックログ|记录|回想履")),
    ("menu", re.compile(r"(?i)game_?menu|(?<![a-z_])menu(?![a-z])|メニュー|菜单|選單")),
]
NOT_EXIT = {"Start", "ChoiceReturn", "FileSave", "FileTakeScreenshot", "Rollback", "Skip", "Replay", "FilePage", "FilePageNext", "FilePagePrevious"}
RE_NOTMENU = re.compile(r"(?i)auto|skip|オート|スキップ|自动|快进|rollback|qsave|qload|quick|hide|隐藏|消去|lock|voice|replay|重听|screenshot|截图|next|prev|上一句|下一句")
DANGER_CLS = {
    "Quit": "退出游戏", "FileDelete": "删除存档", "MainMenu": "返回标题", "FileLoad": "读档", "QuickLoad": "读档",
    "OpenURL": "打开网页", "Help": "打开帮助", "OpenDirectory": "打开目录", "UploadSync": "联网", "DownloadSync": "联网",
    "Sync": "联网", "Screenshot": "写截图文件", "Skip": "快进", "Rollback": "回滚", "RollForward": "回滚",
    "RollbackToIdentifier": "回滚", "HideInterface": "隐藏界面", "Replay": "回想重放", "EndReplay": "回想重放",
    "InvertSelected": None, "Language": "切换语言（后面所有文字和控件位置都会变）", "_InputValueAction": "进入文字输入",
    "QuickSave": None,
}
RE_DANGER_FN = re.compile(r"(?i)(^|_)(quit|exit|shutdown)|utter_restart|reload_script|open_url|launch_editor|fullscreen|set_physical_size|startfile")


def now():
    return time.time()


def log(*a):
    try:
        print("PORT-ACCEPT", *a)
        sys.stdout.flush()
    except Exception:
        pass


# ----------------------------------------------------------------------------------------------------------------
# python early：存档目录隔离
# ----------------------------------------------------------------------------------------------------------------
_real = {}
_guard = {"quit": 0, "url": [], "fullscreen": 0, "ran": []}


def out_dir():
    d = ENV.get("PORT_ACCEPT_OUT")
    if not d:
        d = os.path.join(renpy.config.basedir, "..", "_port_accept_out")
    d = os.path.abspath(d)
    os.makedirs(os.path.join(d, "shots"), exist_ok=True)
    return d


def _listing(d):
    out = {}
    try:
        for root, _dirs, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                try:
                    st = os.stat(p)
                    out[os.path.relpath(p, d)] = (st.st_size, int(st.st_mtime))
                except OSError:
                    pass
    except OSError:
        pass
    return out


def early():
    """zz_port_accept.rpy 的 python early 调用：此时 config.savedir 还没定（renpy/main.py 在脚本加载完后才定）。"""
    if not ACTIVE:
        return
    sd = os.path.join(out_dir(), "saves")
    # 每次都是全新玩家：清掉上次留下的临时存档
    if os.path.isdir(sd):
        import shutil
        shutil.rmtree(sd, ignore_errors=True)
    os.makedirs(sd, exist_ok=True)
    # 用户真正的两处存档位置，结束时核对没被碰过
    try:
        user_sd = renpy.__main__.path_to_saves(renpy.config.gamedir)
    except Exception:
        user_sd = None
    game_sd = os.path.join(renpy.config.gamedir, "saves")
    _real["user_dirs"] = [d for d in (user_sd, game_sd) if d]
    _real["user_listing"] = {d: _listing(d) for d in _real["user_dirs"]}
    renpy.config.savedir = sd

    # renpy/savelocation.py init()：除 config.savedir 外固定再加 <game>/saves（存档和 persistent 会两边同步）→ 去掉
    orig_init = renpy.savelocation.init

    def init_only_tmp():
        orig_init()
        loc = renpy.loadsave.location
        want = os.path.normcase(os.path.abspath(renpy.config.savedir))
        try:
            loc.locations = [l for l in loc.locations if os.path.normcase(os.path.abspath(l.directory)) == want]
        except Exception:
            traceback.print_exc()
    renpy.savelocation.init = init_only_tmp
    log("early: savedir ->", sd)


# ----------------------------------------------------------------------------------------------------------------
# 动作描述 / 分类
# ----------------------------------------------------------------------------------------------------------------
def fname(f):
    n = getattr(f, "__name__", None)
    if n:
        return n
    c = getattr(f, "callable", None) or getattr(f, "func", None)
    if c is not None and c is not f:
        return fname(c)
    return type(f).__name__


def simple(v):
    return isinstance(v, (str, int, float, bool, type(None)))


def flat_actions(a, out=None, depth=0):
    if out is None:
        out = []
    if a is None or depth > 4:
        return out
    if isinstance(a, (list, tuple)):
        for i in a:
            flat_actions(i, out, depth + 1)
    else:
        out.append(a)
    return out


def adesc1(a):
    n = type(a).__name__
    if n in ("function", "method", "builtin_function_or_method"):
        return "fn:" + fname(a)
    if n in ("Curry", "partial", "Partial"):
        args = getattr(a, "args", ()) or ()
        return "curry:%s(%s)" % (fname(a), ",".join(str(x)[:16] for x in args if simple(x))[:40])
    parts = []
    try:
        d = dict(getattr(a, "__dict__", {}) or {})
    except Exception:
        d = {}
    for k in sorted(d):
        v = d[k]
        if k.startswith("_") or k in ("kwargs", "alt"):
            continue
        if simple(v):
            if v not in (None, "", False) or k in ("value",):
                parts.append("%s=%s" % (k, str(v)[:24]))
        elif k == "object":
            parts.append("object=%s" % type(v).__name__)
        elif callable(v) and not isinstance(v, renpy.ui.Action):
            parts.append("%s=%s" % (k, fname(v)))
        elif isinstance(v, (list, tuple)) and v and len(v) <= 4 and all(simple(x) for x in v):
            parts.append("%s=%s" % (k, ",".join(str(x)[:16] for x in v)))
    return ("%s(%s)" % (n, ";".join(parts)))[:90]


KNOWN_SAFE = {"Start", "ShowMenu", "Show", "Hide", "ToggleScreen", "Return", "SetVariable", "SetField", "SetDict", "SetScreenVariable",
              "SetLocalVariable", "ToggleVariable", "ToggleField", "ToggleScreenVariable", "ToggleDict", "Preference", "FilePage",
              "FilePageNext", "FilePagePrevious", "FileSave", "FileTakeScreenshot", "NullAction", "Notify", "Play", "Stop", "Queue",
              "SetMixer", "ToggleMute", "SetMute", "ChoiceReturn", "Language", "With", "Jump", "Call", "ShowTransient", "CaptureFocus",
              "ClearFocus", "ToggleFocus", "SetCharacterVolume", "ToggleSetMembership", "AddToSet", "RemoveFromSet",
              "_InputValueAction", "ScreenVariableInputValue", "FieldInputValue", "VariableInputValue", "DictInputValue"}


def known_action(acts):
    return bool(acts) and all(type(a).__name__ in KNOWN_SAFE or type(a).__name__ in DANGER_CLS for a in acts)


def confirm_role(control, screen, scope):
    """识别文字按钮和共用 yes_action / no_action 参数的图片按钮。"""
    yes = flat_actions(scope.get("yes_action"))
    no = flat_actions(scope.get("no_action"))
    if not (yes or no or re.search(r"(?i)confirm|yes_?no", screen)):
        return None
    if control.acts:
        if control.acts == no and control.acts != yes:
            return "no"
        if control.acts == yes:
            return "yes"
    if RE_NO.fullmatch(control.label):
        return "no"
    if RE_YES.fullmatch(control.label):
        return "yes"
    if len(control.acts) == 1 and type(control.acts[0]).__name__ == "Return":
        value = control.acts[0].value
        if value is False or value is True:
            return "yes" if value else "no"
    return "unknown"


def danger_of(acts, screen, mode, depth, nested=0):
    """返回 (原因, 类名) 或 (None, None)。"""
    for a in acts:
        n = type(a).__name__
        if nested < 4 and (n == "Confirm" or n == "Function" or n.endswith("Ask")):
            children = (getattr(a, "yes", None), getattr(a, "action", None), getattr(a, "args", ()))
            wrapped = [x for x in flat_actions(children) if isinstance(x, renpy.ui.Action)]
            r_, c_ = danger_of(wrapped, screen, mode, depth, nested + 1)
            if r_:
                return r_, c_
        if n in DANGER_CLS and DANGER_CLS[n]:
            return DANGER_CLS[n], n
        if mode == "game" and n == "ShowMenu" and getattr(a, "screen", None) == "main_menu":
            return "返回标题", "MainMenu"
        if n == "FileAction" and screen and "load" in screen.lower():
            return "读档", "FileLoad"
        if n.endswith("DisplayAction") or n in ("SetPhysicalSize",):
            return "显示模式（窗口大小）", n
        d = getattr(a, "__dict__", {}) or {}
        field = d.get("field") or d.get("name")
        obj = d.get("object")
        if isinstance(field, str) and obj is not None and type(obj).__name__ == "Preferences":
            if field in ("fullscreen", "physical_size", "renderer", "gl_tearing"):
                return "显示模式", n
            if field in ("afm_enable", "skip_unseen", "skip_after_choices") and mode == "game" and depth == 0:
                return "自动 / 快进开关", n
        names = [fname(a)] if n in ("function", "method", "Curry", "partial") else []
        for k, v in d.items():
            if callable(v) and not isinstance(v, renpy.ui.Action):
                names.append(fname(v))
        for nm in names:
            if RE_DANGER_FN.search(nm or ""):
                return "函数名像退出 / 外部程序（%s）" % nm, n
    return None, None


class Ctl(object):
    __slots__ = ("key", "label", "kind", "rect", "screen", "acts", "adesc", "danger", "dcls", "w", "selected", "group", "arg", "confirm")

    def brief(self):
        return {"label": self.label, "kind": self.kind, "rect": list(self.rect), "screen": self.screen, "action": self.adesc[:160],
                "danger": self.danger}


class State(object):
    __slots__ = ("depth", "main_menu", "menu", "screens", "ctls", "keys", "sel", "replay")

    @property
    def sig(self):
        return (self.depth, self.main_menu, self.replay, frozenset(self.screens - NOISE))

    def name(self):
        s = sorted(self.screens - NOISE)
        return "+".join(s)[:80] or ("(game)" if not self.main_menu else "(none)")


def jaccard(a, b):
    if not a and not b:
        return 1.0
    return len(a & b) / float(len(a | b))


def same(a, b, relaxed=False):
    if a.depth != b.depth or a.main_menu != b.main_menu or a.replay != b.replay:
        return False
    if (a.screens ^ b.screens) - NOISE:
        return False
    return relaxed or jaccard(a.keys, b.keys) >= 0.6


class Abort(Exception):
    pass


# ----------------------------------------------------------------------------------------------------------------
class Crawler(object):
    def __init__(self):
        self.out = out_dir()
        self.touch = "touch" in ENV.get("RENPY_VARIANT", "").replace(",", " ").split()
        try:
            self.touch = self.touch or bool(renpy.exports.variant("touch"))
        except Exception:
            pass
        self.last_attempt = None
        self.tab_shots = {}
        self.seen_screens = set()
        self.t0 = now()
        self.budget = float(ENV.get("PORT_ACCEPT_BUDGET", "420"))
        self.manifest = {}
        self.steps, self.fails, self.warns, self.screens_rec = [], [], [], {}
        self.nshot = 0
        self.gen = None
        self.done = False
        self.mode = "boot"
        self.visited = set()
        self.clicks = 0
        self.ingame_done = False
        self.ingame_result = {}
        self.title = None
        self.title_bgm = None
        self.title_bgm_family = set()
        self.root = None
        self.exc = None
        self.mainmenu_path = None
        self.load_path = None
        self.ui_save = None
        self.cat_found = {}
        self.phase = "boot"
        self.recover_n = 0
        self.shots_per_state = {}
        self.pending = None

    # ---------------- 基础 ----------------
    def W(self):
        return renpy.config.screen_width

    def H(self):
        return renpy.config.screen_height

    def left(self):
        return self.budget - (now() - self.t0)

    def fail(self, msg, **kw):
        if msg not in self.fails:
            self.fails.append(msg)
            log("FAIL", msg)
        self.step("assert", outcome="FAIL", detail=msg, **kw)

    def warn(self, msg):
        if msg not in self.warns:
            self.warns.append(msg)
            log("WARN", msg)

    def step(self, action, ctl=None, outcome="", detail="", shot=None, state=None, **kw):
        st = {"i": len(self.steps) + 1, "t": round(now() - self.t0, 1), "phase": self.phase, "action": action, "outcome": outcome}
        if state is not None:
            st["screens"] = sorted(state.screens - NOISE)
            st["ctx"] = state.depth
            st["main_menu"] = state.main_menu
        if ctl is not None:
            st["control"] = ctl.brief() if isinstance(ctl, Ctl) else ctl
        if detail:
            st["detail"] = detail
        if shot:
            st["shot"] = shot
        st.update(kw)
        self.steps.append(st)
        if outcome not in ("", "ok"):
            log("#%d %s %s -> %s %s" % (st["i"], action, (ctl.label or ctl.adesc)[:40] if isinstance(ctl, Ctl) else "", outcome, str(detail)[:120]))
        if len(self.steps) % 5 == 0:
            self.write_report(partial=True)
        return st

    def shot(self, tag):
        self.nshot += 1
        name = "%03d_%s.png" % (self.nshot, re.sub(r"[^\w\-+.]+", "_", tag)[:60])
        try:
            renpy.game.interface.save_screenshot(os.path.join(self.out, "shots", name))
        except Exception as e:
            log("shot failed", e)
            return None
        return name

    def write_report(self, partial=False, result=None):
        rep = {
            "project": os.path.basename(os.path.normpath(renpy.config.basedir)),
            "name": str(getattr(renpy.config, "name", "")), "version": str(getattr(renpy.config, "version", "")),
            "variant": "touch" if self.touch else "desktop", "renpy_variant": ENV.get("RENPY_VARIANT", ""),
            "result": result or ("RUNNING" if partial else "?"),
            "elapsed": round(now() - self.t0, 1), "clicks": self.clicks,
            "fails": self.fails, "warns": self.warns,
            "title": {"reached": self.title is not None, "screens": sorted(self.title.screens - NOISE) if self.title else [],
                      "controls": len(self.title.ctls) if self.title else 0, "bgm": self.title_bgm},
            "ingame": self.ingame_result, "menus_found": self.cat_found,
            "screens": self.screens_rec, "guards": {"quit_intercepted": _guard["quit"], "urls": _guard["url"], "fullscreen_attempts": _guard["fullscreen"]},
            "manifest": self.manifest, "last_attempt": self.last_attempt, "steps": self.steps,
        }
        try:
            tmp = os.path.join(self.out, "accept_report.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
            os.replace(tmp, os.path.join(self.out, "accept_report.json"))
        except Exception:
            traceback.print_exc()

    # ---------------- 观察 ----------------
    def screens_now(self):
        names = set()
        try:
            sl = renpy.game.context().scene_lists
            for layer, lst in sl.layers.items():
                for sle in lst:
                    if getattr(sle.displayable, "phase", None) in (3, 4):   # renpy/display/screen.py：HIDE / OLD
                        continue
                    n = getattr(sle.displayable, "screen_name", None)
                    if n:
                        n = n[0] if isinstance(n, tuple) else n
                        if not str(n).startswith("_"):
                            names.add(str(n))
        except Exception:
            pass
        return names

    def raw_controls(self):
        out = []
        W, H = self.W(), self.H()
        for f in list(renpy.display.focus.focus_list):
            if f.x is None or not f.w or not f.h:
                continue
            w = f.widget
            x0, y0 = max(0, int(f.x)), max(0, int(f.y))
            x1, y1 = min(W, int(f.x + f.w)), min(H, int(f.y + f.h))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            c = Ctl()
            c.w, c.arg = w, f.arg
            c.rect = (x0, y0, x1 - x0, y1 - y0)
            if isinstance(w, renpy.display.behavior.Button):
                c.kind = "button"
            elif isinstance(w, renpy.display.behavior.Bar):
                c.kind = "bar"
            elif isinstance(w, renpy.display.behavior.Input):
                c.kind = "input"
            else:
                c.kind = type(w).__name__.lower()
            sn = getattr(f.screen, "screen_name", None)
            c.screen = str(sn[0] if isinstance(sn, tuple) else sn) if sn else ""
            c.acts = flat_actions(getattr(w, "action", None) or getattr(w, "clicked", None)) if c.kind == "button" else []
            c.adesc = " + ".join(adesc1(a) for a in c.acts)
            lab = ""
            try:
                lab = w._tts_all(True) or ""
            except Exception:
                try:
                    lab = w._tts_all() or ""
                except Exception:
                    lab = ""
            if not lab:
                try:
                    lab = renpy.display.behavior.alt(getattr(w, "action", None)) or ""
                except Exception:
                    lab = ""
            c.label = re.sub(r"\s+", " ", str(lab)).strip()[:40]
            scope = getattr(f.screen, "scope", None) or {}
            c.confirm = confirm_role(c, c.screen, scope) if c.kind == "button" else None
            try:
                c.selected = bool(w.is_selected()) if c.kind == "button" else False
            except Exception:
                c.selected = False
            c.key = "%s|%s|%d,%d,%d,%d|%s" % (c.screen, c.kind, x0 // 4, y0 // 4, (x1 - x0) // 4, (y1 - y0) // 4, c.adesc[:120])
            c.group = "%s|%s|%dx%d|%s" % (c.screen, c.kind, (x1 - x0) // 4, (y1 - y0) // 4, "+".join(type(a).__name__ for a in c.acts)
                                          + "/" + "+".join(fname(getattr(a, "callable", a)) for a in c.acts if type(a).__name__ in ("Function", "function", "Curry")))
            c.danger, c.dcls = (None, None)
            out.append(c)
        out.sort(key=lambda c: (c.rect[1] // 8, c.rect[0]))
        return out

    def state_now(self, depth_hint=0):
        s = State()
        s.depth = len(renpy.game.contexts)
        s.main_menu = bool(getattr(renpy.store, "main_menu", False))
        s.replay = bool(getattr(renpy.store, "_in_replay", None))
        try:
            s.menu = bool(renpy.game.context()._menu)
        except Exception:
            s.menu = False
        s.screens = self.screens_now()
        s.ctls = self.raw_controls()
        for c in s.ctls:
            c.danger, c.dcls = danger_of(c.acts, c.screen, self.mode, depth_hint)
            if self.mode == "game" and not c.danger and c.confirm is None and RE_TITLE_RETURN.search(c.label):
                c.danger, c.dcls = "返回标题", "MainMenu"
            if c.confirm in ("yes", "unknown") and not c.danger:
                c.danger, c.dcls = "确认框只试明确的取消按钮", "confirmation"
            for pat in self.manifest.get("skip", []):
                try:
                    if re.search(pat, c.label + " " + c.adesc):
                        c.danger, c.dcls = "清单 skip", "manifest"
                except re.error:
                    pass
        s.keys = frozenset(c.key for c in s.ctls)
        s.sel = frozenset(c.key for c in s.ctls if c.selected)
        return s

    def grid(self):
        """当前画面的稀疏采样（96×54 个点），用来判断「点了以后画面有没有变」。"""
        try:
            surf = renpy.display.draw.screenshot(renpy.game.interface.surftree)
            w, h = surf.get_size()
            out = bytearray()
            for j in range(54):
                y = min(h - 1, int((j + 0.5) * h / 54))
                for i in range(96):
                    px = surf.get_at((min(w - 1, int((i + 0.5) * w / 96)), y))
                    out.append(px[0] >> 3)
                    out.append(px[1] >> 3)
                    out.append(px[2] >> 3)
            return bytes(out)
        except Exception:
            return None

    @staticmethod
    def gdiff(a, b):
        if not a or not b or len(a) != len(b):
            return 0.0
        n = 0
        for i in range(0, len(a), 3):
            if abs(a[i] - b[i]) > 1 or abs(a[i + 1] - b[i + 1]) > 1 or abs(a[i + 2] - b[i + 2]) > 1:
                n += 1
        return n / float(len(a) // 3)

    def focus_at(self, x, y):
        try:
            return renpy.display.render.focus_at_point(x, y)
        except Exception:
            return None

    def neutral(self):
        W, H = self.W(), self.H()
        for fx, fy in ((0.5, 0.42), (0.5, 0.25), (0.3, 0.3), (0.7, 0.3), (0.5, 0.6), (0.2, 0.5), (0.8, 0.5), (0.06, 0.06), (0.94, 0.06), (0.5, 0.92)):
            x, y = int(W * fx), int(H * fy)
            f = self.focus_at(x, y)
            if f is None or f.x is None:
                return (x, y)
        return None

    def point_of(self, c):
        x, y, w, h = c.rect
        for fx, fy in ((0.5, 0.5), (0.3, 0.5), (0.7, 0.5), (0.5, 0.3), (0.5, 0.7), (0.2, 0.2), (0.8, 0.8), (0.2, 0.8), (0.8, 0.2), (0.1, 0.5), (0.9, 0.5)):
            px, py = int(x + w * fx), int(y + h * fy)
            f = self.focus_at(px, py)
            if f is not None and f.widget is c.w:
                return (px, py)
        return None

    # ---------------- 等待（生成器：每 yield 一次 = 一个 PERIODIC，50 ms）----------------
    def sleep(self, sec):
        t = now()
        while now() - t < sec:
            yield

    def settle(self, tmin=0.35, tmax=4.5, need_ctl=False, depth_hint=0):
        t0 = now()
        last, since = None, now()
        while True:
            yield
            try:
                k = (len(renpy.game.contexts), frozenset(self.screens_now()),
                     frozenset((type(f.widget).__name__, int(f.x or 0) // 4, int(f.y or 0) // 4, int(f.w or 0) // 4) for f in renpy.display.focus.focus_list if f.x is not None))
            except Exception:
                k = None
            if k != last:
                last, since = k, now()
            t = now() - t0
            trans = False
            try:
                trans = bool(renpy.game.interface.ongoing_transition)
            except Exception:
                pass
            has = bool(k and k[2])
            if t >= tmin and now() - since >= 0.4 and not trans and (has or not need_ctl):
                break
            if t >= tmax:
                break
        return self.state_now(depth_hint)

    # ---------------- 输入 ----------------
    def mouse_away(self):
        p = self.neutral()
        if p:
            tm.move_mouse(*p)
        return p

    def tap_point(self, x, y, button=1):
        self.clicks += 1
        tm.click_mouse(button, x, y)

    def key(self, k):
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=k, scancode=0, mod=0, unicode="", repeat=False, test=True))
        pygame.event.post(pygame.event.Event(pygame.KEYUP, key=k, scancode=0, mod=0, unicode="", repeat=False, test=True))

    def find(self, key, st=None):
        """按 key 找控件；找不到时退一步：同 screen、同类型、同动作描述且唯一的那个（文字 / 位置变了也认得出）。"""
        ctls = st.ctls if st is not None else self.raw_controls()
        for c in ctls:
            if c.key == key:
                return c
        try:
            scr, kind, _rect, ad = key.split("|", 3)
        except ValueError:
            return None
        if not ad:
            return None
        same_ad = [c for c in ctls if c.screen == scr and c.kind == kind and c.adesc[:120] == ad]
        return same_ad[0] if len(same_ad) == 1 else None

    def click(self, c, X, depth=0, tag="click"):
        """点一个控件，返回 (结论, 新状态, 详情)。结论：opened / page / started / titled / changed / noop / dead / uncertain / unreachable / quit。"""
        if self.left() < 5:
            raise Abort("预算用尽")
        self.mouse_away()
        yield from self.sleep(0.15)
        g0 = self.grid()
        yield from self.sleep(0.25)
        g1 = self.grid()
        noise = self.gdiff(g0, g1)
        fresh = self.find(c.key) or c
        pt = self.point_of(fresh)
        if pt is None:
            self.step(tag, fresh, "unreachable", "焦点表里有、但任何一点都点不到（被别的控件盖住？）", state=X)
            return "unreachable", X, ""
        ran0, quit0 = len(_guard["ran"]), _guard["quit"]
        mm0 = X.main_menu
        # 点击前记录现场：点了崩溃 / 卡死时，报告里能看到最后点的是什么
        self.last_attempt = {"t": round(now() - self.t0, 1), "tag": tag, "screens": sorted(X.screens - NOISE), "control": fresh.brief()}
        if not known_action(fresh.acts):
            self.write_report(partial=True)
        if self.touch:
            self.tap_point(*pt)
        else:
            tm.move_mouse(*pt)
            yield from self.sleep(0.2)
            tm.press_mouse(1)
            tm.release_mouse(1)
            self.clicks += 1
        yield from self.sleep(0.15)
        Y = yield from self.settle(depth_hint=depth)
        if not same(Y, X) and not [c_ for c_ in Y.ctls if c_.kind == "button"]:
            # 控件全没了：多半在转场 / 离开标题的动画里，等控件出来或进了游戏再下结论
            t_ = now()
            while now() - t_ < 8.0:
                yield from self.sleep(0.3)
                Y = self.state_now(depth)
                if [c_ for c_ in Y.ctls if c_.kind == "button"] or (mm0 and not Y.main_menu):
                    break
            Y = yield from self.settle(depth_hint=depth)
        ran = _guard["ran"][ran0:]
        detail = ""
        if _guard["quit"] > quit0:
            out = "quit"
            detail = "这个控件会退出游戏（已拦截，没有真的退出）"
        elif mm0 and not Y.main_menu:
            out = "started"
        elif (not mm0) and Y.main_menu:
            out = "titled"
        elif not same(Y, X):
            if Y.sig != X.sig:
                out = "opened"
                detail = "新界面：%s" % (", ".join(sorted((Y.screens - X.screens) - NOISE)) or "（上下文 %d→%d）" % (X.depth, Y.depth))
            else:
                out = "page"
                detail = "同一界面内换页（控件 %d → %d 个）" % (len(X.ctls), len(Y.ctls))
        else:
            self.mouse_away()
            yield from self.sleep(0.3)
            g2 = self.grid()
            d = self.gdiff(g1, g2)
            if Y.keys != X.keys or Y.sel != X.sel:
                out = "changed"
            elif d > max(0.004, 2.5 * noise + 0.003):
                out = "changed"
            elif noise > 0.02:
                out = "uncertain"
                detail = "背景在动（噪声 %.3f，点击前后差 %.3f），判断不了有没有反应" % (noise, d)
            elif ran:
                out = "noop"
                detail = "动作执行了（%s），但界面、控件、画面都没变化" % "; ".join(ran[-2:])[:120]
            else:
                out = "dead"
                detail = "点击没有触发任何动作"
        return out, Y, detail

    # ---------------- 标题 ----------------
    def wait_title(self, timeout, first=True):
        if not first:
            self.apply_manifest_values("store", renpy.store)
            if self.manifest.get("store"):
                renpy.exports.restart_interaction()
        t0 = now()
        last_click = now()
        stable = None
        pre_clicks = 0
        tscreens = set(self.manifest.get("title_screens", []))
        while now() - t0 < timeout:
            yield
            mm = bool(getattr(renpy.store, "main_menu", False))
            ctls = [c for c in self.raw_controls() if c.kind == "button"]
            scr = self.screens_now()
            is_title = mm or bool(tscreens & scr)
            if is_title and ctls:
                if stable is None:
                    stable = now()
                elif now() - stable > 1.0:
                    st = yield from self.settle(tmin=0.5, tmax=4.0, need_ctl=True)
                    if st.ctls:
                        return st
            else:
                stable = None
            # 还没到标题：像玩家一样点一下跳过 logo / 注意事项（只在没有任何可点控件时点空白处）
            if not is_title and now() - t0 > 6 and now() - last_click > 2.5:
                last_click = now()
                if not ctls:
                    p = self.neutral() or (self.W() // 2, self.H() // 2)
                    self.tap_point(*p)
                    pre_clicks += 1
                elif now() - t0 > 12:
                    # 启动流程里先出了个要点的界面（语言 / 年龄确认…）：点「是 / 确定」样的，否则点第一个
                    st = self.state_now()
                    cands = [c for c in st.ctls if c.kind == "button" and not c.danger]
                    boot_yes = [c for c in st.ctls if c.dcls == "confirmation" and c.confirm == "yes"]
                    pick = next((c for c in cands if RE_YES.search(c.label)), None)
                    if pick is None:
                        pick = (boot_yes or cands or [None])[0]
                    if pick is not None:
                        pt = self.point_of(pick)
                        if pt:
                            self.step("boot-click", pick, "ok", "启动流程里的界面（还没到标题）", shot=self.shot("boot_" + (st.name() or "screen")), state=st)
                            self.tap_point(*pt)
        if first:
            self.step("boot", outcome="info", detail="到标题前点了 %d 次空白处" % pre_clicks)
        return None

    def bgm(self):
        try:
            return renpy.audio.music.get_playing("music")
        except Exception:
            return None

    def bgm_family(self):
        """当前 music 通道「正在放 + 排队 + 循环」的全部文件名（标题曲常是 intro 播一次、再 queue loop 段循环）。"""
        out = set()
        cur = self.bgm()
        if cur:
            out.add(cur)
        try:
            ch = renpy.audio.audio.get_channel("music")
            for f in list(getattr(ch, "loop", []) or []):
                out.add(str(f))
            for q in list(getattr(ch, "queue", []) or []):
                out.add(str(getattr(q, "filename", q)))
        except Exception:
            pass
        return out

    def check_bgm(self, where):
        if not self.title_bgm or self.manifest.get("bgm_check", True) is False:
            return
        fam = self.title_bgm_family or {self.title_bgm}
        t = now()
        cur = self.bgm()
        while cur not in fam and now() - t < 3.0:
            yield
            cur = self.bgm()
        if cur not in fam:
            self.fail("离开「%s」回到标题后 BGM 不对：进来时是 %s（含排队 / 循环段 %s），现在是 %s"
                      % (where, self.title_bgm, ", ".join(sorted(fam - {self.title_bgm})) or "无", cur), shot=self.shot("bgm_" + where))

    # ---------------- 找出路 ----------------
    @staticmethod
    def setfields(acts):
        """SetVariable / SetScreenVariable / SetField / SetLocalVariable 设的 {(类, 字段): 值}。"""
        out = {}
        for a in acts:
            n = type(a).__name__
            if n in ("SetVariable", "SetScreenVariable", "SetField", "SetLocalVariable", "SetDict"):
                d = getattr(a, "__dict__", {}) or {}
                f = d.get("name") or d.get("field") or d.get("key")
                if isinstance(f, str):
                    out[(n, f)] = repr(d.get("value"))[:60]
        return out

    def exit_score(self, c, opener=None):
        if c.confirm == "no":
            return 5
        s = 0
        names = [type(a).__name__ for a in c.acts]
        if NOT_EXIT & set(names):
            return -5
        if isinstance(opener, Ctl) and not ({"ShowMenu", "Show", "Start", "Jump", "Call"} & set(names)):
            # 换页式菜单（同一个 screen 里靠变量切页）：把打开它的那个变量改回别的值的控件，多半就是「返回」
            of, cf = self.setfields(opener.acts), self.setfields(c.acts)
            if any(k in of and of[k] != v for k, v in cf.items()):
                s = 3
        if "Return" in names:
            v = [getattr(a, "value", None) for a in c.acts if type(a).__name__ == "Return"]
            s = 1 if any(x is True for x in v) else 4
        elif "Hide" in names or "ToggleScreen" in names:
            s = 3
        elif "ShowMenu" in names and any("main_menu" in str(getattr(a, "screen", "")) for a in c.acts):
            s = 4
        if RE_EXIT.search(c.label) or RE_EXIT.search(c.adesc):
            s = max(s, 3)
        if RE_NO.search(c.label):
            s = max(s, 5)
        if RE_YES.search(c.label):
            s = min(s, 0) - 1
        return s

    def rel_for(self, T):
        """和 T 比较时是否忽略控件集合：游戏内的对话画面（root）推进一句控件就会变。"""
        return self.mode == "game" and T is self.root

    def at_any(self, cur, targets):
        for T in targets:
            if T is not None and same(cur, T, self.rel_for(T)):
                return T
        return None

    def full_screen_control(self, c):
        return c.rect[2] >= self.W() * 0.9 and c.rect[3] >= self.H() * 0.9

    def leave(self, X, P, where, path, anc=(), known=None, opener=None):
        """从界面 X 回到上一层：到达 P 或 P 的任何祖先（例如游戏菜单里从「存档」点「返回」直接回到对话画面）都算出得去。
        只在 X 上试（试了某个控件跑到别的界面 → 先 goto(path) 回到 X 再试下一个）。顺序：已知出路 → 像出路的按钮
        （Return / Hide / 「返回」「戻る」「×」…）→ 点空白处（CG 查看器）→ 其余不认识的按钮（最多 6 个）；
        桌面再试右键、Esc（记 WARN「只能右键 / Esc」）；触屏不发右键 / Esc。返回 how：'button' / 'tap' / 'rclick' / 'esc' / None。"""
        targets = [P] + list(reversed(list(anc)))
        tried, taps, unknown = set(), 0, 0
        viewer = None
        viewer_taps = max(1, min(60, int(self.manifest.get("viewer_taps", 32))))
        cur = yield from self.settle(tmax=2.5)
        if self.at_any(cur, targets):
            return "button"
        for _ in range(14 + viewer_taps):
            if self.left() < 5:
                raise Abort("预算用尽")
            if not same(cur, X) and viewer is None:
                cur = yield from self.goto(path)
                if cur is None or not same(cur, X):
                    return "lost"
            cands = [c for c in cur.ctls if c.kind == "button" and not c.danger and c.key not in tried]
            scored = sorted(((self.exit_score(c, opener), -i, c) for i, c in enumerate(cands)), key=lambda t: (t[0], t[1]), reverse=True)
            pick = None
            if viewer is not None:
                pick = next((c for c in cands if c.screen == viewer and self.full_screen_control(c)), None)
                if pick is None:
                    break
            if known is not None and known not in tried:
                candidate = self.find(known, cur)
                if candidate in cands:
                    pick = pick or candidate
                else:
                    tried.add(known)
            if pick is None and scored and scored[0][0] > 0:
                pick = scored[0][2]
            if pick is None and any(c.confirm for c in cur.ctls):
                return None
            if pick is None and taps < 2:
                p = self.neutral()
                taps += 1
                if p is not None:
                    self.tap_point(*p)
                    yield from self.sleep(0.2)
                    nxt = yield from self.settle()
                    hit = self.at_any(nxt, targets)
                    self.step("exit-tap", None, "exit" if hit else ("changed" if not same(nxt, cur) else "noop"), "点空白处 (%d,%d)" % p, state=cur)
                    cur = nxt
                    if hit:
                        return "tap"
                    continue
            if pick is None and unknown < 6:
                rest = [t[2] for t in scored if t[0] == 0]
                if rest:
                    pick = rest[0]
                    unknown += 1
            if pick is None:
                break
            out, nxt, detail = yield from self.click(pick, cur, tag="exit-try")
            hit = self.at_any(nxt, targets)
            self.step("exit-try", pick, "exit" if hit else out, detail, state=cur)
            if hit:
                return "button"
            if (viewer_taps > 1 and self.full_screen_control(pick) and not pick.confirm
                    and nxt.sig == cur.sig and out in ("page", "changed")
                    and any(c.screen == pick.screen and self.full_screen_control(c) and not c.danger for c in nxt.ctls)):
                viewer, viewer_taps = pick.screen, viewer_taps - 1
            else:
                tried.add(pick.key)
                if viewer is not None and nxt.sig == cur.sig:
                    cur = nxt
                    break
                viewer = None
            cur = nxt
        # 没有任何按钮 / 轻触能回去
        if not self.touch:
            if not same(cur, X):
                cur = yield from self.goto(path)
                if cur is None or not same(cur, X):
                    return "lost"
            for nm, fn in (("rclick", lambda: self.tap_point(*((self.neutral() or (self.W() // 2, self.H() // 2))), button=3)),
                           ("esc", lambda: self.key(pygame.K_ESCAPE))):
                fn()
                yield from self.sleep(0.2)
                cur = yield from self.settle()
                if self.at_any(cur, targets):
                    self.step(nm, None, "exit", "只有 %s 能离开 %s" % ("右键" if nm == "rclick" else "Esc", where), state=cur)
                    return nm
                if not same(cur, X):
                    break
        return None

    def escape_to(self, T, where):
        """兜底（不算验收内容，步骤记 recover:）：从任何地方回到 T——像出路的按钮 → 右键 / Esc。"""
        tried = set()
        for _ in range(8):
            cur = yield from self.settle(tmax=2.5)
            if same(cur, T, self.rel_for(T)):
                return cur
            cands = [c for c in cur.ctls if c.kind == "button" and not c.danger and c.key not in tried and self.exit_score(c) > 0]
            cands.sort(key=lambda c: -self.exit_score(c))
            if cands:
                tried.add(cands[0].key)
                out, nxt, d = yield from self.click(cands[0], cur, tag="back")
                self.step("back", cands[0], out, d, state=cur)
                continue
            if any(c.confirm for c in cur.ctls):
                return None
            self.recover_n += 1
            ok = False
            for nm in ("rclick", "esc"):
                if nm == "rclick":
                    self.tap_point(*(self.neutral() or (self.W() // 2, self.H() // 2)), button=3)
                else:
                    self.key(pygame.K_ESCAPE)
                yield from self.sleep(0.2)
                nxt = yield from self.settle()
                if not same(nxt, cur):
                    self.step("recover:" + nm, None, "ok", "兜底：用%s离开 %s" % ("右键" if nm == "rclick" else " Esc ", where), state=cur)
                    ok = True
                    break
            if not ok:
                break
        cur = yield from self.settle(tmax=2.0)
        return cur if same(cur, T, self.rel_for(T)) else None

    def restart_to_title(self, why):
        self.step("recover:full_restart", None, "ok", why)
        self.recover_n += 1
        self.pending = "restart"
        yield
        st = yield from self.wait_title(60, first=False)
        if st is None:
            self.fail("重启后回不到标题（%s）" % why)
            raise Abort("回不到标题")
        return st

    # ---------------- 走到某个状态 ----------------
    def to_root(self):
        cur = yield from self.settle(tmax=3.0)
        if same(cur, self.root, self.rel_for(self.root)):
            return cur
        cur = yield from self.escape_to(self.root, cur.name())
        if cur is not None:
            return cur
        if self.mode == "title":
            cur = yield from self.restart_to_title("回不到标题首页")
            if not same(cur, self.root):
                self.root = cur      # 标题换了样子（比如通关后多了入口）：以新的为准
            return cur
        return None

    def goto(self, path):
        cur = yield from self.to_root()
        if cur is None:
            return None
        for key in path:
            if key == "<rclick>":
                self.tap_point(*(self.neutral() or (self.W() // 2, self.H() // 2)), button=3)
                yield from self.sleep(0.2)
                cur = yield from self.settle()
                continue
            if key == "<esc>":
                self.key(pygame.K_ESCAPE)
                yield from self.sleep(0.2)
                cur = yield from self.settle()
                continue
            if key.startswith("<api:"):
                self.pending = ("showmenu", key[5:-1])
                yield
                cur = yield from self.settle()
                continue
            c = self.find(key, cur)
            if c is None:
                return None
            out, cur, _d = yield from self.click(c, cur, tag="goto")
            if out in ("unreachable",):
                return None
        return cur

    # ---------------- 逐界面探索 ----------------
    def rec_screen(self, X, opener, parent):
        nm = "%s:%s" % (self.mode, X.name())
        r = self.screens_rec.setdefault(nm, {"opened_by": [], "shots": [], "exit": None, "controls": len(X.ctls), "mode": self.mode})
        if opener is not None:
            ob = (opener.label or opener.adesc)[:60] if isinstance(opener, Ctl) else str(opener)
            if ob not in r["opened_by"]:
                r["opened_by"].append(ob)
        return r

    def visit(self, X, P, path, depth, opener=None, page=False, anc=()):
        """X = 刚到的状态；P = 上一层；anc = P 之上的祖先（root 在最前）；path = 从 root 点到 X 的控件 key 序列；
        depth = 离 root 隔了几层界面（同界面换页不算）。"""
        nm = X.name()
        sid = (X.sig, X.keys)
        rec = self.rec_screen(X, opener, P)
        first = sid not in self.visited
        self.visited.add(sid)
        for n_ in X.screens - NOISE:
            self.seen_screens.add((self.mode, n_))
        up = [P] + list(reversed(list(anc))) if P is not None else []
        if first:
            s = self.shot(("%s_%s" % (self.mode, nm)) + ("_page" if page else ""))
            if s:
                rec["shots"].append(s)
            self.step("arrive", opener, "ok", "到达 %s%s（%d 个控件）" % (nm, "（换页）" if page else "", len(X.ctls)), shot=s, state=X)
            cats = self.categorize(X, opener)
            if cats:
                rec.setdefault("category", cats)
        known_exit = None
        maxd = int(self.manifest.get("max_depth", 2))
        per_group = int(self.manifest.get("max_per_group", 3))
        max_ctl = int(self.manifest.get("max_controls", 28))
        child_anc = (list(anc) + [P]) if P is not None else []
        if first and depth < maxd:
            order = [c for c in X.ctls if c.kind == "button"]
            groups, n = {}, 0
            gsize = {}
            for c0 in order:
                gsize[c0.group] = gsize.get(c0.group, 0) + 1
            skipped_groups = {}
            for c0 in order:
                if self.left() < 20 or (not self.ingame_done and self.mode == "title" and now() - self.t0 > self.budget * 0.5 and depth > 0):
                    self.warn("预算不够，「%s」里还有控件没点完" % nm)
                    break
                if c0.danger:
                    self.note_danger(c0, path, X)
                    self.step("skip", c0, "skipped", "不点：%s" % c0.danger, state=X)
                    continue
                score = self.exit_score(c0, opener)
                if P is not None and (score >= 3 or self.full_screen_control(c0)):
                    if score > 0 and (known_exit is None or score > known_exit[0]):
                        known_exit = (score, c0.key)
                    continue      # 出路留到最后点
                tgt = [str(getattr(a, "screen", "")) for a in c0.acts if type(a).__name__ in ("ShowMenu", "Show", "ShowTransient")]
                if c0.selected and tgt and all(t in X.screens for t in tgt):
                    continue      # 导航栏里「当前界面」那一项
                if depth > 0 and tgt and all(t and (self.mode, t) in self.seen_screens for t in tgt):
                    continue      # 侧栏里通往已经看过的界面的按钮：不再绕一圈（导航本身在第一次打开时验过）
                if self.ingame_done and depth > 0 and any(type(a).__name__ == "Start" for a in c0.acts):
                    self.step("skip", c0, "skipped", "进游戏已经验过（侧栏里的「开始」）", state=X)
                    continue
                g = groups.get(c0.group, 0)
                if depth > 0 and gsize.get(c0.group, 0) > 8 and g >= per_group:
                    skipped_groups[c0.group] = skipped_groups.get(c0.group, 0) + 1
                    continue
                if n >= max_ctl:
                    self.warn("「%s」控件太多，只点了前 %d 个" % (nm, max_ctl))
                    break
                groups[c0.group] = g + 1
                n += 1
                cur = yield from self.settle(tmax=2.5, depth_hint=depth)
                if not same(cur, X, self.mode == "game" and P is None):
                    cur = yield from self.goto(path)
                    if cur is None or not same(cur, X, self.mode == "game" and P is None):
                        self.warn("回不到「%s」，里面剩下的控件没点" % nm)
                        break
                c = self.find(c0.key, cur)
                if c is None:
                    continue
                saves0 = self.saves()
                out, Y, detail = yield from self.click(c, cur, depth)
                if depth == 0 and self.mode == "title" and out in ("opened", "page") and self.is_start(c):
                    deadline = now() + min(float(self.manifest.get("start_wait", 12)), self.left())
                    while Y.main_menu and not same(Y, cur) and now() < deadline:
                        yield from self.sleep(0.2)
                        Y = self.state_now(depth)
                    if not Y.main_menu:
                        out, detail = "started", "等候标题过场结束后进入游戏"
                    else:
                        Y = yield from self.settle(depth_hint=depth)
                        if not Y.main_menu:
                            out, detail = "started", "等候标题过场结束后进入游戏"
                        elif same(Y, cur):
                            out, detail = "noop", "过场结束后仍在标题"
                st = self.step("click", c, out, detail, state=cur)
                new_saves = self.saves() - saves0
                if new_saves and self.mode == "game":
                    st["saved"] = sorted(new_saves)
                    if self.ui_save is None:
                        self.ui_save = {"slot": sorted(new_saves)[0], "stmt": str(self.stmt()), "path": list(path), "screen": nm}
                if out == "started":
                    yield from self.ingame(c, path)
                    continue
                if out == "titled":
                    self.warn("点「%s」直接回到了标题" % (c.label or c.adesc)[:40])
                    if self.mode == "game":
                        raise Abort("游戏内点到了回标题的控件")
                    continue
                if out == "quit":
                    self.warn("「%s」里的「%s」会退出游戏（没有被识别成 Quit 动作，靠拦截才没退）" % (nm, (c.label or c.adesc)[:40]))
                    if self.mode == "title":
                        yield from self.restart_to_title("点了会退出游戏的控件（已拦截），重启回标题")
                    continue
                if out in ("noop", "dead", "uncertain", "unreachable"):
                    lab = "「%s」里的控件「%s」（%s）" % (nm, c.label[:24], c.adesc[:60])
                    allow = any(re.search(p_, c.label + " " + c.adesc) for p_ in self.manifest.get("allow_noop", []))
                    if out == "noop" and self.mode == "title" and depth == 0 and not allow:
                        self.fail("标题上的%s点了没反应：%s" % (lab, detail), shot=self.shot("noop_" + nm))
                    elif out == "dead" and self.mode == "title" and depth == 0 and not allow:
                        self.fail("标题上的%s点了没有触发任何动作：%s" % (lab, detail), shot=self.shot("dead_" + nm))
                    elif out in ("noop", "dead", "unreachable") and not allow and not c.selected:
                        self.warn("%s点了没反应（%s）" % (lab, out))
                    continue
                if out == "changed":
                    if depth >= 1 and self.tab_shots.get(nm, 0) < 6 and (Y.sel != cur.sel or Y.keys != cur.keys):
                        self.tab_shots[nm] = self.tab_shots.get(nm, 0) + 1
                        st["shot"] = self.shot("%s_%s_tab" % (self.mode, nm))
                        if st["shot"]:
                            rec["shots"].append(st["shot"])
                    continue
                # opened / page：到了别处
                if up and self.at_any(Y, up):
                    known_exit = known_exit or (0, c.key)
                    rec["exit"] = rec["exit"] or {"how": "button", "control": c.brief()}
                    continue
                ysid = (Y.sig, Y.keys)
                if ysid in self.visited:
                    st["detail"] = (detail + "；到了已经看过的界面").strip("；")
                    continue
                is_page = out == "page"
                if is_page and depth > 0:
                    st["shot"] = self.shot("%s_%s_tab" % (self.mode, nm))
                    if st["shot"]:
                        rec["shots"].append(st["shot"])
                    self.visited.add(ysid)
                    back = [k for k in cur.sel if k in Y.keys and k != c.key]
                    for k in back[:2]:
                        cb = self.find(k, Y)
                        if cb is None:
                            continue
                        o2, Y2, _d2 = yield from self.click(cb, Y, depth, tag="tab-back")
                        self.step("tab-back", cb, "exit" if same(Y2, cur) else o2, "点回原来的页签", state=Y)
                        if same(Y2, cur):
                            break
                        Y = Y2
                    continue
                # 同一层的「兄弟」界面（游戏菜单侧栏：从「履历」点「存档」，tag menu 换掉了原界面、上下文没变）不算更深一层
                sib = depth > 0 and Y.depth == cur.depth and Y.main_menu == cur.main_menu and not ((Y.screens & cur.screens) - NOISE)
                yield from self.visit(Y, cur, path + [c.key], depth + (0 if (is_page or sib) else 1), opener=c, page=is_page, anc=child_anc)
            for g_, k_ in skipped_groups.items():
                self.step("sample", None, "skipped", "同形状控件 %d 个只抽点了 %d 个（%s），其余 %d 个没点" % (gsize[g_], per_group, g_[:70], k_), state=X)
        elif first and depth >= maxd:
            for c0 in X.ctls:
                if c0.danger:
                    self.note_danger(c0, path, X)
        # 离开 X 回上一层
        if P is None:
            return
        how = yield from self.leave(X, P, nm, path, anc, known=known_exit[1] if known_exit else None, opener=opener)
        if how in ("button", "tap"):
            rec["exit"] = rec["exit"] if (rec["exit"] and rec["exit"].get("how") in ("button", "tap")) else {"how": how}
            rec["touch_exit"] = True
        elif how == "lost":
            if not rec.get("exit"):
                rec["exit"] = {"how": "lost"}
            self.warn("找「%s」的出路时导航回不到它（爬行器自己的限制），出路没验完" % nm)
            yield from self.to_root()
        elif how in ("rclick", "esc"):
            rec["exit"] = {"how": how}
            rec["touch_exit"] = False
            self.warn("「%s」没有任何按钮 / 点空白处能离开，只能用%s（触屏上退不出来）" % (nm, "右键" if how == "rclick" else " Esc "))
        else:
            rec["exit"] = {"how": None}
            rec["touch_exit"] = False
            s = self.shot("stuck_" + nm)
            if self.touch:
                self.fail("触屏无法退出 %s（所有控件和点空白处都试过，回不到上一层）" % nm, shot=s)
            else:
                self.fail("无法退出 %s（按钮、点空白处、右键、Esc 都回不到上一层）" % nm, shot=s)
            back = yield from self.escape_to(P, nm)
            if back is None:
                yield from self.to_root()
        if self.mode == "title" and self.title is not None and X.sig != self.title.sig:
            cur = yield from self.settle(tmax=1.5)
            if same(cur, self.title):
                yield from self.check_bgm(nm)

    def note_danger(self, c, path, X):
        if c.dcls == "MainMenu" and self.mode == "game" and self.mainmenu_path is None:
            self.mainmenu_path = (list(path), c.key)
        if c.dcls in ("FileLoad", "QuickLoad") and self.mode == "game" and self.load_path is None:
            self.load_path = (list(path), c.key)

    def categorize(self, X, opener):
        text = " ".join(sorted(X.screens - NOISE))
        if isinstance(opener, Ctl):
            text += " " + opener.label + " " + opener.adesc
        cats = [k for k, rx in CATS if rx.search(text)]
        if self.mode == "game":
            for k in cats:
                self.cat_found.setdefault(k, X.name())
        return cats

    def saves(self):
        try:
            return set(renpy.loadsave.location.list()) if renpy.loadsave.location else set()
        except Exception:
            return set()

    # ---------------- 游戏内 ----------------
    def stmt(self):
        """游戏本体（最底层上下文）当前的语句名；在游戏菜单（新上下文）里调用也是对话那一句。"""
        try:
            return renpy.game.contexts[0].current
        except Exception:
            return None

    def advance(self, n, limit=90.0):
        t0 = now()
        got, last, stall = 0, self.stmt(), 0
        while got < n and now() - t0 < limit and self.left() > 5:
            if bool(getattr(renpy.store, "main_menu", False)):
                return got
            st = self.state_now()
            inputs = [c for c in st.ctls if c.kind == "input"]
            choice = [c for c in st.ctls if c.kind == "button" and any(type(a).__name__ == "ChoiceReturn" for a in c.acts)]
            if inputs:
                self.key(pygame.K_RETURN)
                self.step("key:enter", None, "ok", "文本输入框：回车用默认值", state=st)
            elif choice and stall >= 1:
                pt = self.point_of(choice[0])
                if pt:
                    self.step("choice", choice[0], "ok", "选第一个选项", state=st)
                    self.tap_point(*pt)
            elif stall >= 6:
                cands = [c for c in st.ctls if c.kind == "button" and not c.danger and (RE_YES.search(c.label) or any(type(a).__name__ == "Return" for a in c.acts))]
                if cands:
                    pt = self.point_of(cands[0])
                    if pt:
                        self.step("click", cands[0], "ok", "推进卡住，点了一个像「确定」的控件", state=st)
                        self.tap_point(*pt)
                stall = 2
            else:
                p = self.neutral() or (self.W() // 2, int(self.H() * 0.4))
                self.tap_point(*p)
            yield from self.sleep(0.45)
            cur = self.stmt()
            if cur != last:
                got += 1
                last, stall = cur, 0
            else:
                stall += 1
        return got

    def ingame(self, start_ctl, start_path):
        if self.ingame_done:
            # 又点到一个能进游戏的入口（比如章节选择）：推进两句就回标题
            self.step("start-again", start_ctl, "started", "另一个进游戏的入口：推进 2 句后回标题")
            old = (self.mode, self.root, self.phase)
            self.mode, self.phase = "game", "ingame2"
            got = yield from self.advance(2, 40)
            if got < 1:
                self.fail("从「%s」进游戏后点击无法推进" % ((start_ctl.label or start_ctl.adesc)[:40] if start_ctl else "?"), shot=self.shot("stuck_game2"))
            self.mode, self.root, self.phase = old
            yield from self.restart_to_title("第二个入口验完，回标题")
            return
        self.ingame_done = True
        old_root = self.root
        self.mode, self.phase = "game", "ingame"
        res = self.ingame_result
        res["start_control"] = start_ctl.brief() if isinstance(start_ctl, Ctl) else None
        n = int(self.manifest.get("advance", ENV.get("PORT_ACCEPT_ADVANCE", "5")))
        try:
            yield from self.sleep(0.5)
            got = yield from self.advance(n)
            res["advanced"] = got
            base = yield from self.settle(tmax=4.0)
            s = self.shot("ingame")
            self.step("advance", None, "ok" if got >= n else "FAIL", "真实点击推进了 %d / %d 句" % (got, n), shot=s, state=base)
            if base.main_menu:
                self.fail("进游戏后推进 %d 句就回到了标题" % got)
                return
            if got < min(n, 2):
                self.fail("进游戏后点击无法推进（%d 秒内只前进了 %d 句）" % (90, got), shot=s)
                return
            self.root = base
            res["stmt_at_menu"] = str(self.stmt())
            # 1) API 存读档往返：当前语句名存下 → 推进 2 句 → 读回 → 语句名应相同
            yield from self.api_roundtrip(res)
            base = yield from self.settle(tmax=4.0)
            self.root = base
            res["stmt_at_menu"] = str(self.stmt())
            # 2) 游戏内控件（快捷栏）→ 各菜单的开 / 关
            res["controls"] = [c.brief() for c in base.ctls]
            if self.touch and not [c for c in base.ctls if c.kind == "button" and not c.danger]:
                yield from self.sleep(1.0)
                base = yield from self.settle(tmax=3.0)
                self.root = base
            self.visited.add((base.sig, base.keys))
            click_unknown = self.manifest.get("ingame_click_unknown", True)
            for c0 in [c for c in base.ctls if c.kind == "button"]:
                if self.left() < 40:
                    self.warn("预算不够，游戏内还有控件没点")
                    break
                text = c0.label + " " + c0.adesc
                cat = next((k for k, rx in CATS if rx.search(text)), None)
                if c0.danger:
                    self.note_danger(c0, [], base)
                    self.step("skip", c0, "skipped", "不点：%s" % c0.danger, state=base)
                    continue
                if cat is None and (RE_NOTMENU.search(text) or not click_unknown):
                    self.step("skip", c0, "skipped", "不像菜单入口（自动 / 快进 / 隐藏类），不点", state=base)
                    continue
                cur = yield from self.to_root()
                if cur is None:
                    self.fail("游戏内菜单关不掉，回不到对话画面", shot=self.shot("stuck_game"))
                    return
                c = self.find(c0.key, cur)
                if c is None:
                    continue
                st0 = self.stmt()
                saves0 = self.saves()
                out, Y, detail = yield from self.click(c, cur, 0)
                st_ = self.step("click", c, out, detail, state=cur)
                new_saves = self.saves() - saves0
                if new_saves:
                    st_["saved"] = sorted(new_saves)
                    if self.ui_save is None:
                        self.ui_save = {"slot": sorted(new_saves)[0], "stmt": str(self.stmt()), "path": [], "screen": "(game)"}
                if out == "titled":
                    self.warn("游戏内的「%s」直接回到标题（没有确认）" % (c.label or c.adesc)[:40])
                    return
                if out in ("opened", "page") and not same(Y, self.root, True):
                    yield from self.visit(Y, self.root, [c.key], 1, opener=c)
                elif out in ("changed", "noop", "dead", "uncertain"):
                    # 不是菜单：可能是自动 / 快进之类，点回去并把推进方式复位
                    if self.stmt() != st0 or renpy.config.skipping or getattr(renpy.game.preferences, "afm_enable", False):
                        c2 = self.find(c.key)
                        if c2 is not None:
                            pt = self.point_of(c2)
                            if pt:
                                self.tap_point(*pt)
                        renpy.config.skipping = None
                        try:
                            renpy.game.preferences.afm_enable = False
                        except Exception:
                            pass
                        yield from self.sleep(0.4)
                        self.root = yield from self.settle(tmax=3.0)
            # 3) 桌面：右键菜单
            if not self.touch and self.left() > 40:
                cur = yield from self.to_root()
                if cur is not None:
                    self.tap_point(*(self.neutral() or (self.W() // 2, self.H() // 2)), button=3)
                    yield from self.sleep(0.2)
                    Y = yield from self.settle()
                    if not same(Y, self.root, True):
                        self.step("rclick", None, "opened", "右键打开：%s" % Y.name(), state=cur)
                        if (Y.sig, Y.keys) not in self.visited:
                            yield from self.visit(Y, self.root, ["<rclick>"], 1, opener="右键")
                        else:
                            yield from self.to_root()
                    else:
                        self.step("rclick", None, "noop", "右键没有打开菜单", state=cur)
                cur = yield from self.to_root()
                if cur is not None and self.left() > 30:
                    self.key(pygame.K_ESCAPE)
                    yield from self.sleep(0.2)
                    Y = yield from self.settle()
                    if not same(Y, self.root, True):
                        self.step("esc", None, "opened", "Esc 打开：%s" % Y.name(), state=cur)
                        if (Y.sig, Y.keys) not in self.visited:
                            yield from self.visit(Y, self.root, ["<esc>"], 1, opener="Esc")
                        else:
                            yield from self.to_root()
                    else:
                        self.step("esc", None, "noop", "Esc 没有打开菜单", state=cur)
            # 4) 四个菜单找到了几个
            missing = [k for k in ("save", "load", "prefs", "history") if k not in self.cat_found]
            res["menus_missing"] = missing
            opened_any = any(r for nm_, r in self.screens_rec.items() if r.get("mode") == "game")
            if self.touch and not self.cat_found and not opened_any:
                self.fail("触屏下游戏内打不开任何菜单（画面上没有能打开存档 / 设置 / 履历的控件）", shot=self.shot("ingame_nomenu"))
            elif missing:
                self.warn("游戏内没找到这些菜单的入口：%s（%s）" % ("、".join(missing), "触屏：只看画面上的控件" if self.touch else "快捷栏 + 右键菜单"))
            # 5) 界面存读档往返（尽力）
            if self.left() > 30:
                yield from self.ui_roundtrip(res)
        except Abort as e:
            self.warn("游戏内验收提前结束：%s" % e)
        finally:
            self.mode, self.phase = "title", "title"
        # 6) 回标题
        yield from self.back_to_title(res)
        self.root = old_root
        cur = yield from self.settle(tmax=4.0, need_ctl=True)
        if not same(cur, self.root):
            cur2 = yield from self.wait_title(40, first=False)
            if cur2 is not None and not same(cur2, self.root):
                self.root = cur2
        yield from self.check_bgm("游戏")

    def api_roundtrip(self, res):
        rt = res.setdefault("roundtrip_api", {})
        slot = "_port_accept_api"
        try:
            cur = self.stmt()
            rt["saved_stmt"] = str(cur)
            renpy.loadsave.save(slot)
            rt["saved"] = bool(renpy.loadsave.can_load(slot))
            if not rt["saved"]:
                self.fail("存档失败：renpy.save 之后读不到这个档")
                return
        except Exception as e:
            rt["error"] = "%s: %s" % (type(e).__name__, e)
            self.fail("存档抛异常：%s: %s" % (type(e).__name__, str(e)[:200]))
            return
        got = yield from self.advance(2, 40)
        rt["advanced_before_load"] = got
        rt["stmt_before_load"] = str(self.stmt())
        self.pending = ("load", slot)
        yield
        yield from self.sleep(0.6)
        yield from self.settle(tmax=5.0)
        after = self.stmt()
        rt["loaded_stmt"] = str(after)
        rt["ok"] = (after == cur)
        if after != cur:
            self.fail("存读档往返后语句名不一致：存的时候在 %s，读回来在 %s" % (cur, after), shot=self.shot("roundtrip_mismatch"))
        else:
            self.step("api:save-load", None, "ok", "存档 → 推进 %d 句 → 读档，回到同一语句 %s" % (got, cur), shot=self.shot("roundtrip_api"))

    def ui_roundtrip(self, res):
        rt = res.setdefault("roundtrip_ui", {})
        if not self.ui_save:
            rt["skipped"] = "界面上没存出档（存档界面没找到，或槽位控件不是 FileSave / FileAction）"
            self.warn("没能通过界面完成存档（%s），存读档只验了 API 往返" % rt["skipped"])
            return
        if not self.load_path:
            rt["skipped"] = "没找到读档槽位控件（FileLoad / FileAction）"
            self.warn("界面存了档（%s），但没找到能点的读档槽位，界面读档没验" % self.ui_save["slot"])
            return
        path, key = self.load_path
        want = self.ui_save.get("stmt")
        rt["slot"], rt["saved_stmt"] = self.ui_save["slot"], want
        yield from self.advance(1, 20)
        self.root = yield from self.settle(tmax=3.0)
        cur = yield from self.goto(path)
        if cur is None:
            rt["skipped"] = "回不到读档界面"
            self.warn("界面读档没验：回不到读档界面")
            return
        c = self.find(key, cur)
        if c is None:
            want_n = "name=%s;" % self.ui_save["slot"].split("-")[-1]
            loads = [x for x in cur.ctls if x.dcls == "FileLoad"]
            c = next((x for x in loads if want_n in x.adesc + ";"), loads[0] if loads else None)
        if c is None:
            rt["skipped"] = "读档界面里找不到那个槽位"
            self.warn("界面读档没验：读档界面里没有可点的槽位")
            return
        pt = self.point_of(c)
        if pt is None:
            return
        self.tap_point(*pt)
        self.step("ui:load", c, "ok", "点读档槽位", state=cur)
        yield from self.sleep(0.3)
        for _ in range(3):
            Y = yield from self.settle(tmax=4.0)
            if not Y.main_menu and not Y.menu and Y.depth == self.root.depth:
                break
            yes = [x for x in Y.ctls if x.kind == "button" and (x.dcls == "FileLoad" or RE_YES.search(x.label))]
            if not yes:
                break
            pt = self.point_of(yes[0])
            if pt:
                self.step("ui:load-confirm", yes[0], "ok", "确认读档", state=Y)
                self.tap_point(*pt)
            yield from self.sleep(0.4)
        yield from self.sleep(0.6)
        yield from self.settle(tmax=5.0)
        after = str(self.stmt())
        rt["loaded_stmt"] = after
        rt["ok"] = (after == want)
        if after == want:
            self.step("ui:save-load", None, "ok", "界面存档 → 界面读档，回到同一语句", shot=self.shot("roundtrip_ui"))
        else:
            self.warn("界面读档后语句名与存档时不一致（存 %s / 读回 %s）——可能没点到真正的槽位，以 API 往返为准" % (want, after))
        self.root = yield from self.settle(tmax=3.0)

    def back_to_title(self, res):
        self.phase = "back-to-title"
        how = "already" if getattr(renpy.store, "main_menu", False) else None
        if how is None and self.mainmenu_path and self.left() > 15:
            path, key = self.mainmenu_path
            try:
                self.mode = "game"
                cur = yield from self.goto(path)
                c = self.find(key, cur) if cur is not None else None
                if c is not None:
                    pt = self.point_of(c)
                    if pt:
                        self.tap_point(*pt)
                        self.step("click", c, "ok", "点「回标题」", state=cur)
                        for _ in range(3):
                            yield from self.sleep(0.4)
                            Y = yield from self.settle(tmax=4.0)
                            if Y.main_menu:
                                how = "button"
                                break
                            yes = [x for x in Y.ctls if x.kind == "button" and
                                   (x.dcls == "MainMenu" and x.confirm != "no"
                                    or x.confirm == "yes" and x.dcls == "confirmation")]
                            if not yes:
                                break
                            pt = self.point_of(yes[0])
                            if pt:
                                self.step("click", yes[0], "ok", "确认回标题", state=Y)
                                self.tap_point(*pt)
            except Abort:
                pass
            finally:
                self.mode = "title"
        if how is None:
            t = now()
            while not bool(getattr(renpy.store, "main_menu", False)) and now() - t < 6:
                yield
            if bool(getattr(renpy.store, "main_menu", False)):
                how = "button"
        if how is None:
            self.warn("游戏内没找到（或没点成）回标题的入口，用 renpy.full_restart 回的标题")
            self.pending = "restart"
            yield
        res["back_to_title"] = how or "recover:full_restart"
        st = yield from self.wait_title(60, first=False)
        if st is None:
            self.fail("从游戏回不到标题")
            raise Abort("回不到标题")
        self.step("back-to-title", None, "ok", "回到标题（%s）" % res["back_to_title"], shot=self.shot("title_again"), state=st)
        self.phase = "title"

    # ---------------- 主流程 ----------------
    def apply_manifest_values(self, section, target):
        for k, v in (self.manifest.get(section) or {}).items():
            try:
                setattr(target, k, copy.deepcopy(v))
            except Exception as e:
                self.warn("清单 %s.%s 写不进去：%s" % (section, k, e))

    def is_start(self, c):
        pat = self.manifest.get("start")
        rx = re.compile(pat) if pat else RE_START
        return any(type(a).__name__ == "Start" for a in c.acts) or bool(rx.search(c.label + " " + c.adesc))

    def run(self):
        self.phase = "boot"
        try:
            mf = ENV.get("PORT_ACCEPT_MANIFEST") or os.path.join(renpy.config.gamedir, "port_accept.json")
            if os.path.exists(mf):
                with open(mf, encoding="utf-8-sig") as f:
                    self.manifest = json.load(f)
        except Exception as e:
            self.warn("port_accept.json 读不了：%s" % e)
        self.apply_manifest_values("persistent", renpy.game.persistent)
        self.apply_manifest_values("store", renpy.store)
        if self.manifest.get("persistent") or self.manifest.get("store"):
            renpy.exports.restart_interaction()
        tt = float(self.manifest.get("title_timeout", ENV.get("PORT_ACCEPT_TITLE_TIMEOUT", "150")))
        st = yield from self.wait_title(tt)
        if st is None:
            s = self.shot("no_title")
            self.fail("没有标题界面：真实启动 %d 秒内没有进入 main_menu 上下文并出现可点控件（当前界面：%s）"
                      % (tt, ", ".join(sorted(self.screens_now())) or "无"), shot=s)
            return
        self.mode = self.phase = "title"
        yield from self.sleep(1.0)
        st = yield from self.settle(tmin=0.5, tmax=4.0, need_ctl=True)
        self.title = self.root = st
        t = now()
        while self.bgm() is None and now() - t < 2.5:
            yield
        self.title_bgm = self.bgm()
        self.title_bgm_family = self.bgm_family()
        self.step("title", None, "ok", "到达标题：%s，%d 个控件，BGM %s" % (st.name(), len(st.ctls), self.title_bgm), state=st)
        if not st.main_menu:
            self.warn("标题界面不在 main_menu 上下文里（按清单 title_screens 认的）")
        # 「开始游戏」样的控件排最前：保证游戏内验收一定做得到
        st.ctls.sort(key=lambda c: not self.is_start(c))
        try:
            yield from self.visit(st, None, [], 0)
        except Abort as e:
            self.warn("提前结束：%s" % e)
        # 清单里额外要开的界面（不是真实输入，标 api:）
        for name in self.manifest.get("extra_screens", []):
            if self.left() < 20:
                break
            try:
                cur = yield from self.to_root()
                if cur is None:
                    break
                if not renpy.exports.has_screen(name):
                    self.warn("清单 extra_screens 里的 %s 不存在" % name)
                    continue
                self.pending = ("showmenu", name)
                yield
                Y = yield from self.settle()
                self.step("api:ShowMenu", None, "opened" if not same(Y, cur) else "noop", name, state=cur)
                if not same(Y, cur):
                    yield from self.visit(Y, cur, ["<api:%s>" % name], 1, opener="api:ShowMenu(%s)" % name)
            except Abort:
                break
        if not self.ingame_done:
            self.fail("标题上没找到能开始游戏的入口（所有控件点过都没有离开标题）", shot=self.shot("no_start"))

    def tick(self):
        if self.done:
            return
        pend = getattr(self, "pending", None)
        if pend is not None:
            self.pending = None
            if pend == "restart":
                renpy.exports.full_restart()
            elif pend[0] == "load":
                renpy.loadsave.load(pend[1])
            elif pend[0] == "showmenu":
                renpy.display.behavior.run(renpy.store.ShowMenu(pend[1]))
            return
        try:
            if self.gen is None:
                self.gen = self.run()
            if now() - self.t0 > self.budget + 30:
                self.warn("超出时间预算 %d 秒，强制收尾" % self.budget)
                raise StopIteration
            next(self.gen)
        except StopIteration:
            self.finish()
        except CONTROL_EXC:
            raise
        except Exception:
            tb = traceback.format_exc()
            log(tb)
            self.fail("爬行器内部错误（不是游戏的问题，报给工具维护者）：%s" % tb.strip().splitlines()[-1][:200], traceback=tb[-1500:])
            self.finish()

    def on_exception(self, te):
        """游戏抛了异常（Ren'Py 已写 traceback.txt）：记下最后一步、截不了图就算了，FAIL 收尾。"""
        try:
            short = getattr(te, "simple", None) or str(te)
            last = next((s for s in reversed(self.steps) if s.get("action") in ("click", "exit-try", "tap", "goto", "rclick", "choice")), None)
            what = ""
            if last:
                c = last.get("control") or {}
                what = "（最后一步：#%d %s %s）" % (last["i"], last["action"], (c.get("label") or c.get("action") or "")[:50])
            if self.last_attempt:
                c = self.last_attempt.get("control") or {}
                what = "（最后一次点击：%s 里的「%s」%s）" % ("+".join(self.last_attempt.get("screens") or []) or "?", c.get("label") or "", c.get("action", "")[:60])
            lines = [l for l in str(short).strip().splitlines() if l.strip()]
            self.fail("抛异常%s：%s" % (what, (lines[-1] if lines else "?")[:240]), traceback=str(short)[-2500:],
                      shot=self.shot("exception"))
        except Exception:
            traceback.print_exc()
        self.finish()
        return True

    def finish(self):
        if self.done:
            return
        self.done = True
        try:
            tm.reset()
        except Exception:
            pass
        for d, before in (_real.get("user_listing") or {}).items():
            after = _listing(d)
            if after != before:
                ch = sorted(set(k for k in set(after) | set(before) if after.get(k) != before.get(k)))[:5]
                self.fail("验收期间用户存档目录被改动了：%s（%s）" % (d, ", ".join(ch)))
        if self.recover_n:
            self.warn("用了 %d 次兜底手段（右键 / Esc / 重启）才回到上一层，见 steps 里的 recover:" % self.recover_n)
        result = "FAIL" if self.fails else "PASS"
        self.write_report(result=result)
        log("RESULT %s fails=%d warns=%d steps=%d clicks=%d shots=%d elapsed=%.0fs" % (
            result, len(self.fails), len(self.warns), len(self.steps), self.clicks, self.nshot, now() - self.t0))
        for f in self.fails:
            print("SMOKE-FAIL port_accept: " + f)
        sys.stdout.flush()
        _real["quit"](status=1 if self.fails else 0)


CR = None
CONTROL_EXC = ()


def _control_exceptions():
    out = []
    for mod, names in ((renpy.game, ("QuitException", "FullRestartException", "UtterRestartException", "JumpException", "JumpOutException",
                                     "CallException", "RestartContext", "RestartTopContext", "EndReplay", "ParseErrorException")),
                       (renpy.display.core, ("IgnoreEvent", "EndInteraction")), (renpy.display.layout, ("IgnoreLayers",))):
        for n in names:
            c = getattr(mod, n, None)
            if isinstance(c, type) and issubclass(c, BaseException):
                out.append(c)
    return tuple(out)


def install():
    """zz_port_accept.rpy 的 init 999 调用。"""
    global CR, CONTROL_EXC
    if not ACTIVE:
        return
    CONTROL_EXC = _control_exceptions()
    CR = Crawler()
    # ---- 安全网 ----
    _real["quit"] = renpy.exports.quit

    def fake_quit(*a, **k):
        _guard["quit"] += 1
        log("guard: renpy.quit 被调用（已拦截）")
    renpy.exports.quit = fake_quit
    for nm in ("utter_restart", "reload_script"):
        if hasattr(renpy.exports, nm):
            setattr(renpy.exports, nm, lambda *a, **k: log("guard: 拦截重载"))
    import webbrowser

    def fake_open(url, *a, **k):
        _guard["url"].append(str(url)[:200])
        log("guard: 打开网页 / 文件被拦截", url)
        return True
    webbrowser.open = webbrowser.open_new = webbrowser.open_new_tab = fake_open
    if hasattr(os, "startfile"):
        os.startfile = fake_open
    try:
        renpy.exports.launch_editor = lambda *a, **k: True
        renpy.editor.launch_editor = lambda *a, **k: True
    except Exception:
        pass
    # 全屏：读永远是 False，写只记录（窗口在屏幕外，真切全屏会盖住用户桌面）
    try:
        P = renpy.preferences.Preferences

        def _set_fs(self, v):
            if v:
                _guard["fullscreen"] += 1
        P.fullscreen = property(lambda self: False, _set_fs)
    except Exception:
        traceback.print_exc()
    # 记录按钮动作有没有真的被执行
    orig_run = renpy.display.behavior.run

    def run(action, *a, **k):
        if not (a or k) and action is not None:
            try:
                _guard["ran"].append(" + ".join(adesc1(x) for x in flat_actions(action))[:160])
                if len(_guard["ran"]) > 4000:
                    del _guard["ran"][:2000]
            except Exception:
                pass
        return orig_run(action, *a, **k)
    renpy.display.behavior.run = run
    renpy.exports.run = run
    try:
        renpy.config.screenshot_pattern = os.path.join(CR.out, "user_screenshot%04d.png")
    except Exception:
        pass
    prev = renpy.config.exception_handler

    def handler(te):
        return CR.on_exception(te)
    renpy.config.exception_handler = handler
    renpy.config.periodic_callbacks.append(CR.tick)
    log("installed: out=%s touch=%s budget=%ss" % (CR.out, CR.touch, CR.budget))
