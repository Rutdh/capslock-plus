"""Main application runner wiring together hook, engine, worker thread, and tray."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import os
import queue
import signal
import sys
import threading
from collections import Counter
from pathlib import Path

from .actions import ActionSpec
from .binding_state import BindingFile, state_path
from .config import KeymapConfig, ensure_default_config, load_config
from .engine import CapsLockEngine, DispatchRequest
from .tray import Win32TrayIcon, show_message_box
from .window_history import ForegroundHistory
from .window_slots import WindowSlotError, WindowSlots, WindowTarget
from .win32_input import (
    SingleInstanceLock,
    Win32KeySender,
    Win32KeyboardHook,
    kernel32,
    user32,
)

LOGGER = logging.getLogger("capslock_plus")

WM_QUIT = 0x0012

# Message loop Win32 bindings
class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


user32.GetMessageW.argtypes = [
    ctypes.POINTER(MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = ctypes.c_int

user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wintypes.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t

user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.PostThreadMessageW.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

HANDLER_ROUTINE = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
kernel32.SetConsoleCtrlHandler.argtypes = [HANDLER_ROUTINE, wintypes.BOOL]
kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL


def _find_icon_path(base_dir: Path) -> Path | None:
    candidates = [
        base_dir / "capslock+icon.ico",
        base_dir.parent / "capslock+icon.ico",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


class CapsLockApp:
    """Lifecycle manager for the CapsLock+ Python key-binding daemon."""

    def __init__(
        self,
        config_path: Path,
        enable_tray: bool = True,
        debug: bool = False,
    ) -> None:
        self._config_path = config_path.resolve()
        self._enable_tray = enable_tray
        self._debug = debug

        self._instance_lock = SingleInstanceLock()
        self._sender = Win32KeySender()
        self._window_slots = WindowSlots()
        self._history = ForegroundHistory()
        self._first_tap_window: WindowTarget | None = None
        self._queue: queue.Queue[tuple[DispatchRequest, WindowTarget | None, tuple[str, ...]] | None] = queue.Queue()
        self._pending_lock = threading.Lock()
        self._pending_letters: Counter[str] = Counter()
        self._worker_thread: threading.Thread | None = None
        self._main_thread_id: int = 0
        self._tray: Win32TrayIcon | None = None
        self._hook: Win32KeyboardHook | None = None
        self._engine: CapsLockEngine | None = None
        self._console_ctrl_handler: object | None = None

    def _load_config_safe(self) -> KeymapConfig:
        cfg = load_config(self._config_path)
        for warning in cfg.warnings:
            LOGGER.warning("Config warning: %s", warning)
        return cfg

    def _has_letter_binding(self, letter: str) -> bool:
        with self._pending_lock:
            return self._window_slots.has_binding(letter) or letter in self._pending_letters

    def _reserve_letters(self, action: ActionSpec) -> tuple[str, ...]:
        # A recall immediately following a bind must queue behind it, even if
        # that letter normally deletes or pastes. Unrelated edits stay native.
        with self._pending_lock:
            if action.kind == "undo_binding":
                possible = set(self._pending_letters)
                undo = self._window_slots.undo_slot
                if isinstance(undo, str):
                    possible.add(undo)
                keys = tuple(possible)
            elif isinstance(action.slot, str) and action.kind in (
                "bind_first_window", "bind_application", "unbind_window", "unbind_application",
            ):
                keys = (action.slot,)
            else:
                return ()
            self._pending_letters.update(keys)
            return keys

    def _enqueue_dispatch(self, request: DispatchRequest) -> None:
        # Capture the foreground at the binding keystroke, before queued actions can switch it.
        target = None
        if request.action.kind in ("start_bind", "start_unbind"):
            target = WindowTarget.from_handle(user32.GetForegroundWindow())
        pending = self._reserve_letters(request.action)
        self._queue.put((request, target, pending))

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            request, target, pending = item
            try:
                self._execute_request(request, target)
            except WindowSlotError as exc:
                LOGGER.warning("%s", exc)
            except Exception as exc:
                LOGGER.exception("Failed to execute action: %s", request.action.raw)
                if self._tray:
                    self._tray.show_notification("CapsLock+ 操作失败", str(exc), warning=True)
            finally:
                if pending:
                    with self._pending_lock:
                        for letter in pending:
                            self._pending_letters[letter] -= 1
                            if not self._pending_letters[letter]:
                                del self._pending_letters[letter]

    def _execute_request(self, request: DispatchRequest, target: WindowTarget | None = None) -> None:
        action = request.action
        if request.fallback is not None and not self._window_slots.has_binding(action.slot):
            action = request.fallback
        if self._debug:
            LOGGER.debug("Execute action: %s (release_alt=%s)", action.raw, request.release_alt_if_down)

        if action.kind == "chords":
            self._sender.send_chords(
                action.chords,
                release_alt_if_down=request.release_alt_if_down,
            )
        elif action.kind == "toggle_capslock":
            self._sender.toggle_capslock()
        elif action.kind == "reload":
            self.reload_config()
        elif action.kind == "previous_window":
            self._history.activate_previous()
        elif action.kind == "undo_binding":
            self._window_slots.undo()
        elif action.kind == "window_slot":
            self._window_slots.activate(action.slot)
        elif action.kind in ("start_bind", "start_unbind"):
            self._first_tap_window = target
        elif action.kind == "bind_first_window":
            self._window_slots.bind(action.slot, self._first_tap_window)
            LOGGER.info("Bound window to key %s", action.slot)
        elif action.kind == "bind_application":
            self._window_slots.bind(action.slot, self._first_tap_window, application=True)
            LOGGER.info("Bound application to key %s", action.slot)
        elif action.kind in ("unbind_window", "unbind_application"):
            whole_app = action.kind == "unbind_application"
            if self._window_slots.unbind(action.slot, self._first_tap_window, application=whole_app):
                LOGGER.info("Unbound %s from key %s", "application" if whole_app else "window", action.slot)

    def reload_config(self) -> None:
        try:
            cfg = self._load_config_safe()
        except Exception as exc:
            LOGGER.exception("Failed to reload config: %s", exc)
            if self._tray is not None:
                self._tray.show_notification("CapsLock+ 配置重载失败", str(exc), warning=True)
            return

        if self._engine is not None:
            self._engine.update_config(cfg)

        LOGGER.info(
            "Reloaded config from %s (%d Caps bindings, %d Caps+LAlt bindings)",
            self._config_path,
            len(cfg.caps_bindings),
            len(cfg.caps_lalt_bindings),
        )
        if self._tray is not None:
            if cfg.warnings:
                self._tray.show_notification(
                    "CapsLock+ 配置已重载（含警告）",
                    "; ".join(cfg.warnings[:2]),
                    warning=True,
                )
            else:
                self._tray.show_notification(
                    "CapsLock+ 配置已重载",
                    f"已加载 {len(cfg.caps_bindings)} 个 Caps 键位与 {len(cfg.caps_lalt_bindings)} 个 LAlt 键位",
                )

    def toggle_pause(self) -> None:
        if self._engine is None:
            return
        paused = self._engine.toggle_paused()
        LOGGER.info("Key bindings %s", "PAUSED" if paused else "RESUMED")

    def open_config_file(self) -> None:
        ensure_default_config(self._config_path)
        try:
            os.startfile(str(self._config_path))
        except OSError as exc:
            LOGGER.error("Unable to open config file %s: %s", self._config_path, exc)

    def request_exit(self) -> None:
        if self._main_thread_id:
            user32.PostThreadMessageW(self._main_thread_id, WM_QUIT, 0, 0)

    def _install_signal_handlers(self) -> None:
        def _handle_sigint(signum: int, frame: object) -> None:
            LOGGER.info("Received signal %s, shutting down...", signum)
            self.request_exit()

        try:
            signal.signal(signal.SIGINT, _handle_sigint)
            signal.signal(signal.SIGTERM, _handle_sigint)
        except ValueError:
            pass

        def _console_handler(ctrl_type: int) -> bool:
            if ctrl_type in (0, 1, 2):  # CTRL_C_EVENT, CTRL_BREAK_EVENT, CTRL_CLOSE_EVENT
                self.request_exit()
                return True
            return False

        self._console_ctrl_handler = HANDLER_ROUTINE(_console_handler)
        kernel32.SetConsoleCtrlHandler(self._console_ctrl_handler, True)

    def run(self) -> int:
        if not self._instance_lock.acquire():
            msg = "CapsLock+ Python 已在运行中，请查看系统托盘图标。"
            LOGGER.warning(msg)
            if self._enable_tray and sys.stderr is None:
                show_message_box("CapsLock+ Python", msg)
            return 0

        self._main_thread_id = int(kernel32.GetCurrentThreadId())
        self._install_signal_handlers()

        try:
            cfg = self._load_config_safe()
            state = BindingFile(state_path(self._config_path))
            self._window_slots = WindowSlots(state.load(), state.save)
            self._engine = CapsLockEngine(cfg, self._enqueue_dispatch, self._sender.release_menu_modifier,
                                          self._has_letter_binding)

            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="CapsLockActionWorker",
                daemon=True,
            )
            self._worker_thread.start()

            self._hook = Win32KeyboardHook(self._engine.handle_event)
            self._hook.install()
            self._history.install()

            if self._enable_tray:
                icon_path = _find_icon_path(self._config_path.parent)
                self._tray = Win32TrayIcon(
                    icon_path=icon_path,
                    is_paused=lambda: bool(self._engine and self._engine.paused),
                    on_toggle_pause=self.toggle_pause,
                    on_reload=self.reload_config,
                    on_open_config=self.open_config_file,
                    binding_overview=self._window_slots.overview,
                    undo_slot=lambda: self._window_slots.undo_slot,
                    on_undo=lambda: self._enqueue_dispatch(DispatchRequest(ActionSpec("undo_binding"))),
                    on_exit=self.request_exit,
                )
                self._tray.create()
                self._tray.show_notification(
                    "CapsLock+ Python 已启动",
                    "按住 CapsLock+E/S/D/F 移动光标，短按切换大小写；右键托盘图标可暂停或退出",
                )

            LOGGER.info(
                "CapsLock+ Python started (config=%s, tray=%s, caps=%d, lalt=%d)",
                self._config_path,
                self._enable_tray,
                len(cfg.caps_bindings),
                len(cfg.caps_lalt_bindings),
            )

            msg = MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
                if ret == 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            return 0
        finally:
            if self._engine is not None:
                self._engine.set_paused(True)
            self._history.uninstall()
            if self._hook is not None:
                self._hook.uninstall()
                self._hook = None
            if self._tray is not None:
                self._tray.destroy()
                self._tray = None
            self._queue.put(None)
            if self._worker_thread is not None:
                self._worker_thread.join(timeout=1.0)
                self._worker_thread = None
            if self._console_ctrl_handler is not None:
                kernel32.SetConsoleCtrlHandler(self._console_ctrl_handler, False)
                self._console_ctrl_handler = None
            self._instance_lock.release()
            LOGGER.info("CapsLock+ Python stopped.")
