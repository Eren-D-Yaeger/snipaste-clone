"""托盘图标在 explorer 重启后自动重建（监听 ``TaskbarCreated``）。

Windows 的外壳（explorer.exe）在启动或重启时会向所有顶层窗口广播一条动态
注册的消息 ``TaskbarCreated``（用 ``RegisterWindowMessageW`` 得到的 ID，每台
机器/每次开机可能不同）。托盘图标的登记属于外壳：explorer 一换进程，之前
``Shell_NotifyIcon`` 留下的记录就全部作废，图标再也回不来。程序必须在收到
这条广播后重新登记一次（在 Qt 里就是 ``hide()`` + ``show()``）。

写法照 ``app/vendor/screen_translator/hotkeys.py`` 里的 ``_HotkeyEventFilter``：
PySide6 6.11/6.12 的 ``nativeEventFilter`` 是 ``(eventType, message) -> (bool, int)``，
``message`` 可能是 int 也可能是 VoidPtr，统一按地址转成 ``MSG*``。
这里一律返回 ``(False, 0)``：只是旁听，不吞掉消息，Qt 自己的处理照旧。
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

log = logging.getLogger(__name__)

#: ``RegisterWindowMessageW("TaskbarCreated")`` 的结果（0 = 注册失败）
TASKBAR_CREATED = "TaskbarCreated"


class MSG(ctypes.Structure):
    """Win32 ``MSG``。64 位下 WPARAM/LPARAM 是 8 字节，用 wintypes 保证宽度。"""

    _fields_ = [
        ("hWnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


def register_taskbar_created() -> int:
    """拿到 ``TaskbarCreated`` 的消息 ID；取不到返回 0（非 Windows 也是 0）。"""
    try:
        msg_id = ctypes.windll.user32.RegisterWindowMessageW(TASKBAR_CREATED)
    except Exception:                      # noqa: BLE001 - 非 Windows / 调用失败
        log.debug("RegisterWindowMessageW(TaskbarCreated) 失败", exc_info=True)
        return 0
    return int(msg_id or 0)


def _msg_from_native(message) -> "MSG | None":
    """``nativeEventFilter`` 的 message 参数 → ``MSG``（PySide6 给 int 或 VoidPtr）。"""
    try:
        address = int(message)
    except (TypeError, ValueError):
        return None
    if not address:
        return None
    try:
        return ctypes.cast(address, ctypes.POINTER(MSG)).contents
    except (ValueError, ctypes.ArgumentError, OSError):
        return None


def _is_windows_message(event_type) -> bool:
    """只处理 Windows 平台消息（eventType 是 ``b"windows_generic_MSG"`` 之类）。"""
    try:
        raw = bytes(event_type)
    except Exception:                      # noqa: BLE001 - 不是 QByteArray 就当不是
        return False
    return raw.startswith(b"windows")


class TaskbarCreatedFilter(QAbstractNativeEventFilter):
    """收到 ``TaskbarCreated`` 就调回调，让调用方重建托盘图标。

    必须由调用方持有实例引用（``self.xxx = TaskbarCreatedFilter(...)``）：
    Qt 不接管所有权，Python 侧一被 GC，过滤器就静默失效。
    """

    def __init__(self, msg_id: int, callback=None) -> None:
        super().__init__()
        self._msg_id = int(msg_id or 0)
        self._callback = callback

    def nativeEventFilter(self, eventType, message):   # noqa: N802 - Qt 命名
        try:
            if not self._msg_id or self._callback is None:
                return False, 0
            if not _is_windows_message(eventType):
                return False, 0
            msg = _msg_from_native(message)
            if msg is None or int(msg.message) != self._msg_id:
                return False, 0
            self._callback()
        except Exception:                  # noqa: BLE001 - 过滤器里抛异常会炸事件循环
            log.warning("处理 TaskbarCreated 失败", exc_info=True)
        return False, 0
