#!/usr/bin/env python3
"""Entis Cotopha：cotopha_decompiler 伪汇编 → 场景 IR。

输入 = `cotopha_decompiler --export` 的输出目录（每函数一个 .cos，Linux 版是 UTF-32LE，Windows 版 UTF-16LE；第一行 `Function 名(`）。
反编译器：andreili 的 cotopha_decompiler（Qt core，需自行编译）。

伪汇编是栈机：`PUSH_VAL String "x"` / `PUSH_VAL Integer 5i` / `PUSH_OBJ  n`（局部变量）压栈，`CALL 名` 消耗「本语句」压入的全部值
（语句以 NOP / 标号 / 跳转为界），`== / or / and / ! …` 二元/一元运算，`JUMP_OK L` = 栈顶为假时跳到 L（实测：
`IsRecollectMode` 为真时走 EXIT、`ChkSelect(1)` 为假时跳到第 2 个分支），`JUMP L` 无条件。

IR（每个场景函数一个 list）：
  ["call", 名, [参数...]]        普通命令（参数 = str / int）
  ["label", "l_37"]
  ["jump", "l_37"]
  ["jump_if_not", "l_37", 表达式]  表达式 = ["call", 名, 参数] / ["const", v] / ["op", 运算符, a, b] / ["not", a]
  ["select", [[文本, 值], ...]]     AddSelect… + StartSelect 合并
  ["return"]
去掉的样板：Hitret / StartSelect 之后的「返回值 30/20 → EXIT_SCENARIO，40 → Return」检查（读档 / 退出用，Ren'Py 不需要）。

    python3 cosasm.py <decomp_dir> <out.json> [场景函数名前缀，默认 sc00_]
"""
import glob, json, os, re, sys

BOILER = re.compile(
    r"\tPUSH_OBJ  1\n\tPUSH_VAL Integer 30i\n\t==\n\tPUSH_OBJ  1\n\tPUSH_VAL Integer 20i\n\t==\n\tor\n\tJUMP_OK (\S+)\n"
    r"\tPUSH_VAL String \"EXIT_SCENARIO\"\n\tCALL Change\n\tNOP\n\tPUSH_VAL Integer 0i\n\tReturn\n\tJUMP (\S+)\n"
    r"@\1:\n\tPUSH_OBJ  1\n\tPUSH_VAL Integer 40i\n\t==\n\tJUMP_OK \2\n\tPUSH_VAL Integer 0i\n\tReturn\n@\2:\n")
BINOPS = {"==", "!=", "<", ">", "<=", ">=", "or", "and", "+", "-", "*", "/", "%", "&", "|"}


def load_dir(d):
    out = {}
    for f in glob.glob(os.path.join(d, "*.cos")):
        b = open(f, "rb").read()
        t = b.decode("utf-32-le") if b[1:4] == b"\0\0\0" else b.decode("utf-16-le")
        m = re.match(r"Function (\S+?)\(", t)
        if m:
            out[m.group(1)] = t.replace("\r\n", "\n")
    return out


def parse_val(s):
    m = re.match(r'String "(.*)"$', s, re.S)
    if m:
        return m.group(1).replace("\\\"", "\"")
    m = re.match(r"Integer (-?\d+)i$", s)
    if m:
        return int(m.group(1))
    m = re.match(r"Real (\S+)$", s)
    if m:
        return float(m.group(1))
    raise ValueError("unknown PUSH_VAL " + s)


def parse_func(text):
    text, nb = BOILER.subn(r"@\2:\n", text)       # 第二个标号可能被别处跳转引用，保留
    lines = text.split("\n")[1:]
    ir, stack, pending_select = [], [], []
    unknown = []

    def flush_stack():
        # 语句边界：残留在栈上的值（如 Return 的 0）丢掉
        stack.clear()

    for raw in lines:
        s = raw.strip()
        if not s or s == "EndFunc" or s.startswith("@@") or s == "Return this":
            continue
        if s.startswith("@"):
            flush_stack()
            ir.append(["label", s[1:].rstrip(":").lstrip("_")])
            continue
        op, _, arg = s.partition(" ")
        arg = arg.strip()
        if op == "PUSH_VAL":
            stack.append(["const", parse_val(arg)])
        elif op == "PUSH_OBJ":
            stack.append(["obj", int(arg)])
        elif op in BINOPS:
            b = stack.pop() if stack else ["const", None]
            a = stack.pop() if stack else ["const", None]
            stack.append(["op", op, a, b])
        elif op == "!":
            stack.append(["not", stack.pop()])
        elif op in ("CALL", "CALL_METHOD"):
            args = [x for x in stack if x[0] != "obj"]   # PUSH_OBJ 1 = 接收返回值的局部变量 / 对象引用，不是参数
            vals = [x[1] if x[0] == "const" else x for x in args]
            stack.clear()
            name = arg if op == "CALL" else "method:" + arg
            stack.append(["call", name, vals])
        elif op == "POP":                     # `POP =`：把调用结果存进局部变量 → 只保留调用本身
            if stack and stack[-1][0] == "call":
                c = stack.pop()
                if c[1] == "StartSelect":
                    ir.append(["select", pending_select]); pending_select = []
                else:
                    ir.append(["call", c[1], c[2]])
            stack.clear()
        elif op == "NOP":
            if stack and stack[-1][0] == "call":
                c = stack.pop()
                if c[1] == "AddSelect":
                    pending_select.append(c[2])
                else:
                    ir.append(["call", c[1], c[2]])
            flush_stack()
        elif op == "JUMP_OK":
            cond = stack.pop() if stack else ["const", None]
            ir.append(["jump_if_not", arg.lstrip("_"), cond])
            flush_stack()
        elif op == "JUMP":
            ir.append(["jump", arg.lstrip("_")])
            flush_stack()
        elif op == "Return":
            ir.append(["return"])
            flush_stack()
        else:
            unknown.append(s)
    return ir, nb, unknown


def main(d, out, prefix="sc00_"):
    funcs = load_dir(d)
    scenes, stats, unk = {}, {"functions": len(funcs), "boiler": 0}, []
    for name in sorted(funcs):
        if not name.startswith(prefix):
            continue
        ir, nb, u = parse_func(funcs[name])
        scenes[name] = ir
        stats["boiler"] += nb
        unk += [(name, x) for x in u]
    stats["scenes"] = len(scenes)
    stats["unknown"] = len(unk)
    json.dump({"stats": stats, "scenes": scenes}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(json.dumps(stats, ensure_ascii=False))
    for x in unk[:20]:
        print("  unknown:", x)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *sys.argv[3:4])
