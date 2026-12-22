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

## 发布后腾空间

- 先确认平台已经收到并能正常打开，再动本地文件。**先列出要删的目录和大小给用户确认**，不要自动清理。
- 不能删：源码、生成器和工具、文档、最新的包和校验和、各版本的 `.rpyc`（旧存档靠它沿用语句名）、存档、签名密钥，以及无法重新取得的原始数据。
- 可以提议删：能重新生成的转换中间物、旧版本的解压目录、测试日志和浏览器 profile。解包中间物先确认生成器不再读取它。

## 发布前检查

- 图标齐全且不是 Ren'Py 默认图（`scripts/common/check_icons.py`）。
- 版本号、标题、游戏名、存档目录名一致。
- 设置默认值、自动速度、已读颜色、退出确认在真实包上再跑一遍（不要只在工程里跑）。
