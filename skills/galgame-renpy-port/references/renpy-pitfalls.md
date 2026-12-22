# Ren'Py 踩坑清单（移植场景）

基于 Ren'Py 8.5.2 验证。按「现象 → 原因 → 做法」排列，按主题分节；新坑补到对应主题下，不要按时间另开一节。

> **升级到 8.6 之前先评估**（官方 changelog / incompatible）：翻译 id 的算法变了（`config.tlid_only_considers_say` 默认真，`voice` 语句不再参与，带语音 + 翻译的作品 id 会变）；手机和网页要求 OpenGL ES 3.0（网页即 WebGL 2.0，浏览器门槛和 WebM 兜底见 packaging-web「8.6 的浏览器门槛」），底层换成 SDL3；`--compile` 默认删除孤儿 `.rpyc`；按钮改为按下和抬起在同一个按钮上才触发；图像缓存默认值、say / choice 层等也有调整。`.rpyc` 头里的 `script_version` 不能用来区分 8.5 和 8.6，见下文「工具链」。

## 布局与坐标

- **按钮内容整体偏 (+4, +4)**：`gui.button_borders` 默认 4px 内边距 → `button:` 一律写 `padding (0, 0)`。
- **画面全空 / 东西跑到奇怪位置**：Transform 的 `xpos` / `ypos` 给**浮点数**会被当成「占容器的比例」。像素坐标包 `absolute()` 或用整数。
- **出现开发模式的灰色剪影占位图**：`renpy.show(what="字符串")` 把字符串当图像名查；动态拼的路径先 `renpy.displayable(路径)` 再传。
- **图像名里有 `at` / `as` / `with` 等关键字**：`show` 语句会解析错，改用 `show expression "名字"`。
- **对 master 层整体做位移 + 缩放当镜头**：会带走层原点，露出透明区，且 `show layer ... at` 的状态会残留。镜头用「取景矩形 → 全屏」的 Zoom 类实现，或逐对象缩放；震屏用 transition，不要挂在 layer 上。
- **ATL `crop` 不是取景**：它是遮罩，裁剪框外透明，位置属性最后才应用。
- **Zoom 取景矩形越界报错**：浮点误差（`-7e-14`）也会触发，render 前把矩形夹回父表面内。
- **定位后的东西整体偏左（偏半个宽度）**：样式里写了 `xalign 0.5` 又用 `pos` 定位——`xalign` 同时改了锚点。要在一个框里居中，用 `fixed: pos … xysize …` 包一层，子件写 `align (0.5, 0.5)`。
- **窗口拉成非 16:9 就有黑边**：Ren'Py 保持比例留边。桌面窗口模式可以在 `config.periodic_callbacks` 里等拖动停下（尺寸 0.3 秒不变）后用 `renpy.set_physical_size` 吸附回原比例；跳过全屏 / 最大化 / 网页；改完后接受下一次读到的尺寸，防止 DPI 缩放下反复改。
- `window` 默认 `xalign 0.5`：只写 `xpos` 时窗口以 xpos 为中心、左半截出屏，要同时写 `xanchor 0 yanchor 0`。

## 文字

- **文字整体放大后发糊**：`Transform(zoom)` / 层矩阵放大时按放大前的字号栅格化。高分辨率作品的界面字号和坐标按原生分辨率写，不要整页 zoom。
- **字体行高差异**：同字号下思源黑体 JP（hhea 1.448em）比 SC（1.2em）行距大得多，日文模式要单独设行距。想让换字体后的版面和原字体一致，见下一条。
- **换正文字体（做成可切换项）后，行顶 / 行距 / 翻页图标 / 注音位置都漂，窗口一缩放漂得还不一样**：新字体的行盒（ascent + descent）比原字体高（例如 1.448 em 对 1.0 em），基线位置也不同；用 `line_spacing` 补是按像素补的，窗口缩放后就错位。做法：① 用 `config.ftfont_vertical_extent_scale["字体文件名"] = 原行盒 / 新行盒` 把行盒压回原字体的高度，行顶和行距在任何窗口尺寸下都和原字体一致；② 压完只剩基线不同，按「语言 × 窗口模式」做一张顶部补偿表（`ConditionSwitch` 或函数），每种组合实测基线，目标差 ≤ 1 px；翻页图标、注音的偏移跟着同一张表走，也要实测上下沿；③ 新字体缺字的语言用 `FontGroup` 回退；④ 对比图连行高一起校准，否则行距差会盖过字形差。映射表只放一处，每种语言一行（字体文件、行盒倍率、补偿）。
- **换字体后折行和原版不同**：原字体有字距对（kerning）而新字体没有时，少数句子的折行会变（实测 0.4–0.9%）。不逐句改，做两个普查：全部台词按新字体排一遍，统计折行不同的比例；按页统计高度，确认「新增溢出屏幕的页数」为 0。原字体那一档必须逐像素不变：旧代码副本和新代码在同一页同一句上逐像素比（全部差值为 0 才算过），新字体档只和原字体档比位置。
- **新字体里连续的破折号 `――` 连成一条线**：字体的 `ccmp`（字形组合）特性把相邻破折号合并了。样式里写 `font_features {"ccmp": False}` 关掉，对含破折号的句子截图确认。
- **台词字体 / 字号不生效（字变方框）**：`Character` 会把 `say_dialogue` / `say_label` 样式套到 what / who 上，覆盖 screen 里给的样式。直接在 `init 990` 以后改这两个样式（`screens.rpy` 的 style 语句在 init 0 执行）。
- **数据里的字符串显示出错 / 报 `SyntaxError`**：`text` 会把 `[...]` 当变量插值（如流程图标题 `[ CHAPTER 1-1 ]`）。显示来自数据的文字一律加 `substitute False`。
- **`substitute False` 同时关掉了翻译**：需要翻译、又不能让 `[ ]` 被当插值的文字（数据里的标题、含方括号的界面字），先显式 `renpy.translate_string(s)`，再交给 `text … substitute False`；否则切到别的语言还是源语言。
- **字体太大**：按全部剧本 + 界面字符串 + 常用标点用 fontTools 裁子集（思源黑体三种 37 MB → 6 MB）；改了文字要重裁。
- 描边 + 阴影：`outlines [(1, "#00000050", 1, 2), (1, "#000000", 0, 0)]` = 1px 描边 + 偏移 (1,2) 的半透明阴影。
- **逐字显示时两行之间的错位（下一行顶部提前露出 / 本行下沿被切）**：第一行打字时，第二行的墨迹顶端提前露出几个像素；或者反过来，第一行的 g / y / 逗号下沿被切掉，整句打完才补全。原因：GL2 逐字显示正在打第 n 行时，只画纹理的「`line.y + line.height + line_overlap_split`」以内（8.5.2 `renpy/text/text.py` 的 `get_blits` / 网格路径，网格路径再加一个描边宽度），而整段文字的纹理里第 n+1 行早已画好。负 `line_spacing` 或紧行距让相邻两行字框重叠，split 稍大就露第 n+1 行，稍小就切第 n 行。`line_overlap_split` 默认 0。
  - **做法：用自动计算，不要手调**。`scripts/renpy_text/text_split.rpy` 的 `auto_line_overlap_split(样式名, variants)` 用 Ren'Py 自己的 Layout 和字形渲染量出一组代表字形（汉字、假名、标点、「」、拉丁字母和下行字母）含描边的墨迹上下沿，算出「本行墨迹不被切」的下限和「下一行墨迹不提前露」的上限，把 split 设在间隙正中；换字体、字号、行距、描边自动跟着变。两行墨迹本身重叠时在日志里 WARNING，不静默（先按常规汉字 / 假名取值）。每个逐字显示的对白样式都要接（screen say 的 what 样式、NVL 样式、自建样式；子样式沿用），多语言字体用 `variants` 列出。
  - **接入时机**：init 阶段 `renpy.display.draw` 还是 None，字形缩放不对（量出来的字号偏小），所以不能在 init 里直接算；`auto_line_split_install(样式列表, variants)` 挂在 `config.interact_callbacks`，第一次交互时算。切换语言会把样式恢复成 init 备份（运行时写的属性丢失），所以每次交互检查、不一致就写回并 `style.rebuild()`（`rebuild` 只重建样式表，不恢复备份）。调用要写在 init 优先级 ≤ 999 的块里（lint 限制）。
  - 静态检测：`scripts/selfcheck/selfcheck.py` 的 `line-split`：say / nvl_dialogue 的 `text what` 的样式链（含父样式）有 `outlines` 或负 `line_spacing`，却没接 `auto_line_overlap_split`、也没写 `## port-check: line-overlap ok`，就警告；手写的 `line_overlap_split` 数值同样报。
  - 实机检测：用真实 GL 渲染（软件渲染走另一套切分代码）、放慢文字速度（`_preferences.text_cps`）、用固定多行的句子，第二行用另一种颜色，第一行打字期间截图，数第二行颜色的像素（应为 0），并比较本行字下缘与整句打完后是否一致；物理分辨率按用户的真实缩放（例如 2 倍）也测一遍，取整可能不同。
