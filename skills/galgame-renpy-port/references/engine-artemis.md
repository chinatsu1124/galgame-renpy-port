# Artemis（iMel adv 框架）

一部作品的周年重制版数据（1920×1080，日文）的经验。Artemis 的系统层是明文 Lua，剧本和界面表都是 Lua 表字面量，研究成本比 KiriKiri 低。

## 封包 pf8
- `.pfs` / `.pfs.000…` / `.pfs.500`：`"pf8"` + u32 索引长度 + 索引；每项 u32 名长 + UTF-8 名（`\` 分隔）+ u32 0 + u32 偏移 + u32 大小。
- 数据区用 **SHA1(索引)** 循环异或，每个文件都从密钥第 0 字节起。文件名明文。
- 后缀数字大的包覆盖小的；`.500` 常是追加内容，也会覆盖系统表。

## 剧本 `.ast`
- Lua 表字面量。写一个通用解析器（区分数组项和键值项），剧本、`.ipt`、`.tbl` 都能读。
- label 表里 `label=N` 指块内第 N 个指令之前（从 1 数），会落在块中间，回想入口常用；Ren'Py 的 label 插在语句中间会自然贯穿，照搬即可。
- 显示名是 `name[2]`，没有时用 `name[1]`；`rt2` 行内换行；`txruby` 注音。

## 界面与素材
- 界面布局在 `list_windows*.tbl`：每个界面的控件（文件 / 坐标 / 各状态切片 / 动作）、字体框、鉴赏清单。转成 JSON 后用一个通用控件渲染全部界面，不要逐页手抄坐标。
- 立绘 / 部件的位置写在 PNG 的 tEXt `comment`：`pos,x,y[,w,h,帧数,动作]`，1920×1080 舞台绝对坐标。读元数据读到第一个 IDAT 就停。

## 执行模型
- 带 id 的背景、立绘、删 CG、动作默认进**缓冲**；不带 id 的背景立即执行：先收起对话框，再展开缓冲、设图、同步过渡。
- 台词出现之后才展开缓冲并自动过渡，时长取缓冲项里最短的、大于 2 的那个。Ren'Py 里对应 `renpy.transition(..., layer="master")` 之后再说台词。`extrans` 只在缓冲非空时生效。
- 块内 `delay={vl01=…}`：`vlNN` 是该句语音 `.sli` 里第 N 个时间标签（采样帧 ÷ 采样率）。

## 几何
- 背景 `screen = (bx,by) + (x,y) + A + Z·(u−A)`，轴心 A 默认舞台中心，bx/by 不随缩放。立绘部件偏移在最内层，缩放旋转的轴心是舞台中心。
- 缓动名 `easeout_*` 是减速（先快后慢），和 Ren'Py 的 easein / easeout 命名方向相反，自己写公式。

## 完成度审查补充（周年重制版，第二轮）

- **先查开关，再实现功能**：立绘眨眼 / 口型由 `init.game_fganime` / `init.img2d_lipsync` 控制，表里没定义就是关闭；部件 PNG 注释只有 `pos,x,y,w,h`（没有帧数）时更不用做。漫画符号 `fgact act=icon` 先 `isFile(":icon/<名>.ipt")`，封包里没有 `icon/` 目录时原版什么都不画。审查员说「没做」的项，先翻 Lua 的开关和素材确认原版行为。
- **立绘框（fgf）遮罩是不透明的 RGB 灰度图**：原版 `intermediate_render_mask` 白留黑透；Ren'Py 的 `AlphaMask` 只看 alpha，直接传进去框内底图会铺满全屏、后画的白底框盖掉前面的框。把红通道写进 alpha 再给 AlphaMask（见 renpy-pitfalls）。框内背景 `left/top=(bx,by)`、以图内 (960,540) 为轴缩放：`pos=(bx+960, by+540), anchor=(960,540)`。
- **普通提交不应用色调**：台词前展开缓冲（`image_loop`）只交画面；待提交的 `colortone` 只由显式 `bg` / 有效 `extrans` / `colortone sync=1` 应用。`trans` 在画效关闭或被点掉时都不做尾等。
- **SE 逻辑 id ≠ 物理轨**：剧本的 `se id=9` 和 `id=1` 不能按取模映射到同一声道。原版有固定条数的物理轨，新 id 循环找空轨，同 id 先停旧的；映射要进存档。`sync=1` 的单发 SE 要等播完（可点击打断，打断时停该轨）。
- **`exfont size=fN` 是绝对字号**：`floor(正文字号 × init.fontsize[N] / 100)`，`fontsize={50,75,100,150,200}`；不要写成 `{size=+16}` 这类相对值。
- **剧本强制自动（autoplay）**：`autoflag` 没满足时 `allkeyoff()` + `menuoff()`：点击、快进、菜单、隐藏对话框、滚轮履历全部无效，转场也点不掉；进入时锁存判定，`mode=stop` 时恢复。Ren'Py 对应 `config.say_allow_dismiss`、`_skipping=False`、转场改 `renpy.transition` + `renpy.pause(hard=True)`、按钮条 `sensitive False`。
- **语音压低 BGM**：设置项 `fl_bgmvo`（缺省开）+ `bgmvo`（缺省 50%）：任一语音声道在播时 BGM 降到 bgmvo%（降 100ms、回 500ms）。缺省就开着，漏做会明显听出来。
- **确认框种类和「不再显示」**：`dialog(种类)`（存 / 覆盖 / 读 / 快存 / 快读 / 删除 / 回标题 / 结束 / 履历跳转 / 上一选项 / 下一选项 / 恢复默认）各有一个 `conf.dlg_<种类>` 开关（设置页一整页），确认框上的复选框勾上后按「是」写入。文案切片在 `mw/dialog.ipt`。
- **片尾 `staffN.iet` 是一条按 BGM `.sli` 标记推进的时间线**：`edwait` 等下一个标记（标记要排序）；第 1 个标记起背景层淡入（各片尾时长不同），最后一个 `edwait` 之后淡白、等 3 秒，再 BGM 3 秒淡出、整个片尾 3 秒淡出。已看过的片尾只接受「取消」键（右键 / Esc / BS / X）跳过，左键不行。
- **标题入场动画只在「进入标题」时播**（启动、从游戏回标题），从存读档 / 设置 / 鉴赏返回不播；开始游戏是全部声音 1500ms 淡出 + 白底 1500ms 过渡 + 等 1000ms。Ren'Py：`label before_main_menu` 里置标志，标题 screen 用 `default` 锁存后在 `on "show"` 清掉。
