## 逐字显示的切线自动计算（通用模板：不依赖任何游戏变量；用法见 scripts/renpy_text/README.md）
##
## 背景：负 line_spacing 让相邻两行的字框重叠。Ren'Py 8.5.2 GL2 逐字显示正在打第 n 行时，只绘制纹理的
## 「0 .. line.y + line.height + line_overlap_split」这一段（text.py Layout.get_blits/mesh：描边宽度 + line.y + line.height + split），
## 而整段文字的纹理里第 n+1 行的墨迹已经画好了：
##   split 太小 → 第 n 行下沿（描边、g/y/j、逗号）被切掉；  split 太大 → 第 n+1 行上沿提前露出几像素。
## 正确值取决于字体、字号、描边、行距，换一项就变，不能手调。
##
## 本函数用 Ren'Py 自己的排版和字体渲染（Layout + 截获它生成的纹理表面）量出一组代表字形的真实墨迹上下沿，
## 求出「第 n 行墨迹不被切」与「第 n+1 行墨迹不提前露」两个边界，把 split 设在间隙正中。
## 两行墨迹本身重叠（没有间隙）时在日志里报警，并取折中值。
##
## 用法：把本文件原样放进工程的 game/，再在任意 .rpy 里（init 优先级 ≤ 999）接入一次：
##     init 999 python:
##         auto_line_split_install(["say_dialogue", "nvl_dialogue"], variants=[{}, {"font": "cn.otf"}])
## variants：同一样式要兼顾的多套属性（例如多语言字体）；取各套间隙的交集，没有就不写。
## 计算要等 renpy.display.draw 建好（init 阶段它还是 None，字号缩放不对），所以 auto_line_split_install 挂在第一次交互开始时算；
## 切换语言会把样式恢复成 init 备份（运行时写的属性丢失），所以每次交互开始时检查，不一致就写回并 style.rebuild()。
init -10 python:
    import renpy.text.text as _ts_text

    # 代表字形：汉字（含高、低、满格字）、假名（含小假名、拗音、促音）、全角/半角标点、引号括号、省略号、破折号、
    # 拉丁大小写（含 g y j p q 下行字母和 f l 高字母）、数字、波浪线/星号等。
    AUTO_SPLIT_TOP = (
        u"国魔愛龍鬱體贔屭鬻驫鸞「」『』（）【】〈〉《》“”‘’！？ABCDEFGHIJKLMNOPQRSTUVWXYZbdfhklt0123456789ぁぃぅぇぉっゃゅょァィゥェォッャュョ"
        u"あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ"
        u"アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲンー〜～・"
    )
    AUTO_SPLIT_BOTTOM = (
        u"gjpqyQ，。、．，;,.…⋯―—ー～「」『』（）【】()[]{}|ぁぃぅぇぉっゃゅょァィゥェォッャュョ国魔愛龍鬱體贔屭鬻驫鸞"
        u"あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ"
        u"アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲンABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    )

    # 「常规体」：满格汉字和假名。最坏字形（「」、g/y/j、顿号句号等）只在极端组合下才会碰到相邻行。
    AUTO_SPLIT_BODY = (
        u"国魔愛龍鬱體贔屭鬻驫鸞一二三人口日月山川水火木金土天地大小中学校生先私彼女男"
        u"あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでどばびぶべぼ"
        u"アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン"
    )

    import contextlib

    class _NullDraw(object):
        """init 阶段 renpy.display.draw 还是 None：给 Layout 一个最小的替身（不画任何东西，只让排版和字形渲染跑通）。"""
        info = {"models": False}

        def load_texture(self, surf, *a, **k):
            return None

        def mutated_surface(self, surf):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

    @contextlib.contextmanager
    def _ts_capture(captured):
        """临时替换 renpy.display.draw：转发一切，只截获 load_texture 收到的文字表面
        （GL2Draw 的属性是只读的，不能直接换 load_texture；init 阶段 draw 为 None 时用 _NullDraw）。"""
        real = renpy.display.draw
        base = real if real is not None else _NullDraw()

        class _Proxy(object):
            def __getattr__(self, name):
                return getattr(base, name)

            def load_texture(self, surf, *a, **k):
                captured.append(surf)
                return base.load_texture(surf, *a, **k)

        renpy.display.draw = _Proxy()
        try:
            yield
        finally:
            renpy.display.draw = real

    def _ts_ink_rows(text_str, **props):
        """用 Ren'Py 自己的 Layout 渲染一行字，返回 (首行 y, 高, 基线, 描边最大值, 墨迹上沿行, 墨迹下沿行(含)，都以纹理表面行号计)。"""
        captured = []
        with _ts_capture(captured):
            t = _ts_text.Text(text_str.replace(u"[", u"[[").replace(u"{", u"{{"), **props)
            t.update()
            L = _ts_text.Layout(t, 32000, 400, {}, drawable_res=False)
        line = L.lines[0]
        pad = 0
        # 每个 (描边宽度, 颜色) 一张纹理表面，按 L.outlines 的顺序创建；表面四周多留了 o 像素，绘制时再减回去，
        # 所以「文字坐标系」里的行号 = 表面行号 - o。
        keys = []
        for o, color, xo, yo in L.outlines:
            if (o, color) not in keys:
                keys.append((o, color))
        top = None
        bot = None
        for i, surf in enumerate(captured):
            o = keys[i][0] if i < len(keys) else 0
            w, h = surf.get_size()
            ga = surf.get_at
            for r in range(h):
                if any(ga((x, r))[3] for x in range(w)):
                    r -= o
                    if top is None or r < top:
                        top = r
                    if bot is None or r > bot:
                        bot = r
        return line.y, line.height, line.baseline, pad, top, bot, L

    def auto_line_overlap_split(style_name, variants=None, probe_top=None, probe_bottom=None, apply=True, log=True):
        """计算并（apply=True 时）写回 style.<style_name>.line_overlap_split，返回 (split, lo, hi)。
        lo = 第 n 行墨迹不被切的最小 split；hi = 第 n+1 行墨迹不提前露的最大 split（都用虚拟像素）。"""
        probe_top = probe_top or AUTO_SPLIT_TOP
        probe_bottom = probe_bottom or AUTO_SPLIT_BOTTOM
        st = getattr(renpy.store.style, style_name)
        los, his, los_n, his_n = [], [], [], []
        for var in (variants or [{}]):
            props = dict(var)
            props["style"] = st
            props["line_overlap_split"] = 0
            # 两行的几何：直接让 Ren'Py 排两行，取第 1 行的 y/height 和基线
            two = _ts_text.Text(u"国\n国", **props)
            two.update()
            with _ts_capture([]):
                L2 = _ts_text.Layout(two, 32000, 400, {}, drawable_res=False)
            P = L2.lines[1].y - L2.lines[0].y          # 两行基线间距（含 line_spacing / line_leading）
            B = L2.lines[0].baseline - L2.lines[0].y    # 第 1 行基线距行顶
            ov = L2.oversample or 1.0
            _, _, base_t, pad_t, top_t, _, _ = _ts_ink_rows(probe_top, **props)
            _, _, base_b, pad_b, _, bot_b, _ = _ts_ink_rows(probe_bottom, **props)
            # 以基线为原点的墨迹范围（含描边）：上沿（负）、下沿（正，含最后一行像素 +1）
            rel_top = (top_t - pad_t - base_t) / ov
            rel_bot = (bot_b + 1 - pad_b - base_b) / ov
            lo = (B + rel_bot * ov - P) / ov
            hi = (B + rel_top * ov) / ov
            # 常规体：满格汉字/假名的上下沿
            _, _, base_n, _, top_n, bot_n, _ = _ts_ink_rows(AUTO_SPLIT_BODY, **props)
            lo_n = (B + (bot_n + 1 - base_n)  - P) / ov
            hi_n = (B + (top_n - base_n)) / ov
            los.append(lo)
            his.append(hi)
            los_n.append(lo_n)
            his_n.append(hi_n)
            if log:
                print("auto_line_overlap_split[%s %s]: 行距 P=%.1f 基线 B=%.1f 墨迹(最坏) [%.1f, %.1f] → split ∈ [%.1f, %.1f]；常规汉字/假名 → [%.1f, %.1f]" % (
                    style_name, sorted((k, str(v)[-24:]) for k, v in var.items()), P / ov, B / ov, rel_top, rel_bot, lo, hi, lo_n, hi_n))
        lo, hi = max(los), min(his)
        lo_n, hi_n = max(los_n), min(his_n)
        if lo <= hi:
            split = (lo + hi) / 2.0
        elif lo_n <= hi_n:
            split = (lo_n + hi_n) / 2.0
            if log:
                print("WARNING auto_line_overlap_split[%s]: 最坏字形（「」、g/y/j、标点）的墨迹与相邻行重叠 %.1f 像素，"
                      "按常规汉字/假名取 split=%.1f；个别极端组合逐字显示时可能少切/多露 1-%d 像素。想彻底避免：行距加大 %.1f 像素" % (
                          style_name, lo - hi, split, int(lo - hi + 0.999), lo - hi))
        else:
            split = (lo_n + hi_n) / 2.0
            if log:
                print("WARNING auto_line_overlap_split[%s]: 连常规汉字/假名的两行墨迹也重叠（需 split >= %.1f 才不切上一行，需 <= %.1f 才不露下一行），"
                      "无间隙，取折中 %.1f；请加大行距 %.1f 像素以上" % (style_name, lo_n, hi_n, split, lo_n - hi_n))
        split = int(round(split))
        if apply:
            setattr(st, "line_overlap_split", split)
        if log:
            print("auto_line_overlap_split[%s] = %d" % (style_name, split))
        return split, lo, hi

    def auto_line_split_install(styles, variants=None, **kw):
        """接入样板：第一次交互时对 styles 里的每个样式调用 auto_line_overlap_split，之后每次交互检查、必要时写回。
        继承这些样式的子样式（style x is say_dialogue）自动沿用，不用再列。"""
        values = {}
        tried = [False]

        def _apply():
            changed = False
            for n, v in values.items():
                st = getattr(renpy.store.style, n)
                if st.line_overlap_split != v:
                    st.line_overlap_split = v
                    changed = True
            if changed:
                renpy.store.style.rebuild()      # 只重建样式表，不会恢复 init 备份；改属性之后必须做

        def _once():
            if not tried[0]:
                tried[0] = True
                try:
                    for n in styles:
                        values[n] = auto_line_overlap_split(n, variants=variants, apply=False, **kw)[0]
                except Exception:
                    import traceback
                    print("auto_line_overlap_split 失败：\n" + traceback.format_exc())
            _apply()

        renpy.config.interact_callbacks.append(_once)
