import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capslock_plus import window_slots
from capslock_plus.actions import ActionSpec
from capslock_plus.app import CapsLockApp
from capslock_plus.engine import DispatchRequest
from capslock_plus.window_slots import WindowSlotError, WindowSlots, WindowTarget


class WindowSlotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.slots = WindowSlots()
        self.target = WindowTarget(123, 12, 34)
        lookup = patch.object(WindowTarget, "from_handle", return_value=self.target)
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)
        marker = patch.object(WindowTarget, "marked", lambda w: w)
        marker.start()
        self.addCleanup(marker.stop)
        self.slots.bind(1, self.target)

    def test_stale_handle_is_removed_even_if_another_process_reuses_it(self) -> None:
        self.lookup.return_value = WindowTarget(123, 56, 78)
        with self.assertRaisesRegex(WindowSlotError, "已关闭"):
            self.slots.activate(1)
        with self.assertRaisesRegex(WindowSlotError, "还没有绑定"):
            self.slots.activate(1)

    def test_failed_rebind_preserves_the_previous_target(self) -> None:
        with self.assertRaises(WindowSlotError):
            self.slots.bind(1, None)
        with patch.object(window_slots.user32, "IsIconic", return_value=False), \
             patch.object(window_slots.user32, "GetForegroundWindow", return_value=self.target.hwnd):
            self.slots.activate(1)

    def test_queued_letter_changes_take_effect_in_order_before_the_next_edit(self) -> None:
        from capslock_plus.config import DEFAULT_SETTINGS_INI, load_config_from_text
        from capslock_plus.engine import CapsLockEngine
        from capslock_plus.win32_input import RawKeyEvent, VK_CAPITAL, VK_LWIN, VK_SHIFT, VK_BACK

        app = CapsLockApp(Path("settings.ini"))
        app._sender = Mock()
        engine = CapsLockEngine(load_config_from_text(DEFAULT_SETTINGS_INI), app._enqueue_dispatch,
                                has_letter_binding=app._has_letter_binding)
        def gesture(modifier, taps):
            keys = [VK_CAPITAL, modifier] if modifier else [VK_CAPITAL]
            events = [(k, True) for k in keys] + [(ord("W"), d) for _ in range(taps) for d in (True, False)]
            for key, down in events + [(k, False) for k in reversed(keys)]:
                engine.handle_event(RawKeyEvent(key, 0, down, False, 0, 10))

        with patch.object(window_slots.user32, "GetForegroundWindow", return_value=self.target.hwnd), \
             patch.object(app._window_slots, "activate") as activate:
            # All events arrive before the worker has processed the first bind.
            gesture(VK_LWIN, 2)
            gesture(None, 1)
            gesture(VK_SHIFT, 2)
            gesture(None, 1)
            app._queue.put(None)
            app._worker_loop()
        activate.assert_called_once_with("W")
        app._sender.send_chords.assert_called_once()
        chords = app._sender.send_chords.call_args.args[0]
        self.assertEqual(chords[0].vk, VK_BACK)
        self.assertFalse(app._has_letter_binding("W"))

    def test_background_recall_uses_registered_hotkey_without_alt_or_win(self) -> None:
        def receive(msg, *args):
            event = ctypes.cast(msg, ctypes.POINTER(window_slots.wintypes.MSG)).contents
            event.message = window_slots.WM_HOTKEY
            event.wParam = window_slots.FOCUS_HOTKEY_ID
            return True

        with patch.object(window_slots.user32, "IsIconic", return_value=True), \
             patch.object(window_slots.user32, "ShowWindowAsync") as restore, \
             patch.object(window_slots.user32, "GetForegroundWindow", return_value=456), \
             patch.object(window_slots.user32, "SetForegroundWindow", return_value=True) as focus, \
             patch.object(window_slots.user32, "SendMessageTimeoutW") as sync, \
             patch.object(window_slots.user32, "GetAsyncKeyState", return_value=0), \
             patch.object(window_slots.user32, "RegisterHotKey", return_value=True), \
             patch.object(window_slots.user32, "MsgWaitForMultipleObjectsEx"), \
             patch.object(window_slots.user32, "PeekMessageW", side_effect=receive), \
             patch.object(window_slots.user32, "UnregisterHotKey") as unregister, \
             patch.object(window_slots.Win32KeySender, "send_inputs") as send:
            self.slots.activate(1)
        restore.assert_called_once_with(self.target.hwnd, window_slots.SW_RESTORE)
        self.assertEqual([event.ki.wVk for event in send.call_args.args[0]], [window_slots.VK_MENU_MASK] * 2)
        unregister.assert_called_once_with(None, window_slots.FOCUS_HOTKEY_ID)
        focus.assert_called_once_with(self.target.hwnd)
        sync.assert_called_once_with(self.target.hwnd, 0, 0, 0, window_slots.SMTO_ABORTIFHUNG, 60, None)

    def test_missing_hotkey_does_not_touch_the_target_window(self) -> None:
        with patch.object(window_slots.user32, "GetForegroundWindow", return_value=456), \
             patch.object(window_slots.user32, "RegisterHotKey", return_value=True), \
             patch.object(window_slots.Win32KeySender, "send_inputs"), \
             patch.object(window_slots.user32, "MsgWaitForMultipleObjectsEx"), \
             patch.object(window_slots.user32, "PeekMessageW", return_value=False), \
             patch.object(window_slots.user32, "UnregisterHotKey"), \
             patch.object(window_slots.user32, "ShowWindowAsync") as restore, \
             patch.object(window_slots.user32, "SetForegroundWindow") as focus:
            with self.assertRaises(WindowSlotError):
                self.slots.activate(1)
        restore.assert_not_called()
        focus.assert_not_called()

    def test_double_tap_rebinds_original_window_silently(self) -> None:
        app = CapsLockApp(Path("settings.ini"))
        app._tray = Mock()
        app._window_slots = Mock()
        app._execute_request(DispatchRequest(ActionSpec("start_bind", slot=3)), self.target)
        app._execute_request(DispatchRequest(ActionSpec("bind_first_window", slot=3)))
        app._window_slots.bind.assert_called_once_with(3, self.target)
        app._window_slots.activate.assert_not_called()
        app._execute_request(DispatchRequest(ActionSpec("bind_application", slot=3)))
        app._window_slots.bind.assert_called_with(3, self.target, application=True)
        app._window_slots.activate.assert_not_called()
        app._tray.show_notification.assert_not_called()

    def test_application_cycles_all_windows_despite_changes_in_z_order(self) -> None:
        a, b, c = [WindowTarget(h, h, h) for h in (100, 200, 300)]
        with patch.object(window_slots, "_application_image", return_value="editor.exe"):
            self.slots.bind(1, self.target, application=True)
            self.slots.bind(1, self.target)  # A later double tap keeps the app binding.
        with patch.object(window_slots, "_application_windows", side_effect=[
            [b, c, a], [b, c, a], [c, b, a], [a, c, b],
        ]), patch.object(window_slots.user32, "GetForegroundWindow", side_effect=[900, b.hwnd, c.hwnd, a.hwnd]), \
             patch.object(window_slots, "focus_window") as focus:
            for expected in (b, c, a, b):
                self.slots.activate(1)
                focus.assert_called_with(expected)

    def test_cross_app_rotation_and_removal_only_affect_matching_members(self) -> None:
        edge, codex, editor1, editor2 = [WindowTarget(h, h, h) for h in range(1, 5)]
        targets = {w.hwnd: w for w in (edge, codex, editor1, editor2)}
        self.lookup.side_effect = targets.get
        images = {edge: "edge.exe", codex: "codex.exe", editor1: "code.exe", editor2: "code.exe"}
        with patch.object(window_slots, "_application_image", side_effect=lambda t, _: images[t]), \
             patch.object(window_slots, "_application_windows", return_value=[editor2, editor1]), \
             patch.object(window_slots.user32, "GetForegroundWindow") as fg, \
             patch.object(window_slots, "focus_window") as focus:
            def check(source, expected):
                fg.return_value = source.hwnd
                self.slots.activate(5)
                focus.assert_called_with(expected)

            for w in (edge, codex, edge):
                self.slots.bind(5, w)
            check(edge, codex)
            check(codex, edge)
            self.slots.bind(5, editor1)
            self.slots.bind(5, editor1, application=True)
            check(codex, editor1)
            check(editor1, editor2)
            check(editor2, edge)
            self.assertTrue(self.slots.unbind(5, editor1))
            check(codex, editor2)
            self.slots.bind(5, editor1)
            check(codex, editor1)
            self.assertTrue(self.slots.unbind(5, editor1, application=True))
            check(codex, edge)
            del targets[edge.hwnd]
            check(editor1, codex)

    def test_application_binding_survives_all_windows_closing_and_relaunch(self) -> None:
        new_window = WindowTarget(888, 88, 99)
        self.lookup.side_effect = {123: self.target, 888: new_window}.get
        with patch.object(window_slots, "_application_image", return_value="editor.exe"):
            self.slots.bind(1, self.target, application=True)
        with patch.object(window_slots, "_application_windows", side_effect=[[], [new_window]]) as windows, \
             patch.object(window_slots.user32, "GetForegroundWindow", return_value=456), \
             patch.object(window_slots, "_focus_via_hotkey", return_value=True) as focus:
            with self.assertRaisesRegex(WindowSlotError, "没有可切换的窗口"):
                self.slots.activate(1)
            self.slots.activate(1)
        windows.assert_called_with("editor.exe")
        focus.assert_called_once_with(new_window.hwnd)

    def test_unbind_window_matches_only_selected_window_and_digit(self) -> None:
        other = WindowTarget(456, 45, 67)
        self.lookup.side_effect = {123: self.target, 456: other}.get
        self.slots.bind(2, self.target)
        self.assertFalse(self.slots.unbind(1, other))
        self.assertTrue(self.slots.unbind(1, self.target))
        self.assertFalse(self.slots.unbind(1, self.target))
        with self.assertRaisesRegex(WindowSlotError, "还没有绑定"):
            self.slots.activate(1)
        self.assertTrue(self.slots.unbind(2, self.target))

    def test_group_window_exclusion_and_scoped_application_removal(self) -> None:
        second, new, unrelated = [WindowTarget(h, h, h) for h in (200, 300, 400)]
        self.lookup.side_effect = {w.hwnd: w for w in (self.target, second, new, unrelated)}.get
        def image(target, _):
            return "other.exe" if target == unrelated else "editor.exe"
        with patch.object(window_slots, "_application_image", side_effect=image), \
             patch.object(window_slots, "_application_windows", return_value=[self.target, second, new]), \
             patch.object(window_slots.user32, "GetForegroundWindow", return_value=second.hwnd), \
             patch.object(window_slots, "_focus_via_hotkey", return_value=True) as focus:
            for digit in (1, 2):
                self.slots.bind(digit, self.target, application=True)
            self.assertFalse(self.slots.unbind(1, unrelated, application=True))
            self.assertTrue(self.slots.unbind(1, self.target))
            self.assertFalse(self.slots.unbind(1, self.target))
            self.slots.activate(1)
            focus.assert_called_with(new.hwnd)
            with patch.object(window_slots.user32, "GetForegroundWindow", return_value=new.hwnd):
                self.slots.activate(1)
                focus.assert_called_with(second.hwnd)
                self.slots.activate(2)
                focus.assert_called_with(self.target.hwnd)
            self.assertTrue(self.slots.unbind(1, self.target, application=True))
            with self.assertRaisesRegex(WindowSlotError, "还没有绑定"):
                self.slots.activate(1)
            self.slots.activate(2)

    def test_unbind_gesture_uses_original_foreground_without_switch_or_notification(self) -> None:
        app = CapsLockApp(Path("settings.ini"))
        app._tray = Mock()
        app._window_slots = self.slots
        with patch.object(window_slots.user32, "GetForegroundWindow", return_value=self.target.hwnd) as foreground, \
             patch.object(self.slots, "activate") as activate:
            for kind in ("start_unbind", "unbind_window", "unbind_application"):
                app._enqueue_dispatch(DispatchRequest(ActionSpec(kind, slot=1)))
            app._queue.put(None)
            app._worker_loop()
            foreground.assert_called_once()
            activate.assert_not_called()
        self.assertFalse(self.slots.unbind(1, self.target))
        app._tray.show_notification.assert_not_called()
