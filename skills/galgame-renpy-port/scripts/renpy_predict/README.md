# port_predict：给「$ 运行时函数(...)」驱动的剧本补图像预测

Ren'Py 只预测原生 `show` / `scene` 语句和界面。剧本写成 `$ 运行时函数({...})` 的工程，预测器看不到后面要用哪张图：桌面上每张新图都卡一下，网页版每张图都先显示马赛克占位图再变清（背景见 [references/renpy-pitfalls.md](../../references/renpy-pitfalls.md)「渲染与图像预测」）。本模块在不改剧本的前提下补上预测。

实测（六个这种写法的工程，各跑一段换图多的剧情约 80 句，`config.debug_image_cache` 数 `Total Miss`）：正篇和回想里的剧情图 miss 从几十到两百多降到 0–3；网页端（合成工程 64 张图、限速网络、真实浏览器）先糊后清从 64/64 降到 2/64（只剩开局同时下载的前两张），和原生语句的表现一样。

| 文件 | 用途 |
|---|---|
| `port_predict.rpy` | 通用部分，原样拷进 `game/`。多个工程共用时保留一份模板，拷贝用 md5 核对一致，不单独改 |
| `example_predict.rpy` | 虚构的最小示例：一个「背景 + 立绘槽」运行时的 resolver，演示参数类型、`sim` 增量状态、缓存键 |

## 注册
- `init` 级别晚于 -100：`port_predict.register("函数名", fn)`；函数名按剧本里的写法（`rt.show` 这种点号名也行）。
- `fn(args, kwargs)`：剧本那次调用的字面量参数。`[...]` / `{...}` 是 RevertableList / RevertableDict（`.rpy` 里 `isinstance(x, list)` 认得），解析不了的位置是 `port_predict.UNKNOWN`；只读。
- 返回路径字符串（≡ `im.Image(路径)`）或 displayable 的列表。往后看 3 句台词内的 `$` 语句，按语句顺序调用；`jump` / `call` 到固定 label 会跟过去，`if` 按「条件不成立」往下看，遇到 `menu` / `while` / `return` 停。

## 缓存键必须和运行时一致（不一致 = 预测了也照样 Total Miss）
- 一定调用运行时现有的「名字 → 文件 / displayable」函数，不要自己拼路径；运行时用 `im.MatrixColor`、`Crop`、带 oversample 的 `Image` 包过的，返回同样构造的对象。
- 运行时有「按状态选图」的（时间段、立绘远近级别、语言后缀、大图版），resolver 要按同样的状态算；增量状态用 `port_predict.sim`（每轮清空的草稿 dict）记「前几条执行后」的状态，只放自己的拷贝。
- 不只看「新显示的」：旧画面淡出的那一份（残影 / 过渡的旧层）、遮罩 / 规则图（ImageDissolve 的 rule、AlphaMask 的 mask）也是图。

## 必须是纯函数
- 不改 store、不 show / hide、不出声、不登记「缺图」之类的表。运行时函数有副作用（登记粒子 / 表情实例、记 missing）就别调它，直接算贴图路径，或在运行时里用 `renpy.predicting()` 挡住（先确认回调里它为真）。

## 怎么测（每个工程都做「关 / 开」对比）
- 冒烟里开 `config.debug_image_cache = True`，每句往 `renpy.display.ic_log` 写一行 `PREDTEST say N`；用 `config.afm_enable` + 约 0.8 秒 / 句的自动模式跑一段换图多的剧情约 80 句。**快进测不出来**（预测在空闲帧里做）。
- `PORT_PREDICT=0` 跑一次、默认跑一次，数 `<工程根>/image_cache.txt` 里的 `Total Miss`：第 1 句之前（首帧）和 UI 图不算；剩下的逐条找原因（看同一句里有没有同名不同参数的 `Added`）。
- 副作用：中途存临时档，查存档 pickle 里没有 `port_predict`；回滚 3 步；存读档往返（预测开 / 关各一次）；lint；`port_predict.stats["errors"]` 和 `last_error` 必须为 0 / None。
- 看 `image_cache.txt` 里的 `Added … (xx%)` 和 `Overfull`：缓存吃满就别加大往后看的句数。
- 回想要单独量一次（见下「回想」）。

## 踩过的坑
- builtins 的 list / dict 过不了 `.rpy` 里的 `isinstance` → resolver 全返回空且不报错（stats 里 calls 有、count 不涨）。模块里解析出的容器已经是 Revertable 类型。
- 只挂 `expensive_predict_callbacks` 的话，点击光标 / 粒子一直重画的工程几乎轮不到（Ren'Py 认为帧不「空」）；模块同时挂了 `config.predict_callbacks`（每次交互都跑，但只在最外层上下文）。
- **回想**（`renpy.call_replay`）是嵌套上下文：SDK 预测协程在 `len(contexts) >= 2` 时不调 `predict_callbacks`，只预测父上下文的画面 → 回想里原本等于没预测。模块另包了 `config.predict_statements_callback`（每次交互、任何上下文都调），嵌套时做同一步（`stats["nested"]`）。实测某回想 30 句：剧情图 Total Miss 关预测 9 条 → 3 条，与正篇相同。
- 运行时在「显示时」才决定的东西（例如对话框头像平时不画、隐藏对话框时的残影却会画）只有看 cache 日志才发现：miss 的图和预测到的图同名不同级别 → 先怀疑状态 / 分支没照抄。
- 日志假 miss：预测 `im.MatrixColor(Image(x))` 这类组合图时，预测线程解码内层 `Image(x)` 会记一条 `Total Miss`（紧跟 `Removed` 和 `Added MatrixColor`），不是显示时缺图。
- 运行时用 `renpy.image_size(路径)` 取尺寸的，是绕过缓存的同步解码，预测管不到；要么预先记住尺寸表，要么改用缓存里的 render。
- 网页端：下载完成后 SDK 只把占位图作废，要等下一次预测 / 显示才解码真图，而真文件约 70 秒后可能从内存文件系统删除（只在还有别的下载没完成时）。模块包了 `renpy.exports.flush_cache_file`，下载完立刻解码进缓存：只在「一句停很久 + 有下载一直没完成」时起作用（1/64 → 0/64），平时无差别，也不增加卡顿。WebKit / iOS、1080p 多图层的真实作品没测过。

## 调试开关
`PORT_PREDICT=0` 关闭；`PORT_PREDICT_CHEAP=0` 只留 expensive 那条路（对比用，回想那一步也一起关）；`PORT_PREDICT_LOG=1` 把每次预测到的 displayable 写进 `log.txt`。`port_predict.stats` 是累计计数，冒烟里可以断言。
