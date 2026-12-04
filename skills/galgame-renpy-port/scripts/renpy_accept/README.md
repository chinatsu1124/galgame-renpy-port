# 验收爬行器与发布闸门

为什么有它：返工的主因是「交付前没人把成品从头点一遍」——交付时没有标题页、按钮有音效没反应、点 CG 就崩、手机上进了界面退不出来、离开鉴赏后 BGM 不对。爬行器把 [references/acceptance.md](../../references/acceptance.md) 里能自动化的部分（A、B 的大半、C 的开头）变成一次机器检查；闸门把它和 lint、项目自己的静态检查、各作的断言冒烟串起来，并记下「通过时的内容哈希」，发布脚本据此拒绝没验过的成品。

它**不代替**验收表：没有 action 的按钮、剧情中后段才出现的界面、原版功能是否齐全，仍要人工或各作自己的冒烟去查（见「已知限制」）。

| 文件 | 用途 |
|---|---|
| `zz_port_accept.rpy` | 桩，开发时才装进工程的 `game/`；只在 `PORT_ACCEPT=1` 时生效 |
| `port_accept_impl.py` | 爬行器实现（普通 Python 模块，不进工程、不进存档） |
| `install_accept.py` | 安装 / 卸载 / 检查「桩被 build.classify 排除出发行包」 |
| `contact_sheet.py` | 把截图拼成总览图（需要 Pillow） |
| `port_gate.py` | 统一闸门：lint → 项目静态检查 → 爬行（桌面 + 触屏）→ 断言冒烟 → `gate_ok.json` |
| `../common/gl_run.py`、`../common/noop_editor.edit.py` | 离屏 GL 启动器（返回码见文件头）、不弹窗的空编辑器 |

运行环境：Windows 上的 Ren'Py SDK（8.5 实测）+ Windows Python（爬行和 lint 都在 Windows 侧）；`--verify` / `--hash` 任何 Python 3 都能跑。

## 1. 用法

```bat
set RENPY_SDK=C:\path\to\renpy-sdk
python port_gate.py <工程目录>                   :: 全套：lint → checks → 爬行（桌面 + touch）→ smokes
python port_gate.py <工程目录> --skip lint       :: 跳过某步（记进结果，发布时提示）；可跳：lint checks accept accept-desktop accept-touch smokes
```
全部通过 → 写 `gate_ok.json`。发布脚本里用 `python3 port_gate.py --verify <工程目录>`（0 通过 / 1 拒绝 / 3 本机没有闸门记录目录）决定是否继续；**只要改过任何 `.rpy`（或 `port_accept.json`）就要重跑**。

单独跑爬行器（调试用）：
```bat
python install_accept.py <工程目录>             :: 检查 build.classify 已排除，再拷桩进 game/
python ..\common\gl_run.py <工程目录> PORT_ACCEPT=1 PORT_ACCEPT_OUT=<输出目录> PROBE_TIMEOUT=900
python ..\common\gl_run.py <工程目录> PORT_ACCEPT=1 PORT_ACCEPT_OUT=<输出目录2> PROBE_TIMEOUT=900 RENPY_VARIANT=touch,small,mobile,android
python contact_sheet.py <输出目录>
python install_accept.py --uninstall <工程目录>   :: 删 .rpy 和 .rpyc
```
同一工程同一时间只能有一个 lint / 冒烟 / 爬行在跑（都会写 `.rpyc`）；`port_gate.py` 自己拿工程锁（`<闸门记录目录>/locks/<目录名>.lock`，`PORT_GATE_LOCKDIR` 可改），拿不到每 60 秒重试，最多 30 分钟。爬行期间不要改该工程的 `.rpy`（开发模式会自动重载）。

## 2. 安装与「不进发行包」

