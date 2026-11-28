r"""Ren'Py Web 构建：浏览器端缓存（web_build 之后、部署之前跑）。

    python3 patch_web_cache.py <web_build_dir> [--name <缓存名>]

问题（无头 Chrome 实测）：
  · Ren'Py 自带的 service-worker.js 默认**什么都不存**（addToCache=false），只有玩家在设置里打开
    「web cache preload」才会把 pwa_catalog.json 里的**整部游戏**一次性存下（几百 MB，不适合默认）；
  · 于是全靠浏览器 HTTP 缓存：game.zip 31MB 在桌面 Chrome 能 304，但 iOS Safari 的 HTTP 缓存很小，常被清；
  · renpy.wasm/data/js 每次重下：部分服务器（例如 Caddy 发预压缩 .br 时）在无 Range 请求时也回 206，Chrome 不复用 206。

处理（替换 service-worker.js）：
  · 所有同源 GET（初始包 + 游戏中按需下载的图片/音频）都存进 Cache Storage（不随 HTTP 缓存被挤掉）；
  · 有缓存时带 If-None-Match / If-Modified-Since 向服务器确认：304 → 用缓存（不传数据），200 → 更新缓存，
    断网 → 用缓存。发新版时文件 ETag 变了自然拿到新文件；
  · 206 但实际是完整内容（Content-Range 0-(n-1)/n）→ 重建成 200 再存（Cache API 不收 206）；
    真正的 Range 请求直接走网络，不存；
  · 缓存名每作固定（不像 Ren'Py 那样每次构建换名导致全部重下），activate 时清掉其它旧缓存；
  · 保留 Ren'Py 的 loadCache / clearCache 消息和 `?cached` / `?uncached` 约定 → 设置里的
    「web cache preload」照常可用（= 在此基础上把剩余文件也下完；关掉 = 清空缓存）。
  · 第一次打开时 SW 还没接管，初始包绕过了它 → 接管后页面发 kkAdopt，SW 用 force-cache 从 HTTP 缓存
    把初始包搬进 Cache Storage（不重下）→ 第二次打开就不用再下；
  · index.html 加 navigator.storage.persist()，降低被浏览器自动清理的概率。
幂等：重复运行结果相同。
"""
import argparse
import json
import pathlib
import re
import sys

MARK = "<!-- kk-web-cache-patch -->"

SW = r"""/* kk-web-cache（patch_web_cache.py 生成，替换 Ren'Py 自带 service-worker.js）*/
const CACHE = '__CACHE_NAME__';

self.addEventListener('install', e => { self.skipWaiting(); });

self.addEventListener('activate', e => {
    e.waitUntil((async () => {
        // 清掉 Ren'Py 原版的旧缓存（每次构建换一个名字，旧的会一直占空间）。
        // 多部作品放在同一个源下时，其他作品的 kk-* 缓存必须保留（只删 Ren'Py 原版的旧缓存），
        // 否则打开一部会把其他作品已缓存的素材全清掉。
        for (const k of await caches.keys()) {
            if (k !== CACHE && !k.startsWith('kk-')) await caches.delete(k);
        }
        await self.clients.claim();
    })());
});

// 去掉与「已解码内容」不再相符的头（浏览器交给 SW 的 body 已经解压过）
function cleanHeaders(h) {
    const out = new Headers(h);
    for (const k of ['content-encoding', 'content-length', 'content-range', 'accept-ranges']) out.delete(k);
    return out;
}

// Caddy 预压缩文件在无 Range 请求时也回 206（内容其实是完整的）→ 重建成 200。
// **流式**：不能 `await response.blob()` / `await cache.put()` 再返回——那样页面要等整个文件下完才拿到响应，
// 下载进度条整段不动（大 game.zip 时 90 多秒没进度，然后直接 Unpacking）。
function asFull(response) {
    if (response.status === 200) return response;
    if (response.status === 206) {
        const cr = response.headers.get('content-range') || '';
        const m = cr.match(/bytes\s+0-(\d+)\/(\d+)/);
        if (m && Number(m[1]) + 1 === Number(m[2])) {
            return new Response(response.body, { status: 200, statusText: 'OK', headers: cleanHeaders(response.headers) });
        }
    }
    return null;
}

// 正在经 SW 下载的文件：adopt 不能再去取一遍（2026-11-26：iOS / 鸿蒙同一台设备同时下 2–3 份 game.zip）
const inflight = new Set();
// 超过这个大小不存缓存：tee 出去的第二路在 iOS 上会把整文件压在内存里（256MB game.zip → Load failed）
const MAX_CACHE_BYTES = 96 * 1024 * 1024;

async function handle(request, event) {
    const url = new URL(request.url);
    const cache = await caches.open(CACHE);

    // Ren'Py 预加载约定：pwa_catalog.json?cached 只查缓存
    if (url.search === '?cached') {
        const key = request.url.replace('?cached', '?uncached');
        return (await cache.match(key)) || new Response('Not found in cache.', { status: 404 });
    }

    const key = url.origin + url.pathname + url.search;   // 忽略 Range 等头
    const cached = await cache.match(key);

    const headers = new Headers();
    if (cached) {
        const et = cached.headers.get('ETag'), lm = cached.headers.get('Last-Modified');
        if (et) headers.set('If-None-Match', et);
        if (lm) headers.set('If-Modified-Since', lm);
    }

    let response;
    inflight.add(key);
    try {
        // Cache Storage 有：自己带条件头、no-store（304 → 用 Cache Storage 那份）；
        // 没有：no-cache = 用 HTTP 缓存里那份的 ETag 去问服务器，304 时浏览器直接交出本地副本（200，不重下）
        // ——第一次打开时初始包绕过 SW 进了 HTTP 缓存、又没来得及 adopt 的情况靠这个兜住（2026-11-26）
        response = await fetch(new Request(request.url, cached
            ? { headers, cache: 'no-store', credentials: 'same-origin' }
            : { cache: 'no-cache', credentials: 'same-origin' }));
    } catch (e) {
        inflight.delete(key);
        if (cached) return cached;          // 断网：用缓存
        throw e;
    }

    if (response.status === 304 && cached) { inflight.delete(key); return cached; }

    const full = asFull(response);
    const size = Number(response.headers.get('content-length') || 0);
    if (full && size <= MAX_CACHE_BYTES) {
        // 一路给页面（边下边读，进度条正常），另一路后台存缓存；配额满等错误只是不缓存
        event.waitUntil(cache.put(key, full.clone()).catch(() => {}).finally(() => inflight.delete(key)));
        return full;
    }
    inflight.delete(key);
    return full || response;
}

self.addEventListener('fetch', e => {
    const r = e.request;
    if (r.method !== 'GET') return;
    const url = new URL(r.url);
    if (url.origin !== self.location.origin) return;
    if (r.headers.has('range')) return;     // 真正的分段请求（如音频流）直接走网络
    if (url.pathname.endsWith('/service-worker.js')) return;
    e.respondWith(handle(r, e));
});

// 第一次打开时 SW 还没接管页面，初始包是绕过 SW 下载的（只进了 HTTP 缓存）。
// 接管后页面发 'kkAdopt'：用 cache:'only-if-cached' 从 HTTP 缓存里把这些文件搬进 Cache Storage（绝不重新下载；
// HTTP 缓存里没有的跳过，下次打开时经 SW 正常存）。
const CORE = __CORE_FILES__;

async function adopt() {
    const cache = await caches.open(CACHE);
    const base = self.registration.scope;
    for (const f of CORE) {
        const key = new URL(f, base).href;
        if (inflight.has(key) || await cache.match(key)) continue;
        try {
            // only-if-cached：HTTP 缓存里没有就直接失败，**绝不**再走网络（以前 force-cache 在
            // 初始包还没下完时会再起一份完整下载）；不支持的浏览器抛错 = 这次不搬，下次打开经 SW 存
            const r = await fetch(key, { cache: 'only-if-cached', mode: 'same-origin', credentials: 'same-origin' });
            if (Number(r.headers.get('content-length') || 0) > MAX_CACHE_BYTES) continue;
            const full = asFull(r);
            if (full) await cache.put(key, full);
        } catch (e) { /* 下次打开时由 fetch 处理补上 */ }
    }
}

self.addEventListener('message', e => {
    if (e.data[0] === 'kkAdopt') {
        e.waitUntil(adopt());
        return;
    }
    if (e.data[0] === 'clearCache') {
        // 玩家关掉「web cache preload」：清空，下次打开时初始包会重新存
        caches.delete(CACHE);
    }
    // 'loadCache'：无需处理——本 SW 一直在存，预加载只是把剩余文件全部请求一遍
});
"""

