"""Automated unit tests for CapsLock+ Python key-binding engine, config, and Win32 structs."""

from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Allow running tests directly from python/ or repo root.
PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from capslock_plus.actions import ActionSpec, parse_action
from capslock_plus.config import DEFAULT_SETTINGS_INI, load_config_from_text
from capslock_plus.engine import CapsLockEngine, DispatchRequest
from capslock_plus.tray import NOTIFYICONDATAW
from capslock_plus.win32_input import (
    EXTRA_INFO_MAGIC,
    EXTRA_INFO_RESTORE_LALT,
    INPUT,
    KBDLLHOOKSTRUCT,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KeyChord,
    RawKeyEvent,
    VK_BACK,
    VK_CAPITAL,
    VK_CONTROL,
    VK_DELETE,
    VK_END,
    VK_HOME,
    VK_LEFT,
    VK_LMENU,
    VK_LWIN,
    VK_MENU_MASK,
    VK_RETURN,
    VK_SHIFT,
    VK_SPACE,
    WM_KEYDOWN,
    Win32KeyboardHook,
    Win32KeySender,
    make_key_input,
    parse_key_name,
)


def _ev(
    vk: int,
    down: bool = True,
    injected: bool = False,
    extra: int = 0,
    timestamp_ms: int = 0,
) -> RawKeyEvent:
    return RawKeyEvent(
        vk_code=vk,
        scan_code=0,
        is_key_down=down,
        is_injected=injected,
        extra_info=extra,
        timestamp_ms=timestamp_ms,
    )


class Win32StructTests(unittest.TestCase):
    def test_input_struct_size_matches_windows_abi(self) -> None:
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(INPUT), expected)

    def test_notify_icon_data_size_is_valid(self) -> None:
        # Vista+ NOTIFYICONDATAW with hBalloonIcon is 976 bytes on 64-bit, 956 on 32-bit
        size = ctypes.sizeof(NOTIFYICONDATAW)
        self.assertIn(size, (956, 976))

    def test_extended_key_flag_set_for_arrows(self) -> None:
        inp_down = make_key_input(VK_LEFT, key_up=False)
        self.assertTrue(inp_down.ki.dwFlags & KEYEVENTF_EXTENDEDKEY)
        self.assertFalse(inp_down.ki.dwFlags & KEYEVENTF_KEYUP)
        self.assertEqual(inp_down.ki.dwExtraInfo, EXTRA_INFO_MAGIC)

        inp_up = make_key_input(VK_LEFT, key_up=True)
        self.assertTrue(inp_up.ki.dwFlags & KEYEVENTF_EXTENDEDKEY)
        self.assertTrue(inp_up.ki.dwFlags & KEYEVENTF_KEYUP)

    def test_non_extended_key_has_no_extended_flag(self) -> None:
        inp = make_key_input(ord("A"), key_up=False)
        self.assertFalse(inp.ki.dwFlags & KEYEVENTF_EXTENDEDKEY)

    def test_accelerated_chord_restores_preheld_alt_and_masks_menu(self) -> None:
        sender = Win32KeySender()
        with patch("capslock_plus.win32_input._is_key_logically_down", side_effect=lambda vk: vk == VK_LMENU):
            with patch.object(sender, "send_inputs") as send:
                sender.send_chords([KeyChord(VK_LEFT)], release_alt_if_down=True)
        events = [(i.ki.wVk, bool(i.ki.dwFlags & KEYEVENTF_KEYUP)) for i in send.call_args.args[0]]
        self.assertEqual(send.call_args.args[0][-3].ki.dwExtraInfo, EXTRA_INFO_RESTORE_LALT)
        self.assertEqual(events, [
            (VK_MENU_MASK, False), (VK_LMENU, True), (VK_MENU_MASK, True),
            (VK_LEFT, False), (VK_LEFT, True),
            (VK_LMENU, False), (VK_MENU_MASK, False), (VK_MENU_MASK, True),
        ])

    def test_failed_sendinput_raises(self) -> None:
        with patch("capslock_plus.win32_input.user32.SendInput", return_value=0):
            with self.assertRaisesRegex(OSError, "SendInput sent 0/2"):
                Win32KeySender().toggle_capslock()

    def test_hook_callback_parses_kbdllhookstruct_and_suppresses(self) -> None:
        received: list[RawKeyEvent] = []
        hook = Win32KeyboardHook(lambda e: (received.append(e), True)[1])
        kb = KBDLLHOOKSTRUCT(
            vkCode=VK_CAPITAL,
            scanCode=0x3A,
            flags=0,
            time=1234,
            dwExtraInfo=0,
        )
        ret = hook._low_level_callback(0, WM_KEYDOWN, ctypes.addressof(kb))
        self.assertEqual(ret, 1)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].vk_code, VK_CAPITAL)
        self.assertTrue(received[0].is_key_down)