- **带描边的文字整体右下偏移**：Ren'Py 给描边留边距，文字向右下移「最大描边宽度」。要和原版逐像素对位时，样式里 `xoffset` / `yoffset` 设成负的最大描边宽度。
- **自制 TTF 行高多 1px**：ascent / descent 在目标字号下不是整数像素时会被各自取整。选 UPM 让两者都是整数，例如 28px 用 UPM 1400、1200 / 200。
- **按语言 / 模式切字体**：在 `translate None python:` 和 `translate japanese python:` 块里调用一个设置样式的函数（切语言时会重跑）。运行中切换模式就改 persistent 后调 `renpy.change_language(当前语言, rebuild=True)`。`config.change_language_callbacks` 在 8.5 里没有任何调用点，挂上去不会执行。去掉某语言的 `translate <语言> style` 块，否则它会盖掉函数设的字体。
- 同一段文本在不同窗口模式下排版不同（例如小说模式才需要段首空行）时，生成器写成自定义自闭合标签（`config.self_closing_custom_text_tags`），标签函数按当前模式返回文字；不要在 say 屏幕里改 `what`（会破坏逐字显示）。
- **日文 / 中文断行**：样式属性 `language` 的取值只有 `unicode`（默认）、`japanese-strict` / `japanese-normal` / `japanese-loose`、`korean-with-spaces`、`western`、`anywhere` 等，**没有 `chinese`**。日文模式要按语言切到 `japanese-*`（行首行尾禁则），只在一种语言的样式里写死会让另一种语言断行不对。
- **描边和阴影先问清偏好再定**：同一个项目里各作重新定一次描边 / 阴影，就会各返工一次。把「描边几像素、要不要阴影、阴影多重」定成一组共用常量（例如描边 0.5–1px、阴影轻或没有、不比原版重），新作直接沿用；确实要按原版复刻重描边时先出对比截图给人选。
- **台词里的 `%`、`[`、`]`、`{`**（8.5.2 实测，默认 `config.old_substitutions=True`）：say / menu 里写 `%%` 显示 `%`；`renpy.say(None, "100% D")` 这类裸 `%` 直接抛 `ValueError: unsupported format character`。`[[` 显示 `[`、`{{` 显示 `{`；单独的 `]` 原样显示——写成 `]]` 会显示两个。生成器用同一个转义函数处理所有台词和选项，改之前先统计原文里这几个字符各出现多少，改后 diff 只允许这些句子变化。

## 图片字库（位图字体）

`renpy.register_bmfont` 能用，但大字库（几千字、几张页图）会踩到这些坑。建议自己写一个继承 `renpy.text.font.ImageFont` 的类，直接放进 `renpy.text.font.image_fonts[(名字, 字号, False, False)]`：

- **启动时全量切字、改窗口大小时全量重缩**：`load_fonts()` 启动就让每个图片字库切好全部字形；窗口不是原生分辨率时 `ScaledImageFont` 又把整套字逐个 smoothscale。改成按需：`chars` 用带 `__missing__` 的 dict，首次用到才从页图切出 / 缩放；页图首次用到才载入。缩放版要替换 `renpy.text.font.ScaledImageFont`（`get_font` 运行时按模块全局名调用它），对自己的类返回按需缩放的版本，其他照旧。
- **缺字直接抛异常**（`Character … not found in image-based font`），整句报错。在 `glyphs()` 里把字库里没有的字换成「□」。
- **彩色字形的颜色错乱（描边变红褐）**：8.5 的 `renpy.display.module.premultiply_alpha` 输出的字节顺序整个颠倒（实测 (33,46,56,255) → (255,56,46,33)），`ImageFont.load_image` 就用它。白字看不出来，彩色描边就错了。页图在构建时就**预乘好**，运行时只 `renpy.display.pgrender.copy_surface(im.Image(f).load(unscaled=True))`。
- **outlines 对图片字体无效**：图片字体不会被膨胀，outlines 只会画几份平移的重着色副本。描边烘进字形，样式 `outlines []`。颜色不是纯白时会触发重着色（`config.recolor_sfonts`），烘好颜色的字形用 `color "#ffffff"`。
- 固定字号：图片字体按 `(名字, 字号)` 注册，样式的 `size` 必须和注册时一致，否则会被当成文件名去找字体。

## 过渡与时序

- **对话框闪隐**：`config.window = "auto"` 会在连续 `show/with` 之间收起对话框。原版没有这种行为时用 `"show"`，在 say 前做演出时先 `window show None`。
- **快进 / 回滚时黑闪**：普通 Dissolve 会采到过渡中的空帧。包一层「快进或回滚时直接切到目标帧」的 transition。
- **过渡期间对话框跳到画面中间、下半屏发黑**：`config.window = "auto"` 下 `with` / `renpy.with_statement` 过渡时会画「空对话框」，而 `_default_empty_window` 固定用 `store.narrator`（不管上一句是谁）。自己写了说话人样式却没定义 `narrator` 时，用的是引擎默认 `window` 样式（半透明黑底、铺满宽度、padding 6），自家对话框素材被画在它左上角。定义 `define narrator = Character(None, kind=自家旁白基类)`；或者直接改全局 `style window`。
- **同步 vs 异步过渡**：`renpy.with_statement(t)` 等过渡结束；`renpy.transition(t)` 让过渡和接下来的文字同时进行（可指定 `layer=`）。
- **缓动方向**：Ren'Py `easein` = 先快后慢（减速），`easeout` = 先慢后快。原引擎的「加速度 > 0」「decel」通常对应 `easein`。`_warper.easeout_back` 前段会先反向，套在取景矩形上容易越界。
- **快进中某些演出没跳过**：`renpy.is_skipping()` 在 fast skip（跳到下一个选项）下返回假，要同时看 `config.skipping`。
- **半透明多图层素材边缘透出下层**：`Composite` / `Fixed` 外面套 alpha 是逐个子图乘的（两层重叠的 50% 会变成 75%）。淡入淡出时给 Transform 开 `mesh=True` 先合成成一张；注意纹理上限（3600×5100 这种在移动端超 4096）。
- **自写着色器过渡**：照 `renpy.display.transition.Dissolve` 写一个 `Transition` 子类——`render` 里把旧图、新图依次 `blit` 进同一个 `Render`（`mesh = True`，tex0 = 旧、tex1 = 新），`add_shader` + `add_uniform("u_…", 进度)`，结束时 `self.events = True`（`less_updates` 分支也要）；用 `renpy.curry(类)` 包一层（store 里的 `renpy.curry` 是函数，不是模块）。
- **同一立绘换表情**：用原生 `Dissolve`，不要自己叠新旧两层淡入淡出（会闪）。
- **Movie → Movie**：新旧都是视频时才用溶解；手写双层会让旧视频重新开始。
- **帧 / 节拍换成秒时累计取整**：原版按帧（60 Hz 等）或按权重分配总时长的动画，逐步各自取整会一步步漂（长序列末尾差出好几帧，循环越久越歪）。按「累计到第 k 步的权重 ÷ 总权重 × 总时长」算出每一步的结束时刻再取整，相邻相减得每步时长；核对最后一步正好落在总时长上，原始值和换算依据一起留在元数据里。
- 时长为 0 的动画段要直接跳过，不能停在那一段，否则后面的线性滚动（片尾字幕）不会开始。
- `ImageDissolve` 的软边宽度参数叫 `ramplen`；`ramp` 要传列表，传整数会报 `len()` 错。
- `Dissolve(t)` 返回的是 Partial，没有 `.delay`；要时长自己留着原值。
- 强制自动演出要禁点击：`config.say_allow_dismiss = 函数`（返回 False 时点击不推进台词）；`renpy.with_statement` 的转场仍会被点掉，改 `renpy.transition()` + `renpy.pause(t, hard=True)`；禁快进用 store 的 `_skipping = False`（随存档，结束时恢复）。

## 声音

- **BGM 增益被冲掉**：Ren'Py 自带的「说话时降低其他声道」（`config.emphasize_audio_channels` + 偏好 `emphasize_audio`）改的是所有非语音声道的 secondary volume，和 `renpy.music.set_volume` 是同一层。固定增益（soundgain 之类）放在 `renpy.music.play(..., relative_volume=…)`；要压 BGM 就关掉自带功能，自己只压 music。
- **暂停要淡出**：`set_pause` 是瞬时的；先 `set_volume(0, delay=t)`，到时（periodic 回调里）再 `set_pause(True)`，任务要绑定当时播放的文件，换曲 / 停止时取消，读档后按逻辑状态把声道重新停住。
- **`queue()` 会解除暂停**；`renpy.loadable()` 不认 `<from … loop …>` 前缀，检查前先去掉。
- **从 `.sli` 标签起播**：`<from 起点 to 循环终点 loop 循环起点>文件`。
- 多声道（> 2）音频：Ren'Py 解码不稳，预混成立体声再打包。
- `config.voice_sustain` 不是配置项，要写 `default preferences.voice_sustain = True`。
- **新注册的混音器音量缺省是 0**：`register_channel(..., mixer="自定义")` 后 `preferences.get_volume` 对没见过的混音器返回 0，声道完全无声。用前 `_preferences.set_volume("自定义", 1.0)`。
- 语音压低 BGM 用声道音量（`renpy.music.set_volume(v, delay, channel="music")`，就是 secondary volume）实现时，剧本自己调 BGM 音量也走同一个值：两者相乘后一起设，不然互相覆盖。

