# Unity（各家 VN 框架 / 自研剧本系统）

**本 skill 的作者没有亲自移植过 Unity 作品。** 本页是读外部教程后整理的识别线索、工具链和坑，用自己的话概括，没有逐条实测；标「待实测」的更要先在本作上验证。主要来源：YING《从 Unity Galgame 到 Ren'Py：两条移植路线与完整工程方法》（gal.mokegames.com，<https://gal.mokegames.com/tutorials/unity2renpy/%E7%9B%AE%E5%BD%95/>，2026-11 版，© YING）。细节和示例命令以原书为准。

Unity 和其他引擎不一样的地方在于：**资源怎么打包、代码怎么编译、剧情由谁驱动是三件互相独立的事**，每件都要单独认定。通用流程仍按 SKILL.md：先写《引擎语义》，生成器输出原生 Ren'Py 语句。

## 1. 摸底：平台、代码后端、资源容器、剧情框架

| 要认的东西 | 特征 |
|---|---|
| Windows 版 | `<游戏>.exe` + `UnityPlayer.dll` + `<游戏>_Data/` |
| 安卓版 | APK，或 `.apks` / `.xapk` 分包 + OBB；文件少得可疑时先确认分包是否合全、资源是否运行时远程下载 |
| Mono 后端 | `<游戏>_Data/Managed/Assembly-CSharp.dll`，反编译器里能看到正常方法体 |
| IL2CPP 后端 | 根目录 `GameAssembly.dll`（安卓 `lib/<abi>/libil2cpp.so`）+ `<游戏>_Data/il2cpp_data/Metadata/global-metadata.dat` |
| 资源容器 | `globalgamemanagers`、`sharedassets*.assets`、`level*`，外部数据流 `.resS` / `.resource`（必须和 `.assets` 放在一起，只拷 `.assets` 会缺贴图和音频）；`StreamingAssets/`；AssetBundle；Addressables（`catalog.json` + `*.bundle`，依赖和远程地址都在 catalog 里） |
| 剧情框架 | 看程序集名、命名空间、类名、TextAsset 文件头：Naninovel、Fungus、宴（Utage）等商用框架，自研 ScriptableObject / MonoBehaviour 主数据，JSON / CSV / Excel 表，或自研字节码 |

- **补丁 / 汉化包常只含改过的 `.assets` 或脚本**，贴图和音频依赖还在原版：优先读补丁，缺的回原版找。`GameAssembly.dll` 和 `global-metadata.dat` 必须来自同一构建，不同补丁版本混用会崩或解析错。体验版和正式版的命令编号常错位，语义表、翻译、存档都要绑定数据版本号。
- 用三个锚点确认找到的是正式主线数据：第一句台词、中段某个选项、结尾台词。只搜到开头几句，多半是废弃 Demo / 测试章节——从标题「新游戏」按钮的代码顺着追真正的入口。

## 2. 解包工具链

| 用途 | 工具（只列名字，自行获取，遵守各自许可） |
|---|---|
| 场景层级、Prefab、UI 布局、引用关系 | AssetRipper |
| 预览、批量导出图片 / 音频 / MonoBehaviour / TextAsset（GUI + 命令行） | AssetStudio 社区分支（如 AssetStudioMod） |
| 脚本化清点、自定义导出、补 TypeTree | UnityPy（含 TypeTreeGenerator） |
| Mono 反编译 | ILSpy / `ilspycmd`（批量导出 `.cs` 便于全文搜索）、dnSpyEx（「Analyze / Used By」反查字段调用者） |
| IL2CPP 类型与近似代码 | Il2CppDumper / Cpp2IL（dummy DLL 只有签名）；Cpp2IL 的 IL 恢复输出再交 ILSpy 看近似 C# |
| CRI 中间件 | `.acb` / `.awb`（HCA 音频）、`.usm`（视频）要专用解码器（vgmstream 等，部分需要密钥） |

