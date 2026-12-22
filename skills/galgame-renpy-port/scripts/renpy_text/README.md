# 逐字显示切线自动计算（text_split.rpy）

## 什么问题
带描边或负 `line_spacing` 的对白，逐字显示时 Ren'Py 8.5.2 GL2 只绘制每行「`line.y + line.height + line_overlap_split`」以上的部分
（网格路径再加描边宽度）。整段文字的纹理里下一行的墨迹早已画好：`split` 太小，本行下沿（g/y/j、逗号、描边）被切掉；
太大，下一行上沿提前露出几像素。正确值取决于字体、字号、描边、行距，换一项就变，**不要手调**。

## 用法
1. 把 `text_split.rpy` 原样复制到工程 `game/`（不依赖任何游戏变量）。
2. 在工程任意 `.rpy` 里写一次（init 优先级不能超过 999，lint 限制）：
   ```renpy
   init 999 python:
       auto_line_split_install(["say_dialogue", "nvl_dialogue"],
                               variants=[{}, {"font": "cn.otf"}])
   ```
   - **给哪些样式接**：所有逐字显示或会多行显示的对白样式——screen say 的 what 样式、NVL 的 what 样式、自己新建的文本样式。继承它们的子样式（`style x is say_dialogue`）自动沿用，不用再列。履历这类不逐字显示的不用接。
   - **variants**：同一样式要兼顾的多套属性，最常见是多语言字体（`translate xx style …: font …`）。每套单独量，取各套间隙的交集。只有一套就不写。
3. 删掉原来手写的 `line_overlap_split`。

## 它做什么
- 用 Ren'Py 自己的 `Layout` 和字形渲染量一组代表字形（汉字、假名、全角标点、「」、拉丁字母和 g/y/j、省略号、数字）的墨迹上下沿，含描边。
- 以第 1 行基线为原点：split 下限 = 本行墨迹下沿 − 行距；上限 = 下一行墨迹上沿。取两者正中。
- 接入时机：init 阶段 `renpy.display.draw` 还是 None，字形缩放不对，所以挂在第一次交互开始时算；切换语言会把样式恢复成 init 备份，所以每次交互检查、不一致就写回并 `style.rebuild()`。

## 日志 WARNING 的含义
- 「最坏字形的墨迹与相邻行重叠 N 像素」：行距不够大，高字形（「」、dakuten）和下伸字形（g/y/j、逗号）在极端组合下会少切或多露 1–N 像素；
  已按常规汉字/假名取值，一般看不出。想彻底避免就加大行距 N 像素（原版行距就是这样的，则保持，接受）。
- 「连常规汉字/假名的两行墨迹也重叠」：没有任何 split 能同时满足，取折中；必须加大行距。

## 自检
`scripts/selfcheck/selfcheck.py` 的 `line-split`：对白样式（含父样式链）有 outlines 或负 `line_spacing`，却没接 `auto_line_overlap_split`，也没写 `## port-check: line-overlap ok`，就 WARN。
