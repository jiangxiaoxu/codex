"""Check the standalone Windows npm package and a real offline installation."""

import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from package_windows_npm import build_npm_package


TARGET = "x86_64-pc-windows-msvc"
VERSION = "1.2.3-jiangxiaoxu-fork.1"
PLATFORM = "@openai/codex-win32-x64"
VENDOR = f"node_modules/{PLATFORM}/vendor/{TARGET}"


class WindowsNpmTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "unpacked"
        self.output = self.root / "dist"
        metadata = {
            "version": VERSION,
            "target": TARGET,
            "entrypoint": "bin/codex.exe",
            "execServer": "bin/codex-exec-server.exe",
        }
        self.files = {
            "codex-package.json": json.dumps(metadata, indent=4).encode(),
            "bin/codex.exe": b"CLI",
            "bin/codex-exec-server.exe": b"exec server",
            "bin/codex-code-mode-host.exe": b"code mode host",
            "codex-path/rg.exe": b"ripgrep",
            "codex-resources/codex-command-runner.exe": b"runner",
            "codex-resources/codex-windows-sandbox-setup.exe": b"sandbox setup",
            "codex-resources/extra/asset.dll": b"\x00\xff",
        }
        for name, contents in self.files.items():
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)

    def test_archive_preserves_native_package_and_launcher(self):
        result = build_npm_package(self.source, self.output, VERSION)
        self.assertEqual(result, self.output / f"codex-{VERSION}-{TARGET}.tgz")
        with tarfile.open(result, "r:gz") as archive:
            files = {item.name: archive.extractfile(item).read() for item in archive}
            self.assertEqual(archive.getmember("package/bin/codex.js").mode, 0o755)
        main = json.loads(files.pop("package/package.json"))
        nested = f"package/node_modules/{PLATFORM}"
        dependency = json.loads(files.pop(f"{nested}/package.json"))
        self.assertEqual(main["name"], "@openai/codex")
        self.assertEqual(main["bin"], {"codex": "bin/codex.js"})
        self.assertEqual(main["type"], "module")
        self.assertEqual(main["dependencies"], {PLATFORM: VERSION})
        self.assertEqual(main["bundleDependencies"], [PLATFORM])
        self.assertEqual(dependency["name"], PLATFORM)
        for manifest in (main, dependency):
            self.assertIs(manifest["private"], True)
            self.assertEqual(manifest["version"], VERSION)
            self.assertEqual(manifest["os"], ["win32"])
            self.assertEqual(manifest["cpu"], ["x64"])
            self.assertIn("jiangxiaoxu/codex", manifest["repository"]["url"])
            self.assertIn("fork", manifest["description"])
            self.assertNotIn("scripts", manifest)
        expected = {f"package/{VENDOR}/{k}": v for k, v in self.files.items()}
        launcher = ROOT / "codex-cli/bin/codex.js"
        expected["package/bin/codex.js"] = launcher.read_bytes()
        for prefix in ("package", nested):
            for name in ("LICENSE", "NOTICE"):
                expected[f"{prefix}/{name}"] = (ROOT / name).read_bytes()
        self.assertEqual(files, expected)

    def test_rejects_mismatched_release(self):
        with self.assertRaisesRegex(ValueError, "version"):
            build_npm_package(self.source, self.output, "9.9.9")
        self.assertFalse(self.output.exists())

    def test_does_not_pack_its_own_output(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            build_npm_package(self.source, self.source, VERSION)

    @unittest.skipUnless(
        sys.platform == "win32"
        and platform.machine().lower() in {"amd64", "x86_64"}
        and shutil.which("npm.cmd"),
        "Windows x64 npm required",
    )
    def test_offline_global_install_in_temporary_prefix(self):
        result = build_npm_package(self.source, self.output, VERSION)
        prefix = self.root / "test prefix"
        subprocess.run(
            [
                "npm.cmd",
                "install",
                "--global",
                "--prefix",
                str(prefix),
                "--offline",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--cache",
                str(self.root / "cache"),
                "--userconfig",
                str(self.root / "user.npmrc"),
                "--globalconfig",
                str(self.root / "global.npmrc"),
                str(result),
            ],
            cwd=self.root,
            check=True,
            timeout=60,
        )
        self.assertTrue((prefix / "codex.cmd").is_file())
        installed = prefix / "node_modules/@openai/codex"
        self.assertTrue((installed / "bin/codex.js").is_file())
        for name, contents in self.files.items():
            self.assertEqual((installed / VENDOR / name).read_bytes(), contents)


if __name__ == "__main__":
    unittest.main()