- **先抽小样验货，再全量导出**：一张 Texture2D、一个 Sprite、一个剧本对象、一条音频、一个视频引用、一个 UI Prefab。看尺寸、透明黑边、是否上下颠倒、字段是否完整、能否播放，过了再全量。导出的文件名带 PathID（`<名字>_<PathID>`），同名对象才不会互相覆盖；对象数、导出文件数、去重后唯一文件数分开统计；失败项按「缺依赖 / 不支持 / 字段不全 / 无需转换」分类单独补。
- 大工程全量导出容易把内存撑爆：按类型分批导，限制线程（见 verification.md「共享 WSL 的内存」）。
- AssetStudioMod 命令行的 `-r` 是「覆盖已有导出」不是递归；`ilspycmd` 的 `-r` 是依赖 DLL 目录。参数以各自 `--help` 为准。
- **PathID 跨构建会变**，不能当台词 id 或长期素材 id。

## 3. 剧本对象只有 `m_Script`：缺 TypeTree，不是加密

- MonoBehaviour / ScriptableObject 导出后只有 `m_Script`，是因为资源包剥离了序列化字段布局（TypeTree）。
  - Mono：导出时把同构建的 `Managed/` 交给导出器（AssetStudioMod `--assembly-folder`）。
  - IL2CPP：先拿**一个**对象试导；确实缺字段时，用同构建的 `GameAssembly` + `global-metadata.dat` 生成 dummy DLL / TypeTree 再导。
- 自己按布局解析时，用极端样本交叉验证：空数组和非空数组、短串和长串、空引用、不同枚举值。布局错 4 个字节，后面的字段全部错位且不报错。
- TextAsset 看起来是乱码：保留原始字节，先看文件头（gzip / LZ4 / 自定义），**不要用文本编辑器以 UTF-8 打开再保存**。
- 反编译出来的方法体全空 = dummy DLL，不是原版代码。Cpp2IL 报「全部完成」只说明工具跑完了；近似 C# 里有 `// Error decompiling`、占位 `return`、离谱的死循环时，关键逻辑要用序列化实例、反汇编或实机录像交叉印证。每条语义结论标明证据来源（序列化实例 / 近似代码 / 实机观察）。

## 4. 从代码里读语义

剧本数据只说「做什么」，控制器代码说「怎么做」，和其他引擎的「系统脚本」一个地位：

- 从剧本类型名或 `LoadScript` / `NextLine` / `PlayCommand` 一类名字找到**真正分发命令的控制器**，进到 `switch` 里的执行函数。枚举里有某个命令不等于实现了它；没实现的别脑补效果。
- **等待与打断**：搜 `yield return`、`async/await`、`WaitUntil`、DOTween 的 `Kill()` / `Complete()`。玩家在动画中途点击时是跳到终点、掐断还是继续播，照原版写。
- **DOTween 时间轴**：`Sequence.Append` 串行、`Join` 并行、`Insert(t, …)` 定时插入，`OnComplete` 里常藏着「解锁点击」「释放旧立绘」。先画出时间轴（几秒开始什么、几秒解锁点击）再写 ATL / `with` / `pause`，不要见到 Fade 就 `with dissolve`。
- **Inspector 里的值会覆盖代码默认值**：Prefab / 场景里序列化的字段值才是实际值，用导出的数据核对，不要只看代码里的初值。
- **空值和零值各有含义**：`""` / `0` / `null` / 缺字段可能分别是「沿用上一句」「隐藏」「默认表情」「不执行」；查 `string.IsNullOrEmpty` 之类的分支（生成器守则见 generator-runtime.md）。
- 变量分四类：本周目（进存档）、跨周目（解锁、已读，进 persistent）、系统设置（偏好）、纯视觉临时状态（不进存档）。

## 5. 剧本的三种形态

| 形态 | 例子 | 要点 |
|---|---|---|
| 节点图 | 每个节点有 id + `next` | 用节点 id，不用数组下标（常跳号）；Fungus 一类的剧情在场景里的 Flowchart（Block + Command 组件）中，不是文本文件（待实测） |
| 高层命令列表 | Naninovel 一类：`commands` + `labels`，条件块带结束标记，跨脚本调用带路径和标签 | **索引单位**：源行号要查 sourceMap 才是命令下标；有的框架 label 本身已经是命令下标，再换算一次就会「跳转永远偏几条」 |
| 自研字节码 | 地址索引的操作码 + 寄存器 / 调用栈 / 系统调用 | 指令长度 = 操作码 + 操作数个数，算错后整段错位；跳转可能先查跳转点表 |