## 影片

- `renpy.movie_cutscene` 是全屏影片模式，界面层（字幕、按钮）都会被盖住、不能叠加。要在影片上叠歌词等，用界面里的 `Movie` 显示物：在 `default` 里建一次（界面重算时新建会被当成换片、一直起播不了），并用**专用声道**（`register_channel("xx_movie", "music", loop=False, movie=True)`）——用默认的 `movie` 声道时 Movie 显示物不起播。播放位置用 `renpy.music.get_pos(声道)` 驱动 `DynamicDisplayable`，`get_playing` 变成 None 即播完。
- **影片有声没画 / 黑屏、桌面和安卓不能播而网页能播**：Ren'Py 自带的 FFmpeg 不解 H.264 / H.265，也不解 AAC（8.5.2 `doc/movie.html`）；H.264 + AAC 的 MP4 只在网页版靠浏览器解码。原版是 MP4（Unity 等引擎常见）的一律转码，推荐 VP9 或 AV1 + Opus 装进 WebM，改后缀不算转码。YUV444 没有硬件加速，用 `-pix_fmt yuv420p`。带 alpha 的影片 Ren'Py 不读 alpha：`alphaextract` 抽出遮罩、`hstack` 并排编码，`Movie(play=…, side_mask=True)`。验收时看画面真的在动，不要只看声道在 `playing`。
- ASS 字幕直接转 JSON 在 Ren'Py 里画：`\kf` 卡拉 OK = 唱过的字主色、没唱的副色（逐字按时间比例切），`\fad(入,出)` 淡入淡出，对齐号 1–9 对应锚点，描边 / 阴影用 `outlines`。好处是随语言切换、网页版不用多一份影片；字幕指定的商业字体换成已随包的字体。
- **先看影片本身有没有烧字幕**：第三方移植包常把汉化组的字幕直接烧进影片（同一份字幕会出两份）。截一帧原片对比；同作品别的发行形态（旧版移植包、原版）里可能有无字幕原片，换成原片再叠。找不到原片的就保持烧录、不叠加，并写进文档。

## 存档与状态

- **网页版刷新后存档全没了**：`config.save_directory` 写在 `init python` 里。Ren'Py 在 init 之前就定下存档位置，只有 `define`（或 `python early`）赶得上；晚了网页版会存到 `game/saves`，不进 IndexedDB。改成顶格的 `define`，名字不变。验证要做「存档 → 刷新页面 → 存档还在 → 读回」，只看当次能存能读发现不了。
- **存档时报 pickle 错误**：ATL `function` 用了嵌套函数（闭包）。改成模块级函数或可 pickle 的类实例。
- **冒烟里 `import copy` 等写进 store 的模块会让存档失败**（`Could not pickle module`）：测试脚本里不要往 store 里 import 模块，用 `dict()` / `list()` 这类内建，或把 import 放在 `python early` 的非存档命名空间里。
- 运行时对象表只放基础类型；动画起始时间之类「进程内」的东西放在不进存档的表里，读档后按「已播完」处理。
- **读档后画面缺东西**：读档只恢复存档时的显示列表，运行时自己维护的层（常驻黑底、粒子、对话框装饰）要在 `after_load` 里补。
- **冒烟脚本污染了用户偏好**：改 `_preferences` 前深拷贝，结束时 `renpy.game.preferences = store._preferences = renpy.game.persistent._preferences = 原对象` 再保存。persistent 里的解锁状态同理。
- **重新生成剧本后旧档读不回 / `return` 报错**：Ren'Py 给语句起的名字（存档里的恢复点、`call` 的返回地址）靠上一版 `.rpyc` 沿用。生成器只删 `.rpy`、保留 `.rpyc`（生成完再清没有 `.rpy` 的孤儿 `.rpyc`）。生成的每个 `call` 都写 `from <固定名>`，名字用「作品_文件_字节码偏移」这类不随生成顺序变的值，手写入口的 `call` 也要加。发布前定稿一次，之后不要再随意清 `.rpyc`。
- **读档后演出计时被清零或多算了离线时间**：读档回到上一个检查点，把检查点之后的 python 语句在读档时刻重跑一遍（`StartTimer` 之类会拿到读档时间）；8.5.2 实测 `config.after_load_callbacks` 执行时存档里的 store 还没就位。做法：`config.save_json_callbacks` 把「已过多久 / 还剩多久」写进存档元数据（存档那一刻的实时值），包一层 `renpy.load` 把要读的档的元数据放进 `renpy.session`，到读档后第一次交互（`config.start_interact_callbacks`）或计时等待算剩余时间之前再接到现在。只在 store 里存绝对时间戳的写法读档后必错。
- **A/B 两段的 BGM 读档后只剩循环段**：`play(A)` + `queue(B, loop=True)` 后音乐上下文只记得 B。读档后按存档里的曲号重起 A→B，音量用 `MV` 之类改过之后的值（音量变化也要记进存档状态）。
- **自绘选项界面没有选项前自动存档**：`config.autosave_on_choice` 只在 `menu()` 里生效。用 `call_screen` 显示选项时，调用前自己 `renpy.force_autosave(True)`（`renpy.game.after_rollback` 时跳过）。存档卡片要显示台词摘录就在每次交互时写 `save_name`，`FileSave`、`QuickSave` 和自动存档都会用它。
- **停在 `extend` 续句上切语言，前半句还是旧语言**：SDK 的 `extend` 拼的是上一句已显示的 `_last_say_what`，切语言只按新语言重跑当前这句的翻译块。记下本句各段的翻译 id 和语言，续句执行前按当前语言从 `translator.default_translates` / `language_translates` 重建前缀。来源链拼不出当前前缀时不要动（快速跳读会跳过 `begin` 回调）。切语言时 Ren'Py 原地重跑本句、不回滚 store，重建后要同步记下的语言。
- **`.rpy` 里以 `__` 开头的名字被改名**：Ren'Py 会把 `__名字`（连字符串里出现的也算）改成文件私有名，`eval` 环境里的变量不要用双下划线开头。
- **看过一句就整部「已读」**：已读按**当前语句名**记（`Context.seen_current` 查 `persistent._seen_ever`）。剧情台词全部经同一处 `renpy.say(...)` / 同一个 python 语句发出（运行时函数里桥接对白、自写解释器）时，所有台词共用一个已读键：读过第一句后「只跳已读」会一路跳到底，已读颜色也全错。对白生成成原生 say 语句（带固定 id）；做不到就自己按稳定台词 id 记已读，并接管跳过判定。键是**语句名**（`seen_current` 拿当前语句名或它的 `hash64` 查 `_seen_ever`，一个节点一个键），所以剧本里每句一条独立的 `$ 函数(...)`（例如不出对话框的大字台词）不受影响。会出事的是一个节点发出多句：在一条 `$` 里循环调用 `renpy.say`、运行时函数把数据文件逐句念出来、screen 循环显示多句。普查时搜 `renpy.say` 的调用点，以及剧本里 `$` / `python:` 中的 `for` / `while`。
- **label 回调里 `seen_label` 永远为真**：`Label.execute` 先 `mark_seen` 再调 `config.label_callbacks`。要判断「这个场景以前读完过」得自己记（进入下一个场景时把上一个登记为已读）。
- **`default` 变量当跨上下文交接值不可靠**：开新游戏时会重新赋默认值。从标题菜单把参数交给 `Start("label")` 用不带 `default` 的 store 属性。
- **store 里的 `dict` 是 RevertableDict**：`init python` 里用 `json.load` 读进来的普通 dict，`isinstance(x, dict)` 为 **False**（`list` / `set` 同理）。拿它过滤界面控件表，整页控件会**静默不画**（不报错、lint 也查不出）；试听表这类分支也会走错。判断用 `hasattr(x, "get")` 或 `collections.abc.Mapping`。设置页「只有底图、按钮全没了」先查这个。
- `config.quicksave_slots` 缺省 10（公共脚本 init -1500 设的），原版是别的槽数时在 options 里 `define` 覆盖；最新快存总在 `quick-1`，「快读可用」查 `renpy.can_load("quick-1")`。
- **在游戏菜单里存档，存档元数据里的「当前场景」是引擎自带的菜单脚本**：存档发生在菜单上下文里，`renpy.get_filename_line()` 取到的是 SDK 的菜单脚本名，不是剧情文件，于是所有从菜单存的档路线标签 / 标题行都一样（或为空）。做法：在每个场景入口（`config.label_callbacks` 里判断场景 label）把当前场景名写进一个 `default` 变量，存档回调（`config.save_json_callbacks`）读它；或者直接取基础上下文 `renpy.game.contexts[0].current`。旧档不改写：读档页按需从存档 zip 里的回滚日志（`log`）取最后一个场景上下文的节点名恢复，按（槽位, 修改时间）缓存，日志读不出（坏档 / 截断）就只是不显示这两行，不要崩。验收：从菜单存档，json 里的场景名是剧情场景；用旧版本做的档在新版本读档页也显示对。
- **存档缩略图发糊、带着菜单模糊层或界面文字**：`take_screenshot` 截的是上一帧画面树的**全部图层**（包括菜单的模糊层、`screens` 层上的界面），从菜单里存档时缩略图里就有这些。做法：用模块级函数包住 `renpy.display.core.Interface.take_screenshot`，只渲染 `master` 层，缩略图就是干净的场景图（原版缩略图是干净场景图时这样做）；缩略图尺寸（`config.thumbnail_width / thumbnail_height`）够用即可，PNG 体积随面积线性涨，网页 / 安卓的存档体积会跟着涨。旧档里已存的小缩略图不会变，只有重新存档才清楚。改完走一遍存读档往返，并看「开对话框 → 取消 → 存档」的那条（见下面 Sync 一节）。
- **变量名和函数 / 运行时对象重名**：`default 名字 = …` 和同名函数会互相覆盖（`default ll_voeff = {}` 让 `ll_voeff(...)` 变成「dict 不可调用」），还会让存档 pickle 失败（「not the same object as store.xxx」）；`define 名字 = Character(...)` 会覆盖同名的运行时对象。存档变量、函数、说话人各用各的前缀；加完界面状态变量一定跑一遍存读档往返冒烟，它能当场抓到。
- **`default` 与 `define`**：会变的状态一律 `default`（进存档、可回滚）；`define` 的是常量，不进存档，也不要改它的字段 / 元素。`init python` 里直接赋的全局变量会漏进下一局新游戏。
- **读档后做数据迁移要挡住回滚**：`label after_load` / `config.after_load_callbacks` 里改了存档数据，结尾调 `renpy.block_rollback()`，否则玩家一回滚迁移就被撤销。
- **把已发布版本的 `.rpyc` 归档进 `old-game/`**：Ren'Py 靠上一版 `.rpyc` 沿用语句名，旧存档才读得回。launcher 的「Update old-game」（命令行 `renpy.sh launcher update_old_game <工程>`）会重新编译并把 `game/` 下全部 `.rpyc` 复制到和 `game/` 同级的 `old-game/`（打包时自动排除）；官方文档要求持续集成保留这些文件。只靠打包机暂存目录里碰巧留着的 `.rpyc`，换机器 / 清目录就全丢，而且发布当时不会有任何报错。每发一个版本归档一次；换构建环境前先确认归档能还原出同一套语句名。
- **改了语句的写法，旧档读不回**：`.rpyc` 沿用语句名时按 `Node.diff_info()` 配对新旧节点。`$` / `python` 语句比的是源码文本 `(Python, code.source)`，say 比的是说话人和台词。生成器做「语义不变、写法变了」的重写（例如把 `$ f({…})` 统一改成 `$ call('<JSON>')`）之后，所有匿名语句名都会换掉，旧档回不到原来那句，按语句名记的已读也一起丢了。
  - 做法：在 `python early` 里临时包住 `Script.merge_names`，只处理剧本目录下的文件。用 `renpy.script.collapse_stmts(old_stmts)` 展开旧 AST，把每个 `Python` 节点的 `code.source` 按生成器的同一规则改写成新写法（单条改写失败就跳过，不影响其他条），然后交回原来的 `merge_names`（它会用 `used_names` 去重）。`init -999` 里把原方法装回去。
  - 只要还有旧写法的 `.rpyc` 可能被当作合并源（`old-game/`、玩家设备上更新前编译的 `.rpyc`），这个钩子就不能删。
  - 验证：本机和每一套发行谱系（不同暂存目录各有一套 `.rpyc`）分别作种子重编，逐文件比较语句名集合，要求全部保留；再实际读一个旧档，确认回到同一句、画面对象一致。两部工程实测各保留了约 68 万、71 万个名字。
  - 同一批里还测到：往已发布的手写 `.rpy` 里**追加**代码，会让这个文件原有的 init 节点换名。要求语句名全部保留时，新代码放进新文件。
