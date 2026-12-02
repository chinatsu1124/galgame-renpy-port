# KiriKiri Z + KAG / KAGEX

经验来源：两部 KiriKiri Z 作品的官方多语言版（日 / 英 / 简中 / 繁中四语）：一部 KAGEX（1280×720），一部 KAGEnvironment + Steam 版 FullHD 数据（1920×1080，见文末「第二部的补充」）。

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
- **剩下没还原名字的文件要逐个认领，不能整类判定「用不到」**：拿剧本 / 图层表 / UI 表里引用但找不到的名字当候选，算封包的文件名哈希（Hxv4 是 BLAKE2s）和未还原条目比对。实测「202 张没名字的 PNG 都是缩略图」的判断里混着 3 张成人版注意事项页；漏转的 3 个效果音、32 个立绘身体层也是这样认回来的。
- **成人 / 补丁包的目录结构可能和主包不同**：例如裸体差分的身体层直接放在补丁包根目录，而不是 `fgimage/<角色>/`。转换脚本按图层表找文件时，主目录找不到要回退到补丁包，并把还缺的层标出来（不要静默跳过）。
- **`dummy` 之类目录里有同名占位图**（纯灰、同尺寸）：按「后面的覆盖前面的」合并来源时，真图必须排在占位图之后；转换时检查最终产物里有没有占位图（按 md5）。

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
- **对象级过渡**：没有整场过渡、对象带 `trans` + `hideact` 时，旧画面留一份照 `hideact` 淡出。**隐藏（`showmode 2`）时旧层先执行这条的 `action`（例如切入退场的滑出），再叠 `hideact`**；`wait` 的 `mode 0` 要等这份淡出的副本，否则下一段过渡提前开始。
- **同一个图文件的重绘只改传入的选项**（`world.tjs updateImage`）：剧本里大量重绘只给 `.stand` 文件名、不给 dress / pose / face，若把选项整个替换成空，立绘会变回第一套衣服、脸缺部件。换了文件才整体重建。
- **`redraw.clip`（切入遮罩）**：`affinelayer.tjs` 的 `onPaint → clipAlphaRect`，遮罩图按**屏幕坐标**贴在 `(clipx, clipy)`（属性，可带动作），乘到整个图层的不透明度上，遮罩外透明。Ren'Py：`AlphaMask(Fixed(带变换的对象, 全屏), Fixed(Transform(遮罩, 位置函数), 全屏))`，外层固定在 (0,0)。`msgwin` 头像也有 `facemask`，随对话框头像一起做。
- **图层顺序**：原版所有环境图层统一按 `zpos`（`orderzpos` = zpos + offsetz + originz，再比 `order`）排序（`world.tjs isUnder`），`envinit.tjs` 的 `objectList` 还按对象名给初值 `zorder`（例如切入背景 `ctbase*` 101、切入边条 `ctbar*` 630、白场 620）。移植时若按类别分段排 zorder，切入背景会整块压在人物上（切入里看不到人）——至少要让同一段演出里互相穿插的类别按 zpos 一起排。

## 透视与立绘

- `cameraoffsetz` 默认 -100 → **zorder% = 100·100/(100 + zpos)**。
- 类别标志不同：character 尺寸和位移都乘 zorder；stage（背景）只有位移视差，尺寸看 zoom（背景 2560 宽时用 `large_` 图）；event / particle 按屏幕坐标。
- `rightHandMode` 默认开：`xpos / ypos / leveloffset` 的 **y 轴向上**。
- 立绘多档（如 200 / 150 / 100 / 54%）：选「比例 ≥ 当前缩放」的最小一档，再按 1/比例 缩放。**各档美术不是同一张图的等比缩放**，要按档原生像素显示。`.stand` 给每档偏移，剧本里的 `leveloffset "#x0,y0,…"` 可以覆盖，下标按 standLevels 排。
- 立绘 = 身体层 + 表情层（眉 / 目 / 口 / 汗 / 頬）组合，图层表在 `<基名>_<档>.txt`。
- **立绘选图要照 `standimage.tjs`（StandImage）维护状态，不能每次只拿选项现查**（`scripts/kirikiri/stand_state.py`）：
  - 立绘信息按**基图**分（`<基图>_info.txt`）；`fgname` 按前缀归到 `facegroup`（取最后一个匹配的组），组里第一项是默认部件。info 里没有 `face` 行时，默认表情 = 各组第一项拼起来——第一次显示不带选项的立绘也要有脸。
  - `setOptions` 依次 dress → pose → 表情；`a:b:c` 形式的表情逐段 `setFace`，空段跳过。
  - 部件不在当前基图、但在同服装的另一套基图里时，**切到那套基图**（同服装下按 `.stand` 的基图顺序取第一个含它的），姿势在新基图没有就取该服装的第一个姿势。剧本里写「正面姿势 + 只有斜向才有的部件」时，原版画面其实是斜向。
  - 最后 `checkPoseFace`：第 i 段不属于当前基图第 i 组的换成该组第一项，段数多于组数的截掉。

