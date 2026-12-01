#!/usr/bin/env python3
"""按钮图字体匹配（逐字定位版）：每个字单独在原图里找最佳位置（x 亚像素 1/4、y ±1），不受字距 / 比例宽度影响；
整行拼回后和原图的白色字身算相关系数（模糊 0.6px）。字号按整行墨迹高度预筛。
用法: match_glyph.py <参考图> <行表 json: [[行号, "文字"], ...]> <候选 json: [[名字, 字体路径, 字重|[...]|null, 字体序号, [加粗4x像素...], [柔化σ...]], ...]> [行高=40] [宽=320] [--dump 名字]
  参考图：每行一段白色文字（透明 / 深色底），例如按钮图集、字库图集拼出的样本行、识字体网站预览图（黑字白底先反相成白字 alpha）。
  环境变量：MG_SIZES=起,止,步 覆盖字号搜索范围；MG_DUMP_DIR 叠图输出目录（默认当前目录）。
  判读：同款字体 0.97–0.99；约 0.92 是风格相近的不同字体。
"""
import json, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

SS = 4


def ref_rows(path, rows, rh, rw):
    a = np.asarray(Image.open(path).convert('RGBA')).astype(np.float32) / 255
    lum = a[..., :3].min(-1) * a[..., 3]
    out = []
    for r, txt in rows:
        L = lum[r * rh:r * rh + rh, 0:rw]
        top = np.array([np.percentile(row[row > 0.45], 90) if (row > 0.45).sum() >= 3 else 1.0 for row in L])
        g = 0.18
        b = np.clip((L - g) / np.maximum(top[:, None] - g, 0.2), 0, 1)
        ys, xs = np.nonzero(b > 0.5)
        out.append((txt, b, (xs.min(), xs.max(), ys.min(), ys.max())))
    return out


def load_font(path, px4, wght, idx):
    f = ImageFont.truetype(path, px4, index=idx)
    if wght is not None:
        try:
            vals = []
            for ax in f.get_variation_axes():
                n = ax.get('name', b'')
                n = n.decode() if isinstance(n, bytes) else str(n)
                vals.append(wght if n.lower().startswith('weight') or n == 'wght' else ax.get('default', ax['minimum']))
            f.set_variation_by_axes(vals)
        except Exception:
            pass
    return f


