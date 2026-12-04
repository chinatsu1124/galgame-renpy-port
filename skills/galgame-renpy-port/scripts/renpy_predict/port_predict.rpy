## port_predict.rpy —— 图像预测补丁（跨作品通用）
##
## 原样拷进工程的 game/；作品专属的 resolver 写在另一个文件里（例：example_predict.rpy）。多个工程共用时保留一份模板，
## 各工程的拷贝不要单独改（用 md5 核对一致）。
##
## 为什么需要
##   · Ren'Py 只会预测原生 show / scene 语句：往后看 config.predict_statements（32）条，把要用的图提前解码。
##     画面由「$ 运行时函数(字面量参数)」驱动的工程，预测器看不到后面要用哪张图，每张图都是显示那一刻才同步加载。
##   · 网页版更明显：图片按需下载，第一次加载时还没下完 → 先显示 _placeholders/ 里的低分辨率占位图（马赛克），
##     下完再换（renpy/display/im.py Image.load、renpy/webloader.py）。预测 = 提前触发下载。
##   · 网页版另有一个 SDK 行为：下载完成后只把缓存里的占位图作废（flush_cache_file），要等下一次预测 / 显示才解码真图；
##     真文件下载完约 70 秒后从内存文件系统删除——但删除循环在 process_downloaded_resources 的「if not queue: return」之后，
##     只在还有别的下载没完成时才跑。所以平时慢慢读并不会丢图；只有「一句停很久 + 期间有下载一直没完成（大 BGM、卡住的请求）」时，
##     停留期间下完、还没解码的图会被删，翻页时再次占位 → 重下（网页实测：不补这一层糊 1/64，补上 0/64）。
##     本文件在下载完成时立刻把真图解码进图像缓存（同样的解码只是提前做，实测不增加卡顿）。
##   · 网页实测（合成工程 64 张图、限速网络、真实浏览器）：预测关 64/64 张先糊后清；开 2/64（只剩开局同时下载的前两张）。
##
## 用法（各工程在自己的运行时里注册，init 级别晚于 -100 即可）：
##     init python:
##         def _xx_predict_update(args, kwargs):
##             ## args / kwargs 是剧本里那次调用的字面量参数（解析不了的位置是 port_predict.UNKNOWN，可能出现在任意一层）。
##             ## 容器类型和剧本字面量在运行时的类型一致：[...] 是 RevertableList、{...} 是 RevertableDict
##             ## （.rpy 里写的 isinstance(x, list / dict) 认的是这两个，不认 builtins 的）、(...) 是 tuple。
##             ## 它们是解析缓存里的同一份对象，会被反复传进来：只读，不要改。
##             ## 返回要预测的图片文件路径（相对 game/）或 displayable 的列表；状态相关的部分按当前状态近似即可。
##             ## 必须是纯函数：不改 store、不显示、不出声。
##             return [...]
##         port_predict.register("xx_update", _xx_predict_update)
##   · 预测的是「接下来 says 句台词之内」会执行的 $ 语句；只做预测，不执行任何剧本代码，返回错了最多是白预测。
##   · 缓存键要和运行时一致：图像缓存按 displayable 的身份（类名 + 构造参数）记账，im.Image("a.png") 和带额外属性的
##     Image("a.png", oversample=2) 是两条。返回路径字符串等价于 Image(路径)（Transform / Composite / Crop 里包的
##     路径字符串也是它）；运行时如果用的是别的图像处理器（im.MatrixColor 等）或带属性的 Image，就返回同样构造的 displayable。
##   · port_predict.sim：每一轮预测开始时清空的 dict，按语句顺序依次调用 resolver 时共用。画面是「增量更新」的工程
##     （这一句只改表情，服装 / 姿势沿用前面的）可以把「前面几条语句执行之后的状态」记在里面，后面的语句接着算。
##     只能放自己复制出来的数据（浅拷贝 store 状态后改拷贝），不能改 store 里的对象。
##
## 什么时候跑
##   · config.predict_callbacks（每次交互一次，任何空闲帧都会跑到，但只在最外层上下文）：最多花 cheap_ms 毫秒。
##     等点击时画面上常有一直在动的东西（点击光标动画、粒子、循环动作），这时 Ren'Py 认为帧不「空」，
##     expensive_predict_callbacks 一次都不会被调用——只挂 expensive 的话，这类工程等于没预测。
##   · config.expensive_predict_callbacks（画面静止的空闲帧）：接着做剩下的，每次最多 tick_ms 毫秒。
##   · 回想（Replay，renpy.call_replay）是嵌套上下文：SDK 的预测协程（renpy/display/predict.py prediction_coroutine）
##     在 len(contexts) >= 2 时只预测「父上下文」的画面，不调 config.predict_callbacks；expensive 那条路又被一直在动的
##     点击光标挡住 → 回想里等于没预测（回想 30 句实测：剧情图 Total Miss 关预测 9 条；没有这一步的旧版
##     在回想里自动推进极慢，900 s 只走到 12 句；加这一步后 51 s 走完、3 条 = 与正篇相同）。所以另外包了一层
##     config.predict_statements_callback：它是 Context.predict() 在每次交互、任何上下文里都会调用的钩子（在预测协程里，
##     图片走预加载线程），嵌套上下文时在这里做和 predict_callbacks 同样的一步（stats["nested"]），最外层不动。
##   · 存读档 / 设置等菜单上下文（_menu）里不预测。
##
## 调试：环境变量 PORT_PREDICT=0 关闭；PORT_PREDICT_CHEAP=0 只留 expensive 那条路（对比用，回想那一步也一起关）；
##       PORT_PREDICT_LOG=1 把每次预测到的 displayable 写进 log.txt。port_predict.stats 是累计计数（冒烟断言用）。
## 验证办法：config.debug_image_cache = True 跑同一段剧情，比较 image_cache.txt 里 "Total Miss" 的条数（开 / 关各一次）。

