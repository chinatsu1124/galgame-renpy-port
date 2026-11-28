# Entis GLS / Cotopha

经验来源：一部 Entis GLS 作品（800×600），日文原版 + 民间汉化补丁双语。全程没有运行原版 exe。

## 文件与解包

- 封包 `*.noa`（ERISA-Archive）→ `scripts/entis/noa.py`（照 GARbro 移植；支持无加密条目，ERISA 压缩和 BSHF 加密未实现，遇到会报出）。
- 剧本和系统逻辑都在编译后的 Cotopha 脚本 `*.csx`（文件头 `Entis\x1a`）。
  - `cotopha_decompiler`（andreili，Qt）可以导出伪汇编，每个函数一个 `.cos`（Linux 版 UTF-32LE、Windows 版 UTF-16LE）。
  - `scripts/entis/cosasm.py`：伪汇编 → 场景 IR（栈机：`PUSH_VAL` / `PUSH_OBJ` 压栈，`CALL` 消耗本语句压入的全部值，`JUMP_OK L` = 栈顶为假时跳转）。
  - `scripts/entis/csx.py`：不跑引擎直接读 csx 里的图像引用（里面的指令分派地址是那一部 exe 的，换作品要重新确认）。
- 图片 ERI / MEI、动画立绘（多帧竖条）要自己切帧。

## 语义要点（AdvScreen 系）

- **画面命令只改状态**：`Update()` 或下一句的 `Hitret` 时一次落地；默认 500ms 交叉淡化。
- **只有换 CG 时等过渡结束**；只换立绘时文字和过渡同时进行（Ren'Py：`renpy.transition(layer="master")`）。
- 遮罩过渡：遮罩**暗处先出现** → Ren'Py `ImageDissolve(..., reverse=True)`。
- **优先级数字越小越靠前**（和多数引擎相反）。
- 贝塞尔「加速度 > 0」= 先快后慢 = Ren'Py `easein`。
- 立绘自动站位：按人数查站位表（1 人中、2 人左右……），基准点 (w/2, h-50)。
- 一句 = `Talk(名, 语音)` + `Mess…` + `Hitret(id)`；`Hitret` 编号全局唯一，可以直接当 say 的固定 id，多语言按场景内顺序一一对上。
- 名字格式 `显示名《真名》`；显示名是「語り / 心の声 / モノローグ」之类时按旁白处理。汉化补丁可能把 `Talk` 的名字直接译了，个别会缺 `》`。
- BGM 循环点在 `SetBgmInfo` 的 endPos / rewindPos（Ren'Py 用 `<loop 秒>` 和截尾）。环境音可以多路并行，按名停止。
- 片尾 STAFF 演出是独立的时间轴对象，单独解释成 json 再用 ATL 播。

## 字体

- 日文模式用思源黑体 JP 时注意 hhea 行高（1.448em）比 SC 版（1.2em）大很多，同字号行距会变大、3 行就压到下面的菜单。日文另设行距。
