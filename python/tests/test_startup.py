"""Exercise the Windows launchers without installing a global keyboard hook."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


PYTHON_DIR = Path(__file__).resolve().parents[1]


class StartupTests(unittest.TestCase):
    def test_batch_launches_pyw_from_a_directory_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory(prefix="CapsLock test ") as tmp:
            directory = Path(tmp)
            shutil.copyfile(PYTHON_DIR / "start.bat", directory / "start.bat")
            marker = directory / "args.txt"
            (directory / "capslock_plus.pyw").write_text(
                "import sys\nfrom pathlib import Path\n"
                "Path(__file__).with_name('args.txt').write_text(repr(sys.argv[1:]))\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            subprocess.run(
                ['cmd.exe', '/d', '/c', 'start.bat', '--config', 'my settings.ini'],
                cwd=directory, env=env, check=True, timeout=10, stdin=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + 5
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(marker.read_text(), "['--config', 'my settings.ini']")

    def test_app_import_failure_is_written_to_startup_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name in ("capslock_plus.pyw", "main.py"):
                shutil.copyfile(PYTHON_DIR / name, directory / name)
            package = directory / "capslock_plus"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "app.py").write_text("raise ImportError('native binding unavailable')")
            proc = subprocess.run(
                [sys.executable, "-I", str(directory / "capslock_plus.pyw"), "--no-tray"],
                capture_output=True, timeout=10,
            )
            self.assertEqual(proc.returncode, 1)
            log = (directory / "capslock_plus.log").read_text(encoding="utf-8")
            self.assertIn("ImportError: native binding unavailable", log)