## UI

- `data/uipsd/<语言>/<界面>_<语言>.csv`：`type` 行是层的屏幕矩形，`file` 行是各状态的图（坐标相对层）；行为在 `<界面>.func`。用这个生成界面，坐标完全来自原版。
- 名牌图、字幕图、BGM 曲名图都按语言后缀（`_cn` / `_en` / `_tw`）选。
- 系统语音（标题、存读档、设置……）、各语音分组音量、确认框开关都在 `default.tjs` / `sysse.ini` / `charvoice.csv` 里有初值和映射。

## 运行原版截图（可选）

- 在后台运行原版：窗口挪到屏幕外、PostMessage 发点击、PrintWindow 截图（`scripts/common/win_bg_probe.py`）。注意 DPI 缩放：点击坐标按窗口实际客户区大小换算（`--vsize`）。
- 通过 SSH 登录的 Windows 会话是 session 0，看不到原版窗口：原版要在桌面会话里跑（例如用一次性计划任务启动，跑完删掉任务）；Ren'Py 的 GL 冒烟可以在 session 0 跑。

## 第二部的补充：KAGEnvironment（Steam FullHD 数据）

以下来自一部商业作品的 Steam 版数据。KAGEnvironment 和 KAGEX 同源，但 UI 体系、分辨率处理和若干命令不同，**不要直接套第一部的结论**，一切以本作反编译脚本为准。

### 数据形态与解包

- 拿到的可能是给 Kirikiroid2 打包的数据（只有 `*.xp3` + `xp3filter.tjs` + `patch.tjs`，**没有 exe**）：原版没法在电脑上跑，也就没有原版截图可对照，验收只能靠素材、反编译脚本和第三方的源码审读（见 SKILL.md「外部协作」）。
- `xp3filter.tjs` 里带完整的 cxdec 参数表，文件名是明文。cxdec 算法有公开实现（GARbro 等），照着把 `xp3filter.tjs` 的参数读进去即可，密钥表不要写进自己的仓库。
- 文本类文件（`.tjs` / `.ks` / `.csv` / `.ini` / `.func`）常是 krkr 的简单混淆：`FE FE 00/01/02` 开头 → `scripts/kirikiri/krtext.py`。系统目录（`system/` `sysscn/`）是 TJS2 字节码，反编译后读。
- 同名文件按封包优先级覆盖：`adult` / `adult2` / `patch*` 的剧本和图比主包新；先列出各包同名文件的哈希，选定**一个**最新的剧本来源。R18 版里图像常有「和谐版 / 无修正版」两套（`*_censored` 与 `adult2`），按立项时的决定选。

### 分辨率与屏幕变换

