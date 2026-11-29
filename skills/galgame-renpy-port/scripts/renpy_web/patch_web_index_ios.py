r"""Ren'Py Web 构建的 index.html 补 iOS 适配（web_build 之后、部署之前跑）。

    python3 patch_web_index_ios.py <web_build_dir>/index.html [...]

问题（iPhone 实测）：iOS 不支持网页元素全屏（Fullscreen API 只给 <video>），
「添加到主屏幕」后以 standalone 打开时，Ren'Py 模板的页面会被系统整体下推一截（顶部露出
html 底色 #444），画布仍按整屏高度 → 底部对话框被切掉一半。

处理：
  · viewport 加 viewport-fit=cover + 禁缩放（双击/捏合会把页面放大偏移）；
  · apple-mobile-web-app-capable / status-bar-style=black-translucent：主屏幕打开时状态栏透明叠加；
  · html/body/canvas 全部 position:fixed + inset:0 + overflow:hidden，页面不能滚动/偏移；
    html/body 高度用 100dvh 兜底（iOS 15.4+），老版本退回 100%；画布只用 100%（见下方转屏修正）。
  · 主屏幕图标（添加到 iOS 主屏幕后没有图标）：Ren'Py 模板给 8 个尺寸的 apple-touch-icon，
    全是四角透明的圆角图（iOS 不认透明 → 补黑 / 挑图规则不透明）。改为 iOS 标准做法：
    一张 180×180 **不透明** `icons/apple-touch-icon.png`（由 icon-512x512.png 铺黑底生成，圆角由 iOS 自己加），
    index.html 里只留这一条 apple-touch-icon。这一步有单独标记，旧构建再跑一遍也会补上。
  · 主屏幕名：`--home-name 短名` →
    `apple-mobile-web-app-title` + manifest.json 的 short_name。手机桌面只显示 5～6 个字，长标题和系列名会截断成一样；<title> 仍是完整标题。
  · 转屏修正：iOS 主屏幕模式多次转屏后画布像素停在旧方向尺寸、被 CSS 拉伸 → 比例不对时补发 resize，
    转屏期间盖黑幕等画面稳定（网址加 ?rzdebug 显示尺寸调试信息）。
  · 外壳提示多语言：菜单（导入 / 导出存档、下载日志）、加载进度、存档导入导出结果、报错，
    按浏览器语言显示简中 / 繁中 / 日文，其他语言保持英文（不改 renpy-pre.js，用 MutationObserver 替换）。
幂等：每一项有单独标记，已打过的跳过；旧构建再跑一遍会补上新增的项。
"""
import pathlib
import re
import sys

MARK = "<!-- ios-standalone-patch -->"
VIEWPORT = ('<meta name="viewport" content="width=device-width, initial-scale=1.0, '
            'maximum-scale=1.0, user-scalable=no, viewport-fit=cover">')
HEAD_ADD = MARK + """
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <style>
    html, body {
      position: fixed; top: 0; left: 0; right: 0; bottom: 0;
      width: 100%; height: 100%; height: 100dvh;
      margin: 0; padding: 0; overflow: hidden;
      background: #000;
      -webkit-touch-callout: none; -webkit-user-select: none; user-select: none;
      -webkit-tap-highlight-color: transparent;
    }
    #canvas, #overlayDiv, #presplash {
      position: fixed !important; top: 0; left: 0;
      width: 100% !important; height: 100% !important;
    }
    #canvas { touch-action: none; }
    #ContextContainer { position: fixed; top: env(safe-area-inset-top); left: env(safe-area-inset-left); }
  </style>
"""


