"""Pure, testable CapsLock+ keyboard state machine."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

from .actions import ActionSpec, NOOP_ACTION, SlotKey
from .config import KeymapConfig
from .win32_input import (
    EXTRA_INFO_MAGIC,
    EXTRA_INFO_RESTORE_LALT,
    MAIN_TYPING_VKS,
    MODIFIER_VKS,
    KeyChord,
    RawKeyEvent,
    VK_CAPITAL,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_RSHIFT,
    VK_RWIN,
    VK_SHIFT,
)


@dataclass(frozen=True)
class DispatchRequest:
    action: ActionSpec
    release_alt_if_down: bool = False
    fallback: ActionSpec | None = None


@dataclass(frozen=True)
class _WindowTap:
    vk: int
    slot: SlotKey
    timestamp_ms: int
    count: int
    unbinding: bool


WINDOW_MULTI_TAP_MS = 500
SHIFT_KEYS = frozenset((VK_SHIFT, VK_LSHIFT, VK_RSHIFT))
WIN_KEYS = frozenset((VK_LWIN, VK_RWIN))


class CapsLockEngine:
    """Processes RawKeyEvent streams and decides whether to suppress keys & dispatch actions.

    Designed to be completely decoupled from Win32 hook / SendInput calls so all edge cases
    (tap vs hold, key repeat, LAlt layer, release order, pause/resume) can be unit-tested.
    """

    def __init__(
        self,
        config: KeymapConfig,
        dispatch: Callable[[DispatchRequest], None],
        release_menu_modifier: Callable[[int], None] | None = None,
        has_letter_binding: Callable[[str], bool] = lambda _: False,
    ) -> None:
        self._lock = threading.RLock()
        self._config = config
        self._dispatch = dispatch
        self._release_menu_modifier = release_menu_modifier
        self._has_letter_binding = has_letter_binding
        self._slot_keys_down: set[int] = set()
        self._menu_modifiers_to_release: set[int] = set()

        self._paused = False
        self._caps_down = False
        self._caps_down_at_ms = 0
        self._used_as_modifier = False
        self._pressed_vks: set[int] = set()
        self._swallowed_vks: set[int] = set()
        self._window_tap: _WindowTap | None = None

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def config(self) -> KeymapConfig:
        with self._lock:
            return self._config

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused
            if paused:
                self._caps_down = False
                self._window_tap = None

    def toggle_paused(self) -> bool:
        with self._lock:
            self.set_paused(not self._paused)
            return self._paused

    def update_config(self, config: KeymapConfig) -> None:
        with self._lock:
            self._window_tap = None
            self._config = config

    def _tap_window_slot(self, event: RawKeyEvent, action: ActionSpec, unbinding: bool) -> DispatchRequest:
        count = 1
        previous = self._window_tap
        if previous is not None and previous.unbinding == unbinding:
            interval = (event.timestamp_ms - previous.timestamp_ms) & 0xFFFFFFFF
            if previous.vk == event.vk_code and previous.slot == action.slot and interval < WINDOW_MULTI_TAP_MS:
                count = previous.count + 1
        if count == 3:
            self._window_tap = None
        else:
            self._window_tap = _WindowTap(event.vk_code, action.slot, event.timestamp_ms, count, unbinding)

        if unbinding:
            steps = ("start_unbind", "unbind_window", "unbind_application")
        else:
            steps = ("start_bind", "bind_first_window", "bind_application")
        return DispatchRequest(ActionSpec(steps[count - 1], slot=action.slot, raw=action.raw))

    def _uses_letter_slot(self, event: RawKeyEvent, modifiers: set[int]) -> bool:
        if modifiers & WIN_KEYS:
            return True
        if not modifiers <= SHIFT_KEYS:
            return False
        if self._has_letter_binding(chr(event.vk_code)):
            return True
        # The second Shift tap may already have removed the last member.
        tap = self._window_tap
        return (tap is not None and tap.unbinding and tap.vk == event.vk_code
                and (event.timestamp_ms - tap.timestamp_ms) % 2**32 < WINDOW_MULTI_TAP_MS)

    def _key_down(self, event: RawKeyEvent) -> tuple[bool, DispatchRequest | None]:
        vk = event.vk_code
        repeated = vk in self._pressed_vks
        other_key_held = bool(self._pressed_vks)
        self._pressed_vks.add(vk)
        swallowed = vk in self._swallowed_vks

        # A key whose first down reached Windows keeps its native repeats and up.
        if self._paused or (repeated and not swallowed):
            return swallowed, None
        if vk == VK_CAPITAL:
            if not repeated:
                self._caps_down = True
                self._caps_down_at_ms = event.timestamp_ms
                self._used_as_modifier = other_key_held
            return True, None
        if not self._caps_down:
            return swallowed, None

        self._used_as_modifier = True
        if vk == VK_LMENU or vk in WIN_KEYS:
            return True, None
        alt_down = VK_LMENU in self._pressed_vks
        bindings = self._config.caps_lalt_bindings if alt_down else self._config.caps_bindings
        action = bindings.get(vk)
        if repeated and vk in self._slot_keys_down:
            return True, None
        modifiers = self._pressed_vks & MODIFIER_VKS
        fallback = None
        if (not alt_down and ord("A") <= vk <= ord("Z")
                and (action is None or action.kind != "window_slot") and self._uses_letter_slot(event, modifiers)):
            letter = chr(vk)
            if not modifiers:
                fallback = action or NOOP_ACTION
                if action is None and not self._config.block_unbound_keys:
                    fallback = ActionSpec("chords", chords=(KeyChord(vk),))
            action = ActionSpec("window_slot", slot=letter, raw=f"window_slot({letter})")
        if action is None:
            block_unbound = self._config.block_unbound_keys and vk in MAIN_TYPING_VKS
            if block_unbound and alt_down and VK_LMENU not in self._swallowed_vks:
                self._menu_modifiers_to_release.add(VK_LMENU)
            return swallowed or block_unbound, None
        if action.kind == "noop":
            return True, None
        if action.kind == "previous_window" and repeated:
            return True, None
        if action.kind == "window_slot":
            if repeated:
                return True, None
            self._slot_keys_down.add(vk)
            for modifier in (VK_LMENU, VK_LWIN, VK_RWIN):
                if modifier in self._pressed_vks and modifier not in self._swallowed_vks:
                    self._menu_modifiers_to_release.add(modifier)
            if not modifiers:
                return True, DispatchRequest(action, fallback=fallback)
            if modifiers <= WIN_KEYS or modifiers <= SHIFT_KEYS:
                return True, self._tap_window_slot(event, action, modifiers <= SHIFT_KEYS)
            return True, None
        alt_passed_through = alt_down and VK_LMENU not in self._swallowed_vks
        return True, DispatchRequest(action, release_alt_if_down=alt_passed_through)

    def handle_event(self, event: RawKeyEvent) -> bool:
        """Handle one low-level keyboard event.

        Returns True to suppress (swallow) the event, False to pass it to Windows.
        """
        # Alt may have been released after the worker sampled GetAsyncKeyState.
        if event.extra_info == EXTRA_INFO_RESTORE_LALT:
            with self._lock:
                return VK_LMENU not in self._pressed_vks or VK_LMENU in self._swallowed_vks
        if event.extra_info == EXTRA_INFO_MAGIC:
            return False

        request: DispatchRequest | None = None
        mask_release = False
        with self._lock:
            vk = event.vk_code
            pending = self._window_tap
            if pending is not None:
                modifier_released = not event.is_key_down and (vk == VK_CAPITAL or vk in MODIFIER_VKS)
                other_key_pressed = event.is_key_down and vk != pending.vk and vk not in self._pressed_vks
                if modifier_released or other_key_pressed:
                    self._window_tap = None
            if event.is_key_down:
                suppress, request = self._key_down(event)
                if suppress:
                    self._swallowed_vks.add(vk)
            else:
                suppress = vk in self._swallowed_vks
                self._pressed_vks.discard(vk)
                self._swallowed_vks.discard(vk)
                self._slot_keys_down.discard(vk)
                if vk in self._menu_modifiers_to_release:
                    self._menu_modifiers_to_release.discard(vk)
                    mask_release = True
                if vk == VK_CAPITAL and self._caps_down:
                    self._caps_down = False
                    # KBDLLHOOKSTRUCT.time is a millisecond tick count that wraps at 2**32.
                    elapsed_ms = (event.timestamp_ms - self._caps_down_at_ms) & 0xFFFFFFFF
                    is_tap = not self._used_as_modifier and elapsed_ms < self._config.tap_timeout_ms
                    if is_tap and self._config.press_caps.kind != "noop":
                        request = DispatchRequest(self._config.press_caps)

        # Dispatch outside the engine lock to minimize hook callback contention.
        if request is not None:
            self._dispatch(request)
        if mask_release and self._release_menu_modifier is not None:
            # Replace the native up with a masked up even when all physical
            # events arrived in one batch or Caps was released first.
            self._release_menu_modifier(vk)
            return True
        return suppress