- **冒烟要读写存档时，只改 `config.savedir` 不够隔离**：存档位置是多个目录的组合（`savelocation.init`）：`config.savedir`、桌面端的 `game/saves`、`config.extra_savedirs`（开了 Sync 时 `00sync.rpy` 会把 `<savedir>/sync` 加进去）。存档会写进每一个位置，读档取修改时间最新的那个。所以实验副本的 `game/saves` 会混进别的运行留下的档。做法：在 `python early` 里把 `config.savedir` 指到临时目录（早于引擎决定存档目录）；每次运行前清掉工程的 `game/saves`；**没设临时目录就整段冒烟不启用**（不要用「模式名 = none」这种真值字符串当关闭开关）。否则会改写开发者本机真实的 persistent 和自动存档，而且无法还原。
- **改用新的打包机器 / 暂存目录后旧存档全部读不回**：实测从本机打包换成 CI 打包的第一次，匿名语句名保留率是 0%（新暂存目录里没有上一版 `.rpyc`）。换打包流程前先把上一版的 `.rpyc` 复制进新暂存目录；每次发布后把暂存目录里的 `.rpyc` 备份一份，它是唯一能让旧存档读回的东西。
- **自建 Ren'Py Sync（`00sync.rpy`）与跨设备读档**：
  - **协议长度与格式**：`key_and_hash` 与 `hash_game` 产出的 `<hash>` 和 `?game=` 都是 **64 位小写十六进制**（32 字节 SHA-256 摘要 `.hex()`，SDK 注释里写的「32-character」是笔误）；客户端未压包上限 `SIZE_LIMIT = 10 MiB`，服务端单包上限需留 ZIP + NaCl SecretBox 开销（如 12 MiB），响应带 `Cache-Control: no-store`。
  - **跨设备读档弹出 2 条长确认框、把原版矮确认框按钮压住**：桌面端首次读取另一台设备（如网页端）同步来的存档时，`savetoken.check_load` 会连续弹出 2 条约 32–70 字的 `confirm` 信任确认框。若自定义 `confirm` 屏复用原版矮横条底图（例如 132px 高），多行文案会直接覆盖「确定 / 取消」按钮。做法：对长文本或多行文本（如 `len(msg) > 24`）切到高框多行弹窗；若用自定义文字组件且 `substitute=False`，先调 `renpy.translate_string(msg)`，否则内置 `_()` 警告会原样显示英文。
  - **网页端 `renpy.input` 不走自定义输入屏**：`renpy.emscripten` 下 `config.web_input` 默认为真，`renpy.input(..., screen=...)` 直接改弹入口页自带的 `#inputDiv` / `#inputText`（`renpy-pre.js` 的 `startInput`）：整页压黑、提示语是引擎译文、**没有取消**（只能回车，空回车返回 ""）、`length` **不传给 JS**（只过滤 `allow` / `exclude`）。另外 `DownloadSync` / `UploadSync` 用 `invoke_in_new_context` 默认清掉 screens / top / bottom 层，从菜单打开时背后是纯黑。其提示语来自 `tl/*/common.rpy` 已有翻译，不要在新文件里重复写 `translate … strings`（会报重复翻译）。
    - 不要直接全局关 `config.web_input`：手机浏览器要靠真 HTML 输入框才能弹软键盘、粘贴。
    - 做法（实测可用）：定义同名输入屏的 `variant "web"` 版本（外观与桌面相同），调用 `renpy.input` 期间临时 `config.web_input = False`（`try/finally` 恢复）；输入格上用 `emscripten.run_script` 叠一个透明的真 `<input>`（`color` / `-webkit-text-fill-color` / `caret-color` 全透明，`font-size ≥ 16px` 防 iOS 聚焦放大），位置按画布 `getBoundingClientRect()` 与 `min(w/宽, h/高)` 黑边换算、每次轮询重算（软键盘、转屏会改画布）；输入框上 key / mouse / touch / pointer 事件 `stopPropagation`，否则 SDL 吃掉按键。屏里 `timer 0.05 repeat` 用 `run_script_string` 读值、回车 / 取消标志，游戏字体显示文字、自己画光标；长度、大写、字符过滤在 JS 的 `input` 事件里做。按钮、Esc、右键收尾都要先把 `<input>` 收起再结束交互（同一新上下文里随后可能还要弹错误框）。只想让背景是压暗的菜单：网页上把这两个动作子类化（同类名，存档 pickle 路径不变）改用 `invoke_in_new_context(..., _clear_layers=False)`，输入屏本身 `modal True`。
    - **`input` 设了 `changed` 回车就不提交**：`Input` 收到 `input_enter` 时，没有 `action`、没有 `value` 且设了 `changed` 就什么都不做（只有 `not self.changed` 才返回内容）。用 `changed` 同步输入值的自定义输入屏，要同时给 `action`（例如结束交互并返回当前值），否则「按 Enter 确认」无效。
    - 无头 Chromium 验证：触屏仿真（`has_touch`）里画布照样认鼠标事件；设备像素比改 1，否则 swiftshader 慢到点不动。仿真里程序 `focus()` 会成功，真 iOS 不在用户手势里不弹键盘——未聚焦时在输入格显示「点此输入」，让玩家点一下格子。
    - 无头 iPhone 仿真里，页面刚加载完时对标题按钮的前几次触摸偶尔没反应（同一脚本有时第 1 下就进、有时要 2–3 下）。脚本里不要假定一次点击就到了下一页：点完截图探测目标页的特征像素，没到就重点，并把次数记进结果；不要把这当成游戏缺陷上报，真机另验。
  - **从存档页打开任何 `renpy.input` / `call_screen` 对话框都会冲掉存档缩略图**：这两者内部 `checkpoint()`，把 `interface.clear_screenshot` 置真，进菜单时拍的缩略图在下一次交互被丢掉；之后在同一存档页存档，缩略图就成了存档页本身（取消对话框也一样，所有平台）。修法：把这类调用（如同步的上传 / 下载函数）包一层，调用前保存 `renpy.game.interface.screenshot` 与 `screenshot_surface`，`finally` 里还原并置 `clear_screenshot = False`；包装用模块级函数，不要闭包。验收加一条：开框 → 取消 → 存档 → 缩略图应是游戏画面。
  - **`text (表达式)` 里的字面串不会被提取翻译**：例如 `text (a if cond else "空位")`，翻译生成器只收 `text "..."` 和 `_()` 里的串，多语言下这句一直是源语言。表达式里的字面串要包 `_()`，再补各语言 `translate … strings`。
  - **跨端同步依赖同一套 `.rpyc` 语句名谱系**：桌面包与网页 / 安卓包在不同暂存目录各编译一次，匿名语句名 `(文件, 编译时刻, 序号)` 完全不同（实测 12 个工程两套名字交集都是 0）。跨端读档**通常不报错**，而是沿回滚日志静默退回最近一个 label（实测早了约 190 行），回滚前进也失效；日志里没有 label 时才报 `Couldn't find a place to stop rolling back`。玩家只会觉得「读档位置不对」，很难发现。
    - 只统一 `old-game/` 不够：摘要没变的文件不会重编（名字不动），新语句在两边仍按各自的编译时刻起名。要**只编译一次，把同一份 `.rpyc` 和 `.rpymc` 拷给所有平台的暂存**（只拷对方有源文件的，排除只给某个平台注入的文件），再逐文件比较两边语句名集合，必须完全相同。
    - 统一前已经发出去的另一套名字，用别名表接住。同一份源码的两次编译，pickle 结构完全相同，按遍历顺序（类型和行号都相同）可以 100% 一一配对。表里只存 `[旧版本号, 旧序号, 新版本号, 新序号, 连续个数]`，不含剧本文本。序号为 0 时 pickle 里省略了这个字段，要按 0 处理。
    - 运行时不要往 `Script.namemap` 塞别名：会让遍历 namemap 的地方看到重复值，百万级的表也太占内存。应该包住 **`RollbackLog.unfreeze`**（不是 `Rollback`，挂错类会静默不生效），在 SDK 检查之前，把日志里每条记录上下文的 `current` / `return_stack` / `call_location_stack` 换成新名字。这样回滚定位、调用栈、前进数据（`Forward` 由 `rb.context.current` 生成）都一致。表懒加载，不读档不解析。
    - 已读 `persistent._seen_ever` 的键是名字的 `hash64`，选过的选项 `persistent._chosen` 的键是 `(菜单语句名, 选项)`，都要按表补一次基准名字，并按表的标签记在 persistent 里，只做一次。
    - 实测（同一作两份暂存）：旧谱系的档在统一后的两类包上都回到原句，回滚、前进、快进、选项、`call` 返回都正常；经同步码往返也一样。

