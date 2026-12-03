# 打包与网页版

只写 Ren'Py 通用部分。服务器、CDN、站点同步等按各自项目的发布流程。

## 版本与命名

- 每次发版：`config.version` → 更新日志 → 进度总览；安卓 `numeric_version` 同步递增。
- 文件名建议 `游戏名-v版本-平台.扩展名` + `SHA256SUMS.txt`。
- 手机桌面只显示 5～6 个字：安卓 `android.json` 的 `name` 和 iOS「添加到主屏幕」名用短名；电脑窗口标题 / 网页 `<title>` 用完整 `config.name`。

## 构建环境

- WSL 下不要在 `/mnt/c` 上直接打包（9P 慢数倍）：先把工程和 SDK 增量同步到 ext4 暂存目录。
- 图片规格：默认所有平台都用原画质（PNG → 无损 WebP，原版 JPG 原样）。安卓走「小 APK + 游戏内下载素材包」后没有 APK 体积上限，网页版按需下载、玩过的进浏览器缓存，以前「安卓 / 网页用有损 WebP（q≈92）省体积」的理由都不成立了；只有确实要省流量时才给网页另做有损规格。转换可以在暂存副本里做：`*.png` 转成同名 WebP、`*.ogv` 转成同名 WebM，Ren'Py 按内容识别格式，脚本路径不用改。
- **换暂存目录会让网页 / 安卓旧存档读不回**：暂存目录里留着上次编译的 `.rpyc`（同步时排除、不删），Ren'Py 靠它沿用匿名语句名。把某个平台改成从另一个暂存目录打包，等于换了一套语句名。要换规格就在原目录里换内容，不要换目录。
- 工程里本来就是有损图的（早期为控体积转的），可以按原图生成同名无损「覆盖层」，打包时叠进暂存。由有损图再加工出来的派生图（例如预烘焙的模糊 / 渐变滤镜图）也能补：用无损基图按同一滤镜重新烘焙；滤镜参数若只剩在文件名里，先用有损基图按原参数重烘一遍和现有派生图逐像素比，对上了再用。
- **磁盘预算**：一次全平台打包的峰值约为游戏体积的 9–10 倍——两份暂存（桌面 / 网页 + 安卓）、Spark / Windows / Linux / macOS 四个包、网页构建目录 + 网页 zip、安卓素材包，加上仓库镜像本身。每次 distribute 期间 launcher 还会在 `<SDK>/tmp/<工程名>/` 先建一份 RPA 归档（`images.rpa` 等，打完自动删），是短时峰值。6–7 GB 的作品要 60–75 GB 空闲；不够时不打用不到的网页 zip（发布只用构建目录），开打前先查剩余空间。
  - 还有两份容易漏算：launcher 的 `web_build` 会在构建目录旁边自己再写一个 `<目录名>.zip`（和是否另打网页 zip 无关）；`<SDK>/tmp/<工程名>/*.rpa` 在同一次打包的各平台之间一直留着（每次覆盖重建）。网页构建不用 RPA：构建前删掉 tmp 里的 RPA、构建后删掉那个 zip，峰值能再省两份游戏体积。
- **单个 RPA 太大会把打包机内存撑爆**：launcher 写 zip（Windows / macOS 包）时把每个文件整个读进内存再压缩（`package_formats.rpy` 的 `write_with_info`），一个 3.4 GB 的 `images.rpa` 要约 7 GB 内存，在 7 GB 的机器上被 OOM 杀掉（退出码 137，没有 Python 报错）。大作品在 `options.rpy` 里按目录把 `build.archive` 分卷，每卷控制在 1 GB 左右；`build.classify` 先匹配的规则生效，具体目录写在 `game/images/**` 之前，pattern 支持 `*`、`**`、`[abc]`。
- iOS 没有官方打包时可以发「源码 zip」给 iOS 上的 Ren'Py 阅读器（如 Spark）：它不走 `build.classify`，开发脚本等排除项要单独列一份并和 `options.rpy` 保持一致。

## 安卓

