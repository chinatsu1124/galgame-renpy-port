#!/usr/bin/env python3
"""给 Ren'Py 工程生成各平台图标（替换 Ren'Py 默认图标；发布前由 scripts/common/check_icons.py 检查）。

  python3 scripts/common/make_icons.py <工程目录> --art <主视觉图> --crop X,Y,边长 [--logo <透明 logo>] [--presplash <图>]
          [--desktop] [--web]
  python3 scripts/common/make_icons.py <工程目录> --fill-missing     只补缺的文件（用已有 web-icon.png / web-presplash），不动已有的
android-icon_background.png（432²，主视觉方形裁切）+ android-icon_foreground.png（432² 透明，logo 放在安全区底部）
+ android-icon_mask.png；android-presplash.jpg（--presplash，缺省用 web-presplash）。
--web：web-icon.png（512²，主视觉 + logo）；--desktop：icon.ico（16–256）与 icon.icns（需要 png2icns 或 Pillow 支持）。
"""
import argparse
import os

from PIL import Image


def square(art, crop, n):
    x, y, s = crop
    return art.crop((x, y, x + s, y + s)).resize((n, n), Image.LANCZOS)


def logo_layer(logo, n, safe=0.6667, width=0.92, bottom=0.04):
    """logo 放进自适应图标的安全区（中间 2/3）底部。"""
    out = Image.new('RGBA', (n, n), (0, 0, 0, 0))
    if logo is None:
        return out
    bb = logo.getbbox()
    logo = logo.crop(bb) if bb else logo
    sz = int(n * safe)
    w = int(sz * width)
    h = int(logo.size[1] * w / logo.size[0])
    lg = logo.resize((w, h), Image.LANCZOS)
    x0 = (n - sz) // 2
    out.alpha_composite(lg, (x0 + (sz - w) // 2, x0 + sz - h - int(sz * bottom)))
    return out


def fill_missing(P):
    def has(*names):
        return any(os.path.exists(os.path.join(P, n)) for n in names)
    src = os.path.join(P, 'web-icon.png')
    icon = Image.open(src).convert('RGBA') if os.path.exists(src) else None
    done = []
    if icon is not None and not has('icon.ico'):
        icon.resize((256, 256), Image.LANCZOS).save(os.path.join(P, 'icon.ico'),
                                                   sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        done.append('icon.ico')
    if icon is not None and not has('icon.icns'):
        icon.resize((512, 512), Image.LANCZOS).save(os.path.join(P, 'icon.icns'))
        done.append('icon.icns')
    if icon is not None and not has('android-icon_foreground.png'):
        fg = Image.new('RGBA', (432, 432), (0, 0, 0, 0))
        fg.alpha_composite(icon.resize((288, 288), Image.LANCZOS), (72, 72))
        fg.save(os.path.join(P, 'android-icon_foreground.png'))
        Image.new('RGBA', (432, 432), (0, 0, 0, 255)).save(os.path.join(P, 'android-icon_background.png'))
        done.append('android-icon_*')
    if not has('android-presplash.jpg', 'android-presplash.png'):
        ps = next((os.path.join(P, f) for f in ('web-presplash.jpg', 'web-presplash.png') if has(f)), None)
        if ps:
            Image.open(ps).convert('RGB').save(os.path.join(P, 'android-presplash.jpg'), quality=90)
            done.append('android-presplash.jpg')
    print(P, 'filled:', done or 'nothing')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--art')
    ap.add_argument('--crop')
    ap.add_argument('--fill-missing', action='store_true')
    ap.add_argument('--logo')
    ap.add_argument('--logo-width', type=float, default=0.92, help='logo 占安全区宽度的比例')
    ap.add_argument('--presplash')
    ap.add_argument('--web', action='store_true')
    ap.add_argument('--desktop', action='store_true')
    a = ap.parse_args()
    P = a.project
    if a.fill_missing:
        return fill_missing(P)
    art = Image.open(a.art).convert('RGBA')
    crop = [int(v) for v in a.crop.split(',')]
    logo = Image.open(a.logo).convert('RGBA') if a.logo else None
    bg = square(art, crop, 432)
    bg.save(os.path.join(P, 'android-icon_background.png'))
    logo_layer(logo, 432, width=a.logo_width).save(os.path.join(P, 'android-icon_foreground.png'))
    Image.new('RGBA', (432, 432), (255, 255, 255, 255)).save(os.path.join(P, 'android-icon_mask.png'))
    ps = a.presplash or next((os.path.join(P, f) for f in ('web-presplash.jpg', 'web-presplash.png') if os.path.exists(os.path.join(P, f))), None)
    if ps:
        Image.open(ps).convert('RGB').save(os.path.join(P, 'android-presplash.jpg'), quality=90)
    full = square(art, crop, 512)
    full.alpha_composite(logo_layer(logo, 512, safe=0.86, width=a.logo_width))
    if a.web:
        ## 要带透明通道：RGB24 的源图会被 SDK 的网页图标缩放读错（偏粉、假透明）
        full.convert('RGBA').save(os.path.join(P, 'web-icon.png'))
    if a.desktop:
        full.save(os.path.join(P, 'icon.ico'), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        try:
            full.resize((512, 512)).save(os.path.join(P, 'icon.icns'))
        except Exception as e:
            print('icns skipped:', e)
    full.convert('RGB').save(os.path.join(P, '.icon_preview.jpg'), quality=85)
    print('icons written to', P)


if __name__ == '__main__':
    main()
