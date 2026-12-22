---
name: galgame-renpy-port
description: 把 Galgame / 视觉小说从原引擎（YU-RIS / YSTB / YCG / YPF、QLiE、KiriKiri Z / KAG / KAGEX、Entis GLS / Cotopha，以及其他未知引擎）转译成原生 Ren'Py 工程，并在网页、电脑、手机上发布。覆盖解包、文件名还原、反编译系统脚本、写《引擎语义》、剧本生成器 + 运行时、原版界面复刻、对照原版验收、Ren'Py 多平台 / 网页打包。Use when porting a visual novel / galgame to Ren'Py, converting engine scripts (YU-RIS .ypf/.ybn, QLiE .s/.b ABMP, KiriKiri XP3 / TJS2 / PSB .scn / TLG, Entis NOA / CSX, Unity AssetBundle / IL2CPP), building a scenario generator, or debugging Ren'Py port issues such as layout offsets, transitions, web memory, save pickling.
---

# Galgame → Ren'Py 移植

经验来源：七种引擎、十五部作品的完整移植——YU-RIS（一部 4.79 作品，198 章 / 3.7 万句 / 多音轨 H 语音）、QLiE（同一系列 6 部，1280×720 / 1080p）、Entis GLS / Cotopha（800×600）、KiriKiri Z 三部（KAGEX 1280×720；KAGEnvironment Steam 版 1920×1080，四语言 PSB 剧本）、Leaf LFScript（1280×720）、Artemis（1920×1080）、KaGuYa ADV 两部（Pure×Holic / Mama×Holic，1280×720，含 MAP 多分支路线与好感度系统）。
目标始终是**转译成原生 Ren'Py**（label / say / ATL / Screen Language），不在 Ren'Py 里写原引擎的解释器，也不把原引擎编译到 Web。

> 只用于你拥有、并已获得移植 / 发布许可的作品。不要分发游戏素材、解包密钥或原版可执行文件。

## 红线（每个阶段都适用）

1. **先找证据再动手**：画面不对时按「原版脚本命令 → 素材本身 → 系统脚本反编译 → 原版截图」的顺序查。不要看着截图猜坐标。
2. **生成产物不手改**：剧本 `.rpy` 由生成器产出，修问题改生成器或运行时再重新生成。删 `.rpy` 时连同 `.rpyc` 一起删（Ren'Py 会加载孤立的 `.rpyc`）。
3. **运行时状态必须能进存档**：只放 dict / list / 数字 / 字符串和模块级类。ATL `function` 不能是闭包，否则存档时 pickle 失败。
4. **绝不占用用户的主屏幕**：原版和移植版的截图、冒烟、爬行、测试都在屏幕外窗口 / 无头环境里跑，不动鼠标、不抢焦点、不弹到用户桌面（`scripts/common/`）。Windows 离屏运行统一带 `SDL_VIDEO_WINDOW_POS=-4000,-4000`、`SDL_WINDOW_NO_ACTIVATION_WHEN_SHOWN=1`、`SDL_AUDIODRIVER=dummy`；网页版用独立 `userDataDir` 的无头浏览器 + SwiftShader。后台 PostMessage / 无头鼠标无效时先试键盘导航；仍不行就停下来报告，由用户安排时间，不要自行切换成真鼠标或可见窗口。
5. **默认不运行原版 exe**：能静态解包就静态解包。确实需要运行（运行时解密、对照截图）时，先确认许可，并且只在后台跑。
6. **会改用户偏好的冒烟要还原**：先深拷贝 `_preferences`，结束时写回；存档用临时档位，测完删掉。
7. **验收标准是肉眼看不出差别**：和原版并排看一致即可，不追求逐像素一致，也不为肉眼看不出的差异花时间。
8. **交付前自己先验收**：给人看之前按 [references/acceptance.md](references/acceptance.md) 把成品从头点一遍（真实启动到标题、每个按钮、每个界面能退出、存读档往返、鉴赏点到底），修完问题后重走。让别的模型审代码不能代替把成品跑起来。没验证的项如实写「没验证」。第一步先跑自检 `python3 scripts/selfcheck/selfcheck.py <工程>`（静态检查，给了 SDK 可加 `--lint --smoke`），有失败项先修完再往下走。
9. **能用原生语句就用原生语句**：立绘、背景、CG 的显示生成 `show` / `scene` / `with`（多层立绘用 `layeredimage`），只把原生表达不了的部分（按语音时间点换表情、原引擎特有的滤镜）交给运行时函数。整部剧本都是 `$ 运行时函数({...})` 等于在 Ren'Py 里解释原引擎的指令流：图像预测、lint、读档重建全都要自己补（见 [references/generator-runtime.md](references/generator-runtime.md)「原生语句还是运行时调用」）。
10. **所有产物只放用户指定的项目文件夹**：解包、转换、截图、日志、临时脚本、浏览器 profile、下载的校验/约束文件、凭据临时文件、失败 traceback、修复输出，全部写在项目目录内（推荐统一放项目内 `work/`）；不得擅作主张写到系统临时目录（如 `C:\Users\…\Temp`、`/tmp`）、用户主目录、桌面或其他盘。确实需要目录外路径时先征得用户明确同意，用完清理。上传凭据 / authorization / 预览 URL 不写入日志、仓库或对话，临时文件用完立即删除。
11. **子 agent 和后台进程按需开、必须关**：根据任务实际需要决定是否并行开子 agent（独立只读研究、规格排查、独立审查适合并行；小任务、强依赖改动不必硬拆）。任务/阶段结束前必须清点并关闭自己启动的全部子 agent、后台 shell、本地 HTTP 服务、无头浏览器及 profile、测试/打包进程，核对 PID 与端口，避免外层超时后残留子进程或子 agent 空转、死循环、浪费 token。
12. **上传/发布后整理项目文件夹**：包体上传并确认后自动清理旧版本 dist 包、旧解包中间物、重复缓存、临时 `work/`、无用截图/日志，保留源码、生成器、工具、文档、关键验收证据和最新可复现包 / 校验和，腾出空间；清理前确认不删掉后续修 bug 必需的东西（详见 [references/packaging-desktop.md](references/packaging-desktop.md)「发布后的项目清理」）。