# 转屏后画面比例异常（iOS 主屏幕打开后多次转屏，偶尔比例不对）：
# Emscripten/SDL 只在 window 的 resize 事件里读一次 innerWidth/innerHeight 重设画布像素大小；
# iOS standalone 转屏时 resize 可能早于布局更新，读到旧方向的尺寸，之后不再补发 → 画布像素停在旧尺寸，
# 而 CSS 把画布拉满新方向 → 拉伸变形。处理：转屏 / resize / visualViewport 变化后分几次检查，
# 画布像素比例与显示比例对不上就补发一次 resize（Emscripten 在处理时现读尺寸）。
# 画布不再用 100dvh（iOS 转屏后 dvh 也可能停在旧值，且与 SDL 读的 innerHeight 不一致），改用 fixed + 100%。
# 调试：网址加 ?rzdebug 在左上角显示 inner / 显示大小 / 画布像素 / 补发次数。
RESIZE_MARK = "<!-- ios-resize-fix -->"
RESIZE_JS = RESIZE_MARK + """
  <script>
  (function () {
    var kicks = 0, dbg = /[?&]rzdebug/.test(location.search), box = null;
    function ratio(w, h) { return h > 0 ? w / h : 0; }
    function info() {
      var c = document.getElementById('canvas');
      if (!c) return null;
      var r = c.getBoundingClientRect();
      return { iw: innerWidth, ih: innerHeight, rw: r.width, rh: r.height, cw: c.width, ch: c.height };
    }
    function stale(i) {
      if (!i || !i.cw || !i.ch || !i.rw || !i.rh) return false;
      var a = ratio(i.rw, i.rh);
      return Math.abs(ratio(i.cw, i.ch) - a) > 0.02 * a || Math.abs(ratio(i.iw, i.ih) - a) > 0.02 * a;
    }
    function show() {
      if (!dbg) return;
      if (!box) {
        box = document.createElement('div');
        box.style.cssText = 'position:fixed;left:4px;top:env(safe-area-inset-top);z-index:99999;' +
          'font:11px/1.3 monospace;color:#0f0;background:rgba(0,0,0,.6);padding:2px 4px;pointer-events:none';
        document.body.appendChild(box);
      }
      var i = info();
      if (i) box.textContent = 'inner ' + i.iw + 'x' + i.ih + ' css ' + Math.round(i.rw) + 'x' +
        Math.round(i.rh) + ' px ' + i.cw + 'x' + i.ch + ' dpr ' + devicePixelRatio + ' kick ' + kicks +
        (stale(i) ? ' STALE' : '') + (hidden ? ' VEIL' : '');
    }
    // 每帧检查，对不上就补发；转屏期间在画布上盖一层黑幕，尺寸稳定、引擎重画后再揭开，
    // 这样不会先露出拉伸的旧画面。不能用 visibility:hidden 藏画布本身：iOS 不合成隐藏的 WebGL 画布，
    // Ren'Py 画面静止时又不重画 → 揭开后一直黑（iPhone 实测）。
    // 每轮最多补发 4 次、间隔 ≥250ms；2.5 秒后无论如何揭开。
    var t0 = 0, lastKick = -1e9, epKicks = 0, raf = 0, hidden = false, land = innerWidth > innerHeight, veil = null;
    function setHidden(h) {
      if (hidden === h) return;
      if (!veil) {
        veil = document.createElement('div');
        veil.style.cssText = 'position:fixed;left:0;top:0;right:0;bottom:0;background:#000;' +
          'z-index:99998;pointer-events:none;display:none';
        document.body.appendChild(veil);
      }
      veil.style.display = h ? 'block' : 'none';
      hidden = h;
    }
    function loop(now) {
      raf = 0;
      var el = now - t0, i = info();
      if (stale(i)) {
        if (epKicks < 4 && now - lastKick > 250) {
          kicks++; epKicks++; lastKick = now; window.dispatchEvent(new Event('resize'));
        }
      } else if (hidden && el > 200 && now - lastKick > 250) {
        setHidden(false);
      }
      show();
      if (el < 2500) raf = requestAnimationFrame(loop); else setHidden(false);
    }
    function begin(hide) {
      t0 = performance.now(); epKicks = 0;
      if (hide) setHidden(true);
      if (!raf) raf = requestAnimationFrame(loop);
    }
    function rotated() {
      var l = innerWidth > innerHeight, r = l !== land;
      land = l;
      return r;
    }
    addEventListener('orientationchange', function () { rotated(); begin(true); });
    addEventListener('resize', function (e) { if (e.isTrusted) begin(rotated()); });
    if (window.visualViewport) visualViewport.addEventListener('resize', function () { begin(rotated()); });
    addEventListener('pageshow', function () { begin(false); });
    if (dbg) setInterval(show, 1000);
  })();
  </script>
"""


