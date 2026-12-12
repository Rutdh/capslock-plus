"""Action specifications and parser for CapsLock+ key bindings."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .win32_input import (
    KeyChord,
    VK_BACK,
    VK_CONTROL,
    VK_DELETE,
    VK_DOWN,
    VK_END,
    VK_ESCAPE,
    VK_HOME,
    VK_LEFT,
    VK_NEXT,
    VK_PRIOR,
    VK_RETURN,
    VK_RIGHT,
    VK_SHIFT,
    VK_TAB,
    VK_UP,
    parse_key_name,
)

_FUNC_CALL_RE = re.compile(r"^([a-zA-Z0-9_]+)\s*(?:\((.*)\))?$")
_MODIFIER_ALIASES: dict[str, int] = {
    "ctrl": VK_CONTROL,
    "control": VK_CONTROL,
    "shift": VK_SHIFT,
    "alt": parse_key_name("alt"),
    "lalt": parse_key_name("lalt"),
    "ralt": parse_key_name("ralt"),
    "win": parse_key_name("lwin"),
    "lwin": parse_key_name("lwin"),
    "rwin": parse_key_name("rwin"),
}


SlotKey = int | str


def parse_slot_key(key: str) -> SlotKey:
    if re.fullmatch("[0-9]", key):
        return int(key)
    if re.fullmatch("[A-Za-z]", key):
        return key.upper()
    raise ValueError("window_slot requires a single digit 0–9 or letter A–Z")


@dataclass(frozen=True)
class ActionSpec:
    """Compiled action ready for fast execution."""

    kind: str
    chords: tuple[KeyChord, ...] = ()
    raw: str = ""
    slot: SlotKey = 0


NOOP_ACTION = ActionSpec(kind="noop", raw="do_nothing")
TOGGLE_CAPSLOCK_ACTION = ActionSpec(kind="toggle_capslock", raw="toggle_capslock")
RELOAD_ACTION = ActionSpec(kind="reload", raw="reload")


def _chords(*items: KeyChord, raw: str = "") -> ActionSpec:
    return ActionSpec(kind="chords", chords=tuple(items), raw=raw)


def _window_slot(arg: str | None, raw: str) -> ActionSpec:
    return ActionSpec("window_slot", raw=raw, slot=parse_slot_key((arg or "").strip()))


def _parse_repeat(arg_str: str | None, default: int = 1) -> int:
    if arg_str is None or not arg_str.strip():
        return default
    val = int(arg_str.strip())
    if val < 1 or val > 200:
        raise ValueError(f"Repeat count must be between 1 and 200, got {val}")
    return val


def _parse_send_chord(token: str) -> KeyChord:
    """Parse a single chord token such as 'ctrl+shift+left' or 'down*5'."""
    token = token.strip()
    if not token:
        raise ValueError("Empty chord in send()")

    repeat = 1
    if "*" in token:
        chord_part, repeat_part = token.rsplit("*", 1)
        repeat = _parse_repeat(repeat_part)
        token = chord_part.strip()

    parts = [p.strip().lower() for p in token.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"Invalid chord: {token!r}")

    modifiers: list[int] = []
    for mod in parts[:-1]:
        if mod in _MODIFIER_ALIASES:
            modifiers.append(_MODIFIER_ALIASES[mod])
        else:
            modifiers.append(parse_key_name(mod))

    primary_vk = parse_key_name(parts[-1])
    return KeyChord(vk=primary_vk, modifiers=tuple(modifiers), repeat=repeat)


def _parse_send_action(arg_str: str | None, raw: str) -> ActionSpec:
    if not arg_str or not arg_str.strip():
        raise ValueError("send() requires at least one key chord, e.g. send(ctrl+c)")
    tokens = [tok.strip() for tok in arg_str.split(",") if tok.strip()]
    chords = tuple(_parse_send_chord(tok) for tok in tokens)
    return ActionSpec(kind="chords", chords=chords, raw=raw)


def _normalize_action_name(name: str) -> str:
    """Normalize both snake_case and AHK camelCase names to lowercase alphanumeric."""
    cleaned = name.strip()
    if cleaned.lower().startswith("keyfunc_"):
        cleaned = cleaned[len("keyfunc_"):]
    return cleaned.lower().replace("_", "")


# Map normalized name -> builder(arg_str, raw) -> ActionSpec
_ACTION_BUILDERS: dict[str, Callable[[str | None, str], ActionSpec]] = {
    # Control / meta
    "donothing": lambda a, r: NOOP_ACTION,
    "noop": lambda a, r: NOOP_ACTION,
    "none": lambda a, r: NOOP_ACTION,
    "togglecapslock": lambda a, r: TOGGLE_CAPSLOCK_ACTION,
    "reload": lambda a, r: RELOAD_ACTION,
    "windowslot": _window_slot,
    "previouswindow": lambda a, r: ActionSpec("previous_window", raw=r),
    "send": _parse_send_action,
    # Basic keys
    "esc": lambda a, r: _chords(KeyChord(VK_ESCAPE), raw=r),
    "enter": lambda a, r: _chords(KeyChord(VK_RETURN), raw=r),
    "enterwherever": lambda a, r: _chords(KeyChord(VK_END), KeyChord(VK_RETURN), raw=r),
    "backspace": lambda a, r: _chords(KeyChord(VK_BACK, repeat=_parse_repeat(a)), raw=r),
    "delete": lambda a, r: _chords(KeyChord(VK_DELETE, repeat=_parse_repeat(a)), raw=r),
    "home": lambda a, r: _chords(KeyChord(VK_HOME), raw=r),
    "end": lambda a, r: _chords(KeyChord(VK_END), raw=r),
    "pageup": lambda a, r: _chords(KeyChord(VK_PRIOR, repeat=_parse_repeat(a)), raw=r),
    "pagedown": lambda a, r: _chords(KeyChord(VK_NEXT, repeat=_parse_repeat(a)), raw=r),
    "pagemoveup": lambda a, r: _chords(KeyChord(VK_PRIOR, (VK_CONTROL,), _parse_repeat(a)), raw=r),
    "pagemovedown": lambda a, r: _chords(KeyChord(VK_NEXT, (VK_CONTROL,), _parse_repeat(a)), raw=r),
    "tabprev": lambda a, r: _chords(KeyChord(VK_TAB, (VK_CONTROL, VK_SHIFT)), raw=r),
    "tabprve": lambda a, r: _chords(KeyChord(VK_TAB, (VK_CONTROL, VK_SHIFT)), raw=r),
    "tabnext": lambda a, r: _chords(KeyChord(VK_TAB, (VK_CONTROL,)), raw=r),
    # Cursor movement
    "moveleft": lambda a, r: _chords(KeyChord(VK_LEFT, repeat=_parse_repeat(a)), raw=r),
    "moveright": lambda a, r: _chords(KeyChord(VK_RIGHT, repeat=_parse_repeat(a)), raw=r),
    "moveup": lambda a, r: _chords(KeyChord(VK_UP, repeat=_parse_repeat(a)), raw=r),
    "movedown": lambda a, r: _chords(KeyChord(VK_DOWN, repeat=_parse_repeat(a)), raw=r),
    "movewordleft": lambda a, r: _chords(KeyChord(VK_LEFT, (VK_CONTROL,), _parse_repeat(a)), raw=r),
    "movewordright": lambda a, r: _chords(KeyChord(VK_RIGHT, (VK_CONTROL,), _parse_repeat(a)), raw=r),
    "movetopagebeginning": lambda a, r: _chords(KeyChord(VK_HOME, (VK_CONTROL,)), raw=r),
    "movetopageend": lambda a, r: _chords(KeyChord(VK_END, (VK_CONTROL,)), raw=r),
    "jumppagetop": lambda a, r: _chords(KeyChord(VK_HOME, (VK_CONTROL,)), raw=r),
    "jumppagebottom": lambda a, r: _chords(KeyChord(VK_END, (VK_CONTROL,)), raw=r),
    # Selection
    "selectleft": lambda a, r: _chords(KeyChord(VK_LEFT, (VK_SHIFT,), _parse_repeat(a)), raw=r),
    "selectright": lambda a, r: _chords(KeyChord(VK_RIGHT, (VK_SHIFT,), _parse_repeat(a)), raw=r),
    "selectup": lambda a, r: _chords(KeyChord(VK_UP, (VK_SHIFT,), _parse_repeat(a)), raw=r),
    "selectdown": lambda a, r: _chords(KeyChord(VK_DOWN, (VK_SHIFT,), _parse_repeat(a)), raw=r),
    "selectwordleft": lambda a, r: _chords(
        KeyChord(VK_LEFT, (VK_CONTROL, VK_SHIFT), _parse_repeat(a)), raw=r
    ),
    "selectwordright": lambda a, r: _chords(
        KeyChord(VK_RIGHT, (VK_CONTROL, VK_SHIFT), _parse_repeat(a)), raw=r
    ),
    "selecthome": lambda a, r: _chords(KeyChord(VK_HOME, (VK_SHIFT,)), raw=r),
    "selectend": lambda a, r: _chords(KeyChord(VK_END, (VK_SHIFT,)), raw=r),
    "selecttopagebeginning": lambda a, r: _chords(
        KeyChord(VK_HOME, (VK_CONTROL, VK_SHIFT)), raw=r
    ),
    "selecttopageend": lambda a, r: _chords(
        KeyChord(VK_END, (VK_CONTROL, VK_SHIFT)), raw=r
    ),
    "selectcurrentword": lambda a, r: _chords(
        KeyChord(VK_LEFT, (VK_CONTROL,)),
        KeyChord(VK_RIGHT, (VK_CONTROL, VK_SHIFT)),
        raw=r,
    ),
    "selectcurrentline": lambda a, r: _chords(
        KeyChord(VK_HOME),
        KeyChord(VK_END, (VK_SHIFT,)),
        raw=r,
    ),
    # Deletion
    "deleteline": lambda a, r: _chords(
        KeyChord(VK_END),
        KeyChord(VK_HOME, (VK_SHIFT,)),
        KeyChord(VK_BACK),
        raw=r,
    ),
    "deletetolinebeginning": lambda a, r: _chords(
        KeyChord(VK_HOME, (VK_SHIFT,)),
        KeyChord(VK_BACK),
        raw=r,
    ),
    "deletetolineend": lambda a, r: _chords(
        KeyChord(VK_END, (VK_SHIFT,)),
        KeyChord(VK_BACK),
        raw=r,
    ),
    "deletetopagebeginning": lambda a, r: _chords(
        KeyChord(VK_HOME, (VK_CONTROL, VK_SHIFT)),
        KeyChord(VK_BACK),
        raw=r,
    ),
    "deletetopageend": lambda a, r: _chords(
        KeyChord(VK_END, (VK_CONTROL, VK_SHIFT)),
        KeyChord(VK_BACK),
        raw=r,
    ),
    "deleteword": lambda a, r: _chords(
        KeyChord(VK_LEFT, (VK_CONTROL, VK_SHIFT)),
        KeyChord(VK_DELETE),
        raw=r,
    ),
    "forwarddeleteword": lambda a, r: _chords(
        KeyChord(VK_RIGHT, (VK_CONTROL, VK_SHIFT)),
        KeyChord(VK_DELETE),
        raw=r,
    ),
    "deleteall": lambda a, r: _chords(
        KeyChord(ord("A"), (VK_CONTROL,)),
        KeyChord(VK_DELETE),
        raw=r,
    ),
}


def parse_action(expr: str) -> ActionSpec:
    """Parse an action expression from settings.ini into an ActionSpec."""
    raw = expr.strip()
    if not raw:
        return NOOP_ACTION

    match = _FUNC_CALL_RE.match(raw)
    if not match:
        raise ValueError(f"Invalid action syntax: {expr!r}")

    func_name, args = match.group(1), match.group(2)
    norm = _normalize_action_name(func_name)
    builder = _ACTION_BUILDERS.get(norm)
    if builder is None:
        raise ValueError(f"Unknown action: {func_name!r}")
    return builder(args, raw)