init -100 python:

    import ast as _pp_ast
    import builtins as _pp_b
    import os as _pp_os
    import time as _pp_time

    class _PortPredict(NoRollback):

        UNKNOWN = _pp_b.object()

        ## 剧本里的 [...] / {...} 在运行时是这两个类型（store 里的 list / dict 也是它们）。解析出来的参数用同样的类型，
        ## resolver 和它调用的运行时函数里的 isinstance(x, list) / isinstance(x, dict) 才成立。
        List = renpy.revertable.RevertableList
        Dict = renpy.revertable.RevertableDict

        says = 3          # 往后看几句台词
        nodes = 160       # 一次最多走多少条语句
        cheap_ms = 4.0    # predict_callbacks 那一步最多花多少毫秒（做不完的留给 expensive / 下一次交互，解析结果有缓存）
        tick_ms = 4.0     # expensive_predict_callbacks 每次调用最多花多少毫秒
        cache_max = 6000  # 解析结果缓存条数上限（超过就清空重来）

        def __init__(self):
            self.enabled = _pp_os.environ.get("PORT_PREDICT", "1") != "0"
            self.cheap_on = _pp_os.environ.get("PORT_PREDICT_CHEAP", "1") != "0"
            self.log = _pp_os.environ.get("PORT_PREDICT_LOG") == "1"
            self.resolvers = _pp_b.dict()     # 函数名 → resolver(args, kwargs)
            self.cache = _pp_b.dict()         # 语句名 → ((函数名, args, kwargs), …)：只缓存解析结果，resolver 每轮重新调用
            self.images = _pp_b.dict()        # 路径 → im.Image | None（文件不存在）
            self.sim = _pp_b.dict()           # 本轮预测的草稿（见文件头）
            self.root = None                  # 上次起点语句名
            self.queue = _pp_b.list()         # 起点之后要预测的 Python 语句
            self.pos = 0
            self.marker = renpy.display.layout.Null()   # 放进 predict.predicted，用来识别「新的一轮预测」
            self.count = 0                    # 累计预测过的 displayable 次数
            self.stats = _pp_b.dict(passes=0, cheap=0, nested=0, expensive=0, parsed=0, calls=0, errors=0, ms=0.0, ms_max=0.0)
            self.psc_orig = None              # 被包住的 config.predict_statements_callback
            self.last_error = None

        def register(self, name, fn):
            self.resolvers[name] = fn

        ## ---- 字面量求值：常量、容器、正负号、整数 / 浮点四则（有的生成器会写出 (321 + 1000) 这种参数） ----
        def lit(self, n):
            A = _pp_ast
            if isinstance(n, A.Constant):
                return n.value
            if isinstance(n, A.List):
                return self.List(self.arg(i) for i in n.elts)
            if isinstance(n, A.Tuple):
                return _pp_b.tuple(self.arg(i) for i in n.elts)
            if isinstance(n, A.Dict):
                return self.Dict((self.lit(k), self.arg(v)) for k, v in zip(n.keys, n.values) if k is not None)
            if isinstance(n, A.UnaryOp) and isinstance(n.op, (A.USub, A.UAdd)):
                v = self.lit(n.operand)
                return -v if isinstance(n.op, A.USub) else v
            if isinstance(n, A.BinOp) and isinstance(n.op, (A.Add, A.Sub, A.Mult, A.FloorDiv)):
                a, b = self.lit(n.left), self.lit(n.right)
                if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
                    raise ValueError("non-numeric")
                if isinstance(n.op, A.Add): return a + b
                if isinstance(n.op, A.Sub): return a - b
                if isinstance(n.op, A.Mult): return a * b
                return a // b
            raise ValueError("not a literal")

        def arg(self, n):
            ## 容器里解析不了的元素 / 值各自变成 UNKNOWN，容器本身保留（不因为一个变量丢掉整条参数）
            try:
                return self.lit(n)
            except Exception:
                return self.UNKNOWN

        def dotted(self, f):
            parts = _pp_b.list()
            while isinstance(f, _pp_ast.Attribute):
                parts.append(f.attr); f = f.value
            if not isinstance(f, _pp_ast.Name):
                return None
            parts.append(f.id)
            return ".".join(reversed(parts))

        ## ---- 一条 $ 语句 → 里面对已注册函数的调用（函数名, 位置参数, 关键字参数） ----
        def parse(self, node):
            src = node.code.source
            if not isinstance(src, str):
                return ()
            hit = False
            for k in self.resolvers:
                if k in src:
                    hit = True; break
            if not hit:
                return ()
            try:
                tree = _pp_ast.parse(src)
            except Exception:
                return ()
            out = _pp_b.list()
            for c in _pp_ast.walk(tree):
                if not isinstance(c, _pp_ast.Call):
                    continue
                name = self.dotted(c.func)
                if name not in self.resolvers:
                    continue
                out.append((name,
                            self.List(self.arg(a) for a in c.args),
                            self.Dict((k.arg, self.arg(k.value)) for k in c.keywords if k.arg)))
            return _pp_b.tuple(out)

        def image(self, path):
            if path in self.images:
                return self.images[path]
            if len(self.images) >= self.cache_max:
                self.images.clear()
            d = self.images[path] = renpy.display.im.Image(path) if renpy.loadable(path) else None
            return d

        def resolve(self, node, name, args, kwargs):
            fn = self.resolvers.get(name)
            if fn is None:
                return
            try:
                res = fn(args, kwargs)
            except Exception as e:
                if config.debug_prediction:
                    raise
                self.stats["errors"] += 1
                self.last_error = "%s %r: %r" % (name, node.name, e)
                return
            self.stats["calls"] += 1
            for r in (res or ()):
                if isinstance(r, str):
                    r = self.image(r)
                if r is None:
                    continue
                renpy.display.predict.displayable(r)
                self.count += 1
                if self.log:
                    renpy.display.log.write("port_predict %r %s -> %r", node.name, name, r)

        ## ---- 从当前语句往后走，收集 says 句台词之内的 Python 语句 ----
        def walk(self, cur):
            A = renpy.ast
            script = renpy.game.script
            out = _pp_b.list()
            try:
                node = script.lookup(cur).next
            except Exception:
                return out
            seen = _pp_b.set()
            says = 0
            steps = 0
            while node is not None and steps < self.nodes:
                if id(node) in seen:
                    break
                seen.add(id(node))
                steps += 1
                if isinstance(node, A.Python):
                    out.append(node)
                elif isinstance(node, A.Say):              # TranslateSay 是 Say 的子类
                    says += 1
                    if says > self.says:
                        break
                elif isinstance(node, A.Jump):
                    if node.expression or not script.has_label(node.target):
                        break
                    node = script.lookup(node.target)
                    continue
                elif isinstance(node, A.Call):
                    if node.expression or not script.has_label(node.label):
                        break
                    node = script.lookup(node.label)
                    continue
                elif isinstance(node, (A.Menu, A.While, A.Return)):
                    break
                ## A.If：不知道走哪个分支，按「条件不成立」接着看 if 之后的语句（猜错了只是白预测）
                node = node.next
            return out

        ## ---- 做一小步（两个回调共用）：返回真 = 还有活 ----
        def step(self, ms, phase):
            if not self.enabled or not self.resolvers:
                return False
            try:
                if _pp_b.getattr(renpy.exports.context(), "_menu", False):
                    return False                           # 存读档 / 设置 / 标题：不预测
                cur = renpy.game.context().current
                if cur is None:
                    return False
                P = renpy.display.predict
                if cur != self.root:
                    self.root = cur
                    self.queue = self.walk(cur)
                    fresh = True
                else:
                    fresh = self.marker not in P.predicted  # 同一句上新的一轮预测（predict.reset 清过了）：从头再来一遍
                if fresh:
                    P.predicted.add(self.marker)
                    self.pos = 0
                    self.sim = _pp_b.dict()
                    self.stats["passes"] += 1
                if self.pos >= len(self.queue):
                    return False
                self.stats[phase] += 1
                t0 = _pp_time.perf_counter()
                el = 0.0
                while self.pos < len(self.queue):
                    node = self.queue[self.pos]
                    calls = self.cache.get(node.name)
                    if calls is None:
                        if len(self.cache) >= self.cache_max:
                            self.cache.clear()
                        calls = self.cache[node.name] = self.parse(node)
                        self.stats["parsed"] += 1
                    self.pos += 1
                    for name, args, kwargs in calls:
                        self.resolve(node, name, args, kwargs)
                    el = (_pp_time.perf_counter() - t0) * 1000.0
                    if el > ms:
                        break
                self.stats["ms"] += el
                if el > self.stats["ms_max"]:
                    self.stats["ms_max"] = el
                return self.pos < len(self.queue)
            except Exception as e:
                if config.debug_prediction:
                    raise
                self.stats["errors"] += 1
                self.last_error = "step: %r" % (e,)
                return False

        def cheap(self):                                   # config.predict_callbacks
            if self.cheap_on:
                self.step(self.cheap_ms, "cheap")

        def tick(self):                                    # config.expensive_predict_callbacks
            return self.step(self.tick_ms, "expensive")

        def psc(self, current):                            # config.predict_statements_callback（包装，见文件头）
            if self.cheap_on and len(renpy.game.contexts) >= 2:
                self.step(self.cheap_ms, "nested")
            return self.psc_orig(current)

        ## ---- 网页版：图片下载完成 → 立刻把真图解码进缓存（否则真文件过一阵被删，等于没预测） ----
        def web_flush(self, fn):
            cache = renpy.display.im.cache
            try:
                whats = [ce.what for ce in _pp_b.list(cache.cache.values()) if fn in ce.what.predict_files()]
            except Exception:
                whats = []
            self.web_flush_old(fn)
            for w in whats:
                try:
                    ## texture=True 必须给：config.cache_surfaces 默认关，只要 surface 的话 Cache.get 末尾会把
                    ## 「surf 和 texture 都没有」的条目立刻 kill 掉（等于白解码一次）。这一行等价于 Cache.preload_texture。
                    cache.get(w, predict=True, texture=True)
                except Exception:
                    pass

    port_predict = _PortPredict()
    config.predict_callbacks.append(port_predict.cheap)
    config.expensive_predict_callbacks.append(port_predict.tick)

    if renpy.emscripten:
        port_predict.web_flush_old = renpy.exports.flush_cache_file
        renpy.exports.flush_cache_file = port_predict.web_flush

## 回想（嵌套上下文）里的预测：init 很晚再包，包住的是工程最终设定的 predict_statements_callback（SDK 默认 _predict_statements）。
## 是 None 时不包（Context.predict 见 None 直接返回，包了反而会多预测）。
## 用 999（lint 允许的最大值；超出 -999…999 lint 会报 error）。工程自己改 predict_statements_callback 时要在 999 之前。
init 999 python:
    if config.predict_statements_callback is not None and port_predict.psc_orig is None:
        port_predict.psc_orig = config.predict_statements_callback
        config.predict_statements_callback = port_predict.psc
