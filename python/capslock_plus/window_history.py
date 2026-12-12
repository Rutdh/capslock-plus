"""Track foreground work windows for CapsLock + Tab on the Win32 message thread."""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from pathlib import PureWindowsPath

from .window_slots import WindowSlotError, WindowTarget, _process_image, focus_window, is_work_window, user32


EVENT_SYSTEM_FOREGROUND = 3
WINEVENT_SKIPOWNPROCESS = 2
WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
                                  wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
SHELL_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "XamlExplorerHostIslandWindow", "#32768"}
SHELL_APPS = {"startmenuexperiencehost.exe", "shellexperiencehost.exe", "searchhost.exe", "textinputhost.exe"}


def _work_target(hwnd: int | None) -> WindowTarget | None:
    if not hwnd or not is_work_window(hwnd):
        return None
    name = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, name, len(name))
    if name.value in SHELL_WINDOWS:
        return None
    target = WindowTarget.from_handle(hwnd)
    if target and name.value == "Windows.UI.Core.CoreWindow":
        if PureWindowsPath(_process_image(target.process_id) or "").name in SHELL_APPS:
            return None
    return target


class ForegroundHistory:
    def __init__(self) -> None:
        self._recent: list[WindowTarget] = []
        self._lock = threading.Lock()
        self._callback = WINEVENTPROC(self._on_foreground)
        self._hook: int | None = None

    def install(self) -> None:
        self._hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None,
                                            self._callback, 0, 0, WINEVENT_SKIPOWNPROCESS)
        if not self._hook:
            raise ctypes.WinError(ctypes.get_last_error())
        self._record(_work_target(user32.GetForegroundWindow()))

    def uninstall(self) -> None:
        if self._hook:
            user32.UnhookWinEvent(self._hook)
            self._hook = None

    def _record(self, target: WindowTarget | None) -> None:
        if target:
            with self._lock:
                self._recent = [target, *(w for w in self._recent if w.hwnd != target.hwnd)][:32]

    def _on_foreground(self, hook, event, hwnd, object_id, child_id, thread_id, timestamp) -> None:
        self._record(_work_target(hwnd))

    def activate_previous(self) -> None:
        current = user32.GetForegroundWindow()
        self._record(_work_target(current))
        with self._lock:
            recent = self._recent.copy()
        for window in recent:
            if window.hwnd != current and window.current() and _work_target(window.hwnd):
                focus_window(window)
                return
        raise WindowSlotError("还没有可切回的工作窗口。")