PERSIST = MARK + """
  <script>
    /* tools/patch_web_cache.py：申请持久化存储（降低被浏览器自动清理的概率）；
       SW 接管页面后让它把本次已下载的初始包搬进 Cache Storage */
    if (navigator.storage && navigator.storage.persist) {
      navigator.storage.persisted().then(p => { if (!p) navigator.storage.persist(); });
    }
    if (navigator.serviceWorker) {
      /* 初始包下完的时刻页面不知道 → 每 15s 提醒一次、最多 20 次（5 分钟）；
         SW 端只从 HTTP 缓存搬（only-if-cached）、正在下的跳过、已搬的跳过 → 重复提醒没有代价，绝不重复下载 */
      const kkAdopt = () => {
        let n = 0;
        const tick = () => {
          if (navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage(['kkAdopt']);
          if (++n < 20) setTimeout(tick, 15000);
        };
        setTimeout(tick, 15000);
      };
      if (navigator.serviceWorker.controller) kkAdopt();
      else navigator.serviceWorker.addEventListener('controllerchange', kkAdopt, { once: true });
    }
  </script>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("build_dir", type=pathlib.Path)
    ap.add_argument("--name", help="缓存名（默认取 manifest.json 的 name）")
    a = ap.parse_args()
    d = a.build_dir
    sw, index = d / "service-worker.js", d / "index.html"
    if not sw.exists() or not index.exists():
        print(f"not a Ren'Py web build: {d}", file=sys.stderr)
        return 1
    name = a.name
    if not name:
        try:
            name = json.loads((d / "manifest.json").read_text(encoding="utf-8"))["name"]
        except Exception:
            name = d.resolve().name
    slug = "kk-" + re.sub(r"[^\w-]+", "-", name).strip("-").lower()
    ## 初始包 = 构建根目录的文件（不含调试符号和 SW 自己）；game/ 下的素材按需缓存
    core = sorted(p.name for p in d.iterdir()
                  if p.is_file() and p.name not in ("service-worker.js", "index.html.symbols", "pwa_catalog.json"))
    sw.write_text(SW.replace("__CACHE_NAME__", slug).replace("__CORE_FILES__", json.dumps(core)), encoding="utf-8")
    html = index.read_text(encoding="utf-8")
    if MARK in html:   # 重新打补丁：先去掉旧块
        html = re.sub(re.escape(MARK) + r".*?</script>\n", "", html, flags=re.S)
    html = html.replace("</head>", PERSIST + "</head>", 1)
    index.write_text(html, encoding="utf-8")
    print(f"web cache patched: {d} (cache '{slug}')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
