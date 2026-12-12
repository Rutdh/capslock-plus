"""INI configuration loading and default keymap generation."""

from __future__ import annotations

import configparser
from dataclasses import dataclass, field
from pathlib import Path

from .actions import ActionSpec, NOOP_ACTION, TOGGLE_CAPSLOCK_ACTION, parse_action
from .win32_input import parse_key_name

DEFAULT_SETTINGS_INI = """\
# CapsLock+ Python 精简按键绑定配置
# 修改后可按 CapsLock+F5 或右键托盘图标 -> “重载配置” 立即生效。
#
# 支持的动作函数（不区分大小写，也兼容原版 keyFunc_xxx 写法）：
#   光标移动: move_left(n) / move_right(n) / move_up(n) / move_down(n)
#             move_word_left(n) / move_word_right(n)
#             home / end / move_to_page_beginning / move_to_page_end
#             page_up(n) / page_down(n)
#   文本选区: select_left(n) / select_right(n) / select_up(n) / select_down(n)
#             select_word_left(n) / select_word_right(n)
#             select_home / select_end / select_to_page_beginning / select_to_page_end
#             select_current_word / select_current_line
#   文本删除: backspace(n) / delete(n) / delete_word / forward_delete_word
#             delete_line / delete_to_line_beginning / delete_to_line_end
#             delete_to_page_beginning / delete_to_page_end / delete_all
#   其它编辑: enter / enter_wherever / esc / tab_prev / tab_next
#   任意组合键: send(ctrl+c) / send(ctrl+shift+z) / send(home, shift+end, ctrl+c) / send(left*5)
#   系统控制: toggle_capslock / reload / do_nothing

[General]
# 单独短按 CapsLock（未按其它组合键且按住时间小于 tap_timeout_ms）时的行为：
#   toggle_capslock = 切换大小写（默认，同原版）
#   esc             = 发送 Esc
#   do_nothing      = 不执行任何操作
press_caps = toggle_capslock

# 短按判定阈值（毫秒），按住超过该时间再松开不会切换大小写（原版默认 300ms）
tap_timeout_ms = 300

# 按住 CapsLock 时，未绑定的主键盘区按键是否屏蔽（防止误输入字符）
block_unbound_keys = true

[Caps]
# 上排数字 0–9 和字母 A–Z 都能绑定窗口，按住 CapsLock 每敲一次轮换一个窗口。
# 在目标窗口按住 CapsLock + Win：双击目标键追加当前窗口，三击加入该应用的所有窗口。
# 按住 CapsLock + Shift：双击目标键移除当前窗口，三击移除该键对当前应用的绑定。
# 字母有窗口绑定时优先切换，最后一个绑定解除后恢复下方编辑动作。
# 可覆盖单个数字，例如 1 = send(ctrl+1) 或 1 = do_nothing。
# --- 光标移动（原版 capslox 布局：ESDF 方向键）---
e = move_up
d = move_down
s = move_left
f = move_right
a = move_word_left
g = move_word_right
t = move_up(10)
b = move_down(10)
p = home
semicolon = end

# --- 文本选区（IJKL 选区）---
i = select_up
k = select_down
j = select_left
l = select_right
h = select_word_left
dot = select_word_right
y = select_up(10)
n = select_down(10)
u = select_home
o = select_end
comma = select_current_word

# --- 删除与编辑 ---
w = backspace
r = delete
space = enter
enter = enter_wherever
backspace = delete_line
left_bracket = delete_to_line_beginning
slash = delete_to_line_end

# --- 常用剪贴板 / 撤销快捷键（映射系统默认 Ctrl 快捷键，不需要可改为 do_nothing）---
c = send(ctrl+c)
v = send(ctrl+v)
x = send(ctrl+x)
z = send(ctrl+z)

# --- 工具功能 ---
tab = previous_window
f5 = reload

[Caps+LAlt]
# --- 光标加速移动（按住 CapsLock + 左 Alt）---
e = move_up(3)
d = move_down(3)
s = move_left(5)
f = move_right(5)
a = move_word_left(3)
g = move_word_right(3)
t = move_up(30)
b = move_down(30)
p = move_to_page_beginning
semicolon = move_to_page_end

# --- 文本加速选区 ---
i = select_up(3)
k = select_down(3)
j = select_left(5)
l = select_right(5)
h = select_word_left(3)
dot = select_word_right(3)
y = select_up(30)
n = select_down(30)
u = select_to_page_beginning
o = select_to_page_end
comma = select_current_line

# --- 增强删除 ---
w = delete_word
r = forward_delete_word
backspace = delete_all
left_bracket = delete_to_page_beginning
slash = delete_to_page_end
"""


