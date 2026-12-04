r"""把验收爬行器的截图拼成一张总览图（contact sheet）。需要 Pillow；中文字体按 CONTACT_SHEET_FONT → 系统常见中文字体的顺序找。

    python contact_sheet.py <爬行输出目录> [--out 文件.jpg] [--cols 5] [--cell 384]

读 <目录>/accept_report.json 的 steps：每个带截图的步骤一格，按截图编号排序；每格下方两行字：
    第 1 行  #序号 阶段 screen 名
    第 2 行  动作 → 结果（以及控件文字）
格子边框 / 字条颜色：红 = FAIL（或该截图属于 stuck_* / no_title / noop_* 等失败现场），橙 = 警告类结果
（noop / dead / unreachable / uncertain / 只能右键或 Esc 离开），绿 = 正常。
顶部标题条：工程名、变体（desktop / touch）、PASS / FAIL、FAIL 与 WARN 条数。默认输出 <目录>/contact_sheet.jpg。
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

RED, ORANGE, GREEN, GREY = (220, 40, 40), (235, 140, 20), (40, 160, 70), (90, 90, 90)
FAIL_TAGS = ("stuck_", "no_title", "noop_", "no_start", "ingame_nomenu", "roundtrip_mismatch", "stuck_game")
WARN_OUT = {"noop", "dead", "unreachable", "uncertain", "quit"}


def font(size):
    for f in ([os.environ["CONTACT_SHEET_FONT"]] if os.environ.get("CONTACT_SHEET_FONT") else []) + [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyh.ttf", r"C:\Windows\Fonts\simhei.ttf",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                pass
    return ImageFont.load_default()


def fit(draw, text, fnt, width):
    if draw.textlength(text, font=fnt) <= width:
        return text
    while text and draw.textlength(text + "…", font=fnt) > width:
        text = text[:-1]
    return text + "…"


def classify(step, shot):
    if step.get("outcome") == "FAIL" or any(shot.split("_", 1)[-1].startswith(t) for t in FAIL_TAGS):
        return RED
    if step.get("outcome") in WARN_OUT or step.get("action") in ("rclick", "esc") and step.get("outcome") == "exit":
        return ORANGE
    return GREEN


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 1
    d = argv[0]
    out = os.path.join(d, "contact_sheet.jpg")
    cols, cw = 5, 384
    it = iter(argv[1:])
    for a in it:
        if a == "--out":
            out = next(it)
        elif a == "--cols":
            cols = int(next(it))
        elif a == "--cell":
            cw = int(next(it))
    with open(os.path.join(d, "accept_report.json"), encoding="utf-8") as f:
        rep = json.load(f)
    cells = {}
    for st in rep.get("steps", []):
        shot = st.get("shot")
        if not shot or shot in cells:
            continue
        p = os.path.join(d, "shots", shot)
        if os.path.exists(p):
            cells[shot] = st
    # 报告里没登记、但目录里有的截图（例如崩溃前最后一张）也放进来
    sd = os.path.join(d, "shots")
    for n in sorted(os.listdir(sd)) if os.path.isdir(sd) else []:
        if n.lower().endswith(".png") and n not in cells:
            cells[n] = {"i": "?", "phase": "", "action": "shot", "outcome": ""}
    names = sorted(cells)
    ch = cw * 9 // 16
    lab = 44
    pad = 6
    head = 64
    rows = max(1, (len(names) + cols - 1) // cols)
    W = cols * (cw + pad) + pad
    H = head + rows * (ch + lab + pad) + pad
    img = Image.new("RGB", (W, H), (24, 24, 28))
    dr = ImageDraw.Draw(img)
    f1, f2, fh = font(15), font(13), font(24)
    res = rep.get("result", "?")
    col = RED if res == "FAIL" else (GREEN if res == "PASS" else ORANGE)
    dr.rectangle([0, 0, W, head - 8], fill=(40, 40, 46))
    title = "%s  [%s]  %s   FAIL %d / WARN %d   截图 %d   点击 %s   用时 %ss" % (
        rep.get("project", "?"), rep.get("variant", "?"), res, len(rep.get("fails", [])), len(rep.get("warns", [])),
        len(names), rep.get("clicks", "?"), rep.get("elapsed", "?"))
    dr.text((pad + 4, 6), title, fill=col, font=fh)
    if rep.get("fails"):
        dr.text((pad + 4, 36), fit(dr, "首条 FAIL：" + rep["fails"][0], f2, W - 20), fill=RED, font=f2)
    for k, n in enumerate(names):
        st = cells[n]
        r, c = divmod(k, cols)
        x = pad + c * (cw + pad)
        y = head + r * (ch + lab + pad)
        color = classify(st, n)
        try:
            im = Image.open(os.path.join(sd, n)).convert("RGB")
            im.thumbnail((cw, ch))
            img.paste(im, (x + (cw - im.width) // 2, y + (ch - im.height) // 2))
        except Exception:
            dr.text((x + 8, y + 8), "（截图打不开）", fill=RED, font=f1)
        dr.rectangle([x - 1, y - 1, x + cw, y + ch], outline=color, width=3)
        dr.rectangle([x - 1, y + ch, x + cw, y + ch + lab - 2], fill=(36, 36, 40))
        scr = ",".join(st.get("screens") or []) or n.split("_", 1)[-1].rsplit(".", 1)[0]
        l1 = "#%s %s %s" % (st.get("i", "?"), st.get("phase", ""), scr)
        ctl = st.get("control") or {}
        cl = (ctl.get("label") or "") if isinstance(ctl, dict) else str(ctl)
        l2 = "%s → %s%s" % (st.get("action", ""), st.get("outcome", ""), ("「%s」" % cl) if cl else "")
        if st.get("detail") and color != GREEN:
            l2 += " " + str(st["detail"])
        dr.text((x + 4, y + ch + 2), fit(dr, l1, f1, cw - 8), fill=(235, 235, 235), font=f1)
        dr.text((x + 4, y + ch + 22), fit(dr, l2, f2, cw - 8), fill=color, font=f2)
    img.save(out, quality=82)
    print("contact sheet:", out, "%dx%d" % img.size, "cells", len(names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
