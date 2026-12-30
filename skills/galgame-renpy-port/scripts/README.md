# 脚本

都是 Python 3 单文件工具，只依赖标准库和 Pillow（`tlg.py` 另需编译一个小的 C 扩展）。从具体移植工程里抽出，**换作品时先读一遍文件头注释**：有些常量（地址、版本矩阵）是按当时那部作品实测的。

| 目录 | 文件 | 用途 |
|---|---|---|
| `common/` | `make_icons.py`、`check_icons.py` | 各平台图标：生成（主视觉方形裁切 + logo 放安全区；`--fill-missing` 只补缺的）与发布前检查（齐全、不是 Ren'Py 默认图、web-icon 正方形且 ≥512，可查 APK） |
| | `gl_run.py`、`noop_editor.edit.py` | 离屏 GL 冒烟启动器（Windows）：窗口放屏幕外、不抢焦点、哑音频，`KEY=VAL` 作为环境变量传给游戏；需设置 `RENPY_SDK`。返回码 0 正常 / 124 超时 / 2 新 traceback / 1 `SMOKE-FAIL` / 3 进程非 0；`noop_editor.edit.py` 防止出错时在桌面弹记事本（自动设置） |
| | `gl_run_private.py` | 同 `gl_run.py`，但起在 `CreateDesktop` 建的私有桌面上，给「窗口大于屏幕」的工程用（Ren'Py 会缩小居中窗口、忽略离屏位置，普通离屏冒烟会闪窗）；运行期间校验默认桌面上没有子进程树的窗口，有则返回码 9 |
| | `match_glyph.py` | 字体识别 / 校验：候选字体逐字在参考图（按钮图、字库图集、识字体网站的预览图）里找位置后打分，可模拟加粗 / 柔化；同款 0.97–0.99、不同款约 0.92（`--dump` 出叠图）；另需 numpy、scipy |
| | `win_bg_probe.py` | 在后台运行原版 exe 截图：窗口挪到屏幕外、PostMessage 输入、PrintWindow 截图，`--vsize` 按虚拟分辨率换算点击坐标；后台鼠标 / 滚轮消息常被忽略而键盘消息有效，窗口被完全遮挡时 PrintWindow 不再刷新（见 verification 5c） |
| | `ui_state_probe.py` | JSON 状态脚本驱动原版 / Ren'Py 窗口：`move` / `click` / `rightclick` / `key` 加 `wait_ms`，每步自动截图；按 `--vsize` 换算坐标。默认后台 PostMessage；后台鼠标无效时先试键盘导航，仍不行就停下报告。`--real-mouse --onscreen` 仅限用户在场并明确同意时使用。用于 hover、选中、翻页、最后一帧等状态矩阵截图 |
| `kirikiri/` | `psb.py` | PSB / MDF 读取（KAGEX `.scn`、`.psb`、`.pimg`）→ Python 对象 |
| | `krtext.py` | krkr 文本混淆（`FE FE 00/01/02`）解码；`--tree src dst` 整个目录转 UTF-8 |
| | `convert_func.py` | KAGEnvironment 界面：`<界面>_<语言>.pimg` 图层 json + `_func/*.func` → 控件表 json（模板复制、单选组、条件绑定）；输入路径和界面清单在文件头常量里改 |
| | `kbad.py` | KBAD100（`.pbd`）读取：MessagePack 变体，UTF-16LE 字符串 |
| | `ui_pbd_slice.py` | 新式界面 `.pbd` + 图集 → 每个部件每个槽一张 WebP + 布局 json（裁切、90° 旋转、纯色染色、overlay） |
| | `stand_state.py` | 立绘状态机（原版 `standimage.tjs` 规则）：基图 / 服装 / 姿势 / 表情，逐段换表情、部件不在当前基图时换基图、默认表情；运行时和静态检查共用 |
| | `tlg.py` + `native/tlg5.c` | TLG5 → PIL 图像（`gcc -O2 -shared -fPIC -o native/libtlg5.so native/tlg5.c`） |
| `entis/` | `noa.py` | Entis ERISA-Archive（`.noa`）列表 / 解包（无加密条目） |
| | `cosasm.py` | cotopha_decompiler 导出的伪汇编 → 场景 IR |
| | `csx.py` | 不运行引擎读取 Cotopha `.csx` 里的图像引用（指令分派地址需按目标 exe 重新确认） |
| `qlie/` | `qlie_unpack_v1.py` / `v3.py` / `v31.py` | QLiE FilePackVer 1.0·2.0 / 3.0 / 3.1 解包 |
| | `inspect_abmp.py`、`dump_b_timeline.py` | ABMP（`.b`）结构解析、动画时间轴导出 |
| | `dpng.py`、`normalize_dpng.py` | DPNG 分块图片 → 标准 PNG（原地转换） |
| `renpy_predict/` | `port_predict.rpy`、`example_predict.rpy` | 给 `$ 运行时函数(...)` 驱动的剧本补图像预测（含回想的嵌套上下文、网页端下载完成即解码）；每作只写一个 resolver。实测剧情图 miss 降到 0–3、网页先糊后清 64/64 → 2/64。见目录里的 README |
| `renpy_accept/` | `zz_port_accept.rpy`、`port_accept_impl.py`、`install_accept.py`、`contact_sheet.py` | 通用验收爬行器：真实启动、真实输入把每个界面点一遍（桌面 / 触屏），找出「没有标题」「点了没反应」「触屏退不出」「抛异常」「回标题 BGM 不对」，API + 界面存读档往返；存档目录隔离、不碰用户档；截图拼总览图 |
| | `port_gate.py` | 交付 / 发布闸门：lint → 项目静态检查 → 爬行（桌面 + 触屏）→ 断言冒烟，通过时记内容哈希（`gate_ok.json`），发布脚本用 `--verify` 拒绝改过没重验的成品。见目录里的 README（含反向测试） |
| `selfcheck/` | `selfcheck.py`、`test_selfcheck.py` | 交付 / 投稿前自检，一条命令：Ren'Py 8.5 / 8.6 工程的通用静态检查（版本、.rpy 与 .rpyc 一致、存档目录、按钮内边距、默认进度条、ATL 闭包、网页视频 nearest、网页版不可用的 Python 模块、回调里直接读 default 变量、guisupport、开发文件进包、keymap、函数名覆盖、履历长度、菜单切换音效、触屏退出、call from、.rpa、素材缺失、按需下载规则、图标、需人工审查的代码、包卫生）+ 可选 `--sdk … --lint --smoke`（在临时副本上跑，不改工程）；TyranoScript 工程的轻量检查；旧版 Ren'Py 只提示升级。输出 `selfcheck.md` + `selfcheck.json`，退出码 0 全过 / 1 有失败 / 2 用法错误 / 3 旧版。只用标准库；`python3 test_selfcheck.py` 跑自带测试 |
| `upload_zip/` | `upload_zip.py`、`test_upload_zip.py` | 把完整工程 ZIP 分片上传到托管站；站点保留了旧版时比对路径、大小、CRC32，只传改动过的文件，否则传完整包。校验每一片、断点续传、不跟随跳转、不打印凭据，不产生临时文件。退出码 0 完成 / 1 失败 / 2 用法错误 / 3 凭据过期 / 4 首包要确认或修改。只用标准库；`python3 test_upload_zip.py` 跑自带测试 |
| `renpy_text/` | `text_split.rpy`、`README.md` | 逐字显示的 `line_overlap_split` 自动计算：量字体真实墨迹，把切线设在相邻两行之间；多语言字体、第一次交互时计算、切语言后写回。负行距或带描边的对白样式都要接；见目录里的 README |
| `renpy_android/` | `android_packs.py`、`android_dl.py`、`android_dl.rpy` | 超过 4 GB 的作品：小 APK + 首次启动在游戏里下载 RPA 素材包（确定性打包、断点续传、校验、多镜像），见目录里的 README |
| `renpy_web/` | `patch_web_cache.py` | 替换 Ren'Py 网页版的 service worker：初始包和按需下载的素材存进 Cache Storage，条件请求确认 |
| | `patch_web_index_ios.py` | 网页版 index.html 的 iOS 修正：主屏幕布局、不透明图标、短名、转屏比例；外壳提示按浏览器语言显示 |

解包工具只读取你本地已拥有的游戏数据；不包含、也不要提交任何作品的密钥或素材。