## 启动流程与标题

- **工程里没有 gui.rpy → 正常启动不进标题，直接开始游戏**：`gui.init()` 会调用 `layout.defaults()`，后者才加载 `label main_menu_screen`；自己写了 `screen main_menu`、却没有 gui.rpy 的工程，`_main_menu_screen` 找不到任何标题 label 就 return，`_invoke_main_menu` 接着 `jump start`。`_game_menu_screen` 同样是 None，游戏中右键 / Esc 没反应。修法：`init python: layout.defaults()`（或只装标题 `layout.screen_main_menu()`），并显式设 `_game_menu_screen`。
- **冒烟测试要走一遍真实启动流程**：只跳 label 或 `call_screen("main_menu")` 的冒烟永远发现不了上面这种问题。加一个「观察模式」：不改任何流程，按时间截图并记录当前 label / 屏幕，再按时间注入鼠标 / 键盘事件（`renpy.test.testmouse` 或往 SDL 队列塞事件），从 logo 一路点到标题、进游戏、开菜单、回标题。
- 片头影片期间按右键 / Esc 会进 `_hide_windows`，影片播完停在黑屏等点击，看起来像「没有标题」：片头期间在 underlay 键表里吞掉 game_menu 事件。
- 自定义 Esc 键表默认 `capture=True`，不处理时也会把键吞掉；改 `capture=False`，处理了才 `raise renpy.IgnoreEvent()`。
- 标题按钮用整数 tooltip，切到另一个按元组读 `GetTooltip()` 的界面会 TypeError：同一工程里 tooltip 的类型要统一，或改用 hovered / unhovered 写自己的变量。
- **网页版切到后台再回来报 `Possible infinite loop`（8.5.3）**：8.5.3 的 `check_infinite_loop()`（`renpy/execution.py`）在首个截止时间过期后当场抛错，8.6.2 里已改成再给 1 秒宽限；8.5.3 还把检查间隔从 1000 条语句降到 100 条，更容易碰上。典型场景：开场用 `call screen` 播几秒的 logo，标签页在后台被冻结将近一分钟，恢复后交互一结束，后面的语句就报错。
  - 做法：开场界面的每个退出入口（按钮、`timer`、`dismiss`、`game_menu`）在 `Return()` 之前先刷新截止时间：`action [Function(splash_keepalive), Return()]`，函数里调 `renpy.not_infinite_loop(60)`，不要返回值。
  - 复现：冻结页面 55–60 秒再恢复；或者把 `renpy.execution` 的 `il_statements` 设成 100、`il_first_deadline` 设成过去的时间、`il_second_deadline` 设成 0，再让界面返回。只在 8.6.2 上测发现不了。
- **网页版开场收不到第一下按键**：浏览器的 `#presplash` 移除到开场界面出现之间约有 0.2 秒空档，这时的按键会丢，自动冒烟容易误判成「跳不过开场」。冒烟等开场界面出现后再发键。
- 定义了 `label main_menu` 会替换掉主菜单界面；标题 BGM 之类放在 `label before_main_menu`。

## 界面

### 进入、离开、返回

- **从标题打开的界面点「返回」没反应 / 关不掉**：两个原因常一起出现。① `tag menu` 写在被 `use` 的子界面里不作用于外层 screen，外层（`screen load(): use 通用界面(...)`）要自己写 `tag menu`，否则它不会替换标题界面、而是叠在上面；② 标题是 `call screen main_menu` 在等，从它 `ShowMenu` 打开的界面是临时界面，`Return()` 结束的是标题那次交互。标题里返回用 `ShowMenu("main_menu")`，游戏中用 `Return()`，写成一个按 `main_menu` 选择的函数统一用。用模拟点击的冒烟（往 pygame 事件队列发鼠标事件）从标题和游戏中各点一次。
- 同一 `tag menu` 的界面互相切换（存档页 ↔ 读档页）触发的是 `on "replace"`，不是 `on "show"`；进界面时要做的事（播系统语音）两个事件都要接。
- **进入 / 离开界面时要做的事（停标题曲、起试听、恢复 BGM、系统语音）写成显式的进入 / 离开函数**，`on "show"`、`on "replace"`、`on "hide"`、`on "replaced"` 四个事件都接到它。实测同一个项目里 5 部作品各自只挂了 `show` / `hide`：从标题进音乐鉴赏两首曲子叠着放、退出后标题没声音或试听曲留在标题、系统语音从标题进入时不播。一处修了要回头查所有作品。
- **音乐鉴赏 / 音声剧场退出后标题没声音**：标题 BGM 在 `before_main_menu` 起，从标题 `ShowMenu` 出去再回来不会重跑。离开这类界面时检查 music 通道，放的不是标题曲（试听中，或试听后已停）就重新起标题曲。用 `on "replaced"` / `on "hide"` 和退出按钮、右键都走同一个函数。
- 原版右键 / Esc 是「隐藏对话框」时：从 `game_menu` 键位移除，但各菜单界面要自己绑这两个键来关闭；从标题打开的界面「返回」用 `ShowMenu("main_menu")`，游戏中用 `Return()`。
- **只能靠右键 / Esc 离开的界面，触屏上进去就出不来**：手机网页和安卓没有右键，安卓返回键默认绑的是回滚而不是 `game_menu`。每个界面（包括鉴赏的大图浏览、确认框、片尾）都要有画在屏幕上的返回控件；原版没有就自己加一个只在触屏变体显示的。验收时用 `RENPY_VARIANT=touch` 不发键盘事件走一遍。

### 控件与动作

