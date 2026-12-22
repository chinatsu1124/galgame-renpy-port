# KaGuYa（アトリエかぐや / 竹子社）引擎

> 来源：Pure×Holic～純潔乙女と婚姻カンケイ！？～（SCR-Ver5.3）与 Mama×Holic～魅惑のママと甘々カンケイ～（SCR-Ver5.2）的完整移植（Ren'Py 8.5.3 / 8.6.2）。
> 适用：`Start.exe` + `Lib\{Graphics,RenderDX,Sound}.dll`、`*.arc`（`LINK6`）、
> `params.dat`（`[SCR-PARAMS]v05.x`）、`message.dat`（`[SCR-MESSAGE]ver4.0`）、`scr.arc`（`[SCR-Ver5.2/5.3]`）。

## 1. 识别

- 启动器 `Start.exe`（32-bit PE），目录下有 `Lib/` 三个 DLL。
- 封包 magic `LINK6`（v4/v5 也有，v6 用 UTF-16 文件名）。
- 文本 `message.dat` 头 `[SCR-MESSAGE]ver4.0`；配置 `params.dat` 头 `[SCR-PARAMS]v0x.x`。
- 剧本 `scr.arc` 内 `.scr`，头 `[SCR-Ver5.3]`。
- 图像 `.alp`（`AP`/`AP-0`/`AP-2`/`AP-3`）、`.bmp`；动画 `.anm`（`AN00/AN10/AN20/AN21`）。

## 2. LINK6 封包

```
"LINK6" | u16 0 | u8 len + archiveName(ANSI)
repeat:
  u32 chunkSize (含头) | u16 flags | u16 0 | u8[5] 0
  u16 nameLen + UTF-16LE name
  data
u32 0
```

- flags bit0-1 = BMR 压缩，bit2 = XOR 加密。
- 加密：保留明文头（BM 0x36 / AP-2,AP-3 0x18 / AP 0xC），正文按 key 循环 XOR。
- **本作 key**：`params.dat[0x28DB : +3,686,400]`（GameSystem.BmpKey），对每个条目从 `key[0]` 开始循环。
  验证：AP-2 的 alpha 通道解出 63.5% 0xFF + 34.8% 0x00 的二值遮罩。

## 3. 图像

- `AP`：`'AP' u32 w u32 h i16 bpp(24/32)`，数据 32bpp BGRA 自下而上，行距 `w*4`。
- `AP-0`：灰度 8bpp。
- `AP-2`：`'AP-2' i32 ox i32 oy u32 w u32 h`，0x18 起 BGRA。
- `AP-3`：同上 + i32 bpp（8/24/32）。
- `BM`：标准 BMP；LINK6 中未压缩但 offset+5 为 `BM` 时是 LZSS 变体（本作未用）。
- **AP 头里的 (ox, oy) 就是立绘在 1280×720 画面上的落点**，合成时直接用。

## 4. params.dat（v05.7）

- 结构：`GameSystem` → `Pattern` → `SceneLabel`，`refs/kaguya_tool/GameScriptParams.cs` 是权威实现。
- `GameSystem`：安装列表、声音设置树（角色→语音前缀→archive）、颜色、窗口、`bmp_key`、
  demos、thumbnails（98）、scenes（57）、regist_cgs、regist_scenes、characters。
- `Pattern`：`files`（2910 个文件名，下标即全局 file id）、`file_map`（2713 个层组合）、
  `cg`（98 组/692 差分）、`bg`（62 组/174 变体）、`sprite_patterns`（70）。
- `SceneLabel`：57 条 `(name, .scr file index, byte offset)`，没有 next 字段；流转在 `.scr` 里。
- **v5.7 不序列化 XorKey**；key 在 GameSystem.BmpKey。

## 5. message.dat（ver4.0）

```
"[SCR-MESSAGE]" | "ver4.0" | u8 encrypted | u8 xorKey
u32 nameCount   + 字符串项
u32 choiceCount + 字符串项
u32 msgCount    + 消息项
u32 cmdCount    + 命令项
字符串项 = u16 len + bytes
消息项   = u32 itemLen + [u32 textLen + text, u8 voiceCount, voiceCount×(UTF-16+NUL)]
命令项   = i32 nameIndex + u8 nparams + i32 params[]   // 每个 op7 一条
```

- 命令项就是**说话人表**：`nameIndex` → 102 人名表，`params[0]` = 全局消息号。
- 中文补丁：文本是 CP932 非法码位 + `sjis_ext.bin`（993 × u16）。码位规则：
  lead `0x81..0x9F, 0xE0..0xFB`，low `0x01..0x3F` 跳过 `09 0A 0D 20 2C`，每 lead 58 个；
  `index = hi*58 + loIdx`；`mapping[index]` 得到 Unicode。
- `0xF040`（U+E000）= 主人公名字占位。

## 6. .scr 剧本（v5.3）

```
"[SCR-Ver5.3]" | u32 A           // 段表在 16+A
code: [16, 16+A): u16 op, u16 size(含4B头), payload
sections: ASCII tag + u32 count + count×u32 偏移
  [SAVE]  = op7 ∪ op8 ∪ op25 的偏移
  [LAYER] = layer-script 记录偏移
layer-script area: u8 count + count×(12B 记录 + 2B 分隔)
```

layer 记录（画面状态的唯一来源）：

```
u16 0x000E | u16 file_map_index | u16 flags | u8 layer | i16 x | u16 y | ff 00
```

- `layer 0` = 背景，`1..3` = 角色（左/中/右），文件由 `pattern.file_map` 解出。
- 每个 op6 block 应用一条记录；未出现的 layer 保持上一状态。
- 立绘最终坐标 = AP 的 ox/oy + 记录 x/y。

指令（本作 19 种）：

