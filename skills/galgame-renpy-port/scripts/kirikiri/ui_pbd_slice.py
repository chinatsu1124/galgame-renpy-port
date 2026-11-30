#!/usr/bin/env python3
"""KAGEnvironment 新式界面：<界面>.pbd（KBAD 布局）+ <图集>__pack / __bgN → 每个部件每个状态一张 WebP + 布局 json。

依据：system/uiloader.tjs、buttonlayer.tjs、sliderlayer.tjs。
用法：python3 ui_pbd_slice.py <输出 game 目录> <界面.pbd>... [--atlas 目录1,目录2] [--lang cn] [--json ui.json]
  图集按 --atlas 的顺序找（先找到的优先）；输出 images/ui/<lang>/<界面>/<部件>__<槽>.webp，json 合并写入。
- 状态图：storage 图集按 (cx,cy,cw,ch) 裁切，cr=1 顺时针转 90°，color（高字节 0）= 保留 alpha 换成纯色，
  opacity 乘 alpha；贴到部件框内 (ox,oy)。按钮按槽位（normal/over/on/disable 及 toggle 的 *_on）合成，含 overlay 文字层。
- 没有 storage 的状态（文字区、缩略图位、热点）记成矩形 areas。
"""
import json
import os
import re
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kbad  # noqa: E402
try:
    import tlg as tlgx          # TLG5（scripts/kirikiri/tlg.py）；TLG6 需要另外的解码器（arc_unpacker 有，GPLv3）
except Exception:
    tlgx = None

GAME = '.'

# 槽位 → 候选状态名（整数 = 回退到已解析的槽）
SLOTS = {
    'normal': ('off', 'normal_off', 'normal'),
    'over': ('over_off', 'over', 'normal'),
    'on': ('on_off', 'on', 'over'),
    'disable': ('disable_off', 'disable', 'normal'),
    'normal_on': ('normal_on', 'on', 'over', 'normal'),
    'over_on': ('over_on', 'over', 'normal_on'),
    'on_on': ('on_on', 'on', 'over_on'),
    'disable_on': ('disable_on', 'disable', 'normal_on'),
}
SLOT_NUM = {'normal': 0, 'on': 1, 'over': 2, 'focus': 3, 'disable': 4,
            'normal_on': 8, 'on_on': 9, 'over_on': 10, 'focus_on': 11, 'disable_on': 12}


class Atlas:
    def __init__(self, dirs):
        self.dirs = dirs
        self.cache = {}

    def get(self, storage):
        if storage in self.cache:
            return self.cache[storage]
        im = None
        for d in self.dirs:
            for ext in ('.tlg', '.png', '.jpg', ''):
                p = os.path.join(d, storage + ext)
                if os.path.isfile(p):
                    h = open(p, 'rb').read(4)
                    im = tlgx.load(p) if h[:3] == b'TLG' and tlgx else Image.open(p)
                    im = im.convert('RGBA')
                    break
            if im is not None:
                break
        self.cache[storage] = im
        return im