- **矩形里的数字偏左下**：原版布局给的文字矩形（编号、日期、页码、数值框）通常比思源黑体的行高矮。不要 `text … pos 矩形左上`，写一个「容器占满矩形、文字 `xalign` + `yalign 0.5`」的通用组件，全界面统一用。
- 按钮上的字要放进 `button` 里面当子组件，`hover_color` / `selected_color` 才会随按钮状态变；另起一个 `frame` 叠在按钮上的字永远是 idle 色，也不会跟着按钮的变换（悬停上浮）一起动。
- `SetScreenVariable` / `ToggleScreenVariable` 作用在**当前顶层界面**上：在被 `use` 的子界面里用它改子界面自己的 `default` 变量，会报「The 'xxx' screen variable does not exist」。子界面要自己的开关状态时用 store 变量（`default` + `SetVariable`），或者由顶层界面传参。
- **选项点了没反应**：在 `choice` 屏幕内写外层作用域变量要用 `SetLocalVariable`，不要 `SetScreenVariable` 写到外层。
- **点了画面不变、也关不掉（屏幕参数被打回）**：屏幕的**参数**每次求值都会从 `_kwargs` 重新套用（`renpy/sl2/slast.py` `SLScreen.__call__`），所以 `SetScreenVariable("idx", n)` 改参数名只生效到下一次重绘，又被打回初值。典型受害者：全屏 CG 查看器「点一下看下一张差分，最后一张再点关闭」，结果永远停在第一张，触屏没有右键就出不去。可变状态必须是 `default`：`screen viewer(imgs, idx0=0):` + `default idx = idx0`，调用方传 `idx0=`。被 `use` 的子屏改父屏变量不受影响。验收时用真实点击点到最后一张并确认能关闭，只截第一张图发现不了。
- **确认框半中半英**：`FileLoad` / `FileSave` / `FileDelete` / `MainMenu` / `Quit` 的确认文案来自 `layout.LOADING` / `OVERWRITE_SAVE` / `DELETE_SAVE` / `MAIN_MENU` / `QUIT`（英文常量）。自定义 `confirm` 屏如果只把按钮换成原版贴图或文字，提示句仍是 "Loading will lose unsaved progress…"。在 `confirm` 屏里按 `message` 是否等于这些常量，换成原版自己的文案（原版字串表里通常都有「读档 / 覆盖 / 删除 / 回标题 / 退出」五条），没有原版文案的再走 tl 翻译。
- **screen 里的 lambda 读不到 screen 变量**：screen 作用域不是闭包，`lambda: fpage == p` 调用时报 NameError。要么用默认参数固化，要么写 `Action` 子类在 `__call__` / `get_selected` 里用 `renpy.current_screen().scope`。
- **`default True`（`default_focus`）设了，鼠标点开界面后首项没有焦点光效**：SDK 只在「最近一次输入不是鼠标」时（`input_event_time > mouse_event_time + 0.1`）才套默认焦点。键盘 / 手柄进入的界面有，鼠标点进来的没有。原版如果鼠标不碰任何控件时也有一个高亮的当前项（存档页首行、菜单首项、确认框的默认按钮），桌面端要主动 `renpy.set_focus(screen, id)`：不能放 `on "show"`（控件还没建好），用一个 0.05 秒的 `timer` 调。触屏变体把它做成空操作，避免误触。验收要用鼠标点开和键盘开页各测一次，并且测量「有焦点 / 没焦点」的亮度差，不要只看函数调用了。
- **`renpy.get_widget(screen, id)` 取不到想要的那个**：同一个 id 在屏幕里出现多次（例如 NVL 每个条目的文字控件都叫 `what`）时只返回最后一个。断言 / 探针改成遍历屏幕里所有 `Text` 控件。
- **页签按钮一直显示「选中」**：`ShowMenu("同一个 screen", 参数)` 的 `get_selected` 只看那个 screen 是否在显示。不想要选中态时包成 `Function(renpy.run, ShowMenu(...))`。
- **CG 鉴赏切差分时报 `unexpected keyword argument '_transition'`**：`Show` / `Hide` 的转场参数叫 `transition`，`ShowMenu` 的才叫 `_transition`。给 `Show` 写 `_transition=` 会被当成界面参数传进 screen，lint 查不出来，要点到第二张才报错。写 `Show("cg_view", transition=Dissolve(…), ids=ids, k=k + 1)`。鉴赏冒烟要全解锁后点一个有多张差分的格子，一直点到返回列表。
- **`Show` 同一 screen 换参数不会重置 `default` 变量**：从 CG A 打开 viewer 再点 CG B 时，`default frame = 0` 还是上次的值，画面停在上次的帧。换内容要先 `Hide` 再 `Show`（必要时分两次交互），或每次用不同 screen tag；不要只改传入参数就指望状态归零。
- **按钮事件里调用会交互的函数崩溃**：`renpy.movie_cutscene` / `renpy.pause` 等在按钮 `Function` 里调用会嵌套 `ui.interact` 报错。鉴赏里播影片用 `Replay("播放用 label", scope={…})` 进独立上下文；回想结束后恢复音乐用 `config.after_replay_callback`。
- **`Replay` 默认「标签没看过就不可点」**（`locked=None`）：做鉴赏回想要写 `locked=False`。回放是独立上下文，读不到点击前 `SetVariable` 的值，变量用 `scope=` 传进去。
- **记录「看过的 CG」不必改生成器**：往 `config.all_character_callbacks` 挂回调，每句台词开始时读 `renpy.game.context().scene_lists` 里当前显示的图，写进 persistent。
- **两个输入框（姓 / 名）的内容串到一起**：两个 `input` 共用默认焦点时，点第二个框并不会切换输入目标。每个框用独立的 `VariableInputValue`（只有一个 `default=True`），点框时对对应的实例调 `Enable()`，并把当前框高亮。触屏键盘（`_touch_keyboard`）弹出时，输入行和确定 / 取消按钮要移到键盘挡不到的位置。网页版的中文输入见「存档与状态」里 `renpy.input` 那条。
- **每 20ms 轮询的 timer 让界面卡顿**：`Function(..., _update_screens=False)`，真有变化时再 `renpy.restart_interaction()`。
- `config.context_callback`：进入新上下文（打开存读档 / 设置等菜单）时调用。原版「开菜单前先把定时演出结算掉」可以用它置标志，回到正文第一次轮询时一次落地；不要在回调里直接改画面（那是菜单上下文的场景表，回来就丢了），也不要在 screen 的 timer / `Function` 里起新交互（`renpy.pause`）。
- `vbar` 缺省上端是最大值；履历滚动条（上端 = 最早）要 `bar_invert True`，配 `ScreenVariableValue(..., step=1, force_step=True)` 得到整数行号。
- **触屏 / 安卓上自制快捷栏点不到**：SDK 模板 `screens.rpy` 里有一份 `variant "touch"` 的 `screen quick_menu`（英文 Back / Skip / Auto / Menu），只在触屏变体生效，桌面上看不到，会盖在自制按钮条上。用自制快捷栏时把模板的这一块删掉，并在触屏变体下截一张图确认。
- **手机上游戏中回不了标题**：「返回标题 / 结束」只挂在 Esc / 右键打开的系统菜单上时，安卓上没有入口——返回键发的是 `K_AC_BACK`，默认绑的是回滚。原版没有对应按钮时，加一个只在触屏变体显示、不抢眼的「菜单」按钮打开同一个系统菜单。点击即换下一张的全屏查看器（CG 差分）同理，要有触屏下的返回控件，不能要求点完全部差分。

### 鉴赏、标题、对话底栏、语音按钮

- **全屏点击层没有可点击尺寸**：`button:` 只写 `xfill True / yfill True` 在部分嵌套结构里不会形成有效命中区，点击落到 say 的 dismiss。全屏层写 `xysize (宽, 高)`，并测中心、边缘、透明区。
- **逐帧切换吞点击**：在 viewer 的 advance 函数里调用 `renpy.restart_interaction()` 会让后续点击被新交互吃掉。切帧只改状态变量，不要重启交互；只有打开/关闭 viewer 时才需要刷新。
- **CG 差分不是一个封面**：一个缩略图可能对应一组差分。左键逐帧、最后一帧返回、右键返回；帧顺序按剧情首次出现顺序，不按文件名字母序。验收要连续点到最后一帧再点一次。
- **缩略图颜色由 hover 控制**：原版常见「idle 灰度 / hover 彩色」，移开恢复灰度；`viewed` 只影响内容/解锁，不要因为看过就永久彩色。先做状态矩阵再写 screen。
- **悬停光带是预渲染图**：不要用 text outline / 阴影模拟。用原版 `_over` / `_on` 图，确认 `_over` 与 `_on` 是否相同，避免把 hover 当 selected 常驻。
- **标题可能有多张官方背景**：新档/全通/随机；Logo、角色名、副标题可能烤在背景里。每次进入标题重新选，不要在 screen 内写死；标题火焰/粒子是单独层。
- **窗口关闭是独立退出入口**：`config.quit_action = Function(renpy.show_screen, "exit_confirm")`，否则点窗口 X 走 Ren'Py 默认确认框。标题、设置、游戏菜单的 Quit 也要统一到同一张确认框。
- **Log 的喇叭不是「当前正在播放」**：历史条目要保存该句的 `voice.filename`，重播该条；不要在 history 回调里读 `renpy.music.get_playing("voice")`，history 追加时语音往往已经结束。
- **voice 按钮不要绑定任意语音播放**：普通对话语音不应点亮 voice；只有手动重播才进入 active 状态，并记录重播文件；重播结束且未悬停时清除。用 periodic 回调检查文件是否还在播，而不是只看 `afm_enable` 之类的全局状态。
- **auto 的 `afm_time == 0` 是无限等待**：自动速度拉到最大时若算出 0，auto 按钮会选中但正文永远不动。`afm_time` 要 clamp 到正数（如 `max(0.1, …)`），并测最左/最右两端。
- **已读颜色不能硬编码**：自定义 say 屏时，正文颜色要由 `_say_color` 实际读取 `_say_read` / `seen_current(True)` 和用户的已读颜色设置；只把颜色写成常量，设置项不会生效。用全新 persistent 测「第一次灰、第二次红」，再测设置 OFF 恢复灰。`_seen_ever` 是 persistent 里的已读集合，清零发布时要一起清。
- **底栏空白点击会推进对话**：在底栏区域放一个透明 NullAction 按钮拦截，避免点空白被 say dismiss；不要用 modal 整屏，否则文字区也点不动。
- **按钮状态要成对**：`idle/hover/selected_idle/selected_hover` 都要给图；漏一个就会退回默认样式。不同按钮宽度通常不同，不要强行等距。