| op | 含义 |
|---|---|
| 01 | SET_VAR：u8 type,u8 sub,u16 var,u32 a,u32 val（变量表在 exe .data，见下） |
| 04 | END |
| 05 | 转场：u8 tag,u16 frames（tag&0x80 = 立即） |
| 06 | LAYER：u32 block,u32 -1,u8 form,(form1: u32 效果文件) |
| 07 | TEXT：u32 全局 msg,u32 block,u32 bgm,i32 se[7],u32 场景内行号 |
| 08 | SCENE_MARK：CG/章节书签 |
| 09 | SE：u8 ch,u32 file（ch3/4=H 循环，6/7=单次） |
| 0A | BGM：u32 file；-1 停止 |
| 0B | WAIT：u32 ms |
| 0C | JUMP：u8 4 + u32 .scr file index |
| 0D/0E/0F | UI/menu 参数（对象 0x52 等） |
| 14 | MODE |
| 15 | 脚本标题（CP932） |
| 16 | H 场景 id（0..56） |
| 18 | 等待点击 |
| 19 | 菜单开始 |
| 1A | 场景注册 |

exe 变量表（`Start.exe` .data 0x55bb9c，32 + CP932 名字）：0 menu_result … 15 bgd_type、
16 text_string、17 text_context、18..21 text_pos/effect、26 mess_win_type、27..31 日期、
32 place、33 face_pattern、34 selected_page、35..38 gague_*、39 restart_point、
41..43 menu_string_*、44..78 好感度/魅了値/絆/地图/事件类型。

## 7. 逆向踩坑

- `params.dat` v5.7 没有 XorKey —— 不要套 GARbro 的 `ParamsV5Deserializer` 取 key，
  key 是 GameSystem 里的 3.69MB BmpKey。
- LINK6 条目名是 UTF-16；archive 名是 ANSI。
- `[LAYER]` 不是 op6 偏移列表，而是尾部 layer-script 的偏移；记录里 `file_map_index`
  在**第 2 个 u16**，不是第 3 个（容易和 layer/flags 弄反）。
- 说话人不在 `.scr` 里，在 `message.dat` 的命令表。
- 选项文本（choice 表）没有任何 `.scr` 指令引用；选项/日程由引擎菜单子系统
  （`CMenuProcess`、`menu_string_*`、`menu_result`）驱动，静态逆向到此为止。
- 中文补丁的自定义码位不是 0xE040 用户区，而是非法 CP932 码位，必须按 VNTextPatch 规则解。

## 8. 系统层指令补全（Mama×Holic 全量反汇编闭合）

以下语义由 `Start.exe` handler、全量 210 个 `.scr` 与生成器回归闭合；Pure/Mama 共用，字段以实际样本为准。

| op | 真实语义（移植实现） | 备注 |
|---|---|---|
| `0x01` | SET_VAR：`kind` 是 flags/op 位域。`0x112`=add（`var += value`），`0x18`/`0x48`/`0x88`=assign（`var = value`） | 不能只看 var 名猜；`kind=0x18` 也用于重置 44..51 |
| `0x04` | END：读 `game_end`（var7）；`0/3` 返回调用者，`1/2` 结束游戏回标题 | 配合 follow/exec 实现，不能给所有脚本统一加 `return` |
| `0x05` | WAIT：`mode + u16 arg`（帧，60fps）；生成 `$ renpy.pause(arg/60.0, hard=False)` | 成长弹窗/转场可见性依赖它；忽略会让弹窗同帧消失 |
| `0x06` | block 切换/画面快照：`block_id, image_id(-1), flag, arg1, arg2`；`flag=4` 是效果/转场（如 `arg1=651` 上到下） | `[LAYER]` 快照按 block 索引；显示时用对应合成图/层表 |
| `0x07` | TEXT：全局 msg 索引/block/风格/local；由 message 表取正文、人名、语音 | 语音不是 `0x1B`，在 message item 里 |
| `0x08` | MENU：`u8 0xFF, u8 count, 6×i32 arrays[count]`；`arrays[0]` 是 choice 索引；`marker` 控制已读/H 自动插入 | 属于 `[SAVE]` 检查点；选项结果写 `var0` |
| `0x09` | SE/环境音：`u8 ch + u32 sound_id`；ch 0..5 等为循环/单次通道，`0xFF` 全停 | 文件名经 `se_map`/`sed.arc` 映射；与 `0x0A` BGM 分开 |
| `0x0A` | BGM：`bgm_id` 或 `-1` 停止 | 空格/停止 BGM 常见 |
| `0x0B` | 无条件跳转到脚本内偏移 | 生成 `jump label` |
| `0x0C` | **EXEC = 不返回的尾切换**（换脚本） | 生成 `jump sc_idx`，不是 `call`；exec 后的原脚本指令不可达 |
| `0x0D` | 比较/表达式求值写回 var（`sub` 动作码 + 两侧 var/常量） | 革命性地简化条件生成；`and/or` 也能表达 |
| `0x0E` | 条件为真跳转（按 var） | 见 `gen_story2.py` `0x0E` 分支 |
| `0x0F` | 条件为假跳转（`if_false`） | 与 0x0E 成对 |
| `0x14` | PROGRAM：0=结局/职员表场景（`var13=prog_param00` 结局 ID），1=置二周目持久标志，2=进入 MAP 场景 | 核心系统入口，见下节 |
| `0x16` | 场景/回想解锁（`scene_id` 0..57） | replay 模式直接返回 |
| `0x18` | 刷新存档地点/日期等元数据，无可见画面 | 可安全忽略/映射到存档信息 |
| `0x19` | 显式存档点（`save_point`），被 `[SAVE]` 收录 | Ren'Py 可用自动/手动存档点等价 |
| `0x1A` | FOLLOW = 调用子脚本，结束后返回下一条 | 生成 `call sc_idx from _call_sc_<i>_t<offset>`（稳定 from） |

- **`[SAVE]` 与 `[LAYER]`**：`[SAVE]` 偏移指向 `0x07/0x08/0x19`；`[LAYER]` 每个 block 一份层快照，读档按快照重建画面。生成器应直接产出原生 `show expression "images/composite/fm_XXXX.png"`/层表，而不是逐条命令解释。
- **`0x0C exec` 与 `0x1A follow` 必须分开**：把所有调用目标都并入 `called_indices` 会在脚本末尾错误生成 `return` / 自造 `route_select` 跳转，导致个人线/结局结束后跳回开场；`0x0C` 目标应只 `jump`，`0x1A` 目标才 `call` 并有稳定 `from` 标签。
- **生成脚本不可手改**：改生成器 `tools/gen_story2.py` 后重新产出 `game/story/*.rpy`，并校验 `validate_story.py`（路径缺失 0、jump 目标 0 未解析、call 的 from 无缺失/重复）。