- **APK 不支持 ZIP64，上限 4 GB**（`apksigner` 拒签 `ZIP64 APK not supported`）。超过的作品不要为安卓降画质，改成「小 APK + 游戏内下载素材包」：素材打成 RPA 包，首次启动在游戏里下载到 `$ANDROID_PUBLIC/game/`，Ren'Py 安卓会自动挂载。模板和接入步骤见 [../scripts/renpy_android/README.md](../scripts/renpy_android/README.md)。
  - **接入后先在桌面验两件事**：① 复制一份去掉 images / audio / movie 的工程，用 `ADL_SIMULATE` 启动，确认直接进下载页、不报错（init 期读了素材的话这里会崩）；② 真实打出素材包放进这份工程的 `game/`，从素材包跑一段剧情，并核对包内文件数等于源目录文件数。
  - 素材在 4 GB 以内也可以走这条路：完整 APK 3 GB 以上下载和安装都容易失败，小 APK 以后更新也只换几十 MB。
- **签名密钥一旦发布就永远不换**：换了用户只能卸载重装（存档也没了）。新作品第一次打包时生成，立即离线备份；打包脚本找不到密钥时应报错停止，而不是自动生成新的。
- 密钥和 SDK 路径必须纯 ASCII（中文 / 空格会让 Gradle 签名出错）。
- 工程里的 `android.json` 保持 `update_keystores=false`，在暂存副本里改成 `true`（否则 Gradle「Cannot convert 'null' to File」）。
- versionCode = max(时间戳, numeric_version)，保证递增。
- **自适应图标**：只显示中间约 2/3 的圆 / 圆角区域。前景图把完整图标缩到 432 画布中间 288 的区域，背景纯色，带 logo 的图标也不会被裁。只有横幅 logo 的作品不要直接缩进去（桌面上太小）：背景层用主视觉以女主为中心的方形裁切，前景层放透明 logo 到安全区底部（`scripts/common/make_icons.py`）。

## 发布前：各平台图标不能是 Ren'Py 默认图

工程根目录缺哪个文件，对应平台就**静默**用 Ren'Py 自带的默认图，打包不报错（真实事故：一部作品的安卓版桌面图标是 Ren'Py 默认图，发布后才被用户发现）。

| 平台 | 文件（放在工程根目录，不是 game/） |
|---|---|
| Windows | `icon.ico` |
| macOS | `icon.icns`（Pillow 能直接写） |
| 网页 | `web-icon.png`、`web-presplash.jpg` |
| 安卓 | `android-icon_foreground.png`、`android-icon_background.png`（432²），`android-presplash.jpg` |

- `scripts/common/check_icons.py <工程> [--sdk <SDK>] [--apk <apk>]`：检查齐全、且和 SDK 里的默认图（`rapt/templates/`、`web/web-presplash.jpg`）不同（按 md5 和感知哈希；纯色背景层只比文件）。**打包脚本在打包前调用，失败就停**；安卓打完再带 `--apk` 查一遍 APK 里的启动图标。
- `scripts/common/make_icons.py <工程> --fill-missing`：用已有的 `web-icon.png` / `web-presplash` 补齐缺的文件，不动已有的。
- 补图前先看一眼现有图标：自动生成器不要对已经发布过、图标正常的工程整体重跑（会覆盖原图标）。


## 网页版（RenPyWeb）

### 内存模型（读 SDK `renpy/webloader.py`、`launcher/game/web.rpy`）

| 内容 | 位置 | 何时释放 |
|---|---|---|
| `game.zip`（脚本 + 未列入按需下载的文件） | 启动时整个读进 wasm 内存 | 不释放 |
| 图片（按需下载） | 下载到内存文件系统 → 上传显卡 | 10 秒后删；解码缓存受 `config.image_cache_size_mb`（默认 400）限制 |
| voice 类音频 | 同上 | 播放后约 120 秒删 |
| **music 类音频** | 同上 | **永不删**（`config.web_unload_music` 默认 None） |
| 视频 | 浏览器 `<video>` 直接流式播放 | 不占 wasm 内存 |
| Service Worker 缓存 | 硬盘（Cache Storage） | 浏览器配额，不导致 OOM |

结论：游戏总体积大不等于爆内存；真正的风险是 **game.zip 太大**、**被当成 music 的文件持续累积**、**单个场景的超大纹理**（手机 Safari 单页内存约 1～1.5GB）。

### `progressive_download.txt`（放在工程根目录）

