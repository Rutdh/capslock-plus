"""Bind keys to windows and cycle through the windows of an application."""

from __future__ import annotations

import ctypes
import secrets
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Callable, Sequence

from .actions import SlotKey
from .win32_input import (
    VK_CONTROL, VK_LWIN, VK_MENU, VK_MENU_MASK, VK_RWIN, VK_SHIFT,
    Win32KeySender, kernel32, make_key_input, user32,
)


user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
user32.GetPropW.restype = wintypes.HANDLE
user32.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
user32.SetPropW.restype = wintypes.BOOL
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindowAsync.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.MsgWaitForMultipleObjectsEx.argtypes = [
    wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
]
user32.MsgWaitForMultipleObjectsEx.restype = wintypes.DWORD
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
]
user32.PeekMessageW.restype = wintypes.BOOL
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
dwmapi = ctypes.WinDLL("dwmapi")
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
dwmapi.DwmGetWindowAttribute.restype = wintypes.LONG

SW_RESTORE = 9
SMTO_ABORTIFHUNG = 0x0002
WM_HOTKEY = 0x0312
QS_HOTKEY = 0x0080
MWMO_INPUTAVAILABLE = 0x0004
PM_REMOVE = 0x0001
FOCUS_HOTKEY_ID = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000
DWMWA_CLOAKED = 14
WINDOW_MARKER = "CapsLockPlus.Python.WindowInstance.v1"


def _focus_via_hotkey(hwnd: int) -> bool:
    # WM_HOTKEY gives its registering thread foreground activation rights.
    # Use an unassigned key briefly on the action worker's private message queue.
    modifiers = 0
    for vk, flag in ((VK_MENU, 1), (VK_CONTROL, 2), (VK_SHIFT, 4), (VK_LWIN, 8), (VK_RWIN, 8)):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            modifiers |= flag
    if not user32.RegisterHotKey(None, FOCUS_HOTKEY_ID, modifiers, VK_MENU_MASK):
        return False
    try:
        Win32KeySender().send_inputs([make_key_input(VK_MENU_MASK), make_key_input(VK_MENU_MASK, key_up=True)])
        msg = wintypes.MSG()
        user32.MsgWaitForMultipleObjectsEx(0, None, 60, QS_HOTKEY, MWMO_INPUTAVAILABLE)
        received = user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, PM_REMOVE)
        if not received or msg.message != WM_HOTKEY or msg.wParam != FOCUS_HOTKEY_ID:
            return False
        # A denied foreground request can flash the destination's taskbar button.
        # Wait for our shortcut before restoring or activating its window.
        if user32.IsIconic(hwnd):
            user32.ShowWindowAsync(hwnd, SW_RESTORE)
        if not user32.SetForegroundWindow(hwnd):
            return False
        if user32.GetForegroundWindow() != hwnd:
            # Cross-thread activation is queued. Let the target handle it before the
            # next digit samples the foreground, which can briefly be NULL.
            user32.SendMessageTimeoutW(hwnd, 0, 0, 0, SMTO_ABORTIFHUNG, 60, None)
        return True
    finally:
        user32.UnregisterHotKey(None, FOCUS_HOTKEY_ID)


@dataclass(frozen=True)
class WindowTarget:
    hwnd: int
    thread_id: int
    process_id: int
    marker: int = 0

    @classmethod
    def from_handle(cls, hwnd: int | None) -> WindowTarget | None:
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        thread_id = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return cls(hwnd, thread_id, pid.value, user32.GetPropW(hwnd, WINDOW_MARKER) or 0) if thread_id else None

    def current(self) -> WindowTarget | None:
        live = self.from_handle(self.hwnd)
        if live and (self == live or (not self.marker and
                     (self.thread_id, self.process_id) == (live.thread_id, live.process_id))):
            return live
        return None

    def marked(self) -> WindowTarget:
        if self.marker:
            return self
        value = secrets.randbits(ctypes.sizeof(wintypes.HANDLE) * 8 - 1) or 1
        if user32.SetPropW(self.hwnd, WINDOW_MARKER, value):
            return WindowTarget(self.hwnd, self.thread_id, self.process_id, value)
        return self  # Higher-integrity windows can be used for this session only.


