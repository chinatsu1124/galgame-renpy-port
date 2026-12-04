## port-check: dev-only
## 通用验收爬行器的桩（安装：python install_accept.py <工程目录…>；不要手工拷，安装器会填实现目录并检查发行包排除）。
## 只在环境变量 PORT_ACCEPT=1 时生效，否则什么都不做。实现在 port_accept_impl.py（普通 Python 模块，
## 不在 store 里 → 爬行器状态不会进回滚日志 / 存档）。不进发行包：工程的 build.classify 必须把本文件的 .rpy 和 .rpyc 都排除
## （install_accept.py 会检查，没排除就拒装）。用法与输出见同目录 README.md。

python early:
    import os as _port_accept_os
    import sys as _port_accept_sys
    _port_accept_mod = None
    if _port_accept_os.environ.get("PORT_ACCEPT") == "1":
        _port_accept_dir = _port_accept_os.environ.get("PORT_ACCEPT_IMPL") or r"@IMPL_DIR@"
        if _port_accept_dir not in _port_accept_sys.path:
            _port_accept_sys.path.insert(0, _port_accept_dir)
        import port_accept_impl as _port_accept_mod
        _port_accept_mod.early()

init 999 python:
    if _port_accept_mod is not None:
        _port_accept_mod.install()