- 没有这个文件时 SDK 生成默认规则：`- image game/gui/**`、`+ image game/**`、`+ music game/audio/**`、`+ voice game/voice/**`，**第一条匹配生效**。
  - 语音放在 `game/audio/voice/` → 被当成 music，永不释放，边玩边攒（几百 MB 语音就是几百 MB 内存）。**把 `+ voice game/audio/voice/**` 写在 `+ music game/audio/**` 前面不能解决**：打包器（`launcher/game/web.rpy` 的 `ProgressiveFilter.filter`）对每个音频文件先只拿 music 类规则去匹配，第一条匹配的 music 规则是 `+` 就归 music，voice 规则根本轮不到。正确写法是在 `+ music …` 前面加一条 `- music <语音目录>/**`。用真实打包器在小工程上验证过；十二部作品曾全部写错，每部有几千到几万个语音文件被归成 music。`voice` 语句预测到的语音本来就按 voice 排队，受影响最重的是用 Python 函数播语音的工程。
  - 音频放在 `game/audio` 和 `game/voice` 之外 → 全部打进 game.zip（曾出现 256MB / 733MB 的 game.zip，iOS 和部分国产浏览器下载失败）。
- 模板见 [../templates/progressive_download.txt](../templates/progressive_download.txt)：语音目录先 `- music` 排除再 `+ voice`；标题画面首屏要用的图和 BGM 可以留在 game.zip（`-`）避免闪占位图。
- 每次构建后看一眼 `game.zip` 大小（几十 MB 为宜）。
- 每次构建后核对归类：`game.zip` 里的 `game/renpyweb_remote_files.txt` 每两行是「路径 + 类型」，语音目录下不应有 `music`。把这条做成静态检查（复刻 `filters_match` + `distribute.match` 逐个文件算），比靠人记规则顺序可靠。

### 其他

- 启动图 `web-presplash.jpg` 放在**工程根目录**（不是 `game/`）。
- Ren'Py 自带的 service worker 默认什么都不缓存：用 `scripts/renpy_web/patch_web_cache.py` 换成「全部同源 GET 存 Cache Storage、带条件请求确认」的版本，第二次打开基本不用重下。
- iOS「添加到主屏幕」后页面被下推、底部对话框被切：`scripts/renpy_web/patch_web_index_ios.py`（viewport-fit、固定定位、不透明 180px 图标、短名）。
- iOS 主屏幕模式多次转屏后画面比例不对：Emscripten / SDL 只在 `resize` 事件里读一次 `innerWidth/innerHeight`，iOS 转屏时这个事件可能早于布局更新、之后不再补发 → 画布像素停在旧方向，被 CSS 拉伸。同一个脚本会在比例对不上时补发 `resize`，转屏期间盖一层黑幕。不要用 `visibility:hidden` 藏画布：iOS 不合成隐藏的 WebGL 画布，Ren'Py 静止画面又不重画，揭开后会一直黑。
- 网页外壳（右上角菜单、加载进度、存档导入导出、报错）默认只有英文：同一个脚本按浏览器语言替换成简中 / 繁中 / 日文。注意「Unpacking...」「Loading script...」是游戏 Python 打印出来的，也走同一个提示框。
- 网页版图片按需下载时，未下完的图先显示低分辨率占位图（`_placeholders/`，按原尺寸拉伸，看起来是马赛克），下完自动换成原图；首屏要用的图放进 game.zip 可避免。
- **每张图都先糊后清**不是网速问题，是没有图像预测：只有原生 `show` / `scene` 语句会被提前预测（= 提前下载）。画面由 `$ 运行时函数()` 驱动的工程要自己补预测（renpy-pitfalls「渲染与图像预测」）。实测（合成工程 64 张图、限速网络、真实浏览器）：不预测 64/64 张先糊后清，补上预测后 2/64（只剩开局同时下载的前两张），和原生语句的表现一样。
- iOS Safari 直接打开的页面，缓存**和存档**在连续 7 天不打开后可能被清；加到主屏幕不受影响——在网页版里提示玩家。
- 网页视频不能用 `nearest False`（全黑），见 renpy-pitfalls。
- Safari 网页版可能没有声音，建议玩家用 Chrome / Edge / Firefox。
- 服务端若对 HTTP/3 有问题（iOS 上长下载中途全部断开），先退回 HTTP/2 排查。

### 性能自测

- 本地起静态服务器，用 puppeteer 驱动 Chrome：等 `#presplash` 消失算加载完成；连续点击推进，记录「点击 → 下一帧」延迟和帧间隔；开 CPU 降速 4 倍 + 手机横屏尺寸近似低端手机。注意游戏画面在非 16:9 视口里会有黑边，点击坐标要按实际画布换算。
- 测不到真机显存：高倍立绘 / 2 倍 CG 多的作品，上线后要拿真手机走一遍特写场景。
