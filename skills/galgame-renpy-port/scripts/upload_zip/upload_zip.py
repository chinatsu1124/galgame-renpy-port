#!/usr/bin/env python3
r"""把完整工程 ZIP 分片上传到托管站的投稿接口；站点保留了旧版时只传改动过的文件。

    python3 upload_zip.py <完整 ZIP> --url <本次上传的地址> --header-file <凭据文件>

  --url            建上传任务后站点返回的 upload_url（…/uploads/<作品>/<任务>）
  --header-file    内容是一行 `Authorization: Bearer <凭据>`，权限 0600，用完删除。脚本不打印凭据
  --full           不比对，直接传完整包
  --first-pack-ack 投稿人本人看过首包明细并明确同意后才加

始终给完整的 ZIP，要不要只传改动由脚本决定：先向站点取旧版的文件清单（路径、大小、CRC32），和本地 ZIP 的目录比对，
把改动过的文件原样拼成一个小 ZIP 上传，服务器再和旧版合成完整工程。没有旧版、比对不了、改动超过九成时传完整包。
中断或凭据过期后，用同一条命令（换新凭据）继续，已传的分片会核对校验值后跳过。

只用 Python 3.8+ 标准库；只读 ZIP，不解压、不生成临时文件；只向 --url 所在的站点发请求，不跟随跳转。
退出码：0 已传完；1 失败；2 用法错误；3 凭据失效或过期，换新的再运行；4 首包需要投稿人确认或修改。
"""
import argparse
import binascii
import concurrent.futures
import hashlib
import json
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

MAX32 = 0xFFFFFFFF
WORTH = 0.9
RULES_MAX = 256 * 1024


