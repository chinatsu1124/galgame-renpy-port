"""upload_zip.py 的自带测试：python3 test_upload_zip.py。用本机假站点，不联网。"""
import contextlib
import hashlib
import http.server
import io
import json
from pathlib import Path
import random
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import upload_zip

BASE, TOKEN, PART, MANIFEST = "old-job", "Bearer secret-token", 4096, ".site/manifest.json"


def pack(top, version):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i in range(20):
            z.writestr(zipfile.ZipInfo(f"{top}/game/images/图{i}.webp"), random.Random(99 if version == 2 and i == 7 else i).randbytes(3000))
        z.writestr(f"{top}/game/script.rpy", f"label start:\n    'v{version}'\n" * 200, zipfile.ZIP_DEFLATED)
        z.writestr(f"{top}/progressive_download.txt", "+ image game/images/**\n", zipfile.ZIP_DEFLATED)
        if version == 1:
            z.writestr(f"{top}/game/removed.txt", "x")
    return out.getvalue()


OLD, NEW = pack("v1", 1), pack("v2", 2)
index = lambda data: [[i.orig_filename, i.file_size, i.CRC] for i in zipfile.ZipFile(io.BytesIO(data)).infolist()]


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", **headers):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self):
        s, path = self.server, self.path[len("/job"):]
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers["Authorization"] != TOKEN or s.budget == 0 and self.command == "PUT":
            return self.reply(401)
        if s.redirect:
            return self.reply(302, Location="http://127.0.0.1:9/")
        if path == "/parts":
            size = s.delta or len(NEW)
            state = dict(size=len(NEW), partSize=PART, partsTotal=-(-size // PART), done=[*s.parts],
                         checksums={n: hashlib.sha256(d).hexdigest() for n, d in s.parts.items()})
            if s.delta:
                state.update(base_id=BASE, upload_size=s.delta)
            return self.reply(200, json.dumps(state).encode())
        if path == "/base" and self.command == "GET":
            return self.reply(200, json.dumps(index(s.old)).encode(), X_Base_Id=BASE, X_Delta_Manifest=MANIFEST) if s.old else self.reply(204)
        if path == "/base":
            s.delta = json.loads(body)["upload_size"]
            return self.reply(200, b"{}")
        if path == "/complete":
            if s.confirm and not json.loads(body).get("first_pack_ack"):
                return self.reply(422, b'{"message": "need ack", "first_pack": {"tier": "confirm"}}')
            return self.reply(200, b"{}")
        s.parts[path.split("/")[-1]] = body
        s.puts += 1
        s.budget -= 1
        self.reply(200, b"{}")

    do_GET = do_POST = do_PUT = handle_any


class UploadZip(unittest.TestCase):
    def setUp(self):
        self.site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        vars(self.site).update(old=OLD, delta=None, parts={}, puts=0, budget=-1, confirm=False, redirect=False)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.zip, self.header = Path(self.tmp.name) / "game.zip", Path(self.tmp.name) / "header"
        self.zip.write_bytes(NEW)
        self.header.write_text("Authorization: " + TOKEN)

    def tearDown(self):
        self.site.shutdown()
        self.site.server_close()
        self.tmp.cleanup()

    def run_cli(self, *extra):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        argv = ["x", str(self.zip), "--url", f"http://127.0.0.1:{self.site.server_port}/job", "--header-file", str(self.header), *extra]
        with patch("sys.argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = upload_zip.main()
        text = out.buffer.getvalue().decode()
        self.assertNotIn("secret-token", text)
        return code, text

    def sent(self):
        return b"".join(self.site.parts[str(n)] for n in range(1, len(self.site.parts) + 1))

    def test_delta(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        self.assertLess(len(self.sent()), len(NEW) / 4)
        old, new = zipfile.ZipFile(io.BytesIO(OLD)), zipfile.ZipFile(io.BytesIO(NEW))
        with zipfile.ZipFile(io.BytesIO(self.sent())) as z:
            self.assertIsNone(z.testzip())
            manifest = json.loads(z.read(MANIFEST))
            merged = {e[0]: (z.read(e[0]) if e[7] == 0 else old.read(e[0] if e[7] == 1 else e[7])) for e in manifest["entries"]}
            self.assertEqual(len(z.namelist()), 3)         # 清单、一张图、脚本
        self.assertEqual(merged, {n: new.read(n) for n in new.namelist()})
        self.assertEqual(manifest["progressive_download"], "+ image game/images/**\n")

    def test_full(self):
        for old, extra in ((None, ()), (OLD, ("--full",))):
            self.site.old, self.site.delta, self.site.parts = old, None, {}
            self.assertEqual(self.run_cli(*extra)[0], 0)
            self.assertEqual(self.sent(), NEW)

    def test_resume(self):
        self.site.budget = 1
        self.assertEqual(self.run_cli()[0], 3)
        self.assertEqual(self.site.puts, 1)
        self.site.budget = -1
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.site.puts, len(self.site.parts))
        self.assertIsNone(zipfile.ZipFile(io.BytesIO(self.sent())).testzip())

    def test_resume_without_base_stops(self):
        self.site.delta, self.site.old = 5000, None
        code, out = self.run_cli()
        self.assertEqual((code, self.site.puts), (1, 0))
        self.assertIn("撤回", out)

    def test_confirm(self):
        self.site.confirm = True
        self.assertEqual(self.run_cli()[0], 4)
        self.assertEqual(self.run_cli("--first-pack-ack")[0], 0)

    def test_wrong_file_and_redirect(self):
        self.zip.write_bytes(NEW + b"x")
        self.assertEqual((self.run_cli()[0], self.site.puts), (1, 0))
        self.site.redirect = True
        self.assertEqual(self.run_cli()[0], 1)

    def test_encrypted_goes_full(self):
        data = bytearray(NEW)
        at = [m.start() for m in re.finditer(b"PK\x01\x02", NEW)][0]
        data[at + 8] |= 1
        self.zip.write_bytes(data)
        self.assertIsNone(upload_zip.build_delta(self.zip, BASE, MANIFEST, index(OLD)))


if __name__ == "__main__":
    unittest.main()
