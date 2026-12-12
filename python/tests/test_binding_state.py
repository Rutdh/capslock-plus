import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capslock_plus import window_history, window_slots, tray
from capslock_plus.binding_state import BindingFile
from capslock_plus.window_slots import ApplicationTarget, WindowSlots, WindowTarget


class BindingStateTests(unittest.TestCase):
    def test_recovers_only_verified_windows_and_does_not_save_titles(self):
        a, b, c = [WindowTarget(i, 5, 6, i * 10) for i in (1, 2, 3)]
        unmarked = WindowTarget(4, 5, 6)
        image = r"C:\test\Code.exe".casefold()
        bound = {1: (a, b, c, unmarked), 2: (ApplicationTarget(image, frozenset((a, b, c, unmarked))),)}
        # b's HWND was reused within the same process and GUI thread, c was closed.
        live = {1: a, 2: WindowTarget(2, 5, 6, 99), 4: unmarked}
        with tempfile.TemporaryDirectory() as folder:
            state = BindingFile(Path(folder) / "bindings.json")
            state.save(bound)
            with patch.object(WindowTarget, "from_handle", side_effect=live.get):
                self.assertEqual(state.load(), {1: (a,), 2: (ApplicationTarget(image, frozenset((a,))),)})
            live.clear()
            with patch.object(WindowTarget, "from_handle", side_effect=live.get):
                self.assertEqual(state.load(), {2: (ApplicationTarget(image),)})

    def test_bad_record_does_not_hide_valid_application_and_bad_json_is_logged(self):
        with tempfile.TemporaryDirectory() as folder:
            state = BindingFile(Path(folder) / "bindings.json")
            self.assertEqual(state.load(), {})
            state.path.write_text('{"version":1,"slots":{"1":[{"window":[1,2,null,4]}],"2":[{"application":"code.exe"}]}}')
            self.assertEqual(state.load(), {2: (ApplicationTarget("code.exe"),)})
            state.path.write_text("{")
            with self.assertLogs("capslock_plus", level="WARNING"):
                self.assertEqual(state.load(), {})

    def test_failed_atomic_replace_leaves_previous_file_and_no_temporary_files(self):
        with tempfile.TemporaryDirectory() as folder:
            state = BindingFile(Path(folder) / "binding.json")
            old = {0: (ApplicationTarget("test.exe"),)}
            state.save(old)
            with patch("capslock_plus.binding_state.os.replace", side_effect=PermissionError), self.assertRaises(OSError):
                state.save({})
            self.assertEqual(state.load(), old)
            self.assertEqual(list(Path(folder).iterdir()), [state.path])

    def test_numeric_and_letter_slots_roundtrip_together(self):
        slots = {2: (ApplicationTarget("code.exe"),), "Q": (ApplicationTarget("edge.exe"),)}
        with tempfile.TemporaryDirectory() as folder:
            state = BindingFile(Path(folder) / "bindings.json")
            state.save(slots)
            self.assertEqual(state.load(), slots)
            state.path.write_text('{"version":1,"slots":{"q":[{"application":"edge.exe"}],"qq":[{}]}}')
            self.assertEqual(state.load(), {"Q": slots["Q"]})

    def test_triple_bind_undo_restores_double_bind_and_ignores_noop(self):
        window = WindowTarget(1, 2, 3, 4)
        save = Mock()
        slots = WindowSlots(save=save)
        with patch.object(WindowTarget, "from_handle", return_value=window), \
             patch.object(window_slots, "_application_image", return_value="code.exe"):
            slots.bind(0, window)
            slots.bind(0, window, application=True)
            slots.bind(0, window)
            self.assertEqual(save.call_count, 2)
            self.assertEqual(slots.undo_slot, 0)
            save.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                slots.undo()
            self.assertEqual(slots.undo_slot, 0)
            save.side_effect = None
            slots.undo()
            self.assertIsNone(slots.undo_slot)
            self.assertEqual(save.call_args.args[0], {0: (window,)})
            self.assertTrue(slots.unbind(0, window))
            slots.undo()
            self.assertEqual(save.call_args.args[0], {0: (window,)})

    def test_overview_counts_visible_candidates_and_only_live_exclusions(self):
        a, b, closed = [WindowTarget(i, 1, 1) for i in (1, 2, 3)]
        group = ApplicationTarget("code.exe", frozenset((a, closed)))
        slots = WindowSlots({"Q": (group,), 0: (group,), "A": (group,), 3: (group,)})
        with patch.object(window_slots, "_application_windows", return_value=[a, b]) as enum:
            rows = slots.overview()
        enum.assert_called_once()
        for line, key in zip(rows, "03AQ", strict=True):
            self.assertTrue(line.startswith(key))
            self.assertIn("1 个可切换，1 个已排除", line)

    def test_tray_displays_overview_and_routes_undo(self):
        undo = Mock()
        icon = tray.Win32TrayIcon(None, lambda: False, Mock(), Mock(), Mock(), Mock(),
                                  lambda: ["Q　A&B"], lambda: "Q", undo)
        icon._hwnd = 1
        with patch.object(tray.user32, "CreatePopupMenu", side_effect=[11, 22]), \
             patch.object(tray.user32, "AppendMenuW", return_value=1) as append, \
             patch.object(tray.user32, "GetCursorPos"), patch.object(tray.user32, "SetForegroundWindow"), \
             patch.object(tray.user32, "TrackPopupMenu", return_value=tray.ID_UNDO_BINDING), \
             patch.object(tray.user32, "PostMessageW"), patch.object(tray.user32, "DestroyMenu") as destroy:
            icon._show_context_menu()
        append.assert_any_call(22, tray.MF_GRAYED, 0, "Q　A&&B")
        append.assert_any_call(11, tray.MF_STRING, tray.ID_UNDO_BINDING, "撤销 Q 的上一次绑定变更")
        undo.assert_called_once()
        destroy.assert_called_once_with(11)

    def test_previous_window_tracks_external_switches_skips_closed_and_shell(self):
        a, b, closed = [WindowTarget(i, i, i) for i in (1, 2, 3)]
        work = {w.hwnd: w for w in (a, b, closed)}
        history = window_history.ForegroundHistory()
        fg = [b.hwnd]
        with patch.object(window_history, "_work_target", side_effect=work.get), \
             patch.object(WindowTarget, "from_handle", side_effect=work.get), \
             patch.object(window_history.user32, "GetForegroundWindow", side_effect=lambda: fg[0]), \
             patch.object(window_history, "focus_window", side_effect=lambda w: fg.__setitem__(0, w.hwnd)):
            for hwnd in (a.hwnd, 91, closed.hwnd, b.hwnd):
                history._on_foreground(None, 3, hwnd, 0, 0, 0, 0)
            del work[closed.hwnd]
            for expected in (a.hwnd, b.hwnd, a.hwnd):
                history.activate_previous()
                self.assertEqual(fg[0], expected)