- 爬行器只由环境变量 `PORT_ACCEPT=1` 触发，不设就什么都不做；不改任何正式流程。
- `install_accept.py` 用 `build.classify` 模拟（照抄 SDK `launcher/game/distribute.rpy` 的匹配）确认 `game/zz_port_accept.rpy` **和** `.rpyc` 都被排除；没排除就报错退出（码 2），**不替工程改**。在工程 `options.rpy` 加一行：`build.classify("game/zz_port_accept.rpy*", None)`（已有 `game/zz_*.rpy*` 通配的不用加）。
- 桩里写的是实现目录的绝对路径（安装时填入；运行时 `PORT_ACCEPT_IMPL` 可覆盖）——所以桩不能提交进工程仓库，用完卸掉。`port_gate.py` 跑前临时装、跑完连 `.rpyc` 一起删；内容哈希不算这个文件。

## 3. 爬行器做什么

全程真实启动、真实输入：不 `jump`、不 `call_screen`；点击 = 往 pygame 事件队列投鼠标移动 + 按下 + 抬起（借 SDK `renpy/test/testmouse.py` 的输入层，坐标按虚拟分辨率，窗口在屏幕外也能点，不动真实光标）。驱动在 `config.periodic_callbacks` 里（每 50 ms 一步）。

1. **等标题**：进入 `main_menu` 上下文且出现可聚焦控件、稳定 1 秒。途中没有控件时每 2.5 秒点一下空白处跳 logo；启动流程里先出了要点的界面（语言 / 年龄确认）就点「是 / 确定」样的。超时（默认 150 秒，清单 `title_timeout`）→ **FAIL「没有标题界面」**。
2. **标题上每个控件点一遍**（「开始游戏」排最前）。每次点击记录：顶层 screen 集合、上下文层数、是否开始游戏 / 回标题、动作有没有执行、画面有没有变。结论：`opened` 新界面 / `page` 同界面换页 / `started` 开始游戏 / `changed` 有变化 / `noop` 动作执行了但什么都没变 / `dead` 没触发任何动作 / `uncertain` 背景在动判断不了 / `unreachable` 被盖住点不到 / `quit` 会退出（已拦截）。标题层 `noop` / `dead` → **FAIL**（「按钮有音效没反应」）。
3. **每个打开的界面**：截图；枚举控件逐个点（深度默认 2 层，同形状的控件 > 8 个时只抽 3 个；页签类点击后有变化就截图，每界面最多 6 张）；最后找回上一层的出路：已知出路 → 像出路的按钮（`Return` / `Hide` / 「返回 / 戻る / × / 取消…」）→ 点空白处 → 其余按钮。到达上一层或任何更上层都算出得去。
   - **touch 变体**（`RENPY_VARIANT` 含 `touch`）：不发右键 / Esc / 键盘；找不到出路 → **FAIL「触屏无法退出 <screen>」**。
   - 桌面：按钮都不行再试右键、Esc，成功记 WARN「只能右键 / Esc」，都不行 → **FAIL「无法退出」**。
   - 失败后的兜底恢复（右键 / Esc / `full_restart` 回标题）都标 `recover:`，不算验收内容。
   - 回到标题时核对 BGM：进标题时记下 music 通道「正在放 + 排队 + 循环段」（标题曲常是 intro 放一次再 queue 循环段），回来时正在放的不在其中 → **FAIL「离开 X 回到标题后 BGM 不对」**。
   - 找出路时如果是爬行器自己导航回不到该界面（不是界面本身退不出），记 WARN「出路没验完」，不判 FAIL。
4. **进游戏**：真实点击推进 N 句（默认 5，清单 `advance`；遇到选项选第一个、输入框回车），推进不了 → **FAIL**。
   - API 存读档往返：`renpy.save` → 再推进 2 句 → `renpy.load`，比较语句名，不一致或抛异常 → **FAIL**（标 `api:`）。
   - 画面上像「存档 / 读档 / 设置 / 履历 / 菜单」的控件逐个开 → 探索 → 关；桌面再试右键、Esc 打开的菜单。touch 下游戏内打不开任何菜单 → **FAIL**；四个菜单没找全 → WARN。
   - 界面存读档往返（尽力）：存档界面里点出了新存档、且见过读档槽位，就点槽位读回，比较语句名（不一致记 WARN，以 API 往返为准）。
   - 回标题：用见过的「回标题」控件 + 确认；没有就 `full_restart` 并 WARN。
