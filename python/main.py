"""CLI and script entry point for CapsLock+ Python (zero third-party dependencies)."""

from __future__ import annotations

import argparse
import ctypes
import logging
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CapsLock+ Python 精简按键绑定工具（纯标准库，零第三方依赖）"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=BASE_DIR / "settings.ini",
        help="配置文件路径（默认: 同目录下的 settings.ini）",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="不显示系统托盘图标（仅在当前终端后台运行）",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="输出快捷键动作的调试日志",
    )
    return parser.parse_args(argv)


def _setup_logging(log_path: Path, debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    try:
        if log_path.exists() and log_path.stat().st_size > 256 * 1024:
            log_path.unlink(missing_ok=True)
        handlers.append(logging.FileHandler(log_path, mode="a", encoding="utf-8"))
    except OSError:
        if not handlers:
            handlers.append(logging.NullHandler())

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    log_path = BASE_DIR / "capslock_plus.log"
    _setup_logging(log_path, debug=args.debug)

    try:
        # Native bindings can fail during import, before the tray exists.
        from capslock_plus.app import CapsLockApp

        app = CapsLockApp(
            config_path=args.config,
            enable_tray=not args.no_tray,
            debug=args.debug,
        )
        return app.run()
    except Exception as exc:
        logging.getLogger("capslock_plus").exception("Fatal error")
        if not args.no_tray and sys.stderr is None:
            ctypes.windll.user32.MessageBoxW(
                None,
                f"{exc}\n\n详情请查看日志：{log_path}",
                "CapsLock+ Python 启动失败",
                0x30,  # MB_ICONWARNING
            )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
