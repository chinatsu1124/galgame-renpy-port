r"""Ren'Py Web 构建的 index.html 补 iOS 适配（web_build 之后、部署之前跑）。

    python3 patch_web_index_ios.py <web_build_dir>/index.html [...]

问题（iPhone 实测）：iOS 不支持网页元素全屏（Fullscreen API 只给 <video>），
「添加到主屏幕」后以 standalone 打开时，Ren'Py 模板的页面会被系统整体下推一截（顶部露出
html 底色 #444），画布仍按整屏高度 → 底部对话框被切掉一半。

处理：
  · viewport 加 viewport-fit=cover + 禁缩放（双击/捏合会把页面放大偏移）；
  · apple-mobile-web-app-capable / status-bar-style=black-translucent：主屏幕打开时状态栏透明叠加；
  · html/body/canvas 全部 position:fixed + inset:0 + overflow:hidden，页面不能滚动/偏移；
    高度用 100dvh 兜底（iOS 15.4+），老版本退回 100%。
  · 主屏幕图标（添加到 iOS 主屏幕后没有图标）：Ren'Py 模板给 8 个尺寸的 apple-touch-icon，
    全是四角透明的圆角图（iOS 不认透明 → 补黑 / 挑图规则不透明）。改为 iOS 标准做法：
    一张 180×180 **不透明** `icons/apple-touch-icon.png`（由 icon-512x512.png 铺黑底生成，圆角由 iOS 自己加），
    index.html 里只留这一条 apple-touch-icon。这一步有单独标记，旧构建再跑一遍也会补上。
  · 主屏幕名：`--home-name 短名` →
    `apple-mobile-web-app-title` + manifest.json 的 short_name。手机桌面只显示 5～6 个字，长标题和系列名会截断成一样；<title> 仍是完整标题。
幂等：已打过补丁的文件跳过。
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
      width: 100% !important; height: 100% !important; height: 100dvh !important;
    }
    #canvas { touch-action: none; }
    #ContextContainer { position: fixed; top: env(safe-area-inset-top); left: env(safe-area-inset-left); }
  </style>
"""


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
        return "已打过" + patch_icon(path)
    s, n = re.subn(r'<meta name="viewport"[^>]*>', VIEWPORT, s, count=1)
    if n != 1:
        raise SystemExit(f"{path}: 找不到 viewport meta")
    i = s.find("</head>")
    if i < 0:
        raise SystemExit(f"{path}: 找不到 </head>")
    s = s[:i] + HEAD_ADD + s[i:]
    open(path, "w", encoding="utf-8").write(s)
    return "已打补丁" + patch_icon(path)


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