### 履历、选项、滚动
- **多行内容放进 `button` 被截成一行高、条目互相重叠**：默认 `style button` 带固定 `ysize`（来自 gui 的按钮高度）。履历条目、可点的多行列表项要显式写 `ysize None`。
- **自定义了文本窗，`centered` 旁白却还是另一个小窗口**：内置 `centered` 角色用自己的窗口样式（`centered_window` 等），不跟随 `say` 屏幕。要统一外观就把它并进普通文本窗，或单独按原版样式定义。

- **跳到某条履历**：用 `HistoryEntry.rollback_identifier`（Rollback 记录自身的 id），不是 `record.context.identifier`。
- **`config.history_callbacks`** 在 `history.append` 之前调用；且每句会先加一条 `kind="current"` 的临时条目，改条目只在 `kind != "current"` 时做。
- `config.history_length` 默认是 None（新工程模板里那行被注释），历史记录和任何依赖 `_history_list` 的功能（小说模式累积显示）都是空的。
- 「回到上一个选项」：在选项界面 `on "show"` 时登记当前回滚 identifier，不要在选项前一条语句登记（会退过头）；用前查 `renpy.get_identifier_checkpoints()` 确认还能回退。
- 「上一个选项 / 上一场景」：在选项出现和场景开始时记下 `renpy.game.log.current.identifier`，用 `RollbackToIdentifier` 回去；流程图跳转后清掉这些记录并 `renpy.block_rollback()`。
- **选项显示出 `{#…}`**：生成器给选项加了区分翻译的 `{#id}` 标签后又把整串做了花括号转义（`{{#id}`），Ren'Py 就当普通文字显示。只转义正文，标签原样拼在后面；翻译表的 `old` 也要和剧本里完全一致。
- 无 caption 的 `menu` 不画对话框，窗内菜单（存档 / 读档等）跟着消失，鼠标用户在选项处没法存档。`config.choice_empty_window = extend` 看似能解决，但有副作用：extend 会重加履历最后一条并按 voice_sustain 挂上旧语音、触发 character 回调、框里是说那句时的语言。更稳的做法：自定义 `choice_empty_window` 函数，把 say 屏幕包成临时屏幕显示上一句（按翻译 ID 取当前语言原文），不碰履历和语音。
- 带条件的选项（如「H 选项固定」）：原作常在**可选项只剩一个时不显示、直接执行**，一个都没有时继续走后续分支。生成时先算可选项列表再决定出不出 `menu`，否则会出现只有一个按钮的选项框。
- **viewport 滚不动**：viewport 里放了和它同高的 `fixed`（滚动范围 = 子件高度 − 自身高度 = 0）。要「短内容贴底、长内容可滚」用 `frame: background None; padding (0,0); yminimum H` 包 `vbox: yalign 1.0`。
- `vpgrid` / `viewport` 的 `scrollbars "vertical"` 在没有 gui 样式的工程里，默认滚动条会占满整个宽度，内容区宽度为 0，界面一行都不显示：去掉 scrollbars，或自己给滚动条样式。
- Screen Language 属性值里的条件表达式要加括号：`thumb (A if t else Null())`，不加括号 lint 报「if 不是 bar 的子语句」。
- **自动图像扫描把文件名当修饰符**：几万个素材、名字带 `@` 时，在 `init -999` 设 `config.image_directories = []`（`define` 在 init 0 太晚），运行时按路径引用。

## 多语言与翻译

- `voice` **语句**和后面那句台词属于同一个翻译单元：翻译块里不写 voice，切语言后就没语音；可在 6 万句级的翻译文件里写 voice 语句，编译会从几分钟变成半小时以上。改用 `$ voice("…")` 函数调用（不进翻译单元，各语言共用），翻译块只放台词。
- 多个文件各写一份 `translate <语言> strings`，同一句 old 重复定义会直接报错。人名、选项这类短串更好的做法是生成时把两种语言都带上、运行时按当前语言挑，也能避免「同名不同人」的映射错误。
- 多语言字体用 `translate <语言> style <样式>: font …`：切换语言时 Ren'Py 先还原 init 时的样式再套 translate。只在 Python 里按语言选字体、但 say / 历史 / 确认框的样式写死一种字体，会让日文、繁中正文都用简中字形。
- **某句译文留空时不要生成空的 `translate` 块**：不生成就会自动显示原文，不会出现空白对话框。AI 补译分批落地、部分语言暂缺译文时尤其要这样。

## 渲染与图像预测

- **网页版视频全黑**：Transform 里显式 `nearest False` 时，网页版视频纹理整片黑。复位采样用 `nearest None`。
- 点采样（`nearest True`、关 mipmap、`subpixel False`）只给立绘和静态背景；动态缩放、视频、粒子、遮罩过渡不要用。
- 无头 / 软件渲染器下，ImageDissolve、混合模式、整屏 alpha 等 GL 效果全部降级，看起来对不代表 GL 下对——效果类问题要用真实 GL 验证（离屏窗口）。
- **自定义着色器取不到 sampler2D 统一量**（ShaderError / KeyError）：查表类滤镜改成多项式系数，用 vec4 统一量传入。
- **`AlphaMask` 只用遮罩的 alpha**：灰度遮罩图（不透明 RGB）先把红通道写进 alpha：`im.MatrixColor(Image(mask), im.matrix(0,0,0,0,1, 0,0,0,0,1, 0,0,0,0,1, 1,0,0,0,0))`（ImageDissolve 内部也是这么做的）。
- `Displayable.visit()` 要返回 displayable 列表，返回路径字符串会出错。
- **每张新图都卡一下 / 网页版每张图都先糊后清**：Ren'Py 只预测原生 `show` / `scene` 语句和界面（往后看 `config.predict_statements` = 32 条）。画面由 `$ 运行时函数(...)` 驱动时预测器什么都看不到，每张图都是显示那一刻才加载；网页版图片按需下载，没下完先显示 `_placeholders/` 里的低分辨率占位图（马赛克），下完再换。做法：在 `config.predict_callbacks`（每次交互都跑；网页端空闲帧几乎不进 expensive 那条路）里从当前语句往后走几句台词，把后面 `$` 语句的字面量参数解析成图片文件，交给 `renpy.display.predict.displayable()`；或者把运行时调用做成带 `predict` 的自定义语句。只做预测，不执行剧本代码。resolver 要调用运行时自己的「名字 → 文件」函数、返回和运行时同一种 displayable（缓存键才对得上），且不能带 `renpy.image_size` 这类同步解码。用 `config.debug_image_cache` 跑同一段剧情比较 `Total Miss` 条数来验证（六部作品实测正篇与回想的剧情图 miss 从几十到两百多降到 0–3；网页端合成工程先糊后清 64/64 → 2/64）。现成的通用实现：`scripts/renpy_predict/`（`port_predict.rpy` + 每作一个 resolver）。**回想（`renpy.call_replay`）是嵌套上下文**：SDK 的预测协程在 `len(contexts) >= 2` 时不调 `config.predict_callbacks`，只预测父上下文的画面，所以只挂这两个回调的话回想里等于没预测（实测某回想 30 句 miss 9 条，自动推进还极慢）；要另外包一层 `config.predict_statements_callback`（任何上下文每次交互都会调），嵌套时在那里做同一步。包这一层的 `init` 优先级不能超过 999：超出 −999…999 的范围 lint 会报 error。
- **网页版语音翻到那一句才开始下载**：生成器产出「每句之后几条语音」的前瞻表，在 `screen say` 的 `on "show"` 里对还不在内存文件系统里的文件调 `renpy.webloader.enqueue(relpath, "voice", None)`（只在 `renpy.emscripten` 下）。**三个参数都是必填**（8.5.2 / 8.5.3）；队列里的语音超过 `config.predict_statements` 条后，新的会被丢掉，所以只提前取几条。`Function` 调用的函数必须返回 `None`，返回别的值会直接结束当前交互。图片用上一条的预测，不要另做一套。
- **网页版提前下好的图偶尔又变回占位图**：下载完成后 SDK 只把缓存里的占位图作废，要等下一次预测 / 显示才解码真图；真文件约 70 秒后从内存文件系统删除，但删除循环写在 `process_downloaded_resources` 的 `if not queue: return` 之后，只在还有别的下载没完成时才跑。所以平时慢慢读不会丢图；「一句停很久 + 期间有下载一直没完成（大 BGM、卡住的请求）」时才会。包一层 `renpy.exports.flush_cache_file`：作废之后立刻对那几个缓存项 `renpy.display.im.cache.get(图, predict=True, texture=True)`（实测这种情形 1/64 → 0/64，不增加卡顿）。