5. **危险动作按类型跳过**：`Quit`、`FileDelete`、`MainMenu`（留给第 4 步）、`FileLoad` / `QuickLoad`（留给读档往返）、`OpenURL`、`Help`、`OpenDirectory`、`*Sync`、`Screenshot`、`Skip`、`Rollback`、`HideInterface`、`Replay`、`Language`（切语言后所有文字、控件位置都变）、文字输入、窗口大小 / 全屏 / 渲染器偏好；`Confirm(…)` 按它的「是」动作判断；函数名像 quit / exit / open_url / fullscreen 的。判断不了的一般按钮**点之前先把现场（界面、控件、动作）写进报告**（`last_attempt`），点了就崩也知道是哪个。安全网：`renpy.quit` / 打开网页 / `os.startfile` / 全屏开关都换成只记录。
6. **抛异常**：`config.exception_handler` 接住（Ren'Py 已写 traceback.txt）→ **FAIL「抛异常（最后一次点击：…）」**，截图，收尾退出。

**存档 / 偏好 / persistent 隔离**：`python early` 里把 `config.savedir` 指到 `<输出>/saves`（Ren'Py 在脚本加载后才定 savedir），并把 savelocation 固定附加的 `<game>/saves` 去掉 → 爬行器看到的是「第一次启动的玩家」，用户自己的两处存档目录一个字节不碰；结束时核对两处的文件清单（大小 + mtime），变了 → **FAIL**（同一 `save_directory` 的另一个进程同时在跑也会触发，闸门用工程锁避免）。

有任何 FAIL：每条打印 `SMOKE-FAIL port_accept: …` 并 `renpy.quit(status=1)`（`gl_run.py` 返回非 0）。
输出：`<输出目录>/accept_report.json`（`result`、`fails`、`warns`、`steps`、`screens`）+ `shots/NNN_*.png`。

## 4. 每作清单 `game/port_accept.json`（可选）

没有清单也能跑。键都可省略（JSON 不能有注释，下面只为说明）：

```json
{
  "title_timeout": 150,             // 等标题的秒数
  "title_screens": ["my_title"],    // 标题不在 main_menu 上下文时，用这些 screen 名认标题
  "start": "はじめから|开始",       // 「开始游戏」入口的正则（匹配控件文字 + 动作描述），默认内置中日英
  "start_wait": 12,                 // 点击开始后等语音 / 过场自行进入正文的秒数
  "viewer_taps": 32,                // 同一全屏查看器最多连续点击的次数（1～60）
  "advance": 5,                     // 进游戏后推进的句数
  "skip": ["スタッフ", "OpenURL"],  // 不点的控件（正则，匹配文字 + 动作描述）
  "allow_noop": ["试听"],           // 点了没反应也不报的控件（正则）
  "extra_screens": ["my_extra"],    // 标题上额外用 ShowMenu 打开探索的界面（不是真实输入，标 api:）
  "persistent": {"clear_all": true},      // 全解锁用的 persistent 键（写进隔离后的临时 persistent，不碰用户的）
  "store": {"UNLOCK_ALL": true},          // 首次进标题前和每次回标题时重设的 store 变量
  "bgm_check": true,                // 回标题核对 BGM
  "max_depth": 2, "max_per_group": 3, "max_controls": 28,
  "ingame_click_unknown": true,     // 游戏内不像菜单入口的控件也点
  "budget": 780,                    // 爬行总秒数（闸门默认 = 超时 − 90）
  "touch_variant": "touch,small,mobile,android",
  "lint_allow": ["^\\[section\\] Unreachable Statements$"],   // 闸门：豁免的 lint 条目（正则）
  "checks": [                       // 闸门：项目自己的静态检查，在工程目录下运行，返回码非 0 即失败
    {"name": "静态检查", "cmd": ["python", "tools/check.py", "{project}"], "timeout": 1800}
  ],
  "smokes": [                       // 闸门：该作自带的断言冒烟，逐个经 gl_run.py 跑，返回码非 0 即失败
    {"name": "标题 BGM", "env": {"MY_SMOKE_TITLEBGM": "1"}, "timeout": 300},
    {"env": {"MY_TOUCHBACK": "1", "RENPY_VARIANT": "touch,small,mobile,android"}, "timeout": 300, "timeout_ok": false}
  ]
}
```
不想往工程里放文件时，可以用环境变量 `PORT_ACCEPT_MANIFEST=<路径>` 指定清单（只对爬行器生效；闸门的 `checks` / `smokes` / `lint_allow` 仍读 `game/port_accept.json`）。需要在重启后的标题启动逻辑中读取的测试开关，优先用清单的 `persistent`：`full_restart` 会清空 store，爬行器在回到新一轮交互后才重设 `store`。
`game/port_accept.json` 算进闸门的内容哈希；它本身不影响游戏（想排除就加 `build.classify("game/port_accept.json", None)`）。

