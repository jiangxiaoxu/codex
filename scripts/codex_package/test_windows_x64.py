"""Exercise the Windows launcher with a real ZIP and simulated subprocesses."""

from pathlib import Path
from subprocess import CalledProcessError
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import package_windows_x64 as launcher

TARGET = "x86_64-pc-windows-msvc"
VERSION_CHECKS = ("bin/codex.exe", "bin/codex-exec-server.exe")
SMOKE = [(program, "--version") for program in VERSION_CHECKS] + [
    ("bin/codex-code-mode-host.exe", "--help"),
    ("codex-path/rg.exe", "--version"),
]


class WindowsLauncherTest(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.destination = self.output / f"codex-1.2.3-{TARGET}.zip"
        self.checked = []
        self.failed_program = None
        argv = ["package_windows_x64.py", "--output-dir", str(self.output)]
        self.enterContext(patch.object(sys, "argv", argv))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch("subprocess.run", side_effect=self.command))
        self.enterContext(patch("subprocess.check_output", side_effect=self.command))
        self.enterContext(patch("builtins.print"))

    def command(self, args, *, cwd, env=None, **kwargs):
        if args[0] == "git":
            self.assertEqual(args, ["git", "rev-parse", "--verify", "HEAD"])
            self.assertEqual(cwd, launcher.ROOT)
            return "deadbeef\n"
        if args[0] == sys.executable:
            self.assertTrue(kwargs["check"])
            self.assertEqual(cwd, launcher.ROOT)
            self.assertEqual(Path(args[1]), cwd / "scripts/build_codex_package.py")
            options = dict(zip(args[2::2], args[3::2], strict=True))
            self.assertEqual(options["--target"], TARGET)
            self.assertEqual(options["--cargo-profile"], "release")
            self.assertEqual(env["CODEX_REPO_ROOT"], str(cwd))
            self.assertEqual(env["STABLE_GIT_COMMIT"], "deadbeef")
            self.assertEqual(env["LIBSQLITE3_FLAGS"], "SQLITE_DISABLE_INTRINSIC")
            archive = Path(options["--archive-output"])
            self.assertEqual(archive.parent.parent, self.output)
            self.assertEqual(Path(options["--package-dir"]).parent, archive.parent)
            with ZipFile(archive, "w") as package:
                package.writestr("codex-package.json", '{"version":"1.2.3"}')
                for program, _ in SMOKE:
                    package.writestr(program, program)
            return

        executable, flag = args
        program = Path(executable).relative_to(cwd).as_posix()
        self.assertEqual(Path(executable).read_text(), program)
        home = Path(env["CODEX_HOME"])
        self.assertTrue(home.is_dir())
        self.assertEqual(home.parent, cwd.parent)
        self.checked.append((program, flag))
        if program in VERSION_CHECKS:
            version = "9.9.9" if program == self.failed_program else "1.2.3"
            return f"{Path(program).stem} {version}\n"
        self.assertTrue(kwargs["check"])
        if program == self.failed_program:
            raise CalledProcessError(1, args)

    def test_publishes_verified_release(self):
        launcher.main()
        self.assertCountEqual(self.checked, SMOKE)
        with ZipFile(self.destination) as package:
            self.assertEqual(package.read("bin/codex.exe"), b"bin/codex.exe")

    def test_failed_smoke_check_preserves_previous_zip(self):
        with ZipFile(self.destination, "w") as previous:
            previous.writestr("codex-package.json", '{"version":"1.2.3"}')
            for program, _ in SMOKE:
                previous.writestr(program, "previous")
        original = self.destination.read_bytes()
        for program, _ in SMOKE:
            with self.subTest(program=program):
                self.failed_program = program
                error = (
                    RuntimeError if program in VERSION_CHECKS else CalledProcessError
                )
                with self.assertRaisesRegex(error, Path(program).name):
                    launcher.main()
                self.assertEqual(self.destination.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
