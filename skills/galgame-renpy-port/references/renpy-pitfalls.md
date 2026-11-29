# Ren'Py 踩坑清单（移植场景）

基于 Ren'Py 8.x（8.5 验证）。按「现象 → 原因 → 做法」排列。

## 布局与坐标

- **按钮内容整体偏 (+4, +4)**：`gui.button_borders` 默认 4px 内边距 → `button:` 一律写 `padding (0, 0)`。
- **画面全空 / 东西跑到奇怪位置**：Transform 的 `xpos` / `ypos` 给**浮点数**会被当成「占容器的比例」。像素坐标包 `absolute()` 或用整数。
- **出现开发模式的灰色剪影占位图**：`renpy.show(what="字符串")` 把字符串当图像名查；动态拼的路径先 `renpy.displayable(路径)` 再传。
- **图像名里有 `at` / `as` / `with` 等关键字**：`show` 语句会解析错，改用 `show expression "名字"`。
- **对 master 层整体做位移 + 缩放当镜头**：会带走层原点，露出透明区，且 `show layer ... at` 的状态会残留。镜头用「取景矩形 → 全屏」的 Zoom 类实现，或逐对象缩放；震屏用 transition，不要挂在 layer 上。
- **ATL `crop` 不是取景**：它是遮罩，裁剪框外透明，位置属性最后才应用。
- **Zoom 取景矩形越界报错**：浮点误差（`-7e-14`）也会触发，render 前把矩形夹回父表面内。

## 文字

- **文字整体放大后发糊**：`Transform(zoom)` / 层矩阵放大时按放大前的字号栅格化。高分辨率作品的界面字号和坐标按原生分辨率写，不要整页 zoom。
- **字体行高差异**：同字号下思源黑体 JP（hhea 1.448em）比 SC（1.2em）行距大得多，日文模式要单独设行距。
- 描边 + 阴影：`outlines [(1, "#00000050", 1, 2), (1, "#000000", 0, 0)]` = 1px 描边 + 偏移 (1,2) 的半透明阴影。

## 过渡与时序

- **对话框闪隐**：`config.window = "auto"` 会在连续 `show/with` 之间收起对话框。原版没有这种行为时用 `"show"`，在 say 前做演出时先 `window show None`。
- **快进 / 回滚时黑闪**：普通 Dissolve 会采到过渡中的空帧。包一层「快进或回滚时直接切到目标帧」的 transition。
- **过渡期间对话框跳到画面中间、下半屏发黑**：`config.window = "auto"` 下 `with` / `renpy.with_statement` 过渡时会画「空对话框」，而 `_default_empty_window` 固定用 `store.narrator`（不管上一句是谁）。自己写了说话人样式却没定义 `narrator` 时，用的是引擎默认 `window` 样式（半透明黑底、铺满宽度、padding 6），自家对话框素材被画在它左上角。定义 `define narrator = Character(None, kind=自家旁白基类)`；或者直接改全局 `style window`。
- **同步 vs 异步过渡**：`renpy.with_statement(t)` 等过渡结束；`renpy.transition(t)` 让过渡和接下来的文字同时进行（可指定 `layer=`）。
- **缓动方向**：Ren'Py `easein` = 先快后慢（减速），`easeout` = 先慢后快。原引擎的「加速度 > 0」「decel」通常对应 `easein`。`_warper.easeout_back` 前段会先反向，套在取景矩形上容易越界。
- **同一立绘换表情**：用原生 `Dissolve`，不要自己叠新旧两层淡入淡出（会闪）。
- **Movie → Movie**：新旧都是视频时才用溶解；手写双层会让旧视频重新开始。

## 存档与状态

- **存档时报 pickle 错误**：ATL `function` 用了嵌套函数（闭包）。改成模块级函数或可 pickle 的类实例。
- 运行时对象表只放基础类型；动画起始时间之类「进程内」的东西放在不进存档的表里，读档后按「已播完」处理。
- **读档后画面缺东西**：读档只恢复存档时的显示列表，运行时自己维护的层（常驻黑底、粒子、对话框装饰）要在 `after_load` 里补。
- **冒烟脚本污染了用户偏好**：改 `_preferences` 前深拷贝，结束时 `renpy.game.preferences = store._preferences = renpy.game.persistent._preferences = 原对象` 再保存。persistent 里的解锁状态同理。

## 界面

- **viewport 滚不动**：viewport 里放了和它同高的 `fixed`（滚动范围 = 子件高度 − 自身高度 = 0）。要「短内容贴底、长内容可滚」用 `frame: background None; padding (0,0); yminimum H` 包 `vbox: yalign 1.0`。
- **跳到某条履历**：用 `HistoryEntry.rollback_identifier`（Rollback 记录自身的 id），不是 `record.context.identifier`。
- **`config.history_callbacks`** 在 `history.append` 之前调用；且每句会先加一条 `kind="current"` 的临时条目，改条目只在 `kind != "current"` 时做。
- **选项点了没反应**：在 `choice` 屏幕内写外层作用域变量要用 `SetLocalVariable`，不要 `SetScreenVariable` 写到外层。

## 渲染

- **网页版视频全黑**：Transform 里显式 `nearest False` 时，网页版视频纹理整片黑。复位采样用 `nearest None`。
- 点采样（`nearest True`、关 mipmap、`subpixel False`）只给立绘和静态背景；动态缩放、视频、粒子、遮罩过渡不要用。
- 无头 / 软件渲染器下，ImageDissolve、混合模式、整屏 alpha 等 GL 效果全部降级，看起来对不代表 GL 下对——效果类问题要用真实 GL 验证（离屏窗口）。

## 工具链

- **Windows 上 lint 没输出**：`renpy.exe <工程> lint` 什么都不打印（空 ≠ 干净）。用 SDK 自带 python：`lib\py3-windows-x86_64\python.exe renpy.py <工程> lint`。
- **WSL 调 Windows 程序时环境变量没传过去**：要在 `WSLENV` 里声明变量名。
- **从 SSH 启动的 Windows 进程**会在那次 SSH 调用结束时被收掉；长任务保持连接或用计划任务。
- **等待后台进程别用 `pgrep -f`**：它会匹配到发起等待的那条命令本身，永远等不完。用 PID、日志标记或 flock。