## 推荐施工顺序（UI / 画面优先）

返工最多的不是剧本，而是 UI、CG/立绘排布和多音轨语音。建议固定按下面顺序：

1. **先逆引擎**：识别格式、解包、反编译系统脚本，写《引擎语义》；先把 UI、CG、立绘、文本、语音五类素材全部拿到并清点。
2. **先搭 UI 框架**：用原版背景/按钮/坐标/状态图把标题、对话框、底栏、存读档、设置、鉴赏壳搭起来；先不接剧情。
3. **再填剧情与画面**：生成章节，按章节填主要 CG 和立绘排布；先对关键构图，再全量铺开。
4. **再做多音轨语音/音频**：普通 voice、H 层 ops、BGM duck/循环、系统语音分开处理；先写校验器再批量生成。
5. **再补设置和功能**：自动模式、已读颜色、语音按钮长高亮、全部退出路径、鉴赏行为按原版 1:1。
6. **最后验收/精修/打包**：状态矩阵截图、全退出路径、干净包和源码包。

> 下面按能力拆分参考资料，施工顺序以本节为准。

## 流程总览

| 阶段 | 产出 | 详见 |
|---|---|---|
| 0. 立项 | 许可、版本选择（哪一版的文本 / 素材）、语言、R18 处理、能否运行原版 | 下文 |
| 1. 逆引擎 / 解包 / 语义 | 全部封包解出；文件名尽量还原；系统脚本反编译；写《引擎语义.md》 | [references/new-engine.md](references/new-engine.md)、各引擎参考、[templates/引擎语义.md](templates/引擎语义.md) |
| 2. 全素材清单 | UI、CG、立绘、文本、语音五类素材全部拿到并清点；先查已有本地化素材 | [references/assets.md](references/assets.md) |
| 3. UI 框架 | 标题、对话框、底栏、存读档、设置、鉴赏壳；引擎有 MAP / 好感度 / 路线图等系统界面的一并做（Kaguya 见 [references/engine-kaguya.md](references/engine-kaguya.md)） | [references/ui.md](references/ui.md)、[references/engine-kaguya.md](references/engine-kaguya.md) |
| 4. 剧情 + 画面 | 生成章节；主要 CG/立绘排布；背景/overlay 恢复；系统菜单/路线分派接进生成器 | [references/generator-runtime.md](references/generator-runtime.md) |
| 5. 多音轨语音/音频 | 普通 voice、H 层 ops、BGM duck/循环、系统语音 | [references/engine-yuris.md](references/engine-yuris.md)（YU-RIS 经验）、[references/assets.md](references/assets.md) |
| 6. 设置与功能 1:1 | 自动模式、已读颜色、语音长高亮、全部退出路径、鉴赏行为；MAP 多分支 / 好感度系统 / 成长弹窗 | [references/ui.md](references/ui.md)、[references/engine-kaguya.md](references/engine-kaguya.md)、[references/renpy-pitfalls.md](references/renpy-pitfalls.md) |
| 7. 验证 / 精修 | lint → 冒烟 → 全剧本爬行 → 存读档往返 → UI 状态矩阵 → 原版对照 → **交付前验收表** | [references/verification.md](references/verification.md)、[references/acceptance.md](references/acceptance.md) |
| 8. 打包发布 | 桌面干净包、源码包、压缩包、网页版、图标、签名 | [references/packaging-desktop.md](references/packaging-desktop.md)、[references/packaging-web.md](references/packaging-web.md) |

