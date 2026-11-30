# 安卓素材包下载器（通用模板，复制进各作 game/；接入步骤见 README.md）。
#
# 素材包（RPA-3.0，android_packs.py 打包）下载到 $ANDROID_PUBLIC/game/：Ren'Py 安卓启动时若该目录存在，
# 会把它插到 searchpath 最前并挂载其中的 .rpa（SDK renpy.py predefined_searchpath、loader.scandirfiles_from_filesystem）。
# 下载中的文件放 $ANDROID_PUBLIC/game/.dl/（以 . 开头，loader 的 walkdir 会跳过）。全部就绪后由 android_dl.rpy 调
# renpy.utter_restart() 让新一轮启动重新索引。
#
# 普通 Python 模块（不是 .rpy 里的 store 对象）：线程 / 锁不进存档和回滚。界面只轮询 Downloader 的状态，线程不推事件。
import errno
import hashlib
import json
import os
import shutil
import threading
import time

CHUNK = 8 << 20          # 续传 / 分段粒度
WORKERS = 4              # 同时下载的分段数（跨境链路单连接跑不满）
SPACE_MARGIN = 300 << 20
TIMEOUT = (15, 30)       # 连接超时、读超时（秒）


def human(n):
    if n >= 1 << 30:
        return "%.2f GB" % (n / float(1 << 30))
    return "%d MB" % max(0, round(n / float(1 << 20)))


class Pack(object):
    def __init__(self, d):
        self.file = d["file"]
        self.size = int(d["size"])
        self.sha256 = d["sha256"]
        self.group = d["group"]
        self.optional = bool(d.get("optional"))
        self.lang = d.get("lang")


class Manager(object):
    """清单 + 本地状态（哪些包在、选了哪些可选包）。"""

    def __init__(self, manifest, public_dir):
        self.mirrors = list(manifest["mirrors"])
        self.packs = [Pack(p) for p in manifest["packs"]]
        self.base = os.path.join(public_dir, "game")
        self.dl = os.path.join(self.base, ".dl")
        self.sel_file = os.path.join(self.dl, "selected.json")

    # ---- 可选包（各语言 OP/ED）
    def optional_langs(self):
        out = []
        for p in self.packs:
            if p.optional and p.lang and p.lang not in out:
                out.append(p.lang)
        return out

    def load_selected(self, default_lang):
        try:
            with open(self.sel_file) as f:
                return set(json.load(f))
        except Exception:
            return set([default_lang]) & set(self.optional_langs())

    def save_selected(self, langs):
        _makedirs(self.dl)
        tmp = self.sel_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(sorted(langs), f)
        os.replace(tmp, self.sel_file)

    def wanted(self, langs):
        return [p for p in self.packs if not p.optional or p.lang in langs]

    # ---- 本地状态（快检：文件在、大小对；哈希在下载完成时校验过）
    def present(self, p):
        try:
            return os.path.getsize(os.path.join(self.base, p.file)) == p.size
        except OSError:
            return False

    def missing(self, langs):
        return [p for p in self.wanted(langs) if not self.present(p)]

    def stale(self):
        """game/ 下不在当前清单里的 .rpa（旧版素材包）：和新包同名条目冲突，必须删。"""
        names = set(p.file for p in self.packs)
        try:
            return [f for f in os.listdir(self.base) if f.endswith(".rpa") and f not in names]
        except OSError:
            return []

    def ready(self, langs):
        return os.path.isdir(self.base) and not self.missing(langs) and not self.stale()

    def cleanup(self, langs):
        """删旧版包、未选的可选包、无主的半成品；返回删不掉的文件。下载页里调用（此时不会从这些包读素材）。"""
        keep = set(p.file for p in self.wanted(langs))
        victims = [os.path.join(self.base, f) for f in self.stale()]
        victims += [os.path.join(self.base, p.file) for p in self.packs if p.file not in keep]
        try:
            for f in os.listdir(self.dl):
                stem = f[:-5] if f.endswith(".part") else f[:-11] if f.endswith(".state.json") else None
                if stem and stem not in keep:
                    victims.append(os.path.join(self.dl, f))
        except OSError:
            pass
        failed = []
        for v in victims:
            try:
                os.remove(v)
            except OSError as e:
                if e.errno != errno.ENOENT:
                    failed.append(os.path.basename(v))
        return failed

    def partial_bytes(self, p):
        """已下载的字节数（按 .state.json 的块位图）。"""
        st = _load_state(os.path.join(self.dl, p.file + ".state.json"), p)
        try:
            ok = os.path.getsize(os.path.join(self.dl, p.file + ".part")) == p.size
        except OSError:
            ok = False
        if not st or not ok:
            return 0
        return sum(_chunk_len(p.size, i) for i, ok in enumerate(st["done"]) if ok)

    def need_bytes(self, langs):
        miss = self.missing(langs)
        return sum(p.size for p in miss), sum(p.size - self.partial_bytes(p) for p in miss)

    def free_bytes(self):
        d = self.base if os.path.isdir(self.base) else os.path.dirname(self.base)
        try:
            return shutil.disk_usage(d).free
        except Exception:
            return None