- 台词表（TXT / CSV）不是剧本：跳转、好感度、视频触发、选项条件、清场都不在里面；很多空文本节点负责清场、赋值、等待或触发结局，不能当废节点删。
- 统计全作命令种类和次数：工作量看种类数不看行数；只出现几次的命令可能决定真结局。

## 6. 几何：Sprite 与 RectTransform

- 每张图记录：源纹理尺寸、Sprite 在纹理里的矩形（**Unity 纹理坐标原点在左下**，自己按 rect 裁图要翻 y）、是否旋转 / 紧致网格打包、pivot、Pixels Per Unit、用途。Texture2D 常是大图集，真正的显示单位是 Sprite；RGB 和 Alpha 也可能拆成两张图。
- 世界空间（SpriteRenderer）：沿父节点链乘完位移 / 缩放，再按正交相机换到屏幕：`屏幕像素 = (世界坐标 − 相机位置) × 屏幕高 / (2 × orthographicSize) + 屏幕中心`，y 轴翻转（Unity y 朝上）。
- UI（RectTransform，y 朝上、相对父矩形左下）：父矩形宽高 pW / pH，anchorMin a0、anchorMax a1、pivot p：
  - `W = pW·(a1x − a0x) + sizeDelta.x`，`H` 同理；
  - `pivotX = pW·(a0x + (a1x − a0x)·px) + anchoredPosition.x`，`pivotY_下 = pH − (pH·(a0y + (a1y − a0y)·py) + anchoredPosition.y)`；
  - `left = pivotX − px·W`，`top = pivotY_下 − (1 − py)·H`。逐级算到 Canvas 根，再乘 CanvasScaler 的缩放。有旋转、LayoutGroup、世界空间 Canvas 时用矩阵把父子变换乘完再算四个顶点。
- 多点校准（头顶、眼睛、肩、脚底），不要用一个整体偏移掩盖比例错误。图片自身的几何（偏移、缩放）写在图片定义里，舞台站位写在 transform 里，**补偿只做一处**，两处都乘会越动越大。

## 7. 演出与界面

- **按钮没有悬停图**：Unity `Button` 的 Transition 常是 ColorTint（变色）或 Animation，查 Transition 字段，不要满包找悬停图；四种状态的图画布和锚点必须一致，否则悬停时按钮跳动。
- **遮罩**：Unity 的 Stencil Mask 只按形状裁切，不改透明度；Ren'Py `AlphaMask` 会乘上遮罩的 alpha。原版头像框中心是半透明的，直接当 AlphaMask 用会让人物整体发虚——把「实心切形遮罩」「半透明底板」「人物」「外框」分开叠。
- 混合模式（Multiply / Screen / Additive 材质）不能用普通透明度淡入模拟，按原混合模式实现。
- **音量**：Unity AudioMixer 常用 dB，滑条是对数的；映射到 Ren'Py 的音量时按曲线换算，否则「50%」仍然很响。原版的响度差（耳语 / 大喊）是演出，转码时不要做响度归一化。循环点可能在文件标签（`LOOPSTART` / `LOOPLENGTH`）、代码常量或双声道接力里。
- **视频**：原版过场多是 H.264 + AAC 的 MP4，Ren'Py 桌面 / 安卓都解不了，必须转码（见 renpy-pitfalls「影片」）。透明特效视频用 side-by-side 遮罩。
- **字体**：TextMeshPro 的 SDF 字体图集不能直接用，找原始 `.ttf` / `.otf`（字体还原的顺序见 assets.md）。
- **Live2D / Spine / 3D / 小游戏**：专项问题，立项时单独评估。Ren'Py 有 Live2D 显示物（需另装 Cubism SDK，网页 / 手机支持情况待实测）；Spine 没有官方支持。改成静态图、序列帧或视频都属于演出降级，要先征得用户同意并写进范围表。

## 8. 不吸收的做法

原书把「在 Ren'Py 里写专用 VM 解释原剧本数据」（书中的路线 B）列为与原生转译并列的正式路线，并给了一整套存档 / 回滚 / 并行调度的设计；也建议背景 / CG 用有损 WebP 或 JPEG、把大图缩小后用倍率补偿。这两点和本 skill 的红线（原生语句优先、全平台原画质）冲突，不采用。书里关于 VM 的存档经验（只在交互边界存档、读档不重播一次性音效、已读绑定稳定 id）对运行时函数驱动的工程仍有参考价值。