Ren'Py 本身的坑集中在 [references/renpy-pitfalls.md](references/renpy-pitfalls.md)，任何阶段遇到「Ren'Py 表现和预期不一样」先查它。

## 阶段 0：立项时要问清的事

- **许可**：是否已获移植 / 分发许可；R18 内容要不要，用哪个来源（有些官方版的 R18 只有光修正）。
- **数据来源**：同一作品常有多个版本（原版、复刻版、官方中文、民间汉化、Steam 多语言版）。选定**一个**作为剧本和素材的主来源，其他只作参考，避免混用。
- **语言**：要哪些语言、默认哪一种；字幕图、名牌图这类图片文字也要按语言准备。
- **字体**：默认**还原原版字体**（对白、人名、按钮），不要直接换成思源黑体。按 [references/assets.md](references/assets.md)「字体还原」的顺序找：原版附带的字体文件 → 位图字库矢量化 → 识别出原字体（商业字体要用户确认授权）。都不行才用开源字体兜底，并按实际用到的字裁子集。不要分发系统自带的商业字体。
- **运行原版**：能不能运行原版 exe 来截图对照（决定阶段 7 能否逐帧对位）。
- **偏好与默认值**：描边宽度、阴影轻重、字号、设置页是照搬还是重排这类审美决定，第一次定下来就写进项目的常驻说明（`CLAUDE.md` / `AGENTS.md`），后面的作品直接沿用；拿不准的先出两三张对比截图让人选，不要自己定一个再反复改。同一条偏好让人说第二遍就是流程问题。
- **原版功能清单**：从系统脚本和设置页列出原版的功能点（见 acceptance.md 的 E 节），作为交付时逐项核对的依据。

## 阶段 1：逆引擎、解包与《引擎语义》

### 1.1 识别与解包

1. 看文件特征识别引擎（[references/new-engine.md](references/new-engine.md) 有特征表）：
   YU-RIS = `*.ypf` + `*.ybn`（YSTB），`.png` 实际是 YCG；QLiE = `GameData/*.pack`（尾部 `FilePackVer`）；KiriKiri = `*.xp3` + `*.tjs` / `*.ks` / `*.scn`；Entis = `*.noa` + `*.csx`；Unity = `UnityPlayer.dll` + `<游戏>_Data/`（资源容器、代码后端、剧情框架要分别认，见 [references/engine-unity.md](references/engine-unity.md)）。
2. 先用现成工具（GARbro、arc_unpacker、引擎专用 dump 工具），解不开再自己按 exe 反编译写解包器。
3. **文件名还原**：加密封包常常只存哈希。字典来源依次是剧本里出现的全部字符串（加常见扩展名）、命名规律展开（立绘 `<基名>_<档>_<图层号>`、CG 加 `large_` / `thum_` 前缀）、UI 布局表里的文件名列。还原不了的按内容和引用关系认。
4. 清点：统计各类格式和数量，标出私有格式（TLG、DPNG、ERI、ABMP、YCG……）。

### 1.2 先写《引擎语义》再写代码

这是多次移植里返工最少的做法。用模板 [templates/引擎语义.md](templates/引擎语义.md)，每一条都写明出处（反编译函数、脚本行号）。至少要覆盖：