@dataclass
class KeymapConfig:
    press_caps: ActionSpec = TOGGLE_CAPSLOCK_ACTION
    tap_timeout_ms: int = 300
    block_unbound_keys: bool = True
    caps_bindings: dict[int, ActionSpec] = field(default_factory=dict)
    caps_lalt_bindings: dict[int, ActionSpec] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _parse_section(
    parser: configparser.ConfigParser,
    section: str,
    warnings: list[str],
) -> dict[int, ActionSpec]:
    # Existing profiles inherit the default window shortcuts unless overridden below.
    bindings: dict[int, ActionSpec] = {}
    if section == "Caps":
        bindings = {ord(str(n)): parse_action(f"window_slot({n})") for n in range(10)}
        bindings[parse_key_name("tab")] = parse_action("previous_window")
    if not parser.has_section(section):
        return bindings
    for key_name, expr in parser.items(section):
        try:
            vk = parse_key_name(key_name)
        except ValueError as exc:
            warnings.append(f"[{section}] {exc}")
            continue
        try:
            action = parse_action(expr)
        except ValueError as exc:
            warnings.append(f"[{section}] {key_name}: {exc}")
            bindings.pop(vk, None)
            continue
        bindings[vk] = action
    return bindings


def load_config_from_text(text: str) -> KeymapConfig:
    parser = configparser.ConfigParser(
        interpolation=None,
        comment_prefixes=("#", ";"),
        inline_comment_prefixes=("#",),
    )
    parser.read_string(text)

    warnings: list[str] = []
    press_caps = TOGGLE_CAPSLOCK_ACTION
    tap_timeout_ms = 300
    block_unbound_keys = True

    if parser.has_section("General"):
        if parser.has_option("General", "press_caps"):
            raw = parser.get("General", "press_caps")
            try:
                press_caps = parse_action(raw)
            except ValueError as exc:
                warnings.append(f"[General] press_caps: {exc}")
                press_caps = NOOP_ACTION
        if parser.has_option("General", "tap_timeout_ms"):
            try:
                tap_timeout_ms = max(0, parser.getint("General", "tap_timeout_ms"))
            except ValueError as exc:
                warnings.append(f"[General] tap_timeout_ms: {exc}")
        if parser.has_option("General", "block_unbound_keys"):
            try:
                block_unbound_keys = parser.getboolean("General", "block_unbound_keys")
            except ValueError as exc:
                warnings.append(f"[General] block_unbound_keys: {exc}")

    caps_bindings = _parse_section(parser, "Caps", warnings)
    caps_lalt_bindings = _parse_section(parser, "Caps+LAlt", warnings)

    return KeymapConfig(
        press_caps=press_caps,
        tap_timeout_ms=tap_timeout_ms,
        block_unbound_keys=block_unbound_keys,
        caps_bindings=caps_bindings,
        caps_lalt_bindings=caps_lalt_bindings,
        warnings=warnings,
    )


def ensure_default_config(path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_SETTINGS_INI, encoding="utf-8")
    return path


def load_config(path: Path) -> KeymapConfig:
    ensure_default_config(path)
    text = path.read_text(encoding="utf-8-sig")
    return load_config_from_text(text)