# 网页外壳提示本地化（下载、导入导出存档等提示默认都是英文）：
# 文字来自 SDK 的 index.html（右上角菜单）和 renpy-pre.js（printMessage / reportError 写进 #statusTextDiv）。
# 另有 Ren'Py 自己 print 的进度（Unpacking... / Loading script...，经 Module.print 进同一个框）。
# 不改 renpy-pre.js：菜单直接换文字；状态框用 MutationObserver 在显示时把已知英文句子换成译文。
# 语言按 navigator.languages：简中 / 繁中（zh-TW/HK/MO/Hant）/ 日文，其他保持英文。
I18N_MARK = "<!-- web-shell-i18n -->"
I18N_JS = I18N_MARK + """
  <script>
  (function () {
    var langs = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || 'en'];
    var L = null;
    for (var k = 0; k < langs.length && !L; k++) {
      var l = String(langs[k]).toLowerCase();
      if (/^zh-(tw|hk|mo)|^zh-hant/.test(l)) L = 'tw';
      else if (/^zh/.test(l)) L = 'cn';
      else if (/^ja/.test(l)) L = 'ja';
      else if (/^en/.test(l)) L = 'en';
    }
    if (!L || L === 'en') return;
    document.documentElement.lang = { cn: 'zh-CN', tw: 'zh-TW', ja: 'ja' }[L];
    var M = {
      'Import Saves': ['导入存档', '匯入存檔', 'セーブをインポート'],
      'Export Saves': ['导出存档', '匯出存檔', 'セーブをエクスポート'],
      'Download Log': ['下载日志', '下載日誌', 'ログをダウンロード'],
      'Downloading engine...': ['正在下载引擎……', '正在下載引擎……', 'エンジンをダウンロード中…'],
      'Downloading game data...': ['正在下载游戏数据……', '正在下載遊戲資料……', 'ゲームデータをダウンロード中…'],
      'Unpacking...': ['正在解包……', '正在解包……', '展開中…'],
      'Loading script...': ['正在加载剧本……', '正在載入劇本……', 'スクリプトを読み込み中…'],
      'Preloading game files into browser cache...': ['正在把游戏文件预载到浏览器缓存……', '正在將遊戲檔案預載到瀏覽器快取……', 'ゲームファイルをブラウザにキャッシュ中…'],
      'Saves imported successfully.': ['存档导入成功。', '存檔匯入成功。', 'セーブをインポートしました。'],
      'Saves imported - restart game to apply.': ['存档已导入，重新打开游戏后生效。', '存檔已匯入，重新開啟遊戲後生效。', 'セーブをインポートしました。ゲームを再起動すると反映されます。'],
      'Saves exported successfully.': ['存档导出成功。', '存檔匯出成功。', 'セーブをエクスポートしました。'],
      "Couldn't import the savegames: ": ['存档导入失败：', '存檔匯入失敗：', 'セーブをインポートできませんでした：'],
      'Warning: cannot import savegames: write error: ': ['警告：存档导入失败，写入出错：', '警告：存檔匯入失敗，寫入出錯：', '警告：セーブをインポートできません（書き込みエラー）：'],
      'Error syncing IDBFS: ': ['浏览器存储同步出错：', '瀏覽器儲存同步出錯：', 'ブラウザストレージの同期エラー：'],
      'The game may not be able to save properly.': ['游戏可能无法正常存档。', '遊戲可能無法正常存檔。', '正常にセーブできない可能性があります。'],
      'This browser does not support WebAssembly.': ['这个浏览器不支持 WebAssembly，请换用新版 Chrome、Edge、Firefox 或 Safari。', '這個瀏覽器不支援 WebAssembly，請改用新版 Chrome、Edge、Firefox 或 Safari。', 'このブラウザは WebAssembly に対応していません。最新の Chrome・Edge・Firefox・Safari をご利用ください。'],
      'This browser does not support fetch.': ['这个浏览器版本太旧，请换用新版浏览器。', '這個瀏覽器版本太舊，請改用新版瀏覽器。', 'このブラウザは古すぎます。最新のブラウザをご利用ください。'],
      "This browser requires the game to be run from a web server (i.e. double-clicking on index.html won't work).": ['需要通过网页服务器打开游戏，直接双击 index.html 无法运行。', '需要透過網頁伺服器開啟遊戲，直接雙擊 index.html 無法執行。', 'Web サーバー経由で開く必要があります（index.html をダブルクリックしても動きません）。'],
      'The game exited unexpectedly.': ['游戏意外退出了。', '遊戲意外結束了。', 'ゲームが予期せず終了しました。'],
      'The game aborted unexpectedly.': ['游戏意外中止了。', '遊戲意外中止了。', 'ゲームが予期せず中断されました。'],
      'Could not create ~/.renpy/': ['无法创建存档目录', '無法建立存檔目錄', 'セーブフォルダを作成できませんでした'],
      'Could not load game.zip: ': ['游戏数据加载失败：', '遊戲資料載入失敗：', 'ゲームデータを読み込めませんでした：'],
      'Could not download game.zip': ['游戏数据下载失败，请检查网络后刷新重试', '遊戲資料下載失敗，請檢查網路後重新整理', 'ゲームデータをダウンロードできませんでした。通信状況を確認して再読み込みしてください'],
      'More information may be available in the browser console or contained in the log.': ['详细信息可以在浏览器控制台或日志（右上角菜单 → 下载日志）里查看。', '詳細資訊可在瀏覽器主控台或日誌（右上角選單 → 下載日誌）中查看。', '詳細はブラウザのコンソール、またはログ（右上のメニュー → ログをダウンロード）で確認できます。']
    };
    var I = { cn: 0, tw: 1, ja: 2 }[L];
    function esc(s) { return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
    var keys = Object.keys(M).sort(function (a, b) { return b.length - a.length; });
    function tr(html) {
      for (var j = 0; j < keys.length; j++) {
        var e = esc(keys[j]);
        if (html.indexOf(e) >= 0) html = html.split(e).join(esc(M[keys[j]][I]));
      }
      return html;
    }
    function init() {
      var links = document.querySelectorAll('#ContextMenu a');
      for (var n = 0; n < links.length; n++) {
        var t = links[n].textContent.trim();
        if (M[t]) links[n].textContent = M[t][I];
      }
      var box = document.getElementById('statusTextDiv');
      if (box && window.MutationObserver) {
        new MutationObserver(function () {
          var h = box.innerHTML, t = tr(h);
          if (t !== h) box.innerHTML = t;
        }).observe(box, { childList: true, characterData: true, subtree: true });
      }
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  })();
  </script>
"""