## 发行包

- **桌面版启动就报 `No module named 'gui7'`**：工程是从 SDK 的 `gui/` 模板目录直接拷出来的，带着 `game/guisupport.rpy`——它的 `init 100` 块在非移动端从 `<SDK>/launcher/game` 导入 `gui7` 重新生成界面图。开发时 SDK 在旁边，一切正常；发行包里没有 launcher，桌面三平台启动即崩，安卓 / 网页（`renpy.mobile`）不受影响，所以只测手机和网页发现不了。只保留里面的 `gui.scale` 定义。**发布前至少把打出来的桌面包真的启动一次。**
- **网页版图标偏粉、发虚（出现假透明）**：`web-icon.png` 存成了不带透明通道的 RGB24。`launcher/game/web.rpy` 的 `generate_web_icons` 读进来不转格式就 `smoothscale`，缩放结果读错（8.5.2）。源图正好 512×512 时，512 那张是直接另存的、看着正常，其余尺寸和 maskable 全坏；源图更大时连 512 那张也经过缩放。打包不报错。做法：源图存成 RGBA；改不了源图时，打包后用 Pillow 从原图重建 `icons/` 下各尺寸和 maskable。检查：打开构建目录里的 `icons/icon-72x72.png`，和原图缩到同样大小比颜色和 alpha。
- **网页版 `import ctypes` 让初始化直接崩溃，报错界面上回调又接着报错**：网页运行时没有 `_ctypes`（其他缺的模块见 packaging-web「网页版没有的 Python 模块」），`init` 阶段一抛异常，启动就中止了。这时 `default` 变量还没赋值，而已经挂上的回调（`config.periodic_callbacks`、`interact_callbacks` 等）在报错界面上照样跑，直接读变量名会再抛 `NameError`，把人引到错的地方。做法：导入套 `if not renpy.emscripten:` 或 `try / except ImportError`；回调里读 `default` 变量写成 `getattr(store, "名字", 默认值)`（命名 store 里先 `import store`）。查 traceback 从最早的那个异常看起。桌面开发测不出来，要真打网页包打开一次。
- **开发用的 `.rpy` 排除了，`.rpyc` 还在包里**：`build.classify("game/**.rpy", None)` 只排除源码。冒烟 / demo 文件（`zz_*.rpy`）要连 `.rpyc` 一起排除（`"game/zz_*.rpy*"`），否则发行版里设一个环境变量就能触发冒烟流程。规则先匹配先生效，写在通用规则前面。

### 干净发布 / 清零

- 真实 persistent 路径、一次性 reset marker、全解锁迁移、旧包进程锁和 ZIP64 的完整流程见 [packaging-desktop.md](packaging-desktop.md)。

## 工具链

- **`.rpyc` 头的 `script_version` 分不出 8.5 和 8.6**：8.5.2 与 8.6.2 的 `renpy.script_version` 都是 `5003000`，文件头都是 `RENPY RPC2`，pickle 里的 `version` 也是这个数。`game/cache/bytecode-312.rpyb` 只说明字节码是 Python 3.12 编的，8.5.2 同样是 3.12，也不能当版本。`config.version` 是作品自己的版本号。有的工程会放一个一行文本的 `game/version`（内容是 SDK 版本），有就当线索，没有也很常见。判定看源码有没有旧 SDK 不存在的 API。对照过两边源码，下面这些 8.6.2 有、8.5.2 没有：`register_shader(..., glsl=)`（8.5.2 的 `ShaderPart` 只接受 `vertex_<优先级>` / `fragment_<优先级>`，`glsl=` 会抛 `Keyword arguments to ShaderPart must be of the form {vertex,fragment}_{priority}`）、`renpy.start_predict_shader`、`renpy.python.compile_cache`、`renpy.game.interface.prediction_task`、`config.preload_threads` / `config.preload_thread_autocap`、`config.gl_program_cache`、`config.font_memory_buffer_size`、`renpy.persistent.pending_save`。`renpy.astsupport.hash64` 在 8.5.2 里就有，不能拿来当 8.6 的证据。不可信的工程不要 `pickle.loads` `.rpyc`，版本只读文件头和源码。要换 SDK 就另下一份，对官网 `checksums.txt` 的 SHA-256 再解压，web 支持包放进同一目录，不要改正在用于已发布作品的那一份。
- **Windows 上 lint 没输出**：`renpy.exe <工程> lint` 什么都不打印（空 ≠ 干净）。用 SDK 自带 python：`lib\py3-windows-x86_64\python.exe renpy.py <工程> lint`。
- **WSL 调 Windows 程序时环境变量没传过去**：要在 `WSLENV` 里声明变量名。
- **从 SSH 启动的 Windows 进程**会在那次 SSH 调用结束时被收掉（连接中途掉线也一样：任务做了一半就没了，没有报错）；长任务保持连接、用计划任务，或用 `Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine="cmd /c x.bat"}` 起（不在 SSH 会话的作业对象里），批处理把输出写日志、末尾写完成标记，按标记等待。
- **等待后台进程别用 `pgrep -f`**：它会匹配到发起等待的那条命令本身，永远等不完。用 PID、日志标记或 flock。
- **冒烟启动器超时 / 崩溃也返回 0**：包一层启动器时，超时、进程异常退出、新生成了 `traceback.txt`、日志里有失败标记，都要返回非 0；否则「跑过了」和「跑挂了」在流水线里没有区别。
- **测了 0 条也报通过**：回归脚本用正则从剧本里捞要测的条目时，换一部作品命名格式不同就匹配 0 条，然后打印「0/0 正常」。捞到的条数要断言大于 0。
- **`init` 优先级超出 −999…999，lint 报 error**：`init 1900 python:` 能运行，但 `renpy.py <工程> lint --error-code` 报「The init priority (1900) is not in the -999 to 999 range」并返回 1。想「最后执行」就用 `init 999`，别的文件里要在它之后的设置挪到 999 之前。
- **尺寸写成浮点数变成「倍数」**：`xysize (450.0, 48.0)`、`Transform(xysize=(w, h))` 里的 float 表示可用空间的比例，不是像素。生成器把 `w * 1.5` 原样写出去，嵌套几层后尺寸变成无穷大，放置时报 `cannot convert float NaN to integer`。像素尺寸一律写 `int`（`pos`/`anchor` 同理）。
- **对图层做 blur 时透明区域出灰色棋盘格**：`show layer master at Transform(blur=…)` 时，画面上没被任何图盖住的透明区（例如加左右黑边的 4:3 CG 两侧）会被渲染成不透明的灰色棋盘格。有黑边的图下面先 `scene black` 垫一层不透明底。
- **层上的整体特效**：`show layer <层> at <ATL>` 做震动 / 模糊 / 着色最省事。ATL `function` 用模块级类（可 pickle），偏移叠加在该对象原位置的变换上，不要覆盖。层上的 `blur` 在 GL 下可用（透明区域的棋盘格见上一条）；`matrixcolor` 没有 `InterpolateMatrix`，要插值就让 `TintMatrix` 的颜色本身线性变化。帧横排的长图做逐帧动画：ATL `crop` + `block:` / `repeat`，帧宽 = 图宽 / 帧数。
- **`config.skipping = "fast"` 不执行台词**：它直接跳到下一个选项，爬行器用它会「0 句、0 报错」地假通过。全剧本爬行用 `config.skipping = True`，并统计每个场景实际执行了几句。
- **菜单里的 `Jump` 留在菜单上下文**：从游戏菜单（ShowMenu 打开）里跳到剧情 label，要用 `renpy.jump_out_of_context(label)`；直接 `Jump` 会让剧情在菜单的上下文里继续跑。
- **别用 shell stdin 传中文源码**：PowerShell / 管道会把中文写成 `?`；用编辑器的 UTF-8 写文件，或先写 UTF-8 临时文件再让 Python 读取拼接。
- **在 `config.label_callbacks` 里抛异常停不住剧情**：爬行器想「走到下一个场景 label 就停」，在回调里 `raise` 自定义异常，外层 `renpy.call_in_new_context` 的 `try/except` 收不到——异常先被 Ren'Py 的脚本执行器当成错误，弹出错误界面后卡住（离屏跑就一直挂到超时）。改抛控制流异常 `renpy.game.JumpException("停止label")`，那个 label 里 `$ renpy.set_return_stack([])` 再 `return`，新上下文就干净地结束。
- **「从当前位置移动」的 ATL `function` 读到的起点是 0**：同一 tag 换新变换时，`Transform.take_state` 会把 `xpos`/`ypos` 置成 `None`，旧变换算好的位置放在 `trans.state.inherited_xpos/ypos`（可能是 `position` 对象：`absolute + relative × 可用宽高`）。函数里写 `trans.xpos or 0` 就会让每次移动都先跳到左上角再走。起点要读继承值并换算成像素；直接 `print` 一下第一次调用时取到的起点，最快能发现。
