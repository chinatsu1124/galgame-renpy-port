r"""统一闸门：交付 / 发布前把一个 Ren'Py 工程从头验一遍。说明书：同目录 README.md

  跑闸门（Windows python；lint 和离屏 GL 冒烟都在 Windows 侧）：
    set RENPY_SDK=C:\path\to\renpy-8.x-sdk
    python port_gate.py <工程目录…> [--skip <步骤>]… [--accept-timeout 秒] [--keep-accept] [--root <闸门记录目录>]
  只核对 / 只算哈希（任何 python3 都能跑；发布脚本用这个）：
    python3 port_gate.py --verify <工程目录…>    # 0 = 有与当前内容哈希匹配的 gate_ok.json；1 = 没有（拒绝）；3 = 本机没有闸门记录目录（例如构建机）
    python3 port_gate.py --hash <工程目录…>      # 打印当前内容哈希（JSON）

<工程目录> = 含 game/ 的 Ren'Py 工程；记录按目录名分开（<闸门记录目录>/<目录名>/<时间>/）。
闸门记录目录：--root（写在工程参数之前）> 环境变量 PORT_GATE_ROOT > <工程的上一级>/_port_gate。

步骤（按顺序；任何一步失败 → 退出码 1；`--skip <步骤>` 跳过单步，但会记进结果并醒目提示）：
  lint        SDK 自带 python：lib\py3-windows-x86_64\python.exe renpy.py <工程> lint <文件> --error-code。
              SDK 判定有 error（--error-code 返回 1）即失败；清单 lint_allow（正则列表）可以豁免已知的条目
              （例如生成剧本里的 "Unreachable Statements"），豁免后仍在结果里列出。
  checks      清单 "checks": [{"name": "…", "cmd": ["python", "tools/check.py", "{project}"], "timeout": 秒}]：项目自己的静态检查，
              逐个在工程目录下运行（"{project}" 换成工程目录），返回码非 0 即失败。没有声明就记「无」并通过。
  accept      验收爬行器（同目录 zz_port_accept.rpy，经 ../common/gl_run.py 离屏跑）：桌面变体 + touch 变体各一次。
              跑前用 install_accept.py 的检查确认 build.classify 已排除它（没排除 → 失败，不替工程改），跑完连 .rpyc 一起删。
              可分别跳过：accept-desktop / accept-touch。
  smokes      清单 game/port_accept.json 的 "smokes": [{"env": {...}, "timeout": 秒, "name": "…", "timeout_ok": false}]，逐个经 gl_run.py 跑，
              返回码非 0 即失败（gl_run 的码：124 超时 / 2 traceback / 1 SMOKE-FAIL / 3 进程非 0）。
产物：<闸门记录目录>\<目录名>\<YYYYmmdd-HHMMSS>\
      gate_result.json（总是写）、gate_ok.json（全部通过时）、lint.txt、check_NN.log、accept_<变体>\（报告、截图、contact_sheet.jpg）、
      accept_<变体>.log、smoke_NN.log。
内容哈希：工程 game/ 下全部 .rpy（不含 saves/、cache/、zz_port_accept.rpy）+ game/port_accept.json，按相对路径排序后
      sha256(路径 + 内容 sha256)；分「手写」「生成」（scenario/、generated/、tl/、*_generated.rpy 等，见 GEN_DIRS）两组记录，
      总哈希 = 两组 + 清单。.rpyc / 素材不计。闸门开始和结束各算一次，不一致（期间有人改了文件）→ 失败。
工程锁：跑之前 mkdir <锁目录>\<目录名>.lock（默认 <闸门记录目录>\locks，环境变量 PORT_GATE_LOCKDIR 可改），拿不到就每 60 秒重试，
      最多等 --lock-wait 秒（默认 1800）；结束释放。多个人 / 代理共用一台机器时，自己的 lint / 冒烟也用同一个锁目录。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
GL_RUN = pathlib.Path(os.environ.get("PORT_GATE_GL_RUN") or (COMMON / "gl_run.py"))
STEPS = ["lint", "checks", "accept-desktop", "accept-touch", "smokes"]
GEN_DIRS = {"scenario", "generated", "tl"}       # 生成器输出目录名（按工程改；只影响哈希的分组统计，不影响总哈希）
SKIP_DIRS = {"saves", "cache", "__pycache__"}
ACCEPT_FILE = "zz_port_accept.rpy"
IS_WIN = os.name == "nt"
ROOT_ARG = None                                  # --root
TOUCH_VARIANT = "touch,small,mobile,android"


# ------------------------------------------------------------------------------------------------ 公共：作品 / 哈希
def project_dir(arg: str):
    """工程目录参数 → (目录, 记录名)；不是工程目录 → (None, None)。"""
    p = pathlib.Path(arg.strip().rstrip("/\\"))
    try:
        if (p / "game").is_dir():
            p = p.resolve()
            return p, p.name
    except OSError:
        pass
    return None, None


def gate_root(proj: pathlib.Path) -> pathlib.Path:
    if ROOT_ARG:
        return pathlib.Path(ROOT_ARG)
    if os.environ.get("PORT_GATE_ROOT"):
        return pathlib.Path(os.environ["PORT_GATE_ROOT"])
    return proj.parent / "_port_gate"


def is_generated(rel: str) -> bool:
    parts = rel.split("/")
    return any(x in GEN_DIRS for x in parts[1:-1]) or parts[-1].endswith("_generated.rpy")


def content_hash(proj: pathlib.Path) -> dict:
    game = proj / "game"
    groups = {"handwritten": [], "generated": []}
    gen_dirs = set()
    for root, dirs, files in os.walk(game):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rroot = os.path.relpath(root, proj).replace(os.sep, "/")
        for f in files:
            if not f.endswith(".rpy") or (rroot == "game" and f == ACCEPT_FILE):
                continue
            rel = rroot + "/" + f
            with open(os.path.join(root, f), "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            g = "generated" if is_generated(rel) else "handwritten"
            groups[g].append((rel, h))
            if g == "generated":
                gen_dirs.add(rroot)
    out = {}
    for g, lst in groups.items():
        lst.sort()
        m = hashlib.sha256()
        for rel, h in lst:
            m.update(rel.encode("utf-8") + b"\0" + h.encode() + b"\n")
        out[g] = {"sha256": m.hexdigest(), "files": len(lst)}
    out["generated"]["dirs"] = sorted(gen_dirs)
    mf = game / "port_accept.json"
    out["manifest"] = hashlib.sha256(mf.read_bytes()).hexdigest() if mf.exists() else None
    tot = hashlib.sha256()
    tot.update((out["handwritten"]["sha256"] + out["generated"]["sha256"] + (out["manifest"] or "-")).encode())
    out["total"] = tot.hexdigest()
    return out


def verify(proj: pathlib.Path, key: str) -> int:
    """0 = 有匹配的 gate_ok.json；1 = 没有；3 = 本机没有闸门记录目录（例如只负责打包的构建机）。"""
    root = gate_root(proj)
    if not root.is_dir():
        print(f"PORT_GATE_VERIFY {key} NO_STORE 本机没有闸门记录目录 {root}：闸门应由跑闸门的那台机器上的入口脚本检查")
        return 3
    t0 = time.time()
    cur = content_hash(proj)
    oks = sorted((root / key).glob("*/gate_ok.json"), reverse=True) if (root / key).is_dir() else []
    last = None
    for p in oks:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        last = last or d
        if d.get("hash", {}).get("total") == cur["total"]:
            sk = d.get("skipped") or []
            print(f"PORT_GATE_VERIFY {key} OK {p.parent.name}（内容哈希 {cur['total'][:12]}，算哈希 {time.time() - t0:.1f}s）"
                  + (f"  !! 该次闸门跳过了：{', '.join(sk)}" if sk else ""))
            return 0
    if last:
        why = f"最近一次通过 {last.get('time', '?')} 的内容哈希 {last.get('hash', {}).get('total', '?')[:12]} ≠ 当前 {cur['total'][:12]}（之后改过 .rpy）"
    else:
        why = f"{root / key} 下没有任何 gate_ok.json"
    print(f"PORT_GATE_VERIFY {key} FAIL {why}")
    print(f"  先在 Windows 侧跑：python port_gate.py {proj}")
    return 1


# ------------------------------------------------------------------------------------------------ 跑闸门（Windows）
class Lock:
    def __init__(self, code, root):
        d = os.environ.get("PORT_GATE_LOCKDIR") or (root / "locks")
        self.path = pathlib.Path(d) / (code + ".lock")
        self.held = False

    def acquire(self, wait):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        while True:
            try:
                os.mkdir(self.path)
                (self.path / "owner").write_text("%s port_gate pid=%d %s\n" % (os.environ.get("PORT_GATE_OWNER", ""), os.getpid(), datetime.datetime.now().isoformat(timespec="seconds")),
                                                 encoding="utf-8")
                self.held = True
                return True
            except FileExistsError:
                if time.time() - t0 >= wait:
                    return False
                try:
                    owner = (self.path / "owner").read_text(encoding="utf-8").strip()
                except OSError:
                    owner = "?"
                print(f"   工程锁 {self.path} 被占用（{owner}），60 秒后重试", flush=True)
                time.sleep(60)

    def release(self):
        if self.held:
            shutil.rmtree(self.path, ignore_errors=True)
            self.held = False


def run(cmd, log, timeout, env=None, cwd=None):
    """→ (返回码, 秒)；输出写 log。超时返回 124。"""
    t0 = time.time()
    with open(log, "wb") as f:
        try:
            p = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout, env=env, cwd=cwd)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            f.write(b"\nPORT_GATE: timeout\n")
            rc = 124
    return rc, round(time.time() - t0, 1)


def tail(path, n=12):
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-n:]


def lint_items(text: str):
    """lint 输出里的问题条目：report() 打的 `文件:行 消息`，以及 problem_listing 的分节标题。"""
    items = []
    lines = text.splitlines()
    for i, l in enumerate(lines):
        if re.match(r"^\S.*?\.rpym?:\d+ ", l):
            items.append(l.strip())
        elif l.endswith(":") and not l.startswith(" ") and i + 2 < len(lines) and lines[i + 1] == "" and re.match(r"^\S.*\.rpym?:$", lines[i + 2]):
            items.append("[section] " + l[:-1])
    return items


class Gate:
    def __init__(self, proj, key, skip, args):
        self.key, self.skip, self.args = key, set(skip), args
        self.code = key
        self.proj = proj
        self.root = gate_root(proj)
        self.sdk = pathlib.Path(os.environ["RENPY_SDK"])
        self.out = self.root / key / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out.mkdir(parents=True, exist_ok=True)
        self.steps = []
        self.manifest = {}
        mf = self.proj / "game" / "port_accept.json"
        if mf.exists():
            try:
                self.manifest = json.loads(mf.read_text(encoding="utf-8-sig"))
            except Exception as e:
                self.manifest = {"_error": str(e)}

    def env(self, extra=None):
        e = dict(os.environ)
        e.pop("RENPY_VARIANT", None)
        e["PYTHONIOENCODING"] = "utf-8"
        e["SDL_AUDIODRIVER"] = "dummy"
        noop = COMMON / "noop_editor.edit.py"
        if noop.exists():
            e.setdefault("RENPY_EDIT_PY", str(noop))
        e.update(extra or {})
        return e

    def add(self, name, status, **kw):
        st = {"name": name, "status": status}
        st.update(kw)
        self.steps.append(st)
        mark = {"pass": "PASS", "fail": "FAIL", "skipped": "SKIPPED", "warn": "PASS(有警告)"}.get(status, status)
        print(f"== [{self.key}] {name}: {mark}  {kw.get('summary', '')}", flush=True)
        return st

    # ---- 1. lint
    def lint(self):
        out = self.out / "lint.txt"
        log = self.out / "lint.log"
        py = self.sdk / "lib" / "py3-windows-x86_64" / "python.exe"
        rc, sec = run([str(py), str(self.sdk / "renpy.py"), str(self.proj), "lint", str(out), "--error-code"], log,
                      self.args["lint_timeout"], env=self.env(), cwd=str(self.proj))
        text = out.read_text(encoding="utf-8-sig", errors="replace") if out.exists() else ""
        items = lint_items(text)
        allow = [re.compile(p) for p in self.manifest.get("lint_allow", [])]
        allowed = [i for i in items if any(a.search(i) for a in allow)]
        bad = [i for i in items if i not in allowed]
        if rc == 124:
            return self.add("lint", "fail", rc=rc, seconds=sec, summary="lint 超时", log=log.name)
        if not text:
            return self.add("lint", "fail", rc=rc, seconds=sec, summary="lint 没写出报告（脚本解析错误？）看 " + log.name,
                            tail=tail(log), log=log.name)
        if rc == 0:
            return self.add("lint", "pass", rc=rc, seconds=sec, summary="无 error", report=out.name)
        if not bad and allowed:
            return self.add("lint", "warn", rc=rc, seconds=sec, summary="%d 条 error 全部被清单 lint_allow 豁免" % len(allowed),
                            allowed=allowed[:50], report=out.name)
        return self.add("lint", "fail", rc=rc, seconds=sec, summary="%d 条 error（豁免 %d）：%s" % (len(bad) or 1, len(allowed), (bad or ["见报告"])[0][:160]),
                        errors=bad[:80], allowed=allowed[:50], report=out.name)

    # ---- 2. 项目自己的静态检查（清单 checks）
    def checks(self):
        lst = self.manifest.get("checks") or []
        if not lst:
            return self.add("checks", "pass", summary="清单里没有声明静态检查（game/port_accept.json 的 checks）")
        res = []
        for n, ck in enumerate(lst, 1):
            cmd = [str(x).replace("{project}", str(self.proj)) for x in (ck.get("cmd") or [])]
            name = ck.get("name") or " ".join(cmd)[:80]
            log = self.out / ("check_%02d.log" % n)
            if not cmd:
                res.append({"name": name, "rc": 2, "seconds": 0, "log": log.name, "tail": ["清单里 cmd 为空"]})
                continue
            try:
                rc, sec = run(cmd, log, int(ck.get("timeout", 1800)), env=self.env(), cwd=str(self.proj))
            except OSError as e:
                log.write_text("PORT_GATE: 启动失败 %r\n" % (e,), encoding="utf-8")
                rc, sec = 127, 0
            res.append({"name": name, "rc": rc, "seconds": sec, "log": log.name, "tail": [] if rc == 0 else tail(log, 15)})
            print(f"   check {n} {name}: rc={rc} {sec}s", flush=True)
        bad = [r for r in res if r["rc"] != 0]
        return self.add("checks", "fail" if bad else "pass", summary="%d 个，失败 %d 个%s" % (len(res), len(bad), ("：" + bad[0]["name"]) if bad else ""),
                        checks=res)

    # ---- 3. 验收爬行
    def accept(self, variants):
        sys.path.insert(0, str(HERE))
        import install_accept as ia
        bad = [rel for rel, ex, _ in ia.check_classify(self.proj) if not ex]
        if bad:
            for v in variants:
                self.add("accept-" + v, "fail", summary="build.classify 没排除 %s：先在工程里加 build.classify(\"game/zz_port_accept.rpy*\", None)" % ", ".join(bad))
            return
        pre_existing = (self.proj / "game" / ACCEPT_FILE).exists()
        ia.install(self.proj)
        try:
            for v in variants:
                od = self.out / ("accept_" + v)
                log = self.out / ("accept_%s.log" % v)
                kv = ["PORT_ACCEPT=1", "PORT_ACCEPT_OUT=" + str(od), "PORT_ACCEPT_IMPL=" + str(HERE),
                      "PROBE_TIMEOUT=%d" % self.args["accept_timeout"], "GL_TAIL=4000",
                      "PORT_ACCEPT_BUDGET=%d" % int(self.manifest.get("budget", self.args["accept_timeout"] - 90))]
                if v == "touch":
                    kv.append("RENPY_VARIANT=" + self.manifest.get("touch_variant", TOUCH_VARIANT))
                rc, sec = run([sys.executable, str(GL_RUN), str(self.proj)] + kv, log, self.args["accept_timeout"] + 120, env=self.env())
                rep = {}
                try:
                    rep = json.loads((od / "accept_report.json").read_text(encoding="utf-8"))
                except Exception:
                    pass
                sheet = None
                if (od / "accept_report.json").exists():
                    r2, _ = run([sys.executable, str(HERE / "contact_sheet.py"), str(od)], self.out / ("contact_%s.log" % v), 300, env=self.env())
                    if r2 == 0:
                        sheet = str(od / "contact_sheet.jpg")
                fails, warns = rep.get("fails", []), rep.get("warns", [])
                res = rep.get("result", "无报告")
                ok = rc == 0 and res == "PASS"
                summ = "%s，gl_run 返回 %d，FAIL %d / WARN %d，截图 %s" % (res, rc, len(fails), len(warns), sheet or "无")
                self.add("accept-" + v, ("warn" if warns else "pass") if ok else "fail", rc=rc, seconds=sec, summary=summ,
                         fails=fails, warns=warns, report=str(od / "accept_report.json"), contact_sheet=sheet, log=log.name,
                         tail=[] if ok else tail(log, 25))
        finally:
            if not (pre_existing and self.args["keep_accept"]):
                ia.uninstall(self.proj)

    # ---- 4. 各作自带冒烟
    def smokes(self):
        lst = self.manifest.get("smokes") or []
        if not lst:
            return self.add("smokes", "pass", summary="清单里没有声明自带冒烟（game/port_accept.json 的 smokes）")
        res = []
        for n, sm in enumerate(lst, 1):
            envs = sm.get("env") or {}
            name = sm.get("name") or ",".join("%s=%s" % kv for kv in envs.items())[:80]
            log = self.out / ("smoke_%02d.log" % n)
            kv = ["%s=%s" % (k, v) for k, v in envs.items()] + ["PROBE_TIMEOUT=%d" % int(sm.get("timeout", 300))]
            if sm.get("timeout_ok"):
                kv.append("GL_TIMEOUT_OK=1")
            rc, sec = run([sys.executable, str(GL_RUN), str(self.proj)] + kv, log, int(sm.get("timeout", 300)) + 120, env=self.env())
            res.append({"name": name, "rc": rc, "seconds": sec, "log": log.name, "tail": [] if rc == 0 else tail(log, 15)})
            print(f"   smoke {n} {name}: rc={rc} {sec}s", flush=True)
        bad = [r for r in res if r["rc"] != 0]
        return self.add("smokes", "fail" if bad else "pass", summary="%d 个，失败 %d 个%s" % (len(res), len(bad), ("：" + bad[0]["name"]) if bad else ""),
                        smokes=res)

    def go(self):
        t0 = time.time()
        print(f"== [{self.key}] 工程 {self.proj}；输出 {self.out}", flush=True)
        if "_error" in self.manifest:
            self.add("manifest", "fail", summary="game/port_accept.json 解析失败：" + self.manifest["_error"])
        h0 = content_hash(self.proj)
        lock = Lock(self.code, self.root)
        if not lock.acquire(self.args["lock_wait"]):
            self.add("lock", "fail", summary=f"拿不到工程锁 {lock.path}")
        else:
            try:
                if "lint" in self.skip:
                    self.add("lint", "skipped")
                else:
                    self.lint()
                if "checks" in self.skip:
                    self.add("checks", "skipped")
                else:
                    self.checks()
                vs = []
                for v in ("desktop", "touch"):
                    if "accept" in self.skip or "accept-" + v in self.skip:
                        self.add("accept-" + v, "skipped")
                    else:
                        vs.append(v)
                if vs:
                    self.accept(vs)
                if "smokes" in self.skip:
                    self.add("smokes", "skipped")
                else:
                    self.smokes()
            finally:
                lock.release()
        h1 = content_hash(self.proj)
        if h1["total"] != h0["total"]:
            self.add("hash", "fail", summary="闸门期间工程 .rpy 内容变了（开始 %s / 结束 %s），结果作废，重跑" % (h0["total"][:12], h1["total"][:12]))
        failed = [s["name"] for s in self.steps if s["status"] == "fail"]
        skipped = [s["name"] for s in self.steps if s["status"] == "skipped"]
        result = {"project": self.key, "project_dir": str(self.proj), "time": datetime.datetime.now().isoformat(timespec="seconds"),
                  "seconds": round(time.time() - t0, 1), "host": platform.node(), "result": "FAIL" if failed else "PASS",
                  "failed": failed, "skipped": skipped, "hash": h0, "steps": self.steps, "out": str(self.out)}
        (self.out / "gate_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        if not failed:
            (self.out / "gate_ok.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print("")
        print(f"== [{self.key}] 闸门 {'通过' if not failed else '失败'}（{result['seconds']:.0f}s）  输出 {self.out}")
        for s in self.steps:
            print(f"   {s['name']:<15} {s['status']:<8} {s.get('summary', '')}")
        if skipped:
            print("   " + "!" * 60)
            print(f"   !! 跳过了：{', '.join(skipped)} —— gate_ok.json 里有记录，发布时会提示")
            print("   " + "!" * 60)
        if not failed:
            print(f"   gate_ok.json 已写入（内容哈希 {h0['total'][:12]}）")
        return 0 if not failed else 1


def main(argv):
    global ROOT_ARG
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 1
    if argv[0] == "--root" and len(argv) > 2:
        ROOT_ARG = argv[1]
        argv = argv[2:]
    if argv[0] in ("--verify", "--hash"):
        rc = 0
        for a in argv[1:]:
            proj, k = project_dir(a)
            if proj is None:
                print(f"PORT_GATE_VERIFY {a} FAIL 不是 Ren'Py 工程目录（下面没有 game/）")
                rc = max(rc, 1)
                continue
            if argv[0] == "--hash":
                print(json.dumps({"project": k, "hash": content_hash(proj)}, ensure_ascii=False))
            else:
                rc = max(rc, verify(proj, k))
        return rc
    skip, games = [], []
    args = {"accept_timeout": 900, "lint_timeout": 2400, "lock_wait": 1800, "keep_accept": False}
    it = iter(argv)
    for a in it:
        if a == "--skip":
            s = next(it)
            for x in s.split(","):
                if x not in STEPS + ["accept"]:
                    print(f"--skip 只能是 {', '.join(STEPS + ['accept'])}")
                    return 2
                skip.append(x)
        elif a == "--accept-timeout":
            args["accept_timeout"] = int(next(it))
        elif a == "--lint-timeout":
            args["lint_timeout"] = int(next(it))
        elif a == "--lock-wait":
            args["lock_wait"] = int(next(it))
        elif a == "--keep-accept":
            args["keep_accept"] = True
        elif a == "--root":
            ROOT_ARG = next(it)
        else:
            proj, k = project_dir(a)
            if proj is None:
                print(f"{a} 不是 Ren'Py 工程目录（下面没有 game/）")
                return 2
            games.append((proj, k))
    if not IS_WIN:
        print("跑闸门要用 Windows python（lint / 离屏 GL 冒烟都在 Windows 侧）；这里只能 --verify / --hash。")
        return 2
    if not os.environ.get("RENPY_SDK"):
        print("先设置环境变量 RENPY_SDK=<Ren'Py SDK 目录>")
        return 2
    if not GL_RUN.exists():
        print(f"找不到 gl_run.py：{GL_RUN}（放在 ../common/，或用 PORT_GATE_GL_RUN 指定）")
        return 2
    rc = 0
    for proj, k in games:
        rc = max(rc, Gate(proj, k, skip, args).go())
    return rc


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
