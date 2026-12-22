# 桌面干净包 / 源码包 / 压缩包

只写 Ren'Py 通用部分；网页/安卓见 `packaging-web.md`。

## 三种产物要分清

| 产物 | 用途 | 内容 |
|---|---|---|
| 游戏目录 | 直接运行/分发 | exe、renpy、game、媒体、无旧存档 |
| 游戏压缩包 | 传输/归档 | 整个游戏目录；无 saves/log/旧 persistent |
| 源码包 | 继续开发/审查 | `.rpy`、tools、refs、docs、构建数据；无媒体/`.rpyc`/saves |

不要把「源码包」和「可直接运行的游戏包」混成一个：源码包小、便于审阅，但缺媒体不能直接跑。

## 真实存档目录

- Ren'Py 的 persistent 和存档由 `config.save_directory` 决定（Windows 通常是 `%APPDATA%\RenPy\<name>`）。
- 工程里的 `game/saves` 可能只是开发/打包残留，**不一定是运行时实际目录**。清零和验收要对真实路径操作。
- 发布前备份真实存档；测试用临时 `config.savedir` 或临时 persistent，测完恢复。

## 设置初始化 / 清存档 / 关解锁

如果发布要求“设置默认、存档清零、鉴赏关闭”：

1. 在 `init` 里用一次性 marker 做重置（例如 `clean_package_v1`）：
   - `_factory_defaults()` 恢复设置；
   - 清 `seen_cg / seen_bgm / seen_movie / viewed_* / route_clear / _seen_ever`；
   - 关 `unlock_all_content / unlock_base_content / unlock_cg / unlock_scene`；
   - 设置 marker 后 `renpy.save_persistent()`。
2. 移除或条件化旧的“首次启动自动全解锁”迁移，否则会抵消清零。
3. 删除游戏目录里的 `game/saves` 和 `log.txt`；真实路径的旧 persistent/存档也要单独清。
4. 启动验证：鉴赏室全部 `No image`；设置页为默认值；没有任何旧存档。

## 构建目录包

```bash
<SDK>/lib/py3-windows-x86_64/python.exe <SDK>/renpy.py <SDK>/launcher distribute \
  <project> --destination <out> --package win --format directory --no-update
```

- 构建前停掉所有正在运行的游戏/Ren'Py 进程；Windows 会锁 `.ogg` / `.ttc` / `.dll`，导致旧目录删不干净。
- 游戏包按 Ren'Py 默认保留 `.rpy` / `.rpyc`；不要为了体积删掉 `.rpy`，否则更新脚本后旧存档可能无法定位语句。源码包才是「只要 `.rpy`、不要媒体」。
- `distribute` 默认不包含 `saves`；构建后再检查目录里没有 `game/saves`、`log.txt`。
- 替换旧包：先 `taskkill /PID <pid> /T /F`，只结束自己启动的游戏 / Ren'Py 进程；用户自己开着的实例不要杀。确认没有自己启动的目标进程后，再删旧目录、移动新目录。

## 压缩包

- 大文件（>4GB）必须用 ZIP64；Python `zipfile.ZipFile(..., allowZip64=True)` 或 7-Zip。
- 游戏素材（PNG/OGG/WebM）本身已压缩，`ZIP_STORED` 归档最快；需要省空间时再对文本/脚本 deflate。
- 顶层保留一个目录名，避免用户解压后文件散落。
- 打包后逐项验证：
  - 入口 exe 存在；
  - 无 `game/saves`、无 `log.txt`、无旧 persistent；
  - 重置代码所在的 `.rpy` 包含本次重置；
  - 文件数、字节数、zip 可读。
- 源码包单独打：只收 `.rpy` / `.py` / `.json` / `.md` / refs / 构建数据，排除媒体、`.rpyc`、saves、日志、ffmpeg 二进制。

## 发布前检查

- 图标齐全且不是 Ren'Py 默认图（`scripts/common/check_icons.py`）。
- 版本号、标题、游戏名、存档目录名一致。
- 设置默认值、自动速度、已读颜色、退出确认在真实包上再跑一遍（不要只在工程里跑）。

## 发布后的项目清理（上传确认后必做）

包体上传并确认平台已收到/构建通过（或已上线）之后再动手；上传尚未确认或预览还在构建时保留本地最新包。

**保留（日后修 bug / 复现 / 再上传所需）**

- `game/` 全部源码、生成器产物、运行时脚本、素材、字体、数据；
- `tools/` 里的解包/生成器/校验/打包脚本与 SDK（SDK 体积不大且日后重编/重打包要用；如确实要清理先确认可重新获取且记录版本）；
- `docs/` 的引擎语义、素材映射/元数据 JSON、最新测试报告与关键验收证据（最新 `full_test_final`、lint、web/平台截图等）；
- 最新可复现的投稿工程包 `<工程>-<ver>-project.zip`（或用户/平台要求保留的包）、`source.zip` 与 `dist/SHA256SUMS.txt`；
- 项目根的必要入口文件（`README.md`、`AGENTS.md`、`progressive_download.txt`、图标/启动图等）。

**可清理（腾空间）**

- `dist/` 里的旧版本目录与旧 zip（例如 0.1.0/0.1.1/0.1.2 的 win 目录、win.zip、project.zip、source.zip）；只保留最新版工程包/源码包与校验和，历史版本若需回滚改为只记录哈希/平台记录。解包好的 `dist/<ver>-win/` 与 `-win.zip` 可重新生成，无特殊需要可删，只留一份最稳妥的投稿工程包即可。
- `extract/` 中可重建的原始解包/转换中间物（`extract/raw`、`extract/png*`、`extract/audio*` 等，常有数 GB～数十 GB）；前提是 `game/` 已包含全部运行所需素材、生成器/工具不再依赖它们；保留必要的映射元数据文件（通常在 `docs/assets/*.json`、`docs/text/*.json`）并在 README 说明原始素材来源。若裸解包体积不大或后续还要重新抽素材，则保留原件，只删重复转换产物。
- 临时工作区 `work/` 下的脚本、日志、浏览器 profile、本地服务器日志、裁剪配图、测试存档、截图草稿；如保留历史报告引用的少量配图，移到 `docs/reference/` 后即可清空 `work/`。
- `game/saves/`、`game/cache/`、根目录 `log.txt` / `traceback.txt` / `errors.txt`、旧测试生成的 `.rpyc`（除非需要作为旧存档语句名基准归档，见 renpy-pitfalls「old-game」）、事件日志和无用临时文件。
- 项目外的残留：系统临时目录里的本次输出、后台测试进程/HTTP 服务/无头 Chrome、已上传凭据/header 文件（必须先删）。这些不属于“项目可删范围”，而是收尾义务。

**清理前确认**

1. 最新上传已确认（任务 `preview_ready`/`live` 或平台返回成功），不是还在上传/排队。
2. `dist/SHA256SUMS.txt` 与要保留的包匹配；不要删除唯一的源码/生成器/报告。
3. 删除目录前确认没有进程占用（Windows 常见 `WinError 32`：先停自己启动的服务/无头浏览器）。
4. 清理后记录释放空间、保留清单、最终目录大小；把清理结果写进报告或 README，例如「旧版本包已删，保留 0.1.3 工程包源码包，释放 41 GiB」。
5. 清理动作只动自己创建/明确可重建的文件；用户未同意不要碰用户其他目录或未确认的原始素材。
