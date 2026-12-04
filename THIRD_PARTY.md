# 第三方代码

以下脚本的算法 / 结构移植自 GARbro（https://github.com/morkt/GARbro，MIT License，© morkt）：

| 本仓库文件 | 来源 |
|---|---|
| `skills/galgame-renpy-port/scripts/qlie/qlie_unpack_v1.py` | `ArcFormats/Qlie`（`ArcQLIE.cs` / `Encryption.cs`） |
| `skills/galgame-renpy-port/scripts/qlie/qlie_unpack_v3.py` | `ArcFormats/Qlie`（FilePackVer3.0 路径） |
| `skills/galgame-renpy-port/scripts/entis/noa.py` | `ArcFormats/Entis/ArcNOA.cs` |

`scripts/qlie/dpng.py` 的 DPNG 布局按实测编写，与 GARbro `DpngFormat` 一致。

文档中提到但**未包含**的外部工具（需自行获取，遵守各自许可）：GARbro、arc_unpacker、cotopha_decompiler（andreili）、TJS2 反编译器、KiriKiri 封包 dump 工具、Ghidra。

`skills/galgame-renpy-port/references/engine-unity.md` 以及 `renpy-pitfalls.md`、`generator-runtime.md` 中标注的几条，参考了外部教程 YING《从 Unity Galgame 到 Ren'Py：两条移植路线与完整工程方法》（https://gal.mokegames.com/tutorials/unity2renpy/%E7%9B%AE%E5%BD%95/，© YING），用自己的话概括，未复制原文或随书代码。
