# galgame-renpy-port

[English](README.md) | 简体中文

一个 [Agent Skill](https://agentskills.io)：指导 AI 编程助手（Claude Code 等）把 Galgame / 视觉小说从原引擎转译成原生 Ren'Py 工程，并打包到电脑、手机和网页。

经验来自七种引擎、十五部作品的完整移植：YU-RIS（1 部，198 章，多音轨 H 语音）、QLiE（同一系列 6 部）、Entis GLS / Cotopha（1 部）、KiriKiri Z（3 部，含四语言的 KAGEX 与 KAGEnvironment Steam FullHD 版）、Leaf LFScript（1 部）、Artemis（1 部）、KaGuYa ADV（2 部：Pure×Holic / Mama×Holic，含 MAP 多分支路线与好感度系统）。

## 内容（`skills/galgame-renpy-port/`）

- `SKILL.md`：通用流程、红线、各阶段要读的参考。
- `references/`：各引擎的格式与语义、未知引擎的识别方法、素材转换、生成器 + 运行时设计、界面复刻、验证方法、打包与网页版（含 RenPyWeb 内存模型）、Ren'Py 踩坑清单。
- `templates/`：《引擎语义》《移植进度总览》模板，网页版 `progressive_download.txt` 模板。
- `scripts/`：解包 / 解码 / 离屏冒烟（带真实返回码）/ 网页版补丁、运行时驱动剧本的图像预测（`renpy_predict/`）、验收爬行器与发布闸门（`renpy_accept/`）、交付前自检（`selfcheck/`）等通用工具，见 [scripts/README.md](skills/galgame-renpy-port/scripts/README.md)。

## 安装

```bash
npx skills add chinatsu1124/galgame-renpy-port
```

（[skills](https://github.com/vercel-labs/skills) CLI，支持 Claude Code、Codex、Cursor 等。）也可以手动把 `skills/galgame-renpy-port/` 复制到 `~/.claude/skills/`。
之后在对话里提到移植视觉小说、QLiE / KiriKiri / Entis / KaGuYa、Ren'Py 移植问题时会自动加载。

## 装完之后怎么开始

**1. 开场。** 在一个空的工作目录里打开你的 AI 编程助手，粘贴下面这段（尖括号里换成你的情况）：

```text
用 galgame-renpy-port 这个 skill。我要把《<作品名>》移植成 Ren'Py 8.5 工程。
原版装在 <路径>，引擎是 <引擎名，不知道就写「不知道」>。
这份游戏是我自己的，并已获得权利人的移植 / 发布许可。
就在这个目录里干活。先做阶段 0：把需要我拍板的事问清楚（用哪一版的文本和素材、要哪些语言、
R18 怎么处理、字体、能不能运行原版 exe 截图对照）。随时更新进度文件。
说「做完了」之前，先对工程跑 scripts/selfcheck/selfcheck.py，再按 references/acceptance.md 走一遍，
没验证的如实列出来。
```

**2. 会经历的阶段**（详见 `SKILL.md`）：

| 阶段 | 做什么 |
|---|---|
| 0. 立项 | 许可、用哪一版、语言、R18、字体、能不能运行原版 |
| 1. 逆引擎 | 识别引擎、解包、还原文件名、反编译系统脚本、写《引擎语义》 |
| 2. 素材 | 界面、CG、立绘、文本、语音五类素材全部拿到并清点 |
| 3. 界面框架 | 标题、对话框、存读档、设置、鉴赏，用原版图片和坐标搭 |
| 4. 剧情 | 生成剧本，排 CG 和立绘，先对关键构图 |
| 5. 声音 | 语音、BGM、音效、系统语音 |
| 6. 功能 | 设置、自动模式、已读颜色、每个界面的退出路径、鉴赏规则 |
| 7. 验证 | 自检、lint、冒烟、爬行、存读档往返、和原版并排对照 |
| 8. 打包 | 电脑、网页、安卓 |

**3. 必须你自己做的事**

- 拥有作品并取得许可；决定用哪一版、哪些语言、R18 怎么处理。
- 回答助手的问题；字体、间距、重排界面这类审美取舍，从它给的两三张截图方案里挑。
- 和原版并排玩一遍。助手能跑检查，但判断不了画面和手感对不对；自检报告末尾列着要你玩着确认的事。
- 签名密钥等机密放在工程目录之外；什么时候、在哪里发布由你决定。

**4. 交出去之前跑自检**（Python 3.8+，只用标准库，Windows / Linux / macOS 都能跑，不联网，不改工程）：

```bash
python3 <skill 目录>/scripts/selfcheck/selfcheck.py <工程目录>
python3 <skill 目录>/scripts/selfcheck/selfcheck.py <工程目录> --sdk <Ren'Py SDK 目录> --lint --smoke
```

`<skill 目录>` 是 skill 装到的位置，例如 `~/.claude/skills/galgame-renpy-port`。它自动识别：Ren'Py 8.5 / 8.6 工程（全套静态检查；给了 `--sdk` 时可选跑 Ren'Py lint，以及在临时副本里真实启动、看能不能进标题的冒烟）、TyranoScript 网页工程（轻量检查：目录结构、`projectID`、存档方式、体积、外部网址与请求、可疑脚本入口、文件名大小写）、旧版 Ren'Py 工程（只提示先升级到 8.5）。报告写到 `./selfcheck-<工程目录名>/`：`selfcheck.md` 给人看，`selfcheck.json` 逐项记 通过 / 失败 / 没查，失败项带文件、行号和一句修法。退出码：0 全过，1 有失败，2 用法错误，3 旧版 Ren'Py。打算投稿到托管平台的，投稿前先跑一遍；自检通过不代替平台自己的审核。

## 使用前提

- 只用于你拥有、并已获得权利人移植 / 发布许可的作品。
- 本仓库不包含任何游戏的素材、剧本、解包密钥或可执行文件，也请不要在 issue / PR 里提交这些内容。
- 解包和反编译只针对你本地合法持有的数据；各地法律对逆向工程的规定不同，使用者自行负责。

## 许可

代码与文档：MIT（见 [LICENSE](LICENSE)）。部分解包脚本移植自第三方项目，见 [THIRD_PARTY.md](THIRD_PARTY.md)。
