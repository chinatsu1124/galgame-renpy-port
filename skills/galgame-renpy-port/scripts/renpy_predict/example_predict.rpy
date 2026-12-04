## example_predict.rpy —— port_predict 的最小示例（虚构的运行时，只演示接法）
##
## 假设某个工程的剧本由生成器写成这样（画面全靠运行时函数，没有原生 show / scene）：
##
##     $ demo_stage({"bg": "street_day", "chara": {"left": ["girl_a", "smile"]}})
##     "台词……"
##     $ demo_face("left", "angry")
##     "台词……"
##
## 运行时自己有「名字 → 文件」的函数 demo_bg_file / demo_chara_file，显示时用 im.Image(路径)。
## 预测要做的只是：把剧本里的字面量参数交给同一套函数，返回同样构造的 displayable（或路径字符串，≡ im.Image(路径)）。
## 换作品时：把 demo_* 换成运行时里真实的函数名和选图逻辑；删掉本文件里「虚构运行时」那一段。

## ---- 虚构的运行时（真实工程里这部分本来就有，不需要写） ----
init -10 python:

    def demo_bg_file(name):
        return "images/bg/%s.png" % name

    def demo_chara_file(who, face):
        return "images/chara/%s_%s.png" % (who, face)

    def demo_stage(d):
        if "bg" in d:
            renpy.show("demo_bg", what=im.Image(demo_bg_file(d["bg"])))
        for slot, (who, face) in d.get("chara", {}).items():
            store.demo_slots[slot] = [who, face]
            renpy.show("demo_" + slot, what=im.Image(demo_chara_file(who, face)))

    def demo_face(slot, face):
        who = store.demo_slots[slot][0]
        store.demo_slots[slot] = [who, face]
        renpy.show("demo_" + slot, what=im.Image(demo_chara_file(who, face)))

## 运行时状态：每个立绘槽现在是谁、什么表情（真实工程里由运行时维护，存档时一起保存）
default demo_slots = {}

## ---- 预测：这一段才是每个工程要写的 ----
init python:

    def _demo_pred_stage(args, kwargs):
        d = args[0] if args else port_predict.UNKNOWN
        if not isinstance(d, dict):                     # 参数里有变量、解析不了 → 整条不预测
            return []
        out = []
        bg = d.get("bg")
        if isinstance(bg, str):
            out.append(demo_bg_file(bg))                # 返回路径字符串 = im.Image(路径)，和运行时同一个缓存键
        chara = d.get("chara")
        if isinstance(chara, dict):
            ## 增量状态记进 port_predict.sim（每轮预测开始时清空），后面的 demo_face 才知道这个槽是谁
            slots = port_predict.sim.setdefault("slots", dict((k, list(v)) for k, v in demo_slots.items()))
            for slot, v in chara.items():
                if isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v):
                    slots[slot] = list(v)
                    out.append(demo_chara_file(v[0], v[1]))
        return out

    def _demo_pred_face(args, kwargs):
        if len(args) < 2 or not all(isinstance(x, str) for x in args[:2]):
            return []
        slot, face = args[0], args[1]
        slots = port_predict.sim.setdefault("slots", dict((k, list(v)) for k, v in demo_slots.items()))
        cur = slots.get(slot)
        if not cur:
            return []                                   # 不知道槽里是谁：猜错只是白预测，宁可不预测
        cur[1] = face
        return [demo_chara_file(cur[0], face)]

    port_predict.register("demo_stage", _demo_pred_stage)
    port_predict.register("demo_face", _demo_pred_face)