## 9. MAP / 路线多分支系统（重点移植经验）

> 本节与 §10 以 **Mama×Holic**（6 女主、溺愛/聖乳、30 天时限、结果码 0..16）为例；同引擎的 **Pure×Holic**（魅了/絆/絆石/種族因果律/TrueRoute、8 地点）变量号、结果码与判定不同，见 §12。两作不要互套变量表。

KaGuYa ADV 的 MAP 不是“章节选择菜单”，而是**脚本驱动的系统场景**：`0x14 program 2` 切到 `"マップ処理"`，玩家在地图上选女主/地点，引擎把结果写进 `prog_result`（var12），脚本从 `program 2` 下一条继续按 var12 分派。自己写一个按钮直接跳个人线的 `route_select_screen` 会跳过全部選択ルート章节、时间推进、定线判定和结局，是返工/被驳回高发点。

### 9.1 主流程（`ルート処理.scr` + `program`）

1. 标题新游戏：`スタート.scr` → `初期設定.scr`（名字/初期设定可在标题用 `name_setup` UI 等价）→ `プロローグ.scr`。
2. `プロローグ`：一周目（`var10==0`）直接播 A0000..A0100；二周目（`var10!=0`，持久标志由 `program 1` 写入、存 `persistent.prologue_flag`）先弹两选项「观看序幕/跳过序幕」（`0x08 menu` + `0x15 title "プロローグ"`；无专属确认图）。`program 1` 后 `exec ゲームスタート`。
3. `ゲームスタート` 初始化日期/时间/路线/好感变量 → `exec ルート処理`。
4. `ルート処理` 主循环：`save_point` → `title "どこに行く？"` → 按当前 `time=var30`/各女主路线 `var52..57` 计算地图位置 `var58..63` 与事件 `var64..69` → **`program 2`（MAP）** → 首次 `var43==0` 时 `follow B0010` 并置 `var43=1` → 按 var12 分派女主章节/探索/个人线 → 时间推进 → 满 30 天走 `B2000 时间切れEND` → 回主循环或结束。
5. `program 0`：按 `var13=prog_param00` 播原版 24 张职员表 + BGM18（`params.chs demos[1]`，可点击跳过），并记录结局解锁；播完脚本继续 `follow C2000/...` 后日谈，`var7=2` 走结束回标题。

**生成器/运行时接法（已在 MamaHolic 验证）：**

- `program 2` 生成 `call map_select_label from _call_sc_<i>_t<offset>`，随后 `$ _scr_flags[12] = _map_result`；`map_select_label` 用 `call screen map_flow_screen` 循环直到返回有效整数（0..16）。
- `program 0` 生成 `$ record_ending(_scr_flags.get(13, -1))` + `call ending_staff_roll_label from ...`；`ending_staff_roll_label` 用 `call screen` 播放定时职员表（任意点击/右键可跳过），结束 `staff_roll_stop()` 回到脚本继续后日谈。
- `program 1` 置 `_scr_flags[10]=1` + `persistent.prologue_flag=True`。
- 结束语义：`0x04 end` 在 `var7 in (1,2)` 时 `jump game_end_return`（`_game_end_cleanup` 清 var7/音频快照，`renpy.full_restart(..., save=False)`）；否则 `return`（被 follow 调用的章节/探索结尾）。不要在生成器里保留旧 `if var7 != 0: jump route_select` 或给 A/B/C..H 加 `end_jump` 串联 hack。
- `0x0C exec` → `jump sc_idx`；`0x1A follow` → `call sc_idx from _call_sc_<i>_t<offset>`（每个 call 的 from 唯一稳定，212 处 call 全量校验 `missing_from 0 / duplicate_from 0`）。

### 9.2 变量表与结果码（容易写反）

| 变量 | 含义 | 初始/用法 |
|---|---|---|
| var7 | `game_end` | 0/3 正常，1 时间切结束，2 结局完成 |
| var10 | `prologue_flag` | 0 一周目，非 0 二周目弹窗；`program 1` 持久化 |
| var12 | `prog_result` | MAP 返回：0..16（见下表） |
| var13 | `prog_param00` | `program 0` 的结局 ID |
| var30 | `time` | 0 昼 / 1 夕 / 2 夜；每次行动后 0→1→2→0 |
| var31 | `days` | 经过天数（显示日期 = var31+1）；到 30 且 time=0 → B2000 结束 |
| var41 | 好感度显示/入口门控 | 初期/ルート処理=1，C/D 個人ルート、ハーレム=0 |
| var43 | 共通路线通过标志 | 首次 MAP 前为 0（B0010 后置 1）；0 时只开放有女主的地点、探索禁用 |
| var44..49 | 舞凍/夜叉/サリー的溺愛度/聖乳ゲージ | 44/45、46/47、48/49 |
| var50/51 | 茜/ミーメ的好感度 | 子角色无聖乳槽 |
| var52..57 | 舞凍/夜叉/サリー/茜/ミーメ/ハーレム 路线进度 | 0,10..；定线后 1000/3000/5000 或 -1 |
| var58..63 | 6 名女主的地图位置（0..10 地点下标，-1 不在地图上） | 每轮由 var30/路线实时计算 |
| var64..69 | 6 名女主事件类型 | 0 会話/1 淫欲/2 ルート1/3 ルート2/4 ノーマル |
| var71 | 初始化临时值、var73..75 条件临时量 | 生成器按脚本原样映射到 `_scr_flags` |

**MAP 结果码 var12（不是按钮顺序！）**

| var12 | 来源 | 动作 |
|---:|---|---|
| 0 | 舞凍 | C 线選択ルート（C0000..C0140，15 章）→ 定线 → 個人ルートC |
| 1 | 夜叉 | D 线（15 章）→ 個人ルートD |
| 2 | サリー | E 线（15 章）→ 個人ルートE |
| **3** | **ミーメ** | G 线（G0000..G0090，10 章）→ 個人ルートG |
| **4** | **茜** | F 线（F0000..F0090，10 章）→ 個人ルートF |
| 5 | ハーレム | `exec ハーレムルート`（H0000..H0060 → ending 31100） |
| 6..16 | 探索 | 地点 idx = var12-6：6..15→地点 0..9，16→魔封監獄 |