class Glyphs:
    """某字体某字号下各字的 1x 图（4 个水平亚像素相位），坐标原点 = 笔位 / 基线。"""
    def __init__(self, font, size, stroke=0, blur=0.0):
        self.font, self.size, self.cache, self.stroke, self.blur = font, size, {}, stroke, blur
        self.pad = int(size * 1.5) + 4

    def get(self, ch, phase):
        k = (ch, phase)
        if k not in self.cache:
            P = self.pad
            W = (P * 2 + int(self.size * 2)) * SS
            im = Image.new('L', (W, W), 0)
            ImageDraw.Draw(im).text((P * SS + phase, P * SS), ch, font=self.font, fill=255, anchor='ls', stroke_width=self.stroke, stroke_fill=255)
            a = np.asarray(im, np.float32) / 255
            a = a.reshape(W // SS, SS, W // SS, SS).mean((1, 3))
            if self.blur:
                a = ndimage.gaussian_filter(a, self.blur)
                a = np.clip(a * (1 + self.blur * 0.6), 0, 1)     # 柔化后补回字重（Photoshop 平滑 / 浑厚不减重）
            ys, xs = np.nonzero(a > 0.02)
            if len(ys) == 0:
                self.cache[k] = None
            else:
                y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
                self.cache[k] = (a[y0:y1, x0:x1], x0 - P, y0 - P)   # 图, 相对笔位 dx, 相对基线 dy
        return self.cache[k]


def corr(p, q):
    p = p - p.mean(); q = q - q.mean()
    d = np.linalg.norm(p) * np.linalg.norm(q)
    return float(p @ q / d) if d > 1e-9 else 0.0


def fit_row(gl, txt, ref, rb):
    rx0, rx1, ry0, ry1 = rb
    H, W = ref.shape
    # 基线：整行渲染墨迹顶 = 原图墨迹顶
    tops = [gl.get(c, 0)[2] for c in txt if c != ' ' and gl.get(c, 0)]
    bots = [gl.get(c, 0)[2] + gl.get(c, 0)[0].shape[0] for c in txt if c != ' ' and gl.get(c, 0)]
    if not tops:
        return -1, None
    if abs((max(bots) - min(tops)) - (ry1 - ry0 + 1)) > 2:
        return None, None
    base = ry0 - min(tops)
    comp = np.zeros_like(ref)
    cur = rx0 - 1.0
    for c in txt:
        if c == ' ':
            cur += gl.font.getlength(' ') / SS * 0.6
            continue
        best = None
        for xi in np.arange(cur - 3, cur + gl.size * 0.6 + 4, 1.0):
            for ph in range(SS):
                g = gl.get(c, ph)
                if g is None:
                    continue
                img, dx, dy = g
                for yy in (-1, 0, 1):
                    X = int(np.floor(xi)) + dx; Y = base + dy + yy
                    h, w = img.shape
                    if X < 0 or Y < 0 or X + w > W or Y + h > H:
                        continue
                    x0, y0 = max(X - 1, 0), max(Y - 1, 0)
                    x1, y1 = min(X + w + 1, W), min(Y + h + 1, H)
                    win = np.zeros((y1 - y0, x1 - x0), np.float32)
                    win[Y - y0:Y - y0 + h, X - x0:X - x0 + w] = img
                    s = corr(win.ravel(), ref[y0:y1, x0:x1].ravel())
                    if best is None or s > best[0]:
                        best = (s, X, Y, img)
        if best is None:
            return -1, None
        _, X, Y, img = best
        h, w = img.shape
        comp[Y:Y + h, X:X + w] = np.maximum(comp[Y:Y + h, X:X + w], img)
        cur = X + w
    return corr(ndimage.gaussian_filter(comp, 0.6).ravel(), ndimage.gaussian_filter(ref, 0.6).ravel()), comp


def main():
    argv = sys.argv[1:]
    dump = None
    if '--dump' in argv:
        i = argv.index('--dump'); dump = argv[i + 1]; del argv[i:i + 2]
    args = argv
    img, rows, cands = args[0], json.load(open(args[1], encoding='utf-8')), json.load(open(args[2], encoding='utf-8'))
    rh = int(args[3]) if len(args) > 3 else 40
    rw = int(args[4]) if len(args) > 4 else 320
    refs = ref_rows(img, rows, rh, rw)
    res = []
    for cand in cands:
        name, path, wghts, idx = cand[:4]
        strokes = cand[4] if len(cand) > 4 else [0]
        blurs = cand[5] if len(cand) > 5 else [0.0]
        if dump and name != dump:
            continue
        for w, st, bl in [(w, st, bl) for w in (wghts if isinstance(wghts, list) else [wghts]) for st in strokes for bl in blurs]:
            best = None
            # 字号搜索范围：环境变量 MG_SIZES=起,止,步 覆盖；否则按行高（页标等小字 10–20，按钮 19–31）
            for size in (np.arange(*[float(x) for x in os.environ['MG_SIZES'].split(',')]) if os.environ.get('MG_SIZES') else (np.arange(10, 20, 0.5) if rh < 30 else np.arange(19, 31, 0.5))):
                try:
                    gl = Glyphs(load_font(path, int(round(size * SS)), w, idx), size, st, bl)
                except Exception as e:
                    print('ERR', name, e, flush=True); break
                scs, comps = [], []
                for txt, ref, rb in refs:
                    s, comp = fit_row(gl, txt, ref, rb)
                    if s is None:
                        scs = None; break
                    scs.append(s); comps.append(comp)
                if scs is None:
                    continue
                m = float(np.mean(scs))
                if best is None or m > best[0]:
                    best = (m, size, comps, scs)
            if best:
                res.append((best[0], name + ('' if not st else ' +%.2fpx' % (st / SS)) + ('' if not bl else ' 柔%.1f' % bl), w, best[1]))
                print('%.4f  %-30s wght=%-5s size=%.1f  rows=%s' % (best[0], res[-1][1], w, best[1], ' '.join('%.2f' % x for x in best[3])), flush=True)
                if dump:
                    st = [np.hstack([ref, np.ones((ref.shape[0], 4)), c]) for (t, ref, rb), c in zip(refs, best[2])]
                    Image.fromarray((np.vstack(st) * 255).astype(np.uint8)).resize((st[0].shape[1] * 3, sum(s.shape[0] for s in st) * 3), Image.NEAREST).save(os.path.join(os.environ.get('MG_DUMP_DIR', '.'), 'dump_%s_%s.png' % (name.replace(' ', '_'), w or 0)))
    print('==== 排名')
    for r in sorted(res, key=lambda r: -r[0])[:25]:
        print('%.4f  %-30s wght=%-5s size=%.1f' % r)


if __name__ == '__main__':
    main()