## 5. 闸门 `port_gate.py`

| 步骤 | 做什么 | 失败条件 |
|---|---|---|
| lint | SDK 自带 python：`lib\py3-windows-x86_64\python.exe renpy.py <工程> lint <文件> --error-code` | SDK 判有 error（`--error-code` 返回 1），且不是全部被 `lint_allow` 豁免；超时 40 分钟 |
| checks | 清单 `checks` 逐个运行 | 任何一个返回码非 0 |
| accept-desktop / accept-touch | 临时装爬行器 → `gl_run.py` 离屏跑（touch 用 `RENPY_VARIANT=touch,small,mobile,android`）→ 拼总览图 → 卸载 | `gl_run` 非 0 或报告不是 PASS；build.classify 没排除爬行器 |
| smokes | 清单 `smokes` 逐个 `gl_run.py` | 任何一个返回码非 0（124 超时 / 2 traceback / 1 SMOKE-FAIL / 3 进程非 0） |

产物 `<闸门记录目录>/<目录名>/<时间>/`（闸门记录目录 = `--root` > `PORT_GATE_ROOT` > `<工程的上一级>/_port_gate`）：`gate_result.json`（总是写：各步状态、用时、摘要、FAIL / WARN 列表）、`gate_ok.json`（全部通过时，内容同上）、`lint.txt`、`check_NN.log`、`accept_desktop/`、`accept_touch/`（`accept_report.json`、`shots/`、`contact_sheet.jpg`）、`accept_*.log`、`smoke_NN.log`。

**内容哈希**（`python3 port_gate.py --hash <工程目录>`）：`game/` 下全部 `.rpy`（不含 `saves/`、`cache/`、`zz_port_accept.rpy`）+ `game/port_accept.json`，按相对路径排序后对「路径 + 内容 sha256」求 sha256；分「手写」和「生成」（`GEN_DIRS` 里的目录名、`*_generated.rpy`）两组记录文件数，总哈希 = 两组 + 清单。`.rpyc`、素材不计。闸门开始和结束各算一次，不一致 → 失败（期间有人改了文件）。

## 6. 接进发布

- 发布入口脚本在同步 / 打包任何东西**之前**，对每个要发的工程跑 `port_gate.py --verify`；任何一个没有与当前哈希匹配的 `gate_ok.json` → 整体退出。
- 打包在另一台构建机上进行时：构建机上没有闸门记录目录，`--verify` 返回 3。让**入口脚本（在跑闸门的那台机器上）严格检查**，构建机上的打包脚本遇到 3 就放行并打印「闸门由入口检查」。不要把戳记随源码同步过去让构建机重算哈希：任何同步差异都会误拒，「应急跳过」的开关也很难可靠地传过去。
- 留一个应急开关（例如 `SKIP_GATE=1`）：跳过检查但打印醒目警告；`gate_ok.json` 里的 `skipped` 也会在 `--verify` 时提示。