- `Storages.tjs` 可能把 720 / 1080 切换写死在 `if (0)` 里，实际固定 FullHD：逻辑画面 1920×1080，但 **env 坐标仍是 1280×720，位移乘 g = 1.5**，素材像素在默认镜头下 1:1。
- 屏幕坐标（需要逐项核对本作的 `world.tjs`）：`screen = C + g·O + g·Pm·V + R·Z·(g·Pm·L + Ps·Q)`，C = 屏幕中心，O = origin，V = (xpos, −ypos)，P = 100 / (100 + zpos)，Z = zoom/100，L = leveloffset 选中的那一对 ÷ P。**类别决定 Pm / Ps**：character 两者都乘 P；stage 只有位移乘 P；event / layer / msgwin 都不乘。
- 立绘两档：`<基名>_0`（1 倍密度）和 `<基名>`（2 倍密度，如 3600×5100），**局部缩放严格大于 1.0 才用 2 倍档**；2 倍档超过移动端 4096 纹理上限，网页 / 手机要考虑只用 1 倍档。
- leveloffset 六对对应 levels `[100,150,180,200,240,280]`，**档间不插值**，越界无偏移；空串是空操作，对象名 = 从那个对象复制。
- **对象隐藏后再显示，图层属性全部回到默认**：`EnvLayerObject.update` 在 `showmode` 为偶数（隐藏）时 `targetLayer.kill()`，再显示时 `initTarget()` 新建图层；位置、缩放、透明度、`imagex/imagey`、raster 等都在图层上，只有文件名、图像选项、类别留在对象上。运行时要照做，否则前一张长图 CG 设的 `imagey` 会带到下一张普通 CG（上半屏黑）。可见状态下 `showmode 3` 的重绘则复制旧图层属性。
- 对话框头像（`face`，msgwin 类）由剧本逐句给出；`faceMode`（「显示说话人表情」）的默认值要看初始化函数**最后**的赋值（本作先设 false 又强制改回 true）。

### 命令补充

- `delayrun`（本作约 3.2 万处）：`["delayrun", "vlN", "envupdate", …]` 紧挨在一句有语音的台词前，语音播到第 N 个标签时执行（换表情 / 姿势）。标签在 `voice/<名>.ogg.sli` 的 `Label { Position=<样本帧>; Name=… }`，按时间排序依次是 vl1、vl2…；数字参数是毫秒。没有语音 / 静音 / 快进时要在翻页时补执行，不能丢。Ren'Py 里按语音声道的 `get_pos()` 轮询触发，并核对当前播放的是不是这句的语音。
- 音频对象：`update.state` 2 = 暂停（按 trans.time 淡出）、1 = 恢复、0 = 停；`replay.start = "p1"` 是 BGM `.sli` 的 Label 名（从那里起播，之后照循环点循环）；对象的 `fade` 动作 = 音量百分比。`soundgain.csv` / `filegain.csv` 的增益要乘上去。
- `endsong` 这类特殊类别：和无声视频同步放的主题曲，对象里没有文件名，要从宏（`macro.ks`）里查。
- `sysmovie`：`noaudio=true` 的视频是无声的，BGM 照常放；`bgmflag` 同时解锁音乐鉴赏的主题曲。
- `[sflag]` 编译成剧本里的裸字符串（`cg_ev101aa`、`bgm_BGM01`、`replay_…`、`clear_…`）。CG 解锁要先按 `imageevalmap` 求值（同一逻辑名在不同旗标下显示不同差分）。
- 过渡：除 universal / crossfade / mosaic 外还有 extrans 的 `turn`、`ripple` 等，名字和参数在 `envinit.tjs` 的过渡表里；Ren'Py 可以用双纹理着色器过渡复刻（见 renpy-pitfalls「自写着色器过渡」）。`raster`（横向扫描线扭曲）默认周期 1000ms。

### 界面：`.pimg` + `.func`

- 界面底图是 `uipsd/<界面>_<语言>.pimg`（PSB 图层包，坐标就是屏幕坐标，1920×1080 或 1920×1440，后者是 4:3 模式的底图延伸，控件都在 y < 1080）。图层可能用 `same_image` 共享像素块。
- 行为和拼装在 `uipsd/_func/<界面>.func`：`ui,<图层路径>,<目标>`——`@名:状态` 直接绑定；`$宏@后缀` / `#宏@后缀` 定义模板部件（`#` 同时定基准点）；`<宏>前缀` 把模板复制到占位层位置（偏移 = 占位左上 − 模板基准）；第 4 列是条件（如 `_curTab=="scene"`）。另有 `rgrp`（单选组）、`func`（属性）、`tpov`（改类型）、`part`（分组裁剪）。**设置页的单选常把 pimg 的 `:defo` 绑到控件的 `on`**，以 `.func` 为准。`scripts/kirikiri/convert_func.py` 把它展开成「控件名 → 各状态图与坐标」的 json，界面用一个通用控件渲染，坐标全部来自原版。
- 原版设置页里平台相关的项（4:3、老板键、置顶、鼠标手势、键位）在 Ren'Py 里做不到，照原版灰显保留。
- 章节角标（`[chapter 1-1]` 驱动，数字逐字取字库图）、BGM 曲名（`bgmtitleindicator.tjs`，左上滑入）、语音进度条（`voicebar`）都是独立浮层。

