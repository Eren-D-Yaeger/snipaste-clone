"""System-wide hotkeys (F1 snip, F3 pin) through the Windows API.

A registered hotkey is delivered as WM_HOTKEY to a window, so the app creates a
tiny message-only window and lets Qt's event loop dispatch its messages. (A
hotkey registered with no window posts to the thread queue, which Qt does not
hand to native event filters.)
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

WM_HOTKEY = 0x0312
WM_DESTROY = 0x0002
HWND_MESSAGE = wintypes.HWND(-3)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

VK = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73,
    "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77,
    "F9": 0x78, "F10": 0x79, "PRINT": 0x2C,
}

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt_x", wintypes.LONG),
        ("pt_y", wintypes.LONG),
        ("lPrivate", wintypes.DWORD),
    ]


def label_for(name: str, modifiers: int) -> str:
    parts = []
    if modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if modifiers & MOD_ALT:
        parts.append("Alt")
    if modifiers & MOD_SHIFT:
        parts.append("Shift")
    parts.append("PrtSc" if name == "PRINT" else name)
    return "+".join(parts)


class GlobalHotkeys(QObject):
    triggered = Signal(str)

    def __init__(self):
        super().__init__()
        self._ids: dict[int, str] = {}
        self._next = 0xB100
        self._hwnd = None
        self._wndproc = None
        self.available = False
        try:
            self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._create_sink()
            self.available = self._hwnd is not None
        except Exception:
            self.available = False

    # ------------------------------------------------------------------
    def _create_sink(self) -> None:
        u = self.user32
        k = self.kernel32
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u.DefWindowProcW.restype = LRESULT
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self._wndproc = WNDPROC(self._on_message)
        hinst = k.GetModuleHandleW(None)
        cls = WNDCLASSW()
        cls.lpfnWndProc = self._wndproc
        cls.hInstance = hinst
        cls.lpszClassName = "SnipCloneHotkeySink"
        try:
            u.RegisterClassW(ctypes.byref(cls))
        except Exception:
            pass
        self._class_name = cls.lpszClassName
        self._hwnd = u.CreateWindowExW(0, self._class_name, "", 0, 0, 0, 0, 0,
                                       HWND_MESSAGE, None, hinst, None)
        if not self._hwnd:
            self._hwnd = None

    def _on_message(self, hwnd, msg, wparam, lparam):
        if msg == WM_HOTKEY:
            action = self._ids.get(int(wparam))
            if action:
                self.triggered.emit(action)
        return self.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------------
    def register(self, name: str, modifiers: int = 0, action: str | None = None) -> bool:
        if not self.available or name not in VK or self._hwnd is None:
            return False
        hotkey_id = self._next
        self._next += 1
        ok = bool(self.user32.RegisterHotKey(self._hwnd, hotkey_id,
                                             modifiers | MOD_NOREPEAT, VK[name]))
        if ok:
            self._ids[hotkey_id] = action or name
        return ok

    def unregister_all(self) -> None:
        if self._hwnd is None:
            return
        for hotkey_id in list(self._ids):
            try:
                self.user32.UnregisterHotKey(self._hwnd, hotkey_id)
            except Exception:
                pass
        self._ids.clear()