class Stop(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


class Payload:
    """要上传的内容：由内存里的文件头和原 ZIP 里的切片首尾相接而成，按需读取。"""

    def __init__(self, path, pieces):
        self.path, self.pieces, self.size = path, [], 0
        for piece in pieces:
            length = len(piece) if isinstance(piece, bytes) else piece[1]
            if length:
                self.pieces.append((self.size, length, piece))
                self.size += length

    def read(self, start, length):
        out, end = [], min(start + length, self.size)
        with open(self.path, "rb") as f:
            for at, size, piece in self.pieces:
                a, b = max(start, at), min(end, at + size)
                if a >= b:
                    continue
                if isinstance(piece, bytes):
                    out.append(piece[a - at:b - at])
                else:
                    f.seek(piece[0] + a - at)
                    out.append(f.read(b - a))
        data = b"".join(out)
        if len(data) != end - start:
            raise Stop("读取 ZIP 失败：文件在上传途中被改动")
        return data


def clean(path):
    return re.sub(r"^(\./)+", "", path)


def root_of(paths):
    """工程根目录：顶层文件夹改名不算改动。"""
    paths = [clean(p) for p in paths]
    if any(p.startswith("game/") for p in paths):
        return ""
    return next((p.split("/")[0] + "/" for p in paths if re.match(r"[^/]+/game/", p)), "")


def relative(path, root):
    path = clean(path)
    if not root:
        return path
    return path[len(root):] if path.startswith(root) else "\0" + path


def rules_text(z, infos):
    """工程根目录的 progressive_download.txt，站点要用它估算首包。"""
    norm = [(clean(i.orig_filename.replace("\\", "/")), i) for i in infos]
    root = root_of([n for n, _ in norm])
    info = next((i for n, i in norm if n == root + "progressive_download.txt"), None)
    if info is None:
        return None
    if info.file_size > RULES_MAX:
        raise ValueError("progressive_download.txt 过大")
    return z.read(info).decode("utf-8")


def build_delta(path, base, manifest_path, index):
    """返回 (Payload, 改动数, 总数)；不适合只传改动时返回 None。结果由输入唯一确定，续传才对得上。"""
    with zipfile.ZipFile(path) as z, open(path, "rb") as f:
        infos = z.infolist()
        names = [i.orig_filename for i in infos]
        if len(set(names)) != len(names) or manifest_path in names or any(i.flag_bits & 1 for i in infos):
            return None
        rules = rules_text(z, infos)
        base_root, root = root_of([e[0] for e in index]), root_of(names)
        old = {relative(e[0], base_root): e for e in index}
        changed, rows = [], []
        for i in infos:
            e = old.get(relative(i.orig_filename, root))
            same = e is not None and (e[1], e[2]) == (i.file_size, i.CRC)
            if not same:
                changed.append(i)
            rows.append([i.orig_filename, i.file_size, i.CRC, i.compress_size, i.flag_bits, i.external_attr >> 16, i.compress_type,
                         (1 if e[0] == i.orig_filename else e[0]) if same else 0])
        if len(changed) > 65000 or any(max(i.file_size, i.compress_size) >= MAX32 for i in changed):
            return None
        manifest = {"v": 1, "base": base}
        if rules is not None:
            manifest["progressive_download"] = rules
        manifest["entries"] = rows
        text = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        pieces, central, pos = [], [], 0

        def add(name, flags, method, crc, packed, size, mode, data):
            nonlocal pos
            name = name.encode("utf-8")
            local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0x800 | flags & 6, method, 0, 33, crc, packed, size, len(name), 0)
            central.append(struct.pack("<IH", 0x02014B50, 3 << 8 | 20) + local[4:] + struct.pack("<HHHII", 0, 0, 0, mode << 16, pos) + name)
            pieces.extend((local, name, data))
            pos += 30 + len(name) + packed

        add(manifest_path, 0, 0, binascii.crc32(text), len(text), len(text), 0, text)
        for i in changed:
            f.seek(i.header_offset)
            head = f.read(30)
            if len(head) != 30 or head[:4] != b"PK\x03\x04" or struct.unpack("<H", head[8:10])[0] != i.compress_type:
                return None
            start = i.header_offset + 30 + sum(struct.unpack("<HH", head[26:30]))
            add(i.orig_filename, i.flag_bits, i.compress_type, i.CRC, i.compress_size, i.file_size, i.external_attr >> 16, (start, i.compress_size))
        tail = b"".join(central)
        if pos + len(tail) >= MAX32:
            return None
        end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(central), len(central), len(tail), pos, 0)
        return Payload(path, [*pieces, tail, end]), len(changed), len(infos)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Api:
    def __init__(self, url, header_file):
        u = urllib.parse.urlsplit(url)
        if u.username or u.query or u.fragment or not (u.scheme == "https" or u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
            raise Stop("--url 必须是站点返回的 https 地址", 2)
        try:
            with open(header_file, encoding="utf-8") as f:
                name, _, value = f.read().strip().partition(":")
        except OSError as e:
            raise Stop(f"读不到凭据文件：{e.strerror}", 2) from None
        if name.strip().lower() != "authorization" or not value.strip() or "\n" in value:
            raise Stop("凭据文件应只有一行：Authorization: Bearer <凭据>", 2)
        self.url, self.auth = url.rstrip("/"), value.strip()
        self.opener = urllib.request.build_opener(NoRedirect)

    def call(self, method, path, body=None, headers=None, tries=5):
        """返回 (状态码, 响应头, 正文)。网络错误、限流和服务器错误会重试，其余状态码交给调用方。"""
        for left in range(tries - 1, -1, -1):
            wait = 2 ** (tries - left)
            req = urllib.request.Request(self.url + path, data=body, method=method, headers={
                "Authorization": self.auth, "User-Agent": "upload-zip/1", "Content-Type": "application/octet-stream", **(headers or {})})
            try:
                with self.opener.open(req, timeout=900) as r:
                    return r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                data = e.read()
                if e.code == 401:
                    raise Stop("凭据失效或已过期。取得新凭据后，用同一条命令继续", 3) from None
                if e.code != 429 and e.code < 500 or not left:
                    return e.code, e.headers, data
                after = e.headers.get("Retry-After") or ""
                wait = max(wait, int(after) if after.isdigit() else 0)
            except OSError as e:
                if not left:
                    raise Stop(f"网络错误：{getattr(e, 'reason', e)}。稍后用同一条命令继续") from None
            time.sleep(min(wait, 90))

    def json(self, method, path, body=None):
        status, _, data = self.call(method, path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        if status >= 300:
            raise Stop(describe(status, data))
        return json.loads(data)


def describe(status, data):
    try:
        body = json.loads(data)
        text = body.get("message") or body.get("error")
        text = text.get("message") if isinstance(text, dict) else text
    except (ValueError, AttributeError):
        text = None
    return f"站点返回 {status}：{text or '没有说明'}"


def use_delta(api, path, state, full):
    """能只传改动就切换过去，返回 (Payload 或 None, 最新进度)。已按差量传了一部分的任务必须接着用同一份旧版。"""
    bound = state.get("base_id")
    if not bound and (full or state["done"]):
        return None, state
    status, headers, data = api.call("GET", "/base")
    if bound and status not in (200, 204):
        raise Stop(describe(status, data) + "。稍后用同一条命令继续")
    delta, base, name = None, headers.get("X-Base-Id"), headers.get("X-Delta-Manifest")
    if status == 200 and base and name:
        print("正在和站点保留的旧版比对", flush=True)
        try:
            delta = build_delta(path, base, name, json.loads(data))
        except (ValueError, KeyError, IndexError, TypeError, RuntimeError, NotImplementedError, struct.error, zipfile.BadZipFile):
            delta = None
    if not bound:
        if delta is None or delta[0].size > state["size"] * WORTH:
            return None, state
        api.call("POST", "/base", json.dumps({"base_id": base, "upload_size": delta[0].size}).encode(), {"Content-Type": "application/json"})
        state = api.json("GET", "/parts")          # 以站点记录为准：切换可能没成，也可能只是回应丢了
        if not state.get("base_id"):
            return None, state
    if delta is None or state["base_id"] != base or state.get("upload_size") != delta[0].size:
        raise Stop("这次上传对不上站点保留的旧版。请撤回这次上传，再重新建任务提交同一个文件")
    print(f"只传改动：{delta[1]} / {delta[2]} 个文件，{delta[0].size / 2**20:.1f} MiB（完整包 {state['size'] / 2**20:.1f} MiB）", flush=True)
    return delta[0], state


def upload(path, api, full=False, ack=False):
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
    except OSError as e:
        raise Stop(f"读不到 ZIP：{e.strerror}", 2) from None
    state = api.json("GET", "/parts")
    if state["size"] != size:
        raise Stop(f"这不是建任务时的那份 ZIP：任务记的是 {state['size']} 字节，这份是 {size} 字节")
    payload, state = use_delta(api, path, state, full)
    if payload is None:
        payload = Payload(path, [(0, size)])
        print(f"上传完整包：{size / 2**20:.1f} MiB", flush=True)
    step, total, sums = state["partSize"], state["partsTotal"], state.get("checksums") or {}
    if total != -(-payload.size // step):
        raise Stop("分片数和站点记录不一致，请撤回后重新建任务")

    def send(n):
        data = payload.read((n - 1) * step, step)
        digest = hashlib.sha256(data).hexdigest()
        have = sums.get(str(n))
        if have == digest:
            return n, "已有"
        if have:
            raise Stop(f"第 {n} 片和已上传的内容不同：请用原来的 ZIP，或撤回后重新建任务")
        status, _, body = api.call("PUT", f"/parts/{n}", data, {"X-Part-Sha256": digest})
        if status >= 300:
            raise Stop(f"第 {n} 片：{describe(status, body)}")
        return n, "已传"

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(send, n) for n in range(1, total + 1)]
        try:
            for i, job in enumerate(concurrent.futures.as_completed(jobs), 1):
                n, word = job.result()
                print(f"[{i}/{total}] 第 {n} 片{word}", flush=True)
        except BaseException:
            for job in jobs:
                job.cancel()
            raise
    status, _, data = api.call("POST", "/complete", json.dumps({"first_pack_ack": True} if ack else {}).encode(), {"Content-Type": "application/json"})
    if status == 422:
        print(json.dumps(json.loads(data).get("first_pack"), ensure_ascii=False, indent=1))
        raise Stop(describe(status, data) + "\n需要确认的：给投稿人看明细，本人同意后加 --first-pack-ack 再运行；必须修改的：改好工程后重新建任务", 4)
    if status >= 300:
        raise Stop(describe(status, data))
    print("上传完成，站点已开始排队处理")


def main():
    for stream in (sys.stdout, sys.stderr):        # Windows 控制台可能不是 UTF-8
        stream.reconfigure(errors="replace")
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("zip")
    a.add_argument("--url", required=True)
    a.add_argument("--header-file", required=True)
    a.add_argument("--full", action="store_true")
    a.add_argument("--first-pack-ack", action="store_true")
    a = a.parse_args()
    try:
        upload(a.zip, Api(a.url, a.header_file), a.full, a.first_pack_ack)
    except Stop as e:
        print(f"没有完成：{e}", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
