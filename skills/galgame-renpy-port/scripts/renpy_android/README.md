# 安卓：小 APK + 游戏内下载素材包

APK 不支持 ZIP64，单个 APK 上限 4 GB（`apksigner` 直接拒签）。素材超过这个量的作品，安卓版这样做：

- 图片 / 音频 / 视频打成若干个 RPA-3.0 素材包（`android_packs.py`），APK 只带引擎、脚本、JSON、字体、`gui/`；
- 首次启动时在游戏里下载素材包到 `$ANDROID_PUBLIC/game/`（`android_dl.py` + `android_dl.rpy`）。Ren'Py 安卓启动时若这个目录存在，会把它插到 searchpath 最前并挂载其中的 `.rpa`（SDK `renpy.py` 的 `predefined_searchpath`、`loader.scandirfiles_from_filesystem`），下载完成后 `renpy.utter_restart()` 让新一轮启动重新索引。
- 素材包可以和电脑版**逐字节相同**（无损），不用为安卓另做低画质规格。

## 文件

| 文件 | 作用 |
|---|---|
| `android_packs.py` | 打包端：按分组规则把 staging 里的素材装箱成 RPA，写清单 `android_packs.json`（随 APK）。包内容是确定的（路径排序、固定 key、pickle 协议 4、无时间戳），素材不变则包名（含 sha256 前缀）不变，APK 升级后玩家不用重下。组内再按子目录分桶装箱，改一个目录只影响那个目录的包。打完逐条回读校验。 |
| `android_dl.py` | 下载器（普通 Python 模块，不是 store 对象）：分段并发、断点续传、sha256 校验、多镜像自动切换、可用空间检查、移动网络提示。下载中的文件放 `.dl/`（以 `.` 开头，loader 会跳过）。 |
| `android_dl.rpy` | 下载界面：首次运行拦在标题之前；可选包（例如 OP / ED 的各语言版本）可勾选。 |

## 接入一部作品

1. 项目根放 `android_packs.json`（分组、`keep`、镜像 URL，格式见 `android_packs.py` 文档串）。
2. 把 `android_dl.py`、`android_dl.rpy` 复制进 `game/`；`gui/android_dl_bg.jpg` 可放一张下载页背景。
3. 脚本接入（素材没就绪时，任何原版界面 / 素材都不能碰）：
   - `label splashscreen`、`label main_menu` 的第一句：`if not adl_ready:` → `jump adl_download`；
   - `screen main_menu`：模板在未就绪时自动关掉它的预测（SDK 在 splash 前会预测标题界面），并把 SDK 的 `_main_menu_screen` 改道到下载页，原版标题一般不用改。
     要包成 `if adl_ready: use <原版标题>` 时注意：标题里用了 `SetScreenVariable` / `ScreenVariableValue` / `ToggleScreenVariable` 的不能这样包——`use` 进来的画面有自己的作用域，这些动作改的是外层的变量，按钮会失灵；
   - 检查 init 期是否读 images / audio / movie，读的话那些文件要留在 APK（`keep`），或改成读不到先跳过（下完 `utter_restart` 会重跑 init）。
     真实例子：共用设置页在 `init` 里 `renpy.image_size("…/knob_off.png")` 算拉杆偏移，去掉素材后启动就是 FileNotFoundError，改成 `if renpy.loadable(...)` 包住；
     另一个例子：`config.window_icon` 指向 `game/` 根目录下的图（不在 `gui/`），被打进素材包后启动即报错 → 放进 `keep`；
   - 下载页样式继承 `default`：没调用 `gui.init()`、也没设默认字体的工程，`default` 字体没有中日文字形，下载页全是 □ → 在本作 rpy 里补 `style adl_text: font <本作字体>`；画面比 1920 宽小很多的（如 800×600）同时按比例缩小字号；
   - 类上的猴子补丁要经得起 `renpy.utter_restart()`（原方法存在类属性上，每次 init 重新绑定）。
4. `android.json` 的 `permissions` 加 `INTERNET`、`ACCESS_NETWORK_STATE`。
   - 工程里有、但发行包本来就不带的素材（`options.rpy` 的 `build.classify(..., None)`，例如只留 WebM 时排除的 `.ogv`）要写进 `android_packs.json` 的 `exclude`：`android_packs.py` 不读 classify，不写就会被打进素材包。`gui/**` 建议放 `keep`。
5. 打包：硬链出一份安卓专用 staging → `android_packs.py --game <staging>/game --config android_packs.json --out <dir> --remove` → 用这份 staging 打小 APK。先把素材包上传到镜像、验收能下，再发 APK。

## 坑

- 桌面验证时同一个工程副本里不要一边 `--remove` 打包、一边启动 Ren'Py：启动会编译出新的 `.rpyc`，「包内文件数 = 源目录移出的文件数」就对不上了。按顺序跑：打包 → 模拟下载页 → 放入素材包跑剧情。
- 验证用的工程副本要改 `config.save_directory`（例如加后缀），否则冒烟改的设置 / 存档会写进真实工程的存档目录；启动时设 `SDL_AUDIODRIVER=dummy`，别让测试在机器上出声。

- 下载器实例（含线程锁）不能放进 store：安卓切到后台会自动存档，锁不能 pickle。放在模块全局里，界面只轮询状态。
- 安卓返回键默认绑 `rollback`，下载页要屏蔽（`key "rollback" action NullAction()`），否则会跳出下载页。
- 换可选包时先停稳旧线程再开新的，避免两个线程写同一个文件。
- 素材包名里的 sha256 取决于 RPA 索引（pickle）的字节，不同 Python 版本打出来不一样；同一环境确定。素材包只用发布环境打的那份，别拿本机打的去对包名。
- 工程字体裁过子集的：下载页文字走 `default` 样式字体，`android_dl.rpy` 和 `android_dl.py`（状态 / 报错文字）的字符都要并进子集字符集，否则下载页出现 □。桌面 `ADL_SIMULATE` 只能看到一部分状态文字，靠截图查不全，逐字对照 cmap。
- 对象存储的 S3 兼容接口偶尔对大文件返回 `501 NotImplemented`（分段复制），上传脚本要整体重试，并在发 APK 前从每个镜像实际下载校验。