def num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def state_img(st, atlas):
    """状态 → (RGBA 图, ox, oy) 或 None。"""
    if not isinstance(st, dict) or not st.get('storage'):
        return None
    if num(st.get('opacity'), 255) <= 0:
        return None
    src = atlas.get(st['storage'])
    if src is None:
        return None
    if st.get('cx') is not None:
        cx, cy, cw, ch = (int(round(num(st.get(k)))) for k in ('cx', 'cy', 'cw', 'ch'))
        im = src.crop((cx, cy, cx + cw, cy + ch))
    else:
        im = src
    if st.get('cr'):
        im = im.transpose(Image.Transpose.ROTATE_270)
    c = st.get('color')
    if c is not None and (int(c) & 0xFF000000) == 0:
        c = int(c)
        a = im.getchannel('A')
        im = Image.merge('RGBA', (Image.new('L', im.size, (c >> 16) & 255), Image.new('L', im.size, (c >> 8) & 255),
                                  Image.new('L', im.size, c & 255), a))
    op = num(st.get('opacity'), 255)
    if op < 255:
        a = im.getchannel('A').point(lambda p: p * int(op) // 255)
        im = im.copy()
        im.putalpha(a)
    return im, num(st.get('ox')), num(st.get('oy'))


def composite(size, parts):
    w, h = size
    if w <= 0 or h <= 0:
        # 没有框尺寸：按各图外接
        xs = [(ox, oy, ox + im.size[0], oy + im.size[1]) for im, ox, oy in parts]
        if not xs:
            return None, (0, 0)
        x0, y0 = min(a[0] for a in xs), min(a[1] for a in xs)
        w, h = int(max(a[2] for a in xs) - x0), int(max(a[3] for a in xs) - y0)
        parts = [(im, ox - x0, oy - y0) for im, ox, oy in parts]
    canvas = Image.new('RGBA', (int(w), int(h)), (0, 0, 0, 0))
    for im, ox, oy in parts:
        layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        layer.paste(im, (int(round(ox)), int(round(oy))))
        canvas = Image.alpha_composite(canvas, layer)
    return canvas, (0, 0)


def parse_overlay(s):
    out = {}
    for tok in (s or '').split('|'):
        tok = tok.strip()
        if not tok:
            continue
        if ':' in tok and tok.split(':', 1)[0].strip().isdigit():
            k, v = tok.split(':', 1)
            out.setdefault(int(k), []).append(v)
        else:
            out.setdefault(None, []).append(tok)
    return out


def save(im, rel):
    p = os.path.join(GAME, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    im.save(p + '.tmp', 'WEBP', lossless=True, method=4)
    os.replace(p + '.tmp', p)


def export(job):
    name, lang, pbd, dirs = job
    d = kbad.load(pbd)
    if not isinstance(d, dict):
        return name, lang, None                     # 图层列表型 pbd（立绘、标题 logo、眼罩），不是界面
    res = d.get('result') or {}
    atlas = Atlas(dirs)
    ## names = 前 → 后（第一个在最上）；base 类永远垫底。order = 从下往上的绘制顺序
    names = [n for n in (d.get('names') or list(res)) if n in res]
    names += [n for n in res if n not in names]
    bases = [n for n in names if isinstance(res[n], dict) and res[n].get('class') == 'base']
    order = bases + [n for n in reversed(names) if n not in bases]
    out = {'items': {}, 'order': order, 'evals': d.get('evals')}
    base_rel = f'images/ui/{lang}/{re.sub(r"[^0-9A-Za-z_]", "_", name)}'
    for en, raw in res.items():
        if not isinstance(raw, dict):
            continue
        it = {}
        tpl = res.get(raw.get('copy')) if raw.get('copy') else None
        if isinstance(tpl, dict):
            it.update(tpl)
        it.update({k: v for k, v in raw.items() if v is not None and not (k == 'uistates' and not v)})
        cls = it.get('class') if raw.get('class') == 'copy' and tpl else raw.get('class')
        if raw.get('class') == 'copy' and tpl:
            cls = tpl.get('class')
        states = it.get('uistates') or {}
        w, h = num(it.get('width')), num(it.get('height'))
        e = {'class': cls, 'x': num(it.get('x')), 'y': num(it.get('y')), 'w': w, 'h': h}
        for k in ('groupName', 'target', 'exp', 'onenter', 'onleave', 'visible', 'storage', 'copy', 'vertical',
                  'invert', 'layer', 'overlay', 'storagex', 'storagey'):
            if it.get(k) not in (None, ''):
                e[k] = it[k]
        areas = {}
        for sn, st in states.items():
            if isinstance(st, dict) and not st.get('storage'):
                areas[sn] = [num(st.get('ox')), num(st.get('oy')), num(st.get('w')), num(st.get('h'))]
        if areas:
            e['areas'] = areas
        files = {}
        ov = parse_overlay(it.get('overlay'))
        ## 动态显示的叠层（无数据 / 光标）不合成进按钮各态，单独切出来由界面按状态叠
        dyn = [k for k in ov.get(None, []) if k in ('nodata', 'cursor', 'new', 'lock')]
        if dyn:
            ov[None] = [k for k in ov[None] if k not in dyn]
        if cls in ('button', 'toggle', 'radio'):
            tog = cls in ('toggle', 'radio') or bool(it.get('groupName'))
            slots = ['normal', 'over', 'on']
            if 'disable' in states or 'disable_off' in states or it.get('hasdisable'):
                slots.append('disable')
            if tog:
                slots += ['normal_on', 'over_on', 'on_on']
                if 'disable_on' in states or 'disable' in states:
                    slots.append('disable_on')
            resolved = {}
            for sl in slots:
                st = None
                for k in SLOTS[sl]:
                    if k in states and states[k] and states[k].get('storage'):
                        st = states[k]
                        break
                    if k in resolved and resolved[k] is not None:
                        st = resolved[k]
                        break
                resolved[sl] = st
                parts = []
                for s2 in [st] + [states.get(k) for k in ov.get(None, []) + ov.get(SLOT_NUM[sl], [])]:
                    r = state_img(s2, atlas)
                    if r:
                        parts.append(r)
                if not parts:
                    continue
                im, _ = composite((w, h), parts)
                if im is None:
                    continue
                rel = f'{base_rel}/{re.sub(r"[^0-9A-Za-z_]", "_", en)}__{sl}.webp'
                save(im, rel)
                files[sl] = rel
        elif cls == 'slider':
            e['vertical'] = bool(it.get('vertical')) and str(it.get('vertical')).lower() not in ('false', '0')
            for sk in ('rail', 'base', 'dsrail', 'dsbase', 'normal', 'over', 'on', 'disable'):
                r = state_img(states.get(sk), atlas)
                if r:
                    im, ox, oy = r
                    rel = f'{base_rel}/{re.sub(r"[^0-9A-Za-z_]", "_", en)}__{sk}.webp'
                    save(im, rel)
                    files[sk] = [rel, ox, oy, im.size[0], im.size[1]]
        else:
            parts = []
            if it.get('storage') and cls == 'base':
                r = state_img({'storage': it['storage']}, atlas)
                if r:
                    parts.append((r[0], -num(it.get('storagex')), -num(it.get('storagey'))))
            lay = it.get('layer')
            if lay is not None and states.get(lay):
                r = state_img(states.get(lay), atlas)
                if r:
                    parts.append(r)
            elif cls != 'base':
                for sn, st in states.items():
                    r = state_img(st, atlas)
                    if r:
                        parts.append(r)
                        break
            for k in ov.get(None, []):
                r = state_img(states.get(k), atlas)
                if r:
                    parts.append(r)
            if parts:
                im, _ = composite((w, h) if cls != 'base' or w else (0, 0), parts)
                if im is not None:
                    rel = f'{base_rel}/{re.sub(r"[^0-9A-Za-z_]", "_", en)}.webp'
                    save(im, rel)
                    files['img'] = rel
            ## 其余带图的状态（多状态 layer：比如 sdicon 的各路线图）也单独切出来
            extra = {}
            for sn, st in states.items():
                if sn == lay:
                    continue
                r = state_img(st, atlas)
                if r:
                    im, ox, oy = r
                    rel = f'{base_rel}/{re.sub(r"[^0-9A-Za-z_]", "_", en)}__{re.sub(r"[^0-9A-Za-z_]", "_", sn)}.webp'
                    save(im, rel)
                    extra[sn] = [rel, ox, oy, im.size[0], im.size[1]]
            if extra:
                e['states'] = extra
        if cls in ('button', 'toggle', 'radio'):
            extra = {}
            for sn in set(dyn) | {k for v in ov.values() for k in v if k in ('cursor', 'nodata')}:
                r = state_img(states.get(sn), atlas)
                if r:
                    im, ox, oy = r
                    rel = f'{base_rel}/{re.sub(r"[^0-9A-Za-z_]", "_", en)}__{re.sub(r"[^0-9A-Za-z_]", "_", sn)}.webp'
                    save(im, rel)
                    extra[sn] = [rel, ox, oy, im.size[0], im.size[1]]
            if extra:
                e['states'] = extra
        if files:
            e['files'] = files
        out['items'][en] = e
    return name, lang, out


def main():
    global GAME
    args = [a for a in sys.argv[1:]]
    opts = {}
    for k in ('--atlas', '--lang', '--json'):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    GAME = args[0]
    dirs = tuple((opts.get('--atlas') or '').split(',')) if opts.get('--atlas') else ()
    lang = opts.get('--lang', 'x')
    outp = os.path.join(GAME, opts.get('--json', 'ui.json'))
    meta = json.load(open(outp, encoding='utf-8')) if os.path.exists(outp) else {}
    for p in args[1:]:
        name = os.path.splitext(os.path.basename(p))[0]
        name = name[:-3] if name.endswith('_jp') else name
        _, _, out = export((name, lang, p, dirs or (os.path.dirname(p),)))
        if out is not None:
            meta.setdefault(lang, {})[name] = out
            print(name, len(out['items']), 'items')
    json.dump(meta, open(outp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), default=str)


if __name__ == '__main__':
    main()