> 女主数据下标顺序 0..5 = 舞凍/夜叉/サリー/茜/ミーメ/ハーレム（对应 var52+i / var58+i / var64+i、以及好感 44..51 的映射），但**结果码顺序是 0/1/2/4/3/5**（茜=4，ミーメ=3）。实现时写常量 `MAP_HERO_RESULT = [0,1,2,4,3,5]`，测试必须分别点茜与ミーメ确认结果码。

### 9.3 MAP 界面数据与素材规则

- **主地图（地点选择）**：
  - 3 张底图按 var30：昼/夕/夜（`MAP画面_べース_昼/夕/夜.png`，1280×720 @0,0）；日期数字 0..9 在左上（个位 x=46,y=5；十位非 0 时 x=9,y=5；显示值 = var31+1）。
  - 11 个地点热区，idx 0..10：ウォーターフロント、天野家、蒼江家、阿陣塚学園、阿陣塚駅、鬼上温泉街、鬼上麓ケーブル駅、通学路、阿陣塚病院、鬼乃崎海岸、魔封監獄。**用 `ui_meta.json` 的 AP-2 `(x,y,w,h)` 和 `hitcheck` 图做命中矩形**（不要用 alpha 轮廓，也不要把底图挪位来扩热区）；`click/target/hitcheck/_lock` 各有偏移（`_lock` 通常比 click 偏 12px 左右；蒼江家、阿陣塚駅无 lock 图）。不可用地点显示 `_lock` 图且 `sensitive False`，不用移动底图。
  - 可用性：`var43==0` 时仅 `有女主 route>=0 且 loc==该地点` 的地点可用，探索禁用；`var43!=0` 后 11 地点全开、探索可用。首次 MAP 在 B0010 之前，别把 B0010 移到 MAP 之后导致首图全解锁。
  - **Q 版标记**：6 名女主按 loc 放到对应地点槽位，同地点按 0..4 依次占槽（每个地点 5 个槽，x 步进 44；坐标表见 `docs/reference/research_route_map.md` §3.3 / `game/screens_map.rpy` `MAP_SYMBOL_SLOTS`）；点击 Q 版标记打开它所在的地点。
  - 系统栏：复用游戏内快捷栏 `cmd_*` 素材/坐标（`qm_origin`/`qm_c`/`qm_mask`），至少接クイックロード/クイックセーブ/ロード/セーブ/オート/スキップ/ボイス/透明度/好感度/返回标题；MAP 期间**不要切 BGM 或清音频状态**。
- **キャラ選択（地点内）**：地点 idx 0..9 有昼/夕/夜背景 3 张，idx10 魔封監獄只有 1 张 `map_bg_10_0`；左侧 6 个角色立绘按钮（162×245，位置 `(479,145),(694,145),(479,403),(264,145),(264,403),(899,275)` 对应舞凍/夜叉/サリー/茜/ミーメ/ハーレム）+「探索」(694,403) +「非表示」(1006,89,104×81)。
  - 仅 `route>=0 且 loc==当前地点` 的女主显示立绘按钮与事件标记（标记锚点 `(470,139),(685,139),(470,397),(255,139),(255,397),(890,269)`；事件图按 evt 0..4 对应会話/淫欲/ルート1/ルート2/ノーマル；ハーレム只有 evt0）。
  - 点击女主立绘返回 `MAP_HERO_RESULT[i]`；点击「探索」返回 `6 + 地点 idx`；点击「非表示」或 Esc/右键回主地图。原版素材 `確認_キャラ選択.png`（こちらでよろしいですか？）存在，但全 210 脚本未引用 `program 14`，是否在点选后弹确认未闭合；可直接确认（或自行加确认框，非阻塞项）。
- **探索特殊派发**：var12=16（魔封監獄）：`var30==1（夕）且 var31==9（第10天）` → B1110；`var30==1 且 var31==14（第15天）` → B1120；其余 B1100。其余地点按 var30 走对应 B1xxx 昼/夕/夜脚本。日数判断用 var31（0 基），别用显示日期 var31+1 比较。
- **ハーレム解锁**：仅 `time=var30==0（昼）` 时计算；var57>=0 或（舞凍/夜叉/サリー的溺愛与聖乳 6 个变量全部 >=10）→ `var57=0, loc63=9`（鬼乃崎海岸，ハーレムルート图标）；否则不显示。首次达到时置 var57=0，之后即使数值变化仍保持已解锁。

### 9.4 路线推进、定线与结局（多分支的核心）

- 每次通过 MAP 选择某女主（var12=0..4），按当前路线变量走对应章：add 10；C/D/E 共 15 章（值 0..140），F/G 共 10 章（0..90）。章脚本以 `follow` 调用，结束后返回主循环并推进时间。
- **定线判定**（走完最后一章后的下一次处理，在还有下一章前不判定）：
  - C/D/E（舞凍 44/45、夜叉 46/47、サリー 48/49）：`溺愛 < 6` → **5000（结局3）**；否则 `溺愛 == 10 且 聖乳 >= 8` → **3000（结局2）**；其余 → **1000（结局1）**。
  - F（茜 var50）：`好感 >= 8` → **1000（结局1）**，否则 **3000（结局2）**。
  - G（ミーメ var51）：`好感 >= 8` → **1000（结局1）**，否则 **3000（结局2）**。
  - 判定后的这一轮只做时间推进，不立刻进个人线；**下一次在地图再次选同一女主**时，因 route 已是 1000/3000/5000，才 `exec 個人ルート（X）.scr`。
- **個人ルート**（`exec` 不返回）：按 route 分支跑 C1000..C1060 / C3000..C3080 / C5000 等 → `var13` 设结局 ID → `program 0` 职员表 → `follow C2000/C4000/C6000` 后日谈 → `var7=2` 结束。
  - 结局 ID：C 7054/7055/7056；D 14767/14768/14769；E 21464/21465/21466；F 26286/26287；G 29560/29561；H 31100。
  - 個人ルート开头还会写 `var41=0/1`（C/D/ハーレム=0，E/F/G=1），但**不会重置 44..51**；主循环首次初始化才清零。若从调试/多周目跳进个人线，测试前自行清理状态，避免上一条线好感残留。