- **执行模型**：一句台词由哪几条命令组成；画面命令是立刻生效，还是先改状态、等下一次刷新或下一句才统一落地。
- **过渡是同步还是异步**：文字是否等过渡结束才出现（KAGEX envupdate、Entis 换 CG 时会等；只换立绘时不等）。
- **坐标语义**：锚点是中心、左上还是底中心；y 轴方向；透视 / 缩放怎么换算；层级数字越大越靠前还是越小越靠前。
- **缓动方向**：原版的「加速度 > 0」对应 Ren'Py 的哪条曲线（Ren'Py 的 `easein` 是先快后慢，`easeout` 是先慢后快，名字容易用反）。
- **存档与回滚**：原版存的是什么状态，读档时怎么重建（KAGEX `.scn` 每行自带完整状态快照）。
- 声音通道、自动模式时长、快进时哪些演出被跳过、各界面的弹出动画。

拿不准的语义先做一个最小 demo，和原版截图比对后再推广。

## 阶段 2：全素材清单

在写任何界面或剧情前，先把五类素材拿全并清点。缺一类就继续补，不要边做边找：

- **UI**：标题、对话框、底栏、存读档、设置、鉴赏、Log 的背景 / 按钮 / 状态图 / 光标 / 音效；先查工程和汉化补丁里已有的本地化素材。
- **CG**：普通 CG、差分帧、事件 overlay、缩略图；记录每个封面 → 帧列表。
- **立绘**：图层表、表情组、多档尺寸、原版图层顺序和对位偏移。
- **文本**：主剧本、系统脚本里的界面文字、选项、结局名、提示语。
- **语音 / 音频**：普通 voice、H 层语音、系统语音、BGM、SE、影片；记录通道和循环/淡出语义。
- **按需转换**：`game/` 下只放剧本实际引用的素材；文件名转 ASCII（原名保留在映射 json 里）。

素材命名、格式转换和元数据规范见 [references/assets.md](references/assets.md)；YU-RIS 的具体位置和格式见 [references/engine-yuris.md](references/engine-yuris.md)。

## 外部协作（另一个模型 / 子 agent 做只读研究和审查）

- **先判断要不要拆**：按任务实际需要决定是否开子 agent。大块独立只读研究（渲染几何、界面坐标与行为、流程图 / 鉴赏规则、私有动画格式、MAP/好感度公式）和独立代码审查适合并行；小改动、串行强依赖、需要共享同一工程锁的测试不要硬拆，避免互相覆盖 `.rpyc`/存档。
- 子 agent 的**所有输出**（截图、日志、报告、临时副本）也只能放用户指定的项目文件夹内（例如 `work/subagent/<主题>/`），任务书写明目录；不要让子 agent 写到系统临时目录/主目录。
- 任务书写清数据位置、要回答的问题、输出格式（带文件:行号出处、不确定项单列）、禁止修改的文件；并行跑原版/移植版时各自隔离 save/persistent 目录。
- 每写完一批运行时 / 界面代码，交给另一个模型做只读审查，改完再请它逐条核对一轮（见 references/verification.md「没有原版可跑时」）。
- 用命令行代理时注意：任务书要从标准输入或参数完整传进去（后台脚本里 `cmd < /dev/null` 会把管道进来的任务书吞掉）；等它结束要看进程，不要 grep 日志里的「DONE」（日志里可能就有这个词）。
- **结束必收尾**：每个子 agent / 后台 shell 完成或取消后都要确认已退出，回收结果并检查它启动的服务、无头浏览器、测试进程是否残留；不要把子 agent 或常驻轮询留在后台空转，防止死循环/超时重试白白消耗 token。

## 阶段 3–6：界面 / 剧情 / 音频 / 设置

