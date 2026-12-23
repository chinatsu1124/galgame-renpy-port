# 遇到新引擎怎么下手

## 1. 识别引擎

| 特征 | 引擎 | 起点 |
|---|---|---|
| `GameData/*.pack`，尾部 `FilePackVer` | QLiE | [engine-qlie.md](engine-qlie.md) |
| `*.xp3`、`*.tjs`、`*.ks`、`*.scn`、`*.tlg` | KiriKiri 2 / Z（KAG / KAGEX） | [engine-kirikiri.md](engine-kirikiri.md) |
| `*.noa`、`*.csx`、`*.eri` | Entis GLS（Cotopha） | [engine-entis.md](engine-entis.md) |
| `*.arc`（魔数 `LINK6`）+ `params.dat` + `message.dat` | KaGuYa ADV | [engine-kaguya.md](engine-kaguya.md) |
| `*.arc` + `Rio.arc` / `*.ws2` | AdvHD / Willplus | GARbro 支持封包 |
| `*.pfs`、`*.ast`、`*.ipt` | Artemis | 剧本是 Lua 系明文 |
| `Scene.pck`、`Gameexe.dat`、`*.ss` | SiglusEngine | 剧本是字节码，见 [engine-siglus.md](engine-siglus.md) |
| `nscript.dat`、`arc.nsa` | NScripter / ONScripter | 剧本明文 + 简单异或 |
| `*.ypf`、`*.ybn`（YSTB），`.png` 实际是 YCG | YU-RIS | [engine-yuris.md](engine-yuris.md) |
| `UnityPlayer.dll` + `<游戏>_Data/`（`*.assets`、`*.resS`、`Managed/` 或 `GameAssembly.dll`） | Unity（剧情框架另认：Naninovel、Fungus、宴、自研） | [engine-unity.md](engine-unity.md)（整理自外部教程，没有亲自移植过） |
| `data.xp3` 但 exe 是 Unity / Electron | 先确认真正的运行时 | |

YU-RIS / QLiE / KiriKiri / Entis 是实际移植过的；其余几行只是识别线索，没有亲自移植过，细节以对应工具和社区资料为准。

不确定时：看 exe 里的字符串（引擎名、版本号、版权行）、封包文件头的魔数、GARbro 能否识别。

识别值得写成一个**只读小脚本**，每部新作先跑：只看游戏根目录和常见的一级数据目录（`data` / `GameData` / `pac` 一类），读每个候选文件开头几十字节和封包末尾几 KB 的签名，输出「候选引擎 + 命中的证据 + 读取失败数」。几条规矩：
- 扩展名、厂牌、单张图片只算线索；用多个结构特征组合判断（文件头魔数 + 索引边界能自洽 + 剧本签名）。
- 多个候选时全部列出，不按表顺序强选；同目录里的补丁、附带工具、另一部作品要分开。
- 不解包、不运行游戏里的任何程序、不打印文本内容。

## 2. 解包优先级

1. 现成的通用工具：GARbro（支持最广）、arc_unpacker。
2. 引擎专用工具：KiriKiri 静态推密钥 / dump 工具等。
3. 自己写：反编译 exe（Ghidra 等）找到封包读取函数，按它实现；先拿一两个已知明文文件做字节级对照。

不要一开始就运行原版去 dump；先穷尽静态方法，确需运行时先确认许可，并在后台运行。

汉化来源要在铺开之前先验（见 [assets.md](assets.md)「先验汉化，再大规模解包」）。

**同一引擎做第二部时，把流程收成一个分阶段的入口**：例如 识别 → 文本（解码 + 汉化校验）→ 索引（素材元数据、引用清单）→ 全量转换 → 校验成品。便宜的阶段先跑，文本没过就不进全量转换。工作目录加锁防止两个任务同时写；缓存按「输入文件哈希 + 工具版本 + 参数」做键，任何一项变了就重算受影响的阶段。每次运行写一行摘要和一份报告（阶段、耗时、计数、异常），并追加到运行历史里：同一输入的计数和上次不一样就要查，退出码 0 不等于做完。新作品结构对不上已验证的配置时直接停下，不放宽校验去迁就。

## 3. 找到「真正的剧本」

- 有的引擎剧本是明文（QLiE `.s`），有的是编译产物（KAGEX `.scn` = PSB，Cotopha `.csx` 字节码，Siglus `.ss`）。
- 汉化版的文本可能不在原封包里：另一个封包、exe 资源、EVB 虚拟文件系统、独立的 `cndata.dat` 等。
- 多语言官方版常把所有语言放在同一份剧本结构里（KAGEX `texts[语言]`），这是最好的情况：天然对齐。

## 4. 找到「系统脚本」并反编译

剧本只告诉你「做什么」，系统脚本告诉你「怎么做」：动作曲线、透视、过渡同步与否、文字速度公式、存档内容、界面布局。

- KiriKiri：`system/*.tjs`（可能是 TJS2 字节码，需要反编译器）。
- Entis：Cotopha 的系统类（AdvScreen、MessageFrame……）。
- QLiE：引擎逻辑在 exe 里，靠反编译 exe + ABMP 结构。

读完写成《引擎语义.md》（[../templates/引擎语义.md](../templates/引擎语义.md)），之后的一切实现以它为准。

## 5. 先做一个垂直切片

挑一个包含背景、立绘、表情切换、CG、选项、BGM、语音的场景，从生成到运行打通，和原版截图对照。切片通过后再铺开全部剧本。
