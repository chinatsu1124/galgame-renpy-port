# QLiE（ImoScripter / ImoAVG）

经验来源：同一系列 6 部，引擎版本跨 2011–2024（1280×720 为主，末作 1920×1080）。

## 文件与解包

| 内容 | 位置 / 格式 | 工具 |
|---|---|---|
| 封包 | `GameData/data*.pack`，尾部签名 `FilePackVer1.0 / 2.0 / 3.0 / 3.1` | `scripts/qlie/qlie_unpack_v1.py`（1.0/2.0）、`qlie_unpack_v3.py`（3.0）、`qlie_unpack_v31.py`（3.1）；也可用 GARbro |
| 剧本 | `.s`（文本，Shift-JIS 或 UTF-16） | 直接读 |
| 动画 / 模板 | `.b` = **ABMP 复合容器**，不是图片 | `scripts/qlie/inspect_abmp.py`、`dump_b_timeline.py` |
| 图片 | `.png` 可能是 `DPNG` 分块容器（文件头 `DPNG`） | `scripts/qlie/normalize_dpng.py` 原地转标准 PNG |
| 压缩流 | `unknown.dat` 多为 `1PC\xff` | `qlie_unpack_v3.decompress_1pc` |

- FilePackVer1.0 有三种组合（v1 索引 + v1 加密 / v1 索引 + v2 加密 / v2 带 hash 索引 + v2 加密），逐个试，取第一个能完整解析索引的。
- 3.1 的密钥来自 `pack_keyfile` 游走混合生成的 0x400 字节缓冲，名字是 UTF-16 逐字 XOR。
- 汉化版常把中文剧本放进另外的封包或 exe 资源（EVB 虚拟文件系统、`cndata.dat` 之类），要单独找索引。

## ABMP（`.b`）

- 外层 `abdata / abimage / absound / abimgdat / absnddat`，内层 `abmotion` + `ablayer` 运行时对象。版本矩阵随引擎升级：abmotion10–12、ablayer10–25、abdata10–15；后期版本的名字改成 UTF-16LE（`i16 字符数 × 2`）。
- **先导出时间轴再翻译**（`dump_b_timeline.py`）：只读每层第 0 帧会丢掉整段动画。
- 很多 `.b` 是**模板**：`ズームアウト_01.b` 这类只定义缩放动作，真正显示的图由剧本 `\li` 注入；logo 模板同理。
- 合成方式枚举从 0 起算（`alNoneBlend, alPass, alPut, alAlpha, alScreen, alModulate, alAbs, alHigh, alLow, alAdd(9), alSub …`）。不要按脚本层的 blendmodename 关键字表去数。

## 剧本 `.s` 的语义要点

- **对象模型**：`BG1..4 / Motion` 是常驻图像对象，`SE / Env / Voice / BGM` 是声音对象，立绘走角色槽 + 模板参数（`^cadd / ^cbase / ^cface / ^ce / ^cd`）。运行时要维护对象状态，不能逐条翻成孤立的 `show`。
- **坐标**：`\p,x,y` 是**对象中心**；例外：`Button_Thum.b` / `Button_Page.b` / `Scroll_Bar*.b` 是左上角，`PageButton.b` 又是中心。立绘 `^charaXX` 的 `x/y` 是**底中心**落点，默认 `(640, 720)`，每个槽的坐标要持久继承。
- `^mvol,BGM1,0` 是把 BGM 音量调到 0（不是停止）。
- `^sentence,$overlap` 作用于**下一次**显示切换；`$cut` 清除这个标记（容易漏）。
- `^bgXX,show:false` 只隐藏、保留对象状态；`clear:def` / `file:none` 才清空。
- **对白后面紧跟的 `^chara` / `^camera` / `^bg` / `^face` 属于本句的显示周期**：要前置到 say 之前，否则立绘晚一拍出现。前置时先 `window show None`，避免对话框闪一下。
- **头像（face）**：只在所有者说话时显示，换人说话（包括旁白）时引擎会自动隐藏，原剧本里经常省略 `^face,show:false`。
- 镜头 `^camera`：zoom 是「取景矩形 → 全屏」。底中心焦点和中心焦点的取景公式不同；不要对 `master` 层整体做 offset + zoom（会带走层原点、露出透明区），也不要用 ATL `crop` 模拟（crop 是遮罩，不是取景）。
- `move:outback` 更接近 Ren'Py `_warper.easein_back`。

## 画面

- 原版是点采样（nearest）观感：立绘和静态背景用无 mipmap、无亚像素的点采样 transform；动态缩放、视频、粒子、遮罩过渡不要用。
- 汉化版配置的缩放滤镜（Lanczos 等）只影响非 1:1 显示，1:1 时点采样最接近。
- Ren'Py 的 `config.window = "auto"` 会在连续 `show/with` 之间自动收起对话框，原版没有这个行为：QLiE 移植用 `"show"`，只在原版明确收起的位置 `window hide`。

## UI

- 存读档、CG、回想、音乐、设置都是 `.b` 布局 + 图片；坐标读布局，不要量截图。
- `Scroll_Bar` 宽度用 ABMP 根节点的逻辑尺寸（不是抽出的 PNG 画布，PNG 带 padding）。