- **时间与 30 天期限**：每次行动后 `time=0→1→2→0`，回到 0 时 `days+=1`；当 `days==30 且 time==0` 走 `B2000 时间切れEND`（`var7=1` → 结束回标题）。每次进地图前先 `save_point`，但 Ren'Py 存档点由 `call screen` 交互位置决定（见下）。
- **测试清单（必须逐项）**：
  1. 一周目序幕无弹窗；二周目弹「观看/跳过」；`program 1` 置持久标志。
  2. 首次 MAP（`var43==0`，B0010 前）只显示/可点有女主的地点、探索禁用；选舞凍（结果0）后先播 B0010 再进 C0000，`var43==1`、`var30==1`。
  3. 点茜（结果4）走 F 线、点ミーメ（结果3）走 G 线——专门断言结果码不被按钮顺序带偏。
  4. 探索返回 6..16；魔封監獄在 `var30=1,var31=9/14` 分别进 B1110/B1120；普通日进 B1100。
  5. 路线推进 0→10→…→140（或 90）并回 MAP；定线阈值边界（5/6/10、聖乳 7/8、茜/ミーメ 7/8）各测一遍。
  6. 定线后下一轮才 `exec 個人ルート`；`program 0` 播职员表并记录结局 ID；后日谈后 `var7=2` 回标题；`days=30, time=0` 走 B2000 回标题。
  7. ハーレム解锁条件（三个主女主六个变量全部 ≥10 且昼）与 route=5 进 H 线。
  8. MAP 画面中存档→读档应回到 `call screen` 的调用点（通常重开 MAP 或按调用点继续）；截图确认没有黑屏/跳错 label。用 `call screen`，不要 `ShowMenu`/`pause(hard=True)` 模拟。
  9. Q 版同地点多人占槽位置、事件标记、地点 lock 图与点击热区（中心/边缘/透明区）都截图核对。

### 9.5 移植实现建议（避免返工）

- 用数据常量表驱动 MAP 界面（地点坐标/锁图偏移、槽位、角色按钮/结果码、背景），不要把坐标散落在 if 分支里；坐标来自 `ui_meta.json`/AP-2 头，不要靠截图量。
- `map_flow_screen` 用 `default stage`/`default place` 在同一 screen 内切主地图与キャラ選択；`Return(code)` 只由女主/探索按钮发出，确认后 `map_select_label` 返回整数；「非表示」只切回 `stage="main"`，不结束整个 MAP。
- 生成器只做 `program 2 → call map_select_label + 写 var12`、`program 0 → record_ending + ending_staff_roll`、`exec → jump`、`follow → call from`；路线推进/时间/阈值全部由生成后的 `.rpy`（来自原脚本）执行，运行时不要偷偷改路线变量。
- MAP 素材（地图底图/日期/地点/Q版/事件/角色/背景）不是首屏必需，网页版可放远程按需下载（`ui/map/**`），但主菜单首屏/标题图必须留首包；本地验证 `game.zip` 与 `renpyweb_remote_files.txt`。

## 10. 好感度 / 溺愛 / 聖乳系统（重点移植经验）

### 10.1 它是什么（不要做成数字面板）

原版从底部快捷栏 `likability`（命令 id 0x35）打开 1280×720 全屏插画界面，**没有数字、没有进度条文本、没有路线旗标**：

- 2 张底图：主角色（舞凍/夜叉/サリー）用 `好感度画面_ベースメインキャラ溺愛`（标题「溺愛度」+ 双瓶「生乳収集値」）；子角色（茜/ミーメ）用 `好感度画面_ベースサブキャラ好感`（标题「好感度」，下部 `No Data` 烘焙在底图里）。
- 10 张立绘（5 角色 × N1 普通 / N2 詳細资料面板）；42 个 UI 素材（含页签/前后箭头/詳細/EXIT 的 target/click、心形槽左右、聖乳メモリ 1..10 等）。
- 5 个左侧头像页签（x=13；y=80/186/292/398/504；106×106 或 108），前へ (12,625,46×55)、次へ (73,625,46×55) 循环切页；詳細(i) (615,97,35×35)；EXIT (1161,564,99×99)。id 11..19 对应页签0..4、次へ、前へ、詳細、EXIT；**当前页签禁用**，其余 hover=target、按下=click（普通态/底图已烘焙）。
- 交互：点页签/前后切页都把 `detail` 复位 False；同页点詳細切换 N1/N2（N2 只显示当前页，切页隐藏旧 N2）；EXIT 或右键/Esc 关闭并把当前页写回 `_favor_last_page`（`default _favor_last_page = 0`，随存档保存；再次打开停在上次页，詳細不复位到上次状态）。原版 var42 始终 -1、画面不读；若想支持扩展可仅当 `var42 in 0..4` 覆盖初始页，默认忽略。

**关键坐标/绘制规则（已在工程 screens.rpy 验证）：**

- 心形 5 槽：`[(712,205),(809,271),(906,205),(1003,271),(1100,205)]`，每槽 106×94；`full = min(value//2, 5)`，每满心同槽画 `heart_left + heart_right`；若 `value%2==1 且 full<5` 在下一槽只画 `heart_left`。变量 1 点 = 半颗心，满值 10 点 = 5 颗心。
- 聖乳槽（仅主角色）：`milk1..10` 84px 宽，左瓶 1..5 at `(859,588/559/530/501/479)`，右瓶 6..10 at `(986,588/559/530/501/479)`；`mv = max(0,min(value,10))`，画前 mv 张。变量可到 15，但显示上限 10 格（不越界）。子角色没有聖乳槽（底图 No Data）。
- 立绘按各自 AP-2 offset：舞凍 (0,0)/(0,4)，夜叉 (0,4)/(0,4)，サリー (0,5)/(0,5)，茜 (0,5)/(0,5)，ミーメ (0,7)/(0,7)（N1/N2）。
- 写成纯函数 `favor_hearts(v) -> (full, odd)`、`favor_milk(v)`，边界 clamp 0..5 / 0..10；`_scr_flags` 值可能被旧档/调试写成负数或超大，先 `try/int/max/min`。

### 10.2 变量/单位/门控

