"""Low-level Win32 keyboard hook (WH_KEYBOARD_LL) and SendInput bindings.

Uses only the Python standard library (`ctypes`), requiring zero third-party packages.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WH_KEYBOARD_LL = 13

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLKHF_ALTDOWN = 0x20
LLKHF_UP = 0x80

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MAPVK_VK_TO_VSC = 0

# Unique tag written into dwExtraInfo for every key event we inject via SendInput.
# Our WH_KEYBOARD_LL callback immediately passes through events bearing this tag
# so injected keystrokes never recursively trigger our own bindings.
EXTRA_INFO_MAGIC = 0x434C5053  # "CLPS"
# An Alt restoration must be cancelled if physical Alt-up beat the worker's batch.
EXTRA_INFO_RESTORE_LALT = 0x434C5041  # "CLPA"

# Benign unassigned virtual key used to suppress Alt menu-bar activation if needed.
VK_MENU_MASK = 0xE8

# ---------------------------------------------------------------------------
# Virtual Key Codes
# ---------------------------------------------------------------------------

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21  # Page Up
VK_NEXT = 0x22   # Page Down
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_INSERT = 0x2D
VK_DELETE = 0x2E

VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_APPS = 0x5D

VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

VK_OEM_1 = 0xBA       # ; :
VK_OEM_PLUS = 0xBB    # = +
VK_OEM_COMMA = 0xBC   # , <
VK_OEM_MINUS = 0xBD   # - _
VK_OEM_PERIOD = 0xBE  # . >
VK_OEM_2 = 0xBF       # / ?
VK_OEM_3 = 0xC0       # ` ~
VK_OEM_4 = 0xDB       # [ {
VK_OEM_5 = 0xDC       # \ |
VK_OEM_6 = 0xDD       # ] }
VK_OEM_7 = 0xDE       # ' "

# Keys that MUST have KEYEVENTF_EXTENDEDKEY set when synthesized via SendInput,
# otherwise Windows interprets arrows/Home/End/Delete as Numpad keys and breaks
# Shift-selection when NumLock is enabled.
EXTENDED_VKS: frozenset[int] = frozenset({
    VK_INSERT,
    VK_DELETE,
    VK_HOME,
    VK_END,
    VK_PRIOR,
    VK_NEXT,
    VK_LEFT,
    VK_UP,
    VK_RIGHT,
    VK_DOWN,
    VK_RCONTROL,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
    VK_APPS,
    0x6F,  # VK_DIVIDE
})

MODIFIER_VKS: frozenset[int] = frozenset({
    VK_SHIFT,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_CONTROL,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_MENU,
    VK_LMENU,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
})


def _build_key_maps() -> tuple[dict[str, int], dict[int, str]]:
    name_to_vk: dict[str, int] = {}
    vk_to_name: dict[int, str] = {}

    def register(canonical: str, vk: int, *aliases: str) -> None:
        vk_to_name[vk] = canonical
        name_to_vk[canonical] = vk
        for alias in aliases:
            name_to_vk[alias] = vk

    # Letters a-z
    for code in range(ord("a"), ord("z") + 1):
        ch = chr(code)
        register(ch, ord(ch.upper()))

    # Digits 0-9
    for code in range(ord("0"), ord("9") + 1):
        ch = chr(code)
        register(ch, code)

    # Function keys f1-f24
    for i in range(1, 25):
        register(f"f{i}", 0x6F + i)

    # Navigation & editing keys
    register("left", VK_LEFT)
    register("right", VK_RIGHT)
    register("up", VK_UP)
    register("down", VK_DOWN)
    register("home", VK_HOME)
    register("end", VK_END)
    register("pageup", VK_PRIOR, "pgup", "page_up")
    register("pagedown", VK_NEXT, "pgdn", "page_down")
    register("insert", VK_INSERT, "ins")
    register("delete", VK_DELETE, "del")
    register("backspace", VK_BACK, "bs", "back")
    register("tab", VK_TAB)
    register("enter", VK_RETURN, "return")
    register("esc", VK_ESCAPE, "escape")
    register("space", VK_SPACE)
    register("capslock", VK_CAPITAL, "caps")

    # Modifiers
    register("ctrl", VK_CONTROL, "control")
    register("lctrl", VK_LCONTROL)
    register("rctrl", VK_RCONTROL)
    register("shift", VK_SHIFT)
    register("lshift", VK_LSHIFT)
    register("rshift", VK_RSHIFT)
    register("alt", VK_MENU)
    register("lalt", VK_LMENU)
    register("ralt", VK_RMENU)
    register("lwin", VK_LWIN, "win")
    register("rwin", VK_RWIN)

    # Punctuation / OEM keys (US standard layout)
    register("backquote", VK_OEM_3, "`", "grave", "tilde")
    register("minus", VK_OEM_MINUS, "-")
    register("equal", VK_OEM_PLUS, "=", "plus")
    register("left_bracket", VK_OEM_4, "[", "leftsquarebracket", "lbracket")
    register("right_bracket", VK_OEM_6, "]", "rightsquarebracket", "rbracket")
    register("backslash", VK_OEM_5, "\\")
    register("semicolon", VK_OEM_1, ";")
    register("quote", VK_OEM_7, "'", "apostrophe")
    register("comma", VK_OEM_COMMA, ",")
    register("dot", VK_OEM_PERIOD, ".", "period")
    register("slash", VK_OEM_2, "/")

    return name_to_vk, vk_to_name


KEY_NAME_TO_VK, VK_TO_KEY_NAME = _build_key_maps()

# Keys on the main typing area that should be blocked when CapsLock is held
# and `block_unbound_keys` is enabled (prevents stray text output).
MAIN_TYPING_VKS: frozenset[int] = frozenset(
    list(range(ord("A"), ord("Z") + 1))
    + list(range(ord("0"), ord("9") + 1))
    + [
        VK_SPACE,
        VK_TAB,
        VK_RETURN,
        VK_BACK,
        VK_OEM_1,
        VK_OEM_PLUS,
        VK_OEM_COMMA,
        VK_OEM_MINUS,
        VK_OEM_PERIOD,
        VK_OEM_2,
        VK_OEM_3,
        VK_OEM_4,
        VK_OEM_5,
        VK_OEM_6,
        VK_OEM_7,
    ]
)


def parse_key_name(name: str) -> int:
    """Resolve a human-friendly key name (case-insensitive) to a Win32 VK code."""
    normalized = name.strip().lower()
    if normalized in KEY_NAME_TO_VK:
        return KEY_NAME_TO_VK[normalized]
    raise ValueError(f"Unknown key name: {name!r}")


# ---------------------------------------------------------------------------
# Win32 C Structures (32-bit and 64-bit safe)
# ---------------------------------------------------------------------------

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
LRESULT = ctypes.c_int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_int32


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_union", _INPUT_UNION),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# ---------------------------------------------------------------------------
# Win32 API Function Prototypes
# ---------------------------------------------------------------------------

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK

user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL

user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short

kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

ERROR_ALREADY_EXISTS = 183


# ---------------------------------------------------------------------------
# Keystroke Synthesis
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class KeyChord:
    """One atomic keystroke (optional modifiers + primary virtual key), repeated `repeat` times."""

    vk: int
    modifiers: tuple[int, ...] = ()
    repeat: int = 1


def make_key_input(vk: int, key_up: bool = False) -> INPUT:
    """Build a single Win32 KEYBDINPUT struct tagged with EXTRA_INFO_MAGIC."""
    flags = 0
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= KEYEVENTF_KEYUP

    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(
        wVk=vk,
        wScan=scan,
        dwFlags=flags,
        time=0,
        dwExtraInfo=EXTRA_INFO_MAGIC,
    )
    return inp


def _is_key_logically_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


class Win32KeySender:
    """Synthesizes key chords and sequences via atomic Win32 SendInput calls."""

    def release_menu_modifier(self, vk: int) -> None:
        self.send_inputs([
            make_key_input(VK_MENU_MASK),
            make_key_input(vk, key_up=True),
            make_key_input(VK_MENU_MASK, key_up=True),
        ])

    def send_inputs(self, inputs: Sequence[INPUT]) -> int:
        if not inputs:
            return 0
        arr = (INPUT * len(inputs))(*inputs)
        ctypes.set_last_error(0)
        sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            err = ctypes.get_last_error()
            raise OSError(err, f"SendInput sent {sent}/{len(inputs)} events (Win32 error {err})")
        return sent

    def send_chords(
        self,
        chords: Iterable[KeyChord],
        release_alt_if_down: bool = False,
    ) -> None:
        """Send a sequence of KeyChords in a single atomic SendInput batch.

        If `release_alt_if_down` is True and LAlt is logically pressed in Windows
        (for example when the user pressed LAlt *before* CapsLock), we mask and
        temporarily release LAlt so Windows does not interpret our arrows as Alt+Arrow.
        """
        events: list[INPUT] = []

        alt_temporarily_released = release_alt_if_down and _is_key_logically_down(VK_LMENU)
        if alt_temporarily_released:
            # Send mask key before releasing LAlt so Windows doesn't focus the menu bar.
            events.append(make_key_input(VK_MENU_MASK, key_up=False))
            events.append(make_key_input(VK_LMENU, key_up=True))
            events.append(make_key_input(VK_MENU_MASK, key_up=True))

        for chord in chords:
            mods_to_press = []
            for mod in chord.modifiers:
                down = _is_key_logically_down(mod)
                if alt_temporarily_released and mod == VK_LMENU:
                    down = False
                elif alt_temporarily_released and mod == VK_MENU:
                    down = _is_key_logically_down(VK_RMENU)
                if not down:
                    mods_to_press.append(mod)

            for m in mods_to_press:
                events.append(make_key_input(m, key_up=False))

            for _ in range(max(1, chord.repeat)):
                events.append(make_key_input(chord.vk, key_up=False))
                events.append(make_key_input(chord.vk, key_up=True))

            for m in reversed(mods_to_press):
                events.append(make_key_input(m, key_up=True))

        if alt_temporarily_released:
            restore_alt = make_key_input(VK_LMENU)
            restore_alt.ki.dwExtraInfo = EXTRA_INFO_RESTORE_LALT
            events.append(restore_alt)
            # Keep the eventual physical Alt-up from activating the menu bar.
            events.append(make_key_input(VK_MENU_MASK))
            events.append(make_key_input(VK_MENU_MASK, key_up=True))

        self.send_inputs(events)

    def toggle_capslock(self) -> None:
        """Send an injected CapsLock tap that bypasses our hook and toggles CapsLock state."""
        self.send_inputs([
            make_key_input(VK_CAPITAL, key_up=False),
            make_key_input(VK_CAPITAL, key_up=True),
        ])


# ---------------------------------------------------------------------------
# Low-Level Keyboard Hook Wrapper
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RawKeyEvent:
    vk_code: int
    scan_code: int
    is_key_down: bool
    is_injected: bool
    extra_info: int
    timestamp_ms: int


class Win32KeyboardHook:
    """Installs and manages a global WH_KEYBOARD_LL hook on the current thread."""

    def __init__(self, handler: Callable[[RawKeyEvent], bool]) -> None:
        self._handler = handler
        self._hook_id: wintypes.HHOOK | None = None
        # Keep a strong reference to the ctypes callback so GC cannot collect it!
        self._proc = HOOKPROC(self._low_level_callback)

    def _low_level_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and l_param:
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
            is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)
            if is_down or is_up:
                event = RawKeyEvent(
                    vk_code=int(kb.vkCode),
                    scan_code=int(kb.scanCode),
                    is_key_down=is_down,
                    is_injected=bool(kb.flags & LLKHF_INJECTED),
                    extra_info=int(kb.dwExtraInfo),
                    timestamp_ms=int(kb.time),
                )
                try:
                    suppress = self._handler(event)
                except Exception:
                    suppress = False
                if suppress:
                    return 1
        return int(user32.CallNextHookEx(self._hook_id, n_code, w_param, l_param))

    def install(self) -> None:
        if self._hook_id is not None:
            return
        hook_id = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        if not hook_id:
            err = ctypes.get_last_error()
            raise OSError(err, f"SetWindowsHookExW failed with error code {err}")
        self._hook_id = hook_id

    def uninstall(self) -> None:
        if self._hook_id is not None:
            user32.UnhookWindowsHookEx(self._hook_id)
            self._hook_id = None


class SingleInstanceLock:
    """Prevents multiple copies of the tool from hooking the keyboard simultaneously."""

    def __init__(self, name: str = "Local\\CapsLockPlusPy_SingleInstance_v1") -> None:
        self._name = name
        self._handle: wintypes.HANDLE | None = None

    def acquire(self) -> bool:
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            kernel32.CloseHandle(self._handle)
            self._handle = None
