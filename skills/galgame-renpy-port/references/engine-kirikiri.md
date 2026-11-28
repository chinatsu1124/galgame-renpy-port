# KiriKiri Z + KAG / KAGEX

经验来源：一部 KiriKiri Z + KAGEX 作品的官方多语言版（1280×720，日 / 英 / 简中 / 繁中四语）。

## 先排除的路线

- **直接把 KiriKiri 编译到 Web**（Wamsoft 官方 krkrz_web）：它依赖的 psbfile、textrender 等插件在私有仓库里，公开源码编不出可用版本；而 KAGEX 后期作品的剧本是 PSB 格式的 `.scn`，没有 psbfile 读不了。
- kirikiroid2 系的 Web 移植：基于 krkr2，插件缺失、仅部分浏览器可用、许可不清。
- 结论：和其他引擎一样转译成 Ren'Py。

## 解包

- 封包 `*.xp3`，商业作品基本都加密（cxdec 系、Hxv4 等）。静态推密钥的工具（例如 KrkrDumpX 一类）可以不运行游戏就解开；运行时 dump 工具需要运行 exe（先确认许可）。
- 文件名常是哈希：第一轮一般只能还原一半左右。字典来源：剧本里的全部字符串 + 扩展名、立绘图层 `<基名>_<档>_<图层号>.tlg` 展开、CG 前缀 `large_` / `thum_`、UI 布局 csv 的 `file` 行（第 3 列就是图片真名）。
- 图片：`.tlg`（TLG5 / TLG6）→ `scripts/kirikiri/tlg.py`（TLG5，C 扩展 `native/tlg5.c`）；`.pimg` 是 PSB 图层包。
- 剧本：`.scn` / `.psb` 是 PSB（常带 `mdf` zlib 外壳）→ `scripts/kirikiri/psb.py`。
- 系统脚本 `*.tjs` 可能是 TJS2 字节码（`TJS2100`），用 TJS2 反编译器还原后再读。**一定要读**：动作、透视、过渡、文字速度、存档全在这里。

## `.scn`（KAGEX 编译后剧本）

- 根：`name`、`languages`、`scenes[]`；scene：`label`、`title[各语言]`、`lines[]`、`texts[]`、`nexts[]`，选项场景另有 `selects`。
- `lines[]`：`int` = 第 n 句台词（指向 `texts[n]`）；`[行号, 状态快照]` = 存档点的**完整**环境状态（只在读档时用）；`["命令", …]` = 控制命令。
- 主要命令：`envupdate`（真正的演出）、`startline`（一句开始，带说话人）、`msgoff`、`wait`、`delayrun`（语音时间点触发）、`beginskip/endskip`、`quake`、`playvoice/stopvoice`。
- `texts[n] = [显示名, [[名字, 带格式文本, 长度, 纯文本, …] × 语言], [语音信息], …, 标志位]`。格式码 `%d;` `%p-1;` `%f字体;` 要清洗。
- **文本标志位**（`world.tjs`）：带 `NOTEXT`（32）的句子不进对话框、不等点击，只放语音并写入回想。不处理会多出一堆空对话框。
- **选项场景没有 `nexts`**：去向在每个选项自己的 `storage` + `target`，生成 `menu` 后每个分支要 `jump`，否则选完直接回标题。

## envupdate 语义

- `["envupdate", "update", [ops], "wait", {...}, "trans", {...}, "pretrans", [...]]`。op：`["new", 名, 类别]`、`["del", 名]`、属性字典（`redraw.imageFile`、`action`、`showmode`、`hideact`、音频 `replay`）。
- **同步还是异步过渡**：`wait.list` 以 `None` 开头 = 等过渡结束再出文字（Ren'Py `renpy.with_statement`），否则过渡和文字同时进行（`renpy.transition`）。
- **动作（action）**：照系统脚本 `action.tjs` 实现。列表里每个 handler 是一步，按顺序执行；`@` 指「添加动作那一刻」的属性值；`MoveAction` 的 accel 有 `acdec / accel / decel / accos / const` 或数字（0 匀速、±1 二次、其他取幂）；`SinAction` / `RandomAction` 叠加在绝对值上，没有 `time` 就无限循环；同一属性出现两个动作列表时后者顶掉前者。动作起始时刻不要进存档，读档后按「已播完」处理。
- **对象级过渡**：没有整场过渡、对象带 `trans` + `hideact` 时，旧画面留一份照 `hideact` 淡出。

## 透视与立绘

- `cameraoffsetz` 默认 -100 → **zorder% = 100·100/(100 + zpos)**。
- 类别标志不同：character 尺寸和位移都乘 zorder；stage（背景）只有位移视差，尺寸看 zoom（背景 2560 宽时用 `large_` 图）；event / particle 按屏幕坐标。
- `rightHandMode` 默认开：`xpos / ypos / leveloffset` 的 **y 轴向上**。
- 立绘多档（如 200 / 150 / 100 / 54%）：选「比例 ≥ 当前缩放」的最小一档，再按 1/比例 缩放。**各档美术不是同一张图的等比缩放**，要按档原生像素显示。`.stand` 给每档偏移，剧本里的 `leveloffset "#x0,y0,…"` 可以覆盖，下标按 standLevels 排。
- 立绘 = 身体层 + 表情层（眉 / 目 / 口 / 汗 / 頬）组合，图层表在 `<基名>_<档>.txt`。

## UI

- `data/uipsd/<语言>/<界面>_<语言>.csv`：`type` 行是层的屏幕矩形，`file` 行是各状态的图（坐标相对层）；行为在 `<界面>.func`。用这个生成界面，坐标完全来自原版。
- 名牌图、字幕图、BGM 曲名图都按语言后缀（`_cn` / `_en` / `_tw`）选。
- 系统语音（标题、存读档、设置……）、各语音分组音量、确认框开关都在 `default.tjs` / `sysse.ini` / `charvoice.csv` 里有初值和映射。

## 运行原版截图（可选）

- 在后台运行原版：窗口挪到屏幕外、PostMessage 发点击、PrintWindow 截图（`scripts/common/win_bg_probe.py`）。注意 DPI 缩放：点击坐标按窗口实际客户区大小换算（`--vsize`）。
- 通过 SSH 登录的 Windows 会话是 session 0，看不到原版窗口：原版要在桌面会话里跑（例如用一次性计划任务启动，跑完删掉任务）；Ren'Py 的 GL 冒烟可以在 session 0 跑。