| var | 名称 | 含义与显示 |
|---:|---|---|
| 41 | 好感度表示フラグ | 入口/系统菜单门控；不决定画面内容（初期/ルート処理=1，C/D 個人ルート/ハーレム=0；E/F/G 個人ルート=1） |
| 42 | 好感度表示指定 | 脚本恒 -1，未闭合；默认不读 |
| 44/45 | 舞凍 溺愛度/聖乳ゲージ | 心形（半颗/点）+ 双瓶（1 格/点，显示≤10） |
| 46/47 | 夜叉 溺愛度/聖乳ゲージ | 同上 |
| 48/49 | サリー 溺愛度/聖乳ゲージ | 同上 |
| 50 | 茜 好感度 | 仅心形（子底图 No Data） |
| 51 | ミーメ 好感度 | 仅心形（子底图 No Data） |
| 52..57 | 路线进度 | **画面不显示**；不要把路线值/数值文字放到好感度界面 |

成长：全 80 次成长统一为 `op9(649 ハートアップ音)` → `op6(flag=4, arg1=651 上から下へ.bgd)` → `op5 wait 30`（弹窗 block 可见）→ `op6 恢复无弹窗 block` → `op5 wait 10` → `op1 add var`（+1/+2）。对应 4 张合成图 `fm_0428(+0.5溺愛)/fm_0449(+1聖乳)/fm_0454(+2聖乳)/fm_1660(+0.5好感)` 与 `game/audio/se/se_0649.ogg`。**生成器若忽略 `0x05 wait`，弹窗显示同帧被下一 block 覆盖，玩家看不到成长弹窗，且数值加值时机错**；必须生成 `pause(30/60)`、`pause(10/60)` 并在弹窗结束后才 add。`0x06 flag=4` 的转场可用遮罩/同步切换，不能吞掉弹窗可见时间。

### 10.3 接入底部快捷栏

- 使用原版 `cmd_affection_off/on/target/click/range`（AP-2 offsets 见 `docs/assets/ui_meta.json`；如 off(1011,695) 96×20、target(998,693) 119×24、click(994,690) 126×30、range(997,691) 121×29）。
- `show`/`click` 打开 `ShowMenu("status")`（screen `status` 保留原版 tag menu/Return 语义）；EXIT 写回页号并返回当前对话，不推进 `current_line_id`；右键/Esc 同样关闭并写回。
- 0.1.2 版为手机加了可见 HUD 菜单键并放大底栏 11 键命中区（图标/底图位置不变，70px 高连续分区 y=650–720，整条底栏用挡板拦截）；可在不改原版图片坐标的前提下扩大命中，别靠挪图像做热区。

### 10.4 验收清单

1. 从对话中打开好感度：默认页 0，逐页切换 0→1→2→3→4→0/反向循环；当前页签不可点；点詳細切换 N1/N2，再点还原；切页后詳細复位。
2. 数值矩阵截图：舞凍 `44=7,45=8`（3 满心+左半心；左瓶 5+右瓶 3）、夜叉 `46=10,47=10`（5 满心+双瓶满）、`48=0,49=2`、茜 `50=5`（2 满心+左半心、No Data）、ミーメ `51=1`（仅左半心槽 0）、超上限 `15` 不越界、负数按 0。
3. EXIT/右键/Esc 关闭回原场景且不推进台词；再次打开停上次页（例如茜页），詳細 False。
4. 成长弹窗截图：`C`/`F` 等成长点 `se_0649` 播放、`fm_0428/0449/0454/1660` 在左上可见约 0.5s，消失后再 `pause 10 帧` 并加变量；确认数值加值和截图时序一致。
5. 存读档往返后页号/数值/画面正确；`_scr_flags` 与 `_favor_last_page` 均可 pickle（只放基础类型/模块级）。
6. 网页版按需下载：`ui/favor/**` 可远程（首包不含），但打开好感度时应能正常加载全部 42 素材；`ui/map/**` 同理。

## 11. 与 Ren'Py 移植共通的经验（细节见对应参考）

- 8.5.3 引擎看门狗 bug 会在长交互返回后的第一个脚本节点报 `Possible infinite loop`（`startup_splash.rpyc:60` / `renpy/execution.py:74`）；开场 splash 的每个 `Return()` 前加 `Function(splash_keepalive)`（`renpy.exports.not_infinite_loop(60)`），并按平台 SDK 版本回归背景标签/冻结场景，详见 [renpy-pitfalls.md](renpy-pitfalls.md)。
- 玩家改名两个输入框各绑独立 `VariableInputValue`，点框用 `Enable()` 切焦点并高亮；触屏 `_touch_keyboard` 出现时把输入行/按钮移到键盘外；另加可见「中文输入」按钮调用 `renpy.input`（网页原生 HTML input 支持 IME/粘贴）。
- 网页预取/首包：生成前瞻 JSON（后续 3 行图 + 最多 4 条语音），`say` `on "show"` 中 `renpy.webloader.enqueue` 提前取，`Function` 必须返回 None；顶栏轮询 `Function(..., _update_screens=False)`；`progressive_download.txt` 把 `ui/map/**`、`ui/favor/**`、SE 和非首屏 BGM/语音移出首包，SE 先 `- music` 再 `+ voice`。
- 可编辑/可复现：生成器 212 处 `call` 全部带稳定 `from` 标签；上传/打包前的 zip、预检、SHA256、网页 `game.zip` 都实测后再提交。
- 网页版开屏与平台冒烟（Pure×Holic v15 实测）：用户要求保留开屏动画时，网页端除原版左/右键按下、Esc 外应接受常见 dismiss 键（Enter / Space / KP_Enter）跳过并允许 Space 完成揭示；桌面端可保持原版 1:1（忽略 Enter/Space）。若自动冒烟在 `#presplash` 移除瞬间就发按键，需在 `init python` 用 `renpy.emscripten.run_script` 安装早期 JS 捕获器，在开屏 `on "show"` 读取并立即跳过（否则 presplash 到开屏屏之间约 0.2s 的按键会丢）。启动阶段不要用标题动作预测远程界面图（`PHNoPredictAction` + `progressive_download.txt` 把预测用到的 UI/首屏资源留首包），否则打开标题会触发 100+ 按需请求导致 BUILD_SMOKE。

## 12. Pure×Holic 的 MAP / 魅了 / 絆 / 絆石 / TrueRoute 专项经验

