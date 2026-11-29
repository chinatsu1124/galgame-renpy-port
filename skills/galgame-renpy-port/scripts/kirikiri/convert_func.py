#!/usr/bin/env python3
"""KAGEnvironment 界面拼装脚本（uipsd/_func/*.func，UILoader 用）→ 控件表 json。

用法：
  python3 convert_func.py <pimg.json> <func 目录> <输出.json> <界面名>... [--langs jp,cn,en,tw]

<pimg.json>：{ "<界面名>[_<语言>]": {"layers": [ {name, left, top, width, height, layer_id, group_layer_id, img}, ... ]} }
  —— 用 psb.py 读出 .pimg 后，把每个图层的像素另存成图片，路径写进 img（没有像素的图层 img 为 null）。
  同名图层的 same_image 要先解析成实际像素块。

只实现系统界面常用的子集：
  ui,<pimg 图层路径>,<目标>[,<条件>]   目标写法：
      @名字[:状态…][/类型]           直接绑定到控件「名字」的某个状态槽
      $宏@后缀[:状态][/类型]        宏的一个部件（展开时控件名 = 前缀 + 后缀）
      #宏@后缀[:状态]               同上，同时把这个图层的左上角定为宏的基准点
      <宏>前缀                       把宏展开到这个（占位）图层的位置：偏移 = 占位左上 − 宏基准
    条件 `变量=="值"` 的绑定另起控件名「名字@值」（如 extra 的 _curTab=="scene"）。
  rgrp,组名,控件…    单选组        func,控件,k,v,…    控件属性（exp / name / value / min / max …）
  tpov,控件,类型     覆盖控件类型   part,组名,控件…    逻辑分组
注意：设置页的单选常把 pimg 的「:defo」绑到控件的「on」（选中显示原图层的 defo 图），以 .func 为准，不要再反转。
输出：{ "<界面>_<语言>": {"controls": {名: {"type":…, "st": {状态: [图, x, y, w, h]}}}, "rgrp": {…}, "func": {…}, "part": {…}} }
"""
import json
import os
import re
import sys

FUNC = None
LANGS = ('jp', 'cn', 'en', 'tw')

DST = re.compile(r'^([@$#])([^:/@]*)(?:@([^:/]*))?((?::[^:/]+)*)(?:/(\w+))?((?::[^:/]+)*)$')


def layer_paths(m):
    ids = {l['layer_id']: l for l in m['layers']}
    out = []
    for l in m['layers']:
        names = [l['name'].strip()]
        g = ids.get(l.get('group_layer_id'))
        while g:
            names.append(g['name'].strip())
            g = ids.get(g.get('group_layer_id'))
        out.append(('/'.join(reversed(names)), l))
    return out


def find_layer(paths, src):
    src = src.strip()
    for p, l in paths:
        if p == src:
            return l
    for p, l in paths:                      # 允许省略外层组
        if p.endswith('/' + src):
            return l
    norm = lambda s: s.replace('/', '_')    # UILoader 把图层名里的 '/' 当 '_'（'@helptext/lay:rect' ↔ '@helptext_lay:rect'）
    for p, l in paths:
        if norm(p) == norm(src) or norm(p).endswith('_' + norm(src)):
            return l
    return None


def entry(l, dx=0, dy=0):
    return [l.get('img'), l['left'] + dx, l['top'] + dy, l['width'], l['height']]


def convert(fname, m):
    path = os.path.join(FUNC, fname + '.func')
    lines = open(path, encoding='utf-8-sig').read().splitlines()
    paths = layer_paths(m)
    controls, rgrp, func, part, macros, missing = {}, {}, {}, {}, {}, []

    def put(name, state, typ, e):
        c = controls.setdefault(name, {'type': None, 'st': {}})
        c['st'][state] = e
        if typ and typ not in ('lay',):
            c['type'] = typ

    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('#') and not line.startswith('#+'):
            continue
        f = [x.strip() for x in line.split(',')]
        cmd = f[0]
        if cmd == 'ui' and len(f) >= 3:
            src, dst = f[1], f[2]
            lay = find_layer(paths, src)
            if lay is None:
                missing.append(src)
                continue
            if dst.startswith('<'):
                mm = re.match(r'<(\w+)>(\w*)', dst)
                mac = macros.get(mm.group(1))
                if not mac:
                    missing.append('macro:' + dst)
                    continue
                bx, by = mac['base'] if mac.get('base') else (
                    min(p[3][1] for p in mac['parts']), min(p[3][2] for p in mac['parts']))
                dx, dy = lay['left'] - bx, lay['top'] - by
                for suf, st, typ, e in mac['parts']:
                    put(mm.group(2) + suf, st, typ, [e[0], e[1] + dx, e[2] + dy, e[3], e[4]])
                continue
            if dst[:1] not in '@$#':
                dst = '@' + dst
            mm = DST.match(dst)
            if not mm:
                missing.append('dst:' + dst)
                continue
            kind, name, suf, st1, typ, st2 = mm.groups()
            if typ in ('rad', 'radio'):
                st2 = ''                            # 'page0:on/rad:page'：rad 后面是单选组名
            states = (st1 + st2).strip(':')
            cond = f[3] if len(f) > 3 else ''
            m2 = re.match(r'\s*(\w+)\s*==\s*"([^"]*)"', cond)
            if m2:
                name = '%s@%s' % (name, m2.group(2))   # 条件绑定（extra 的 _curTab=="scene"）另起一个控件名
            if not states:
                states = 'lay' if typ == 'lay' else 'defo'
            if kind == '@':
                put(name, states, typ, entry(lay))
            else:
                mac = macros.setdefault(name, {'parts': [], 'base': None})
                mac['parts'].append((suf or '', states, typ, entry(lay)))
                if kind == '#':
                    mac['base'] = (lay['left'], lay['top'])
        elif cmd == 'rgrp':
            rgrp[f[1]] = [x for x in f[2:] if x]
        elif cmd == 'func':
            kv = {}
            rest = [x for x in f[2:]]
            for i in range(0, len(rest) - 1, 2):
                if rest[i]:
                    kv[rest[i]] = rest[i + 1]
            func.setdefault(f[1], {}).update(kv)
        elif cmd == 'tpov':
            controls.setdefault(f[1], {'type': None, 'st': {}})['type'] = f[2]
        elif cmd == 'part':
            part[f[1]] = [x for x in f[2:] if x]
    ## func 的 name 是控件的「对外名」（帮助文本 / 绑定名），这里也记一份
    return {'controls': controls, 'rgrp': rgrp, 'func': func, 'part': part, 'missing': missing}


def main():
    global FUNC, LANGS
    args = [a for a in sys.argv[1:]]
    if '--langs' in args:
        i = args.index('--langs')
        LANGS = tuple(args[i + 1].split(','))
        del args[i:i + 2]
    if len(args) < 4:
        sys.exit(__doc__)
    pimg_path, FUNC, out_path = args[:3]
    files = args[3:]
    pimg = json.load(open(pimg_path, encoding='utf-8'))
    out = {}
    for fname in files:
        for lang in LANGS:
            key = f'{fname}_{lang}'
            m = pimg.get(key) or pimg.get(fname)
            if not m:
                continue
            r = convert(fname, m)
            if r['missing']:
                print(key, 'missing', r['missing'][:8], file=sys.stderr)
            r.pop('missing')
            out[key] = r
    with open(out_path, 'w', encoding='utf-8') as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(',', ':'))
    print('ui', len(out))


if __name__ == '__main__':
    main()