class ActionAndConfigTests(unittest.TestCase):
    def test_default_settings_ini_loads_cleanly_without_warnings(self) -> None:
        cfg = load_config_from_text(DEFAULT_SETTINGS_INI)
        self.assertEqual(cfg.warnings, [])
        self.assertEqual(cfg.tap_timeout_ms, 300)
        self.assertTrue(cfg.block_unbound_keys)
        self.assertEqual(cfg.press_caps.kind, "toggle_capslock")
        self.assertIn(ord("S"), cfg.caps_bindings)
        self.assertIn(ord("S"), cfg.caps_lalt_bindings)

    def test_parse_ahk_style_and_snake_case_actions(self) -> None:
        a1 = parse_action("keyFunc_moveLeft(5)")
        a2 = parse_action("move_left(5)")
        self.assertEqual(a1.chords, a2.chords)
        self.assertEqual(a1.chords, (KeyChord(VK_LEFT, repeat=5),))

    def test_parse_custom_send_action(self) -> None:
        spec = parse_action("send(home, shift+end, ctrl+c, left*3)")
        self.assertEqual(spec.kind, "chords")
        self.assertEqual(
            spec.chords,
            (
                KeyChord(VK_HOME),
                KeyChord(VK_END, (VK_SHIFT,)),
                KeyChord(ord("C"), (VK_CONTROL,)),
                KeyChord(VK_LEFT, repeat=3),
            ),
        )

    def test_invalid_action_produces_warning_not_crash(self) -> None:
        cfg = load_config_from_text("[Caps]\ns = non_existent_action\n")
        self.assertEqual(len(cfg.warnings), 1)
        self.assertNotIn(ord("S"), cfg.caps_bindings)


class CapsLockEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config_from_text(DEFAULT_SETTINGS_INI)
        self.dispatched: list[DispatchRequest] = []
        self.engine = CapsLockEngine(
            config=self.cfg,
            dispatch=self.dispatched.append,
        )

    def test_short_tap_toggles_capslock(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False, timestamp_ms=299)))
        self.assertEqual([r.action.kind for r in self.dispatched], ["toggle_capslock"])

    def test_long_hold_without_combo_does_not_toggle_capslock(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        # Simulate OS key repeat while holding CapsLock
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True, timestamp_ms=150)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False, timestamp_ms=300)))
        self.assertEqual(self.dispatched, [])

    def test_caps_combo_executes_action_and_cancels_capslock_toggle(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("S"), down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("S"), down=False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))

        self.assertEqual(len(self.dispatched), 1)
        self.assertEqual(self.dispatched[0].action.chords, (KeyChord(VK_LEFT),))
        self.assertFalse(self.dispatched[0].release_alt_if_down)

    def test_caps_released_before_combo_key_still_swallows_stray_keyup(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("W"), down=True)))
        # User releases CapsLock first, then releases W
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertTrue(self.engine.handle_event(_ev(ord("W"), down=False)))
        # Subsequent normal W press must NOT be swallowed
        self.assertFalse(self.engine.handle_event(_ev(ord("W"), down=True)))
        self.assertFalse(self.engine.handle_event(_ev(ord("W"), down=False)))
        self.assertEqual(self.dispatched[0].action.chords, (KeyChord(VK_BACK),))

    def test_caps_plus_lalt_layer_swallows_lalt_and_runs_accelerated_action(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        # LAlt pressed AFTER CapsLock is swallowed completely
        self.assertTrue(self.engine.handle_event(_ev(VK_LMENU, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("S"), down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("S"), down=False)))
        # Even if CapsLock is released before LAlt, LAlt keyup is still swallowed
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_LMENU, down=False)))

        self.assertEqual(len(self.dispatched), 1)
        self.assertEqual(self.dispatched[0].action.chords, (KeyChord(VK_LEFT, repeat=5),))
        self.assertFalse(self.dispatched[0].release_alt_if_down)

    def test_lalt_pressed_before_caps_marks_release_alt_flag(self) -> None:
        # LAlt pressed first -> passed through to Windows
        self.assertFalse(self.engine.handle_event(_ev(VK_LMENU, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("W"), down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("W"), down=False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertFalse(self.engine.handle_event(_ev(VK_LMENU, down=False)))

        self.assertEqual(len(self.dispatched), 1)
        self.assertTrue(self.dispatched[0].release_alt_if_down)
        # Caps+LAlt+W is delete_word -> Ctrl+Shift+Left, Delete
        self.assertEqual(
            self.dispatched[0].action.chords,
            (KeyChord(VK_LEFT, (VK_CONTROL, VK_SHIFT)), KeyChord(VK_DELETE)),
        )

    def test_injected_magic_events_always_pass_through(self) -> None:
        self.assertFalse(
            self.engine.handle_event(
                _ev(VK_CAPITAL, down=True, injected=True, extra=EXTRA_INFO_MAGIC)
            )
        )
        self.assertFalse(
            self.engine.handle_event(
                _ev(VK_CAPITAL, down=False, injected=True, extra=EXTRA_INFO_MAGIC)
            )
        )
        self.assertEqual(self.dispatched, [])

    def test_alt_restore_respects_a_physical_release_before_the_worker_batch(self) -> None:
        restore = _ev(VK_LMENU, injected=True, extra=EXTRA_INFO_RESTORE_LALT)
        self.engine.handle_event(_ev(VK_LMENU))
        self.assertFalse(self.engine.handle_event(restore))
        self.engine.handle_event(_ev(VK_LMENU, False))
        self.assertTrue(self.engine.handle_event(restore))
        self.engine.handle_event(_ev(VK_CAPITAL))
        self.engine.handle_event(_ev(VK_LMENU))
        self.assertTrue(self.engine.handle_event(restore))

    def test_unbound_typing_key_blocked_while_caps_held(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        # 'm' is not bound in default settings.ini
        self.assertTrue(self.engine.handle_event(_ev(ord("M"), down=True)))
        self.assertTrue(self.engine.handle_event(_ev(ord("M"), down=False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertEqual(self.dispatched, [])

    def test_paused_engine_passes_all_keys_through(self) -> None:
        self.engine.set_paused(True)
        self.assertFalse(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertFalse(self.engine.handle_event(_ev(ord("S"), down=True)))
        self.assertFalse(self.engine.handle_event(_ev(ord("S"), down=False)))
        self.assertFalse(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertEqual(self.dispatched, [])

    def test_caps_space_sends_enter(self) -> None:
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(VK_SPACE, down=True)))
        self.assertTrue(self.engine.handle_event(_ev(VK_SPACE, down=False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, down=False)))
        self.assertEqual(self.dispatched[0].action.chords, (KeyChord(VK_RETURN),))

    def test_single_tap_recalls_on_keydown_and_repeat_does_not_bind(self) -> None:
        self.engine.handle_event(_ev(VK_CAPITAL))
        self.engine.handle_event(_ev(ord("0")))
        self.assertEqual([(r.action.kind, r.action.slot) for r in self.dispatched], [("window_slot", 0)])
        self.engine.handle_event(_ev(ord("0")))  # OS key repeat
        self.engine.handle_event(_ev(ord("0"), False))
        self.engine.handle_event(_ev(VK_CAPITAL, False))
        self.assertEqual(len(self.dispatched), 1)

    def test_plain_digit_taps_cycle_without_ever_binding(self) -> None:
        for key, down, ms in ((VK_CAPITAL, True, 0), (49, True, 10), (49, False, 30),
                              (49, True, 70), (49, False, 80),
                              (49, True, 100), (49, False, 120), (VK_CAPITAL, False, 150)):
            self.assertTrue(self.engine.handle_event(_ev(key, down, timestamp_ms=ms)))
        self.assertEqual([(r.action.kind, r.action.slot) for r in self.dispatched],
                         [("window_slot", 1)] * 3)

    def test_alt_digit_has_no_default_window_action(self) -> None:
        for key, down in ((VK_CAPITAL, True), (VK_LMENU, True), (ord("2"), True),
                          (ord("2"), True), (ord("2"), False), (VK_LMENU, False), (VK_CAPITAL, False)):
            self.assertTrue(self.engine.handle_event(_ev(key, down)))
        self.assertNotIn(ord("2"), self.cfg.caps_lalt_bindings)
        self.assertEqual(self.dispatched, [])

    def test_both_win_keys_bind_all_letters_even_those_with_editor_actions(self) -> None:
        for vk in range(ord("A"), ord("Z") + 1):
            win = VK_LWIN if vk % 2 else parse_key_name("rwin")
            self.dispatched.clear()
            self.engine.handle_event(_ev(VK_CAPITAL))
            self.assertTrue(self.engine.handle_event(_ev(win)))
            for ms in (0, 50, 100):
                for down in (True, True, False):
                    self.assertTrue(self.engine.handle_event(_ev(vk, down, timestamp_ms=ms)))
            self.engine.handle_event(_ev(VK_CAPITAL, False))
            self.assertTrue(self.engine.handle_event(_ev(win, False)))
            self.assertEqual([r.action.kind for r in self.dispatched],
                             ["start_bind", "bind_first_window", "bind_application"])
            self.assertTrue(all(r.action.slot == chr(vk) for r in self.dispatched))

    def test_active_letter_overrides_only_its_normal_layer_and_keeps_custom_fallback(self) -> None:
        cfg = load_config_from_text("[Caps]\ns = send(end)\n[Caps+LAlt]\ns = move_left(5)")
        active = {"S"}
        engine = CapsLockEngine(cfg, self.dispatched.append, has_letter_binding=active.__contains__)
        engine.handle_event(_ev(VK_CAPITAL))
        for down in (True, True, False, True, False):
            engine.handle_event(_ev(ord("S"), down))
        self.assertEqual([r.action.slot for r in self.dispatched], ["S", "S"])
        self.assertEqual(self.dispatched[0].fallback.chords, (KeyChord(VK_END),))
        for key, down in ((VK_LMENU, True), (ord("S"), True), (ord("S"), False), (VK_LMENU, False)):
            engine.handle_event(_ev(key, down))
        self.assertEqual(self.dispatched[-1].action.chords, (KeyChord(VK_LEFT, repeat=5),))
        active.clear()
        engine.handle_event(_ev(ord("S")))
        self.assertEqual(self.dispatched[-1].action.chords, (KeyChord(VK_END),))

    def test_third_unbind_tap_is_swallowed_after_last_target_was_removed(self) -> None:
        active = {"W"}
        engine = CapsLockEngine(self.cfg, self.dispatched.append, has_letter_binding=active.__contains__)
        engine.handle_event(_ev(VK_CAPITAL))
        engine.handle_event(_ev(VK_SHIFT))
        for count, ms in enumerate((0, 50, 100, 700), 1):
            for down in (True, False):
                engine.handle_event(_ev(ord("W"), down, timestamp_ms=ms))
            if count == 2:
                active.clear()
        self.assertEqual([r.action.kind for r in self.dispatched],
                         ["start_unbind", "unbind_window", "unbind_application", "chords"])

    def test_unbound_letter_passthrough_and_explicit_slot_alias(self) -> None:
        cfg = load_config_from_text("[General]\nblock_unbound_keys=false\n[Caps]\ne=window_slot(q)")
        engine = CapsLockEngine(cfg, self.dispatched.append)
        engine.handle_event(_ev(VK_CAPITAL))
        self.assertFalse(engine.handle_event(_ev(ord("Q"))))
        self.assertFalse(engine.handle_event(_ev(ord("Q"), False)))
        engine.handle_event(_ev(ord("E")))
        self.assertEqual(self.dispatched[0].action.slot, "Q")
        with self.assertRaises(ValueError):
            parse_action("window_slot(AB)")

    def test_triple_tap_binds_application_only_within_one_caps_hold(self) -> None:
        self.engine.handle_event(_ev(VK_CAPITAL))
        self.assertTrue(self.engine.handle_event(_ev(VK_LWIN)))
        for ms in (10, 200, 550):
            self.engine.handle_event(_ev(ord("2"), timestamp_ms=ms))
            self.engine.handle_event(_ev(ord("2"), timestamp_ms=ms + 1))  # auto-repeat
            self.engine.handle_event(_ev(ord("2"), False, timestamp_ms=ms + 2))
        self.engine.handle_event(_ev(VK_CAPITAL, False, timestamp_ms=570))
        self.assertTrue(self.engine.handle_event(_ev(VK_LWIN, False)))
        self.assertEqual([(r.action.kind, r.action.slot) for r in self.dispatched], [
            ("start_bind", 2), ("bind_first_window", 2), ("bind_application", 2),
        ])

    def test_late_or_different_third_tap_starts_another_sequence(self) -> None:
        for last_key, last_time in ((ord("1"), 600), (ord("2"), 120)):
            self.dispatched.clear()
            self.engine.handle_event(_ev(VK_CAPITAL))
            self.engine.handle_event(_ev(VK_LWIN))
            for key, ms in ((ord("1"), 0), (ord("1"), 100), (last_key, last_time)):
                self.engine.handle_event(_ev(key, timestamp_ms=ms))
                self.engine.handle_event(_ev(key, False, timestamp_ms=ms+1))
            self.engine.handle_event(_ev(VK_CAPITAL, False))
            self.engine.handle_event(_ev(VK_LWIN, False))
            self.assertEqual([r.action.kind for r in self.dispatched],
                             ["start_bind", "bind_first_window", "start_bind"])

    def test_independent_chords_do_not_rebind(self) -> None:
        for _ in range(2):
            for key, down in ((VK_CAPITAL, True), (49, True), (49, False), (VK_CAPITAL, False)):
                self.engine.handle_event(_ev(key, down))
        self.assertEqual([r.action.kind for r in self.dispatched], ["window_slot", "window_slot"])

    def test_shift_taps_unbind_without_recall_or_key_repeat(self) -> None:
        for shift in (parse_key_name("lshift"), parse_key_name("rshift")):
            self.dispatched.clear()
            self.engine.handle_event(_ev(shift))
            self.engine.handle_event(_ev(VK_CAPITAL))
            for ms in (10, 200, 550):
                self.assertTrue(self.engine.handle_event(_ev(ord("0"), timestamp_ms=ms)))
                self.assertTrue(self.engine.handle_event(_ev(ord("0"), timestamp_ms=ms+1)))
                self.assertTrue(self.engine.handle_event(_ev(ord("0"), False, timestamp_ms=ms+2)))
            self.engine.handle_event(_ev(VK_CAPITAL, False))
            self.engine.handle_event(_ev(shift, False))
            self.assertEqual([(r.action.kind, r.action.slot) for r in self.dispatched],
                             [("start_unbind", 0), ("unbind_window", 0), ("unbind_application", 0)])

    def test_changing_shift_or_reaching_timeout_starts_a_new_gesture(self) -> None:
        shift = parse_key_name("rshift")
        self.engine.handle_event(_ev(VK_CAPITAL))
        for ms in (0, 40, 90, 590):
            if ms == 40:
                self.engine.handle_event(_ev(shift, timestamp_ms=ms-1))
            elif ms == 90:
                self.engine.handle_event(_ev(shift, False, timestamp_ms=ms-1))
            self.engine.handle_event(_ev(ord("1"), timestamp_ms=ms))
            self.engine.handle_event(_ev(ord("1"), False, timestamp_ms=ms+1))
        self.engine.handle_event(_ev(VK_CAPITAL, False))
        self.assertEqual([r.action.kind for r in self.dispatched],
                         ["window_slot", "start_unbind", "window_slot", "window_slot"])

    def test_native_menu_modifier_release_is_masked_only_for_a_window_shortcut(self) -> None:
        released = []
        engine = CapsLockEngine(self.cfg, self.dispatched.append, released.append)
        for modifier in (VK_LMENU, parse_key_name("lwin"), parse_key_name("rwin")):
            self.assertFalse(engine.handle_event(_ev(modifier)))
            for key, down in ((VK_CAPITAL, True), (49, True), (49, False), (VK_CAPITAL, False)):
                self.assertTrue(engine.handle_event(_ev(key, down)))
            self.assertTrue(engine.handle_event(_ev(modifier, False)))
            self.assertFalse(engine.handle_event(_ev(modifier)))
            self.assertFalse(engine.handle_event(_ev(modifier, False)))
        self.assertEqual(released, [VK_LMENU, parse_key_name("lwin"), parse_key_name("rwin")])

    def test_custom_numeric_bindings_override_slot_defaults(self) -> None:
        cfg = load_config_from_text("[Caps]\n1 = send(ctrl+1)\n2 = invalid_action\n[Caps+LAlt]\n1 = do_nothing")
        self.assertEqual(cfg.caps_bindings[ord("1")].kind, "chords")
        self.assertNotIn(ord("2"), cfg.caps_bindings)
        self.assertEqual(cfg.caps_lalt_bindings[ord("1")].kind, "noop")
        self.assertEqual(cfg.caps_bindings[ord("9")].slot, 9)

    def test_previous_window_default_override_and_key_repeat(self) -> None:
        tab = parse_key_name("tab")
        self.assertEqual(load_config_from_text("[Caps]").caps_bindings[tab].kind, "previous_window")
        self.assertEqual(load_config_from_text("[Caps]\ntab=do_nothing").caps_bindings[tab].kind, "noop")
        self.engine.handle_event(_ev(VK_CAPITAL))
        for down in (True, True, False, True, False):
            self.assertTrue(self.engine.handle_event(_ev(tab, down)))
        self.assertEqual([r.action.kind for r in self.dispatched], ["previous_window"] * 2)

    def test_tap_spanning_win32_tick_wrap(self) -> None:
        self.engine.handle_event(_ev(VK_CAPITAL, timestamp_ms=0xFFFFFFF0))
        self.engine.handle_event(_ev(VK_CAPITAL, down=False, timestamp_ms=20))
        self.assertEqual([r.action.kind for r in self.dispatched], ["toggle_capslock"])

    def test_any_overlapping_key_cancels_tap_in_either_order(self) -> None:
        self.cfg.block_unbound_keys = False
        for vk in (parse_key_name("lshift"), parse_key_name("f2"), ord("M")):
            for first, second in ((vk, VK_CAPITAL), (VK_CAPITAL, vk)):
                with self.subTest(first=first, second=second):
                    for key, down in ((first, True), (second, True), (second, False), (first, False)):
                        self.assertEqual(self.engine.handle_event(_ev(key, down)), key == VK_CAPITAL)
                    self.assertEqual(self.dispatched, [])

    def test_swallowed_key_repeats_after_caps_up_stay_swallowed(self) -> None:
        for key, down in ((VK_CAPITAL, True), (ord("S"), True), (VK_CAPITAL, False),
                          (ord("S"), True), (ord("S"), False)):
            self.assertTrue(self.engine.handle_event(_ev(key, down)))
        self.assertEqual(len(self.dispatched), 1)

    def test_already_held_key_keeps_native_repeat_and_up(self) -> None:
        for key, down in ((ord("S"), True), (VK_CAPITAL, True), (ord("S"), True),
                          (ord("S"), False), (VK_CAPITAL, False)):
            self.assertEqual(self.engine.handle_event(_ev(key, down)), key == VK_CAPITAL)
        self.assertEqual(self.dispatched, [])

    def test_reloading_with_caps_held_keeps_layer_until_release(self) -> None:
        self.engine.handle_event(_ev(VK_CAPITAL))
        self.engine.handle_event(_ev(parse_key_name("f5")))
        self.engine.update_config(load_config_from_text("[Caps]\ns = end"))
        self.engine.handle_event(_ev(ord("S")))
        self.engine.handle_event(_ev(VK_CAPITAL, False))
        self.assertEqual([r.action.kind for r in self.dispatched], ["reload", "chords"])
        self.assertEqual(self.dispatched[-1].action.chords, (KeyChord(VK_END),))

    def test_pause_during_combo_swallows_repeats_until_release(self) -> None:
        self.engine.handle_event(_ev(VK_CAPITAL))
        self.engine.handle_event(_ev(ord("S")))
        self.engine.set_paused(True)
        self.assertTrue(self.engine.handle_event(_ev(ord("S"))))
        self.engine.set_paused(False)
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL)))
        self.assertTrue(self.engine.handle_event(_ev(ord("S"), False)))
        self.assertTrue(self.engine.handle_event(_ev(VK_CAPITAL, False)))
        self.assertEqual(len(self.dispatched), 1)

    def test_key_aliases_resolve_correctly(self) -> None:
        self.assertEqual(parse_key_name(";"), parse_key_name("semicolon"))
        self.assertEqual(parse_key_name("["), parse_key_name("left_bracket"))
        self.assertEqual(parse_key_name("."), parse_key_name("dot"))
        self.assertEqual(parse_key_name("/"), parse_key_name("slash"))


if __name__ == "__main__":
    unittest.main()