- **阶段 3 · 原版界面**：所有界面直接用原版的图片和坐标（从布局文件 / 反编译读，不要量截图）。`button:` 一律写 `padding (0, 0)`；全屏点击层写好 `xysize`。详见 [references/ui.md](references/ui.md)。
- **阶段 4 · 生成器和运行时分工**：生成器只做翻译（命令 → 运行时调用 + `say`），每句台词带固定 id（`id line_123` 之类），各语言用 `translate` 块按同一 id 对上；演出语义放在运行时 `.rpy`，生成器不写死具体某一章的特例。
- **阶段 4 · 状态驱动不等于全走运行时**：引擎是「对象 + 属性」模型的（QLiE、KAGEX、YU-RIS），由**生成器**跟踪对象表、算出每句的目标画面，输出原生 `show … at …` / `with`；不要把每条命令硬翻成一行 ATL，也不要把整份状态更新原样丢给运行时函数去解释（红线 9）。
- **阶段 4 · CG / 立绘排布**：先对关键构图（含两种以上姿势、换背景、overlay），确认锚点、缩放档和图层顺序后再全量铺开；立绘用独立 tag，不要互相覆盖。
- **阶段 5 · 多音轨语音**：普通 voice、H 层 ops、系统语音分开处理；H 层默认循环，停止时不 seek 回开头，BGM 要 duck / 恢复；先写校验器再批量生成。详见 [references/engine-yuris.md](references/engine-yuris.md)。
- **阶段 6 · 设置 1:1**：自动速度、已读颜色、文字速度、语音长高亮、退出确认都要有真实的运行时消费者，不能只改 persistent。常见返工点见 [references/renpy-pitfalls.md](references/renpy-pitfalls.md)。
- **阶段 3/6 · 系统界面（Kaguya MAP / 好感度等）**：`program 2` 的地图不是摆设，必须真正实现主地图 → 地点 → キャラ選択 → 返回结果码 → 脚本分派；`program 0` 的职员表/结局和 `0x0C exec` 不返回语义一起接。好感度画面按原版素材（心形/瓶子/魅了ゲージ）用变量驱动，不显示原版没有的数字/路线旗标；成长弹窗依赖 `0x05 wait` 的时序，不能忽略。同引擎两作系统不同：Mama×Holic 的溺愛/聖乳/30 天时限见 [references/engine-kaguya.md](references/engine-kaguya.md) §9–§10；Pure×Holic 的 8 地点 MAP、魅了 v49..51、絆 v56..61、絆石位掩码 v62..64、種族因果律 v53..55、TrueRoute 与选项分支见同文件 §12。

## 阶段 7：验证（每次改动后）

全程离屏：不占用用户主屏幕、不抢焦点、不把测试窗口弹到桌面；后台服务/无头浏览器 profile 只放项目内 `work/`。按成本从低到高：Ren'Py lint（Windows 上用 SDK 自带 python 跑 `renpy.py <工程> lint`，`renpy.exe lint` 不输出任何内容）→ 离屏 GL 冒烟（`scripts/common/gl_run.py`）→ 全剧本爬行（快进跑遍每个 label，只看异常）→ 存读档往返 → UI 状态矩阵（`scripts/common/ui_state_probe.py`）→ 指定句子截图和原版并排对照。**网页版还要按平台登记版本实跑**（例如平台登记 8.5.3 就用 8.5.3 SDK `web_build` + 无头 Chrome，而不是只测 8.6.2），覆盖开场/长时间交互/后台标签节流等时序。详见 [references/verification.md](references/verification.md)。整页整状态地找「和原版差在哪」时分三层做（补齐原版证据 → 按画面分类排查并给并排图和测量值 → 强模型核实后才修，每项修复配先红后绿的断言），见同一文件 5c。

交付或投稿前先跑 `scripts/selfcheck/selfcheck.py <工程>`：Ren'Py 8.5 / 8.6 工程的通用静态检查（按钮内边距、ATL 闭包、网页视频采样、网页版不可用的模块、回调里读 default 变量、按需下载规则、开发文件进包、.rpy 与 .rpyc 一致、素材缺失、包卫生等）+ 可选 lint 与冒烟，TyranoScript 工程的轻量检查，旧版 Ren'Py 只提示升级；出 markdown + json 报告，失败带文件:行号和修法，有失败时退出码非 0。

交付前的「从头点一遍」再用 `scripts/renpy_accept/` 自动化：验收爬行器（桌面 + 触屏，真实输入）和闸门（lint → 静态检查 → 爬行 → 断言冒烟，通过时记内容哈希，发布脚本据此拒绝改过没重验的成品）。爬行器 PASS 不等于验收表走完，原版功能清单仍要逐项对。

## 阶段 8：打包发布

桌面干净包、源码包和压缩包见 [references/packaging-desktop.md](references/packaging-desktop.md)：先分清三种产物，确认真实存档路径（`%APPDATA%\RenPy\<name>`），清存档 / 关解锁 / 恢复默认设置，再处理旧包文件锁和 ZIP64。