### 流程图（scnchart）

- 数据 `scnchartdata.tjs`（R18 版在 `adult/`）：`items`（每条路线一个**独立的竖排页**，不是同一画布上的几列）、`chain`（`from → to`，多出口时 `from:to → ['select', n]` / `['branch', 条件]`）、`flags`（选项 tag → 路线变量的加分表）、`captions`。
- 路线判定：选项的 `exp` 是 `SetBranchFlags(tag, n)`（同时写 f 与 sf）；分支的 `CheckBranchFlags("mak == 2")` 先按 `flags` 表把选项累加成路线变量再求值。
- 节点坐标按 `scnchart_ui.tjs` 的 offset / vert / vdenom / preofs 公式算（chapter 从第 2 个起多一段间距），能和原版逐个对上。显示 = `sf.fos_<id>`（进入过），向下连线 = 读完（`sf.eos_<id>`）或 select / branch；路线在没读完的普通节点处断开（`.pass`）；H 选项固定会用 `selevals` 排除分支；点已看过的另一条分支 = 改选。
- 跳转：本页起点按选项正向走到目标，沿途选项写回 f（目标是选项本身时不写），别的页的选项保留；跳转前清掉延迟命令、当前节点、对话框状态，并封住回滚。节点缩略图原版是实时回放剧本生成的，没有静态图。

### 鉴赏表

- CG：`cglist.csv`（+ R18 补丁的 `cglist_0.csv`）。`:,组` 分组，换组补满一页；主组按缩略图名排序；`底图|*叠图` = 叠图盖在底图上、解锁键用叠图名。格子解锁 = 组内任一张见过；查看器只轮已见过的差分；超过屏幕的长图可滚轮缩放。
- 回想：`scenelist.csv`，`*` 行 = 空格，`replay*<标签>` 指剧本里同名标签，回想前的变量（如兽耳选择）在 `replay.ks`。影片回想要在独立上下文里播（Ren'Py 用 `Replay`）。
- 音乐：`soundlist[_语言].csv`，`#+` 行是别名（只给曲名提示用）；单曲模式用 `.sli` 循环区间，全曲 / 随机模式整首放完（含尾奏）。
- 存档缩略图：`savelist.csv` 列出要替换成打码缩略图的 H CG（通配 `EV112*`），按画面上可见的图层从前到后匹配。

## 第三部的补充：Kirikiroid2「单包」与新式 KBAD 界面

以下来自一部 KAGEnvironment 作品的 Kirikiroid2 单包（第三方移植者把中文烤进剧本、把全部数据合成一个 `data.xp3`）。

### 数据
- 单包是**明文 XP3**、文件名完整。`info` 块的 `0x80000000` 标志是「受保护」，**不是加密**；这些文件实际是无损 WebP（沿用 `.png` / `.tlg` 扩展名），先按文件头判格式再解码。
- 真 TLG 有 **TLG5 和 TLG6** 两种（TLG6 只出现在少数立绘层和移植者加的中文 UI 底图里）。TLG6 解码器可参照 arc_unpacker 的 `tlg6_decoder.cc`（GPLv3，Golomb 编码 + 8×8 块 + 16 种色彩变换，C 移植约 300 行），注意许可，别放进 MIT 仓库。
- 移植者的中文资源**放在根目录、沿用日文文件名**（KiriKiri 根目录优先于子目录）：根目录 `<界面>_jp.pbd` 其实是中文版（指向 `*_cn__pack`），`uipsd/<界面>_jp.pbd` 才是原版日文；根目录的 `soundlist.csv`、`scnchartdata.tjs`（流程图标题）、`uitexts.toml`（KBAD 编译）也是中文版。`locale/<lang>/flow_texts_*.ini` 之类可能是引擎模板里**别的作品**的文本，用之前核对内容。
- 剧本 `texts` 的语言顺序以本作为准（这部是 `[简中, 日文, 繁中]`），第 6 项若出现是 `nowaitTime`（文字显示完不等点击，Ren'Py 里给这句加 `{nw}`）。选项可能只有一种语言。

