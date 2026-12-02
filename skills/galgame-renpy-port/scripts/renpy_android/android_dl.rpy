## 安卓素材包下载界面（通用模板；逻辑在同目录 android_dl.py，接入步骤见 README.md）。
## 只在安卓、且 APK 里带 android_packs.json（android_packs.py 生成）时生效；其它平台 adl_ready 恒为 True。
## 各作要做的接入（见 README.md）：
##   label splashscreen 第一句：    if not adl_ready: jump adl_download
##   label main_menu 第一句：       同上（防御）
##   screen main_menu：             未就绪时不构造原版标题（SDK 在 splash 前会预测标题界面）
##                                  模板在未就绪时自动关掉 main_menu 的预测（见文件末尾 init 999），原版标题可以不改
##                                  （标题里用 SetScreenVariable 的，包一层 use 会失灵：use 的画面有自己的作用域）
## 文案只给简中 + 英文（下载发生在进入游戏之前，用系统语言判断），按需改。

init -999 python:
    import os as _adl_os, json as _adl_json, time as _adl_time
    import android_dl as _adl

    adl_mgr = None
    adl_ready = True
    adl_err = ""          # 主线程里的 I/O 错误（建目录、写选择），显示在下载页

    def _adl_lang_default():
        try:
            import locale
            loc = (renpy.game.preferences.language or "") + " " + str(locale.getdefaultlocale()[0] or "")
        except Exception:
            loc = renpy.game.preferences.language or ""
        loc = loc.lower()
        if "tw" in loc or "hk" in loc or "hant" in loc or "tchinese" in loc:
            return "tw"
        if "zh" in loc or "chinese" in loc or "schinese" in loc:
            return "cn"
        if "en" in loc or "english" in loc:
            return "en"
        return "jp"

    def _adl_init():
        global adl_mgr, adl_ready
        ## 桌面测试：ADL_SIMULATE=<假 ANDROID_PUBLIC 目录>、ADL_SIMULATE_MANIFEST=<清单路径>
        ## （只测下载界面 / 下载 / 重启流程，桌面不会挂载外部 .rpa）
        sim = _adl_os.environ.get("ADL_SIMULATE")
        if not renpy.android and not sim:
            return
        try:
            if sim:
                pub = sim
                with open(_adl_os.environ["ADL_SIMULATE_MANIFEST"], "rb") as f:
                    manifest = _adl_json.loads(f.read().decode("utf-8"))
            else:
                with renpy.loader.load("android_packs.json", tl=False) as f:
                    manifest = _adl_json.loads(f.read().decode("utf-8"))
                pub = _adl_os.environ.get("ANDROID_PUBLIC")
        except Exception:
            return          # 完整 APK（没拆素材）
        if not pub:
            return
        adl_mgr = _adl.Manager(manifest, pub)
        langs = adl_mgr.load_selected(_adl_lang_default())
        adl_ready = adl_mgr.ready(langs)

    _adl_init()

    def adl_start():
        ## 下载器实例放在模块里（_adl.CURRENT），不进 store：安卓切后台会自动存档，线程锁不能 pickle
        global adl_err
        langs = store.adl_langs
        d = _adl.CURRENT
        if d is not None and d.busy():
            if set(d.langs) == set(langs):
                return
            d.pause()
            d.thread.join()             # 换了可选包：旧线程停稳再开新的，避免两个线程写同一个文件
        try:
            _adl_os.makedirs(adl_mgr.dl, exist_ok=True)
            adl_mgr.save_selected(langs)
        except Exception as e:
            adl_err = "无法写入存储（%s）" % e
            return
        adl_err = ""
        if d is None or set(d.langs) != set(langs):
            d = _adl.CURRENT = _adl.Downloader(adl_mgr, langs, mirror=d.mirror if d else 0)
        d.start()

    def adl_toggle_lang(lg):
        s = set(store.adl_langs)
        s ^= set([lg])
        store.adl_langs = sorted(s)

    def adl_eta_text(sec):
        if sec is None:
            return "—"
        sec = int(sec)
        if sec >= 3600:
            return "%d 小时 %d 分" % (sec // 3600, sec % 3600 // 60)
        if sec >= 60:
            return "%d 分 %d 秒" % (sec // 60, sec % 60)
        return "%d 秒" % sec

    ADL_LANG_NAME = {"cn": "简体中文", "tw": "繁體中文", "en": "English", "jp": "日本語"}

    ## 测试用：ADL_AUTOSTART=1 进下载页就开始；ADL_SHOTS=<目录> 每 2 秒截一张下载页（最多 12 张）
    _adl_shot = [0, 0.0]

    def _adl_shots():
        d = _adl_os.environ.get("ADL_SHOTS")
        if not d or not renpy.get_screen("adl_screen") or _adl_shot[0] >= 12:
            return
        now = _adl_time.time()
        if now - _adl_shot[1] >= 2.0:
            _adl_shot[1] = now
            _adl_shot[0] += 1
            renpy.screenshot(_adl_os.path.join(d, "adl_%02d.png" % _adl_shot[0]))

    config.periodic_callbacks.append(_adl_shots)

## 未就绪时关掉标题画面的预测：SDK 在 _start 里 start_predict_screen("main_menu")，会执行标题画面的代码并预读它的图片。
## 预测出错 SDK 会吞掉，但未就绪时本来就不该碰原版界面 / 素材。这样各作的 screen main_menu 不用改成
## 「if adl_ready: use 原标题」——标题里用 SetScreenVariable / ScreenVariableValue 的，包进 use 之后改的是外层画面的变量，按钮会失灵。
## 防御：SDK 的 _main_menu_screen（先 call before_main_menu、再进 label main_menu / 标题画面）也改道到下载页，
## 没写 before_main_menu / label main_menu 的作品不用为此新增标签（跳过片头时兜底）。
init 999 python:
    if not adl_ready:
        for _adl_scr in renpy.display.screen.screens_by_name.get("main_menu", {}).values():
            _adl_scr.predict = False
        config.label_overrides["_main_menu_screen"] = "adl_download"

default adl_langs = []

label adl_download:
    $ adl_langs = sorted(adl_mgr.load_selected(_adl_lang_default()))
    python:
        try:
            _adl_os.makedirs(adl_mgr.base, exist_ok=True)       # 下一轮启动 Ren'Py 才会把它加进 searchpath
        except Exception as e:
            adl_err = "无法创建素材目录 %s（%s）" % (adl_mgr.base, e)
    if _adl_os.environ.get("ADL_AUTOSTART"):
        $ adl_start()
    call screen adl_screen
    $ renpy.utter_restart()

style adl_text is default:
    size 30
    color "#f1ebe3"
style adl_small is adl_text:
    size 24
    color "#c9c1b6"
style adl_button is default:
    padding (28, 14)
    background Solid("#c9354d")
    hover_background Solid("#e0485f")
    insensitive_background Solid("#5a4f55")
style adl_button_text is adl_text:
    size 30
style adl_choice is adl_button:
    background Solid("#3a3036")
    hover_background Solid("#51454c")
    selected_background Solid("#d8b26e")
    selected_hover_background Solid("#e6c487")
style adl_choice_text is adl_button_text:
    selected_color "#16111a"
style adl_ghost is adl_button:
    background Solid("#3a3036")
    hover_background Solid("#51454c")

screen adl_screen():
    modal True
    default metered = _adl.network_metered()
    $ d = _adl.CURRENT
    $ total, left = adl_mgr.need_bytes(set(adl_langs))
    $ free = adl_mgr.free_bytes()
    $ running = d is not None and d.status in ("running", "verifying")
    if d is not None and d.status == "done":
        timer 0.5 action Return()
    timer 0.25 repeat True action Function(renpy.restart_interaction)
    key "game_menu" action NullAction()
    key "rollback" action NullAction()        # 安卓返回键默认绑 rollback
    key "K_AC_BACK" action NullAction()

    add Solid("#16111a")
    if renpy.loadable("gui/android_dl_bg.jpg"):
        add "gui/android_dl_bg.jpg" fit "cover" alpha 0.18
        add Solid("#16111acc")

    vbox:
        xalign 0.5 yalign 0.45
        xsize min(1500, config.screen_width - 96)      # 720p 的作品也不出屏
        spacing 26
        text "首次运行需要下载游戏素材" style "adl_text" size 52 xalign 0.5
        text "First launch: the game's images, voices and movies need to be downloaded." style "adl_small" xalign 0.5

        if d is None or d.status in ("idle", "nospace", "error", "paused"):
            frame:
                background Solid("#00000066")
                padding (36, 28)
                xfill True
                vbox:
                    spacing 14
                    text "需要下载：%s（已下载的部分会接着下）" % _adl.human(left) style "adl_text" substitute False
                    text "手机可用空间：%s" % (_adl.human(free) if free is not None else "未知") style "adl_small" substitute False
                    if metered:
                        text "当前是移动数据网络，下载会消耗约 %s 流量，建议连接 Wi-Fi。" % _adl.human(left) style "adl_text" color "#e8a33d" substitute False
                    else:
                        text "建议连接 Wi-Fi；下载时请让游戏保持在前台，中途退出下次打开会接着下。" style "adl_small"
                    if adl_mgr.optional_langs():
                        $ _opt = [p.size for p in adl_mgr.packs if p.optional]
                        text "片头 / 片尾动画的语言版本（不选则播放日文原版，约 %s / 种）：" % _adl.human(sum(_opt) // max(1, len(adl_mgr.optional_langs()))) style "adl_small" substitute False
                        hbox:
                            spacing 18
                            for lg in adl_mgr.optional_langs():
                                textbutton ADL_LANG_NAME.get(lg, lg):
                                    style "adl_choice" text_style "adl_choice_text"
                                    selected (lg in adl_langs)
                                    action Function(adl_toggle_lang, lg)
            if adl_err:
                text adl_err style "adl_text" color "#e8a33d" substitute False
            elif d is not None and d.message:
                text d.message style "adl_text" color "#e8a33d" substitute False
            hbox:
                xalign 0.5 spacing 40
                textbutton ("继续下载" if d is not None else "开始下载"):
                    style "adl_button" text_style "adl_button_text"
                    action Function(adl_start)
                if len(adl_mgr.mirrors) > 1 and d is not None:
                    textbutton "换一条线路":
                        style "adl_ghost" text_style "adl_button_text"
                        action [Function(d.switch_mirror), Function(adl_start)]
                textbutton "退出":
                    style "adl_ghost" text_style "adl_button_text"
                    action Quit(confirm=False)
        else:
            $ frac = (float(d.got) / d.total) if d.total else 1.0
            bar value StaticValue(frac, 1.0) xfill True ysize 28 left_bar Solid("#d8b26e") right_bar Solid("#3a3036")
            text "%s / %s（%d%%）" % (_adl.human(d.got), _adl.human(d.total), int(frac * 100)) style "adl_text" xalign 0.5 substitute False
            if d.status == "verifying":
                text "正在校验第 %d / %d 个素材包…" % (d.index, d.count) style "adl_small" xalign 0.5 substitute False
            else:
                text "第 %d / %d 个素材包 · %s/s · 剩余约 %s · 线路 %s" % (d.index, d.count, _adl.human(d.speed()).replace(" ", ""), adl_eta_text(d.eta()), d.mirror_name()) style "adl_small" xalign 0.5 substitute False
            if d.message:
                text d.message style "adl_small" color "#e8a33d" xalign 0.5 substitute False
            text "请保持游戏在前台、不要锁屏；中途退出，下次打开会接着下载。" style "adl_small" xalign 0.5
            hbox:
                xalign 0.5 spacing 40
                textbutton "暂停":
                    style "adl_ghost" text_style "adl_button_text"
                    action Function(d.pause)
                if len(adl_mgr.mirrors) > 1:
                    textbutton "换一条线路":
                        style "adl_ghost" text_style "adl_button_text"
                        action Function(d.switch_mirror)
