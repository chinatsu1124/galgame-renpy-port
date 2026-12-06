# galgame-renpy-port

[English](README.md) | 简体中文

一个 [Agent Skill](https://agentskills.io)：指导 AI 编程助手（Claude Code 等）把 Galgame / 视觉小说从原引擎转译成原生 Ren'Py 工程，并打包到电脑、手机和网页。

经验来自六种引擎、十三部作品的完整移植：YU-RIS（1 部，198 章，多音轨 H 语音）、QLiE（同一系列 6 部）、Entis GLS / Cotopha（1 部）、KiriKiri Z（3 部，含四语言的 KAGEX 与 KAGEnvironment Steam FullHD 版）、Leaf LFScript（1 部）、Artemis（1 部）。

## 内容（`skills/galgame-renpy-port/`）

- `SKILL.md`：通用流程、红线、各阶段要读的参考。
- `references/`：各引擎的格式与语义、未知引擎的识别方法、素材转换、生成器 + 运行时设计、界面复刻、验证方法、打包与网页版（含 RenPyWeb 内存模型）、Ren'Py 踩坑清单。
- `templates/`：《引擎语义》《移植进度总览》模板，网页版 `progressive_download.txt` 模板。
- `scripts/`：解包 / 解码 / 离屏冒烟（带真实返回码）/ 网页版补丁、运行时驱动剧本的图像预测（`renpy_predict/`）、验收爬行器与发布闸门（`renpy_accept/`）等通用工具，见 [scripts/README.md](skills/galgame-renpy-port/scripts/README.md)。

## 安装

```bash
npx skills add chinatsu1124/galgame-renpy-port
```

（[skills](https://github.com/vercel-labs/skills) CLI，支持 Claude Code、Codex、Cursor 等。）也可以手动把 `skills/galgame-renpy-port/` 复制到 `~/.claude/skills/`。
之后在对话里提到移植视觉小说、QLiE / KiriKiri / Entis、Ren'Py 移植问题时会自动加载。

## 使用前提

- 只用于你拥有、并已获得权利人移植 / 发布许可的作品。
- 本仓库不包含任何游戏的素材、剧本、解包密钥或可执行文件，也请不要在 issue / PR 里提交这些内容。
- 解包和反编译只针对你本地合法持有的数据；各地法律对逆向工程的规定不同，使用者自行负责。

## 许可

代码与文档：MIT（见 [LICENSE](LICENSE)）。部分解包脚本移植自第三方项目，见 [THIRD_PARTY.md](THIRD_PARTY.md)。