网页版最容易出问题：按需下载规则（语音放在 `game/audio/` 下会被当成音乐、永不释放内存，要先 `- music <语音目录>/**` 排除；只把 voice 规则写在前面不起作用）、`game.zip` 体积、网页视频不能用 `nearest False`。详见 [references/packaging-web.md](references/packaging-web.md)。剧本是 `$ 运行时函数(...)` 的工程，网页版要先接上 `scripts/renpy_predict/`（图像预测），否则每张图都先显示马赛克占位图。这类工程在 iOS 上还容易被系统杀掉：启动时整套剧本和字节码缓存都解进 wasm，到标题就能超过 1 GB。按 packaging-web「首包与启动内存」处理（字节码孪生条目、紧凑调用、翻译延迟载入、排除到不了的剧本副本）。在共用构建机上排队打包前，先看同一文件里的「构建机（CI）」。8.6 网页版要求 WebGL 2.0；接收别人的工程再打包时的卫生检查（hooks、密钥、`game/cache`）也在同一文件。
**发布前跑图标检查**（`scripts/common/check_icons.py`）：工程根目录缺 `icon.ico` / `icon.icns` / `web-icon.png` / `android-icon_*` / `*-presplash` 时，对应平台会静默用 Ren'Py 默认图；`web-icon.png` 在但不是正方形或边长小于 512 时，网页打包会直接失败。安卓打完还要查 APK。
发布到别人运营的托管站时：站点有机读规格（`spec.json`）或代理说明（`agents.md`）就以它为准；上传前先调预检接口；个人令牌只从环境变量或工程外的文件读，不写进工程、不提交、不打印；失败按错误码改。详见 [references/packaging-web.md](references/packaging-web.md)「发布到托管站」。
安卓签名：同一作品发布后**永远不要换签名密钥**，否则用户无法覆盖安装；新作品第一次发布时生成密钥并立刻做离线备份。APK 上限 4 GB（不支持 ZIP64），更大的作品用「小 APK + 游戏内下载素材包」（`scripts/renpy_android/`），不要为安卓降画质。

**上传 / 发布成功后整理项目文件夹**：确认平台已收到/上线后，按 [references/packaging-desktop.md](references/packaging-desktop.md)「发布后的项目清理」自动清理旧版 dist 包、重复解包中间物、临时 work 脚本/日志/浏览器 profile/服务、不再需要的旧截图；保留源码（`game/`）、生成器与工具、文档、最新报告/关键验收证据、最新可复现工程包和 `SHA256SUMS.txt`，确认没有残留凭据/进程后再结束。

## 移植结束后

做一次复盘：把这次新踩的坑写回本 skill 对应的参考文件（引擎专属 → `engine-*.md`，Ren'Py 通用 → `renpy-pitfalls.md`）。然后按红线 12 整理项目目录，并按红线 11 清点、关闭所有自己启动的子 agent / 后台 shell / 服务 / 无头浏览器，确认没有遗留进程或临时文件在项目目录之外。

## 文件索引

- 引擎参考：[engine-yuris.md](references/engine-yuris.md)（YU-RIS / YSTB / YCG / YPF）、[engine-qlie.md](references/engine-qlie.md)、[engine-kirikiri.md](references/engine-kirikiri.md)、[engine-entis.md](references/engine-entis.md)、[engine-artemis.md](references/engine-artemis.md)、[engine-bgi.md](references/engine-bgi.md)（含民间汉化提取）、[engine-leaf.md](references/engine-leaf.md)、[engine-unity.md](references/engine-unity.md)（Unity，整理自外部教程）、[engine-kaguya.md](references/engine-kaguya.md)（KaGuYa / LINK6 / SCR / BmpKey / layer-script / MAP 多分支与好感度系统）、[new-engine.md](references/new-engine.md)（未知引擎怎么下手）
- 通用参考：[assets.md](references/assets.md)、[generator-runtime.md](references/generator-runtime.md)、[ui.md](references/ui.md)、[verification.md](references/verification.md)、[acceptance.md](references/acceptance.md)（交付前验收表）、[packaging-desktop.md](references/packaging-desktop.md)、[packaging-web.md](references/packaging-web.md)、[renpy-pitfalls.md](references/renpy-pitfalls.md)
- 模板：[templates/引擎语义.md](templates/引擎语义.md)、[templates/移植进度总览.md](templates/移植进度总览.md)、[templates/progressive_download.txt](templates/progressive_download.txt)
- 脚本：[scripts/README.md](scripts/README.md)