def patch_i18n(path: str) -> str:
    s = open(path, encoding="utf-8").read()
    if I18N_MARK in s:
        return ""
    i = s.find("</head>")
    s = s[:i] + I18N_JS + s[i:]
    open(path, "w", encoding="utf-8").write(s)
    return " + 外壳提示多语言"


def patch_resize(path: str) -> str:
    s = open(path, encoding="utf-8").read()
    if RESIZE_MARK in s:
        return ""
    s = s.replace("width: 100% !important; height: 100% !important; height: 100dvh !important;",
                  "width: 100% !important; height: 100% !important;")
    i = s.find("</head>")
    s = s[:i] + RESIZE_JS + s[i:]
    open(path, "w", encoding="utf-8").write(s)
    return " + 转屏修正"


ICON_MARK = "<!-- ios-touch-icon-patch -->"
ICON_LINK = ICON_MARK + '\n  <link rel="apple-touch-icon" sizes="180x180" href="icons/apple-touch-icon.png">\n'


def patch_icon(path: str) -> str:
    """生成不透明 180×180 apple-touch-icon，index.html 只留这一条。"""
    s = open(path, encoding="utf-8").read()
    if ICON_MARK in s:
        return ""
    icons = pathlib.Path(path).parent / "icons"
    src = icons / "icon-512x512.png"
    if not src.exists():
        return "（无 icons/icon-512x512.png，跳过图标）"
    from PIL import Image
    with Image.open(src) as im:
        im = im.convert("RGBA")
        bb = im.getchannel("A").getbbox() or (0, 0) + im.size
        im = im.crop(bb)
        side = max(im.size)
        bg = Image.new("RGBA", (side, side), (0, 0, 0, 255))
        bg.alpha_composite(im, ((side - im.size[0]) // 2, (side - im.size[1]) // 2))
        bg.convert("RGB").resize((180, 180), Image.LANCZOS).save(icons / "apple-touch-icon.png", optimize=True)
    s = re.sub(r'[ \t]*<link rel="apple-touch-icon"[^>]*>\n?', "", s)
    i = s.find("</head>")
    s = s[:i] + ICON_LINK + s[i:]
    open(path, "w", encoding="utf-8").write(s)
    return " + 主屏幕图标"


def patch(path: str) -> str:
    s = open(path, encoding="utf-8").read()
    if MARK in s:
        return "已打过" + patch_icon(path) + patch_resize(path) + patch_i18n(path)
    s, n = re.subn(r'<meta name="viewport"[^>]*>', VIEWPORT, s, count=1)
    if n != 1:
        raise SystemExit(f"{path}: 找不到 viewport meta")
    i = s.find("</head>")
    if i < 0:
        raise SystemExit(f"{path}: 找不到 </head>")
    s = s[:i] + HEAD_ADD + s[i:]
    open(path, "w", encoding="utf-8").write(s)
    return "已打补丁" + patch_icon(path) + patch_resize(path) + patch_i18n(path)


NAME_MARK = "<!-- home-name-patch -->"


def patch_home_name(path: str, name: str) -> str:
    import html, json
    s = open(path, encoding="utf-8").read()
    if NAME_MARK not in s:
        i = s.find("</head>")
        s = s[:i] + NAME_MARK + f'\n  <meta name="apple-mobile-web-app-title" content="{html.escape(name)}">\n' + s[i:]
        open(path, "w", encoding="utf-8").write(s)
    mf = pathlib.Path(path).parent / "manifest.json"
    if mf.exists():
        j = json.loads(mf.read_text(encoding="utf-8"))
        j["short_name"] = name
        mf.write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
    return f" + 主屏幕名「{name}」"


if __name__ == "__main__":
    args = sys.argv[1:]
    home = None
    if "--home-name" in args:
        k = args.index("--home-name")
        home = args[k + 1]
        del args[k:k + 2]
    for p in args:
        print(p, patch(p) + (patch_home_name(p, home) if home else ""))
