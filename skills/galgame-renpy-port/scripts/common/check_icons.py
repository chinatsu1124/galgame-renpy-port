#!/usr/bin/env python3
"""发布前检查：工程的各平台图标都存在、且不是 Ren'Py 默认图标；web-icon.png 须为正方形且边长 ≥512；可选检查打出来的 APK 里的启动图标。

  python3 scripts/common/check_icons.py <工程目录> [--sdk <Ren'Py SDK>] [--apk <xxx.apk>]
退出码 1 = 有问题（打包脚本 打包前调用，失败就不打）。
"""
import argparse
import hashlib
import io
import os
import sys
import zipfile

from PIL import Image

NEED = {
    'windows': ['icon.ico'],
    'mac': ['icon.icns'],
    'web': ['web-icon.png', ('web-presplash.jpg', 'web-presplash.png', 'web-presplash.webp')],
    'android': ['android-icon_foreground.png', 'android-icon_background.png', ('android-presplash.jpg', 'android-presplash.png')],
}


def ahash(im, n=16):
    im = im.convert('RGBA')
    bg = Image.new('RGBA', im.size, (128, 128, 128, 255))
    bg.alpha_composite(im)
    g = bg.convert('L').resize((n, n), Image.LANCZOS)
    px = list(g.tobytes())
    m = sum(px) / len(px)
    return [p > m for p in px]


def flat(im):
    from PIL import ImageStat
    return max(ImageStat.Stat(im.convert('RGB').resize((64, 64))).stddev) < 6


def similar(a, b):
    if flat(a) or flat(b):
        return False          # 纯色图（自适应图标的背景层）不比纹理，只比文件
    ha, hb = ahash(a), ahash(b)
    return sum(x == y for x, y in zip(ha, hb)) / len(ha) > 0.92


def defaults(sdk):
    out = []
    for rel in ('rapt/templates/android-icon_foreground.png', 'rapt/templates/android-icon_background.png',
                'rapt/templates/renpy-presplash.jpg', 'rapt/templates/pygame-presplash.jpg', 'web/web-presplash.jpg',
                'the_question/android-icon_foreground.png', 'launcher/game/images/logo.png'):
        p = os.path.join(sdk, rel)
        if os.path.exists(p):
            out.append((rel, open(p, 'rb').read()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--sdk', default=os.path.expanduser('~/.cache/renpy-sdk-8.5.2'))
    ap.add_argument('--apk')
    a = ap.parse_args()
    bad = []
    dfl = defaults(a.sdk)
    dfl_md5 = {hashlib.md5(b).hexdigest(): r for r, b in dfl}
    dfl_im = [(r, Image.open(io.BytesIO(b))) for r, b in dfl if not r.endswith('.jpg') or True]
    for plat, files in NEED.items():
        for f in files:
            alts = f if isinstance(f, tuple) else (f,)
            hit = [x for x in alts if os.path.exists(os.path.join(a.project, x))]
            if not hit:
                bad.append(f'{plat}: 缺 {" / ".join(alts)}（会用 Ren\'Py 默认图）')
                continue
            p = os.path.join(a.project, hit[0])
            b = open(p, 'rb').read()
            if hashlib.md5(b).hexdigest() in dfl_md5:
                bad.append(f'{plat}: {hit[0]} 和 Ren\'Py 默认 {dfl_md5[hashlib.md5(b).hexdigest()]} 相同')
                continue
            try:
                im = Image.open(p)
                im.load()
            except Exception as e:
                bad.append(f'{plat}: {hit[0]} 读不出来 {e}')
                continue
            for r, d in dfl_im:
                if similar(im, d):
                    bad.append(f'{plat}: {hit[0]} 看起来就是 Ren\'Py 默认图（{r}）')
                    break
            if hit[0] == 'web-icon.png':
                w, h = im.size
                if w != h or w < 512:
                    bad.append(
                        f'web: web-icon.png 是 {w}×{h}，要正方形且边长 ≥512'
                        '（缺文件会静默用默认图；太小或不是正方形会让 web_build 失败）')
    if a.apk:
        ## AAPT2 会把 res/ 下的文件名混淆（res/0Z.png），只能按内容找：
        ## 必须有和本作前景 / 背景层相似的图，且不能有和 Ren'Py 默认前景相似的图
        z = zipfile.ZipFile(a.apk)
        ims = []
        for n in z.namelist():
            if n.startswith('res/') and n.endswith(('.png', '.webp')) and not n.endswith('.9.png'):
                try:
                    im = Image.open(io.BytesIO(z.read(n)))
                    im.load()
                except Exception:
                    continue
                if min(im.size) >= 48:
                    ims.append((n, im))
        mine = [Image.open(os.path.join(a.project, f)) for f in ('android-icon_foreground.png', 'android-icon_background.png')
                if os.path.exists(os.path.join(a.project, f))]
        dfg = [d for r, d in dfl_im if r.endswith('android-icon_foreground.png')]
        if not any(similar(im, m) for _, im in ims for m in mine):
            bad.append('apk: 找不到本作的启动图标（res/ 里没有和 android-icon_* 相似的图）')
        for n, im in ims:
            if any(similar(im, d) for d in dfg) and not any(similar(im, m) for m in mine):
                bad.append(f'apk: {n} 是 Ren\'Py 默认启动图标')
                break
    if bad:
        print('图标检查失败：')
        for x in bad:
            print('  -', x)
        sys.exit(1)
    print('图标检查通过：', a.project)


if __name__ == '__main__':
    main()