### KBAD100（`.pbd`）
- `KBAD100\0` 开头的 MessagePack 变体：长度小端，字符串 UTF-16LE；`c4/c5/c6` 是长字符串（单位是字符），`c1` 是 void。`scripts/kirikiri/kbad.py`。
- 立绘 `<基名>.pbd` = 图层表列表（首项是画布尺寸，坐标已含图层四周的透明边）；界面 `<界面>.pbd` = 布局字典（`result` 部件表、`names` 顺序、`evals`）；`TJS/ns0` 开头的是另一种原生序列化。

### 新式界面：`.pbd` + 图集
- 部件状态图从图集 `<图集>__pack` 按 `(cx,cy,cw,ch)` 裁切，`cr=1` **顺时针转 90°**，`color`（高字节为 0）= 保留 alpha、RGB 换纯色（白字蒙版染成按钮文字色），`opacity` 乘 alpha，贴在部件框内 `(ox,oy)`；大底图是 `<界面>__bgN`。按钮槽：normal ← off/normal_off/normal，over、on 依次回退，toggle / radio 有 `*_on` 选中态；`overlay` 按槽叠文字层，`nodata` / `cursor` 这类动态叠层要单独切出来、由界面按状态叠。
- `names` 是**从前到后**的顺序（第一个在最上），base 类永远垫底。部件坐标是 1920×1080 屏幕绝对坐标（底图常是 1920×1440，下面是 4:3 延伸）。
- 单选、对话框按钮上的字不在图里：`evals` 里 `DrawGenericPreferenceText` 指定 `uitexts` 的文字键，运行时画。
- `scripts/kirikiri/ui_pbd_slice.py` 把一个界面切成「部件 × 槽」的 WebP + 布局 json；设置页这类几百个控件的界面，Ren'Py 里用「按布局通用绘制 + 控件名 / `exp` 命令 → 动作映射表」实现，映射不到的照原版灰显。

### 几何与剧本（和第二部不同的地方）
- 这一部 `envWidth/envHeight` 被注释掉：**env 坐标就是屏幕像素（g = 1）**，不能沿用 ×1.5。
- leveloffset 改成 8 档且**档内插值**：`ord ≤ 第一档` 取第 0 档；否则在相邻两档间按 `(levels[i] − ord)/(levels[i] − levels[i−1])` 线性插值，超出后每 50 一档、钳到最后一对；局部偏移 `trunc(D·100/ord)`。
- 立绘基图校正 `xoffset/yoffset` 让画布中心落在「位置 + 缩放×偏移」；单档大画布（约 3750×5313）。CG 差分表多是 `diff` 模式（`psdlayer.setDiff`：除最底层外只开同名层，再开命中层 `diff_id` 指的底图），不是 `seton`。
- 新对象类别：手机聊天面板（`phoneclass`，剧本里一个对象，参与过渡——运行时做成动态图层）、上下居中遮条、SD 小人层；`bg_voice` 对象的 `imageFile.file` 是 `{fliptype: vlist, storage: bgv*.csv}` 背景人声时间表，不是图。
- 对话框有多种模式（普通 / 他者视点 / H / 全屏小说），剧本用 `_meswinchange` 切换，小说模式按 `er` 清页。
- 音效名后缀 `|RV_…`、语音名后缀 `|DL_…` 是混响 / 滤镜效果名，查文件前去掉。
- **多声道分轨 BGM**（`<名>.opus` 4–8 声道 + `.mchx` 轨道表：`track 名 左 右`、`mute 名`）：Ren'Py 解多声道 opus 不可靠（快进时进程直接退出），预混成立体声：未静音的轨相加；`normal` / `door` / `tv` 这类是同一曲的不同版本，只取 `normal`。