> 来源：Pure×Holic～純潔乙女と婚姻カンケイ！？～ 完整移植与逐字节反编译（`work/port/map_system_spec.md`、`work/port/route_flow.md`、`work/port/cmenu_process_re.md`）。同引擎另一作 Mama×Holic 的规则见 §9–§10；**变量号、结果码、阈值不可互套**。

### 12.1 状态变量（只有一套 `v[]`，先确认再写代码）

| v | 含义 | 取值/规则 |
|---:|---|---|
| 0 | `menu_result` | 选项结果，**0-based 选项下标**（0=第一个，1=第二个）；不是 choice ID |
| 12 | `prog_result` | MAP/角色卡返回码：0/1/2=ハトホル/アストライア/アルル，3=モルガン，4/5=舞凍/紅音，6=蒼江仪式，7/8=夜叉/鈴鹿，9=鬼上仪式，10/11=サリー/セイラ，12=仙賀仪式，13=TrueRoute |
| 31 | `days` | 经过天数；日历尾块 +1，只作日期 UI，无硬性上限（`a=12 b=0..13` 的 14 槽不是 14 天限制） |
| 44 / 45 | 好感度表示フラグ / 表示指定 | 44=地图/周回显示门控（0/1）；45 脚本恒 -1，可忽略 |
| 46..48 | 共通事件通过 | B0010/B0020/B0030 各一次；**不是开局连播** |
| 49..51 | ハトホル/アストライア/アルル **魅了値** | 0..100；每次事件按所选分支加值后 **clamp 100**；`==100` 触发独占结局 |
| 52 | 亞王の魔素 浸食度 | 0..3；仅 F0010/F0110/F0210 各 +1，不是 TrueRoute 门槛 |
| 53..55 | 三人 **種族因果律** | 初始 1；完成对应 True 后日谈置 0；TrueRoute 卡只看这三人全 0 |
| 56..61 | 六旧女主 **絆** | 舞凍/紅音/夜叉/鈴鹿/サリー/セイラ，各 0..3 |
| 62..64 | 三家族 **絆石 bitmask** | 蒼江/鬼上/仙賀：**bit0(|=1)=仪式 G2000/H2000/I2000；bit1(|=2)=摩根 H F0010/F0110/F0210**；不是 0/1/2 顺序值 |
| 65..74 | マップ場所 | 主女主+モルガン=6（渡航ゲート）；旧女主按当前进度行 `map_place` 移动、3 段后 -1 隐藏；仪式卡 3/0/1；TrueRoute 2（天野家） |
| 75..78 | イベントタイプ | -1 无 / 0 通常 / 1 H / 2 最终；只用于地图图标/事件标记，**不是可见行列表** |
| 83..86 | 事件进度（无名表，推断高置信） | 主女主 0,10..100 → 1000 → 4000；モルガン 0,10,100,110,200,210,300 → 1000；是“当前下一行”而不是章节号 |

### 12.2 地图多分支：真实流程与移植规则

- **`ルート処理.scr` 不是线性剧本**：其中 4 个 `jump`（→ 個人ルート C/D/E/F）和最后的 `jump ハーレムルート` 只是菜单行数据表，按当前选中行才执行；直译会在第一个 `jump` 截断。移植必须拆成「数据表 + 地图状态机 + 按 `v[12]` 分派」。
- **界面流程**：主地图（8 个地点，原版 `MAP画面_*` 图 + AP-2 的 `ox/oy/w/h` 和 `hitcheck` 命中）→ 地点角色选择（4 主女主 + 6 旧女主固定槽 + 右侧仪式/絆/TrueRoute 卡）→ 角色卡返回 `prog_result`。**点击角色卡直接执行其当前进度行**；原版没有“誰にする？”事件列表，也没有行级 `skip_h`（跳过 H 行是早期臆造，后删除）。只有 `ph_loc_has_event` 为真的地点可点，否则显示 `_lock` 图；事件符号标在还有事件的地点/角色卡上。
- **地点/卡片规则**：
  - 主女主与モルガン固定地点 6（渡航ゲート）；旧女主按当前进度行 `map_place` 移动，3 段完成后隐藏。
  - 仪式卡：两人絆都=3 且对应 `stone & 1 == 0` 时，在固定地点（蒼江家 / 鬼上温泉街 / 鬼上麓ケーブル駅）出现「蒼江の絆 / 鬼上の絆 / 仙賀の絆」独立卡；执行 G2000/H2000/I2000 后 `stone |= 1`。
  - モルガン H 行 F0010/F0110/F0210 需要对应家族仪式 `stone & 1` 已完成；执行后 `stone |= 2` 且 `erosion += 1`。
  - TrueRoute 卡出现在天野家（地点 2），**只检查 `v[53]==v[54]==v[55]==0`**，不检查絆/絆石/魅了（Frida 实测只置三值 0 即解锁可点）。
- **共通事件**：B0000 在地图初始化只播一次；B0010（首次选任一主女主）/ B0020（首次选モルガン）/ B0030（首次选任一旧女主）在**首次选择对应类别角色时**先播一次再执行当前行（标志 v46/v47/v48），不要开局连播。
- **日历**：每次地图分派（含仪式、最终判定）经过日历尾块 `days += 1`；D/E 的 True 后日谈块额外再 +1。日期不参与判定。
- **25 组选项分支（50 选项）**：原版两分支正文顺序写在同一脚本里，由 `v[0]`（0-based）跳转。23 个 `real_branch` 在原切点插入 `call ph_choice_point(...)`，只播放所选分支；8 个跨脚本分支由后续脚本 `ph_consume_choice` 消费缓存（E0060→E0070、E0080→E0090、E0100→E1000、E1030→E1040、E1050→E1060、E1070→E1080、F1030→F1040、F1090→F1100/F2000）；`D0040` 按推断切点插入，`D0000` 原切点无法静态确认保留调用前 fallback。选项文本/顺序来自 `map_events.json`，选择结果写 `ph_last_choice` 并按场景缓存；`ph_choice_index(label)` 返回 0/1，同时驱动正文分支与魅了增量。射精位置设置接入：pair 12/13 为 oral、40–49 五组为 vagina，`inside/outside` 自动筛选选项，`choice` 显示原选项。
- **最终呼唤与 TrueRoute（逐字节修正后的精确规则）**：
  1. 主女主完成 row=100（C0100/D0100/E0100）后，若魅了 `== 100`（clamp 后等价 ≥100）→ **立即 `JUMP_GOTO` 个人线独占结局**，无额外选择、不回地图；否则进度=1000，回地图，下次选该角色进入最终判定。
  2. 最终判定（进度 1000）：魅了 `<100` 且对应摩根 `stone & 2` 已设置 → 只播放 `X3000..X3020` True 后日谈，进度=4000，`v[53/54/55]=0`，回地图；魅了 `<100` 但 bit1 未设置 → **仍然直接进入个人线独占结局**（原版没有“软失败/她还在等待”分支）。
  3. TrueRoute 卡只检查三人種族因果律全 0；点击后 `v[12]=13 → JUMP_GOTO ハーレムルート.scr`（J0000..J0080 + J1000）。
  4. 个人线/TrueRoute/ハーレム结局结束时 `flag[7]=2` 回标题；周回模式（`ph_newgame_plus`）重置地图/魅了/絆/絆石等 store 状态，但保留 persistent 的鉴赏、姓名与序章已读标志。