def _makedirs(d):
    try:
        os.makedirs(d)
    except OSError as e:
        if e.errno != errno.EEXIST:
            raise


def _remove(p):
    try:
        os.remove(p)
    except OSError:
        pass


def _nchunks(size):
    return (size + CHUNK - 1) // CHUNK


def _chunk_len(size, i):
    return min(CHUNK, size - i * CHUNK)


def _load_state(path, p):
    try:
        with open(path) as f:
            st = json.load(f)
        if st.get("sha256") == p.sha256 and st.get("size") == p.size and len(st.get("done", [])) == _nchunks(p.size):
            return st
    except Exception:
        pass
    return None


class Stop(Exception):
    pass


class HTTPStatus(IOError):
    def __init__(self, code):
        IOError.__init__(self, "HTTP %d" % code)
        self.code = code


CURRENT = None      # 当前的 Downloader（模块级，不进存档）


class Downloader(object):
    """后台下载缺的包。状态字段只由本线程写，界面读（读到半新的值无妨）。
    实例不要放进 Ren'Py store（锁不能 pickle，安卓切后台的自动存档会失败）：用模块级 CURRENT。"""

    MAX_TRIES = 8               # 同一块最多试几次（跨线路），超过就停下报错，玩家点「继续」再来

    def __init__(self, mgr, langs, mirror=0):
        self.mgr = mgr
        self.langs = set(langs)
        self.mirror = mirror
        self.lock = threading.Lock()
        self.status = "idle"        # idle / running / verifying / paused / done / error / nospace
        self.message = ""
        self.current = ""
        self.index = 0
        self.count = 0
        self.samples = []           # (时间, 累计字节)，算 5 秒平均速度
        self.paused = False
        self.thread = None
        self._recount()

    def _recount(self):
        self.total, need = self.mgr.need_bytes(self.langs)
        self.got = self.total - need   # 已有（含断点），每次开始都按位图重算
        self.samples = []

    # ---- 界面用
    def speed(self):
        s = self.samples
        if len(s) < 2:
            return 0.0
        dt = s[-1][0] - s[0][0]
        return (s[-1][1] - s[0][1]) / dt if dt > 0 else 0.0

    def eta(self):
        sp = self.speed()
        return (self.total - self.got) / sp if sp > 1 else None

    def mirror_name(self):
        u = self.mgr.mirrors[self.mirror % len(self.mgr.mirrors)]
        return u.split("/")[2]

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self):
        if self.busy():
            return
        self.paused = False
        self.status = "running"
        self.message = ""
        self.thread = threading.Thread(target=self._run, name="android_dl")
        self.thread.daemon = True
        self.thread.start()

    def pause(self):
        self.paused = True

    def switch_mirror(self):
        self.mirror = (self.mirror + 1) % len(self.mgr.mirrors)

    # ---- 线程
    def _tick(self, n):
        with self.lock:
            self.got += n
            now = time.time()
            self.samples.append((now, self.got))
            while self.samples and now - self.samples[0][0] > 5:
                self.samples.pop(0)

    def _sleep(self, sec):
        """可被暂停打断的等待。"""
        end = time.time() + sec
        while time.time() < end:
            if self.paused:
                raise Stop()
            time.sleep(0.2)

    def _run(self):
        try:
            mgr = self.mgr
            _makedirs(mgr.dl)
            failed = mgr.cleanup(self.langs)        # 先清旧包 / 孤儿半成品，再算空间
            if failed:
                raise IOError("删不掉旧文件：%s" % ", ".join(failed[:3]))
            self._recount()
            miss = mgr.missing(self.langs)
            self.count = len(miss)
            free = mgr.free_bytes()
            left = sum(p.size - mgr.partial_bytes(p) for p in miss)
            if free is not None and free < left + SPACE_MARGIN:
                self.status = "nospace"
                self.message = "还需要 %s 空间（当前可用 %s）" % (human(left + SPACE_MARGIN), human(free))
                return
            for i, p in enumerate(miss):
                self.index = i + 1
                self.current = p.file
                self._fetch(p)
                self._verify(p)
            if not mgr.ready(self.langs):
                raise IOError("素材包检查未通过，请点「继续」重试")
            self.status = "done"
        except Stop:
            self.status = "paused"
        except OSError as e:
            if e.errno == errno.ENOSPC:
                self.status = "nospace"
                self.message = "手机存储空间不足，清理后点「继续」"
            else:
                self.status = "error"
                self.message = "%s" % e
        except Exception as e:
            self.status = "error"
            self.message = str(e) or e.__class__.__name__

    def _fetch(self, p):
        import requests
        try:
            import certifi
            verify = certifi.where()
        except Exception:
            verify = True
        mgr = self.mgr
        part = os.path.join(mgr.dl, p.file + ".part")
        stf = os.path.join(mgr.dl, p.file + ".state.json")
        st = _load_state(stf, p)
        if st is None or not os.path.exists(part) or os.path.getsize(part) != p.size:
            with open(part, "wb") as f:
                f.truncate(p.size)
            st = {"sha256": p.sha256, "size": p.size, "done": [False] * _nchunks(p.size)}
            self._save_state(stf, st)
        todo = [i for i, ok in enumerate(st["done"]) if not ok]
        if not todo:
            return
        qlock = threading.Lock()
        errors = []
        tries = {}

        def worker():
            out = open(part, "r+b")         # 每个线程自己的句柄：seek + write（os.pwrite 只有 POSIX 有）
            try:
                _worker(out)
            finally:
                out.close()

        def _worker(out):
            s = requests.Session()
            s.headers["Accept-Encoding"] = "identity"
            s.headers["User-Agent"] = "RenPy-android-dl/1"
            while True:
                if self.paused or errors:
                    return
                with qlock:
                    if not todo:
                        return
                    i = todo.pop(0)
                start = i * CHUNK
                n = _chunk_len(p.size, i)
                end = start + n - 1
                mirror = self.mirror
                url = mgr.mirrors[mirror % len(mgr.mirrors)].replace("{file}", p.file)
                got = 0
                try:
                    r = s.get(url, headers={"Range": "bytes=%d-%d" % (start, end)}, stream=True,
                              timeout=TIMEOUT, verify=verify)
                    try:
                        if r.status_code != 206:
                            raise HTTPStatus(r.status_code)
                        cr = r.headers.get("Content-Range", "")
                        if cr.strip() != "bytes %d-%d/%d" % (start, end, p.size):
                            raise IOError("Content-Range 不符：%s" % cr[:60])
                        if r.headers.get("Content-Encoding", "identity").lower() not in ("identity", ""):
                            raise IOError("服务器压缩了数据")
                        out.seek(start)
                        for b in r.iter_content(1 << 16):
                            if self.paused:
                                raise Stop()
                            if got + len(b) > n:            # 多给的数据一个字节也不写（防止盖到相邻块）
                                raise IOError("数据超长")
                            out.write(b)
                            got += len(b)
                            self._tick(len(b))
                        if got != n:
                            raise IOError("数据不完整")
                    finally:
                        r.close()
                    out.flush()
                    os.fsync(out.fileno())    # 数据落盘后再记位图（强杀 / 断电后不会把没写完的块当成已下载）
                    with qlock:
                        st["done"][i] = True
                        self._save_state(stf, st)
                except Stop:
                    self._tick(-got)
                    with qlock:
                        todo.insert(0, i)
                    return
                except Exception as e:
                    self._tick(-got)
                    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                        errors.append(e)
                        return
                    k = tries[i] = tries.get(i, 0) + 1
                    if k >= self.MAX_TRIES:
                        errors.append(IOError("下载失败（%s），请检查网络后点「继续」" % (str(e)[:60],)))
                        return
                    with qlock:
                        todo.append(i)
                    # 404 / 403 / 连续失败：换线路（只换一次，别的线程已换过就不再换）
                    if len(mgr.mirrors) > 1 and self.mirror == mirror and (
                            isinstance(e, HTTPStatus) and e.code in (403, 404, 410) or k % 3 == 0):
                        self.switch_mirror()
                        self.message = "已切换到线路 %s" % self.mirror_name()
                    else:
                        self.message = "网络不稳定，正在重试（%s）" % (str(e)[:60],)
                    try:
                        self._sleep(min(2 ** k, 30))
                    except Stop:
                        return

        ts = [threading.Thread(target=worker) for _ in range(WORKERS)]
        for t in ts:
            t.daemon = True
            t.start()
        for t in ts:
            t.join()
        if errors:
            raise errors[0]
        if self.paused:
            raise Stop()
        if not all(st["done"]):
            raise IOError("下载未完成")

    def _save_state(self, stf, st):
        tmp = stf + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, stf)

    def _verify(self, p):
        self.status = "verifying"
        mgr = self.mgr
        part = os.path.join(mgr.dl, p.file + ".part")
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while True:
                if self.paused:
                    raise Stop()
                b = f.read(1 << 22)
                if not b:
                    break
                h.update(b)
        if h.hexdigest() != p.sha256:
            _remove(part)
            _remove(os.path.join(mgr.dl, p.file + ".state.json"))
            with self.lock:
                self.got -= p.size
            raise IOError("%s 校验失败，已删除，请点「继续」重新下载" % p.file)
        with open(part, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(part, os.path.join(mgr.base, p.file))
        _remove(os.path.join(mgr.dl, p.file + ".state.json"))
        self.status = "running"


def network_metered():
    """True = 移动数据等计费网络；None = 查不到（没权限 / 非安卓）。"""
    try:
        from jnius import autoclass
        act = autoclass("org.renpy.android.PythonSDLActivity").mActivity
        Context = autoclass("android.content.Context")
        cm = act.getSystemService(Context.CONNECTIVITY_SERVICE)
        if cm.getActiveNetwork() is None:
            return None
        return bool(cm.isActiveNetworkMetered())
    except Exception:
        return None