### 完成度审查补充（同一部，第二轮）
- **派生旗标要写回 `f`**：`SetBranchFlags(tag, v)` 写完 `sf[tag] = f[tag] = v` 后调 `UpdateBranchFlags()`，按流程图数据把派生旗标（`sel16_flag` 之类）**重算并写进 `f`**；`nexts` 的 `f.xxx == 1` 读的就是它。只在 `CheckBranchFlags` 的临时字典里算会让共通线分支、条件换装、CG 差分一起走错。读旧档时按已记录的选项键补算一次；回想前的选择（眼镜 / 内衣之类）也走 `SetBranchFlags`。
- **流程图子场景的出口**：`nexts` 里 `storage=start.ks target=*backto_scnchart` 不是「回标题」，是 `scnchart_back`：从标题跳进来的回标题并重开流程图，从游戏里跳进来的回到跳转前的现场（原版保存了 pcflags / pflags；Ren'Py 里跳转前存一个临时档，出口处读回）。
- **音频对象类别**：除了 `bgm` / `se` / `loopse`，还有 `live`（演奏，parent bgm、音量取设置页「演奏」、算进音乐鉴赏的 `bgm_` 旗标）和 `liveout`（尾奏单发、不循环）。没注册的类别遇到 `replay` 被当成 SE 去 `se/` 目录找文件，整段 Live 无声。
- **`filegain.csv`**：文件名（末尾可 `*`）→ dB，完全匹配 + 最长的通配匹配相加，再叠在 `soundgain.csv` 的区分增益上；BGV 的群众声常有 −9 dB。
- **手机聊天的延迟消息**：`phonechat` 只有 `delay`（没有 `add`）的条目进延迟队列，`sync` 开始计时，队首等 `delay` ms 后进日志并播自带语音，再等下一条（快进时 1/16）。
- **`%n[N];`** 是换 N 行（`xr`），主要出现在小说模式句首；小说模式每句另起一行时，句首的第一个换行已经隐含，多出来的才是段间空行。ADV 模式里句首换行没有意义——生成器可以把句首 `%nN;` 编成自定义文字标签，按当前窗口模式决定输出几行。
- **系统语音名 → 文件**：`main/sysse.ini` 的 `sysvo.format.<名> = %s_<后缀>`（`option` → `_config`、`asktitle` → `_titleback`、`askexit` → `_end`、`onexit` → `_goodbye` …）；按前缀模糊匹配会把 `title` 匹配到 `titleback`。触发点：标题 `[sysvoice random]` 换角色后 `title`、打开存读档 / 设置 / 履历 / 流程图 / 从标题进鉴赏、确认框按消息类型。
- **按钮文字样式**在 `ctxfontprefs.toml` 的 `uitext_*`（`evals` 里 `DrawGenericPreferenceText(键, "uitext_btn.xxx")` 的第二个参数）：普通按钮 / 单选 22px 居中不变色，复选框 18px 左对齐、悬停变色，有 `areas.text` 的部件画在文字区里。统一画成一种样式会压住复选框。
- **预渲染位图字库 `.tft`**（`TVP pre-rendered font`）：头 22 字节魔数 + 版本 + 字符宽(2) + `u32 字数, 字表偏移, 索引偏移`；字表是升序 UTF-16 码，索引每项 20 字节 `{u32 数据偏移, u16 宽, u16 高, i16 originX, i16 originY(基线以上), i16 incX, i16 incY, i16 inc, u16}`；位图 65 级灰度（0..64），≥0x41 表示重复上一个值 (v−0x40) 次。日文正文字库通常只含剧本用到的字（几千字），多个字号各一份，矢量化取最大的那份。
- **各语言字体看 `deffontmap.tjs`**：`MessageDefault` / `SystemDefault` 按 `lang_jp / lang_cn / lang_tw` 分别映射（同一作品里中文正文是思源黑体 B、繁中界面是 R、日文是位图字库）。汉化补丁可能改了这张表，以实际发行的汉化版为准，两份都记下来给用户选。
- **`FE FE <mode> FF FE` 开头的文本**是 KiriKiri TextStream 自带的混淆，不是加密：mode 1 = 每个 UTF-16 码元奇偶位互换 `((c & 0xAAAA) >> 1) | ((c & 0x5555) << 1)`，mode 0 = `c ^ (((c & 0xFE) << 8) ^ 1)`（只对 ≥ 0x20 的码元），mode 2 = zlib。KR 单包里的 BGV 字幕表（语音名 → 台词，三语各一份）就是这样存的。
