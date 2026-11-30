# -*- coding: utf-8 -*-
"""KiriKiri（KAGEX / KAGEnvironment）立绘状态：原版 system/standimage.tjs（StandImage）的选图规则。

放进 game/ 当普通模块用（运行时 import），静态素材检查也 import 同一份，纯 Python、无 Ren'Py 依赖。
状态是普通 dict：{"base", "dress", "pose", "face"}（可存档）。每次 redraw：
  同一个 .stand 文件 → 在旧状态上 apply(opts)；换文件 / 新建 → new_state() 再 apply(opts)。
数据 fg 是转换脚本从 .stand / <基图>_info.txt / 图层表生成的 json：chars[角色]["poses"]（.stand 里基图的顺序）、bases[基图]["dress"][服装][姿势] = 身体图层、
"fgname"（部件 → 图层，按 info 文件顺序）、"fgalias"、"facegroup"（部位组前缀，按顺序）。
info 文件里没有 face 行（faceList 为空），默认表情 = 各部位组的第一项。
服装名转换（imagedressmap.txt，checkOptions）这里没做，用到的作品要在 apply 之前转。
原版把名字转小写比较；剧本与数据大小写不一致的作品要统一成小写键。
"""

_groups = {}


def groups(b):
    """基图 → (部件名 → 部位组下标, 各组第一项)。归组规则同 standinformation.tjs：最后一个能当前缀的组。"""
    g = _groups.get(b["key"])
    if g is None:
        fgs = b.get("facegroup") or []
        fgno, dflt = {}, [None] * len(fgs)
        for name in b["fgname"]:
            n = -1
            for i, pre in enumerate(fgs):
                if name.startswith(pre):
                    n = i
            if n >= 0:
                fgno[name] = n
                if dflt[n] is None:
                    dflt[n] = name
        g = _groups[b["key"]] = (fgno, dflt)
    return g


def _bases(fg, char):
    return [p["base"] for p in fg["chars"][char]["poses"]]


def _pose_map(fg, char, dress):
    """currentPoseNameMap：该服装下姿势 → 第一个含它的基图。"""
    m = {}
    for bn in _bases(fg, char):
        for p in fg["bases"][bn]["dress"].get(dress, {}):
            m.setdefault(p, bn)
    return m


def _face_map(fg, char, dress):
    """currentFaceNameMap：该服装下部件 / 别名 → 第一个含它的基图。"""
    m = {}
    for bn in _bases(fg, char):
        b = fg["bases"][bn]
        if dress in b["dress"]:
            fgno = groups(b)[0]
            for n in b["fgname"]:
                if n in fgno:
                    m.setdefault(n, bn)
            for n in b["fgalias"]:
                m.setdefault(n, bn)
    return m


def _valid_face(b, part):
    return part in groups(b)[0] or part in b["fgalias"]


def _fixed_face(b, face, part):
    """getFixedFaceName：把部件 / 别名写进当前表情对应的组位置。"""
    fgno = groups(b)[0]
    if part in fgno:
        sets = [part]
    elif part in b["fgalias"]:
        sets = [p for p in b["fgalias"][part] if p in fgno]
    else:
        return part
    lst = face.split(":") if face and ":" in face else []
    for p in sets:
        i = fgno[p]
        while len(lst) <= i:
            lst.append("")
        lst[i] = p
    return ":".join(lst)


def _check_pose_face(fg, char, s):
    B = fg["bases"]
    b = B[s["base"]]
    dm = b["dress"].get(s["dress"])
    if dm is None:                      # 原版这里抛异常；不会发生（setDress 保证基图有该服装）
        return
    pose = s["pose"]
    if pose is not None and pose not in dm:
        nb = _pose_map(fg, char, s["dress"]).get(pose)
        if nb is not None and s["dress"] in B[nb]["dress"]:
            s["base"] = nb
            b = B[nb]
            dm = b["dress"][s["dress"]]
    if pose is None or pose not in dm:
        s["pose"] = next(iter(dm), None)
    fgno, dflt = groups(b)
    face = s["face"]
    if face is not None and ":" in face:
        lst = face.split(":")[:len(dflt)]
        s["face"] = ":".join(p if (p and fgno.get(p) == i) else (dflt[i] or "") for i, p in enumerate(lst))
    else:                               # 空、或不是完整表情（faceMap 为空）→ 各组第一项
        s["face"] = ":".join(d or "" for d in dflt) if dflt else None


def _set_dress(fg, char, s, dress):
    if dress == s["dress"]:
        return
    first = next((bn for bn in _bases(fg, char) if dress in fg["bases"][bn]["dress"]), None)
    if first is None:
        return                          # 原版：error（服装不存在），不变
    s["dress"] = dress
    if s["base"] is None or dress not in fg["bases"][s["base"]]["dress"]:
        s["base"] = first
    _check_pose_face(fg, char, s)


def _set_pose(fg, char, s, pose):
    if pose == s["pose"]:
        return
    pm = _pose_map(fg, char, s["dress"])
    if pose not in pm:
        return                          # 原版：error，不变
    if pose not in fg["bases"][s["base"]]["dress"][s["dress"]]:
        s["base"] = pm[pose]
    s["pose"] = pose
    _check_pose_face(fg, char, s)


def _set_face(fg, char, s, part):
    if part == "" or part == s["face"]:
        return
    fm = _face_map(fg, char, s["dress"])
    if part not in fm:
        return                          # 原版：error（服装下没有这个表情），不变
    B = fg["bases"]
    if not _valid_face(B[s["base"]], part):
        s["base"] = fm[part]            # 部件只在别的基图：切过去（姿势不在新基图就重选）
        dm = B[s["base"]]["dress"].get(s["dress"])
        if dm is not None and s["pose"] not in dm:
            s["pose"] = None
    s["face"] = _fixed_face(B[s["base"]], s["face"], part)
    _check_pose_face(fg, char, s)


def new_state(fg, char):
    """StandImage 构造：setDress(第一套服装)。角色不存在返回 None。"""
    c = fg["chars"].get(char)
    if not c or not c["poses"]:
        return None
    s = {"base": None, "dress": None, "pose": None, "face": None}
    for bn in _bases(fg, char):
        d = fg["bases"][bn]["dress"]
        if d:
            _set_dress(fg, char, s, next(iter(d)))
            break
    return s


def apply(fg, char, s, opts):
    """setOptions：dress → pose → diff → face（含 ':' 时逐段 setFace，空段跳过）。返回新状态（不改原 dict）。"""
    if s is None:
        return None
    s = dict(s)
    o = opts or {}
    if o.get("dress") is not None:
        _set_dress(fg, char, s, o["dress"])
    if o.get("pose") is not None:
        _set_pose(fg, char, s, o["pose"])
    if o.get("diff") is not None:
        _set_pose(fg, char, s, o["diff"])
    f = o.get("face")
    if f is not None:
        if ":" in f:
            for p in f.split(":"):
                if p:
                    _set_face(fg, char, s, p)
        else:
            _set_face(fg, char, s, f)
    return s


def redraw(fg, char, old_file, old_state, new_file, opts):
    """一次 redraw 之后的状态：同文件在旧状态上改，否则新建。"""
    if new_file == old_file and old_state is not None:
        return apply(fg, char, old_state, opts)
    return apply(fg, char, new_state(fg, char), opts)