class WindowSlotError(Exception):
    pass


def _process_image(pid: int) -> str | None:
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return buffer.value.casefold()
        return None
    finally:
        kernel32.CloseHandle(process)


def _application_image(target: WindowTarget, images: dict[int, str | None]) -> str | None:
    pid = target.process_id
    if pid not in images:
        images[pid] = _process_image(pid)
    path = images[pid]
    if path and path.endswith(r"\applicationframehost.exe"):
        # UWP frames can share a host process across unrelated applications.
        child = user32.FindWindowExW(target.hwnd, None, "Windows.UI.Core.CoreWindow", None)
        content = WindowTarget.from_handle(child)
        if content is None or content.process_id == pid:
            return None
        if content.process_id not in images:
            images[content.process_id] = _process_image(content.process_id)
        return images[content.process_id]
    return path


def is_work_window(hwnd: int) -> bool:
    if not user32.IsWindowVisible(hwnd):
        return False
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if style & WS_EX_TOOLWINDOW or (not style & WS_EX_APPWINDOW and user32.GetWindow(hwnd, GW_OWNER)):
        return False
    cloaked = wintypes.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return not cloaked.value


def _application_windows(image: str) -> list[WindowTarget]:
    handles: list[int] = []

    @WNDENUMPROC
    def collect(hwnd: int, _: int) -> bool:
        handles.append(hwnd)
        return True

    if not user32.EnumWindows(collect, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    images: dict[int, str | None] = {}
    matches = []
    for hwnd in handles:
        if not is_work_window(hwnd):
            continue
        target = WindowTarget.from_handle(hwnd)
        if target is None or _application_image(target, images) != image:
            continue
        matches.append(target)
    return matches


@dataclass(frozen=True)
class ApplicationTarget:
    image: str
    excluded: frozenset[WindowTarget] = frozenset()


SlotMember = WindowTarget | ApplicationTarget
Bindings = dict[SlotKey, tuple[SlotMember, ...]]


def focus_window(target: WindowTarget) -> None:
    if target.current() is None:
        raise WindowSlotError("绑定的窗口已关闭。")
    if user32.GetForegroundWindow() == target.hwnd and not user32.IsIconic(target.hwnd):
        return
    if not _focus_via_hotkey(target.hwnd):
        raise WindowSlotError("Windows 未允许切换到目标窗口。")


class WindowSlots:
    def __init__(self, bindings: Bindings | None = None, save: Callable[[Bindings], None] | None = None) -> None:
        self._targets = bindings or {}
        self._save = save
        self._undo: tuple[SlotKey, tuple[SlotMember, ...]] | None = None

    def has_binding(self, slot: SlotKey) -> bool:
        return slot in self._targets

    def _replace(self, slot: SlotKey, members: Sequence[SlotMember], *, remember: bool = True) -> bool:
        updated = tuple(members)
        previous = self._targets.get(slot, ())
        if previous == updated:
            return False
        targets = self._targets.copy()
        if updated:
            targets[slot] = updated
        else:
            targets.pop(slot, None)
        if self._save:
            self._save(targets)
        # Only the action worker writes. The tray can iterate the old immutable snapshot.
        self._targets = targets
        if remember:
            self._undo = (slot, previous)
        return True

    @property
    def undo_slot(self) -> SlotKey | None:
        return self._undo[0] if self._undo else None

    def undo(self) -> None:
        if self._undo is not None:
            slot, previous = self._undo
            self._replace(slot, previous, remember=False)
            self._undo = None

    def overview(self) -> list[str]:
        rows: list[str] = []
        apps: dict[str, list[WindowTarget]] = {}
        images: dict[int, str | None] = {}
        snapshot = self._targets
        for slot in sorted(snapshot, key=str):
            members = snapshot[slot]
            for member in members:
                if isinstance(member, ApplicationTarget):
                    if member.image not in apps:
                        apps[member.image] = _application_windows(member.image)
                    windows = apps[member.image]
                    excluded = len(member.excluded.intersection(windows))
                    rows.append(f"{slot}　应用　{PureWindowsPath(member.image).name}　"
                                f"{len(windows) - excluded} 个可切换，{excluded} 个已排除")
                elif member.current():
                    title = ctypes.create_unicode_buffer(160)
                    user32.GetWindowTextW(member.hwnd, title, len(title))
                    name = PureWindowsPath(_application_image(member, images) or "未知应用").name
                    rows.append(f"{slot}　窗口　{name}　{title.value[:80]}")
                else:
                    rows.append(f"{slot}　窗口已关闭")
        return rows

    def bind(self, slot: SlotKey, target: WindowTarget | None, *, application: bool = False) -> None:
        target = target.current() if target else None
        if target is None:
            raise WindowSlotError("当前窗口不可用，请切到目标窗口后重新绑定。")
        images: dict[int, str | None] = {}
        image = _application_image(target, images)
        members = list(self._targets.get(slot, ()))
        if application:
            if not image:
                raise WindowSlotError("无法识别当前窗口所属的应用。")
            # Promote the matching windows to one live application group in place.
            result: list[SlotMember] = []
            group = ApplicationTarget(image)
            for member in members:
                if isinstance(member, ApplicationTarget):
                    matches = member.image == image
                else:
                    matches = member == target or _application_image(member, images) == image
                if not matches:
                    result.append(member)
                elif group not in result:
                    result.append(group)
            if group not in result:
                result.append(group)
            self._replace(slot, result)
        else:
            for index, member in enumerate(members):
                if isinstance(member, ApplicationTarget) and member.image == image:
                    if target in member.excluded:
                        members[index] = ApplicationTarget(member.image, member.excluded - {target})
                        self._replace(slot, members)
                    return
            if target not in members:
                self._replace(slot, [*members, target.marked()])

    def unbind(self, slot: SlotKey, source: WindowTarget | None, *, application: bool = False) -> bool:
        members = self._targets.get(slot, ())
        source = source.current() if source else None
        if not members or source is None:
            return False
        images: dict[int, str | None] = {}
        image = _application_image(source, images)
        keep: list[SlotMember] = []
        for member in members:
            if isinstance(member, ApplicationTarget) and member.image == image:
                if not application:
                    keep.append(ApplicationTarget(member.image, member.excluded | {source.marked()}))
            elif isinstance(member, WindowTarget):
                if member != source and not (application and image and _application_image(member, images) == image):
                    keep.append(member)
            else:
                keep.append(member)
        return self._replace(slot, keep)

    def activate(self, slot: SlotKey) -> None:
        members = self._targets.get(slot, ())
        if not members:
            raise WindowSlotError(f"按键 {slot} 还没有绑定窗口。请在目标窗口按住 CapsLock + Win，连按两次 {slot}。")
        live_members: list[SlotMember] = []
        ordered: list[WindowTarget] = []
        entry: WindowTarget | None = None
        for member in members:
            if isinstance(member, ApplicationTarget):
                windows = [w for w in _application_windows(member.image) if w not in member.excluded]
                if windows and entry is None:
                    entry = windows[0]  # The frontmost window when entering an app from outside.
                ordered.extend(sorted(windows, key=lambda w: w.hwnd))
            elif WindowTarget.from_handle(member.hwnd) == member:
                entry = entry or member
                ordered.append(member)
            else:
                continue
            live_members.append(member)
        if len(live_members) < len(members):
            self._replace(slot, live_members, remember=False)
        if not live_members:
            raise WindowSlotError(f"按键 {slot} 绑定的窗口已关闭，请重新绑定。")
        if entry is None:
            raise WindowSlotError(f"按键 {slot} 绑定的应用暂时没有可切换的窗口。")
        foreground = user32.GetForegroundWindow()
        for index, window in enumerate(ordered):
            if window.hwnd == foreground:
                entry = ordered[(index + 1) % len(ordered)]
                break
        focus_window(entry)
