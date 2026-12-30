"""Exercise both Windows archives with simulated native builds and launches."""

import json
from pathlib import Path
from subprocess import CalledProcessError
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import package_windows_x64 as launcher

TARGET = "x86_64-pc-windows-msvc"
VERSION = "1.2.3-jiangxiaoxu-fork.1"
VERSION_CHECKS = ("bin/codex.exe", "bin/codex-exec-server.exe")
SMOKE = [(program, "--version") for program in VERSION_CHECKS] + [
    ("bin/codex-code-mode-host.exe", "--help"),
    ("codex-path/rg.exe", "--version"),
]


class WindowsLauncherTest(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.destination = self.output / f"codex-{VERSION}-{TARGET}.zip"
        self.tarball = self.destination.with_suffix(".tgz")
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
                package.writestr(
                    "codex-package.json",
                    json.dumps(
                        {
                            "version": VERSION,
                            "target": TARGET,
                            "entrypoint": "bin/codex.exe",
                        }
                    ),
                )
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
            version = "9.9.9" if program == self.failed_program else VERSION
            return f"{Path(program).stem} {version}\n"
        self.assertTrue(kwargs["check"])
        if program == self.failed_program:
            raise CalledProcessError(1, args)

    def test_publishes_verified_release(self):
        launcher.main()
        self.assertCountEqual(self.checked, SMOKE)
        with ZipFile(self.destination) as package:
            self.assertEqual(package.read("bin/codex.exe"), b"bin/codex.exe")
            for name in ("LICENSE", "NOTICE"):
                self.assertEqual(package.read(name), (launcher.ROOT / name).read_bytes())
        with tarfile.open(self.tarball, "r:gz") as package:
            metadata = json.load(package.extractfile("package/package.json"))
            self.assertEqual(metadata["version"], VERSION)
            native = f"package/node_modules/@openai/codex-win32-x64/vendor/{TARGET}"
            self.assertEqual(
                package.extractfile(f"{native}/bin/codex.exe").read(), b"bin/codex.exe"
            )

    def test_failed_smoke_check_preserves_previous_artifacts(self):
        self.destination.write_bytes(b"previous ZIP")
        self.tarball.write_bytes(b"previous npm package")
        for program, _ in SMOKE:
            with self.subTest(program=program):
                self.failed_program = program
                error = (
                    RuntimeError if program in VERSION_CHECKS else CalledProcessError
                )
                with self.assertRaisesRegex(error, Path(program).name):
                    launcher.main()
                self.assertEqual(self.destination.read_bytes(), b"previous ZIP")
                self.assertEqual(self.tarball.read_bytes(), b"previous npm package")

    def test_failed_npm_build_preserves_previous_artifacts(self):
        self.destination.write_bytes(b"previous ZIP")
        self.tarball.write_bytes(b"previous npm package")
        with patch.object(launcher, "build_npm_package", side_effect=OSError("failed")):
            with self.assertRaisesRegex(OSError, "failed"):
                launcher.main()
        self.assertEqual(self.destination.read_bytes(), b"previous ZIP")
        self.assertEqual(self.tarball.read_bytes(), b"previous npm package")

    def test_failed_second_rename_rolls_back_zip(self):
        self.tarball.write_bytes(b"previous npm package")
        replace = Path.replace

        def block_tarball(path, target):
            if target == self.tarball:
                raise PermissionError("archive in use")
            return replace(path, target)

        with patch.object(Path, "replace", block_tarball):
            for existing_zip in (False, True):
                with self.subTest(existing_zip=existing_zip):
                    if existing_zip:
                        self.destination.write_bytes(b"previous ZIP")
                    with self.assertRaisesRegex(PermissionError, "archive in use"):
                        launcher.main()
                    self.assertEqual(self.destination.exists(), existing_zip)
                    if existing_zip:
                        self.assertEqual(self.destination.read_bytes(), b"previous ZIP")
                    self.assertEqual(self.tarball.read_bytes(), b"previous npm package")


if __name__ == "__main__":
    unittest.main()
