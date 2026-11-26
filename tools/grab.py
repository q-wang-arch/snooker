"""验证辅助：截屏 + 列出指定进程的窗口矩形。不属于游戏本体。

用法：python tools/grab.py <pid,pid> <输出.png>
"""

import ctypes
import ctypes.wintypes as w
import sys

ctypes.windll.shcore.SetProcessDpiAwareness(2)

pids = {int(x) for x in sys.argv[1].split(",") if x.strip().isdigit()} if len(sys.argv) > 1 else set()
out = sys.argv[2] if len(sys.argv) > 2 else "_grab.png"
u = ctypes.windll.user32


@ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
def cb(hwnd, _):
    pid = w.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value in pids and u.IsWindowVisible(hwnd):
        r = w.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        print(f"pid={pid.value} rect=({r.left},{r.top},{r.right - r.left}x{r.bottom - r.top}) title={buf.value!r}")
    return True


u.EnumWindows(cb, 0)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
pm = app.primaryScreen().grabWindow(0)
pm.save(out)
print("saved", out, pm.size())
