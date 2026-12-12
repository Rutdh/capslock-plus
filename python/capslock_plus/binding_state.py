"""Per-user storage for the bindings of one INI profile."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path

from .actions import parse_slot_key
from .window_slots import ApplicationTarget, Bindings, SlotMember, WindowTarget


def state_path(config: Path) -> Path:
    profile = os.path.normcase(str(config.resolve())).encode("utf-8")
    key = hashlib.sha256(profile).hexdigest()[:16]
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / "CapsLockPlus" / f"bindings-{key}.json"


def _window_record(w: WindowTarget) -> list[int]:
    return [w.hwnd, w.thread_id, w.process_id, w.marker]


def _restore_window(record: object) -> WindowTarget | None:
    if not isinstance(record, list) or len(record) != 4:
        return None
    if not all(type(n) is int and 0 < n < 2**64 for n in record):
        return None
    window = WindowTarget(*record)
    return window if WindowTarget.from_handle(window.hwnd) == window else None


class BindingFile:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Bindings:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("slots"), dict):
                raise ValueError("未知的绑定文件格式")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logging.getLogger("capslock_plus").warning("读取绑定文件 %s 失败：%s", self.path, exc)
            return {}
        slots: Bindings = {}
        for key, records in doc["slots"].items():
            try:
                slot = parse_slot_key(key)
            except ValueError:
                continue
            if not isinstance(records, list):
                continue
            members: list[SlotMember] = []
            for item in records:
                if not isinstance(item, dict):
                    continue
                image = item.get("application")
                if isinstance(image, str) and image:
                    exclusions = item.get("excluded", [])
                    if not isinstance(exclusions, list):
                        continue
                    excluded = frozenset(w for record in exclusions if (w := _restore_window(record)))
                    members.append(ApplicationTarget(image, excluded))
                elif (window := _restore_window(item.get("window"))) is not None:
                    members.append(window)
            if members:
                slots[slot] = tuple(members)
        return slots

    def save(self, bindings: Bindings) -> None:
        slots = {}
        for key, members in bindings.items():
            records = []
            for item in members:
                if isinstance(item, ApplicationTarget):
                    excluded = [_window_record(w) for w in sorted(item.excluded, key=lambda w: w.hwnd) if w.marker]
                    records.append({"application": item.image, "excluded": excluded})
                elif item.marker:
                    records.append({"window": _window_record(item)})
            if records:
                slots[str(key)] = records
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as tmp:
                temp_path = Path(tmp.name)
                json.dump({"version": 1, "slots": slots}, tmp, ensure_ascii=False)
            os.replace(temp_path, self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