## 7. 怎么读总览图

`contact_sheet.jpg`：顶部一行 = 工程、变体（desktop / touch）、PASS / FAIL、FAIL / WARN 条数、截图数、点击数、用时，第二行是第一条 FAIL。每格一张截图，按时间顺序排；格下第 1 行 `#步骤号 阶段 screen 名`，第 2 行 `动作 → 结果「控件文字」`。边框：**红** = FAIL 现场（`stuck_*` 退不出、`noop_*` 没反应、`no_title`、`exception`…），**橙** = 警告类结果（noop / dead / unreachable / 只能右键或 Esc），**绿** = 正常。看图时核对三件事：每个打开的界面都有一张、红框的截图里确实没有出路 / 确实没反应、标题和游戏内画面不是黑屏或错误界面。细节查 `accept_report.json` 的 `steps` 和 `screens`（每个界面：谁打开的、出路、是否触屏可退）。

## 8. 反向测试（改了爬行器 / 闸门后必须重做）

爬行器报 PASS 只有在它「该红的时候会红」才有意义。在 SDK 自带的 `the_question` 的**临时副本**里（不要改 SDK 本身）：

| 注入的缺陷 | 预期 | 实测 |
|---|---|---|
| 无（原样，只加 `build.classify("game/zz_*.rpy*", None)`） | 桌面、touch 都 PASS | 是 |
| 不加那条 build.classify | `install_accept.py` 拒装、退出码 2；闸门的 accept 步 FAIL | 拒装是 |
| 标题某按钮的 action 换成 `NullAction()` | FAIL「点了没反应」 | 是 |
| 某界面去掉返回按钮、只留 `key "game_menu" action Return()` | touch：FAIL「触屏无法退出」；桌面：WARN「只能右键」 | 是 |
| 某按钮的 action 换成会抛异常的 `Function` | FAIL「抛异常（最后一次点击：…）」，`gl_run` 返回 2 | 是 |
| 闸门运行期间改一个 `.rpy` | hash 步 FAIL「闸门期间工程 .rpy 内容变了」 | 否 |

## 9. 已知限制

- 「画面有没有变」靠 96×54 采样点比较；背景在动的界面判断不了，记 `uncertain`（不算 FAIL）。
- 深度默认 2 层、同形状控件抽样：鉴赏里很深的 CG 查看器可能点不到，用清单 `max_depth` / `extra_screens` 补。
- 出路识别靠动作类型 + 文字正则（中 / 日 / 英）；自定义 Action 类或纯图片按钮又没有 alt 文字的出路会被当「未知按钮」最后才试，仍能找到，但慢。
- BGM 核对只看 music 通道正在放的文件名；淡入淡出期间可能误报（等 3 秒）。
- 游戏内只验开头几句；剧情中后段才出现的界面不在覆盖范围，那部分靠各作自带的冒烟 / 全剧本爬行。
- 一个界面里控件太多（> 28）只点前 28 个并 WARN。
- 爬行器的 FAIL 也可能是爬行器自己的问题：报告里「爬行器内部错误」单独标明；其余以截图为准。
- 没有动作的按钮（`textbutton "X"` 不写 action）在 Ren'Py 里不可聚焦，不在焦点表里 → 爬行器看不到它；「有音效没反应」只能抓到「有动作但动作什么都没改」（`NullAction()`、只放音效的 `Function`…）这一类。
- 换页式设置界面（同一 screen 靠变量切页签）里，爬行器重新进入时页签状态可能留在别的页 → 记 WARN「回不到 X / 出路没验完」，不判 FAIL；这类界面的出路以截图人工确认为准。
- 离屏 GL 偶发整段停画（见 [references/verification.md](../../references/verification.md)）：闸门某步返回 124 时先重跑一次再下结论。