- **序章**：`v[10]` 持久标志（`persistent.ph_prologue_flag`）：首次新游戏为 0 → 自动播 A0000..A0100 并置 1；之后新游戏才显示「查看序章 / 不看序章」菜单。
- **数据驱动**：`PH_CHARACTER_EVENTS`（按角色按 row 排序）、`PH_RITUAL_EVENTS`、`PH_EVENT_BY_LABEL`、`PH_CHARM_CHOICE`、`PH_CHARM_FIXED`、`map_data.json`（地点/角色坐标/背景/路线 label 表）驱动 screen 与 flow；不要写 139 个 `if`。

### 12.3 魅了 / 好感度 / 状态画面

- **魅了增量**（主女主 v49..51）：19 个带选项 select 事件按 `(opt0, opt1)` 分支加值，14 个固定事件用固定增量；每次事件后 `min(100, charm + delta)`，独占结局判断是 `==100`（clamp 后等价 ≥100）。**不要用 `map_events.json` 里把两分支相加的 `charm_delta`**（旧表 C/D/E 合计 115/125/105 是错的）：正确总值（不 clamp）ハトホル min 80 / max 110，アストライア min 75 / max 110，アルル min 75 / max 100；低魅了只能靠选低增量选项实现，**没有 H 行跳过**。
- **旧女主/摩根**：旧女主 3 个事件只涨个人絆（0→1→2→3），不涨魅了；两人絆满 3 出仪式卡，仪式置 `stone |= 1`；摩根 H 置 `stone |= 2`、侵蚀度 +1。
- **事件结算顺序**：先由场景内 `ph_choice_point` 解析并缓存选项 → `call` 事件脚本 → `ph_apply_event_effects(char, ev)`（按 `ph_choice_index(ev.label)` 取分支 delta、clamp、推进当前进度、更新絆/絆石/侵蚀）→ `ph_advance_day(1)` → 若 row=100 且魅了=100 立即独占线 → 回地图。顺序错了会取到上一题选项或漏算魅了。
- **状态画面（`screen status()`，tag menu）**：使用原版 `ステータス画面_*` 素材与 AP 坐标，5 个页签：ハトホル / アストライア / アルル / モルガン / 絆石。
  - 主女主页：魅了ゲージ按 `pct/100` 裁切原版 gauge 图（宽 486px），数字用原版 `ステータス画面_魅了ゲージ数値_%s.alp` 贴右端；没有额外自造数字/旗标。
  - モルガン页：显示三颗「理の神断」/絆石状态（`ph_get_stone(fam) > 0`）。
  - 絆石页：显示三家族絆石与六位旧女主碎片（`ph_get_heroine_bond(girl)` 0..3）。
  - 数据字典：`ph_affection`（0..100）、`ph_bonds`（家族 0..3）、`ph_stones`（0..2）、`ph_heroine_bonds`（0..3）、`ph_causality`（1/0）、`ph_morgan`、`ph_erosion`。getter 统一容错/归一化：`ph_get_affection` clamp 0..100；`ph_get_bond_level` 同时接受 0..3 与 0..100；`ph_get_bond_pct`；`ph_get_heroine_bond`；`ph_get_stone`/`ph_has_bond_stone`。
  - 生命周期：`ph_system_reset` 在新游戏/周回重置 store 字典并同步 persistent；`_ph_sync_system`/`_ph_sync_after_load` 在读档后同步 persistent，供标题状态画面/鉴赏使用；读取 `persistent` 时用 `getattr(persistent, "xxx", 默认值)`，避免 `PROJECT_CALLBACK_DEFAULT_READ`（初始化中断时访问未定义 default）。

### 12.4 本作踩坑与验收

- 指令语义不要猜：`0x0D` 是 `CmdComp`（`==,!=,<,<=,>,>=,&&,||`），`0x0E/0x0F` 是条件跳转，`0x0B` 是**无条件跳转到脚本偏移**（不是 WAIT ms）；`CMenuProcess` 只是 Win32 popup 菜单 helper，不是路由状态机。路由状态机在 `ルート処理.scr` + `MapSelectDialog` 家族 + `prog_result(v12)`。
- 早期移植曾凭直觉加入原版不存在的规则并全部返工：`skip_h` 跳过 H 行、“誰にする？”事件列表、魅了两分支相加、最终呼唤“软失败”、TrueRoute 额外检查絆/絆石、仪式卡挂在角色事件列表而非独立卡、日期硬上限。修正方法：对 `Start.exe` 变量表/SetValue/CmdComp/MODE handler 做逐字节反汇编，并用 Frida 在干净存档实测关键分支（如只置 v53..55=0 验证 TrueRoute 解锁；点击角色卡观察 `dlg_result → v12 → loadscript`）。
- 必跑测试：`re_logic`（魅了按选项增量 + clamp、row100 立即独占、最终判定、TrueRoute 解锁）、`map_ritual_verify`（仪式卡出现/消失/`stone|=1`）、分支测试（`branch_choice_point`、`branch_story_D0020`、`cross_probe`，含 8 个跨脚本缓存）、状态画面各页签与数值矩阵、存读档往返、周回重置；测试后清理临时探针与存档。
