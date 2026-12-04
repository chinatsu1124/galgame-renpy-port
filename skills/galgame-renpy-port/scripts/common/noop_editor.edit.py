## 冒烟 / 闸门用的「什么都不做」的编辑器（RENPY_EDIT_PY 指向它；同目录 gl_run.py 和 renpy_accept/port_gate.py 自动设置）。
## 不设的话，脚本解析错误或启动期异常时 Ren'Py 会 os.startfile(errors.txt / traceback.txt)，在用户桌面上弹记事本。
import renpy


class Editor(renpy.editor.Editor):
    def begin(self, new_window=False, **kwargs):
        pass

    def end(self, **kwargs):
        pass

    def open(self, filename, line=None, **kwargs):
        pass
