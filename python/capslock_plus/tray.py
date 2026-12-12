"""Pure-stdlib Win32 system tray icon and popup menu via ctypes."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
from pathlib import Path
from typing import Callable

from .actions import SlotKey
from .win32_input import LRESULT, user32, kernel32

shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# ---------------------------------------------------------------------------
# Win32 Constants
# ---------------------------------------------------------------------------

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_APP_NOTIFY = WM_USER + 21

WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_NONE = 0x00000000
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
NIIF_ERROR = 0x00000003

MF_STRING = 0x00000000
MF_GRAYED = 0x00000001
MF_POPUP = 0x00000010
MF_CHECKED = 0x00000008
MF_SEPARATOR = 0x00000800

TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
IDI_APPLICATION = 32512

MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONWARNING = 0x00000030

# Menu command IDs
ID_TOGGLE_PAUSE = 1001
ID_RELOAD_CONFIG = 1002
ID_OPEN_CONFIG = 1003
ID_EXIT = 1004
ID_UNDO_BINDING = 1005


# ---------------------------------------------------------------------------
# Win32 Structures & Function Prototypes
# ---------------------------------------------------------------------------

WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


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


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM

user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.UnregisterClassW.restype = wintypes.BOOL

user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND

user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL

user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.DefWindowProcW.restype = LRESULT

user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None

user32.PostMessageW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.PostMessageW.restype = wintypes.BOOL

user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT

user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE,
    wintypes.LPCWSTR,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.LoadImageW.restype = wintypes.HANDLE

user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
user32.LoadIconW.restype = wintypes.HICON

user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL

user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wintypes.HMENU

user32.AppendMenuW.argtypes = [
    wintypes.HMENU,
    wintypes.UINT,
    ctypes.c_size_t,
    wintypes.LPCWSTR,
]
user32.AppendMenuW.restype = wintypes.BOOL

user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = wintypes.BOOL

user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

user32.MessageBoxW.argtypes = [
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.UINT,
]
user32.MessageBoxW.restype = ctypes.c_int

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


def show_message_box(title: str, text: str, warning: bool = False) -> None:
    flags = MB_OK | (MB_ICONWARNING if warning else MB_ICONINFORMATION)
    user32.MessageBoxW(None, text, title, flags)


class Win32TrayIcon:
    """Manages a hidden message window and a Windows notification-area tray icon."""

    CLASS_NAME = "CapsLockPlusPyTrayWindowClass"

    def __init__(
        self,
        icon_path: Path | None,
        is_paused: Callable[[], bool],
        on_toggle_pause: Callable[[], None],
        on_reload: Callable[[], None],
        on_open_config: Callable[[], None],
        on_exit: Callable[[], None],
        binding_overview: Callable[[], list[str]],
        undo_slot: Callable[[], SlotKey | None],
        on_undo: Callable[[], None],
    ) -> None:
        self._icon_path = icon_path
        self._is_paused = is_paused
        self._on_toggle_pause = on_toggle_pause
        self._on_reload = on_reload
        self._on_open_config = on_open_config
        self._on_exit = on_exit
        self._binding_overview = binding_overview
        self._undo_slot = undo_slot
        self._on_undo = on_undo

        self._hinstance = kernel32.GetModuleHandleW(None)
        self._hwnd: wintypes.HWND | None = None
        self._hicon: wintypes.HICON | None = None
        self._owns_icon = False
        self._icon_added = False
        self._taskbar_created_msg = user32.RegisterWindowMessageW("TaskbarCreated")

        # Keep strong reference to WNDPROC to prevent GC while window exists.
        self._wndproc = WNDPROC(self._window_proc)

    @property
    def hwnd(self) -> wintypes.HWND | None:
        return self._hwnd

    def create(self) -> None:
        self._load_icon()

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = self._hinstance
        wc.hIcon = self._hicon
        wc.lpszClassName = self.CLASS_NAME
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())

        hwnd = user32.CreateWindowExW(
            0,
            self.CLASS_NAME,
            "CapsLock+ Python",
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            self._hinstance,
            None,
        )
        if not hwnd:
            err = ctypes.get_last_error()
            raise OSError(err, f"CreateWindowExW failed with error code {err}")
        self._hwnd = hwnd
        if not self._add_tray_icon():
            raise RuntimeError("Windows 未能添加 CapsLock+ 托盘图标，请在任务栏就绪后重新启动。")

    def _load_icon(self) -> None:
        if self._icon_path is not None and self._icon_path.is_file():
            handle = user32.LoadImageW(
                None,
                str(self._icon_path),
                IMAGE_ICON,
                0,
                0,
                LR_LOADFROMFILE | LR_DEFAULTSIZE,
            )
            if handle:
                self._hicon = handle
                self._owns_icon = True
                return

        self._hicon = user32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR))
        self._owns_icon = False

    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._build_tooltip()
        return nid

    def _build_tooltip(self) -> str:
        status = "已暂停" if self._is_paused() else "运行中"
        return f"CapsLock+ Python ({status})"

    def _add_tray_icon(self) -> bool:
        nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        self._icon_added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        if not self._icon_added:
            import logging

            logging.getLogger("capslock_plus").warning(
                "Shell_NotifyIconW(NIM_ADD) failed with error code %s",
                ctypes.get_last_error(),
            )
        return self._icon_added

    def refresh_tooltip(self) -> None:
        if not self._hwnd or not self._icon_added:
            return
        nid = self._make_nid(NIF_TIP)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def show_notification(self, title: str, message: str, warning: bool = False) -> None:
        if not self._hwnd or not self._icon_added:
            return
        nid = self._make_nid(NIF_INFO | NIF_TIP)
        nid.szInfoTitle = title[:63]
        nid.szInfo = message[:255]
        nid.dwInfoFlags = NIIF_WARNING if warning else NIIF_INFO
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _show_context_menu(self) -> None:
        if not self._hwnd:
            return
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            paused = self._is_paused()
            pause_flags = MF_STRING | (MF_CHECKED if paused else 0)
            pause_label = "恢复按键绑定" if paused else "暂停按键绑定"
            user32.AppendMenuW(menu, pause_flags, ID_TOGGLE_PAUSE, pause_label)
            overview = user32.CreatePopupMenu()
            if overview:
                if user32.AppendMenuW(menu, MF_POPUP, overview, "绑定一览"):
                    for row in self._binding_overview() or ["尚未绑定窗口"]:
                        label = " ".join(row.splitlines()).replace("\t", " ").replace("&", "&&")
                        user32.AppendMenuW(overview, MF_GRAYED, 0, label)
                else:
                    user32.DestroyMenu(overview)
            slot = self._undo_slot()
            undo_label = f"撤销 {slot} 的上一次绑定变更" if slot is not None else "撤销上一次绑定变更"
            user32.AppendMenuW(menu, MF_GRAYED if slot is None else MF_STRING, ID_UNDO_BINDING, undo_label)
            user32.AppendMenuW(menu, MF_STRING, ID_RELOAD_CONFIG, "重载配置 (CapsLock+F5)")
            user32.AppendMenuW(menu, MF_STRING, ID_OPEN_CONFIG, "打开配置文件")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "退出")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self._hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                pt.x,
                pt.y,
                0,
                self._hwnd,
                None,
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)

            if cmd == ID_TOGGLE_PAUSE:
                self._on_toggle_pause()
                self.refresh_tooltip()
            elif cmd == ID_RELOAD_CONFIG:
                self._on_reload()
            elif cmd == ID_UNDO_BINDING:
                self._on_undo()
            elif cmd == ID_OPEN_CONFIG:
                self._on_open_config()
            elif cmd == ID_EXIT:
                self._on_exit()
        finally:
            user32.DestroyMenu(menu)

    def _window_proc(self, hwnd: int, msg: int, w_param: int, l_param: int) -> int:
        if msg == WM_TRAYICON:
            event = l_param & 0xFFFF
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_context_menu()
                return 0
            if event == WM_LBUTTONDBLCLK:
                self._on_toggle_pause()
                self.refresh_tooltip()
                return 0
        elif msg == self._taskbar_created_msg and self._taskbar_created_msg != 0:
            self._add_tray_icon()
            return 0
        elif msg == WM_DESTROY:
            self._remove_tray_icon()
            user32.PostQuitMessage(0)
            return 0
        return int(user32.DefWindowProcW(hwnd, msg, w_param, l_param))

    def _remove_tray_icon(self) -> None:
        if self._hwnd and self._icon_added:
            nid = self._make_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._icon_added = False

    def destroy(self) -> None:
        self._remove_tray_icon()
        if self._hwnd:
            user32.DestroyWindow(self._hwnd)
            self._hwnd = None
        user32.UnregisterClassW(self.CLASS_NAME, self._hinstance)
        if self._hicon and self._owns_icon:
            user32.DestroyIcon(self._hicon)
            self._hicon = None
